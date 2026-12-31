import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import engine as e
import monitor as m
from background import Scheduler, config


class TestBackground(unittest.TestCase):
    def setUp(self):
        self.p = e.example()
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        data = patch.object(e, "DATA", Path(d.name))
        data.start()
        self.addCleanup(data.stop)
        self.v = 1700000000
        self.s = Scheduler(threading.Lock(), lambda: self.v)
        e.save(self.p)
        self.b = dict(key="sample", minutes="30", mode="http", enabled="yes")
        self.s.configure(self.b)

    def sample(self):
        return dict(
            url=e.BASE,
            contacts=self.p["contacts"],
            groups=[
                dict(
                    category=c["name"],
                    url=c["url"],
                    items=[
                        [i["name"], i["duration"]]
                        for i in self.p["items"]
                        if i["category"] == c["name"]
                    ],
                )
                for c in self.p["categories"]
            ],
        )

    def test_input(self):
        row = self.s.receive(json.dumps(self.sample()))
        self.assertEqual(row["status"], "ok")
        self.assertEqual(config()["jobs"]["sample"]["last_ok_mode"], "capture")
        self.assertEqual(e.read("sample"), self.p)

    def test_malformed(self):
        for bad in ["{}", "bad", '{"url":"https://example.org"}']:
            with self.assertRaises(ValueError):
                self.s.receive(bad)
        self.assertEqual(e.read("sample"), self.p)

    def test_change_pauses(self):
        x = self.sample()
        x["groups"][0]["items"][0][1] = "55 мин"
        self.assertEqual(self.s.receive(json.dumps(x))["status"], "review")
        with patch.object(m, "check") as mock:
            self.s.tick()
            mock.assert_not_called()
        self.assertTrue(self.s.status()["jobs"]["sample"]["review"])
        self.assertEqual(e.read("sample"), self.p)

    def test_retries(self):
        with patch.object(m, "check", side_effect=ValueError("offline")) as mock:
            self.s.tick()
            self.s.tick()
            self.assertEqual(mock.call_count, 1)
            self.v += 1801
            Scheduler(threading.Lock(), lambda: self.v).tick()
            self.assertEqual(mock.call_count, 2)
            self.assertEqual(config()["jobs"]["sample"]["fails"], 2)

    def test_off(self):
        self.s.configure(dict(self.b, enabled="no"))
        with self.assertRaises(ValueError):
            self.s.receive(json.dumps(self.sample()))
        self.assertFalse(config()["jobs"])

    def test_bad_schedule(self):
        for v in [dict(minutes="0"), dict(minutes="-5"), dict(mode="paste")]:
            with self.assertRaises(ValueError):
                self.s.configure({**self.b, **v})

    def test_busy(self):
        with self.s.writer, patch.object(m, "check") as mock:
            self.s.tick()
            mock.assert_not_called()

    def test_no_panel(self):
        if not e.LOCAL.is_file():
            self.skipTest("No local HTML")
        self.s.configure(dict(self.b, mode="copy"))
        self.s.start()
        try:
            for _ in range(50):
                if config()["jobs"]["sample"].get("result"):
                    break
                time.sleep(0.1)
            self.assertEqual(config()["jobs"]["sample"]["result"], "ok")
            self.assertTrue(m.state("sample")["events"][0]["background"])
        finally:
            self.s.shutdown(True)
            self.s.thread.join(5)
        self.assertTrue(config()["stopped"])

    def test_guard(self):
        x = self.sample()
        x["contacts"]["booking"] = "https://fake.example/"
        with self.assertRaises(ValueError):
            self.s.receive(json.dumps(x))


if __name__ == "__main__":
    unittest.main()
