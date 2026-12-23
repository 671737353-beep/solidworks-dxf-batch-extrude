# solidworks-dxf-batch-extrude

用外部脚本批量驱动 SolidWorks，把成百上千个 DXF 轮廓按文件名里的厚度标记自动拉伸成 `.SLDPRT`，并保存回每个 DXF 所在的原始目录。

本仓库来自一次真实生产任务：**453 个 DXF 零件，453 个成功，缺失 0**，全程无人值守，中途 SolidWorks 崩溃一次、卡死多次，均由守护进程自动恢复并续跑。

---

## 它解决什么问题

工厂拿到一批 DXF 二维轮廓图，需要变成三维零件。文件名里已经写好了厚度：

```
1-1-卡子-M8-1.dxf      -> 拉伸 8 mm
1-3-垫板-P14-2.dxf     -> 拉伸 14 mm
4.75m7节-M6（标准）.dxf -> 拉伸 6 mm
1300外齿垫子.dxf        -> 无标记，跳过
```

手工做法是逐个新建零件、插入 DXF、退出草图、拉伸、另存，几百件要一整天。本仓库把它变成一条命令。

---

## 特性

- **全自动**：扫描 → 建模 → 崩溃自愈 → 覆盖率核对，一条命令跑完。
- **结果落回原目录**：`xxx.dxf` 生成同目录同基名的 `xxx.SLDPRT`，不另建汇总目录。
- **幂等续跑**：已存在的输出自动跳过，重启多少次都不会重复劳动。
- **崩溃/卡死自愈**：以日志是否继续增长判断存活，超时即记录卡死文件、重启 SolidWorks、跳过续跑。
- **轮廓修复**：对开口、重复线、含块引用的"脏"DXF，自动重构成闭合轮廓后再拉伸。
- **可验收**：独立的覆盖率核对 + 按厚度抽样读实际拉伸深度，不依赖日志里的成功计数。

---

## 环境要求

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows（依赖 `cscript.exe`、`taskkill`、COM） |
| SolidWorks | 2022 实测通过（其他版本需改模板路径与常量） |
| Python | 3.9+ |
| 依赖 | `ezdxf`、`shapely` |
| 零件模板 | 一个毫米单位的 `.prtdot`，默认 `gb_part.prtdot` |

```powershell
pip install -r requirements.txt
```

---

## 快速开始

### 1. 先扫描，确认识别结果

```powershell
python run.py --root "D:\图纸目录" --workdir "D:\建模工作区" scan
```

输出示例：

```
DXF 总数（带标记）: 453
待处理: 453    已完成: 0
无厚度标记（跳过）: 1
  第5节\1300外齿垫子.dxf
厚度分布: 3mm=8  4mm=18  6mm=8  8mm=309  10mm=34  12mm=21  14mm=35  18mm=12  30mm=8
```

> 厚度分布是自查的第一步。数字不对，说明文件名规则和正则没对上，先别跑建模。

### 2. 小批量试跑

```powershell
python run.py --root "D:\图纸目录" --workdir "D:\建模工作区" run --only-dir "D:\图纸目录\第1节" --limit 5
```

打开生成的零件，确认特征树是 `草图1 → 凸台-拉伸1`、深度与标记一致。

### 3. 全量运行

```powershell
python run.py --root "D:\图纸目录" --workdir "D:\建模工作区" run
```

SolidWorks 会由脚本自动拉起（首次需等约 55 秒完成启动）。运行期间不要手动操作 SolidWorks。

### 4. 补齐/重建

```powershell
python run.py --root "D:\图纸目录" --workdir "D:\建模工作区" repair
```

先逐件比对"零件实际体积"与"DXF 理论体积"，把**缺失的**和**几何不符的**（最典型是孔没切掉）一起
处理：重构轮廓 → 回传校验（孔数、面积必须与原图一致）→ 重建到 `.fix.SLDPRT` → 体积校验通过才替换正式件，
原文件先留 `.bak.SLDPRT` 备份。多实体图纸（一张图里两个互不相连的件）不自动重建，列入人工确认。

