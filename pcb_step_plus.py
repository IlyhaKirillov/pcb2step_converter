# -*- coding: utf-8 -*-
"""
pcb_step_plus — проект Altium -> один STEP (AP214) одной деталью: модель платы
с цветами компонентов + шелкография (и по желанию медь). Открывается в любом CAD.

Цепочка:
  1. altium_export: Altium сам выгружает во временную папку STEP (Single Part) и Gerber;
  2. gerber + geo: шелкография из Gerber -> тела OpenCASCADE;
  3. step_merge: всё собирается в один STEP с цветами и слоями (правка текста STEP).

Командная строка (для отладки; обычный пользователь запускает окно app.py):
  python pcb_step_plus.py --project plata.PrjPcb [--pcb plata.PcbDoc] [--out папка_или_файл.step]
  python pcb_step_plus.py --step plata.step --gerber папка_gerber        # без Altium
"""

import argparse
import os
import shutil
import sys
import tempfile
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import altium_export  # noqa: E402
import geo  # noqa: E402
import gerber  # noqa: E402
import step_merge  # noqa: E402

# ---------------- Настройки по умолчанию (переопределяются settings.json) ----------------
DEFAULTS = {
    "silk_thickness_mm": 0.03,
    "copper_thickness_mm": 0.035,
    "copper": "none",               # медь внешних слоёв: "none", "open" — открытая (площадки), "all" — и под маской
    "one_body": True,               # плата с медью и шелкографией — одно тело, каждый компонент — одно тело (v2.1)
    "origin": "corner",             # начало координат (только с one_body): "corner" — угол платы снизу, "altium" — как в Altium
    "single_object": True,          # одна деталь без дерева тел
    "keep_component_curves": False,  # каркасные линии из моделей Altium
    "arc_split_deg": 10.0,
    "colors": {"Silk": [1.0, 1.0, 1.0], "Pads": [0.85, 0.68, 0.25], "Traces": [0.16, 0.50, 0.24],
               "Holes": [0.08, 0.08, 0.08]},
    "traces_lighten": 0.35,         # медь под маской = цвет платы, осветлённый на эту долю
    "via_cut_min_mm": 1.0,          # via с отверстием от стольких мм вырезаются в теле платы
    "output_name": "{board}",       # основа имени; дописываются медь (_Cu-open, _Cu-all) и формат: _214.step ...
    "formats": ["214"],             # что выпускать: "214", "242", "prt"
    "silk_mode": "surface",         # шелкография и медь: "surface" — поверхность (в разы легче), "solid" — тело
    "round_numbers": True,          # округлить числа в STEP до 1e-8 мм (~ -5 % размера)
    "nx_dir": "",                   # папка NX для PRT; пусто = найти автоматически
    "board_color": None,            # [r, g, b] 0..1 или None = как в Altium
    "thickness_check_mm": [1.5, 2.0],  # вне диапазона окно итога предупреждает красным
    "altium_exe": "",               # пусто = найти автоматически; выбор в окне важнее
    "altium_timeout_s": 900,
    "update_models": True,          # обновить 3D-модели из библиотек перед выгрузкой STEP
    "models_library": "",           # библиотека .PcbLib с приоритетом (например, BRT_Components)
    "gerber_paste": False,          # вкладка Gerber: добавить слои пасты (для трафарета)
    "gerber_bom": False,            # вкладка Gerber: BOM в xlsx вместе с Gerber
    "bom_kits": 1,                  # BOM: сколько комплектов (плат) заказывать
    "bom_reserve_pct": 10,          # BOM: запас на пассивку (R, C, L, FB), % от количества
    "bom_reserve_min": 2,           # BOM: ... но не меньше стольких штук
    "proto_tech": "lut",            # Prototype: "lut", "film" (фоторезист плёночный), "positive"
    "proto_sides": "auto",          # Prototype: "auto", "top", "bottom", "both"
    "proto_mask": False,            # Prototype (фоторезист): страница паяльной маски
    "proto_scale": 1.0,             # Prototype: масштаб шаблона (1.0 = 1:1)
    "proto_flip": False,            # Prototype: шаблон кладут тонером вверх — зеркалирование наоборот
    "proto_drill": True,            # Prototype: точки центров отверстий
    "proto_copies": 1,              # Prototype: копий каждого шаблона
}


def model_libraries(project, opt, log):
    """Список библиотек для обновления 3D-моделей: библиотеки проекта (что есть на диске),
    затем библиотека из настроек/окна — она применяется последней и имеет приоритет."""
    if not opt.get("update_models"):
        return []
    libs = []
    for p in altium_export.project_pcblibs(project):
        if os.path.exists(p):
            libs.append(p)
        else:
            log("  библиотека проекта не найдена: %s" % p)
    extra = (opt.get("models_library") or "").strip()
    if extra:
        if os.path.exists(extra):
            libs = [l for l in libs if os.path.normcase(l) != os.path.normcase(extra)] + [os.path.normpath(extra)]
        else:
            log("  ВНИМАНИЕ: указанная библиотека не найдена: %s" % extra)
    if not libs:
        log("  библиотек для обновления 3D-моделей нет — модели будут как в плате")
    for l in libs:
        log("  3D-модели из: %s" % l)
    return libs

GERBER_EXT = {
    "silk_top": ["GTO"], "silk_bot": ["GBO"],
    "mask_top": ["GTS"], "mask_bot": ["GBS"],
    "cu_top": ["GTL"], "cu_bot": ["GBL"],
    "outline": ["GM", "GKO", "GM1"],
}


class Logger:
    def __init__(self, sink=print):
        self.t0 = time.time()
        self.sink = sink

    def __call__(self, msg):
        self.sink("[%6.1f s] %s" % (time.time() - self.t0, msg))


