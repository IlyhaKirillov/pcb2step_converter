# -*- coding: utf-8 -*-
"""
Чтение Gerber RS-274X (в объёме, который выдаёт Altium Designer) и построение
плоских граней OpenCASCADE (через geo.py, пакет OCP).

Поддерживается:
  - %FS, %MO, G70/G71 (единицы), %AD с апертурами C, R, O, P и макросами (%AM)
    с примитивами 1 (круг), 4 (контур), 5 (многоугольник), 20 и 21 (прямоугольники);
  - D01 / D02 / D03, G01 / G02 / G03, G74 / G75, регионы G36 / G37;
  - полярность %LPD / %LPC.
Не поддерживается (Altium это обычно не выдаёт): %SR (step & repeat), %LM/%LR/%LS,
переменные с арифметикой в макросах.

Результат parse_file(): список объектов в порядке файла. Каждый объект — словарь
  {"pol": "D" | "C", "kind": "stroke" | "flash" | "region", ...}
build_faces() превращает список в одну плоскую форму (z = 0) с учётом полярности.
"""

import math
import re

import geo

EPS = 1e-6


# ---------------------------------------------------------------------------
# Разбор текста
# ---------------------------------------------------------------------------

def _tokens(text):
    """Делит файл на команды: расширенные (%...%) и обычные (до '*')."""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \r\n\t":
            i += 1
        elif c == "%":
            j = text.index("%", i + 1)
            yield ("ext", text[i + 1:j])
            i = j + 1
        else:
            j = text.index("*", i)
            yield ("word", text[i:j].strip())
            i = j + 1


class Aperture:
    def __init__(self, kind, params, macro=None):
        self.kind = kind          # "C", "R", "O", "P" или "M" (макрос)
        self.params = params      # числа в мм
        self.macro = macro        # список примитивов для макроса


