"""MSP430 errata whose text differs between sheets.

The MSP430 importer wrote one text per erratum and reused it on every sheet
that lists it. The 2026-12-18 sample check found that the sheets do not all
agree. Every sheet's section was read in CI with
``importers/ti/section_variants.py`` and the records were set to their own
sheet; these tests keep them there.

- CPU22: all 342 sheets give only a compiler table (TI compiler v4.0.x or
  later with --silicon_errata=CPU22, MSP430-GCC 4.9 build 167 or later, IAR
  not affected); none tells the reader to avoid @PC in assembly.
- PMM11: 34 sheets (the same 34 as for PMM12) give DCO thresholds of 5, 7.5, 10 and 12.5 MHz, the others
  4, 7, 11 and 14 MHz. All give 32, 48, 80 or 100 wait cycles.
- PMM12: 34 sheets give 32, 48, 64 or 80 wait cycles, the others 32, 48, 80
  or 100.

A second pass compared every erratum carried by 20 or more MSP430 sheets with
each sheet (``importers/ti/shared_text_audit.py``) and found five more:

- USB11: 22 sheets cite SLAU319 chapter 1.3.1.3, the other 13 chapter 1.3.3.
- SYS14: 15 sheets (MSP430F5304 to F5510) give only the 0x0900/0x0908
  sequence, with no revision E or F split and no writes to 0x0206 to 0x0266.
- RTC6: the MSP430F5418, F5419, F5435, F5436, F5437 and F5438 sheets give BCD steps of
  +12/-4 ppm and binary up-calibration steps of +6 ppm, and scale the
  calibration value by 1/3, 1/2 and 1/1.5; the others give +8/-4 ppm in BCD
  mode only and half the value.
- ADC27: the same four sheets set only ADC12REFON and ADC12REFOUT (no REFMSTR
  or REFCTL0) and give no size or cause for the non-linearity.
- PMM31: 26 MSP430FR58xx/59xx/68xx/69xx sheets add ESI as an SMCLK requester
  and the ESI internal clock as another clock.

A 2026-12-26 check read USCI45 in the 14 sheets whose records said the SPI
clock stretching needs ACLK as the module clock:

- USCI45: only the six MSP430FR231x/FR235x/FR215x sheets (SLAZ678, SLAZ679,
  SLAZ695, SLAZ696, SLAZ722, SLAZ723) limit it to UCxCLK = ACLK; the others,
  SLAZ550 to SLAZ552 and SLAZ660 to SLAZ664 included, say only that UCxCLK
  is asynchronous to MCLK.
- USCI45: the MSP430FR6043, FR60431, FR6041, FR5043, FR50431 and FR5041
  sheets (SLAZ715, SLAZ728 to SLAZ732) carry a later TI text that adds that
  one byte of data can sometimes be missing; the others say no data is lost.
"""

from __future__ import annotations

import pytest

from mcu_errata_mcp.core import load_dataset

_F5_LOW = (
    "SLAZ274 SLAZ275 SLAZ315 SLAZ316 SLAZ317 SLAZ318 SLAZ319 SLAZ320 SLAZ321 SLAZ322 SLAZ323 "
    "SLAZ326 SLAZ327 SLAZ328 SLAZ329 SLAZ330 SLAZ331 SLAZ332 SLAZ333 SLAZ334 "
    "SLAZ335 SLAZ336 SLAZ337 SLAZ446 SLAZ447 SLAZ490 SLAZ491 SLAZ492 SLAZ493 "
    "SLAZ494 SLAZ495 SLAZ496"
).split()
# The same 34 sheets give the lower PMM11 thresholds and PMM12 cycle counts.
LOW = set(_F5_LOW) | {"SLAZ324", "SLAZ325"}


def _records(ref: str):
    return [r for r in load_dataset().records if r.vendor == "ti" and r.vendor_ref == ref]


def _text(r) -> str:
    w = r.workaround
    return " ".join([r.description_summary, *r.trigger_conditions, w.summary or "", *(w.steps or [])])


def test_cpu22_steps_follow_the_compiler_table():
    records = _records("CPU22")
    assert len(records) == 342  # includes SLAZ065R (MSP430L092)
    for r in records:
        steps = " ".join(r.workaround.steps)
        assert "@PC" not in steps, r.id
        assert "--silicon_errata=CPU22" in steps and "4.9 build 167" in steps, r.id


