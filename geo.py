# -*- coding: utf-8 -*-
"""
Тонкая обёртка над OpenCASCADE (пакет OCP) — только то, что нужно программе.
Раньше эти операции делал модуль Part из FreeCAD; теперь FreeCAD не нужен.
Все плоские построения идут в плоскости z = 0.
"""

import math

from OCP.BRep import BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace,
                                BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeWire,
                                BRepBuilderAPI_Transform)
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp, BRepGProp_Face
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.BRepTools import BRepTools, BRepTools_WireExplorer
from OCP.Bnd import Bnd_Box
from OCP.GC import GC_MakeArcOfCircle
from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Plane
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.Interface import Interface_Static
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Reader, STEPControl_Writer
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
try:                                   # OCP 7.x
    from OCP.TopTools import TopTools_ListOfShape
except ImportError:                    # OCP 8.x: списки переехали в OCP.collections
    from OCP.collections import List_TopoDS_Shape as TopTools_ListOfShape
from OCP.TopoDS import TopoDS, TopoDS_Compound, TopoDS_Shell
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec

EPS = 1e-6
Z = gp_Dir(0, 0, 1)


def _cast(name, s):
    """Приведение типа TopoDS (имя метода различается в версиях OCP)."""
    f = getattr(TopoDS, name + "_s", None) or getattr(TopoDS, name)
    return f(s)


def as_face(s):
    return _cast("Face", s)


def as_edge(s):
    return _cast("Edge", s)


def as_wire(s):
    return _cast("Wire", s)


# ---------------- построение ----------------
def P(x, y, z=0.0):
    return gp_Pnt(x, y, z)


def line_edge(p0, p1):
    return BRepBuilderAPI_MakeEdge(P(*p0), P(*p1)).Edge()


def arc3_edge(p0, pm, p1):
    """Дуга через три точки (кортежи x, y)."""
    return BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(P(*p0), P(*pm), P(*p1)).Value()).Edge()


def circle_edge(cx, cy, r, ccw=True):
    d = Z if ccw else gp_Dir(0, 0, -1)
    return BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(P(cx, cy), d), r)).Edge()


def wire(edges):
    mk = BRepBuilderAPI_MakeWire()
    for e in edges:
        mk.Add(e)
    if not mk.IsDone():
        raise ValueError("wire not done")
    return mk.Wire()


def face_from_wire(w):
    mk = BRepBuilderAPI_MakeFace(w, True)
    if not mk.IsDone():
        raise ValueError("face not done")
    return up(mk.Face())


def polygon_face(pts):
    mk = BRepBuilderAPI_MakePolygon()
    for p in pts:
        mk.Add(P(*p))
    mk.Close()
    return face_from_wire(mk.Wire())


def disk(cx, cy, d):
    return face_from_wire(wire([circle_edge(cx, cy, d / 2)]))


def normal_z(face):
    """z-компонента нормали грани с учётом её ориентации."""
    prop = BRepGProp_Face(face)
    u0, u1, v0, v1 = prop.Bounds()
    p, n = gp_Pnt(), gp_Vec()
    prop.Normal((u0 + u1) / 2, (v0 + v1) / 2, p, n)
    return n.Z()


def up(face):
    """Нормаль грани вверх (+Z)."""
    if normal_z(face) < 0:
        face = as_face(face.Reversed())
    return face


# ---------------- запросы ----------------
def faces(shape):
    out, ex = [], TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        out.append(as_face(ex.Current()))
        ex.Next()
    return out


def count(shape, kind):
    n, ex = 0, TopExp_Explorer(shape, kind)
    while ex.More():
        n += 1
        ex.Next()
    return n


def area(shape):
    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(shape, g)
    return g.Mass()


def volume(shape):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g)
    return g.Mass()


def bbox(shape):
    b = Bnd_Box()
    BRepBndLib.Add_s(shape, b)
    # b.Get() в OCP 8 не конвертируется в Python, поэтому через углы
    lo, hi = b.CornerMin(), b.CornerMax()
    return (lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z())   # xmin, ymin, zmin, xmax, ymax, zmax


