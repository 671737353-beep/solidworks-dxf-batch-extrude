"""不依赖 SolidWorks 的单元测试：厚度识别与扫描逻辑。"""

import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from swdxf.config import THICKNESS_PATTERN
from swdxf.scan import pending, scan


class ThicknessPatternTest(unittest.TestCase):
    def test_plain_marking(self):
        self.assertEqual(re.findall(THICKNESS_PATTERN, "1-1-卡子-M8-1"), ["8"])
        self.assertEqual(re.findall(THICKNESS_PATTERN, "1-3-垫板-P14-2"), ["14"])

    def test_ignore_section_prefix(self):
        # 4.75m7节 里的 m7 不是厚度
        self.assertEqual(re.findall(THICKNESS_PATTERN, "4.75m7节-M8（标准）"), ["8"])

    def test_ignore_letter_prefix(self):
        # X20 不是厚度标记
        self.assertEqual(re.findall(THICKNESS_PATTERN, "X20-盖板-M10"), ["10"])

    def test_no_marking(self):
        self.assertEqual(re.findall(THICKNESS_PATTERN, "1300外齿垫子"), [])

    def test_multi_digit(self):
        self.assertEqual(re.findall(THICKNESS_PATTERN, "底板-P30"), ["30"])

    def test_space_between_marker_and_number(self):
        # P 与数字之间有空格也要识别（如 6-1-杆头挡板-P 20）
        self.assertEqual(re.findall(THICKNESS_PATTERN, "6-1-杆头挡板-P 20"), ["20"])


class ScanTest(unittest.TestCase):
    def _touch(self, path):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("0\nEOF\n")

    def test_scan_and_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "图纸")
            os.makedirs(os.path.join(root, "第1节"))
            os.makedirs(os.path.join(root, "TempFile$"))
            self._touch(os.path.join(root, "第1节", "a-M8-1.dxf"))
            self._touch(os.path.join(root, "第1节", "b-P12-2.dxf"))
            self._touch(os.path.join(root, "第1节", "c-无标记.dxf"))
            self._touch(os.path.join(root, "TempFile$", "AUTOSAVE.dxf"))
            # 已存在的输出应被 pending 过滤
            self._touch(os.path.join(root, "第1节", "b-P12-2.SLDPRT"))

            jobs, unmarked, ambiguous = scan(root, THICKNESS_PATTERN)
            self.assertEqual(len(jobs), 2)
            self.assertEqual(len(unmarked), 1)
            self.assertEqual(ambiguous, [])
            self.assertTrue(all(not j["rel"].startswith("TempFile$") for j in jobs))

            todo = pending(jobs, set())
            self.assertEqual([j["thickness"] for j in todo], [8])

    def test_ambiguous(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._touch(os.path.join(tmp, "x-M8-P12.dxf"))
            jobs, _, ambiguous = scan(tmp, THICKNESS_PATTERN)
            self.assertEqual(len(jobs), 0)
            self.assertEqual(len(ambiguous), 1)


if __name__ == "__main__":
    unittest.main()
