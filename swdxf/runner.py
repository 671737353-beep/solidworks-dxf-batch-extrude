"""运行 cscript，并在崩溃/卡死时自动重启 SolidWorks 续跑。"""

from __future__ import annotations

import os
import re
import subprocess
import time
from typing import Dict, Iterable, List, Optional

from . import vbsgen
from .config import Config
from .scan import load_skip_list, pending

_JOB_RE = re.compile(r"JOB\s+\d+\s+\|\s+(.*)$")


def sw_running() -> bool:
    out = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq SLDWORKS.exe", "/FO", "CSV"],
        capture_output=True, text=True, encoding="gbk", errors="ignore",
    ).stdout
    return "SLDWORKS" in out


def kill(names: Iterable[str]) -> None:
    for name in names:
        subprocess.run(["taskkill", "/F", "/IM", name], capture_output=True)


def start_sw(cfg: Config, wait: int = 55) -> None:
    subprocess.Popen([cfg.sw_exe], close_fds=True)
    time.sleep(wait)


def log_size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def read_log(path: str) -> List[str]:
    try:
        with open(path, "r", encoding="gbk", errors="replace") as fh:
            return fh.read().splitlines()
    except OSError:
        return []


def last_job(path: str) -> Optional[str]:
    """取日志里最后一条 JOB 记录，用于判断卡死发生在哪个 DXF。"""
    for line in reversed(read_log(path)):
        m = _JOB_RE.search(line)
        if m:
            return m.group(1).strip()
    return None


def append_skip(cfg: Config, dxf_path: str) -> None:
    with open(cfg.skip_file, "a", encoding="utf-8") as fh:
        fh.write(dxf_path + "\n")


def run_vbs(vbs_path: str) -> str:
    proc = subprocess.run(
        ["cscript", "//nologo", vbs_path],
        capture_output=True, text=True, encoding="gbk", errors="ignore",
    )
    return (proc.stdout or "").strip()


def supervise(
    cfg: Config,
    jobs: List[Dict],
    max_restarts: int = 40,
    stall_seconds: int = 100,
    poll: int = 5,
    verbose: bool = True,
) -> Dict:
    """跑完所有待处理任务，期间自动处理 SW 崩溃与隐藏模态框卡死。

    判活依据：日志文件是否继续增长。超过 stall_seconds 没有新行，
    就认为当前 DXF 把 SW 卡死，把它加入跳过清单后重启。
    已生成的输出在脚本内先判存在则跳过，因此整个流程天然幂等。
    """
    attempts = 0
    while attempts < max_restarts:
        attempts += 1
        if not sw_running():
            kill(["SLDWORKS.exe"])
            start_sw(cfg)
            time.sleep(5)

        skip = load_skip_list(cfg.skip_file)
        todo = pending(jobs, skip)
        if not todo:
            break
        vbs = vbsgen.write_batch(cfg, todo)

        start_size = log_size(cfg.log_path)
        last = start_size
        idle = 0
        proc = subprocess.Popen(
            ["cscript", "//nologo", vbs],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        if verbose:
            print("attempt %d: %d 件待处理" % (attempts, len(todo)), flush=True)

        crashed = False
        while proc.poll() is None:
            time.sleep(poll)
            if not sw_running():
                crashed = True
                break
            cur = log_size(cfg.log_path)
            if cur != last:
                last = cur
                idle = 0
            else:
                idle += poll
                if idle >= stall_seconds:
                    stuck = last_job(cfg.log_path)
                    if verbose:
                        print("卡死 %.0fs，跳过: %s" % (idle, stuck), flush=True)
                    if stuck:
                        append_skip(cfg, stuck)
                    break

        if crashed:
            if verbose:
                print("SolidWorks 崩溃，重启续跑", flush=True)
            time.sleep(3)
            kill(["SLDWORKS.exe", "cscript.exe"])
            time.sleep(5)
            start_sw(cfg)
            continue

        if proc.poll() is None:
            # 卡死分支：结束当前脚本与 SW
            proc.kill()
            time.sleep(2)
            kill(["SLDWORKS.exe", "cscript.exe"])
            time.sleep(5)
            start_sw(cfg)
            continue

        if any("VBS DONE" in line for line in read_log(cfg.log_path)):
            break

    lines = read_log(cfg.log_path)
    return {
        "attempts": attempts,
        "ok": sum(1 for l in lines if "S12 closed" in l),
        "extrude_failed": sum(1 for l in lines if "S9 extrude False" in l),
        "skipped": sum(1 for l in lines if "SKIP exists" in l),
        "done": any("VBS DONE" in l for l in lines),
    }