def is_valid(shape):
    return BRepCheck_Analyzer(shape).IsValid()


def is_null(shape):
    return shape is None or shape.IsNull()


# ---------------- булевы операции ----------------
def _lst(shapes):
    lst = TopTools_ListOfShape()
    for s in shapes:
        lst.Append(s)
    return lst


def fuse_many(shapes):
    if len(shapes) == 1:
        return shapes[0]
    op = BRepAlgoAPI_Fuse()
    op.SetArguments(_lst(shapes[:1]))
    op.SetTools(_lst(shapes[1:]))
    op.SetRunParallel(True)
    op.Build()
    if not op.IsDone():
        raise RuntimeError("fuse failed")
    return op.Shape()


def _bop(cls, a, b):
    op = cls()
    op.SetArguments(_lst([a]))
    op.SetTools(_lst(b if isinstance(b, list) else [b]))
    op.SetRunParallel(True)
    op.Build()
    if not op.IsDone():
        raise RuntimeError(cls.__name__ + " failed")
    return op.Shape()


def cut(a, b):
    return _bop(BRepAlgoAPI_Cut, a, b)


def common(a, b):
    return _bop(BRepAlgoAPI_Common, a, b)


def compound(shapes):
    c = TopoDS_Compound()
    bld = BRep_Builder()
    bld.MakeCompound(c)
    for s in shapes:
        bld.Add(c, s)
    return c


def shell(face_list):
    sh = TopoDS_Shell()
    bld = BRep_Builder()
    bld.MakeShell(sh)
    for f in face_list:
        bld.Add(sh, f)
    return sh


def unify(shape):
    """Слить соседние компланарные грани и рёбра на одной кривой (аналог removeSplitter)."""
    u = ShapeUpgrade_UnifySameDomain(shape, True, True, False)
    u.Build()
    return u.Shape()


# ---------------- перемещение и выдавливание ----------------
def translate(shape, dx, dy, dz):
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(dx, dy, dz))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def extrude(face, dz):
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, dz)).Shape()


# ---------------- дуги ----------------
def split_face_arcs(face, max_deg, min_radius=1.0):
    """Грань с длинными дугами -> та же грань, дуги радиусом >= min_radius порезаны
    на куски <= max_deg. Мелкие дуги (концы штрихов R 0.1 мм) не трогаем: на экране
    они не рвутся, а лишние рёбра раздувают STEP в разы."""
    outer = BRepTools.OuterWire_s(face)
    new_wires = []
    changed = False
    for w in _wires(face):
        edges = []
        ex = BRepTools_WireExplorer(w, face)
        while ex.More():
            e = ex.Current()
            ad = BRepAdaptor_Curve(e)
            pieces = [e]
            if ad.GetType() == GeomAbs_Circle and ad.Circle().Radius() >= min_radius:
                circ = ad.Circle()
                a0, a1 = ad.FirstParameter(), ad.LastParameter()
                n = int(math.ceil(math.degrees(a1 - a0) / max_deg))
                if n > 1:
                    pts = [a0 + (a1 - a0) * k / n for k in range(n + 1)]
                    pieces = [BRepBuilderAPI_MakeEdge(circ, pts[k], pts[k + 1]).Edge() for k in range(n)]
                    if e.Orientation() == TopAbs_REVERSED:
                        pieces = [as_edge(p.Reversed()) for p in reversed(pieces)]
                    changed = True
            edges += pieces
            ex.Next()
        new_wires.append((w.IsSame(outer), wire(edges)))
    if not changed:
        return face
    out_w = [w for is_out, w in new_wires if is_out][0]
    mk = BRepBuilderAPI_MakeFace(gp_Pln(P(0, 0, _face_z(face)), Z), out_w, True)
    for is_out, w in new_wires:
        if not is_out:
            mk.Add(w)
    f = mk.Face()
    return up(f)


