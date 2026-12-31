import base64
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

from engine import ROOT, resource, validate

BROWSERS = [
    Path(os.getenv("ProgramFiles(x86)", "C:/Program Files (x86)"))
    / "Microsoft/Edge/Application/msedge.exe",
    Path(os.getenv("ProgramFiles", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe",
]


def installed():
    return next((str(x) for x in BROWSERS if x.is_file()), None)


def render(url, loader=resource):
    host = validate(url).hostname
    exe = installed()
    if not exe:
        raise ValueError("Нужен установленный Edge или Chrome.")
    env = os.environ.copy()
    node = shutil.which("node")
    if not node:
        raise ValueError("Не найден Node.js.")
    # Preflight the main document, then let the isolated browser request dependent files.
    main = loader(url, "document")
    p = subprocess.Popen(
        [node, str(ROOT / "render.cjs")],
        cwd=ROOT,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    timer = threading.Timer(55, lambda: p.kill() if p.poll() is None else None)
    timer.start()

    def reply(msg):
        p.stdin.write((json.dumps(msg) + "\n").encode())
        p.stdin.flush()

    stats = {"loaded": 0, "skipped": 0}
    total = 0
    try:
        reply({"start": True, "url": url, "exe": exe})
        for line in p.stdout:
            msg = json.loads(line)
            if "html" in msg:
                return msg["html"], stats
            if "error" in msg:
                raise ValueError(
                    "Браузер не завершил загрузку. " + msg["error"].splitlines()[0][:150]
                )
            ans = {"id": msg["id"]}
            try:
                target = msg["url"]
                if validate(target).hostname != host or msg["id"] > 32:
                    raise ValueError()
                raw, mime, csp = (
                    main if msg["type"] == "document" else loader(target, msg["type"])
                )
                total += len(raw)
                if total > 8000000:
                    raise ValueError()
                ans.update(body=base64.b64encode(raw).decode(), mime=mime, csp=csp)
                stats["loaded"] += 1
            except (OSError, ValueError):
                stats["skipped"] += 1
            reply(ans)
        raise ValueError(
            "Браузер недоступен. Проверьте Node.js, Playwright и разрешения запуска."
        )
    finally:
        timer.cancel()
        try:
            p.stdin.close()
        except OSError:
            pass
        p.stdout.close()
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
