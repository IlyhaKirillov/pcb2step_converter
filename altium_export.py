# -*- coding: utf-8 -*-
"""
Выгрузка STEP и Gerber из проекта Altium Designer без участия пользователя.

Как работает:
  1. во временной папке создаётся OutJob с двумя выгрузками:
     Gerber (шелкография, маска, контур; по желанию медь) и STEP (Export As Single Part);
  2. там же создаётся скрипт DelphiScript: открыть проект и OutJob, запустить
     выгрузку, записать журнал и закрыть Altium;
  3. Altium запускается командой  X2.EXE -RScriptingSystem:RunScript(...)
Проект пользователя не меняется: OutJob в него не добавляется и не сохраняется.
"""

import ctypes
import glob
import os
import re
import subprocess
import threading
import time
from ctypes import wintypes

# Остановка выгрузки кнопкой «✕» в окне: событие ставит окно, его проверяют этапы выгрузки.
# Altium и транслятор NX прерываются сразу (процесс завершается), начатая сборка STEP дорабатывает.
CANCEL = threading.Event()


class Cancelled(RuntimeError):
    """Выгрузка остановлена пользователем."""


def check_cancel():
    if CANCEL.is_set():
        raise Cancelled("Остановлено пользователем")

# Коды слоёв в OutJob (Plot.Set), проверены по расширениям получившихся файлов
LAYER_CODES = {
    "top_layer": 16777217, "bottom_layer": 16842751,
    "top_overlay": 16973830, "bottom_overlay": 16973831,
    "top_solder": 16973834, "bottom_solder": 16973835,
}

GERBER_CFG = (
    "AddToAllLayerClasses.Set= |AddToAllPlots.Set=SerializeLayerHash.Version~2,ClassName~TLayerToBoolean|"
    "CentrePlots=False|DrillDrawingSymbol=GraphicsSymbol|DrillDrawingSymbolSize=500000|EmbeddedApertures=True|"
    "FilmBorderSize=10000000|FilmXSize=200000000|FilmYSize=160000000|FlashAllFills=False|FlashPadShapes=True|"
    "G54OnApertureChange=False|GenerateDRCRulesFile=False|GenerateReliefShapes=True|GenerateReports=False|"
    "GerberUnit=Metric|IncludeUnconnectedMidLayerPads=False|LayerClassesMirror.Set= |LayerClassesPlot.Set= |"
    "LeadingAndTrailingZeroesMode=SuppressLeadingZeroes|MaxApertureSize=2500000|MergePadAndRegion=False|"
    "MinusApertureTolerance=50|Mirror.Set=SerializeLayerHash.Version~2,ClassName~TLayerToBoolean|"
    "MirrorDrillDrawingPlots=False|MirrorDrillGuidePlots=False|NoRegularPolygons=False|NumberOfDecimals=5|"
    "OptimizeChangeLocationCommands=True|OriginPosition=Relative|OutputFormat=Different|Panelize=False|"
    "Plot.Set=SerializeLayerHash.Version~2,ClassName~TLayerToBoolean,{plot}|PlotBoardProfile=True|"
    "PlotBoardProfileFileName= |PlotPositivePlaneLayers=False|PlotUsedDrillDrawingLayerPairs=False|"
    "PlotUsedDrillGuideLayerPairs=False|PlusApertureTolerance=50|Record=GerberView|SoftwareArcs=False|"
    "Sorted=False|DocumentPath={pcb}"
)

STEP_CFG = (
    "Record=ExportSTEPView|ExportComponentOptions=0|ExportModelsOption=2|ExportHolesOption=0|"
    "CanSelectPrimitives=False|IncludeMechanicalPadHoles=True|IncludeElectricalPadHoles=True|"
    "IncludeFreePadHoles=True|ExportFoldedBoard=False|ExportFoldedBoardRate=100|ComponentSuffixType=0|"
    "ComponentSuffix= |ExportCopperOption=0|ExportCopperLayer=1|ExportPadAndViaBarrelsOnly=False|"
    "IgnoreBoardCopperLayerColors=False|ExportAsSinglePart=True|DocumentPath={pcb}"
)

MEDIUM = "pcb_step_plus"

# ---------------------------------------------------------------------------
# Gerber для производства (вкладка «Gerber»). Настройки — как в OutJob, по которому заказывались
# платы в Резоните (Production-February-2026\PCBs\BRT_RZNT_1\Job1.OutJob), и по инструкции Резонита
# для Altium: мм 4:4, встроенные апертуры (RS274X), без зеркала, Include unconnected mid-layer pads.
# ---------------------------------------------------------------------------
MECH_BASE = 16908288                    # Mechanical N = MECH_BASE + N (Mechanical 4 = 16908292)
PASTE_CODES = (16973832, 16973833)      # Top Paste, Bottom Paste — только для трафарета

GERBER_PROD_CFG = (
    "AddToAllLayerClasses.Set= |AddToAllPlots.Set=SerializeLayerHash.Version~2,ClassName~TPlotLayerStateArray|"
    "CentrePlots=False|DrillDrawingSymbol=GraphicsSymbol|DrillDrawingSymbolSize=500000|EmbeddedApertures=True|"
    "FilmBorderSize=10000000|FilmXSize=200000000|FilmYSize=160000000|FlashAllFills=False|FlashPadShapes=True|"
    "G54OnApertureChange=False|GenerateDRCRulesFile=False|GenerateReliefShapes=True|GenerateReports=True|"
    "GerberUnit=Metric|IncludeUnconnectedMidLayerPads=True|LayerClassesMirror.Set= |LayerClassesPlot.Set= |"
    "LeadingAndTrailingZeroesMode=SuppressLeadingZeroes|MaxApertureSize=2500000|MergePadAndRegion=False|"
    "MinusApertureTolerance=50|Mirror.Set=SerializeLayerHash.Version~2,ClassName~TPlotLayerStateArray|"
    "MirrorDrillDrawingPlots=False|MirrorDrillGuidePlots=False|NoRegularPolygons=False|NumberOfDecimals=4|"
    "OptimizeChangeLocationCommands=True|OriginPosition=Relative|OutputFormat=Different|Panelize=False|"
    "Plot.Set=SerializeLayerHash.Version~2,ClassName~TPlotLayerStateArray,{plot}|PlotBoardProfile=True|"
    "PlotBoardProfileFileName= |PlotPositivePlaneLayers=False|PlotUsedDrillDrawingLayerPairs=False|"
    "PlotUsedDrillGuideLayerPairs=False|PlusApertureTolerance=50|Record=GerberView|SoftwareArcs=False|"
    "Sorted=False|DocumentPath={pcb}"
)

