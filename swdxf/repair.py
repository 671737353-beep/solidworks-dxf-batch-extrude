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
from shapely.geometry import MultiLineString, Polygon
from shapely.ops import polygonize, unary_union

from .config import Config

SNAP = 3          # 端点吸附到 0.001 mm
MIN_AREA = 1.0    # 小于 1 mm^2 的面视为噪声

# 参考/标注图层：这些图层上的实体不参与轮廓提取。
# 注意：不能按线型（虚线/中心线）过滤——临时虚线图纸里 14 段轮廓本身就是虚线，
# 按线型筛会把外轮廓切掉。
SKIP_LAYER_KEYWORDS = (
    "中心线", "虚线", "尺寸线", "剖面线", "隐藏", "标注", "参考", "构造",
    "center", "hidden", "construction", "dim", "hatch", "defpoints", "reference",
)
# 这些实体类型本身就是标注/辅助线，不参与成面。
SKIP_ENTITY_TYPES = {
    "TEXT", "MTEXT", "DIMENSION", "LEADER", "MLEADER", "RAY", "XLINE",
    "HATCH", "POINT", "SOLID", "ATTDEF", "ATTRIB", "MULTILEADER",
    "VIEWPORT", "IMAGE", "WIPEOUT",
}


def _is_reference(entity) -> bool:
    ln = (entity.dxf.layer or "").lower()
    if any(k in ln for k in SKIP_LAYER_KEYWORDS):
        return True
    return entity.dxftype() in SKIP_ENTITY_TYPES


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


def _ring_key(coords) -> Tuple:
    return tuple((round(x, 2), round(y, 2)) for x, y in coords)


def _face_key(face) -> Tuple:
    return (_ring_key(face.exterior.coords),
            tuple(sorted(_ring_key(r.coords) for r in face.interiors)))


def _dedupe(faces: Sequence) -> List:
    """同一块板被重复画很多遍时，会出现多个完全重合的面，先按坐标去重。"""
    best: Dict[Tuple, object] = {}
    for face in faces:
        key = _face_key(face)
        if key not in best or face.area > best[key].area:
            best[key] = face
    return list(best.values())


def _polygons(geo) -> List:
    if geo is None:
        return []
    if geo.geom_type == "Polygon":
        return [geo]
    return [g for g in getattr(geo, "geoms", []) if g.geom_type == "Polygon"]


def assemble(faces: Sequence):
    """把 polygonize 得到的面装配成最终实体。

    关键：孔是"被外轮廓包含的面"，必须做差集而不是并集。
    早期版本对所有面做 unary_union，等于把孔里的那个面又并回去，
    结果孔全被填平——板类零件最容易踩这个坑。
    偶数层 = 实体，奇数层 = 孔，再往里一层（孔中岛）又是实体。
    """
    faces = [f for f in faces if f.area >= MIN_AREA]
    if not faces:
        return None

    order = _dedupe(faces)
    # 判包含必须只看外环，否则"带孔的外轮廓"会把自己的孔排除在外，孔里那个面就被判成实体。
    # 父子关系对所有面两两做包含判定：包围面的外环必须比自身外环大（外框扣掉内孔后
    # 自身面积可能反而更小，所以比外环面积，不能比扣孔后的面面积），取最小包围面作父面。
    shells = [Polygon(face.exterior.coords) for face in order]
    ring_area = [s.area for s in shells]
    n = len(order)
    parent: List[int] = [-1] * n
    for i in range(n):
        point = order[i].representative_point()
        best = -1
        best_area = None
        for j in range(n):
            if j == i:
                continue
            if ring_area[j] > ring_area[i] and shells[j].contains(point):
                if best_area is None or ring_area[j] < best_area:
                    best, best_area = j, ring_area[j]
        parent[i] = best

    def depth(i: int) -> int:
        d = 0
        seen = set()
        while parent[i] != -1 and i not in seen:
            seen.add(i)
            i = parent[i]
            d += 1
        return d

    solids = [order[i] for i in range(n) if depth(i) % 2 == 0]
    holes = [order[i] for i in range(n) if depth(i) % 2 == 1]
    if not solids:
        return None

    geo = unary_union(solids)
    if holes:
        geo = geo.difference(unary_union(holes))
    return geo


