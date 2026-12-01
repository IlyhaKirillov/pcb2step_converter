# -*- coding: utf-8 -*-
"""
Иконка программы: оранжевый логотип BRT + значок 3D-модели (изометрический куб).
Запуск (нужен Pillow, он есть в окружении сборки):
  python assets\\make_icon.py
Результат: assets\\icon.ico (16..256 px) и assets\\icon.png (256 px, для окна tkinter).
"""

import os

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
S = 1024                       # рисуем крупно, потом уменьшаем — так края сглажены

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


def main():
    logo = Image.open(os.path.join(HERE, "brt_logo.png")).convert("RGBA")
    logo = logo.crop(logo.getbbox())             # убрать прозрачные поля
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # логотип во всю ширину, чуть выше центра
    lw = S
    lh = round(logo.height * lw / logo.width)
    img.alpha_composite(logo.resize((lw, lh), Image.LANCZOS), (0, round(S * 0.40 - lh / 2)))
    # куб в правом нижнем углу, заходит на логотип
    cube(ImageDraw.Draw(img), cx=S * 0.74, cy=S * 0.74, a=S * 0.25, edge_w=S * 0.022)

    img.resize((256, 256), Image.LANCZOS).save(os.path.join(HERE, "icon.png"))
    img.save(os.path.join(HERE, "icon.ico"),
             sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icon.ico, icon.png готовы")


if __name__ == "__main__":
    main()