DRILL_PROD_CFG = (
    "BoardEdgeRoutToolDia=2000000|GenerateBoardEdgeRout=False|GenerateDrilledSlotsG85=True|"
    "GenerateEIADrillFile=False|GenerateSeparatePlatedNonPlatedFiles=False|GenerateSeparateViaTypeFiles=False|"
    "GenerateToolsByDrillSymbols=False|NumberOfDecimals=4|NumberOfUnits=4|OptimizeChangeLocationCommands=True|"
    "OriginPosition=Relative|Record=DrillView|Units=Metric|ZeroesMode=SuppressTrailingZeroes|DocumentPath={pcb}"
)

# Mechanical-слои, которые выгружаются всегда: 1 и 4 — где бывает контур (у части плат BRT он на
# Mechanical 1, а Резониту нужен на Mechanical 4: gerber_prod переименует файл), 3 — внутренние вырезы.
PROD_MECH = (1, 3, 4)


def prod_plot_codes(stack, paste=False):
    """Коды слоёв для Gerber производства: медь из стека платы, шелкография, маска, Mechanical 1/3/4,
    по желанию паста."""
    copper = [l["id"] for l in stack.get("layers", []) if l["kind"] == "copper"]
    if not copper:
        copper = [LAYER_CODES["top_layer"], LAYER_CODES["bottom_layer"]]
    codes = copper + [LAYER_CODES[k] for k in ("top_overlay", "bottom_overlay", "top_solder", "bottom_solder")]
    codes += [MECH_BASE + n for n in PROD_MECH]
    if paste:
        codes += list(PASTE_CODES)
    return codes


def make_outjob(path, pcb_path, out_dir, copper=False, gerber=True, step=True):
    """OutJob с выгрузками Gerber и/или STEP в папку out_dir."""
    layers = ["top_overlay", "bottom_overlay", "top_solder", "bottom_solder"]
    if copper:
        layers += ["top_layer", "bottom_layer"]
    plot = ",".join("%d~1" % LAYER_CODES[k] for k in layers)
    outputs = []
    if gerber:
        outputs.append(("Gerber", "Gerber Files", "Fabrication", GERBER_CFG.format(plot=plot, pcb=pcb_path)))
    if step:
        outputs.append(("ExportSTEP", "STEP", "Export", STEP_CFG.format(pcb=pcb_path)))
    write_outjob(path, pcb_path, out_dir, outputs)


def make_prod_outjob(path, pcb_path, out_dir, codes):
    """OutJob для производства: Gerber (слои codes) + программа сверления (NC Drill), обе в out_dir."""
    plot = ",".join("%d~1" % c for c in codes)
    write_outjob(path, pcb_path, out_dir, [
        ("Gerber", "Gerber Files", "Fabrication", GERBER_PROD_CFG.format(plot=plot, pcb=pcb_path)),
        ("NC Drill", "NC Drill Files", "Fabrication", DRILL_PROD_CFG.format(pcb=pcb_path))])


def write_outjob(path, pcb_path, out_dir, outputs):
    """Файл OutJob: outputs — [(тип, имя, категория, строка настроек)], все в одну папку out_dir."""
    pcb_name = os.path.basename(pcb_path)
    lines = [
        "[OutputJobFile]", "Version=1.0", "Caption=", "Description=",
        "[OutputGroup1]", "Name=" + os.path.basename(path), "Description=",
        "TargetOutputMedium=" + MEDIUM, "VariantName=[No Variations]", "VariantScope=1",
        "CurrentConfigurationName=", "TargetPrinter=Virtual Printer",
        "PrinterOptions=Record=PrinterOptions|Copies=1|Duplex=1|TrueTypeOptions=3|Collate=1|PrintJobKind=1|PrintWhat=1",
        "OutputMedium1=" + MEDIUM, "OutputMedium1_Type=GeneratedFiles",
    ]
    for n, (otype, oname, ocat, cfg) in enumerate(outputs, start=1):
        lines += [
            "OutputType%d=%s" % (n, otype), "OutputName%d=%s" % (n, oname), "OutputCategory%d=%s" % (n, ocat),
            "OutputDocumentPath%d=%s" % (n, pcb_name), "OutputVariantName%d=" % n, "OutputEnabled%d=1" % n,
            "OutputEnabled%d_OutputMedium1=%d" % (n, n), "OutputDefault%d=0" % n,
            "Configuration%d_Name1=OutputConfigurationParameter1" % n,
            "Configuration%d_Item1=%s" % (n, cfg),
        ]
    lines += [
        "[GeneratedFilesSettings]",
        "RelativeOutputPath1=" + out_dir.rstrip("\\") + "\\", "OpenOutputs1=0", "AddToProject1=0",
        "TimestampFolder1=0", "UseOutputName1=0", "OpenODBOutput1=0", "OpenGerberOutput1=0",
        "OpenNCDrillOutput1=0", "OpenIPCOutput1=0", "EnableReload1=0",
    ]
    with open(path, "w", encoding="mbcs", newline="\r\n") as f:
        f.write("\n".join(lines) + "\n")


def _pas_str(s):
    return "'" + s.replace("'", "''") + "'"


