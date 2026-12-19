# -*- coding: utf-8 -*-
"""
Шаблоны для ручного изготовления платы (раздел Gerber -> Prototype): ЛУТ и фоторезист.

Из Gerber и сверловки Altium получается PDF для печати в масштабе 1:1:
  - медь верхнего и/или нижнего слоя (двухсторонняя плата — оба шаблона на одном листе);
  - для фоторезиста по желанию — паяльная маска на отдельной странице: чёрным закрашено то, где маски
    нет (площадки, отверстия, открытая медь), остальное белое;
  - контур платы (Mechanical 1, если он там нарисован), метки совмещения в углах, точки центров
    отверстий (по ним не уходит сверло), подпись шаблона и контрольная линейка 50 мм.

Полярность меди:
  ЛУТ — тонер защищает медь: медь чёрная на белом;
  фоторезист плёночный (негативный) — засвеченное остаётся: медь прозрачная (белая) на чёрном;
  фоторезист позитивный (аэрозоль, готовые платы) — засвеченное смывается: медь чёрная на белом.
Зеркалирование: печатная сторона (тонер) прижимается к меди, поэтому верхний слой печатается
зеркально, нижний — как есть. Если фотошаблон кладут тонером вверх — наоборот (opt["flip"]).

Рисование идёт в «список команд» страницы в мм (начало — левый верхний угол листа, y вниз). Из него
получаются и PDF (векторный, свой небольшой писатель — в сборке нет библиотек PDF), и картинка для
предпросмотра (Pillow). Надписи — картинки (в PDF нужен шрифт с кириллицей, встраивать его сложно).
"""

import math
import os
import zlib

from PIL import Image, ImageDraw, ImageFont

import board_image
import gerber
import gerber_prod

TECHS = ("lut", "film", "positive")
SIDES = ("auto", "top", "bottom", "both")
TECH_NAMES = {"lut": "ЛУТ", "film": "фоторезист плёночный", "positive": "фоторезист позитивный"}

PAPERS = [("A4", 210.0, 297.0), ("A4", 297.0, 210.0), ("A3", 297.0, 420.0), ("A3", 420.0, 297.0)]
MARGIN = 10.0           # поля листа, мм (принтеры не печатают у края)
FOOTER = 14.0           # место внизу листа под линейку и напоминание
GAP = 4.0               # промежуток между шаблонами
FRAME = 7.0             # поле вокруг платы под метки совмещения
LABEL = 8.0             # две строки подписи над шаблоном
LABEL_H = 2.6           # высота букв подписи, мм
BG_PAD = 2.0            # чёрное поле негатива выходит за плату на столько
OUTLINE_W = 0.12        # ширина линии контура
ARC_STEP = 3.0          # шаг разбиения дуг, градусы (ошибка < 0.01 мм у R10)

BLACK, WHITE = 0, 1


# ---------------------------------------------------------------------------
# Файлы и стороны
# ---------------------------------------------------------------------------

def find_layers(gdir):
    """Нужные файлы из папки выгрузки Altium. Контур — Mechanical 1, если он там нарисован
    (так рисуют контур на платах BRT), иначе Mechanical 4 / профиль платы."""
    lay = board_image.find_layers(gdir)
    outline = None
    for ext in ("GM1", "GM4", "GM", "GKO"):
        f = board_image.glob.glob(os.path.join(gdir, "**", "*." + ext), recursive=True)
        if f and gerber_prod.has_drawing(f[0]):
            outline = f[0]
            break
    return {"top": lay["top"]["cu"], "bottom": lay["bottom"]["cu"],
            "top_mask": lay["top"]["mask"], "bottom_mask": lay["bottom"]["mask"],
            "outline": outline, "drill": lay["drill"]}


def detect_sides(layers):
    """Какие слои меди нарисованы: "both", "top", "bottom" или None."""
    t = gerber_prod.has_drawing(layers["top"])
    b = gerber_prod.has_drawing(layers["bottom"])
    return "both" if t and b else "top" if t else "bottom" if b else None


