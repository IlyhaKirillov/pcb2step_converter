# -*- coding: utf-8 -*-
"""
Раздел Assembly: помощник для ручной пайки — один HTML-файл без интернета и сервера.

Из выгрузки Altium (Gerber, сверловка, STEP, список компонентов, площадки) собирается JSON:
картинки платы сверху и снизу, картинки компонентов, позиции BOM (одна на обе стороны). JSON
подставляется в шаблон assets/assembly.html. Прогресс пайки страница хранит в браузере
(localStorage) и умеет сохранять в файл <плата>_прогресс.json.

Altium здесь не нужен: только файлы, которые он уже выгрузил.
"""

import base64
import datetime
import hashlib
import json
import os
import re
import sys

import altium_export
import board_image
import bom



def asset(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", name)


def _data_url(png):
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def _r(v, n=3):
    return round(v, n)


def _lines(rows, comps, asm):
    """Позиции BOM -> строки пайки: одна строка на позицию BOM, на какой бы стороне ни стояли её
    компоненты (все резисторы одного номинала паяются за один подход). type — "smd" или "tht",
    sides — стороны компонентов (0 — верх, 1 — низ).
    Порядок по умолчанию: SMD, затем THT; внутри — сначала низкие (высокие не мешают паяльнику),
    при равной высоте — где больше штук. В HTML порядок можно поменять."""
    by_des = {c["des"]: c for c in comps}
    out = []
    for g in rows:
        des = sorted(g["des"], key=bom._des_key)
        tht = any(by_des[d]["th_pads"] > 0 for d in des)
        sides = sorted({1 if by_des[d]["side"] == "Bottom" else 0 for d in des})
        h = max((asm.get(d, {}).get("h", 0.0) for d in des), default=0.0)
        out.append({"comment": g["comment"], "pattern": g["pattern"], "desc": g["desc"],
                    "des": des, "des_text": bom.des_list(des), "type": "tht" if tht else "smd",
                    "sides": sides, "prefix": g["prefix"], "h": _r(h, 2),
                    "shop": g["shop"], "doc": g["doc"], "problems": g["problems"],
                    "mfr": g.get("Manufacturer", ""), "pn": g.get("Part Number", "")})
    out.sort(key=lambda l: (l["type"] == "tht", l["h"], -len(l["des"]), bom._des_key(l["des"][0])))
    for i, l in enumerate(out):
        l["id"] = i
    return out


def _b64(arr):
    return base64.b64encode(arr.tobytes()).decode("ascii")


def pack_mesh(solids, owners):
    """Сетки для 3D-окна в компактном виде (base64 типизированных массивов, little-endian).
    owners — {id(тела): обозначение | "board" | ""}. Координаты квантуются в int16 с шагом q мм
    от центра, общие вершины тела хранятся один раз, цвет — номер в палитре на треугольник.
    parts: [владелец, первая вершина, число вершин, первый треугольник, число треугольников];
    индексы вершин треугольника — от первой вершины своего тела (uint16)."""
    from array import array
    xs = [s["bbox"][0] for s in solids] + [s["bbox"][3] for s in solids]
    ys = [s["bbox"][1] for s in solids] + [s["bbox"][4] for s in solids]
    zs = [s["bbox"][2] for s in solids] + [s["bbox"][5] for s in solids]
    c = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (min(zs) + max(zs)) / 2)
    ext = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)) / 2
    q = max(ext / 32000.0, 1e-4)
    pos, idx, col = array("h"), array("H"), array("B")
    palette, pal_id, parts = [], {}, []
    # тела одного компонента подряд: так у каждого компонента один кусок треугольников
    order = sorted(solids, key=lambda s: owners.get(id(s), ""))
    for s in order:
        vmap = {}
        v0, t0 = len(pos) // 3, len(col)
        for tri, rgb in s["tris"]:
            ids = []
            for p in tri:
                k = (int(round((p[0] - c[0]) / q)), int(round((p[1] - c[1]) / q)), int(round((p[2] - c[2]) / q)))
                i = vmap.get(k)
                if i is None:
                    if len(vmap) >= 65535:
                        break
                    i = vmap[k] = len(vmap)
                    pos.extend(k)
                ids.append(i)
            if len(ids) < 3 or ids[0] == ids[1] or ids[1] == ids[2] or ids[0] == ids[2]:
                continue                                  # вырожденный после округления
            ck = tuple(round(v, 3) for v in rgb)
            if ck not in pal_id:
                pal_id[ck] = len(palette)
                palette.append(ck)
            idx.extend(ids)
            col.append(min(pal_id[ck], 255))
        parts.append([owners.get(id(s), ""), v0, len(pos) // 3 - v0, t0, len(col) - t0])
    return {"q": q, "c": [round(v, 4) for v in c], "pos": _b64(pos), "idx": _b64(idx), "col": _b64(col),
            "palette": palette[:256], "parts": parts}


def build_data(prod_dir, step_path, asm_path, comp_path, project, board, opt, log=print):
    """Данные для шаблона. prod_dir — папка выгрузки Altium (Gerber и NC Drill внутри),
    step_path — STEP Altium (или None: без картинок компонентов)."""
    scale = float(opt.get("assembly_px_per_mm", 20))
    # компоненты мелкие и их разглядывают крупно — рисуются вдвое чётче платы (весят они мало)
    sprite_scale = scale * 2
    comps = bom.read_components(comp_path)
    rows, excluded, warnings = bom.build(comps, bom.schematic_params(project, log), opt)
    asm = altium_export.read_assembly(asm_path)
    lines = _lines(rows, comps, asm)
    line_of = {d: l["id"] for l in lines for d in l["des"]}

    solids, parts, board_z = [], {}, (0.0, 0.0)
    if step_path and os.path.exists(step_path):
        import geo                                   # OpenCASCADE — только если есть STEP
        solids = geo.read_step_mesh(step_path)
        parts, lost, board_z = board_image.assign_solids(solids, asm)
        if lost:
            log("Assembly: %d тел STEP не попали ни в один компонент" % lost)

    rgb = opt.get("board_color")
    if not rgb and solids:
        # цвет платы как в Altium: самый частый цвет граней самого большого тела
        big = max(solids, key=lambda s: (s["bbox"][3] - s["bbox"][0]) * (s["bbox"][4] - s["bbox"][1]))
        cnt = {}
        for _, c in big["tris"]:
            cnt[c] = cnt.get(c, 0) + 1
        rgb = max(cnt, key=cnt.get)
    rgb = tuple(rgb or (0.0, 0.45, 0.12))
    colors = {"board": rgb, "copper": board_image.lighter(rgb, 0.22),
              "pads": tuple(opt.get("colors", {}).get("Pads", (0.85, 0.68, 0.25))),
              "substrate": (0.55, 0.5, 0.3), "silk": (1.0, 1.0, 1.0)}

    layers = board_image.find_layers(prod_dir)
    imgs, bounds = {}, None
    for side in ("top", "bottom"):
        img, bounds = board_image.render_board(layers, side, scale, colors)
        imgs[side] = _data_url(board_image.png_bytes(img, 32))

    sprites, sprite_ids = [], {}
    cdata = {}
    for des, a in asm.items():
        if des not in line_of:
            continue                                  # логотип и прочее не из BOM
        side = a.get("side", 0)
        pads = [[_r(p["x"]), _r(p["y"]), _r(p["sx"]), _r(p["sy"]), p["shape"], _r(p["rot"], 1),
                 0 if p["layer"] == 1 else (1 if p["layer"] == 32 else 2)] for p in a["pads"]]
        c = {"side": side, "box": [_r(v) for v in a.get("box", (0, 0, 0, 0))], "h": _r(a.get("h", 0), 2),
             "pads": pads, "line": line_of[des]}
        if des in parts:
            r = board_image.render_part(parts[des], side, sprite_scale, board_z)
            if r:
                png = board_image.png_bytes(r[0], 64)
                key = hashlib.md5(png).hexdigest()
                if key not in sprite_ids:                 # одинаковые картинки (0805 под одним углом) — одна
                    sprite_ids[key] = len(sprites)
                    sprites.append(_data_url(png))
                c["sprite"] = sprite_ids[key]
                c["srect"] = [_r(v) for v in r[1]]
        cdata[des] = c

    mesh = None
    if solids and opt.get("assembly_3d", True):
        big = max(solids, key=lambda s: (s["bbox"][3] - s["bbox"][0]) * (s["bbox"][4] - s["bbox"][1]))
        owners = {id(big): "board"}
        for des, sl in parts.items():
            if des in cdata:
                for s in sl:
                    owners[id(s)] = des
        mesh = pack_mesh(solids, owners)
        mesh["board_z"] = [_r(board_z[0]), _r(board_z[1])]

    no_model = sorted((d for d in cdata if "sprite" not in cdata[d]), key=bom._des_key)
    if solids and no_model:
        warnings.append("Assembly: нет 3D-модели у %d компонентов: %s" % (len(no_model), bom.des_list(no_model)))
    try:
        logo = _data_url(open(asset("brt_logo_white.png"), "rb").read())
    except OSError:
        logo = ""
    uid = hashlib.md5(("%s|%s" % (os.path.basename(project), board)).encode("utf-8")).hexdigest()[:12]
    data = {"board": board, "project": os.path.splitext(os.path.basename(project))[0], "id": uid,
            "date": datetime.datetime.now().strftime("%d.%m.%Y %H:%M"),
            "bounds": [_r(v) for v in bounds], "scale": scale, "sprite_scale": sprite_scale, "board_rgb": [_r(v) for v in rgb], "kits": max(1, int(opt.get("bom_kits", 1))),
            "img": imgs, "sprites": sprites, "mesh": mesh, "comps": cdata, "lines": lines, "logo": logo}
    return data, warnings


def write_html(data, out_path):
    """Подставить данные в шаблон и записать HTML."""
    with open(asset("assembly.html"), encoding="utf-8") as f:
        tpl = f.read()
    # "</" внутри JSON закрыл бы тег <script> раньше времени
    js = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = tpl.replace("/*__DATA__*/null", js, 1)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(html)
    return out_path


def read_summary(html_path):
    """Сводка готового HTML для панели в окне: {"board", "date", "top", "bottom" (картинки PIL RGBA),
    "no_model": [обозначения без 3D-модели], "models": есть ли картинки компонентов}.
    Данные берутся из самого файла (JSON после "const D = "), поэтому подходит и чужой HTML."""
    import io
    from PIL import Image
    with open(html_path, encoding="utf-8") as f:
        html = f.read()
    i = html.find("const D = ")
    if i < 0:
        raise ValueError("не файл сборки")
    d, _ = json.JSONDecoder().raw_decode(html, i + len("const D = "))

    def img(url):
        return Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))).convert("RGBA")
    comps = d.get("comps", {})
    return {"board": d.get("board", ""), "date": d.get("date", ""),
            "top": img(d["img"]["top"]), "bottom": img(d["img"]["bottom"]),
            "models": bool(d.get("sprites")),
            "no_model": sorted((k for k, c in comps.items() if "sprite" not in c), key=bom._des_key)}


def safe_name(s):
    return re.sub(r'[\\/:*?"<>|]+', "_", s).strip() or "board"
