# -*- coding: utf-8 -*-
"""
Работа с текстом STEP (ISO 10303-21, AP214) без перевода геометрии.

Зачем: FreeCAD без окна не читает и не пишет цвета STEP. Поэтому исходный STEP
из Altium (с цветами компонентов) не пересобирается, а правится как текст:
  1. все отдельные детали (PRODUCT ...) убираются, геометрия и цвета остаются;
  2. создаётся одна корневая деталь, которая ссылается на всю геометрию через
     SHAPE_REPRESENTATION_RELATIONSHIP;
  3. к ней же подключаются новые слои (шелкография, медь) из временных STEP,
     с цветом (STYLED_ITEM) и слоем (PRESENTATION_LAYER_ASSIGNMENT).
"""

import collections
import re

# сущность: #id = тело ;   (точка с запятой внутри строк в кавычках не считается)
_ENT_RE = re.compile(r"#(\d+)\s*=\s*((?:[^;']|'[^']*')*);")
_REF_RE = re.compile(r"#(\d+)")
_STR_RE = re.compile(r"('(?:[^']|'')*')")


def etype(body):
    m = re.match(r"\(?\s*([A-Z0-9_]+)", body)
    return m.group(1) if m else ""


def refs(body):
    """Ссылки #N в теле сущности (без учёта текста в кавычках)."""
    out = []
    for i, part in enumerate(_STR_RE.split(body)):
        if i % 2 == 0:
            out += [int(r) for r in _REF_RE.findall(part)]
    return out


# Числа с 9 и более знаками после точки (без экспоненты) округляются до 1e-8.
# Altium и OpenCASCADE пишут до 15 знаков; округление уменьшает файл примерно на 5 %.
# Грубее нельзя: округляются и направления линий, при 1e-6 конец линии на плате 80 мм уходит на 0.08 мкм —
# рядом с допуском 0.2 мкм, и тело платы с мелкими обрезками шелкографии становилось некорректным (EPS_2027).
# Числа с экспонентой (допуски вроде 1.E-07, малые параметры) не трогаем.
_LONG_NUM = re.compile(r"-?\d+\.\d{9,}(?![\dE])")


def _round_num(m):
    s = ("%.8f" % float(m.group(0))).rstrip("0")
    return "0." if s in ("-0.", "0.") else s


def _round_body(body):
    parts = _STR_RE.split(body)
    for i in range(0, len(parts), 2):
        parts[i] = _LONG_NUM.sub(_round_num, parts[i])
    return "".join(parts)


def _shift_refs(body, offset):
    parts = _STR_RE.split(body)
    for i in range(0, len(parts), 2):
        parts[i] = _REF_RE.sub(lambda m: "#%d" % (int(m.group(1)) + offset), parts[i])
    return "".join(parts)


