# -*- coding: utf-8 -*-
"""
Раздел «Отчёты» (v2.3): конструктор отчёта или ревью в окне программы.

Слева — дерево: титульный лист, разделы, подразделы (замечания) (номера 1.1, 1.2… считаются сами).
Справа — свойства выбранного: поля обложки, раздел (название, «Итог»), подраздел (заголовок,
категория, блоки: текст, рисунок, сравнение «как сделано → как должно быть», плашка, ссылка).
Картинки: «Файл…», Ctrl+V (скриншот из буфера) или перетаскивание файла из проводника.
Сборка Word/PDF — report.py; кнопка «Создать отчёт» — общая кнопка внизу окна (app.start).
"""

import ctypes
import os
import threading
import traceback
import tkinter as tk
from ctypes import wintypes
from tkinter import filedialog, messagebox, ttk

import report
import ui_style
from ui_style import BRT, FONT

CAT_NAMES = [name for _, name, *_ in report.CATEGORIES]
CAT_KEYS = [k for k, *_ in report.CATEGORIES]
CAT_COLORS = {"critical": "#C0392B", "important": "#B35C00", "recommend": "#2E79B8", "question": "#6B6B6B",
              "approved": "#2E8B57", "none": BRT["text"]}
NOTE_KEYS = list(report.NOTES)
NOTE_NAMES = [report.NOTES[k][0] for k in NOTE_KEYS]
SIZE_KEYS = [k for k, *_ in report.SIZES]
SIZE_NAMES = [name for _, name, _ in report.SIZES]
BLOCK_NAMES = {"text": "Текст", "image": "Рисунок", "compare": "Сравнение: как сделано → как должно быть",
               "note": "Плашка", "link": "Ссылка"}
IMAGE_FILES = [("Картинки", "*.png *.jpg *.jpeg *.bmp *.gif *.webp"), ("Все файлы", "*.*")]
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")

# ---- тексты подсказок «?» (простыми словами) ----
HELP_CONTENT = [
    ("report_preview",
     "Так каждый вид содержания выглядит в готовом отчёте\n"
     "Текст — обычные абзацы. Каждая новая строка — новый абзац. Слова в двойных звёздочках **вот так** "
     "станут жирными.\n"
     "Рисунок — скриншот или фото по центру страницы, под ним подпись «Рисунок N — …». Номер ставится сам, "
     "размер выбирается в списке «Размер в документе».\n"
     "Сравнение — две картинки со стрелкой: слева как сделано сейчас, справа как надо. Удобно, чтобы показать "
     "ошибку и правильный вариант. Несколько сравнений подряд складываются в одну таблицу.\n"
     "Плашка — цветная полоса с коротким выводом: синяя «Итог», зелёная «Одобряю», оранжевая «Важно», "
     "красная «Критично». Подпись можно поменять.\n"
     "Ссылка — текст, по которому в документе можно щёлкнуть: откроется сайт, файл или папка в облаке.\n"
     "В отчёте всё идёт в том же порядке, что здесь; порядок меняют стрелки ↑ ↓ справа на каждом блоке."),
]

CAT_HELP = {
    "critical": "Ошибка, из-за которой плата не заработает, сгорит, не соберётся или не пройдёт регламент. "
                "Исправить обязательно и в первую очередь.",
    "important": "Серьёзный недочёт: работать будет, но плохо, ненадёжно или неудобно. Исправить в этой версии.",
    "recommend": "Совет, как сделать лучше или аккуратнее. И так работает — решает исполнитель.",
    "question": "Ревьюеру что-то непонятно. Исполнитель отвечает или поясняет; исправлять, может, и не нужно.",
    "approved": "Сделано хорошо — так и оставить. В «Что исправить» не попадает.",
    "none": "Просто заметка, без значка. Не считается в сводке и не попадает в «Что исправить».",
}

FILES_HELP = (
    "Черновик — это рабочий файл отчёта (.brtreport). В нём хранится всё, что вы набрали здесь: разделы, "
    "текст и картинки. Сам Word-файл делается из черновика кнопкой «Создать отчёт» внизу — пересоздавать его "
    "можно сколько угодно раз.\n\n"
    "Новый — начать отчёт с чистого листа. Если в текущем есть несохранённые правки, программа сначала "
    "спросит, сохранить ли их.\n\n"
    "Открыть… — вернуться к старому отчёту: открыть сохранённый черновик, дописать или поправить и снова "
    "нажать «Создать отчёт». Файл черновика можно и просто перетащить в окно.\n\n"
    "Сохранить — записать правки в тот же файл черновика. В первый раз программа спросит, куда его положить.\n\n"
    "Сохранить как… — сохранить копию под другим именем или в другую папку. Удобно, чтобы сделать новый "
    "отчёт на основе старого, например повторное ревью той же платы. Дальше работа идёт уже с копией.\n\n"
    "Последний черновик открывается сам при следующем запуске программы. Готовый Word-файл программа не "
    "правит: поправьте черновик и создайте отчёт заново (или правьте Word вручную).")


