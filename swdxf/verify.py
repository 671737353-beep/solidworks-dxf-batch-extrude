"""验收：按目录核对覆盖率，并抽样校验实际拉伸深度。"""

from __future__ import annotations

import os
from typing import Dict, List

from . import runner, vbsgen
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