def parse_file(path):
    with open(path, encoding="latin-1") as f:
        text = f.read()

    scale = 1.0                   # мм на единицу файла
    int_d, dec_d = 3, 5           # формат координат
    zero_mode = "L"
    apertures = {}
    macros = {}
    cur_ap = None
    interp = 1                    # 1 = линия, 2 = дуга по часовой, 3 = против
    multi_quadrant = True
    polarity = "D"
    region = None                 # список контуров, пока активен G36
    contour = None                # текущий контур региона: список сегментов
    stroke = None                 # текущая полилиния штриха
    x = y = 0.0
    objects = []

    def coord(s):
        if s is None:
            return None
        neg = s.startswith("-")
        s = s.lstrip("+-")
        if zero_mode == "T":
            s = s.ljust(int_d + dec_d, "0")
        v = int(s) / (10 ** dec_d) * scale
        return -v if neg else v

    def end_stroke():
        nonlocal stroke
        if stroke is not None:
            objects.append(stroke)
            stroke = None

    def end_contour():
        nonlocal contour
        if contour:
            region.append(contour)
        contour = None

    for kind, cmd in _tokens(text):
        if kind == "ext":
            parts = [p.strip() for p in cmd.split("*") if p.strip()]
            if not parts:
                continue
            head = parts[0]
            if head.startswith("FS"):
                m = re.match(r"FS([LT])([AI])X(\d)(\d)Y(\d)(\d)", head)
                zero_mode = m.group(1)
                int_d, dec_d = int(m.group(3)), int(m.group(4))
            elif head.startswith("MO"):
                scale = 25.4 if head[2:4] == "IN" else 1.0
            elif head.startswith("AM"):
                macros[head[2:]] = parts[1:]
            elif head.startswith("AD"):
                m = re.match(r"ADD(\d+)([A-Za-z_.$0-9]+?)(?:,(.*))?$", head)
                num, name, args = int(m.group(1)), m.group(2), m.group(3)
                vals = [float(a) for a in args.split("X")] if args else []
                if name in ("C", "R", "O", "P"):
                    k = 2 if name == "P" else len(vals)   # у P второй параметр — число вершин
                    params = [v * scale if (name != "P" or i not in (1, 2)) else v
                              for i, v in enumerate(vals)]
                    apertures[num] = Aperture(name, params)
                else:
                    apertures[num] = Aperture("M", vals, _parse_macro(macros[name], vals, scale))
            elif head.startswith("LP"):
                end_stroke()
                polarity = "C" if head[2] == "C" else "D"
            elif head.startswith("SR") and head != "SR":
                raise NotImplementedError("Step & repeat (%SR) не поддерживается: " + head)
            continue

        # обычная команда
        if not cmd or cmd.startswith("G04"):
            continue
        if cmd.startswith("M02") or cmd.startswith("M00"):
            break
        for g in re.findall(r"G0*(\d+)", cmd):
            g = int(g)
            if g in (1, 2, 3):
                interp = g
            elif g == 36:
                end_stroke()
                region, contour = [], None
            elif g == 37:
                end_contour()
                if region:
                    objects.append({"pol": polarity, "kind": "region", "contours": region})
                region = None
            elif g == 74:
                multi_quadrant = False
            elif g == 75:
                multi_quadrant = True
            elif g == 70:
                scale = 25.4
            elif g == 71:
                scale = 1.0
        mx = re.search(r"X([+-]?\d+)", cmd)
        my = re.search(r"Y([+-]?\d+)", cmd)
        mi = re.search(r"I([+-]?\d+)", cmd)
        mj = re.search(r"J([+-]?\d+)", cmd)
        md = re.search(r"D0*(\d+)$", cmd)
        nx = coord(mx.group(1)) if mx else x
        ny = coord(my.group(1)) if my else y
        ci = coord(mi.group(1)) if mi else 0.0
        cj = coord(mj.group(1)) if mj else 0.0
        if not md:
            continue
        d = int(md.group(1))
        if d >= 10:                      # выбор апертуры
            end_stroke()
            cur_ap = d
            continue
        if d == 1:                       # провести
            seg = _segment(interp, multi_quadrant, (x, y), (nx, ny), (ci, cj))
            if region is not None:
                if contour is None:
                    contour = []
                contour.append(seg)
            else:
                if stroke is None:
                    stroke = {"pol": polarity, "kind": "stroke", "ap": apertures[cur_ap], "segs": []}
                stroke["segs"].append(seg)
        elif d == 2:                     # переместить
            if region is not None:
                end_contour()
            else:
                end_stroke()
        elif d == 3:                     # засветить апертурой
            end_stroke()
            objects.append({"pol": polarity, "kind": "flash", "ap": apertures[cur_ap], "at": (nx, ny)})
        x, y = nx, ny
    end_stroke()
    return objects


def _segment(interp, multi_quadrant, p0, p1, ij):
    """Сегмент ('L', p0, p1) или ('A', p0, p1, центр, ccw)."""
    if interp == 1:
        return ("L", p0, p1)
    ccw = interp == 3
    if multi_quadrant:
        c = (p0[0] + ij[0], p0[1] + ij[1])
    else:
        # G74: знаки I/J не заданы, перебираем 4 варианта и берём центр,
        # равноудалённый от концов с дугой не больше 90 градусов
        best = None
        for sx in (1, -1):
            for sy in (1, -1):
                c = (p0[0] + sx * abs(ij[0]), p0[1] + sy * abs(ij[1]))
                r0 = math.hypot(p0[0] - c[0], p0[1] - c[1])
                r1 = math.hypot(p1[0] - c[0], p1[1] - c[1])
                sweep = _sweep(p0, p1, c, ccw)
                if sweep <= math.pi / 2 + 1e-6:
                    err = abs(r0 - r1)
                    if best is None or err < best[0]:
                        best = (err, c)
        c = best[1] if best else (p0[0] + ij[0], p0[1] + ij[1])
    return ("A", p0, p1, c, ccw)


