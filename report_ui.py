# -*- coding: utf-8 -*-
"""
Раздел «Отчёты» (v2.3, доработан в v2.4): конструктор отчёта или ревью в окне программы.

Слева — дерево: титульный лист, разделы, подразделы (замечания) (номера 1.1, 1.2… считаются сами);
порядок — стрелками или перетаскиванием мышью.
В середине — свойства выбранного: поля обложки, раздел (название, «Итог»), подраздел (заголовок,
категория, блоки: текст в Markdown, рисунок, сравнение «как сделано → как должно быть», плашка).
Блоки тоже перетаскиваются за заголовок. Выделили слова в тексте — рядом панель оформления (FormatBar).
Справа по кнопке «Предпросмотр» — примерный вид документа (report_view.py).
Картинки: «Файл…», Ctrl+V (скриншот из буфера) или перетаскивание файла из проводника.
Сборка Word/PDF — report.py; кнопка «Создать отчёт» — общая кнопка внизу окна (app.start).
"""

import ctypes
import io
import os
import re
import threading
import traceback
import tkinter as tk
from ctypes import wintypes
from tkinter import filedialog, messagebox, simpledialog, ttk

import report
import report_md
import report_view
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
               "note": "Плашка"}
# справка «?» у «Текста» и «Плашки»: как написать -> что получится
MD_ROWS = [
    ("**слово**", "жирный", {"b": True}),
    ("*слово*", "курсив", {"i": True}),
    ("<u>слово</u>", "подчёркнутый", {"u": True}),
    ("~~слово~~", "зачёркнутый", {"s": True}),
    ("==слово==", "выделенный маркером", {"mark": True}),
    ("`R12`", "код, обозначение, имя файла", {"code": True}),
    ("[текст](https://…)", "ссылка: в документе щёлкается и открывает сайт, файл или папку", {"link": True}),
    ("# Заголовок", "крупный заголовок внутри подраздела (## и ### — помельче)", {"h": True}),
    ("- пункт", "пункт списка с точкой; два пробела в начале — вложенный пункт", {}),
    ("1. пункт", "нумерованный список (номера идут подряд сами)", {}),
    ("- [ ] дело", "пункт с пустым флажком (- [x] — с отмеченным)", {}),
    ("> текст", "цитата, например из регламента: серым курсивом с полосой слева", {"quote": True}),
    ("---", "горизонтальная линия-разделитель", {}),
    ("\\*", "просто звёздочка, без оформления (так же \\_ \\# \\`)", {}),
]
MD_HELP_TOP = ("Текст можно оформлять, как в Obsidian (это называется Markdown): вокруг слов ставятся значки. "
               "Писать их руками не обязательно — выделите слова мышью, и рядом появится панель с кнопками.")
MD_HELP_BOTTOM = ("Каждая новая строка — новый абзац. В строке, где стоит курсор, значки видны, чтобы их можно было "
                  "поправить; в остальных строках они прячутся и текст сразу показан оформленным. В документ Word "
                  "попадает уже оформленный текст, без значков.")
IMAGE_FILES = [("Картинки", "*.png *.jpg *.jpeg *.bmp *.gif *.webp"), ("Все файлы", "*.*")]
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")

# ---- тексты подсказок «?» (простыми словами) ----
CONTENT_HELP = [
    ("Текст", "Обычные абзацы: каждая новая строка — новый абзац. Можно оформлять как в Obsidian (Markdown): "
              "**жирный**, *курсив*, <u>подчёркнутый</u>, ~~зачёркнутый~~, `код`, [текст ссылки](адрес), "
              "заголовки # / ## / ###, списки «- пункт» и «1. пункт», цитата «> текст». Проще всего выделить "
              "слова мышью — появится панель с кнопками."),
    ("Рисунок", "Скриншот или фото по центру страницы, под ним подпись «Рисунок N — …». Номер ставится сам, "
                "размер выбирается в списке «Размер в документе» (там же видно, сколько сантиметров он займёт)."),
    ("Сравнение", "Две картинки со стрелкой: слева как сделано сейчас, справа как надо. Удобно, чтобы показать "
                  "ошибку и правильный вариант. Несколько сравнений подряд складываются в одну таблицу."),
    ("Плашка", "Цветная полоса с коротким выводом: синяя «Итог», зелёная «Одобряю», оранжевая «Важно», "
               "красная «Критично». Подпись можно поменять, текст оформляется так же, как в «Тексте»."),
    ("Порядок", "В отчёте всё идёт в том же порядке, что здесь. Блок можно перетащить мышью за его заголовок "
                "или двигать стрелками ↑ ↓."),
]

SIZE_HELP = ("Сколько места займёт рисунок на странице A4. Ширина текста на странице — 17 см (поля по 2 см). "
             "Высота считается по пропорциям картинки, но не больше 20 см.")
SIZE_AUTO_HELP = ("«Как на экране» — картинка в своём настоящем размере (как на мониторе при 100 %), но не шире "
                  "17 см. Маленький скриншот кнопки останется маленьким, большой скриншот окна ужмётся до ширины "
                  "страницы.")

MIC_HELP = ("Надиктовать текст. Щёлкните — откроется голосовой ввод Windows (то же, что Win+H), текст появится там, "
            "где стоит курсор. Ещё щелчок — остановить. Убрать окошко ввода — крестик в его углу или Esc.\n\n"
            "Язык речи — это язык ввода Windows: для русского включите русскую раскладку. Нужен интернет: речь "
            "распознаёт Microsoft. Термины и номера компонентов после диктовки проверяйте.")
PREVIEW_HELP = ("Документ по листам A4: видно, что на какой лист попадёт и сколько места останется. У подписи "
                "рисунка оранжевым — его размер в сантиметрах (в сам документ эта надпись не попадает). Обновляется "
                "сам, пока вы набираете. Ширину меняйте перегородкой слева: листы подстроятся.\n\n"
                "Переносы считает программа по правилам Word. В редких случаях Word может перенести строку "
                "или рисунок иначе; точный вид — «Создать отчёт» с галочкой PDF.")
TITLE_HELP = ("Каждая строка — отдельная строка крупного названия на обложке. В нижнем колонтитуле название "
              "идёт одной строкой.")
FIELDS_HELP = ("Подпись слева можно менять: «Автор ревью», «Кому», «Исполнитель проекта»… Строки с пустым "
               "значением на обложку не попадают. «Отдел» идёт ещё и в верхний колонтитул каждого листа.")
SUMMARY_HELP = [("report_opt_summary", "Сводка\nОтдельный лист сразу после обложки. Сверху цветные плашки: сколько "
                 "замечаний каждой категории. Ниже таблица всех подразделов с номером, разделом и категорией — "
                 "видно всё ревью на одном листе. Собирается сама, заполнять ничего не нужно.")]
CHECKLIST_HELP = [("report_opt_checklist", "Что исправить\nПоследний раздел отчёта, с нового листа: список для "
                   "исполнителя. Попадают подразделы с категориями «Критично», «Важно», «Вопрос» и «Рекомендация», "
                   "самое срочное сверху. Флажки нажимаются прямо в Word — исполнитель отмечает сделанное.")]