def find_gerbers(folder):
    files = {f.upper().rsplit(".", 1)[-1]: os.path.join(folder, f)
             for f in os.listdir(folder) if "." in f}
    out = {}
    for key, exts in GERBER_EXT.items():
        for e in exts:
            if e in files:
                out[key] = files[e]
                break
    return out


def find_board(sf):
    """Плата = представление с наибольшей площадью в плане и толщиной до 5 мм."""
    best = None
    for rep, _ in sf.product_parts():
        bb = step_merge.rep_bbox(sf, rep)
        if not bb:
            continue
        area = (bb[3] - bb[0]) * (bb[4] - bb[1])
        thick = bb[5] - bb[2]
        if thick <= 5.0 and (best is None or area > best[0]):
            best = (area, rep, bb)
    if best is None:
        raise RuntimeError("В STEP не найдена плата")
    return best[1], best[2]


def board_planes(board):
    """Верхняя и нижняя плоскость платы: (z_top, грань_в_z0), (z_bot, грань_в_z0)."""
    flat = [f for f in geo.faces(board) if geo.is_plane(f) and abs(geo.normal_z(f)) > 0.999]
    top = max((f for f in flat if geo.normal_z(f) > 0), key=geo.area)
    bot = max((f for f in flat if geo.normal_z(f) < 0), key=geo.area)
    zt, zb = geo.bbox(top)[2], geo.bbox(bot)[2]
    return (zt, geo.up(geo.as_face(geo.translate(top, 0, 0, -zt)))), \
           (zb, geo.up(geo.as_face(geo.translate(bot, 0, 0, -zb))))


def layer2d(path, shift):
    sh = gerber.build_faces(gerber.parse_file(path))
    if sh is not None and (abs(shift[0]) > 1e-6 or abs(shift[1]) > 1e-6):
        sh = geo.translate(sh, shift[0], shift[1], 0)
    return sh


def clean(shape, arc_deg):
    if shape is None or shape.IsNull() or not geo.faces(shape):
        return None
    return gerber.split_long_arcs(gerber.merge_faces(shape), arc_deg)


def extrude(shape2d, z0, t):
    """Плоские грани (z = 0) -> тела от z0 до z0 + t."""
    solids = [geo.extrude(geo.translate(f, 0, 0, z0), t) for f in geo.faces(shape2d)]
    return geo.compound(solids)


def surface(shape2d, z, facing_up):
    """Плоские грани (z = 0) -> одна оболочка-поверхность на высоте z.
    Все надписи стороны — одно тело. У поверхности нет боковых стенок, поэтому
    она в разы легче тела той же формы (замер на VCU: 10.7 МБ против 88.5 МБ)."""
    fs = []
    for f in geo.faces(shape2d):
        g = geo.as_face(geo.translate(f, 0, 0, z))
        fs.append(g if facing_up else geo.as_face(g.Reversed()))   # снизу нормаль вниз
    return geo.shell(fs)


def via_holes(vias, z0, t):
    """Цилиндры отверстий via от z0 толщиной t (для выреза из тела платы)."""
    return [geo.extrude(geo.translate(geo.disk(x, y, h), 0, 0, z0), t) for x, y, h, _ in vias]


class BoardBroken(RuntimeError):
    """Тело платы после впечатывания слоёв некорректно: в CAD оно пропало бы или стало поверхностью."""


