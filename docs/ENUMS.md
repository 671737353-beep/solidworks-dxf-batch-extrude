# SolidWorks 常量取值与导出方法

代码里用到的枚举值全部从本机 `SolidWorks.Interop.swconst.dll` 导出，不是背下来的。升级 SolidWorks 后建议重新导出一次核对。

---

## 一、本仓库用到的常量

### 导入方式 `swImportDxfDwg_ImportMethod_e`

| 名称 | 值 | 说明 |
|---|---|---|
| `swImportDxfDwg_ImportToDrawing` | 1 | 导入到工程图 |
| `swImportDxfDwg_ImportToPartSketch` | 2 | 导入为新零件草图（实测会导致崩溃，不推荐） |
| `swImportDxfDwg_ImportToExistingDrawing` | 3 | 导入到现有工程图 |
| `swImportDxfDwg_ImportToExistingPart` | 4 | **本仓库使用**，导入到现有零件的草图 |

### 长度单位 `swLengthUnit_e`

| 名称 | 值 |
|---|---|
| `swMM` | 0 |
| `swCM` | 1 |
| `swMETER` | 2 |
| `swINCHES` | 3 |
| `swFEET` | 4 |

### 导入定位 `swDwgImportEntitiesPositioning_e`

| 名称 | 值 |
|---|---|
| `swDwgEntitiesCentered` | 1 |
| `swDwgEntitiesSpecifyPosition` | 2 |

### 拉伸终止条件 `swEndConditions_e`

| 名称 | 值 |
|---|---|
| `swEndCondBlind` | 0 |
| `swEndCondThroughAll` | 1 |
| `swEndCondThroughNext` | 2 |
| `swEndCondUpToVertex` | 3 |
| `swEndCondUpToSurface` | 4 |
| `swEndCondOffsetFromSurface` | 5 |
| `swEndCondMidPlane` | 6 |
| `swEndCondUpToBody` | 7 |
| `swEndCondThroughAllBoth` | 9 |

### 文档类型 `swDocumentTypes_e`

| 名称 | 值 |
|---|---|
| `swDocPART` | 1 |
| `swDocASSEMBLY` | 2 |
| `swDocDRAWING` | 3 |
| `swDocIMPORTED_PART` | 6 |

### 打开选项 `swOpenDocOptions_e`

| 名称 | 值 |
|---|---|
| `swOpenDocOptions_Silent` | 1 |
| `swOpenDocOptions_ReadOnly` | 2 |

### 保存 `swSaveAsVersion_e` / `swSaveAsOptions_e`

| 名称 | 值 |
|---|---|
| `swSaveAsCurrentVersion` | 0 |
| `swSaveAsOptions_Silent` | 1 |
| `swSaveAsOptions_Copy` | 2 |

### 单位系统 `swUnitSystem_e`

| 名称 | 值 |
|---|---|
| `swUnitSystem_CGS` | 1 |
| `swUnitSystem_MKS` | 2 |
| `swUnitSystem_IPS` | 3 |
| `swUnitSystem_Custom` | 4 |
| `swUnitSystem_MMGS` | 5 |

> 注意拼写：是 `swUnitSystem_MMGS`（带下划线），写成 `swUnitSystemMMGS` 会编译失败，且 VBA 的错误框是隐藏的。

### 用户偏好 `swUserPreferenceIntegerValue_e`

| 名称 | 值 |
|---|---|
| `swUnitsLinear` | 47 |
| `swUnitSystem` | 263 |

### 用户偏好（字符串）`swUserPreferenceStringValue_e`

| 名称 | 值 |
|---|---|
| `swDefaultTemplatePart` | 8 |

---

## 二、重新导出（SolidWorks 升级后必做）

```powershell
$dll = "E:\Program Files\SOLIDWORKS Corp\SOLIDWORKS (2)\SolidWorks.Interop.swconst.dll"
$asm = [Reflection.Assembly]::LoadFrom($dll)
foreach ($t in $asm.GetTypes() | Where-Object { $_.IsEnum }) {
    Write-Output ("### " + $t.Name)
    foreach ($n in [Enum]::GetNames($t)) {
        Write-Output ("  %s = %d" % $n, [int][Enum]::Parse($t, $n))
    }
}
```

若只需要某一组：

```powershell
$t = $asm.GetType("SolidWorks.Interop.swconst.swEndConditions_e")
[Enum]::GetNames($t) | ForEach-Object { "$_ = " + [int][Enum]::Parse($t, $_) }
```

---

## 三、其它可用文件

| 文件 | 用途 |
|---|---|
| `SolidWorks.Interop.swconst.dll` | 常量库（本文件的主要来源） |
| `sldworks.tlb` | 类型库，可用于生成互操作程序集 |
| `SolidWorks.Interop.sldworks.dll` | 互操作程序集，早绑定调用需要 |

本仓库走的是**迟绑定**（VBScript `GetObject` / `CreateObject`），运行时不需要引用这些 DLL；上表只是用来确认枚举值和拼写。
