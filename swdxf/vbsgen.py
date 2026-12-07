"""生成 VBScript 批处理脚本。

SolidWorks 的 VBA 宏在新版本里容易被隐藏的编译错误框卡住，
而且 .swb 需要按 GB2312 编码落盘。改用 cscript + 迟绑定 COM：
不依赖类型库、没有编译步骤、报错能立刻看到。
"""

from __future__ import annotations

import os
from typing import Dict, Iterable, List

from .config import Config

VBS_HEADER = [
    "Option Explicit",
    'Const TPL = "{tpl}"',
    'Const LOGF = "{logf}"',
    "Dim gApp, fso",
    'Set fso = CreateObject("Scripting.FileSystemObject")',
    "",
    "Sub LogMsg(s)",
    "  Dim f",
    "  Set f = fso.OpenTextFile(LOGF, 8, True)",
    '  f.WriteLine Now & " " & s',
    "  f.Close",
    "End Sub",
    "",
    "Function FindPlaneName(m)",
    "  Dim f",
    '  FindPlaneName = ""',
    "  Set f = m.FirstFeature",
    "  Do While Not f Is Nothing",
    '    If f.GetTypeName2 = "RefPlane" Then',
    "      FindPlaneName = f.Name",
    "      Exit Function",
    "    End If",
    "    Set f = f.GetNextFeature",
    "  Loop",
    "End Function",
    "",
]

# 单件流程。参数 dxf / thk / outPath。
# 阶段标记 S1..S12 是判断卡在哪一步的唯一依据，不要删。
PROCESS_ONE = [
    "Function ProcessOne(dxf, thk, outPath)",
    "  Dim m, f, sk, idat, pname, ok, mp",
    "  ProcessOne = 0",
    "  On Error Resume Next",
    "",
    "  Set m = gApp.NewDocument(TPL, 0, 0, 0)",
    "  If Err.Number <> 0 Then",
    '    LogMsg "S1 newdocERR " & Err.Number & " " & Err.Description',
    "    Err.Clear",
    "    Exit Function",
    "  End If",
    "  If m Is Nothing Then",
    '    LogMsg "S1 newdocNothing"',
    "    Exit Function",
    "  End If",
    '  LogMsg "S1 newdoc " & m.GetTitle',
    "",
    "  pname = FindPlaneName(m)",
    '  LogMsg "S2 plane " & pname',
    '  If pname = "" Then',
    "    gApp.CloseDoc m.GetTitle",
    "    Exit Function",
    "  End If",
    "",
    "  m.ClearSelection2 True",
    '  ok = m.Extension.SelectByID2(pname, "PLANE", 0, 0, 0, False, 0, Nothing, 0)',
    '  LogMsg "S3 planeselect " & ok & " err=" & Err.Number',
    "  Err.Clear",
    "  If Not ok Then",
    "    gApp.CloseDoc m.GetTitle",
    "    Exit Function",
    "  End If",
    "",
    "  Set idat = gApp.GetImportFileData(dxf)",
    '  LogMsg "S4 impdata " & (Not idat Is Nothing) & " err=" & Err.Number',
    "  Err.Clear",
    '  idat.ImportMethod("") = 4',
    '  idat.LengthUnit("") = 0',
    '  idat.SetPosition "", 1, 0, 0',
    '  LogMsg "S5 impcfg err=" & Err.Number',
    "  Err.Clear",
    "",
    "  Set sk = m.FeatureManager.InsertDwgOrDxfFile2(dxf, idat)",
    '  LogMsg "S6 insertfeat " & (Not sk Is Nothing) & " err=" & Err.Number',
    "  Err.Clear",
    "  If sk Is Nothing Then",
    "    gApp.CloseDoc m.GetTitle",
    "    Exit Function",
    "  End If",
    '  LogMsg "S6b sketchname " & sk.Name',
    "",
    "  If Not m.SketchManager.ActiveSketch Is Nothing Then",
    "    m.SketchManager.InsertSketch True",
    "  End If",
    "  Err.Clear",
    "  m.EditRebuild3",
    '  LogMsg "S7 rebuild err=" & Err.Number',
    "  Err.Clear",
    "",
    "  m.ClearSelection2 True",
    "  ok = sk.Select2(False, 0)",
    '  LogMsg "S8 sketchselect " & ok & " err=" & Err.Number',
    "  Err.Clear",
    "  If Not ok Then",
    '    ok = m.Extension.SelectByID2(sk.Name, "SKETCH", 0, 0, 0, False, 0, Nothing, 0)',
    '    LogMsg "S8b selectbyid " & ok',
    "    Err.Clear",
    "  End If",
    "  If Not ok Then",
    "    gApp.CloseDoc m.GetTitle",
    "    Exit Function",
    "  End If",
    "",
    "  Set f = m.FeatureManager.FeatureExtrusion3(True, False, False, 0, 0, thk / 1000, 0, False, False, False, False, 0, 0, False, False, False, False, True, True, True, 0, 0, False)",
    '  LogMsg "S9 extrude " & (Not f Is Nothing) & " err=" & Err.Number & " " & Err.Description',
    "  Err.Clear",
    "  If f Is Nothing Then",
    "    gApp.CloseDoc m.GetTitle",
    "    Exit Function",
    "  End If",
    "  m.EditRebuild3",
    "  Err.Clear",
    "",
    "  ' 体积是判断孔有没有真正切掉的关键：孔漏切时体积会明显偏大",
    "  Set mp = m.Extension.CreateMassProperty",
    "  If mp Is Nothing Then",
    '    LogMsg "S9b vol=NA err=" & Err.Number',
    "  Else",
    "    mp.UseSystemUnits = True",
    '    LogMsg "S9b vol=" & mp.Volume',
    "  End If",
    "  Err.Clear",
    "",
    "  ok = m.SaveAsSilent(outPath, False)",
    '  LogMsg "S10 saveSilent ret=" & ok & " ermsg=" & Err.Description',
    "  Err.Clear",
    "  If Not fso.FileExists(outPath) Then",
    "    ok = m.SaveAs(outPath)",
    '    LogMsg "S10b save ret=" & ok & " ermsg=" & Err.Description',
    "    Err.Clear",
    "  End If",
    "",
    '  LogMsg "S11 path=" & m.GetPathName & " exists=" & fso.FileExists(outPath)',
    "  gApp.CloseDoc m.GetTitle",
    "  Err.Clear",
    '  LogMsg "S12 closed"',
    "  If fso.FileExists(outPath) Then ProcessOne = 1",
    "End Function",
    "",
]

