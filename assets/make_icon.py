# -*- coding: utf-8 -*-
"""
Картинки программы. Запуск (нужен Pillow, он есть в окружении сборки):
  python assets\\make_icon.py

Что получается (всё в папке assets):
  icon.ico, icon.png         — иконка: оранжевый логотип BRT + изометрический куб «3D-модель»;
  logo_header.png            — белый логотип для шапки окна;
  header_stripes.png         — наклонные полосы для шапки;
  help.png                   — значок «?» у пунктов окна;
  check_*.png                — галочки (обычная, при наведении, отмеченная, неактивные);
  wizard_large.bmp, wizard_small.bmp — картинки мастера установки.

Tk рисует наклонные линии и круги без сглаживания (края «лесенкой») и не умеет плавно
масштабировать картинки. Поэтому всё рисуется здесь в 4 раза крупнее и уменьшается с
фильтром LANCZOS — края получаются гладкими.
"""

import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
S = 1024                       # иконка рисуется крупно, потом уменьшается
K = 4                          # во сколько раз крупнее рисуются мелкие картинки окна

BLUE_DARK = (0x17, 0x61, 0x9E)
BLUE = (0x40, 0x91, 0xD0)
BLUE_LIGHT = (0x8C, 0xC0, 0xEA)
ORANGE = (0xF8, 0xA8, 0x37)
GREEN = (0x2D, 0xA4, 0x4E)
GREEN_DARK = (0x23, 0x86, 0x3F)
HEADER_H = 92                  # высота шапки окна, px (как ui_style.Header)

# цвета куба: грани разной яркости, чтобы читался объём
TOP = (232, 236, 242, 255)
LEFT = (120, 134, 156, 255)
RIGHT = (64, 76, 96, 255)
EDGE = (255, 255, 255, 255)


def cube(draw, cx, cy, a, edge_w):
    """Изометрический куб: (cx, cy) — центр, a — длина ребра в пикселях."""
    h = a * 0.5                                  # проекция ребра по вертикали (изометрия 2:1)
    w = a * 0.866                                # проекция ребра по горизонтали (cos 30°)
    top = (cx, cy - a)
    tl, tr = (cx - w, cy - a + h), (cx + w, cy - a + h)
    mid = (cx, cy)
    bl, br = (cx - w, cy + h), (cx + w, cy + h)
    bot = (cx, cy + a)
    # белая подложка-обводка: куб отделяется от оранжевого логотипа
    draw.polygon([top, tr, br, bot, bl, tl], fill=EDGE)
    k = edge_w

    def shrink(pts):
        # сдвинуть вершины грани к её центру — между гранями остаются белые линии
        mx = sum(p[0] for p in pts) / len(pts)
        my = sum(p[1] for p in pts) / len(pts)
        out = []
        for x, y in pts:
            dx, dy = x - mx, y - my
            d = (dx * dx + dy * dy) ** 0.5
            out.append((x - dx / d * k, y - dy / d * k))
        return out
    draw.polygon(shrink([top, tr, mid, tl]), fill=TOP)
    draw.polygon(shrink([tl, mid, bot, bl]), fill=LEFT)
    draw.polygon(shrink([mid, tr, br, bot]), fill=RIGHT)


def smooth(w, h, paint, bg=(0, 0, 0, 0)):
    """Картинка w x h: paint(draw, k) рисует в масштабе k, результат уменьшается до w x h."""
    big = Image.new("RGBA", (w * K, h * K), bg)
    paint(ImageDraw.Draw(big), K)
    return big.resize((w, h), Image.LANCZOS)


def stripes(draw, k, x_first, height, slant, width=16, gap=9, top=0):
    """Три наклонные полосы (голубая, светло-голубая, оранжевая) — мотив слайдов BRT."""
    x = x_first
    for col in (BLUE, BLUE_LIGHT, ORANGE):
        pts = [(x, top), (x + width, top), (x + width - slant, top + height), (x - slant, top + height)]
        draw.polygon([(px * k, py * k) for px, py in pts], fill=col)
        x -= width + gap


