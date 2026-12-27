"""get_revision_check: C code that reads a chip's silicon revision.

Code is written only for revision maps whose ``id_source.read`` (P25) gives
the address, access width and bit field, copied from a vendor document with
its section, or whose ``id_source.read_bits`` (P30) gives single bits and
each revision's bit pattern. Every other map gets ``status: "no_verified_register"`` and the
place to read the revision from, never a guessed address.

The code is C99 and needs only ``<stdint.h>``, so it compiles freestanding
(``-ffreestanding``); tests/query/test_revision_check.py compiles every map's
code with gcc when gcc is installed.
"""

from __future__ import annotations

import re
from typing import Any

from mcu_errata_mcp.core import ErrataDataset
from mcu_errata_mcp.core.models import ChipInfo, IdEncoding, RevisionMap
from mcu_errata_mcp.core.resolve import resolve_chip, series_note

NO_READ_NOTE = (
    "No code is given: no vendor document read for this chip confirms a register that firmware "
    "can read the revision from. Read the revision from read_from, or from the package marking."
)
SHARED_NOTE = "Revisions {names} read the same value {value}; the value alone cannot tell them apart."


def revision_check(dataset: ErrataDataset, chip: str) -> dict[str, Any]:
    """The answer of the get_revision_check tool for ``chip``."""
    info = resolve_chip(dataset, chip)
    m = info.revision_map
    ids = m.id_source
    out: dict[str, Any] = {
        "chip": {"vendor": info.vendor, "family": info.family, "part_numbers": list(info.part_numbers)},
        "read_from": f"{ids.location}, {ids.field}",
        "revisions": [
            {"name": r.name, "value": r.id_value} for r in m.revisions if r.id_value is not None
        ],
    }
    notes = []
    if (series := series_note(dataset, chip, info)) is not None:
        notes.append(series)
    if ids.notes:
        notes.append(ids.notes)
    for names, value in _shared_values(m):
        notes.append(SHARED_NOTE.format(names=" and ".join(names), value=value))
    if ids.read_bits is not None:
        rb = ids.read_bits
        doc = _document(m, rb.document_id)
        out["status"] = "code"
        out["code"] = c_code(info)
        out["source"] = {
            "document_id": doc.document_id,
            "document_revision": doc.document_revision,
            "section": rb.section,
            "url": doc.url,
        }
        out["bits_source"] = {
            "document_id": m.source.document_id,
            "document_revision": m.source.document_revision,
            "section": rb.bits_section,
            "url": m.source.url,
        }
    elif ids.read is None:
        out["status"] = "no_verified_register"
        out["code"] = None
        notes.insert(0, NO_READ_NOTE)
    else:
        doc = _document(m, ids.read.document_id)
        out["status"] = "code"
        out["code"] = c_code(info)
        out["source"] = {
            "document_id": doc.document_id,
            "document_revision": doc.document_revision,
            "section": ids.read.section,
            "url": doc.url,
        }
    out["notes"] = notes
    return out


def _document(m: RevisionMap, document_id: str):
    if m.read_source is not None and m.read_source.document_id == document_id:
        return m.read_source
    if m.id_value_source is not None and m.id_value_source.document_id == document_id:
        return m.id_value_source
    return m.source


def _shared_values(m: RevisionMap) -> list[tuple[list[str], str]]:
    by_value: dict[int, list[str]] = {}
    shown: dict[int, str] = {}
    for r in m.revisions:
        v = _number(r.id_value)
        if v is not None:
            by_value.setdefault(v, []).append(r.name)
            shown.setdefault(v, str(r.id_value))
    return [(names, shown[v]) for v, names in by_value.items() if len(names) > 1]


def _value(m: RevisionMap, value: str | None) -> int | None:
    """The number code reads for ``value``: a hex or decimal value, or, for a
    Nordic build code letter (``id_encoding: build_code_letter``), its ASCII code,
    which is how FICR INFO.VARIANT stores it."""
    if m.id_encoding is IdEncoding.BUILD_CODE_LETTER and value is not None and re.fullmatch(r"[A-Z]", str(value)):
        return ord(str(value))
    return _number(value)


def _number(value: str | None) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if re.fullmatch(r"0x[0-9A-Fa-f]+", text):
        return int(text, 16)
    if re.fullmatch(r"[0-9]+", text):
        return int(text)
    return None