def build(step_path, gerber_dir, out_path, name, opt, log, vias=()):
    """STEP из Altium + папка Gerber -> итоговый STEP.
    vias — [(x, y, отверстие, диаметр)] мм (altium_export.read_vias): Altium их в STEP не вырезает."""
    tmp = tempfile.mkdtemp(prefix="pcb_step_plus_")
    try:
        log("Чтение STEP платы")
        sf = step_merge.StepFile(step_path)
        rep, bb = find_board(sf)
        log("  плата: %.1f x %.1f мм, толщина %.2f мм" % (bb[3] - bb[0], bb[4] - bb[1], bb[5] - bb[2]))
        bpath = os.path.join(tmp, "board.step")
        step_merge.extract_rep(sf, rep, bpath)
        altium_rgb = step_merge.rep_color(sf, rep)
        del sf
        board = geo.read_step(bpath)
        (zt, top2d), (zb, bot2d) = board_planes(board)
        if opt.get("one_body") and not geo.is_valid(board):
            # Тело платы Altium бывает некорректным (VCU_2027: паз из трёх касающихся вырезов).
            # Старый путь отдаёт его как есть — NX чинит сам; после впечатывания такое тело не читается
            # ни OpenCASCADE, ни NX (становится листовым). Плата — выдавленный контур, поэтому строим её
            # заново из нижней грани (касающиеся вырезы сливаются) и сверяем объём.
            prism = geo.board_prism(bot2d, zb, zt - zb)
            v0, v1 = geo.volume(board), geo.volume(prism)
            if geo.is_valid(prism) and abs(v1 - v0) <= 0.005 * abs(v0):
                board = prism
                log("  тело платы Altium некорректно — построено заново по контуру (объём совпал)")
            else:
                log("  ВНИМАНИЕ: тело платы Altium некорректно, исправить не удалось (объём %.0f против %.0f мм3)"
                    % (v1, v0))

        gb = find_gerbers(gerber_dir)
        if "silk_top" not in gb and "silk_bot" not in gb:
            raise RuntimeError("Нет файлов шелкографии (.GTO/.GBO) в " + gerber_dir)

        shift = (0.0, 0.0)
        if "outline" in gb:
            ob = gerber.bounds(gerber.parse_file(gb["outline"]))
            if abs((ob[2] - ob[0]) - (bb[3] - bb[0])) > 0.5 or abs((ob[3] - ob[1]) - (bb[4] - bb[1])) > 0.5:
                log("  ВНИМАНИЕ: размер контура Gerber и платы STEP различается, сдвиг не применяю")
            else:
                shift = (bb[0] - ob[0], bb[1] - ob[1])

        colors = opt["colors"]
        layers = []
        vias = [v for v in vias if v[2] > 0]
        big = [v for v in vias if v[2] >= opt.get("via_cut_min_mm", 1.0)]
        small = [v for v in vias if v[2] < opt.get("via_cut_min_mm", 1.0)]
        as_surface = opt.get("silk_mode", "surface") == "surface"
        cu_mode = copper_mode(opt)
        # медь под маской — цвета платы, но светлее (как на настоящей плате); нет цвета — colors.Traces
        base_rgb = opt.get("board_color") or altium_rgb
        traces_rgb = lighter(base_rgb, opt.get("traces_lighten", 0.35)) if base_rgb else colors["Traces"]

        one = opt.get("one_body", False)
        regions = []        # one_body: (приоритет, грани на поверхности платы, цвет)
        PRIORITY = ("Silk", "Copper_Top_Pads", "Copper_Bottom_Pads", "Copper_Top_Traces",
                    "Copper_Bottom_Traces", "Via")

        def add_layer(lname, shape, z0, t, color, up=1, as_surface=False):
            if shape is None:
                return
            if one:
                # участок впечатывается прямо в грань платы (z = поверхность платы)
                fs = [geo.as_face(geo.translate(f, 0, 0, zt if up > 0 else zb)) for f in geo.faces(shape)]
                prio = next(k for k, p in enumerate(PRIORITY) if lname.startswith(p))
                regions.append((prio, fs, tuple(color)))
                log("  %s: %d контуров" % (lname, len(fs)))
                return
            if as_surface:
                # поверхность на внешней стороне слоя: сверху z0 + t, снизу z0
                comp = surface(shape, z0 + t if up > 0 else z0, up > 0)
                what = "поверхность, %d контуров" % len(geo.faces(comp))
            else:
                comp = extrude(shape, z0, t)
                what = "%d тел" % geo.solids(comp)
            p = os.path.join(tmp, lname + ".step")
            geo.write_step(comp, p)
            layers.append({"path": p, "name": lname, "rgb": tuple(color)})
            log("  %s: %s" % (lname, what))

        board_rgb = opt.get("board_color")          # None = цвет как в Altium
        drop_rep = None
        if big:
            # крупные via (крепёж) — настоящие отверстия: тело платы режется и заменяет тело Altium
            log("Отверстия via в плате: %d (от %.1f мм)" % (len(big), opt.get("via_cut_min_mm", 1.0)))
            cut_board = geo.cut(board, via_holes(big, zb - 1.0, zt - zb + 2.0))
            if one:
                board = cut_board
            p = os.path.join(tmp, "Board.step")
            geo.write_step(cut_board, p)
            layers.append({"path": p, "name": "Board", "rgb": tuple(board_rgb or altium_rgb or (0.0, 0.5, 0.0))})
            drop_rep = rep
        if not one:
            del board
        if vias:
            # медь и шелкография не заходят в отверстия via
            holes2d = [geo.disk(x, y, h) for x, y, h, _ in vias]
            top2d, bot2d = geo.cut(top2d, holes2d), geo.cut(bot2d, holes2d)
        for side in ("top", "bot"):
            plane2d = top2d if side == "top" else bot2d
            z_surf = zt if side == "top" else zb
            up = 1 if side == "top" else -1
            suffix = "Top" if side == "top" else "Bottom"
            mask = layer2d(gb["mask_" + side], shift) if "mask_" + side in gb else None
            z_silk = z_surf
            if cu_mode != "none" and "cu_" + side in gb:
                # Медь поверхностью на высоте cu_t над платой (как шелкография: без боковых стенок,
                # файл в разы легче). Открытая медь = медь в окнах маски; под маской — остальная.
                log("Медь " + suffix)
                cu_t = opt["copper_thickness_mm"]
                arc = opt["arc_split_deg"]
                cu = clean(geo.common(layer2d(gb["cu_" + side], shift), plane2d), arc)
                if cu is not None and mask is not None:
                    pads = clean(geo.common(cu, mask), arc)
                    traces = clean(geo.cut(cu, mask), arc) if cu_mode == "all" else None
                else:
                    pads, traces = cu, None         # нет маски — вся медь открыта
                z0 = z_surf if up > 0 else z_surf - cu_t
                add_layer("Copper_%s_Pads" % suffix, pads, z0, cu_t, colors["Pads"], up, as_surface)
                add_layer("Copper_%s_Traces" % suffix, traces, z0, cu_t, traces_rgb, up, as_surface)
                if small:
                    # мелкие via в теле платы не режем (их сотни — тяжело): тёмный диск на месте отверстия
                    dots = geo.compound([geo.disk(x, y, h) for x, y, h, _ in small])
                    add_layer("Via_Holes_%s" % suffix, dots, z0, cu_t, colors.get("Holes", (0.08, 0.08, 0.08)),
                              up, as_surface)
                z_silk = z_surf + up * cu_t
            if "silk_" + side in gb:
                log("Шелкография " + suffix)
                silk = layer2d(gb["silk_" + side], shift)
                if silk is not None and mask is not None:
                    silk = geo.cut(silk, mask)          # на открытых площадках краски нет
                silk = clean(geo.common(silk, plane2d), opt["arc_split_deg"]) if silk is not None else None
                t = opt["silk_thickness_mm"]
                z0 = z_silk if up > 0 else z_silk - t
                add_layer("Silk_" + suffix, silk, z0, t, colors["Silk"], up, as_surface)

        if one:
            try:
                build_one_body(step_path, board, regions, bb, tuple(board_rgb or altium_rgb or (0.0, 0.5, 0.0)),
                               out_path, name, opt, log, tmp)
            except BoardBroken as e:
                # испорченную плату не отдаём: лучше тяжёлый файл с целой платой
                w = ("Оптимизация не удалась (%s): файл собран без неё — плата целая, но тел больше, "
                     "а начало координат как в Altium." % e)
                log("  ВНИМАНИЕ: " + w)
                res = build(step_path, gerber_dir, out_path, name, dict(opt, one_body=False), log, vias)
                return dict(res, warnings=[w] + res.get("warnings", []))
            thickness = zt - zb
            log("Готово: %s (%.1f МБ), толщина платы %.2f мм"
                % (out_path, os.path.getsize(out_path) / 1e6, thickness))
            return {"path": out_path, "thickness_mm": thickness}
        log("Сборка итогового STEP")
        step_merge.merge(step_path, layers, out_path, name,
                         single_rep=opt["single_object"], drop_curves=not opt["keep_component_curves"],
                         board_rep=rep, board_rgb=tuple(board_rgb) if board_rgb else None, drop_rep=drop_rep,
                         round_numbers=opt.get("round_numbers", True))
        thickness = zt - zb
        log("Готово: %s (%.1f МБ), толщина платы %.2f мм" % (out_path, os.path.getsize(out_path) / 1e6, thickness))
        return {"path": out_path, "thickness_mm": thickness}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def build_one_body(step_path, board, regions, bb, board_rgb, out_path, name, opt, log, tmp):
    """Режим «одно тело» (v2.1): медь, шелкография и via впечатываются цветными участками в грани
    платы (одно тело), тела каждой детали STEP Altium сливаются в одно, всё пишется через XCAF
    одной деталью с цветом граней. Начало координат — угол платы снизу (opt["origin"] = "corner")."""
    regions = [(fs, rgb) for _, fs, rgb in sorted(regions, key=lambda r: r[0])]
    log("Плата одним телом: впечатывание %d контуров" % sum(len(fs) for fs, _ in regions))
    try:
        solid, cols = geo.imprint(board, regions, board_rgb)
    except Exception as e:
        raise BoardBroken("впечатывание: %s" % e)
    log("  плата: %d граней" % len(cols))
    if geo.shortest_edge(solid) < 2e-5:              # точность NX — 1e-5 мм: такая плата в NX не рисуется
        raise BoardBroken("в контурах остались рёбра короче точности NX")
    log("  проверка платы: запись в STEP и чтение обратно")
    rounding = opt.get("round_numbers", True)
    if not geo.solid_after_step(solid, os.path.join(tmp, "board_check.step"),
                                lambda p: step_merge.StepFile(p).write(p, round_numbers=rounding)):
        raise BoardBroken("тело платы после впечатывания некорректно")
    log("Компоненты: слияние тел каждой модели")
    doc, parts = geo.read_step_parts(step_path)
    comps, fused, failed = [], 0, 0
    for bodies, fcols, b in parts:
        if (all(abs(b[i] - bb[i]) < 0.05 for i in (0, 1, 3, 4)) and b[5] - b[2] <= 5.0):
            continue                                # тело платы Altium — заменено своим
        try:
            nb, nc = geo.fuse_part(bodies, fcols)
            if len(nb) < len(bodies):
                fused += 1
        except Exception as e:
            nb, nc = bodies, fcols
            failed += 1
            log("  ВНИМАНИЕ: тела модели у x=%.1f, y=%.1f не слились (%s) — оставлены как есть"
                % ((b[0] + b[3]) / 2, (b[1] + b[4]) / 2, e))
        comps.append((nb, nc))
    log("  моделей %d, слито из нескольких тел %d, не слилось %d, тел всего %d"
        % (len(comps), fused, failed, 1 + sum(len(p[0]) for p in comps)))
    offset = (0.0, 0.0, 0.0)
    if opt.get("origin", "corner") == "corner":
        offset = (-bb[0], -bb[1], -bb[2])
        log("Начало координат: угол платы снизу (сдвиг %.3f, %.3f, %.3f мм)" % offset)
    raw = os.path.join(tmp, "one_body.step")
    log("Запись STEP")
    geo.write_step_parts(raw, [([solid], cols)] + comps, name, offset)
    del doc
    n, bare = step_merge.dedupe_styles(raw, out_path, round_numbers=opt.get("round_numbers", True))
    log("  цветов: %d" % n)
    if bare:
        log("  ВНИМАНИЕ: граней без цвета: %d — в CAD они будут серыми" % bare)