def checkbox(state):
    """Галочка 18 x 18: off / hover / on / on_hover / disabled / disabled_on."""
    on = state.startswith("on") or state == "disabled_on"
    if state == "disabled":
        fill, border = (0xEE, 0xF2, 0xF6), (0xC9, 0xD4, 0xDF)
    elif state == "disabled_on":
        fill, border = (0xA8, 0xD5, 0xB5), (0xA8, 0xD5, 0xB5)
    elif on:
        fill = GREEN_DARK if state == "on_hover" else GREEN
        border = fill
    else:
        fill, border = (255, 255, 255), (BLUE if state == "hover" else (0x9F, 0xB2, 0xC6))

    def paint(d, k):
        d.rounded_rectangle((1 * k, 1 * k, 17 * k - 1, 17 * k - 1), radius=4 * k, fill=fill,
                            outline=border, width=round(1.5 * k))
        if on:
            d.line([(4.6 * k, 9.4 * k), (7.6 * k, 12.4 * k), (13.4 * k, 5.8 * k)], fill="white",
                   width=round(2.2 * k), joint="curve")
    return smooth(18, 18, paint)


def help_icon():
    """Голубой кружок «?» 16 x 16."""
    try:
        font = ImageFont.truetype("segoeuib.ttf", 11 * K)    # Segoe UI Bold, есть в любой Windows
    except OSError:
        font = ImageFont.load_default()

    def paint(d, k):
        d.ellipse((0.5 * k, 0.5 * k, 15.5 * k, 15.5 * k), fill=BLUE)
        d.text((8 * k, 8.3 * k), "?", fill="white", font=font, anchor="mm")
    return smooth(16, 16, paint)


def main():
    out = lambda name: os.path.join(HERE, name)     # noqa: E731

    # ---- иконка ----
    logo = Image.open(out("brt_logo.png")).convert("RGBA")
    logo = logo.crop(logo.getbbox())             # убрать прозрачные поля
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    lw = S                                       # логотип во всю ширину, чуть выше центра
    lh = round(logo.height * lw / logo.width)
    img.alpha_composite(logo.resize((lw, lh), Image.LANCZOS), (0, round(S * 0.40 - lh / 2)))
    # куб в правом нижнем углу, заходит на логотип
    cube(ImageDraw.Draw(img), cx=S * 0.74, cy=S * 0.74, a=S * 0.25, edge_w=S * 0.022)
    img.resize((256, 256), Image.LANCZOS).save(out("icon.png"))
    img.save(out("icon.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])

    # ---- шапка окна ----
    white = Image.open(out("brt_logo_white.png")).convert("RGBA")
    white = white.crop(white.getbbox())
    hh = 50                                      # высота логотипа в шапке, px
    white.resize((round(white.width * hh / white.height), hh), Image.LANCZOS).save(out("logo_header.png"))
    # полосы на синем фоне шапки (непрозрачные: так край полос сглажен именно по синему)
    smooth(150, HEADER_H, lambda d, k: stripes(d, k, 110, HEADER_H, 34), bg=BLUE_DARK + (255,)).save(
        out("header_stripes.png"))

    # ---- значки окна ----
    help_icon().save(out("help.png"))
    for st in ("off", "hover", "on", "on_hover", "disabled", "disabled_on"):
        checkbox(st).save(out("check_%s.png" % st))

    # ---- мастер установки: слева синяя полоса с логотипом, справа сверху — иконка ----
    big = smooth(164, 314, lambda d, k: stripes(d, k, 134, 170, 40, width=14, gap=8),
                 bg=BLUE_DARK + (255,)).convert("RGB")
    lw = 130
    lg = white.resize((lw, round(white.height * lw / white.width)), Image.LANCZOS)
    big.paste(lg, ((164 - lw) // 2, 220), lg)
    big.save(out("wizard_large.bmp"))
    small = Image.new("RGB", (55, 55), (255, 255, 255))
    ic = img.resize((55, 55), Image.LANCZOS)
    small.paste(ic, (0, 0), ic)
    small.save(out("wizard_small.bmp"))
    print("картинки готовы")


if __name__ == "__main__":
    main()
