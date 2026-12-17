# -*- coding: utf-8 -*-
"""
Отчёты и ревью (раздел «Отчёты», v2.3): модель отчёта, файл черновика и сборка Word (.docx).

Оформление повторяет «Ревью по ASSI» (декабрь 2026): обложка с полосами BRT, сводка с плашками
категорий и таблицей замечаний, разделы с замечаниями, чек-лист «Что исправить» с флажками.

Отчёт:
  cover    — тип документа, название (строки обложки), поля обложки [подпись, значение];
  options  — summary (сводка), checklist (что исправить), recheck (строка «Повторное ревью»);
  sections — [{title, summary («Итог»), new_page, items: [замечание]}];
  замечание — {title, category, blocks: [блок]}; блоки:
      text    {text}                         — текст в Markdown (report_md.py): абзацы, заголовки,
                                               списки, **жирный**, *курсив*, ссылки…;
      image   {img, caption, size}           — рисунок с подписью «Рисунок N — …»;
      compare {img_a, img_b, label, head_a, head_b} — «как сделано → как должно быть»;
      note    {kind, label, text}            — цветная плашка (Итог, Одобряю, Важно, Критично),
                                               текст тоже в Markdown;
      link    {text, url}                    — ссылка (до v2.4; при открытии становится текстом [текст](адрес)).
Картинки хранятся отдельно (images: имя -> байты PNG/JPEG), в блоках — только имя.

Черновик — файл .brtreport: zip с report.json и папкой images/.
docx собирается вручную (Office Open XML), как xlsx в bom.py: без сторонних библиотек.
PDF — через установленный Word (COM из PowerShell), см. to_pdf.
"""

import copy
import datetime
import io
import json
import os
import re
import subprocess
import tempfile
import zipfile
from xml.sax.saxutils import escape

import report_md

EXT = ".brtreport"
FORMAT_VERSION = 1

# категории: ключ, подпись, заливка плашки, цвет текста на плашке
CATEGORIES = [
    ("critical", "Критично", "C0392B", "FFFFFF"),
    ("important", "Важно", "F8A837", "17619E"),
    ("recommend", "Рекомендация", "4091D0", "FFFFFF"),
    ("question", "Вопрос", "7F7F7F", "FFFFFF"),
    ("approved", "Одобрено", "2E8B57", "FFFFFF"),
    ("none", "Без статуса", None, None),
]
CAT = {k: (name, fill, fg) for k, name, fill, fg in CATEGORIES}
# порядок в «Что исправить»: сначала то, без чего нельзя; «Одобрено» и «Без статуса» туда не входят
CHECK_ORDER = ["critical", "important", "question", "recommend"]

# плашки: ключ -> (подпись по умолчанию, фон, цвет подписи)
NOTES = {
    "summary": ("Итог", "EAF1F8", "17619E"),
    "approve": ("Одобряю", "E8F5EE", "2E8B57"),
    "warn": ("Важно", "FEF3E2", "B35C00"),
    "critical": ("Критично", "FEF3E2", "C0392B"),
}

# размер рисунка: ключ -> (подпись, доля ширины текста; None — исходный размер при 96 dpi)
SIZES = [("auto", "как на экране", None), ("s", "мелкий", 0.35), ("m", "средний", 0.6),
         ("l", "крупный", 0.85), ("full", "во всю ширину", 1.0)]

BLUE_DARK, BLUE, ORANGE, GREY = "17619E", "4091D0", "F8A837", "7F7F7F"

EMU_PER_TWIP = 635
TEXT_W = 9638                        # ширина текста, twip: A4 минус поля 2 см
MAX_IMG_H = 20 * 360000              # рисунок не выше 20 см, иначе не влезет на страницу
CMP_COL = 4309                       # колонка «как сделано» / «как должно быть», twip
CMP_MAX_H = 9 * 360000


# ---------------------------------------------------------------------------
# модель
# ---------------------------------------------------------------------------
def new_report():
    today = datetime.date.today().strftime("%d.%m.%Y")
    return {
        "version": FORMAT_VERSION,
        "cover": {
            "doc_type": "Документ технического проекта",
            "title": "Ревью по ",
            "fields": [["Автор ревью", ""], ["Отдел", "Электрика и электроника"],
                       ["Исполнитель проекта", ""], ["Проект / ветка", ""], ["Дата", today]],
        },
        "options": {"summary": True, "checklist": True, "recheck": True},
        "sections": [],
    }


def new_section(title="Новый раздел"):
    return {"title": title, "summary": "", "new_page": False, "items": []}


def new_item(title="Новое замечание", category="recommend"):
    return {"title": title, "category": category, "blocks": []}


def new_block(kind):
    return copy.deepcopy({
        "text": {"type": "text", "text": ""},
        "image": {"type": "image", "img": "", "caption": "", "size": "auto"},
        "compare": {"type": "compare", "img_a": "", "img_b": "", "label": "",
                    "head_a": "Как сделано", "head_b": "Как должно быть"},
        "note": {"type": "note", "kind": "summary", "label": NOTES["summary"][0], "text": ""},
    }[kind])


def department(rep):
    """Отдел с обложки — для колонтитула («Bauman Racing Team · Электрика и электроника»)."""
    for label, value in rep["cover"]["fields"]:
        if label.strip().lower() == "отдел":
            return value.strip()
    return ""


def title_one_line(rep):
    return " ".join(x.strip() for x in rep["cover"]["title"].splitlines() if x.strip())


