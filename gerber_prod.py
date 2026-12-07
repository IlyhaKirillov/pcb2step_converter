# -*- coding: utf-8 -*-
"""
Gerber для производства: что делается с файлами Altium после выгрузки (вкладка «Gerber»).

  1. Контур. Резонит ждёт контур платы на Mechanical 4 (вырезы внутри платы — Mechanical 3).
     У части плат BRT контур нарисован на Mechanical 1 (иногда этот слой ещё и переименован в
     «Mechanical 4», как в панелях Production-February-2026). Altium выгружает Mechanical 1, 3 и 4 —
     файлы .GM1/.GM3/.GM4 по номеру слоя, не по имени. Если в .GM4 пусто, а в .GM1 есть рисунок,
     .GM1 становится .GM4. Пустые файлы механических слоёв удаляются.
  2. Файлы переносятся в папку результата, рядом — архив <плата>_gerber.zip для загрузки на сайт.
  3. Паспорт для заказа (<плата>_паспорт.txt): размер по контуру, слои, толщина, медь,
     отверстия — то, что спрашивает форма заказа.
Altium здесь не нужен: только файлы.
"""

import glob
import math
import os
import re
import shutil
import zipfile

# файлы, которые нужны производству (в архив); остальное (отчёты .REP, .apr, .LDP) — только в папку
FAB_EXT = re.compile(r"\.(G[TB][LOSP]|G\d+|GP\d+|GM\d*|GKO|TXT|EXTREP|DRR)$", re.I)


def has_drawing(path):
    """В Gerber есть хоть одна линия или вспышка (D01/D03), а не только шапка."""
    if not path:
        return False
    try:
        with open(path, encoding="latin-1") as f:
            return re.search(r"D0?[13]\*", f.read()) is not None
    except OSError:
        return False


def _gerber_cmds(path):
    with open(path, encoding="latin-1") as f:
        text = f.read()
    m = re.search(r"%FSLAX(\d)(\d)Y", text)
    dec = int(m.group(2)) if m else 4
    inch = "%MOIN" in text
    return text, dec, inch


def outline_size(path):
    """Габариты рисунка Gerber (контура), мм: (ширина, высота) или None. Учитываются концы линий и
    выпуклости дуг (G02/G03 с I/J), толщина линии — нет (меряется по оси линии)."""
    try:
        text, dec, inch = _gerber_cmds(path)
    except OSError:
        return None
    k = (25.4 if inch else 1.0) / 10 ** dec
    x = y = 0.0
    mode = "G01"
    xs, ys = [], []
    for cmd in text.replace("\n", "").split("*"):
        g = re.match(r"(G0[123])", cmd)
        if g:
            mode = g.group(1)
        op = re.search(r"D0?([123])$", cmd)     # D01 — линия/дуга, D02 — перемещение, D03 — вспышка
        if not op or cmd.startswith("%"):
            continue
        vals = dict((a, int(v)) for a, v in re.findall(r"([XYIJ])([+-]?\d+)", cmd))
        nx = vals["X"] * k if "X" in vals else x
        ny = vals["Y"] * k if "Y" in vals else y
        if op.group(1) == "1":
            xs += [x, nx]
            ys += [y, ny]
            if mode in ("G02", "G03") and ("I" in vals or "J" in vals):
                cx, cy = x + vals.get("I", 0) * k, y + vals.get("J", 0) * k
                r = math.hypot(x - cx, y - cy)
                a0 = math.atan2(y - cy, x - cx)
                a1 = math.atan2(ny - cy, nx - cx)
                # G03 — против часовой стрелки, G02 — по часовой; одинаковые точки — полный круг
                sweep = (a1 - a0) % (2 * math.pi) if mode == "G03" else -((a0 - a1) % (2 * math.pi))
                if abs(sweep) < 1e-9:
                    sweep = 2 * math.pi
                for q in range(4):              # крайние точки окружности, попавшие в дугу
                    a = q * math.pi / 2
                    d = (a - a0) % (2 * math.pi) if sweep > 0 else (a0 - a) % (2 * math.pi)
                    if d <= abs(sweep):
                        xs.append(cx + r * math.cos(a))
                        ys.append(cy + r * math.sin(a))
        elif op.group(1) == "3":
            xs.append(nx)
            ys.append(ny)
        x, y = nx, ny
    if not xs:
        return None
    return max(xs) - min(xs), max(ys) - min(ys)


