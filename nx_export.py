# -*- coding: utf-8 -*-
"""
STEP -> NX .prt через пакетный транслятор NX (STEP214UG\\step214ug.exe).

Работает только на компьютере с установленным Siemens NX и доступной лицензией:
транслятор — часть NX, при запуске он берёт лицензию NX (сервер SPLM_LICENSE_SERVER).
Результат такой же, как File » Import » STEP214 в NX: одна деталь, без навигатора
сборки, каждое тело (компонент, шелкография) выделяется отдельно.

Обёртку step214ug.cmd не используем: при ошибке она делает 'pause' и ждёт клавишу.
Переменные окружения выставляем сами так же, как она.
"""

import glob
import os
import socket
import subprocess


def find_nx():
    """Папка установки NX (UGII_BASE_DIR) с транслятором STEP214UG или None."""
    cands = []
    if os.environ.get("UGII_BASE_DIR"):
        cands.append(os.environ["UGII_BASE_DIR"])
    for pat in (r"C:\SIEMENS\NX*", r"C:\Program Files\Siemens\NX*", r"D:\SIEMENS\NX*", r"D:\Program Files\Siemens\NX*"):
        cands += sorted(glob.glob(pat), reverse=True)
    for c in cands:
        if os.path.exists(os.path.join(c, "STEP214UG", "step214ug.exe")):
            return c
    return None


def license_servers():
    """Серверы лицензий из SPLM_LICENSE_SERVER: список (host, port). Формат 'port@host;port@host'."""
    out = []
    for item in os.environ.get("SPLM_LICENSE_SERVER", "").replace(",", ";").split(";"):
        item = item.strip()
        if "@" in item:
            port, host = item.split("@", 1)
            try:
                out.append((host, int(port)))
            except ValueError:
                pass
    return out


def license_reachable(timeout=3.0):
    """True, если хотя бы один сервер лицензий отвечает (или серверы не заданы — тогда
    проверить нельзя, решит сам транслятор)."""
    servers = license_servers()
    if not servers:
        return True
    for host, port in servers:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


def step_to_prt(step_path, prt_path, nx_dir=None, log=print, timeout=3600):
    """Конвертировать STEP (AP214) в .prt. Возвращает путь к .prt."""
    nx = nx_dir or find_nx()
    if not nx:
        raise RuntimeError("Siemens NX не найден: формат PRT доступен только на компьютере с NX.")
    if not license_reachable():
        srv = ", ".join("%d@%s" % (p, h) for h, p in license_servers())
        raise RuntimeError("Сервер лицензий NX недоступен (%s). Отключите сторонние VPN, подключитесь "
                           "через BRT VPN и повторите. STEP при этом уже сохранён." % srv)
    tdir = os.path.join(nx, "STEP214UG")
    log_path = os.path.splitext(prt_path)[0] + "_nx.log"
    for p in (prt_path, log_path):
        if os.path.exists(p):
            os.remove(p)
    env = dict(os.environ)
    env.update({"UGII_BASE_DIR": nx, "STEP214UG_DIR": tdir + "\\", "ROSE_DB": tdir + "\\", "ROSE": tdir + "\\",
                "PATH": os.path.join(nx, "nxbin") + ";" + env.get("PATH", "")})
    log("NX: конвертация в PRT (%s), это несколько минут" % os.path.basename(nx))
    import time
    import altium_export
    proc = subprocess.Popen([os.path.join(tdir, "step214ug.exe"), step_path, "o=" + prt_path, "l=" + log_path,
                             "d=" + os.path.join(tdir, "step214ug.def")],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    t0 = time.time()
    while True:
        try:
            out, errb = proc.communicate(timeout=1)
            break
        except subprocess.TimeoutExpired:
            # кнопка «✕» в окне или таймаут — транслятор завершается
            if altium_export.CANCEL.is_set() or time.time() - t0 > timeout:
                proc.kill()
                proc.communicate()
                if altium_export.CANCEL.is_set():
                    raise altium_export.Cancelled("Остановлено пользователем")
                raise subprocess.TimeoutExpired(proc.args, timeout)

    err = (out + errb).decode("cp866", "replace")
    if not os.path.exists(prt_path):
        if "License" in err:
            raise RuntimeError("NX не выдал лицензию: " + " ".join(err.split())[:300])
        raise RuntimeError("Транслятор NX не создал PRT (код %d): %s" % (proc.returncode, " ".join(err.split())[:300]))
    # итог из журнала транслятора
    if os.path.exists(log_path):
        with open(log_path, encoding="cp1251", errors="replace") as f:
            for line in f:
                if "Total number of solids input" in line or "with body validation fault(s)" in line \
                        or "ending up as sheet bodies" in line:
                    log("  NX: " + line.split("-", 1)[-1].strip())
    return prt_path
