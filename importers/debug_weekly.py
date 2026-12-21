"""Temporary: print the new revisions of ES0596 and the RP2040 datasheet."""
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

UA = "mcu-errata-mcp-debug (+https://github.com/BLogic-Microelectronic/mcu-errata-mcp)"
for doc, url in [
    ("ES0596", "https://www.st.com/resource/en/errata_sheet/es0596-stm32h7rxx7sxx-device-errata-stmicroelectronics.pdf"),
    ("RP-008371-DS", "https://pip.raspberrypi.com/documents/RP-008371-DS"),
]:
    data = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=120).read()
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "d.pdf"
        p.write_bytes(data)
        Path(f"/tmp/{doc}.pdf").write_bytes(data)
        text = subprocess.run(["pdftotext", "-layout", str(p), "-"], capture_output=True, text=True).stdout
    Path(f"/tmp/{doc}.txt").write_text(text)
    print(f"===== {doc} {len(data)} bytes")
    lines = text.splitlines()
    if doc == "ES0596":
        i = next(n for n, l in enumerate(lines) if "30-Jan-2026" in l)
        print("\n".join(l for l in lines[i : i + 120] if l.strip()))
    else:
        for n, l in enumerate(lines):
            if re.search(r"\b(Dec(ember)? 2026|2026-12|17/12/2026|Release 1[34]\b)", l):
                print(n, l)
        tail = [n for n, l in enumerate(lines) if re.search(r"^\s*1[34]\s", l)]
        for n in tail[-6:]:
            print("\n".join(lines[n - 2 : n + 25]))
