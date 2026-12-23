# -*- coding: utf-8 -*-
"""
Раскладка отчёта по листам A4 для предпросмотра (раздел «Отчёты», v2.8).

Раскладывается тот же документ, что уходит в Word: XML строит report.Builder (здесь — PagesBuilder, он
добавляет метки разделов и размеры рисунков), а layout() повторяет правила Word: ширины букв настоящих
шрифтов, межстрочный 1,15, «не отрывать от следующего», запрет висячих строк, строки таблиц целиком.
Поэтому границы листов не зависят от ширины окна. Это всё же не Word: на границе листа возможно расхождение.

    pages, marks = layout(rep, images, asset)    -> листы (списки команд) и метки {имя: (лист, y)}
    render(page, width_px, images, asset)        -> PIL.Image листа шириной width_px

Единицы — пункты (1/72 дюйма), y вниз от верха листа. Понимается только то, что пишет report.py.
"""

import collections
import io
import os
import re
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw, ImageFont

import report

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PAGE_W, PAGE_H = 11906 / 20, 16838 / 20
MARGIN = 1134 / 20
BOTTOM = PAGE_H - MARGIN
HDR = 567 / 20                       # колонтитулы: от края листа
EMU = 12700                          # EMU в пункте

St = collections.namedtuple("St", "fam pt b i color u s hl shd sp")
BASE = St("Calibri", 11.0, False, False, "000000", False, False, None, None, 0.0)

FILES = {"Calibri": ("calibri", "calibrib", "calibrii", "calibriz"),
         "Arial": ("arial", "arialbd", "ariali", "arialbi"),
         "Consolas": ("consola", "consolab", "consolai", "consolaz"),
         "MS Gothic": ("msgothic.ttc",) * 4, "Segoe UI Symbol": ("seguisym",) * 4}
# (над базовой линией, под ней, высота строки) в долях кегля — из таблиц OS/2 и hhea этих шрифтов;
# у MS Gothic добавлено 30 %: так Word считает строку с восточноазиатским шрифтом (проверено по PDF)
METRICS = {"Calibri": (0.9521, 0.2686, 1.2207), "Arial": (0.9380, 0.2119, 1.1499),
           "Consolas": (0.9199, 0.2510, 1.1709), "MS Gothic": (1.0094, 0.2906, 1.3),
           "Segoe UI Symbol": (1.0791, 0.2510, 1.3301)}
STYLES = {"Heading1": dict(before=18.0, after=8.0, keep=True, lines=True, st=dict(b=True, color="17619E", pt=17.0)),
          "Heading2": dict(keep=True, lines=True, st=dict(b=True, color="17619E", pt=12.0))}


# ---------------------------------------------------------------------------
# шрифты
# ---------------------------------------------------------------------------
_fonts, _widths, _missing = {}, {}, {}


def font(fam, b, i, px):
    key = (fam, b, i, px)
    f = _fonts.get(key)
    if f is None:
        name = FILES.get(fam, FILES["Calibri"])[(1 if b else 0) + (2 if i else 0)]
        folder = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        try:
            f = ImageFont.truetype(os.path.join(folder, name if "." in name else name + ".ttf"), px,
                                   layout_engine=ImageFont.Layout.BASIC)
        except OSError:                          # шрифта нет в системе
            f = ImageFont.load_default(px)
        if len(_fonts) > 400:                    # размеры копятся, пока меняют ширину панели
            _fonts.clear()
        _fonts[key] = f
    return f


def has_glyph(fam, ch):
    key = (fam, ch)
    if key not in _missing:
        f = font(fam, False, False, 24)
        _missing[key] = bytes(f.getmask(ch)) != bytes(f.getmask("\U000F0000"))
    return _missing[key]


def split_fonts(text, st):
    """Знаки, которых нет в шрифте (→, ☐, ✓…), — запасным шрифтом, как делает Word."""
    out = []
    for ch in text:
        s = st
        if ord(ch) > 0x04FF and not has_glyph(st.fam, ch) and has_glyph("Segoe UI Symbol", ch):
            s = st._replace(fam="Segoe UI Symbol")
        if out and out[-1][1] == s:
            out[-1][0] += ch
        else:
            out.append([ch, s])
    return out


