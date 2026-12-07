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


def edges_count(shape):
    return count(shape, TopAbs_EDGE)
