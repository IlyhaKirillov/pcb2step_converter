# -*- coding: utf-8 -*-
"""
Голосовой ввод без интернета (v2.9): скачиваемый пакет и связь с помощником voice.exe.

Пакет (voice.exe + модель GigaAM v4) лежит в отдельном релизе GitHub voice-<N>, в программу он не входит.
Его размер и SHA-256 — в assets/voice_package.json, поэтому одинаково проверяются и скачанный файл, и принесённый
на флешке. Ставится в %LOCALAPPDATA%\\pcb_step_plus\\voice\\<начало SHA-256> — обновления программы его не трогают.
Installer работает в фоне, окно опрашивает state/percent; Engine — запущенный помощник, окно забирает events.
Окна и кнопки — voice_ui.py, помощник — voice_pack/voice_helper.py.
"""

import ctypes
import glob
import json
import msvcrt
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile

import updater

FOLDER = os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "pcb_step_plus", "voice")


class VoiceError(RuntimeError):
    """Понятный пользователю текст."""


class Cancelled(Exception):
    pass


def load_package(path):
    """{"name", "size", "unpacked", "sha256", "url"} пакета, который подходит этой версии программы."""
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    test = os.environ.get("PCB2STEP_UPDATE_TEST", "")          # проверка без GitHub, как в updater.py
    if re.match(r"http://127\.0\.0\.1:\d+$", test):
        d["url"] = test + "/" + d["name"]
    else:
        n = re.search(r"(\d+)\.zip$", d["name"]).group(1)
        d["url"] = "https://github.com/%s/releases/download/voice-%s/%s" % (updater.REPO, n, d["name"])
    return d


def home(pkg):
    return os.path.join(FOLDER, pkg["sha256"][:12])


def installed(pkg):
    """Папка поставленного пакета или None. Метка complete пишется последней."""
    d = home(pkg)
    return d if (os.path.exists(os.path.join(d, "complete")) and os.path.exists(os.path.join(d, "voice.exe"))) else None


def _rmtree(path):
    """Удалить папку; занятые файлы (антивирус, закрывающийся помощник) — подождать."""
    for i in range(20):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            return
        time.sleep(0.25)
    raise VoiceError("Папка занята другой программой: " + path)


def remove():
    """Удалить пакет и недокачанное. Помощник должен быть уже закрыт."""
    if os.path.isdir(FOLDER):
        _rmtree(FOLDER)


