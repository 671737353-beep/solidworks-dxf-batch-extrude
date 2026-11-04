# 排障手册

本文件按"症状 → 根因 → 处理"组织，全部来自一次 453 件真实任务的现场记录。先查症状表，再跳转到对应小节。

---

## 一、症状速查

| 症状 | 大概率根因 | 跳到 |
|---|---|---|
| 日志停在 `S5`/`S6`/`S8`，SW 进程还在但不推进 | 隐藏模态对话框 | [2.1](#21-隐藏模态框卡死) |
| `S9 extrude False` | 轮廓不闭合 / 共享边重复 / 含块引用 | [2.2](#22-轮廓无法成面) |
| `S10 save ... 类型不匹配`，文件不存在 | `SaveAs4` 的 ByRef 参数 | [2.3](#23-saveas4-的类型不匹配) |
| `S8 sketchselect False` | 草图仍在编辑态 | [2.4](#24-导入后草图处于编辑态) |
| 路径找不到、中文变乱码 | 脚本编码不是 GBK | [2.5](#25-编码问题) |
| VBA 宏运行但日志为空 | 宏编译错误，错误框被隐藏 | [2.6](#26-vba-宏无日志) |
| `TYPE_E_ELEMENTNOTFOUND (0x8002802B)` | PowerShell 迟绑定 COM 不可用 | [3.1](#31-powershell-com-迟绑定) |
| 选中基准面恒为 False | 文档未激活 / 欢迎窗未关 | [2.7](#27-选不中基准面) |
| 跑到第 N 件时 SW 崩溃 | 导入方式或内存问题 | [3.2](#32-loadfile4--importtopartsketch-会崩) |
| cscript 静默退出码 1，SW 随后卡死 | 在 `.prtdot` 上继续调建模 API | [3.3](#33-在模板文档上继续建模) |
| 控制台中文乱码 `鍓嶈鍩哄噯闈` | PowerShell 脚本按 UTF-8 无 BOM 写盘、按 ANSI 读 | [2.5](#25-编码问题) |

---

## 二、运行时问题

### 2.1 隐藏模态框卡死

**症状**：日志停在某一阶段（常见 `S5 impcfg err=0`），SolidWorks 进程仍在，CPU 不高，但再也不推进。用户看到的是"卡住不动了"。

**现场证据**：枚举窗口得到 `class = Afx:...`、`title = SOLIDWORKS`、尺寸 `393×106`、`vis = 0`（不可见）。用 `PrintWindow` 抓帧得到空白，读不出文字，所以无法通过标题判断内容。

**根因**：SolidWorks 启动时会弹"SOLIDWORKS CAM 2022 加载确认"之类的模态框；某些导入失败也会弹隐藏的错误框。模态框阻塞主线程，COM 调用全部挂起。

**为什么不能手动点掉**：
- 窗口 `vis = 0`，用户在屏幕上根本看不见；
- `PostMessage(WM_CLOSE)` 和 `PostMessage(WM_COMMAND, IDOK)` 实测都关不掉；
- 它是模态的，主窗口也失去响应。

**处理**：不要试图事后关框，用守护进程绕过去。

```
每 5 秒比对日志文件大小
  有增长 → idle = 0
  无增长 → idle += 5
  idle >= 100 →
      取日志中最后一条 "JOB n | <dxf>" 的路径
      追加到 _skip.txt
      taskkill /F /IM cscript.exe
      taskkill /F /IM SLDWORKS.exe
      等 5 秒 → 重新 Start-Process SLDWORKS → 等 60 秒
      重新生成 VBS（过滤 _skip.txt）
      重跑
```

被跳过的件不会丢，最后用 `repair` 单独处理。本仓库 `runner.supervise()` 实现了这套逻辑。

**阈值选择**：正常单件 3~8 秒，100 秒无增长足够判定卡死，又不至于误杀慢件。

---

### 2.2 轮廓无法成面

**症状**：`InsertDwgOrDxfFile2` 返回草图对象，但 `FeatureExtrusion3` 返回 `None`，日志 `S9 extrude False`。同一个 DXF 手工在 SW 里打开也拉伸失败，或需要手工补线。

**三类几何缺陷**（用 ezdxf 统计端点度数可判定）：

| 缺陷 | 判定 | 例子 |
|---|---|---|
| 线网不闭合 | 存在度数为 1 的自由端点 | `1-4-大节前加固折弯` 有 8 个；`半圆50X14` 有 4 个（两段线 + 两个圆，在 x=0 处断开） |
| 共享边重复绘制 | 端点度数为 3 | `4-2-盖板`（12 个点度数为 3）、`9-1-王牌5吨杆臂后加固板`（2 个） |
| 含块引用 | 实体类型含 `INSERT` | `8-4-吊篮架板` |

**修复算法**（`swdxf/repair.py`）：

1. **离散化**：所有实体统一成短线段。
   - `LINE` 取端点
   - `ARC` 按 2° 步长离散
   - `CIRCLE` 取 120 个点闭合
   - `LWPOLYLINE` / `POLYLINE` 按顶点
   - `SPLINE` 用 `flattening(0.5)`
   - `INSERT` 用 `virtual_entities()` 递归展开
2. **吸附**：端点四舍五入到 0.001 mm，消掉肉眼看不见的缝。
3. **成面**：`MultiLineString(segs)` → `unary_union` → `polygonize`。
4. **合并相邻面（关键）**：对得到的面再做一次 `unary_union`。
5. **导出**：每个面的外环与内环各写一条闭合 `LWPOLYLINE`，`$INSUNITS = 4`（毫米）。
6. 用清理后的 DXF 走同一套拉伸流程，输出写到**原始的** `.SLDPRT` 路径。

**第 4 步为什么必须有**：只做 1~3 时，相邻面之间共享同一条边（被重复绘制的那条）。导入 SW 后草图里有多个相互重叠的闭合环，轮廓不唯一，`FeatureExtrusion3` 仍然返回 `None`。实测第一轮 24 件里只成功 4 件；补上第 4 步后剩余 20 件全部成功。

---

### 2.3 `SaveAs4` 的类型不匹配

**症状**：

```
S10 save True e=0 w=0 ermsg=类型不匹配
S11 path= exists=False
```

返回值看着是 True，但文件根本没落盘。

**根因**：`ModelDoc2.SaveAs4(Name, Version, Options, Errors, Warnings)` 的后两个参数是 **ByRef Int32**。VBScript 的变量是 Variant，且没有 `ByRef` 声明机制，传进去直接类型不匹配。

**处理**：

```vbs
ok = m.SaveAsSilent(outPath, False)   ' 返回 0（False）是正常现象
If Not fso.FileExists(outPath) Then    ' 用文件是否存在判断成功
    ok = m.SaveAs(outPath)
End If
```

`SaveAsSilent` 返回 0 但文件确实生成，**千万不要用返回值判断成功**。

---

### 2.4 导入后草图处于编辑态

**症状**：`S8 sketchselect False`，随后拉伸失败。

**根因**：`InsertDwgOrDxfFile2` 导入后，草图处于"编辑中"状态。编辑态下草图不能被选择，`sketch.Select2(False, 0)` 必然返回 False。

**处理**：

```vbs
If Not m.SketchManager.ActiveSketch Is Nothing Then
    m.SketchManager.InsertSketch True   ' True = 退出草图编辑
End If
m.EditRebuild3
ok = sk.Select2(False, 0)
If Not ok Then
    ok = m.Extension.SelectByID2(sk.Name, "SKETCH", 0, 0, 0, False, 0, Nothing, 0)
End If
```

---

### 2.5 编码问题

**现象 A：VBS 读不到中文路径。**

以 UTF-8 写盘的 `.vbs`，cscript 按 ANSI 解析，中文路径变成乱码，`OpenDoc` / `NewDocument` 直接失败。

**处理**：VBS 一律 `encoding="gbk"`（等价 ANSI/GB2312）落盘。

```python
with open(path, "w", encoding="gbk", newline="") as fh:
    fh.write("\r\n".join(lines))
```

**现象 B：PowerShell 脚本里的中文变乱码。**

`鍓嶈鍩哄噯闈` 是典型的 UTF-8 内容被按 GBK 解码。原因是脚本以 UTF-8 **无 BOM** 写盘，Windows PowerShell 5.1 默认按 ANSI 读。

**处理**：

```powershell
[IO.File]::WriteAllText($p, $t, (New-Object Text.UTF8Encoding($true)))
```

带 BOM 的 UTF-8 才能被 5.1 正确识别。注意 PowerShell 7 的 `-Encoding utf8` 不写 BOM，要写 `utf8BOM`。

**现象 C：`.swb` 宏乱码。**

`.swb` 必须按 GB2312 写盘，否则 VBA 编译报错，而且错误框是隐藏的（见 2.6）。

---

### 2.6 VBA 宏无日志

**症状**：`cscript`/SW 的 `/m` 通道能跑最小宏（只写一行 HELLO），但真实批量宏完全没有日志——日志文件要么不存在，要么只有一行 `=== BATCH START ===`。

**排查顺序**：

1. 先确认最小宏能跑通，证明 `/m` 通道本身可用。
2. 再枚举窗口，检查是否有 `393×106`、`vis=0`、`title=SOLIDWORKS` 的隐藏框——那是 VBA 的编译错误框，被隐藏了，日志里不会有任何信息。
3. 用 `PrintWindow` 抓帧（`_pw_dlg.py` 这类做法），有时能拿到文字；SW 某些对话框文字是镜像的，需要翻转才能读。
4. 常见编译错误：常量名写错（`swUnitSystemMMGS` 不存在，正确是 `swUnitSystem_MMGS`）、变量名撞 VBS/VBA 保留字。

**另一个 VBA 专属坑**：`Open WORKLIST For Input` 读外部任务清单，文件确实存在（`Test-Path` 为真、3206 B），但报 `运行时错误 52 文件名或文件号错误`。绕法是把任务数组直接以字面量内嵌进宏。

**结论**：这条链路能不用就不用。VBScript 没有编译步骤，同样的错误会直接以 `Err.Description` 出现在日志里。

---

### 2.7 选不中基准面

**症状**：`PLANESELFAIL name=前视基准面`，`SelectByID2` 与 `swPlane.Select2` 都返回 False，所有件都卡在这一步。

**根因**：新文档没有真正激活。SolidWorks 启动时的欢迎窗口（`swWelcomeScreen`）抢占了激活状态，`NewDocument` 返回了对象但文档不是活动文档，选择集操作全部失败。

**处理**：

- 确认 SW 完全启动（欢迎窗已关闭、主窗口已就绪）再附加 COM，实测需要等约 50~60 秒；
- VBScript 通道下 `NewDocument` 后直接选基准面是可靠的（本仓库走的这条路）；若仍失败，先 `gApp.Visible = True`，再 `m.GetTitle` 确认拿到了文档。

**已排除的方案**：`OpenDoc6(prtdot)` 后继续建模，见 3.3。

---

## 三、通道选型：三条走不通的路

这一节记录"为什么最终选 cscript + VBScript"，避免后来人重复踩坑。

### 3.1 PowerShell COM 迟绑定

```powershell
$app = [Activator]::CreateInstance([Type]::GetTypeFromProgID("SldWorks.Application"))
$app.RevisionNumber
```

对象能拿到，但第一次读属性就抛：

```
TYPE_E_ELEMENTNOTFOUND (0x8002802B)
```

**结论**：PowerShell 的迟绑定通道不可用，整条路线废弃。不要试图用 `[Reflection]` 绕，成本高于换通道。

---

### 3.2 `LoadFile4 + ImportToPartSketch` 会崩

**做法**：`LoadFile4` 直接加载 DXF，`ImportMethod = 2`（`swImportDxfDwg_ImportToPartSketch`）。

**结果**：
- 能生成零件；
- 但导入后草图处于编辑态，`Select2` 返回 False（同 2.4）；
- 连续跑到第 4 个文件后 SolidWorks 整体崩溃，弹"SOLIDWORKS 错误报告"，故障模块 `sldworks:0000580d`；
- 崩溃前**零保存**。

**结论**：不要用 `ImportMethod = 2` 直出零件。用 `4`（导入到现有零件）+ 手工控制草图状态。

---

### 3.3 在模板文档上继续建模

**做法**：VBS 里 `OpenDoc6(gb_part.prtdot)` 打开模板，然后继续调 `FirstFeature`。

**结果**：cscript 退出码 1、无任何输出，SolidWorks 进程随后卡死（`MainWindowTitle` 变空）。

**结论**：模板只能用于 `NewDocument(TPL, ...)`，不要在打开的模板文档上继续做特征操作。

---

### 3.4 最终方案

```
cscript + VBScript 迟绑定 COM
  Set gApp = GetObject(, "SldWorks.Application")   ' 先附加
  失败则 CreateObject("SldWorks.Application")
```

配套：SW 先用 `Start-Process` 正常拉起，等约 55 秒再附加；每步写日志（`S1`~`S12`）；外层 Python 守护。

优点：无 VBA 编译步骤、无 `.swb` 编码坑、报错直接可见、可被外部进程监控。

---

## 四、环境相关

### 4.1 启动期的 CAM 加载框

SW 启动时会弹"SOLIDWORKS CAM 2022 加载确认"，模态、隐藏、393×106，会卡死 `/m` 宏。这就是为什么"最小宏能跑、真实宏没日志"看起来矛盾——真实宏运行时间更长，更容易撞上这个框。

### 4.2 崩溃后的错误报告框

SW 崩溃后弹"SOLIDWORKS 错误报告 — 出错，导致 SOLIDWORKS 意外退出"，需要点"完成"或直接杀进程，否则后续 `Start-Process` 起不来。

处理：`taskkill /F /IM SLDWORKS.exe`，必要时按 PID 杀。

### 4.3 进程清理

```powershell
taskkill /F /IM SLDWORKS.exe
taskkill /F /IM cscript.exe
```

顺序：先杀 cscript，再杀 SW；重启用 `Start-Process` 而不是 `&`，避免继承当前控制台。

### 4.4 Bash 不可用

该 Windows 主机上 Bash 工具不可用，所有命令走 PowerShell。这不是脚本仓库的问题，是宿主机限制。

---

## 五、诊断手法

### 5.1 枚举窗口找隐藏框

```powershell
Get-Process | Where-Object { $_.MainWindowTitle -ne "" }
```

更彻底的做法是用 Win32 `EnumWindows` + `GetWindowRect` + `IsWindowVisible`，按 `class` / `title` / 尺寸过滤。隐藏框的特征是 `vis=0` 但有非零尺寸（常见 393×106）。

### 5.2 日志阶段定位

每条日志都带 `S1`~`S12` 阶段标记。看最后一条停在哪，就知道卡在哪一步：

| 阶段 | 含义 | 卡在这里说明 |
|---|---|---|
| `S1 newdoc` | 新建零件 | 模板路径错 / SW 未就绪 |
| `S2 plane` | 找到基准面名 | 特征树异常 |
| `S3 planeselect` | 选中基准面 | 文档未激活 |
| `S4 impdata` / `S5 impcfg` | 配置导入参数 | 隐藏模态框 |
| `S6 insertfeat` | 插入 DXF | DXF 损坏 |
| `S7 rebuild` | 重建 | 草图异常 |
| `S8 sketchselect` | 选中草图 | 草图仍在编辑态 |
| `S9 extrude` | 拉伸 | 轮廓不闭合 |
| `S10 saveSilent` / `S11 path` | 保存 | ByRef 参数 / 权限 |
| `S12 closed` | 关闭文档 | — |

### 5.3 判断 DXF 为什么失败

统计实体类型与端点度数：

- 度数 1 → 开口，需要补线或吸附；
- 度数 3 → 共享边被重复绘制，需要合并面；
- 出现 `INSERT` → 需要 `virtual_entities()` 展开。

本仓库 `repair.py` 直接做了这三件事，不需要单独诊断脚本。

---

## 六、上线前的检查清单

- [ ] `scan` 的带标记总数与预期一致
- [ ] 厚度分布没有异常值（例如出现 `m7`，说明正则没排除前缀）
- [ ] 无标记清单里没有本该做的件
- [ ] `run --limit 5` 产出的零件，特征树与深度都正确
- [ ] 目录里原有的 `.SLDPRT` 未被覆盖（对比时间戳）
- [ ] `verify` 缺失为 0
- [ ] `verify --depth` 全部 OK
- [ ] 没有 0 字节或异常小的输出文件
