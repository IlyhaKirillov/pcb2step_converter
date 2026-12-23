# -*- coding: utf-8 -*-
"""
Картинки программы. Запуск (нужен Pillow, он есть в окружении сборки):
  python assets\\make_icon.py

Что получается (всё в папке assets):
  icon.ico, icon.png         — иконка: синяя плитка, оранжевый логотип BRT, плата и раскрытая книга;
  logo_header.png            — белый логотип для шапки окна;
  header_stripes.png         — наклонные полосы для шапки;
  help.png                   — значок «?» у пунктов окна;
  mic.png                    — микрофон: голосовой ввод в разделе «Отчёты»;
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

# цвета иконки: плата (маска, медь с золочением), раскрытая книга
PCB = (0x1E, 0x8C, 0x45)
PCB_DARK = (0x14, 0x66, 0x31)
GOLD = (0xF2, 0xC1, 0x4E)
WHITE = (255, 255, 255, 255)


def board(d, x0, y0, x1, y1, edge):
    """Плата спереди: зелёная, микросхема с выводами, дорожки к четырём площадкам. edge — белая обводка."""
    w, h = x1 - x0, y1 - y0
    r = w * 0.08
    d.rounded_rectangle((x0 - edge, y0 - edge, x1 + edge, y1 + edge), radius=r + edge, fill=WHITE)
    d.rounded_rectangle((x0, y0, x1, y1), radius=r, fill=PCB)
    lw = max(2, int(w * 0.035))
    cx0, cy0, cx1, cy1 = x0 + w * 0.33, y0 + h * 0.30, x0 + w * 0.67, y0 + h * 0.70
    for i in range(4):                                   # выводы микросхемы
        yy = cy0 + (cy1 - cy0) * (0.2 + 0.2 * i)
        d.line((cx0 - w * 0.08, yy, cx1 + w * 0.08, yy), fill=GOLD, width=lw)
    d.rounded_rectangle((cx0, cy0, cx1, cy1), radius=w * 0.02, fill=(35, 35, 40))
    for px, py in ((x0 + w * 0.14, y0 + h * 0.18), (x0 + w * 0.86, y0 + h * 0.18),
                   (x0 + w * 0.14, y0 + h * 0.82), (x0 + w * 0.86, y0 + h * 0.82)):
        ex = cx0 - w * 0.08 if px < x0 + w / 2 else cx1 + w * 0.08
        d.line((px, py, ex, py), fill=GOLD, width=lw)
        d.line((ex, py, ex, cy0 + (cy1 - cy0) * (0.2 if py < y0 + h / 2 else 0.8)), fill=GOLD, width=lw)
        rr = w * 0.065
        d.ellipse((px - rr, py - rr, px + rr, py + rr), fill=GOLD)
        d.ellipse((px - rr * 0.45, py - rr * 0.45, px + rr * 0.45, py + rr * 0.45), fill=PCB_DARK)


def open_book(d, cx, cy, w, edge):
    """Раскрытая книга (отчёт): cx, cy — верх корешка, w — ширина разворота. Страницы прогибаются
    к корешку, под ними синяя обложка, на страницах строки текста. edge — белая обводка."""
    h, sag, cov = w * 0.42, w * 0.10, w * 0.045
    left = [(cx - w / 2, cy - sag), (cx, cy), (cx, cy + h), (cx - w / 2, cy + h - sag)]
    right = [(cx, cy), (cx + w / 2, cy - sag), (cx + w / 2, cy + h - sag), (cx, cy + h)]
    cover = [(cx - w / 2 - cov, cy - sag + cov * 0.3), (cx, cy + cov * 0.6), (cx + w / 2 + cov, cy - sag + cov * 0.3),
             (cx + w / 2 + cov, cy + h - sag + cov * 1.6), (cx, cy + h + cov * 1.9),
             (cx - w / 2 - cov, cy + h - sag + cov * 1.6)]
    d.polygon([(x + (edge if x > cx else -edge if x < cx else 0), y + (edge if y > cy + h / 2 else -edge))
               for x, y in cover], fill=WHITE)
    d.polygon(cover, fill=BLUE_DARK)
    d.polygon(left, fill=(250, 250, 252))
    d.polygon(right, fill=(240, 243, 247))
    d.line((cx, cy, cx, cy + h), fill=(190, 198, 210), width=max(2, int(w * 0.012)))
    lw = max(2, int(w * 0.022))
    for side in (-1, 1):
        for i in range(5):
            x0, x1 = cx + side * w * 0.07, cx + side * w * (0.40 if i % 2 == 0 else 0.30)
            y0 = cy + h * (0.2 + 0.15 * i)
            d.line((x0, y0, x1, y0 - sag * abs(x1 - cx) / (w / 2)), fill=(150, 165, 185), width=lw)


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


def mic_icon():
    """Микрофон 18 x 18 голубым контуром: капсюль, дужка, ножка."""
    def paint(d, k):
        d.rounded_rectangle((6 * k, 1 * k, 12 * k, 10.5 * k), radius=3 * k, fill=BLUE)
        d.arc((3.2 * k, 3.5 * k, 14.8 * k, 13.5 * k), 0, 180, fill=BLUE, width=round(1.6 * k))
        d.line([(9 * k, 13 * k), (9 * k, 16 * k)], fill=BLUE, width=round(1.6 * k))
        d.line([(5.8 * k, 16.2 * k), (12.2 * k, 16.2 * k)], fill=BLUE, width=round(1.6 * k))
    return smooth(18, 18, paint)


def main():
    out = lambda name: os.path.join(HERE, name)     # noqa: E731

    # ---- иконка (v2.3): синяя плитка BRT, оранжевый логотип, снизу плата и раскрытая книга-отчёт ----
    logo = Image.open(out("brt_logo.png")).convert("RGBA")
    logo = logo.crop(logo.getbbox())             # убрать прозрачные поля
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    tile = (S * 0.03, S * 0.03, S * 0.97, S * 0.97)
    d.rounded_rectangle(tile, radius=S * 0.16, fill=BLUE_DARK)
    lw = round(S * 0.80)
    lh = round(logo.height * lw / logo.width)
    img.alpha_composite(logo.resize((lw, lh), Image.LANCZOS), (round((S - lw) / 2), round(S * 0.29 - lh / 2)))   # по центру плитки
    board(d, S * 0.09, S * 0.58, S * 0.45, S * 0.88, edge=S * 0.015)
    open_book(d, S * 0.69, S * 0.62, S * 0.42, edge=S * 0.015)
    # всё, что вылезло за скруглённые углы плитки, срезать
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle(tile, radius=S * 0.16, fill=255)
    img.putalpha(Image.composite(img.getchannel("A"), mask, mask))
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
    mic_icon().save(out("mic.png"))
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
