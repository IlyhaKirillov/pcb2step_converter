# -*- coding: utf-8 -*-
"""
Внешний вид окна в стиле BRT: цвета из шаблона презентаций команды, шапка с белым логотипом,
карточки и панель предпросмотра стека слоёв.

Цвета взяты из шаблона «Шаблон презентаций BRT.potx» (полосы и фоны слайдов):
тёмно-синий #17619E, голубой #4091D0, оранжевый #F8A837. Шрифт шаблона ALS Sector —
коммерческий и на компьютерах команды не установлен, поэтому в окне Segoe UI (есть в любой Windows).
"""

import math
import time
import tkinter as tk
from tkinter import ttk

BRT = {
    "blue_dark": "#17619E",
    "blue": "#4091D0",
    "orange": "#F8A837",
    "orange_dark": "#E8962A",
    "bg": "#F2F5F9",          # фон окна
    "card": "#FFFFFF",        # фон карточек
    "line": "#D6E0EA",        # рамки
    "text": "#1E2A38",
    "muted": "#6B7A8C",
    "red": "#D32F2F",
    "green": "#1A7F37",
    "select": "#DCEBF8",      # выделенная строка таблицы
}
FONT = "Segoe UI"

# цвета слоёв на картинке стека (условные, «как на плате»)
LAYER_COLORS = {"mask": "#2F8F4E", "copper": "#C8873A", "dielectric": "#DCCB8E"}


IMAGES = {}                    # загруженные картинки (ссылки держим, иначе Tk их выгрузит)


def image(name):
    """Картинка из assets, загруженная в apply_style (например, image("help"))."""
    return IMAGES.get(name)