def category_legend(box):
    """Часть подсказки «?» у «Категория»: цветной значок как в документе и что он значит."""
    tk.Label(box, text="Категория показывает, насколько срочно это исправлять. От неё зависят цветной значок "
                       "у заголовка, счётчики в «Сводке» и место в чек-листе «Что исправить» (сверху — самое "
                       "срочное).", justify="left", anchor="w", wraplength=520, bg="#FFFFFF", fg=BRT["text"],
             font=(FONT, 9)).pack(fill="x", pady=(0, 6))
    grid = tk.Frame(box, bg="#FFFFFF")
    grid.pack(fill="x")
    for row, (k, name, fill, fg) in enumerate(report.CATEGORIES):
        badge = tk.Label(grid, text=" %s " % name.upper(), bg="#" + fill if fill else "#FFFFFF",
                         fg="#" + fg if fg else BRT["muted"], font=("Arial", 8, "bold"),
                         relief="flat" if fill else "solid", bd=0 if fill else 1, padx=4, pady=1)
        badge.grid(row=row, column=0, sticky="w", pady=3)
        tk.Label(grid, text=CAT_HELP[k], justify="left", anchor="w", wraplength=400, bg="#FFFFFF",
                 fg=BRT["text"], font=(FONT, 9)).grid(row=row, column=1, sticky="w", padx=(10, 0), pady=3)


# ---------------------------------------------------------------------------
# перетаскивание файлов из проводника (WM_DROPFILES): в Tk для Windows его нет, а tkdnd —
# лишняя библиотека. Окно подписывается на сообщение, оконная процедура только запоминает файлы
# и точку (вызывать Tk из неё нельзя), окно забирает их таймером.
# ---------------------------------------------------------------------------
WM_DROPFILES = 0x0233
GWLP_WNDPROC = -4
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class FileDrop:
    def __init__(self, root):
        self.queue = []                      # [(файлы, x, y)] — забирает take()
        self._proc = None
        try:
            user32, shell32 = ctypes.windll.user32, ctypes.windll.shell32
            user32.SetWindowLongPtrW.restype = ctypes.c_void_p
            user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            user32.CallWindowProcW.restype = LRESULT
            user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                               wintypes.LPARAM]
            shell32.DragQueryFileW.restype = wintypes.UINT
            shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
            shell32.DragFinish.argtypes = [ctypes.c_void_p]
            shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
            root.update_idletasks()
            hwnd = int(root.wm_frame(), 16)
        except Exception:
            return                           # не Windows или нет окна — без перетаскивания

        def proc(h, msg, wp, lp):
            if msg == WM_DROPFILES:
                try:
                    n = shell32.DragQueryFileW(wp, 0xFFFFFFFF, None, 0)
                    files = []
                    for i in range(n):
                        size = shell32.DragQueryFileW(wp, i, None, 0) + 1
                        buf = ctypes.create_unicode_buffer(size)
                        shell32.DragQueryFileW(wp, i, buf, size)
                        files.append(buf.value)
                    pt = wintypes.POINT()
                    user32.GetCursorPos(ctypes.byref(pt))
                    self.queue.append((files, pt.x, pt.y))
                finally:
                    shell32.DragFinish(wp)
                return 0
            return user32.CallWindowProcW(self._old, h, msg, wp, lp)

        self._proc = WNDPROC(proc)           # ссылку держим, иначе сборщик мусора уронит программу
        self._old = user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, ctypes.cast(self._proc, ctypes.c_void_p))
        shell32.DragAcceptFiles(hwnd, True)

    def take(self):
        q, self.queue = self.queue, []
        return q