def make_script(folder, project, log_path, pcb_path, outjob_gerber, outjob_step, libs=(), quit_after=True,
                bom_path=None, vias_path=None, asm_path=None):
    """Скрипт DelphiScript + проект скрипта .PrjScr. Пути вшиваются в текст.
    Порядок: Gerber с исходной платы -> обновление компонентов из библиотек (в памяти)
    -> STEP. Так шелкография остаётся как на реальной плате, а 3D-модели берутся свежие.
    outjob_step=None — только первый OutJob (Gerber для производства).
    bom_path — записать туда список компонентов платы (DumpComponents) для BOM.
    vias_path — записать туда переходные отверстия (DumpVias).
    asm_path — записать туда площадки и габариты компонентов (DumpAssembly) для раздела Assembly."""
    # Имя процедуры не должно совпадать со словами Delphi (Export, Program и т.п.):
    # иначе парсер AD25 выдаёт "Program name expected". Журнал передаётся в Log параметром.
    # Журнал — каждый шаг в новый файл <log>_<число строк>.txt: если Python (или антивирус) держит
    # прошлый файл открытым, SaveToFile в тот же файл упал бы с «Cannot create file» (см. README, 6).
    pas = r"""Procedure Log(SL : TStringList; Msg : String);
Begin
  SL.Add(DateTimeToStr(Now) + '  ' + Msg);
  SL.SaveToFile(%(log)s + IntToStr(SL.Count) + '.txt');
End;

Procedure RunOutJob(SL : TStringList; JobPath : String);
Var
  Doc : IServerDocument;
Begin
  Doc := Client.OpenDocument('OUTPUTJOB', JobPath);
  If Doc = Nil Then
  Begin
    Log(SL, 'ERROR outjob not opened: ' + JobPath);
    Exit;
  End;
  Client.ShowDocument(Doc);
  ResetParameters;
  AddStringParameter('Action', 'Run');
  AddStringParameter('ObjectKind', 'OutputBatch');
  AddStringParameter('OutputMedium', %(medium)s);
  AddStringParameter('PromptOverwrite', 'FALSE');
  AddStringParameter('OpenOutput', 'FALSE');
  RunProcess('WorkspaceManager:GenerateReport');
  Log(SL, 'generated: ' + JobPath);
  Client.CloseDocument(Doc);
End;


// Число компонентов платы, у которых посадочное место есть в библиотеке (для журнала).
Function CountMatched(Board : IPCB_Board; Lib : IPCB_Library) : Integer;
Var
  It   : IPCB_BoardIterator;
  Comp : IPCB_Component;
  N    : Integer;
Begin
  N := 0;
  It := Board.BoardIterator_Create;
  It.AddFilter_ObjectSet(MkSet(eComponentObject));
  It.AddFilter_LayerSet(AllLayers);
  It.AddFilter_Method(eProcessAll);
  Comp := It.FirstPCBObject;
  While Comp <> Nil Do
  Begin
    If Lib.GetComponentByName(Comp.Pattern) <> Nil Then N := N + 1;
    Comp := It.NextPCBObject;
  End;
  Board.BoardIterator_Destroy(It);
  Result := N;
End;

// Компоненты платы для BOM (bom.py): строка на компонент, поля через табуляцию — обозначение,
// Comment, посадочное место, сторона (1 — Bottom), X и Y от начала координат платы (мм), поворот,
// SourceUniqueId, SourceLibReference, SourceDescription, ComponentKind, выводов, выводов с отверстием.
Procedure DumpComponents(SL : TStringList; Board : IPCB_Board; FilePath : String);
Var
  It   : IPCB_BoardIterator;
  GIt  : IPCB_GroupIterator;
  Comp : IPCB_Component;
  Pad  : IPCB_Pad;
  Lst  : TStringList;
  N, NH, Side : Integer;
Begin
  Lst := TStringList.Create;
  It := Board.BoardIterator_Create;
  It.AddFilter_ObjectSet(MkSet(eComponentObject));
  It.AddFilter_LayerSet(AllLayers);
  It.AddFilter_Method(eProcessAll);
  Comp := It.FirstPCBObject;
  While Comp <> Nil Do
  Begin
    N := 0;
    NH := 0;
    GIt := Comp.GroupIterator_Create;
    GIt.AddFilter_ObjectSet(MkSet(ePadObject));
    Pad := GIt.FirstPCBObject;
    While Pad <> Nil Do
    Begin
      N := N + 1;
      If Pad.HoleSize > 0 Then NH := NH + 1;
      Pad := GIt.NextPCBObject;
    End;
    Comp.GroupIterator_Destroy(GIt);
    If Comp.Layer = eBottomLayer Then Side := 1 Else Side := 0;
    Lst.Add(Comp.Name.Text + #9 + Comp.Comment.Text + #9 + Comp.Pattern + #9 + IntToStr(Side) + #9 +
            FloatToStr(CoordToMMs(Comp.X - Board.XOrigin)) + #9 + FloatToStr(CoordToMMs(Comp.Y - Board.YOrigin)) + #9 +
            FloatToStr(Comp.Rotation) + #9 + Comp.SourceUniqueId + #9 + Comp.SourceLibReference + #9 +
            Comp.SourceDescription + #9 + IntToStr(Comp.ComponentKind) + #9 + IntToStr(N) + #9 + IntToStr(NH));
    Comp := It.NextPCBObject;
  End;
  Board.BoardIterator_Destroy(It);
  Lst.SaveToFile(FilePath);
  Log(SL, 'components: ' + IntToStr(Lst.Count));
  Lst.Free;
End;

// Переходные отверстия: X, Y (мм от начала координат платы), отверстие, диаметр площадки.
// Altium в STEP их не вырезает — это делает pcb_step_plus.py.
Procedure DumpVias(SL : TStringList; Board : IPCB_Board; FilePath : String);
Var
  It  : IPCB_BoardIterator;
  Via : IPCB_Via;
  Lst : TStringList;
Begin
  Lst := TStringList.Create;
  It := Board.BoardIterator_Create;
  It.AddFilter_ObjectSet(MkSet(eViaObject));
  It.AddFilter_LayerSet(AllLayers);
  It.AddFilter_Method(eProcessAll);
  Via := It.FirstPCBObject;
  While Via <> Nil Do
  Begin
    Lst.Add(FloatToStr(CoordToMMs(Via.X - Board.XOrigin)) + #9 + FloatToStr(CoordToMMs(Via.Y - Board.YOrigin)) + #9 +
            FloatToStr(CoordToMMs(Via.HoleSize)) + #9 + FloatToStr(CoordToMMs(Via.Size)));
    Via := It.NextPCBObject;
  End;
  Board.BoardIterator_Destroy(It);
  Lst.SaveToFile(FilePath);
  Log(SL, 'vias: ' + IntToStr(Lst.Count));
  Lst.Free;
End;

// Для раздела Assembly (read_assembly): площадки и габариты 3D-тел компонентов, мм от начала координат платы.
// Строки через табуляцию:
//   B  обозначение  сторона(1 — Bottom)  левый  нижний  правый  верхний  высота   — габарит 3D-тел (нет тел —
//      по контуру компонента без надписей, высота 0)
//   P  обозначение  X  Y  размер_X  размер_Y  форма(TShape)  поворот  слой  отверстие
// Ошибка здесь не должна ломать выгрузку, поэтому в журнал пишется WARN, а не ERROR.
Procedure DumpAssembly(SL : TStringList; Board : IPCB_Board; FilePath : String);
Var
  It    : IPCB_BoardIterator;
  GIt   : IPCB_GroupIterator;
  Comp  : IPCB_Component;
  Obj   : IPCB_Primitive;
  R     : TCoordRect;
  Lst   : TStringList;
  L, B, Rt, T, H : TCoord;
  Has, Side, NP : Integer;
Begin
  Lst := TStringList.Create;
  NP := 0;
  Try
    It := Board.BoardIterator_Create;
    It.AddFilter_ObjectSet(MkSet(eComponentObject));
    It.AddFilter_LayerSet(AllLayers);
    It.AddFilter_Method(eProcessAll);
    Comp := It.FirstPCBObject;
    While Comp <> Nil Do
    Begin
      If Comp.Layer = eBottomLayer Then Side := 1 Else Side := 0;
      Has := 0;
      H := 0;
      GIt := Comp.GroupIterator_Create;
      GIt.AddFilter_ObjectSet(MkSet(ePadObject, eComponentBodyObject));
      Obj := GIt.FirstPCBObject;
      While Obj <> Nil Do
      Begin
        If Obj.ObjectId = ePadObject Then
        Begin
          Lst.Add('P' + #9 + Comp.Name.Text + #9 + FloatToStr(CoordToMMs(Obj.X - Board.XOrigin)) + #9 +
                  FloatToStr(CoordToMMs(Obj.Y - Board.YOrigin)) + #9 + FloatToStr(CoordToMMs(Obj.TopXSize)) + #9 +
                  FloatToStr(CoordToMMs(Obj.TopYSize)) + #9 + IntToStr(Obj.TopShape) + #9 +
                  FloatToStr(Obj.Rotation) + #9 + IntToStr(Obj.Layer) + #9 + FloatToStr(CoordToMMs(Obj.HoleSize)));
          NP := NP + 1;
        End
        Else
        Begin
          R := Obj.BoundingRectangle;
          If (Has = 0) Or (R.Left < L) Then L := R.Left;
          If (Has = 0) Or (R.Bottom < B) Then B := R.Bottom;
          If (Has = 0) Or (R.Right > Rt) Then Rt := R.Right;
          If (Has = 0) Or (R.Top > T) Then T := R.Top;
          If Obj.OverallHeight > H Then H := Obj.OverallHeight;
          Has := 1;
        End;
        Obj := GIt.NextPCBObject;
      End;
      Comp.GroupIterator_Destroy(GIt);
      If Has = 0 Then
      Begin
        R := Comp.BoundingRectangleNoNameComment;
        L := R.Left; B := R.Bottom; Rt := R.Right; T := R.Top;
      End;
      Lst.Add('B' + #9 + Comp.Name.Text + #9 + IntToStr(Side) + #9 + FloatToStr(CoordToMMs(L - Board.XOrigin)) + #9 +
              FloatToStr(CoordToMMs(B - Board.YOrigin)) + #9 + FloatToStr(CoordToMMs(Rt - Board.XOrigin)) + #9 +
              FloatToStr(CoordToMMs(T - Board.YOrigin)) + #9 + FloatToStr(CoordToMMs(H)));
      Comp := It.NextPCBObject;
    End;
    Board.BoardIterator_Destroy(It);
  Except
    Log(SL, 'WARN assembly dump failed');
  End;
  Lst.SaveToFile(FilePath);
  Log(SL, 'assembly pads: ' + IntToStr(NP));
  Lst.Free;
End;

// Обновить посадочные места платы из библиотеки LibPath штатной командой
// «Update PCB With All Footprints» (PCB:UpdateFootprints Mode=All). Она показывает окно
// «Component(s) Update Options» — его нажимает OK программа снаружи (altium_export.py).
// Компоненты, посадочных мест которых нет в библиотеке, не меняются.
Procedure UpdateFromLib(SL : TStringList; PcbDoc : IServerDocument; Board : IPCB_Board; LibPath : String);
Var
  LibDoc : IServerDocument;
  Lib    : IPCB_Library;
Begin
  LibDoc := Client.OpenDocument('PCBLIB', LibPath);
  If LibDoc = Nil Then Begin Log(SL, 'WARN library not opened: ' + LibPath); Exit; End;
  Lib := PCBServer.GetPCBLibraryByPath(LibPath);
  If Lib <> Nil Then Log(SL, 'library ' + LibPath + ': components with footprint in library ' +
                          IntToStr(CountMatched(Board, Lib)));
  Client.ShowDocument(LibDoc);
  ResetParameters;
  AddStringParameter('Mode', 'All');
  RunProcess('PCB:UpdateFootprints');
  Log(SL, 'library applied: ' + LibPath);
  Client.ShowDocument(PcbDoc);
End;

Procedure RunExport;
Var
  SL     : TStringList;
  WS     : IWorkspace;
  Prj    : IProject;
  PcbDoc : IServerDocument;
  Board  : IPCB_Board;
Begin
  SL := TStringList.Create;
  Log(SL, 'start');
  PcbDoc := Nil;
  Try
    WS := GetWorkspace;
    Prj := WS.DM_OpenProject(%(prj)s, True);
    If Prj = Nil Then Log(SL, 'ERROR project not opened') Else Log(SL, 'project opened');
    PcbDoc := Client.OpenDocument('PCB', %(pcb)s);
    If PcbDoc = Nil Then Log(SL, 'ERROR pcb not opened') Else Client.ShowDocument(PcbDoc);
    RunOutJob(SL, %(job_g)s);
    Board := PCBServer.GetPCBBoardByPath(%(pcb)s);
    If Board = Nil Then Log(SL, 'WARN board interface nil, libraries skipped') Else
    Begin
%(bom)s
%(vias)s
%(asm)s
%(libs)s
    End;
    If PcbDoc <> Nil Then Client.ShowDocument(PcbDoc);
    %(job_s_call)s
  Except
    Log(SL, 'ERROR exception');
  End;
  // плата изменилась только в памяти (обновление из библиотек) — не сохраняем,
  // иначе при выходе Altium спросит про сохранение и автоматика встанет
  If PcbDoc <> Nil Then PcbDoc.Modified := False;
  Log(SL, 'finish');
  SL.Free;
  %(quit)s
End;
""" % {"log": _pas_str(log_path), "prj": _pas_str(project), "pcb": _pas_str(pcb_path),
       "job_g": _pas_str(outjob_gerber),
       # без второго OutJob (выгрузка для производства) — только первый
       "job_s_call": "RunOutJob(SL, %s);" % _pas_str(outjob_step) if outjob_step else "",
       "medium": _pas_str(MEDIUM), "detail": 5,
       "libs": "\n".join("      UpdateFromLib(SL, PcbDoc, Board, %s);" % _pas_str(l) for l in libs),
       # список компонентов для BOM — с исходной платы, до обновления из библиотек
       "bom": "      DumpComponents(SL, Board, %s);" % _pas_str(bom_path) if bom_path else "",
       "vias": "      DumpVias(SL, Board, %s);" % _pas_str(vias_path) if vias_path else "",
       "asm": "      DumpAssembly(SL, Board, %s);" % _pas_str(asm_path) if asm_path else "",
       "quit": "ResetParameters; RunProcess('Client:QuitFromEDAClient');" if quit_after else ""}
    pas_path = os.path.join(folder, "pcb_step_plus.pas")
    prj_path = os.path.join(folder, "pcb_step_plus.PrjScr")
    with open(pas_path, "w", encoding="mbcs", newline="\r\n") as f:
        f.write(pas)
    with open(prj_path, "w", encoding="mbcs", newline="\r\n") as f:
        f.write("[Design]\nVersion=1.0\n[Document1]\nDocumentPath=pcb_step_plus.pas\n")
    return prj_path


