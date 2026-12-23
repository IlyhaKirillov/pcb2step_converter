# -*- coding: utf-8 -*-
"""
Живой предпросмотр отчёта (раздел «Отчёты»): листы A4 с просветом между ними прямо в окне.

Раскладку по листам делает report_pages.py (тот же документ, что уходит в Word), здесь — показ: листы под
ширину панели, прокрутка, «лист 2 из 7» между листами. Обновляется через ~0,4 с после правки; лист
перерисовывается, только если на нём что-то поменялось. Пока ширину панели меняют, готовые листы
растягиваются как картинки (плавно), чёткие дорисовываются следом.
"""

import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

import report_pages
from ui_style import BRT, FONT

DESK = "#DCE3EA"                     # фон вокруг листов
SIDE, TOP, GAP = 12, 12, 34          # поля вокруг листов и просвет между ними, пикселей


class PreviewPane(tk.Frame):
    def __init__(self, parent, editor, asset):
        super().__init__(parent, bg=DESK)
        self.ed, self.asset = editor, asset
        self.pages, self.marks = [], {}
        self.pics = report_pages.Pictures()
        self.sharp = {}                  # лист -> (команды листа, PIL.Image) — нарисованный чётко
        self.shown = {}                  # лист -> (PhotoImage, ширина, чёткий ли, чья это картинка)
        self.pw = 0                      # ширина листа на экране
        self.job = self.job_sharp = None
        self.cv = tk.Canvas(self, bg=DESK, highlightthickness=0, bd=0, takefocus=0, yscrollincrement=1)
        sb = ttk.Scrollbar(self, orient="vertical", command=self._scroll)
        self.cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)
        self.cv.bind("<Configure>", self._on_resize)
        self.cv.bind("<MouseWheel>", self._on_wheel)

    def destroy(self):
        for job in (self.job, self.job_sharp):   # окно закрыли раньше, чем сработал таймер
            if job:
                self.after_cancel(job)
        super().destroy()

    # ---------- когда перерисовывать ----------
    def schedule(self, delay=400):
        """Отчёт поменялся — перерисовать чуть позже (пока набирают текст, не на каждую букву)."""
        if not self.winfo_ismapped():
            return
        if self.job:
            self.after_cancel(self.job)
        self.job = self.after(delay, self.render)

    def render(self):
        """Разложить отчёт заново и показать, не сбивая прокрутку."""
        if self.job:
            self.after_cancel(self.job)
        self.job = None
        self.pages, self.marks = report_pages.layout(self.ed.rep, self.ed.images, self.asset)
        for n in [n for n, (ops, _) in self.sharp.items() if n >= len(self.pages) or ops != self.pages[n]]:
            del self.sharp[n]
        self._place()

    def _on_resize(self, e):
        if self._width() != self.pw:
            self._place(fast=True)
        else:
            self._show()

    def _width(self):
        return max(0, self.cv.winfo_width() - 2 * SIDE)

    # ---------- размещение листов ----------
    def _step(self):
        return self._height() + GAP

    def _height(self):
        return round(self.pw * report_pages.PAGE_H / report_pages.PAGE_W)

    def _place(self, fast=False):
        """Рамки листов и подписи между ними под текущую ширину. Место просмотра сохраняется."""
        w = self._width()
        if w < 40 or not self.pages:
            return
        pos = (self.cv.canvasy(0) - TOP) / self._step() if self.pw else 0.0
        self.pw = w
        cv, h, n = self.cv, self._height(), len(self.pages)
        cv.delete("frame")
        for i in range(n):
            y = TOP + i * self._step()
            cv.create_rectangle(SIDE + 2, y + 3, SIDE + w + 3, y + h + 3, fill="#C3CCD6", width=0, tags="frame")
            cv.create_rectangle(SIDE - 1, y - 1, SIDE + w, y + h, fill="#FFFFFF", outline="#AEBAC7", tags="frame")
            text = "лист %d из %d" % (i + 1, n)
            yc = y + h + GAP // 2 + 1
            for x0, x1 in ((SIDE, SIDE + w / 2 - 48), (SIDE + w / 2 + 48, SIDE + w)):
                cv.create_line(x0, yc, x1, yc, fill="#8FA0B2", dash=(4, 3), tags="frame")
            cv.create_text(SIDE + w / 2, yc, text=text, font=(FONT, 9), fill="#55677A", tags="frame")
        cv.tag_lower("frame")
        cv.configure(scrollregion=(0, 0, w + 2 * SIDE, TOP + n * self._step()))
        self._go(pos * self._step() + TOP if pos > 0 else 0)
        self._show(fast)

    def _go(self, y):
        total = TOP + len(self.pages) * self._step()
        self.cv.yview_moveto(max(0.0, y) / max(1, total))

    def _visible(self):
        if not self.pages or not self.pw:
            return []
        a, b = self.cv.canvasy(0), self.cv.canvasy(self.cv.winfo_height())
        first = max(0, int((a - TOP) // self._step()))
        return list(range(first, min(len(self.pages), int((b - TOP) // self._step()) + 1)))

    def _show(self, fast=False):
        """Поставить картинки видимых листов. fast — растянуть готовые, чёткие нарисовать чуть позже."""
        vis = self._visible()
        late = False
        for n in vis:
            ops, im = self.sharp.get(n, (None, None))
            if im is None or (im.width != self.pw and not fast):
                im = report_pages.render(self.pages[n], self.pw, self.ed.images, self.asset, self.pics)
                self.sharp[n] = (self.pages[n], im)
            old = self.shown.get(n)
            if not old or old[1] != self.pw or old[2] is not im:
                if im.width != self.pw:
                    late = True
                    ph = ImageTk.PhotoImage(im.resize((self.pw, self._height()), Image.BILINEAR), master=self.cv)
                else:
                    ph = ImageTk.PhotoImage(im, master=self.cv)
                self.shown[n] = (ph, self.pw, im)
            elif im.width != self.pw:
                late = True
            y = TOP + n * self._step()
            tag = "page%d" % n
            if self.cv.find_withtag(tag):
                self.cv.itemconfigure(tag, image=self.shown[n][0])
                self.cv.coords(tag, SIDE, y)
            else:
                self.cv.create_image(SIDE, y, image=self.shown[n][0], anchor="nw", tags=(tag, "page"))
        for n in [n for n in self.shown if n not in vis]:
            self.cv.delete("page%d" % n)
            del self.shown[n]
        for n in [n for n in self.sharp if vis and not vis[0] - 3 <= n <= vis[-1] + 3]:
            del self.sharp[n]                    # далёкие листы из памяти убрать
        if late:
            if self.job_sharp:
                self.after_cancel(self.job_sharp)
            self.job_sharp = self.after(140, self._sharpen)

    def _sharpen(self):
        self.job_sharp = None
        self._show()

    # ---------- прокрутка ----------
    def _scroll(self, *args):
        self.cv.yview(*args)
        self._show()

    def _on_wheel(self, e):
        self.cv.yview_scroll(int(-e.delta * 0.75), "units")
        self._show()
        return "break"

    def goto(self, sel):
        """Прокрутить к выбранному в дереве (титульный лист, раздел, подраздел)."""
        if self.job:                             # только что правили: сначала свежая раскладка
            self.render()
        mark = {"cover": "cover", "sec": "sec_%s", "item": "item_%s_%s"}[sel[0]]
        if "%" in mark:
            mark = mark % tuple(sel[1:])
        if mark in self.marks and self.pw:
            n, y = self.marks[mark]
            top = y < report_pages.MARGIN + 1    # начало листа — показать с верхнего края
            self._go(TOP + n * self._step() + (-TOP if top else y * self.pw / report_pages.PAGE_W - 14))
            self._show()