提取轮廓时跳过中心线/虚线/尺寸线/剖面线等参考图层和标注文字；**不按线型过滤**，
因为临时虚线图纸的轮廓本身就是虚线。

### 5. 验收

```powershell
python run.py --root "D:\图纸目录" --workdir "D:\建模工作区" verify
python run.py --root "D:\图纸目录" --workdir "D:\建模工作区" verify --depth --geometry
```

第一条按目录逐个核对 `dxf` 与 `sldprt` 数量；`--depth` 每种厚度抽一件读真实深度；
`--geometry` 逐件比对体积，孔漏切会显示"体积偏大 x%"。

一条龙：

```powershell
python run.py --root "D:\图纸目录" --workdir "D:\建模工作区" all --depth
```

---

## 命令说明

| 命令 | 作用 |
|---|---|
| `scan` | 只扫描，打印总数、待处理、无标记、厚度歧义、厚度分布 |
| `run` | 批量建模；`--only-dir` 限定子目录，`--limit` 限定件数，`--stall` 调整卡死阈值（默认 100 秒） |
| `repair` | 缺件 + 几何不符件一起重建（含 DXF 回传校验与体积校验） |
| `verify` | 覆盖率核对；`--depth` 深度抽样；`--geometry` 体积比对查漏孔 |
| `all` | `run` → `repair`（缺失/孔没切，最多两轮）→ `verify` |

`all` 的补齐判定看的是**输出文件是否真的生成**，不是脚本是否跑完：`FeatureExtrusion3`
返回 `Nothing` 时整个 VBS 仍会正常收尾打印 `VBS DONE`，只看这个会漏掉失败件。

孔是否真的切掉，只能靠体积：理论体积 = 重构后净面积 × 厚度，与零件的
`MassProperty.Volume` 比较，偏差 > 0.5% 即判不合格。圆弧离散化带来的固有误差约 0.05%，
而几个小孔漏切通常在 2%~15%，区分度足够。

通用参数：

| 参数 | 说明 |
|---|---|
| `--root` | DXF 所在目录，递归扫描，自动排除 `TempFile$` |
| `--workdir` | 存放 VBS、日志、清理后的 DXF。不要放在 `--root` 里面 |
| `--template` | 零件模板路径，默认 `C:\ProgramData\SolidWorks\SOLIDWORKS 2022\templates\gb_part.prtdot` |
| `--sw-exe` | `SLDWORKS.exe` 路径 |
| `--pattern` | 厚度识别正则，默认 `(?<![A-Za-z0-9])[MP](\d+)(?![0-9])` |

---

## 它是怎么工作的

```
scan.py      递归扫描 → 解析厚度 → 过滤已生成/已拉黑
   │
vbsgen.py    生成 GBK 编码的 VBScript（迟绑定 COM，无编译步骤）
   │
runner.py    cscript 执行；每 5 秒比对日志大小，100 秒不增长即判定卡死
   │         → 记录卡死 DXF 到 _skip.txt → 杀掉 SW → 重启 → 重新生成脚本 → 续跑
   │
repair.py    对仍缺失的件：离散化 → 端点吸附 → unary_union → polygonize
   │         → 再 unary_union 合并相邻面 → 写闭合 LWPOLYLINE → 重跑
   │
verify.py    按目录数文件 + 抽样读实际拉伸深度
```

单件建模流程（VBS 内 `ProcessOne`，日志阶段 `S1`~`S12`）：

```
NewDocument(gb_part.prtdot)
  → 遍历 FirstFeature 找到 RefPlane 的名字
  → ClearSelection2 / SelectByID2(name, "PLANE")
  → GetImportFileData(dxf)：ImportMethod=4(导入到现有零件)、LengthUnit=0(毫米)
  → InsertDwgOrDxfFile2
  → 若草图处于编辑态，InsertSketch True 退出
  → EditRebuild3 → Select2 选中草图
  → FeatureExtrusion3(..., 厚度/1000, ...)
  → EditRebuild3 → SaveAsSilent(outPath)
  → 用 FileExists 判断是否真的落盘 → CloseDoc
```

