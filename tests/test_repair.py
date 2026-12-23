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

    def test_frame_big_opening_kept(self):
        """框架件：大内孔必须保留，不能被填成实心板。"""
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "框架-P12.dxf")
            doc = ezdxf.new("R2010")
            msp = doc.modelspace()
            msp.add_lwpolyline([(0, 0), (200, 0), (200, 160), (0, 160)], close=True)
            msp.add_lwpolyline([(30, 30), (170, 30), (170, 130), (30, 130)], close=True)
            # 两个安装孔在左右板带上，不在大内孔里
            msp.add_circle((15, 80), 5)
            msp.add_circle((185, 80), 5)
            doc.saveas(src)

            info = repair.analyze(src)
            self.assertFalse(info["multi"])
            self.assertEqual(info["holes"], 3)
            expect = 200 * 160 - 140 * 100 - 2 * math.pi * 25
            self.assertAlmostEqual(info["area_mm2"], expect, delta=expect * 0.002)

    def test_reference_layer_ignored(self):
        """中心线/标注图层上的辅助线和文字不参与成面。"""
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "参考线-M8.dxf")
            doc = ezdxf.new("R2010")
            doc.layers.add("中心线层")
            doc.layers.add("尺寸线层")
            msp = doc.modelspace()
            msp.add_lwpolyline([(0, 0), (100, 0), (100, 100), (0, 100)], close=True)
            msp.add_line((50, -20), (50, 120), dxfattribs={"layer": "中心线层"})
            msp.add_mtext("100", dxfattribs={"layer": "尺寸线层"})
            doc.saveas(src)

            info = repair.analyze(src)
            self.assertAlmostEqual(info["area_mm2"], 10000.0, delta=1.0)
            self.assertEqual(info["holes"], 0)

    def test_assemble_independent_of_order(self):
        """父子关系按包含判定，面传入顺序/面积大小不影响孔的保留。"""
        from shapely.geometry import Polygon
        outer = Polygon([(0, 0), (100, 0), (100, 100), (0, 100)])
        inner = Polygon([(30, 30), (70, 30), (70, 70), (30, 70)])
        geo = repair.assemble([inner, outer])   # 乱序传入
        self.assertAlmostEqual(geo.area, 10000 - 1600, delta=1.0)
        self.assertEqual(len(geo.interiors), 1)

    def test_multi_body_detected(self):
        """两个互不相连的方块应被判为多实体，不能自动重建。"""
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "两件-M8.dxf")
            doc = ezdxf.new("R2010")
            msp = doc.modelspace()
            msp.add_lwpolyline([(0, 0), (40, 0), (40, 40), (0, 40)], close=True)
            msp.add_lwpolyline([(100, 0), (140, 0), (140, 40), (100, 40)], close=True)
            doc.saveas(src)

            info = repair.analyze(src)
            self.assertTrue(info["multi"])


if __name__ == "__main__":
    unittest.main()