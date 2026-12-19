# -*- coding: utf-8 -*-
"""
Картинки подсказок «?» раздела Gerber -> Prototype (assets/proto_*.png, 240 x 160).
Рисуются тем же proto_pdf, что и PDF, по Gerber настоящей платы.

  py make_proto_help.py <папка выгрузки Altium с Gerber и сверловкой> [плата]

Папка — то, что Altium выгружает для раздела Gerber (Gerber + NC Drill). Делали по AIRs_control.
"""

import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import proto_pdf as P  # noqa: E402

W, H = 240, 160


def tile_page(data, opt, tiles):
    """Лист ровно под шаблоны tiles (в ряд), без полей и линейки."""
    tw, th = P.tile_size(data["bounds"], opt["scale"], data, opt)
    pg = P.Page("tile", tw * len(tiles) + P.GAP * (len(tiles) - 1), th)
    for k, t in enumerate(tiles):
        P.draw_tile(pg, k * (tw + P.GAP), 0, t, data, opt)
    return pg


def crop_mm(img, ppmm, x, y, w, h):
    return img.crop((int(x * ppmm), int(y * ppmm), int((x + w) * ppmm), int((y + h) * ppmm)))


def fit(img, bg=255):
    """Вписать в 240 x 160 по центру на белом."""
    k = min((W - 10) / img.width, (H - 10) / img.height)
    img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
    out = Image.new("L", (W, H), bg)
    out.paste(img, ((W - img.width) // 2, (H - img.height) // 2))
    return out


def main():
    gdir = sys.argv[1]
    board = sys.argv[2] if len(sys.argv) > 2 else "AIRs_control"
    data = P.load(gdir, board, "both")
    base = {"tech": "lut", "sides": "both", "mask": False, "scale": 1.0, "drill_marks": True, "copies": 1}
    x0, y0, x1, y1 = data["bounds"]
    bw, bh = x1 - x0, y1 - y0
    zoom = 12.0                                   # пикс/мм для крупных фрагментов
    # фрагмент 20 x 13.3 мм там, где больше всего отверстий (площадки разъёмов — нагляднее всего),
    # на нижнем шаблоне (он не зеркальный)
    hx, hy, _ = max(data["holes"], key=lambda h: sum(abs(h[0] - g[0]) < 8 and abs(h[1] - g[1]) < 5
                                                     for g in data["holes"]))
    tw, _ = P.tile_size(data["bounds"], 1.0, data, base)
    ox = (tw - bw) / 2
    cx = min(max(ox + (hx - x0) - 10, 0), tw - 20)
    cy = P.LABEL + P.FRAME + (y1 - hy) - 6.7

    def piece(opt, kind="cu", side="bottom"):
        img = P.render(tile_page(data, opt, [{"kind": kind, "side": side}]), zoom)
        return crop_mm(img, zoom, cx, cy, 20, 20 * H / W).resize((W, H), Image.LANCZOS)

    piece(base).save(os.path.join(HERE, "proto_lut.png"))
    piece(dict(base, tech="film")).save(os.path.join(HERE, "proto_film.png"))
    piece(dict(base, tech="positive")).save(os.path.join(HERE, "proto_positive.png"))
    piece(dict(base, tech="positive")).save(os.path.join(HERE, "proto_cu.png"))
    piece(dict(base, tech="film"), kind="mask").save(os.path.join(HERE, "proto_mask.png"))
    # слои: верх, низ, оба — шаблоны целиком
    small = 6.0
    for name, tiles in (("proto_top", [{"kind": "cu", "side": "top"}]),
                        ("proto_bottom", [{"kind": "cu", "side": "bottom"}]),
                        ("proto_both", [{"kind": "cu", "side": "top"}, {"kind": "cu", "side": "bottom"}])):
        fit(P.render(tile_page(data, base, tiles), small)).save(os.path.join(HERE, name + ".png"))
    # плёнка печатью к плате / вверх: верхний шаблон зеркально и НЕЗЕРКАЛЬНО
    film = dict(base, tech="film")
    fit(P.render(tile_page(data, film, [{"kind": "cu", "side": "top"}]), small)).save(
        os.path.join(HERE, "proto_flip_off.png"))
    fit(P.render(tile_page(data, dict(film, flip=True), [{"kind": "cu", "side": "top"}]), small)).save(
        os.path.join(HERE, "proto_flip_on.png"))
    # центры отверстий: самое крупное отверстие крупным планом
    hx, hy, hd = min(data["holes"], key=lambda h: abs(h[2] - 1.0))     # отверстие под вывод ~1 мм
    page = tile_page(data, base, [{"kind": "cu", "side": "bottom"}])
    img = P.render(page, 30.0)
    px = ox + (hx - x0)
    py = P.LABEL + P.FRAME + (y1 - hy)
    crop_mm(img, 30.0, px - 4.5, py - 3, 9, 6).resize((W, H), Image.LANCZOS).save(
        os.path.join(HERE, "proto_drill.png"))
    # метки совмещения и подпись: левый верхний угол шаблона
    img = P.render(page, 10.0)
    crop_mm(img, 10.0, ox - P.FRAME, 0, 30, 20).resize((W, H), Image.LANCZOS).save(os.path.join(HERE, "proto_marks.png"))
    # контрольная линейка: низ листа A4
    pg = P.Page("A4", 210, 297)
    P.footer(pg, base)
    img = P.render(pg, 6.0)
    ruler = crop_mm(img, 6.0, P.MARGIN - 2, 297 - P.MARGIN - 11, 70, 10)
    fit(ruler).save(os.path.join(HERE, "proto_ruler.png"))
    print("готово")


if __name__ == "__main__":
    main()