def apply_style(root, asset):
    """Тема ttk «clam», перекрашенная в цвета BRT. Вызывать до создания виджетов.
    asset(имя_файла) -> путь к файлу в папке assets."""
    c = BRT
    for name in ("help", "mic", "header_stripes", "check_off", "check_hover", "check_on", "check_on_hover",
                 "check_disabled", "check_disabled_on", "copper_none", "copper_open", "copper_all",
                 "report_preview", "proto_lut", "proto_film", "proto_positive", "proto_top", "proto_bottom",
                 "proto_both", "proto_cu", "proto_mask", "proto_ruler", "proto_drill", "proto_marks", "proto_flip_off", "proto_flip_on",
                 "report_opt_summary", "report_opt_checklist", "report_opt_recheck"):
        try:
            IMAGES[name] = tk.PhotoImage(master=root, file=asset(name + ".png"))
        except tk.TclError:
            pass                                 # нет картинки — останется стандартный вид
    root.configure(bg=c["bg"])
    # обычные (не ttk) виджеты: фон окна по умолчанию, списки выпадающих меню
    root.option_add("*Background", c["bg"])
    root.option_add("*Foreground", c["text"])
    root.option_add("*Font", (FONT, 10))
    root.option_add("*TCombobox*Listbox.background", c["card"])
    root.option_add("*TCombobox*Listbox.selectBackground", c["blue"])
    root.option_add("*TCombobox*Listbox.font", (FONT, 10))

    s = ttk.Style(root)
    s.theme_use("clam")
    s.configure(".", background=c["bg"], foreground=c["text"], font=(FONT, 10),
                bordercolor=c["line"], focuscolor=c["blue"], troughcolor=c["bg"])
    s.configure("TFrame", background=c["bg"])
    s.configure("Card.TFrame", background=c["card"])
    s.configure("TLabel", background=c["bg"])
    s.configure("Card.TLabel", background=c["card"])
    s.configure("Muted.TLabel", background=c["card"], foreground=c["muted"], font=(FONT, 9))
    s.configure("CardTitle.TLabel", background=c["card"], foreground=c["blue_dark"], font=(FONT, 11, "bold"))

    # кнопки: обычная — белая с синим текстом, главная — оранжевая, «Добавить» — синяя
    s.configure("TButton", background=c["card"], foreground=c["blue_dark"], bordercolor="#B9C8D8",
                lightcolor=c["card"], darkcolor=c["card"], padding=(12, 5), relief="solid", borderwidth=1)
    s.map("TButton", background=[("disabled", c["bg"]), ("pressed", c["select"]), ("active", "#EAF2FA")],
          foreground=[("disabled", c["muted"])], bordercolor=[("active", c["blue"])])
    s.configure("Blue.TButton", background=c["blue_dark"], foreground="white", bordercolor=c["blue_dark"],
                lightcolor=c["blue_dark"], darkcolor=c["blue_dark"], font=(FONT, 10, "bold"))
    s.map("Blue.TButton", background=[("disabled", "#9DB8D2"), ("pressed", "#124E80"), ("active", c["blue"])],
          foreground=[("disabled", "white")], bordercolor=[("active", c["blue"])])
    s.configure("Accent.TButton", background=c["orange"], foreground="white", bordercolor=c["orange"],
                lightcolor=c["orange"], darkcolor=c["orange"], font=(FONT, 12, "bold"), padding=(20, 10))
    s.map("Accent.TButton",
          background=[("disabled", "#F5D9AE"), ("pressed", "#D9861C"), ("active", c["orange_dark"])],
          foreground=[("disabled", "white")], bordercolor=[("active", c["orange_dark"])])

    # остановка выгрузки: красная, пока есть что останавливать, иначе бледная
    s.configure("Stop.TButton", background=c["red"], foreground="white", bordercolor=c["red"],
                lightcolor=c["red"], darkcolor=c["red"], font=(FONT, 10, "bold"))
    s.map("Stop.TButton", background=[("disabled", "#F6DEDE"), ("pressed", "#A31F1F"), ("active", "#B72626")],
          foreground=[("disabled", "#D9A5A5")], bordercolor=[("disabled", "#EBC9C9"), ("active", "#B72626")],
          lightcolor=[("disabled", "#F6DEDE")], darkcolor=[("disabled", "#F6DEDE")])

    # таблица плат: синяя шапка, мягкое выделение
    s.configure("Treeview", background=c["card"], fieldbackground=c["card"], foreground=c["text"],
                rowheight=26, bordercolor=c["line"], lightcolor=c["card"], darkcolor=c["card"])
    # цвет текста выделенной строки не задаём: тогда остаётся цвет строки (красный/зелёный)
    s.map("Treeview", background=[("selected", c["select"])], foreground=[])
    s.configure("Treeview.Heading", background=c["blue_dark"], foreground="white", relief="flat",
                font=(FONT, 9, "bold"), bordercolor=c["blue_dark"], lightcolor=c["blue_dark"],
                darkcolor=c["blue_dark"], padding=(6, 4))
    s.map("Treeview.Heading", background=[("active", c["blue"])])

    # поля ввода и выпадающий список
    s.configure("TEntry", fieldbackground=c["card"], bordercolor=c["line"], lightcolor=c["card"],
                darkcolor=c["card"], padding=(6, 4))
    s.map("TEntry", bordercolor=[("focus", c["blue"])], lightcolor=[("focus", c["blue"])])
    s.configure("TCombobox", fieldbackground=c["card"], background=c["card"], arrowcolor=c["blue_dark"],
                bordercolor=c["line"], lightcolor=c["card"], darkcolor=c["card"], padding=(6, 3))
    s.map("TCombobox", fieldbackground=[("readonly", c["card"])], selectbackground=[("readonly", c["card"])],
          selectforeground=[("readonly", c["text"])], bordercolor=[("focus", c["blue"])],
          # в clam у списка в фокусе текст белый (под выделение) — на белом поле его не видно
          foreground=[("readonly", c["text"])])
    layout_keys(root)

    # галочки: сглаженные картинки (зелёная галочка в скруглённом квадрате) вместо квадрата clam
    if "check_on" in IMAGES:
        im = IMAGES
        s.element_create("Brt.Checkbutton.indicator", "image", im["check_off"],
                         ("disabled", "selected", im["check_disabled_on"]), ("disabled", im["check_disabled"]),
                         ("active", "selected", im["check_on_hover"]), ("selected", im["check_on"]),
                         ("active", im["check_hover"]), sticky="w", width=26)   # 18 px галочка + 8 px отступ
        layout = [("Checkbutton.padding", {"sticky": "nswe", "children": [
            ("Brt.Checkbutton.indicator", {"side": "left", "sticky": ""}),
            ("Checkbutton.label", {"side": "left", "sticky": "nswe"})]})]
        s.layout("TCheckbutton", layout)
        s.layout("Card.TCheckbutton", layout)
    s.configure("TCheckbutton", padding=(0, 2))
    s.map("TCheckbutton", background=[("active", c["bg"])], foreground=[("disabled", c["muted"])])
    s.configure("Card.TCheckbutton", background=c["card"], padding=(0, 2))
    s.map("Card.TCheckbutton", background=[("active", c["card"])], foreground=[("disabled", c["muted"])])

    s.configure("Horizontal.TProgressbar", troughcolor="#E3EAF2", background=c["orange"],
                bordercolor="#E3EAF2", lightcolor=c["orange"], darkcolor=c["orange"], thickness=8)
    # тонкая полоса прокрутки без стрелок
    s.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
        ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
    s.configure("Vertical.TScrollbar", background="#C9D6E3", troughcolor=c["card"], bordercolor=c["card"],
                lightcolor="#C9D6E3", darkcolor="#C9D6E3", gripcount=0, arrowsize=10, width=10)
    s.map("Vertical.TScrollbar", background=[("active", c["blue"]), ("pressed", c["blue_dark"])],
          lightcolor=[("active", c["blue"])], darkcolor=[("active", c["blue"])])
    s.layout("Horizontal.TScrollbar", [("Horizontal.Scrollbar.trough", {"sticky": "we", "children": [
        ("Horizontal.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
    s.configure("Horizontal.TScrollbar", background="#C9D6E3", troughcolor=c["card"], bordercolor=c["card"],
                lightcolor="#C9D6E3", darkcolor="#C9D6E3", gripcount=0, arrowsize=10, width=10)
    s.map("Horizontal.TScrollbar", background=[("active", c["blue"]), ("pressed", c["blue_dark"])],
          lightcolor=[("active", c["blue"])], darkcolor=[("active", c["blue"])])

    # вкладки (окно правил Резонита): выбранная — синяя с белым текстом, остальные — светлые
    s.configure("Card.TNotebook", background=c["card"], bordercolor=c["line"], lightcolor=c["card"],
                darkcolor=c["card"], tabmargins=(0, 0, 0, 0))
    s.configure("Card.TNotebook.Tab", background="#E8EFF6", foreground=c["text"], bordercolor=c["line"],
                lightcolor="#E8EFF6", darkcolor="#E8EFF6", padding=(10, 5), font=(FONT, 9))
    s.map("Card.TNotebook.Tab", background=[("selected", c["blue_dark"]), ("active", c["select"])],
          foreground=[("selected", "white")], lightcolor=[("selected", c["blue_dark"])],
          darkcolor=[("selected", c["blue_dark"])], font=[("selected", (FONT, 9, "bold"))])

    # строка таблицы без значка раскрытия «дерева»: в первой колонке только образец цвета и имя платы
    s.layout("Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
        ("Treeitem.image", {"side": "left", "sticky": ""}),
        ("Treeitem.focus", {"side": "left", "sticky": "", "children": [
            ("Treeitem.text", {"side": "left", "sticky": ""})]})]})])
    s.configure("Treeview.Item", padding=(4, 0))


_SWATCHES = {}


# Ctrl+C / V / X / A / Z / Y по коду клавиши: стандартные привязки Tk ищут латинскую букву и на русской
# раскладке не срабатывают (Ctrl+V приходит как Ctrl+«м»). keycode — это клавиша, раскладка не важна.
LAYOUT_KEYS = {67: "<<Copy>>", 86: "<<Paste>>", 88: "<<Cut>>", 65: "<<SelectAll>>", 90: "<<Undo>>", 89: "<<Redo>>"}


def layout_keys(root):
    def on_key(e):
        ev = LAYOUT_KEYS.get(e.keycode)
        # латинская буква — стандартная привязка Tk уже сработала; Alt+Ctrl — это AltGr, не трогаем
        if ev is None or (len(e.keysym) == 1 and e.keysym.isascii()) or e.state & 0x20000:
            return None
        if ev == "<<SelectAll>>" and e.widget.winfo_class() == "Text":
            e.widget.tag_add("sel", "1.0", "end-1c")
        else:
            e.widget.event_generate(ev)
        return "break"
    for cls in ("Entry", "TEntry", "Text", "TCombobox", "Spinbox", "TSpinbox"):
        root.bind_class(cls, "<Control-KeyPress>", on_key, add="+")


def swatch(rgb):
    """Квадрат 14x14 цвета платы для списка и меню. rgb 0..1 или None («как в Altium» — светлый
    квадрат с рамкой). Только прямые линии, поэтому сглаживание не нужно. Справа 6 px прозрачного
    поля — отступ до текста."""
    key = None if rgb is None else tuple(int(round(v * 255)) for v in rgb)
    if key not in _SWATCHES:
        n = 14
        img = tk.PhotoImage(width=n + 6, height=n)
        fill = "#EEF3F8" if key is None else "#%02x%02x%02x" % key
        img.put(fill, to=(0, 0, n, n))
        border = "#9FB2C6" if key is None else "#%02x%02x%02x" % tuple(int(v * 0.7) for v in key)
        for a, b in (((0, 0), (n, 1)), ((0, n - 1), (n, n)), ((0, 0), (1, n)), ((n - 1, 0), (n, n))):
            img.put(border, to=a + b)
        _SWATCHES[key] = img
    return _SWATCHES[key]


def card(parent, title=None, help_text=None, help_factory=None):
    """Белая карточка с тонкой рамкой. Возвращает (рамка, область_содержимого).
    У области содержимого можно использовать и grid, и pack; заголовок — в области.head."""
    # highlightcolor тоже серый: иначе при фокусе внутри карточки Tk рисует рамку чёрной
    outer = tk.Frame(parent, bg=BRT["card"], highlightthickness=1, highlightbackground=BRT["line"],
                     highlightcolor=BRT["line"])
    inner = ttk.Frame(outer, style="Card.TFrame", padding=(14, 10, 14, 12))
    inner.pack(fill="both", expand=True)
    head = ttk.Frame(inner, style="Card.TFrame")
    if title:
        head.pack(fill="x", pady=(0, 8))
        ttk.Label(head, text=title, style="CardTitle.TLabel").pack(side="left")
        if help_text and help_factory:
            help_factory(head, help_text, bg=BRT["card"]).pack(side="left", padx=(6, 0))
    content = ttk.Frame(inner, style="Card.TFrame")
    content.pack(fill="both", expand=True)
    content.head = head            # сюда можно добавить кнопки справа от заголовка
    return outer, content


class ScrollArea(tk.Frame):
    """Область с прокруткой: содержимое кладётся в self.body. Полосы прокрутки появляются, только
    когда содержимое не помещается (окно или перегородка сжали область). Колесо мыши прокручивает,
    пока курсор над областью."""

    def __init__(self, parent, bg=None):
        bg = bg or BRT["card"]
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.hsb = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=self.vsb.set, xscrollcommand=self.hsb.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.body = ttk.Frame(self.canvas, style="Card.TFrame")
        self.win = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda e: self._update())
        self.canvas.bind("<Configure>", lambda e: self._update())
        self.bind_all("<MouseWheel>", self._wheel, add="+")

    def _update(self):
        cw, ch = self.canvas.winfo_width(), self.canvas.winfo_height()
        bw, bh = self.body.winfo_reqwidth(), self.body.winfo_reqheight()
        # по ширине содержимое тянется, пока помещается; высоту не задаём — иначе Tk не сообщит,
        # что содержимое стало короче (смена раздела), и полоса прокрутки останется
        self.canvas.itemconfigure(self.win, width=max(cw, bw))
        self.canvas.configure(scrollregion=(0, 0, max(cw, bw), max(ch, bh)))
        for bar, need, kw in ((self.vsb, bh > ch, {"row": 0, "column": 1, "sticky": "ns"}),
                              (self.hsb, bw > cw, {"row": 1, "column": 0, "sticky": "ew"})):
            if need and not bar.winfo_ismapped():
                bar.grid(**kw)
            elif not need and bar.winfo_ismapped():
                bar.grid_remove()

    def refresh(self):
        self.after_idle(self._update)

    def _wheel(self, e):
        w = self.winfo_containing(e.x_root, e.y_root)
        while w is not None and w is not self:
            w = w.master
        if w is self and self.vsb.winfo_ismapped():
            self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")


def animate(widget, ms, step, done=None):
    """Плавное изменение: step(доля 0..1 с замедлением к концу) по таймеру окна. Рисует сама программа,
    поэтому настройка Windows «Показывать анимацию» не влияет. Кадры считаются от времени: медленный
    компьютер покажет их меньше, но закончит вовремя. Время идёт с первого кадра, а не с вызова: окну
    может быть нужно сначала перестроиться. Возвращает функцию «остановить»."""
    state = {"job": None, "t0": None}

    def tick():
        state["job"] = None
        if not widget.winfo_exists():
            return
        now = time.perf_counter()
        state["t0"] = state["t0"] or now
        t = min(1.0, (now - state["t0"]) * 1000 / ms)
        step(1 - (1 - t) ** 3)
        if t < 1.0:
            state["job"] = widget.after(8, tick)
        elif done:
            done()

    def stop():
        if state["job"]:
            widget.after_cancel(state["job"])
            state["job"] = None
    state["job"] = widget.after(10, tick)
    return stop


def chevron_images(master, size=24, steps=8):
    """Кнопка-стрелка подпунктов: скруглённый квадрат с «галочкой», повёрнутой от «вправо» до «вниз».
    -> {(курсор на кнопке, шаг поворота): PhotoImage}. Рисуется вчетверо крупнее и сглаживается."""
    from PIL import Image, ImageDraw, ImageTk
    k, out = 4, {}
    n = size * k
    for hover in (False, True):
        for s in range(steps + 1):
            im = Image.new("RGBA", (n, n), (255, 255, 255, 0))
            d = ImageDraw.Draw(im)
            d.rounded_rectangle((k, k, n - k - 1, n - k - 1), radius=6 * k, width=k,
                                fill=(248, 168, 55, 255) if hover else (255, 255, 255, 38),
                                outline=(248, 168, 55, 255) if hover else (255, 255, 255, 95))
            a = math.radians(90 * s / steps)
            pts = [(-2.0, -4.0), (2.2, 0.0), (-2.0, 4.0)]
            pts = [(n / 2 + (x * math.cos(a) - y * math.sin(a)) * k, n / 2 + (x * math.sin(a) + y * math.cos(a)) * k)
                   for x, y in pts]
            color = (18, 78, 128, 255) if hover else (255, 255, 255, 255)
            d.line(pts, fill=color, width=2 * k, joint="curve")
            for x, y in (pts[0], pts[2]):
                d.ellipse((x - k, y - k, x + k, y + k), fill=color)
            out[hover, s] = ImageTk.PhotoImage(im.resize((size, size), Image.LANCZOS), master=master)
    return out


class NavBar(tk.Frame):
    """Левая панель с разделами программы (тёмно-синяя, как шапка). Выбранный пункт — светлее и с
    оранжевой полосой слева. on_select(ключ) вызывается при щелчке по другому пункту.
    У раздела могут быть подпункты (add_sub) — выпадающий список: справа у раздела кнопка-стрелка,
    подпункты плавно выезжают под ним на более тёмном фоне. Щелчок по самому разделу тоже раскрывает
    список, повторный — сворачивает. on_toggle(ключ, раскрыт) — чтобы запомнить, какие раскрыты."""
    SUB = "#0D3C63"          # фон выпадающего списка
    STEPS = 8                # кадров поворота стрелки
    BG = "#124E80"           # чуть темнее синего шапки, чтобы панель отделялась
    ACTIVE = "#1B6FB0"
    HOVER = "#165E98"

    def __init__(self, parent, on_select, width=204, on_toggle=None):
        super().__init__(parent, bg=self.BG, width=width)
        self.pack_propagate(False)
        self.on_select = on_select
        self.on_toggle = on_toggle
        self.items = {}
        self.rows = {}           # ключ -> строка (Frame)
        self.subs = {}           # раздел -> [подпункты]
        self.parent_of = {}      # подпункт -> раздел
        self.arrows = {}         # раздел -> кнопка-стрелка (Label)
        self.boxes = {}          # раздел -> рамка выпадающего списка (Frame)
        self.stops = {}          # раздел -> остановить идущую анимацию
        self.turn = {}           # раздел -> шаг поворота стрелки
        self.expanded = {}
        self.last = None         # последний добавленный раздел — к нему идут add_sub
        self.current = None
        tk.Frame(self, height=14, bg=self.BG).pack(fill="x")

    def add_button(self, command):
        """Кнопка внизу панели (обновление программы). Вызывать до add: тогда в низком окне место
        остаётся за ней. Вид и текст — set_button."""
        self.button = tk.Label(self, font=(FONT, 9, "bold"), pady=7, highlightthickness=2,
                               highlightbackground=BRT["orange"], highlightcolor=BRT["orange"])
        self.button.pack(side="bottom", fill="x", padx=10, pady=10)
        self.button.bind("<ButtonRelease-1>", lambda e: command())

    def set_button(self, text, accent=False, active=True):
        """accent — оранжевая (есть обновление), active=False — занята, курсор обычный."""
        self.button.configure(text=text, bg=BRT["orange"] if accent else self.HOVER,
                              fg="#1E2B37" if accent else "white" if active else "#CFE3F5",
                              cursor="hand2" if active else "arrow")

    def _bind(self, key, parts):
        for w in parts:
            w.bind("<Button-1>", lambda e, k=key: self._click(k))
            w.bind("<Enter>", lambda e, k=key: self._paint(k, hover=True))
            w.bind("<Leave>", lambda e, k=key: self._paint(k))

    def add(self, key, title, subtitle):
        row = tk.Frame(self, bg=self.BG, cursor="hand2")
        row.pack(fill="x", pady=1)
        bar = tk.Frame(row, width=4, bg=self.BG)
        bar.pack(side="left", fill="y")
        txt = tk.Frame(row, bg=self.BG)
        txt.pack(side="left", fill="x", expand=True, padx=(14, 0), pady=9)
        t = tk.Label(txt, text=title, bg=self.BG, fg="white", font=(FONT, 11, "bold"), anchor="w")
        t.pack(fill="x")
        s = tk.Label(txt, text=subtitle, bg=self.BG, fg="#B9D3EA", font=(FONT, 8), anchor="w")
        s.pack(fill="x")
        parts = (row, txt, t, s)
        self.items[key] = (parts, bar)
        self.rows[key] = row
        self.last = key
        self._bind(key, parts)

    def add_sub(self, key, title, subtitle):
        """Подпункт в выпадающем списке последнего раздела. По умолчанию список свёрнут."""
        parent = self.last
        if parent not in self.subs:
            self._make_list(parent)
        row = tk.Frame(self.boxes[parent], bg=self.SUB, cursor="hand2")
        row.pack(fill="x")
        bar = tk.Frame(row, width=4, bg=self.SUB)
        bar.pack(side="left", fill="y")
        txt = tk.Frame(row, bg=self.SUB)
        txt.pack(side="left", fill="x", padx=(26, 8), pady=7)
        t = tk.Label(txt, text=title, bg=self.SUB, fg="white", font=(FONT, 10, "bold"), anchor="w")
        t.pack(fill="x")
        s = tk.Label(txt, text=subtitle, bg=self.SUB, fg="#B9D3EA", font=(FONT, 8), anchor="w")
        s.pack(fill="x")
        parts = (row, txt, t, s)
        self.items[key] = (parts, bar)
        self.rows[key] = row
        self.parent_of[key] = parent
        self.subs[parent].append(key)
        self._bind(key, parts)

    def _make_list(self, parent):
        self.subs[parent] = []
        self.expanded[parent] = False
        self.turn[parent] = 0
        box = tk.Frame(self, bg=self.SUB, height=1)
        box.pack_propagate(False)                # высоту задаёт анимация, подпункты только обрезаются
        self.boxes[parent] = box
        if not hasattr(self, "chevrons"):
            self.chevrons = chevron_images(self, steps=self.STEPS)
        prow = self.rows[parent]
        arrow = tk.Label(prow, image=self.chevrons[False, 0], bg=self.BG, bd=0, cursor="hand2")
        arrow.pack(side="right", padx=(6, 10), before=self.items[parent][0][1])   # до текста: иначе он её сожмёт
        arrow.hover = False
        arrow.bind("<Button-1>", lambda e, k=parent: self.toggle(k) or "break")
        arrow.bind("<Enter>", lambda e, k=parent: self._arrow(k, hover=True))
        arrow.bind("<Leave>", lambda e, k=parent: self._arrow(k, hover=False))
        self.arrows[parent] = arrow
        parts_p, bar_p = self.items[parent]
        self.items[parent] = (parts_p + (arrow,), bar_p)

    def _arrow(self, key, turn=None, hover=None):
        a = self.arrows[key]
        if hover is not None:
            a.hover = hover
            self._paint(key, hover=hover)        # строка раздела подсвечивается вместе с кнопкой
        if turn is not None:
            self.turn[key] = turn
        a.configure(image=self.chevrons[a.hover, self.turn[key]])

    def expand(self, key, on=True, notify=False):
        """Развернуть или свернуть список подпунктов раздела key (плавно, если панель на экране)."""
        if key not in self.subs or self.expanded[key] == on:
            return
        self.expanded[key] = on
        if key in self.stops:
            self.stops.pop(key)()
        box = self.boxes[key]
        full = sum(self.rows[k].winfo_reqheight() for k in self.subs[key])
        h0 = box.winfo_height() if box.winfo_ismapped() else 0
        t0, t1 = self.turn[key], self.STEPS if on else 0
        if on and not box.winfo_manager():
            box.configure(height=1)
            box.pack(fill="x", after=self.rows[key])

        def step(p):
            box.configure(height=max(1, round(h0 + ((full if on else 0) - h0) * p)))
            self._arrow(key, turn=round(t0 + (t1 - t0) * p))

        def done():
            self.stops.pop(key, None)
            if on:
                box.pack_propagate(True)         # дальше высота — по подпунктам (в том числе после смены шрифта)
            else:
                box.pack_forget()
        box.pack_propagate(False)
        self._paint(key)
        if self.winfo_viewable():
            self.stops[key] = animate(self, 180, step, done)
        else:
            step(1.0)
            done()
        if notify and self.on_toggle:
            self.on_toggle(key, on)

    def toggle(self, key):
        self.expand(key, not self.expanded.get(key), notify=True)

    def _click(self, key):
        if key in self.subs and key == self.current:
            self.toggle(key)                     # щелчок по открытому разделу — свернуть или развернуть список
            return
        self.select(key, notify=True)
        if self.current == key:                  # во время выгрузки раздел не меняется — и список не трогаем
            self.expand(key, True, notify=True)

    def _paint(self, key, hover=False):
        parts, bar = self.items[key]
        active = key == self.current
        base = self.SUB if key in self.parent_of else self.BG
        bg = self.ACTIVE if active else (self.HOVER if hover else base)
        for w in parts:
            w.configure(bg=bg)
        # список свёрнут, а открыт его подпункт — оранжевая полоса у раздела
        inside = self.current in self.subs.get(key, ()) and not self.expanded[key]
        bar.configure(bg=BRT["orange"] if active or inside else bg)

    def select(self, key, notify=False):
        if key == self.current:
            return
        self.current = key
        if key in self.parent_of:                # подпункт выбран (в том числе из last.json) — раскрыть раздел
            self.expand(self.parent_of[key], True, notify=True)
        for k in self.items:
            self._paint(k)
        if notify:
            self.on_select(key)


class Header(tk.Canvas):
    """Шапка: белый логотип BRT, название программы и полосы из шаблона презентаций."""

    def __init__(self, parent, logo_path, title, subtitle, height=92):
        super().__init__(parent, height=height, bg=BRT["blue_dark"], highlightthickness=0, bd=0)
        self.h = height
        try:
            self.logo = tk.PhotoImage(file=logo_path)
        except tk.TclError:
            self.logo = None                       # без картинки шапка всё равно рисуется
        x = 26
        if self.logo:
            self.create_image(x, height // 2, image=self.logo, anchor="w")
            x += self.logo.width() + 22
            self.create_line(x - 11, 22, x - 11, height - 22, fill=BRT["blue"], width=2)
        self.create_text(x, height // 2 - 11, text=title, anchor="w", fill="white", font=(FONT, 21, "bold"))
        self.create_text(x + 2, height // 2 + 20, text=subtitle, anchor="w", fill="#CFE3F5", font=(FONT, 10))
        self.bind("<Configure>", self._stripes)

    def _stripes(self, _e=None):
        """Три наклонные полосы у правого края — как на слайдах BRT (сглаженная картинка из assets)."""
        self.delete("stripe")
        w, h = self.winfo_width(), self.h
        if image("header_stripes"):
            self.create_image(w, 0, image=image("header_stripes"), anchor="ne", tags="stripe")
            return
        x = w - 40                               # запасной вариант без картинки: полосы без сглаживания
        for color in (BRT["blue"], "#8CC0EA", BRT["orange"]):
            pts = (x, 0, x + 16, 0, x + 16 - 34, h, x - 34, h)
            self.create_polygon(pts, fill=color, outline="", tags="stripe")
            x -= 25


class AsmView(tk.Frame):
    """Раздел Assembly, панель справа: готовый HTML выбранной платы — картинка сверху/снизу,
    компоненты без 3D-модели, предупреждение, если плата изменена после выгрузки, кнопки.
    on_open() / on_folder() — открыть HTML / его папку (решает окно: какая плата выбрана)."""

    def __init__(self, parent, on_open, on_folder):
        super().__init__(parent, bg=BRT["card"])
        self.side = "top"
        self.info = None
        self._photo = None
        self.title = tk.Label(self, bg=BRT["card"], fg=BRT["text"], font=(FONT, 11, "bold"), anchor="w")
        self.title.pack(fill="x")
        self.warn = tk.Label(self, bg=BRT["card"], fg="#b35c00", font=(FONT, 9, "bold"), anchor="w",
                             justify="left")
        self.warn.pack(fill="x")
        self.sides = tk.Frame(self, bg=BRT["card"])
        self.sides.pack(fill="x", pady=(6, 4))
        self.b_side = {}
        for key, text in (("top", "Сверху"), ("bottom", "Снизу")):
            b = ttk.Button(self.sides, text=text, width=9, command=lambda k=key: self.set_side(k))
            b.pack(side="left", padx=(0, 6))
            self.b_side[key] = b
        self.canvas = tk.Canvas(self, bg=BRT["card"], highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self.redraw())
        self.note = tk.Label(self, bg=BRT["card"], fg=BRT["muted"], font=(FONT, 9), anchor="w", justify="left")
        self.note.pack(fill="x", pady=(6, 0))
        self.note.bind("<Configure>", lambda e: self.note.configure(wraplength=max(e.width - 4, 100)))
        self.warn.bind("<Configure>", lambda e: self.warn.configure(wraplength=max(e.width - 4, 100)))
        self.btns = tk.Frame(self, bg=BRT["card"])
        self.btns.pack(fill="x", pady=(10, 0))
        ttk.Button(self.btns, text="Открыть в браузере", style="Blue.TButton", command=on_open).pack(side="left")
        ttk.Button(self.btns, text="Открыть папку", command=on_folder).pack(side="left", padx=6)

    def show(self, board, info=None, text="", warn=""):
        """board — имя платы или None; info — assembly.read_summary или None (тогда text — почему нет)."""
        self.info = info
        self.title.configure(text=board or "")
        self.warn.configure(text=warn)
        if warn:                                 # пустая строка предупреждения не занимает места
            self.warn.pack(fill="x", after=self.title)
        else:
            self.warn.pack_forget()
        if not info:
            self.sides.pack_forget()
            self.btns.pack_forget()
            self.note.configure(text="")
        else:
            self.sides.pack(fill="x", pady=(6, 4), before=self.canvas)
            self.btns.pack(fill="x", pady=(10, 0), after=self.note)
            nm = info["no_model"]
            if not info["models"]:
                note = "В файле нет картинок компонентов: Altium не выгрузил STEP."
            elif nm:
                note = "Нет 3D-модели (%d): %s" % (len(nm), ", ".join(nm[:30]) + (" …" if len(nm) > 30 else ""))
            else:
                note = "3D-модели есть у всех компонентов."
            self.note.configure(text=note)
        self.empty_text = text if not info else ""
        if not board:
            self.empty_text = "Выберите плату в списке"
        self.set_side(self.side)

    def set_side(self, side):
        self.side = side
        for k, b in self.b_side.items():
            b.configure(style="Blue.TButton" if k == side else "TButton")
        self.redraw()

    def redraw(self):
        from PIL import Image, ImageTk
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 50 or h < 50:
            return
        if not self.info:
            c.create_text(w / 2, h / 2, text=self.empty_text, fill=BRT["muted"], font=(FONT, 10),
                          justify="center", width=w - 20)
            return
        img = self.info[self.side]
        k = min(w / img.width, h / img.height)
        size = (max(1, int(img.width * k)), max(1, int(img.height * k)))
        bg = Image.new("RGBA", size, BRT["card"])
        bg.alpha_composite(img.resize(size, Image.LANCZOS))
        self._photo = ImageTk.PhotoImage(bg.convert("RGB"), master=c)   # ссылку держим, иначе Tk её выгрузит
        c.create_image(w / 2, h / 2, image=self._photo)


class StackView(tk.Canvas):
    """Предпросмотр стека слоёв выбранной платы: слои сверху вниз с подписями толщин.

    Тонкие слои (медь, маска) в реальном масштабе были бы не видны, поэтому высота слоя =
    минимум + доля от реальной толщины. Подпись «не в масштабе» внизу об этом говорит."""

    MIN_H = {"mask": 12, "copper": 12, "dielectric": 22}

    def __init__(self, parent, thickness_bad, **kw):
        super().__init__(parent, bg=BRT["card"], highlightthickness=0, bd=0, **kw)
        self.thickness_bad = thickness_bad       # функция мм -> True, если вне допуска
        self.board, self.info = None, None
        self.bind("<Configure>", lambda e: self.redraw())

    def show(self, board, info):
        """board — имя платы; info — результат altium_export.pcb_stack или None."""
        self.board, self.info = board, info
        self.redraw()

    def redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 50 or h < 50:
            return
        muted = BRT["muted"]
        if not self.board:
            self.create_text(w / 2, h / 2, text="Выберите плату в списке,\nчтобы увидеть стек слоёв",
                             fill=muted, font=(FONT, 10), justify="center")
            return
        info = self.info or {}
        self.create_text(0, 2, text=self.board, anchor="nw", fill=BRT["text"], font=(FONT, 11, "bold"))
        if "error" in info or "layers" not in info:
            self.create_text(0, 30, anchor="nw", width=w, fill=muted, font=(FONT, 9),
                             text="Стек слоёв не прочитан: %s.\nТолщину покажет выгрузка."
                                  % info.get("error", "нет данных"))
            return

        total = info["total_mm"]
        bad = self.thickness_bad(total)
        self.create_text(0, 26, anchor="nw", text="%.2f мм" % total, font=(FONT, 18, "bold"),
                         fill=BRT["red"] if bad else BRT["green"])
        self.create_text(0, 60, anchor="nw", fill=muted, font=(FONT, 9),
                         text="слоёв меди: %d · без маски %.2f мм" % (info["copper_layers"], info["core_mm"]))
        if bad:
            self.create_text(w, 34, anchor="ne", fill=BRT["red"], font=(FONT, 9, "bold"),
                             text="вне допуска —\nпроверьте стек в Altium", justify="right")

        layers = info["layers"]
        top, bottom = 86, h - 22
        avail = bottom - top
        mins = [self.MIN_H[l["kind"]] for l in layers]
        if avail < sum(mins):                    # окно слишком низкое — сжимаем всё поровну
            mins = [m * avail / sum(mins) for m in mins]
        k = (avail - sum(mins)) / (sum(l["mm"] for l in layers) or 1)
        heights = [m + l["mm"] * k for m, l in zip(mins, layers)]

        x_dim, x0, x1 = 14, 34, 34 + min(90, w * 0.25)
        y = top
        centers = []
        for l, hh in zip(layers, heights):
            self.create_rectangle(x0, y, x1, y + hh, fill=LAYER_COLORS[l["kind"]], outline="white")
            centers.append(y + hh / 2)
            y += hh

        # размерная линия общей толщины слева (только прямые линии — Tk не сглаживает наклонные)
        self.create_line(x_dim, top, x_dim, bottom, fill=BRT["blue_dark"])
        for yy in (top, bottom):
            self.create_line(x_dim - 5, yy, x0 - 2, yy, fill=BRT["blue_dark"])
        self.create_text(x_dim - 7, (top + bottom) / 2, text="%.2f" % total, angle=90,
                         fill=BRT["blue_dark"], font=(FONT, 8, "bold"))

        # подписи справа: раздвигаем, чтобы не налезали, и тянем выноски к слоям
        gap = 16
        ys = []
        for cy in centers:
            ys.append(max(cy, ys[-1] + gap) if ys else cy)
        over = ys[-1] - (bottom - 6) if ys else 0
        if over > 0:                             # уехали вниз — сдвигаем вверх, сохраняя шаг
            ys = [yy - over for yy in ys]
            for i in range(len(ys) - 2, -1, -1):
                ys[i] = min(ys[i], ys[i + 1] - gap)
        x_lbl = x1 + 26
        for l, cy, ly in zip(layers, centers, ys):
            # выноска ступенькой: горизонталь — вертикаль — горизонталь, без наклонных отрезков
            xm = x1 + 13
            self.create_line(x1 + 2, cy, xm, cy, xm, ly, x_lbl - 4, ly, fill="#AAB7C4")
            t = "%.3f мм" % l["mm"]
            if l["material"] and l["kind"] != "copper":
                t += " · " + l["material"]
            self.create_text(x_lbl, ly, anchor="w", font=(FONT, 9), fill=BRT["text"],
                             text="%s  " % l["name"])
            self.create_text(w, ly, anchor="e", font=(FONT, 9), fill=muted, text=t)
        self.create_text(0, h - 4, anchor="sw", fill=muted, font=(FONT, 8),
                         text="схема не в масштабе: тонкие слои увеличены")