@pytest.mark.parametrize(
    ("ref", "low", "low_text", "high_text"),
    [
        ("PMM11", LOW, "5, 7.5, 10 or 12.5 MHz", "4, 7, 11 or 14 MHz"),
        ("PMM12", LOW, "32, 48, 64 or 80 cycles", "32, 48, 80 or 100 cycles"),
    ],
)
def test_pmm_values_follow_each_sheet(ref, low, low_text, high_text):
    records = _records(ref)
    assert len(records) == 199
    assert low <= {r.source.document_id for r in records}
    for r in records:
        text = _text(r)
        want, other = (low_text, high_text) if r.source.document_id in low else (high_text, low_text)
        assert want in text and other not in text, r.id


USB11_131 = set(['SLAZ315', 'SLAZ316', 'SLAZ317', 'SLAZ318', 'SLAZ319', 'SLAZ320', 'SLAZ321', 'SLAZ322', 'SLAZ323', 'SLAZ328', 'SLAZ329', 'SLAZ330', 'SLAZ331', 'SLAZ332', 'SLAZ333', 'SLAZ334', 'SLAZ335', 'SLAZ336', 'SLAZ337', 'SLAZ490', 'SLAZ493', 'SLAZ494'])
SYS14_SHORT = set(['SLAZ264', 'SLAZ265', 'SLAZ266', 'SLAZ267', 'SLAZ291', 'SLAZ292', 'SLAZ293', 'SLAZ294', 'SLAZ295', 'SLAZ296', 'SLAZ297', 'SLAZ298', 'SLAZ299', 'SLAZ300', 'SLAZ301'])
F54_NON_A = {"SLAZ279", "SLAZ281", "SLAZ283", "SLAZ285", "SLAZ287", "SLAZ289"}
USCI45_BYTE_MISSING = {"SLAZ715", "SLAZ728", "SLAZ729", "SLAZ730", "SLAZ731", "SLAZ732"}
USCI45_ACLK = {"SLAZ678", "SLAZ679", "SLAZ695", "SLAZ696", "SLAZ722", "SLAZ723"}
PMM31_ESI = set(['SLAZ517', 'SLAZ518', 'SLAZ519', 'SLAZ521', 'SLAZ522', 'SLAZ523', 'SLAZ524', 'SLAZ525', 'SLAZ527', 'SLAZ528', 'SLAZ529', 'SLAZ531', 'SLAZ611', 'SLAZ612', 'SLAZ613', 'SLAZ614', 'SLAZ615', 'SLAZ616', 'SLAZ617', 'SLAZ618', 'SLAZ619', 'SLAZ620', 'SLAZ621', 'SLAZ622', 'SLAZ623', 'SLAZ624'])


def test_usb11_chapter_follows_each_sheet():
    records = _records("USB11")
    assert USB11_131 <= {r.source.document_id for r in records}
    for r in records:
        want = "1.3.1.3" if r.source.document_id in USB11_131 else "section 1.3.3"
        assert want in _text(r), r.id


def test_sys14_init_code_follows_each_sheet():
    records = _records("SYS14")
    assert SYS14_SHORT <= {r.source.document_id for r in records}
    for r in records:
        text = _text(r)
        if r.source.document_id in SYS14_SHORT:
            assert "0x0206" not in text and "0x0800 to 0x0908" in text, r.id
        else:
            assert "0x0206" in text, r.id


def test_rtc6_and_adc27_on_the_f54xx_non_a_sheets():
    for r in _records("RTC6"):
        text = _text(r)
        if r.source.document_id in F54_NON_A:
            assert "+12 ppm" in text and "1/3" in text and "half" not in text, r.id
        else:
            assert "+12 ppm" not in text, r.id
    for r in _records("ADC27"):
        text = _text(r)
        assert ("REFCTL0" in text) != (r.source.document_id in F54_NON_A), r.id


def test_pmm31_names_esi_where_the_sheet_does():
    records = _records("PMM31")
    assert PMM31_ESI <= {r.source.document_id for r in records}
    for r in records:
        assert ("ESI" in _text(r)) == (r.source.document_id in PMM31_ESI), r.id


def test_usci45_names_aclk_only_where_the_sheet_does():
    records = _records("USCI45")
    assert len(records) == 103
    assert USCI45_ACLK <= {r.source.document_id for r in records}
    for r in records:
        text = _text(r) + " " + r.title
        assert "asynchronous to MCLK" in text, r.id
        assert ("ACLK" in text) == (r.source.document_id in USCI45_ACLK), r.id


def test_usci45_says_a_byte_can_be_missing_only_where_the_sheet_does():
    records = _records("USCI45")
    assert USCI45_BYTE_MISSING <= {r.source.document_id for r in records}
    for r in records:
        missing = r.source.document_id in USCI45_BYTE_MISSING
        assert ("missing" in r.description_summary) == missing, r.id
        assert ("without data loss" in r.description_summary) != missing, r.id