def width(text, st):
    """Ширина в пунктах по настоящим ширинам букв (без округления до пикселей)."""
    table = _widths.setdefault((st.fam, st.b, st.i), {})
    w = 0.0
    for ch in text:
        a = table.get(ch)
        if a is None:
            a = table[ch] = font(st.fam, st.b, st.i, 2048).getlength(ch) / 2048
        w += a
    return w * st.pt + st.sp * len(text)


# ---------------------------------------------------------------------------
# документ: тот же, что для Word, плюс метки
# ---------------------------------------------------------------------------
class PagesPackage(report.Package):
    def rel(self, part, type_, target, external=False):
        return "rId0"

    def drawing(self, part, key, data, cx, cy, anchor=None):
        pos = ' ax="%d" ay="%d"' % anchor if anchor else ""
        return '<w:r><brtpic key="%s" cx="%d" cy="%d"%s/></w:r>' % (report.esc(str(key)), cx, cy, pos)


class PagesBuilder(report.Builder):
    def __init__(self, rep, images, asset):
        super().__init__(rep, images, asset)
        self.pk = PagesPackage()
        self.cur = [0, 0]

    def logo(self, name):
        return b""                               # сами картинки берутся при рисовании

    def section(self, si, sec, items, first):
        self.cur = [si - 1, 0]
        return '<brtmark name="sec_%d"/>' % (si - 1) + super().section(si, sec, items, first)

    def item(self, no, it):
        mark = '<brtmark name="item_%d_%d"/>' % tuple(self.cur)
        self.cur[1] += 1
        return mark + super().item(no, it)

    def image_block(self, b):
        data = self.images.get(b.get("img")) if b.get("img") else None
        if not data:
            return report.p(report.r("[ картинка не вставлена ]", color=report.GREY, i=True), jc="center")
        w, h = report.image_cm(data, b.get("size", "auto"))
        hint = "≈ %s × %s см" % (fmt_cm(w), fmt_cm(h))
        return super().image_block(b) + '<brthint t="%s"/>' % hint


def fmt_cm(v):
    return ("%.1f" % v).replace(".", ",")


# ---------------------------------------------------------------------------
# абзац -> строки
# ---------------------------------------------------------------------------
Line = collections.namedtuple("Line", "h ops fit")   # ops — от левого верхнего угла строки; fit — высота без
#                                                      добавки 1,15: она может свисать за край листа
_FRAG = re.compile(r"[ \t\n]+|[^ \t\n-]*-+|[^ \t\n-]+")


def val(el, tag, attr="val", default=None):
    e = el.find(W + tag) if el is not None else None
    return default if e is None else e.get(W + attr, default)


def run_style(rpr, base):
    if rpr is None:
        return base
    d = {}
    f = rpr.find(W + "rFonts")
    if f is not None:
        d["fam"] = f.get(W + "ascii")
    for tag, k in (("b", "b"), ("i", "i"), ("strike", "s"), ("u", "u")):
        if rpr.find(W + tag) is not None:
            d[k] = True
    if val(rpr, "color"):
        d["color"] = val(rpr, "color")
    if val(rpr, "sz"):
        d["pt"] = int(val(rpr, "sz")) / 2
    if val(rpr, "spacing"):
        d["sp"] = int(val(rpr, "spacing")) / 20
    if rpr.find(W + "highlight") is not None:
        d["hl"] = "FFFF00"
    if val(rpr, "shd", "fill"):
        d["shd"] = val(rpr, "shd", "fill")
    return base._replace(**d)


