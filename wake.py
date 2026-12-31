"""Resume an enabled schedule after a login or unexpected server exit."""

import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from background import config
from engine import ROOT


def status():
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        "http://127.0.0.1:8765/api/watch", timeout=3
    ) as r:
        return json.load(r)


def main():
    c = config()
    if c["stopped"] or not c["jobs"]:
        print("DISABLED")
        return
    try:
        v = status()
    except OSError:
        exe = Path(sys.executable).with_name("pythonw.exe")
        subprocess.Popen(
            [
                str(exe) if exe.is_file() else sys.executable,
                "-X",
                "utf8",
                str(ROOT / "server.py"),
                "--resume",
            ],
            cwd=ROOT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for _ in range(10):
            time.sleep(1)
            try:
                v = status()
                break
            except OSError:
                pass
        else:
            raise RuntimeError("Local Site API is not responding.")
    j = v["jobs"].get("sample")
    if not j or v["stopped"] or j["mode"] == "copy":
        print("DISABLED")
    elif j["review"]:
        print("PENDING")
    elif not v["running"]:
        print("SERVER_ERROR")
    else:
        print("READY")


if __name__ == "__main__":
    main()