class StepFile:
    def __init__(self, path):
        with open(path, encoding="latin-1") as f:
            text = f.read()
        i = text.index("DATA;")
        j = text.rindex("ENDSEC;")
        self.header = text[:i]
        self.ents = {}                      # id -> тело (порядок вставки сохраняется)
        for m in _ENT_RE.finditer(text, i + 5, j):
            self.ents[int(m.group(1))] = m.group(2).strip()

    def max_id(self):
        return max(self.ents) if self.ents else 0

    def of_type(self, t):
        return [i for i, b in self.ents.items() if etype(b) == t]

    def closure(self, start_ids):
        """Все сущности, достижимые по ссылкам из start_ids."""
        seen, stack = set(), list(start_ids)
        while stack:
            i = stack.pop()
            if i in seen or i not in self.ents:
                continue
            seen.add(i)
            stack += refs(self.ents[i])
        return seen

    def write(self, path, ids=None, round_numbers=False):
        with open(path, "w", encoding="latin-1", newline="\n") as f:
            f.write(self.header)
            f.write("DATA;\n")
            for i, b in self.ents.items():
                if ids is None or i in ids:
                    f.write("#%d = %s;\n" % (i, _round_body(b) if round_numbers else b))
            f.write("ENDSEC;\nEND-ISO-10303-21;\n")

    # --- структура деталей -------------------------------------------------
    def product_parts(self):
        """Для каждой детали: (rep_id, набор служебных сущностей детали).
        Служебные: SDR, PDS, PD, PDF, PRODUCT, PRODUCT_RELATED_PRODUCT_CATEGORY."""
        prpc = {}
        for i in self.of_type("PRODUCT_RELATED_PRODUCT_CATEGORY"):
            for r in refs(self.ents[i]):
                prpc.setdefault(r, set()).add(i)
        out = []
        for sdr in self.of_type("SHAPE_DEFINITION_REPRESENTATION"):
            pds, rep = refs(self.ents[sdr])[:2]
            pd = refs(self.ents[pds])[0]
            pdf = refs(self.ents[pd])[0]
            prod = refs(self.ents[pdf])[0]
            junk = {sdr, pds, pd, pdf, prod} | prpc.get(prod, set())
            out.append((rep, junk))
        return out

    def rep_context(self, rep):
        """Контекст представления (последняя ссылка в теле)."""
        return refs(self.ents[rep])[-1]

    def remove_unreferenced(self, types):
        """Удаляет сущности указанных типов, на которые больше никто не ссылается."""
        while True:
            used = set()
            for b in self.ents.values():
                used.update(refs(b))
            dead = [i for i, b in self.ents.items() if etype(b) in types and i not in used]
            if not dead:
                return
            for i in dead:
                del self.ents[i]

    def dangling(self):
        """Ссылки на несуществующие сущности (для проверки результата)."""
        bad = []
        for i, b in self.ents.items():
            for r in refs(b):
                if r not in self.ents:
                    bad.append((i, r))
        return bad


_CTX_TYPES = {"PRODUCT_CONTEXT", "PRODUCT_DEFINITION_CONTEXT",
              "APPLICATION_PROTOCOL_DEFINITION", "APPLICATION_CONTEXT"}


def _q(s):
    return "'" + s.replace("'", "''") + "'"


def _rep_items(body):
    """Список элементов представления: TYPE('имя',(#a,#b,...),#контекст)."""
    parts = _STR_RE.split(body)
    rest = "".join(parts[2:])            # всё после имени
    lst = rest[rest.index("(") + 1: rest.index(")")]
    return [int(r) for r in _REF_RE.findall(lst)]


def _collect_garbage(sf, roots):
    """Оставляет только то, что достижимо от корня детали, плюс стили и слои,
    относящиеся к оставшейся геометрии. Остальное (каркасные линии, стили
    удалённых элементов, пустые контексты) удаляется."""
    alive = sf.closure(roots)
    styled = {}
    for i, b in sf.ents.items():
        t = etype(b)
        if t == "STYLED_ITEM":
            styled[i] = (refs(b)[-1], None)
        elif t == "OVER_RIDING_STYLED_ITEM":
            r = refs(b)
            styled[i] = (r[-2], r[-1])
    keep_styled = set()
    for i, (item, over) in styled.items():
        if item in alive and (over is None or styled.get(over, (None,))[0] in alive):
            keep_styled.add(i)
    extra = []
    for t, keep in (("MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION", keep_styled),
                    ("PRESENTATION_LAYER_ASSIGNMENT", alive)):
        for i in sf.of_type(t):
            b = sf.ents[i]
            parts = _STR_RE.split(b)
            # список внутри первых скобок после имени
            head = "".join(parts[:2]) if len(parts) > 1 else ""
            rest = "".join(parts[2:])
            lst_start = rest.index("(") + 1
            lst_end = rest.index(")")
            members = [int(r) for r in _REF_RE.findall(rest[lst_start:lst_end])]
            members = [m for m in members if m in keep]
            if not members:
                continue
            rest = rest[:lst_start] + ",".join("#%d" % m for m in members) + rest[lst_end:]
            sf.ents[i] = head + rest
            extra.append(i)
    final = sf.closure(list(roots) + extra)
    for i in list(sf.ents):
        if i not in final:
            del sf.ents[i]


