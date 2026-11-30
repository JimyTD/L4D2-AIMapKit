"""Convex geometry water-column and H1 touch checks, never AABB/average-volume coverage.

Finite convex BSP brush halfspaces and polygon prisms (holes subtracted) are supported.
Water subtracts each convex contents volume from every declared prism. Any remaining
3D cell above numerical error is a missing water segment, not a volume-mean score.
H1 projects a height-clipped convex body, equivalent to its real vertical span touching
hi_z > ground+4u and lo_z <= ground+36u. It does not require filling that band.
"""
from __future__ import annotations

import math
import numpy as np
from shapely.geometry import MultiPoint, Polygon
from shapely.ops import unary_union

import vmap

WATER = 0x20
ERROR_U = .001
MAX_CELLS = 4096


class UnsupportedGeometry(ValueError):
    pass


def valid_water(value):
    return isinstance(value, dict) and all(isinstance(value.get(k), (int, float)) and not isinstance(value.get(k), bool)
        and math.isfinite(value[k]) for k in ("bottom_m", "surface_m")) and value["bottom_m"] < value["surface_m"]


def cell(planes):
    from scipy.spatial import ConvexHull, QhullError
    P = np.array(planes, float)
    if not np.isfinite(P).all() or len(P) > 64:
        raise UnsupportedGeometry("非有限平面或凸体平面超过 64")
    V = vmap.plane_vertices(P)
    if len(V) < 4:
        return None
    try:
        hull = ConvexHull(V)
    except QhullError:
        return None
    if min(V.max(0) - V.min(0)) <= ERROR_U:
        return None
    eq = hull.equations
    P = np.unique(np.round(np.c_[eq[:, :3], -eq[:, 3]], 9), axis=0)
    return vmap.Solid(P, V.min(0), V.max(0), WATER, {}, V)


def subtract(a, b):
    """Disjoint convex pieces of a outside b; each split is a true plane clip."""
    if (a.hi < b.lo - ERROR_U).any() or (b.hi < a.lo - ERROR_U).any():
        return [a]
    inside, out = a, []
    for plane in b.planes:
        if inside is None:
            break
        V = inside.vertices()
        signed = V @ plane[:3] - plane[3]
        if signed.max() <= ERROR_U:
            continue
        if signed.min() >= -ERROR_U:
            out.append(inside)
            inside = None
            break
        outside = cell(np.vstack([inside.planes, -plane]))
        if outside:
            out.append(outside)
        inside = cell(np.vstack([inside.planes, plane]))
    return out


def column_prisms(poly, bottom, surface):
    if poly.geom_type not in ("Polygon", "MultiPolygon") or not poly.is_valid or poly.is_empty or not np.isfinite([bottom, surface]).all():
        raise UnsupportedGeometry("水柱分区几何无效")
    import shapely
    from shapely.errors import GEOSException
    if not hasattr(shapely, "constrained_delaunay_triangles"):
        raise UnsupportedGeometry("当前 Shapely 不支持约束三角化（需 2.1+ 与 GEOS 3.10+）")
    try:
        triangles = list(shapely.constrained_delaunay_triangles(poly).geoms)
    except (GEOSException, shapely.errors.UnsupportedGEOSVersionError) as exc:
        raise UnsupportedGeometry(f"约束三角化不支持：{exc}") from exc
    cover = unary_union(triangles)
    if poly.symmetric_difference(cover).area > ERROR_U ** 2:
        raise UnsupportedGeometry("约束三角化无法完整覆盖分区")
    if len(triangles) > MAX_CELLS:
        raise UnsupportedGeometry("水柱剖分超过 4096 个单元")
    out = []
    for t in triangles:
        xy = np.array(t.exterior.coords)[:3]
        V = np.vstack([np.c_[xy, np.full(3, bottom)], np.c_[xy, np.full(3, surface)]])
        from scipy.spatial import ConvexHull
        eq = ConvexHull(V).equations
        s = cell(np.c_[eq[:, :3], -eq[:, 3]])
        if s:
            out.append(s)
    if not out:
        raise UnsupportedGeometry("无可核验的非零水柱")
    return out


