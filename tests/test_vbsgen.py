# -*- coding: utf-8 -*-
"""VBS 生成：任务行必须能被竖线拆分，路径含空格/中文不得报错。"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from swdxf import vbsgen
from swdxf.config import Config


class JobLineTest(unittest.TestCase):
    def setUp(self):
        self.workdir = tempfile.mkdtemp(prefix="vbsgen_")
        self.cfg = Config(root=self.workdir, workdir=self.workdir)

    def _batch_text(self, jobs):
        path = vbsgen.write_batch(self.cfg, jobs)
        with open(path, encoding="gbk") as fh:
            return fh.read()

    def test_line_splits_into_three_fields(self):
        jobs = [{
            "dxf": r"C:\图纸 目录\1-1-垫板-P14-2.dxf",
            "thickness": 14,
            "out": r"C:\图纸 目录\1-1-垫板-P14-2.SLDPRT",
        }]
        text = self._batch_text(jobs)
        line = [l for l in text.splitlines() if l.startswith("jobs(")][0]
        payload = line.split('"', 1)[1].rsplit('"', 1)[0]
        parts = payload.split("|")
        self.assertEqual(len(parts), 3)
        self.assertEqual(parts[0], jobs[0]["dxf"])
        self.assertEqual(parts[1], "14")
        self.assertEqual(parts[2], jobs[0]["out"])

    def test_space_and_chinese_survive(self):
        jobs = [{
            "dxf": r"C:\a  b\6米7节  10T  蓝牌专用\件-1.dxf",
            "thickness": 8,
            "out": r"C:\a  b\6米7节  10T  蓝牌专用\件-1.SLDPRT",
        }]
        text = self._batch_text(jobs)
        self.assertIn("6米7节  10T  蓝牌专用", text)

    def test_pipe_in_path_is_rejected(self):
        jobs = [{"dxf": r"C:\bad|name.dxf", "thickness": 8, "out": r"C:\bad|name.SLDPRT"}]
        with self.assertRaises(ValueError):
            self._batch_text(jobs)


if __name__ == "__main__":
    unittest.main()