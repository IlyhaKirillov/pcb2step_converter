# -*- coding: utf-8 -*-
"""
Markdown в блоках «Текст» и «Плашка» раздела «Отчёты» (v2.4): разбор в абзацы и фрагменты.
Одним разбором пользуются и Word (report.py), и предпросмотр в окне (report_view.py).

Поддерживается то же, что в Obsidian (без таблиц и картинок):
  абзацы       каждая строка — отдельный абзац (как было до v2.4), пустые строки пропускаются;
  заголовки    # Заголовок, ## Заголовок, ### Заголовок;
  списки       - пункт, * пункт, 1. пункт; отступ 2 пробела — вложенный; - [ ] / - [x] — флажок;
  цитата       > текст;   линия  ---
  в строке     **жирный**, *курсив*, ***жирный курсив***, <u>подчёркнутый</u>, ~~зачёркнутый~~,
               ==выделенный==, `код`, [текст](адрес), голые адреса http(s)://…;  \\* — просто звёздочка.

Абзац: {"kind": "p" | "h" | "li" | "quote" | "hr", "level": 1..3 (заголовок) или вложенность списка,
        "mark": "•" / "1." / "☐" / "☑" (у пункта списка), "runs": [(текст, формат)]}.
Формат фрагмента — словарь: b, i, u, s, mark, code (True) и link (адрес).
"""

import re

# символы на время разбора вместо экранированных \*, \_ …: в тексте их не бывает (Private Use Area)
_ESC_BASE = 0xE000
_ESCAPABLE = "\\`*_{}[]()#+-.!~=<>|"