_APP_INIT = [
    "Dim i, parts, okn, badn, skipn, outp, r, q",
    "On Error Resume Next",
    'Set gApp = GetObject(, "SldWorks.Application")',
    "If Err.Number <> 0 Then",
    "  Err.Clear",
    '  Set gApp = CreateObject("SldWorks.Application")',
    "End If",
    "If Err.Number <> 0 Then",
    '  WScript.Echo "NOAPP " & Err.Description',
    "  WScript.Quit 1",
    "End If",
    "gApp.Visible = True",
    "LogMsg \"=== VBS START n=\" & (UBound(jobs) + 1)",
    "okn = 0 : badn = 0 : skipn = 0",
]


def _escape(path: str) -> str:
    if '"' in path:
        raise ValueError("路径里不能含双引号: %s" % path)
    if "|" in path:
        raise ValueError("路径里不能含竖线: %s" % path)
    return path


def _job_line(index: int, dxf: str, thickness, out: str) -> str:
    """一行 = dxf|厚度|输出路径；每个字段单独校验后再用竖线拼接。"""
    payload = "|".join((_escape(dxf), str(thickness), _escape(out)))
    return 'jobs(%d) = "%s"' % (index, payload)


def _write(path: str, lines: List[str]) -> None:
    """VBS 必须以 ANSI(GBK) 落盘，否则 cscript 读中文路径会乱码。"""
    with open(path, "w", encoding="gbk", newline="") as fh:
        fh.write("\r\n".join(lines))


def write_batch(cfg: Config, jobs: Iterable[Dict]) -> str:
    """写批量脚本：jobs 中每项含 dxf / thickness / out。"""
    items = list(jobs)
    lines = []
    lines += [s.format(tpl=cfg.template, logf=cfg.log_path) for s in VBS_HEADER]
    lines += PROCESS_ONE
    lines.append("Dim jobs(%d)" % max(len(items) - 1, 0))
    for i, job in enumerate(items):
        lines.append(_job_line(i, job["dxf"], job["thickness"], job["out"]))
    lines.append("")
    lines += _APP_INIT
    lines += [
        "For i = 0 To UBound(jobs)",
        '  parts = Split(jobs(i), "|")',
        "  outp = parts(2)",
        "  If fso.FileExists(outp) Then",
        "    skipn = skipn + 1",
        '    LogMsg "SKIP exists | " & outp',
        "  Else",
        '    LogMsg "JOB " & i & " | " & parts(0)',
        "    r = ProcessOne(parts(0), CDbl(parts(1)), parts(2))",
        "    If r = 1 Then okn = okn + 1 Else badn = badn + 1",
        "  End If",
        "  Err.Clear",
        "Next",
        'LogMsg "=== VBS DONE ok=" & okn & " fail=" & badn & " skip=" & skipn',
        'WScript.Echo "done ok=" & okn & " fail=" & badn & " skip=" & skipn',
    ]
    _write(cfg.batch_vbs, lines)
    return cfg.batch_vbs