class Par:
    """Абзац: строки и правила переноса на другой лист."""

    def __init__(self, el, avail):
        ppr = el.find(W + "pPr")
        sty = STYLES.get(val(ppr, "pStyle"), {})
        sp = ppr.find(W + "spacing") if ppr is not None else None
        g = (lambda k, d: d if sp is None or sp.get(W + k) is None else int(sp.get(W + k)) / 20)
        self.before = g("before", sty.get("before", 0.0))
        self.after = g("after", sty.get("after", 10.0))
        self.mult = g("line", 276 / 20) * 20 / 240
        self.keep_next = bool(sty.get("keep")) or (ppr is not None and ppr.find(W + "keepNext") is not None)
        self.keep_lines = bool(sty.get("lines"))
        self.break_before = ppr is not None and ppr.find(W + "pageBreakBefore") is not None
        self.break_after = False
        self.jc = val(ppr, "jc", default="left")
        ind = ppr.find(W + "ind") if ppr is not None else None
        i = (lambda k: 0.0 if ind is None else int(ind.get(W + k, 0)) / 20)
        self.left, right, self.hang = i("left"), i("right"), i("hanging")
        self.base = BASE._replace(**sty.get("st", {}))
        self.floats, self.hints = [], []
        self.lines = self.wrap(self.atoms(el), avail - right)
        bdr = ppr.find(W + "pBdr") if ppr is not None else None
        if bdr is not None:
            for n, ln in enumerate(self.lines):
                c = bdr.find(W + "left")
                if c is not None:
                    ln.ops.insert(0, ("rect", self.left - 10.25, 0, 2.25, ln.h, c.get(W + "color")))
                c = bdr.find(W + "bottom")
                if c is not None and n == len(self.lines) - 1:
                    ln.ops.append(("rect", 0, ln.h, avail, 0.75, c.get(W + "color")))


    def atoms(self, el):
        """Неразрывные куски: слово (фрагменты разных стилей), пробел, табуляция, картинка."""
        out, glue = [], False
        for run in el.iter(W + "r"):
            st = run_style(run.find(W + "rPr"), self.base)
            for c in run:
                if c.tag == W + "tab":
                    out.append(("tab", [], 0.0))
                    glue = False
                elif c.tag == W + "br":
                    self.break_after = True
                elif c.tag == "brtpic":
                    w, h = int(c.get("cx")) / EMU, int(c.get("cy")) / EMU
                    if c.get("ax"):
                        self.floats.append(("img", int(c.get("ax")) / EMU, int(c.get("ay")) / EMU, w, h, c.get("key")))
                    else:
                        out.append(("img", [(c.get("key"), h)], w))
                        glue = False
                elif c.tag == W + "t":
                    for frag in _FRAG.findall(c.text or ""):
                        if frag[0] in " \t\n":
                            frag = " " * len(frag)
                            out.append(("sp", [(frag, st)], width(frag, st)))
                            glue = False
                            continue
                        parts = [(t, s) for t, s in split_fonts(frag, st)]
                        w = sum(width(t, s) for t, s in parts)
                        if glue:
                            out[-1] = ("w", out[-1][1] + parts, out[-1][2] + w)
                        else:
                            out.append(("w", parts, w))
                        glue = not frag.endswith("-")
        return out

    def wrap(self, atoms, right):
        lines, cur, x = [], [], self.left - self.hang
        start = x
        for kind, parts, w in atoms:
            if kind == "tab":
                x2 = self.left if x < self.left - 0.01 else (int(x / 36) + 1) * 36.0
                cur.append((x, "sp", [], x2 - x))
                x = x2
                continue
            if kind != "sp" and x + w > right + 0.01 and any(k != "sp" for _, k, _, _ in cur):
                lines.append(self.line(cur, start, right))
                cur, x = [], self.left
                start = x
            if kind == "w" and x + w > right + 0.01:         # слово шире строки — по буквам
                for t, s in parts:
                    for ch in t:
                        cw = width(ch, s)
                        if x + cw > right and cur:
                            lines.append(self.line(cur, start, right))
                            cur, x = [], self.left
                            start = x
                        cur.append((x, "w", [(ch, s)], cw))
                        x += cw
                continue
            cur.append((x, kind, parts, w))
            x += w
        lines.append(self.line(cur, start, right))
        return lines

    def line(self, cur, start, right):
        asc = desc = full = pic = 0.0
        # высоту строки задают слова; пробелы другого шрифта её не меняют (так в Word)
        styles = [s for _, k, parts, _ in cur if k == "w" for _, s in parts] or \
                 [s for _, k, parts, _ in cur if k == "sp" for _, s in parts] or [self.base]
        for s in styles:
            a, d, h = METRICS.get(s.fam, METRICS["Calibri"])
            asc, desc, full = max(asc, a * s.pt), max(desc, d * s.pt), max(full, h * s.pt)
        for _, k, parts, _ in cur:
            if k == "img":
                pic = max(pic, parts[0][1])
        extra = full * (self.mult - 1)           # добавка межстрочного интервала — под строкой, как в Word
        if pic and not any(k == "w" or k == "sp" for _, k, _, _ in cur):
            asc = desc = 0.0
        asc = max(asc, pic)
        base = asc + min(0.0, extra)
        h = asc + max(desc, full - asc) * (1 if not pic else 0) + (desc if pic else 0.0) + extra
        end = max([x + w for x, k, _, w in cur if k != "sp"] or [start])
        dx = max(0.0, (right - end) / 2) if self.jc == "center" else 0.0
        ops = []
        for x, k, parts, w in cur:
            x += dx
            if k == "img":
                ops.append(("img", x, base - parts[0][1], w, parts[0][1], parts[0][0]))
                continue
            for t, s in parts:
                tw = width(t, s)
                if s.shd or s.hl:
                    ops.append(("rect", x, base - asc, tw, asc + desc, s.shd or s.hl))
                if s.u:
                    ops.append(("rect", x, base + 0.11 * s.pt, tw, max(0.5, s.pt * 0.065), s.color))
                if t.strip():
                    ops.append(("text", x, base, t, s))
                if s.s:
                    ops.append(("rect", x, base - 0.27 * s.pt, tw, max(0.5, s.pt * 0.06), s.color))
                x += tw
        ops.sort(key=lambda o: o[0] == "text" or o[0] == "img")   # фон — под текстом
        return Line(h, ops, h - max(0.0, extra))