RECHECK_HELP = [("report_opt_recheck", "Повторное ревью\nСтрока под чек-листом с местами для даты и ФИО. Её "
                 "заполняют вручную в Word, когда исправления проверены. Без чек-листа строки нет.")]


def on_screen(geometry):
    """Окно с такой геометрией («720x900+1950+40») видно хотя бы на одном из подключённых экранов."""
    m = re.match(r"^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$", geometry or "")
    if not m:
        return False
    w, _, x, y = (int(v) for v in m.groups())
    # точка на заголовке окна: за неё окно можно взять мышью; 0 — «не искать ближайший экран»
    return bool(ctypes.windll.user32.MonitorFromPoint(wintypes.POINT(x + w // 2, y + 15), 0))


def content_help(box):
    """Подсказка «?» у «Содержание»: картинка-пример и описание блоков с линиями между ними."""
    if ui_style.image("report_preview"):
        tk.Label(box, image=ui_style.image("report_preview"), bg="#FFFFFF", bd=1, relief="solid").pack(anchor="w")
    tk.Label(box, text="Так каждый вид содержания выглядит в готовом отчёте", bg="#FFFFFF", fg=BRT["text"],
             font=(FONT, 9, "bold"), anchor="w").pack(fill="x", pady=(6, 2))
    width = ui_style.image("report_preview").width() if ui_style.image("report_preview") else 620
    for n, (name, text) in enumerate(CONTENT_HELP):
        if n:
            tk.Frame(box, height=1, bg=BRT["line"]).pack(fill="x", pady=4)
        row = tk.Frame(box, bg="#FFFFFF")
        row.pack(fill="x")
        tk.Label(row, text=name, bg="#FFFFFF", fg=BRT["blue_dark"], font=(FONT, 9, "bold"), width=11,
                 anchor="nw").pack(side="left", anchor="n")
        tk.Label(row, text=text, bg="#FFFFFF", fg=BRT["text"], font=(FONT, 9), justify="left", anchor="w",
                 wraplength=width - 100).pack(side="left", fill="x")


def size_legend(box):
    """Подсказка «?» у «Размер в документе»: мини-страницы A4 с рисунком каждого размера."""
    tk.Label(box, text=SIZE_HELP, justify="left", anchor="w", wraplength=560, bg="#FFFFFF", fg=BRT["text"],
             font=(FONT, 9)).pack(fill="x", pady=(0, 6))
    k = 5.2                                              # пикселей на сантиметр на схеме
    pw, ph, m = 21 * k, 29.7 * k, 2 * k
    cv = tk.Canvas(box, bg="#FFFFFF", highlightthickness=0, width=4 * (pw + 22), height=ph + 44)
    cv.pack(anchor="w")
    for n, (key, name, frac) in enumerate(report.SIZES[1:]):
        x0 = 4 + n * (pw + 22)
        cv.create_rectangle(x0, 2, x0 + pw, 2 + ph, outline="#B8C4D0", fill="#FFFFFF")
        for line in range(3):                            # строки текста над рисунком
            y = 2 + m + 4 + line * 6
            cv.create_line(x0 + m, y, x0 + pw - m - (18 if line == 2 else 0), y, fill="#D5DCE4", width=2)
        w_cm = report.TEXT_W_CM * frac
        h_cm = w_cm * 0.6                                # пример: скриншот 5:3
        iw, ih = w_cm * k, h_cm * k
        ix, iy = x0 + pw / 2 - iw / 2, 2 + m + 26
        cv.create_rectangle(ix, iy, ix + iw, iy + ih, fill="#8CC0EA", outline="#4091D0")
        cv.create_text(x0 + pw / 2, 2 + ph + 12, text=name, font=(FONT, 9, "bold"), fill=BRT["text"])
        cv.create_text(x0 + pw / 2, 2 + ph + 30, text="≈ %s × %s см" % (fmt_cm(w_cm), fmt_cm(h_cm)),
                       font=(FONT, 8), fill=BRT["muted"])
    tk.Label(box, text=SIZE_AUTO_HELP, justify="left", anchor="w", wraplength=560, bg="#FFFFFF", fg=BRT["text"],
             font=(FONT, 9)).pack(fill="x", pady=(8, 0))
    tk.Label(box, text="Пример на схеме — скриншот с пропорциями 5:3. Для вашей картинки точный размер написан "
                       "под списком.", justify="left", anchor="w", wraplength=560, bg="#FFFFFF",
             fg=BRT["muted"], font=(FONT, 8)).pack(fill="x", pady=(4, 0))


def md_help(box):
    """Подсказка «?» у «Текста» и «Плашки»: таблица «как написать — что получится»."""
    tk.Label(box, text=MD_HELP_TOP, justify="left", anchor="w", wraplength=560, bg="#FFFFFF", fg=BRT["text"],
             font=(FONT, 9)).pack(fill="x", pady=(0, 6))
    grid = tk.Frame(box, bg="#FFFFFF")
    grid.pack(fill="x")
    for col, head in enumerate(("Как написать", "Что получится")):
        tk.Label(grid, text=head, bg="#FFFFFF", fg=BRT["blue_dark"], font=(FONT, 9, "bold"), anchor="w").grid(
            row=0, column=col, sticky="w", padx=(0, 18), pady=(0, 2))
    for n, (src, what, f) in enumerate(MD_ROWS, 1):
        if n > 1:
            tk.Frame(grid, height=1, bg=BRT["line"]).grid(row=2 * n - 1, column=0, columnspan=2, sticky="ew")
        tk.Label(grid, text=src, bg="#F3F6F9", fg=BRT["text"], font=("Consolas", 9), anchor="w", padx=4).grid(
            row=2 * n, column=0, sticky="w", padx=(0, 18), pady=2)
        style = ("bold " if f.get("b") or f.get("h") else "") + ("italic " if f.get("i") or f.get("quote") else "") + \
            ("underline " if f.get("u") or f.get("link") else "") + ("overstrike" if f.get("s") else "")
        font = ("Consolas" if f.get("code") else FONT, 11 if f.get("h") else 9, style.strip() or "normal")
        tk.Label(grid, text=what, font=font, anchor="w", justify="left", wraplength=360,
                 bg="#FFFF00" if f.get("mark") else "#EEF1F4" if f.get("code") else "#FFFFFF",
                 fg=BRT["blue"] if f.get("link") else BRT["blue_dark"] if f.get("h") else
                 BRT["muted"] if f.get("quote") else BRT["text"]).grid(row=2 * n, column=1, sticky="w", pady=2)
    tk.Label(box, text=MD_HELP_BOTTOM, justify="left", anchor="w", wraplength=560, bg="#FFFFFF", fg=BRT["text"],
             font=(FONT, 9)).pack(fill="x", pady=(8, 0))


class LiveMD:
    """Живая разметка в поле ввода, как в Obsidian: текст сразу показан оформленным, значки Markdown
    спрятаны (тег с elide — в самом тексте они остаются и сохраняются в черновик). В строке с курсором
    (и в выделенных строках) значки видны серым, чтобы их можно было поправить."""

    def __init__(self, t):
        self.t = t
        self.job = None
        self.fonts = set()
        t.tag_configure("md_hide", elide=True)
        t.tag_configure("md_mark", foreground="#A3AFBD")
        t.tag_configure("md_u", underline=True)
        t.tag_configure("md_s", overstrike=True)
        t.tag_configure("md_hl", background="#FFF2A8")
        t.tag_configure("md_code", background="#EEF1F4")
        t.tag_configure("md_link", foreground=BRT["blue"], underline=True)
        t.tag_configure("md_bullet", foreground=BRT["orange_dark"])
        t.tag_configure("md_hr", foreground="#A3AFBD", overstrike=True)
        t.tag_configure("md_quote", foreground=BRT["muted"], lmargin1=4, lmargin2=4, lmargincolor="#8CC0EA")
        for ev in ("<KeyRelease>", "<ButtonRelease-1>", "<FocusIn>", "<FocusOut>", "<B1-Motion>"):
            t.bind(ev, lambda e: self.schedule(), add="+")
        self.refresh()

    def schedule(self):
        if self.job is None:
            self.job = self.t.after_idle(self.refresh)

    def active_lines(self):
        t = self.t
        try:
            if t.focus_get() is not t:
                return set()
        except (KeyError, tk.TclError):
            return set()
        lines = {int(t.index("insert").split(".")[0])}
        if t.tag_ranges("sel"):
            a = int(t.index("sel.first").split(".")[0])
            b = int(t.index("sel.last").split(".")[0])
            lines.update(range(a, b + 1))
        return lines

    def font_tag(self, b, i, code, h):
        name = "md_f%d%d%d%d" % (b, i, code, h)
        if name not in self.fonts:
            size = {0: 10, 1: 14, 2: 12, 3: 11}[h]
            style = ("bold " if b or h else "") + ("italic" if i else "")
            self.t.tag_configure(name, font=("Consolas" if code else FONT, size - (1 if code else 0),
                                             style.strip() or "normal"),
                                 foreground=BRT["blue_dark"] if h and h < 3 else "")
            self.fonts.add(name)
        return name

    def refresh(self):
        self.job = None
        t = self.t
        if not t.winfo_exists():
            return
        for tag in t.tag_names():
            if tag.startswith("md_"):
                t.tag_remove(tag, "1.0", "end")
        active = self.active_lines()
        last = int(t.index("end-1c").split(".")[0])
        for n in range(1, last + 1):
            line = t.get("%d.0" % n, "%d.end" % n)
            if not line.strip():
                continue
            kind, styles, marks = report_md.line_spans(line)
            h = int(kind[1]) if kind in ("h1", "h2", "h3") else 0
            # стиль каждого символа -> отрезки с одинаковым шрифтом
            flags = [set() for _ in line]
            for a, b, st in styles:
                for k in range(a, min(b, len(line))):
                    flags[k].add(st)
            k = 0
            while k < len(line):
                f = flags[k]
                j = k
                while j < len(line) and flags[j] == f:
                    j += 1
                idx_a, idx_b = "%d.%d" % (n, k), "%d.%d" % (n, j)
                t.tag_add(self.font_tag("b" in f, "i" in f, "code" in f, h), idx_a, idx_b)
                for st, tag in (("u", "md_u"), ("s", "md_s"), ("mark", "md_hl"), ("code", "md_code"),
                                ("link", "md_link"), ("bullet", "md_bullet"), ("num", "md_bullet"),
                                ("task", "md_bullet"), ("hr", "md_hr")):
                    if st in f:
                        t.tag_add(tag, idx_a, idx_b)
                k = j
            if kind == "quote":
                t.tag_add("md_quote", "%d.0" % n, "%d.end" % n)
            for a, b in marks:
                t.tag_add("md_mark" if n in active else "md_hide", "%d.%d" % (n, a), "%d.%d" % (n, b))
        t.tag_raise("md_hide")


def fmt_cm(v):
    return ("%.1f" % v).replace(".", ",")


def size_text(data, size):
    """«≈ 10,2 × 6,1 см — около четверти страницы» для подписи под списком размеров."""
    if not data:
        return "Размер появится, когда будет картинка"
    try:
        w, h = report.image_cm(data, size)
    except Exception:
        return ""
    part = h / report.TEXT_H_CM
    share = ("меньше пятой части страницы" if part < 0.2 else "около четверти страницы" if part < 0.3 else
             "около трети страницы" if part < 0.42 else "около половины страницы" if part < 0.6 else
             "больше половины страницы" if part < 0.85 else "почти вся страница")
    return "≈ %s × %s см — %s" % (fmt_cm(w), fmt_cm(h), share)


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


def press_win_h():
    """Нажать Win+H — окно голосового ввода Windows. Распознаёт Windows, программа только открывает окно."""
    key = ctypes.windll.user32.keybd_event
    for vk, flags in ((0x5B, 0), (0x48, 0), (0x48, 2), (0x5B, 2)):      # Win, H; 2 — отпустить
        key(vk, 0, flags, 0)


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
# панель оформления над выделенным текстом (как в Obsidian/Notion): кнопка оборачивает выделенное
# в разметку Markdown или снимает её, если она уже есть
# ---------------------------------------------------------------------------
INLINE_MARKS = {"bold": ("**", "**"), "italic": ("*", "*"), "underline": ("<u>", "</u>"),
                "strike": ("~~", "~~"), "code": ("`", "`")}


class FormatBar:
    BUTTONS = [("Ж", "bold", "Жирный  **текст**"), ("К", "italic", "Курсив  *текст*"),
               ("Ч", "underline", "Подчёркнутый  <u>текст</u>"), ("S", "strike", "Зачёркнутый  ~~текст~~"),
               ("код", "code", "Код или обозначение  `R12`"), ("ссылка", "link", "Ссылка  [текст](адрес)"),
               ("H", "heading", "Заголовок: ## → ### → обычный текст"), ("•", "bullet", "Список  - пункт"),
               ("1.", "number", "Нумерованный список  1. пункт")]

    def __init__(self, root):
        self.root = root
        self.win = None
        self.t = None
        self.tip = None

    def attach(self, t):
        t.bind("<ButtonRelease-1>", lambda e: self.root.after(10, self.update, t), add="+")
        t.bind("<KeyRelease>", lambda e: self.root.after(10, self.update, t), add="+")
        t.bind("<FocusOut>", lambda e: self.root.after(200, self.hide_if_lost), add="+")
        t.bind("<Escape>", lambda e: self.hide(), add="+")
        t.bind("<Destroy>", lambda e: self.hide() if self.t is t else None, add="+")

    def update(self, t):
        try:
            has_sel = bool(t.tag_ranges("sel")) and t.get("sel.first", "sel.last").strip()
        except tk.TclError:
            has_sel = False
        if has_sel:
            self.show(t)
        elif self.t is t:
            self.hide()

    def hide_if_lost(self):
        if self.t is None:
            return
        try:
            if self.root.focus_get() is not self.t:
                self.hide()
        except (KeyError, tk.TclError):
            self.hide()

    def hide(self):
        if self.win is not None:
            self.win.destroy()
        self.win, self.t = None, None
        self.hide_tip()

    def show(self, t):
        bb = t.bbox("sel.first")
        if not bb:
            return
        if self.win is None or self.t is not t:
            self.hide()
            self.t = t
            self.win = tk.Toplevel(t)
            self.win.wm_overrideredirect(True)
            self.win.attributes("-topmost", True)
            box = tk.Frame(self.win, bg=BRT["blue_dark"], padx=2, pady=2)
            box.pack()
            for text, act, tip in self.BUTTONS:
                font = (FONT, 10, "bold" if act == "bold" else "normal",
                        "italic" if act == "italic" else "roman")
                b = tk.Label(box, text=text, bg=BRT["blue_dark"], fg="white", font=font, padx=7, pady=2,
                             cursor="hand2")
                if act == "underline":
                    b.configure(font=(FONT, 10, "underline"))
                elif act == "strike":
                    b.configure(font=(FONT, 10, "overstrike"))
                b.pack(side="left")
                b.bind("<ButtonPress-1>", lambda e, a=act: self.apply(a))
                b.bind("<Enter>", lambda e, w=b, tx=tip: (w.configure(bg=BRT["blue"]), self.show_tip(w, tx)))
                b.bind("<Leave>", lambda e, w=b: (w.configure(bg=BRT["blue_dark"]), self.hide_tip()))
        self.win.update_idletasks()
        x = t.winfo_rootx() + bb[0]
        y = t.winfo_rooty() + bb[1] - self.win.winfo_reqheight() - 6
        if y < 0:
            y = t.winfo_rooty() + bb[1] + bb[3] + 6
        x = max(0, min(x, self.win.winfo_screenwidth() - self.win.winfo_reqwidth() - 4))
        self.win.wm_geometry("+%d+%d" % (x, y))

    def show_tip(self, w, text):
        self.hide_tip()
        self.tip = tk.Toplevel(w)
        self.tip.wm_overrideredirect(True)
        self.tip.attributes("-topmost", True)
        tk.Label(self.tip, text=text, bg="#FFFFFF", fg=BRT["text"], font=(FONT, 9), relief="solid", bd=1,
                 padx=6, pady=2).pack()
        self.tip.wm_geometry("+%d+%d" % (w.winfo_rootx(), w.winfo_rooty() + w.winfo_height() + 4))

    def hide_tip(self):
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None

    def apply(self, act):
        t = self.t
        if t is None or not t.tag_ranges("sel"):
            return
        a, b = t.index("sel.first"), t.index("sel.last")
        t.edit_separator()
        if act in INLINE_MARKS:
            a, b = self.wrap(t, a, b, *INLINE_MARKS[act], italic=act == "italic")
        elif act == "link":
            sel = t.get(a, b)
            url = simpledialog.askstring("Ссылка", "Адрес (сайт, файл, папка в облаке):", parent=t.winfo_toplevel(),
                                         initialvalue=sel if re.match(r"https?://", sel) else "https://")
            if not url or url.strip() in ("https://", "http://"):
                t.focus_set()
                return
            new = "[%s](%s)" % (sel, url.strip())
            t.delete(a, b)
            t.insert(a, new)
            b = t.index("%s+%dc" % (a, len(new)))
        else:
            a, b = self.lines(t, a, b, act)
        t.edit_separator()
        t.tag_remove("sel", "1.0", "end")
        t.tag_add("sel", a, b)
        t.focus_set()
        if hasattr(t, "live_md"):
            t.live_md.schedule()
        self.root.after(10, self.update, t)

    @staticmethod
    def wrap(t, a, b, op, cl, italic=False):
        """Обернуть выделенное в op…cl или снять разметку, если она уже есть (внутри или вокруг)."""
        sel = t.get(a, b)
        n_op, n_cl = len(op), len(cl)

        def stars(text, from_end):
            """Сколько звёздочек подряд с края (для курсива: 1 или 3 — курсив, 2 — это жирный)."""
            text = text[::-1] if from_end else text
            return len(text) - len(text.lstrip("*"))
        if italic:
            inner = stars(sel, False) in (1, 3) and stars(sel, True) in (1, 3) and len(sel.strip("*"))
            outer = stars(t.get("%s-3c" % a, a), True) in (1, 3) and stars(t.get(b, "%s+3c" % b), False) in (1, 3)
        else:
            inner = len(sel) > n_op + n_cl and sel.startswith(op) and sel.endswith(cl)
            outer = t.get("%s-%dc" % (a, n_op), a) == op and t.get(b, "%s+%dc" % (b, n_cl)) == cl
        if inner:                                   # выделено вместе с разметкой — снять
            new = sel[n_op:len(sel) - n_cl]
            t.delete(a, b)
            t.insert(a, new)
            return a, t.index("%s+%dc" % (a, len(new)))
        if outer:                                   # разметка вокруг выделения — снять
            t.delete(b, "%s+%dc" % (b, n_cl))
            t.delete("%s-%dc" % (a, n_op), a)
            a2 = t.index("%s-%dc" % (a, n_op))
            return a2, t.index("%s+%dc" % (a2, len(sel)))
        t.insert(b, cl)
        t.insert(a, op)
        a2 = t.index("%s+%dc" % (a, n_op))
        return a2, t.index("%s+%dc" % (a2, len(sel)))

    @staticmethod
    def lines(t, a, b, act):
        """Заголовок / список — для всех строк, задетых выделением."""
        la, lb = t.index("%s linestart" % a), t.index("%s lineend" % (b if not b.endswith(".0") or b == a
                                                                       else b + "-1c"))
        rows = t.get(la, lb).split("\n")
        if act == "heading":
            def cycle(row):
                if row.startswith("### "):
                    return row[4:]
                if row.startswith("## "):
                    return "### " + row[3:]
                if row.startswith("# "):
                    return "## " + row[2:]
                return "## " + row
            rows = [cycle(r) for r in rows]
        elif act == "bullet":
            if all(re.match(r"\s*[-*+] ", r) for r in rows if r.strip()):
                rows = [re.sub(r"^(\s*)[-*+] ", r"\1", r) for r in rows]
            else:
                rows = [re.sub(r"^(\s*)(?:\d+[.)] )?", r"\1- ", r) if r.strip() else r for r in rows]
        elif act == "number":
            if all(re.match(r"\s*\d+[.)] ", r) for r in rows if r.strip()):
                rows = [re.sub(r"^(\s*)\d+[.)] ", r"\1", r) for r in rows]
            else:
                n, out = 0, []
                for r in rows:
                    if r.strip():
                        n += 1
                        r = re.sub(r"^(\s*)(?:[-*+] |\d+[.)] )?", lambda m: "%s%d. " % (m.group(1), n), r)
                    out.append(r)
                rows = out
        new = "\n".join(rows)
        t.delete(la, lb)
        t.insert(la, new)
        return la, t.index("%s+%dc" % (la, len(new)))


# ---------------------------------------------------------------------------
class ReportEditor(ttk.Frame):
    def __init__(self, parent, app, last, help_icon, asset):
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
        self.block_frames = []               # рамки блоков открытого подраздела (для перетаскивания)
        self.drag = None                     # перетаскивание в дереве или блока: что и куда
        self.fmt = FormatBar(app)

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
        # перетаскивание разделов и подразделов мышью; оранжевая линия — куда упадёт
        self.tree.bind("<ButtonPress-1>", self.tree_press, add="+")
        self.tree.bind("<B1-Motion>", self.tree_motion, add="+")
        self.tree.bind("<ButtonRelease-1>", self.tree_release, add="+")
        self.tree_line = tk.Frame(tf, bg=BRT["orange"], height=3)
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
        self.btn_preview = ttk.Button(ie.head, style="Small.TButton", command=self.toggle_preview)
        self.btn_preview.pack(side="right")
        self.scroll = ui_style.ScrollArea(ie)
        self.scroll.pack(fill="both", expand=True)

        # ---- ещё правее (по кнопке): предпросмотр документа ----
        self.c_pv, ipv = ui_style.card(paned, "Предпросмотр", PREVIEW_HELP, help_icon)
        ttk.Button(ipv.head, text="В отдельное окно", style="Small.TButton",
                   command=self.detach_preview).pack(side="right")
        self.asset = asset
        self.pv_panel = report_view.PreviewPane(ipv, self, asset)
        self.pv_panel.pack(fill="both", expand=True)
        self.preview = self.pv_panel         # тот, что сейчас показан: в панели или в отдельном окне
        self.pv_window = None                # отдельное окно предпросмотра (Toplevel)
        self.pv_apart = bool(last.get("report_preview_apart", False))   # где показывать: окно или панель
        self.pv_geometry = last.get("report_preview_geometry", "")
        # перегородку у предпросмотра двигает программа: панель едет поверх редактора, а поля редактора
        # перестраиваются один раз, когда кнопку мыши отпустили (иначе рывки: ~50 мс на кадр)
        self.pv_drag = None
        paned.bind("<ButtonPress-1>", self.sash_press)
        paned.bind("<B1-Motion>", self.sash_motion)
        paned.bind("<ButtonRelease-1>", self.sash_release)
        self.pv_width = int(last.get("report_preview_w", 620))
        self.pv_on = False
        self.pv_stop = None                  # остановить идущую анимацию открытия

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
        self.pv_wait = bool(last.get("report_preview", False))
        if not self.pv_apart:
            self.toggle_preview(self.pv_wait, smooth=False)
            self.pv_wait = False
        else:                                # отдельное окно — когда раздел «Отчёты» впервые откроют
            self.bind("<Map>", self.first_show, add="+")

    # ---------- состояние ----------
    def touch(self):
        if not self.dirty:
            self.dirty = True
            self.show_file()
        self.preview.schedule()

    def toggle_preview(self, show=None, smooth=True):
        """Показать или убрать предпросмотр — в панели справа или в отдельном окне (где был в прошлый раз).
        Панель плавно выезжает поверх редактора, уже с готовым листом внутри; в ряд с остальными она
        встаёт один раз, в конце — поэтому без рывков."""
        show = not self.pv_on if show is None else show
        if show == self.pv_on:
            return
        self.pv_on = show
        self.btn_preview.configure(text="Скрыть предпросмотр" if show else "Предпросмотр")
        if self.pv_apart:
            self.open_window() if show else self.close_window()
            return
        p, pv = self.paned, self.pv_panel
        if self.pv_stop:
            self.pv_stop()
            self.pv_stop = None
        if not (smooth and self.winfo_viewable()):
            if show:
                p.add(self.c_pv, minsize=320, width=self.pv_width, stretch="always")
                self.after(60, lambda: (pv.render(), pv.goto(self.sel)))
            elif self.pv_docked():
                p.forget(self.c_pv)
            else:
                self.c_pv.place_forget()
            return
        total = p.winfo_width()
        fresh = False
        if self.pv_docked():
            self.pv_width = w = self.c_pv.winfo_width()
            here = 0
            self.pv_float(w)
        elif self.c_pv.winfo_manager() == "place":      # прошлая анимация прервана на полпути
            w = self.c_pv.winfo_width()
            here = self.c_pv.winfo_x() - (total - w)
        else:
            fresh = True
            here = w = max(320, min(self.pv_width, self.pv_room()))
            self.pv_float(w, w)
        if fresh and show:
            self.update_idletasks()              # панель получила размер — лист нарисовать до показа
            pv.render()
            pv.goto(self.sel)
        end = 0 if show else w

        def step(k):
            self.c_pv.place_configure(x=round(total - w + here + (end - here) * k))

        def done():
            self.pv_stop = None
            if show:
                self.pv_dock(w)
            else:
                self.c_pv.place_forget()
        self.pv_stop = ui_style.animate(self, 240, step, done)

    def pv_docked(self):
        """Панель предпросмотра стоит в ряду с остальными (не едет и не скрыта)."""
        return str(self.c_pv) in [str(x) for x in self.paned.panes()]

    def pv_room(self):
        """Наибольшая ширина предпросмотра: редактору остаётся его минимум (420) и две перегородки по 12."""
        return max(320, self.paned.winfo_width() - self.paned.sash_coord(0)[0] - 2 * 12 - 420)

    def pv_float(self, w, dx=0):
        """Панель поверх редактора у правого края, сдвинута вправо на dx."""
        if self.pv_docked():
            self.paned.forget(self.c_pv)
        self.c_pv.place(in_=self.paned, x=self.paned.winfo_width() - w + dx, y=0, width=w, relheight=1)
        self.c_pv.lift()

    def pv_dock(self, w):
        self.c_pv.place_forget()
        self.paned.add(self.c_pv, minsize=320, width=w, stretch="always")

    # ---------- перегородка между редактором и предпросмотром ----------
    def sash_press(self, e):
        part = self.paned.identify(e.x, e.y)
        if not part or part[0] != 1 or self.pv_stop:
            return None                          # перегородка у дерева — обычная, tk
        w = self.c_pv.winfo_width()
        self.pv_drag = (e.x_root, w)
        self.pv_float(w)
        return "break"

    def sash_motion(self, e):
        if not self.pv_drag:
            return None
        x0, w0 = self.pv_drag
        w = max(320, min(w0 + x0 - e.x_root, self.pv_room()))
        self.c_pv.place_configure(x=self.paned.winfo_width() - w, width=w)
        return "break"

    def sash_release(self, _e):
        if not self.pv_drag:
            return None
        self.pv_drag = None
        self.pv_dock(self.c_pv.winfo_width())
        return "break"

    # ---------- предпросмотр в отдельном окне ----------
    def first_show(self, _e=None):
        if self.pv_wait:
            self.pv_wait = False
            self.after(100, lambda: self.toggle_preview(True))

    def detach_preview(self):
        """«В отдельное окно»: предпросмотр уходит из панели в своё окно (например, на второй экран)."""
        self.toggle_preview(False, smooth=False)
        self.pv_apart = True
        self.toggle_preview(True)

    def attach_preview(self):
        """«Вернуть в программу»: из отдельного окна обратно в панель."""
        self.toggle_preview(False)
        self.pv_apart = False
        self.toggle_preview(True)

    def open_window(self):
        top = self.winfo_toplevel()
        win = tk.Toplevel(top, bg=BRT["bg"])
        win.withdraw()
        win.title("Предпросмотр отчёта")
        win.minsize(320, 360)
        card, box = ui_style.card(win, "Предпросмотр", PREVIEW_HELP, self.help_icon)
        card.pack(fill="both", expand=True, padx=8, pady=8)
        ttk.Button(box.head, text="Вернуть в программу", style="Small.TButton",
                   command=self.attach_preview).pack(side="right")
        self.preview = report_view.PreviewPane(box, self, self.asset)
        self.preview.pack(fill="both", expand=True)
        if on_screen(self.pv_geometry):
            win.geometry(self.pv_geometry)
        else:                                    # первый раз (или тот экран отключён) — рядом с программой
            h = min(1000, win.winfo_screenheight() - 120)
            win.geometry("%dx%d+%d+%d" % (720, h, top.winfo_rootx() + 80, max(0, top.winfo_rooty() + 20)))
        win.protocol("WM_DELETE_WINDOW", lambda: self.toggle_preview(False))
        self.pv_window = win
        win.deiconify()
        win.update_idletasks()
        self.preview.render()
        self.preview.goto(self.sel)
        # пока окно свёрнуто, лист не рисуется — догнать правки, когда его развернут
        self.preview.bind("<Map>", lambda e: self.preview.schedule(30))

    def window_geometry(self):
        """Размер и место отдельного окна; у развёрнутого на весь экран — его обычные."""
        if self.pv_window.state() != "normal":
            self.pv_window.state("normal")
            self.pv_window.update_idletasks()
        return self.pv_window.geometry()

    def close_window(self):
        self.pv_geometry = self.window_geometry()
        self.preview = self.pv_panel
        self.pv_window.destroy()
        self.pv_window = None

    def show_file(self):
        name = os.path.basename(self.path) if self.path else "новый отчёт (не сохранён)"
        self.lbl_file.configure(text="Черновик: " + name + (" — есть несохранённые изменения" if self.dirty else ""))

    def settings(self):
        """Для last.json при закрытии программы."""
        if self.pv_window:
            self.pv_geometry = self.window_geometry()
        elif self.pv_on and self.pv_docked() and self.c_pv.winfo_width() > 1:
            self.pv_width = self.c_pv.winfo_width()
        return {"report_path": self.path, "report_pdf": self.v_pdf.get(), "report_open": self.v_open.get(),
                "report_dir": self.report_dir, "report_preview": self.pv_on or self.pv_wait, "report_preview_w": self.pv_width,
                "report_preview_apart": self.pv_apart, "report_preview_geometry": self.pv_geometry}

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
        self.preview.schedule(50)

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
        self.preview.schedule(50)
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
        self.preview.goto(sel)

    def on_tree(self, _e=None):
        s = self.tree.selection()
        if not s:
            return
        parts = s[0].split("_")
        sel = (parts[0],) + tuple(int(x) for x in parts[1:])
        if sel != self.sel:
            self.sel = sel
            self.build_editor()
            self.preview.goto(sel)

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

    # ---------- перетаскивание в дереве ----------
    @staticmethod
    def parse_iid(iid):
        parts = iid.split("_")
        return (parts[0],) + tuple(int(x) for x in parts[1:])

    def tree_press(self, e):
        row = self.tree.identify_row(e.y)
        self.drag = {"where": "tree", "src": self.parse_iid(row), "y": e.y, "on": False} \
            if row and row != "cover" else None

    def row_box(self, iid):
        bb = self.tree.bbox(iid)
        return (bb[1], bb[1] + bb[3]) if bb else None

    def tree_target(self, y):
        """Куда упадёт перетаскиваемое: (номер раздела или (раздел, место), y линии) или None."""
        src = self.drag["src"]
        secs = self.rep["sections"]
        if src[0] == "sec":
            spans = []
            for si, sec in enumerate(secs):
                top = self.row_box(self.iid(("sec", si)))
                last = self.iid(("item", si, len(sec["items"]) - 1)) if sec["items"] else self.iid(("sec", si))
                bot = self.row_box(last) or top
                if top:
                    spans.append((si, top[0], bot[1]))
            for si, top, bot in spans:
                if y < (top + bot) / 2:
                    return si, top
            return (len(secs), spans[-1][2]) if spans else None
        row = self.tree.identify_row(y)
        if not row:                                       # ниже всех строк — в конец последнего раздела
            if not secs:
                return None
            sj = len(secs) - 1
            last = self.iid(("item", sj, len(secs[sj]["items"]) - 1)) if secs[sj]["items"] else self.iid(("sec", sj))
            box = self.row_box(last)
            return ((sj, len(secs[sj]["items"])), box[1]) if box else None
        t = self.parse_iid(row)
        box = self.row_box(row)
        if t[0] == "cover":
            return ((0, 0), box[1]) if secs else None
        if t[0] == "sec":
            return (t[1], 0), box[1]
        before = y < (box[0] + box[1]) / 2
        return (t[1], t[2] if before else t[2] + 1), box[0] if before else box[1]

    def tree_motion(self, e):
        d = self.drag
        if not d or d["where"] != "tree":
            return
        if not d["on"]:
            if abs(e.y - d["y"]) < 6:
                return
            d["on"] = True
            self.tree.configure(cursor="sb_v_double_arrow")
        tg = self.tree_target(e.y)
        d["target"] = tg
        if tg is None:
            self.tree_line.place_forget()
        else:
            self.tree_line.place(in_=self.tree, x=0, y=max(0, tg[1] - 1), relwidth=1, height=3)

    def tree_release(self, e):
        d, self.drag = self.drag, None
        if not d or d["where"] != "tree" or not d["on"]:
            return
        self.tree.configure(cursor="")
        self.tree_line.place_forget()
        tg = d.get("target")
        if tg is None:
            return
        src, secs = d["src"], self.rep["sections"]
        if src[0] == "sec":
            to = tg[0]
            if to in (src[1], src[1] + 1):
                return
            sec = secs.pop(src[1])
            to -= 1 if to > src[1] else 0
            secs.insert(to, sec)
            new = ("sec", to)
        else:
            sj, pos = tg[0]
            si, ii = src[1], src[2]
            if sj == si and pos in (ii, ii + 1):
                return
            it = secs[si]["items"].pop(ii)
            if sj == si and pos > ii:
                pos -= 1
            secs[sj]["items"].insert(pos, it)
            new = ("item", sj, pos)
        self.touch()
        self.refresh_tree()
        self.select(new)

    # ---------- редактор: общие поля ----------
    def clear_editor(self, title):
        for w in self.scroll.body.winfo_children():
            w.destroy()
        self.thumbs = []
        self.slots = {}
        self.block_frames = []
        self.fmt.hide()
        self.ed_title.configure(text=title)
        body = self.scroll.body
        body.columnconfigure(1, weight=1)
        return body

    def row_label(self, parent, row, text):
        ttk.Label(parent, text=text, style="Card.TLabel").grid(row=row, column=0, sticky="nw", padx=(0, 10), pady=4)

    def mic(self, parent, field, bg=None, text=""):
        """Кнопка «микрофон» для поля field() (функция: кнопка бывает создана раньше поля)."""
        b = self.help_icon(parent, MIC_HELP, bg=bg)
        if ui_style.image("mic"):
            b.configure(image=ui_style.image("mic"), cursor="hand2", text=text, compound="left",
                        fg=BRT["blue"], font=(FONT, 9), padx=2)

        def click(_e):
            b.tooltip._hide()
            w = field()
            w.focus_set()
            w.see("insert") if isinstance(w, tk.Text) else w.xview("insert")
            # фокус должен дойти до поля раньше, чем Windows откроет ввод
            self.after(80, lambda: press_win_h() if self.focus_get() is w else None)
        b.bind("<ButtonRelease-1>", click)
        return b

    def entry_mic(self, parent, d, key, on_change=None, bg=None):
        """Строка ввода с микрофоном справа."""
        row = tk.Frame(parent, bg=bg or BRT["card"])
        row.columnconfigure(0, weight=1)
        e = self.entry(row, d, key, on_change=on_change)
        e.grid(row=0, column=0, sticky="ew")
        self.mic(row, lambda: e, bg=bg).grid(row=0, column=1, padx=(6, 0))
        return row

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

    def text(self, parent, d, key, height=4, md=False):
        t = tk.Text(parent, height=height, wrap="word", font=(FONT, 10), relief="flat", undo=True,
                    highlightthickness=1, highlightbackground=BRT["line"], highlightcolor=BRT["blue"],
                    padx=6, pady=4, bg=BRT["card"])
        t.insert("1.0", d.get(key, ""))
        t.edit_modified(False)
        t.edit_reset()                       # Ctrl+Z не должен стирать вставленный при открытии текст
        if md:
            self.fmt.attach(t)
            t.live_md = LiveMD(t)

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

    def build_editor(self, reset=True):
        s = self.sel
        if s[0] == "cover":
            self.edit_cover()
        elif s[0] == "sec":
            self.edit_section(s[1])
        else:
            self.edit_item(s[1], s[2])
        if reset:
            self.scroll.canvas.yview_moveto(0)
        self.scroll.refresh()

    def build_editor_keep_scroll(self, show=None):
        """Перестроить правую часть, не сбрасывая прокрутку; show — блок, который надо показать."""
        y = self.scroll.canvas.yview()[0]
        self.build_editor(reset=False)
        self.update_idletasks()
        self.scroll._update()
        self.scroll.canvas.yview_moveto(y)
        if show is not None and 0 <= show < len(self.block_frames):
            self.see_widget(self.block_frames[show])

    def see_widget(self, w):
        """Прокрутить правую часть так, чтобы виджет был виден целиком (или хотя бы его верх)."""
        self.update_idletasks()
        body, cv = self.scroll.body, self.scroll.canvas
        total = max(1, body.winfo_height())
        y0 = w.winfo_rooty() - body.winfo_rooty()
        y1 = y0 + w.winfo_height()
        top, view = cv.canvasy(0), cv.winfo_height()
        if y1 > top + view:
            cv.yview_moveto(max(0, min(y0, y1 - view + 16)) / total)
        elif y0 < top:
            cv.yview_moveto(max(0, y0 - 8) / total)

    # ---------- титульный лист ----------
    def edit_cover(self):
        b = self.clear_editor("Титульный лист и настройки")
        c = self.rep["cover"]
        self.row_label(b, 0, "Тип документа:")
        self.entry(b, c, "doc_type").grid(row=0, column=1, sticky="ew", pady=4)
        lbl = ttk.Frame(b, style="Card.TFrame")
        lbl.grid(row=1, column=0, sticky="nw", padx=(0, 10), pady=4)
        ttk.Label(lbl, text="Название:", style="Card.TLabel").pack(side="left")
        self.help_icon(lbl, TITLE_HELP).pack(side="left", padx=(6, 0))
        self.text(b, c, "title", height=2).grid(row=1, column=1, sticky="ew", pady=4)
        self.title_help(b, "Поля обложки", FIELDS_HELP).grid(row=3, column=0, columnspan=2, sticky="w", pady=(14, 4))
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
        for k, (key, text, hlp) in enumerate((
                ("summary", "Сводка: плашки категорий и таблица всех подразделов", SUMMARY_HELP),
                ("checklist", "«Что исправить»: чек-лист с флажками в конце", CHECKLIST_HELP),
                ("recheck", "«Повторное ревью»: дата и ревьюер под чек-листом", RECHECK_HELP)), 1):
            row = ttk.Frame(b, style="Card.TFrame")
            row.grid(row=r0 + k, column=0, columnspan=2, sticky="w")
            self.check(row, o, key, text).pack(side="left")
            self.help_icon(row, hlp).pack(side="left", padx=(6, 0))

    def title_help(self, parent, text, hlp):
        """Заголовок группы со значком «?»."""
        row = ttk.Frame(parent, style="Card.TFrame")
        ttk.Label(row, text=text, style="CardTitle.TLabel").pack(side="left")
        self.help_icon(row, hlp).pack(side="left", padx=(6, 0))
        return row

    # ---------- раздел ----------
    def edit_section(self, i):
        sec = self.rep["sections"][i]
        b = self.clear_editor("Раздел %d" % (i + 1))
        self.row_label(b, 0, "Название:")
        self.entry_mic(b, sec, "title", on_change=self.update_labels).grid(row=0, column=1, sticky="ew", pady=4)
        self.row_label(b, 1, "Итог:")
        summary = self.text(b, sec, "summary", height=3, md=True)
        summary.grid(row=1, column=1, sticky="ew", pady=4)
        hrow = ttk.Frame(b, style="Card.TFrame")
        hrow.grid(row=2, column=1, sticky="w")
        ttk.Label(hrow, text="Необязательно: голубая плашка «Итог: …» под названием раздела. Оформление текста",
                  style="Muted.TLabel").pack(side="left")
        self.help_icon(hrow, [md_help]).pack(side="left", padx=(4, 0))
        self.mic(hrow, lambda: summary, text="Диктовать").pack(side="left", padx=(12, 0))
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
        self.entry_mic(b, it, "title", on_change=self.update_labels).grid(row=0, column=1, sticky="ew", pady=4)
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
        self.help_icon(hf, [content_help]).pack(side="left", padx=(6, 0))
        blocks = ttk.Frame(b, style="Card.TFrame")
        blocks.grid(row=3, column=0, columnspan=2, sticky="ew")
        blocks.columnconfigure(0, weight=1)
        self.blocks_box = blocks
        self.block_line = tk.Frame(blocks, bg=BRT["orange"], height=3)
        for k, blk in enumerate(it["blocks"]):
            f = self.block_frame(blocks, it, k, blk)
            f.grid(row=k, column=0, sticky="ew", pady=(0, 8))
            self.block_frames.append(f)
        add = ttk.Frame(b, style="Card.TFrame")
        add.grid(row=4, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Label(add, text="Добавить:", style="Card.TLabel").pack(side="left", padx=(0, 8))
        for kind, title in (("text", "Текст"), ("image", "Рисунок"), ("compare", "Сравнение"),
                            ("note", "Плашка")):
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
        self.build_editor_keep_scroll(show=len(it["blocks"]) - 1)
        if kind in ("text", "note"):                   # сразу можно печатать
            for w in self.block_frames[-1].winfo_children()[0].winfo_children():
                if w.winfo_class() == "Text":
                    w.focus_set()

    # ---------- перетаскивание блоков за заголовок ----------
    def block_press(self, k, e):
        self.drag = {"where": "block", "src": k, "y": e.y_root, "on": False}

    def block_motion(self, e):
        d = self.drag
        if not d or d["where"] != "block":
            return
        if not d["on"]:
            if abs(e.y_root - d["y"]) < 6:
                return
            d["on"] = True
            self.config(cursor="fleur")
        frames = self.block_frames
        n = len(frames)
        for idx, f in enumerate(frames):
            if e.y_root < f.winfo_rooty() + f.winfo_height() / 2:
                n = idx
                break
        d["target"] = n
        y = frames[n].winfo_y() - 5 if n < len(frames) else frames[-1].winfo_y() + frames[-1].winfo_height() + 2
        self.block_line.place(in_=self.blocks_box, x=0, y=max(0, y), relwidth=1, height=3)
        self.block_line.lift()
        # у края области — подкрутить, чтобы можно было утащить далеко
        cv = self.scroll.canvas
        if e.y_root < cv.winfo_rooty() + 30:
            cv.yview_scroll(-1, "units")
        elif e.y_root > cv.winfo_rooty() + cv.winfo_height() - 30:
            cv.yview_scroll(1, "units")

    def block_release(self, it, e):
        d, self.drag = self.drag, None
        self.config(cursor="")
        if not d or d["where"] != "block" or not d["on"]:
            return
        self.block_line.place_forget()
        k, n = d["src"], d.get("target", d["src"])
        if n in (k, k + 1):
            return
        blk = it["blocks"].pop(k)
        n -= 1 if n > k else 0
        it["blocks"].insert(n, blk)
        self.touch()
        self.build_editor_keep_scroll()

    def block_frame(self, parent, it, k, blk):
        f = tk.Frame(parent, bg="#F7FAFD", highlightthickness=1, highlightbackground=BRT["line"])
        inner = tk.Frame(f, bg="#F7FAFD")
        inner.pack(fill="both", expand=True, padx=10, pady=8)
        inner.columnconfigure(1, weight=1)
        head = tk.Frame(inner, bg="#F7FAFD", cursor="fleur")
        head.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        grip = tk.Label(head, text="⋮⋮", bg="#F7FAFD", fg=BRT["muted"], font=(FONT, 10, "bold"), cursor="fleur")
        grip.pack(side="left", padx=(0, 6))
        name = tk.Label(head, text=BLOCK_NAMES.get(blk["type"], blk["type"]), bg="#F7FAFD", fg=BRT["blue_dark"],
                        font=(FONT, 9, "bold"), cursor="fleur")
        name.pack(side="left")
        if blk["type"] in ("text", "note"):
            self.help_icon(head, [md_help], bg="#F7FAFD").pack(side="left", padx=(6, 0))
            self.mic(head, lambda: field, bg="#F7FAFD", text="Диктовать").pack(side="left", padx=(12, 0))
        for w in (head, grip, name):                  # тащить блок можно за всю строку заголовка
            w.bind("<ButtonPress-1>", lambda e: self.block_press(k, e))
            w.bind("<B1-Motion>", self.block_motion)
            w.bind("<ButtonRelease-1>", lambda e: self.block_release(it, e))

        def move(d):
            j = k + d
            if 0 <= j < len(it["blocks"]):
                it["blocks"][k], it["blocks"][j] = it["blocks"][j], it["blocks"][k]
                self.touch()
                self.build_editor_keep_scroll(show=j)

        def remove():
            del it["blocks"][k]
            self.touch()
            self.build_editor_keep_scroll()
        ttk.Button(head, text="✕", width=3, command=remove).pack(side="right")
        ttk.Button(head, text="↓", width=3, command=lambda: move(1)).pack(side="right", padx=4)
        ttk.Button(head, text="↑", width=3, command=lambda: move(-1)).pack(side="right")

        t = blk["type"]
        if t == "text":
            field = self.text(inner, blk, "text", height=5, md=True)
            field.grid(row=1, column=0, columnspan=2, sticky="ew")
        elif t == "image":
            self.image_slot(inner, blk, "img").grid(row=1, column=0, rowspan=3, sticky="nw", padx=(0, 12))
            side = tk.Frame(inner, bg="#F7FAFD")
            side.grid(row=1, column=1, sticky="new")
            side.columnconfigure(0, weight=1)
            tk.Label(side, text="Подпись (после «Рисунок N —»):", bg="#F7FAFD").grid(row=0, column=0, sticky="w")
            self.entry_mic(side, blk, "caption", bg="#F7FAFD").grid(row=1, column=0, sticky="ew", pady=(2, 8))
            tk.Label(side, text="Размер в документе:", bg="#F7FAFD").grid(row=2, column=0, sticky="w")
            srow = tk.Frame(side, bg="#F7FAFD")
            srow.grid(row=3, column=0, sticky="w", pady=2)
            data = self.images.get(blk.get("img")) if blk.get("img") else None
            info = tk.Label(side, text=size_text(data, blk.get("size", "auto")), bg="#F7FAFD", fg=BRT["muted"],
                            font=(FONT, 8), justify="left", anchor="w")
            self.combo(srow, blk, "size", SIZE_KEYS, SIZE_NAMES,
                       on_change=lambda: info.configure(text=size_text(data, blk.get("size", "auto")))
                       ).pack(side="left")
            self.help_icon(srow, [size_legend], bg="#F7FAFD").pack(side="left", padx=(6, 0))
            info.grid(row=4, column=0, sticky="w", pady=(2, 0))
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
            field = self.text(inner, blk, "text", height=3, md=True)
            field.grid(row=2, column=0, columnspan=2, sticky="ew")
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
        self.build_editor_keep_scroll(show=len(self.block_frames))
        if self.block_frames:
            self.see_widget(self.block_frames[-1])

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
