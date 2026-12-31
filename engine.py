"""Read-only HTML -> declarative local resources. Model output is never executed."""

import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

from lxml import html

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
MODEL = Path(os.getenv("SITE_MODEL", ROOT / "models" / "model.gguf")).expanduser().resolve()
LLAMA = (
    Path(
        os.getenv(
            "SITE_LLAMA",
            ROOT
            / "models"
            / ("llama-completion.exe" if os.name == "nt" else "llama-completion"),
        )
    )
    .expanduser()
    .resolve()
)
LOCAL = ROOT / "examples" / "catalog.html"
BASE = "https://example.org/"
lock = threading.Lock()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean(s):
    return " ".join(s.split())[:350]


def val(node, expr):
    return clean(str(node.xpath("string(" + expr + ")")))


def document(source):
    if not source.strip() or len(source) > 3000000:
        raise ValueError("Нужна HTML-страница размером до 3 МБ.")
    d = html.fromstring(source, parser=html.HTMLParser(no_network=True))
    for a in d.xpath("//script|//style|//noscript|//iframe|//template|//form"):
        a.drop_tree()
    return d


def validate(url):
    u = urlsplit(url)
    h = u.hostname or ""
    if (
        u.scheme != "https"
        or u.port not in (None, 443)
        or u.username is not None
        or u.query
        or u.fragment
        or not re.fullmatch(r"[a-z0-9.-]{1,250}", h)
        or "." not in h
        or "\\" in url
        or "%" in u.netloc
    ):
        raise ValueError("Укажите публичную HTTPS-страницу без параметров, логина и фрагмента.")
    return u


def resource(url, kind="document"):
    u = validate(url)
    # Pin a checked public IPv4 address, retain the DNS name for TLS.
    host = u.hostname
    addresses = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)
    if not addresses or any(
        not ipaddress.ip_address(x[4][0]).is_global or ipaddress.ip_address(x[4][0]).is_multicast
        for x in addresses
    ):
        raise ValueError("Локальные и служебные адреса запрещены.")
    ip = addresses[0][4][0]
    c = http.client.HTTPSConnection(host, timeout=10, context=ssl.create_default_context())
    c._create_connection = lambda addr, timeout, *args: socket.create_connection(
        (ip, 443), timeout
    )
    try:
        c.request(
            "GET",
            quote(u.path or "/", safe="/%-._~"),
            headers={
                "User-Agent": "SiteReader/2.0",
                "Accept": "text/html" if kind == "document" else "*/*",
                "Accept-Encoding": "identity",
            },
        )
        r = c.getresponse()
        allowed = {
            "document": ("text/html", "application/xhtml+xml"),
            "script": ("text/javascript", "application/javascript"),
            "stylesheet": ("text/css",),
            "xhr": ("application/json", "text/plain", "text/html"),
            "fetch": ("application/json", "text/plain", "text/html"),
        }
        if (
            r.status != 200
            or r.headers.get_content_type() not in allowed[kind]
            or "attachment" in r.headers.get("Content-Disposition", "").lower()
        ):
            raise ValueError(
                "Неподдерживаемый ответ сайта. HTTP "
                + str(r.status)
                + ". Для редиректа укажите конечный адрес."
            )
        raw = r.read(3000001)
        if len(raw) > 3000000:
            raise ValueError("Страница больше 3 МБ.")
        return (
            raw,
            r.headers.get("Content-Type"),
            ",".join(r.headers.get_all("Content-Security-Policy", [])),
        )
    finally:
        c.close()


def fetch(url):
    raw, mime, _ = resource(url)
    charset = re.search(r'charset="?([\w.-]+)', mime, re.I)
    return raw.decode(charset[1] if charset else "utf8")


def duration(s):
    m = re.fullmatch(r"(?:(\d+)\s*ч)?\s*(?:(\d+)\s*мин\.?)?", s)
    if not m or not s:
        raise ValueError("Не удалось прочитать время услуги.")
    n = int(m[1] or 0) * 60 + int(m[2] or 0)
    if not 0 < n <= 1440:
        raise ValueError("Проверьте продолжительность.")
    return n


