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
        i = max(n for n, l in enumerate(lines) if "Revision history" in l)
        print("\n".join(lines[i : i + 90]))
    else:
        for n, l in enumerate(lines):
            if re.search(r"Release \d+|build-date|Build date", l, re.I) and n < 400:
                print(n, l)
        hits = [n for n, l in enumerate(lines) if re.search(r"Change log|Changelog|Documentation release history", l, re.I)]
        if hits:
            i = hits[-1]
            print("\n".join(lines[i : i + 120]))
