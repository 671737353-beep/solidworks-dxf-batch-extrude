"""共享配置与常量。"""

from __future__ import annotations

import os
from dataclasses import dataclass

# 文件名里表示拉伸厚度的标记：M8 / P12 之类，大小写都认（p10 也算 10mm）；
# 允许 M/P 与数字之间夹一个空格（如 "P 20"）。
# 否定断言用于排除 "4.75m7节" 前缀中的 m7 与 "X20" 这类干扰。
THICKNESS_PATTERN = r"(?<![A-Za-z0-9])[MPmp]\s*(\d+)(?![0-9])"

DEFAULT_TEMPLATE = r"C:\ProgramData\SolidWorks\SOLIDWORKS 2022\templates\gb_part.prtdot"
DEFAULT_SW_EXE = r"E:\Program Files\SOLIDWORKS Corp\SOLIDWORKS (2)\SLDWORKS.exe"

# SolidWorks 自动生成的临时目录，必须整棵跳过
IGNORED_DIRS = {"tempfile$"}


@dataclass
class Config:
    """一次批量任务的全部路径与参数。"""

    root: str
    workdir: str
    template: str = DEFAULT_TEMPLATE
    sw_exe: str = DEFAULT_SW_EXE
    pattern: str = THICKNESS_PATTERN

    def __post_init__(self) -> None:
        self.root = os.path.abspath(self.root)
        self.workdir = os.path.abspath(self.workdir)
        os.makedirs(self.workdir, exist_ok=True)
        os.makedirs(self.clean_dir, exist_ok=True)

    # ---- 工作目录内的固定产物 ----

    @property
    def log_path(self) -> str:
        return os.path.join(self.workdir, "_vbs_log.txt")

    @property
    def fix_log_path(self) -> str:
        return os.path.join(self.workdir, "_fix_log.txt")

    @property
    def depth_log_path(self) -> str:
        return os.path.join(self.workdir, "_depth_log.txt")

    @property
    def volume_log_path(self) -> str:
        return os.path.join(self.workdir, "_volume_log.txt")

    @property
    def batch_vbs(self) -> str:
        return os.path.join(self.workdir, "_run_dxf.vbs")

    @property
    def fix_vbs(self) -> str:
        return os.path.join(self.workdir, "_fix.vbs")

    @property
    def depth_vbs(self) -> str:
        return os.path.join(self.workdir, "_verify_depth.vbs")

    @property
    def volume_vbs(self) -> str:
        return os.path.join(self.workdir, "_verify_volume.vbs")

    @property
    def skip_file(self) -> str:
        return os.path.join(self.workdir, "_skip.txt")

    @property
    def clean_dir(self) -> str:
        return os.path.join(self.workdir, "_clean")

    def log_of(self, kind: str) -> str:
        return {
            "batch": self.log_path,
            "fix": self.fix_log_path,
            "depth": self.depth_log_path,
        }[kind]