def shift(ops, dx, dy):
    return [(o[0], o[1] + dx, o[2] + dy) + tuple(o[3:]) for o in ops]


def stack(pars):
    """Абзацы ячейки столбиком -> (высота, [(y, строка, можно ли после неё начать новый лист)])."""
    y, prev, out = 0.0, 0.0, []
    for n, p in enumerate(pars):
        y += max(prev, p.before) if n else p.before
        for k, ln in enumerate(p.lines):
            left = len(p.lines) - k - 1          # можно ли после этой строки начать новый лист
            out.append((y, ln, left == 0 or (k >= 1 and left >= 2)))
            y += ln.h
        prev = p.after
    return y + prev, out


class Row:
    def __init__(self, el, border):
        trpr = el.find(W + "trPr")
        self.header = trpr is not None and trpr.find(W + "tblHeader") is not None
        self.cant_split = trpr is not None and trpr.find(W + "cantSplit") is not None
        self.keep_next = False
        cells, x = [], 0.0
        self.lead = 0.0
        for tc in el.findall(W + "tc"):
            pr = tc.find(W + "tcPr")
            w = int(val(pr, "tcW", "w")) / 20
            mar = pr.find(W + "tcMar")
            m = [0.0, 5.4, 0.0, 5.4]
            if mar is not None:
                m = [int(mar.find(W + s).get(W + "w")) / 20 for s in ("top", "left", "bottom", "right")]
            pars = [Par(p, w - m[1] - m[3]) for p in tc.findall(W + "p")]
            self.keep_next = self.keep_next or any(p.keep_next for p in pars)
            h, lines = stack(pars)
            bot = pr.find(W + "tcBorders")
            cells.append((x, w, m, h, lines, val(pr, "shd", "fill"), val(pr, "vAlign"),
                          bot.find(W + "bottom").get(W + "color") if bot is not None else None))
            x += w
        self.w, self.cells, self.border = x, cells, border
        self.bw = border[1] if border else 0.0
        self.h = max(m[0] + h + m[2] for _, _, m, h, _, _, _, _ in cells) + self.bw

    def ops(self):
        out = []
        for x, w, m, h, lines, fill, va, bot in self.cells:
            if fill:
                out.append(("rect", x, 0, w, self.h, fill))
            y0 = self.bw + m[0] + (max(0.0, (self.h - self.bw - m[0] - m[2] - h) / 2) if va == "center" else 0.0)
            for y, ln, _ in lines:
                out += shift(ln.ops, x + m[1], y0 + y)
            if bot:
                out.append(("rect", x, self.h - 0.5, w, 0.5, bot))
        if self.border:
            c, b = self.border
            for x, w in [(c_[0], c_[1]) for c_ in self.cells]:
                out += [("rect", x - b / 2, 0, b, self.h + b, c)]
            out += [("rect", self.w - b / 2, 0, b, self.h + b, c), ("rect", 0, 0, self.w, b, c),
                    ("rect", 0, self.h, self.w, b, c)]
        return out


