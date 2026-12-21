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
        for sec in ("2.2.5", "2.2.7", "2.2.8", "2.2.9", "2.4.9"):
            starts = [n for n, l in enumerate(lines) if re.match(rf"^\s*{re.escape(sec)}\s+\S", l) and "...." not in l]
            n = starts[-1]
            end = next((k for k in range(n + 1, len(lines)) if re.match(r"^\s*2\.\d+(\.\d+)?\s+\S", lines[k]) and "...." not in lines[k]), n + 60)
            print(f"--- {sec}")
            print("\n".join(l for l in lines[n:end] if l.strip()))
        t = [n for n, l in enumerate(lines) if "Table 3" in l and "Summary" in l]
        print("--- Table 3 rows 2.2.5-2.2.9, 2.4.9")
        for l in lines:
            if re.search(r"^\s*(System|XSPI)?\s*2\.(2\.[5-9]|4\.9)\b", l) or re.search(r"\b2\.(2\.[5-9]|4\.9)\s{2,}", l):
                print(l)
    else:
        i = max(n for n, l in enumerate(lines) if l.strip().startswith("D.1. 17 December 2026"))
        print("\n".join(l for l in lines[i : i + 80] if l.strip()))