def _sweep(p0, p1, c, ccw):
    a0 = math.atan2(p0[1] - c[1], p0[0] - c[0])
    a1 = math.atan2(p1[1] - c[1], p1[0] - c[0])
    s = (a1 - a0) if ccw else (a0 - a1)
    while s <= EPS:
        s += 2 * math.pi
    return s


def _parse_macro(lines, args, scale):
    """Макрос апертуры -> список примитивов с числами в мм.
    Поддерживается подстановка $1, $2 ... без арифметики (так пишет Altium)."""
    prims = []
    for ln in lines:
        if ln.startswith("0"):           # комментарий
            continue
        for k, v in enumerate(args, start=1):
            ln = ln.replace("$%d" % k, repr(v))
        f = [float(t) for t in ln.split(",")]
        code = int(f[0])
        prims.append((code, f[1:]))
    out = []
    for code, f in prims:
        if code == 1:      # exp, d, cx, cy [, rot]
            out.append((1, [f[0], f[1] * scale, f[2] * scale, f[3] * scale, f[4] if len(f) > 4 else 0.0]))
        elif code == 20:   # exp, w, xs, ys, xe, ye, rot
            out.append((20, [f[0]] + [v * scale for v in f[1:6]] + [f[6]]))
        elif code == 21:   # exp, w, h, cx, cy, rot
            out.append((21, [f[0]] + [v * scale for v in f[1:5]] + [f[5]]))
        elif code == 4:    # exp, n, x0, y0, ..., xn, yn, rot
            n = int(f[1])
            pts = [(f[2 + 2 * i] * scale, f[3 + 2 * i] * scale) for i in range(n + 1)]
            out.append((4, [f[0], pts, f[2 + 2 * (n + 1)]]))
        elif code == 5:    # exp, n, cx, cy, d, rot
            out.append((5, [f[0], int(f[1]), f[2] * scale, f[3] * scale, f[4] * scale, f[5]]))
        else:
            raise NotImplementedError("Примитив макроса %d не поддерживается" % code)
    return out


# ---------------------------------------------------------------------------
# Геометрия (OpenCASCADE через geo.py)
# ---------------------------------------------------------------------------

def _rot(pt, deg):
    a = math.radians(deg)
    return (pt[0] * math.cos(a) - pt[1] * math.sin(a), pt[0] * math.sin(a) + pt[1] * math.cos(a))


def _poly_face(pts):
    return geo.polygon_face(pts)


def _disk(cx, cy, d):
    return geo.disk(cx, cy, d)


def _arc_mid(p0, p1, c, ccw):
    r = math.hypot(p0[0] - c[0], p0[1] - c[1])
    a0 = math.atan2(p0[1] - c[1], p0[0] - c[0])
    s = _sweep(p0, p1, c, ccw)
    am = a0 + (s / 2 if ccw else -s / 2)
    return (c[0] + r * math.cos(am), c[1] + r * math.sin(am))


def _edge(seg):
    if seg[0] == "L":
        if math.hypot(seg[2][0] - seg[1][0], seg[2][1] - seg[1][1]) < EPS:
            return None
        return geo.line_edge(seg[1], seg[2])
    _, p0, p1, c, ccw = seg
    r = math.hypot(p0[0] - c[0], p0[1] - c[1])
    if r < EPS:
        return None
    if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < EPS:
        return geo.circle_edge(c[0], c[1], r, ccw)
    return geo.arc3_edge(p0, _arc_mid(p0, p1, c, ccw), p1)


def _seg_points(seg, step_deg=10.0):
    """Точки сегмента (для дуг — с шагом), нужны для штрихов прямоугольной апертурой."""
    if seg[0] == "L":
        return [seg[1], seg[2]]
    _, p0, p1, c, ccw = seg
    r = math.hypot(p0[0] - c[0], p0[1] - c[1])
    a0 = math.atan2(p0[1] - c[1], p0[0] - c[0])
    s = _sweep(p0, p1, c, ccw)
    n = max(2, int(math.degrees(s) / step_deg) + 1)
    sign = 1 if ccw else -1
    return [(c[0] + r * math.cos(a0 + sign * s * k / n), c[1] + r * math.sin(a0 + sign * s * k / n))
            for k in range(n + 1)]