def mirrored(side, flip=False):
    """Печатается ли сторона зеркально: верх — да, низ — нет; flip (тонером вверх) — наоборот."""
    return (side == "top") != bool(flip)


# ---------------------------------------------------------------------------
# Страница: список команд в мм
# ---------------------------------------------------------------------------

class Page:
    def __init__(self, paper, w, h):
        self.paper, self.w, self.h = paper, w, h
        self.ops = []          # ("poly", цвет, точки) / ("circle", цвет, x, y, d) / ("line", цвет, точки, ширина)
        #                        / ("rect", цвет, x0, y0, x1, y1) / ("text", строка, x, y, высота)
        self.titles = []       # подписи шаблонов на листе — для предпросмотра и журнала


class Pen:
    """Перевод координат платы (мм, y вверх) в координаты листа: масштаб, зеркало, сдвиг."""

    def __init__(self, page, bounds, ox, oy, scale, mirror):
        self.page = page
        self.x0, self.y0, self.x1, self.y1 = bounds
        self.ox, self.oy, self.s, self.mirror = ox, oy, scale, mirror

    def pt(self, x, y):
        dx = (self.x1 - x) if self.mirror else (x - self.x0)
        return (self.ox + dx * self.s, self.oy + (self.y1 - y) * self.s)

    def poly(self, color, pts):
        if len(pts) >= 3:
            self.page.ops.append(("poly", color, [self.pt(x, y) for x, y in pts]))

    def circle(self, color, x, y, d):
        px, py = self.pt(x, y)
        self.page.ops.append(("circle", color, px, py, d * self.s))

    def line(self, color, pts, width):
        if len(pts) >= 2:
            self.page.ops.append(("line", color, [self.pt(x, y) for x, y in pts], width * self.s))


def _rot(pt, deg):
    a = math.radians(deg)
    return (pt[0] * math.cos(a) - pt[1] * math.sin(a), pt[0] * math.sin(a) + pt[1] * math.cos(a))


def _seg_pts(segs):
    pts = []
    for s in segs:
        sp = gerber._seg_points(s, ARC_STEP)
        pts += sp if not pts or pts[-1] != sp[0] else sp[1:]
    return pts


def _flash(pen, ap, at, color, other):
    """Засветка апертурой (как board_image._flash, только в команды листа)."""
    x, y = at
    p = ap.params
    if ap.kind == "C":
        pen.circle(color, x, y, p[0])
    elif ap.kind == "R":
        w, h = p[0] / 2, p[1] / 2
        pen.poly(color, [(x - w, y - h), (x + w, y - h), (x + w, y + h), (x - w, y + h)])
    elif ap.kind == "O":
        w, h = p[0], p[1]
        r = min(w, h) / 2
        if w > h:
            pen.line(color, [(x - w / 2 + r, y), (x + w / 2 - r, y)], 2 * r)
        else:
            pen.line(color, [(x, y - h / 2 + r), (x, y + h / 2 - r)], 2 * r)
    elif ap.kind == "P":
        n, rot = int(p[1]), (p[2] if len(p) > 2 else 0.0)
        pen.poly(color, [(x + p[0] / 2 * math.cos(math.radians(rot + 360.0 * k / n)),
                          y + p[0] / 2 * math.sin(math.radians(rot + 360.0 * k / n))) for k in range(n)])
    else:                                        # макрос: примитивы с «включено/выключено»
        for code, f in ap.macro:
            c = color if f[0] >= 0.5 else other
            if code == 1:
                _, dd, cx, cy, rot = f
                cx, cy = _rot((cx, cy), rot)
                pen.circle(c, x + cx, y + cy, dd)
            elif code == 21:
                _, w, h, cx, cy, rot = f
                q = [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy + h / 2),
                     (cx - w / 2, cy + h / 2)]
                pen.poly(c, [(x + a, y + b) for a, b in (_rot(t, rot) for t in q)])
            elif code == 20:
                _, w, xs, ys, xe, ye, rot = f
                ang = math.atan2(ye - ys, xe - xs)
                nx, ny = -math.sin(ang) * w / 2, math.cos(ang) * w / 2
                q = [(xs + nx, ys + ny), (xe + nx, ye + ny), (xe - nx, ye - ny), (xs - nx, ys - ny)]
                pen.poly(c, [(x + a, y + b) for a, b in (_rot(t, rot) for t in q)])
            elif code == 4:
                _, pts, rot = f
                pen.poly(c, [(x + a, y + b) for a, b in (_rot(t, rot) for t in pts)])
            elif code == 5:
                _, n, cx, cy, dd, rot = f
                q = [(cx + dd / 2 * math.cos(2 * math.pi * k / n), cy + dd / 2 * math.sin(2 * math.pi * k / n))
                     for k in range(n)]
                pen.poly(c, [(x + a, y + b) for a, b in (_rot(t, rot) for t in q)])