def analyze(src: str) -> Dict:
    """读 DXF，返回装配后的实体、面积（mm²）、孔数与面数。

    multi=True 表示图纸里有多个互不相连的实体（例如另一个独立支架），
    这类不能自动重建，必须人工确认，避免把多体图纸修成单体。
    """
    doc = ezdxf.readfile(src)
    segs: List[Sequence[Tuple[float, float]]] = []
    skipped = 0
    for entity in doc.modelspace():
        if _is_reference(entity):
            skipped += 1
            continue
        _discretize(entity, segs)
    if not segs:
        return {"geo": None, "area_mm2": 0.0, "holes": 0, "faces": 0,
                "multi": False, "skipped": skipped}

    geo = assemble(list(polygonize(unary_union(MultiLineString(segs)))))
    polys = _polygons(geo)
    return {
        "geo": geo,
        "area_mm2": sum(p.area for p in polys),
        "holes": sum(len(p.interiors) for p in polys),
        "faces": len(polys),
        "multi": len(polys) > 1,
        "skipped": skipped,
    }


def clean_to_file(src: str, dst: str) -> int:
    """把 src 的线网重构成闭合轮廓写入 dst，返回写入的面数（含孔）。"""
    info = analyze(src)
    geo = info["geo"]
    if geo is None:
        return 0

    out = ezdxf.new("R2010")
    out.header["$INSUNITS"] = 4          # 毫米
    msp = out.modelspace()
    kept = 0
    for face in _polygons(geo):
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
    return prepare(cfg, [j for j in jobs if not os.path.exists(j["out"])])


def prepare(cfg: Config, jobs: Iterable[Dict], tol: float = 0.002) -> List[Dict]:
    """重构轮廓，并做 DXF 回传校验。

    回传校验比较"原图"与"清洗后"的面积与孔数：两者必须完全一致，
    否则说明重构把孔填了或把外轮廓吃掉了，这样的轮廓坚决不能送去建模。
    输出先写到 `<原名>.fix.SLDPRT`，Python 侧校验体积通过后才替换正式件。
    """
    fixed: List[Dict] = []
    for job in jobs:
        tag = hashlib.md5(job["dxf"].encode("utf-8")).hexdigest()[:8]
        cleaned = os.path.join(cfg.clean_dir, tag + ".dxf")
        try:
            before = analyze(job["dxf"])
            kept = clean_to_file(job["dxf"], cleaned)
            after = analyze(cleaned)
        except Exception as exc:
            print("  重构失败 %s: %s" % (job["rel"], exc))
            continue

        if before["geo"] is None:
            print("  无闭合轮廓 %s" % job["rel"])
            continue
        if before["multi"]:
            print("  多实体（%d 个互不相连的面），需人工确认，跳过自动修复: %s"
                  % (before["faces"], job["rel"]))
            continue
        if not kept or after["geo"] is None:
            print("  无可成面轮廓 %s" % job["rel"])
            continue

        area_diff = abs(after["area_mm2"] - before["area_mm2"])
        ok_area = area_diff <= max(1.0, before["area_mm2"] * tol)
        if not ok_area or after["holes"] != before["holes"]:
            print("  回传校验不通过 %s：原图 孔=%d 面积=%.2f → 清洗后 孔=%d 面积=%.2f"
                  % (job["rel"], before["holes"], before["area_mm2"],
                     after["holes"], after["area_mm2"]))
            continue

        print("  已重构 %s -> %d 个轮廓，孔=%d，面积=%.2f mm²（与原图一致）"
              % (job["rel"], kept, before["holes"], before["area_mm2"]))
        fixed.append({
            "dxf": cleaned,
            "thickness": job["thickness"],
            "out": job["out"] + ".fix.SLDPRT",
            "final": job["out"],
            "rel": job["rel"],
            "expect_m3": before["area_mm2"] * job["thickness"] / 1e9,
            "holes": before["holes"],
        })
    return fixed
