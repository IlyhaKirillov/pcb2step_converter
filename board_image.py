# -*- coding: utf-8 -*-
"""
Картинки для раздела Assembly: плата сверху и снизу (PNG из Gerber и сверловки) и картинки
компонентов (вид сверху или снизу на 3D-модели из STEP Altium).

Gerber рисуется прямо в пиксели (Pillow), без OpenCASCADE: это быстро, а полярность слоёв
(%LPD/%LPC) учитывается сама — объекты рисуются по порядку светлым или тёмным.
Координаты везде в мм от начала координат платы — те же, что у компонентов (DumpAssembly)
и у тел в STEP Altium. Плата снизу рисуется зеркально (как её видно, если перевернуть).
"""

import glob
import math
import os
import re

from PIL import Image, ImageChops, ImageDraw

import gerber

SS = 2              # плата рисуется в SS раз крупнее и уменьшается — сглаженные края
SS_PART = 3         # то же для компонентов (они мелкие)


def _rgb255(c):
    return tuple(max(0, min(255, int(round(v * 255)))) for v in c[:3])


def lighter(rgb, k):
    return tuple(v + (1.0 - v) * k for v in rgb)


class View:
    """Перевод мм -> пиксели для прямоугольника bounds (x0, y0, x1, y1) при scale пикс/мм.
    mirror — вид снизу (ось X отражена)."""

    def __init__(self, bounds, scale, mirror=False):
        self.x0, self.y0, self.x1, self.y1 = bounds
        self.k = scale
        self.mirror = mirror
        self.w = max(1, int(math.ceil((self.x1 - self.x0) * scale)))
        self.h = max(1, int(math.ceil((self.y1 - self.y0) * scale)))

    def pt(self, x, y):
        px = (self.x1 - x) if self.mirror else (x - self.x0)
        return (px * self.k, (self.y1 - y) * self.k)

    def new(self):
        return Image.new("L", (self.w, self.h), 0)


# ---------------------------------------------------------------------------
# Gerber -> маска (255 — есть рисунок)
# ---------------------------------------------------------------------------

def _rot(pt, deg):
    a = math.radians(deg)
    return (pt[0] * math.cos(a) - pt[1] * math.sin(a), pt[0] * math.sin(a) + pt[1] * math.cos(a))


def _circle(d, v, x, y, dia, fill):
    cx, cy = v.pt(x, y)
    r = max(dia * v.k / 2, 0.5)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill)


def _poly(d, v, pts, fill):
    if len(pts) >= 3:
        d.polygon([v.pt(x, y) for x, y in pts], fill=fill)


def _stroke(d, v, segs, width, fill):
    w = max(1, int(round(width * v.k)))
    for s in segs:
        pts = gerber._seg_points(s, 5.0)
        d.line([v.pt(x, y) for x, y in pts], fill=fill, width=w, joint="curve")
        for x, y in (pts[0], pts[-1]):          # круглые концы
            _circle(d, v, x, y, width, fill)


def _flash(d, v, ap, at, fill):
    x, y = at
    p = ap.params
    if ap.kind == "C":
        _circle(d, v, x, y, p[0], fill)
    elif ap.kind == "R":
        _poly(d, v, [(x - p[0] / 2, y - p[1] / 2), (x + p[0] / 2, y - p[1] / 2),
                     (x + p[0] / 2, y + p[1] / 2), (x - p[0] / 2, y + p[1] / 2)], fill)
    elif ap.kind == "O":
        w, h = p[0], p[1]
        r = min(w, h) / 2
        if w > h:
            _stroke(d, v, [("L", (x - w / 2 + r, y), (x + w / 2 - r, y))], 2 * r, fill)
        else:
            _stroke(d, v, [("L", (x, y - h / 2 + r), (x, y + h / 2 - r))], 2 * r, fill)
    elif ap.kind == "P":
        n, rot = int(p[1]), (p[2] if len(p) > 2 else 0.0)
        _poly(d, v, [(x + p[0] / 2 * math.cos(math.radians(rot + 360.0 * k / n)),
                      y + p[0] / 2 * math.sin(math.radians(rot + 360.0 * k / n))) for k in range(n)], fill)
    else:                                        # макрос
        for code, f in ap.macro:
            ff = fill if f[0] >= 0.5 else 255 - fill
            if code == 1:
                _, dd, cx, cy, rot = f
                cx, cy = _rot((cx, cy), rot)
                _circle(d, v, x + cx, y + cy, dd, ff)
            elif code == 21:
                _, w, h, cx, cy, rot = f
                q = [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy + h / 2), (cx - w / 2, cy + h / 2)]
                _poly(d, v, [(x + a, y + b) for a, b in (_rot(t, rot) for t in q)], ff)
            elif code == 20:
                _, w, xs, ys, xe, ye, rot = f
                ang = math.atan2(ye - ys, xe - xs)
                nx, ny = -math.sin(ang) * w / 2, math.cos(ang) * w / 2
                q = [(xs + nx, ys + ny), (xe + nx, ye + ny), (xe - nx, ye - ny), (xs - nx, ys - ny)]
                _poly(d, v, [(x + a, y + b) for a, b in (_rot(t, rot) for t in q)], ff)
            elif code == 4:
                _, pts, rot = f
                _poly(d, v, [(x + a, y + b) for a, b in (_rot(t, rot) for t in pts)], ff)
            elif code == 5:
                _, n, cx, cy, dd, rot = f
                q = [(cx + dd / 2 * math.cos(2 * math.pi * k / n), cy + dd / 2 * math.sin(2 * math.pi * k / n))
                     for k in range(n)]
                _poly(d, v, [(x + a, y + b) for a, b in (_rot(t, rot) for t in q)], ff)