def numbered(rep):
    """[(номер раздела, раздел, [(номер «1.2», замечание)])] — нумерация как в документе."""
    out = []
    for si, sec in enumerate(rep["sections"], 1):
        out.append((si, sec, [("%d.%d" % (si, ii), it) for ii, it in enumerate(sec["items"], 1)]))
    return out


def counts(rep):
    c = {k: 0 for k, *_ in CATEGORIES}
    for sec in rep["sections"]:
        for it in sec["items"]:
            c[it.get("category", "none")] = c.get(it.get("category", "none"), 0) + 1
    return c


def used_images(rep):
    names = set()
    for sec in rep["sections"]:
        for it in sec["items"]:
            for b in it["blocks"]:
                for key in ("img", "img_a", "img_b"):
                    if b.get(key):
                        names.add(b[key])
    return names


# ---------------------------------------------------------------------------
# картинки
# ---------------------------------------------------------------------------
def image_bytes(src):
    """Картинка (путь к файлу или PIL.Image) -> (байты, расширение). PNG и JPEG остаются как есть,
    остальное (BMP, GIF, WebP, скриншот из буфера) переводится в PNG. ValueError — не картинка."""
    from PIL import Image
    if isinstance(src, str):
        with open(src, "rb") as f:
            data = f.read()
        try:
            im = Image.open(io.BytesIO(data))
            im.load()
        except Exception:
            raise ValueError("не картинка: " + os.path.basename(src))
        if im.format == "PNG":
            return data, "png"
        if im.format == "JPEG":
            return data, "jpg"
    else:
        im = src
    if im.mode not in ("RGB", "RGBA", "L", "LA", "P"):
        im = im.convert("RGBA")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue(), "png"


def image_size(data):
    """Размер картинки в пикселях."""
    from PIL import Image
    return Image.open(io.BytesIO(data)).size


class Images:
    """Картинки отчёта: имя -> байты. Имена img001.png, img002.jpg…"""

    def __init__(self):
        self.data = {}

    def add(self, src):
        data, ext = image_bytes(src)
        n = 1
        while any(k.startswith("img%03d." % n) for k in self.data):
            n += 1
        name = "img%03d.%s" % (n, ext)
        self.data[name] = data
        return name

    def get(self, name):
        return self.data.get(name)


# ---------------------------------------------------------------------------
# файл черновика .brtreport
# ---------------------------------------------------------------------------
def save(path, rep, images):
    """Записать черновик. Сначала во временный файл рядом: при ошибке старый файл не портится.
    В файл попадают только картинки, которые есть в отчёте."""
    keep = used_images(rep)
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("report.json", json.dumps(rep, ensure_ascii=False, indent=1))
        for name in sorted(keep):
            if images.get(name) is not None:
                z.writestr("images/" + name, images.get(name), compress_type=zipfile.ZIP_STORED)
    os.replace(tmp, path)


def load(path):
    """Прочитать черновик -> (отчёт, Images). ValueError — файл не черновик отчёта."""
    try:
        with zipfile.ZipFile(path) as z:
            rep = json.loads(z.read("report.json").decode("utf-8"))
            images = Images()
            for n in z.namelist():
                if n.startswith("images/") and len(n) > len("images/"):
                    images.data[n[len("images/"):]] = z.read(n)
    except (zipfile.BadZipFile, KeyError, ValueError) as e:
        raise ValueError("это не файл отчёта (%s): %s" % (e.__class__.__name__, path))
    if not isinstance(rep, dict) or "sections" not in rep or "cover" not in rep:
        raise ValueError("это не файл отчёта: " + path)
    if rep.get("version", 1) > FORMAT_VERSION:
        raise ValueError("файл сделан более новой версией программы — обновите программу")
    base = new_report()
    for k in ("cover", "options"):
        merged = dict(base[k])
        merged.update(rep.get(k) or {})
        rep[k] = merged
    for sec in rep["sections"]:                  # блок «Ссылка» (до v2.4) -> текст в Markdown
        for it in sec.get("items", []):
            it["blocks"] = [report_md.link_block_to_text(b) if b.get("type") == "link" else b
                            for b in it.get("blocks", [])]
    return rep, images


# ---------------------------------------------------------------------------
# docx: мелкие кирпичики XML
# ---------------------------------------------------------------------------
NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
      'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
      'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
      'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" mc:Ignorable="w14"')

ARIAL = '<w:rFonts w:ascii="Arial" w:eastAsia="Arial" w:hAnsi="Arial" w:cs="Arial"/>'
_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


def esc(s):
    return escape(_BAD_XML.sub("", s or ""), {'"': "&quot;"})


def r(text, b=False, i=False, color=None, sz=None, arial=False, shd=None, spacing=None, u=False,
      strike=False, mono=False, highlight=None, rstyle=None):
    """Фрагмент текста (w:r). Порядок элементов rPr — по схеме, иначе Word считает файл повреждённым."""
    p = ""
    if rstyle:
        p += '<w:rStyle w:val="%s"/>' % rstyle
    if mono:
        p += '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/>'
    elif arial:
        p += ARIAL
    if b:
        p += "<w:b/>"
    if i:
        p += "<w:i/>"
    if strike:
        p += "<w:strike/>"
    if color:
        p += '<w:color w:val="%s"/>' % color
    if spacing:
        p += '<w:spacing w:val="%d"/>' % spacing
    if sz:
        p += '<w:sz w:val="%d"/><w:szCs w:val="%d"/>' % (sz, sz)
    if highlight:
        p += '<w:highlight w:val="%s"/>' % highlight
    if u:
        p += '<w:u w:val="single"/>'
    if shd:
        p += '<w:shd w:val="clear" w:color="auto" w:fill="%s"/>' % shd
    return '<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % ("<w:rPr>%s</w:rPr>" % p if p else "", esc(text))