def _ident(text: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", text.upper()).strip("_")


def c_code(info: ChipInfo) -> str:
    """C99 source that reads the revision value of ``info`` (needs ``id_source.read``
    or ``id_source.read_bits``)."""
    m = info.revision_map
    if m.id_source.read_bits is not None:
        return _c_code_bits(info)
    read = m.id_source.read
    assert read is not None
    doc = _document(m, read.document_id)
    key = "MCU_ERRATA_" + _ident(m.part_numbers[0])
    fn = key.lower() + "_revision"
    ctype = f"uint{read.width}_t"
    mask = (1 << read.bits) - 1
    expr = f"(*(volatile const {ctype} *){key}_REV_ADDR)"
    if read.lsb:
        expr = f"({expr} >> {read.lsb})"
    if read.bits < read.width:
        expr = f"({expr} & 0x{mask:X}UL)"
    hi = read.lsb + read.bits - 1
    parts = ", ".join(m.part_numbers[:4]) + (", ..." if len(m.part_numbers) > 4 else "")
    where = f"section {read.section}" if read.section[:1].isdigit() else read.section
    article = "an" if read.width == 8 else "a"
    lines = [
        f"/* Silicon revision of {parts}, generated by mcu-errata-mcp.",
        f" * {m.id_source.location}, {m.id_source.field}: address 0x{read.address:08X},",
        f" * bits {hi}:{read.lsb} of {article} {read.width}-bit read"
        f" ({doc.document_id} rev {doc.document_revision}, {where}).",
    ]
    if m.id_encoding is IdEncoding.BUILD_CODE_LETTER:
        lines.append(" * The value is the ASCII code of the build code's hardware version letter.")
    for names, value in _shared_values(m):
        lines.append(f" * {' and '.join(names)} both read {value}; check the package marking.")
    lines += [
        " */",
        "#include <stdint.h>",
        "",
        f"#define {key}_REV_ADDR 0x{read.address:08X}UL",
        f"#define {key}_REV_READ() ((uint32_t){expr})",
    ]
    seen: set[str] = set()
    for r in m.revisions:
        v = _value(m, r.id_value)
        name = f"{key}_REV_{_ident(r.name)}"
        if v is None or name in seen:
            continue
        seen.add(name)
        lines.append(f"#define {name} 0x{v:X}UL")
        # P15: other values that also read as this revision get a macro each.
        for other in r.other_id_values:
            ov = _value(m, other)
            oname = f"{name}_{_ident(other)}"
            if ov is not None and oname not in seen:
                seen.add(oname)
                lines.append(f"#define {oname} 0x{ov:X}UL")
    lines += [
        "",
        f"static inline uint32_t {fn}(void)",
        "{",
        f"    return {key}_REV_READ();",
        "}",
        "",
    ]
    return "\n".join(lines)


def _c_code_bits(info: ChipInfo) -> str:
    """C99 for a revision read bit by bit (P30): the bits, most significant first,
    packed into one number; one macro per revision with the pattern it reads."""
    m = info.revision_map
    rb = m.id_source.read_bits
    assert rb is not None
    doc = _document(m, rb.document_id)
    key = "MCU_ERRATA_" + _ident(m.part_numbers[0])
    fn = key.lower() + "_revision"
    parts = ", ".join(m.part_numbers[:4]) + (", ..." if len(m.part_numbers) > 4 else "")
    where = f"section {rb.section}" if rb.section[:1].isdigit() else rb.section
    n = len(rb.bits)
    order = ", ".join(f"{b.register}[{b.bit}]" for b in rb.bits)
    lines = [
        f"/* Silicon revision of {parts}, generated by mcu-errata-mcp.",
        f" * {m.id_source.location}, {m.id_source.field}: {n} bits, most significant first:",
        f" * {order}",
        f" * Bits and values: {m.source.document_id} {m.source.document_revision}, {rb.bits_section}.",
        f" * Register addresses: {doc.document_id} rev {doc.document_revision}, {where}.",
        " * A value with no macro is a revision the source document does not list.",
        " */",
        "#include <stdint.h>",
        "",
    ]
    regs: dict[str, int] = {}
    for b in rb.bits:
        regs.setdefault(b.register, b.address)
    for r in rb.exceptions:
        for c in r.when:
            regs.setdefault(c.register, c.address)
    for reg, addr in regs.items():
        lines.append(f"#define {key}_{_ident(reg)}_ADDR 0x{addr:08X}UL")
    terms = []
    for i, b in enumerate(rb.bits):
        shift = n - 1 - i
        bit = f"((*(volatile const uint32_t *){key}_{_ident(b.register)}_ADDR >> {b.bit}) & 1UL)"
        terms.append(f"({bit} << {shift})" if shift else bit)
    lines.append(f"#define {key}_REV_READ() ((uint32_t)(" + " | \\\n    ".join(terms) + "))")
    names = {r.name for r in m.revisions}
    for name, pattern in rb.values:
        if name in names:
            lines.append(f"#define {key}_REV_{_ident(name)} 0x{int(pattern, 2):X}UL /* bits {pattern} */")
    lines += ["", f"static inline uint32_t {fn}(void)", "{"]
    for r in rb.exceptions:
        edoc = _document(m, r.document_id)
        tests = " &&\n        ".join(
            f"((*(volatile const uint32_t *){key}_{_ident(c.register)}_ADDR >> {c.lsb}) & 0x{(1 << c.bits) - 1:X}UL) == {c.value}UL"
            for c in r.when
        )
        lines += [
            f"    /* {edoc.document_id} {edoc.document_revision}, {r.section}: these fields read as {r.revision}. */",
            f"    if ({tests}) {{",
            f"        return {key}_REV_{_ident(r.revision)};",
            "    }",
        ]
    lines += [f"    return {key}_REV_READ();", "}", ""]
    return "\n".join(lines)