def sample(source, origin):
    d = document(source)
    services = []
    cats = []
    for a in d.xpath(
        '//article[.//ul[contains(concat(" ",normalize-space(@class)," ")," rates ")]]'
    ):
        cat = val(a, ".//h3")
        link = urljoin(BASE, val(a, ".//h3/a/@href"))
        if not cat or not re.fullmatch(r"https://example\.org/[a-z-]+/", link):
            raise ValueError("Изменилась ссылка раздела.")
        cats.append({"name": cat, "url": link})
        for li in a.xpath(
            './/ul[contains(concat(" ",normalize-space(@class)," ")," rates ")]/li'
        ):
            name, t = val(li, "./span"), val(li, "./small")
            if not name:
                raise ValueError("Пустая услуга.")
            services.append(
                dict(category=cat, name=name, minutes=duration(t), duration=t, url=link)
            )
    tel = val(d, '//a[starts-with(@href,"tel:")]/@href').removeprefix("tel:")
    address = val(d, '//*[@id="contacts"]//h3')
    hours = val(d, '//*[@id="contacts"]//*[starts-with(normalize-space(text()),"Ежедневно")]')

    def link(text):
        href = val(d, '//a[contains(normalize-space(.),"' + text + '")]/@href')
        if not re.fullmatch(r"https://example\.org/(?:booking|prices)/", href):
            raise ValueError("Проверьте ссылки записи.")
        return href

    if not (
        address
        and hours
        and re.fullmatch(r"\+0{11}", tel)
        and len(cats) >= 6
        and len(services) >= 30
        and len({(s["category"], s["name"]) for s in services}) == len(services)
    ):
        raise ValueError("Структура сайта изменилась. Предыдущие данные сохранены.")
    return dict(
        id="sample",
        url=BASE,
        title=val(d, "//title"),
        source=origin,
        processed=now(),
        plan={"kind": "rates", "fields": ["category", "name", "duration", "minutes", "url"]},
        categories=cats,
        contacts=dict(
            phone=tel,
            address=address,
            hours=hours,
            booking=link("Записаться онлайн"),
            prices=link("Смотреть цены"),
        ),
        items=services,
    )


def save(obj):
    if not re.fullmatch("[a-z][a-z0-9_-]{0,40}", obj["id"]):
        raise ValueError("Имя ресурса недопустимо.")
    path = DATA / (obj["id"] + ".json")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)


def read(key):
    if not re.fullmatch("[a-z][a-z0-9_-]{0,40}", key):
        raise KeyError(key)
    return json.loads((DATA / (key + ".json")).read_text(encoding="utf8"))