def p(content="", jc=None, before=None, after=None, line=None, keep=False, style=None, ind_right=None,
      page_break_before=False, ind_left=None, hanging=None, border_left=None, border_bottom=None):
    pp = ""
    if style:
        pp += '<w:pStyle w:val="%s"/>' % style
    if keep:
        pp += "<w:keepNext/>"
    if page_break_before:
        pp += "<w:pageBreakBefore/>"
    if border_left or border_bottom:
        pp += "<w:pBdr>%s%s</w:pBdr>" % (
            '<w:left w:val="single" w:sz="18" w:space="8" w:color="%s"/>' % border_left if border_left else "",
            '<w:bottom w:val="single" w:sz="6" w:space="1" w:color="%s"/>' % border_bottom if border_bottom else "")
    if before is not None or after is not None or line is not None:
        pp += "<w:spacing%s%s%s/>" % (' w:before="%d"' % before if before is not None else "",
                                      ' w:after="%d"' % after if after is not None else "",
                                      ' w:line="%d" w:lineRule="auto"' % line if line else "")
    if ind_right or ind_left or hanging:
        pp += "<w:ind%s%s%s/>" % (' w:left="%d"' % ind_left if ind_left else "",
                                   ' w:right="%d"' % ind_right if ind_right else "",
                                   ' w:hanging="%d"' % hanging if hanging else "")
    if jc:
        pp += '<w:jc w:val="%s"/>' % jc
    return "<w:p>%s%s</w:p>" % ("<w:pPr>%s</w:pPr>" % pp if pp else "", content)


def tc(width, content, fill=None, mar=None, valign="center", span=1, border_bottom=None):
    """Ячейка таблицы. mar — (верх, слева, низ, справа) в twip."""
    pr = '<w:tcW w:w="%d" w:type="dxa"/>' % width
    if span > 1:
        pr += '<w:gridSpan w:val="%d"/>' % span
    if border_bottom:
        pr += '<w:tcBorders><w:bottom w:val="single" w:sz="4" w:space="0" w:color="%s"/></w:tcBorders>' % border_bottom
    if fill:
        pr += '<w:shd w:val="clear" w:color="auto" w:fill="%s"/>' % fill
    if mar:
        pr += "<w:tcMar>%s</w:tcMar>" % "".join('<w:%s w:w="%d" w:type="dxa"/>' % (s, v) for s, v in
                                               zip(("top", "left", "bottom", "right"), mar))
    if valign:
        pr += '<w:vAlign w:val="%s"/>' % valign
    return "<w:tc><w:tcPr>%s</w:tcPr>%s</w:tc>" % (pr, content or "<w:p/>")


def tr(cells, header=False, cant_split=False):
    pr = ("<w:cantSplit/>" if cant_split else "") + ("<w:tblHeader/>" if header else "")
    return "<w:tr>%s%s</w:tr>" % ("<w:trPr>%s</w:trPr>" % pr if pr else "", "".join(cells))


