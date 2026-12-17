# -*- coding: utf-8 -*-
"""
Картинка-пример для подсказки «?» у «Содержание» (раздел «Отчёты»): как каждый вид содержания
выглядит в готовом Word-файле. Собирается через сам report.py, PDF — через Word, растр — PyMuPDF.

Нужны: установленный Microsoft Word, Python с Pillow и PyMuPDF (pip install pymupdf).
Запуск из папки assets:  py make_report_preview.py   ->  report_preview.png
"""

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import pymupdf                                     # noqa: E402
from PIL import Image, ImageDraw, ImageFont        # noqa: E402
import report as R                                 # noqa: E402


def board(w, h, trace):
    """Условный кусок платы: тёмный фон, площадки, дорожка толщиной trace."""
    im = Image.new("RGB", (w, h), (24, 24, 24))
    d = ImageDraw.Draw(im)
    for x in (40, w - 70):
        d.rectangle((x, h // 2 - 22, x + 30, h // 2 + 22), fill=(225, 30, 60), outline=(250, 230, 40), width=2)
    d.line((70, h // 2, w - 70, h // 2), fill=(225, 30, 60), width=trace)
    return im


def main():
    tmp = tempfile.mkdtemp()
    imgs = R.Images()
    shot = board(520, 200, 6)
    ImageDraw.Draw(shot).text((14, 10), "J1  +24V", fill=(250, 230, 40),
                              font=ImageFont.truetype("arial.ttf", 22))
    rep = R.new_report()
    rep["cover"]["title"] = "Пример"
    rep["options"] = {"summary": False, "checklist": False, "recheck": False}
    blocks = [
        {"type": "text", "text": "Обычный текст: **жирный**, *курсив*, <u>подчёркнутый</u>, `R12` и "
                                 "[ссылка](https://example.com).\n- пункт списка\n- ещё пункт"},
        {"type": "image", "img": imgs.add(shot), "caption": "подпись под рисунком", "size": "m"},
        {"type": "compare", "img_a": imgs.add(board(260, 130, 3)), "img_b": imgs.add(board(260, 130, 14)),
         "label": "Подзаголовок строки", "head_a": "Как сделано", "head_b": "Как должно быть"},
    ]
    for kind in R.NOTES:
        blocks.append({"type": "note", "kind": kind, "label": R.NOTES[kind][0], "text": "текст плашки"})
    rep["sections"] = [{"title": "Название раздела", "summary": "", "new_page": False,
                        "items": [{"title": "Название подраздела", "category": "important", "blocks": blocks}]}]
    docx, pdf = os.path.join(tmp, "p.docx"), os.path.join(tmp, "p.pdf")
    R.write_docx(docx, rep, imgs, lambda n: os.path.join(HERE, n))
    err = R.to_pdf(docx, pdf)
    if err:
        sys.exit(err)
    doc = pymupdf.open(pdf)
    page = doc[1]                                   # первая страница — обложка
    zoom = 1.6
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

    def y_of(text):
        r = page.search_for(text)
        return r[0].y0 * zoom if r else None

    # верх рисунка (метка «Рисунок» — к его верхнему краю, а не к подписи под ним)
    text_y = y_of("Обычный текст")
    pics = sorted(i["bbox"][1] * zoom for i in page.get_image_info() if i["bbox"][1] * zoom > text_y)
    # подписи слева на поле: какой блок где (ключ — текст на странице или готовая высота)
    marks = [("Раздел", "Название раздела"), ("Подраздел", "Название подраздела"), ("Текст", "Обычный текст"),
             ("Рисунок", pics[0] if pics else "Рисунок 1"), ("Сравнение", "Как сделано"), ("Плашки", "Итог:")]
    top = y_of("Название раздела") - 6
    bottom = y_of("Критично:") + 34 * zoom
    margin = 150
    out = Image.new("RGB", (im.width + margin - int(40 * zoom), int(bottom - top)), "white")
    out.paste(im.crop((int(40 * zoom), int(top), im.width - int(40 * zoom), int(bottom))), (margin, 0))
    d = ImageDraw.Draw(out)
    f = ImageFont.truetype("segoeuib.ttf", 17)
    for label, key in marks:
        y = key if isinstance(key, float) else y_of(key)
        if y is None:
            continue
        y -= top
        d.rounded_rectangle((8, y - 2, margin - 18, y + 26), radius=6, fill=(248, 168, 55))
        d.text((16, y + 1), label, fill="white", font=f)
        d.line((margin - 18, y + 12, margin - 4, y + 12), fill=(248, 168, 55), width=3)
    out = out.resize((out.width * 2 // 3, out.height * 2 // 3), Image.LANCZOS)
    path = os.path.join(HERE, "report_preview.png")
    out.save(path, optimize=True)
    print(path, out.size)


if __name__ == "__main__":
    main()
