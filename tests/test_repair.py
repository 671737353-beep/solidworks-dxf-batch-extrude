"""轮廓重构的回归测试：孔必须保留，不能被 unary_union 填平。"""

import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ezdxf

from swdxf import repair


def _plate_with_holes(path, holes=2, radius=10.0, w=100.0, h=80.0):
    """画一块 w×h 的板，内部挖 holes 个圆孔。"""
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True)
    for i in range(holes):
        msp.add_circle((20 + i * 30, 40), radius)
    doc.saveas(path)


class HolePreservationTest(unittest.TestCase):
    def test_holes_survive_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "板-M8.dxf")
            dst = os.path.join(tmp, "clean.dxf")
            _plate_with_holes(src, holes=2)

            before = repair.analyze(src)
            self.assertEqual(before["holes"], 2)
            expect = 100 * 80 - 2 * math.pi * 10 ** 2
            self.assertAlmostEqual(before["area_mm2"], expect, delta=expect * 0.002)

            repair.clean_to_file(src, dst)
            after = repair.analyze(dst)
            self.assertEqual(after["holes"], 2, "清洗后孔丢了")
            self.assertAlmostEqual(after["area_mm2"], before["area_mm2"],
                                   delta=before["area_mm2"] * 0.002)

    def test_duplicate_outlines_merge(self):
        """同一轮廓重复画多遍（脏图常见）应合并成 1 个面，而不是 3 个。"""
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "重复-M8.dxf")
            doc = ezdxf.new("R2010")
            msp = doc.modelspace()
            for _ in range(3):
                msp.add_lwpolyline([(0, 0), (50, 0), (50, 40), (0, 40)], close=True)
            doc.saveas(src)

            info = repair.analyze(src)
            self.assertEqual(info["faces"], 1)
            self.assertEqual(info["holes"], 0)
            self.assertAlmostEqual(info["area_mm2"], 2000.0, delta=1.0)

    def test_hole_inside_hole_is_solid(self):
        """孔里的岛（第二层）应该重新算实体。"""
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "岛-M8.dxf")
            doc = ezdxf.new("R2010")
            msp = doc.modelspace()
            msp.add_lwpolyline([(0, 0), (100, 0), (100, 100), (0, 100)], close=True)
            msp.add_circle((50, 50), 30)
            msp.add_circle((50, 50), 10)
            doc.saveas(src)

            info = repair.analyze(src)
            self.assertEqual(info["holes"], 1)
            expect = 10000 - math.pi * 900 + math.pi * 100
            self.assertAlmostEqual(info["area_mm2"], expect, delta=expect * 0.002)


if __name__ == "__main__":
    unittest.main()