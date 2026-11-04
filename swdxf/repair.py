"""把无法成面的 DXF 线网重构成闭合轮廓。

有一类图纸画得不"干净"：端点有缝、同一段被重复画、轮廓里夹着块引用。
这类 DXF 直接导入 SolidWorks 后拉伸会返回 None。做法是：
  1. 展平 INSERT 块；
  2. 把 LINE / ARC / CIRCLE / LWPOLYLINE / POLYLINE / SPLINE 统一离散成线段；
  3. 端点按 0.001 mm 吸附，消除肉眼看不见的缝；
  4. unary_union → polygonize 得到面；
  5. 再对结果面做一次 unary_union，合并相邻面，消掉共享边；
  6. 每个面的外环与内环各写一条闭合 LWPOLYLINE。
第 5 步是关键：不合并时多个面共享同一条边，草图里轮廓不唯一，拉伸依旧失败。
"""

from __future__ import annotations

import hashlib
import math
import os
from typing import Dict, Iterable, List, Sequence, Tuple

import ezdxf
from shapely.geometry import MultiLineString
from shapely.ops import polygonize, unary_union

from .config import Config

SNAP = 3          # 端点吸附到 0.001 mm
MIN_AREA = 1.0    # 小于 1 mm^2 的面视为噪声


def _discretize(entity, sink: List[List[Tuple[float, float]]]) -> None:
    """把一个 DXF 实体离散成若干线段。"""
    kind = entity.dxftype()
    try:
        if kind == "LINE":
            s, e = entity.dxf.start, entity.dxf.end
            sink.append([(round(s.x, SNAP), round(s.y, SNAP)),
                         (round(e.x, SNAP), round(e.y, SNAP))])

        elif kind == "ARC":
            c, r = entity.dxf.center, entity.dxf.radius
            a1, a2 = entity.dxf.start_angle, entity.dxf.end_angle
            if a2 <= a1:
                a2 += 360.0
            steps = max(2, int((a2 - a1) / 2.0))
            pts = []
            for i in range(steps + 1):
                ang = math.radians(a1 + (a2 - a1) * i / steps)
                pts.append((round(c.x + r * math.cos(ang), SNAP),
                            round(c.y + r * math.sin(ang), SNAP)))
            for i in range(steps):
                sink.append([pts[i], pts[i + 1]])

        elif kind == "CIRCLE":
            c, r = entity.dxf.center, entity.dxf.radius
            steps = 120
            pts = [
                (round(c.x + r * math.cos(2 * math.pi * i / steps), SNAP),
                 round(c.y + r * math.sin(2 * math.pi * i / steps), SNAP))
                for i in range(steps)
            ]
            for i in range(steps):
                sink.append([pts[i], pts[(i + 1) % steps]])

        elif kind == "LWPOLYLINE":
            pts = [(round(p[0], SNAP), round(p[1], SNAP)) for p in entity.get_points()]
            for i in range(len(pts) - 1):
                sink.append([pts[i], pts[i + 1]])
            if entity.closed and len(pts) > 2:
                sink.append([pts[-1], pts[0]])

        elif kind == "POLYLINE":
            pts = [(round(v.dxf.location.x, SNAP), round(v.dxf.location.y, SNAP))
                   for v in entity.vertices]
            for i in range(len(pts) - 1):
                sink.append([pts[i], pts[i + 1]])
            if entity.is_closed and len(pts) > 2:
                sink.append([pts[-1], pts[0]])

        elif kind == "SPLINE":
            pts = [(round(v.x, SNAP), round(v.y, SNAP)) for v in entity.flattening(0.5)]
            for i in range(len(pts) - 1):
                sink.append([pts[i], pts[i + 1]])

        elif kind == "INSERT":
            for sub in entity.virtual_entities():
                _discretize(sub, sink)

    except Exception as exc:            # 单个实体坏掉不应中断整张图
        print("    跳过实体 %s: %s" % (kind, exc))


def clean_to_file(src: str, dst: str) -> int:
    """把 src 的线网重构成闭合轮廓写入 dst，返回写入的面数。"""
    doc = ezdxf.readfile(src)
    segs: List[Sequence[Tuple[float, float]]] = []
    for entity in doc.modelspace():
        _discretize(entity, segs)

    if not segs:
        return 0

    merged = unary_union(MultiLineString(segs))
    faces_raw = list(polygonize(merged))
    if not faces_raw:
        return 0

    # 关键：合并相邻面，消除共享边
    geo = unary_union(faces_raw)
    if geo.geom_type == "Polygon":
        faces = [geo]
    elif geo.geom_type == "MultiPolygon":
        faces = list(geo.geoms)
    else:
        faces = [g for g in getattr(geo, "geoms", []) if g.geom_type == "Polygon"]

    out = ezdxf.new("R2010")
    out.header["$INSUNITS"] = 4          # 毫米
    msp = out.modelspace()
    kept = 0
    for face in faces:
        if face.area < MIN_AREA:
            continue
        msp.add_lwpolyline(list(face.exterior.coords), close=True, dxfattribs={"layer": "0"})
        for ring in face.interiors:
            msp.add_lwpolyline(list(ring.coords), close=True, dxfattribs={"layer": "0"})
        kept += 1

    out.saveas(dst)
    return kept


def repair_missing(cfg: Config, jobs: Iterable[Dict]) -> List[Dict]:
    """对缺输出的 DXF 做轮廓重构，返回可直接送进修复脚本的任务。"""
    fixed: List[Dict] = []
    for job in jobs:
        if os.path.exists(job["out"]):
            continue
        tag = hashlib.md5(job["dxf"].encode("utf-8")).hexdigest()[:8]
        cleaned = os.path.join(cfg.clean_dir, tag + ".dxf")
        try:
            kept = clean_to_file(job["dxf"], cleaned)
        except Exception as exc:
            print("  重构失败 %s: %s" % (job["rel"], exc))
            continue
        if not kept:
            print("  无可成面轮廓 %s" % job["rel"])
            continue
        fixed.append({"dxf": cleaned, "thickness": job["thickness"], "out": job["out"], "rel": job["rel"]})
        print("  已重构 %s -> %d 个轮廓" % (job["rel"], kept))
    return fixed