def _hull(points):
    """Выпуклая оболочка (алгоритм Эндрю)."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _stadium(p0, p1, r):
    """Отрезок, проведённый круглой апертурой радиуса r: прямоугольник с полукругами."""
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    L = math.hypot(dx, dy)
    if L < EPS:
        return _disk(p0[0], p0[1], 2 * r)
    nx, ny = -dy / L * r, dx / L * r          # нормаль длиной r
    ux, uy = dx / L * r, dy / L * r           # направление длиной r
    a = (p0[0] + nx, p0[1] + ny)
    b = (p1[0] + nx, p1[1] + ny)
    c = (p1[0] - nx, p1[1] - ny)
    e = (p0[0] - nx, p0[1] - ny)
    w = geo.wire([geo.line_edge(a, b), geo.arc3_edge(b, (p1[0] + ux, p1[1] + uy), c),
                  geo.line_edge(c, e), geo.arc3_edge(e, (p0[0] - ux, p0[1] - uy), a)])
    return geo.face_from_wire(w)


def _arc_band(seg, r):
    """Дуга, проведённая круглой апертурой: кольцевой сектор с круглыми концами."""
    _, p0, p1, c, ccw = seg
    R = math.hypot(p0[0] - c[0], p0[1] - c[1])
    full = math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < EPS
    if R < EPS:
        return [_disk(p0[0], p0[1], 2 * r)]
    if full:
        outer = _disk(c[0], c[1], 2 * (R + r))
        if R - r > EPS:
            return [geo.up(f) for f in geo.faces(geo.cut(outer, _disk(c[0], c[1], 2 * (R - r))))]
        return [outer]
    if R - r <= EPS:
        # дуга меньше толщины линии: собираем из коротких отрезков
        pts = _seg_points(seg, 5.0)
        return [_stadium(a, b, r) for a, b in zip(pts[:-1], pts[1:])]
    a0 = math.atan2(p0[1] - c[1], p0[0] - c[0])
    s = _sweep(p0, p1, c, ccw)
    if not ccw:                                # строим всегда против часовой
        a0 = a0 - s
    a1, am = a0 + s, a0 + s / 2

    def pt(rad, ang):
        return (c[0] + rad * math.cos(ang), c[1] + rad * math.sin(ang))

    ro, ri = R + r, R - r
    e1, e0 = pt(R, a1), pt(R, a0)
    try:
        w = geo.wire([
            geo.arc3_edge(pt(ro, a0), pt(ro, am), pt(ro, a1)),
            # торцевые полукруги с центрами в концах дуги
            geo.arc3_edge(pt(ro, a1), (e1[0] + r * math.cos(a1 + math.pi / 2), e1[1] + r * math.sin(a1 + math.pi / 2)),
                          pt(ri, a1)),
            geo.arc3_edge(pt(ri, a1), pt(ri, am), pt(ri, a0)),
            geo.arc3_edge(pt(ri, a0), (e0[0] - r * math.cos(a0 + math.pi / 2), e0[1] - r * math.sin(a0 + math.pi / 2)),
                          pt(ro, a0)),
        ])
        return [geo.face_from_wire(w)]
    except Exception:
        pts = _seg_points(seg, 5.0)
        return [_stadium(a, b, r) for a, b in zip(pts[:-1], pts[1:])]


def _stroke_round(segs, d):
    """Штрих круглой апертурой: каждый сегмент отдельно, объединение делается позже.
    Так надёжнее, чем эквидистанта всей ломаной: шрифт Altium часто проходит
    по одному и тому же месту дважды, и эквидистанта на этом ломается."""
    r = d / 2
    out = []
    for s in segs:
        if s[0] == "L":
            out.append(_stadium(s[1], s[2], r))
        else:
            out += _arc_band(s, r)
    return out


def _stroke_rect(segs, w, h):
    """Штрих прямоугольной апертурой: объединение оболочек по участкам."""
    corners = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]
    out = []
    for s in segs:
        pts = _seg_points(s)
        for a, b in zip(pts[:-1], pts[1:]):
            hull = _hull([(p[0] + c[0], p[1] + c[1]) for p in (a, b) for c in corners])
            out.append(_poly_face(hull))
    return out


def _aperture_faces(ap, at):
    """Засветка апертуры в точке at -> список (грань, светлая?)."""
    x, y = at
    p = ap.params
    if ap.kind == "C":
        return [(_disk(x, y, p[0]), True)]
    if ap.kind == "R":
        w, h = p[0], p[1]
        return [(_poly_face([(x - w / 2, y - h / 2), (x + w / 2, y - h / 2),
                             (x + w / 2, y + h / 2), (x - w / 2, y + h / 2)]), True)]
    if ap.kind == "O":
        w, h = p[0], p[1]
        if abs(w - h) < EPS:
            return [(_disk(x, y, w), True)]
        if w > h:
            seg = ("L", (x - (w - h) / 2, y), (x + (w - h) / 2, y))
            d = h
        else:
            seg = ("L", (x, y - (h - w) / 2), (x, y + (h - w) / 2))
            d = w
        return [(f, True) for f in _stroke_round([seg], d)]
    if ap.kind == "P":
        d, n = p[0], int(p[1])
        rot = p[2] if len(p) > 2 else 0.0
        pts = [(x + d / 2 * math.cos(math.radians(rot + 360.0 * k / n)),
                y + d / 2 * math.sin(math.radians(rot + 360.0 * k / n))) for k in range(n)]
        return [(_poly_face(pts), True)]
    # макрос
    out = []
    for code, f in ap.macro:
        on = f[0] >= 0.5
        if code == 1:
            _, dd, cx, cy, rot = f
            cx, cy = _rot((cx, cy), rot)
            out.append((_disk(x + cx, y + cy, dd), on))
        elif code == 21:
            _, w, h, cx, cy, rot = f
            pts = [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy + h / 2), (cx - w / 2, cy + h / 2)]
            pts = [_rot(q, rot) for q in pts]
            out.append((_poly_face([(x + q[0], y + q[1]) for q in pts]), on))
        elif code == 20:
            _, w, xs, ys, xe, ye, rot = f
            ang = math.atan2(ye - ys, xe - xs)
            nx, ny = -math.sin(ang) * w / 2, math.cos(ang) * w / 2
            pts = [(xs + nx, ys + ny), (xe + nx, ye + ny), (xe - nx, ye - ny), (xs - nx, ys - ny)]
            pts = [_rot(q, rot) for q in pts]
            out.append((_poly_face([(x + q[0], y + q[1]) for q in pts]), on))
        elif code == 4:
            _, pts, rot = f
            pts = [_rot(q, rot) for q in pts]
            out.append((_poly_face([(x + q[0], y + q[1]) for q in pts]), on))
        elif code == 5:
            _, n, cx, cy, dd, rot = f
            pts = [_rot((cx + dd / 2 * math.cos(2 * math.pi * k / n), cy + dd / 2 * math.sin(2 * math.pi * k / n)), rot)
                   for k in range(n)]
            out.append((_poly_face([(x + q[0], y + q[1]) for q in pts]), on))
    return out


def _object_faces(obj):
    """Один объект Gerber -> список (грань, светлая?)."""
    if obj["kind"] == "flash":
        return _aperture_faces(obj["ap"], obj["at"])
    if obj["kind"] == "stroke":
        ap = obj["ap"]
        if ap.kind == "C" or (ap.kind == "O" and abs(ap.params[0] - ap.params[1]) < EPS):
            return [(f, True) for f in _stroke_round(obj["segs"], ap.params[0])]
        if ap.kind == "R":
            return [(f, True) for f in _stroke_rect(obj["segs"], ap.params[0], ap.params[1])]
        # штрих овалом или макросом: приближаем кругом меньшего размера
        d = min(ap.params[:2]) if ap.params else 0.1
        return [(f, True) for f in _stroke_round(obj["segs"], d)]
    # регион
    out = []
    for cont in obj["contours"]:
        segs = list(cont)
        # замкнуть контур, если последняя точка не совпала с первой
        start, end = segs[0][1], segs[-1][2]
        if math.hypot(end[0] - start[0], end[1] - start[1]) > EPS:
            segs.append(("L", end, start))
        edges = [e for e in (_edge(s) for s in segs) if e is not None]
        if not edges:
            continue
        try:
            f = geo.face_from_wire(geo.wire(edges))
            if geo.area(f) > 1e-9 and geo.is_valid(f):
                out.append((f, True))
        except Exception:
            pass                      # вырожденный регион (Altium иногда пишет нулевые)
    return out


def _union(face_list):
    """Объединение набора плоских граней. Делается кусками, чтобы OCC не тормозил."""
    face_list = [f for f in face_list if f is not None and not f.IsNull()]
    if not face_list:
        return None
    if len(face_list) == 1:
        return face_list[0]
    chunk = 200
    parts = [geo.fuse_many(face_list[i:i + chunk]) for i in range(0, len(face_list), chunk)]
    while len(parts) > 1:
        parts = [geo.fuse_many(parts[i:i + 8]) for i in range(0, len(parts), 8)]
    return merge_faces(parts[0])


def split_long_arcs(shape, max_deg=10.0):
    """Режет длинные дуги и окружности на куски не больше max_deg.
    Зачем: CAD при показе разбивает дугу на хорды по своим допускам. У тонкого
    кольца (окружность шелкографии R 7 мм, линия 0.25 мм) внешний и внутренний
    контур разбиваются в разных точках, хорды пересекаются, и куски кольца
    пропадают с экрана. С вершинами через 10 градусов прогиб хорды < 0.03 мм."""
    out = []
    for f in geo.faces(shape):
        try:
            out.append(geo.split_face_arcs(f, max_deg))
        except Exception:
            out.append(f)
    return geo.compound(out)


def merge_faces(shape):
    """После булевых операций грани раздроблены на осколки. Сшиваем их в оболочку
    и сливаем соседние компланарные куски, иначе STEP получается огромным."""
    try:
        return geo.unify(geo.shell(geo.faces(shape)))
    except Exception:
        return geo.unify(shape)


def build_faces(objects):
    """Список объектов Gerber -> плоская форма (грани в z = 0) с учётом полярности."""
    result = None
    batch, batch_pol = [], "D"

    def flush():
        nonlocal result, batch
        if not batch:
            return
        dark = [f for f, on in batch if on]
        # примитивы макроса с exposure off внутри тёмной засветки встречаются редко;
        # здесь они вычитаются из всей партии
        off = [f for f, on in batch if not on]
        u = _union(dark)
        if u is not None and off:
            u = geo.cut(u, off)
        if u is not None:
            if batch_pol == "D":
                result = u if result is None else merge_faces(geo.fuse_many([result, u]))
            elif result is not None:
                result = geo.cut(result, u)
        batch = []

    for obj in objects:
        if obj["pol"] != batch_pol:
            flush()
            batch_pol = obj["pol"]
        batch += _object_faces(obj)
    flush()
    return result


def bounds(objects):
    """Габарит всех координат объектов (для совмещения с платой)."""
    xs, ys = [], []
    for o in objects:
        if o["kind"] == "flash":
            xs.append(o["at"][0]); ys.append(o["at"][1])
        else:
            segs = o["segs"] if o["kind"] == "stroke" else [s for c in o["contours"] for s in c]
            for s in segs:
                xs += [s[1][0], s[2][0]]; ys += [s[1][1], s[2][1]]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None