class Installer:
    """state: "idle", "loading" (percent), "unpacking" (percent), "ready", "error" (error — текст)."""

    def __init__(self, pkg):
        self.pkg = pkg
        self.state, self.percent, self.error = "idle", 0, ""
        self._stop = threading.Event()

    def busy(self):
        return self.state in ("loading", "unpacking")

    def start(self, path=None):
        """Скачать и поставить; path — поставить из готового файла."""
        if self.busy():
            return
        self._stop.clear()
        self.state, self.percent, self.error = "unpacking" if path else "loading", 0, ""
        threading.Thread(target=self._run, args=(path,), daemon=True).start()

    def cancel(self):
        self._stop.set()                     # скачанное остаётся: в следующий раз загрузка продолжится

    def _run(self, path):
        lock = None
        try:
            os.makedirs(FOLDER, exist_ok=True)
            lock = open(os.path.join(FOLDER, "lock"), "w")
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise VoiceError("Голосовой ввод уже скачивается в другом окне программы.")
            need = self.pkg["unpacked"] + (0 if path else self.pkg["size"]) + (50 << 20)
            if shutil.disk_usage(FOLDER).free < need:
                raise VoiceError("Не хватает места на диске: нужно %d МБ." % (need >> 20))
            src = path or self._download()
            self.state, self.percent = "unpacking", 0
            if path and not updater.file_ok(path, self.pkg):
                raise VoiceError("Это не тот файл или он повреждён. Нужен %s из релизов программы."
                                 % self.pkg["name"])
            self._unpack(src)
            if not path:
                os.remove(src)
            for d in glob.glob(os.path.join(glob.escape(FOLDER), "*")):       # прежние пакеты и обрывки
                if os.path.isdir(d) and d != home(self.pkg):
                    shutil.rmtree(d, ignore_errors=True)
            self.state = "ready"
        except Cancelled:
            self.state = "idle"
        except Exception as e:
            text = str(e) if isinstance(e, VoiceError) else updater.error_text(e)
            self.error = text.replace("файла обновления", "голосового ввода").replace(
                "Нет доступа к папке обновлений: " + updater.FOLDER, "Нет доступа к папке: " + FOLDER)
            self.state = "error"
        finally:
            if lock:
                lock.close()

    def _download(self):
        """Скачать в <имя>.part, продолжая прошлую загрузку. Возвращает путь к проверенному файлу."""
        pkg, part = self.pkg, os.path.join(FOLDER, self.pkg["sha256"][:12] + ".part")
        for attempt in range(2):
            have = os.path.getsize(part) if os.path.exists(part) else 0
            if have > pkg["size"]:
                os.remove(part)
                have = 0
            if have < pkg["size"]:
                req = urllib.request.Request(pkg["url"], headers={"User-Agent": "pcb_step_plus"})
                if have:
                    req.add_header("Range", "bytes=%d-" % have)
                with urllib.request.urlopen(req, timeout=20) as r:
                    if have and r.status != 206:                    # сервер отдаёт с начала
                        have = 0
                    with open(part, "ab" if have else "wb") as f:
                        for block in iter(lambda: r.read(1 << 18), b""):
                            if self._stop.is_set():
                                raise Cancelled()
                            have += len(block)
                            if have > pkg["size"]:
                                break
                            f.write(block)
                            self.percent = int(100 * have / pkg["size"])
            if have < pkg["size"]:
                raise VoiceError("Связь прервалась. Нажмите ещё раз — загрузка продолжится с того же места.")
            if updater.file_ok(part, pkg):
                return part
            os.remove(part)                  # испорчен: один раз скачать заново с начала
        raise VoiceError("Файл голосового ввода скачался с ошибкой. Попробуйте ещё раз.")

    def _unpack(self, src):
        dst, new = home(self.pkg), home(self.pkg) + ".new"
        _rmtree(new)
        os.makedirs(new)
        done = 0
        with zipfile.ZipFile(src) as z:
            for i in z.infolist():
                if self._stop.is_set():
                    raise Cancelled()
                z.extract(i, new)
                done += i.file_size
                self.percent = int(100 * done / max(1, self.pkg["unpacked"]))
        open(os.path.join(new, "complete"), "w").close()
        _rmtree(dst)
        for i in range(20):
            try:
                os.rename(new, dst)
                return
            except PermissionError:          # антивирус ещё проверяет новые файлы
                time.sleep(0.25)
        raise VoiceError("Не удалось закончить установку: файлы проверяет антивирус. Попробуйте ещё раз.")


class Engine:
    """Запущенный voice.exe. events — очередь словарей от помощника; {"ev": "closed"} — он закрылся."""

    def __init__(self, folder):
        self.events = queue.Queue()
        self.ready = False
        # как в updater.launch: переменные и папка DLL нашей программы помощнику не нужны и мешают ему запуститься
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith("_PYI") and k.upper() not in ("_MEIPASS2", "TCL_LIBRARY", "TK_LIBRARY")}
        kernel = ctypes.windll.kernel32
        kernel.SetDllDirectoryW(None)
        try:
            with open(os.path.join(FOLDER, "voice.log"), "wb") as log:
                self.p = subprocess.Popen([os.path.join(folder, "voice.exe")], env=env, cwd=FOLDER,
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                          creationflags=0x08000000)               # CREATE_NO_WINDOW
        except OSError as e:
            raise VoiceError("Голосовой ввод не запустился: %s" % e)
        finally:
            if getattr(sys, "_MEIPASS", None):
                kernel.SetDllDirectoryW(sys._MEIPASS)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("ev") == "ready":
                self.ready = True
            self.events.put(e)
        self.events.put({"ev": "closed"})

    def alive(self):
        return self.p.poll() is None

    def send(self, cmd):
        try:
            self.p.stdin.write(json.dumps({"cmd": cmd}).encode() + b"\n")
            self.p.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def close(self):
        """Закрыть помощника; сам не вышел за 2 с — завершить (это наш процесс)."""
        self.send("quit")
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(2)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait(5)
