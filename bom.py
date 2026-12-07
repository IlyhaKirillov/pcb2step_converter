# -*- coding: utf-8 -*-
"""
BOM (перечень компонентов) для пайки и закупки — галочка «BOM» в разделе Gerber.

Откуда данные:
  - компоненты платы — из Altium, в том же запуске, что и Gerber: скрипт перечисляет компоненты
    открытой платы (altium_export, DumpComponents) — обозначение с суффиксом канала (R12_1),
    Comment, посадочное место, сторона, число выводов и выводов с отверстием, SourceUniqueId;
  - ссылки, Manufacturer, Part Number — из схем проекта (.SchDoc читаются напрямую, только чтение):
    компонент схемы находится по последней части SourceUniqueId.
Ссылки у компонентов BRT записаны в ComponentLink1URL, ComponentLink2URL… в случайном порядке
(то магазин первым, то даташит), подписи тоже разные — поэтому вид ссылки определяется по адресу.

Результат — xlsx без сторонних библиотек (Office Open XML собирается вручную, см. write_xlsx).
"""

import datetime
import math
import os
import re
import struct
import zipfile
from xml.sax.saxutils import escape

# ---------------------------------------------------------------------------
# Ссылки: магазин или документация
# ---------------------------------------------------------------------------
SHOPS = ("chipdip.ru", "radioremont.com", "mouser.", "farnell.", "lcsc.com", "digikey.", "elitan.ru",
         "promelec.ru", "compel.ru", "terraelectronica.ru", "platan.ru", "aliexpress.", "ozon.ru",
         "amperkot.ru", "market.yandex.", "voltmaster.ru", "electronshik.ru", "getchips.ru", "efind.ru")


def link_kind(url):
    """"shop" — страница магазина, "doc" — даташит или страница производителя.
    Проверено на 701 ссылке в схемах brt9-tsal и Production-February-2026."""
    u = url.strip().lower()
    host = re.sub(r"^https?://", "", u).split("/")[0]
    if u.split("?")[0].endswith(".pdf") or "datasheet" in u or "/lib/" in u or "pdm_docs" in u:
        return "doc"
    if any(s in host for s in SHOPS):
        return "shop"
    return "doc"


# ---------------------------------------------------------------------------
# Схемы (.SchDoc): параметры компонентов
# ---------------------------------------------------------------------------
def _fields(body):
    """Запись '|KEY=VAL|...' -> dict. Значения с префиксом %UTF8% — в UTF-8 (заменяют обычные)."""
    f = {}
    for part in body.rstrip(b"\x00").split(b"|"):
        if b"=" not in part:
            continue
        k, v = part.split(b"=", 1)
        k = k.decode("ascii", "replace")
        if k.startswith("%UTF8%"):
            f[k[6:]] = v.decode("utf-8", "replace")
        elif k not in f:
            f[k] = v.decode("mbcs", "replace")
    return f


def _sch_records(path):
    """Записи схемы по порядку. Первая — заголовок; OwnerIndex N указывает на запись N + 1
    (проверено на SignalReceiver.SchDoc: все Designator и параметры компонентов сходятся)."""
    import olefile
    with olefile.OleFileIO(path) as ole:
        d = ole.openstream("FileHeader").read()
    recs, i = [], 0
    while i + 4 <= len(d):
        n = struct.unpack_from("<I", d, i)[0]
        typ, n = n >> 24, n & 0xFFFFFF
        body = d[i + 4:i + 4 + n]
        i += 4 + n
        recs.append(_fields(body) if typ == 0 else {})
    return recs