def _closure_in(ents, start_ids):
    """Достижимые сущности в словаре ents (как StepFile.closure, но для словаря)."""
    seen, stack = set(), list(start_ids)
    while stack:
        i = stack.pop()
        if i in seen or i not in ents:
            continue
        seen.add(i)
        stack += refs(ents[i])
    return seen


def _style_chain(ents, nid, name, rgb):
    """Цепочка стиля «цвет поверхности» AP214. Возвращает (id PRESENTATION_STYLE_ASSIGNMENT, следующий id)."""
    r, g, b = rgb
    c = nid
    ents[c] = "COLOUR_RGB(%s,%.4f,%.4f,%.4f)" % (_q(name), r, g, b)
    ents[c + 1] = "FILL_AREA_STYLE_COLOUR('',#%d)" % c
    ents[c + 2] = "FILL_AREA_STYLE('',(#%d))" % (c + 1)
    ents[c + 3] = "SURFACE_STYLE_FILL_AREA(#%d)" % (c + 2)
    ents[c + 4] = "SURFACE_SIDE_STYLE('',(#%d))" % (c + 3)
    ents[c + 5] = "SURFACE_STYLE_USAGE(.BOTH.,#%d)" % (c + 4)
    ents[c + 6] = "PRESENTATION_STYLE_ASSIGNMENT((#%d))" % (c + 5)
    return c + 6, c + 7


_RGB_RE = re.compile(r"COLOUR_RGB\('[^']*',([-\d.Ee+]+),([-\d.Ee+]+),([-\d.Ee+]+)\)")


def rep_color(sf, rep):
    """Цвет тела платы rep в STEP Altium: самый частый COLOUR_RGB среди стилей его геометрии
    (у верхней грани маски, боковин и т. д.). None — стилей нет."""
    ents = sf.ents
    geom = sf.closure([rep])
    seen = collections.Counter()
    for i, b in ents.items():
        t = etype(b)
        if t not in ("STYLED_ITEM", "OVER_RIDING_STYLED_ITEM"):
            continue
        r = refs(b)
        item = r[-1] if t == "STYLED_ITEM" else r[-2]
        if item not in geom:
            continue
        styles = [x for x in r if x != item]          # только стили, без самой геометрии
        for c in sf.closure(styles):
            m = _RGB_RE.match(ents.get(c, ""))
            if m:
                seen[tuple(round(float(x), 4) for x in m.groups())] += 1
    return list(seen.most_common(1)[0][0]) if seen else None


def _recolor(sf, rep, rgb, nid):
    """Перекрасить всю геометрию представления rep (тело платы) в цвет rgb.
    Стили, которые Altium повесил на тело и его грани, переводятся на новый цвет;
    если на само тело стиля нет — он добавляется."""
    ents = sf.ents
    psa, nid = _style_chain(ents, nid, "Board", rgb)
    geom = sf.closure([rep])
    styled_items = set()
    for i, b in list(ents.items()):
        t = etype(b)
        if t not in ("STYLED_ITEM", "OVER_RIDING_STYLED_ITEM"):
            continue
        r = refs(b)
        item = r[-1] if t == "STYLED_ITEM" else r[-2]
        if item in geom:
            parts = _STR_RE.split(b)
            head, rest = "".join(parts[:2]), "".join(parts[2:])
            s0, s1 = rest.index("("), rest.index(")")
            ents[i] = head + rest[:s0 + 1] + "#%d" % psa + rest[s1:]
            styled_items.add(item)
    ctx = refs(ents[rep])[-1]
    new = []
    for it in _rep_items(ents[rep]):
        if etype(ents[it]) == "MANIFOLD_SOLID_BREP" and it not in styled_items:
            ents[nid] = "STYLED_ITEM('color',(#%d),#%d)" % (psa, it)
            new.append(nid)
            nid += 1
    if new:
        ents[nid] = "MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION('',(%s),#%d)" % (
            ",".join("#%d" % s for s in new), ctx)
        nid += 1
    return nid