def missing_column(poly, bottom, surface, waters):
    remain = column_prisms(poly, bottom, surface)
    for water in waters:
        # The water shape itself must be a finite, reconstructible convex volume.
        b = cell(water.planes)
        if b is None:
            raise UnsupportedGeometry("水 contents 凸体没有可用真实体积")
        remain = [piece for a in remain for piece in subtract(a, b)]
        if len(remain) > MAX_CELLS:
            raise UnsupportedGeometry("凸体差集超过 4096 个单元")
        if not remain:
            break
    return remain


def touch_projection(shape, ground):
    # These extra planes constrain the real body, instead of combining its entire
    # XY projection with global z bounds. Strict hi_z uses the declared error.
    P = np.vstack([shape.planes, [0, 0, -1, -(ground + 4 + ERROR_U)], [0, 0, 1, ground + 36]])
    V = vmap.plane_vertices(P)
    if not len(V) or not np.isfinite(V).all():
        return Polygon()
    return MultiPoint(V[:, :2]).convex_hull


def ground_poly(polys, design):
    U = 1 / .0254
    def ring(points):
        return [((x - design.ox) * U, (y - design.oy) * U) for x, y in points]
    return unary_union([Polygon(ring(p["shell"]), [ring(h) for h in p.get("holes", [])]) if isinstance(p, dict)
                        else Polygon(ring(p)) for p in polys])


def check(c, md, design):
    rep = c.rep
    types = {g["id"]: g for g in c.dec("ground_types")}
    # Unfiltered raw brush inventory includes non-solid WATER and triggers.
    world, entities = md._brush_lists()
    waters, unsupported = [], []
    for i, (e, br) in enumerate([(md.bsp.ents.spawn, b) for b in world] + entities):
        if not int(br.contents.value) & WATER:
            continue
        if e is not md.bsp.ents.spawn:
            unsupported.append(f"water brush:{i} 的运行实体 contents 未覆盖")
            continue
        shape = md._brush_solid(br, {"kind": "water", "index": i})
        if shape is None:
            unsupported.append(f"water brush:{i} 无法解析")
        else:
            waters.append(shape)
    declared, claims = 0, 0
    for aid, area in design.areas.items():
        for g in area["data"].get("ground", []):
            typ = types.get(g.get("surface"), {})
            key = f"{aid}/ground/-/{g['id']}"
            value = g.get("water")
            requires = (typ.get("requires_water") is True or typ.get("water") is True or
                        typ.get("contents") == "water" or g.get("requires_water") is True)
            claims += int(requires)
            if value is None:
                if requires:
                    rep.uncovered("H2", key, "设计声称真实水但缺静态验收输入 water.bottom_m/surface_m")
                continue
            declared += 1
            rep.object_checked("H2", key)
            if not valid_water(value):
                rep.add("H2", f"{key} water 声明无效", "绝对米值必须有限且 bottom_m < surface_m。", "修正声明，不重解释 elev_m。", key=key)
                continue
            if unsupported:
                rep.uncovered("H2", key, "；".join(unsupported))
                continue
            try:
                poly = ground_poly(g["polys"], design)
                remain = missing_column(poly, value["bottom_m"] / .0254, value["surface_m"] / .0254, waters)
            except (UnsupportedGeometry, ValueError) as exc:
                rep.uncovered("H2", key, str(exc))
                continue
            if remain:
                piece = remain[0]
                p = piece.vertices().mean(0)
                rep.add("H2", f"{key} 声明水柱有真实 WATER contents 缺口", "外观水/SOLID/单层有水不能证明整段高度为水。",
                        "按既有声明补齐真实水体，不用平均体积或包围盒代证。", key=key, where=p,
                        extra={"missing_cells": len(remain), "gap_z": [float(piece.lo[2]), float(piece.hi[2])], "geometry_error_u": ERROR_U})
            rep.runtime("H3", key, "游水/减速/伤害/淹死待运行验证")
    if not declared and not claims:
        if waters or unsupported:
            rep.uncovered("H2", "BSP water", "已有 WATER contents 但未建立显式水柱验收声明；旧数据未声明/未覆盖")
        else:
            rep.inapplicable("H2", "完整地面输入无真实水要求且完整 BSP 刷体母表无 WATER contents")
            rep.inapplicable("H3", "无真实水静态声明；不声称移动倍率已实测")