def gerber_mask(path, v):
    """Файл Gerber -> маска 'L' размера вида v. Нет файла — пустая маска."""
    img = v.new()
    if not path:
        return img
    d = ImageDraw.Draw(img)
    for o in gerber.parse_file(path):
        fill = 255 if o["pol"] == "D" else 0
        if o["kind"] == "flash":
            _flash(d, v, o["ap"], o["at"], fill)
        elif o["kind"] == "stroke":
            ap = o["ap"]
            w = ap.params[0] if ap.kind == "C" else (min(ap.params[:2]) if ap.params else 0.1)
            _stroke(d, v, o["segs"], w, fill)
        else:
            for cont in o["contours"]:
                pts = []
                for s in cont:
                    sp = gerber._seg_points(s, 5.0)
                    pts += sp if not pts else sp[1:]
                _poly(d, v, pts, fill)
    return img


# ---------------------------------------------------------------------------
# Контур платы и отверстия
# ---------------------------------------------------------------------------

def outline_loops(path):
    """Контур платы (Gerber профиля) -> список замкнутых ломаных [(x, y), ...]. Линии собираются
    в цепочки по совпадающим концам (допуск 0.01 мм)."""
    segs = []
    for o in gerber.parse_file(path):
        if o["kind"] == "stroke":
            segs += [gerber._seg_points(s, 5.0) for s in o["segs"]]
        elif o["kind"] == "region":
            for cont in o["contours"]:
                segs += [gerber._seg_points(s, 5.0) for s in cont]

    def same(a, b):
        return abs(a[0] - b[0]) < 0.01 and abs(a[1] - b[1]) < 0.01
    loops = []
    while segs:
        chain = list(segs.pop())
        grown = True
        while grown and not same(chain[0], chain[-1]):
            grown = False
            for i, s in enumerate(segs):
                if same(s[0], chain[-1]):
                    chain += s[1:]
                elif same(s[-1], chain[-1]):
                    chain += list(reversed(s))[1:]
                else:
                    continue
                segs.pop(i)
                grown = True
                break
        if len(chain) >= 4 and same(chain[0], chain[-1]):
            loops.append(chain)
    return loops


def _excellon_num(s, int_d, dec_d, lz):
    """Число Excellon: с точкой — как есть; LZ — первые int_d цифр целая часть; TZ — последние dec_d дробь."""
    if "." in s:
        return float(s)
    neg = s.startswith("-")
    s = s.lstrip("+-")
    if lz:
        # конечные нули отброшены: "009" при 4:4 — это 0090.0000 = 90 мм, "01" — 0100 = 100 мм
        s = s.ljust(int_d + dec_d, "0")
        v = float(s[:int_d] + "." + s[int_d:])
    else:
        v = int(s) / 10 ** dec_d
    return -v if neg else v


