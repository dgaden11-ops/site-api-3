import tempfile
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch

import engine as e
import monitor as m

url = "https://example.org/"
page = "<main><article><h2>Уход</h2><p>30 мин</p></article><article><h2>Кудри</h2><p>1 ч</p></article></main>"


class Versions(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        k = patch.object(e, "DATA", Path(self.temp.name))
        k.start()
        self.addCleanup(k.stop)
        self.p = e.generate(page, url, "найти карточки", "demo", "test", "cards")
        e.save(self.p)

    def check(self, html=page):
        return m.check(dict(key="demo", mode="paste", html=html))

    def decide(self, action, id=None):
        return m.decide(dict(key="demo", action=action, id=id))

    def test_rule(self):
        with patch.object(e, "infer", side_effect=AssertionError("model not needed")):
            r = m.build(
                dict(key="duplicate", mode="paste", html=page, url=url, task="Найти карточки"),
                ["demo"],
            )
        self.assertEqual(r["rule"], "Память · demo")

    def test_fresh(self):
        with patch.object(e, "infer", return_value="cards") as model:
            m.build(
                dict(
                    key="other",
                    mode="paste",
                    html=page,
                    url="https://example.com/",
                    task="Найти карточки",
                ),
                ["demo"],
            )
            model.assert_called_once()

    def test_accept_undo(self):
        self.assertEqual(self.check(page.replace("30 мин", "35 мин"))["status"], "review")
        pending = m.summary("demo")["pending"]
        self.assertEqual(pending["delta"]["changed"], 1)
        self.assertEqual(e.read("demo"), self.p)
        self.decide("accept", pending["id"])
        self.assertEqual(e.read("demo")["items"][0]["detail"], "35 мин")
        self.decide("undo")
        self.assertEqual(e.read("demo"), self.p)

    def test_stale(self):
        self.check(page.replace("30 мин", "45 мин"))
        id = m.summary("demo")["pending"]["id"]
        self.check(page.replace("30 мин", "50 мин"))
        with self.assertRaises(ValueError):
            self.decide("accept", id)

    def test_reject(self):
        self.check(page.replace("Кудри", "Укладка"))
        p = m.summary("demo")["pending"]
        self.assertEqual(p["delta"]["added"], 1)
        self.assertEqual(p["delta"]["removed"], 1)
        self.decide("reject", p["id"])
        self.assertEqual(self.p, e.read("demo"))

    def test_failure(self):
        with self.assertRaises(ValueError):
            self.check("<h1>Ошибка</h1>")
        self.assertEqual(m.summary("demo")["events"][0]["status"], "error")
        self.assertEqual(self.p, e.read("demo"))

    def test_loss(self):
        with self.assertRaises(ValueError):
            self.check(page.split("</article>")[0] + "</article></main>")
        self.assertEqual(self.p, e.read("demo"))

    def test_nochange(self):
        self.assertEqual(self.check()["status"], "ok")
        self.assertEqual(self.p, e.read("demo"))

    def test_browser(self):
        with patch.object(m.br, "render", return_value=(page, dict(skipped=0))):
            self.assertEqual(m.check(dict(key="demo", mode="browser"))["status"], "ok")

    def test_contacts(self):
        self.assertEqual(m.diff(dict(self.p, contacts={"a": 1}), self.p)["total"], 1)

    def test_memory_bounds(self):
        for _ in range(22):
            self.check()
        self.assertEqual(len(m.summary("demo")["events"]), 20)

    def test_duplicate_rows(self):
        a = dict(items=[dict(name="x"), dict(name="x")])
        self.assertEqual(m.diff(a, dict(items=a["items"][:1]))["removed"], 1)

    def test_sample(self):
        if not e.LOCAL.is_file():
            self.skipTest("no local copy")
        original = e.sample(e.LOCAL.read_text(encoding="utf8"), "test")
        e.save(original)
        self.assertEqual(m.check({"key": "sample", "mode": "copy"})["status"], "ok")
        change = e.LOCAL.read_text(encoding="utf8").replace(
            "15 мин</small>", "16 мин</small>", 1
        )
        self.assertEqual(
            m.check(dict(key="sample", mode="paste", html=change))["status"], "review"
        )
        self.assertEqual(m.summary("sample")["pending"]["delta"]["changed"], 1)
        self.assertEqual(e.read("sample"), original)


if __name__ == "__main__":
    main(verbosity=2)
