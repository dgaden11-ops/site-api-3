"""Single writer and an on-disk schedule. Runs without an open panel."""

import json
import logging
import threading
import time
from datetime import datetime, timezone

import engine as e
import monitor as m


def stamp(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


def path():
    return e.DATA / "watch" / "schedule.json"


def config():
    f = path()
    return (
        json.loads(f.read_text(encoding="utf8"))
        if f.exists()
        else {"jobs": {}, "stopped": False}
    )


def persist(v):
    f = path()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(v, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(f)


class Scheduler:
    def __init__(self, writer, clock=time.time):
        self.writer = writer
        self.clock = clock
        self.quit = threading.Event()
        self.wake = threading.Event()
        self.thread = None
        self.active = None

    def start(self):
        with self.writer:
            v = config()
            v["stopped"] = False
            persist(v)
        self.thread = threading.Thread(target=self.loop, daemon=True, name="SiteAPI-monitor")
        self.thread.start()

    def shutdown(self, manual=False):
        self.quit.set()
        self.wake.set()
        if manual:
            with self.writer:
                v = config()
                v["stopped"] = True
                persist(v)

    def status(self):
        v = config()
        for k, j in v["jobs"].items():
            j["next"] = stamp(j["due"])
            j["review"] = bool(m.state(k).get("pending"))
        v.update(
            running=bool(self.thread and self.thread.is_alive() and not self.quit.is_set()),
            active=self.active,
        )
        return v

    def configure(self, b):
        key = b["key"]
        profile = e.read(key)
        v = config()
        if b.get("enabled") == "yes":
            mode = b.get("mode", "http")
            minutes = int(b.get("minutes", "30"))
            if mode not in ("http", "browser", "copy") or minutes not in (
                15,
                30,
                60,
                180,
                360,
                1440,
            ):
                raise ValueError("Недопустимый интервал или источник.")
            if mode == "copy" and profile["url"] != e.BASE:
                raise ValueError("Локальная копия доступна только для примера.")
            old = v["jobs"].get(key, {})
            v["jobs"][key] = {
                **(old if old.get("mode") == mode else {}),
                "minutes": minutes,
                "mode": mode,
                "due": self.clock(),
            }
        elif b.get("enabled") == "no":
            v["jobs"].pop(key, None)
        else:
            raise ValueError("Укажите состояние фоновой проверки.")
        persist(v)
        self.wake.set()
        return self.status()

    def tick(self):
        if self.quit.is_set() or not self.writer.acquire(False):
            return
        try:
            v = config()
            if v["stopped"]:
                return
            for key, j in v["jobs"].items():
                if self.clock() < j["due"] or m.state(key).get("pending"):
                    continue
                self.active = key
                try:
                    row = m.check({"key": key, "mode": j["mode"], "background": "yes"})
                    j.update(last_ok=row["time"], last_ok_mode=j["mode"], fails=0)
                except Exception as ex:
                    j["fails"] = j.get("fails", 0) + 1
                    row = {
                        "time": e.now(),
                        "status": "error",
                        "message": str(ex)[:180]
                        if isinstance(ex, ValueError)
                        else "Источник недоступен. Повтор запланирован.",
                    }
                j.update(
                    last=row["time"],
                    result=row["status"],
                    note=row["message"],
                    due=self.clock() + j["minutes"] * 60,
                )
                persist(v)
                break
        finally:
            self.active = None
            self.writer.release()

    def loop(self):
        while not self.quit.is_set():
            try:
                self.tick()
            except Exception:
                logging.exception("Background check")
            self.wake.wait(3)
            self.wake.clear()

    def receive(self, payload):
        v = config()
        j = v["jobs"].get("sample")
        if v["stopped"] or not j or j["mode"] == "copy":
            raise ValueError("Сетевой мониторинг отключён.")
        if m.state("sample").get("pending"):
            raise ValueError("Уже есть изменения для просмотра.")
        row = m.check({"key": "sample", "mode": "capture", "html": payload, "background": "yes"})
        j.update(
            last_ok=row["time"],
            last_ok_mode="capture",
            last_browser=row["time"],
            browser_result=row["status"],
        )
        persist(v)
        return row