def merge(main_path, layers, out_path, part_name, single_rep=True, drop_curves=True,
          board_rep=None, board_rgb=None, round_numbers=True, drop_rep=None):
    """
    main_path : STEP из Altium (отдельные детали или одна деталь).
    layers    : список словарей {"path", "name", "rgb": (r, g, b) 0..1}
                (временные STEP с одним слоем каждый).
    out_path  : куда писать результат — одна деталь part_name.
    drop_rep  : представление, которое не попадает в результат (тело платы, заменённое слоем).
    Возвращает словарь со статистикой.
    """
    main = StepFile(main_path)
    if main.of_type("NEXT_ASSEMBLY_USAGE_OCCURRENCE"):
        raise NotImplementedError(
            "Входной STEP — сборка. Выгрузите плату из Altium с галочкой 'Export As Single Part'.")

    app_ctx = main.of_type("APPLICATION_CONTEXT")[0]
    reps = []
    for rep, junk in main.product_parts():
        reps.append(rep)
        for i in junk:
            del main.ents[i]
    main_ctx = main.rep_context(reps[0])

    nid = main.max_id() + 1
    ents = main.ents
    layer_info = []

    if drop_rep in reps:
        # тело заменено слоем (плата с вырезанными via) — старое удалит сборка мусора
        reps.remove(drop_rep)
    elif board_rep is not None and board_rgb is not None:
        nid = _recolor(main, board_rep, board_rgb, nid)

    for L in layers:
        lf = StepFile(L["path"])
        lreps = []
        for rep, junk in lf.product_parts():
            lreps.append(rep)
            for i in junk:
                del lf.ents[i]
        lf.remove_unreferenced(_CTX_TYPES)
        off = nid - min(lf.ents)
        solids = []
        for i, b in lf.ents.items():
            b2 = _shift_refs(b, off)
            t = etype(b2)
            if t in ("MANIFOLD_SOLID_BREP", "SHELL_BASED_SURFACE_MODEL"):
                # имя тела (твёрдого или поверхностного) = имя слоя
                b2 = re.sub(r"^%s\s*\(\s*'(?:[^']|'')*'" % t, t + "(" + _q(L["name"]), b2)
                solids.append(i + off)
            ents[i + off] = b2
        nid = max(ents) + 1
        lreps = [r + off for r in lreps]
        reps += lreps

        # цвет слоя: одна цепочка стилей на слой, STYLED_ITEM на каждое тело
        psa, nid = _style_chain(ents, nid, L["name"], L["rgb"])
        styled = []
        for s in solids:
            ents[nid] = "STYLED_ITEM('color',(#%d),#%d)" % (psa, s)
            styled.append(nid)
            nid += 1
            if etype(ents[s]) == "SHELL_BASED_SURFACE_MODEL":
                # цвет всей поверхности читают не все CAD (FreeCAD/OCC — нет), поэтому
                # дублируем его на каждую грань
                for fid in [j for j in _closure_in(ents, [s]) if etype(ents[j]) == "ADVANCED_FACE"]:
                    ents[nid] = "STYLED_ITEM('color',(#%d),#%d)" % (psa, fid)
                    styled.append(nid)
                    nid += 1
        if styled:
            ctx = refs(ents[lreps[0]])[-1]
            ents[nid] = "MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION('',(%s),#%d)" % (
                ",".join("#%d" % s for s in styled), ctx)
            nid += 1
            ents[nid] = "PRESENTATION_LAYER_ASSIGNMENT(%s,'',(%s))" % (
                _q(L["name"]), ",".join("#%d" % s for s in solids))
            nid += 1
        layer_info.append((L["name"], len(solids)))

    # одна корневая деталь
    pc, prod, pdf, pdc, pd, pds = range(nid, nid + 6)
    ents[pc] = "PRODUCT_CONTEXT('',#%d,'mechanical')" % app_ctx
    ents[prod] = "PRODUCT(%s,%s,'',(#%d))" % (_q(part_name), _q(part_name), pc)
    ents[pdf] = "PRODUCT_DEFINITION_FORMATION('','',#%d)" % prod
    ents[pdc] = "PRODUCT_DEFINITION_CONTEXT('part definition',#%d,'design')" % app_ctx
    ents[pd] = "PRODUCT_DEFINITION('design','',#%d,#%d)" % (pdf, pdc)
    ents[pds] = "PRODUCT_DEFINITION_SHAPE('','',#%d)" % pd
    nid += 6
    pt, dz, dx, ax, sr, sdr, cat = range(nid, nid + 7)
    ents[pt] = "CARTESIAN_POINT('',(0.,0.,0.))"
    ents[dz] = "DIRECTION('',(0.,0.,1.))"
    ents[dx] = "DIRECTION('',(1.,0.,0.))"
    ents[ax] = "AXIS2_PLACEMENT_3D('',#%d,#%d,#%d)" % (pt, dz, dx)
    ents[sdr] = "SHAPE_DEFINITION_REPRESENTATION(#%d,#%d)" % (pds, sr)
    ents[cat] = "PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#%d))" % prod
    nid += 7
    if single_rep:
        # все тела прямо в одном представлении: в CAD это один объект без дерева
        items = []
        for rep in reps:
            for it in _rep_items(ents[rep]):
                t = etype(ents[it])
                if t == "AXIS2_PLACEMENT_3D":
                    continue
                if drop_curves and t == "GEOMETRIC_CURVE_SET":
                    continue
                items.append(it)
            del ents[rep]
        ents[sr] = "SHAPE_REPRESENTATION(%s,(%s),#%d)" % (
            _q(part_name), ",".join("#%d" % i for i in [ax] + items), main_ctx)
    else:
        ents[sr] = "SHAPE_REPRESENTATION(%s,(#%d),#%d)" % (_q(part_name), ax, main_ctx)
        for rep in reps:
            ents[nid] = "SHAPE_REPRESENTATION_RELATIONSHIP('','',#%d,#%d)" % (rep, sr)
            nid += 1

    _collect_garbage(main, [sdr, cat] + main.of_type("APPLICATION_PROTOCOL_DEFINITION"))
    bad = main.dangling()
    if bad:
        raise RuntimeError("Битые ссылки в результате, первые: %r" % bad[:5])
    main.header = re.sub(r"FILE_NAME\('[^']*'", "FILE_NAME(" + _q(part_name), main.header, count=1)
    main.write(out_path, round_numbers=round_numbers)
    return {"reps": len(reps), "layers": layer_info, "entities": len(ents)}