def make_temp_project(path, pcb_path, outjobs, libs=()):
    """Временный проект: плата пользователя (по полному пути, не копируется), наши OutJob
    и библиотеки посадочных мест. Проект пользователя не открывается и не меняется.
    Без проекта OutJob не видит плату как источник данных и ничего не выгружает."""
    docs = [pcb_path] + list(outjobs) + list(libs)
    with open(path, "w", encoding="mbcs", newline="\r\n") as f:
        f.write("[Design]\nVersion=1.0\n")
        for i, d in enumerate(docs, start=1):
            f.write("[Document%d]\nDocumentPath=%s\n" % (i, d))


# Версии Altium Designer в окне выбора (сверху вниз). Проверена только 25.8.1, 23 и 24 — нет.
ALTIUM_MAJORS = ("25", "24", "23")
ALTIUM_TESTED = ("25",)


def default_altium_exe(major):
    """Стандартный путь установки AD<major> — запасной вариант, если в реестре его нет."""
    return os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Altium", "AD" + major, "X2.EXE")


def altium_installs():
    """Установленные Altium Designer, новые сверху: [{"major", "version", "exe"}].
    Altium пишет установки в HKLM\\SOFTWARE\\Altium\\Builds\\<имя>: ProgramsInstallPath, Version.
    Путь берётся из реестра: папку при установке могли переименовать или поставить на другой диск."""
    import winreg
    found = []
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Altium\Builds")
    except OSError:
        root = None
    if root is not None:
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(root, i)
            except OSError:
                break
            i += 1
            try:
                k = winreg.OpenKey(root, sub)
                path = winreg.QueryValueEx(k, "ProgramsInstallPath")[0]
                ver = winreg.QueryValueEx(k, "Version")[0]
            except OSError:
                continue
            exe = os.path.join(path, "X2.EXE")
            if os.path.exists(exe):
                found.append({"major": ver.split(".")[0], "version": ver, "exe": exe})
    if not found:
        for exe in glob.glob(os.path.join(os.path.dirname(os.path.dirname(default_altium_exe("0"))),
                                          "AD*", "X2.EXE")):
            ver = exe_version(exe) or "0"
            found.append({"major": ver.split(".")[0], "version": ver, "exe": exe})

    def key(d):
        return tuple(int(x) for x in d["version"].split(".") if x.isdigit())
    return sorted(found, key=key, reverse=True)


