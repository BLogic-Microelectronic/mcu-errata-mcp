"""Temporary: print SLAZ763's current revision for a person to read."""
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path

UA = "mcu-errata-mcp-debug (+https://github.com/BLogic-Microelectronic/mcu-errata-mcp)"
data = urllib.request.urlopen(urllib.request.Request("https://www.ti.com/lit/pdf/SLAZ763", headers={"User-Agent": UA}), timeout=120).read()
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp) / "d.pdf"
    p.write_bytes(data)
    text = subprocess.run(["pdftotext", "-layout", str(p), "-"], capture_output=True, text=True).stdout
print("bytes", len(data))
print("\n".join(l for l in text.splitlines() if l.strip()))