AP242_SCHEMA = "AP242_MANAGED_MODEL_BASED_3D_ENGINEERING_MIM_LF { 1 0 10303 442 1 1 4 }"


def to_ap242(src, dst):
    """Тот же STEP, но объявленный как AP242. Используемые сущности (тела, цвета, слои)
    есть и в AP242, поэтому меняются только заголовок и описание протокола.
    Вариант экспериментальный: проверен чтением в OpenCASCADE, не во всех CAD."""
    with open(src, encoding="latin-1") as f:
        txt = f.read()
    head, sep, data = txt.partition("DATA;")
    head = re.sub(r"FILE_SCHEMA\s*\(\s*\(\s*'[^']*'\s*\)\s*\)", "FILE_SCHEMA(('%s'))" % AP242_SCHEMA, head)
    data = re.sub(r"APPLICATION_PROTOCOL_DEFINITION\s*\(\s*'[^']*'\s*,\s*'automotive_design'\s*,\s*\d+",
                  "APPLICATION_PROTOCOL_DEFINITION('international standard','ap242_managed_model_based_3d_engineering',2014",
                  data, count=1)
    data = re.sub(r"APPLICATION_CONTEXT\s*\(\s*'core data for automotive mechanical design processes'\s*\)",
                  "APPLICATION_CONTEXT('managed model based 3d engineering')", data, count=1)
    with open(dst, "w", encoding="latin-1", newline="\n") as f:
        f.write(head + sep + data)