def draw_gerber(pen, objects, ink, paper):
    """Объекты Gerber по порядку: тёмная полярность — цветом ink, светлая — цветом paper."""
    for o in objects:
        c = ink if o["pol"] == "D" else paper
        if o["kind"] == "flash":
            _flash(pen, o["ap"], o["at"], c, paper if c == ink else ink)
        elif o["kind"] == "stroke":
            ap = o["ap"]
            # штрих прямоугольной апертурой у Altium бывает редко — рисуется линией по меньшей стороне
            w = ap.params[0] if ap.kind == "C" else (min(ap.params[:2]) if ap.params else 0.1)
            for s in o["segs"]:
                pen.line(c, gerber._seg_points(s, ARC_STEP), w)
        else:
            for cont in o["contours"]:
                pen.poly(c, _seg_pts(cont))


def drill_dot(d):
    """Диаметр точки центра отверстия: меньше отверстия, но видна глазом и сверлом."""
    return min(max(d * 0.45, 0.25), 0.8)


# ---------------------------------------------------------------------------
# Шаблон одного слоя
# ---------------------------------------------------------------------------

def titles(data, tile, opt):
    """Две строки подписи шаблона: плата и сторона; что это и зеркалирование."""
    mir = mirrored(tile["side"], opt.get("flip"))
    return ("%s · %s" % (data["board"], "ВЕРХ" if tile["side"] == "top" else "НИЗ"),
            "%s · %s" % ("медь" if tile["kind"] == "cu" else "паяльная маска", "ЗЕРКАЛЬНО" if mir else "НЕЗЕРКАЛЬНО"))


def text_width(text, height_mm):
    return text_image(text, height_mm, 10)[1]


def tile_size(bounds, scale, data=None, opt=None):
    """Размер шаблона на листе, мм: плата, поле под метки и подпись; не уже подписи."""
    w = (bounds[2] - bounds[0]) * scale + 2 * FRAME
    if data is not None:
        for t in ({"kind": "mask", "side": "top"}, {"kind": "mask", "side": "bottom"}):
            w = max(w, max(text_width(s, LABEL_H) for s in titles(data, t, opt)) + 2)
    h = (bounds[3] - bounds[1]) * scale + 2 * FRAME + LABEL
    return w, h


