"""Validate the public fields observed by the browser, without executing any input."""

import json
from html import escape

import engine as e


def page(payload):
    def field(x):
        if not isinstance(x, str) or not x.strip() or len(x) > 350:
            raise ValueError("Пустое или слишком длинное поле.")
        return escape(x.strip(), quote=True)

    try:
        p = json.loads(payload)
        if p["url"] != e.BASE or not 6 <= len(p["groups"]) <= 40:
            raise ValueError("Нужны все разделы демонстрационного каталога.")
        parts = ["<html><body>"]
        seen = set()
        for g in p["groups"]:
            name = field(g["category"])
            if name in seen or not g["items"] or len(g["items"]) > 150:
                raise ValueError("Неполный или повторный раздел.")
            seen.add(name)
            parts.append(
                '<article><h3><a href="'
                + field(g["url"])
                + '">'
                + name
                + '</a></h3><ul class="rates">'
            )
            for title, duration in g["items"]:
                parts.append(
                    "<li><span>"
                    + field(title)
                    + "</span><small>"
                    + field(duration)
                    + "</small></li>"
                )
            parts.append("</ul></article>")
        c = p["contacts"]
        parts.append(
            '<div id="contacts"><h3>'
            + field(c["address"])
            + "</h3><p>"
            + field(c["hours"])
            + "</p></div>"
        )
        parts.append('<a href="tel:' + field(c["phone"]) + '">Телефон</a>')
        parts.append('<a href="' + field(c["booking"]) + '">Записаться онлайн</a>')
        parts.append('<a href="' + field(c["prices"]) + '">Смотреть цены</a></body></html>')
        return "".join(parts)
    except (TypeError, KeyError, IndexError, json.JSONDecodeError) as ex:
        raise ValueError(
            "Неверный формат снимка. Нужны контакты и все разделы с услугами."
        ) from ex
