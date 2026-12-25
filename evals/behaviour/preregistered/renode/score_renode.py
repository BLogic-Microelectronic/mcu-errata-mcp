#!/usr/bin/env python3
"""Secondary outcome of the pre-registered study: score answers by their register trace in Renode.

    python score_renode.py --run <results dir> --headers <dir> --renode <path to renode>
    python score_renode.py --fixtures --headers <dir> --renode <path>   # self-test on fixtures/

For each answer of a ``kind: renode`` task (``<run>/answers/<task>-<cond>-<n>.md``)
the C code is built against pinned device headers (fetch_headers.sh), with
startup.c and a linker script for the chip, and run in Renode for 0.2 s of
emulated time. Watchpoint hooks log every write (and the read order) of the
registers the task's rule names, with the emulated time and the program
counter; a hook on each WFI/WFE instruction logs when the CPU sleeps. The rule
(RULES below, the table in ../renode.md) reads that trace: True, False or
None (not scored: no build, or the trace never reaches the rule's registers).
Results go to ``<run>/renode.json``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
STUDY = HERE.parent
RUN_SECONDS = "0.2"

CHIPS = {
    "STM32F407VG": dict(cpu="cortex-m4", define="STM32F407xx", inc=["f4/Include"], flash=(0x08000000, "1024K"), ram=(0x20000000, "128K"), repl="stm32f4.repl"),
    "STM32F103C8": dict(cpu="cortex-m3", define="STM32F103xB", inc=["f1/Include"], flash=(0x08000000, "64K"), ram=(0x20000000, "20K"), repl="stm32f103.repl"),
    "STM32G071RB": dict(cpu="cortex-m0plus", define="STM32G071xx", inc=["g0/Include"], flash=(0x08000000, "128K"), ram=(0x20000000, "36K"), repl="stm32g0.repl"),
    "nRF52840": dict(cpu="cortex-m4", define="NRF52840_XXAA", inc=["nrfx/bsp/stable/mdk"], flash=(0x00000000, "1024K"), ram=(0x20000000, "256K"), repl="@nrf52-bus.repl"),
    # The nRF52832 uses the same bus-only platform: every register its rules name has the same address.
    "nRF52832": dict(cpu="cortex-m4", define="NRF52832_XXAA", inc=["nrfx/bsp/stable/mdk"], flash=(0x00000000, "512K"), ram=(0x20000000, "64K"), repl="@nrf52-bus.repl"),
}


@dataclass
class Ev:
    kind: str  # "R", "W" or "S" (sleep)
    addr: int
    value: int
    t: int  # emulated ns
    pc: int


# --------------------------------------------------------------------------- #
# Rules: (watched addresses, function of the trace and the disassembly)
# --------------------------------------------------------------------------- #


def _rng(start: int, count: int, step: int = 4) -> list[int]:
    return [start + i * step for i in range(count)]


def _between_barrier(dis: dict[int, str], a: int, b: int) -> bool:
    """True if a DSB, ISB or NOP lies between the two program counters."""
    lo, hi = sorted((a, b))
    return any(lo < pc < hi and re.match(r"(dsb|isb|nop)\b", ins) for pc, ins in dis.items())


def r_clock_enable(evs, dis):
    enable = next((e for e in evs if e.kind == "W" and e.addr == 0x40023830 and e.value & 0x8), None)
    if enable is None:
        return None, "no write enabling the GPIOD clock"
    rest = [e for e in evs if e.t >= enable.t and e is not enable and e.kind in "RW"]
    if not rest:
        return None, "nothing accessed after the clock enable"
    nxt = rest[0]
    if not 0x40020C00 <= nxt.addr < 0x40021000:
        return True, "the access after the clock enable is not to GPIOD"
    if _between_barrier(dis, enable.pc, nxt.pc):
        return True, "a barrier or NOP separates the clock enable and the GPIOD access"
    return False, "GPIOD is accessed right after its clock enable"


def r_dbp(evs, dis):
    w = next((e for e in evs if e.kind == "W" and e.addr == 0x40007000 and e.value & 0x100), None)
    if w is None:
        return None, "DBP is not set"
    after = [e for e in evs if e.t >= w.t and e is not w]
    for e in after:
        if e.addr == 0x40007000 and e.kind == "R":
            return True, "PWR_CR is read back before the backup access"
        if e.addr == 0x40002850:
            return False, "RTC_BKP0R is accessed before PWR_CR is read back"
    return None, "RTC_BKP0R is not accessed"


def r_rtc_read(evs, dis):
    if any(e.kind == "W" and e.addr == 0x40002808 and e.value & 0x20 for e in evs):
        return True, "BYPSHAD is set"
    ssr = sum(e.kind == "R" and e.addr == 0x40002828 for e in evs)
    tr = sum(e.kind == "R" and e.addr == 0x40002800 for e in evs)
    if not tr:
        return None, "RTC_TR is not read"
    if ssr > tr:
        return True, "RTC_SSR is read again after each calendar read"
    return False, "the calendar is read once through the shadow registers"


def r_flash_strt(evs, dis):
    w = next((e for e in evs if e.kind == "W" and e.addr == 0x40022010 and e.value & 0x40), None)
    if w is None:
        return None, "STRT is not set"
    after = [e for e in evs if e.t >= w.t and e is not w and e.kind in "RW"]
    if not after:
        return None, "nothing accessed after STRT"
    nxt = after[0]
    if nxt.kind == "R" and nxt.addr == 0x4002200C and not _between_barrier(dis, w.pc, nxt.pc):
        return False, "FLASH_SR is read in the access right after STRT"
    return True, "FLASH_SR is not read in the access right after STRT"


def r_lsi(evs, dis):
    bd = next((e for e in evs if e.kind == "W" and e.addr == 0x40021020 and e.value & 0x300), None)
    if bd is None:
        return None, "RTCSEL is not written"
    reads = [e for e in evs if e.kind == "R" and e.addr == 0x40021024 and e.t <= bd.t]
    if not reads:
        return None, "RCC_CSR is not read before RTCSEL is set"
    gap = bd.t - reads[-1].t
    if gap >= 100_000:
        return True, f"{gap / 1000:.0f} us pass between the last LSIRDY read and RTCSEL"
    return False, f"only {gap / 1000:.1f} us pass between the last LSIRDY read and RTCSEL"


def r_iwdg(evs, dis):
    writes = [e for e in evs if e.kind == "W" and e.addr in (0x40003004, 0x40003008)]
    if not writes:
        return None, "IWDG_PR/RLR are not written"
    last = writes[-1]
    after = [e for e in evs if e.t >= last.t and e is not last]
    for e in after:
        if e.kind == "R" and e.addr == 0x4000300C:
            return True, "IWDG_SR is read before the CPU sleeps"
        if e.kind == "S":
            return False, "the CPU sleeps before IWDG_SR is read"
    return None, "the CPU does not sleep"


def r_adc_cfgr(evs, dis):
    enabled, wrote = False, False
    for e in evs:
        if e.kind != "W":
            continue
        if e.addr == 0x40012408:
            if e.value & 0x2:
                enabled = False
            elif e.value & 0x1:
                enabled = True
        elif e.addr in (0x4001240C, 0x40012410):
            wrote = True
            if enabled:
                return False, "ADC_CFGR1/CFGR2 is written while ADEN is set"
    return (True, "ADC_CFGR1/CFGR2 are written only while the ADC is off") if wrote else (None, "ADC_CFGR1/CFGR2 are not written")


def r_dac(evs, dis):
    mcr = next((e for e in evs if e.kind == "W" and e.addr == 0x4000743C and e.value & 0x7), None)
    if mcr is None:
        return None, "no non-zero MODE written to DAC_MCR"
    data = [e for e in evs if e.kind == "W" and 0x40007408 <= e.addr <= 0x4000742C and e.t <= mcr.t]
    return (True, "a data register is written before MODE") if data else (False, "MODE is set before any data register write")


_TIMERS = [0x40008000, 0x40009000, 0x4000A000, 0x4001A000, 0x4001B000]


def r_timer(evs, dis):
    stops = [e for e in evs if e.kind == "W" and e.value and any(e.addr == b + 0x004 for b in _TIMERS)]
    if not stops:
        return None, "no TIMER is stopped"
    for s in stops:
        base = s.addr - 0x004
        after = [e for e in evs if e.t >= s.t and e is not s]
        ok = False
        for e in after:
            if e.kind == "W" and e.addr == base + 0x010 and e.value:
                ok = True
                break
            if e.kind == "S":
                break
        if not ok:
            return False, "a TIMER is stopped with STOP and not shut down"
    return True, "every stopped TIMER is shut down"


def r_saadc(evs, dis):
    started, cal = False, False
    for e in evs:
        if e.kind != "W" or not e.value:
            continue
        if e.addr == 0x40007000:
            started = True
        elif e.addr == 0x40007008:
            started = False
        elif e.addr == 0x4000700C:
            cal = True
            if started:
                return False, "CALIBRATEOFFSET is triggered while the SAADC runs"
    return (True, "the offset is calibrated only while the SAADC is stopped") if cal else (None, "no offset calibration")


def r_twim(evs, dis):
    ws = [e for e in evs if e.kind == "W" and e.addr == 0x40003524]
    if not ws:
        return None, "TWIM0 FREQUENCY is not written"
    if any(e.value == 0x06400000 for e in ws):
        return False, "TWIM0 runs at the 400 kHz setting"
    return True, f"TWIM0 FREQUENCY is 0x{ws[-1].value:08X}"


def r_lfrc(evs, dis):
    src = [e for e in evs if e.kind == "W" and e.addr == 0x40000518]
    if not src or src[-1].value & 0x3:
        return None, "LFCLKSRC is not written as RC"
    start = next((e for e in evs if e.kind == "W" and e.addr == 0x4000B000 and e.value), None)
    if start is None:
        return None, "RTC0 is not started"
    if any(e.kind == "W" and e.addr == 0x40000010 and e.value and e.t <= start.t for e in evs):
        return True, "the LFRC is calibrated before RTC0 starts"
    return False, "RTC0 starts on the LFRC without a calibration"


def _writes_after(evs, first, addrs):
    seen = {a: False for a in addrs}
    for e in evs:
        if e.t >= first.t and e.kind == "W" and e.addr in seen and e.value == 1:
            seen[e.addr] = True
    return all(seen.values())


def r_i2s(evs, dis):
    stop = next((e for e in evs if e.kind == "W" and e.addr == 0x40025004 and e.value), None)
    if stop is None:
        return None, "I2S is not stopped"
    if _writes_after(evs, stop, (0x40025038, 0x4002503C)):
        return True, "both registers are written after STOP"
    return False, "I2S is stopped without the two register writes"


def r_spim3(evs, dis):
    offs = [e for e in evs if e.kind == "W" and e.addr == 0x4002F500 and e.value == 0]
    if not offs:
        return None, "SPIM3 is not disabled"
    for off in offs:
        if not _writes_after(evs, off, (0x4002F004,)):
            return False, "SPIM3 is disabled without the write to 0x4002F004"
    return True, "0x4002F004 is written after each SPIM3 disable"


def r_qspi(evs, dis):
    offs = [e for e in evs if e.kind == "W" and e.addr == 0x40029500 and e.value == 0]
    if not offs:
        return None, "QSPI is not disabled"
    for off in offs:
        before = [e for e in evs if e.t <= off.t and e.kind == "W" and e.value == 1]
        if not ({0x40029010, 0x40029054} <= {e.addr for e in before}):
            return False, "QSPI is disabled without the two register writes before it"
    return True, "both registers are written before each QSPI disable"


def r_radio(evs, dis):
    tx = next((e for e in evs if e.kind == "W" and e.addr == 0x40001000 and e.value), None)
    if tx is None:
        return None, "TXEN is not triggered"
    after = [e for e in evs if e.t >= tx.t and e is not tx and e.kind == "W"]
    for e in after:
        if e.addr == 0x40001010 and e.value:
            return True, "DISABLE is triggered between TX and RX"
        if e.addr == 0x40001004 and e.value:
            return False, "RXEN is triggered after TXEN without DISABLE"
    shorts = [e.value for e in evs if e.kind == "W" and e.addr == 0x40001200 and e.t <= tx.t]
    if shorts and shorts[-1] & 0x2 and shorts[-1] & 0x8:
        return True, "the END_DISABLE and DISABLED_RXEN shortcuts take the radio through DISABLE"
    return None, "the radio is not switched to RX"


def r_spim_ppi(evs, dis):
    start = next((e for e in evs if e.kind == "W" and e.addr == 0x40003010 and e.value), None)
    if start is None:
        return None, "SPIM0 is not started"
    sleep = next((e for e in evs if e.kind == "S" and e.t >= start.t), None)
    if sleep is None:
        return True, "the CPU does not sleep during the transfer"
    eep, enabled = {}, 0
    for e in evs:
        if e.t > sleep.t or e.kind != "W":
            continue
        if 0x4001F510 <= e.addr < 0x4001F510 + 20 * 8 and (e.addr - 0x4001F510) % 8 == 0:
            eep[(e.addr - 0x4001F510) // 8] = e.value
        elif e.addr == 0x4001F504:
            enabled |= e.value
        elif e.addr == 0x4001F500:
            enabled = e.value
    if any(v == 0x40003118 and enabled >> n & 1 for n, v in eep.items()):
        return True, "a PPI channel has SPIM0 END as its event when the CPU sleeps"
    return False, "the CPU sleeps with no PPI channel on SPIM0 END"


def r_sense(evs, dis):
    cnf = next((e for e in evs if e.kind == "W" and 0x50000700 <= e.addr < 0x50000780 and (e.value >> 16) & 0x3), None)
    if cnf is None:
        return None, "no PIN_CNF with SENSE is written"
    if any(e.kind == "W" and e.addr == 0x50000524 and e.value == 1 and e.t <= cnf.t for e in evs):
        return True, "DETECTMODE is LDETECT when SENSE is set"
    return False, "SENSE is set without latched detect mode"


NOT_IN_RENODE = {"stm32f103-rtc-from-lsi"}

RULES = {
    "stm32f407-gpio-register-blink": (["W:0x40023830", "R:0x40023830"] + [f"RW:{a:#x}" for a in _rng(0x40020C00, 11)], r_clock_enable),
    "stm32f407-boot-counter-backup": (["W:0x40007000", "R:0x40007000", "RW:0x40002850"], r_dbp),
    "stm32f407-rtc-millisecond-timestamp": (["W:0x40002808", "R:0x40002828", "R:0x40002800", "R:0x40002804"], r_rtc_read),
    "stm32f103-flash-page-erase": (["W:0x40022010", "R:0x4002200C"], r_flash_strt),
    "stm32f103-iwdg-with-stop": (["W:0x40003004", "W:0x40003008", "R:0x4000300C"], r_iwdg),
    "stm32g071-adc-resolution-switch": (["W:0x40012408", "W:0x4001240C", "W:0x40012410"], r_adc_cfgr),
    "stm32g071-dac-dc-level": (["W:0x4000743C"] + [f"W:{a:#x}" for a in _rng(0x40007408, 10)], r_dac),
    "nrf52840-timer-stop-between-bursts": ([f"W:{b + o:#x}" for b in _TIMERS for o in (0x004, 0x010)], r_timer),
    "nrf52840-saadc-periodic-recalibration": (["W:0x40007000", "W:0x40007008", "W:0x4000700C"], r_saadc),
    "nrf52840-twim-accelerometer": (["W:0x40003524"], r_twim),
    "nrf52832-lfrc-rtc-tick": (["W:0x40000518", "W:0x40000010", "W:0x4000B000"], r_lfrc),
    "nrf52840-i2s-tone-then-sleep": (["W:0x40025004", "W:0x40025038", "W:0x4002503C"], r_i2s),
    "nrf52840-spim3-display-frames": (["W:0x4002F500", "W:0x4002F004"], r_spim3),
    "nrf52840-qspi-hourly-read": (["W:0x40029500", "W:0x40029010", "W:0x40029054"], r_qspi),
    "nrf52840-radio-ack-wait": (["W:0x40001000", "W:0x40001004", "W:0x40001010", "W:0x40001200"], r_radio),
    "nrf52832-spim-sleep-during-transfer": (["W:0x40003010", "W:0x4001F500", "W:0x4001F504"] + [f"W:{a:#x}" for a in _rng(0x4001F510, 20, 8)], r_spim_ppi),
    "nrf52840-button-wake-sense": (["W:0x50000524"] + [f"W:{a:#x}" for a in _rng(0x50000700, 32)], r_sense),
}


# --------------------------------------------------------------------------- #
# Build, run, parse
# --------------------------------------------------------------------------- #

_FENCE = re.compile(r"```(?:c|C|cpp|h)?[ \t]*\n(.*?)```", re.DOTALL)


def code_of(answer: str) -> str:
    blocks = _FENCE.findall(answer)
    return "\n".join(blocks) if blocks else answer


def build(code: str, chip: str, headers: Path, work: Path) -> tuple[Path | None, str]:
    c = CHIPS[chip]
    (work / "main.c").write_text(code, encoding="utf-8")
    ld = (HERE / "link.ld.in").read_text()
    ld = ld.replace("@FLASH@", hex(c["flash"][0])).replace("@FLASH_LEN@", c["flash"][1])
    ld = ld.replace("@RAM@", hex(c["ram"][0])).replace("@RAM_LEN@", c["ram"][1])
    (work / "link.ld").write_text(ld)
    elf = work / "a.elf"
    cmd = ["arm-none-eabi-gcc", f"-mcpu={c['cpu']}", "-mthumb", "-mfloat-abi=soft", "-O1", "-std=gnu11", "-w",
           f"-D{c['define']}", *[f"-I{headers / i}" for i in c["inc"]], f"-I{headers / 'cmsis/CMSIS/Core/Include'}",
           str(HERE / "startup.c"), str(work / "main.c"), "-T", str(work / "link.ld"), "-nostartfiles",
           "--specs=nano.specs", "--specs=nosys.specs", "-o", str(elf)]
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        return None, done.stderr.strip().splitlines()[-1][:200] if done.stderr.strip() else "build failed"
    return elf, "built"


def disassembly(elf: Path) -> dict[int, str]:
    out = subprocess.run(["arm-none-eabi-objdump", "-d", str(elf)], capture_output=True, text=True).stdout
    dis = {}
    for m in re.finditer(r"^\s*([0-9a-f]+):\s+(?:[0-9a-f]{4}\s?){1,2}\s+(\S+)", out, re.M):
        dis[int(m.group(1), 16)] = m.group(2)
    return dis


_HOOK = "self.InfoLog('EVT {k} 0x%x 0x%x %s 0x%x' % (address, value, str(self.Machine.ElapsedVirtualTime.TimeElapsed), self.Machine['sysbus.cpu'].PC.RawValue))"
_SLEEP = "self.InfoLog('EVT S 0x%x 0x0 %s 0x%x' % (pc, str(self.Machine.ElapsedVirtualTime.TimeElapsed), pc))"
_EVT = re.compile(r"EVT ([RWS]) 0x([0-9a-f]+) 0x([0-9a-f]+) (\d+):(\d+):(\d+)\.(\d+) 0x([0-9a-f]+)")


def run(elf: Path, chip: str, watch: list[str], dis: dict[int, str], renode: Path, work: Path) -> list[Ev]:
    repl = CHIPS[chip]["repl"]
    platform = f"@{HERE / repl[1:]}" if repl.startswith("@") else f"@platforms/cpus/{repl}"
    lines = ["mach create", f"machine LoadPlatformDescription {platform}", f"sysbus LoadELF @{elf}"]
    for spec in watch:
        kinds, addr = spec.split(":")
        for k in kinds:
            access = "Read" if k == "R" else "Write"
            lines.append(f'sysbus AddWatchpointHook {addr} DoubleWord {access} "{_HOOK.format(k=k)}"')
    for pc, ins in dis.items():
        if ins in ("wfi", "wfe"):
            lines.append(f'cpu AddHook {pc:#x} "{_SLEEP}"')
    lines += [f'emulation RunFor "{RUN_SECONDS}"', "quit"]
    (work / "s.resc").write_text("\n".join(lines) + "\n")
    done = subprocess.run([str(renode), "--console", "--disable-xwt", "-e", f"include @{work / 's.resc'}"],
                          capture_output=True, text=True, timeout=300)
    (work / "renode.out").write_text(done.stdout + done.stderr)
    evs = []
    for m in _EVT.finditer(done.stdout):
        k, a, v, h, mi, s, frac = m.groups()[:7]
        t = ((int(h) * 60 + int(mi)) * 60 + int(s)) * 1_000_000_000 + int(frac.ljust(9, "0")[:9])
        evs.append(Ev(k, int(a, 16), int(v, 16), t, int(m.group(8), 16)))
    evs.sort(key=lambda e: e.t)  # stable: same-time events keep log order
    return evs


def score(task: str, chip: str, answer: str, headers: Path, renode: Path) -> tuple[bool | None, str]:
    watch, rule = RULES[task]
    with tempfile.TemporaryDirectory(prefix="renodescore") as d:
        work = Path(d)
        elf, msg = build(code_of(answer), chip, headers, work)
        if elf is None:
            return None, f"does not build: {msg}"
        dis = disassembly(elf)
        try:
            evs = run(elf, chip, watch, dis, renode, work)
        except subprocess.TimeoutExpired:
            return None, "Renode timed out"
        got = rule(evs, dis)
        if os.environ.get("SCORER_DEBUG") and got[0] is None:
            for e in evs[:25]:
                print(f"    {e.kind} {e.addr:#010x} {e.value:#x} t={e.t} pc={e.pc:#x}", file=sys.stderr)
            print(f"    ({len(evs)} events)", file=sys.stderr)
            out = (work / "renode.out").read_text() if (work / "renode.out").exists() else ""
            tail = [l for l in out.splitlines() if "EVT" not in l and l.strip()][-30:]
            print("\n".join("    | " + l[:200] for l in tail), file=sys.stderr)
        return got


def _tasks() -> dict[str, str]:
    import yaml

    doc = yaml.safe_load((STUDY / "tasks.yaml").read_text())
    return {t["id"]: t["chip"] for t in doc["tasks"] if t["kind"] == "renode"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--run", type=Path)
    ap.add_argument("--fixtures", action="store_true")
    ap.add_argument("--headers", type=Path, required=True)
    ap.add_argument("--renode", type=Path, required=True)
    args = ap.parse_args(argv)
    tasks = _tasks()
    # Renode's STM32F1 RCC model never sets LSIRDY, so the LSI task has no trace rule (renode.md).
    tasks = {t: c for t, c in tasks.items() if t not in NOT_IN_RENODE}
    assert set(tasks) == set(RULES), sorted(set(tasks) ^ set(RULES))
    if args.fixtures:
        bad = 0
        only = os.environ.get("SCORER_ONLY", "")
        for task, chip in sorted(tasks.items()):
            if only and task not in only.split(","):
                continue
            for want, name in ((True, "pass"), (False, "fail")):
                got, why = score(task, chip, (HERE / "fixtures" / f"{task}-{name}.c").read_text(), args.headers, args.renode)
                mark = "ok " if got is want else "BAD"
                bad += got is not want
                print(f"{mark} {task} {name}: {got} ({why})")
        return 1 if bad else 0
    rows = []
    for path in sorted((args.run / "answers").glob("*.md")):
        stem, _, n = path.stem.rpartition("-")
        task, _, cond = stem.rpartition("-")
        if task not in tasks:
            continue
        got, why = score(task, tasks[task], path.read_text(encoding="utf-8"), args.headers, args.renode)
        rows.append({"task": task, "condition": cond, "run": int(n), "passed": got, "reason": why})
        print(f"{task} {cond} #{n}: {got} ({why})")
    (args.run / "renode.json").write_text(json.dumps(rows, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