def draw_tile(page, x, y, tile, data, opt):
    """Шаблон tile = {"kind": "cu"|"mask", "side": "top"|"bottom"} в точке (x, y) листа."""
    bounds, s = data["bounds"], opt["scale"]
    side, kind = tile["side"], tile["kind"]
    mir = mirrored(side, opt.get("flip"))
    bw, bh = (bounds[2] - bounds[0]) * s, (bounds[3] - bounds[1]) * s
    tw, _ = tile_size(bounds, s, data, opt)
    ox, oy = x + (tw - bw) / 2, y + LABEL + FRAME           # плата по центру шаблона
    pen = Pen(page, bounds, ox, oy, s, mir)
    negative = kind == "cu" and opt["tech"] == "film"
    ink, paper = (WHITE, BLACK) if negative else (BLACK, WHITE)
    if negative:                                 # чёрное поле негатива чуть больше платы
        page.ops.append(("rect", BLACK, ox - BG_PAD, oy - BG_PAD, ox + bw + BG_PAD, oy + bh + BG_PAD))
    objects = data[side if kind == "cu" else side + "_mask"]
    draw_gerber(pen, objects, ink, paper)
    if kind == "cu" and opt.get("drill_marks", True):
        for hx, hy, d in data["holes"]:
            pen.circle(paper, hx, hy, drill_dot(d))
        for x0, y0, x1, y1, d in data["slots"]:
            pen.line(paper, [(x0, y0), (x1, y1)], drill_dot(d))
    for loop in data["outline"]:
        pen.line(ink, loop, OUTLINE_W / s)
    # метки совмещения — крестики в углах, вне платы (одинаковы при зеркале)
    arm = 2.5
    for cx, cy in ((ox - FRAME / 2, oy - FRAME / 2), (ox + bw + FRAME / 2, oy - FRAME / 2),
                   (ox - FRAME / 2, oy + bh + FRAME / 2), (ox + bw + FRAME / 2, oy + bh + FRAME / 2)):
        page.ops.append(("line", BLACK, [(cx - arm, cy), (cx + arm, cy)], 0.2))
        page.ops.append(("line", BLACK, [(cx, cy - arm), (cx, cy + arm)], 0.2))
    t1, t2 = titles(data, tile, opt)
    page.ops.append(("text", t1, ox - FRAME + 1, y, LABEL_H))
    page.ops.append(("text", t2, ox - FRAME + 1, y + LABEL_H * 1.35, LABEL_H))
    page.titles.append(t1 + " · " + t2)


def footer(page, opt):
    """Контрольная линейка 50 мм (настоящие 50 мм при любом масштабе шаблона) и напоминание."""
    x, y = MARGIN, page.h - MARGIN - 4
    page.ops.append(("line", BLACK, [(x, y), (x + 50, y)], 0.25))
    for k in range(6):
        t = 2.5 if k % 5 == 0 else 1.5
        page.ops.append(("line", BLACK, [(x + 10 * k, y - t), (x + 10 * k, y)], 0.2))
    scale = "1:1" if abs(opt["scale"] - 1) < 1e-9 else "%g %%" % (opt["scale"] * 100)
    page.ops.append(("text", "50 мм — проверьте линейкой. Шаблон %s, %s." % (scale, TECH_NAMES[opt["tech"]]),
                     x + 54, y - 6.4, 2.4))
    page.ops.append(("text", "Печать: масштаб 100 % («Фактический размер»), без подгонки под лист.",
                     x + 54, y - 3.0, 2.4))


def layout(tiles, sizes, paper):
    """Раскладка шаблонов по полкам. Возвращает [[(tile, x, y), ...] на лист] или None, если не влезает."""
    _, pw, ph = paper
    aw, ah = pw - 2 * MARGIN, ph - 2 * MARGIN - FOOTER
    pages, cur = [], []
    x = y = row_h = 0.0
    for t, (w, h) in zip(tiles, sizes):
        if w > aw or h > ah:
            return None
        if x > 0 and x + w > aw:                 # новая полка
            x, y, row_h = 0.0, y + row_h + GAP, 0.0
        if y + h > ah:                           # новый лист
            pages.append(cur)
            cur, x, y, row_h = [], 0.0, 0.0, 0.0
        cur.append((t, MARGIN + x, MARGIN + y))
        x += w + GAP
        row_h = max(row_h, h)
    if cur:
        pages.append(cur)
    return pages