def _wires(face):
    from OCP.TopAbs import TopAbs_WIRE
    out, ex = [], TopExp_Explorer(face, TopAbs_WIRE)
    while ex.More():
        out.append(as_wire(ex.Current()))
        ex.Next()
    return out


def _face_z(face):
    return bbox(face)[2]


def is_plane(face):
    return BRepAdaptor_Surface(face).GetType() == GeomAbs_Plane


# ---------------- STEP ----------------
def write_step(shape, path):
    Interface_Static.SetCVal_s("write.step.schema", "AP214IS")
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    # без 2D-кривых на поверхностях (pcurves): файл в 2.4 раза меньше, CAD их не требует
    Interface_Static.SetIVal_s("write.surfacecurve.mode", 0)
    w = STEPControl_Writer()
    w.Transfer(shape, STEPControl_AsIs)
    if w.Write(path) != IFSelect_RetDone:
        raise RuntimeError("STEP write failed: " + path)


def read_step(path):
    r = STEPControl_Reader()
    if r.ReadFile(path) != IFSelect_RetDone:
        raise RuntimeError("STEP read failed: " + path)
    r.TransferRoots()
    return r.OneShape()


def read_step_mesh(path, deflection=0.05):
    """STEP с цветами (XCAF) -> треугольники по телам, для картинок компонентов (раздел Assembly).
    Возвращает список тел: {"bbox": (x0, y0, z0, x1, y1, z1), "tris": [((p0, p1, p2), (r, g, b))]},
    точки — кортежи (x, y, z) в мм, обход против часовой стрелки при взгляде снаружи тела."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.Quantity import Quantity_Color
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_ColorGen, XCAFDoc_ColorSurf, XCAFDoc_DocumentTool
    try:
        from OCP.TDF import TDF_LabelSequence
    except ImportError:                # OCP 8.x
        from OCP.collections import Sequence_TDF_Label as TDF_LabelSequence

    doc = TDocStd_Document(TCollection_ExtendedString("doc"))
    r = STEPCAFControl_Reader()
    r.SetColorMode(True)
    if r.ReadFile(path) != IFSelect_RetDone:
        raise RuntimeError("STEP read failed: " + path)
    r.Transfer(doc)
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    labels = TDF_LabelSequence()
    st.GetFreeShapes(labels)
    shape = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(shape)
    for i in range(1, labels.Length() + 1):
        b.Add(shape, st.GetShape_s(labels.Value(i)))
    BRepMesh_IncrementalMesh(shape, deflection, False, 0.5, True)

    def color_of(s):
        c = Quantity_Color()
        for kind in (XCAFDoc_ColorSurf, XCAFDoc_ColorGen):
            if ct.GetColor(s, kind, c):
                return (c.Red(), c.Green(), c.Blue())
        return None

    out = []
    ex = TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        sol = ex.Current()
        sc = color_of(sol) or (0.6, 0.6, 0.6)
        tris = []
        fx = TopExp_Explorer(sol, TopAbs_FACE)
        while fx.More():
            f = as_face(fx.Current())
            rgb = color_of(f) or sc
            loc = TopLoc_Location()
            tri = BRep_Tool.Triangulation_s(f, loc)
            if tri is not None:
                trsf = loc.Transformation()
                pts = [tri.Node(i).Transformed(trsf) for i in range(1, tri.NbNodes() + 1)]
                pts = [(p.X(), p.Y(), p.Z()) for p in pts]
                rev = f.Orientation() == TopAbs_REVERSED
                for i in range(1, tri.NbTriangles() + 1):
                    a, c2, c3 = tri.Triangle(i).Get()
                    if rev:
                        c2, c3 = c3, c2
                    tris.append(((pts[a - 1], pts[c2 - 1], pts[c3 - 1]), rgb))
            fx.Next()
        if tris:
            xs = [p[0] for t, _ in tris for p in t]
            ys = [p[1] for t, _ in tris for p in t]
            zs = [p[2] for t, _ in tris for p in t]
            out.append({"bbox": (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)), "tris": tris})
        ex.Next()
    return out


def solids(shape):
    return count(shape, TopAbs_SOLID)


# ---------------- «одно тело» (v2.1): детали с цветом каждой грани ----------------
# Деталь — пара (тела, цвета): тела — список solid (у поверхностных моделей — shell),
# цвета — (r, g, b) или None для каждой грани в порядке faces() по телам подряд.

def _sub(shape, kind):
    out, ex = [], TopExp_Explorer(shape, kind)
    while ex.More():
        out.append(ex.Current())
        ex.Next()
    return out


def _imap():
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher
    return IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher()


def read_step_parts(path):
    """STEP с цветами (XCAF) -> (doc, [(тела, цвета граней, bbox)]) по деталям верхнего уровня.
    Детали только из каркасных линий пропускаются. doc держать, пока нужны тела."""
    from OCP.Quantity import Quantity_Color
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.XCAFDoc import XCAFDoc_ColorGen, XCAFDoc_ColorSurf, XCAFDoc_DocumentTool
    try:
        from OCP.TDF import TDF_LabelSequence
    except ImportError:                # OCP 8.x
        from OCP.collections import Sequence_TDF_Label as TDF_LabelSequence

    doc = TDocStd_Document(TCollection_ExtendedString("doc"))
    r = STEPCAFControl_Reader()
    r.SetColorMode(True)
    if r.ReadFile(path) != IFSelect_RetDone:
        raise RuntimeError("STEP read failed: " + path)
    r.Transfer(doc)
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    labels = TDF_LabelSequence()
    st.GetFreeShapes(labels)

    def color_of(s):
        c = Quantity_Color()
        for kind in (XCAFDoc_ColorSurf, XCAFDoc_ColorGen):
            if ct.GetColor(s, kind, c):
                return (round(c.Red(), 4), round(c.Green(), 4), round(c.Blue(), 4))
        return None

    parts = []
    for i in range(1, labels.Length() + 1):
        shp = st.GetShape_s(labels.Value(i))
        bodies = _sub(shp, TopAbs_SOLID) or _sub(shp, TopAbs_SHELL)
        if not bodies:
            continue                    # только каркасные линии
        pc = color_of(shp)
        cols = []
        for b in bodies:
            bc = color_of(b) or pc
            cols += [color_of(f) or bc for f in faces(b)]
        parts.append((bodies, cols, bbox(shp)))
    return doc, parts


def fuse_part(bodies, cols):
    """Тела одной детали -> одно тело (fuse), цвета граней переносятся по истории операции.
    Тела, которые не касаются друг друга, остаются отдельными. Ошибка — исключение."""
    if len(bodies) < 2 or any(b.ShapeType() != TopAbs_SOLID for b in bodies):
        return bodies, cols
    fmap = _imap()
    for b in bodies:
        for f in faces(b):
            fmap.Add(f)
    op = BRepAlgoAPI_Fuse()
    op.SetArguments(_lst(bodies[:1]))
    op.SetTools(_lst(bodies[1:]))
    op.SetRunParallel(True)
    op.Build()
    if not op.IsDone():
        raise RuntimeError("fuse failed")
    res = op.Shape()
    out = _sub(res, TopAbs_SOLID)
    if not out or not is_valid(res):
        raise RuntimeError("fuse: invalid result")
    new = {}                            # номер грани результата (в карте) -> цвет предка
    nmap = _imap()
    for i in range(1, fmap.Size() + 1):
        f = fmap.FindKey(i)
        imgs = list(op.Modified(f))
        if not imgs and not op.IsDeleted(f):
            imgs = [f]
        for g in imgs:
            if nmap.FindIndex(g) == 0:
                nmap.Add(g)
                new[nmap.FindIndex(g)] = cols[i - 1]
    ncols = []
    for b in out:
        for f in faces(b):
            ncols.append(new.get(nmap.FindIndex(f)))
    return out, ncols


IMPRINT_FUZZY = 1e-3                 # мм: допуск впечатывания, расхождения контуров мельче сливаются


def drop_slits(face):
    """Убрать из грани внутренние контуры почти нулевой ширины (два совпавших ребра).
    Такие «щели» остаются в меди после объединения фигур Gerber. BRepCheck считает грань корректной,
    но после впечатывания рёбра щели не сшиты и всё тело платы становится незамкнутым (EPS_2027)."""
    from OCP.ShapeAnalysis import ShapeAnalysis
    from OCP.ShapeBuild import ShapeBuild_ReShape
    outer = BRepTools.OuterWire_s(face)
    bad = []
    for w in _wires(face):
        if w.IsSame(outer):
            continue
        g = GProp_GProps()
        BRepGProp.LinearProperties_s(w, g)
        # средняя ширина контура = 2 * площадь / периметр
        if 2 * abs(ShapeAnalysis.ContourArea_s(w)) <= IMPRINT_FUZZY * g.Mass():
            bad.append(w)
    if not bad:
        return face
    ctx = ShapeBuild_ReShape()
    for w in bad:
        ctx.Remove(w)
    return as_face(ctx.Apply(face))


def solid_after_step(shape, path, post=None):
    """Останется ли тело корректным телом после записи в STEP и чтения: одно тело, проверка без ошибок.
    Проверять сам shape мало: микроскопические грани портятся только при округлении чисел в STEP.
    post(path) — обработка файла перед чтением (то же округление, что и в результате)."""
    write_step(shape, path)
    if post:
        post(path)
    back = read_step(path)
    return solids(back) == 1 and is_valid(back)


def imprint(board, regions, base_rgb):
    """Цветные участки на поверхности платы одним телом.
    board — тело платы; regions — [(плоские грани на верхней/нижней грани платы, (r, g, b))] по
    приоритету (где участки перекрываются, цвет берётся у первого). Контуры участков впечатываются
    в грани платы (BRepAlgoAPI_Splitter), затем соседние куски одного цвета склеиваются обратно
    (ShapeUpgrade_UnifySameDomain; рёбра на границах цветов сохраняются).
    Возвращает (тело, цвета граней); голые грани — base_rgb."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter
    from OCP.TopExp import TopExp
    from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as EFMap
    # Некорректные контуры из Gerber (на VCU_2027 — 113 из 4242: кольца, рамки) портят тело при
    # разбиении: оно перестаёт читаться как solid (OpenCASCADE, NX). Чиним их заранее.
    from OCP.ShapeFix import ShapeFix_Shape

    def healed(fs):
        out = []
        for f in fs:
            f = drop_slits(f)
            if is_valid(f):
                out.append(f)
                continue
            fx = ShapeFix_Shape(f)
            fx.Perform()
            out += faces(fx.Shape())
        return out
    regions = [(healed(fs), rgb) for fs, rgb in regions]
    tools = [f for fs, _ in regions for f in fs]
    if not tools:
        return board, [base_rgb] * len(faces(board))
    sp = BRepAlgoAPI_Splitter()
    sp.SetArguments(_lst([board]))
    sp.SetTools(_lst(tools))
    sp.SetRunParallel(True)
    # без допуска почти совпавшие контуры дают рёбра и грани в доли микрометра (портятся при записи STEP)
    sp.SetFuzzyValue(IMPRINT_FUZZY)
    sp.Build()
    if not sp.IsDone():
        raise RuntimeError("imprint failed")
    # участок -> карта его граней после разбиения
    rmaps = []
    for fs, rgb in regions:
        m = _imap()
        for f in fs:
            imgs = list(sp.Modified(f))
            for g in imgs or [f]:
                m.Add(g)
        rmaps.append((m, tuple(rgb)))
    solid = max(_sub(sp.Shape(), TopAbs_SOLID), key=lambda s: len(faces(s)))

    def color(f):
        for m, rgb in rmaps:
            if m.FindIndex(f):
                return rgb
        return None

    fl = faces(solid)
    fcol = [color(f) for f in fl]
    fidx = _imap()
    for f in fl:
        fidx.Add(f)
    # рёбра между гранями разного цвета не трогать при склейке
    efm = EFMap()
    TopExp.MapShapesAndAncestors_s(solid, TopAbs_EDGE, TopAbs_FACE, efm)
    keep = _imap()
    for i in range(1, efm.Extent() + 1):
        if len({fcol[fidx.FindIndex(f) - 1] for f in efm.FindFromIndex(i)}) > 1:
            keep.Add(efm.FindKey(i))
    from OCP.collections import Map_TopoDS_Shape_TopTools_ShapeMapHasher
    keep_m = Map_TopoDS_Shape_TopTools_ShapeMapHasher()
    for i in range(1, keep.Size() + 1):
        keep_m.Add(keep.FindKey(i))
    u = ShapeUpgrade_UnifySameDomain(solid, True, True, False)
    u.KeepShapes(keep_m)
    u.Build()
    hist = u.History()
    new = _imap()
    ncol = {}
    for f, c in zip(fl, fcol):
        imgs = list(hist.Modified(f))
        if not imgs and not hist.IsRemoved(f):
            imgs = [f]
        for g in imgs:
            if new.FindIndex(g) == 0:
                new.Add(g)
                ncol[new.FindIndex(g)] = c
    res = _sub(u.Shape(), TopAbs_SOLID)[0]
    return tidy_for_step(res, [ncol.get(new.FindIndex(f)) or base_rgb for f in faces(res)])