class Table:
    def __init__(self, el):
        pr = el.find(W + "tblPr")
        top = pr.find(W + "tblBorders").find(W + "top")
        border = (top.get(W + "color"), int(top.get(W + "sz")) / 8) if top.get(W + "val") == "single" else None
        self.rows = [Row(t, border) for t in el.findall(W + "tr")]
        pos = pr.find(W + "tblpPr")
        self.pos = (int(pos.get(W + "tblpX")) / 20, int(pos.get(W + "tblpY")) / 20) if pos is not None else None
        self.x = (PAGE_W - 2 * MARGIN - self.rows[0].w) / 2 if val(pr, "jc") == "center" else 0.0
        self.before = self.after = 0.0
        self.break_before = self.break_after = False


# ---------------------------------------------------------------------------
# раскладка по листам
# ---------------------------------------------------------------------------
class Flow:
    def __init__(self):
        self.pages, self.marks = [[]], {}
        self.y, self.prev = MARGIN, 0.0          # prev — интервал после предыдущего абзаца
        self.fresh = True                        # на листе ещё ничего нет

    def new_page(self):
        self.pages.append([])
        self.y, self.prev, self.fresh = MARGIN, 0.0, True

    def put(self, ops, h, x=MARGIN):
        self.pages[-1] += shift(ops, x, self.y)
        self.y += h
        self.fresh = False

    def gap(self, before):
        if self.fresh:                           # вверху листа Word интервал «перед» не ставит
            return 0.0
        return max(self.prev, before)

    @staticmethod
    def head(par):
        """Сколько строк абзаца обязаны стоять вместе в начале."""
        n = len(par.lines)
        return n if par.keep_lines or n <= 3 else 2

    def need(self, blocks, i, prev):
        """Высота, без которой блок i нельзя начинать на этом листе (с учётом «не отрывать от следующего»)."""
        b = blocks[i]
        if isinstance(b, Table):
            h = prev
            for r in b.rows:
                if len(b.rows[0].cells) == 1 and not r.cant_split:
                    y, ln, _ = next(q for q in r.cells[0][4] if q[2])
                    return h + r.cells[0][2][0] + y + ln.h + r.cells[0][2][2]
                h += r.h
                if not (r.header or r.keep_next):
                    break
            return h
        head = b.lines[:self.head(b)]
        h = max(prev, b.before) + sum(ln.h for ln in head[:-1])
        if b.keep_next and i + 1 < len(blocks) and len(head) == len(b.lines):
            return h + head[-1].h + self.need(blocks, i + 1, b.after)
        return h + head[-1].fit

    def par(self, b):
        self.y += self.gap(b.before)
        self.prev = 0.0
        lines = list(b.lines)
        while lines:
            k, h = 0, 0.0
            while k < len(lines) and self.y + h + lines[k].fit <= BOTTOM + 0.01:
                h += lines[k].h
                k += 1
            if k < len(lines) and not (k == 0 and self.fresh):
                if len(lines) - k == 1:          # висячая строка: одну на следующий лист не оставляем
                    k -= 1
                if k < 2 and len(lines) == len(b.lines):
                    k = 0
            elif k == 0:
                k = 1                            # выше листа — некуда деваться
            for ln in lines[:k]:
                self.put(ln.ops, ln.h)
            lines = lines[k:]
            if lines:
                self.new_page()
        for t in b.hints:                        # размер рисунка — после подписи, места в раскладке не занимает
            st = BASE._replace(pt=8.5, color="E8962A")
            o = [o for o in b.lines[-1].ops if o[0] == "text"][-1]
            x, y = MARGIN + o[1] + width(o[3], o[4]) + 8, self.y - b.lines[-1].h + o[2]
            if x + width(t, st) > PAGE_W - MARGIN:       # подпись во всю ширину — под ней
                x, y = (PAGE_W - width(t, st)) / 2, self.y + 7.2
            self.pages[-1].append(("text", x, y, t, st))
        self.prev = b.after

    def table(self, t):
        if t.pos:
            y = t.pos[1]
            for r in t.rows:
                self.pages[-1] += shift(r.ops(), t.pos[0], y)
                y += r.h
            return
        self.y += 0.0 if self.fresh else self.prev
        self.prev = 0.0
        head = [r for r in t.rows if r.header]
        for n, r in enumerate(t.rows):
            if len(r.cells) == 1 and not r.cant_split:
                self.note(r, t.x)
                continue
            h, k = r.h, n
            while t.rows[k].keep_next and k + 1 < len(t.rows):   # подзаголовок сравнения — вместе с картинками
                k += 1
                h += t.rows[k].h
            if self.y + h > BOTTOM + 0.01 and not self.fresh:
                self.new_page()
                if not r.header:
                    for hr in head:              # шапка таблицы повторяется на каждом листе
                        self.put(hr.ops(), hr.h, MARGIN + t.x)
            self.put(r.ops(), r.h, MARGIN + t.x)
        self.y += t.rows[-1].bw

    def note(self, r, x):
        """Плашка: одна ячейка, длинная переносится по строкам."""
        cx, w, m, h, lines, fill, _, _ = r.cells[0]
        lines = list(lines)
        while lines:
            top = lines[0][0]
            k = 0
            while k < len(lines) and self.y + m[0] + lines[k][0] - top + lines[k][1].h + m[2] <= BOTTOM + 0.01:
                k += 1
            fits = k
            while k and not lines[k - 1][2]:
                k -= 1
            if k == 0 and not self.fresh:
                self.new_page()
                continue
            k = k or max(1, fits)
            last = lines[k - 1]
            ch = m[0] + last[0] - top + last[1].h + m[2]
            ops = [("rect", 0, 0, w, ch, fill)] if fill else []
            for y, ln, _ in lines[:k]:
                ops += shift(ln.ops, m[1], m[0] + y - top)
            self.put(ops, ch, MARGIN + x)
            lines = lines[k:]
            if lines:
                self.new_page()

    def run(self, body):
        blocks, names = [], {}
        for el in body:
            if el.tag == W + "p":
                blocks.append(Par(el, PAGE_W - 2 * MARGIN))
            elif el.tag == W + "tbl":
                blocks.append(Table(el))
            elif el.tag == "brtmark":
                names.setdefault(len(blocks), []).append(el.get("name"))
            elif el.tag == "brthint" and blocks:
                blocks[-1].hints.append(el.get("t"))
        for i, b in enumerate(blocks):
            if b.break_before and not self.fresh:
                self.new_page()
            floating = isinstance(b, Table) and b.pos
            if not floating and not self.fresh and self.y + self.need(blocks, i, self.prev) > BOTTOM + 0.01 \
                    and self.need(blocks, i, 0.0) <= BOTTOM - MARGIN:
                self.new_page()
            for name in names.get(i, ()):
                self.marks[name] = (len(self.pages) - 1, self.y)
            if isinstance(b, Table):
                self.table(b)
            else:
                self.pages[-1] += b.floats
                self.par(b)
            if b.break_after:
                self.new_page()