def build_pages(data, opt):
    """Листы документа. Группы (медь, маска) начинаются с нового листа."""
    sides = ["top", "bottom"] if data["sides"] == "both" else [data["sides"]]
    copies = max(1, int(opt.get("copies", 1)))
    groups = [[{"kind": "cu", "side": sd} for _ in range(copies) for sd in sides]]
    if opt.get("mask") and opt["tech"] != "lut":
        groups.append([{"kind": "mask", "side": sd} for _ in range(copies) for sd in sides])
    size = tile_size(data["bounds"], opt["scale"], data, opt)
    best = None
    for paper in PAPERS:
        plans = [layout(g, [size] * len(g), paper) for g in groups]
        if any(p is None for p in plans):
            continue
        n = sum(len(p) for p in plans)
        # A3 — только если на A4 не влезает ни одной ориентацией
        if best is None or (paper[0] == best[0][0] and n < best[1]):
            best = (paper, n, plans)
    if best is None:
        raise RuntimeError("Плата %.0f × %.0f мм (в масштабе %g %%) не помещается даже на лист A3."
                           % (size[0] - 2 * FRAME, size[1] - 2 * FRAME - LABEL, opt["scale"] * 100))
    paper, _, plans = best
    pages = []
    for plan in plans:
        for placed in plan:
            pg = Page(paper[0], paper[1], paper[2])
            for t, x, y in placed:
                draw_tile(pg, x, y, t, data, opt)
            footer(pg, opt)
            pages.append(pg)
    return pages


def load(gdir, board, sides="auto"):
    """Прочитать Gerber и сверловку. sides — выбор пользователя ("auto" — по нарисованным слоям)."""
    lay = find_layers(gdir)
    found = detect_sides(lay)
    if found is None:
        raise RuntimeError("В Gerber нет рисунка ни на верхнем, ни на нижнем слое меди.")
    use = found if sides == "auto" else sides
    for sd in (["top", "bottom"] if use == "both" else [use]):
        if not lay[sd]:
            raise RuntimeError("Нет файла слоя «%s» в выгрузке Altium." % ("Top" if sd == "top" else "Bottom"))
    data = {"board": board, "sides": use, "found": found, "warnings": []}
    for key in ("top", "bottom", "top_mask", "bottom_mask"):
        data[key] = gerber.parse_file(lay[key]) if lay[key] else []
    data["outline"] = board_image.outline_loops(lay["outline"]) if lay["outline"] else []
    if not data["outline"]:
        data["warnings"].append("Контур платы (Mechanical 1/4) не найден — шаблон обрезан по рисунку меди.")
    data["holes"], data["slots"] = board_image.drill_holes(lay["drill"])
    pts = [p for lp in data["outline"] for p in lp]
    if pts:
        data["bounds"] = (min(p[0] for p in pts), min(p[1] for p in pts),
                          max(p[0] for p in pts), max(p[1] for p in pts))
    else:
        bb = [gerber.bounds(data[k]) for k in ("top", "bottom") if data[k]]
        data["bounds"] = (min(b[0] for b in bb), min(b[1] for b in bb), max(b[2] for b in bb), max(b[3] for b in bb))
    return data