def tidy_for_step(solid, cols):
    """Подготовить плату к записи в STEP, цвета граней сохраняются. Возвращает (тело, цвета граней).
    1. Убрать рёбра короче 1 мкм: короче 1e-5 мм (точность NX) NX не строит и подставляет сплайн на сотни
       метров — габарит тела 500 x 500 м, и плата в NX не рисуется (EPS_2027, ребро 7.5e-6 мм).
    2. Развести вершины, общие у двух контуров грани. Иначе это сделает сам STEPCAFControl_Writer, а цвет
       изменённых граней потеряет: в NX они серые (VCU_2027, полигон с 399 контурами). Повторять до тех пор,
       пока грани меняются, иначе он изменит их при записи."""
    from OCP.ShapeFix import ShapeFix_SplitCommonVertex, ShapeFix_Wireframe
    w = ShapeFix_Wireframe(solid)
    w.SetPrecision(IMPRINT_FUZZY)
    w.SetMaxTolerance(IMPRINT_FUZZY)
    w.ModeDropSmallEdges = True
    w.FixSmallEdges()
    solid, cols = _carry_colors(w.Shape(), w.Context(), solid, cols)
    for _ in range(10):                      # за один проход разводится не всё (EPS_2027 — два прохода)
        s = ShapeFix_SplitCommonVertex()
        s.Init(solid)
        s.Perform()
        if all(s.Context().Apply(f).IsSame(f) for f in faces(solid)):
            break
        solid, cols = _carry_colors(s.Shape(), s.Context(), solid, cols)
    return solid, cols


