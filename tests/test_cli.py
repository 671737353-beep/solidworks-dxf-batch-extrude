"""一条龙（all）的编排逻辑：拉伸失败的件必须自动进入补齐，不能只看 VBS 是否跑完。"""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from swdxf import cli
from swdxf.config import Config


def _cfg(tmp):
    return Config(root=tmp, workdir=os.path.join(tmp, "_work"),
                  template="t.prtdot", sw_exe="sw.exe", pattern="x")


def _args(tmp):
    return SimpleNamespace(root=tmp, workdir=os.path.join(tmp, "_work"),
                           template=None, sw_exe=None, pattern=None,
                           only_dir=None, limit=0, stall=100, depth=True)


class AllFlowTest(unittest.TestCase):
    def test_repair_triggered_when_output_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "a-M8.SLDPRT")
            jobs = [{"dxf": os.path.join(tmp, "a-M8.dxf"), "out": out,
                     "thickness": 8, "rel": "a-M8.dxf"}]
            repair_calls = []

            def fake_repair(cfg, args):
                repair_calls.append(1)
                with open(out, "w", encoding="utf-8") as fh:
                    fh.write("part")
                return 0

            with mock.patch.object(cli, "scan", return_value=(jobs, [], [])), \
                 mock.patch.object(cli, "cmd_run", return_value=1), \
                 mock.patch.object(cli, "cmd_repair", side_effect=fake_repair), \
                 mock.patch.object(cli, "cmd_verify", return_value=0) as ver:
                rc = cli.cmd_all(_cfg(tmp), _args(tmp))

            self.assertEqual(rc, 0)
            self.assertEqual(len(repair_calls), 1, "缺件时必须自动补齐")
            self.assertEqual(ver.call_count, 1)

    def test_second_round_skipped_when_nothing_to_fix(self):
        """全齐时仍要走一次 repair 做几何校验，但不该反复重跑。"""
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "a-M8.SLDPRT")
            with open(out, "w", encoding="utf-8") as fh:
                fh.write("part")
            jobs = [{"dxf": os.path.join(tmp, "a-M8.dxf"), "out": out,
                     "thickness": 8, "rel": "a-M8.dxf"}]
            repair_calls = []

            with mock.patch.object(cli, "scan", return_value=(jobs, [], [])), \
                 mock.patch.object(cli, "cmd_run", return_value=0), \
                 mock.patch.object(cli, "cmd_repair",
                                   side_effect=lambda c, a: repair_calls.append(1) or 0), \
                 mock.patch.object(cli, "cmd_verify", return_value=0):
                cli.cmd_all(_cfg(tmp), _args(tmp))

            self.assertEqual(len(repair_calls), 1, "只需一次校验，不应重跑")


if __name__ == "__main__":
    unittest.main()