def drill_holes(paths):
    """Отверстия из файлов сверловки: [(x, y, диаметр)], пазы (G85) — [(x0, y0, x1, y1, ширина)]."""
    holes, slots = [], []
    for p in paths:
        try:
            with open(p, encoding="latin-1") as f:
                lines = [l.strip() for l in f]
        except OSError:
            continue
        int_d, dec_d, lz, inch = 4, 4, True, False
        tools, cur, body = {}, None, False
        x = y = 0.0
        for l in lines:
            m = re.match(r";FILE_FORMAT=(\d):(\d)", l)
            if m:
                int_d, dec_d = int(m.group(1)), int(m.group(2))
            if l.startswith(("METRIC", "INCH")):
                inch = l.startswith("INCH")
                lz = ",TZ" not in l               # Altium: LZ — ведущие нули есть, конечные убраны
            m = re.match(r"T(\d+)(?:F\d+)?(?:S\d+)?C([\d.]+)", l)
            if m and not body:
                tools[int(m.group(1))] = float(m.group(2)) * (25.4 if inch else 1.0)
                continue
            if l == "%" or l.startswith("M95"):
                body = True
                continue
            m = re.match(r"T(\d+)$", l)
            if body and m:
                cur = tools.get(int(m.group(1)))
                continue
            if body and cur and l[:1] in "XY":
                k = 25.4 if inch else 1.0
                parts = l.split("G85")
                pts = []
                for part in parts:
                    mx = re.search(r"X([+-]?[\d.]+)", part)
                    my = re.search(r"Y([+-]?[\d.]+)", part)
                    if mx:
                        x = _excellon_num(mx.group(1), int_d, dec_d, lz) * k
                    if my:
                        y = _excellon_num(my.group(1), int_d, dec_d, lz) * k
                    pts.append((x, y))
                if len(pts) == 2:
                    slots.append((pts[0][0], pts[0][1], pts[1][0], pts[1][1], cur))
                else:
                    holes.append((x, y, cur))
    return holes, slots


# ---------------------------------------------------------------------------
# Плата целиком
# ---------------------------------------------------------------------------

def _is_excellon(path):
    try:
        with open(path, encoding="latin-1") as f:
            return f.read(16).lstrip().startswith("M48")
    except OSError:
        return False


def find_layers(gerber_dir):
    """Файлы слоёв в папке выгрузки Altium (с подпапками)."""
    def one(*exts):
        for e in exts:
            f = glob.glob(os.path.join(gerber_dir, "**", "*." + e), recursive=True)
            if f:
                return f[0]
        return None
    drills = [f for f in glob.glob(os.path.join(gerber_dir, "**", "*.TXT"), recursive=True) if _is_excellon(f)]
    return {"top": {"cu": one("GTL"), "mask": one("GTS"), "silk": one("GTO")},
            "bottom": {"cu": one("GBL"), "mask": one("GBS"), "silk": one("GBO")},
            # .GM — профиль платы (PlotBoardProfile), иначе контур на механических слоях
            "outline": one("GM", "GM4", "GM1", "GKO"), "drill": drills}