def _altium_exe(opt):
    x2 = opt.get("altium_exe") or altium_export.find_altium()
    if not x2:
        raise RuntimeError("Не найден Altium Designer (X2.EXE). Укажите путь в настройках.")
    if not os.path.isfile(x2):
        raise RuntimeError("Не найден файл Altium Designer:\n%s\n\nВыберите другую версию Altium "
                           "или укажите путь к X2.EXE вручную." % x2)
    if altium_export.altium_running():
        raise RuntimeError("Altium Designer уже запущен. Сохраните работу и закройте его: "
                           "программа сама откроет и закроет Altium.")
    return x2


def altium_stage(x2, project, pcb, work, opt, log):
    """Этап 1: выгрузка STEP и Gerber из Altium во временную папку work."""
    log("Выгрузка из Altium (окно Altium откроется и закроется само)")
    libs = model_libraries(project, opt, log)
    return altium_export.run(x2, project, pcb, work, copper=copper_mode(opt) != "none",
                             timeout=opt["altium_timeout_s"], log=log, libs=libs)


COPPER_MODES = ("none", "open", "all")


def copper_mode(opt):
    """Режим меди из opt["copper"]: старые settings.json хранят true/false (true = вся медь)."""
    v = opt.get("copper")
    if v is True:
        return "all"
    return v if v in COPPER_MODES else "none"


