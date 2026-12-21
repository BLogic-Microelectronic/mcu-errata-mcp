"""Temporary: run the ST and TI weekly checks on the documents that failed."""
import subprocess
import sys

st = "ES0005 ES0189 ES0204 ES0230 ES0231 ES0232 ES0246 ES0258 ES0260 ES0261 ES0284 ES0290 ES0297 ES0360 ES0596"
for cmd in (["importers/st/st_freshness.py"], ["importers/ti/ti_freshness.py"]):
    print("=====", cmd, flush=True)
    subprocess.run([sys.executable, *cmd], check=False)
print("st docs of interest:", st)