# ---------------------------------------------------------------------------
class ReportEditor(ttk.Frame):
    def __init__(self, parent, app, last, help_icon):
        super().__init__(parent)
        self.app = app
        self.help_icon = help_icon            # значок «?» с подсказкой (app.help_icon)
        self.rep = report.new_report()
        self.images = report.Images()
        self.path = None                     # файл черновика .brtreport
        self.dirty = False
        self.sel = ("cover",)
        self.thumbs = []                     # картинки редактора (ссылки держим, иначе Tk их выгрузит)
        self.slots = {}                      # виджет места под картинку -> функция(источник)

        paned = tk.PanedWindow(self, orient="horizontal", bg=BRT["bg"], bd=0, sashwidth=12, sashrelief="flat",
                               opaqueresize=True, sashcursor="sb_h_double_arrow")
        paned.pack(fill="both", expand=True)
        self.paned = paned

        # ---- слева: структура отчёта ----
        c_tree, it = ui_style.card(paned, "Отчёт")
        paned.add(c_tree, minsize=330, width=430, stretch="never")
        # узкие кнопки (стрелки): у обычных отступы 12 px, стрелка в них не помещается
        ttk.Style(self).configure("Small.TButton", padding=(8, 5), width=-3)   # в clam минимум 11 символов
        bar = ttk.Frame(it, style="Card.TFrame")
        bar.pack(fill="x", pady=(0, 6))
        ttk.Button(bar, text="+ Раздел", style="Blue.TButton", command=self.add_section).pack(side="left")
        ttk.Button(bar, text="+ Подраздел", style="Blue.TButton", command=self.add_item).pack(side="left", padx=6)
        ttk.Button(bar, text="Удалить", style="Small.TButton", command=self.delete).pack(side="right")
        ttk.Button(bar, text="↓", width=2, style="Small.TButton",
                   command=lambda: self.move(1)).pack(side="right", padx=(0, 6))
        ttk.Button(bar, text="↑", width=2, style="Small.TButton",
                   command=lambda: self.move(-1)).pack(side="right", padx=(0, 4))
        tf = ttk.Frame(it, style="Card.TFrame")
        tf.pack(fill="both", expand=True)
        tf.columnconfigure(0, weight=1)
        tf.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(tf, show="tree", selectmode="browse")
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.tag_configure("section", font=(FONT, 10, "bold"), foreground=BRT["blue_dark"])
        self.tree.tag_configure("cover", font=(FONT, 10, "bold"), foreground=BRT["orange_dark"])
        for k, color in CAT_COLORS.items():
            self.tree.tag_configure(k, foreground=color)
        self.tree.bind("<<TreeviewSelect>>", self.on_tree)
        opt = ttk.Frame(it, style="Card.TFrame")
        opt.pack(fill="x", pady=(8, 0))
        self.v_pdf = tk.BooleanVar(value=last.get("report_pdf", True))
        ttk.Checkbutton(opt, text="Ещё и PDF (через Word)", variable=self.v_pdf,
                        style="Card.TCheckbutton").pack(side="left")
        self.v_open = tk.BooleanVar(value=last.get("report_open", True))
        ttk.Checkbutton(opt, text="Открыть после создания", variable=self.v_open,
                        style="Card.TCheckbutton").pack(side="left", padx=(14, 0))
        files = ttk.Frame(it, style="Card.TFrame")
        files.pack(fill="x", pady=(8, 0))
        ttk.Button(files, text="Новый", style="Small.TButton", command=self.new).pack(side="left")
        ttk.Button(files, text="Открыть…", style="Small.TButton", command=self.open_dialog).pack(side="left", padx=6)
        ttk.Button(files, text="Сохранить", style="Small.TButton", command=self.save).pack(side="left")
        ttk.Button(files, text="Сохранить как…", style="Small.TButton",
                   command=lambda: self.save(ask=True)).pack(side="left", padx=6)
        help_icon(files, FILES_HELP).pack(side="left", padx=(2, 0))
        self.lbl_file = ttk.Label(it, style="Muted.TLabel", anchor="w")
        self.lbl_file.pack(fill="x", pady=(4, 0))

        # ---- справа: свойства выбранного ----
        c_ed, ie = ui_style.card(paned, " ")
        paned.add(c_ed, minsize=420, stretch="always")
        self.ed_title = ie.head.winfo_children()[0]
        self.scroll = ui_style.ScrollArea(ie)
        self.scroll.pack(fill="both", expand=True)

        self.drop = FileDrop(app)
        top = app.winfo_toplevel()
        top.bind("<Control-KeyPress>", self.on_ctrl_key, add="+")
        self.after(150, self.poll_drop)

        path = last.get("report_path")
        if path and os.path.isfile(path):
            try:
                self.rep, self.images = report.load(path)
                self.path = path
            except Exception:
                pass
        self.report_dir = last.get("report_dir", "")
        self.refresh_tree()
        self.select(("cover",))

    # ---------- состояние ----------
    def touch(self):
        if not self.dirty:
            self.dirty = True
            self.show_file()

    def show_file(self):
        name = os.path.basename(self.path) if self.path else "новый отчёт (не сохранён)"
        self.lbl_file.configure(text="Черновик: " + name + (" — есть несохранённые изменения" if self.dirty else ""))

    def settings(self):
        """Для last.json при закрытии программы."""
        return {"report_path": self.path, "report_pdf": self.v_pdf.get(), "report_open": self.v_open.get(),
                "report_dir": self.report_dir}

    def confirm_discard(self):
        """Перед «Новый», «Открыть» и закрытием: True — можно продолжать."""
        if not self.dirty:
            return True
        ans = messagebox.askyesnocancel(self.app.title(), "В отчёте есть несохранённые изменения. Сохранить?")
        if ans is None:
            return False
        return self.save() if ans else True

    # ---------- файл черновика ----------
    def new(self):
        if not self.confirm_discard():
            return
        self.rep, self.images, self.path, self.dirty = report.new_report(), report.Images(), None, False
        self.refresh_tree()
        self.select(("cover",))

    def open_dialog(self):
        if not self.confirm_discard():
            return
        p = filedialog.askopenfilename(title="Открыть черновик отчёта",
                                       filetypes=[("Черновик отчёта", "*" + report.EXT)],
                                       initialdir=os.path.dirname(self.path) if self.path else None)
        if p:
            self.open(os.path.normpath(p))

    def open(self, p):
        try:
            self.rep, self.images = report.load(p)
        except Exception as e:
            messagebox.showerror(self.app.title(), "Не открылся отчёт:\n\n%s" % e)
            return
        self.path, self.dirty = p, False
        self.refresh_tree()
        self.select(("cover",))
        self.app.log("Отчёт: открыт черновик " + p)

    def save(self, ask=False):
        """Сохранить черновик. True — сохранён."""
        p = self.path
        if ask or not p:
            p = filedialog.asksaveasfilename(
                title="Сохранить черновик отчёта", defaultextension=report.EXT,
                filetypes=[("Черновик отчёта", "*" + report.EXT)],
                initialfile=(report.title_one_line(self.rep) or "Отчёт") + report.EXT,
                initialdir=os.path.dirname(self.path) if self.path else (self.report_dir or None))
            if not p:
                return False
            p = os.path.normpath(p)
        try:
            report.save(p, self.rep, self.images)
        except Exception as e:
            messagebox.showerror(self.app.title(), "Черновик не сохранился:\n\n%s" % e)
            return False
        self.path, self.dirty = p, False
        self.show_file()
        self.app.log("Отчёт: черновик сохранён — " + p)
        return True

    # ---------- дерево ----------
    @staticmethod
    def iid(sel):
        return "_".join(str(x) for x in sel)

    def refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        self.tree.insert("", "end", iid="cover", text="Титульный лист и настройки", tags=("cover",))
        for si, sec, items in report.numbered(self.rep):
            sid = self.iid(("sec", si - 1))
            self.tree.insert("", "end", iid=sid, text="%d. %s" % (si, sec["title"]), open=True, tags=("section",))
            for ii, (no, it) in enumerate(items):
                self.tree.insert(sid, "end", iid=self.iid(("item", si - 1, ii)), text=self.item_text(no, it),
                                 tags=(it.get("category", "none"),))
        self.show_file()

    @staticmethod
    def item_text(no, it):
        name = report.CAT.get(it.get("category"), report.CAT["none"])[0]
        return "%s  %s%s" % (no, it["title"], "" if it.get("category") == "none" else "   · " + name.lower())

    def update_labels(self):
        """Заголовки и категории поменялись — перерисовать подписи дерева, не трогая выбор."""
        for si, sec, items in report.numbered(self.rep):
            self.tree.item(self.iid(("sec", si - 1)), text="%d. %s" % (si, sec["title"]))
            for ii, (no, it) in enumerate(items):
                self.tree.item(self.iid(("item", si - 1, ii)), text=self.item_text(no, it),
                               tags=(it.get("category", "none"),))

    def select(self, sel):
        iid = self.iid(sel)
        if not self.tree.exists(iid):
            sel, iid = ("cover",), "cover"
        self.sel = sel
        self.tree.selection_set(iid)
        self.tree.see(iid)
        self.build_editor()

    def on_tree(self, _e=None):
        s = self.tree.selection()
        if not s:
            return
        parts = s[0].split("_")
        sel = (parts[0],) + tuple(int(x) for x in parts[1:])
        if sel != self.sel:
            self.sel = sel
            self.build_editor()

    def cur_section_index(self):
        return self.sel[1] if self.sel[0] in ("sec", "item") else None

    def add_section(self):
        i = self.cur_section_index()
        pos = len(self.rep["sections"]) if i is None else i + 1
        self.rep["sections"].insert(pos, report.new_section())
        self.touch()
        self.refresh_tree()
        self.select(("sec", pos))

    def add_item(self):
        if not self.rep["sections"]:
            self.rep["sections"].append(report.new_section())
        i = self.cur_section_index()
        if i is None:
            i = len(self.rep["sections"]) - 1
        items = self.rep["sections"][i]["items"]
        pos = self.sel[2] + 1 if self.sel[0] == "item" else len(items)
        items.insert(pos, report.new_item())
        self.touch()
        self.refresh_tree()
        self.select(("item", i, pos))

    def move(self, d):
        s = self.sel
        if s[0] == "sec":
            lst, i = self.rep["sections"], s[1]
        elif s[0] == "item":
            lst, i = self.rep["sections"][s[1]]["items"], s[2]
        else:
            return
        j = i + d
        if not 0 <= j < len(lst):
            return
        lst[i], lst[j] = lst[j], lst[i]
        self.touch()
        self.refresh_tree()
        self.select(s[:-1] + (j,))

    def delete(self):
        s = self.sel
        if s[0] == "sec":
            sec = self.rep["sections"][s[1]]
            if sec["items"] and not messagebox.askyesno(
                    self.app.title(), "Удалить раздел «%s» вместе с подразделами (%d)?" % (sec["title"], len(sec["items"])),
                    icon="warning", default="no"):
                return
            del self.rep["sections"][s[1]]
            nxt = ("sec", min(s[1], len(self.rep["sections"]) - 1)) if self.rep["sections"] else ("cover",)
        elif s[0] == "item":
            items = self.rep["sections"][s[1]]["items"]
            it = items[s[2]]
            if it["blocks"] and not messagebox.askyesno(
                    self.app.title(), "Удалить подраздел «%s»?" % it["title"], icon="warning", default="no"):
                return
            del items[s[2]]
            nxt = ("item", s[1], min(s[2], len(items) - 1)) if items else ("sec", s[1])
        else:
            return
        self.touch()
        self.refresh_tree()
        self.select(nxt)

    # ---------- редактор: общие поля ----------
    def clear_editor(self, title):
        for w in self.scroll.body.winfo_children():
            w.destroy()
        self.thumbs = []
        self.slots = {}
        self.ed_title.configure(text=title)
        body = self.scroll.body
        body.columnconfigure(1, weight=1)
        return body

    def row_label(self, parent, row, text):
        ttk.Label(parent, text=text, style="Card.TLabel").grid(row=row, column=0, sticky="nw", padx=(0, 10), pady=4)

    def entry(self, parent, d, key, on_change=None, width=None):
        v = tk.StringVar(value=d.get(key, ""))
        e = ttk.Entry(parent, textvariable=v, width=width or 20)

        def changed(*_):
            d[key] = v.get()
            self.touch()
            if on_change:
                on_change()
        v.trace_add("write", changed)
        return e

    def text(self, parent, d, key, height=4):
        t = tk.Text(parent, height=height, wrap="word", font=(FONT, 10), relief="flat", undo=True,
                    highlightthickness=1, highlightbackground=BRT["line"], highlightcolor=BRT["blue"],
                    padx=6, pady=4, bg=BRT["card"])
        t.insert("1.0", d.get(key, ""))
        t.edit_modified(False)

        def changed(_e=None):
            if t.edit_modified():
                d[key] = t.get("1.0", "end-1c")
                self.touch()
                t.edit_modified(False)
        t.bind("<<Modified>>", changed)
        return t

    def combo(self, parent, d, key, keys, names, on_change=None, width=18):
        v = tk.StringVar(value=names[keys.index(d.get(key))] if d.get(key) in keys else names[0])
        cb = ttk.Combobox(parent, textvariable=v, values=names, state="readonly", width=width)

        def changed(_e=None):
            d[key] = keys[names.index(v.get())]
            self.touch()
            if on_change:
                on_change()
        cb.bind("<<ComboboxSelected>>", changed)
        return cb

    def check(self, parent, d, key, text):
        v = tk.BooleanVar(value=bool(d.get(key)))

        def changed():
            d[key] = v.get()
            self.touch()
        return ttk.Checkbutton(parent, text=text, variable=v, command=changed, style="Card.TCheckbutton")

    def build_editor(self):
        s = self.sel
        if s[0] == "cover":
            self.edit_cover()
        elif s[0] == "sec":
            self.edit_section(s[1])
        else:
            self.edit_item(s[1], s[2])
        self.scroll.canvas.yview_moveto(0)
        self.scroll.refresh()

    # ---------- титульный лист ----------
    def edit_cover(self):
        b = self.clear_editor("Титульный лист и настройки")
        c = self.rep["cover"]
        self.row_label(b, 0, "Тип документа:")
        self.entry(b, c, "doc_type").grid(row=0, column=1, sticky="ew", pady=4)
        self.row_label(b, 1, "Название:")
        self.text(b, c, "title", height=2).grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Label(b, text="Каждая строка — отдельная строка крупного названия на обложке; в колонтитуле "
                          "название идёт одной строкой", style="Muted.TLabel", wraplength=480
                  ).grid(row=2, column=1, sticky="w")
        ttk.Label(b, text="Поля обложки", style="CardTitle.TLabel").grid(row=3, column=0, columnspan=2,
                                                                          sticky="w", pady=(14, 4))
        ttk.Label(b, text="Подпись слева можно менять: «Автор ревью», «Кому», «Исполнитель проекта»… "
                          "Пустые строки на обложку не попадают. «Отдел» идёт ещё и в колонтитул.",
                  style="Muted.TLabel", wraplength=480).grid(row=4, column=0, columnspan=2, sticky="w")
        for k, fld in enumerate(c["fields"]):
            row = ttk.Frame(b, style="Card.TFrame")
            row.grid(row=5 + k, column=0, columnspan=2, sticky="ew", pady=2)
            row.columnconfigure(1, weight=1)
            # поле — список [подпись, значение]: привязываем через маленький словарь-посредник
            proxy = {"l": fld[0], "v": fld[1]}

            def sync(f=fld, px=proxy):
                f[0], f[1] = px["l"], px["v"]
            self.entry(row, proxy, "l", on_change=sync, width=22).grid(row=0, column=0, padx=(0, 8))
            self.entry(row, proxy, "v", on_change=sync).grid(row=0, column=1, sticky="ew")
        r0 = 6 + len(c["fields"])
        ttk.Label(b, text="Состав отчёта", style="CardTitle.TLabel").grid(row=r0, column=0, columnspan=2,
                                                                           sticky="w", pady=(14, 4))
        o = self.rep["options"]
        self.check(b, o, "summary", "Сводка: плашки категорий и таблица всех подразделов"
                   ).grid(row=r0 + 1, column=0, columnspan=2, sticky="w")
        self.check(b, o, "checklist", "«Что исправить»: чек-лист с флажками в конце"
                   ).grid(row=r0 + 2, column=0, columnspan=2, sticky="w")
        self.check(b, o, "recheck", "Строка «Повторное ревью: [дата] · Ревьюер: [ФИО]» под чек-листом"
                   ).grid(row=r0 + 3, column=0, columnspan=2, sticky="w")
        ttk.Label(b, text="Дальше: «+ Раздел», затем «+ Подраздел». Порядок — кнопками ↑ ↓, номера 1.1, 1.2… "
                          "считаются сами.", style="Muted.TLabel", wraplength=480
                  ).grid(row=r0 + 4, column=0, columnspan=2, sticky="w", pady=(14, 0))

    # ---------- раздел ----------
    def edit_section(self, i):
        sec = self.rep["sections"][i]
        b = self.clear_editor("Раздел %d" % (i + 1))
        self.row_label(b, 0, "Название:")
        self.entry(b, sec, "title", on_change=self.update_labels).grid(row=0, column=1, sticky="ew", pady=4)
        self.row_label(b, 1, "Итог:")
        self.text(b, sec, "summary", height=3).grid(row=1, column=1, sticky="ew", pady=4)
        ttk.Label(b, text="Необязательно: голубая плашка «Итог: …» под названием раздела", style="Muted.TLabel"
                  ).grid(row=2, column=1, sticky="w")
        self.check(b, sec, "new_page", "Начинать раздел с новой страницы").grid(row=3, column=1, sticky="w",
                                                                                pady=(10, 0))
        ttk.Label(b, text="Подразделов в разделе: %d. Добавить — «+ Подраздел»." % len(sec["items"]),
                  style="Muted.TLabel").grid(row=4, column=1, sticky="w", pady=(10, 0))

    # ---------- подраздел (замечание) ----------
    def edit_item(self, si, ii):
        sec = self.rep["sections"][si]
        it = sec["items"][ii]
        b = self.clear_editor("Подраздел %d.%d" % (si + 1, ii + 1))
        self.row_label(b, 0, "Заголовок:")
        self.entry(b, it, "title", on_change=self.update_labels).grid(row=0, column=1, sticky="ew", pady=4)
        lf = ttk.Frame(b, style="Card.TFrame")
        lf.grid(row=1, column=0, sticky="nw", padx=(0, 10), pady=4)
        ttk.Label(lf, text="Категория:", style="Card.TLabel").pack(side="left")
        self.help_icon(lf, [category_legend]).pack(side="left", padx=(4, 0))
        crow = ttk.Frame(b, style="Card.TFrame")
        crow.grid(row=1, column=1, sticky="w", pady=4)
        self.combo(crow, it, "category", CAT_KEYS, CAT_NAMES, on_change=self.update_labels).pack(side="left")
        ttk.Label(crow, text="Раздел:", style="Card.TLabel").pack(side="left", padx=(18, 6))
        names = ["%d. %s" % (k + 1, s["title"]) for k, s in enumerate(self.rep["sections"])]
        v = tk.StringVar(value=names[si])
        cb = ttk.Combobox(crow, textvariable=v, values=names, state="readonly", width=28)
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self.move_item(si, ii, names.index(v.get())))

        hf = ttk.Frame(b, style="Card.TFrame")
        hf.grid(row=2, column=0, columnspan=2, sticky="w", pady=(14, 4))
        ttk.Label(hf, text="Содержание", style="CardTitle.TLabel").pack(side="left")
        self.help_icon(hf, HELP_CONTENT).pack(side="left", padx=(6, 0))
        blocks = ttk.Frame(b, style="Card.TFrame")
        blocks.grid(row=3, column=0, columnspan=2, sticky="ew")
        blocks.columnconfigure(0, weight=1)
        for k, blk in enumerate(it["blocks"]):
            self.block_frame(blocks, it, k, blk).grid(row=k, column=0, sticky="ew", pady=(0, 8))
        add = ttk.Frame(b, style="Card.TFrame")
        add.grid(row=4, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Label(add, text="Добавить:", style="Card.TLabel").pack(side="left", padx=(0, 8))
        for kind, title in (("text", "Текст"), ("image", "Рисунок"), ("compare", "Сравнение"),
                            ("note", "Плашка"), ("link", "Ссылка")):
            ttk.Button(add, text=title, command=lambda k=kind: self.add_block(it, k)).pack(side="left", padx=(0, 6))
        ttk.Label(b, text="Скриншот: Ctrl+V — новый рисунок в этот подраздел (или в выбранное место под "
                          "картинку). Файлы картинок можно перетащить из проводника на место под картинку "
                          "или в любое место окна.", style="Muted.TLabel", wraplength=520
                  ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(8, 0))

    def move_item(self, si, ii, sj):
        if sj == si:
            return
        it = self.rep["sections"][si]["items"].pop(ii)
        self.rep["sections"][sj]["items"].append(it)
        self.touch()
        self.refresh_tree()
        self.select(("item", sj, len(self.rep["sections"][sj]["items"]) - 1))

    def add_block(self, it, kind, img=None):
        blk = report.new_block(kind)
        if img:
            blk["img"] = img
        it["blocks"].append(blk)
        self.touch()
        self.build_editor()
        self.scroll.after(50, lambda: self.scroll.canvas.yview_moveto(1.0))

    def block_frame(self, parent, it, k, blk):
        f = tk.Frame(parent, bg="#F7FAFD", highlightthickness=1, highlightbackground=BRT["line"])
        inner = tk.Frame(f, bg="#F7FAFD")
        inner.pack(fill="both", expand=True, padx=10, pady=8)
        inner.columnconfigure(1, weight=1)
        head = tk.Frame(inner, bg="#F7FAFD")
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        tk.Label(head, text=BLOCK_NAMES.get(blk["type"], blk["type"]), bg="#F7FAFD", fg=BRT["blue_dark"],
                 font=(FONT, 9, "bold")).pack(side="left")

        def move(d):
            j = k + d
            if 0 <= j < len(it["blocks"]):
                it["blocks"][k], it["blocks"][j] = it["blocks"][j], it["blocks"][k]
                self.touch()
                self.build_editor()

        def remove():
            del it["blocks"][k]
            self.touch()
            self.build_editor()
        ttk.Button(head, text="✕", width=3, command=remove).pack(side="right")
        ttk.Button(head, text="↓", width=3, command=lambda: move(1)).pack(side="right", padx=4)
        ttk.Button(head, text="↑", width=3, command=lambda: move(-1)).pack(side="right")

        t = blk["type"]
        if t == "text":
            self.text(inner, blk, "text", height=5).grid(row=1, column=0, columnspan=2, sticky="ew")
            tk.Label(inner, text="Каждая строка — отдельный абзац. **так** — жирный.", bg="#F7FAFD",
                     fg=BRT["muted"], font=(FONT, 8)).grid(row=2, column=0, columnspan=2, sticky="w")
        elif t == "image":
            self.image_slot(inner, blk, "img").grid(row=1, column=0, rowspan=3, sticky="nw", padx=(0, 12))
            side = tk.Frame(inner, bg="#F7FAFD")
            side.grid(row=1, column=1, sticky="new")
            side.columnconfigure(0, weight=1)
            tk.Label(side, text="Подпись (после «Рисунок N —»):", bg="#F7FAFD").grid(row=0, column=0, sticky="w")
            self.entry(side, blk, "caption").grid(row=1, column=0, sticky="ew", pady=(2, 8))
            tk.Label(side, text="Размер в документе:", bg="#F7FAFD").grid(row=2, column=0, sticky="w")
            self.combo(side, blk, "size", SIZE_KEYS, SIZE_NAMES).grid(row=3, column=0, sticky="w", pady=2)
        elif t == "compare":
            tk.Label(inner, text="Подзаголовок строки:", bg="#F7FAFD").grid(row=1, column=0, sticky="w")
            self.entry(inner, blk, "label").grid(row=1, column=1, sticky="ew", pady=2)
            pair = tk.Frame(inner, bg="#F7FAFD")
            pair.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
            for col, (hk, ik) in enumerate((("head_a", "img_a"), ("head_b", "img_b"))):
                cell = tk.Frame(pair, bg="#F7FAFD")
                cell.grid(row=0, column=col * 2, sticky="n")
                self.entry(cell, blk, hk, width=30).pack(fill="x", pady=(0, 4))
                self.image_slot(cell, blk, ik, w=230, h=140).pack()
                if col == 0:
                    tk.Label(pair, text="→", bg="#F7FAFD", fg=BRT["orange"], font=(FONT, 22, "bold")
                             ).grid(row=0, column=1, padx=10)
            tk.Label(inner, text="Несколько сравнений подряд собираются в одну таблицу, шапка берётся из "
                                 "первого.", bg="#F7FAFD", fg=BRT["muted"], font=(FONT, 8)
                     ).grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))
        elif t == "note":
            row = tk.Frame(inner, bg="#F7FAFD")
            row.grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 4))
            tk.Label(row, text="Цвет:", bg="#F7FAFD").pack(side="left")
            lab = {}

            def kind_changed():
                # подпись по умолчанию идёт за цветом, если её не меняли руками
                if blk["label"] in NOTE_NAMES:
                    blk["label"] = report.NOTES[blk["kind"]][0]
                    lab["v"].set(blk["label"])
            self.combo(row, blk, "kind", NOTE_KEYS, NOTE_NAMES, on_change=kind_changed, width=12
                       ).pack(side="left", padx=(6, 14))
            tk.Label(row, text="Подпись:", bg="#F7FAFD").pack(side="left")
            v = tk.StringVar(value=blk.get("label", ""))
            lab["v"] = v

            def label_changed(*_):
                blk["label"] = v.get()
                self.touch()
            v.trace_add("write", label_changed)
            ttk.Entry(row, textvariable=v, width=16).pack(side="left", padx=6)
            self.text(inner, blk, "text", height=3).grid(row=2, column=0, columnspan=2, sticky="ew")
        elif t == "link":
            tk.Label(inner, text="Текст:", bg="#F7FAFD").grid(row=1, column=0, sticky="w", padx=(0, 8))
            self.entry(inner, blk, "text").grid(row=1, column=1, sticky="ew", pady=2)
            tk.Label(inner, text="Адрес:", bg="#F7FAFD").grid(row=2, column=0, sticky="w", padx=(0, 8))
            self.entry(inner, blk, "url").grid(row=2, column=1, sticky="ew", pady=2)
        return f

    # ---------- картинки ----------
    def image_slot(self, parent, blk, key, w=260, h=170):
        """Место под картинку: превью, «Файл…», «Вставить», «Убрать». Щелчок — выбрать место для Ctrl+V."""
        box = tk.Frame(parent, bg="#F7FAFD")
        lbl = tk.Label(box, bg="white", fg=BRT["muted"], font=(FONT, 9), width=w, height=h, cursor="hand2",
                       highlightthickness=2, highlightbackground=BRT["line"], highlightcolor=BRT["orange"],
                       takefocus=1, justify="center", wraplength=w - 20, compound="center")
        lbl.pack()
        data = self.images.get(blk.get(key)) if blk.get(key) else None
        if data:
            try:
                from PIL import Image, ImageTk
                import io
                im = Image.open(io.BytesIO(data))
                im.thumbnail((w - 4, h - 4))
                ph = ImageTk.PhotoImage(im, master=lbl)
                self.thumbs.append(ph)
                lbl.configure(image=ph, text="")
            except Exception:
                lbl.configure(text="картинка не читается")
        else:
            # пустой PhotoImage — чтобы width/height были в пикселях, а не в символах
            ph = tk.PhotoImage(master=lbl, width=1, height=1)
            self.thumbs.append(ph)
            lbl.configure(image=ph, text="Перетащите картинку сюда,\nCtrl+V или «Файл…»")

        def set_img(src):
            try:
                name = self.images.add(src)
            except Exception as e:
                messagebox.showerror(self.app.title(), "Картинка не добавилась:\n\n%s" % e)
                return
            blk[key] = name
            self.touch()
            self.build_editor_keep_scroll()

        def pick():
            p = filedialog.askopenfilename(title="Картинка", filetypes=IMAGE_FILES)
            if p:
                set_img(os.path.normpath(p))

        def paste():
            src = self.clipboard_image()
            if src is not None:
                set_img(src)

        def clear():
            blk[key] = ""
            self.touch()
            self.build_editor_keep_scroll()
        lbl.bind("<Button-1>", lambda e: lbl.focus_set())
        lbl.bind("<Control-KeyPress>", lambda e: (paste(), "break")[1] if e.keycode == 86 else None)
        btns = tk.Frame(box, bg="#F7FAFD")
        btns.pack(fill="x", pady=(4, 0))
        ttk.Button(btns, text="Файл…", command=pick).pack(side="left")
        ttk.Button(btns, text="Вставить", command=paste).pack(side="left", padx=4)
        if data:
            ttk.Button(btns, text="Убрать", command=clear).pack(side="left")
        self.slots[lbl] = set_img
        return box

    def build_editor_keep_scroll(self):
        y = self.scroll.canvas.yview()[0]
        self.build_editor()
        self.scroll.after(30, lambda: self.scroll.canvas.yview_moveto(y))

    def clipboard_image(self):
        """Картинка из буфера обмена: скриншот (PIL.Image) или путь к скопированному файлу."""
        try:
            from PIL import ImageGrab
            got = ImageGrab.grabclipboard()
        except Exception:
            got = None
        if isinstance(got, list):
            got = next((p for p in got if p.lower().endswith(IMAGE_EXT)), None)
        if got is None:
            messagebox.showinfo(self.app.title(), "В буфере обмена нет картинки.\n\nСделайте скриншот "
                                "(Win+Shift+S) или скопируйте картинку, затем Ctrl+V.")
        return got

    def on_ctrl_key(self, e):
        """Ctrl+V в разделе вне полей ввода — новый рисунок в выбранное замечание (keycode 86 —
        клавиша V при любой раскладке)."""
        if e.keycode != 86 or self.app.mode != "report" or self.sel[0] != "item":
            return
        w = self.focus_get()
        if w is not None and w.winfo_class() in ("TEntry", "Entry", "Text", "TCombobox", "TSpinbox"):
            return
        src = self.clipboard_image()
        if src is not None:
            self.add_image_block(src)

    def add_image_block(self, src):
        try:
            name = self.images.add(src)
        except Exception as e:
            messagebox.showerror(self.app.title(), "Картинка не добавилась:\n\n%s" % e)
            return
        it = self.rep["sections"][self.sel[1]]["items"][self.sel[2]]
        self.add_block(it, "image", img=name)

    def poll_drop(self):
        for files, x, y in self.drop.take():
            self.on_drop(files, x, y)
        self.after(150, self.poll_drop)

    def on_drop(self, files, x, y):
        if self.app.mode != "report":
            return
        imgs = [f for f in files if f.lower().endswith(IMAGE_EXT)]
        drafts = [f for f in files if f.lower().endswith(report.EXT)]
        if drafts and not imgs:
            if self.confirm_discard():
                self.open(drafts[0])
            return
        if not imgs:
            messagebox.showinfo(self.app.title(), "Перетаскивать можно картинки (PNG, JPG, BMP, GIF, WebP) "
                                "или черновик отчёта (%s)." % report.EXT)
            return
        w = self.winfo_containing(x, y)
        while w is not None and w not in self.slots:
            w = getattr(w, "master", None)
        if w is not None:
            self.slots[w](imgs[0])           # на место под картинку — первый файл
            return
        if self.sel[0] != "item":
            messagebox.showinfo(self.app.title(), "Выберите подраздел слева — картинки добавятся в него.")
            return
        for f in imgs:
            try:
                name = self.images.add(f)
            except Exception as e:
                messagebox.showerror(self.app.title(), "Картинка не добавилась:\n\n%s" % e)
                continue
            self.rep["sections"][self.sel[1]]["items"][self.sel[2]]["blocks"].append(
                dict(report.new_block("image"), img=name))
        self.touch()
        self.build_editor()
        self.scroll.after(50, lambda: self.scroll.canvas.yview_moveto(1.0))

    # ---------- сборка Word / PDF ----------
    def build(self):
        """Кнопка «Создать отчёт»: спросить файл, собрать docx (и PDF) в отдельном потоке."""
        if not any(sec["items"] for sec in self.rep["sections"]):
            messagebox.showerror(self.app.title(), "В отчёте нет подразделов: «+ Раздел», затем «+ Подраздел».")
            return
        empty = [s["title"] for s in self.rep["sections"] if not s["items"]]
        if empty and not messagebox.askyesno(self.app.title(), "Разделы без подразделов: %s.\n\nВсё равно создать?"
                                             % ", ".join("«%s»" % t for t in empty)):
            return
        init_dir = self.report_dir or (os.path.dirname(self.path) if self.path else None)
        p = filedialog.asksaveasfilename(title="Сохранить отчёт Word", defaultextension=".docx",
                                         filetypes=[("Документ Word", "*.docx")], initialdir=init_dir,
                                         initialfile=(report.title_one_line(self.rep) or "Отчёт") + ".docx")
        if not p:
            return
        p = os.path.normpath(p)
        self.report_dir = os.path.dirname(p)
        want_pdf, open_after = self.v_pdf.get(), self.v_open.get()
        # отчёт и картинки — копией: пока идёт сборка, редактировать можно
        rep = report.copy.deepcopy(self.rep)
        images = report.Images()
        images.data = dict(self.images.data)
        app = self.app
        app.run_mode = "report"
        app.set_busy(True)
        app.btn_stop.state(["disabled"])     # остановить сборку нельзя, она короткая
        app.bar.configure(mode="indeterminate")
        app.bar.start(15)
        app.log("-" * 60)
        app.log("Отчёт: сборка Word — " + p)

        def work():
            res = {"docx": p, "pdf": None, "error": None, "pdf_error": None, "warnings": [], "open": open_after}
            try:
                res["warnings"] = report.write_docx(p, rep, images, app_resource)
                if want_pdf:
                    app.q.put(("log", "Отчёт: PDF через Word…"))
                    pdf = os.path.splitext(p)[0] + ".pdf"
                    err = report.to_pdf(p, pdf)
                    if err:
                        res["pdf_error"] = err
                    else:
                        res["pdf"] = pdf
            except Exception as e:
                app.q.put(("log", traceback.format_exc()))
                res["error"] = str(e)
            app.q.put(("report", res))

        app.worker = threading.Thread(target=work, daemon=True)
        app.worker.start()

    def on_done(self, res):
        app = self.app
        app.bar.stop()
        app.bar.configure(mode="determinate", value=0)
        app.set_busy(False)
        if res["error"]:
            app.log("Отчёт: ошибка — " + res["error"])
            messagebox.showerror(app.title(), "Отчёт не создан:\n\n" + res["error"])
            return
        for w in res["warnings"]:
            app.log("Отчёт: внимание — " + w)
        app.log("Отчёт: готово — " + res["docx"])
        if res["pdf"]:
            app.log("Отчёт: PDF — " + res["pdf"])
        if res["pdf_error"]:
            app.log("Отчёт: PDF не сделан — " + res["pdf_error"])
            messagebox.showwarning(app.title(), "Word-файл готов, а PDF не получился:\n\n" + res["pdf_error"])
        if res["open"]:
            try:
                os.startfile(res["pdf"] or res["docx"])
            except OSError:
                pass


def app_resource(name):
    """Путь к файлу в assets (как resource() в app.py: и из исходников, и из собранного exe)."""
    import sys
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", name)
