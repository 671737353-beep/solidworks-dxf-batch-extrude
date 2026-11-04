"""扫描目录，识别带厚度标记的 DXF。"""

from __future__ import annotations

import os
import re
from typing import Dict, Iterable, List, Tuple

from .config import IGNORED_DIRS


def scan(root: str, pattern: str) -> Tuple[List[Dict], List[str], List[Tuple[str, List[int]]]]:
    """递归扫描 root 下的 DXF。

    返回 (jobs, unmarked, ambiguous)：
      jobs      - 文件名中恰好有一个厚度标记的文件
      unmarked  - 没有任何 M/P 标记，按需求跳过
      ambiguous - 同一文件名中出现多个不同厚度值，需人工确认
    """
    if not os.path.isdir(root):
        raise FileNotFoundError("root 不存在: %s" % root)

    regex = re.compile(pattern)
    jobs: List[Dict] = []
    unmarked: List[str] = []
    ambiguous: List[Tuple[str, List[int]]] = []

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d.lower() not in IGNORED_DIRS]
        for name in sorted(filenames, key=str.lower):
            if not name.lower().endswith(".dxf"):
                continue
            base = name[:-4]
            values = sorted({int(v) for v in regex.findall(base)})
            full = os.path.join(dirpath, name)
            if not values:
                unmarked.append(full)
                continue
            if len(values) > 1:
                ambiguous.append((full, values))
                continue
            out = os.path.join(dirpath, base + ".SLDPRT")
            jobs.append(
                {
                    "dxf": full,
                    "thickness": values[0],
                    "out": out,
                    "rel": os.path.relpath(full, root),
                    "done": os.path.exists(out),
                }
            )

    jobs.sort(key=lambda j: j["dxf"].lower())
    return jobs, unmarked, ambiguous


def load_skip_list(path: str) -> set:
    """读取被守护进程判定为卡死、需要跳过的 DXF 路径。"""
    if not os.path.exists(path):
        return set()
    with open(path, "r", encoding="utf-8") as fh:
        return {os.path.normcase(line.strip()) for line in fh if line.strip()}


def pending(jobs: Iterable[Dict], skip: set) -> List[Dict]:
    """过滤掉已生成与已拉黑的条目。"""
    return [
        j
        for j in jobs
        if not j["done"] and os.path.normcase(j["dxf"]) not in skip
    ]