def build(gdir, out_pdf, board, opt, log=print):
    """Gerber -> PDF шаблонов. opt: tech, sides, mask, scale, flip, drill_marks, copies.
    Возвращает {"pdf", "pages" (листы для предпросмотра), "sides", "found", "size_mm", "paper", "warnings"}."""
    data = load(gdir, board, opt.get("sides", "auto"))
    if opt.get("mask") and opt["tech"] != "lut":
        for sd in (["top", "bottom"] if data["sides"] == "both" else [data["sides"]]):
            if not data[sd + "_mask"]:
                data["warnings"].append("Нет слоя паяльной маски (%s) — страница маски без окон."
                                        % ("верх" if sd == "top" else "низ"))
    pages = build_pages(data, opt)
    write_pdf(pages, out_pdf)
    b = data["bounds"]
    size = (b[2] - b[0], b[3] - b[1])
    log("Шаблоны: %s, слои: %s, плата %.1f × %.1f мм, листов %d (%s)"
        % (TECH_NAMES[opt["tech"]], {"both": "оба", "top": "верхний", "bottom": "нижний"}[data["sides"]],
           size[0], size[1], len(pages), pages[0].paper + (" альбомный" if pages[0].w > pages[0].h else "")))
    return {"pdf": out_pdf, "pages": pages, "sides": data["sides"], "found": data["found"],
            "size_mm": size, "paper": pages[0].paper, "warnings": data["warnings"]}


# ---------------------------------------------------------------------------
# Надписи: картинка 1 бит (в PDF — маска изображения, в предпросмотре — просто картинка)
# ---------------------------------------------------------------------------

_FONTS = {}


def _font(px):
    if px not in _FONTS:
        try:
            _FONTS[px] = ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"),
                                                         "Fonts", "arial.ttf"), px)
        except OSError:
            _FONTS[px] = ImageFont.load_default()
    return _FONTS[px]


def text_image(text, height_mm, px_per_mm):
    """Строка -> картинка '1' (0 — буква) и её размер в мм."""
    px = max(6, int(round(height_mm * px_per_mm)))
    f = _font(px)
    l, t, r, b = f.getbbox(text)
    img = Image.new("1", (max(1, r), max(1, int(px * 1.25))), 1)
    ImageDraw.Draw(img).text((0, 0), text, font=f, fill=0)
    return img, img.width / px_per_mm, img.height / px_per_mm


# ---------------------------------------------------------------------------
# PDF (векторный)
# ---------------------------------------------------------------------------

PT = 72.0 / 25.4
TEXT_PPMM = 24          # разрешение надписей в PDF, точек на мм (~600 dpi)
KAPPA = 0.5522847498


def _n(v):
    return ("%.3f" % v).rstrip("0").rstrip(".")