def tbl(widths, rows, border=None, border_sz=4, jc=None, float_pos=None):
    """Таблица. border — цвет рамок (None — без рамок). float_pos — (x, y) от края страницы, twip:
    таблица стоит на месте независимо от текста над ней (поля на обложке)."""
    pr = ""
    if float_pos:
        pr += ('<w:tblpPr w:leftFromText="0" w:rightFromText="0" w:vertAnchor="page" w:horzAnchor="page" '
               'w:tblpX="%d" w:tblpY="%d"/>' % float_pos)
    pr += '<w:tblW w:w="0" w:type="auto"/>'
    if jc:
        pr += '<w:jc w:val="%s"/>' % jc
    if border:
        pr += "<w:tblBorders>%s</w:tblBorders>" % "".join(
            '<w:%s w:val="single" w:sz="%d" w:space="0" w:color="%s"/>' % (s, border_sz, border)
            for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
    else:
        pr += "<w:tblBorders>%s</w:tblBorders>" % "".join(
            '<w:%s w:val="nil"/>' % s for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
    pr += '<w:tblLayout w:type="fixed"/>'
    grid = "".join('<w:gridCol w:w="%d"/>' % w for w in widths)
    return "<w:tbl><w:tblPr>%s</w:tblPr><w:tblGrid>%s</w:tblGrid>%s</w:tbl>" % (pr, grid, "".join(rows))


def badge(cat, sz=18):
    name, fill, fg = CAT.get(cat, CAT["none"])
    if not fill:
        return ""
    return r(" %s " % name.upper(), b=True, arial=True, color=fg, sz=sz, shd=fill)


class Package:
    """Части docx: картинки, связи (rels) документа и колонтитулов, номера рисунков на странице."""

    def __init__(self):
        self.media = []              # (имя в word/media, байты)
        self.rels = {"document": [], "header": []}
        self.pic_id = 0
        self._media_names = {}

    def media_name(self, key, data, ext):
        if key not in self._media_names:
            name = "image%d.%s" % (len(self.media) + 1, ext)
            self.media.append((name, data))
            self._media_names[key] = name
        return self._media_names[key]

    def rel(self, part, type_, target, external=False):
        rid = "rId%d" % (len(self.rels[part]) + 10)
        self.rels[part].append((rid, type_, target, external))
        return rid

    def image_rel(self, part, key, data):
        ext = "jpg" if data[:3] == b"\xff\xd8\xff" else "png"
        name = self.media_name(key, data, ext)
        for rid, t, target, _ in self.rels[part]:
            if target == "media/" + name:
                return rid
        return self.rel(part, "image", "media/" + name)

    def drawing(self, part, key, data, cx, cy, anchor=None):
        """Рисунок в строке (inline) или привязанный к странице (anchor=(x, y) в EMU, за текстом)."""
        rid = self.image_rel(part, key, data)
        self.pic_id += 1
        n = self.pic_id
        graphic = ('<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                   '<pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="%s"/><pic:cNvPicPr/></pic:nvPicPr>'
                   '<pic:blipFill><a:blip r:embed="%s"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                   '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
                   '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData>'
                   '</a:graphic>' % (esc(str(key)), rid, cx, cy))
        if anchor is None:
            d = ('<wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="%d" cy="%d"/>'
                 '<wp:effectExtent l="0" t="0" r="0" b="0"/><wp:docPr id="%d" name="Picture %d"/>'
                 '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
                 '%s</wp:inline>' % (cx, cy, n, n, graphic))
        else:
            d = ('<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="%d" '
                 'behindDoc="1" locked="1" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
                 '<wp:positionH relativeFrom="page"><wp:posOffset>%d</wp:posOffset></wp:positionH>'
                 '<wp:positionV relativeFrom="page"><wp:posOffset>%d</wp:posOffset></wp:positionV>'
                 '<wp:extent cx="%d" cy="%d"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>'
                 '<wp:docPr id="%d" name="Picture %d"/><wp:cNvGraphicFramePr/>%s</wp:anchor>'
                 % (251657216 + n, anchor[0], anchor[1], cx, cy, n, n, graphic))
        return "<w:r><w:rPr><w:noProof/></w:rPr><w:drawing>%s</w:drawing></w:r>" % d


def fit(data, max_w, max_h, auto=False):
    """Размер рисунка в EMU: по ширине max_w (или исходный при 96 dpi, если auto и он меньше),
    не выше max_h, пропорции сохраняются."""
    pw, ph = image_size(data)
    w = pw * 9525 if auto else max_w
    w = min(w, max_w)
    h = w * ph / pw
    if h > max_h:
        w, h = w * max_h / h, max_h
    return int(w), int(h)


EMU_PER_CM = 360000
TEXT_W_CM = TEXT_W * EMU_PER_TWIP / EMU_PER_CM          # ширина текста на странице, см (17)
TEXT_H_CM = 29.7 - 4.0                                   # высота текста: A4 минус поля 2 + 2 см


def image_cm(data, size="auto"):
    """Размер рисунка в документе, см: (ширина, высота) — как его поставит image_block."""
    frac = dict((k, f) for k, _, f in SIZES).get(size)
    cx, cy = fit(data, int(TEXT_W * EMU_PER_TWIP * (frac or 1.0)), MAX_IMG_H, auto=frac is None)
    return cx / EMU_PER_CM, cy / EMU_PER_CM


def compare_cm(data):
    """Размер картинки в ячейке сравнения, см."""
    cx, cy = fit(data, (CMP_COL - 2 * 108) * EMU_PER_TWIP, CMP_MAX_H, auto=True)
    return cx / EMU_PER_CM, cy / EMU_PER_CM


# ---------------------------------------------------------------------------
# docx: страницы отчёта
# ---------------------------------------------------------------------------
class Builder:
    def __init__(self, rep, images, asset):
        self.rep = rep
        self.images = images
        self.asset = asset           # asset(имя) -> путь к файлу в assets
        self.pk = Package()
        self.fig = 0
        self.warnings = []

    def logo(self, name):
        with open(self.asset(name), "rb") as f:
            return f.read()

    # ---- обложка ----
    def cover(self):
        c = self.rep["cover"]
        pk = self.pk
        out = []
        mgtu, brt = self.logo("report_logo_mgtu.png"), self.logo("report_logo_brt.png")
        top = (pk.drawing("document", "logo_mgtu", mgtu, 582015, 684000) + r("    ") +
               pk.drawing("document", "logo_brt", brt, 1135793, 540000) +
               # полосы справа во всю высоту листа и надпись BAUMAN RACING TEAM внизу — за текстом
               pk.drawing("document", "stripes", self.logo("report_stripes.png"), 2700000, 10692000,
                          anchor=(4644000, 0)) +
               pk.drawing("document", "brt_text", self.logo("report_brt_text.png"), 3240000, 168480,
                          anchor=(720000, 9576000)))
        out.append(p(top, after=0))
        out.append(p(r(c.get("doc_type", "").upper(), b=True, arial=True, color=ORANGE, sz=28, spacing=30),
                     before=2200, after=200, ind_right=3175))
        lines = [x.strip() for x in c.get("title", "").splitlines() if x.strip()] or [""]
        # крупно, как в примере (60 pt); длинное слово не должно вылезать на полосы
        longest = max(len(w) for x in lines for w in (x.split() or [""])) or 1
        size = max(32, min(60, int(330 / (0.62 * longest))))
        for x in lines:
            out.append(p(r(x, b=True, arial=True, color="4F81BD", sz=size * 2), after=0, line=216,
                         ind_right=3175))
        rows = []
        for label, value in c.get("fields", []):
            if not value.strip():                # незаполненное поле на обложку не выводим
                continue
            mar = (90, 0, 90, 120)
            rows.append(tr([
                tc(2268, p(r(label.upper(), b=True, arial=True, color=BLUE, sz=16, spacing=20), after=0),
                   mar=mar, border_bottom="D5E3F0"),
                tc(3628, p(r(value, b=True, sz=24), after=0), mar=mar, border_bottom="D5E3F0")]))
        if rows:
            # поля обложки — на своём месте листа, сколько бы строк ни занимало название
            out.append(tbl([2268, 3628], rows, float_pos=(1134, 11000)))
        out.append(p('<w:r><w:br w:type="page"/></w:r>', after=0))
        return "".join(out)

    # ---- сводка ----
    def summary(self, num):
        out = [p(r("Сводка"), style="Heading1")]
        n = len(num)
        sec_range = "1" if n == 1 else "1–%d" % n
        tail = (", список исправлений — в разделе %d." % (n + 1)) if self.rep["options"].get("checklist") else "."
        out.append(p(r("Все замечания с категориями. Подробности и иллюстрации — в разделе%s %s%s"
                       % ("" if n == 1 else "х", sec_range, tail))))
        cnt = counts(self.rep)
        cats = [c for c in CATEGORIES if c[2]]
        w = TEXT_W // len(cats)
        row1, row2 = [], []
        for k, name, fill, fg in cats:
            row1.append(tc(w, p(r(str(cnt[k]), b=True, arial=True, color=fg, sz=52), after=0, jc="center"),
                           fill=fill, mar=(60, 60, 0, 60), valign=None))
            row2.append(tc(w, p(r(name, b=True, arial=True, color=fg, sz=18), after=0, jc="center"),
                           fill=fill, mar=(0, 60, 80, 60), valign=None))
        out.append(tbl([w] * len(cats), [tr(row1), tr(row2)], border="FFFFFF", border_sz=18))
        out.append(p(after=0))
        widths = [624, 5102, 2041, 1871]
        mar = (50, 100, 50, 100)
        head = [tc(wd, p(r(t, b=True, arial=True, color="FFFFFF", sz=20), after=0), fill=BLUE_DARK, mar=mar)
                for wd, t in zip(widths, ("№", "Замечание", "Раздел", "Категория"))]
        rows = [tr(head, header=True)]
        k = 0
        for si, sec, items in num:
            for no, it in items:
                fill = "F2F2F2" if k % 2 else None
                k += 1
                rows.append(tr([
                    tc(widths[0], p(r(no, b=True, color=BLUE_DARK, sz=20), after=0), fill=fill, mar=mar),
                    tc(widths[1], p(r(it["title"], sz=20), after=0), fill=fill, mar=mar),
                    tc(widths[2], p(r(sec["title"], sz=20), after=0), fill=fill, mar=mar),
                    tc(widths[3], p(badge(it.get("category"), 16), after=0), fill=fill, mar=mar)]))
        if k:
            out.append(tbl(widths, rows, border="D9D9D9"))
        return "".join(out)

    # ---- текст в Markdown ----
    def md_runs(self, runs, sz=None, color=None):
        out = []
        for text, f in runs:
            run = r(text, b=f.get("b"), i=f.get("i"), u=f.get("u") or bool(f.get("link")), strike=f.get("s"),
                    mono=f.get("code"), highlight="yellow" if f.get("mark") else None,
                    shd="EEF1F4" if f.get("code") else None, sz=sz,
                    color=BLUE if f.get("link") else color)
            url = f.get("link")
            if url:
                if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", url):
                    url = "https://" + url
                run = '<w:hyperlink r:id="%s" w:history="1">%s</w:hyperlink>' % (
                    self.pk.rel("document", "hyperlink", url, external=True), run)
            out.append(run)
        return "".join(out)

    def md(self, text, first="", after=None, last_after=None):
        """Текст в Markdown -> абзацы Word. first — фрагменты в начало первого абзаца (подпись плашки)."""
        out = []
        paras = report_md.parse(text)
        if not paras and first:
            paras = [{"kind": "p", "runs": []}]
        for n, q in enumerate(paras):
            k = q["kind"]
            lead = first if n == 0 else ""
            aft = last_after if (n == len(paras) - 1 and last_after is not None) else after
            if k == "h":
                sz = {1: 28, 2: 24, 3: 22}[q["level"]]
                out.append(p(lead + self.md_runs([(t, dict(f, b=True)) for t, f in q["runs"]], sz=sz,
                                                 color=BLUE_DARK if q["level"] < 3 else None),
                             keep=True, before=160, after=60 if aft is None else aft))
            elif k == "li":
                left = 360 + 360 * q["level"]
                out.append(p(lead + r(q["mark"]) + "<w:r><w:tab/></w:r>" + self.md_runs(q["runs"]),
                             ind_left=left, hanging=300, after=60 if aft is None else aft))
            elif k == "quote":
                out.append(p(lead + self.md_runs([(t, dict(f, i=True)) for t, f in q["runs"]], color=GREY),
                             ind_left=200, border_left="8CC0EA", after=aft))
            elif k == "hr":
                out.append(p(lead, border_bottom="BFBFBF", after=aft))
            else:
                out.append(p(lead + self.md_runs(q["runs"]), after=aft))
        return "".join(out)

    # ---- разделы ----
    def note(self, kind, label, text, width=TEXT_W):
        _, fill, color = NOTES.get(kind, NOTES["summary"])
        lead = r(label.strip() + ":  ", b=True, arial=True, color=color) if label.strip() else ""
        return tbl([width], [tr([tc(width, self.md(text, first=lead, after=60, last_after=0), fill=fill,
                                    mar=(120, 200, 120, 200), valign=None)])]) + p(after=0)

    def picture(self, name, max_w, max_h, auto=False):
        data = self.images.get(name)
        if data is None:
            self.warnings.append("нет картинки " + name)
            return None
        cx, cy = fit(data, max_w, max_h, auto)
        return self.pk.drawing("document", name, data, cx, cy)

    def image_block(self, b):
        frac = dict((k, f) for k, _, f in SIZES).get(b.get("size", "auto"))
        run = self.picture(b.get("img"), int(TEXT_W * EMU_PER_TWIP * (frac or 1.0)), MAX_IMG_H, auto=frac is None)
        if run is None:
            return ""
        self.fig += 1
        cap = "Рисунок %d" % self.fig + (" — " + b["caption"].strip() if b.get("caption", "").strip() else "")
        return (p(run, keep=True, after=40, jc="center") +
                p(r(cap, i=True, color=GREY, sz=18), after=200, jc="center"))

    def compare_rows(self, blocks):
        """Подряд идущие сравнения одного замечания — одна таблица с общей шапкой."""
        widths = [CMP_COL, 1020, CMP_COL]
        b0 = blocks[0]
        head = [tc(widths[0], p(r(b0.get("head_a", ""), b=True, arial=True, color="FFFFFF", sz=20), after=0,
                                jc="center"), fill=BLUE_DARK),
                tc(widths[1], p(after=0), fill=BLUE_DARK),
                tc(widths[2], p(r(b0.get("head_b", ""), b=True, arial=True, color="FFFFFF", sz=20), after=0,
                                jc="center"), fill=BLUE_DARK)]
        rows = [tr(head, header=True, cant_split=True)]
        img_w = (CMP_COL - 2 * 108) * EMU_PER_TWIP
        for b in blocks:
            if b.get("label", "").strip():
                rows.append(tr([tc(sum(widths), p(r(b["label"], b=True, arial=True, color=BLUE_DARK, sz=20),
                                                  keep=True, after=0), fill="EAF1F8", span=3, valign=None)],
                               cant_split=True))
            cells = []
            for key in ("img_a", "img_b"):
                run = self.picture(b.get(key), img_w, CMP_MAX_H, auto=True) if b.get(key) else None
                cells.append(p(run or "", before=80, after=80, jc="center"))
            rows.append(tr([tc(widths[0], cells[0]),
                            tc(widths[1], p(r("→", b=True, arial=True, color=ORANGE, sz=60), after=0, jc="center")),
                            tc(widths[2], cells[1])], cant_split=True))
        return tbl(widths, rows, border="D9D9D9", jc="center") + p(after=0)

    def item(self, no, it):
        out = [p(r(no + "  ", b=True, arial=True, color=ORANGE, sz=24) +
                 r(it["title"], b=True, arial=True, color=BLUE_DARK, sz=24) +
                 (r("   ") + badge(it.get("category")) if CAT.get(it.get("category"), CAT["none"])[1] else ""),
                 style="Heading2", keep=True, before=200, after=80)]
        blocks = it.get("blocks", [])
        i = 0
        while i < len(blocks):
            b = blocks[i]
            if b.get("type") == "link":
                b = report_md.link_block_to_text(b)
            t = b.get("type")
            if t == "text" and b.get("text", "").strip():
                out.append(self.md(b["text"]))
            elif t == "image":
                out.append(self.image_block(b))
            elif t == "compare":
                j = i
                while j < len(blocks) and blocks[j].get("type") == "compare":
                    j += 1
                out.append(self.compare_rows(blocks[i:j]))
                i = j
                continue
            elif t == "note" and (b.get("text", "").strip() or b.get("label", "").strip()):
                out.append(self.note(b.get("kind"), b.get("label", ""), b.get("text", "")))
            i += 1
        return "".join(out)

    def section(self, si, sec, items, first):
        out = [p(r("%d. %s" % (si, sec["title"])), style="Heading1",
                 page_break_before=bool(first or sec.get("new_page")))]
        if sec.get("summary", "").strip():
            out.append(self.note("summary", "Итог", sec["summary"]))
        for no, it in items:
            out.append(self.item(no, it))
        return "".join(out)

    # ---- что исправить ----
    def checklist(self, num):
        order = {k: n for n, k in enumerate(CHECK_ORDER)}
        todo = [(order[it.get("category")], si, ii, no, it)
                for si, sec, items in num for ii, (no, it) in enumerate(items)
                if it.get("category") in order]
        todo.sort(key=lambda x: x[:3])
        out = [p(r("%d. Что исправить" % (len(num) + 1)), style="Heading1", page_break_before=True),
               p(r("Чек-лист для исполнителя. Флажки нажимаются: отмечайте выполненное прямо в документе."))]
        widths = [624, 737, 6406, 1871]
        mar = (50, 100, 50, 100)
        head = [tc(wd, p(r(t, b=True, arial=True, color="FFFFFF", sz=20), after=0), fill=BLUE_DARK, mar=mar)
                for wd, t in zip(widths, ("", "№", "Что сделать", "Категория"))]
        rows = [tr(head, header=True)]
        for k, (_, si, ii, no, it) in enumerate(todo):
            box = ('<w:sdt><w:sdtPr><w:id w:val="%d"/><w14:checkbox><w14:checked w14:val="0"/>'
                   '<w14:checkedState w14:val="2612" w14:font="MS Gothic"/>'
                   '<w14:uncheckedState w14:val="2610" w14:font="MS Gothic"/></w14:checkbox></w:sdtPr>'
                   '<w:sdtContent><w:r><w:rPr><w:rFonts w:ascii="MS Gothic" w:eastAsia="MS Gothic" '
                   'w:hAnsi="MS Gothic"/><w:color w:val="%s"/><w:sz w:val="28"/></w:rPr><w:t>☐</w:t></w:r>'
                   '</w:sdtContent></w:sdt>' % (1000 + k, BLUE_DARK))
            rows.append(tr([tc(widths[0], p(box, after=0, jc="center"), mar=mar),
                            tc(widths[1], p(r(no, b=True, arial=True, color=ORANGE, sz=20), after=0), mar=mar),
                            tc(widths[2], p(r(it["title"], sz=20), after=0), mar=mar),
                            tc(widths[3], p(badge(it.get("category"), 16), after=0), mar=mar)]))
        if todo:
            out.append(tbl(widths, rows, border="D9D9D9"))
        else:
            out.append(p(r("Исправлять нечего.", i=True, color=GREY)))
        if self.rep["options"].get("recheck"):
            out.append(p(r("Повторное ревью: ", b=True, arial=True, color=BLUE_DARK) + r("[дата]   ·   ") +
                         r("Ревьюер: ", b=True, arial=True, color=BLUE_DARK) + r("[ФИО]"), before=360))
        return "".join(out)

    # ---- колонтитулы ----
    def header(self):
        pk = self.pk
        dep = department(self.rep)
        text = "Bauman Racing Team" + (" · " + dep if dep else "")
        logos = (pk.drawing("header", "logo_mgtu", self.logo("report_logo_mgtu.png"), 275692, 324000) + r("  ") +
                 pk.drawing("header", "logo_brt", self.logo("report_logo_brt.png"), 530035, 251999))
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:hdr %s>%s</w:hdr>'
                % (NS, p(r(text, color=GREY, sz=18) + "<w:r><w:tab/></w:r>" + logos, style="Header")))

    def footer(self):
        g = '<w:rPr><w:color w:val="%s"/><w:sz w:val="18"/></w:rPr>' % GREY
        page = ('<w:r>%s<w:fldChar w:fldCharType="begin"/></w:r><w:r>%s<w:instrText xml:space="preserve"> PAGE '
                '</w:instrText></w:r><w:r>%s<w:fldChar w:fldCharType="separate"/></w:r><w:r>%s<w:t>2</w:t></w:r>'
                '<w:r>%s<w:fldChar w:fldCharType="end"/></w:r>' % (g, g, g, g, g))
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:ftr %s>%s</w:ftr>'
                % (NS, p(r(title_one_line(self.rep), b=True, arial=True, color=BLUE_DARK, sz=18) +
                         "<w:r><w:tab/></w:r>" + r("стр. ", color=GREY, sz=18) + page, style="Footer")))

    def document(self):
        num = numbered(self.rep)
        body = [self.cover()]
        if self.rep["options"].get("summary"):
            body.append(self.summary(num))
        first = True                 # первый раздел — всегда с новой страницы (после сводки)
        for si, sec, items in num:
            body.append(self.section(si, sec, items, first))
            first = False
        if self.rep["options"].get("checklist"):
            body.append(self.checklist(num))
        hid = self.pk.rel("document", "header", "header1.xml")
        fid = self.pk.rel("document", "footer", "footer1.xml")
        sect = ('<w:sectPr><w:headerReference w:type="default" r:id="%s"/><w:footerReference w:type="default" '
                'r:id="%s"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1134" w:right="1134" '
                'w:bottom="1134" w:left="1134" w:header="567" w:footer="567" w:gutter="0"/>'
                '<w:cols w:space="720"/><w:titlePg/><w:docGrid w:linePitch="360"/></w:sectPr>' % (hid, fid))
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document %s><w:body>%s%s</w:body>'
                '</w:document>' % (NS, "".join(body), sect))


STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
          '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:eastAsia="Calibri" w:hAnsi="Calibri" '
          'w:cs="Calibri"/><w:sz w:val="22"/><w:szCs w:val="22"/><w:lang w:val="ru-RU" w:eastAsia="en-US" '
          'w:bidi="ar-SA"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="200" w:line="276" '
          'w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
          '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
          '<w:next w:val="Normal"/><w:uiPriority w:val="9"/><w:qFormat/><w:pPr><w:keepNext/><w:keepLines/>'
          '<w:spacing w:before="360" w:after="160"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:bCs/>'
          '<w:color w:val="17619E"/><w:sz w:val="34"/><w:szCs w:val="34"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>'
          '<w:next w:val="Normal"/><w:uiPriority w:val="9"/><w:unhideWhenUsed/><w:qFormat/><w:pPr><w:keepNext/>'
          '<w:keepLines/><w:outlineLvl w:val="1"/></w:pPr><w:rPr><w:b/><w:bCs/><w:color w:val="17619E"/>'
          '<w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="Header"><w:name w:val="header"/><w:basedOn w:val="Normal"/>'
          '<w:pPr><w:tabs><w:tab w:val="right" w:pos="9638"/></w:tabs><w:spacing w:after="0" w:line="240" '
          'w:lineRule="auto"/></w:pPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="Footer"><w:name w:val="footer"/><w:basedOn w:val="Normal"/>'
          '<w:pPr><w:tabs><w:tab w:val="right" w:pos="9638"/></w:tabs><w:spacing w:after="0" w:line="240" '
          'w:lineRule="auto"/></w:pPr></w:style>'
          '<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/><w:uiPriority w:val="99"/>'
          '<w:unhideWhenUsed/><w:rPr><w:color w:val="4091D0"/><w:u w:val="single"/></w:rPr></w:style>'
          '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/>'
          '<w:uiPriority w:val="99"/><w:semiHidden/><w:unhideWhenUsed/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/>'
          '<w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/><w:bottom w:w="0" '
          'w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
          '</w:styles>')