def infer(instruction, options):
    if not (LLAMA.is_file() and MODEL.is_file()):
        raise ValueError("Нет локальной модели или llama.cpp.")
    if not lock.acquire(False):
        raise ValueError("Модель занята, повторите через минуту.")
    try:
        grammar = "root ::= " + " | ".join(json.dumps(x) for x in options)
        p = (
            "<|im_start|>system\nВыбери один код из списка. Выведи только код.<|im_end|>\n<|im_start|>user\n"
            + instruction.replace("<", "").replace(">", "")
            + "<|im_end|>\n<|im_start|>assistant\n"
        )
        r = subprocess.run(
            [
                str(LLAMA),
                "-m",
                str(MODEL),
                "-t",
                "3",
                "-c",
                "2048",
                "-n",
                "12",
                "--temp",
                "0",
                "--no-warmup",
                "--no-display-prompt",
                "--simple-io",
                "-no-cnv",
                "--grammar",
                grammar,
                "-p",
                p,
            ],
            cwd=LLAMA.parent,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=150,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = r.stdout.decode("utf8", "replace").split("[end of text]")[0].strip()
        if r.returncode or out not in options:
            raise ValueError("Не удалось получить корректный ответ Qwen.")
        return out
    finally:
        lock.release()


def candidates(d, url):
    choices = {}

    def add(kind, rows):
        rows = [r for r in rows if r.get("name")]
        if rows:
            choices[kind] = rows[:500]

    for i, t in enumerate(d.xpath("//table")[:5]):
        hdr = [clean(x.text_content()) for x in t.xpath(".//tr[1]/th")][:12]
        headers = [f"{j + 1}_{v}" for j, v in enumerate(hdr)]
        rows = []
        for tr in t.xpath(".//tr[td]")[:500]:
            cells = [clean(x.text_content()) for x in tr.xpath("./td")[:12]]
            if cells:
                rows.append(
                    {
                        "name": cells[0],
                        "fields": dict(
                            zip(headers or [str(j + 1) for j in range(len(cells))], cells)
                        ),
                    }
                )
        add("table" + str(i), rows)
    add(
        "catalog",
        [
            dict(
                name=val(li, "./span"),
                category=val(li, "ancestor::article[1]//h3"),
                detail=val(li, "./small"),
                price=val(li, "./strong") or None,
            )
            for li in d.xpath("//li[span and (small or strong)]")[:500]
        ],
    )
    add(
        "cards",
        [
            dict(name=val(a, ".//*[self::h2 or self::h3 or self::h4]"), detail=val(a, ".//p"))
            for a in d.xpath("//article")[:500]
        ],
    )
    add(
        "lists",
        [
            dict(name=clean(x.text_content()))
            for x in d.xpath("//main//li|//body[not(.//main)]//li")[:500]
        ],
    )
    add(
        "headings", [dict(name=clean(x.text_content())) for x in d.xpath("//h1|//h2|//h3")[:500]]
    )
    return choices


def generate(source, url, task, key, origin, kind=None):
    validate(url)
    if key == "sample":
        raise ValueError("Имя sample зарезервировано для примера.")
    d = document(source)
    choices = candidates(d, url)
    if not choices:
        raise ValueError("Нет таблиц, списков, карточек или заголовков в исходном HTML.")
    if not kind:
        info = "\n".join(f"{k} ({len(v)}): " + str(v[0])[:110] for k, v in choices.items())
        kind = infer(
            "Для локального API выбери наиболее подходящий набор записей. Задание: "
            + task[:220]
            + "\nКоды, количество строк и пример данных:\n"
            + info,
            list(choices),
        )
    if kind not in choices:
        raise ValueError("Структура изменилась, пересоздайте ресурс с другим именем.")
    return dict(
        id=key,
        title=val(d, "//title") or url,
        url=url,
        source=origin,
        processed=now(),
        task=task[:220],
        plan=dict(kind=kind, fields=list(choices[kind][0])),
        items=choices[kind],
    )


def norm(s):
    return s.lower().replace("ё", "е")


def find(items, q):
    words = re.findall(r"[а-яa-z0-9]+", norm(q))
    return [
        x
        for x in items
        if all(
            w in norm(str(x.get("name", "")) + " " + str(x.get("category", ""))) for w in words
        )
    ]


def ask(q, profile):
    c = profile["contacts"]
    routes = {
        "A": "адрес, телефон или режим работы",
        "B": "цена, стоимость в рублях",
        "C": "запись, свободное окно, расписание",
        "D": "услуги, список или длительность в минутах",
        "E": "другая тема",
    }
    code = infer(
        "Определи тему вопроса. "
        + ", ".join(k + " = " + v for k, v in routes.items())
        + "\nВопрос: "
        + q[:250],
        list(routes),
    )
    result = {
        "model": "Qwen3 4B · llama.cpp",
        "intent": routes[code],
        "source": profile["source"],
        "url": profile["url"],
    }
    if code == "A":
        result.update(answer=" · ".join([c["address"], c["hours"], c["phone"]]))
    elif code == "B":
        result.update(answer="В демонстрационном каталоге нет цен.", url=c["prices"])
    elif code == "C":
        result.update(
            answer="Это вымышленный пример. Бронирование недоступно.", url=c["booking"]
        )
    elif code == "D":
        words = [
            w
            for w in re.findall("[а-яa-z]+", norm(q))
            if len(w) >= 4
            and w
            not in "сколько занимает времени длится минут покажи список какие услуги мастерской длительность время примера стоит занимает занимает продолжается есть".split()
        ]

        def score(s):
            name = norm(s["name"])
            category = norm(s["category"])
            return sum(
                4 if w in name else 3 if w[:4] in name else 1 if w[:4] in category else 0
                for w in words
            )

        best = max(map(score, profile["items"]))
        rows = [s for s in profile["items"] if score(s) == best] if best or not words else []
        result.update(
            answer=f"Совпадений в каталоге — {len(rows)}."
            if rows
            else "Точного совпадения нет. Проверьте каталог.",
            items=rows,
        )
    else:
        result.update(answer="Могу показать услуги, контакты и ссылки на запись или прайс.")
    return result


def example():
    profile = sample(LOCAL.read_text(encoding="utf8"), "Демонстрационный HTML")
    profile["mode"] = "copy"
    return profile


def ensure_example():
    if not (DATA / "sample.json").exists():
        save(example())