def altium_for(major):
    """X2.EXE для AD<major>: из реестра (самая новая сборка этой версии), иначе стандартный путь."""
    for d in altium_installs():
        if d["major"] == major:
            return d["exe"]
    return default_altium_exe(major)


def find_altium():
    """Путь к X2.EXE самой новой установленной версии Altium Designer или None."""
    found = altium_installs()
    return found[0]["exe"] if found else None


def exe_version(path):
    """Версия файла exe из его ресурсов (как в «Свойства » Подробно»), например '25.8.1.18', или None."""
    ver = ctypes.windll.version
    ver.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    ver.GetFileVersionInfoSizeW.restype = wintypes.DWORD
    ver.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
    ver.GetFileVersionInfoW.restype = wintypes.BOOL
    ver.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                   ctypes.POINTER(wintypes.UINT)]
    ver.VerQueryValueW.restype = wintypes.BOOL
    try:
        size = ver.GetFileVersionInfoSizeW(path, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ver.GetFileVersionInfoW(path, 0, size, buf):
            return None
        p, n = ctypes.c_void_p(), wintypes.UINT()
        if not ver.VerQueryValueW(buf, "\\", ctypes.byref(p), ctypes.byref(n)) or not p.value:
            return None
        # VS_FIXEDFILEINFO: подпись, версия структуры, FileVersionMS, FileVersionLS
        ffi = ctypes.cast(p, ctypes.POINTER(wintypes.DWORD * 4)).contents
        if ffi[0] != 0xFEEF04BD:
            return None
        ms, ls = ffi[2], ffi[3]
        return "%d.%d.%d.%d" % (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)
    except OSError:
        return None


def project_pcbs(project):
    """Платы (.PcbDoc) проекта — полные пути, в порядке файла проекта."""
    base = os.path.dirname(os.path.abspath(project))
    out = []
    with open(project, encoding="mbcs", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line.startswith("DocumentPath=") and line.lower().endswith(".pcbdoc"):
                p = line.split("=", 1)[1]
                full = os.path.normpath(p if os.path.isabs(p) else os.path.join(base, p))
                out.append(full)
    return out


def default_pcb(project):
    """Плата по умолчанию: с тем же именем, что и проект, иначе первая в проекте."""
    pcbs = project_pcbs(project)
    if not pcbs:
        raise RuntimeError("В проекте нет плат .PcbDoc: " + project)
    stem = os.path.splitext(os.path.basename(project))[0].lower()
    return next((p for p in pcbs if os.path.splitext(os.path.basename(p))[0].lower() == stem), pcbs[0])


def altium_running():
    # вывод tasklist в кодировке консоли (OEM), поэтому декодируем явно
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq X2.EXE", "/NH"], capture_output=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return b"X2.EXE" in out.stdout.upper()


def project_pcblibs(project):
    """Библиотеки посадочных мест (.PcbLib), подключённые к проекту, — полные пути
    (только существующие на диске)."""
    base = os.path.dirname(os.path.abspath(project))
    out = []
    with open(project, encoding="mbcs", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line.startswith("DocumentPath=") and line.lower().endswith(".pcblib"):
                p = line.split("=", 1)[1]
                full = os.path.normpath(p if os.path.isabs(p) else os.path.join(base, p))
                out.append(full)
    return out


# Коды слоёв в записях стека .PcbDoc (V9_STACK_LAYERn_LAYERID) — те же, что в OutJob
_STACK_TOP, _STACK_BOT = LAYER_CODES["top_layer"], LAYER_CODES["bottom_layer"]


def _len_mm(s):
    """'9.8425mil' / '0.25mm' -> мм. Другие единицы — None."""
    s = s.strip().lower()
    try:
        if s.endswith("mil"):
            return float(s[:-3]) * 0.0254
        if s.endswith("mm"):
            return float(s[:-2])
    except ValueError:
        pass
    return None


def pcb_stack(pcb_path):
    """Стек слоёв платы прямо из файла .PcbDoc, без Altium (доли секунды).

    .PcbDoc — OLE-контейнер; настройки платы лежат в потоке Board6/Data текстом
    '|КЛЮЧ=ЗНАЧЕНИЕ|...'. Слои стека: V9_STACK_LAYERn_NAME / LAYERID / COPTHICK (медь) /
    DIELHEIGHT (диэлектрик и маска, у маски DIELTYPE=3).
    Возвращает {"core_mm": медь + диэлектрик от Top Layer до Bottom Layer,
                "mask_mm": маска сверху + снизу, "total_mm": core + mask (толщина платы в STEP),
                "copper_layers": число слоёв меди,
                "layers": [{"name", "kind": "mask"/"copper"/"dielectric", "mm", "material"}] сверху вниз}
    или {"error": причина}, если толщину надёжно не определить (тогда её покажет выгрузка).
    """
    import re
    import olefile                      # чтение OLE (формат .PcbDoc), чистый Python
    try:
        with olefile.OleFileIO(pcb_path) as ole:
            data = ole.openstream("Board6/Data").read().decode("mbcs", errors="replace")
    except Exception as e:
        return {"error": "не удалось прочитать файл платы (%s)" % e}

    if len(set(re.findall(r"\|V9_SUBSTACK(\d+)_ID=", data))) > 1:
        return {"error": "в плате несколько стеков слоёв (rigid-flex)"}
    layers = {}
    for n, key, val in re.findall(r"\|V9_STACK_LAYER(\d+)_([A-Z]+)=([^|]*)", data):
        layers.setdefault(int(n), {})[key] = val
    order = sorted(layers)
    ids = [int(layers[i].get("LAYERID", "0") or 0) for i in order]
    if _STACK_TOP not in ids or _STACK_BOT not in ids:
        return {"error": "в файле платы не найден стек слоёв"}
    i_top, i_bot = ids.index(_STACK_TOP), ids.index(_STACK_BOT)

    core = mask = 0.0
    copper = 0
    stack = []                          # слои сверху вниз — для картинки стека в окне
    for k, i in enumerate(order):
        rec = layers[i]
        inside = i_top <= k <= i_bot    # медь и диэлектрик между Top Layer и Bottom Layer
        if inside and "COPTHICK" in rec:
            kind, t = "copper", _len_mm(rec["COPTHICK"])
        elif inside and "DIELHEIGHT" in rec:
            kind, t = "dielectric", _len_mm(rec["DIELHEIGHT"])
        elif not inside and rec.get("DIELTYPE") == "3":
            kind, t = "mask", _len_mm(rec.get("DIELHEIGHT", "0mm"))
        else:
            continue                    # шелкография, паста и т.п. — толщины нет
        if t is None:
            return {"error": "непонятные единицы толщины слоя %s" % rec.get("NAME", "?")}
        if kind == "mask":
            mask += t
        else:
            core += t
            copper += kind == "copper"
        stack.append({"name": rec.get("NAME", "?"), "kind": kind, "mm": t, "id": ids[k],
                      "material": rec.get("DIELMATERIAL", "").strip()})
    # Altium строит тело платы в STEP вместе с маской: BrakeLight_2026 — 1.20 + 0.50 = 1.70 мм в STEP
    return {"core_mm": core, "mask_mm": mask, "total_mm": core + mask, "copper_layers": copper,
            "layers": stack}


# ---------------------------------------------------------------------------
# Окна Altium во время выгрузки (Windows API через ctypes)
# ---------------------------------------------------------------------------
# Окна, в которых программа сама нажимает кнопку: заголовок -> текст кнопки.
AUTO_PRESS = {"Component(s) Update Options": "OK"}
# Окно перед выгрузкой, если на плате есть проблемы (например, не перезалитые полигоны). Оно на WPF:
# кнопок Windows в нём нет, поэтому кнопка нажимается по имени через UI Automation (press_wpf).
HEALTH_TITLE = "PCB Health Check Issues Detected"
HEALTH_BUTTON = "Generate Outputs"
HEALTH_FILE = "altium_health.txt"        # в рабочей папке выгрузки: что нашёл Altium (read_health)

_user32 = ctypes.windll.user32
_WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_BM_CLICK = 0x00F5


def _wtext(h):
    n = _user32.GetWindowTextLengthW(h)
    buf = ctypes.create_unicode_buffer(n + 1)
    _user32.GetWindowTextW(h, buf, n + 1)
    return buf.value


def _wclass(h):
    buf = ctypes.create_unicode_buffer(256)
    _user32.GetClassNameW(h, buf, 256)
    return buf.value


def _top_windows():
    out = []

    def cb(h, _):
        if _user32.IsWindowVisible(h):
            out.append(h)
        return True
    _user32.EnumWindows(_WNDENUMPROC(cb), 0)
    return out


def _children(h):
    out = []

    def cb(c, _):
        out.append(c)
        return True
    _user32.EnumChildWindows(h, _WNDENUMPROC(cb), 0)
    return out


def press_wpf(hwnd, button):
    """Нажать кнопку с текстом button в окне WPF. Возвращает (нажата, тексты окна).
    UI Automation — через PowerShell (есть в Windows), чтобы не добавлять библиотеку в сборку."""
    script = """
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$A = [System.Windows.Automation.AutomationElement]
$w = $A::FromHandle([IntPtr]%d)
$all = $w.FindAll('Descendants', [System.Windows.Automation.Condition]::TrueCondition)
$b = $null
foreach ($e in $all) {
    $t = $e.Current.ControlType
    if ($t -eq [System.Windows.Automation.ControlType]::Text) { 'T ' + $e.Current.Name }
    if ($t -eq [System.Windows.Automation.ControlType]::Button -and $e.Current.Name -eq '%s') { $b = $e }
}
if ($b) { $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); 'PRESSED' }
""" % (hwnd, button)
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return False, []
    lines = r.stdout.decode("utf-8", "replace").splitlines()
    return "PRESSED" in lines, [s[2:].strip() for s in lines if s.startswith("T ")]


def health_items(texts):
    """Строки «проблема: число» из надписей окна PCB Health Check. Altium пишет название и число
    отдельными надписями («Shelved/Modified Polygons», «: 8») — склеиваем."""
    out, prev = [], ""
    for t in texts:
        if re.match(r":\s*\d+$", t):
            out.append(prev + t)
        elif re.search(r"\S:\s*\d+$", t):
            out.append(t)
        prev = t
    return out


def read_health(work_dir):
    """Предупреждения о проблемах платы, которые Altium нашёл перед выгрузкой, — для окна итога."""
    try:
        with open(os.path.join(work_dir, HEALTH_FILE), encoding="utf-8") as f:
            items = [s.strip() for s in f if s.strip()]
    except OSError:
        return []
    text = "Altium нашёл проблемы на плате (PCB Health Check) — медь в выгрузке может быть неверной"
    if items:
        text += ": " + "; ".join(items)
    if not items or any("olygon" in s for s in items):
        text += (". Верните убранные (shelved) полигоны и перезалейте все: Tools » Polygon Pours » "
                 "Repour All, сохраните плату и выгрузите заново")
    return [text + "."]


def handle_dialogs(seen, log, work_dir=None):
    """Нажать кнопку в известных окнах Altium; про остальные диалоги — записать в журнал.
    Возвращает текст окна ошибки скрипта ('Error'), если оно появилось, иначе None."""
    for h in _top_windows():
        title = _wtext(h)
        if title == HEALTH_TITLE:
            ok, texts = press_wpf(h, HEALTH_BUTTON)
            if ok:
                items = health_items(texts)
                log("  ВНИМАНИЕ: Altium: окно «%s» (%s) — нажато %s"
                    % (title, "; ".join(items) or "без подробностей", HEALTH_BUTTON))
                if work_dir:
                    with open(os.path.join(work_dir, HEALTH_FILE), "w", encoding="utf-8") as f:
                        f.write("\n".join(items))
            elif h not in seen:
                seen.add(h)
                log("  Altium показал окно «%s»: кнопка не нажалась, нажмите в нём «%s»" % (title, HEALTH_BUTTON))
            continue
        if title in AUTO_PRESS:
            want = AUTO_PRESS[title]
            for c in _children(h):
                if _wtext(c).replace("&", "") == want and "BUTTON" in _wclass(c).upper():
                    _user32.SendMessageW(c, _BM_CLICK, 0, 0)
                    log("  Altium: окно «%s» — нажато %s" % (title, want))
                    break
            else:
                # кнопка не найдена как отдельное окно: Enter по умолчанию нажимает OK
                _user32.SetForegroundWindow(h)
                _user32.PostMessageW(h, 0x0100, 0x0D, 0)      # WM_KEYDOWN, VK_RETURN
                _user32.PostMessageW(h, 0x0101, 0x0D, 0)      # WM_KEYUP
                log("  Altium: окно «%s» — нажат Enter" % title)
            continue
        cls = _wclass(h)
        if cls in ("TMessageForm", "#32770") and h not in seen:
            seen.add(h)
            texts = [t for t in (_wtext(c) for c in _children(h)) if t]
            log("  Altium показал окно «%s»: %s" % (title, " | ".join(texts)))
            if title.strip().lower() == "error":
                return " | ".join(texts) or "(без текста)"
    return None


def _latest_log(base):
    """Последний файл журнала скрипта: Altium пишет каждый шаг в новый файл <base><N>.txt
    (N — число строк журнала), поэтому полный журнал — в файле с самым большим N. Нет файлов — None."""
    best, best_n = None, -1
    for p in glob.glob(glob.escape(base) + "*.txt"):
        n = os.path.basename(p)[len(os.path.basename(base)):-4]
        if n.isdigit() and int(n) > best_n:
            best, best_n = p, int(n)
    return best


def _read_log(path, tries=1):
    """Прочитать файл журнала скрипта. Пока Altium его пишет (SaveToFile), файл занят ->
    PermissionError. Возвращает None, если файла нет или он занят все tries попыток (с паузой 0.5 с)."""
    for i in range(tries):
        try:
            with open(path, "rb") as f:
                return f.read().decode("mbcs", errors="replace").replace("\r\n", "\n")
        except FileNotFoundError:
            return None
        except OSError:
            if i + 1 < tries:
                time.sleep(0.5)
    return None


def run(x2_exe, project, pcb_path, work_dir, copper=False, timeout=900, log=print, libs=()):
    """Выгрузить STEP и Gerber. Возвращает (путь_к_step, папка_gerber).
    Переходные отверстия — в work_dir\vias.txt (read_vias)."""
    # путь с прямыми слешами (D:/...) Altium не сопоставляет с платой в OutJob -> 0 файлов
    project, pcb_path = os.path.abspath(project), os.path.abspath(pcb_path)
    out_dir = os.path.join(work_dir, "out")
    os.makedirs(out_dir, exist_ok=True)
    log_path = os.path.join(work_dir, "altium_log_")      # начало имён файлов журнала (_latest_log)
    job_g =os.path.join(work_dir, "pcb_step_plus_gerber.OutJob")
    job_s = os.path.join(work_dir, "pcb_step_plus_step.OutJob")
    make_outjob(job_g, pcb_path, out_dir, copper, gerber=True, step=False)
    make_outjob(job_s, pcb_path, out_dir, copper, gerber=False, step=True)
    libs = [l for l in libs if os.path.exists(l)]
    tmp_prj = os.path.join(work_dir, "pcb_step_plus_tmp.PrjPcb")
    make_temp_project(tmp_prj, pcb_path, [job_g, job_s], libs)
    vias_path = os.path.join(work_dir, "vias.txt")
    prj = make_script(work_dir, tmp_prj, log_path, pcb_path, job_g, job_s, libs, vias_path=vias_path)
    txt = _run_altium(x2_exe, prj, log_path, timeout, log)
    steps = glob.glob(os.path.join(out_dir, "**", "*.step"), recursive=True) + \
        glob.glob(os.path.join(out_dir, "**", "*.stp"), recursive=True)
    if not steps:
        raise RuntimeError("Altium не создал STEP. Журнал:\n" + txt)
    gerber_dir = os.path.dirname(next(iter(glob.glob(os.path.join(out_dir, "**", "*.GTO"), recursive=True)
                                         + glob.glob(os.path.join(out_dir, "**", "*.GBO"), recursive=True)), steps[0]))
    return steps[0], gerber_dir


def run_production(x2_exe, project, pcb_path, work_dir, codes, timeout=900, log=print, bom_path=None,
                   asm_path=None, step=False, libs=()):
    """Gerber и сверловка для производства (слои codes — prod_plot_codes). Плата не меняется.
    Возвращает папку, куда Altium положил файлы (внутри work_dir): Gerber — в подпапке Gerber,
    сверловка — в подпапке NC Drill. bom_path — куда записать список компонентов для BOM,
    asm_path — площадки и габариты компонентов для Assembly (read_assembly).
    step=True — в том же запуске ещё STEP платы (для Assembly; найти — find_step); 3D-модели перед ним
    обновляются из библиотек libs (список компонентов и площадки пишутся раньше, с исходной платы)."""
    project, pcb_path = os.path.abspath(project), os.path.abspath(pcb_path)
    out_dir = os.path.join(work_dir, "out")
    os.makedirs(out_dir, exist_ok=True)
    log_path = os.path.join(work_dir, "altium_log_")      # начало имён файлов журнала (_latest_log)
    job = os.path.join(work_dir, "pcb_step_plus_production.OutJob")
    make_prod_outjob(job, pcb_path, out_dir, codes)
    jobs = [job]
    job_s = None
    if step:
        job_s = os.path.join(work_dir, "pcb_step_plus_step.OutJob")
        make_outjob(job_s, pcb_path, out_dir, gerber=False, step=True)
        jobs.append(job_s)
    libs = [l for l in libs if os.path.exists(l)] if step else []
    tmp_prj = os.path.join(work_dir, "pcb_step_plus_tmp.PrjPcb")
    make_temp_project(tmp_prj, pcb_path, jobs, libs)
    prj = make_script(work_dir, tmp_prj, log_path, pcb_path, job, job_s, libs, bom_path=bom_path,
                      asm_path=asm_path)
    txt = _run_altium(x2_exe, prj, log_path, timeout, log)
    gtl = glob.glob(os.path.join(out_dir, "**", "*.GTL"), recursive=True) + \
        glob.glob(os.path.join(out_dir, "**", "*.GBL"), recursive=True)
    if not gtl:
        raise RuntimeError("Altium не создал Gerber. Журнал:\n" + txt)
    return out_dir


def find_step(out_dir):
    """STEP, который Altium положил в папку выгрузки, или None."""
    steps = glob.glob(os.path.join(out_dir, "**", "*.step"), recursive=True) + \
        glob.glob(os.path.join(out_dir, "**", "*.stp"), recursive=True)
    return steps[0] if steps else None


def _run_altium(x2_exe, prj, log_path, timeout, log):
    """Запустить скрипт в Altium и дождаться конца (журнал со словом finish и закрытый Altium).
    Нажимает известные окна Altium; окно ошибки скрипта и таймаут — исключение. Возвращает журнал."""
    arg = '-RScriptingSystem:RunScript(ProjectName="%s"|ProcName="pcb_step_plus.pas>RunExport")' % prj
    log("Запуск Altium: " + x2_exe)
    proc = subprocess.Popen('"%s" %s' % (x2_exe, arg))
    t0 = time.time()
    seen = set()
    log_stamp = None        # (размер, время записи) журнала при прошлом чтении
    txt = ""
    dialogs = []            # окна Altium за время выгрузки — для текста ошибки по таймауту

    def dlog(msg):
        if "Altium показал окно" in msg:
            dialogs.append(msg.strip())
        log(msg)
    while time.time() - t0 < timeout:
        time.sleep(1)
        if CANCEL.is_set():
            # свой экземпляр Altium с временным проектом — закрываем без сохранения, проект не тронут
            proc.kill()
            log("Altium остановлен по кнопке «✕»")
            raise Cancelled("Остановлено пользователем")
        err = handle_dialogs(seen, dlog, os.path.dirname(log_path))
        if err:
            raise RuntimeError("Altium показал ошибку и остановился:\n%s\n\n"
                               "Нажмите OK в окне Altium и закройте его без сохранения." % err)
        # журнал открываем, только когда появился новый файл: Altium в него больше не пишет
        cur = _latest_log(log_path)
        try:
            st = os.stat(cur) if cur else None
            stamp = (cur, st.st_size, st.st_mtime_ns) if st else None
        except OSError:
            stamp = None
        if stamp and stamp != log_stamp:
            new = _read_log(cur)
            if new is not None:             # занят — прочитаем через секунду
                txt, log_stamp = new, stamp
        if "finish" in txt and proc.poll() is not None:
            break
        if proc.poll() is not None and time.time() - t0 > 30 and not altium_running():
            break
    else:
        # частая причина — окно Altium, которое ждёт ответа (например, у другой версии AD)
        raise TimeoutError("Altium не закончил выгрузку за %d с" % timeout +
                           ("\n\nОкна Altium за это время:\n" + "\n".join(dialogs[-5:]) if dialogs else ""))
    last = _latest_log(log_path)
    final = _read_log(last, tries=10) if last else None
    if final is not None:
        txt = final
    if "ERROR" in txt or "finish" not in txt:
        raise RuntimeError("Altium сообщил об ошибке:\n" + txt)
    return txt


def read_vias(path):
    """vias.txt (DumpVias) -> [(x, y, отверстие, диаметр), мм]. Нет файла — []."""
    if not os.path.exists(path):
        return []
    raw = open(path, "rb").read()
    txt = raw.decode("utf-8-sig") if raw.startswith(b"\xef\xbb\xbf") else raw.decode("mbcs", "replace")
    out = []
    for line in txt.splitlines():
        f = line.split("\t")
        if len(f) >= 4:
            try:
                out.append(tuple(float(x.replace(",", ".")) for x in f[:4]))
            except ValueError:
                pass
    return out


def read_assembly(path):
    """asm.txt (DumpAssembly) -> {обозначение: {"side": 0|1, "box": (x1, y1, x2, y2), "h": высота, "pads": [...]}},
    площадка — dict(x, y, sx, sy, shape, rot, layer, hole), всё в мм. Нет файла — {}."""
    if not os.path.exists(path):
        return {}
    raw = open(path, "rb").read()
    txt = raw.decode("utf-8-sig") if raw.startswith(b"\xef\xbb\xbf") else raw.decode("mbcs", "replace")

    def num(x):
        return float(x.replace(",", "."))
    out = {}
    for line in txt.splitlines():
        f = line.split("\t")
        try:
            if f[0] == "B" and len(f) >= 8:
                c = out.setdefault(f[1], {"pads": []})
                c.update(side=int(f[2]), box=tuple(num(x) for x in f[3:7]), h=num(f[7]))
            elif f[0] == "P" and len(f) >= 10:
                out.setdefault(f[1], {"pads": []})["pads"].append(dict(
                    x=num(f[2]), y=num(f[3]), sx=num(f[4]), sy=num(f[5]), shape=int(f[6]),
                    rot=num(f[7]), layer=int(f[8]), hole=num(f[9])))
        except ValueError:
            pass
    return out
