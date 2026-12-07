---
name: solidworks-dxf-batch-extrude
version: 1.0.0
description: 用 cscript + VBScript 迟绑定 COM 批量驱动 SolidWorks，把带 M/P 厚度标记的 DXF 轮廓拉伸成同名 SLDPRT 并保存回原目录；含崩溃自愈续跑、脏轮廓修复、覆盖率与深度验收。适用于几十到上千件的 DXF 批量建模、SolidWorks 无人值守自动化。
tags: [SolidWorks, DXF, 批量建模, VBScript, COM, 轮廓修复, 工业自动化]
---

# SolidWorks DXF 批量拉伸

## 何时使用

- 用户给了一个（或多个）装有 DXF 的目录，要求"全部拉伸成零件"。
- 文件名里用 `M8` / `P12` 之类标记厚度（M=毫米，P=毫米，本任务口径一致）。
- 要求结果与 DXF 同名、保存在**各自原目录**，不接受另建汇总目录。
- 要求全自动，不接受"逐个手工点选确认"。

不适用：`.SLDDRW` 工程图自动出图、装配体、需要拔模/倒角/切除等特征的情况。

## 前置检查（缺一不可）

1. **DXF 目录可递归访问**，且 `TempFile$` 目录必须排除（SolidWorks 自动生成，里面有 `AUTOSAVE.SYS`）。
2. **零件模板存在**：默认 `C:\ProgramData\SolidWorks\SOLIDWORKS 2022\templates\gb_part.prtdot`，必须是毫米单位。
3. **`SLDWORKS.exe` 路径正确**：先用 `--sw-exe` 显式传入，别依赖 PATH。
4. **先跑 `scan`**，核对三组数字：带标记总数、无标记清单、厚度分布。分布与预期不符时不要继续。
5. **先跑 `run --limit 5`**，打开一个输出件，确认特征树 `草图1 → 凸台-拉伸1` 且深度正确。

## 执行流程

```powershell
# 0) 依赖
pip install -r requirements.txt

# 1) 扫描核对
python run.py --root "<DXF目录>" --workdir "<工作区>" scan

# 2) 小批试跑并人工确认一个结果
python run.py --root "<DXF目录>" --workdir "<工作区>" run --limit 5

# 3) 全量
python run.py --root "<DXF目录>" --workdir "<工作区>" run

# 4) 补齐/重建（缺失 + 孔没切掉的件）
python run.py --root "<DXF目录>" --workdir "<工作区>" repair

# 5) 验收（覆盖率 + 深度 + 逐件体积比对）
python run.py --root "<DXF目录>" --workdir "<工作区>" verify --depth --geometry
```

### 必须遵守

- `--workdir` 不要放在 `--root` 内若干层，否则扫描会把中间产物当成 DXF（`.dxf` 清理件会被误扫）。
- 运行期间**不要手动动 SolidWorks**：不点按钮、不打开文件、不看弹窗。任何人工操作都可能让 COM 调用返回 False。
- 同一台机器**只跑一个实例**。
- 发现卡死不要手动关 SolidWorks，守护进程会处理；人工干预反而打断恢复流程。

## 单件流程（修改代码时必须保持的顺序）

```
NewDocument(模板)
→ 遍历 FirstFeature，取 GetTypeName2 == "RefPlane" 的名字
→ ClearSelection2(True) → SelectByID2(名字, "PLANE", 0,0,0, False, 0, Nothing, 0)
→ GetImportFileData(dxf)
    ImportMethod("") = 4     # swImportDxfDwg_ImportToExistingPart
    LengthUnit("")   = 0     # swLengthUnit_e.swMM
    SetPosition("", 1, 0, 0) # swDwgEntitiesCentered
→ InsertDwgOrDxfFile2(dxf, idat)
→ 若 SketchManager.ActiveSketch 非空 → InsertSketch(True)   # 关键：退出草图编辑态
→ EditRebuild3
→ ClearSelection2 → sketch.Select2(False, 0)；失败则 SelectByID2(sketch.Name, "SKETCH", ...)
→ FeatureExtrusion3(True, False, False, 0, 0, 厚度/1000, 0, ...)
→ EditRebuild3
→ SaveAsSilent(outPath, False)
→ fso.FileExists(outPath) 判成功（不要看返回值）
→ CloseDoc
```

