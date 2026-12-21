"""Temporary: run the weekly checks the way their workflows do."""
import subprocess
import sys

for cmd in ("importers/sources.py --fetch", "importers/st/st_freshness.py", "importers/ti/ti_freshness.py"):
    print("=====", cmd, flush=True)
    code = subprocess.run([sys.executable, *cmd.split()], check=False).returncode
    print("===== exit", code, flush=True)
