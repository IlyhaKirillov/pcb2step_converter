# -*- coding: utf-8 -*-
"""
Обновление программы из релизов GitHub (v2.6).

Updater в фоне спрашивает последний релиз (при запуске и раз в час), скачивает установщик
в %LOCALAPPDATA%\\pcb_step_plus\\updates и сверяет размер и SHA-256. Окно опрашивает его поля (state и др.).
Ставится обновление только по кнопке: launch() запускает установщик отдельным процессом и ждёт от него
сигнала «запустился»; только после этого окно закрывается. Дальше работает installer.iss: ждёт закрытия
программы, меняет файлы и открывает новую версию (или прежнюю, если установка не удалась).
"""

import ctypes
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from ctypes import wintypes

REPO = "IlyhaKirillov/pcb2step_converter"
RELEASES_PAGE = "https://github.com/%s/releases/latest" % REPO
CHECK_EVERY_S = 3600
START_TIMEOUT_S = 30             # сколько ждать сигнала от установщика
FOLDER = os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "pcb_step_plus", "updates")


class UpdateError(RuntimeError):
    """Понятный пользователю текст, почему обновление не получилось."""


def _base():
    """(адрес API, начало допустимых ссылок на файлы). Для проверки обновления без GitHub адрес можно
    подменить переменной PCB2STEP_UPDATE_TEST, но только на этот же компьютер."""
    test = os.environ.get("PCB2STEP_UPDATE_TEST", "")
    if re.match(r"http://127\.0\.0\.1:\d+$", test):
        return test + "/latest", test + "/"
    return ("https://api.github.com/repos/%s/releases/latest" % REPO,
            "https://github.com/%s/releases/download/" % REPO)


def parse_version(s):
    """'v2.5.1' -> (2, 5, 1); хвостовые нули не важны (2.6 = 2.6.0). Не версия — None."""
    m = re.match(r"v?(\d+(?:\.\d+)*)$", s.strip())
    if not m:
        return None
    v = [int(x) for x in m.group(1).split(".")]
    while len(v) > 1 and v[-1] == 0:
        v.pop()
    return tuple(v)


def _open(url, accept):
    req = urllib.request.Request(url, headers={"User-Agent": "pcb_step_plus", "Accept": accept})
    return urllib.request.urlopen(req, timeout=20)


def latest_release():
    """Последний релиз: {"version", "name", "url", "size", "sha256"}. Установщик ещё не выложен — None."""
    api, prefix = _base()
    with _open(api, "application/vnd.github+json") as r:
        d = json.loads(r.read().decode("utf-8"))
    ver = str(d.get("tag_name", "")).lstrip("v")
    if not parse_version(ver):
        raise UpdateError("Непонятный номер версии в релизе: «%s»." % d.get("tag_name"))
    name = "pcb_step_plus_v%s_setup.exe" % ver
    for a in d.get("assets", []):
        if a.get("name") == name and a.get("state", "uploaded") == "uploaded":
            m = re.match(r"sha256:([0-9a-f]{64})$", a.get("digest") or "")
            url = a.get("browser_download_url", "")
            if not m or not url.startswith(prefix):
                raise UpdateError("У файла релиза v%s нет контрольной суммы или неверная ссылка." % ver)
            return {"version": ver, "name": name, "url": url, "size": int(a["size"]), "sha256": m.group(1)}
    return None


def file_ok(path, rel):
    """Файл на месте, размер и SHA-256 совпадают с релизом."""
    try:
        if os.path.getsize(path) != rel["size"]:
            return False
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        return h.hexdigest() == rel["sha256"]
    except OSError:
        return False


def download(rel, progress=lambda part: None):
    """Скачать установщик (если его ещё нет) и проверить. Возвращает путь."""
    os.makedirs(FOLDER, exist_ok=True)
    path = os.path.join(FOLDER, rel["name"])
    if file_ok(path, rel):
        return path
    # своё имя у каждого процесса: две открытые программы не пишут в один файл
    part = "%s.%d_%d.part" % (path, os.getpid(), threading.get_ident())
    try:
        got = 0
        with _open(rel["url"], "application/octet-stream") as r, open(part, "wb") as f:
            for block in iter(lambda: r.read(1 << 18), b""):
                got += len(block)
                if got > rel["size"]:
                    break
                f.write(block)
                progress(got / rel["size"])
        if not file_ok(part, rel):
            raise UpdateError("Файл обновления скачался не полностью или повреждён. Попробуйте ещё раз.")
        for i in range(20):
            try:
                os.replace(part, path)
                return path
            except PermissionError:          # файл занят: его проверяет другое окно программы или антивирус
                if file_ok(path, rel):
                    return path
                time.sleep(0.25)
        raise UpdateError("Файл обновления занят другой программой. Попробуйте ещё раз.")
    finally:
        try:
            os.remove(part)
        except OSError:
            pass


def clean(current):
    """Убрать установщики уже поставленных версий и брошенные загрузки (старше суток)."""
    for p in glob.glob(os.path.join(glob.escape(FOLDER), "pcb_step_plus_v*")):
        m = re.match(r"pcb_step_plus_v([\d.]+)_setup\.exe$", os.path.basename(p))
        try:
            if (m and parse_version(m.group(1)) <= parse_version(current)
                    or p.endswith(".part") and time.time() - os.path.getmtime(p) > 86400):
                os.remove(p)
        except (OSError, TypeError):
            pass


