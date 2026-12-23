"""验收：按目录核对覆盖率，并抽样校验实际拉伸深度。"""

from __future__ import annotations

import os
import re
from typing import Dict, List

from . import repair, runner, vbsgen
from .config import Config
from .scan import scan


def coverage(root: str, pattern: str) -> Dict:
    """逐目录统计"带标记 DXF"与"同名 SLDPRT"的数量。

    不要用日志里的 ok 计数验收：崩溃重启会重复计数，只有文件系统是唯一真相。
    """
    jobs, unmarked, ambiguous = scan(root, pattern)
    rows: Dict[str, List[int]] = {}
    missing = []

    for job in jobs:
        folder = os.path.dirname(job["rel"])
        row = rows.setdefault(folder, [0, 0])
        row[0] += 1
        if os.path.exists(job["out"]):
            row[1] += 1
        else:
            missing.append(job)

    total = len(jobs)
    made = sum(row[1] for row in rows.values())
    return {
        "total": total,
        "generated": made,
        "missing": missing,
        "unmarked": unmarked,
        "ambiguous": ambiguous,
        "folders": sorted(rows.items()),
    }


def print_coverage(result: Dict, root: str = "") -> None:
    print("带厚度标记的 DXF: %d    已生成: %d    缺失: %d"
          % (result["total"], result["generated"], len(result["missing"])))
    print("-" * 62)
    for folder, (total, made) in result["folders"]:
        flag = "" if total == made else "   <-- 缺 %d" % (total - made)
        print("%-42s dxf=%3d  sldprt=%3d%s" % (folder or "(根目录)", total, made, flag))
    if result["unmarked"]:
        print("-" * 62)
        print("无厚度标记（按要求跳过）:")
        for path in result["unmarked"]:
            print("  " + (os.path.relpath(path, root) if root else path))
    if result["ambiguous"]:
        print("-" * 62)
        print("厚度歧义（需人工确认）:")
        for path, values in result["ambiguous"]:
            print("  %s -> %s" % (path, values))
    if result["missing"]:
        print("-" * 62)
        print("缺失清单:")
        for job in result["missing"]:
            print("  %-60s 厚度=%d" % (job["rel"], job["thickness"]))


def depth_check(cfg: Config, jobs: List[Dict]) -> Dict[int, Dict[str, float]]:
    """每种厚度各挑一件，读凸台-拉伸的实际深度（米）。"""
    samples: Dict[int, Dict] = {}
    for job in jobs:
        if os.path.exists(job["out"]) and job["thickness"] not in samples:
            samples[job["thickness"]] = job

    if not samples:
        return {}

    vbs = vbsgen.write_depth_probe(cfg, samples.values())
    runner.run_vbs(vbs)

    result: Dict[int, Dict[str, float]] = {}
    for line in runner.read_log(cfg.depth_log_path):
        if " depth=" not in line:
            continue
        try:
            head, rest = line.split("T", 1)
            thick = int(rest.split(" ", 1)[0])
            value = float(rest.split("depth=", 1)[1].split(" ", 1)[0])
        except (ValueError, IndexError):
            continue
        result[thick] = {"depth_m": value, "expect_m": thick / 1000.0}

    return result


def read_job_volumes(path: str) -> Dict[str, float]:
    """从建模日志里取每件的体积：JOB 行给出输出路径，S9b 行给出体积（m³）。"""
    current = None
    data: Dict[str, float] = {}
    for line in runner.read_log(path):
        m = re.search(r"JOB \d+ \| (.+)$", line)
        if m:
            current = m.group(1).strip()
            continue
        m = re.search(r"S9b vol=([0-9eE.+-]+)", line)
        if m and current:
            try:
                data[os.path.normcase(os.path.abspath(current))] = float(m.group(1))
            except ValueError:
                pass
    return data


def read_volume_log(path: str) -> Dict[str, float]:
    """解析体积探针日志：V|<零件路径>|<体积 m³>|<表面积 m²>。"""
    data: Dict[str, float] = {}
    for line in runner.read_log(path):
        if "V|" not in line:
            continue
        try:
            head, rest = line.split("V|", 1)
            parts = rest.split("|")
            if len(parts) < 2 or parts[1] in ("NA", "OPENFAIL"):
                continue
            data[os.path.normcase(os.path.abspath(parts[0]))] = float(parts[1])
        except (ValueError, IndexError):
            continue
    return data


def geometry_check(cfg: Config, jobs: List[Dict], tol: float = 0.01,
                   rel_floor: float = 1e-6, probe: bool = True) -> List[Dict]:
    """逐件比对"DXF 理论体积"与"零件实际体积"，找出孔漏切/厚度不对的件。

    理论值 = 装配后（含孔）的净面积 × 厚度。孔没切掉时实际体积偏大，
    外轮廓丢了料时偏小。单件误差超过 tol（默认 1%）即判不合格。
    """
    exist = [j for j in jobs if os.path.exists(j["out"])]
    if not exist:
        return []

    if probe:
        if not runner.sw_running():
            runner.start_sw(cfg)
        vbs = vbsgen.write_volume_probe(cfg, exist)
        runner.run_vbs(vbs)

    actual = read_volume_log(cfg.volume_log_path)
    rows: List[Dict] = []
    for job in exist:
        try:
            info = repair.analyze(job["dxf"])
        except Exception as exc:
            rows.append({"job": job, "expect_m3": 0.0, "actual_m3": 0.0,
                         "rel": 0.0, "ok": False, "holes": 0,
                         "note": "DXF 读取失败: %s" % exc})
            continue

        if info["geo"] is None:
            rows.append({"job": job, "expect_m3": 0.0, "actual_m3": 0.0,
                         "rel": 0.0, "ok": False, "holes": 0,
                         "note": "无闭合轮廓，需人工确认"})
            continue
        if info["multi"]:
            rows.append({"job": job, "expect_m3": 0.0, "actual_m3": 0.0,
                         "rel": 0.0, "ok": False, "holes": info["holes"],
                         "note": "多实体（%d 个互不相连的面），需人工确认，不自动重建"
                                 % info["faces"]})
            continue

        expect = info["area_mm2"] * job["thickness"] / 1e9
        got = actual.get(os.path.normcase(os.path.abspath(job["out"])))
        if got is None or expect <= rel_floor:
            rows.append({"job": job, "expect_m3": expect, "actual_m3": 0.0,
                         "rel": 0.0, "ok": False, "holes": info["holes"],
                         "note": "取不到体积"})
            continue
        rel = (got - expect) / expect
        rows.append({
            "job": job, "expect_m3": expect, "actual_m3": got, "rel": rel,
            "holes": info["holes"], "ok": abs(rel) <= tol,
            "note": "" if abs(rel) <= tol else
                    ("体积偏大 %.1f%%（疑似孔没切）" % (rel * 100) if rel > 0
                     else "体积偏小 %.1f%%" % (rel * 100)),
        })
    return rows


def print_geometry(rows: List[Dict], limit: int = 30) -> None:
    if not rows:
        print("几何校验: 没有可校验的零件")
        return
    bad = [r for r in rows if not r["ok"]]
    print("几何校验: 共 %d 件    合格 %d    不合格 %d"
          % (len(rows), len(rows) - len(bad), len(bad)))
    for r in bad[:limit]:
        print("  %-46s 孔=%-2d 理论=%.6f 实际=%.6f m³  %s"
              % (r["job"]["rel"], r.get("holes", 0), r["expect_m3"],
                 r["actual_m3"], r["note"]))
    if len(bad) > limit:
        print("  ... 其余 %d 件省略" % (len(bad) - limit))