def _carry_colors(shape, ctx, old, cols):
    """Тело после правки и цвета его граней: ctx (ShapeBuild_ReShape) помнит, во что превратилась каждая грань."""
    res = _sub(shape, TopAbs_SOLID)
    if len(res) != 1:
        raise RuntimeError("tidy: %d solids" % len(res))
    m, new = _imap(), {}
    for f, c in zip(faces(old), cols):
        g = ctx.Apply(f)
        for x in ([] if g.IsNull() else faces(g)):
            m.Add(x)
            new[m.FindIndex(x)] = c
    out = [new.get(m.FindIndex(f)) for f in faces(res[0])]
    if None in out:
        raise RuntimeError("tidy: %d faces lost color" % out.count(None))
    return res[0], out


def shortest_edge(shape):
    """Длина самого короткого ребра, мм."""
    from OCP.TopExp import TopExp
    m = _imap()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, m)
    best = float("inf")
    for i in range(1, m.Size() + 1):
        g = GProp_GProps()
        BRepGProp.LinearProperties_s(m.FindKey(i), g)
        best = min(best, g.Mass())
    return best


def board_prism(face, z0, t):
    """Тело платы заново: плоская грань контура -> внешний контур минус объединение вырезов,
    выдавленное от z0 на t. Касающиеся вырезы (паз из нескольких отверстий) сливаются в один:
    у Altium они дают тело, которое OpenCASCADE считает некорректным, а NX не сшивает."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffset
    from OCP.GeomAbs import GeomAbs_Arc
    outer = BRepTools.OuterWire_s(face)
    holes = [face_from_wire(w) for w in _wires(face) if not w.IsSame(outer)]
    # вырезы, касающиеся друг друга в точке, при объединении так и остаются касающимися —
    # их расширяем на 5 мкм, чтобы перекрылись и слились в один
    boxes = [bbox(h) for h in holes]
    touch = set()
    for i in range(len(holes)):
        for j in range(i + 1, len(holes)):
            a, b = boxes[i], boxes[j]
            if a[0] <= b[3] + 1e-3 and b[0] <= a[3] + 1e-3 and a[1] <= b[4] + 1e-3 and b[1] <= a[4] + 1e-3:
                if BRepExtrema_DistShapeShape(holes[i], holes[j]).Value() < 1e-4:
                    touch.update((i, j))
    for i in touch:
        mk = BRepOffsetAPI_MakeOffset(BRepTools.OuterWire_s(holes[i]), GeomAbs_Arc)
        mk.Perform(0.005)
        holes[i] = face_from_wire(as_wire(mk.Shape()))
    prof = face_from_wire(outer)
    if holes:
        prof = unify(cut(prof, [fuse_many(holes)] if len(holes) > 1 else holes))
    fs = faces(prof)
    if len(fs) != 1:
        raise RuntimeError("board profile: %d faces" % len(fs))
    return extrude(translate(up(fs[0]), 0, 0, z0), t)


def write_step_parts(path, parts, name, offset=(0.0, 0.0, 0.0)):
    """Детали [(тела, цвета граней)] -> STEP AP214: одна деталь name, внутри тела.
    offset — сдвиг всех тел (начало координат). Одинаковые цвета потом объединяет
    step_merge.dedupe_styles."""
    from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_ColorSurf, XCAFDoc_DocumentTool

    t = gp_Trsf()
    t.SetTranslation(gp_Vec(*offset))
    loc = TopLoc_Location(t)
    moved = [([b.Moved(loc) for b in bodies], cols) for bodies, cols in parts]
    doc = TDocStd_Document(TCollection_ExtendedString("doc"))
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    lab = st.AddShape(compound([b for bodies, _ in moved for b in bodies]), False)
    TDataStd_Name.Set_s(lab, TCollection_ExtendedString(name))

    def paint(shape, rgb):
        sub = st.AddSubShape(lab, shape)
        if not sub.IsNull():
            ct.SetColor(sub, Quantity_Color(*rgb, Quantity_TOC_RGB), XCAFDoc_ColorSurf)

    for bodies, cols in moved:
        # цвет на каждой грани: цвет на теле целиком FreeCAD читает не у всех тел (проверено на CMUX2027)
        fl = [f for b in bodies for f in faces(b)]
        for f, c in zip(fl, cols):
            if c:
                paint(f, c)
    Interface_Static.SetCVal_s("write.step.schema", "AP214IS")
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    Interface_Static.SetIVal_s("write.surfacecurve.mode", 0)
    w = STEPCAFControl_Writer()
    w.SetColorMode(True)
    w.SetLayerMode(False)
    w.Transfer(doc, STEPControl_AsIs)
    if w.Write(path) != IFSelect_RetDone:
        raise RuntimeError("STEP write failed: " + path)


def edges_count(shape):
    return count(shape, TopAbs_EDGE)
