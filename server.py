import json
import secrets
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from lxml.etree import ParserError

import background
import monitor
from engine import (
    DATA,
    LLAMA,
    LOCAL,
    MODEL,
    ROOT,
    ask,
    ensure_example,
    fetch,
    find,
    read,
)

PORT = 8765
HOST = f"127.0.0.1:{PORT}"
TOKEN = secrets.token_urlsafe(24)
writer = threading.Lock()
scheduler = background.Scheduler(writer)


def ids():
    return sorted(p.stem for p in DATA.glob("*.json"))


def spec():
    paths = {}
    for route in (
        ["health", "sites", "watch", "sample/services", "sample/contacts", "sample/categories"]
        + [k + "/items" for k in ids()]
        + [k + "/history" for k in ids()]
    ):
        op = {"summary": route, "responses": {"200": {"description": "JSON"}}}
        if route.endswith(("/services", "/items")):
            op["parameters"] = [
                dict(
                    name="q",
                    **{"in": "query"},
                    schema={"type": "string"},
                    description="Слова названия или раздела",
                )
            ]
        paths["/api/" + route] = {"get": op}
    return {
        "openapi": "3.0.3",
        "info": {"title": "Site API · локальные данные", "version": "3.0.0"},
        "servers": [{"url": "http://" + HOST}],
        "paths": paths,
    }


def public(path, params):
    if path == "/openapi.json":
        return spec()
    if path == "/api/health":
        return {
            "name": "Site API",
            "model_files": MODEL.is_file() and LLAMA.is_file(),
            "version": 3,
            "browser_installed": bool(monitor.br.installed()),
        }
    if path == "/api/watch":
        return scheduler.status()
    if path == "/api/sites":
        return [
            {
                "id": k,
                "title": p["title"],
                "count": len(p["items"]),
                "source": p["source"],
                "plan": p["plan"],
                "processed": p["processed"],
                "url": p["url"],
                "mode": p.get("mode", "http"),
                "rule": p.get("rule_source", "Сохранённое правило"),
                "task": p.get("task", ""),
            }
            for k in ids()
            for p in [read(k)]
        ]
    _, api, key, view = path.split("/")
    if api != "api":
        raise KeyError()
    p = read(key)
    if view == "history":
        return monitor.summary(key)
    if view == "services" and key == "sample":
        view = "items"
    if view not in ["items", "contacts", "categories"] or view not in p:
        raise KeyError()
    data = p[view]
    if view == "items":
        data = find(data, params.get("q", [""])[0][:180])
    return dict(
        site=key,
        source=p["source"],
        processed=p["processed"],
        url=p["url"],
        count=len(data),
        data=data,
    )


def change(path, b):
    if path == "/local-copy":
        return {"html": LOCAL.read_text(encoding="utf8")}
    if path == "/ask":
        if not b.get("question", "").strip():
            raise ValueError("Введите вопрос.")
        return ask(b["question"], read("sample"))
    if path == "/stop":
        scheduler.shutdown(manual=True)
        return {"ok": True}
    if not writer.acquire(False):
        raise ValueError("Дождитесь предыдущей операции.")
    try:
        if path == "/watch":
            return scheduler.configure(b)
        if path == "/receive":
            return scheduler.receive(b["payload"])
        if path in ("/check", "/refresh"):
            return monitor.check(b, fetch)
        if path == "/decide":
            return monitor.decide(b)
        if path == "/create":
            return monitor.build(b, ids())
        raise KeyError()
    finally:
        writer.release()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, v, status=200, mime="application/json"):
        payload = (
            v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, indent=2)
        ).encode()
        self.send_response(status)
        for k, x in [
            ("Content-Type", mime + "; charset=utf-8"),
            ("Content-Length", str(len(payload))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            (
                "Content-Security-Policy",
                "default-src 'self'; script-src 'nonce-"
                + TOKEN
                + "'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            ),
            ("Referrer-Policy", "no-referrer"),
        ]:
            self.send_header(k, x)
        self.end_headers()
        self.wfile.write(payload)

    def valid(self):
        return self.headers.get("Host") == HOST and self.headers.get(
            "Sec-Fetch-Site", "none"
        ) in ("none", "same-origin")

    def do_GET(self):
        if not self.valid():
            return self.send({"error": "Только локально"}, 403)
        u = urlsplit(self.path)
        if u.path == "/receive":
            return self.send(
                (ROOT / "receive.html").read_text(encoding="utf8").replace("@TOKEN@", TOKEN),
                mime="text/html",
            )
        if u.path == "/monitor.js":
            return self.send(
                (ROOT / "monitor.js").read_text(encoding="utf8"), mime="text/javascript"
            )
        if u.path == "/":
            return self.send(
                (ROOT / "index.html").read_text(encoding="utf8").replace("@TOKEN@", TOKEN),
                mime="text/html",
            )
        try:
            self.send(public(u.path, parse_qs(u.query)))
        except (KeyError, ValueError, FileNotFoundError):
            self.send({"error": "Ресурс не найден"}, 404)

    def do_POST(self):
        if (
            not self.valid()
            or self.headers.get("Origin") != "http://" + HOST
            or self.headers.get("X-Local") != TOKEN
        ):
            return self.send({"error": "Откройте панель на этом компьютере."}, 403)
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n < 3500000:
                raise ValueError("Проверьте размер данных.")
            b = json.loads(self.rfile.read(n))
            if not isinstance(b, dict) or not all(isinstance(v, str) for v in b.values()):
                raise ValueError("Нужен объект со строковыми полями.")
            self.send(change(self.path, b))
            if self.path == "/stop":
                threading.Thread(target=self.server.shutdown, daemon=True).start()
        except (ValueError, ParserError) as e:
            self.send({"error": str(e)[:250]}, 422)
        except KeyError:
            self.send({"error": "Проверьте имя ресурса и параметры."}, 404)
        except OSError:
            self.send(
                {
                    "error": "Источник недоступен. Проверьте сеть и путь к файлу. Сохранённые данные не изменены."
                },
                502,
            )
        except Exception as e:
            self.send({"error": "Операция не завершена. " + type(e).__name__}, 500)


def main():
    import urllib.request

    if "--resume" in sys.argv:
        cfg = background.config()
        if cfg["stopped"] or not cfg["jobs"]:
            return
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        if (
            "--open" in sys.argv
            and json.load(
                urllib.request.urlopen("http://" + HOST + "/api/health", timeout=3)
            ).get("name")
            == "Site API"
        ):
            webbrowser.open("http://" + HOST + "/")
            return
        raise
    if sys.stdout:
        print("Site API  http://" + HOST + "/   Ctrl+C to stop", flush=True)
    ensure_example()
    scheduler.start()
    if "--open" in sys.argv:
        webbrowser.open("http://" + HOST + "/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        scheduler.shutdown()
        scheduler.thread.join(timeout=65)
        server.server_close()


if __name__ == "__main__":
    main()