SETTINGS = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:zoom w:percent="100"/><w:defaultTabStop w:val="720"/><w:characterSpacingControl '
            'w:val="doNotCompress"/><w:compat><w:compatSetting w:name="compatibilityMode" '
            'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>')

REL_TYPES = {
    "image": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
    "hyperlink": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
    "header": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header",
    "footer": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer",
    "styles": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles",
    "settings": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings",
}


def rels_xml(items):
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">%s</Relationships>'
            % "".join('<Relationship Id="%s" Type="%s" Target="%s"%s/>'
                      % (rid, REL_TYPES[t], esc(target), ' TargetMode="External"' if ext else "")
                      for rid, t, target, ext in items))


def write_docx(path, rep, images, asset):
    """Собрать отчёт в docx. asset(имя) -> путь к логотипам. Возвращает список замечаний (warnings)."""
    b = Builder(rep, images, asset)
    document = b.document()
    header, footer = b.header(), b.footer()
    pk = b.pk
    doc_rels = [("rId1", "styles", "styles.xml", False), ("rId2", "settings", "settings.xml", False)]
    doc_rels += pk.rels["document"]
    title = title_one_line(rep)
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    author = next((v for label, v in rep["cover"]["fields"] if label.strip().lower().startswith("автор")), "")
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><cp:coreProperties '
            'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:title>%s</dc:title>'
            '<dc:subject>%s</dc:subject><dc:creator>%s</dc:creator>'
            '<dcterms:created xsi:type="dcterms:W3CDTF">%s</dcterms:created>'
            '<dcterms:modified xsi:type="dcterms:W3CDTF">%s</dcterms:modified></cp:coreProperties>'
            % (esc(title), esc("Bauman Racing Team · " + department(rep)), esc(author), now, now))
    app = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Properties '
           'xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
           '<Application>PCB 2 STEP Converter</Application></Properties>')
    ctypes = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
              '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
              '<Default Extension="xml" ContentType="application/xml"/>'
              '<Default Extension="png" ContentType="image/png"/>'
              '<Default Extension="jpg" ContentType="image/jpeg"/>'
              '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
              'wordprocessingml.document.main+xml"/>'
              '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.'
              'wordprocessingml.styles+xml"/>'
              '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.'
              'wordprocessingml.settings+xml"/>'
              '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.'
              'wordprocessingml.header+xml"/>'
              '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.'
              'wordprocessingml.footer+xml"/>'
              '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.'
              'core-properties+xml"/>'
              '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.'
              'extended-properties+xml"/></Types>')
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                 'officeDocument" Target="word/document.xml"/>'
                 '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/'
                 'metadata/core-properties" Target="docProps/core.xml"/>'
                 '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                 'extended-properties" Target="docProps/app.xml"/></Relationships>')
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ctypes)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("docProps/core.xml", core)
        z.writestr("docProps/app.xml", app)
        z.writestr("word/document.xml", document)
        z.writestr("word/styles.xml", STYLES)
        z.writestr("word/settings.xml", SETTINGS)
        z.writestr("word/header1.xml", header)
        z.writestr("word/footer1.xml", footer)
        z.writestr("word/_rels/document.xml.rels", rels_xml(doc_rels))
        z.writestr("word/_rels/header1.xml.rels", rels_xml(pk.rels["header"]))
        for name, data in pk.media:
            z.writestr("word/media/" + name, data, compress_type=zipfile.ZIP_STORED)
    try:
        os.replace(tmp, path)
    except PermissionError:
        os.remove(tmp)
        raise PermissionError("файл открыт в Word — закройте его и повторите: " + path)
    return b.warnings