def drill_info(paths):
    """Отверстия из файлов сверловки Excellon (.TXT): {"count", "plated", "non_plated", "slots",
    "min_mm", "tools": {диаметр: число}}."""
    info = {"count": 0, "plated": 0, "non_plated": 0, "slots": 0, "min_mm": None, "tools": {}}
    for p in paths:
        try:
            with open(p, encoding="latin-1") as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        inch = any(l.startswith("INCH") for l in lines[:20])
        tools, kind, cur = {}, "plated", None
        body = False
        for l in lines:
            l = l.strip()
            if l.startswith(";TYPE="):
                kind = "non_plated" if "NON" in l.upper() else "plated"
            m = re.match(r"T(\d+)(?:F\d+)?(?:S\d+)?C([\d.]+)", l)
            if m and not body:
                d = float(m.group(2)) * (25.4 if inch else 1.0)
                tools[m.group(1).lstrip("0") or "0"] = (round(d, 3), kind)
                continue
            if l == "%" or l.startswith("M95"):
                body = True
                continue
            m = re.match(r"T(\d+)$", l)
            if body and m:
                cur = tools.get(m.group(1).lstrip("0") or "0")
                continue
            if body and cur and l[:1] in "XY":
                d, kd = cur
                info["count"] += 1
                info[kd] += 1
                info["slots"] += "G85" in l
                info["tools"][d] = info["tools"].get(d, 0) + 1
    if info["tools"]:
        info["min_mm"] = min(info["tools"])
    return info