def layout(rep, images, asset):
    b = PagesBuilder(rep, images, asset)
    body = ET.fromstring(b.document()).find(W + "body")
    f = Flow()
    f.run(body)
    if len(f.pages) > 1 and not f.pages[-1]:
        f.pages.pop()
    f.marks["cover"] = (0, 0.0)
    # колонтитулы — на всех листах, кроме обложки
    dep = report.department(rep)
    grey = BASE._replace(pt=9.0, color=report.GREY)
    bold = grey._replace(fam="Arial", b=True, color=report.BLUE_DARK)
    title = report.title_one_line(rep)
    right = PAGE_W - MARGIN
    for n, page in enumerate(f.pages[1:], 2):
        base = HDR + 25.5
        page.append(("text", MARGIN, base, "Bauman Racing Team" + (" · " + dep if dep else ""), grey))
        page.append(("img", right - 41.73, base - 19.84, 41.73, 19.84, "logo_brt"))
        page.append(("img", right - 41.73 - 5 - 21.71, base - 25.51, 21.71, 25.51, "logo_mgtu"))
        base = PAGE_H - HDR - 2.5
        num = "стр. %d" % n
        page.append(("text", MARGIN, base, title, bold))
        page.append(("text", right - width(num, grey), base, num, grey))
    return f.pages, f.marks


