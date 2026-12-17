# -*- coding: utf-8 -*-
"""
Живой предпросмотр отчёта (раздел «Отчёты», v2.4): примерный вид документа Word прямо в окне.

Рисуется в tk.Text: лист A4 в масштабе ширины панели (поля 2 см), шрифты и цвета как в report.py,
текст в Markdown (report_md.py), рисунки в их размере в документе — под подписью серым «≈ 10 × 6 см».
Это приближение: где Word перенесёт страницу, здесь не видно; явные разрывы (обложка, сводка, раздел
«с новой страницы», «Что исправить») показаны серой полосой. Обновляется через ~0,4 с после правки.
"""

import io
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

import report
import report_md
from ui_style import BRT, FONT

PX_PER_CM = 96 / 2.54                # при масштабе 1: экранный пиксель на 96 dpi
A4_W_CM, MARGIN_CM = 21.0, 2.0
GREY_PAGE = "#E4E9EF"                # фон вокруг листа
NOTE_PAD_CM = 0.35                   # внутренние поля плашки


class PreviewPane(tk.Frame):
    def __init__(self, parent, editor):
        super().__init__(parent, bg=GREY_PAGE)
        self.ed = editor
        self.fonts = {}                  # (семейство, pt, b, i) -> tkfont.Font
        self.photos = {}                 # (имя картинки, ширина px) -> PhotoImage
        self.used = set()
        self.job = None
        self.z = 1.0
        self.last_w = 0
        self.t = tk.Text(self, wrap="word", bd=0, highlightthickness=0, bg="#FFFFFF", cursor="arrow",
                         font=(FONT, 10), spacing1=0, spacing2=0, spacing3=0, takefocus=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.t.yview)
        self.t.configure(yscrollcommand=sb.set)
        self.t.grid(row=0, column=0, sticky="nsew", padx=(10, 0), pady=10)
        sb.grid(row=0, column=1, sticky="ns", pady=10)
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        # только просмотр: вводить нельзя, выделять и копировать — можно
        self.t.bind("<Key>", lambda e: None if (e.state & 0x4 and e.keysym.lower() in ("c", "a")) else "break")
        self.t.bind("<Configure>", self._on_resize)
        self.t.bind("<MouseWheel>", lambda e: (self.t.yview_scroll(-2 if e.delta > 0 else 2, "units"), "break")[1])

    # ---------- когда перерисовывать ----------
    def schedule(self, delay=400):
        """Отчёт поменялся — перерисовать чуть позже (пока набирают текст, не на каждую букву)."""
        if not self.winfo_ismapped():
            return
        if self.job:
            self.after_cancel(self.job)
        self.job = self.after(delay, self._render_keep)

    def _on_resize(self, e):
        if abs(e.width - self.last_w) > 4:
            self.last_w = e.width
            self.schedule(150)

    def _render_keep(self):
        y = self.t.yview()[0]
        self.render()
        self.t.yview_moveto(y)

    def goto(self, sel):
        """Прокрутить к выбранному в дереве (титульный лист, раздел, подраздел)."""
        mark = {"cover": "m_cover", "sec": "m_sec_%s", "item": "m_item_%s_%s"}[sel[0]]
        if "%" in mark:
            mark = mark % sel[1:]
        if mark in self.t.mark_names():
            self.t.yview(mark)

    # ---------- шрифты и стили ----------
    def font(self, pt, b=False, i=False, family="Calibri"):
        key = (family, pt, b, i)
        f = self.fonts.get(key)
        size = -max(6, round(pt * 96 / 72 * self.z))     # минус — размер в пикселях
        if f is None:
            f = tkfont.Font(family=family, size=size, weight="bold" if b else "normal",
                            slant="italic" if i else "roman")
            self.fonts[key] = f
        elif f.cget("size") != size:
            f.configure(size=size)
        return f

    def px(self, cm):
        return round(cm * PX_PER_CM * self.z)

    def pt(self, points):
        return round(points * 96 / 72 * self.z)

    def setup_tags(self):
        t, c = self.t, BRT
        t.tag_configure("p", font=self.font(11), spacing3=self.pt(8), foreground="#000000")
        t.tag_configure("center", justify="center")
        t.tag_configure("sec", font=self.font(17, b=True), foreground="#17619E", spacing1=self.pt(18),
                        spacing3=self.pt(8))
        t.tag_configure("item", spacing1=self.pt(10), spacing3=self.pt(4))
        t.tag_configure("item_no", font=self.font(12, b=True, family="Arial"), foreground="#F8A837")
        t.tag_configure("item_title", font=self.font(12, b=True, family="Arial"), foreground="#17619E")
        for k, name, fill, fg in report.CATEGORIES:
            if fill:
                t.tag_configure("badge_" + k, font=self.font(8, b=True, family="Arial"), background="#" + fill,
                                foreground="#" + fg)
        t.tag_configure("caption", font=self.font(9, i=True), foreground="#7F7F7F", spacing3=self.pt(10))
        t.tag_configure("size_hint", font=self.font(8), foreground=c["orange_dark"])
        t.tag_configure("muted", font=self.font(10), foreground="#7F7F7F", spacing3=self.pt(8))
        t.tag_configure("pagebreak", font=self.font(7), foreground="#8C99A8", background=GREY_PAGE,
                        lmargincolor=GREY_PAGE, rmargincolor=GREY_PAGE, justify="center",
                        spacing1=self.pt(14), spacing3=self.pt(14))
        t.tag_configure("cover_type", font=self.font(12, b=True, family="Arial"), foreground="#7F7F7F",
                        spacing1=self.pt(60))
        t.tag_configure("cover_title", font=self.font(30, b=True, family="Arial"), foreground="#17619E",
                        spacing3=self.pt(4))
        t.tag_configure("cover_label", font=self.font(10, family="Arial"), foreground="#7F7F7F")
        t.tag_configure("cover_value", font=self.font(11, b=True, family="Arial"), foreground="#1E2A38")
        t.tag_configure("cover_row", spacing1=self.pt(6), tabs=(self.px(5.5),))
        t.tag_configure("cover_gap", spacing1=self.pt(40))
        t.tag_configure("check", font=self.font(10), tabs=(self.px(0.8), self.px(2.0)), spacing3=self.pt(5))
        # Markdown: оформление поверх шрифта
        t.tag_configure("u", underline=True)
        t.tag_configure("s", overstrike=True)
        t.tag_configure("mark", background="#FFFF00")
        t.tag_configure("code", background="#EEF1F4")
        t.tag_configure("link", foreground="#4091D0", underline=True)
        t.tag_configure("grey", foreground="#7F7F7F")
        t.tag_configure("dark", foreground="#17619E")
        t.tag_configure("quote", lmargin1=self.px(0.12), lmargin2=self.px(0.12), lmargincolor="#8CC0EA",
                        spacing3=self.pt(8))
        for lvl in range(4):
            left = self.px(0.635 * (lvl + 1))
            t.tag_configure("li%d" % lvl, lmargin1=left - self.px(0.53), lmargin2=left,
                            tabs=(left,), spacing3=self.pt(3))
        for k, (_, fill, color) in report.NOTES.items():
            pad = self.px(NOTE_PAD_CM)
            t.tag_configure("note_" + k, background="#" + fill, lmargincolor="#" + fill, rmargincolor="#" + fill,
                            rmargin=pad, spacing3=self.pt(3))
            t.tag_configure("note_label_" + k, font=self.font(11, b=True, family="Arial"), foreground="#" + color)
        t.tag_configure("note_pad", font=self.font(5))

    # ---------- вставка ----------
    def ins(self, text, *tags):
        self.t.insert("end", text, tags)

    def runs(self, runs, base=(), pt=11, b=False, family="Calibri"):
        """Фрагменты Markdown -> текст с тегами. Шрифт — по сочетанию жирный/курсив/код."""
        for text, f in runs:
            bb, ii = b or bool(f.get("b")), bool(f.get("i"))
            if f.get("code"):
                fname = self._font_tag("Consolas", pt - 1, bb, ii)
            else:
                fname = self._font_tag(family, pt, bb, ii)
            tags = list(base) + [fname] + [k for k in ("u", "s", "mark", "code") if f.get(k)]
            if f.get("link"):
                tags.append("link")
            self.ins(text, *tags)

    def _font_tag(self, family, pt, b, i):
        name = "f_%s_%s_%d_%d" % (family, pt, b, i)
        self.t.tag_configure(name, font=self.font(pt, b, i, family))
        return name

    def md(self, text, base=(), lead=None, note=None):
        """Текст блока в Markdown -> абзацы. lead — (подпись, теги) в начало первого абзаца (плашка)."""
        paras = report_md.parse(text)
        if not paras and lead:
            paras = [{"kind": "p", "runs": []}]
        for n, q in enumerate(paras):
            k = q["kind"]
            ptags = list(base)
            if note:
                ptags.append("note_" + note)
            if n == 0 and lead:
                self.ins(lead[0], *(ptags + list(lead[1])))
            if k == "h":
                size = {1: 14, 2: 12, 3: 11}[q["level"]]
                self.runs(q["runs"], ptags + ["p"] + (["dark"] if q["level"] < 3 else []), pt=size, b=True)
            elif k == "li":
                self.ins(q["mark"] + "\t", *(ptags + ["p", "li%d" % min(q["level"], 3), self._font_tag("Calibri", 11, False, False)]))
                self.runs(q["runs"], ptags + ["p", "li%d" % min(q["level"], 3)])
            elif k == "quote":
                self.ins(" ", *(ptags + ["p", "quote"]))
                self.runs([(t, dict(f, i=True)) for t, f in q["runs"]], ptags + ["p", "quote", "grey"])
            elif k == "hr":
                line = tk.Frame(self.t, height=1, width=self.px(report.TEXT_W_CM) - 4, bg="#BFBFBF")
                self.t.window_create("end", window=line, pady=self.pt(4))
            else:
                self.runs(q["runs"], ptags + ["p"])
            self.ins("\n", *(ptags + (["p"] if k != "li" else ["p", "li%d" % min(q["level"], 3)])))

    def pagebreak(self, text="новая страница"):
        self.ins("· · ·  %s  · · ·\n" % text, "pagebreak")

    def photo(self, name, w_px):
        key = (name, w_px)
        self.used.add(key)
        ph = self.photos.get(key)
        if ph is None:
            data = self.ed.images.get(name)
            if not data:
                return None
            try:
                from PIL import Image, ImageTk
                im = Image.open(io.BytesIO(data))
                im = im.convert("RGBA") if im.mode not in ("RGB", "RGBA") else im
                h_px = max(1, round(im.height * w_px / im.width))
                ph = ImageTk.PhotoImage(im.resize((max(1, w_px), h_px), Image.LANCZOS), master=self.t)
            except Exception:
                return None
            self.photos[key] = ph
        return ph

    # ---------- части документа ----------
    def cover(self, rep):
        c = rep["cover"]
        self.t.mark_set("m_cover", "end-1c")
        self.t.mark_gravity("m_cover", "left")
        self.ins((c.get("doc_type") or "").upper() + "\n", "cover_type")
        for line in (c.get("title") or "").splitlines():
            if line.strip():
                self.ins(line.strip() + "\n", "cover_title")
        self.ins("\n", "cover_gap")
        for label, value in c.get("fields", []):
            if value.strip():
                self.ins(label.strip() + "\t", "cover_row", "cover_label")
                self.ins(value.strip() + "\n", "cover_row", "cover_value")

    def summary(self, rep, num):
        self.ins("Сводка\n", "sec")
        cnt = report.counts(rep)
        row = tk.Frame(self.t, bg="#FFFFFF")
        for k, name, fill, fg in report.CATEGORIES:
            if fill:
                cell = tk.Frame(row, bg="#" + fill, padx=self.pt(6), pady=self.pt(3))
                cell.pack(side="left", padx=(0, self.pt(4)))
                tk.Label(cell, text=str(cnt[k]), bg="#" + fill, fg="#" + fg,
                         font=self.font(20, b=True, family="Arial")).pack()
                tk.Label(cell, text=name, bg="#" + fill, fg="#" + fg, font=self.font(8, b=True, family="Arial")).pack()
        self.t.window_create("end", window=row)
        self.ins("\n", "p")
        for si, sec, items in num:
            for no, it in items:
                self.ins(no + "\t", "check", "dark", self._font_tag("Calibri", 10, True, False))
                self.ins(it["title"] + "   ", "check")
                self.badge(it.get("category"), "check")
                self.ins("\n", "check")

    def badge(self, cat, *tags):
        """Цветной значок категории — отдельной надписью: фон тега закрасил бы всю высоту строки."""
        name, fill, fg = report.CAT.get(cat, report.CAT["none"])
        if fill:
            lbl = tk.Label(self.t, text=name.upper(), bg="#" + fill, fg="#" + fg, bd=0,
                           font=self.font(8, b=True, family="Arial"), padx=self.pt(3), pady=0)
            lbl.bind("<MouseWheel>", lambda e: self.t.event_generate("<MouseWheel>", delta=e.delta))
            self.t.window_create("end", window=lbl, align="center")

    def section(self, si, sec, items):
        self.t.mark_set("m_sec_%d" % (si - 1), "end-1c")
        self.t.mark_gravity("m_sec_%d" % (si - 1), "left")
        self.ins("%d. %s\n" % (si, sec["title"]), "sec")
        if (sec.get("summary") or "").strip():
            self.note("summary", "Итог", sec["summary"])
        for ii, (no, it) in enumerate(items):
            self.item(si - 1, ii, no, it)

    def item(self, si, ii, no, it):
        m = "m_item_%d_%d" % (si, ii)
        self.t.mark_set(m, "end-1c")
        self.t.mark_gravity(m, "left")
        self.ins(no + "  ", "item", "item_no")
        self.ins(it["title"] + "   ", "item", "item_title")
        self.badge(it.get("category"), "item")
        self.ins("\n", "item")
        blocks = it.get("blocks", [])
        i = 0
        while i < len(blocks):
            b = blocks[i]
            if b.get("type") == "link":
                b = report_md.link_block_to_text(b)
            t = b.get("type")
            if t == "text" and (b.get("text") or "").strip():
                self.md(b["text"])
            elif t == "image":
                self.image(b)
            elif t == "compare":
                j = i
                while j < len(blocks) and blocks[j].get("type") == "compare":
                    j += 1
                self.compare(blocks[i:j])
                i = j
                continue
            elif t == "note" and ((b.get("text") or "").strip() or (b.get("label") or "").strip()):
                self.note(b.get("kind", "summary"), b.get("label", ""), b.get("text", ""))
            i += 1

    def note(self, kind, label, text):
        kind = kind if kind in report.NOTES else "summary"
        self.ins("\n", "note_" + kind, "note_pad")
        self.md(text, note=kind, base=("note_" + kind,),
                lead=(label.strip() + ":  ", ("note_label_" + kind,)) if label.strip() else None)
        self.ins("\n", "note_" + kind, "note_pad")
        self.ins("\n", "note_pad")

    def image(self, b):
        self.fig += 1
        data = self.ed.images.get(b.get("img")) if b.get("img") else None
        if data:
            w_cm, h_cm = report.image_cm(data, b.get("size", "auto"))
            ph = self.photo(b["img"], self.px(w_cm))
            if ph:
                self.t.image_create("end", image=ph)
                self.ins("\n", "center", "p")
            hint = "  ≈ %s × %s см" % (fmt_cm(w_cm), fmt_cm(h_cm))
        else:
            self.ins("[ нет картинки ]\n", "center", "muted")
            hint = ""
        cap = "Рисунок %d" % self.fig + (" — " + b["caption"].strip() if (b.get("caption") or "").strip() else "")
        self.ins(cap, "center", "caption")
        self.ins(hint, "center", "caption", "size_hint")
        self.ins("\n", "center", "caption")

    def compare(self, blocks):
        W = self.px(report.TEXT_W_CM)
        cw = [round(W * w / report.TEXT_W) for w in (report.CMP_COL, 1020, report.CMP_COL)]
        f = tk.Frame(self.t, bg="#D9D9D9", width=W)
        for col, w in enumerate(cw):
            f.columnconfigure(col * 2, minsize=w - 1)
        b0 = blocks[0]
        hf = self.font(10, b=True, family="Arial")
        tk.Label(f, text=b0.get("head_a", ""), bg="#17619E", fg="white", font=hf).grid(
            row=0, column=0, sticky="nsew", padx=(1, 0), pady=(1, 0))
        tk.Label(f, bg="#17619E").grid(row=0, column=2, sticky="nsew", padx=(1, 0), pady=(1, 0))
        tk.Label(f, text=b0.get("head_b", ""), bg="#17619E", fg="white", font=hf).grid(
            row=0, column=4, sticky="nsew", padx=1, pady=(1, 0))
        row = 1
        for b in blocks:
            if (b.get("label") or "").strip():
                tk.Label(f, text=b["label"], bg="#EAF1F8", fg="#17619E", anchor="w", padx=self.px(0.19),
                         font=hf).grid(row=row, column=0, columnspan=5, sticky="nsew", padx=1, pady=(1, 0))
                row += 1
            for col, key in ((0, "img_a"), (4, "img_b")):
                cell = tk.Frame(f, bg="white")
                cell.grid(row=row, column=col, sticky="nsew", padx=(1, 1 if col == 4 else 0), pady=(1, 0))
                data = self.ed.images.get(b.get(key)) if b.get(key) else None
                ph = self.photo(b[key], self.px(report.compare_cm(data)[0])) if data else None
                tk.Label(cell, image=ph, bg="white").pack(pady=self.pt(4)) if ph else \
                    tk.Label(cell, text=" ", bg="white").pack(pady=self.pt(4))
            tk.Label(f, text="→", bg="white", fg="#F8A837", font=self.font(30, b=True, family="Arial")).grid(
                row=row, column=2, sticky="nsew", padx=(1, 0), pady=(1, 0))
            row += 1
        tk.Frame(f, height=1, bg="#D9D9D9").grid(row=row, column=0, columnspan=5)
        f.bind("<MouseWheel>", lambda e: self.t.event_generate("<MouseWheel>", delta=e.delta))
        self.t.window_create("end", window=f)
        self.ins("\n", "p")

    def checklist(self, num):
        order = {k: n for n, k in enumerate(report.CHECK_ORDER)}
        todo = sorted(((order[it.get("category")], si, ii, no, it) for si, sec, items in num
                       for ii, (no, it) in enumerate(items) if it.get("category") in order), key=lambda x: x[:3])
        self.ins("%d. Что исправить\n" % (len(num) + 1), "sec")
        for _, _, _, no, it in todo:
            self.ins("☐\t", "check")
            self.ins(no + "\t", "check", "dark", self._font_tag("Calibri", 10, True, False))
            self.ins(it["title"] + "   ", "check")
            self.badge(it.get("category"), "check")
            self.ins("\n", "check")

    # ---------- весь документ ----------
    def render(self):
        self.job = None
        w = self.t.winfo_width()
        if w < 50:
            return
        self.z = w / (A4_W_CM * PX_PER_CM)
        pad = self.px(MARGIN_CM)
        self.t.configure(padx=pad, pady=pad, state="normal")
        rep = self.ed.rep
        self.used = set()
        self.t.delete("1.0", "end")
        for wdg in self.t.winfo_children():
            wdg.destroy()
        self.setup_tags()
        self.fig = 0
        num = report.numbered(rep)
        self.cover(rep)
        if rep["options"].get("summary"):
            self.pagebreak()
            self.summary(rep, num)
        for n, (si, sec, items) in enumerate(num):
            if n == 0 or sec.get("new_page"):
                self.pagebreak()
            self.section(si, sec, items)
        if rep["options"].get("checklist") and any(items for _, _, items in num):
            self.pagebreak()
            self.checklist(num)
        # в кэше картинок оставить только показанные сейчас (удалённые и старые размеры — выгрузить)
        self.photos = {k: v for k, v in self.photos.items() if k in self.used}


def fmt_cm(v):
    return ("%.1f" % v).replace(".", ",")
