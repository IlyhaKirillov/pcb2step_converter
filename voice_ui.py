# -*- coding: utf-8 -*-
"""
Диктовка в «Отчётах» (v2.9): что делает кнопка с микрофоном.

Dictation.click — начать или остановить запись. Пакет не поставлен — предложение скачать; выбран ввод Windows —
Win+H, как в v2.7. Внизу редактора во время записи, распознавания и загрузки видна полоска состояния.
Текст приходит кусками после пауз и встаёт в место, где был курсор (метка MARK), через voice_text.join.
"""

import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import ui_style
import voice
import voice_text
from ui_style import BRT, FONT

MARK = "voice"
IDLE_S = 300                         # помощник держит ~0,5 ГБ памяти: без дела закрывается
QUIET = 0.004                        # громче за всю запись не было — микрофон, видимо, выключен
HELP = ("Надиктовать текст. Щёлкните и говорите, ещё щелчок — остановить. Текст встаёт туда, где стоит курсор, "
        "по мере пауз в речи. Русский и английский распознаются сразу, раскладка не важна, интернет не нужен.\n\n"
        "Знаки можно говорить: «точка», «запятая», «двоеточие», «тире», «знак вопроса», «новая строка», "
        "«открыть скобку».\n\n"
        "Правая кнопка мыши — словарь терминов, голосовой ввод Windows, удаление. Обозначения микросхем "
        "проверяйте: их программа распознаёт плохо.")


def mb(n):
    return "%d МБ" % round(n / 1e6)