# фрагменты в строке, по приоритету (при равном начале берётся первый в списке)
_INLINE = [
    ("code", re.compile(r"`([^`]+)`")),
    ("link", re.compile(r"\[([^\]]+)\]\(\s*([^)\s]+)\s*\)")),
    ("bi", re.compile(r"\*\*\*(?=\S)(.+?)(?<=\S)\*\*\*")),
    ("b", re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*|__(?=\S)(.+?)(?<=\S)__")),
    ("s", re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")),
    ("mark", re.compile(r"==(?=\S)(.+?)(?<=\S)==")),
    ("u", re.compile(r"<u>(.+?)</u>", re.I)),
    ("i", re.compile(r"\*(?=[^\s*])(.+?)(?<=[^\s*])\*|(?<![\w])_(?=\S)(.+?)(?<=\S)_(?![\w])")),
    ("url", re.compile(r"https?://[^\s<>\]]+")),
]

_H = re.compile(r"^(#{1,6})\s+(.*)$")
_HR = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_QUOTE = re.compile(r"^\s*>\s?(.*)$")
_UL = re.compile(r"^(\s*)[-*+]\s+(?:\[( |x|X)\]\s+)?(.*)$")
_OL = re.compile(r"^(\s*)(\d{1,3})[.)]\s+(.*)$")


def _hide_escapes(s):
    return re.sub(r"\\([%s])" % re.escape(_ESCAPABLE), lambda m: chr(_ESC_BASE + _ESCAPABLE.index(m.group(1))), s)


def _show_escapes(s):
    return "".join(_ESCAPABLE[ord(c) - _ESC_BASE] if _ESC_BASE <= ord(c) < _ESC_BASE + len(_ESCAPABLE) else c
                   for c in s)


def inline(text, fmt=None):
    """Строка -> [(текст, формат)]. Непарные звёздочки и подчёркивания остаются как есть."""
    return [(_show_escapes(t), f) for t, f in _inline(_hide_escapes(text), dict(fmt or {})) if t]


def _inline(s, fmt):
    out = []
    while s:
        best = None
        for kind, rx in _INLINE:
            m = rx.search(s)
            if m and (best is None or m.start() < best[1].start()):
                best = (kind, m)
        if best is None:
            out.append((s, fmt))
            break
        kind, m = best
        if m.start():
            out.append((s[:m.start()], fmt))
        inner = next((g for g in m.groups() if g is not None), m.group(0)) if m.groups() else m.group(0)
        if kind == "code":
            out.append((inner, dict(fmt, code=True)))
        elif kind == "url":
            url = m.group(0).rstrip(".,;:!?)")          # точка в конце предложения — не часть адреса
            out.append((url, dict(fmt, link=url)))
            s = m.group(0)[len(url):] + s[m.end():]
            continue
        elif kind == "link":
            out += _inline(m.group(1), dict(fmt, link=m.group(2)))
        elif kind == "bi":
            out += _inline(inner, dict(fmt, b=True, i=True))
        else:
            out += _inline(inner, dict(fmt, **{kind: True}))
        s = s[m.end():]
    return out


def parse(text):
    """Текст блока -> список абзацев (см. описание модуля)."""
    paras = []
    num = {}                                  # вложенность -> номер следующего пункта нумерованного списка
    for line in (text or "").replace("\r", "").split("\n"):
        if not line.strip():
            num = {}
            continue
        m = _H.match(line.strip())
        if m:
            paras.append({"kind": "h", "level": min(len(m.group(1)), 3), "runs": inline(m.group(2).strip())})
            num = {}
            continue
        if _HR.match(line):
            paras.append({"kind": "hr", "runs": []})
            continue
        m = _UL.match(line)
        if m:
            lvl = len(m.group(1).replace("\t", "  ")) // 2
            mark = "•" if m.group(2) is None else ("☐" if m.group(2) == " " else "☑")
            paras.append({"kind": "li", "level": lvl, "mark": mark, "runs": inline(m.group(3).strip())})
            continue
        m = _OL.match(line)
        if m:
            lvl = len(m.group(1).replace("\t", "  ")) // 2
            n = num.get(lvl, int(m.group(2)))
            num = {k: v for k, v in num.items() if k <= lvl}
            num[lvl] = n + 1
            paras.append({"kind": "li", "level": lvl, "mark": "%d." % n, "runs": inline(m.group(3).strip())})
            continue
        m = _QUOTE.match(line)
        if m:
            paras.append({"kind": "quote", "runs": inline(m.group(1).strip())})
            num = {}
            continue
        num = {}
        paras.append({"kind": "p", "runs": inline(line.strip())})
    return paras


def plain(text):
    """Текст без разметки (для подписей и проверок «пусто ли»)."""
    return " ".join("".join(t for t, _ in p["runs"]) for p in parse(text)).strip()


def link_block_to_text(b):
    """Блок «Ссылка» (до v2.4) -> текст в Markdown, чтобы старые черновики открывались без потерь."""
    text, url = (b.get("text") or "").strip(), (b.get("url") or "").strip()
    if url and text and text != url:
        md = "[%s](%s)" % (text.replace("]", "\\]"), url)
    else:
        md = url or text
    return {"type": "text", "text": md}


# ---------------------------------------------------------------------------
# для живой разметки в поле ввода (как в Obsidian): где в строке символы разметки и какой стиль у текста.
# Позиции — в исходной строке, текст не меняется: поле прячет символы разметки (кроме строки с курсором).
# ---------------------------------------------------------------------------
_LINE_PREFIX = [
    ("h", re.compile(r"^(#{1,6})(\s+)")),
    ("ul", re.compile(r"^(\s*)([-*+])(\s+)(\[( |x|X)\]\s+)?")),
    ("ol", re.compile(r"^(\s*)(\d{1,3}[.)])(\s+)")),
    ("quote", re.compile(r"^(\s*)>\s?")),
]
# сколько символов разметки с каждой стороны у фрагментов в строке
_SIDES = {"bi": (3, 3), "b": (2, 2), "s": (2, 2), "mark": (2, 2), "i": (1, 1), "code": (1, 1), "u": (3, 4)}


def line_spans(line):
    """Строка -> (вид строки, [(начало, конец, стиль)], [(начало, конец) разметки]).
    Вид: "p", "h1".."h3", "ul", "ol", "quote", "hr". Стили: b, i, u, s, mark, code, link, bullet, num, task."""
    styles, marks = [], []
    if _HR.match(line):
        return "hr", [(0, len(line), "hr")], []
    kind, start = "p", 0
    for k, rx in _LINE_PREFIX:
        m = rx.match(line)
        if not m:
            continue
        if k == "h":
            kind = "h%d" % min(len(m.group(1)), 3)
            marks.append((0, m.end()))
        elif k == "ul":
            kind = "ul"
            styles.append((m.start(2), m.end(2), "bullet"))
            if m.group(4):
                styles.append((m.start(4), m.end(4), "task"))
        elif k == "ol":
            kind = "ol"
            styles.append((m.start(2), m.end(2), "num"))
        else:
            kind = "quote"
            marks.append((m.start(), m.end()))
        start = m.end()
        break
    # экранированные символы: обратную косую черту прячем, сам символ — просто текст
    work = list(line)
    for m in re.finditer(r"\\([%s])" % re.escape(_ESCAPABLE), line):
        if m.start() >= start:
            marks.append((m.start(), m.start() + 1))
            work[m.start()] = work[m.start() + 1] = "\x00"
    _spans("".join(work), start, len(line), styles, marks)
    return kind, styles, marks


def _spans(s, lo, hi, styles, marks):
    pos = lo
    while pos < hi:
        best = None
        for kind, rx in _INLINE:
            m = rx.search(s, pos, hi)
            if m and (best is None or m.start() < best[1].start()):
                best = (kind, m)
        if best is None:
            return
        kind, m = best
        a, b = m.start(), m.end()
        if kind == "url":
            url = m.group(0).rstrip(".,;:!?)")
            styles.append((a, a + len(url), "link"))
            pos = a + len(url)
            continue
        if kind == "link":
            ta, tb = m.start(1), m.end(1)
            marks += [(a, ta), (tb, b)]
            styles.append((ta, tb, "link"))
            _spans(s, ta, tb, styles, marks)
        else:
            n_op, n_cl = _SIDES[kind]
            marks += [(a, a + n_op), (b - n_cl, b)]
            if kind == "bi":
                styles += [(a + n_op, b - n_cl, "b"), (a + n_op, b - n_cl, "i")]
            else:
                styles.append((a + n_op, b - n_cl, kind))
            if kind != "code":
                _spans(s, a + n_op, b - n_cl, styles, marks)
        pos = b