def write_fix(cfg: Config, jobs: Iterable[Dict]) -> str:
    """写修复脚本：jobs 中每项含 dxf(已清理) / thickness / out(原始输出位置)。

    与批量脚本相同，但日志写到 _fix_log，并且不跳过已存在以外的判断。
    """
    items = list(jobs)
    lines = []
    lines += [s.format(tpl=cfg.template, logf=cfg.fix_log_path) for s in VBS_HEADER]
    lines += [l.replace("S10 saveSilent", "F6 save").replace("S9 extrude", "F5 extrude")
              for l in PROCESS_ONE]
    lines.append("Dim jobs(%d)" % max(len(items) - 1, 0))
    for i, job in enumerate(items):
        lines.append(_job_line(i, job["dxf"], job["thickness"], job["out"]))
    lines.append("")
    lines += _APP_INIT
    lines += [
        "For i = 0 To UBound(jobs)",
        '  parts = Split(jobs(i), "|")',
        '  LogMsg "JOB " & i & " | " & parts(2)',
        "  r = ProcessOne(parts(0), CDbl(parts(1)), parts(2))",
        "  If r = 1 Then okn = okn + 1 Else badn = badn + 1",
        "  Err.Clear",
        "Next",
        'WScript.Echo "fix done ok=" & okn & " fail=" & badn',
    ]
    _write(cfg.fix_vbs, lines)
    return cfg.fix_vbs


def write_depth_probe(cfg: Config, samples: Iterable[Dict]) -> str:
    """写深度抽样脚本：打开零件，读凸台-拉伸的实际深度。"""
    items = list(samples)
    lines = [
        "Option Explicit",
        'Const LOGF = "%s"' % cfg.depth_log_path,
        "Dim fso",
        'Set fso = CreateObject("Scripting.FileSystemObject")',
        "Sub LogMsg(s)",
        "  Dim g",
        "  Set g = fso.OpenTextFile(LOGF, 8, True)",
        "  g.WriteLine s",
        "  g.Close",
        "End Sub",
        "Dim app, m, ft, fd, d",
        "On Error Resume Next",
        'Set app = GetObject(, "SldWorks.Application")',
    ]
    for job in items:
        lines += [
            'app.CloseAllDocuments True',
            'Set m = app.OpenDoc("%s", 1)' % job["out"],
            "If m Is Nothing Then",
            '  LogMsg "T%d OPENFAIL err=" & Err.Number' % job["thickness"],
            "  Err.Clear",
            "Else",
            "  Set ft = m.FirstFeature",
            "  d = -1",
            "  Do While Not ft Is Nothing",
            '    If ft.GetTypeName2 = "Extrusion" Then',
            "      Set fd = ft.GetDefinition",
            "      d = fd.GetDepth(True)",
            "      Exit Do",
            "    End If",
            "    Set ft = ft.GetNextFeature",
            "  Loop",
            '  LogMsg "T%d depth=" & d & " expect=%d"' % (job["thickness"], job["thickness"]),
            "  app.CloseDoc m.GetTitle",
            "  Err.Clear",
            "End If",
        ]
    lines += ['LogMsg "END"', 'WScript.Echo "depth probe done"']
    _write(cfg.depth_vbs, lines)
    return cfg.depth_vbs


def write_volume_probe(cfg: Config, jobs: Iterable[Dict]) -> str:
    """写体积探针：打开每个零件读体积（m³）与表面积，用于和 DXF 理论值比对。

    孔漏切时体积会明显偏大；少切了料或厚度错会偏小。这是唯一能
    在没有图纸对照的情况下自证"孔真的切掉了"的量化手段。
    """
    items = list(jobs)
    lines = [
        "Option Explicit",
        'Const LOGF = "%s"' % cfg.volume_log_path,
        "Dim fso",
        'Set fso = CreateObject("Scripting.FileSystemObject")',
        "Sub LogMsg(s)",
        "  Dim g",
        "  Set g = fso.OpenTextFile(LOGF, 8, True)",
        "  g.WriteLine s",
        "  g.Close",
        "End Sub",
        "Dim app, m, mp",
        "On Error Resume Next",
        'Set app = GetObject(, "SldWorks.Application")',
        "If app Is Nothing Then",
        '  Set app = CreateObject("SldWorks.Application")',
        "End If",
        "If app Is Nothing Then",
        '  LogMsg "NOAPP"',
        "  WScript.Quit 1",
        "End If",
    ]
    for job in items:
        lines += [
            'app.CloseAllDocuments True',
            "Err.Clear",
            'Set m = app.OpenDoc("%s", 1)' % _escape(job["out"]),
            "If m Is Nothing Then",
            '  LogMsg "V|OPENFAIL|%s|err=" & Err.Number' % _escape(job["out"]),
            "  Err.Clear",
            "Else",
            "  m.EditRebuild3",
            "  Err.Clear",
            "  Set mp = m.Extension.CreateMassProperty",
            "  If mp Is Nothing Then",
            '    LogMsg "V|%s|NA|err=" & Err.Number' % _escape(job["out"]),
            "  Else",
            "    mp.UseSystemUnits = True",
            '    LogMsg "V|%s|" & mp.Volume & "|" & mp.SurfaceArea' % _escape(job["out"]),
            "  End If",
            "  Err.Clear",
            "  app.CloseDoc m.GetTitle",
            "End If",
        ]
    lines += ['LogMsg "END"', 'WScript.Echo "volume probe done"']
    _write(cfg.volume_vbs, lines)
    return cfg.volume_vbs