def board_bounds(layers):
    """Габарит платы по контуру, мм (x0, y0, x1, y1)."""
    loops = outline_loops(layers["outline"]) if layers["outline"] else []
    pts = [p for lp in loops for p in lp]
    if not pts:
        b = gerber.bounds(gerber.parse_file(layers["top"]["cu"] or layers["bottom"]["cu"]))
        return b
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def render_board(layers, side, scale, colors):
    """PNG платы (RGBA, прозрачно вне платы и в отверстиях). side — "top" или "bottom".
    colors: board (маска), copper (медь под маской — светлее маски), pads (открытая медь),
    substrate (стеклотекстолит в окнах маски), silk."""
    b = board_bounds(layers)
    v = View(b, scale * SS, mirror=(side == "bottom"))
    # плата: заливка контуров с чередованием (внешний контур — плата, вложенный — вырез)
    board = v.new()
    loops = outline_loops(layers["outline"]) if layers["outline"] else []
    if loops:
        for lp in loops:
            one = v.new()
            ImageDraw.Draw(one).polygon([v.pt(x, y) for x, y in lp], fill=255)
            board = ImageChops.logical_xor(board.convert("1"), one.convert("1")).convert("L")
    else:
        board = Image.new("L", (v.w, v.h), 255)
    holes, slots = drill_holes(layers["drill"])
    d = ImageDraw.Draw(board)
    for x, y, dia in holes:
        _circle(d, v, x, y, dia, 0)
    for x0, y0, x1, y1, dia in slots:
        _stroke(d, v, [("L", (x0, y0), (x1, y1))], dia, 0)

    L = layers[side]
    cu, mask, silk = (gerber_mask(L[k], v) for k in ("cu", "mask", "silk"))
    img = Image.new("RGB", (v.w, v.h), _rgb255(colors["board"]))
    img.paste(_rgb255(colors["copper"]), mask=cu)
    img.paste(_rgb255(colors["substrate"]), mask=mask)
    img.paste(_rgb255(colors["pads"]), mask=ImageChops.multiply(cu, mask))
    img.paste(_rgb255(colors["silk"]), mask=ImageChops.subtract(silk, mask))
    img.putalpha(board)
    out = img.resize((max(1, v.w // SS), max(1, v.h // SS)), Image.LANCZOS)
    return out, b


# ---------------------------------------------------------------------------
# Компоненты: 3D-модель -> картинка
# ---------------------------------------------------------------------------

def assign_solids(solids, comps):
    """Тела STEP -> компоненты по положению: центр тела в плане внутри габарита компонента
    (с запасом 0.3 мм), из нескольких — наименьший габарит. Сторона компонента — из Altium;
    по высоте тела она только уточняет выбор, если сверху и снизу в одном месте два компонента
    (у выводных деталей ноги уходят под плату, и центр тела бывает ниже платы).
    Плату (самое большое тело) и тела вне компонентов пропускает.
    Возвращает ({обозначение: [тела]}, число непривязанных, (низ платы z, верх платы z))."""
    if not solids:
        return {}, 0, (0.0, 0.0)
    area = lambda bb: (bb[3] - bb[0]) * (bb[4] - bb[1])
    board = max(solids, key=lambda s: area(s["bbox"]))
    zb, zt = board["bbox"][2], board["bbox"][5]
    boxes = [(k, c["box"], c.get("side", 0)) for k, c in comps.items() if "box" in c]
    out, lost = {}, 0
    for s in solids:
        if s is board:
            continue
        bb = s["bbox"]
        cx, cy = (bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2
        # 0 — тело больше выше платы, 1 — ниже
        guess = 0 if bb[5] - zt >= zb - bb[2] else 1
        best = None
        for k, (x0, y0, x1, y1), sd in boxes:
            if x0 - 0.3 <= cx <= x1 + 0.3 and y0 - 0.3 <= cy <= y1 + 0.3:
                key = (sd != guess, (x1 - x0) * (y1 - y0))
                if best is None or key < best[0]:
                    best = (key, k)
        if best:
            out.setdefault(best[1], []).append(s)
        else:
            lost += 1
    return out, lost, (zb, zt)


def render_part(solids, side, scale, board_z):
    """Вид на тела компонента сверху (side 0) или снизу (1) -> (RGBA, (x0, y0, x1, y1) мм) или None.
    board_z — (низ, верх) платы: то, что за платой (ноги выводных деталей), не рисуется."""
    zb, zt = board_z
    if side == 1:
        tris = [t for s in solids for t in s["tris"] if min(p[2] for p in t[0]) < zb - 1e-3]
    else:
        tris = [t for s in solids for t in s["tris"] if max(p[2] for p in t[0]) > zt + 1e-3]
    if not tris:
        return None
    x0 = min(p[0] for t in tris for p in t[0])
    y0 = min(p[1] for t in tris for p in t[0])
    x1 = max(p[0] for t in tris for p in t[0])
    y1 = max(p[1] for t in tris for p in t[0])
    v = View((x0, y0, x1, y1), scale * SS_PART, mirror=(side == 1))
    img = Image.new("RGBA", (v.w, v.h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    up = -1.0 if side == 1 else 1.0
    lx, ly, lz = -0.35, 0.45, 0.82 * up                 # свет сверху-слева со стороны взгляда
    # ближние к зрителю треугольники рисуются последними
    tris.sort(key=lambda t: up * max(p[2] for p in t[0]) + up * 1e-3 * sum(p[2] for p in t[0]))
    for (a, b, c), rgb in tris:
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        wx, wy, wz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * wz - uz * wy, uz * wx - ux * wz, ux * wy - uy * wx
        n = math.sqrt(nx * nx + ny * ny + nz * nz)
        if n < 1e-12:
            continue
        if up * nz / n < -0.05:                         # грань смотрит от зрителя
            continue
        k = 0.5 + 0.5 * max(0.0, (nx * lx + ny * ly + nz * lz) / n)
        col = _rgb255(tuple(min(1.0, ch * k + 0.04) for ch in rgb)) + (255,)
        d.polygon([v.pt(p[0], p[1]) for p in (a, b, c)], fill=col, outline=col)
    out = img.resize((max(1, v.w // SS_PART), max(1, v.h // SS_PART)), Image.LANCZOS)
    return out, (x0, y0, x1, y1)


def png_bytes(img, colors=32):
    """PNG с палитрой: у платы мало цветов, файл меньше в 5–7 раз (LED Board 2025: 1.6 МБ -> 0.22 МБ).
    colors=None — без палитры."""
    import io
    if colors:
        img = img.quantize(colors, method=Image.Quantize.FASTOCTREE)
    b = io.BytesIO()
    img.save(b, "PNG", optimize=True)
    return b.getvalue()