# ---------------------------------------------------------------------------
# рисование листа
# ---------------------------------------------------------------------------
LOGOS = {"logo_mgtu": "report_logo_mgtu.png", "logo_brt": "report_logo_brt.png", "stripes": "report_stripes.png",
         "brt_text": "report_brt_text.png"}
SS = 2                                           # рисуется вдвое крупнее и уменьшается: ровные буквы и места


class Pictures:
    """Картинки отчёта, уменьшенные под текущий масштаб (чтобы не распаковывать их на каждый кадр)."""

    def __init__(self):
        self.cache = collections.OrderedDict()

    def get(self, key, w, h, images, asset):
        k = (key, w, h)
        im = self.cache.get(k)
        if im is None:
            data = None if key in LOGOS else images.get(key)
            try:
                if key in LOGOS:
                    im = Image.open(asset(LOGOS[key]))
                elif data:
                    im = Image.open(io.BytesIO(data))
                else:
                    return None
                im = im.convert("RGBA").resize((w, h), Image.LANCZOS, reducing_gap=2.0)
            except Exception:
                return None
            self.cache[k] = im
            while len(self.cache) > 60:
                self.cache.popitem(last=False)
        return im


def render(page, width_px, images, asset, pics):
    z = width_px * SS / PAGE_W
    im = Image.new("RGB", (width_px * SS, round(PAGE_H * z)), "white")
    d = ImageDraw.Draw(im)
    for o in page:
        if o[0] == "rect":
            _, x, y, w, h, color = o
            x0, y0 = round(x * z), round(y * z)
            d.rectangle((x0, y0, max(x0, round((x + w) * z) - 1), max(y0, round((y + h) * z) - 1)), fill="#" + color)
        elif o[0] == "img":
            _, x, y, w, h, key = o
            pic = pics.get(key, max(1, round(w * z)), max(1, round(h * z)), images, asset)
            if pic:
                im.paste(pic, (round(x * z), round(y * z)), pic)
        else:
            _, x, y, text, st = o
            f = font(st.fam, st.b, st.i, max(4.0, round(st.pt * z * 4) / 4))
            if st.sp:                            # разрядка: по буквам
                for ch in text:
                    d.text((x * z, y * z), ch, font=f, fill="#" + st.color, anchor="ls")
                    x += width(ch, st)
            else:
                d.text((x * z, y * z), text, font=f, fill="#" + st.color, anchor="ls")
    return im.reduce(SS)