def finish(src_dir, dest_dir, board, stack, log=print):
    """Обработать выгрузку Altium из src_dir и сложить результат в dest_dir.
    Возвращает {"folder", "zip", "passport", "passport_path", "warnings": [...]}."""
    warnings = []
    os.makedirs(dest_dir, exist_ok=True)
    # старые файлы этой платы в папке результата (повторная выгрузка) — убрать, чтобы не смешались
    for p in glob.glob(os.path.join(dest_dir, board + ".*")) + glob.glob(os.path.join(dest_dir, board + "-*")):
        if os.path.isfile(p) and (FAB_EXT.search(p) or p.lower().endswith((".rep", ".apr", ".apr_lib", ".ldp"))):
            os.remove(p)
    # Altium раскладывает по подпапкам (Gerber, NC Drill) — в результат всё одной папкой
    for p in glob.glob(os.path.join(src_dir, "**", "*"), recursive=True):
        if os.path.isfile(p) and not os.path.basename(p).lower().startswith("status report"):
            shutil.copy2(p, os.path.join(dest_dir, os.path.basename(p)))

    def mech(n):
        found = glob.glob(os.path.join(dest_dir, "%s.GM%d" % (board, n)))
        return found[0] if found else None

    gm1, gm3, gm4 = mech(1), mech(3), mech(4)
    d1, d3, d4 = has_drawing(gm1), has_drawing(gm3), has_drawing(gm4)
    if d4:
        outline = "Mechanical 4"
        if d1:
            warnings.append("Рисунок есть и на Mechanical 1, и на Mechanical 4. Контуром считается Mechanical 4 "
                            "(как у Резонита); файл .GM1 в архив не попал — проверьте, что на нём нет нужного.")
    elif d1:
        outline = "Mechanical 1 → выдан как Mechanical 4 (.GM4)"
        if gm4:
            os.remove(gm4)
        gm4 = os.path.join(dest_dir, board + ".GM4")
        os.replace(gm1, gm4)
        gm1, d1 = None, False
        log("Контур на Mechanical 1 — переименован в %s.GM4 (Резонит ждёт контур на Mechanical 4)" % board)
    else:
        outline = "не найден"
        warnings.append("На Mechanical 1 и Mechanical 4 нет рисунка. Резонит ждёт контур платы на "
                        "Mechanical 4: нарисуйте его в Altium (сейчас контур есть только в профиле платы, .GM).")
    for p, d in ((gm1, d1), (gm3, d3), (gm4, d4 or outline.startswith("Mechanical 1"))):
        if p and not d and os.path.exists(p):
            os.remove(p)                         # пустой механический слой — не нужен
    cutouts = d3

    # проверки: каждому медному слою — свой файл, есть сверловка
    files = [os.path.basename(p) for p in glob.glob(os.path.join(dest_dir, "*"))]
    fab = sorted(f for f in files if FAB_EXT.search(f) and f.lower().startswith(board.lower()))
    if d4 and d1:
        fab = [f for f in fab if not f.upper().endswith(".GM1")]      # контур — на Mechanical 4
    copper_files = [f for f in fab if re.search(r"\.(GTL|GBL|G\d+|GP\d+)$", f, re.I)]
    n_cu = stack.get("copper_layers") or 2
    if len(copper_files) != n_cu:
        warnings.append("Слоёв меди в стеке %d, а файлов меди %d (%s). Проверьте стек и выгрузку."
                        % (n_cu, len(copper_files), ", ".join(copper_files) or "нет"))
    drills = [os.path.join(dest_dir, f) for f in fab if f.upper().endswith(".TXT")]
    if not drills:
        warnings.append("Нет файла сверловки (.TXT).")

    # паспорт
    size = outline_size(gm4) if gm4 and os.path.exists(gm4) else None
    if size is None:
        prof = os.path.join(dest_dir, board + ".GM")
        size = outline_size(prof) if os.path.exists(prof) else None
    dr = drill_info(drills)
    cu = [l for l in stack.get("layers", []) if l["kind"] == "copper"]

    def side(top, bot):
        t = has_drawing(os.path.join(dest_dir, board + top))
        b = has_drawing(os.path.join(dest_dir, board + bot))
        return {(True, True): "с двух сторон", (True, False): "сверху", (False, True): "снизу"}.get((t, b), "нет")
    pas = [("Плата", board),
           ("Размер по контуру", "%.1f × %.1f мм" % size if size else "не определён"),
           ("Контур", outline + (" + вырезы на Mechanical 3" if cutouts else "")),
           ("Слоёв меди", str(stack.get("copper_layers", "?"))),
           ("Толщина (медь + диэлектрик)", "%.2f мм" % stack["core_mm"] if "core_mm" in stack else "?"),
           ("Толщина с маской", "%.2f мм" % stack["total_mm"] if "total_mm" in stack else "?"),
           ("Медь внешних слоёв", "%d мкм" % round(cu[0]["mm"] * 1000) if cu else "?"),
           ("Паяльная маска", side(".GTS", ".GBS")),
           ("Маркировка (шелкография)", side(".GTO", ".GBO")),
           ("Отверстий", "%d (металлизированных %d, без металлизации %d, пазов %d)"
            % (dr["count"], dr["plated"], dr["non_plated"], dr["slots"])),
           ("Минимальное отверстие", "%.2f мм" % dr["min_mm"] if dr["min_mm"] else "нет"),
           ("Диаметры, мм", ", ".join("%.2f×%d" % (d, n) for d, n in sorted(dr["tools"].items())) or "нет")]
    if "error" in stack:
        pas.append(("Стек слоёв", "не прочитан: " + stack["error"]))
    pas_path = os.path.join(dest_dir, board + "_паспорт.txt")
    with open(pas_path, "w", encoding="utf-8-sig") as f:
        f.write("Паспорт платы для заказа (PCB 2 STEP Converter)\n\n")
        for k, v in pas:
            f.write("%-30s %s\n" % (k + ":", v))
        f.write("\nФайлы в архиве: " + ", ".join(fab) + "\n")
        if warnings:
            f.write("\nПредупреждения:\n" + "\n".join("- " + w for w in warnings) + "\n")

    zip_path = os.path.join(dest_dir, board + "_gerber.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in fab:
            z.write(os.path.join(dest_dir, f), f)
    return {"folder": dest_dir, "zip": zip_path, "passport": pas, "passport_path": pas_path,
            "files": fab, "warnings": warnings}