def error_text(e):
    if isinstance(e, UpdateError):
        return str(e)
    if isinstance(e, urllib.error.HTTPError):
        if e.code in (403, 429):
            return "GitHub временно ограничил число запросов. Попробуйте позже."
        return "GitHub ответил ошибкой %d. Попробуйте позже." % e.code
    if isinstance(e, OSError) and getattr(e, "winerror", None) == 112 or getattr(e, "errno", None) == 28:
        return "Не хватает места на диске для файла обновления."
    if isinstance(e, PermissionError):
        return "Нет доступа к папке обновлений: " + FOLDER
    if isinstance(e, (OSError, ValueError)) or type(e).__module__ == "http.client":
        return "Нет связи с GitHub. Проверьте интернет и попробуйте ещё раз."
    return "%s: %s" % (type(e).__name__, e)


def installed_dir():
    """Папка программы, если она поставлена установщиком (рядом unins*.exe). Архив и исходники — None."""
    if not getattr(sys, "frozen", False):
        return None
    d = os.path.dirname(os.path.abspath(sys.executable))
    return d if glob.glob(os.path.join(glob.escape(d), "unins*.exe")) else None


class Updater:
    """state: "idle" (новой версии нет), "checking", "loading" (percent), "ready" (path — проверенный
    установщик), "available" (версия есть, но программа не из установщика), "error" (error — текст)."""

    def __init__(self, current, can_install):
        self.current, self.can_install = current, can_install
        self.state, self.percent, self.error = "idle", 0, ""
        self.rel = self.path = None
        self._lock = threading.Lock()

    def check(self):
        """Начать проверку в фоне. Уже идёт — ничего не делать."""
        if not self._lock.acquire(blocking=False):
            return
        had = (self.state, self.rel, self.path)
        if had[0] not in ("ready", "available"):
            self.state = "checking"          # до запуска потока: окно сразу видит, что проверка идёт
        threading.Thread(target=self._run, args=(had,), daemon=True).start()

    def _run(self, had):
        try:
            rel = latest_release()
            if not rel or parse_version(rel["version"]) <= parse_version(self.current):
                self.rel = self.path = None
                self.state = "idle"
            elif not self.can_install:
                self.rel, self.state = rel, "available"
            else:
                if had[0] != "ready" or had[1] != rel:
                    self.rel, self.percent, self.state = rel, 0, "loading"
                self.path = download(rel, self._progress)
                self.rel, self.state = rel, "ready"
        except Exception as e:
            self.error = error_text(e)
            if had[0] in ("ready", "available"):        # уже готовое обновление не теряем
                self.state, self.rel, self.path = had
            else:
                self.state = "error"
        finally:
            self._lock.release()

    def _progress(self, part):
        self.percent = int(part * 100)


# ---------------------------------------------------------------------------
# Установка
# ---------------------------------------------------------------------------
def other_instances():
    """Сколько ещё процессов запущено из этого же exe (второе окно или выгрузка из командной строки)."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                             ctypes.POINTER(wintypes.DWORD)]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    pids, need = (wintypes.DWORD * 16384)(), wintypes.DWORD()
    k.K32EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(need))
    me, n = os.path.normcase(os.path.abspath(sys.executable)), 0
    for pid in pids[:need.value // ctypes.sizeof(wintypes.DWORD)]:
        if pid in (0, os.getpid()):
            continue
        h = k.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            continue
        buf, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
        if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) and os.path.normcase(buf.value) == me:
            n += 1
        k.CloseHandle(h)
    return n


def launch(path, rel, folder):
    """Запустить установщик и дождаться его сигнала. После возврата программу нужно закрыть:
    установщик ждёт её (UPDATEPID). Не запустился — UpdateError, программа продолжает работать."""
    if not file_ok(path, rel):
        raise UpdateError("Файл обновления повреждён. Нажмите кнопку ещё раз — он скачается заново.")
    ready = os.path.join(FOLDER, "started_%d.txt" % os.getpid())
    if os.path.exists(ready):
        os.remove(ready)
    args = [path, "/SILENT", "/SP-", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCANCEL", "/NOCLOSEAPPLICATIONS",
            "/DIR=" + folder, "/LOG=" + os.path.join(FOLDER, "install.log"),
            "/UPDATEPID=%d" % os.getpid(), "/UPDATEREADY=" + ready]
    # Переменные PyInstaller и Tcl не передаём: новая версия запускается из установщика и приняла бы
    # себя за дочерний процесс старой
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith("_PYI") and k.upper() not in ("_MEIPASS2", "TCL_LIBRARY", "TK_LIBRARY")}
    flags = 0x00000008 | 0x00000200                     # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    kernel = ctypes.windll.kernel32
    kernel.SetDllDirectoryW(None)                       # иначе установщик ищет DLL в папке программы
    try:
        def popen(extra):
            # cwd не в папке программы: иначе установщик держал бы её занятой
            return subprocess.Popen(args, env=env, cwd=FOLDER, creationflags=flags | extra, close_fds=True,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            proc = popen(0x01000000)                    # CREATE_BREAKAWAY_FROM_JOB: не закрыться вместе с нами
        except OSError:
            proc = popen(0)                             # выход из задания запрещён или задания нет
    except OSError as e:
        raise UpdateError("Установщик не запустился: %s" % e)
    finally:
        if getattr(sys, "_MEIPASS", None):
            kernel.SetDllDirectoryW(sys._MEIPASS)
    t0 = time.time()
    while time.time() - t0 < START_TIMEOUT_S:
        if os.path.exists(ready):
            try:
                os.remove(ready)
            except OSError:
                pass
            return proc
        if proc.poll() is not None:
            raise UpdateError("Установщик закрылся, не начав работу (код %s). Возможно, его остановил антивирус."
                              % proc.returncode)
        time.sleep(0.1)
    proc.kill()
    raise UpdateError("Установщик не ответил за %d с. Возможно, его проверяет антивирус." % START_TIMEOUT_S)