# ---------------------------------------------------------------------------
# PDF через Word
# ---------------------------------------------------------------------------
_PS = r"""param([string]$src, [string]$dst)
$ErrorActionPreference = 'Stop'
$w = New-Object -ComObject Word.Application
try {
    $d = $w.Documents.Open($src, $false, $true, $false)
    try { $d.ExportAsFixedFormat($dst, 17) } finally { $d.Close(0) }
} finally {
    # Word, открытый пользователем, не закрываем: только если в нём не осталось документов
    if ($w.Documents.Count -eq 0) { $w.Quit() }
}
"""


def to_pdf(docx, pdf, timeout=180):
    """PDF из docx через установленный Microsoft Word. Возвращает None или текст ошибки."""
    script = os.path.join(tempfile.gettempdir(), "pcb_step_plus_to_pdf.ps1")
    with open(script, "w", encoding="utf-8-sig") as f:
        f.write(_PS)
    try:
        res = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                              "-File", script, os.path.abspath(docx), os.path.abspath(pdf)],
                             capture_output=True, timeout=timeout, creationflags=0x08000000)  # без окна
    except subprocess.TimeoutExpired:
        return ("Word не ответил за %d с. Возможно, он ждёт ответа в своём окне (активация, восстановление "
                "документов) — откройте Word, закройте окно и повторите." % timeout)
    except OSError as e:
        return "не удалось запустить PowerShell: %s" % e
    if res.returncode != 0 or not os.path.isfile(pdf):
        err = (res.stderr or res.stdout).decode("cp866", "replace").strip().splitlines()
        msg = next((x for x in err if x.strip()), "код %d" % res.returncode)
        if "80040154" in msg or "Word.Application" in msg:
            return "Microsoft Word не найден — PDF можно сохранить из Word вручную"
        return "Word не сохранил PDF: " + msg
    return None