为什么不用 VBA 宏：`.swb` 需要按 GB2312 写盘，编译错误框是隐藏的，出错时日志一片空白，无从排查。VBScript 没有编译步骤，报错直接可见。

为什么不用 PowerShell COM：本机实测 `Type.GetTypeFromProgID` 拿到的对象读属性即抛 `TYPE_E_ELEMENTNOTFOUND (0x8002802B)`，整条路线不可用。

---

## 目录结构

```
solidworks-dxf-batch-extrude/
├─ run.py                  入口
├─ swdxf/
│  ├─ config.py            路径、正则、常量
│  ├─ scan.py              扫描与厚度解析
│  ├─ vbsgen.py            VBS 生成（批量 / 修复 / 深度探针）
│  ├─ runner.py            cscript 执行与崩溃自愈守护
│  ├─ repair.py            脏轮廓重构
│  ├─ verify.py            覆盖率与深度验收
│  └─ cli.py               子命令
├─ docs/
│  ├─ TROUBLESHOOTING.md   踩坑与排障（重要）
│  ├─ ENUMS.md             SolidWorks 常量取值与导出方法
│  └─ ARCHITECTURE.md      设计取舍
├─ SKILL.md                给 AI Agent 复用的作业指导书
├─ requirements.txt
└─ .gitignore
```

---

## 实测数据（2026-09，SolidWorks Premium 2022 SP0.0）

| 目录 | DXF | 生成 | 目录 | DXF | 生成 |
|---|---|---|---|---|---|
| 4.75m整体标准 | 201 | 201 | 第4节 | 46 | 46 |
| 杆头 | 12 | 12 | 第5节 | 40 | 40 |
| 杆尾 | 18 | 18 | 第6节 | 30 | 30 |
| 第1节 | 25 | 25 | 第7节 | 5 | 5 |
| 第2节 | 30 | 30 | 第3节 | 46 | 46 |
| **合计** | | | | **453** | **453（缺失 0）** |

抽样深度校验：M3→0.003、M4→0.004、M6→0.006、M8→0.008、M10→0.010、M12→0.012、M14→0.014、M18→0.018、M30→0.030（米），全部与标记一致。

---

## 使用前必读

1. **先备份**：脚本会写同名 `.SLDPRT`。若目录里已有同名零件，脚本会跳过，不会覆盖；但仍建议先备份。
2. **运行期间不要手动操作 SolidWorks**：会打断 COM 调用，表现为卡死。
3. **一次只跑一个实例**：并发会互相抢文档、抢选择集。
4. **模板单位必须是毫米**：脚本按"导入毫米、拉伸值取 米"处理，模板若为英寸会整体错位。
5. **文件名必须能唯一确定厚度**：同一文件名出现两个不同 M/P 值时，`scan` 会列为"厚度歧义"并拒绝处理，需人工改名或指定规则。
6. 本项目使用 MIT 许可证，见 [`LICENSE`](LICENSE)。

---

## 排障

先看 [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md)，里面按症状分类记录了本次任务踩过的全部坑：

- 日志停在 `S5`/`S8` 不动 → 隐藏模态框
- `S9 extrude False` → 轮廓不闭合 / 共享边重复
- `S10 类型不匹配` → `SaveAs4` 的 ByRef 参数
- 中文路径乱码 → VBS 必须 GBK 写盘
- 宏无日志 → 编译错误框是隐藏的

---

## 上传到 GitHub

```bash
cd solidworks-dxf-batch-extrude
git init
git add .
git commit -m "feat: SolidWorks DXF batch extrude toolkit"
git branch -M main
git remote add origin https://github.com/<你的用户名>/solidworks-dxf-batch-extrude.git
git push -u origin main
```

`.gitignore` 已排除日志、生成的 VBS 与轮廓缓存，不会把运行产物推上去。

---

## 许可证

[MIT](LICENSE) © 2026 袁扬

---

## 致谢与边界

本仓库只覆盖"DXF 轮廓 → 拉伸零件"这一条链路。工程图（`.SLDDRW`）自动出图是另一条独立链路，不在本仓库范围内。
