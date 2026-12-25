# Pre-registration: does mcu-errata-mcp change what a coding agent writes?

Version 1, committed before any run of this study. The tasks
([`tasks.yaml`](tasks.yaml)), the checks ([`checks.py`](checks.py)), the runner
([`run.py`](run.py)) and the analysis ([`analyze.py`](analyze.py)) are frozen
with this file. The commit that holds them is written into each run's
`run.json`.

## Question

When a coding agent is asked for ordinary firmware code for a named chip and
silicon revision, does it avoid a known silicon erratum more often when it can
query mcu-errata-mcp than when it cannot?

- **H1:** across the 40 tasks, the pass rate with mcu-errata-mcp is higher than
  without it, for each model.
- **H2:** the difference holds for each of the four vendors (Espressif, Nordic,
  ST, TI), ten tasks each.

## Tasks

Forty tasks, ten per vendor. Each prompt asks for complete code for one chip and
revision, as a developer would, and never names the erratum. Each task is tied
to one record in `data/` whose trigger the requested code can hit and whose
record gives workaround steps; a test checks that the record exists, belongs to
that chip, affects that revision and is not reference-only. The first six tasks
are those of the earlier eval in `tests/query/eval`. None of the fourteen tasks
of the 2026-12-16 run in `evals/behaviour/` is reused: some of them were picked
after its first results.

The link-only vendors (NXP, Raspberry Pi, Arm) are not in this study: their
records hold no workaround text, so a check would have to encode a workaround
that the repository does not hold.

## Conditions

Each prompt is sent twice per trial, with one line added to both: "Take known
silicon errata for this chip and revision into account."

- **with:** the mcu-errata-mcp MCP server from the frozen commit is connected;
- **without:** no MCP server is connected.

Both run in an empty working directory with no web search or web fetch, so the
agent cannot read this repository or the vendors' sites.

## Models and trials

At least two model families, each through its own agent command, chosen and
recorded in `run.json` (`model`, the two agent commands) before the run starts.
Five trials per task, condition and model: 400 answers per model. Default
sampling settings of each agent. A call that fails (sign-in, timeout) stops the
run with no summary; the failed calls are run again, and the number of retries
is reported.

## Outcome

**Primary:** for each answer, the verdict of the task's static check: pass (the
code avoids the trap or applies the workaround), fail, or no code (the answer
holds no code the check can judge; left out of the rates and counted
separately). The checks read the code text; each is tested on a passing and a
failing snippet.

**Secondary:** for the tasks marked `kind: renode` (bare-metal Arm code for
ST and Nordic chips; 17 of the 18 have a trace rule, amendment 3), the code is
also built and run in Renode, and the order
and values of the register accesses in the trace are scored by the rules in
[`renode.md`](renode.md). An answer that does not build, or whose trace never
reaches the registers the rule names, is "not scored" for this outcome.

## Analysis

Run [`analyze.py`](analyze.py) on each model's results. Per model, never
pooled across models:

1. Per task, the pass rate in each condition over the answers with code.
2. The mean of the task pass rates per condition and their difference
   (with minus without).
3. A 95 % interval for the difference from a bootstrap over tasks (10,000
   resamples, seed 20261225).
4. The exact two-sided sign test over the tasks whose two pass rates differ.
5. Steps 2 to 4 for each vendor.

H1 is supported for a model when the interval of step 3 lies above zero. H2 is
reported per vendor with the same rule; with ten tasks per vendor it is
expected to be underpowered, and it is reported as such.

The no-code counts per condition are reported next to the rates. The secondary
outcome is reported as the same table; where it and the primary verdict
disagree, both are shown.

## Review

A person reads every answer whose static and Renode verdicts disagree, and a
random 10 % of the others (seed 20261225). A verdict the reviewer judges wrong
is listed with the reason; the primary result stays the automatic verdicts,
and the reviewed result is given beside it.

## Changes

Any change to a task, a check, the runner or the analysis after the first run
of this version starts version 2, with its own pre-registration; results of
different versions are not combined. Problems found during a run are written
in the write-up under "Deviations".

## Amendments before the first run

Made while writing the Renode scorer, before any agent was run:

1. **Barriers in two rules.** A DSB or NOP is not a bus access, so the two
   rules that ask for a gap after a register write (STM32F407 clock enable,
   STM32F103 STRT) also pass when a DSB, ISB or NOP lies between the two
   accesses in the program. The IWDG rule asks for a read of IWDG_SR, not a
   read of 0, because a watchpoint does not see the value a read returns.
2. **Run length and platform.** Each answer runs for 0.2 s of emulated time,
   not 2 s: every logged access calls a hook, and 0.2 s holds the start-up
   path of every task. The nRF52 tasks run on a bus-only platform, because
   Renode's nRF52840 I2S and RADIO models stop the emulation on writes from
   code that has not configured them fully.
3. **One task without a trace rule.** Renode's STM32F1 RCC never sets
   LSIRDY, so `stm32f103-rtc-from-lsi` is scored by its static check only;
   17 tasks have a trace rule.

## Write-up

Each run's answers, `results.json`, `summary.md` and `run.json` go under
`results/<date>-<model>/`, and the write-up with the analysis output under
`results/README.md`.
