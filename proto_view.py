# -*- coding: utf-8 -*-
"""
Панель «Шаблоны» справа в разделе Gerber -> Prototype: листы готового PDF картинками
(картинки листов рисует proto_pdf.render при выгрузке и кладёт во временную папку).
"""

import os
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

import ui_style
from ui_style import BRT


class ProtoPreview(tk.Frame):
    def __init__(self, parent):
        super().__init__(parent, bg=BRT["card"])
        top = tk.Frame(self, bg=BRT["card"])
        top.pack(fill="x", pady=(0, 6))
        self.lbl = tk.Label(top, bg=BRT["card"], fg=BRT["text"], anchor="w", justify="left",
                            font=(ui_style.FONT, 9, "bold"))
        self.lbl.pack(side="left", fill="x", expand=True)
        self.btn_open = ttk.Button(top, text="Открыть PDF", command=self.open_pdf)
        self.btn_open.pack(side="right")
        self.btn_next = ttk.Button(top, text="▶", width=3, command=lambda: self.turn(1))
        self.btn_next.pack(side="right", padx=(0, 6))
        self.lbl_page = tk.Label(top, bg=BRT["card"], fg=BRT["muted"], font=(ui_style.FONT, 9))
        self.lbl_page.pack(side="right", padx=4)
        self.btn_prev = ttk.Button(top, text="◀", width=3, command=lambda: self.turn(-1))
        self.btn_prev.pack(side="right")
        self.canvas = tk.Canvas(self, bg="#E4E8ED", highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.info = tk.Label(self, bg=BRT["card"], fg=BRT["muted"], anchor="w", justify="left",
                             font=(ui_style.FONT, 9))
        self.info.pack(fill="x", pady=(6, 0))
        self.info.bind("<Configure>", lambda e: self.info.configure(wraplength=max(e.width - 4, 150)))
        self.canvas.bind("<Configure>", lambda e: self.draw())
        self.pdf, self.pngs, self.page, self.text = None, [], 0, ""
        self.photo = None
        self.show(None)

    def show(self, board, item=None, text=""):
        """item = {"pdf", "png": [картинки листов], "info": строка}; без item — пояснение text."""
        self.lbl.configure(text=board or "")
        item = item or {}
        self.pdf = item.get("pdf")
        self.pngs = [p for p in item.get("png", []) if os.path.isfile(p)]
        self.page = 0
        self.text = text
        self.info.configure(text=item.get("info", ""))
        if self.pdf and not os.path.isfile(self.pdf):
            self.text = "PDF не найден:\n%s\n\nСделайте шаблоны заново." % self.pdf
            self.pngs, self.pdf = [], None
        elif self.pdf and not self.pngs:
            self.text = "Картинки листов уже удалены из временной папки.\nPDF можно открыть кнопкой справа вверху."
        self.draw()

    def turn(self, d):
        if self.pngs:
            self.page = max(0, min(len(self.pngs) - 1, self.page + d))
            self.draw()

    def open_pdf(self):
        if self.pdf and os.path.isfile(self.pdf):
            os.startfile(self.pdf)

    def draw(self):
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        n = len(self.pngs)
        for b in (self.btn_prev, self.btn_next):
            b.state(["!disabled"] if n > 1 else ["disabled"])
        self.btn_open.state(["!disabled"] if self.pdf else ["disabled"])
        self.lbl_page.configure(text="лист %d из %d" % (self.page + 1, n) if n else "")
        if not n:
            c.create_text(w / 2, h / 2, width=max(w - 40, 100), justify="center", fill=BRT["muted"],
                          font=(ui_style.FONT, 9), text=self.text or "Выберите плату и нажмите «Сделать шаблоны».\n"
                                                                    "Здесь появятся листы PDF.")
            return
        if w < 20 or h < 20:
            return
        img = Image.open(self.pngs[self.page])
        k = min((w - 16) / img.width, (h - 16) / img.height)
        img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
        self.photo = ImageTk.PhotoImage(img)
        x, y = (w - img.width) / 2, (h - img.height) / 2
        c.create_rectangle(x + 3, y + 3, x + img.width + 3, y + img.height + 3, fill="#B8C0CA", outline="")
        c.create_image(x, y, image=self.photo, anchor="nw")