class Dictation:
    def __init__(self, editor, app, last, package, win_h):
        """package — путь к voice_package.json; win_h() — открыть голосовой ввод Windows."""
        self.ed, self.app, self.win_h = editor, app, win_h
        self.mode = "windows" if last.get("voice_mode") == "windows" else "own"
        try:
            self.pkg = voice.load_package(package)
        except (OSError, ValueError, AttributeError, KeyError):
            self.pkg, self.mode = None, "windows"          # нет описания пакета — остаётся ввод Windows
        self.inst = voice.Installer(self.pkg) if self.pkg else None
        self.engine = None
        self.state = "idle"                  # idle, recording, finishing
        self.target = self.button = None
        self.next = None                     # (кнопка, поле): начать, когда закончится текущая
        self.heard = False
        self.lost = ""                       # распознано, а поле уже закрыто
        self.t0 = self.used = 0
        self.bar = self.note_job = None
        self.watch = False                   # опрос идёт

    def settings(self):
        return {"voice_mode": self.mode}

    # ---------- кнопка ----------
    def click(self, button, field):
        if self.mode == "windows" or not self.pkg:
            return self.windows(field)
        if self.state == "recording":
            if button is not self.button:
                self.next = (button, field)
            self.stop()
        elif self.state == "finishing":
            self.next = (button, field)
        elif self.inst.busy():
            self.note("Голосовой ввод ещё устанавливается", 4)
        elif voice.installed(self.pkg):
            self.start(button, field)
        else:
            self.offer(field)

    def windows(self, field):
        w = field()
        w.focus_set()
        # фокус должен дойти до поля раньше, чем Windows откроет ввод
        self.ed.after(80, lambda: self.win_h() if self.ed.focus_get() is w else None)

    def menu(self, event, field):
        m = tk.Menu(self.ed, tearoff=0)
        have = self.pkg and voice.installed(self.pkg)
        m.add_command(label="Словарь терминов…", command=self.edit_terms)
        m.add_separator()
        if self.pkg:
            v = tk.StringVar(value=self.mode)
            m.add_radiobutton(label="Распознавать на этом компьютере", variable=v, value="own",
                              command=lambda: self.set_mode("own", field))
            m.add_radiobutton(label="Голосовой ввод Windows (Win+H)", variable=v, value="windows",
                              command=lambda: self.set_mode("windows", field))
            m.mode_var = v                   # переменную держит меню, иначе отметка пропадёт
            m.add_separator()
            idle = "normal" if self.state == "idle" and not self.inst.busy() else "disabled"
            if have:
                m.add_command(label="Удалить голосовой ввод (%s)…" % mb(self.pkg["unpacked"]), state=idle,
                              command=self.uninstall)
            else:
                m.add_command(label="Скачать голосовой ввод (%s)…" % mb(self.pkg["size"]), state=idle,
                              command=lambda: self.offer(field))
        m.tk_popup(event.x_root, event.y_root)

    def set_mode(self, mode, field):
        if self.state == "recording":
            self.stop()
        self.mode = mode
        if mode == "own" and not voice.installed(self.pkg) and not self.inst.busy():
            self.offer(field)

    # ---------- запись ----------
    def start(self, button, field):
        w = field()
        w.focus_set()
        try:
            if not self.engine or not self.engine.alive():
                self.engine = voice.Engine(voice.installed(self.pkg))
        except voice.VoiceError as e:
            messagebox.showwarning(self.app.title(), str(e))
            return
        if isinstance(w, tk.Text):
            w.mark_set(MARK, "insert")
            w.mark_gravity(MARK, "right")
            w.edit_separator()
        self.target, self.button, self.heard, self.lost = w, button, False, ""
        self.state, self.t0 = "recording", time.time()
        self.user_terms = voice_text.load_user()
        self.engine.send("start")
        button.voice_text = button.cget("text")
        button.configure(fg=BRT["red"], text="Остановить" if button.voice_text else "")
        self.show_bar("Говорите…", stop=("Готово", self.stop))
        self.run()

    def stop(self):
        if self.state != "recording":
            return
        self.state = "finishing"
        self.reset_button()
        self.engine.send("stop")
        self.show_bar("Распознаю…")

    def reset_button(self):
        b, self.button = self.button, None
        if b is not None and b.winfo_exists():
            b.configure(fg=BRT["blue"], text=b.voice_text)

    def finish(self):
        self.reset_button()
        self.state, self.target, self.used = "idle", None, time.time()
        self.hide_bar()
        if self.lost:
            self.ed.clipboard_clear()
            self.ed.clipboard_append(self.lost)
            self.note("Поле закрыто, продиктованный текст — в буфере обмена (Ctrl+V)", 8)
        nxt, self.next = self.next, None
        if nxt and nxt[0].winfo_exists():
            self.start(*nxt)

    def insert(self, text):
        w = self.target
        self.heard = True
        if w is None or not w.winfo_exists():
            cut, new = voice_text.join(text, self.lost, self.user_terms)
            self.lost = self.lost[:len(self.lost) - cut] + new
            return
        if isinstance(w, tk.Text):
            cut, new = voice_text.join(text, w.get("%s -300c" % MARK, MARK), self.user_terms)
            at_cursor = w.compare("insert", "==", MARK)
            if cut:
                w.delete("%s -%dc" % (MARK, cut), MARK)
            w.insert(MARK, new)
            if at_cursor:                    # курсор не уводили — он идёт за текстом
                w.mark_set("insert", MARK)
                w.see("insert")
            w.edit_separator()
            if hasattr(w, "live_md"):
                w.live_md.schedule()
        else:
            i = w.index("insert")
            cut, new = voice_text.join(text, w.get()[:i], self.user_terms)
            if cut:
                w.delete(i - cut, i)
            w.insert(i - cut, " ".join(new.split("\n")))
            w.xview("insert")

    # ---------- опрос помощника и загрузки ----------
    def run(self):
        if not self.watch:
            self.watch = True
            self.poll()

    def poll(self):
        if not self.ed.winfo_exists():
            return
        while self.engine and not self.engine.events.empty():
            self.on_event(self.engine.events.get())
        if self.state == "recording":
            if self.target is not None and not self.target.winfo_exists():
                self.stop()                  # поле закрыли — дораспознать сказанное
            else:
                s = int(time.time() - self.t0)
                self.set_bar("Говорите…  %d:%02d%s" % (s // 60, s % 60, "" if self.engine.ready
                                                       else "   модель загружается, говорить уже можно"))
        if self.inst and self.inst.busy():
            self.set_bar(("Скачиваю голосовой ввод: %d %%" if self.inst.state == "loading"
                          else "Устанавливаю голосовой ввод: %d %%") % self.inst.percent)
        elif self.inst and self.inst.state in ("ready", "error"):
            st, self.inst.state = self.inst.state, "idle"
            self.hide_bar()
            if st == "ready":
                self.note("Голосовой ввод готов — щёлкните микрофон и говорите", 8)
            else:
                self.ed.after_idle(lambda: messagebox.showwarning(self.app.title(), self.inst.error))
        elif self.bar_kind == "load":
            self.hide_bar()                  # загрузку отменили
        if self.engine and self.state == "idle" and time.time() - self.used > IDLE_S:
            self.close()
        if self.engine or self.state != "idle" or self.inst and self.inst.busy():
            self.ed.after(60, self.poll)
        else:
            self.watch = False

    def on_event(self, e):
        ev = e.get("ev")
        if ev == "level":
            self.level(e["v"])
        elif ev == "draft" and self.state == "recording":
            self.draft(e["text"])
        elif ev == "text" and self.state != "idle":
            self.draft("")
            self.insert(e["text"])
        elif ev == "done" and self.state == "finishing":
            quiet = e.get("peak", 1) < QUIET
            heard = self.heard
            self.finish()
            if not heard and self.state == "idle":
                self.note("Микрофон молчит: проверьте, что он включён и выбран в Windows" if quiet
                          else "Речь не распознана, попробуйте ещё раз", 6)
        elif ev == "error":
            self.next = None
            if self.state != "idle":
                self.finish()
            if e.get("fatal"):
                self.close()
            self.ed.after_idle(lambda: messagebox.showwarning(self.app.title(), e["text"]))
        elif ev == "closed":
            self.engine = None
            if self.state != "idle":
                self.next = None
                self.finish()
                self.ed.after_idle(lambda: messagebox.showwarning(
                    self.app.title(), "Голосовой ввод неожиданно закрылся. Попробуйте ещё раз.\n\nЖурнал: "
                    + voice.os.path.join(voice.FOLDER, "voice.log")))

    def close(self):
        """Закрыть помощника (простой, удаление пакета, выход из программы)."""
        e, self.engine = self.engine, None
        if e:
            e.close()

    # ---------- полоска состояния внизу редактора ----------
    bar_kind = None

    def show_bar(self, text, stop=None, kind="rec"):
        self.hide_bar()
        self.bar_kind = kind
        self.bar = f = tk.Frame(self.ed.scroll, bg=BRT["card"], highlightthickness=2,
                                highlightbackground=BRT["orange"])
        self.bar_level = None
        if stop and kind == "rec":
            self.bar_level = tk.Canvas(f, width=54, height=10, bg=BRT["line"], highlightthickness=0)
            self.bar_level.create_rectangle(0, 0, 0, 10, fill=BRT["red"], width=0, tags="v")
            self.bar_level.pack(side="left", padx=(12, 0))
        self.bar_text = tk.Label(f, text=text, bg=BRT["card"], fg=BRT["text"], font=(FONT, 10))
        self.bar_text.pack(side="left", padx=12, pady=8)
        if stop:
            ttk.Button(f, text=stop[0], style="Small.TButton", command=stop[1]).pack(side="left", padx=(0, 10))
        self.bar_draft = None
        if kind == "rec" and stop:           # черновик: ширина постоянная, чтобы полоска не прыгала
            self.bar_draft = tk.Label(f, bg=BRT["card"], fg=BRT["muted"], font=(FONT, 9), width=62, anchor="w")
            self.bar_draft.pack(side="bottom", fill="x", padx=12, pady=(0, 8), before=f.winfo_children()[0])
        f.place(relx=0.5, rely=1.0, y=-10, anchor="s")
        f.lift()

    def set_bar(self, text):
        if self.bar:
            self.bar_text.configure(text=text)

    def draft(self, text):
        if self.bar and self.bar_draft:
            text = voice_text.process(text, "", self.user_terms).replace("\n", " ")
            self.bar_draft.configure(text="…" + text[-60:] if len(text) > 60 else text)

    def level(self, v):
        if self.bar and self.bar_level:
            self.bar_level.coords("v", 0, 0, 54 * min(1.0, v), 10)

    def hide_bar(self):
        if self.note_job:
            self.ed.after_cancel(self.note_job)
            self.note_job = None
        if self.bar:
            self.bar.destroy()
        self.bar = self.bar_kind = None

    def note(self, text, seconds):
        if self.bar_kind not in (None, "note"):
            return
        self.show_bar(text, kind="note")
        self.note_job = self.ed.after(int(seconds * 1000), self.hide_bar)

    # ---------- пакет ----------
    def dialog(self, title):
        dlg = tk.Toplevel(self.app)
        dlg.title(self.app.title())
        dlg.transient(self.app)
        dlg.resizable(False, False)
        dlg.configure(bg=BRT["card"])
        body = ttk.Frame(dlg, padding=(22, 18), style="Card.TFrame")
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=title, style="CardTitle.TLabel", font=(FONT, 13, "bold")).pack(anchor="w", pady=(0, 8))
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        return dlg, body

    def show_dialog(self, dlg):
        dlg.update_idletasks()
        a = self.app
        dlg.geometry("+%d+%d" % (a.winfo_rootx() + (a.winfo_width() - dlg.winfo_reqwidth()) // 2,
                                 a.winfo_rooty() + max(0, (a.winfo_height() - dlg.winfo_reqheight()) // 3)))
        dlg.grab_set()
        dlg.focus_set()

    def offer(self, field):
        dlg, body = self.dialog("Скачать голосовой ввод?")
        ttk.Label(body, style="Card.TLabel", wraplength=480, justify="left", text=(
            "Распознаёт русскую и английскую речь на этом компьютере: раскладка не важна, после установки интернет "
            "не нужен, запись никуда не отправляется.\n\nСкачать %s, на диске займёт %s. Скачивается один раз, "
            "обновления программы его не трогают. Удалить — правой кнопкой по микрофону.\n\nБез него работает "
            "голосовой ввод Windows: ему нужны интернет и русская раскладка."
            % (mb(self.pkg["size"]), mb(self.pkg["unpacked"])))).pack(anchor="w")
        row = ttk.Frame(body, style="Card.TFrame")
        row.pack(fill="x", pady=(16, 0))

        def go(path=None):
            dlg.destroy()
            self.mode = "own"
            self.inst.start(path)
            self.show_bar("Подготовка…", stop=("Отмена", self.inst.cancel), kind="load")
            self.run()

        def from_file():
            p = filedialog.askopenfilename(parent=dlg, title="Файл голосового ввода",
                                           filetypes=[("Голосовой ввод", self.pkg["name"]), ("Архив zip", "*.zip")])
            if p:
                go(p)

        def windows():
            dlg.destroy()
            self.mode = "windows"
            self.windows(field)
        ttk.Button(row, text="Скачать", style="Blue.TButton", command=go).pack(side="left")
        ttk.Button(row, text="Из файла…", command=from_file).pack(side="left", padx=8)
        ttk.Button(row, text="Ввод Windows", command=windows).pack(side="left")
        ttk.Button(row, text="Отмена", command=dlg.destroy).pack(side="right", padx=(24, 0))
        self.show_dialog(dlg)
        return dlg

    def uninstall(self):
        if not messagebox.askyesno(self.app.title(), "Удалить голосовой ввод с этого компьютера? Освободится %s. "
                                   "Словарь терминов останется, скачать снова можно в любой момент."
                                   % mb(self.pkg["unpacked"])):
            return
        self.close()
        try:
            voice.remove()
            self.note("Голосовой ввод удалён", 5)
        except voice.VoiceError as e:
            messagebox.showwarning(self.app.title(), str(e))

    # ---------- словарь ----------
    def edit_terms(self):
        dlg, body = self.dialog("Словарь терминов")
        ttk.Label(body, style="Card.TLabel", wraplength=560, justify="left", text=(
            "Если слово распознаётся неправильно, добавьте строку: слева — как его пишет программа (варианты через "
            "запятую), справа — как надо. Например:  плц, пи эл си = PLC")).pack(anchor="w", pady=(0, 8))
        nb = ttk.Frame(body, style="Card.TFrame")
        nb.pack(fill="both", expand=True)
        t = tk.Text(nb, width=70, height=12, font=("Consolas", 10), relief="flat", highlightthickness=1,
                    highlightbackground=BRT["line"], highlightcolor=BRT["blue"], padx=6, pady=4, bg=BRT["card"],
                    undo=True)
        t.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(nb, command=t.yview)
        sb.pack(side="right", fill="y")
        t.configure(yscrollcommand=sb.set)
        t.insert("1.0", voice_text.load_user())
        t.edit_reset()
        t.tag_configure("bad", background="#FBE3E3")
        names = sorted({b for _, b in voice_text.parse_terms(voice_text.TERMS)}, key=str.lower)
        ttk.Label(body, style="Muted.TLabel", wraplength=560, justify="left",
                  text="Программа уже знает: " + ", ".join(names)).pack(anchor="w", pady=(8, 0))
        msg = tk.Label(body, bg=BRT["card"], fg=BRT["red"], font=(FONT, 9))
        msg.pack(anchor="w")

        def save():
            text = t.get("1.0", "end-1c")
            bad = voice_text.bad_lines(text)
            t.tag_remove("bad", "1.0", "end")
            if bad:
                for n in bad:
                    t.tag_add("bad", "%d.0" % n, "%d.0 +1l" % n)
                t.see("%d.0" % bad[0])
                msg.configure(text="Нет «как слышится = как писать» в строках: " + ", ".join(map(str, bad)))
                return
            try:
                voice_text.save_user(text)
            except OSError as e:
                msg.configure(text="Не сохранилось: %s" % e)
                return
            self.user_terms = text
            dlg.destroy()
        row = ttk.Frame(body, style="Card.TFrame")
        row.pack(fill="x", pady=(10, 0))
        ttk.Button(row, text="Сохранить", style="Blue.TButton", command=save).pack(side="right")
        ttk.Button(row, text="Отмена", command=dlg.destroy).pack(side="right", padx=8)
        self.show_dialog(dlg)
        t.focus_set()
        dlg.terms_text, dlg.terms_save, dlg.terms_msg = t, save, msg
        return dlg