两个绝不能省的步骤：

1. `InsertSketch True`：`InsertDwgOrDxfFile2` 导入后草图处于编辑态，此时 `Select2` 必返回 False。
2. `SaveAsSilent` 后用 `FileExists` 判成功：它返回 0 但文件已生成；`SaveAs4` 的 `Errors/Warnings` 是 ByRef Int32，VBScript 传普通变量会报"类型不匹配"且不落盘。

## 验收标准（不能只看日志）

日志的 `ok` 计数会因崩溃重启重复累加，**文件系统才是唯一真相**。

1. `verify`：按目录打印 `dxf / sldprt` 数量，缺失必须为 0。
2. `verify --depth`：每种厚度抽一件，`Extrusion.GetDefinition().GetDepth(True)` 应等于 `厚度/1000` 米。
3. `verify --geometry`：逐件比对 `MassProperty.Volume` 与 DXF 理论体积（净面积×厚度），偏差须 ≤ 0.5%；
   偏大通常就是孔没切掉。
4. 结构抽验：特征树应是 `草图1(ProfileFeature) → 凸台-拉伸1(Extrusion)`，单次盲孔拉伸，无多余特征。
5. 文件大小抽查：同批零件不应出现 0 字节或异常小文件。
6. 已有零件保护：确认用户原有文件的时间戳未被改动（脚本对已存在输出跳过）。

## 故障处理（按症状）

| 症状 | 根因 | 处理 |
|---|---|---|
| 日志停在 `S5`/`S6`/`S8` 不动，SW 进程还在 | 隐藏模态框（常见 393×106）挡住 | 等守护进程 100 秒判死后自动重启；不要手点 |
| `S9 extrude False` | 轮廓不闭合 / 共享边重复 / 含 INSERT | `repair` 子命令重构轮廓 |
| 零件体积比理论值大 2%~15% | 重建时 `unary_union` 把孔里的面又并了回去，孔被填平 | 轮廓装配必须按包含层次做差集，偶数层实体、奇数层孔；`analyze()` 已内置 |
| `S10 类型不匹配` | `SaveAs4` 的 ByRef 参数 | 用 `SaveAsSilent`，`FileExists` 判成功 |
| 中文路径乱码、路径找不到 | VBS 以 UTF-8 写盘 | VBS 必须 `encoding="gbk"` 落盘 |
| 宏完全没有日志 | VBA 编译错误框是隐藏的 | 改用 cscript + VBS，或先枚举隐藏窗口 |
| `TYPE_E_ELEMENTNOTFOUND 0x8002802B` | PowerShell 迟绑定 COM 不可用 | 不要走 PowerShell COM，改 VBScript |
| 选基准面恒为 False | 文档未激活 / 欢迎窗未关 | 确认 SW 已完全启动；VBS 通道下 NewDocument 后可直接选 |
| 崩溃弹"错误报告"框 | SW 异常退出 | 守护进程检测进程消失后 kill + 重启 |

细节见 `docs/TROUBLESHOOTING.md`。

## 关键常量

| 常量 | 值 |
|---|---|
| `swImportDxfDwg_ImportToExistingPart` | 4 |
| `swImportDxfDwg_ImportToPartSketch` | 2（不推荐，见排障） |
| `swLengthUnit_e.swMM` | 0 |
| `swDwgEntitiesCentered` | 1 |
| `swEndConditions_e.swEndCondBlind` | 0 |
| `swDocumentTypes_e.swDocPART` | 1 |
| `swSaveAsOptions_Silent` | 1 |
| `swUnitSystem_MMGS` | 5 |
| `swUserPreferenceIntegerValue_e.swUnitsLinear` | 47 |
| `swUserPreferenceIntegerValue_e.swUnitSystem` | 263 |

取值来源与重新导出方法见 `docs/ENUMS.md`。

## 禁止事项

- 禁止把输出堆到新目录后宣称完成——用户明确要求"同名保存在原目录"。
- 禁止用日志计数代替文件核对。
- 禁止在未备份的情况下覆盖已存在的 `.SLDPRT`（脚本默认跳过，不要改成覆盖）。
- 禁止并发跑多个 SolidWorks 实例。