def extract_rep(path_or_file, rep_id, out_path):
    """Записать одну деталь (по её представлению) в отдельный STEP — чтобы
    быстро прочитать геометрию платы без всех компонентов."""
    sf = path_or_file if isinstance(path_or_file, StepFile) else StepFile(path_or_file)
    keep = None
    for rep, junk in sf.product_parts():
        if rep == rep_id:
            sdr = [i for i in junk if etype(sf.ents[i]) == "SHAPE_DEFINITION_REPRESENTATION"][0]
            keep = sf.closure([sdr] + sf.of_type("APPLICATION_PROTOCOL_DEFINITION"))
            # стили, относящиеся к этой детали, не нужны — только геометрия
            break
    sf.write(out_path, keep)


def rep_bbox(sf, rep_id):
    """Габарит представления по вершинам (VERTEX_POINT). Точки систем координат
    (AXIS2_PLACEMENT_3D) не учитываются, иначе в габарит попадает начало координат."""
    xs, ys, zs = [], [], []
    pts = set()
    for i in sf.closure([rep_id]):
        if sf.ents[i].startswith("VERTEX_POINT"):
            pts.update(refs(sf.ents[i]))
    for i in pts:
        b = sf.ents[i]
        if b.startswith("CARTESIAN_POINT"):
            m = re.search(r"\(\s*([-+0-9.Ee]+)\s*,\s*([-+0-9.Ee]+)\s*,\s*([-+0-9.Ee]+)\s*\)", b)
            if m:
                xs.append(float(m.group(1))); ys.append(float(m.group(2))); zs.append(float(m.group(3)))
    if not xs:
        return None
    return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))


def dedupe_styles(path, out_path, round_numbers=True):
    """Одна цепочка стиля на цвет (v2.1, «одно тело»): OpenCASCADE пишет на каждый STYLED_ITEM
    свою цепочку PRESENTATION_STYLE_ASSIGNMENT -> ... -> COLOUR_RGB (7 сущностей). Все STYLED_ITEM
    одного цвета переводятся на одну цепочку, лишние удаляются.
    Возвращает (число цветов, число граней без цвета: в NX они были бы серыми)."""
    sf = StepFile(path)
    ents = sf.ents

    def colour_key(psa):
        for i in sf.closure([psa]):
            b = ents[i]
            if etype(b) == "COLOUR_RGB":
                return tuple(round(float(v), 4) for v in re.findall(r"[-\d.E+]+", b.split(",", 1)[1]))
        return None

    chain, remap = {}, {}
    for i in sf.of_type("PRESENTATION_STYLE_ASSIGNMENT"):
        k = colour_key(i)
        if k is None:
            continue
        if k in chain:
            remap[i] = chain[k]
        else:
            chain[k] = i
    if remap:
        for i in sf.of_type("STYLED_ITEM"):
            ents[i] = _REF_RE.sub(lambda m: "#%d" % remap.get(int(m.group(1)), int(m.group(1))), ents[i])
        for i in remap:
            del ents[i]
        sf.remove_unreferenced({"SURFACE_STYLE_USAGE", "SURFACE_SIDE_STYLE", "SURFACE_STYLE_FILL_AREA",
                                "FILL_AREA_STYLE", "FILL_AREA_STYLE_COLOUR", "COLOUR_RGB",
                                "PRESENTATION_STYLE_ASSIGNMENT", "DRAUGHTING_PRE_DEFINED_COLOUR"})
    styled = {refs(ents[i])[-1] for i in sf.of_type("STYLED_ITEM")}
    bare = sum(i not in styled for i in sf.of_type("ADVANCED_FACE"))
    sf.write(out_path, round_numbers=round_numbers)
    return len(chain), bare