def lighter(rgb, k=0.25):
    """Цвет rgb, осветлённый на долю k (медь под маской видна светлее платы)."""
    return [c + (1.0 - c) * k for c in rgb]


def board_name(pcb):
    return os.path.splitext(os.path.basename(pcb))[0]


def run_project(project, pcb, out, opt, log):
    """Полная цепочка: проект Altium -> итоговые файлы (одна плата)."""
    x2 = _altium_exe(opt)
    work = tempfile.mkdtemp(prefix="pcb_step_plus_altium_")
    try:
        step, gdir = altium_stage(x2, project, pcb, work, opt, log)
        out_dir = out or os.path.dirname(project)
        return build_formats(step, gdir, out_dir, board_name(pcb), opt, log, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


STOPPED = "не выполнено: выгрузка остановлена кнопкой «✕»"


def _stopped(results, i, status, e=None):
    """Плата i не сделана из-за остановки. Если STEP уже сохранён (остановлен только NX), это пишется."""
    msg = STOPPED
    if e is not None and "Уже сохранено" in str(e):
        # остановка внутри сборки бывает только перед NX или во время NX: STEP есть, PRT нет
        msg = ("не закончено: NX PRT не сделан, выгрузка остановлена кнопкой «✕»\n\nУже сохранено:"
               + str(e).split("Уже сохранено:", 1)[1])
    results[i] = {"error": msg, "cancelled": True}
    status(i, "cancelled")


def _wait_altium_closed(seconds=60):
    """Altium после выхода ещё несколько секунд висит в процессах — ждём перед следующей платой."""
    t0 = time.time()
    while time.time() - t0 < seconds:
        if not altium_export.altium_running():
            return True
        time.sleep(2)
    return False


def run_batch(jobs, out, opt, log, status=lambda i, state, info=None: None):
    """Несколько плат подряд. jobs — список (проект, плата).

    Altium работает только по одной плате за раз (два экземпляра с автоматизацией
    ненадёжны), поэтому этап Altium идёт по очереди. Сборка STEP (этап 2) идёт в
    отдельном потоке, пока Altium выгружает следующую плату.
    Ошибка одной платы не останавливает остальные.

    status(i, state, info) вызывается при смене состояния платы i:
      "altium", "build", "done" (info = результат build_formats), "error" (info = текст).
    Возвращает список: для каждой платы {"paths", "thickness_mm"} или {"error": текст}.
    """
    from concurrent.futures import ThreadPoolExecutor
    x2 = _altium_exe(opt)
    results = [None] * len(jobs)
    pool = ThreadPoolExecutor(max_workers=1)     # одна сборка за раз: OCP грузит процессор и память

    def build_job(i, project, board, step, gdir, work, blog, jopt):
        if altium_export.CANCEL.is_set():
            _stopped(results, i, status)
            shutil.rmtree(work, ignore_errors=True)
            return
        status(i, "build")
        try:
            out_dir = out or os.path.dirname(project)
            results[i] = build_formats(step, gdir, out_dir, board, jopt, blog, work)
            status(i, "done", results[i])
        except Exception as e:
            if altium_export.CANCEL.is_set():
                blog("Остановлено: " + str(e).splitlines()[0])
                _stopped(results, i, status, e)
                return
            blog(traceback.format_exc())
            results[i] = {"error": str(e)}
            status(i, "error", str(e))
        finally:
            shutil.rmtree(work, ignore_errors=True)

    try:
        for i, (project, pcb) in enumerate(jobs):
            board = board_name(pcb)
            blog = (lambda b: (lambda m: log("[%s] %s" % (b, m))))(board)
            jopt = dict(opt)
            if opt.get("board_colors"):                  # окно: свой цвет у каждой платы
                jopt["board_color"] = opt["board_colors"][i]
            if altium_export.CANCEL.is_set():
                _stopped(results, i, status)
                continue
            if i > 0 and not _wait_altium_closed():
                msg = "Altium не закрылся после предыдущей платы — выгрузка пропущена"
                results[i] = {"error": msg}
                status(i, "error", msg)
                continue
            status(i, "altium")
            work = tempfile.mkdtemp(prefix="pcb_step_plus_altium_")
            try:
                step, gdir = altium_stage(x2, project, pcb, work, jopt, blog)
            except Exception as e:
                shutil.rmtree(work, ignore_errors=True)
                if altium_export.CANCEL.is_set():
                    _stopped(results, i, status)
                    continue
                blog(traceback.format_exc())
                results[i] = {"error": str(e)}
                status(i, "error", str(e))
                continue
            pool.submit(build_job, i, project, board, step, gdir, work, blog, jopt)
    finally:
        pool.shutdown(wait=True)
    return results


def prt_path_for(step, out=None):
    """PRT для файла STEP: в папке out или рядом со STEP, с тем же именем."""
    name = os.path.splitext(os.path.basename(step))[0] + ".prt"
    return os.path.join(out or os.path.dirname(step), name)


def run_prt_batch(steps, out, opt, log, status=lambda i, state, info=None: None):
    """Раздел STEP → PRT: готовые файлы STEP по очереди переводятся транслятором NX, без Altium.

    status(i, state, info): "nx", "done" (info = {"paths": [prt]}), "error", "cancelled".
    Возвращает список: {"paths": [prt]} или {"error": текст}.
    """
    import nx_export
    results = [None] * len(steps)
    for i, step in enumerate(steps):
        blog = (lambda b: (lambda m: log("[%s] %s" % (b, m))))(os.path.basename(step))
        if altium_export.CANCEL.is_set():
            _stopped(results, i, status)
            continue
        status(i, "nx")
        prt = prt_path_for(step, out)
        try:
            nx_export.step_to_prt(step, prt, nx_dir=opt.get("nx_dir") or None, log=blog)
            blog("NX PRT: %s (%.1f МБ)" % (prt, os.path.getsize(prt) / 1e6))
            results[i] = {"paths": [prt]}
            status(i, "done", results[i])
        except Exception as e:
            if altium_export.CANCEL.is_set():
                blog("Остановлено: " + str(e).splitlines()[0])
                _stopped(results, i, status)
                continue
            blog(traceback.format_exc())
            results[i] = {"error": str(e)}
            status(i, "error", str(e))
    return results


def production_dir(project, board, out):
    """Папка Gerber платы: <out>\\<плата>_Gerber или, если папка не задана,
    <папка проекта>\\Production\\<плата>_Gerber. Суффикс — чтобы папка не путалась с папкой проекта
    с тем же именем (выгрузка рядом с проектами, например в GitFiles)."""
    return os.path.join(out or os.path.join(os.path.dirname(os.path.abspath(project)), "Production"),
                        board + "_Gerber")


def run_production_batch(jobs, out, opt, log, status=lambda i, state, info=None: None):
    """Gerber и сверловка для производства по очереди для каждой платы (вкладка «Gerber»).
    Сборки STEP нет — только Altium и обработка файлов (gerber_prod). Ошибка одной платы не
    останавливает остальные. status(i, state, info): "altium", "done" (info — результат), "error".
    Возвращает для каждой платы результат gerber_prod.finish или {"error": текст}.
    С opt["gerber_bom"] — ещё BOM платы (результат: "bom" — итог bom.make_board_bom), а для нескольких
    плат — общий лист закупки (результат: "purchase" — путь, у каждой платы, что в него вошла)."""
    import gerber_prod
    import bom
    x2 = _altium_exe(opt)
    results = [None] * len(jobs)
    boms = []                   # (плата, позиции) для листа закупки
    for i, (project, pcb) in enumerate(jobs):
        board = board_name(pcb)
        blog = (lambda b: (lambda m: log("[%s] %s" % (b, m))))(board)
        if altium_export.CANCEL.is_set():
            _stopped(results, i, status)
            continue
        if i > 0 and not _wait_altium_closed():
            results[i] = {"error": "Altium не закрылся после предыдущей платы — выгрузка пропущена"}
            status(i, "error", results[i]["error"])
            continue
        status(i, "altium")
        work = tempfile.mkdtemp(prefix="pcb_step_plus_gerber_")
        try:
            stack = altium_export.pcb_stack(pcb)
            codes = altium_export.prod_plot_codes(stack, paste=opt.get("gerber_paste", False))
            blog("Выгрузка Gerber и сверловки из Altium (окно Altium откроется и закроется само)")
            comp_file = os.path.join(work, "components.txt") if opt.get("gerber_bom") else None
            src = altium_export.run_production(x2, project, pcb, work, codes,
                                               timeout=opt["altium_timeout_s"], log=blog, bom_path=comp_file)
            dest = production_dir(project, board, out)
            results[i] = gerber_prod.finish(src, dest, board, stack, blog)
            results[i]["warnings"] = altium_export.read_health(work) + results[i]["warnings"]
            if comp_file:
                try:
                    b = bom.make_board_bom(comp_file, project, dest, board, opt, blog)
                except PermissionError:
                    b = {"path": None, "rows": [], "warnings": [
                        "BOM: файл %s_BOM.xlsx открыт в Excel — закройте его и выгрузите заново." % board]}
                results[i]["bom"] = b
                results[i]["warnings"] += b["warnings"]
                if b["path"]:
                    boms.append((i, board, b["rows"]))
            blog("Готово: " + results[i]["zip"])
            for w in results[i]["warnings"]:
                blog("ВНИМАНИЕ: " + w)
            status(i, "done", results[i])
        except Exception as e:
            if altium_export.CANCEL.is_set():
                _stopped(results, i, status)
                continue
            blog(traceback.format_exc())
            results[i] = {"error": str(e)}
            status(i, "error", str(e))
        finally:
            shutil.rmtree(work, ignore_errors=True)
    if len(boms) > 1:
        # общий лист закупки: в папке выгрузки или рядом с папками плат первого проекта (Production)
        first = next(r for r in results if r and r.get("bom", {}).get("path"))
        path = os.path.join(out or os.path.dirname(first["folder"]), "BOM_закупка.xlsx")
        try:
            bom.write_purchase(path, [(b, rows) for _, b, rows in boms], opt)
            log("Лист закупки по всем платам: " + path)
            for i, _, _ in boms:
                results[i]["purchase"] = path
        except PermissionError:
            log("ВНИМАНИЕ: %s открыт в Excel — лист закупки не записан" % path)
    return results


def proto_path(project, board, out, tech):
    """PDF шаблонов: <out или папка проекта\\Production>\\<плата>_Prototype\\<плата>_<технология>.pdf."""
    base = out or os.path.join(os.path.dirname(os.path.abspath(project)), "Production")
    suffix = {"lut": "LUT", "film": "photoresist-neg", "positive": "photoresist-pos"}[tech]
    return os.path.join(base, board + "_Prototype", "%s_%s.pdf" % (board, suffix))


def proto_opt(opt):
    """Настройки шаблонов для proto_pdf из общих настроек."""
    return {"tech": opt.get("proto_tech", "lut"), "sides": opt.get("proto_sides", "auto"),
            "mask": bool(opt.get("proto_mask")), "scale": float(opt.get("proto_scale", 1.0)),
            "flip": bool(opt.get("proto_flip")), "drill_marks": bool(opt.get("proto_drill", True)),
            "copies": int(opt.get("proto_copies", 1))}


def run_proto_batch(jobs, out, opt, log, status=lambda i, state, info=None: None):
    """Раздел Gerber -> Prototype: для каждой платы Altium выгружает Gerber и сверловку во временную
    папку, из них — PDF шаблонов для ЛУТ или фоторезиста (proto_pdf). status: "altium", "build",
    "done", "error". Результат платы — итог proto_pdf.build ({"pdf", "pages", "sides", ...})."""
    import proto_pdf
    x2 = _altium_exe(opt)
    popt = proto_opt(opt)
    results = [None] * len(jobs)
    for i, (project, pcb) in enumerate(jobs):
        board = board_name(pcb)
        blog = (lambda b: (lambda m: log("[%s] %s" % (b, m))))(board)
        if altium_export.CANCEL.is_set():
            _stopped(results, i, status)
            continue
        if i > 0 and not _wait_altium_closed():
            results[i] = {"error": "Altium не закрылся после предыдущей платы — выгрузка пропущена"}
            status(i, "error", results[i]["error"])
            continue
        status(i, "altium")
        work = tempfile.mkdtemp(prefix="pcb_step_plus_proto_")
        try:
            stack = altium_export.pcb_stack(pcb)
            codes = altium_export.prod_plot_codes(stack)
            blog("Выгрузка Gerber и сверловки из Altium (окно Altium откроется и закроется само)")
            src = altium_export.run_production(x2, project, pcb, work, codes,
                                               timeout=opt["altium_timeout_s"], log=blog)
            status(i, "build")
            dest = proto_path(project, board, out, popt["tech"])
            results[i] = proto_pdf.build(src, dest, board, popt, blog)
            results[i]["warnings"] = altium_export.read_health(work) + results[i]["warnings"]
            blog("Готово: " + dest)
            for w in results[i]["warnings"]:
                blog("ВНИМАНИЕ: " + w)
            status(i, "done", results[i])
        except PermissionError:
            results[i] = {"error": "PDF открыт в другой программе — закройте его и выгрузите заново."}
            status(i, "error", results[i]["error"])
        except Exception as e:
            if altium_export.CANCEL.is_set():
                _stopped(results, i, status)
                continue
            blog(traceback.format_exc())
            results[i] = {"error": str(e)}
            status(i, "error", str(e))
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return results


def assembly_path(project, board, out):
    """HTML сборки: <out или папка проекта\\Production>\\<проект>_Assembly\\<плата>_Assembly.html."""
    prj_name = os.path.splitext(os.path.basename(project))[0]
    base = out or os.path.join(os.path.dirname(os.path.abspath(project)), "Production")
    import assembly
    return os.path.join(base, assembly.safe_name(prj_name) + "_Assembly",
                        assembly.safe_name(board) + "_Assembly.html")


def run_assembly_batch(jobs, out, opt, log, status=lambda i, state, info=None: None):
    """Раздел Assembly: для каждой платы один запуск Altium (Gerber, сверловка, STEP, компоненты,
    площадки), затем HTML-помощник пайки (assembly.py). status: "altium", "build", "done", "error".
    Результат платы: {"html": путь, "lines": позиций, "count": компонентов, "warnings": [...]}."""
    import assembly
    x2 = _altium_exe(opt)
    results = [None] * len(jobs)
    for i, (project, pcb) in enumerate(jobs):
        board = board_name(pcb)
        blog = (lambda b: (lambda m: log("[%s] %s" % (b, m))))(board)
        if altium_export.CANCEL.is_set():
            _stopped(results, i, status)
            continue
        if i > 0 and not _wait_altium_closed():
            results[i] = {"error": "Altium не закрылся после предыдущей платы — выгрузка пропущена"}
            status(i, "error", results[i]["error"])
            continue
        status(i, "altium")
        work = tempfile.mkdtemp(prefix="pcb_step_plus_asm_")
        try:
            stack = altium_export.pcb_stack(pcb)
            codes = altium_export.prod_plot_codes(stack)
            blog("Выгрузка Gerber, сверловки, STEP и компонентов из Altium "
                 "(окно Altium откроется и закроется само)")
            comp_file = os.path.join(work, "components.txt")
            asm_file = os.path.join(work, "assembly.txt")
            src = altium_export.run_production(x2, project, pcb, work, codes, timeout=opt["altium_timeout_s"],
                                               log=blog, bom_path=comp_file, asm_path=asm_file, step=True,
                                               libs=model_libraries(project, opt, blog))
            if not os.path.exists(asm_file):
                raise RuntimeError("Altium не записал площадки компонентов (журнал выше)")
            step = altium_export.find_step(src)
            if not step:
                blog("ВНИМАНИЕ: Altium не создал STEP — HTML будет без картинок компонентов и 3D")
            status(i, "build")
            jopt = dict(opt)
            colors = opt.get("board_colors")
            if colors:
                jopt["board_color"] = colors[i]
            blog("Сборка HTML")
            data, warnings = assembly.build_data(src, step, asm_file, comp_file, project, board, jopt, blog)
            warnings = altium_export.read_health(work) + warnings
            dest = assembly_path(project, board, out)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            assembly.write_html(data, dest)
            n = sum(len(l["des"]) for l in data["lines"])
            results[i] = {"html": dest, "lines": len(data["lines"]), "count": n, "warnings": warnings}
            blog("Готово: %s (%.1f МБ, позиций %d, компонентов %d)"
                 % (dest, os.path.getsize(dest) / 1e6, len(data["lines"]), n))
            for w in warnings:
                blog("ВНИМАНИЕ: " + w)
            status(i, "done", results[i])
        except Exception as e:
            if altium_export.CANCEL.is_set():
                _stopped(results, i, status)
                continue
            blog(traceback.format_exc())
            results[i] = {"error": str(e)}
            status(i, "error", str(e))
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return results


# режим меди в имени файла (без меди — как раньше): ПЛАТА_Cu-open_214.step
COPPER_SUFFIX = {"none": "", "open": "_Cu-open", "all": "_Cu-all"}


def output_paths(out_dir, board, opt):
    """Пути результатов по выбранным форматам: {"214": ..., "242": ..., "prt": ...}."""
    base = os.path.join(out_dir, opt["output_name"].format(board=board)) + COPPER_SUFFIX[copper_mode(opt)]
    names = {"214": base + "_214.step", "242": base + "_242.step", "prt": base + ".prt"}
    return {f: names[f] for f in opt.get("formats", ["214"]) if f in names}


def build_formats(step, gdir, out_dir, board, opt, log, work):
    """Собрать STEP AP214 и из него — выбранные форматы. Возвращает
    {"paths": [пути], "thickness_mm": ..., "warnings": [...]}."""
    targets = output_paths(out_dir, board, opt)
    if not targets:
        raise RuntimeError("Не выбран ни один формат")
    p214 = targets.get("214") or os.path.join(work, board + "_214.step")
    # via пишет скрипт Altium в папку выгрузки (work); при отладке через --step файла нет
    res = build(step, gdir, p214, board, opt, log, altium_export.read_vias(os.path.join(work, "vias.txt")))
    warnings = altium_export.read_health(work) + res.get("warnings", [])
    paths = [p214] if "214" in targets else []
    if "242" in targets:
        step_merge.to_ap242(p214, targets["242"])
        log("STEP AP242: %s (%.1f МБ)" % (targets["242"], os.path.getsize(targets["242"]) / 1e6))
        paths.append(targets["242"])
    if "prt" in targets:
        import nx_export
        try:
            altium_export.check_cancel()
            nx_export.step_to_prt(p214, targets["prt"], nx_dir=opt.get("nx_dir") or None, log=log)
            log("NX PRT: %s (%.1f МБ)" % (targets["prt"], os.path.getsize(targets["prt"]) / 1e6))
            paths.append(targets["prt"])
        except Exception as e:
            # STEP уже готовы — не теряем их из-за NX
            if not paths:
                keep = output_paths(out_dir, board, dict(opt, formats=["214"]))["214"]
                shutil.copyfile(p214, keep)
                paths.append(keep)
                log("PRT не получился, сохранён STEP AP214: " + keep)
            raise RuntimeError("%s\n\nУже сохранено:\n%s" % (e, "\n".join(paths)))
    return {"paths": paths, "thickness_mm": res["thickness_mm"], "warnings": warnings}


def main():
    ap = argparse.ArgumentParser(description="Проект Altium -> STEP одной деталью с шелкографией")
    ap.add_argument("--project", help="проект .PrjPcb")
    ap.add_argument("--pcb", help="плата .PcbDoc (если в проекте несколько)")
    ap.add_argument("--step", help="готовый STEP из Altium (вместо --project)")
    ap.add_argument("--gerber", help="папка Gerber (вместе с --step)")
    ap.add_argument("--out", help="папка или файл результата")
    ap.add_argument("--copper", nargs="?", const="all", choices=COPPER_MODES,
                    help="медь: none, open (открытая), all (и под маской); без значения — all")
    ap.add_argument("--board-color", help="цвет платы r,g,b (0..1), например 0.05,0.2,0.55")
    ap.add_argument("--formats", default="214", help="через запятую: 214,242,prt")
    ap.add_argument("--silk", choices=["surface", "solid"], default="surface")
    ap.add_argument("--layers", action="store_true",
                    help="как до v2.1: медь и шелкография отдельными поверхностями, компоненты по телам Altium")
    ap.add_argument("--origin", choices=["corner", "altium"], default="corner",
                    help="начало координат: corner — угол платы снизу, altium — как в Altium")
    a = ap.parse_args()
    opt = dict(DEFAULTS)
    opt["copper"] = a.copper or "none"
    opt["formats"] = [f.strip().lower() for f in a.formats.split(",") if f.strip()]
    opt["silk_mode"] = a.silk
    opt["one_body"] = not a.layers
    opt["origin"] = a.origin
    if a.board_color:
        opt["board_color"] = [float(x) for x in a.board_color.split(",")]
    log = Logger()
    if a.project:
        pcb = a.pcb or altium_export.default_pcb(a.project)
        run_project(a.project, pcb, a.out, opt, log)
    elif a.step and a.gerber:
        # отладка без Altium: результат в папку --out (по умолчанию рядом с входным STEP)
        name = os.path.splitext(os.path.basename(a.step))[0]
        out_dir = a.out or os.path.dirname(os.path.abspath(a.step))
        work = tempfile.mkdtemp(prefix="pcb_step_plus_")
        try:
            build_formats(a.step, a.gerber, out_dir, name + "_out", opt, log, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    else:
        ap.error("нужен --project или пара --step и --gerber")


if __name__ == "__main__":
    main()