def write_pdf(pages, path):
    objs = []                                    # тела объектов; номер = индекс + 1

    def add(body):
        objs.append(body)
        return len(objs)

    catalog = add(None)
    pages_id = add(None)
    kids = []
    for pg in pages:
        H = pg.h * PT
        xy = lambda x, y: "%s %s" % (_n(x * PT), _n(H - y * PT))      # noqa: E731
        out, images = ["1 J 1 j"], {}
        color = None
        for op in pg.ops:
            kind = op[0]
            if kind == "text":
                _, txt, x, y, hmm = op
                img, wmm, hm = text_image(txt, hmm, TEXT_PPMM)
                name = "T%d" % len(images)
                data = zlib.compress(img.tobytes())
                images[name] = add(("<< /Type /XObject /Subtype /Image /Width %d /Height %d /ImageMask true "
                                    "/BitsPerComponent 1 /Filter /FlateDecode /Length %d >>"
                                    % (img.width, img.height, len(data)), data))
                if color != BLACK:
                    out.append("0 g 0 G")
                    color = BLACK
                out.append("q %s 0 0 %s %s cm /%s Do Q" % (_n(wmm * PT), _n(hm * PT), xy(x, y + hm), name))
                continue
            c = op[1]
            if c != color:
                out.append("%d g %d G" % (c, c))
                color = c
            if kind == "poly":
                pts = op[2]
                out.append(" ".join(["%s m" % xy(*pts[0])] + ["%s l" % xy(*p) for p in pts[1:]]) + " h f")
            elif kind == "rect":
                _, _, x0, y0, x1, y1 = op
                out.append("%s %s %s %s re f" % (_n(x0 * PT), _n(H - y1 * PT), _n((x1 - x0) * PT),
                                                 _n((y1 - y0) * PT)))
            elif kind == "circle":
                _, _, cx, cy, d = op
                r = d / 2
                k = r * KAPPA
                p = lambda dx, dy: xy(cx + dx, cy + dy)                   # noqa: E731
                out.append("%s m %s %s %s c %s %s %s c %s %s %s c %s %s %s c f" % (
                    p(r, 0), p(r, k), p(k, r), p(0, r), p(-k, r), p(-r, k), p(-r, 0),
                    p(-r, -k), p(-k, -r), p(0, -r), p(k, -r), p(r, -k), p(r, 0)))
            elif kind == "line":
                _, _, pts, w = op
                out.append("%s w " % _n(w * PT) + " ".join(["%s m" % xy(*pts[0])] +
                                                           ["%s l" % xy(*q) for q in pts[1:]]) + " S")
        content = zlib.compress("\n".join(out).encode("ascii"))
        cid = add(("<< /Filter /FlateDecode /Length %d >>" % len(content), content))
        res = " ".join("/%s %d 0 R" % (k, v) for k, v in images.items())
        kids.append(add("<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %s %s] /Contents %d 0 R "
                        "/Resources << /XObject << %s >> >> >>" % (pages_id, _n(pg.w * PT), _n(H), cid, res)))
    objs[catalog - 1] = "<< /Type /Catalog /Pages %d 0 R /ViewerPreferences << /PrintScaling /None >> >>" % pages_id
    objs[pages_id - 1] = "<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join("%d 0 R" % k for k in kids),
                                                                      len(kids))
    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(buf))
        buf += b"%d 0 obj\n" % i
        if isinstance(body, tuple):
            buf += body[0].encode("ascii") + b"\nstream\n" + body[1] + b"\nendstream"
        else:
            buf += body.encode("ascii")
        buf += b"\nendobj\n"
    xref = len(buf)
    buf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for o in offsets:
        buf += b"%010d 00000 n \n" % o
    buf += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, xref)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(bytes(buf))


# ---------------------------------------------------------------------------
# Картинка листа (предпросмотр, подсказки)
# ---------------------------------------------------------------------------

def render(page, px_per_mm=4.0, ss=2):
    """Лист -> картинка 'L' (белая бумага). ss — во сколько раз крупнее рисовать для сглаживания."""
    k = px_per_mm * ss
    img = Image.new("L", (int(page.w * k), int(page.h * k)), 255)
    d = ImageDraw.Draw(img)
    g = lambda c: 0 if c == BLACK else 255                                # noqa: E731
    P = lambda x, y: (x * k, y * k)                                       # noqa: E731
    for op in page.ops:
        kind = op[0]
        if kind == "text":
            _, txt, x, y, hmm = op
            t, _, _ = text_image(txt, hmm, k)
            img.paste(0, (int(x * k), int(y * k)), t.point(lambda v: 255 if v == 0 else 0).convert("1"))
        elif kind == "poly":
            d.polygon([P(*p) for p in op[2]], fill=g(op[1]))
        elif kind == "rect":
            _, c, x0, y0, x1, y1 = op
            d.rectangle((x0 * k, y0 * k, x1 * k, y1 * k), fill=g(c))
        elif kind == "circle":
            _, c, cx, cy, dd = op
            r = max(dd * k / 2, 0.5)
            d.ellipse((cx * k - r, cy * k - r, cx * k + r, cy * k + r), fill=g(c))
        elif kind == "line":
            _, c, pts, w = op
            wp = max(1, int(round(w * k)))
            d.line([P(*p) for p in pts], fill=g(c), width=wp, joint="curve")
            if wp > 2:
                for x, y in (pts[0], pts[-1]):
                    r = w * k / 2
                    d.ellipse((x * k - r, y * k - r, x * k + r, y * k + r), fill=g(c))
    if ss > 1:
        img = img.resize((img.width // ss, img.height // ss), Image.LANCZOS)
    return img