def project_schdocs(project):
    base = os.path.dirname(os.path.abspath(project))
    out = []
    with open(project, encoding="mbcs", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line.startswith("DocumentPath=") and line.lower().endswith(".schdoc"):
                p = line.split("=", 1)[1]
                out.append(os.path.normpath(p if os.path.isabs(p) else os.path.join(base, p)))
    return out


def schematic_params(project, log=print):
    """{UniqueID компонента схемы: {"links": [url по номеру Link], "Manufacturer", "Part Number"}}."""
    out = {}
    for path in project_schdocs(project):
        if not os.path.exists(path):
            log("BOM: схема не найдена: " + path)
            continue
        try:
            recs = _sch_records(path)
        except Exception as e:
            log("BOM: схему не прочитать (%s): %s" % (e, path))
            continue
        comps = {}
        for idx, r in enumerate(recs):
            if r.get("RECORD") == "1" and r.get("UniqueID"):
                comps[idx] = out.setdefault(r["UniqueID"], {"links": {},
                                                            "desc": r.get("ComponentDescription", "").strip()})
        for r in recs:
            if r.get("RECORD") != "41" or "OwnerIndex" not in r:
                continue
            c = comps.get(int(r["OwnerIndex"]) + 1)
            if c is None:
                continue
            name, text = r.get("Name", ""), r.get("Text", "").strip()
            m = re.match(r"ComponentLink(\d+)URL$", name)
            if m and text:
                c["links"][int(m.group(1))] = text
            elif name in ("Manufacturer", "Part Number") and text and text != "*":
                c[name] = text
    for c in out.values():
        c["links"] = [c["links"][k] for k in sorted(c["links"])]
    return out


# ---------------------------------------------------------------------------
# Компоненты платы из Altium (файл DumpComponents)
# ---------------------------------------------------------------------------
# ComponentKind Altium: 0 Standard, 1 Mechanical, 2 Graphical, 3 Net Tie (в BOM), 4 Net Tie (не в BOM),
# 5 Standard (не в BOM), 6 Jumper — порядок по справке Altium (TComponentKind); на платах BRT
# встречается только 0, остальные значения не проверены.
BOM_KINDS = {0, 1, 3}


def _read_text(path):
    raw = open(path, "rb").read()
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", "replace")
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le", "replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("mbcs", "replace")


def _num(s):
    try:
        return float(s.strip().replace(",", "."))
    except ValueError:
        return 0.0


def read_components(path):
    """Строки DumpComponents (через табуляцию) -> список словарей."""
    comps = []
    for line in _read_text(path).splitlines():
        p = line.split("\t")
        if len(p) < 13:
            continue
        comps.append({"des": p[0].strip(), "comment": p[1].strip(), "pattern": p[2].strip(),
                      "side": "Bottom" if p[3].strip() == "1" else "Top",
                      "x": _num(p[4]), "y": _num(p[5]), "rot": _num(p[6]),
                      "uid": p[7].strip(), "libref": p[8].strip(), "desc": p[9].strip(),
                      "kind": int(_num(p[10])), "pads": int(_num(p[11])), "th_pads": int(_num(p[12]))})
    return comps


# ---------------------------------------------------------------------------
# Сборка BOM
# ---------------------------------------------------------------------------
PASSIVE = ("R", "C", "L", "FB")      # для них запас на потери при пайке


def _des_key(d):
    """Естественный порядок: R2 раньше R10, R12_1 раньше R12_2."""
    return [int(t) if t.isdigit() else t.upper() for t in re.split(r"(\d+)", d)]


def _prefix(d):
    m = re.match(r"[A-Za-z]+", d)
    return m.group(0).upper() if m else ""


def des_list(des):
    """Обозначения через запятую; три и больше подряд (R1, R2, R3) — диапазоном R1–R3."""
    items = sorted(des, key=_des_key)
    out, run = [], []

    def flush():
        if len(run) >= 3:
            out.append("%s–%s" % (run[0][2], run[-1][2]))
        else:
            out.extend(r[2] for r in run)
        run.clear()
    for d in items:
        m = re.match(r"([A-Za-z]+)(\d+)$", d)
        if m:
            p, n = m.group(1), int(m.group(2))
            if run and run[-1][0] == p and run[-1][1] == n - 1:
                run.append((p, n, d))
                continue
            flush()
            run.append((p, n, d))
        else:
            flush()
            out.append(d)
    flush()
    return ", ".join(out)


def reserve(prefix, qty, opt):
    """Запас на потери: только пассивка (R, C, L, FB), % от количества, но не меньше минимума."""
    if prefix not in PASSIVE or qty <= 0:
        return 0
    return max(int(math.ceil(qty * opt.get("bom_reserve_pct", 10) / 100.0)), int(opt.get("bom_reserve_min", 2)))


def build(comps, sch, opt):
    """Группировка по (Comment, посадочное место). Возвращает (rows, excluded, warnings)."""
    kits = max(1, int(opt.get("bom_kits", 1)))
    groups, excluded, no_sch = {}, [], []
    for c in comps:
        if c["kind"] not in BOM_KINDS or c["pads"] == 0:
            excluded.append(c)          # логотип, картинка, «не в BOM»
            continue
        info = sch.get(c["uid"].split("\\")[-1]) if c["uid"] else None
        if info is None:
            no_sch.append(c["des"])
            info = {"links": []}
        g = groups.setdefault((c["comment"], c["pattern"]), {
            "comment": c["comment"], "pattern": c["pattern"], "des": [], "desc": "", "sides": set(),
            "tht": False, "shop": [], "doc": [], "Manufacturer": "", "Part Number": ""})
        g["des"].append(c["des"])
        g["desc"] = g["desc"] or c["desc"] or info.get("desc", "")      # с платы, иначе из схемы
        g["sides"].add(c["side"])
        g["tht"] |= c["th_pads"] > 0
        for u in info["links"]:
            lst = g["shop"] if link_kind(u) == "shop" else g["doc"]
            if u not in lst:
                lst.append(u)
        for k in ("Manufacturer", "Part Number"):
            g[k] = g[k] or info.get(k, "")
    rows = []
    for g in groups.values():
        n = len(g["des"])
        pre = _prefix(min(g["des"], key=_des_key))
        g.update({"n": n, "prefix": pre, "order": n * kits + reserve(pre, n * kits, opt),
                  "mount": "THT" if g["tht"] else "SMD",
                  "side": " + ".join(s for s in ("Top", "Bottom") if s in g["sides"]),
                  "des_text": des_list(g["des"]), "problems": []})
        if not g["shop"]:
            g["problems"].append("нет ссылки на магазин")
        if not g["desc"]:
            g["problems"].append("нет описания")
        rows.append(g)
    by_comment = {}
    for g in rows:
        by_comment.setdefault(g["comment"], []).append(g)
    for comment, lst in by_comment.items():
        if len(lst) > 1:
            for g in lst:
                g["problems"].append("тот же Comment с другим корпусом: " +
                                     ", ".join(x["pattern"] for x in lst if x is not g))
    rows.sort(key=lambda g: _des_key(min(g["des"], key=_des_key)))

    warnings = []
    bad = [g for g in rows if g["problems"]]
    if bad:
        warnings.append("BOM: у %d позиций есть замечания (оранжевые строки): %s"
                        % (len(bad), "; ".join("%s — %s" % (g["des_text"], ", ".join(g["problems"]))
                                               for g in bad[:4]) + (" …" if len(bad) > 4 else "")))
    if no_sch:
        warnings.append("BOM: %d компонентов не найдены в схемах проекта, ссылок у них нет: %s"
                        % (len(no_sch), des_list(no_sch)))
    return rows, excluded, warnings


# ---------------------------------------------------------------------------
# xlsx (Office Open XML вручную: без openpyxl, чтобы не раздувать программу)
# ---------------------------------------------------------------------------
# Стили (индексы cellXfs в _STYLES): 0 обычный, 1 шапка таблицы, 2 ячейка, 3 ячейка с замечанием,
# 4 ссылка, 5 заголовок листа, 6 оранжевый текст, 7 число по центру, 8 число с замечанием, 9 серый текст
ST_CELL, ST_HEAD, ST_TEXT, ST_WARN, ST_LINK, ST_TITLE, ST_NOTE, ST_NUM, ST_NUMWARN, ST_MUTED = range(10)

_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="6">
<font><sz val="10"/><name val="Calibri"/></font>
<font><b/><sz val="10"/><name val="Calibri"/></font>
<font><u/><sz val="10"/><color rgb="FF0563C1"/><name val="Calibri"/></font>
<font><b/><sz val="14"/><color rgb="FF124E80"/><name val="Calibri"/></font>
<font><b/><sz val="10"/><color rgb="FFB35C00"/><name val="Calibri"/></font>
<font><sz val="10"/><color rgb="FF707070"/><name val="Calibri"/></font>
</fonts>
<fills count="4">
<fill><patternFill patternType="none"/></fill>
<fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFDCE6F1"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFFE4C4"/><bgColor indexed="64"/></patternFill></fill>
</fills>
<borders count="2">
<border><left/><right/><top/><bottom/><diagonal/></border>
<border><left style="thin"><color rgb="FFB0B0B0"/></left><right style="thin"><color rgb="FFB0B0B0"/></right>
<top style="thin"><color rgb="FFB0B0B0"/></top><bottom style="thin"><color rgb="FFB0B0B0"/></bottom><diagonal/></border>
</borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="10">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="center" horizontal="center" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="2" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="0" fontId="4" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="top" horizontal="center"/></xf>
<xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment vertical="top" horizontal="center"/></xf>
<xf numFmtId="0" fontId="5" fillId="0" borderId="0" xfId="0" applyFont="1"/>
</cellXfs>
</styleSheet>
"""


def _col(n):
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


class Sheet:
    """Лист: ячейки (row, col) -> (значение, стиль), ссылки, ширины колонок, закреплённая шапка."""

    def __init__(self, name):
        self.name = name[:31]
        self.cells = {}
        self.links = {}
        self.widths = []
        self.freeze = 0          # строк сверху, закреплённых при прокрутке
        self.filter = None       # (строка шапки, число колонок)

    def set(self, r, c, v, style=ST_CELL, link=None):
        self.cells[(r, c)] = (v, style)
        if link:
            self.links[(r, c)] = link

    def xml(self):
        rows = {}
        for (r, c), v in self.cells.items():
            rows.setdefault(r, []).append((c, v))
        out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
               '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
               'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">']
        out.append('<sheetViews><sheetView workbookViewId="0">')
        if self.freeze:
            out.append('<pane ySplit="%d" topLeftCell="A%d" activePane="bottomLeft" state="frozen"/>'
                       % (self.freeze, self.freeze + 1))
        out.append('</sheetView></sheetViews>')
        if self.widths:
            out.append("<cols>" + "".join('<col min="%d" max="%d" width="%s" customWidth="1"/>' % (i + 1, i + 1, w)
                                          for i, w in enumerate(self.widths)) + "</cols>")
        out.append("<sheetData>")
        for r in sorted(rows):
            out.append('<row r="%d">' % (r + 1))
            for c, (v, st) in sorted(rows[r]):
                ref = "%s%d" % (_col(c), r + 1)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    out.append('<c r="%s" s="%d"><v>%s</v></c>' % (ref, st, v))
                else:
                    out.append('<c r="%s" s="%d" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>'
                               % (ref, st, escape("" if v is None else str(v))))
            out.append("</row>")
        out.append("</sheetData>")
        if self.filter:
            hr, nc = self.filter
            last = max((r for (r, c) in self.cells), default=hr)
            out.append('<autoFilter ref="A%d:%s%d"/>' % (hr + 1, _col(nc - 1), last + 1))
        if self.links:
            out.append("<hyperlinks>" + "".join('<hyperlink ref="%s%d" r:id="rId%d"/>' % (_col(c), r + 1, k + 1)
                                                for k, (r, c) in enumerate(sorted(self.links))) + "</hyperlinks>")
        out.append('<pageMargins left="0.4" right="0.4" top="0.5" bottom="0.5" header="0.3" footer="0.3"/>')
        out.append('<pageSetup paperSize="9" orientation="landscape" fitToHeight="0"/>')
        out.append("</worksheet>")
        return "\n".join(out)

    def rels(self):
        return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
                "".join('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                        'relationships/hyperlink" Target="%s" TargetMode="External"/>'
                        % (k + 1, escape(self.links[rc], {'"': "&quot;"}))
                        for k, rc in enumerate(sorted(self.links))) +
                "</Relationships>")


def write_xlsx(path, sheets):
    """Книга xlsx из листов Sheet. Строки — inlineStr (без общей таблицы строк)."""
    ct = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
          '<Default Extension="xml" ContentType="application/xml"/>',
          '<Override PartName="/xl/workbook.xml" '
          'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
          '<Override PartName="/xl/styles.xml" '
          'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>']
    ct += ['<Override PartName="/xl/worksheets/sheet%d.xml" '
           'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % (i + 1)
           for i in range(len(sheets))]
    ct.append("</Types>")
    wb = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
          '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
          'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' +
          "".join('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (escape(s.name, {'"': "&quot;"}), i + 1, i + 1)
                  for i, s in enumerate(sheets)) + "</sheets></workbook>")
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
               "".join('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                       'relationships/worksheet" Target="worksheets/sheet%d.xml"/>' % (i + 1, i + 1)
                       for i in range(len(sheets))) +
               '<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
               'relationships/styles" Target="styles.xml"/></Relationships>' % (len(sheets) + 1))
    root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                 '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                 '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                 'relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "\n".join(ct))
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        z.writestr("xl/styles.xml", _STYLES)
        for i, s in enumerate(sheets):
            z.writestr("xl/worksheets/sheet%d.xml" % (i + 1), s.xml())
            if s.links:
                z.writestr("xl/worksheets/_rels/sheet%d.xml.rels" % (i + 1), s.rels())
    os.replace(tmp, path)       # файл открыт в Excel -> PermissionError, старый файл цел


# ---------------------------------------------------------------------------
# Листы
# ---------------------------------------------------------------------------
def _links_cell(sh, r, c, urls, style):
    """Ссылки в ячейке — каждая с новой строки; кликается первая (у ячейки одна гиперссылка)."""
    if urls:
        sh.set(r, c, "\n".join(urls), ST_WARN if style == ST_WARN else ST_LINK, link=urls[0])
    else:
        sh.set(r, c, "", style)


def board_sheet(board, rows, excluded, opt, extra_cols):
    """Лист BOM одной платы: по строке на позицию, колонка «Запаяно» — отмечать при пайке."""
    kits = max(1, int(opt.get("bom_kits", 1)))
    sh = Sheet("BOM")
    sh.set(0, 0, "BOM: " + board, ST_TITLE)
    sh.set(1, 0, "Позиций %d, компонентов %d на плату. Комплектов %d; запас на пассивку (R, C, L, FB) "
                 "%d %%, не меньше %d шт. Выгружено %s, PCB 2 STEP Converter."
           % (len(rows), sum(g["n"] for g in rows), kits, opt.get("bom_reserve_pct", 10),
              opt.get("bom_reserve_min", 2), datetime.date.today().strftime("%d.%m.%Y")), ST_MUTED)
    if any(g["problems"] for g in rows):
        sh.set(2, 0, "Оранжевые строки — есть замечание (колонка «Замечания»).", ST_NOTE)
    head = ["№", "Обозначения", "Наименование", "Описание", "Корпус", "Монтаж", "Сторона",
            "На плату", "На заказ", "Купить", "Даташит"] + extra_cols + ["Запаяно", "Замечания"]
    widths = [4, 22, 20, 36, 16, 9, 9, 7, 7, 40, 40] + [16] * len(extra_cols) + [8, 30]
    hr = 3
    for c, h in enumerate(head):
        sh.set(hr, c, h, ST_HEAD)
    sh.widths, sh.freeze, sh.filter = widths, hr + 1, (hr, len(head))
    for k, g in enumerate(rows):
        r = hr + 1 + k
        st = ST_WARN if g["problems"] else ST_TEXT
        num = ST_NUMWARN if g["problems"] else ST_NUM
        vals = [(k + 1, num), (g["des_text"], st), (g["comment"], st), (g["desc"], st), (g["pattern"], st),
                (g["mount"], num), (g["side"], num), (g["n"], num), (g["order"], num)]
        for c, (v, s) in enumerate(vals):
            sh.set(r, c, v, s)
        _links_cell(sh, r, 9, g["shop"], st)
        _links_cell(sh, r, 10, g["doc"], st)
        for j, key in enumerate(extra_cols):
            sh.set(r, 11 + j, g.get(key, ""), st)
        sh.set(r, 11 + len(extra_cols), "", num)
        sh.set(r, 12 + len(extra_cols), "; ".join(g["problems"]), st)
    if excluded:
        r = hr + 2 + len(rows)
        sh.set(r, 1, "Не входят в BOM (без выводов или помечены «не в BOM»): " +
               ", ".join("%s (%s)" % (c["des"], c["libref"] or c["comment"]) for c in excluded), ST_MUTED)
    return sh


def _extra_cols(rows):
    return [k for k in ("Manufacturer", "Part Number") if any(g.get(k) for g in rows)]


def make_board_bom(comp_file, project, dest_dir, board, opt, log=print):
    """BOM платы в dest_dir\\<плата>_BOM.xlsx. Возвращает {"path", "rows", "positions", "count",
    "warnings"} или {"path": None, "warnings": [...]}, если компонентов нет (например, панель)."""
    comps = read_components(comp_file) if os.path.exists(comp_file) else None
    if comps is None:
        return {"path": None, "rows": [], "warnings": ["BOM: Altium не выдал список компонентов — BOM не создан."]}
    rows, excluded, warnings = build(comps, schematic_params(project, log), opt)
    if not rows:
        return {"path": None, "rows": [], "warnings": [
            "BOM: на плате нет компонентов (панель?) — BOM не создан. Выгрузите BOM для самих плат."]}
    path = os.path.join(dest_dir, board + "_BOM.xlsx")
    write_xlsx(path, [board_sheet(board, rows, excluded, opt, _extra_cols(rows))])
    log("BOM: %s — позиций %d, компонентов %d" % (path, len(rows), sum(g["n"] for g in rows)))
    return {"path": path, "rows": rows, "positions": len(rows), "count": sum(g["n"] for g in rows),
            "warnings": warnings}


def write_purchase(path, boards, opt):
    """Общий лист закупки по нескольким платам: одинаковые позиции (Comment + корпус) складываются.
    boards — [(имя платы, rows)]. Запас считается от общего количества."""
    kits = max(1, int(opt.get("bom_kits", 1)))
    merged = {}
    for board, rows in boards:
        for g in rows:
            m = merged.setdefault((g["comment"], g["pattern"]), {
                "comment": g["comment"], "pattern": g["pattern"], "desc": g["desc"], "mount": g["mount"],
                "prefix": g["prefix"], "n": 0, "where": [], "shop": [], "doc": [],
                "Manufacturer": g.get("Manufacturer", ""), "Part Number": g.get("Part Number", "")})
            m["n"] += g["n"]
            m["where"].append("%s: %d" % (board, g["n"]))
            for k in ("shop", "doc"):
                m[k] += [u for u in g[k] if u not in m[k]]
            m["desc"] = m["desc"] or g["desc"]
    items = sorted(merged.values(), key=lambda m: (m["prefix"], _des_key(m["comment"])))
    extra = _extra_cols(items)
    sh = Sheet("Закупка")
    sh.set(0, 0, "Закупка: " + ", ".join(b for b, _ in boards), ST_TITLE)
    sh.set(1, 0, "Комплектов каждой платы %d; запас на пассивку (R, C, L, FB) %d %%, не меньше %d шт. "
                 "Выгружено %s." % (kits, opt.get("bom_reserve_pct", 10), opt.get("bom_reserve_min", 2),
                                    datetime.date.today().strftime("%d.%m.%Y")), ST_MUTED)
    head = ["№", "Наименование", "Описание", "Корпус", "Монтаж", "На все платы", "Купить (с запасом)",
            "По платам", "Купить", "Даташит"] + extra + ["Куплено"]
    sh.widths = [4, 20, 36, 16, 9, 9, 10, 28, 40, 40] + [16] * len(extra) + [9]
    hr = 3
    for c, h in enumerate(head):
        sh.set(hr, c, h, ST_HEAD)
    sh.freeze, sh.filter = hr + 1, (hr, len(head))
    for k, m in enumerate(items):
        r = hr + 1 + k
        st = ST_TEXT if m["shop"] else ST_WARN
        num = ST_NUM if m["shop"] else ST_NUMWARN
        total = m["n"] * kits
        for c, (v, s) in enumerate([(k + 1, num), (m["comment"], st), (m["desc"], st), (m["pattern"], st),
                                    (m["mount"], num), (total, num), (total + reserve(m["prefix"], total, opt), num),
                                    ("\n".join(m["where"]), st)]):
            sh.set(r, c, v, s)
        _links_cell(sh, r, 8, m["shop"], st)
        _links_cell(sh, r, 9, m["doc"], st)
        for j, key in enumerate(extra):
            sh.set(r, 10 + j, m.get(key, ""), st)
        sh.set(r, 10 + len(extra), "", num)
    write_xlsx(path, [sh])
    return path
