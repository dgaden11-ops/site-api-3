import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import engine as e
import server as s


class Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        for module in (e, s):
            replace = patch.object(module, "DATA", Path(folder.name))
            replace.start()
            cls.addClassCleanup(replace.stop)
        e.ensure_example()
        cls.p = e.read("sample")
        cls.srv = s.ThreadingHTTPServer(("127.0.0.1", 0), s.Handler)
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def call(self, path, method="GET", host=s.HOST):
        req = urllib.request.Request(
            "http://127.0.0.1:" + str(self.srv.server_port) + path,
            method=method,
            headers={"Host": host},
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as r:
            return r.code, r.read()

    def test_services(self):
        r = json.loads(self.call("/api/sample/services")[1])
        self.assertEqual(40, r["count"])
        self.assertEqual(6, len(set(x["category"] for x in r["data"])))

    def test_duration(self):
        for text, n in [("2 ч 25 мин", 145), ("1 ч", 60), ("15 мин", 15)]:
            self.assertEqual(e.duration(text), n)
        with self.assertRaises(ValueError):
            e.duration("цена по запросу")

    def test_search(self):
        self.assertEqual(e.find(self.p["items"], "орига")[0]["minutes"], 15)
        self.assertEqual(e.find(self.p["items"], "категория xyz"), [])

    def test_contacts(self):
        c = json.loads(self.call("/api/sample/contacts")[1])["data"]
        self.assertEqual(c["phone"], "+00000000000")
        self.assertEqual(c["hours"], "Ежедневно с 10 до 18")
        self.assertEqual(c["address"], "Учебная мастерская")
        self.assertEqual(c["booking"], "https://example.org/booking/")
        self.assertIn("/prices/", c["prices"])

    def test_offline_catalog(self):
        with patch.object(e, "infer", side_effect=AssertionError("unexpected LLM")):
            s.change(
                "/create",
                dict(key="sample_web", url=e.BASE, mode="copy", kind="catalog", task="catalog"),
            )
        p = e.read("sample_web")
        self.assertEqual(p["plan"]["kind"], "catalog")
        self.assertEqual(
            [(x["name"], x["category"], e.duration(x["detail"])) for x in p["items"]],
            [(x["name"], x["category"], x["minutes"]) for x in self.p["items"]],
        )
        self.assertTrue(all(x["price"] is None for x in p["items"]))

    def test_build(self):
        if not e.LOCAL.is_file():
            self.skipTest("Нет локального исходника")
        p = e.sample(e.LOCAL.read_text(encoding="utf8"), "test")
        self.assertEqual(self.p["items"], p["items"])
        self.assertEqual(len(p["categories"]), 6)
        self.assertEqual(p["title"], "Демо · мастерские")

    def test_reserved_keys(self):
        for key in ("sample", "watch", "health", "sites"):
            with self.assertRaises(ValueError):
                s.change(
                    "/create",
                    dict(key=key, url=e.BASE, mode="copy", kind="catalog", task="catalog"),
                )

    def test_schema(self):
        self.assertIn("/api/sample/services", json.loads(self.call("/openapi.json")[1])["paths"])

    def test_reject(self):
        self.assertEqual(self.call("/stop", "POST")[0], 403)
        self.assertEqual(self.call("/api/health", host="other.example")[0], 403)
        self.assertEqual(self.call("/api/../items")[0], 404)
        self.assertEqual(self.call("/api/sample/users")[0], 404)

    def test_urls(self):
        for url in [
            "http://example.org",
            "https://example.org:8080",
            "https://@example.org",
            "file:///c:/demo",
            "https://localhost",
            "https://example.org/?key=value",
        ]:
            with self.assertRaises(ValueError):
                e.validate(url)
        with self.assertRaises(ValueError):
            e.fetch("https://127.0.0.1/")

    def test_table(self):
        p = e.generate(
            "<table><tr><th>Title</th><th>N</th></tr><tr><td>Test</td><td>3</td></tr></table>",
            "https://example.org/",
            "test",
            "tab",
            "fixture",
            "table0",
        )
        self.assertEqual(p["items"][0]["fields"]["2_N"], "3")

    def test_failed_update(self):
        with (
            patch.object(s.monitor, "store"),
            patch.object(s, "fetch", return_value="<html><h1>Bad</h1></html>"),
        ):
            with self.assertRaises(ValueError):
                s.change("/refresh", {"key": "sample"})
        self.assertEqual(self.p, e.read("sample"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
