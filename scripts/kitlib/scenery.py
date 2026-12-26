"""场地外围与远景（第三件）：设计写账、Kit 对账、人看扇区表。

问题不是“视野没挡住”，是**这里有什么没人写**。允许设计写“这里本来就开阔”，但必须写明是哪个方位、
为什么开阔、有照片，而且开阔有总量上限。看得见的大件必须有出处；生成线可以额外摆矿泉水瓶那样的小饰物，
但不许用墙、横幅、箱子去“挡住”本来该有内容的地方。

分级只用于控制做法和面数，不是“远处可以不建”：`play`（路线穿过 / 可进入 / 地标）、`near`、`mid`、`far`、`sky`。
可进入的楼内部永远按 `play` 算，不受距离影响。

本模块两部分：
- 设计侧（`check_area` / `check_level` / `audit`）：纯 JSON，`kit detail area`、`kit spec`、`kit scene audit` 调。
- 地图侧（`check`）：只读 BSP，`kit verify` 的 scenery_* 组调；判定全部是“设计写了没有、地图里在不在”，
  不判断“像不像”。
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.prepared import prep

TIERS = ("play", "near", "mid", "far", "sky")
# 边界必须是“能撑住视线的东西”。纯 wall 不在里面：墙挡出来的只是空。
BOUNDARY_KINDS = ("building_row", "tree_line", "terrain", "fence")
SURFACES = ("paved", "planting", "bare", "water")
DETAILS = ("grass", "leaves", "gravel", "cracks", "litter")
PLACES = ("main", "skybox")
GRADE_TIER = {"可进入": "play", "外立面": "near", "远景": "far", "省略": "sky"}

# 地面类型是项目自己的词表（ground_types 的 id）。这里只把词映射到四种语义，判断才通用。
_WORDS = (("water", "water"), ("pond", "water"), ("lake", "water"), ("river", "water"), ("canal", "water"),
          ("grass", "planting"), ("plant", "planting"), ("lawn", "planting"), ("green", "planting"),
          ("forest", "planting"), ("tree", "planting"), ("bush", "planting"),
          ("dirt", "bare"), ("bare", "bare"), ("sand", "bare"), ("soil", "bare"), ("mud", "bare"), ("gravel", "bare"),
          ("road", "paved"), ("paved", "paved"), ("asphalt", "paved"), ("concrete", "paved"),
          ("sidewalk", "paved"), ("pavement", "paved"), ("parking", "paved"), ("plaza", "paved"), ("tile", "paved"))
SOILISH = ("soil", "dirt", "sand", "mud")
GREENERY = ("grass", "plant", "leaf", "leaves", "lawn", "foliage", "green")


def soilish(material):
    """材质名是不是“黄泥/裸土”。混合材质（blendgrassdirt 这类）里带草的算种植，不算裸土。"""
    n = str(material or "").lower()
    return any(w in n for w in SOILISH) and not any(w in n for w in GREENERY)


def canon_surface(name):
    """项目地面类型 id -> paved / planting / bare / water。认不出来按 bare（最便宜，也最容易暴露“没写”）。"""
    n = str(name or "").lower()
    for w, s in _WORDS:
        if w in n:
            return s
    return "bare"


# ---------------------------------------------------------------- 标准值

_TEMPLATE = None


def _template():
    global _TEMPLATE
    if _TEMPLATE is None:
        from project import KIT, rd
        _TEMPLATE = {i["id"]: i for i in rd(KIT / "assets" / "decisions-template.json")["items"]}
    return _TEMPLATE


def val(dec, key):
    """一条标准值：项目写了用项目的，没写用 Kit 模板起始值（与 kit verify 的 Ctx.dec 同一口径）。

    新加的条目在老项目里还没人填，不能让 `kit detail area` 因为缺一项就抛异常；缺到连起始值都没有才是错。"""
    from project import KitError
    if callable(dec):
        try:
            got = dec(key)
            if got is not None:
                return got
        except (KeyError, KitError):
            pass
    if isinstance(dec, dict) and dec.get(key) is not None:
        return dec[key]
    it = _template().get(key) or {}
    if it.get("start") is not None:
        return it["start"]
    raise KeyError(f"待决定列表里没有 {key}，Kit 模板也没有起始值")


def vocab(dec):
    """scenery_types：type -> {"min_h_m", "min_area_m2", "tiers", "photo"}。"""
    v = val(dec, "scenery_types")
    return v if isinstance(v, dict) else {}


def floor_of(dec, kind):
    v = vocab(dec).get(kind) or {}
    try:
        return (float(v.get("min_h_m") or val(dec, "scene_object_floor_h_m")),
                float(v.get("min_area_m2") or val(dec, "scene_object_floor_m2")))
    except (TypeError, ValueError):
        # 项目把这两条写成非数字（手写 decisions.json 的常见笔误）：按起始值算，别让整条流程崩。
        from project import KIT, rd
        t = {i["id"]: i for i in rd(KIT / "assets" / "decisions-template.json")["items"]}
        return (float(t["scene_object_floor_h_m"]["start"]), float(t["scene_object_floor_m2"]["start"]))


def tier_ok(dec, kind, tier):
    t = (vocab(dec).get(kind) or {}).get("tiers")
    return not t or tier in t


def photo_required(dec, kind):
    return bool((vocab(dec).get(kind) or {}).get("photo"))


def poly_of(entry):
    """scenery / ground 的占地：`poly` 直接给，`line`+`width_m` 缓冲，`at`+`size_m` 一个方框。"""
    if entry.get("poly"):
        return valid_poly(Polygon(entry["poly"])).buffer(0.01)
    if entry.get("line"):
        w = float(entry.get("width_m") or 1.0)
        return LineString(entry["line"]).buffer(w / 2, cap_style=2)
    if entry.get("at"):
        sz = entry.get("size_m") or [1, 1]
        w, d = (list(sz) + [1, 1])[:2]
        x, y = entry["at"]
        return Polygon([[x - w / 2, y - d / 2], [x + w / 2, y - d / 2], [x + w / 2, y + d / 2], [x - w / 2, y + d / 2]])
    return None


def valid_poly(p):
    """自相交多边形不静默修：shapely 的 buffer(0) 会把蝴蝶结算成一半面积，`area` 直接是 0。
    修完面积对不上原来的就是坏数据，返回空，让检查报“没有占地”。"""
    if p.is_valid:
        return p
    from shapely.validation import make_valid
    fixed = make_valid(p)
    polys = [g for g in getattr(fixed, "geoms", [fixed]) if g.geom_type in ("Polygon", "MultiPolygon")]
    return unary_union(polys) if polys else Polygon()


def poly_problem(ring):
    """设计里写的多边形有没有毛病：点不够、自相交。返回中文原因，没毛病返回 ''。"""
    try:
        if not ring or len(ring) < 3:
            return "点不够 3 个"
        p = Polygon(ring)
    except (TypeError, ValueError):
        return "坐标写法不对"
    if not p.is_valid:
        from shapely.validation import explain_validity
        return "多边形自相交或重复点：" + explain_validity(p)
    if p.area <= 0:
        return "面积为 0"
    return ""


def scenery_polys(entry):
    """一条 scenery 展开成 [(poly, count)]。`line/poly + count` 的组格式不要求逐棵写。"""
    if entry.get("sector"):
        sec = entry["sector"]
        az, d = math.radians(float(sec["az_deg"])), float(sec["dist_m"])
        x, y = sec.get("from") or (0.0, 0.0)
        r = max(1.0, float(entry.get("width_m") or 1.0)) / 2
        return [(Point(x + d * math.cos(az), y + d * math.sin(az)).buffer(r), 1)]
    p = poly_of(entry)
    return [] if p is None or p.is_empty else [(p, int(entry.get("count") or 1))]


def height_of(entry):
    sz = entry.get("size_m") or []
    return float((sz[2] if len(sz) > 2 else 0) or entry.get("height_m") or 0)


def tier_for(dist_m, bands):
    """到主路线的距离 → 档位：≤ 第二段（默认 60 m）near，≤ 最后一段（默认 150 m）mid，再远 far。
    第一段（默认 25 m）是 play 的距离：play 只给路线穿过、可进入、地标，不由距离推出。"""
    return "near" if dist_m <= bands[1] else ("mid" if dist_m <= bands[-1] else "far")


def angle_deg(width_m, distance_m):
    return math.degrees(2 * math.atan2(max(width_m, 0.01) / 2, max(distance_m, 0.5)))


def sector_list(rows, dec):
    """把 {from_deg,to_deg} 的清单换成闭区间；跨 0° 按 +360 展开。

    这里**不**加照片容差：容差只用于判“照片是不是对着这个扇区”，不能用来把扇区撑宽。
    一撑宽，十几条 3° 的声明就能首尾相接盖满 360°，虚空全部合法化。"""
    out = []
    for s in rows or []:
        try:
            f, t = float(s["from_deg"]) % 360, float(s["to_deg"]) % 360
        except (KeyError, TypeError, ValueError):
            continue
        if t <= f:
            t += 360
        out.append((f, t, s))
    return out


def span_union_deg(rows):
    """若干 {from_deg,to_deg} 的**并集**占多少度（不是简单相加：重叠、首尾相接的都只算一次）。"""
    iv = []
    for s in rows or []:
        try:
            f, t = float(s["from_deg"]) % 360, float(s["to_deg"]) % 360
        except (KeyError, TypeError, ValueError):
            continue
        if t <= f:
            t += 360
        if t > 360:            # 跨 0° 的那一段拆成两截，并集才算得对
            iv += [(0.0, t - 360), (f, 360.0)]
        else:
            iv.append((f, t))
    if not iv:
        return 0.0
    iv.sort()
    total, cf, ct = 0.0, *iv[0]
    for f, t in iv[1:]:
        if f > ct:
            total += ct - cf
            cf, ct = f, t
        else:
            ct = max(ct, t)
    return total + (ct - cf)


def in_sectors(az, secs):
    a = az % 360
    return any(f <= a <= t or f <= a + 360 <= t for f, t, _ in secs)


def _photo_ok(srcs, ph, tol, need=None):
    import ident
    if not isinstance(ph, dict):
        return False, "缺 photo"
    if not ident.is_look_source(srcs, ph.get("ref")):
        return False, f"照片 {ph.get('ref')} 不在资料库里或用途不含 look"
    for k, lo, hi in (("bearing_deg", 0, 360), ("fov_deg", 5, 180)):
        v = ph.get(k)
        if not isinstance(v, (int, float)) or not lo <= v <= hi:
            return False, f"photo.{k} 缺失或越界"
    if need is not None:
        gap = abs((float(ph["bearing_deg"]) - need + 180) % 360 - 180)
        if gap > float(ph["fov_deg"]) / 2 + tol:
            return False, f"照片方位 {float(ph['bearing_deg']):g}° 离这个扇区 {need:g}° 超过视场加容差"
    return True, ""


# ---------------------------------------------------------------- 设计侧：开放区

def check_area(ok, spec, dec, srcs, route):
    """一开放区的场地账。D3 写、`kit detail area` 查；缺一项就 FAIL，不给“生成线看着补”留口子。"""
    srcs = srcs or {}
    tol = float(val(dec, "scene_vista_photo_tol_deg"))
    kinds = vocab(dec)
    area = Polygon(spec["area"])

    ext = spec.get("visible_extent")
    ok("场地账", "写了 visible_extent（场地要建到多大）", ext is not None, "多边形，或从最外圈登记对象外扩的米数")
    if isinstance(ext, dict):
        ext = ext.get("poly") or ext.get("m")
    if isinstance(ext, list) and len(ext) >= 3:
        bad = poly_problem(ext)
        ok("场地账", "visible_extent 多边形不自相交", not bad, bad)
        try:
            poly = Polygon(ext)
            inside = poly.is_valid and poly.buffer(0.001).contains(area)
            ok("场地账", "visible_extent 多边形有效且包含可玩范围", inside, f"{poly.area:.0f} m²")
        except ValueError:
            ok("场地账", "visible_extent 多边形有效", False, str(ext)[:60])
    elif isinstance(ext, (int, float)):
        ok("场地账", f"visible_extent 不小于 {val(dec, 'scene_extent_min_m')} m", ext >= float(val(dec, "scene_extent_min_m")),
           "太小时往外的每个方向都在天空盒边上看虚空；要么写大，要么用 boundary_kind 连续遮住")
    elif ext is not None:
        ok("场地账", "visible_extent 是多边形或米数", False, type(ext).__name__)

    vista = spec.get("vista_sectors")
    ok("场地账", "vista_sectors 是数组（没有就写 []）", isinstance(vista, list), type(vista).__name__)
    vista = vista if isinstance(vista, list) else []
    cap_n = int(val(dec, "scene_vista_max_count"))
    ok("场地账", f"开阔声明不超过 {cap_n} 块（挑几块真的开阔的写，不是把整圈拆成小片）", len(vista) <= cap_n,
       f"{len(vista)} 块")
    for i, s in enumerate(vista):
        f, t = s.get("from_deg"), s.get("to_deg")
        span = ((float(t) - float(f)) % 360) if isinstance(f, (int, float)) and isinstance(t, (int, float)) else 0
        sid = s.get("id", i)
        ok("场地账", f"开阔声明 {sid} 有跨度和 why", span > 0 and bool(str(s.get("why") or "").strip()), f"{span:g}°")
        ok("场地账", f"开阔声明 {sid} 不超过单块上限 {val(dec, 'scene_vista_sector_max_deg')}°",
           span <= float(val(dec, "scene_vista_sector_max_deg")), f"{span:g}°")
        gd, why = _photo_ok(srcs, s.get("photo"), tol, ((float(f) + span / 2) % 360) if span else None)
        ok("场地账", f"开阔声明 {sid} 的照片能用（资料库里、写了方位和视场、对着这个扇区）", gd, why)
    # 用并集算：重叠、首尾相接只算一次。相加会被“拆成十几块小块、互相覆盖”骗过去。
    total = span_union_deg(vista)
    ok("场地账", f"开阔声明合计不超过 {float(val(dec, 'scene_vista_share_max')):.0%} 的方位（重叠只算一次）",
       total <= 360 * float(val(dec, "scene_vista_share_max")), f"{total:.0f}° / 360°")
    sep = float(val(dec, "scene_vista_min_gap_deg"))
    gap = 360.0 - total if vista else 0.0
    ok("场地账", f"开阔声明之外至少留 {sep:g}° 不是开阔地（整圈都声明敞开等于没有边界）",
       not vista or gap >= sep, f"非开阔方位 {gap:.0f}°")
    # 同一张照片反复用在相隔很远的方位，等于没有照片（相邻两块共用一张全景可以）
    refs = {}
    for i, s in enumerate(vista):
        r = (s.get("photo") or {}).get("ref")
        if r:
            refs.setdefault(r, []).append(i)
    far_dup = {}
    for r, ids in refs.items():
        for a_i in range(len(ids)):
            for b_i in range(a_i + 1, len(ids)):
                sa, sb = vista[ids[a_i]], vista[ids[b_i]]
                try:
                    mid_a = (float(sa["from_deg"]) + ((float(sa["to_deg"]) - float(sa["from_deg"])) % 360) / 2) % 360
                    mid_b = (float(sb["from_deg"]) + ((float(sb["to_deg"]) - float(sb["from_deg"])) % 360) / 2) % 360
                except (KeyError, TypeError, ValueError):
                    continue   # 缺 from_deg/to_deg 的扇区由上面那条“有跨度和 why”报，这里不重复抛异常
                if abs((mid_a - mid_b + 180) % 360 - 180) > 90:
                    far_dup.setdefault(r, []).append((sa.get("id"), sb.get("id")))
    ok("场地账", "同一张照片不能给相隔 90° 以上的两块开阔声明用", not far_dup,
       "；".join(f"{r}：{a}/{b}" for r, v in far_dup.items() for a, b in v[:2]))

    for sc in spec.get("scenery") or []:
        sid, kind = sc.get("id"), sc.get("type")
        ok("场地账", f"景物 {sid} 有 id 且 type 在闭集里（{_hint(kinds)}）", bool(sid) and kind in kinds, f"{sid}/{kind}")
        tier = sc.get("tier")
        ok("场地账", f"景物 {sid} 的 tier 合法（{'/'.join(TIERS)}）", tier in TIERS, str(tier))
        if kind in kinds:
            ok("场地账", f"景物 {sid}（{kind}）的 tier 在该类型的允许范围里", tier_ok(dec, kind, tier), str(tier))
        p = poly_of(sc) if not sc.get("sector") else None
        if sc.get("poly"):
            bad = poly_problem(sc["poly"])
            ok("场地账", f"景物 {sid} 的 poly 不自相交", not bad, bad)
        ok("场地账", f"景物 {sid} 有位置（at / line / poly / sector）", bool(sc.get("sector")) or (p is not None and not p.is_empty), "")
        ok("场地账", f"景物 {sid} 写了尺寸、材质、颜色",
           bool(sc.get("size_m") or sc.get("width_m") or sc.get("line") or sc.get("poly"))
           and bool(str(sc.get("material") or "").strip()) and bool(str(sc.get("color") or "").strip()), "")
        if p is not None and not p.is_empty and kind in kinds:
            h_min, a_min = floor_of(dec, kind)
            h = height_of(sc)
            ok("场地账", f"景物 {sid}（{kind}）够大：高 ≥ {h_min:g} m、占地 ≥ {a_min:g} m²", h >= h_min and p.area >= a_min,
               f"{h:.1f} m / {p.area:.1f} m²")
        ok("场地账", f"景物 {sid} 写了 src", bool(sc.get("src")), "")
        if photo_required(dec, kind):
            ok("场地账", f"景物 {sid}（{kind}）写了照片（这种类型只靠文字认不出来）", bool(sc.get("refs") or sc.get("photo")), "")
        bk = sc.get("boundary_kind")
        ok("场地账", f"景物 {sid} 的 boundary_kind 在允许集合里（{'、'.join(BOUNDARY_KINDS)}）", bk is None or bk in BOUNDARY_KINDS, str(bk))
        if bk is not None and bk != "fence" and kind in ("sign", "clutter", "fence"):
            # 一条 60 m 的横幅挂上 boundary_kind: tree_line，就等于拿“牌子”冒充树带：
            # 挡住的还是空，只是账面上有了一个能撑住视线的名字。
            ok("场地账", f"景物 {sid}（{kind}）不能拿 boundary_kind: {bk} 冒充边界",
               False, "牌子、杂物、栅栏不撑视线；树带、楼列、地形要用对应的 type 真的建出来")
        if tier == "sky":
            ok("场地账", f"景物 {sid} 是 sky 档：要写它在天空盒里的位置（sector 或 at）", bool(sc.get("sector") or sc.get("at")), "")

    for g in spec.get("ground") or []:
        gid = g.get("id")
        for poly in g.get("polys") or []:
            ring = poly.get("shell") if isinstance(poly, dict) else poly
            bad = poly_problem(ring)
            ok("场地账", f"地面 {gid} 的多边形不自相交", not bad, bad)
        ok("场地账", f"地面 {gid} 写了 material（顶面实际要用它，不是只写类型）", bool(str(g.get("material") or "").strip()), str(g.get("material")))
        c = canon_surface(g.get("surface"))
        if c in ("planting", "bare"):
            dt = g.get("detail") or {}
            ok("场地账", f"地面 {gid}（{g.get('surface')} → {c}）写了 detail 种类和密度",
               dt.get("kind") in DETAILS and isinstance(dt.get("density"), (int, float)) and dt.get("density") > 0,
               json.dumps(dt, ensure_ascii=False))
        if c == "planting":
            ok("场地账", f"地面 {gid} 是种植区：不许拿黄泥/裸土当种植材质",
               not soilish(g.get("material")), str(g.get("material")))
            ok("场地账", f"地面 {gid} 是种植区：写了种草/树/绿篱（不然抬高的土台就是空的）",
               any(s.get("type") in ("tree", "tree_line", "hedge") for s in spec.get("scenery") or []), "")
        if c == "paved":
            long_side = _long_side(_ground_polys(g))
            if long_side > float(val(dec, "scene_paved_empty_run_m")):
                ok("场地账", f"地面 {gid} 是一整片铺装（{long_side:.0f} m）：写了标线或车位（markings）",
                   bool(spec.get("markings")), "空沥青在原版里靠标线、路缘、停车和贴花撑住")

    for s in spec.get("boundary") or []:
        if s.get("kind") in ("barrier", "exit"):
            ok("场地账", f"边界段 {s.get('id')} 写了 boundary_kind（外面是什么撑住视线，纯 wall 不算）",
               s.get("boundary_kind") in BOUNDARY_KINDS, str(s.get("boundary_kind")))

    views = spec.get("views")
    ok("场地账", "views 是数组（每个开放区至少一个视点：这里应该看到什么）", isinstance(views, list) and len(views) >= 1,
       f"{len(views or [])} 个")
    for v in views or []:
        vid = v.get("id")
        ok("场地账", f"视点 {vid} 有位置、朝向和 fov 60–100",
           bool(v.get("at")) and isinstance(v.get("fov_deg"), (int, float)) and 60 <= v["fov_deg"] <= 100,
           str(v.get("fov_deg")))
        sees = v.get("sees") or []
        ok("场地账", f"视点 {vid} 的 sees 不少于 {val(dec, 'scene_view_sees_min')} 件",
           len(sees) >= int(val(dec, "scene_view_sees_min")), f"{len(sees)} 件")
        names = {str(x).split(":", 1)[0] for x in sees}
        ok("场地账", f"视点 {vid} 的 sees 至少来自 {val(dec, 'scene_view_types_min')} 种",
           len(names) >= int(val(dec, "scene_view_types_min")), "、".join(sorted(names)) or "无")
        for x in sees:
            ok("场地账", f"视点 {vid} 的 {x} 在登记表里", _ref_exists(spec, x), x)


def _hint(kinds):
    return "、".join(sorted(kinds)) or "standards/decisions.json 的 scenery_types 还没写"


def _ground_polys(g):
    out = []
    for p in g.get("polys") or []:
        ring = p.get("shell") if isinstance(p, dict) else p
        try:
            if ring and len(ring) >= 3:
                out.append(valid_poly(Polygon(ring, p.get("holes", []) if isinstance(p, dict) else [])))
        except ValueError:
            continue
    return out


def ground_polys(g):
    return unary_union(_ground_polys(g)) if g.get("polys") else Polygon()


def _long_side(geom):
    if isinstance(geom, (list, tuple)):
        geom = unary_union([g for g in geom if g is not None and not g.is_empty])
    if geom is None or geom.is_empty:
        return 0.0
    r = geom.minimum_rotated_rectangle
    # 退化多边形（所有点共线）的最小旋转矩形是一条线，没有 exterior：按长度算，别抛异常。
    if r.geom_type != "Polygon":
        return float(getattr(r, "length", 0.0))
    pts = list(r.exterior.coords)
    return max(math.dist(pts[0], pts[1]), math.dist(pts[1], pts[2]))


def _ref_exists(spec, ref):
    kind, _, name = str(ref).partition(":")
    if kind == "structure":
        return any(g.get("outline") == name or g.get("id") == name for g in spec.get("structures") or [])
    if kind == "ground":
        return any(g.get("id") == name for g in spec.get("ground") or [])
    if kind == "scenery":
        if any(g.get("id") == name for g in spec.get("scenery") or []):
            return True
        # KIT-U44: allow views[].sees to reference scenery registered in sibling areas of the same level,
        # preventing forced cross-area copy-paste that causes N8 duplicate-geometry failures.
        lv = spec.get("level")
        if lv is not None:
            try:
                from project import level_dir, rd
                adir = level_dir(int(lv)) / "areas"
                if adir.is_dir():
                    cur_id = spec.get("id")
                    for ap in sorted(adir.glob("*.json")):
                        if ap.name.endswith((".build.json", ".check.json")):
                            continue
                        ad = rd(ap)
                        if isinstance(ad, dict) and ad.get("id") != cur_id:
                            if any(isinstance(g, dict) and g.get("id") == name for g in (ad.get("scenery") or [])):
                                return True
            except Exception:
                pass
        return False
    return False


# ---------------------------------------------------------------- 设计侧：整关

def check_level(ok, spec, dec):
    """整关的场地账。`kit spec` 调：远景楼必须有 place/facade/color，外立面要有立面，分级和距离对得上。"""
    route_pts = []
    for a in spec.get("areas") or []:
        for p in (a["data"].get("route") or {}).get("main") or []:
            route_pts.append(Point(p))
    if len(route_pts) < 2:
        ok("场地账", "整关有室外路线（没有就按纯室内关处理）", True, "纯室内")
        return
    route = LineString([(p.x, p.y) for p in route_pts])
    for st in spec.get("structures") or []:
        d = st["data"]
        grade = d.get("grade") or st.get("grade")
        if grade == "远景":
            ok("场地账", f"远景楼 {st['id']} 写了 place（main/skybox）", d.get("place") in PLACES, str(d.get("place")))
        if grade == "远景":
            # 远景楼不建内部，只有立面：G7 按 facade + color 建立面，缺了就只能是灰块。
            ok("场地账", f"远景楼 {st['id']} 写了 facade（远处按它建立面，不是一块灰板）", bool(d.get("facade")), str(d.get("facade")))
            ok("场地账", f"远景楼 {st['id']} 写了 color（远处只靠立面贴图和颜色）", bool(d.get("color")), str(d.get("color")))
        elif grade == "外立面":
            fac = d.get("facade") or (d.get("shell") or {}).get("facades")
            ok("场地账", f"楼 {st['id']}（{grade}）写了立面（facade 或 shell.facades）", bool(fac), "")
    for a in spec.get("areas") or []:
        data = a["data"]
        for sc in data.get("scenery") or []:
            p = poly_of(sc) if not sc.get("sector") else None
            tier = sc.get("tier")
            if p is None or p.is_empty or tier in ("play", "sky"):
                continue
            bands = [float(x) for x in val(dec, "scene_depth_bands_m")]
            dist = p.distance(route)
            want = tier_for(dist, bands)
            ok("场地账", f"景物 {sc.get('id')} 的 tier 和它到路线的距离对得上（{dist:.0f} m → {want}）", tier == want,
               f"写的是 {tier}" if tier != want else "")
    missing = [a["id"] for a in spec.get("areas") or [] if a["data"].get("visible_extent") is None]
    ok("场地账", "每个开放区都写了 visible_extent", not missing, "、".join(missing))


# ---------------------------------------------------------------- 扇区账表（A20）

def _building_footprint(st):
    return Polygon(st["footprint_m"], st.get("holes_m"))


def _viewpoints(spec, every):
    """视点：路线每 every 米、每个事件、每个可进入结构体、每个开放区形心。与 N3b 的 Kit 固定视点同一套算法。"""
    out = []
    for a in spec.get("areas") or []:
        data = a["data"]
        main = (data.get("route") or {}).get("main") or []
        line = LineString(main) if len(main) >= 2 else None
        if line is not None and line.length:
            n = max(1, int(line.length // every))
            for i in range(n + 1):
                p = line.interpolate(min(1.0, i / n), normalized=True)
                out.append((f"{a['id']}#{i}", (p.x, p.y)))
        if data.get("area"):
            c = Polygon(data["area"]).centroid
            out.append((f"{a['id']}~c", (c.x, c.y)))
        for o in data.get("objects") or []:
            if o.get("fires") and o.get("at"):
                out.append((f"{a['id']}/{o['id']}", tuple(o["at"])))
    for st in spec.get("structures") or []:
        if (st["data"].get("grade") or st.get("grade")) != "可进入":
            continue
        fp = st["data"].get("footprint_m")
        if fp:
            c = _building_footprint(st["data"]).centroid
            out.append((st["id"], (c.x, c.y)))
    return out


def _expect_rows(spec, at, sectors_n, dec):
    """一个视点切 N 个扇区：每行写这里按设计应该看到什么、角宽多大、距离多远、来源是哪条账。"""
    sec = 360.0 / sectors_n
    x, y = at
    rows = []
    for i in range(sectors_n):
        a0 = i * sec
        found, vista = [], []
        for a in spec.get("areas") or []:
            data = a["data"]
            for sc in data.get("scenery") or []:
                for p, _n in scenery_polys(sc):
                    if p.is_empty or p.distance(Point(x, y)) < 2.0:
                        continue
                    c = p.centroid
                    az = math.degrees(math.atan2(c.y - y, c.x - x)) % 360
                    d = max(p.distance(Point(x, y)), 0.5)
                    w = max(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1])
                    half = angle_deg(w, d) / 2
                    if a0 <= az < a0 + sec or abs(((az - (a0 + sec / 2) + 180) % 360) - 180) <= half:
                        found.append({"ref": f"scenery:{sc.get('id')}", "kind": sc.get("type"), "tier": sc.get("tier"),
                                      "deg": round(angle_deg(w, d), 1), "d_m": round(d, 1)})
            for st in data.get("structures") or []:
                if not st.get("footprint_m"):
                    continue
                p = _building_footprint(st)
                if p.distance(Point(x, y)) < 2.0:
                    continue  # 站在它门口：它自己就是脚下的东西，不算“这个方向看得到”
                az = math.degrees(math.atan2(p.centroid.y - y, p.centroid.x - x)) % 360
                d = max(p.distance(Point(x, y)), 0.5)
                w = max(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1])
                if a0 <= az < a0 + sec or abs(((az - (a0 + sec / 2) + 180) % 360) - 180) <= angle_deg(w, d) / 2:
                    found.append({"ref": f"structure:{st.get('outline') or st.get('name')}", "kind": "building",
                                  "tier": GRADE_TIER.get(st.get("grade"), "near"), "deg": round(angle_deg(w, d), 1), "d_m": round(d, 1)})
            for g in data.get("ground") or []:
                p = ground_polys(g)
                if p.is_empty or p.distance(Point(x, y)) > 3:
                    continue
                found.append({"ref": f"ground:{g.get('id')}", "kind": "ground", "tier": "play",
                              "deg": None, "d_m": 0.0, "surface": canon_surface(g.get("surface"))})
            for s in data.get("vista_sectors") or []:
                f, t = float(s["from_deg"]) % 360, float(s["to_deg"]) % 360
                mid = (f + ((t - f) % 360) / 2) % 360
                if a0 <= mid < a0 + sec:
                    vista.append({"id": s.get("id") or f"{f:g}–{t:g}", "photo": (s.get("photo") or {}).get("ref")})
        rows.append({"from": round(a0, 1), "to": round((a0 + sec) % 360, 1),
                     "content": found, "vista": vista})
    return rows


def audit(level, spec, dec):
    """`kit scene audit`：纯设计数据出扇区表。负责人看的是“一栋左侧：行道树 / 柏油路 / 停车 / 30 m 外四层楼”。"""
    every = float(val(dec, "scene_view_every_m"))
    n = float(val(dec, "scene_sector_deg"))
    sectors_n = max(1, int(round(360 / n)))
    out = {"schema": "kit.scene-audit/1", "level": level, "sector_deg": n, "views": []}
    gaps = []
    for vid, at in _viewpoints(spec, every):
        rows = _expect_rows(spec, at, sectors_n, dec)
        for r in rows:
            solid = [c for c in r["content"] if c["kind"] != "ground"]
            if not solid and not r["vista"]:
                gaps.append({"view": vid, "at": [round(at[0], 1), round(at[1], 1)], "sector": r["from"],
                             "why": "这个扇区没有登记任何竖着的东西，也没声明敞开"})
        out["views"].append({"id": vid, "at": [round(at[0], 1), round(at[1], 1)], "sectors": rows})
    out["gaps"] = gaps
    return out


def audit_md(a, level):
    lines = [f"# L{level:02d} 场地扇区账表", "",
             "每个视点切 12 个扇区。`期望内容` 是设计写的；`角宽` 是这个距离上它应该占多少度；`vista` 是声明敞开、带照片的方位。",
             "这张表给负责人看：“站在这里往这个方向，应该看到什么”。Kit 只在设计的登记范围里算，不看生成出来的东西。",
             "", "| 视点 | 方位 | 期望内容 | 角宽(°) | 距离(m) | vista |", "|---|---|---|---|---|---|"]
    for v in a["views"]:
        for r in v["sectors"]:
            solid = [c for c in r["content"] if c["kind"] != "ground"]
            for c in solid:
                lines.append(f"| {v['id']} | {r['from']:.0f}°–{r['to']:.0f}° | {c['ref']}（{c['kind']}） | {c['deg']} | {c['d_m']} | |")
            for c in r["content"]:
                if c["kind"] == "ground":
                    lines.append(f"| {v['id']} | {r['from']:.0f}°–{r['to']:.0f}° | 地面 {c['ref']}（{c['surface']}） | | 0 | |")
            for vi in r["vista"]:
                lines.append(f"| {v['id']} | {r['from']:.0f}°–{r['to']:.0f}° | 声明敞开 | | | {vi['id']}（{vi['photo']}） |")
            if not r["content"] and not r["vista"]:
                lines.append(f"| {v['id']} | {r['from']:.0f}°–{r['to']:.0f}° | **没有账** | | | |")
    lines += ["", f"没有账的扇区：{len(a['gaps'])} 个。"]
    for g in a["gaps"][:60]:
        lines.append(f"- {g['view']} {g['sector']:.0f}°：这个方向没有登记任何东西，也没声明敞开")
    return "\n".join(lines) + "\n"


def run_audit(level, spec, out_dir):
    import project
    import vdesign
    from project import level_dir
    dec = project.decisions()
    el = level_dir(level) / "elements.json"
    design = vdesign.Design(spec, json.loads(el.read_text(encoding="utf-8"))["elements"] if el.exists() else [])
    blank = missing_site(design)
    if blank:
        print("先补齐这些，再出扇区账表：")
        for aid, miss in blank:
            print(f"FAIL {aid} 还没写场地账：缺 " + "、".join(miss))
        return 1
    a = audit(level, spec, dec)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "scene-audit.json").write_text(json.dumps(a, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out_dir / "scene-audit.md").write_text(audit_md(a, level), encoding="utf-8")
    bad = len(a["gaps"])
    print(f"扇区账表：work/L{level:02d}/scene-audit.md，{len(a['views'])} 个视点，{bad} 个扇区没有账")
    for g in a["gaps"][:10]:
        print(f"  没有账：{g['view']} {g['sector']:.0f}°")
    return 1 if bad else 0


def approve_ready(design, level):
    """`kit approve L<nn>/site` 之前：场地账要写齐，扇区表要没有空账。返回没过的理由。"""
    from project import root
    why = []
    blank = missing_site(design)
    for aid, miss in blank:
        why.append(f"{aid} 还没写场地账：缺 " + "、".join(miss))
    if why:
        return why
    out = root() / "work" / f"L{level:02d}"
    p = out / "scene-audit.json"
    if not p.exists():
        return ["还没有扇区账表：跑 kit scene audit <关号>（表要交负责人看）"]
    try:
        a = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ["scene-audit.json 读不了：重跑 kit scene audit"]
    # 不信文件里的结论：按当前设计在内存里重算一遍，和交给负责人的那份逐字对比
    import project
    now = json.loads(json.dumps(audit(level, design.spec, project.decisions()), ensure_ascii=False))
    if now.get("gaps"):
        return [f"扇区账表还有 {len(now['gaps'])} 个扇区没有账（这些方位就是空的）：补齐设计再跑 kit scene audit"]
    if json.dumps(now, sort_keys=True, ensure_ascii=False) != json.dumps(a, sort_keys=True, ensure_ascii=False):
        return ["work 里的扇区账表不是当前设计算出来的（设计改过，或表被手改过）：重跑 kit scene audit，重新交负责人"]
    return []


# ================================================================ 地图侧：N1–N6
#
# 只读最终 BSP。三条账：
#   归属账 N1/N3：画面上每个面都能归到设计登记的对象；设计写的视点真的看得到。
#   不空账 N2/N6：没有未声明的虚空；地面有 detail、overlay、植被、对得上的材质。
#   计量账 N4/N5：档位和距离对得上，单对象和全关的面数在上限内。
#
# 全部是“设计了没有、地图里在不在”，不判断像不像（查不了的写进 references/verify.md 的清单）。

U = 1 / 0.0254
YAW_STEP = 1.0          # 水平方位 1°；垂直只用来判定“这个面是不是竖的”，不逐格采样
EL_BAND = (0.0, 20.0)   # 判“这里有东西”的仰角带：地平线附近到 20°
# 这些 tools/ 材质是**看得见**的：它们是实心色块（天空盒内壁、黑场），不能按工具面排除。
VISIBLE_TOOLS = ("tools/toolsblack", "tools/toolswhite", "tools/toolsskybox")


class Tris:
    """全场三角面：世界面（含 brush entity）、位移、可见模型。带材质、类别、是否竖直、来源下标。只建一次。

    三类要分开：
    - `face` / `model`：真的看得见的实体，既挡视线也算“内容”；
    - `sky`：天空面（tools/toolsskybox、SURF_SKY）。射线打到它等于“这里能看到天”，是虚空判据，不是内容；
    - `skybox`：3D 天空盒里的几何。它和地图叠在不同空间里，不能当遮挡，也不算这块场地的内容。
    """

    def __init__(self, md, reg=None):
        import numpy as np
        import vmap
        chunks, mats, kinds, objs, fids = [], [], [], [], []
        # brush entity 的面在 BSP 里是局部坐标（vmap.faces 直接读 bsp.faces）；
        # 不搬的话，一整座 func_brush 的墙会落在世界原点附近，射线判成“那里没东西”。
        moved = {}
        skybox = set()
        try:
            for ent, bm in md.bsp.bmodels.items():
                if ent is md.bsp.ents.spawn:
                    continue
                if not len(getattr(bm, "faces", ()) or ()):
                    continue
                o, M = vmap.vec(ent["origin"]), vmap.rot(ent["angles"] or "0 0 0")
                for f in bm.faces:
                    moved[id(f)] = (o, M)
            for leaf in _skybox_leafs(md):
                skybox.update(id(f) for f in leaf.faces)
        except (AttributeError, KeyError, ValueError):
            moved = {}
        sky_cam_o, sky_cam_scale = None, 0.0
        try:
            cams = [e for e in md.ents if e["classname"].lower() == "sky_camera"]
            if cams:
                co = [float(x) for x in str(cams[0]["origin"]).split()]
                if len(co) == 3:
                    sky_cam_o = np.array(co, float)
                    sky_cam_scale = float(cams[0]["scale"] or 0) or 16.0
        except (AttributeError, KeyError, TypeError, ValueError):
            sky_cam_o, sky_cam_scale = None, 0.0
        sb_chunks, sb_owns = [], []
        nz_chunks = []
        for f, pts, _nout, ti in md.faces():
            if 0 <= int(getattr(f, "_dispinfo_ind", -1) or -1) < 10 ** 6:
                continue   # 位移基面：真正的形状在 md.displacements() 里，两份都算会把地面算两遍
            t = moved.get(id(f))
            nout = np.asarray(_nout, float)
            if t is not None:
                pts = pts @ t[1] + t[0]
                nout = nout @ t[1]
            m = (ti.mat if ti is not None else "").lower()
            flags = ti.flags.value if ti is not None and hasattr(ti, "flags") else 0
            tool = m.startswith("tools/")
            sky = bool(flags & 0x4) or m in VISIBLE_TOOLS[2:]
            if tool and not sky and m not in VISIBLE_TOOLS[:2]:
                tool = True
            elif m in VISIBLE_TOOLS[:2]:
                tool = False
            kind = "sky" if sky else ("skybox" if id(f) in skybox else ("tool" if tool or flags & 0x80 else "face"))
            if kind == "skybox" and not tool and not (flags & 0x80) and sky_cam_o is not None and sky_cam_scale > 0 and len(pts) >= 3:
                wpts = (pts - sky_cam_o) * sky_cam_scale
                wctr = wpts.mean(0) / U
                sown = owner(reg, float(wctr[0]), float(wctr[1]), float(wctr[2]), tol=2.0, for_face=True, exclude_ground=True) if reg else None
                if sown is not None:
                    wV = np.repeat(wpts[:1], len(wpts) - 2, 0)
                    sb_chunks.append(np.stack([wV, wpts[2:], wpts[1:-1]], 1))
                    sb_owns += [sown["id"]] * (len(wpts) - 2)
            V = np.repeat(pts[:1], len(pts) - 2, 0)
            A = pts[1:-1]
            B = pts[2:]
            # KIT-U59: Source BSP face edges are CW from outside; reverse fan winding to CCW outward
            # and use the face's rotated outward normal nout[2] directly so concave ears never invert nz.
            chunks.append(np.stack([V, B, A], 1))
            nz_chunks.append(np.full(len(pts) - 2, float(nout[2]), float))
            mats += [m] * (len(pts) - 2)
            kinds += [kind] * (len(pts) - 2)
            objs += [None] * (len(pts) - 2)
            fids += [id(f)] * (len(pts) - 2)
        for d in md.displacements():
            m = (d["src"].get("material") or "").lower()
            if not d.get("sight_coll", True):
                continue
            if len(d["tris"]):
                tri_v = d["verts"][np.asarray(d["tris"], int)]
                tri_n = np.cross(tri_v[:, 1] - tri_v[:, 0], tri_v[:, 2] - tri_v[:, 0])
                # KIT-U59: align displacement triangles with their base BSP face outward normal.
                flip = True
                fi = d["src"].get("face")
                if fi is not None and 0 <= int(fi) < len(md.bsp.faces):
                    bf = md.bsp.faces[int(fi)]
                    bpts = np.array([[e.a.x, e.a.y, e.a.z] for e in bf.edges], float)
                    if len(bpts) >= 3:
                        bc = np.zeros(3)
                        for k in range(1, len(bpts) - 1):
                            bc += np.cross(bpts[k] - bpts[0], bpts[k + 1] - bpts[0])
                        bn = float(np.linalg.norm(bc))
                        if bn > 1e-6:
                            flip = float(np.dot(tri_n.sum(0), -bc / bn)) < 0.0
                if flip:
                    tri_v = tri_v[:, [0, 2, 1], :]
                    tri_n = -tri_n
                ln = np.linalg.norm(tri_n, axis=1)
                chunks.append(tri_v)
                nz_chunks.append(np.where(ln > 1e-9, tri_n[:, 2] / np.maximum(ln, 1e-9), 0.0))
                mats += [m] * len(d["tris"])
                kinds += ["face"] * len(d["tris"])
                objs += [None] * len(d["tris"])
                fids += [("disp", d["src"].get("face"))] * len(d["tris"])
        self.models = []
        for vm in md.visible_models():
            if not len(vm["tris"]):
                continue
            # 1D 粗扫用紧贴代理盒（高树/路灯按 2.2 m 拆树干+冠层两盒，避免冠下空气被当实心砖）；
            # 保留真实模型网格索引供 N2/N3 未达标时做按需真 3D 射线复核。
            lo, hi = vm["lo"], vm["hi"]
            o = (float(vm["src"].get("origin", [0, 0, 0])[0]) / U, float(vm["src"].get("origin", [0, 0, 0])[1]) / U,
                 float(vm["src"].get("origin", [0, 0, 0])[2]) / U)
            own = owner(reg, o[0], o[1], o[2], exclude_ground=True) if reg else None
            if reg and vm["src"].get("kind") == "prop_static":
                if own is None or own["kind"] != "structure":
                    st_own = _structure_facade_owner(reg, lo, hi)
                    if st_own is not None:
                        own = st_own
                else:
                    own = _nested_facade_owner(reg, own, o, lo, hi)
            if own is None and reg:
                own = owner(reg, o[0], o[1], o[2])
            mname = (vm["src"].get("model") or "").lower()
            own_rec = {"id": own["id"], "origin": o} if own else {"id": None, "origin": o}
            self.models.append({"vm": vm, "mat": mname, "own": own_rec, "lo": np.asarray(lo, float), "hi": np.asarray(hi, float)})
            for blo, bhi in _model_proxy_boxes(vm):
                box = _box_tris(blo, bhi)
                box_arr = np.asarray(box, float)
                bn = np.cross(box_arr[:, 1] - box_arr[:, 0], box_arr[:, 2] - box_arr[:, 0])
                bln = np.linalg.norm(bn, axis=1)
                chunks.append(box_arr)
                nz_chunks.append(np.where(bln > 1e-9, bn[:, 2] / np.maximum(bln, 1e-9), 0.0))
                mats += [mname] * len(box)
                kinds += ["model"] * len(box)
                objs += [own_rec] * len(box)
                fids += [("model", id(vm))] * len(box)
        self.V = np.concatenate(chunks, 0) if chunks else np.zeros((0, 3, 3))
        self.mat, self.kind, self.obj, self.fid = mats, kinds, objs, fids
        self.nz = np.concatenate(nz_chunks, 0) if nz_chunks else np.zeros(0)
        self.vert = np.abs(self.nz) < 0.5
        self.n = len(self.V)
        self.ctr = self.V.mean(1) if self.n else np.zeros((0, 3))
        self.lo = self.V.min(1) if self.n else np.zeros((0, 3))
        self.hi = self.V.max(1) if self.n else np.zeros((0, 3))
        # 挡视线、算内容：世界面和模型。天空面单独算“看到天”，天空盒几何两边都不算。
        self.solid = np.array([k in ("face", "model") for k in kinds], bool)
        self.sky = np.array([k == "sky" for k in kinds], bool)
        self.is_world = np.array([k in ("face", "sky") for k in kinds], bool)
        self.hitmask = self.solid | self.sky
        if self.models:
            self.model_lo = np.stack([m["lo"] for m in self.models], 0)
            self.model_hi = np.stack([m["hi"] for m in self.models], 0)
            self.model_trans = np.array([any(w in m["mat"] for w in ("fence", "railing", "grate")) for m in self.models], bool)
        else:
            self.model_lo = np.zeros((0, 3), float)
            self.model_hi = np.zeros((0, 3), float)
            self.model_trans = np.zeros(0, bool)
        self.skybox_V = np.concatenate(sb_chunks, 0) if sb_chunks else np.zeros((0, 3, 3), float)
        self.skybox_own = sb_owns
        self.skybox_lo = self.skybox_V.min(1) if len(self.skybox_V) else np.zeros((0, 3), float)
        self.skybox_hi = self.skybox_V.max(1) if len(self.skybox_V) else np.zeros((0, 3), float)


def _box_tris(lo, hi):
    """一个轴对齐盒的 12 个三角形（模型遮挡代理）。"""
    x0, y0, z0 = (float(v) for v in lo)
    x1, y1, z1 = (float(v) for v in hi)
    c = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
         (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    out = []
    for a, b, cc, d in quads:
        out += [[c[a], c[b], c[cc]], [c[a], c[cc], c[d]]]
    return out


def _model_proxy_boxes(vm):
    """Build 1 or 2 tight AABB proxies for a visible model.

    Tall models with a narrow lower trunk/pole beneath a wider upper crown/head (trees, street lamps)
    are split at `lo_z + 2.2 m` so eye-level rays pass naturally under the canopy instead of hitting
    a full-width ground-to-crown solid brick.
    """
    import numpy as np
    lo, hi = vm["lo"], vm["hi"]
    if float(hi[2] - lo[2]) < 2.5 * U:
        return [(lo, hi)]
    W, T = vm.get("verts"), vm.get("tris")
    if W is None or T is None or not len(T):
        return [(lo, hi)]
    full_area = max(float(hi[0] - lo[0]) * float(hi[1] - lo[1]), 1e-6)
    z_split = float(lo[2]) + 2.2 * U
    tv = W[T]
    low_m = tv[:, :, 2].min(axis=1) < z_split
    hi_m = tv[:, :, 2].max(axis=1) >= z_split
    if not (low_m.any() and hi_m.any()):
        return [(lo, hi)]
    low_pts = W[W[:, 2] <= z_split + 0.1 * U]
    if len(low_pts) < 3:
        low_pts = tv[low_m].reshape(-1, 3)
    llo = np.array([low_pts[:, 0].min(), low_pts[:, 1].min(), float(lo[2])], float)
    lhi = np.array([low_pts[:, 0].max(), low_pts[:, 1].max(), min(float(hi[2]), z_split)], float)
    if float(lhi[0] - llo[0]) * float(lhi[1] - llo[1]) >= 0.55 * full_area:
        return [(lo, hi)]
    hi_pts = W[W[:, 2] >= z_split - 0.1 * U]
    if len(hi_pts) < 3:
        hi_pts = tv[hi_m].reshape(-1, 3)
    hlo = np.array([hi_pts[:, 0].min(), hi_pts[:, 1].min(), z_split], float)
    hhi = np.array([hi_pts[:, 0].max(), hi_pts[:, 1].max(), float(hi[2])], float)
    boxes = []
    if lhi[2] > llo[2] + 1.0:
        boxes.append((llo, lhi))
    if hhi[2] > hlo[2] + 1.0:
        boxes.append((hlo, hhi))
    return boxes or [(lo, hi)]


class Index:
    """2D 桶索引，按三角面的 XY 外包盒。射线先取这个桶，再算投影（不然每次都要扫全场）。"""

    def __init__(self, tris, cell=768.0):
        import numpy as np
        self.cell, self.b = float(cell), {}
        if not tris.n:
            self.tris = tris
            return
        self.tris = tris
        k = np.floor(tris.lo[:, :2] / cell).astype(int)
        k2 = np.floor(tris.hi[:, :2] / cell).astype(int)
        for i in np.flatnonzero(tris.hitmask):
            for x in range(k[i, 0], k2[i, 0] + 1):
                for y in range(k[i, 1], k2[i, 1] + 1):
                    self.b.setdefault((x, y), []).append(i)

    def near(self, x, y, r):
        import numpy as np
        c = self.cell
        ks = range(int(math.floor((x - r) / c)), int(math.floor((x + r) / c)) + 1)
        near = set()
        for kx in ks:
            for ky in range(int(math.floor((y - r) / c)), int(math.floor((y + r) / c)) + 1):
                near.update(self.b.get((kx, ky), ()))
        if not near:
            return np.zeros(0, np.int64)
        idx = np.fromiter(near, np.int64)
        d = np.hypot(self.tris.ctr[idx, 0] - x, self.tris.ctr[idx, 1] - y)
        return idx[d <= r * 1.5]


def cast(tris, idx, p, reach, el=EL_BAND, step=YAW_STEP):
    """从眼高 p 看一圈：每个方位格取最近命中。

    做法：把候选三角面投影到“方位 × 仰角”上，只保留仰角与 el 相交的面，按方位格取最小水平距离。
    返回 (距离数组, 三角面下标数组)，距离单位 Hammer 单位，inf 表示这一格没打到东西。"""
    import numpy as np
    n = int(round(360 / step))
    out_d = np.full(n, np.inf)
    out_i = np.full(n, -1, dtype=np.int64)
    if not len(idx):
        return out_d, out_i
    V = tris.V[idx]
    dx, dy, dz = V[:, :, 0] - p[0], V[:, :, 1] - p[1], V[:, :, 2] - p[2]
    hyp = np.hypot(dx, dy)
    dzmax, dzmin = dz.max(1), dz.min(1)
    elev_max = np.degrees(np.arctan2(dzmax, np.maximum(hyp.min(1), 1e-6)))
    elev_min = np.degrees(np.arctan2(dzmin, np.maximum(hyp.max(1), 1e-6)))
    ang = np.degrees(np.arctan2(dy, dx)) % 360
    r = np.radians(ang)
    mean = np.degrees(np.arctan2(np.sin(r).mean(1), np.cos(r).mean(1))) % 360
    rel = (ang - mean[:, None] + 180) % 360 - 180
    span_lo, span_hi = rel.min(1) + mean, rel.max(1) + mean
    good = (span_hi - span_lo <= 180) & (elev_max >= el[0]) & (elev_min <= el[1]) & (hyp.max(1) > 8)
    sel = np.flatnonzero(good)
    # 先按每个三角面自己的最近点距离丢一遍：比它已经命中的更远的格子不必再展开
    dmin = hyp.min(1)
    sel = sel[dmin[sel] <= reach]
    if not len(sel):
        return out_d, out_i
    b0 = np.ceil(span_lo[sel] / step).astype(np.int64)
    b1 = np.floor(span_hi[sel] / step).astype(np.int64)
    b0, b1 = np.maximum(b0, 0), np.minimum(b1, n - 1)
    cnt = b1 - b0 + 1
    keep = cnt > 0
    sel, b0, cnt = sel[keep], b0[keep], cnt[keep]
    if not len(sel):
        return out_d, out_i
    rep = np.repeat(sel, cnt)
    base = np.repeat(b0, cnt)
    offs = np.arange(cnt.sum()) - np.repeat(np.cumsum(cnt) - cnt, cnt)
    bins = base + offs
    d = np.minimum(hyp[rep].min(1), reach)
    keep = d < out_d[bins]
    bins, rep, d = bins[keep], rep[keep], d[keep]
    if not len(bins):
        return out_d, out_i
    order = np.lexsort((d, bins))
    bins, rep, d = bins[order], rep[order], d[order]
    first = np.ones(len(order), bool)
    first[1:] = bins[1:] != bins[:-1]
    out_d[bins[first]] = d[first]
    out_i[bins[first]] = idx[rep[first]]
    return out_d, out_i


def _unwalkable_water_region(design, dec):
    """Unwalkable deep/hazardous water polygon to exclude from outdoor eye-height sample points,
    while preserving any overlapping walkable ground (bridges, boardwalks, islands, shallow water)."""
    gtypes_raw = _opt(dec, "ground_types", []) or []
    gtypes = {g.get("id"): g for g in gtypes_raw if isinstance(g, dict) and g.get("id")}
    water_polys = []
    walk_polys = []
    for a in design.areas.values():
        for g in (a.get("data") or {}).get("ground") or []:
            p = ground_polys(g)
            if p is None or p.is_empty:
                continue
            surf = str(g.get("surface") or "")
            gdef = gtypes.get(surf) or {}
            is_unwalkable = (gdef.get("walkable") is False)
            is_water_or_haz = (canon_surface(surf) == "water" or "water" in g or bool(gdef.get("hazard")))
            if is_unwalkable and is_water_or_haz:
                water_polys.append(p)
            elif gdef.get("walkable", True) is not False:
                walk_polys.append(p)
    if not water_polys:
        return None
    w_union = unary_union(water_polys)
    if walk_polys:
        w_union = w_union.difference(unary_union(walk_polys))
    return w_union if not w_union.is_empty else None


def samples(md, design, dec):
    """室外采样点：开放区可玩范围 12.5 m 网格，去掉可进入楼里、不可站立深水/致死水面、上方 6 m 内有顶的（半室外）、站不住的。

    返回 (点列表, 反推室外面积 m²)。纯室内关返回空表，N1/N2 记“不适用”。"""
    import numpy as np
    import vmap
    polys = [Polygon(a["data"]["area"]) for a in design.areas.values() if a["data"].get("area")]
    if not polys:
        return [], 0.0
    site = unary_union(polys)
    holes = [_building_footprint(st).buffer(0.2) for a in design.areas.values()
             for st in a["data"].get("structures") or [] if st.get("grade") == "可进入" and st.get("footprint_m")]
    open_site = site.difference(unary_union(holes)) if holes else site
    water_hole = _unwalkable_water_region(design, dec)
    if water_hole is not None:
        trimmed = open_site.difference(water_hole)
        if not trimmed.is_empty and trimmed.area > 1e-3:
            open_site = trimmed

    def by_design():
        """只按设计坐标取点，不读地图几何。"""
        step = float(val(dec, "scene_ray_step_m"))
        pts, minx, miny, maxx, maxy = [], *open_site.bounds
        y = miny + step / 2
        while y < maxy:
            x = minx + step / 2
            while x < maxx:
                if open_site.contains(Point(x, y)):
                    pts.append(np.array(design.area_pt(x, y)) + np.array([0, 0, 64]))
                x += step
            y += step
        return pts

    step_m = float(val(dec, "scene_ray_step_m"))
    cand, minx, miny, maxx, maxy = [], *open_site.bounds
    y = miny + step_m / 2
    while y < maxy:
        x = minx + step_m / 2
        while x < maxx:
            if open_site.contains(Point(x, y)):
                cand.append((x, y))
            x += step_m
        y += step_m
    # 天空盒刷是“开着的天”，不是顶盖：材质全是 tools/toolsskybox 的不算遮挡
    solids = [s for s in md.solids() if (s.contents & vmap.MASK_PLAYER)
              and not all(str(m).lower().startswith("tools/toolssky") for m in (s.src.get("materials") or ["x"]))]
    grid = vmap.Grid(solids, 256)
    shelter_u = float(val(dec, "scene_shelter_m")) * U
    out = []
    for x, y in cand:
        p = design.area_pt(x, y)
        eye = p + [0, 0, 64]
        lo, hi = np.array([eye[0] - 16, eye[1] - 16, eye[2] + 8]), np.array([eye[0] + 16, eye[1] + 16, eye[2] + 64])
        if any((s.lo <= hi).all() and (s.hi >= lo).all() for s in grid.query(lo, hi)):
            continue  # 站不住：脚下到头顶之间被实体占着
        lo, hi = np.array([eye[0] - 24, eye[1] - 24, eye[2] + 8]), np.array([eye[0] + 24, eye[1] + 24, eye[2] + shelter_u])
        if any(s.lo[2] > eye[2] + 8 for s in grid.query(lo, hi)):
            continue  # 半室外：雨棚、连廊、桥、室内天花板
        out.append(eye)
    if not out:
        # 地图里每一处都算“有顶盖”时按设计坐标取点：这种情况多半是外壳把整个院子包住了，
        # 不等于这块场地不用查（N1/N2 记“不适用”就等于没人查）。
        out = by_design()
    return out, site.area


def registry(design):
    """设计登记的对象：结构体（按开放区给的外轮廓 × 高度）、景物、地面分区。N1/N4 都用它。

    坐标一律换到**地图坐标（米）**：地图侧所有量都是 Hammer 单位 ÷ U，原点是 layout 的 origin_m；
    设计坐标不减掉 origin_m，归属就整体错开几十上百米（样例项目偏移小，碰巧能过）。"""
    out = _registry_design(design)
    for r in out:
        if not r["poly"].is_empty:
            r["poly"] = _shift(design, r["poly"])
        if r.get("roof_box_zones"):
            shifted_rb = []
            for rbp, rbz in r["roof_box_zones"]:
                if rbp is not None and not rbp.is_empty:
                    sp = _shift(design, rbp)
                    shifted_rb.append((sp, prep(sp.buffer(0.6)), float(rbz)))
            r["roof_box_zones"] = shifted_rb
    for r in out:
        if r["poly"].is_empty:
            r.setdefault("pb", None)
            r["area"] = 0.0
            continue
        r["pb"] = prep(r["poly"].buffer(0.6))
        r["area"] = r["poly"].area
    return out


def _origin(design):
    return float(getattr(design, "ox", 0.0) or 0.0), float(getattr(design, "oy", 0.0) or 0.0)


def _shift(design, geom):
    """设计坐标 → 地图坐标（米）。"""
    from shapely.affinity import translate
    ox, oy = _origin(design)
    return translate(geom, -ox, -oy) if (ox or oy) else geom


def _shift_xy(design, x, y):
    ox, oy = _origin(design)
    return x - ox, y - oy


def _skybox_leafs(md):
    """Identify visleafs physically inside the sealed 3D skybox room (around sky_camera).

    Never use VisLeafFlags.SKY_3D: in Source BSPs that flag means 'can see the 3D skybox',
    so nearly every outdoor leaf in the main playable world carries SKY_3D.
    """
    import vmap
    world = md.bsp.bmodels.get(md.bsp.ents.spawn)
    if world is None:
        return []
    sky_cams = [e for e in md.ents if str(e["classname"]).lower() == "sky_camera"]
    if not sky_cams:
        return []
    cam_o = vmap.vec(sky_cams[0]["origin"])
    all_leafs = [lf for lf in world.node.iter_leafs() if getattr(lf, "cluster_id", -1) >= 0]
    if not all_leafs:
        return []
    cam_leaf = next((lf for lf in all_leafs if all(lf.mins[i] <= cam_o[i] <= lf.maxes[i] for i in range(3))), None)
    if cam_leaf is None:
        return []
    # Guard: main world player start clusters must never be classified as 3D skybox (e.g. if a leak merged PVS)
    start_clusters = set()
    for e in md.ents:
        if str(e["classname"]).lower() in ("info_player_start", "info_survivor_position"):
            so = vmap.vec(e["origin"])
            for lf in all_leafs:
                if all(lf.mins[i] <= so[i] <= lf.maxes[i] for i in range(3)):
                    start_clusters.add(lf.cluster_id)
                    break
    vis = getattr(md.bsp, "visibility", None)
    pv = getattr(vis, "potentially_visible", None) if vis is not None else None
    if pv is not None and 0 <= cam_leaf.cluster_id < len(pv):
        n = len(pv)
        seen = {cam_leaf.cluster_id}
        q = [cam_leaf.cluster_id]
        while q:
            c = q.pop()
            row = pv[c]
            for b_idx, byte in enumerate(row):
                if not byte:
                    continue
                for bit in range(8):
                    if byte & (1 << bit):
                        nb = b_idx * 8 + bit
                        if nb < n and nb not in seen:
                            seen.add(nb)
                            q.append(nb)
        if not (seen & start_clusters):
            return [lf for lf in all_leafs if lf.cluster_id in seen]
    # Fallback when vvis has not run (vbsp-only): spatial connected island around cam_leaf by touching AABBs
    seen_idx = {all_leafs.index(cam_leaf)}
    q = [all_leafs.index(cam_leaf)]
    tol = 1.0
    while q:
        cur = all_leafs[q.pop()]
        for j, lf in enumerate(all_leafs):
            if j in seen_idx:
                continue
            if all(cur.mins[k] - tol <= lf.maxes[k] and lf.mins[k] - tol <= cur.maxes[k] for k in range(3)):
                seen_idx.add(j)
                q.append(j)
    island = [all_leafs[j] for j in seen_idx]
    if any(lf.cluster_id in start_clusters for lf in island):
        return []
    return island


def _ground_z_range(g: dict) -> tuple[float, float]:
    """KIT-U52: read (z_lo, z_hi) in metres from steps.z_m / profile.z_m / points.at[*][2], falling back to elev_m."""
    zs: list[float] = []
    if isinstance(g.get("steps"), dict) and isinstance(g["steps"].get("z_m"), list):
        zs += [float(v) for v in g["steps"]["z_m"] if isinstance(v, (int, float))]
    if isinstance(g.get("profile"), dict) and isinstance(g["profile"].get("z_m"), list):
        zs += [float(v) for v in g["profile"]["z_m"] if isinstance(v, (int, float))]
    if isinstance(g.get("points"), dict) and isinstance(g["points"].get("at"), list):
        zs += [float(row[2]) for row in g["points"]["at"] if isinstance(row, (list, tuple)) and len(row) >= 3 and isinstance(row[2], (int, float))]
    if zs:
        return min(zs), max(zs)
    z = float(g.get("elev_m") or 0.0)
    return z, z


def _roof_box_world_poly(st: dict, rb: dict):
    """Transform a structure shell roof_box (local rect or poly) into design world coordinates."""
    d = st.get("data") or {}
    fr = d.get("frame") or {}
    orig = fr.get("origin") or [0.0, 0.0]
    ang = math.radians(float(fr.get("u_angle_deg") or 0.0))
    sh = st.get("shift_m") or [0.0, 0.0]
    ox = float(orig[0]) + (float(sh[0]) if len(sh) >= 1 else 0.0)
    oy = float(orig[1]) + (float(sh[1]) if len(sh) >= 2 else 0.0)
    ca, sa = math.cos(ang), math.sin(ang)

    def to_w(u: float, v: float) -> tuple[float, float]:
        return (ox + u * ca - v * sa, oy + u * sa + v * ca)

    if isinstance(rb.get("poly"), list) and len(rb["poly"]) >= 3:
        return valid_poly(Polygon([to_w(float(p[0]), float(p[1])) for p in rb["poly"]]))
    rc = rb.get("rect")
    if isinstance(rc, (list, tuple)) and len(rc) == 4:
        x0, y0, x1, y1 = (float(v) for v in rc)
        return valid_poly(Polygon([to_w(x0, y0), to_w(x1, y0), to_w(x1, y1), to_w(x0, y1)]))
    return None


def _registry_design(design):
    """登记对象，设计坐标。只给 registry() 用。"""
    from shapely.affinity import translate
    out = []
    seen = set()
    ox, oy = _origin(design)
    max_main_u = 16384.0 - 1024.0
    # KIT-U38: map structure OSM outline -> non-zero layout shift_m so older spec.json files exported
    # before area.export wrote shifted_m still align with compiled shifted structure geometry (without double-shifting).
    struct_shifts: dict[str, tuple[float, float]] = {}
    struct_top_z: dict[str, float] = {}
    struct_roof_boxes: dict[str, list] = {}
    struct_design_h: dict[str, float] = {}
    for _sid, _st in (getattr(design, "structs", None) or {}).items():
        _d = _st.get("data") or {}
        _sh = _st.get("shift_m")
        _ol = _d.get("outline")
        if _ol and isinstance(_sh, (list, tuple)) and len(_sh) >= 2 and (abs(float(_sh[0])) > 1e-6 or abs(float(_sh[1])) > 1e-6):
            struct_shifts[str(_ol)] = (float(_sh[0]), float(_sh[1]))
        # KIT-U51/U53/U55: compute exact main roof elevation (storeys + parapet_m) separately from localized roof_boxes
        # so a central skylight/penthouse never inflates z1 across the entire building perimeter, while recording pure
        # structure design height (top_s + max(parapet_m, max_rb_h), without base_z) for N4 height comparison.
        _storeys = [s for s in (_d.get("storeys") or []) if isinstance(s, dict)]
        if _storeys:
            _oh = _st.get("origin_hammer") or [0.0, 0.0, 0.0]
            _base_z = float(_oh[2]) * 0.0254 if len(_oh) >= 3 else 0.0
            _shell = _d.get("shell") or {}

            def _part_heights(part, level_filter=None):
                sts = [s for s in _storeys if level_filter is None or s.get("level") in level_filter] or _storeys
                top_s = max(float(s.get("elevation_m", 0.0)) + float(s.get("height_m", 0.0)) for s in sts)
                raw_p = part.get("parapet_m") if isinstance(part, dict) else None
                parapet = float(raw_p if raw_p is not None else (_shell.get("parapet_m") or 0.0))
                rboxes = (part.get("roof_boxes") if isinstance(part, dict) else None) or []
                rb_list = []
                rb_max_h = 0.0
                for rb in rboxes:
                    if not isinstance(rb, dict):
                        continue
                    rh = float(rb.get("h_m") or rb.get("height_m") or 0.0)
                    if rh > rb_max_h:
                        rb_max_h = rh
                    if rh > parapet:
                        wp = _roof_box_world_poly(_st, rb)
                        if wp is not None and not wp.is_empty:
                            rb_list.append((wp, _base_z + top_s + rh))
                return _base_z + top_s + parapet, rb_list, top_s + max(parapet, rb_max_h)

            if _ol:
                _tz, _rbs, _dh = _part_heights(_shell)
                if _tz > 0:
                    struct_top_z[str(_ol)] = max(struct_top_z.get(str(_ol), 0.0), _tz)
                if _dh > 0:
                    struct_design_h[str(_ol)] = max(struct_design_h.get(str(_ol), 0.0), _dh)
                if _rbs:
                    struct_roof_boxes.setdefault(str(_ol), []).extend(_rbs)
            for _tier in _shell.get("tiers") or []:
                if not isinstance(_tier, dict):
                    continue
                _tol = _tier.get("outline")
                if _tol:
                    _lvls = set(_tier.get("levels") or []) or None
                    _tz, _rbs, _dh = _part_heights(_tier, _lvls)
                    if _tz > 0:
                        struct_top_z[str(_tol)] = max(struct_top_z.get(str(_tol), 0.0), _tz)
                    if _dh > 0:
                        struct_design_h[str(_tol)] = max(struct_design_h.get(str(_tol), 0.0), _dh)
                    if _rbs:
                        struct_roof_boxes.setdefault(str(_tol), []).extend(_rbs)

    def _outside_main(poly_d):
        if poly_d.is_empty:
            return False
        x0, y0, x1, y1 = poly_d.bounds
        return any(abs((v - o) * U) > max_main_u for v, o in ((x0, ox), (x1, ox), (y0, oy), (y1, oy)))

    for area_key, a in design.areas.items():
        aid = a.get("id") or area_key
        data = a["data"]
        for st in data.get("structures") or []:
            # KIT-U44: skip omitted outlines (e.g. merged parent footprints split into sub-zones or
            # mis-tagged OSM steps). area.py:255 enforces dual-source grades.json + note, and any
            # genuinely unmodeled building faces still surface as unowned in N1.
            if st.get("grade") == "省略":
                continue
            fp = st.get("footprint_m")
            if not fp or len(fp) < 3:
                # 没写占地的结构体不能只从登记表里消失：那等于“没登记”。记下来，N8 会报。
                out.append({"id": f"structure:{st.get('outline') or st.get('name')}", "kind": "structure",
                            "poly": Polygon(), "z0": 0.0, "z1": 0.0, "tier": "near", "grade": st.get("grade"),
                            "declared_h": None, "declared_area": 0.0, "facade": st.get("facade"),
                            "type": "building", "no_footprint": True})
                continue
            p = valid_poly(_building_footprint(st))
            if p.is_empty:
                continue
            ol_id = st.get("outline")
            if ol_id and str(ol_id) in struct_shifts and not st.get("shifted_m"):
                dx, dy = struct_shifts[str(ol_id)]
                p = translate(p, dx, dy)
            key = ("structure", st.get("outline") or st.get("name"))
            if key in seen:
                continue
            seen.add(key)
            h = float(st.get("height_m") or 0)
            if ol_id and str(ol_id) in struct_top_z:
                h = max(h, struct_top_z[str(ol_id)])
            if not h and st.get("levels"):
                try:
                    h = float(st["levels"]) * 3.3
                except (TypeError, ValueError):
                    h = 0.0
            raw_st_place = str(st.get("place") or "").strip().lower()
            if raw_st_place:
                st_place = raw_st_place
            elif st.get("tier") == "sky" or (st.get("grade") == "远景" and _outside_main(p)):
                st_place = "skybox"
            else:
                st_place = "main"
            out.append({"id": f"structure:{key[1]}", "kind": "structure", "poly": p, "z0": -8.0, "z1": h or 40.0,
                        "tier": st.get("tier") or GRADE_TIER.get(st.get("grade"), "near"),
                        "explicit_tier": st.get("tier"),
                        "grade": st.get("grade"),
                        "place": st_place,
                        "landmark": bool(st.get("landmark")),
                        "roof_box_zones": list(struct_roof_boxes.get(str(ol_id), [])) if ol_id else [],
                        "struct_design_h": struct_design_h.get(str(ol_id)) if ol_id else None,
                        "declared_h": float(st.get("height_m") or 0) or None, "declared_area": p.area,
                        # 地图侧量的是面的外包盒，只能和设计的外包盒比：L 形楼按多边形面积比会永远对不上。
                        "declared_bbox_area": (p.bounds[2] - p.bounds[0]) * (p.bounds[3] - p.bounds[1]),
                        "facade": st.get("facade"), "type": "building"})
        for sc in data.get("scenery") or []:
            for p, n in scenery_polys(sc):
                if p.is_empty:
                    continue
                h = height_of(sc) or 1.0
                raw_pl = str(sc.get("place") or "").strip().lower()
                tier_s = str(sc.get("tier") or "").lower()
                if raw_pl:
                    sc_place = raw_pl
                elif tier_s == "sky" or (tier_s == "far" and _outside_main(p)):
                    sc_place = "skybox"
                else:
                    sc_place = "main"
                out.append({"id": f"scenery:{sc.get('id')}", "kind": "scenery", "type": sc.get("type"), "poly": p,
                            "z0": -2.0, "z1": h, "tier": sc.get("tier"), "count": int(sc.get("count") or 1),
                            "place": sc_place,
                            "area_id": aid,
                            "boundary_kind": sc.get("boundary_kind"), "material": sc.get("material"),
                            "group_tol": sc.get("group_tol"),
                            "declared_h": height_of(sc) or None, "declared_area": p.area})
        area_grounds = []
        for g in data.get("ground") or []:
            p = ground_polys(g)
            if p is None or p.is_empty:
                continue
            z_lo, z_hi = _ground_z_range(g)
            area_grounds.append((g, p, z_lo, z_hi, canon_surface(g.get("surface"))))
        non_water_z = [z_lo for _, _, z_lo, _, sf in area_grounds if sf != "water"]
        area_min_elev = min(non_water_z) if non_water_z else (min(z_lo for _, _, z_lo, _, _ in area_grounds) if area_grounds else 0.0)
        for g, p, z_lo, z_hi, sf in area_grounds:
            # 地面的高度带要有界：不然广场中间一个灰盒子会被算成“地面”，N6 的材质对账也永远对不上。
            # KIT-U42/U52：仅对明显高于本开放区基准地面（> area_min_elev + 0.6 m）的高台/立体台阶/坡面记录支撑底标高，
            # 供 _owner_at 回退认领台面以下实心支撑侧壁（平地地面与高出最高台面的违建挡墙绝不放行）。
            is_elevated = (sf != "water" and z_hi > area_min_elev + 0.6)
            support_z0 = min(z_lo - 0.5, area_min_elev - 0.5) if is_elevated else (z_lo - 0.5)
            out.append({"id": f"ground:{g.get('id')}", "kind": "ground", "poly": p, "z0": z_lo - 0.5, "z1": z_hi + 3.0,
                        "elev_m": z_hi, "elev_lo_m": z_lo, "elev_rel": round(z_hi - area_min_elev, 3),
                        "is_elevated": is_elevated, "support_z0": support_z0,
                        "area_id": aid,
                        "surface": sf, "raw_surface": str(g.get("surface") or "").strip(),
                        "material": g.get("material"), "detail": g.get("detail"),
                        "declared_area": p.area})
        area_elev = float(data.get("elev_m") or 0.0)
        for fx in data.get("fixtures") or []:
            if not isinstance(fx, dict):
                continue
            fp = None
            if fx.get("poly"):
                fp = valid_poly(fx["poly"])
            elif fx.get("at") and isinstance(fx["at"], (list, tuple)) and len(fx["at"]) >= 2:
                ax, ay = float(fx["at"][0]), float(fx["at"][1])
                sz = fx.get("size_m") if isinstance(fx.get("size_m"), (list, tuple)) else [1.0, 1.0, 1.5]
                sx = max(float(sz[0]) if len(sz) >= 1 and sz[0] else 1.0, 0.5)
                sy = max(float(sz[1]) if len(sz) >= 2 and sz[1] else sx, 0.5)
                fp = Polygon([(ax - sx / 2, ay - sy / 2), (ax + sx / 2, ay - sy / 2),
                              (ax + sx / 2, ay + sy / 2), (ax - sx / 2, ay + sy / 2)])
            if fp is None or fp.is_empty:
                continue
            sz = fx.get("size_m") if isinstance(fx.get("size_m"), (list, tuple)) else []
            hz = float(sz[2]) if len(sz) >= 3 and sz[2] else 1.5
            fz0 = float(fx.get("elev_m") if fx.get("elev_m") is not None else area_elev)
            fid = fx.get("id") or fx.get("what") or "fixture"
            out.append({"id": f"fixture:{aid}/{fid}", "kind": "fixture", "area_id": aid,
                        "poly": fp, "z0": fz0, "z1": fz0 + hz,
                        "declared_h": hz, "declared_area": fp.area})
    return out


VEG_TYPES = ("tree", "tree_line", "hedge")


def owner(reg, x, y, z_m=None, tol=0.6, for_face=False, exclude_ground=False, exclude_skybox=False):
    """(x,y) 米落在哪个登记对象里。

    1) 按 tol 外扩缓冲收集命中对象，确保建筑外墙边界与微小误差不会无主；
    2) 对笔刷面（for_face=True），若同时命中建筑/地面与纯模型植被树带，优先归建筑/地面（不让树带抢楼面；
       仅命中树带时仍归树带，保证 brushtrees 坏样本照常被 N8 拦下）。
    3) 若 exclude_ground=True（用于高 > 0.6 m 竖直世界面），先排除 ground 候选再按面积取最小，
       既保留空地未登记围挡/横幅返回 None 报 N1，又避免紧贴铺地的已登记楼墙被更小地面抢走后无回退。
    4) 若 exclude_skybox=True（用于主图世界面），排除 place=='skybox' 对象，防止 3D 天空盒对象跨层抢占主图基础地面。
    5) 严格轮廓内命中优先（poly.distance(pt) <= 1e-3），仅无严格命中时再回退 tol 外扩缓冲，防止紧邻小轮廓靠缓冲抢走相邻大楼内部面。
    6) 同优先级多个时取面积最小的那个（共墙归小的）。"""
    pt = Point(x, y)

    def _z_matches(r):
        if z_m is None or r["z0"] - tol <= z_m <= r["z1"] + tol:
            return True
        for rbp, rb_pb, rbz in r.get("roof_box_zones") or ():
            if r["z0"] - tol <= z_m <= rbz + tol and (rb_pb.contains(pt) if tol == 0.6 else rbp.buffer(tol).contains(pt)):
                return True
        return False

    hits = [r for r in reg if _z_matches(r)
            and r.get("pb") is not None
            and (not exclude_ground or r["kind"] != "ground")
            and (not exclude_skybox or r.get("place") != "skybox")
            and (r["pb"].contains(pt) if tol == 0.6 else r["poly"].buffer(tol).contains(pt))]
    if not hits:
        return None
    if for_face:
        non_veg = [r for r in hits if not (r["kind"] == "scenery" and r.get("type") in VEG_TYPES)]
        if non_veg:
            hits = non_veg
        # Fixture never steals a wall face belonging to an overlapping structure or scenery object
        # (without altering existing structure-vs-ground priority for horizontal ground slabs).
        if any(r["kind"] in ("structure", "scenery") for r in hits):
            non_fx = [r for r in hits if r["kind"] != "fixture"]
            if non_fx:
                hits = non_fx
    strict = [r for r in hits if r["poly"].distance(pt) <= 1e-3]
    if strict:
        hits = strict
    return min(hits, key=lambda r: r["area"])


def _structure_facade_owner(reg, lo_u, hi_u, attach_tol_m=0.6, max_cantilever_m=3.5):
    """KIT-U46 极窄兜底：仅限 prop_static 外挑建筑立面挂件（雨棚/门廊/柱廊/阳台）。

    须同时满足：① 水平 AABB 距建筑轮廓 <= 0.6 m；② 整个水平包络超出建筑轮廓的最大外挑 <= 3.5 m；
    ③ 高度落在建筑 [z0 - 0.6, z1 + 1.5] 内。彻底堵死蹭边违建长廊洗白。
    """
    from shapely.geometry import box as shapely_box
    x0, y0, z0 = float(lo_u[0]) / U, float(lo_u[1]) / U, float(lo_u[2]) / U
    x1, y1, z1 = float(hi_u[0]) / U, float(hi_u[1]) / U, float(hi_u[2]) / U
    mbox = shapely_box(x0, y0, x1, y1)
    corners = (Point(x0, y0), Point(x1, y0), Point(x1, y1), Point(x0, y1))
    best = None
    for r in reg:
        if r.get("kind") != "structure" or r.get("poly") is None or r.get("place") == "skybox":
            continue
        if z0 < r["z0"] - 0.6 or z1 > r["z1"] + 1.5 or z1 < r["z0"] - 0.6 or z0 > r["z1"] + 1.5:
            continue
        poly = r["poly"]
        d_attach = poly.distance(mbox)
        if d_attach > attach_tol_m:
            continue
        max_out = max(poly.distance(c_pt) for c_pt in corners)
        if max_out > max_cantilever_m:
            continue
        key = (round(d_attach, 4), r["area"])
        if best is None or key < best[0]:
            best = (key, r)
    return best[1] if best is not None else None


def _nested_facade_owner(reg, own, o_m, lo_u, hi_u, attach_tol_m=0.6, max_cantilever_m=3.5):
    """KIT-U50 极窄细化：仅限 prop_static 挂在内嵌主体建筑外壁上的 3D 立面挂件。

    当外包大基底结构（own）因严格包含模型原点而抢走内嵌主体建筑（r_in）的 3D 外凸挂件时，
    仅在同时满足以下条件时将归属细化为 r_in（绝不动 owner() 笔刷面分支，零 N4/KIT-U41 回归）：
    ① r_in 为更小的嵌套主图 structure（r_in.area < own.area 且与 own 重叠面积 >= 0.8 * r_in.area）；
    ② 高度区间落在 r_in [z0 - 0.6, z1 + 1.5] 内；
    ③ 模型原点贴附 r_in 轮廓 <= 0.6 m，且距 r_in 边界严格比距 own 边界更近；
    ④ 整个模型水平包络超出 r_in 的最大外挑 <= 3.5 m（沿用 KIT-U46 防蹭边红线）。
    """
    if own is None or own.get("kind") != "structure" or own.get("poly") is None or own.get("place") == "skybox":
        return own
    pt = Point(o_m[0], o_m[1])
    out_bnd_d = own["poly"].boundary.distance(pt)
    x0, y0, z0 = float(lo_u[0]) / U, float(lo_u[1]) / U, float(lo_u[2]) / U
    x1, y1, z1 = float(hi_u[0]) / U, float(hi_u[1]) / U, float(hi_u[2]) / U
    corners = (Point(x0, y0), Point(x1, y0), Point(x1, y1), Point(x0, y1))
    best = None
    for r in reg:
        if r is own or r.get("kind") != "structure" or r.get("poly") is None or r.get("place") == "skybox":
            continue
        if r["area"] >= own["area"] or r["area"] <= 0:
            continue
        if z0 < r["z0"] - 0.6 or z1 > r["z1"] + 1.5 or z1 < r["z0"] - 0.6 or z0 > r["z1"] + 1.5:
            continue
        if r["poly"].intersection(own["poly"]).area < 0.8 * r["area"]:
            continue
        d_in = r["poly"].distance(pt)
        if d_in > attach_tol_m:
            continue
        if r["poly"].boundary.distance(pt) >= out_bnd_d:
            continue
        if max(r["poly"].distance(c_pt) for c_pt in corners) > max_cantilever_m:
            continue
        key = (round(d_in, 4), r["area"])
        if best is None or key < best[0]:
            best = (key, r)
    return best[1] if best is not None else own


def _dist_to_route(p, route):
    return p.distance(route) if route is not None else float("inf")


def _level_route(design):
    """整关主路线，地图坐标（米）。"""
    pts = []
    for a in design.areas.values():
        pts += [_shift_xy(design, p[0], p[1]) for p in (a["data"].get("route") or {}).get("main") or []]
    return LineString(pts) if len(pts) >= 2 else None


def outdoor_area(design):
    """室外地面面积 m²：各开放区 ground 多边形之和（水面也算：全写成水不能让场地这一层消失）。
    C7 用它决定要不要先到 G7。"""
    total = 0.0
    for a in design.areas.values():
        for g in a["data"].get("ground") or []:
            p = ground_polys(g)
            if p is not None and not p.is_empty:
                total += p.area
    return total


def missing_site(design):
    """哪些开放区还没写场地账（visible_extent / vista_sectors / views / ground.material 一项没写就算；scenery 由 kit detail area 逐条查）。"""
    out = []
    for a in design.areas.values():
        d = a["data"]
        why = []
        if d.get("visible_extent") is None:
            why.append("visible_extent")
        if not isinstance(d.get("vista_sectors"), list):
            why.append("vista_sectors")
        if not d.get("views"):
            why.append("views")
        if any(not str(g.get("material") or "").strip() for g in d.get("ground") or []):
            why.append("ground.material")
        if why:
            out.append((a["id"], why))
    return out


def _dec(c):
    return c.dec if callable(getattr(c, "dec", None)) else (lambda k: val({}, k))


def _opt(dec, key, default=None):
    """可选标准值：项目没写、模板也没有起始值时用 default（不能因为一条新加的账把整条检查抛崩）。"""
    from project import KitError
    try:
        v = val(dec, key)
    except (KeyError, KitError):
        return default
    return default if v is None else v


def _pick(points, limit):
    """采样点太多时均匀取：只取前 N 个会把场地另一半整片漏掉。"""
    n = len(points)
    if n <= limit:
        return list(points)
    step = n / float(limit)
    return [points[min(n - 1, int(i * step))] for i in range(limit)]


def _boundary_faces(tris, design):
    """哪些面是“设计写过的边界段”本身（场地边上的那道墙/栅栏）。

    边界是设计的一部分，不是无主的面；但它挡住的视线要穿过去再看一次：墙后面也得有东西。
    """
    import numpy as np
    out = np.zeros(tris.n, bool)
    if not tris.n:
        return out
    segs = []
    for a in design.areas.values():
        for s in a["data"].get("boundary") or []:
            if not s.get("from") or not s.get("to"):
                continue
            h = float(s.get("h_m") or 2.0)
            segs.append((_shift(design, LineString([s["from"], s["to"]])).buffer(0.8, cap_style=2), h))
    if not segs:
        return out
    idx = np.flatnonzero(tris.solid)
    pts = tris.ctr[idx] / U
    lo = tris.lo[idx] / U
    hi = tris.hi[idx] / U
    for k, j in enumerate(idx):
        p = Point(pts[k, 0], pts[k, 1])
        for poly, h in segs:
            if poly.contains(p) and (hi[k, 2] - lo[k, 2]) <= h + 1.0:
                out[j] = True
                break
    return out


def _all_vista(design, dec):
    """每个开放区自己的开阔声明：[(area 多边形, 扇区列表)]。

    不能把全部开放区的声明合在一起用：每个区各报 54°、方向错开，叠加起来就能盖满 360°，
    而单区的总量上限一条都没触发。一个采样点只认它所在那块开放区的声明。"""
    out = []
    for a in design.areas.values():
        area = a["data"].get("area")
        try:
            poly = _shift(design, valid_poly(Polygon(area))) if area and len(area) >= 3 else Polygon()
        except (TypeError, ValueError):
            poly = Polygon()
        out.append((poly, sector_list(a["data"].get("vista_sectors"), dec)))
    return out


def _vista_at(vista_by_area, x_m, y_m):
    """采样点（米）所在开放区的开阔声明；落在两区交界时取两边的并集（共用一段边界的开阔方向是同一个）。"""
    pt = Point(x_m, y_m)
    hit = [secs for poly, secs in vista_by_area if not poly.is_empty and poly.buffer(1.0).contains(pt)]
    return [s for secs in hit for s in secs]


SCENERY_PLAN = ("N7",)
SCENERY_GEO = ("N1", "N4", "N8")
SCENERY_VIEW = ("N2", "N3")
SCENERY_SURFACE = ("N6a",)
SCENERY_VISUAL = ("N5", "N6")
ALL_IDS = SCENERY_PLAN + SCENERY_GEO + SCENERY_VIEW + SCENERY_SURFACE + SCENERY_VISUAL
GROUPS = {"scenery_plan": SCENERY_PLAN, "scenery_geo": SCENERY_GEO, "scenery_view": SCENERY_VIEW,
          "scenery_surface": SCENERY_SURFACE, "scenery_visual": SCENERY_VISUAL}


class _Only:
    """只让本组负责的检查 id 落进报告；其余照算但不记（同一条射线服务四组，不能因为分组把工作做四遍）。"""

    def __init__(self, rep, want):
        self.rep, self.want = rep, set(want)

    def __getattr__(self, name):
        return getattr(self.rep, name)

    def add(self, cid, *a, **k):
        if cid in self.want:
            self.rep.add(cid, *a, **k)

    def ran(self, cid, n=1):
        if cid in self.want:
            self.rep.ran(cid, n)

    def object_checked(self, cid, obj):
        if cid in self.want:
            self.rep.object_checked(cid, obj)

    def inapplicable(self, cid, ev):
        if cid in self.want:
            self.rep.inapplicable(cid, ev)

    def uncovered(self, cid, obj, why):
        if cid in self.want:
            self.rep.uncovered(cid, obj, why)


def check(c, md, design, want=None):
    """N1–N8。`c` 是 verify 的 Ctx（或同样带 rep/dec 的替身）；`want` 是这一组负责的 id（默认全部）。"""
    import numpy as np
    dec = _dec(c)
    want = set(want or ALL_IDS)
    rep = _Only(c.rep, want)
    reg = getattr(c, "_scene_reg", None)
    if reg is None:
        reg = c._scene_reg = registry(design)
    tris = getattr(c, "_scene_tris", None)
    if tris is None:
        tris = c._scene_tris = Tris(md, reg)
    idx = getattr(c, "_scene_idx", None)
    if idx is None:
        idx = c._scene_idx = Index(tris)
    # 遮挡和归属：看得见的世界面与模型。天空面单独判“看到天”；工具面（playerclip、nodraw、trigger）两边都不算。
    occl = np.flatnonzero(tris.hitmask) if tris.n else np.zeros(0, np.int64)
    vista = _all_vista(design, dec)
    route = _level_route(design)
    blank = missing_site(design)
    if want & {"N1", "N2", "N3", "N4", "N8"}:
        if blank:
            # 设计还没写场地账：不判“建错了”，判“这一层还没法查”。G9 的覆盖完整性会拦住交付。
            why = "；".join(f"{aid} 缺 " + "、".join(miss) for aid, miss in blank[:6])
            for cid in sorted(want & {"N1", "N2", "N3", "N8"}):
                rep.uncovered(cid, "site", "设计还没写场地账：" + why)
            if "N4" in want:
                _tiers(c, rep, tris, reg, route, dec)
        else:
            pts, area_m2 = samples(md, design, dec)
            if not pts:
                for cid in sorted(want & {"N1", "N2", "N3", "N8"}):
                    rep.inapplicable(cid, "没有室外采样点：纯室内关")
            else:
                for cid in sorted(want & {"N1", "N2", "N8"}):
                    rep.ran(cid)
                _n1_n2(c, rep, tris, idx, occl, reg, vista, pts, area_m2, dec, design)
                _bands(c, rep, reg, pts, vista, route, dec)
                _reverse(c, rep, tris, reg, design, dec)
            _views(c, rep, tris, idx, occl, reg, design, dec)
            _tiers(c, rep, tris, reg, route, dec)
    if want & {"N5", "N6"}:
        if "N6" in want:
            _visual(c, rep, md, tris, reg, design, route, dec)
        if "N5" in want:
            _budget(c, rep, md, dec)
    if "N7" in want:
        _site_approval(c, rep, design, dec)


def _owner_at(tris, reg, j):
    """这个命中归谁：模型按 origin 记过，世界面按命中三角面的中心。"""
    o = tris.obj[j] if tris.obj else None
    if o is not None:
        if o.get("id"):
            return next((r for r in reg if r["id"] == o["id"]), None)
        return None
    c = tris.ctr[j] / U
    # 地面的高度带留了 3 m 给坡和台阶；但竖着的、高过 0.6 m 的面不是地面，是立在地上的墙/横幅/围挡。
    # 先从候选排除 ground 再回退到其余已登记对象：空地未登记围挡仍返回 None（N1 照报），
    # 紧贴铺地的已登记建筑外墙则回退归属建筑本体，不被更小铺地抢走后误判无主。
    is_tall_vert = bool(tris.vert[j]) and (tris.hi[j, 2] - tris.lo[j, 2]) / U > 0.6
    is_main_face = (tris.kind[j] == "face")
    o = owner(reg, c[0], c[1], c[2], for_face=is_main_face, exclude_ground=is_tall_vert, exclude_skybox=is_main_face)
    if o is None and is_main_face and is_tall_vert:
        # KIT-U42：仅在排除楼/景物/构件后无命中时，允许回退认领已登记抬高台基/立体台阶（is_elevated=True）
        # 的台面以下实心支撑侧壁；严格限定面顶 face_hi_z <= elev_m + 0.6（高出台面的违建挡墙仍返回 None 报 N1）。
        face_lo_z = float(tris.lo[j, 2]) / U
        face_hi_z = float(tris.hi[j, 2]) / U
        pt = Point(float(c[0]), float(c[1]))
        elev_hits = [
            r for r in reg
            if r["kind"] == "ground" and r.get("is_elevated") and r.get("pb") is not None
            and r.get("support_z0", r["z0"]) - 0.6 <= face_lo_z
            and face_hi_z <= float(r.get("elev_m", r["z0"] + 0.5)) + 0.6
            and r["pb"].contains(pt)
        ]
        if elev_hits:
            strict_e = [r for r in elev_hits if r["poly"].distance(pt) <= 1e-3]
            o = min(strict_e or elev_hits, key=lambda r: r["area"])
    return o


def _is_vertical_cover(ro, near_h: float) -> bool:
    """True when `ro` counts as valid tall vertical enclosure in N2:
    either a non-ground registered object with height >= near_h, OR a registered elevated
    platform/grand-steps solid ground (is_elevated=True) rising >= near_h above area base elevation."""
    if ro is None:
        return False
    if ro["kind"] != "ground":
        return (ro["z1"] - ro["z0"]) >= near_h
    return bool(ro.get("is_elevated")) and float(ro.get("elev_rel") or 0.0) >= near_h


def _n1_n2(c, rep, tris, idx, occl, reg, vista, pts, area_m2, dec, design):
    """N1 归属、N2 虚空。两件事一起算：同一条射线本来就同时回答“这是什么”和“这里有没有底”。"""
    import numpy as np
    need = int(val(dec, "scene_outdoor_min_samples"))
    per = float(val(dec, "scene_outdoor_sample_area_m2"))
    rep.object_checked("N1", "outdoor")
    if len(pts) < need:
        rep.add("N1", f"室外采样点只有 {len(pts)} 个，少于 {need}", "室外面积大却几乎没有采样，等于整片场地没人查。",
                "检查开放区 data.area 和地面多边形坐标。", extra={"samples": len(pts)})
    if area_m2 and len(pts) * per < area_m2:
        rep.add("N1", f"每 {per:g} m² 不到一个采样点（{area_m2:.0f} m² → {len(pts)} 个）",
                "采样太稀时边角上的空洞查不出来。", "扩大开放区采样或核对场地范围。", extra={"area_m2": round(area_m2)})
    reach = float(val(dec, "scene_extent_min_m")) * 2 * U
    near_h = float(val(dec, "scene_near_band_min_h_m"))
    # 三类面分开看：
    #   owned    设计登记过的东西（结构体、景物、地面）——正常内容；
    #   edge     设计写了边界段的那道墙/栅栏——合法，但视线要穿过去再看一次：墙后面也得有东西；
    #   stray    两边都不是：设计里没有的墙。它不是“这里到头了”，是设计漏写。
    edge = getattr(c, "_scene_edge", None)
    if edge is None:
        edge = c._scene_edge = _boundary_faces(tris, design)
    owned = np.array([_owner_at(tris, reg, j) is not None for j in range(tris.n)], bool) if tris.n else np.zeros(0, bool)
    # 模型也算“看得见的面”：没登记的集装箱、广告牌围一圈，既是遮挡也是画面内容，不能因为
    # 它来自 .mdl 就当成“没有这个东西”。模型高度不到 scene_near_band_min_h_m 的（矿泉水瓶）
    # 不算，给生成线留出自由摆小饰物的余地。
    tall_model = np.array([k in ("face", "model") for k in tris.kind], bool) if tris.n else np.zeros(0, bool)
    if tris.n:
        short = tall_model & (tris.hi[:, 2] - tris.lo[:, 2] < float(val(dec, "scene_near_band_min_h_m")) * U)
        tall_model &= ~short
    stray = tall_model
    stray &= ~owned & ~edge
    any_edge = bool(edge.any())
    vert_reach_u = float(val(dec, "scene_vertical_reach_m")) * U
    near_h_u = near_h * U
    reg_by_id = {r["id"]: r for r in reg}
    is_world = getattr(tris, "is_world", None)
    if is_world is None:
        is_world = np.array([k in ("face", "sky") for k in tris.kind], bool) if tris.n else np.zeros(0, bool)
    if tris.n and bool(is_world.any()):
        w_lo = tris.lo[is_world].min(axis=0)
        w_hi = tris.hi[is_world].max(axis=0)
        world_diag_u = math.hypot(float(w_hi[0] - w_lo[0]), float(w_hi[1] - w_lo[1]))
    else:
        world_diag_u = 0.0
    real_reach = max(reach, world_diag_u + 64.0 * U)
    skybox_reach = max(real_reach, 3000.0 * U)
    step_now = str(getattr(c, "step", "G9") or "G9").upper()
    defer_skybox_g7 = step_now in ("G5", "G6")
    skybox_planned = (
        [r for r in reg if (r.get("place") == "skybox" or r.get("tier") == "sky")
         and not r["poly"].is_empty and (r["z1"] - r["z0"]) >= near_h]
        if defer_skybox_g7 else []
    )
    deferred_skybox_ids: set[str] = set()
    bad_void, bad_unowned, bad_wall, bad_sector = [], [], [], []
    for p in _pick(pts, 600):
        secs = _vista_at(vista, p[0] / U, p[1] / U)
        near = np.intersect1d(idx.near(p[0], p[1], reach), occl)
        inner = near[~edge[near]] if any_edge else near
        d, hit = cast(tris, near, p, reach)
        d2, hit2 = cast(tris, inner, p, reach) if any_edge else (d, hit)
        w_near = None
        w_inner = None
        m_near = None
        w_near_up = None
        w_inner_up = None
        m_near_up = None

        def _ensure_real_ctx():
            nonlocal w_near, w_inner, m_near, w_near_up, w_inner_up, m_near_up
            if w_near is not None:
                return
            pz = float(p[2])
            full_near = np.intersect1d(idx.near(p[0], p[1], real_reach), occl) if real_reach > reach else near
            full_inner = full_near[~edge[full_near]] if any_edge else full_near
            wn = full_near[is_world[full_near]] if len(full_near) else np.zeros(0, np.int64)
            w_near = wn[(tris.lo[wn, 2] <= pz + 1.0) & (tris.hi[wn, 2] >= pz - 1.0)] if len(wn) else wn
            w_near_up = wn[tris.hi[wn, 2] >= pz - 1.0] if len(wn) else wn
            wi = full_inner[is_world[full_inner]] if len(full_inner) else np.zeros(0, np.int64)
            w_inner = wi[(tris.lo[wi, 2] <= pz + 1.0) & (tris.hi[wi, 2] >= pz - 1.0)] if len(wi) else wi
            w_inner_up = wi[tris.hi[wi, 2] >= pz - 1.0] if len(wi) else wi
            mn = _near_models(tris, p, real_reach, skip_trans=True)
            if len(mn):
                keep = np.array([not _is_n2_passable_ground_model(tris.models[int(mi)], reg_by_id, near_h_u) for mi in mn], bool)
                mn = mn[keep]
            m_near_up = mn[tris.model_hi[mn, 2] >= pz - 1.0] if len(mn) else mn
            m_near = m_near_up[(tris.model_lo[m_near_up, 2] <= pz + 1.0)] if len(m_near_up) else m_near_up

        def _real_ray(deg, use_inner=False, pitch_deg=0.0):
            _ensure_real_ctx()
            rad = math.radians(deg)
            if pitch_deg:
                pr = math.radians(pitch_deg)
                cp, sp = math.cos(pr), math.sin(pr)
                u_dir = np.array([math.cos(rad) * cp, math.sin(rad) * cp, sp], float)
                w_idx = w_inner_up if use_inner else w_near_up
                m_idx = m_near_up
            else:
                u_dir = np.array([math.cos(rad), math.sin(rad), 0.0], float)
                w_idx = w_inner if use_inner else w_near
                m_idx = m_near
            rd, rkind, ro, rmat = _ray_real(tris, w_idx, m_idx, p, u_dir, real_reach, reg, reg_by_id)
            if rkind in (None, "sky"):
                sd, so = _ray_skybox(tris, p, u_dir, skybox_reach, reg_by_id)
                if so is not None and (so["z1"] - so["z0"]) >= near_h:
                    return sd, "skybox", so, "skybox"
                if skybox_planned and pitch_deg == 0.0:
                    px_m, py_m = float(p[0]) / U, float(p[1]) / U
                    rm_max = skybox_reach / U
                    seg2d = LineString([(px_m, py_m), (px_m + math.cos(rad) * rm_max, py_m + math.sin(rad) * rm_max)])
                    pt2d = Point(px_m, py_m)
                    best_sd, best_sr = float("inf"), None
                    for sr in skybox_planned:
                        if not seg2d.intersects(sr["poly"]):
                            continue
                        d_m = pt2d.distance(seg2d.intersection(sr["poly"]))
                        if d_m < best_sd:
                            best_sd, best_sr = d_m, sr
                    if best_sr is not None:
                        deferred_skybox_ids.add(best_sr["id"])
                        return best_sd * U, "skybox_deferred", best_sr, "skybox_g7"
            return rd, rkind, ro, rmat

        def _real_band(deg, use_inner=False, for_sector=False):
            """Probe 0° eye-level first, then 3° and 6° within EL_BAND=(0°,20°) when 0° misses
            through tree-trunk gaps or hits a low foreground prop/fixture base."""
            last = (float("inf"), None, None, "")
            hit_elev_ground = False
            for ptch in (0.0, 3.0, 6.0):
                rd, rkind, ro, rmat = _real_ray(deg, use_inner=use_inner, pitch_deg=ptch)
                last = (rd, rkind, ro, rmat)
                if rkind == "face" and ro is not None and ro["kind"] == "ground" and ro.get("is_elevated"):
                    hit_elev_ground = True
                if rkind in ("face", "model", "skybox", "skybox_deferred") and ro is not None:
                    if not for_sector:
                        return rd, rkind, ro, rmat
                    if _is_vertical_cover(ro, near_h) and rd <= vert_reach_u:
                        # For fixture brush bases (e.g. a 1.2 m boulder under a 3 m statue group),
                        # only count as tall vertical cover if the hit itself is >= near_h or a tall model;
                        # otherwise keep probing 3°/6° above it to verify the tall building/tree behind.
                        if ro["kind"] == "fixture" and rkind == "face" and ptch == 0.0:
                            continue
                        return rd, rkind, ro, rmat
            # KIT-U42：仅当 0°/3°/6° 被已登记抬高台基/立体台阶侧壁挡住时，在 EL_BAND=(0°, 20°) 内补探 10°/15° 越台基验证后方真实高物。
            if for_sector and hit_elev_ground:
                for ptch in (10.0, 15.0):
                    rd, rkind, ro, rmat = _real_ray(deg, use_inner=use_inner, pitch_deg=ptch)
                    last = (rd, rkind, ro, rmat)
                    if rkind in ("face", "model", "skybox", "skybox_deferred") and _is_vertical_cover(ro, near_h) and rd <= vert_reach_u:
                        return rd, rkind, ro, rmat
            return last

        void, unowned, wall = 0, 0, 0
        degs, unowned_degs, wall_degs = [], [], []
        vert = np.zeros(360, bool)
        for i in range(360):
            j = int(hit[i])
            jj = j
            if j >= 0 and any_edge and bool(edge[j]):
                # 设计写的边界：不算没出处，但墙后面不能是空的
                wall += 1
                wall_degs.append(i)
                jj = int(hit2[i])
                if jj < 0 or tris.kind[jj] == "sky" or not owned[jj]:
                    if not in_sectors(i, secs):
                        rd, rkind, ro, _ = _real_band(i, use_inner=True, for_sector=False)
                        if rkind in ("face", "model", "skybox", "skybox_deferred") and ro is not None:
                            if _is_vertical_cover(ro, near_h) and rd <= vert_reach_u:
                                vert[i] = True
                        else:
                            void += 1
                            degs.append(i)
                    continue
            elif j < 0:
                if not in_sectors(i, secs):
                    rd, rkind, ro, _ = _real_band(i, use_inner=False, for_sector=False)
                    if rkind in ("face", "model", "skybox", "skybox_deferred") and ro is not None:
                        if _is_vertical_cover(ro, near_h) and rd <= vert_reach_u:
                            vert[i] = True
                    else:
                        void += 1
                        degs.append(i)
                continue
            elif tris.kind[j] == "sky":
                if not in_sectors(i, secs):
                    rd, rkind, ro, _ = _real_band(i, use_inner=False, for_sector=False)
                    if rkind in ("face", "model", "skybox", "skybox_deferred") and ro is not None:
                        if _is_vertical_cover(ro, near_h) and rd <= vert_reach_u:
                            vert[i] = True
                    else:
                        void += 1
                        degs.append(i)
                continue
            elif stray[j]:
                unowned += 1
                unowned_degs.append(i)
                continue
            o = _owner_at(tris, reg, jj)
            if o is None:
                continue
            if _is_vertical_cover(o, near_h) and d2[i] <= vert_reach_u:
                vert[i] = True
        if void:
            bad_void.append((void, p, degs))
        if unowned:
            bad_unowned.append((unowned, p, unowned_degs))
        if wall:
            bad_wall.append((wall, p, wall_degs))
        # 声明过的开阔方位（有照片、有理由、有总量上限）在这条“竖物体撑住视线”的账上算已交代：
        # 不然任何合法的江面、广场尽头都必然报缺口，逼生成线往开阔处堆东西。
        for i in range(360):
            if not vert[i] and in_sectors(i, secs):
                vert[i] = True
        def _sector_stats(arr):
            w, r = 0, 0
            for v in arr:
                if v:
                    w = max(w, r)
                    r = 0
                else:
                    r += 1
            return float(arr.mean()), max(w, r)
        cov, worst = _sector_stats(vert)
        min_cov = float(val(dec, "scene_sector_cover_min"))
        max_gap = float(val(dec, "scene_sector_gap_max_deg"))
        if cov < min_cov or worst > max_gap:
            # 1D 投影未达标时，用真实 3D 眼高及微仰角（0°/3°/6°）射线（世界面 + 真实模型网格）复核未覆盖方位，
            # 避免近处高冠树干下缝、低矮前景道具底座、挑檐顶板或透明栅栏遮死后方真实建筑。
            for i in np.flatnonzero(~vert):
                i = int(i)
                j = int(hit[i])
                use_in = bool(j >= 0 and any_edge and bool(edge[j]))
                rd, rkind, ro, _ = _real_band(i, use_inner=use_in, for_sector=True)
                if rkind in ("face", "model", "skybox", "skybox_deferred") and _is_vertical_cover(ro, near_h) and rd <= vert_reach_u:
                    vert[i] = True
            cov, worst = _sector_stats(vert)
        if cov < min_cov or worst > max_gap:
            gap_degs = [int(i) for i in np.flatnonzero(~vert)]
            bad_sector.append((p, cov, worst, gap_degs))
    if bad_unowned:
        bad_unowned.sort(key=lambda r: -r[0])
        for n, p, udegs in bad_unowned:
            rep.object_checked("N1", f"@{p[0] / U:.0f},{p[1] / U:.0f}")
            rep.add("N1", f"视点（{p[0] / U:.0f}, {p[1] / U:.0f} 米处）有 {n} 度的画面没有出处",
                    "画面里有面，但设计数据里没有对应的结构体、景物或地面分区。",
                    "把这块面登记成景物/结构体（位置、尺寸、材质、颜色），或者按设计删掉；不要用一块大平面顶替。",
                    where=list(p), extra={"degrees": n, "at_deg": int(udegs[0]), "degs": udegs})
    if bad_void:
        bad_void.sort(key=lambda r: -r[0])
        for n, p, degs in bad_void:
            rep.add("N2", f"视点（{p[0] / U:.0f}, {p[1] / U:.0f} 米处）有 {n} 度的方位看到天空盒/虚空，那里没声明敞开",
                    "这个方向没有任何东西撑着视线：设计没登记内容，也没写“这里本来就开阔”。",
                    "设计线在这个方位登记内容（树带、楼、地形、围挡），或写进 vista_sectors 并给照片和理由。",
                    where=list(p), extra={"degrees": n, "at_deg": int(degs[0]), "degs": degs})
    bad_sector.sort(key=lambda r: (-r[2], r[1]))
    for p, cov, gap, gdegs in bad_sector:
        rep.add("N2", f"视点（{p[0] / U:.0f}, {p[1] / U:.0f} 米处）的视野只有 {cov:.0%} 由登记的高物体撑住，最大缺口 {gap}°",
                "登记的物体撑不住整圈视线时，剩下的方位实际是空的；缺口越大，越容易看见虚空。",
                "在这个方位补登记（树列、楼、地形、围挡），或把这一段写成 vista 并给照片。",
                where=list(p), extra={"cover": round(cov, 3), "gap": gap, "gap_degs": gdegs[:60]})
    if deferred_skybox_ids:
        shown = "、".join(sorted(deferred_skybox_ids)[:6]) + ("…" if len(deferred_skybox_ids) > 6 else "")
        rep.notes.append(f"N2（{step_now}）：{len(deferred_skybox_ids)} 项归属 G7 的 3D 天空盒对象暂按待建记待，待 G7 天空盒复验（{shown}）")


def _bands(c, rep, reg, pts, vista, route, dec):
    """N2 的纵深账：25/60/120/150 m 每一段都要有登记的高物体，近段只认楼和树带。"""
    bands = [float(x) for x in val(dec, "scene_depth_bands_m")]
    seg_min = float(val(dec, "scene_segment_min_deg"))
    near_min = float(val(dec, "scene_near_band_min_deg"))
    near_h = float(val(dec, "scene_near_band_min_h_m"))
    objs = [r for r in reg if r["kind"] in ("structure", "scenery") and not r["poly"].is_empty and (r["z1"] - r["z0"]) >= near_h]
    # KIT-U42：识别真宽大开阔广场/草坪（单开放区合法带材质非水连通地面面积 >= 2000 m² 且最大内切圆直径 >= 40 m）。
    # 狭长街道/普通院落无法容下直径 40 m 内切圆，绝不触发；且广场点仅在 25–60 m 第二环带已有合法围合时放行 0–25 m 首段。
    # KIT-U54：识别超大礼仪广场（单开放区合法带材质非水连通地面面积 >= 8000 m² 且最大内切圆直径 >= 100 m，即 buffer(-50 m) 非空）。
    # 仅在 60–120 m 第三环带已有真实有效围合时，允许 60–120 m 承接 0–25 m 与 25–60 m（0–60 m）；
    # 中型广场（内切径 < 100 m）、狭长道路及四周无围合空地仍 100% 硬拦。
    # KIT-U56：识别开阔水面上的可站立浅水点（本关合法带材质连通水面——深水+浅水并集面积 >= 2000 m² 且内切圆直径 >= 40 m，
    # 即 buffer(-20 m) 非空）；仅当采样点在 25–60 m 第二环带已有真实有效围合时，允许 25–60 m 承接 0–25 m 首段；
    # 窄河沟、小水池（内切径 < 40 m）及四周无围合空湖仍 100% 硬拦。
    broad_plazas = []
    mega_plazas = []
    open_waters = []
    by_area_g: dict[str, list] = {}
    water_polys: list = []
    for r in reg:
        if r["kind"] != "ground" or not r.get("material") or r["poly"].is_empty:
            continue
        if r.get("surface") == "water":
            water_polys.append(r["poly"])
        else:
            by_area_g.setdefault(str(r.get("area_id") or ""), []).append(r["poly"])
    min_plaza_r = max(15.0, float(bands[0]) * 0.8) if bands else 20.0
    min_mega_r = max(50.0, float(bands[1]) * 0.8) if len(bands) > 1 else 50.0
    min_water_r = max(20.0, float(bands[0]) * 0.8) if bands else 20.0
    for gpolys in by_area_g.values():
        gu = unary_union(gpolys)
        comps = list(gu.geoms) if hasattr(gu, "geoms") else [gu]
        for comp in comps:
            if comp.geom_type == "Polygon" and comp.area >= 2000.0 and not comp.buffer(-min_plaza_r).is_empty:
                broad_plazas.append(comp)
                if comp.area >= 8000.0 and not comp.buffer(-min_mega_r).is_empty:
                    mega_plazas.append(comp)
    if water_polys:
        wu = unary_union(water_polys)
        w_comps = list(wu.geoms) if hasattr(wu, "geoms") else [wu]
        for comp in w_comps:
            if comp.geom_type == "Polygon" and comp.area >= 2000.0 and not comp.buffer(-min_water_r).is_empty:
                open_waters.append(comp)
    broad_plaza_union = unary_union(broad_plazas) if broad_plazas else None
    mega_plaza_union = unary_union(mega_plazas) if mega_plazas else None
    open_water_union = unary_union(open_waters) if open_waters else None
    bad = []
    for p in _pick(pts, 200):
        q = Point(p[0] / U, p[1] / U)
        rings = [q.buffer(far, quad_segs=16) for far in bands]
        band_hit_ok = []
        for k, far in enumerate(bands):
            near = 0.0 if k == 0 else bands[k - 1]
            ring = rings[0] if k == 0 else rings[k].difference(rings[k - 1])
            hits = []
            for o in objs:
                d = o["poly"].distance(q)
                if d > far:
                    continue
                # 按真实类型先滤再求交，避免无谓多边形运算
                kind = o.get("type") or ("building" if o["kind"] == "structure" else "")
                if k <= 1 and kind not in ("building_row", "building", "tree_line"):
                    continue
                if k == 0:
                    deg = 180.0 if d <= 1e-6 else angle_deg(
                        max(o["poly"].bounds[2] - o["poly"].bounds[0], o["poly"].bounds[3] - o["poly"].bounds[1]), d
                    )
                else:
                    if not o["poly"].intersects(ring):
                        continue
                    part = o["poly"].intersection(ring)
                    if part.is_empty:
                        continue
                    # 仅对落在本环带内的实际部分计角宽（防止只伸进 0.5 m 边角就糊弄过去；横跨环带的整栋楼/树林则如实计入）
                    pb = part.bounds
                    w = max(pb[2] - pb[0], pb[3] - pb[1])
                    d_eff = max(near, part.distance(q))
                    deg = angle_deg(w, d_eff)
                if k <= 1:
                    if seg_min <= 0 or deg < near_min:
                        continue
                elif deg < seg_min:
                    continue
                hits.append(o["id"])
            band_hit_ok.append(bool(hits))
        in_broad_plaza = broad_plaza_union is not None and broad_plaza_union.contains(q)
        in_mega_plaza = mega_plaza_union is not None and mega_plaza_union.contains(q)
        in_open_water = open_water_union is not None and open_water_union.contains(q)
        for k, far in enumerate(bands):
            if band_hit_ok[k]:
                continue
            if k == 0 and (in_broad_plaza or in_open_water) and len(band_hit_ok) > 1 and band_hit_ok[1]:
                continue
            if k in (0, 1) and in_mega_plaza and len(band_hit_ok) > 2 and band_hit_ok[2]:
                continue
            near = 0.0 if k == 0 else bands[k - 1]
            # 这一整圈环带一件登记的高物体都没有：开阔声明有总量上限，撑不住整圈，所以不豁免
            bad.append((q, near, far))
    for q, near, far in bad:
        rep.add("N2", f"视点（{q.x:.0f}, {q.y:.0f} 米处）{near:g}–{far:g} m 这一段没有任何登记的高物体",
                "只判最远那一层会漏掉中间几百米全空：远景有楼，近处仍然是空的。",
                "设计线在这一段登记内容（行道树、路对面的楼、树带、地形）；确实开阔就写 vista 并给照片。",
                where=[q.x * U, q.y * U, 64.0], extra={"band": [near, far]})


def _tiers(c, rep, tris, reg, route, dec):
    """N4：档位和距离对得上，单对象面数和材质在上限内，整关远景面数在上限内。"""
    if route is None:
        return
    import numpy as np
    bands = [float(x) for x in val(dec, "scene_depth_bands_m")]
    caps = {t: _opt(dec, f"{t}_object_brushsides_max") for t in TIERS}
    mats_max = val(dec, "object_materials_max") or {}
    tol_h = float(val(dec, "scene_size_tol"))
    tol_a = float(val(dec, "scene_footprint_tol"))
    # 按面归属，不按笔刷中心：一支跨过半个场地的巨型笔刷不能把整片算给一个对象。
    is_face = np.array([k == "face" for k in tris.kind], bool) if tris.n else np.zeros(0, bool)
    per = {}
    for j in np.flatnonzero(is_face):
        j = int(j)
        cc = tris.ctr[j] / U
        o = owner(reg, cc[0], cc[1], cc[2], for_face=True, exclude_skybox=True)
        if o is None:
            continue
        # 公共地基/地面水平面（位于地面标高带且不高于 0.5 m）不计入建筑/景物本体的笔刷面数、材质与外包盒，
        # 防止下方基础土面拉爆 far/sky 景物面数或建筑占地面积（竖直面与 z > 0.5 m 高面仍严格计入，不放水 brushtrees）。
        if o["kind"] in ("structure", "scenery") and abs(tris.nz[j]) > 0.7 and cc[2] <= 0.5:
            continue
        row = per.setdefault(o["id"], {"fids": set(), "mats": set(), "lo": None, "hi": None, "o": o})
        row["fids"].add(tris.fid[j])
        if not str(tris.mat[j]).startswith("tools/"):
            row["mats"].add(str(tris.mat[j]).lower())
        lo, hi = tris.lo[j], tris.hi[j]
        row["lo"] = lo.copy() if row["lo"] is None else np.minimum(row["lo"], lo)
        row["hi"] = hi.copy() if row["hi"] is None else np.maximum(row["hi"], hi)
    for row in per.values():
        row["sides"] = len(row["fids"])
    far_sides = 0
    for o in reg:
        if o["kind"] not in ("structure", "scenery") or o["poly"].is_empty:
            continue
        d = o["poly"].distance(route)
        want = tier_for(d, bands)
        # D1 结构体分级没有 mid 档（仅可进入/外立面/远景/省略）：未显式写 tier 的“外立面/远景”结构体按到主路线距离
        # 自动映射有效档位（skybox→sky，主图按 near/mid/far，不含 play），仍严格执行该档位的面数与材质上限。
        eff_tier = o["tier"]
        if o["kind"] == "structure" and o.get("grade") in ("外立面", "远景") and not o.get("explicit_tier"):
            eff_tier = "sky" if o.get("place") == "skybox" else want
        # `play` 不是随便自报的档：它意味着路线穿过、可进入、或地标。远处的树带写成 play，
        # 就能拿到 play 的单对象上限（几千面）和材质上限，分级等于没写。
        if eff_tier == "play":
            exempt = o["kind"] == "structure" and (o.get("grade") == "可进入" or o.get("landmark"))
            if not exempt and d > bands[0]:
                rep.add("N4", f"{o['id']} 写的是 play 档，但它离主路线 {d:.0f} m（play 只用于路线穿过、可进入或地标）",
                        "play 档的单对象面数和材质上限最高；远处的东西自报 play 等于跳过分级。",
                        f"改成 {want}；可进入的楼和地标才用 play。", extra={"d_m": round(d, 1), "tier": "play"})
                continue
        if eff_tier not in ("play", "sky") and eff_tier != want:
            rep.add("N4", f"对象 {o['id']} 写的是 {eff_tier} 档，但它离路线 {d:.0f} m，应当是 {want}",
                    "档位决定允许的做法和面数；写错档位等于把远处的做法用在近处，或者反过来白花面数。",
                    f"改成 {want}，或者把它真的挪到 {eff_tier} 档的距离上。", extra={"d_m": round(d, 1), "tier": eff_tier})
            continue
        row = per.get(o["id"])
        cap = caps.get(eff_tier)
        if row and cap and row["sides"] > float(cap):
            rep.add("N4", f"{o['id']} 是 {eff_tier} 档，却有 {row['sides']} 个笔刷面，超过 {float(cap):.0f}",
                    "远处一件东西花掉的面数不会变成画面，只会变成编译时间和帧率。",
                    "远处用单盒加立面贴图；窗框、栏杆、雨棚这些只在近处做。", extra={"sides": row["sides"]})
        if eff_tier == "far" and row:
            far_sides += row["sides"]
        if row and eff_tier in mats_max and len(row["mats"]) > int(mats_max[eff_tier]):
            rep.add("N4", f"{o['id']} 是 {eff_tier} 档，用了 {len(row['mats'])} 种材质，上限 {mats_max[eff_tier]}",
                    "材质种数直接变成 draw call；远处每种多一个材质，整关就多一批。",
                    "远处合并材质；立面贴图把窗格、砖缝画进去。", extra={"materials": sorted(row["mats"])[:8]})
        if o["kind"] == "structure" and o.get("declared_h") and row and row["lo"] is not None:
            # tris.V 是 Hammer 单位：比之前先折成米，否则一条 12 m 的墙会被报成 472 m。
            h = float(row["hi"][2] - row["lo"][2]) / U
            want_h = max(float(o["declared_h"]), float(o.get("struct_design_h") or 0.0))
            if abs(h - want_h) / want_h > tol_h:
                rep.add("N4", f"{o['id']} 设计高 {want_h:.1f} m，地图里量到 {h:.1f} m",
                        "体量和设计不符时，视点算出来的角宽、遮挡关系全都不成立。",
                        "按设计的层数和层高建；要改体量先改设计。", extra={"built_h": round(h, 2)})
            a = float((row["hi"][0] - row["lo"][0]) * (row["hi"][1] - row["lo"][1])) / (U * U)
            want_a = float(o.get("declared_bbox_area") or 0)
            if want_a and abs(a - want_a) / want_a > tol_a:
                rep.add("N4", f"{o['id']} 设计外包盒 {want_a:.0f} m²，地图里量到 {a:.0f} m²",
                        "体量变化超过容差通常意味着外形被简化成盒子或者被放大；视点算出来的角宽会跟着错。",
                        "按设计轮廓建；简化也要在容差内。", extra={"built_area": round(a)})
    # far 组上限按“每 100 m 边界”给。项目可能把这条写成 [每多少米, 上限] 或直接写一个数；
    # 前者取上限，后者就按每 100 m 的同一个数用。
    fg = val(dec, "far_group_brushsides_max") or [100, 240]
    per_100 = float(fg[1] if isinstance(fg, (list, tuple)) else fg)
    n100 = max(1.0, route.length / 100.0)
    if far_sides / n100 > per_100:
        rep.add("N4", f"far 档合计 {far_sides} 个笔刷面，每 100 m 边界 {far_sides / n100:.0f}，上限 {per_100:.0f}",
                "远景是整关面数最容易失控的地方：一栋远景楼做成实体就会翻倍。",
                "远景一律单盒加带窗格的立面贴图，不做窗洞、不做阳台。", extra={"far_sides": far_sides})


def _reverse(c, rep, tris, reg, design, dec):
    """N8 反向账：设计写的每一件都要在图上找得到，件数对得上。只查“图上有出处”会把空场地全放过。"""
    import numpy as np
    tol = float(_opt(dec, "scene_instances_tol", 0.2))
    has_deliv = False
    try:
        from project import level_dir as _ld
        has_deliv = (_ld(int(c.level)) / "deliverables.json").exists()
    except Exception:
        has_deliv = False
    faces = {}
    is_face = np.array([k == "face" for k in tris.kind], bool) if tris.n else np.zeros(0, bool)
    for j in np.flatnonzero(is_face):
        j = int(j)
        o = _owner_at(tris, reg, j)
        if o is not None:
            faces.setdefault(o["id"], set()).add(tris.fid[j])
    inst = {}
    for o in tris.obj:
        if o and o.get("id"):
            inst.setdefault(o["id"], set()).add(tuple(o["origin"]))
    for r in reg:
        if r["kind"] not in ("structure", "scenery") or r.get("tier") == "sky" or r.get("place") == "skybox":
            continue
        if r.get("no_footprint"):
            rep.add("N8", f"{r['id']} 没写占地（footprint_m）", "没有占地就没法核它建没建、在哪、多大。",
                    "在结构体里写 footprint_m，或在开放区里写它落在哪。")
            continue
        n_f, n_i = len(faces.get(r["id"], ())), len(inst.get(r["id"], ()))
        want = max(1, int(r.get("count") or 1))
        if not n_f and not n_i:
            rep.add("N8", f"设计登记了 {r['id']}（{r.get('type') or '结构体'}），地图里这个位置既没有面也没有模型",
                    "账上有、图上没有：这是“设计写了、生成线没做”，比多摆一件东西严重得多。",
                    "按设计的位置、尺寸、材质建出来；不要用远处的墙或别的东西顶替。",
                    extra={"declared_m2": round(r.get("declared_area") or 0)})
            continue
        # 写了 count 的成组景物（树、树带、车、停车位）按件数核：拿笔刷捏一整块“树带”时模型件数是 0，
        # 原来 `n_i and …` 直接跳过，24 棵树变成一堵绿墙也过。
        countable = r["kind"] == "scenery" and (r.get("count") or 1) > 1
        gtol = r.get("group_tol") if isinstance(r.get("group_tol"), dict) else None
        if gtol and "min_ratio" in gtol:
            min_need = max(1, int(math.ceil(want * float(gtol["min_ratio"]))))
        elif has_deliv:
            min_need = want
        else:
            min_need = want * (1 - tol)
        if countable and n_i < min_need:
            rep.add("N8", f"{r['id']} 设计写了 {want} 件（最低要求 {min_need:g} 件），地图里只找到 {n_i} 件",
                    "一棵巨型树、或者一整块笔刷捏的“树带”，能盖满冠幅，但盖不住“这里该有这么多件”。",
                    "按设计的件数和间距逐件摆模型；密度不够就用更省面的模型，不是少摆、不是用笔刷顶替。",
                    extra={"want": want, "found": n_i, "brush_faces": n_f})
    for a in design.areas.values():
        for s in a["data"].get("boundary") or []:
            if (s.get("boundary_kind") != "fence") or (s.get("cross") or {}).get("sight") != "through":
                continue
            if s.get("from") and s.get("to"):
                _fence_through(c, rep, tris, s, design)


def _fence_through(c, rep, tris, seg, design):
    """N8：写了“视线能看穿”的栅栏，不许拿实心墙顶替。从里侧平视穿过去，看有没有被挡住。"""
    import numpy as np
    a = np.array(seg["from"], float)
    b = np.array(seg["to"], float)
    length = float(np.linalg.norm(b - a))
    if length < 2.0:
        return
    u = (b - a) / length
    nrm = np.array([-u[1], u[0]])
    solid = np.flatnonzero(tris.solid) if tris.n else np.zeros(0, np.int64)
    if not len(solid):
        return
    # 沿段每 1 m、两种眼高各探一次：固定五个点只要在那几处留缝就能骗过去。
    # 栅栏的立柱、横杆会挡住一部分；挡住比例超过 fence_blocked_max 就是实心墙。
    n = max(5, int(length))
    total, blocked = 0, 0
    for t in [(i + 0.5) / n for i in range(n)]:
        mid = a + u * (length * t)
        for h in (0.6, 1.4):
            for side in (1.0, -1.0):
                p = mid - nrm * 1.5 * side
                eye = np.array(design.area_pt(p[0], p[1]), float) + np.array([0.0, 0.0, h * U])
                direction = np.array([nrm[0] * side, nrm[1] * side, 0.0])
                d, k = _ray(tris, solid, eye, direction, 3.0 * U)
                total += 1
                blocked += bool(k >= 0 and d / U < 2.6)
    share = blocked / max(total, 1)
    if share > float(val(_dec(c), "fence_blocked_max")):
        rep.add("N8", f"边界段 {seg.get('id')} 写的是“视线能看穿”的栅栏，地图里 {share:.0%} 的视线都被实心面挡住",
                "拿实心墙当栅栏：玩家看不见外面，设计写的“能看穿”不成立，墙后面有没有东西也查不出来。",
                "按设计做栅栏（立柱加横杆，留出透空），或者把设计改成墙并写清墙后面是什么。",
                where=[float(x) for x in (a + b) / 2], extra={"segment": seg.get("id")})


def _ray(tris, solid, origin, direction, reach):
    """一条射线：返回 (最近命中距离, 三角面下标)；没有命中返回 (inf, -1)。"""
    import numpy as np
    V = tris.V[solid]
    e1, e2 = V[:, 1] - V[:, 0], V[:, 2] - V[:, 0]
    h = np.cross(direction, e2)
    det = (e1 * h).sum(1)
    ok = np.abs(det) > 1e-9
    if not ok.any():
        return float("inf"), -1
    inv = np.zeros_like(det)
    inv[ok] = 1.0 / det[ok]
    s = origin - V[:, 0]
    uu = inv * (s * h).sum(1)
    q = np.cross(s, e1)
    vv = inv * (q * direction).sum(1)
    tt = inv * (e2 * q).sum(1)
    good = ok & (uu >= -1e-6) & (vv >= -1e-6) & (uu + vv <= 1 + 1e-6) & (tt > 1e-4) & (tt <= reach)
    if not good.any():
        return float("inf"), -1
    idx = np.flatnonzero(good)
    k = idx[np.argmin(tt[idx])]
    return float(tt[k]), int(solid[k])


def _ray_hits_boxes(origin, direction, reach, los, his):
    """Vectorized ray-AABB slab test returning boolean mask of boxes hit within (0, reach]."""
    import numpy as np
    if not len(los):
        return np.zeros(0, bool)
    zero = np.abs(direction) <= 1e-12
    safe_d = np.where(zero, 1.0, direction)
    inv = 1.0 / safe_d
    t0 = (los - origin) * inv
    t1 = (his - origin) * inv
    if zero.any():
        inside = (origin[zero] >= los[:, zero]) & (origin[zero] <= his[:, zero])
        t0[:, zero] = np.where(inside, -np.inf, np.inf)
        t1[:, zero] = np.where(inside, np.inf, -np.inf)
    tmin = np.maximum(np.minimum(t0, t1).max(axis=1), 1e-4)
    tmax = np.minimum(np.maximum(t0, t1).min(axis=1), reach)
    return tmax >= tmin


def _ray_box_tmin(origin, direction, reach, los, his):
    """Vectorized ray-AABB slab test returning `(hit_mask, tmin_array)` within (0, reach]."""
    import numpy as np
    if not len(los):
        return np.zeros(0, bool), np.zeros(0, float)
    zero = np.abs(direction) <= 1e-12
    safe_d = np.where(zero, 1.0, direction)
    inv = 1.0 / safe_d
    t0 = (los - origin) * inv
    t1 = (his - origin) * inv
    if zero.any():
        inside = (origin[zero] >= los[:, zero]) & (origin[zero] <= his[:, zero])
        t0[:, zero] = np.where(inside, -np.inf, np.inf)
        t1[:, zero] = np.where(inside, np.inf, -np.inf)
    tmin = np.maximum(np.minimum(t0, t1).max(axis=1), 1e-4)
    tmax = np.minimum(np.maximum(t0, t1).min(axis=1), reach)
    return tmax >= tmin, tmin


def _ray_tris_raw(V, origin, direction, reach):
    """Vectorized Möller–Trumbore on raw (M, 3, 3) triangles; returns nearest hit distance or inf."""
    import numpy as np
    if not len(V):
        return float("inf")
    e1, e2 = V[:, 1] - V[:, 0], V[:, 2] - V[:, 0]
    h = np.cross(direction, e2)
    det = (e1 * h).sum(1)
    ok = np.abs(det) > 1e-9
    if not ok.any():
        return float("inf")
    inv = np.zeros_like(det)
    inv[ok] = 1.0 / det[ok]
    s = origin - V[:, 0]
    uu = inv * (s * h).sum(1)
    q = np.cross(s, e1)
    vv = inv * (q * direction).sum(1)
    tt = inv * (e2 * q).sum(1)
    good = ok & (uu >= -1e-6) & (vv >= -1e-6) & (uu + vv <= 1 + 1e-6) & (tt > 1e-4) & (tt <= reach)
    return float(tt[good].min()) if good.any() else float("inf")


def _near_models(tris, origin, reach, skip_trans=True):
    """Return indices into `tris.models` whose XY AABB is within `reach` of `origin`."""
    import numpy as np
    models = getattr(tris, "models", None)
    if not models:
        return np.zeros(0, np.int64)
    los, his = tris.model_lo, tris.model_hi
    ox, oy = float(origin[0]), float(origin[1])
    m = (his[:, 0] >= ox - reach) & (los[:, 0] <= ox + reach) & (his[:, 1] >= oy - reach) & (los[:, 1] <= oy + reach)
    if skip_trans:
        m &= ~tris.model_trans
    return np.flatnonzero(m)


def _ray_real(tris, world_idx, model_idx, origin, direction, reach, reg, reg_by_id, target_veg_id=None):
    """True 3D raycast against real BSP world triangles plus real visible model meshes.

    When `target_veg_id` is set (looking AT a vegetation scenery target), target-owned foliage models
    match on their tight AABB envelope so rays don't slip through alpha-card leaf gaps to walls behind,
    while all non-target foreground models still test their exact rendered mesh triangles.
    Returns `(dist, kind, owner_dict, mat_str)` where `kind` is `"face"`, `"model"`, `"sky"`, or `None`.
    """
    import numpy as np
    best_d = float("inf")
    best_kind = None
    best_owner = None
    best_mat = ""
    if len(world_idx):
        dw, kw = _ray(tris, world_idx, origin, direction, reach)
        if kw >= 0:
            best_d = dw
            best_kind = tris.kind[kw]
            best_mat = str(tris.mat[kw])
            best_owner = _owner_at(tris, reg, kw) if best_kind == "face" else None
    if len(model_idx):
        max_d = min(reach, best_d)
        hit_m, tmins = _ray_box_tmin(origin, direction, max_d, tris.model_lo[model_idx], tris.model_hi[model_idx])
        for pos in np.flatnonzero(hit_m):
            mi = int(model_idx[pos])
            rec = tris.models[mi]
            oid = (rec.get("own") or {}).get("id")
            if target_veg_id and oid == target_veg_id:
                dm = float(tmins[pos])
                if dm < best_d:
                    best_d = dm
                    best_kind = "model"
                    best_mat = rec["mat"]
                    best_owner = reg_by_id.get(oid)
                continue
            vm = rec["vm"]
            W, T = vm.get("verts"), vm.get("tris")
            if W is None or T is None or not len(T):
                continue
            dm = _ray_tris_raw(W[T], origin, direction, min(reach, best_d))
            if dm < best_d:
                best_d = dm
                best_kind = "model"
                best_mat = rec["mat"]
                best_owner = reg_by_id.get(oid) if oid else None
    return best_d, best_kind, best_owner, best_mat


def _is_n2_passable_ground_model(rec, reg_by_id, near_h_u: float) -> bool:
    """True when a foreground model owned by a `ground` or `fixture` entry is a low decorative/gameplay prop
    (height < near_h) or a slender street lamp/pole that should not mask tall buildings behind it in N2.

    Unregistered models (`own is None`) and tall wide ground/fixture models (e.g. off-band trees or 3m statues)
    are NEVER skipped so N1/N2 anti-cheat remains intact.
    """
    oid = (rec.get("own") or {}).get("id")
    if not oid:
        return False
    o = reg_by_id.get(oid)
    if o is None or o.get("kind") not in ("ground", "fixture"):
        return False
    lo, hi = rec["lo"], rec["hi"]
    h_u = float(hi[2] - lo[2])
    if h_u < near_h_u:
        return True
    mat = str(rec.get("mat") or "")
    span_xy = max(float(hi[0] - lo[0]), float(hi[1] - lo[1]))
    if span_xy <= 1.25 * U and any(k in mat for k in ("lamp", "light", "pole", "post")):
        return True
    return False


def _ray_skybox(tris, origin, direction, reach, reg_by_id):
    """Ray-cast against world-projected real BSP 3D skybox faces belonging to registered skybox objects."""
    import numpy as np
    sb_V = getattr(tris, "skybox_V", None)
    if sb_V is None or not len(sb_V):
        return float("inf"), None
    pz = float(origin[2])
    if abs(float(direction[2])) <= 1e-6:
        z_mask = (tris.skybox_lo[:, 2] <= pz + 1.0) & (tris.skybox_hi[:, 2] >= pz - 1.0)
    else:
        z_mask = tris.skybox_hi[:, 2] >= pz - 1.0
    if not z_mask.any():
        return float("inf"), None
    cand = np.flatnonzero(z_mask)
    V = sb_V[cand]
    e1, e2 = V[:, 1] - V[:, 0], V[:, 2] - V[:, 0]
    h = np.cross(direction, e2)
    det = (e1 * h).sum(1)
    ok = np.abs(det) > 1e-9
    if not ok.any():
        return float("inf"), None
    inv = np.zeros_like(det)
    inv[ok] = 1.0 / det[ok]
    s = origin - V[:, 0]
    uu = inv * (s * h).sum(1)
    q = np.cross(s, e1)
    vv = inv * (q * direction).sum(1)
    tt = inv * (e2 * q).sum(1)
    good = ok & (uu >= -1e-6) & (vv >= -1e-6) & (uu + vv <= 1 + 1e-6) & (tt > 1e-4) & (tt <= reach)
    if not good.any():
        return float("inf"), None
    hit_idx = np.flatnonzero(good)
    k = hit_idx[np.argmin(tt[hit_idx])]
    oid = tris.skybox_own[int(cand[k])]
    return float(tt[k]), reg_by_id.get(oid)


def _build_top_grid(top_lo_m, top_hi_m, cell_m=8.0):
    """Build a 2D spatial hash over upward world triangles so _is_covered_above stays fast on 100k+ disp meshes."""
    grid = {}
    big = []
    for idx in range(len(top_lo_m)):
        gx0 = math.floor(float(top_lo_m[idx, 0]) / cell_m)
        gx1 = math.floor(float(top_hi_m[idx, 0]) / cell_m)
        gy0 = math.floor(float(top_lo_m[idx, 1]) / cell_m)
        gy1 = math.floor(float(top_hi_m[idx, 1]) / cell_m)
        if (gx1 - gx0 + 1) * (gy1 - gy0 + 1) > 64:
            big.append(idx)
            continue
        for gx in range(gx0, gx1 + 1):
            for gy in range(gy0, gy1 + 1):
                grid.setdefault((gx, gy), []).append(idx)
    return grid, big, cell_m


def _is_covered_above(x, y, z, top_v_m, top_lo_m, top_hi_m, top_grid=None):
    """Return True iff another upward world triangle genuinely covers (x, y) at z_above in (z+0.005, z+0.5) m."""
    import numpy as np
    if not len(top_v_m):
        return False
    if top_grid is not None:
        grid, big, cell_m = top_grid
        bucket = grid.get((math.floor(x / cell_m), math.floor(y / cell_m)))
        if bucket and big:
            raw = np.asarray(bucket + big, dtype=np.int64)
        elif bucket:
            raw = np.asarray(bucket, dtype=np.int64)
        elif big:
            raw = np.asarray(big, dtype=np.int64)
        else:
            return False
        lo_b = top_lo_m[raw]
        hi_b = top_hi_m[raw]
        keep = (
            (lo_b[:, 0] <= x) & (hi_b[:, 0] >= x)
            & (lo_b[:, 1] <= y) & (hi_b[:, 1] >= y)
            & (hi_b[:, 2] > z + 0.005) & (lo_b[:, 2] < z + 0.5)
        )
        cand = raw[keep]
    else:
        cand = np.flatnonzero(
            (top_lo_m[:, 0] <= x) & (top_hi_m[:, 0] >= x)
            & (top_lo_m[:, 1] <= y) & (top_hi_m[:, 1] >= y)
            & (top_hi_m[:, 2] > z + 0.005) & (top_lo_m[:, 2] < z + 0.5)
        )
    if not len(cand):
        return False
    tri = top_v_m[cand]
    ax, ay = tri[:, 0, 0], tri[:, 0, 1]
    bx, by = tri[:, 1, 0], tri[:, 1, 1]
    cx, cy = tri[:, 2, 0], tri[:, 2, 1]
    v0x, v0y = cx - ax, cy - ay
    v1x, v1y = bx - ax, by - ay
    v2x, v2y = x - ax, y - ay
    denom = v0x * v1y - v1x * v0y
    valid = np.abs(denom) > 1e-9
    if not valid.any():
        return False
    inv = np.zeros_like(denom)
    inv[valid] = 1.0 / denom[valid]
    u = (v2x * v1y - v1x * v2y) * inv
    v = (v0x * v2y - v2x * v0y) * inv
    w = 1.0 - u - v
    inside = valid & (u >= -1e-5) & (v >= -1e-5) & (w >= -1e-5)
    if not inside.any():
        return False
    z_at = w[inside] * tri[inside, 0, 2] + v[inside] * tri[inside, 1, 2] + u[inside] * tri[inside, 2, 2]
    return bool(np.any((z_at > z + 0.005) & (z_at < z + 0.5)))


def _check_ground_top_materials(rep, surface_id, tris, reg, dec):
    """KIT-U57/U59：核验地面顶面材质，按 3D 三角面积加权统计紧贴地面实际标高带、严格落于分区轮廓内且未被上层路面盖死的朝上世界面，并按开放区独立汇总。"""
    import numpy as np
    tops = np.flatnonzero((tris.nz > 0.7) & np.array([k == "face" for k in tris.kind], bool)) if tris.n else np.zeros(0, np.int64)
    top_v_m = tris.V[tops] / U if tops.size else np.zeros((0, 3, 3), float)
    top_lo_m = tris.lo[tops] / U if tops.size else np.zeros((0, 3), float)
    top_hi_m = tris.hi[tops] / U if tops.size else np.zeros((0, 3), float)
    top_grid = _build_top_grid(top_lo_m, top_hi_m) if tops.size else None
    if tris.n:
        e1 = tris.V[:, 1] - tris.V[:, 0]
        e2 = tris.V[:, 2] - tris.V[:, 0]
        tri_area_m2 = 0.5 * np.linalg.norm(np.cross(e1, e2), axis=1) / (U * U)
    else:
        tri_area_m2 = np.zeros(0, float)
    bad_area, seen_area = {}, {}
    bad_cnt, seen_cnt = {}, {}
    for j in _pick(list(tops), 40000):
        area_j = float(tri_area_m2[j])
        if area_j <= 1e-9:
            continue
        cc = tris.ctr[j] / U
        o = owner(reg, cc[0], cc[1], cc[2], for_face=True, exclude_skybox=True)
        if o is None or o["kind"] != "ground" or not o.get("material"):
            continue
        if o["poly"].distance(Point(float(cc[0]), float(cc[1]))) > 1e-3:
            continue
        z_lo = float(o["elev_lo_m"]) if o.get("elev_lo_m") is not None else float(o["z0"]) + 0.5
        z_hi = float(o["elev_m"]) if o.get("elev_m") is not None else float(o["z1"]) - 3.0
        if not (z_lo - 0.25 <= float(cc[2]) <= z_hi + 0.25):
            continue
        if _is_covered_above(float(cc[0]), float(cc[1]), float(cc[2]), top_v_m, top_lo_m, top_hi_m, top_grid=top_grid):
            continue
        label = f"{o['area_id']}/{o['id']}" if o.get("area_id") else o["id"]
        seen_area[label] = seen_area.get(label, 0.0) + area_j
        seen_cnt[label] = seen_cnt.get(label, 0) + 1
        if str(tris.mat[j]).lower() != str(o["material"]).lower():
            bad_area[label] = bad_area.get(label, 0.0) + area_j
            bad_cnt[label] = bad_cnt.get(label, 0) + 1
    limit = float(val(dec, "ground_material_mismatch_max"))
    for label, bad_a in bad_area.items():
        tot_a = seen_area.get(label, 0.0)
        if tot_a > 1e-6 and bad_a / tot_a > limit:
            rep.add(surface_id,
                    f"{label} 的地面顶面材质和设计写的对不上（错配面积 {bad_a:.1f}/{tot_a:.1f} m²，{bad_a / tot_a:.0%}）",
                    "设计写了材质，地图用了别的：颜色、粗糙度、detail 族都会跟着变。",
                    "按设计写的材质刷顶面；要换材质先改设计。",
                    extra={"faces": bad_cnt.get(label, 0), "seen": seen_cnt.get(label, 0),
                           "bad_area_m2": round(bad_a, 2), "seen_area_m2": round(tot_a, 2),
                           "share": round(bad_a / tot_a, 4), "ground": label})


def _visual(c, rep, md, tris, reg, design, route, dec):
    """N6：地面 detail、overlay、天空盒、地面材质、植被、远景楼。全是“写了没有、在不在”。"""
    run_env = "N6" in getattr(rep, "want", {"N6"})
    surface_id = "N6a" if ("N6a" in getattr(rep, "want", set()) and not run_env) else "N6"
    import numpy as np
    grounds = [r for r in reg if r["kind"] == "ground"]
    outdoor = [g for g in grounds if g["surface"] != "water"]
    if not grounds:
        if run_env:
            rep.inapplicable("N6", "没有室外地面分区")
        if "N6a" in getattr(rep, "want", set()):
            rep.inapplicable("N6a", "没有室外地面分区")
        return
    bsp = md.bsp
    blank = missing_site(design)
    if blank:
        for aid, why in blank:
            if run_env:
                rep.uncovered("N6", f"area:{aid}", "开放区还没写场地账（缺 " + "、".join(why) + "）：先跑 kit detail area / kit scene audit")
            if "N6a" in getattr(rep, "want", set()):
                rep.uncovered("N6a", f"area:{aid}", "开放区还没写场地账（缺 " + "、".join(why) + "）：先跑 kit detail area / kit scene audit")
        return
    props = list(getattr(bsp, "detail_props", []) or [])
    overlays = list(getattr(bsp, "overlays", []) or [])
    grid_m2 = float(val(dec, "detail_grid_m2"))
    per_cell = int(val(dec, "detail_per_cell_min"))
    cover_min = float(val(dec, "detail_coverage_min"))
    paved_min = float(_opt(dec, "detail_grid_cover_paved", cover_min) or cover_min)
    cell_u = math.sqrt(grid_m2) * U
    for g in (outdoor if run_env else []):
        poly = g["poly"]
        if poly.area < 20:
            continue
        cells = {}
        for d in props:
            o = np.array([d.origin.x, d.origin.y]) / U
            if not poly.buffer(0.5).contains(Point(o[0], o[1])):
                continue
            cellxy = (math.floor(d.origin.x / cell_u), math.floor(d.origin.y / cell_u))
            cells[cellxy] = cells.get(cellxy, 0) + 1
        total = sum(1 for k in cells.values() if k >= per_cell)
        # 分母：这块地面里能落 detail 的格子数（一个格子就是 grid_m2 平方米，不再乘一次单位换算）
        want = max(1.0, poly.area / grid_m2)
        share = total / want
        floor = paved_min if g["surface"] == "paved" else cover_min
        if g["surface"] in ("planting", "bare", "paved") and share < floor:
            rep.add("N6", f"{g['id']}（{g['surface']}）detail props 只覆盖 {share:.0%} 的格子，下限 {floor:.0%}",
                    "地面没有细碎东西时，几百平方米就是一块色板；detail 几乎不占笔刷面，是最便宜的密度。",
                    "按地面材质选 detail 族，每格至少 2–3 个，尺度、旋转有变化。",
                    extra={"share": round(share, 3), "cells": total})
        if not cells and poly.area >= 400:
            rep.add("N6", f"{g['id']} 一平方米 detail props 都没有（{poly.area:.0f} m²）",
                    "整片地面没有任何细碎东西，看起来就是一块贴图。",
                    "按地面类型铺 detail props（草、落叶、碎石、裂缝）。", extra={"area_m2": round(poly.area)})
    if run_env and not props and sum(g["poly"].area for g in outdoor) >= 400:
        rep.add("N6", "整张地图没有一个 detail prop", "原版室外关有上万到几万个 detail props；没有时地面就是平的色块。",
                "从 detail.vbsp 里按地面材质选族，铺到 planting/bare/paved 上。")
    # overlay：数量、材质种类、离路线距离
    n_min = max(int(val(dec, "overlay_min_count")), int(sum(g["poly"].area for g in outdoor) / float(val(dec, "overlay_area_div_m2"))))
    if run_env and len(overlays) < n_min:
        rep.add("N6", f"overlay 只有 {len(overlays)} 张，下限 {n_min}（按室外面积算）",
                "overlay 用来做污渍、裂缝、标线、路缘，几乎不占笔刷面。原版同类关 100–250 张。",
                "在铺装、墙根、路口铺贴花；单张不要太重复。", extra={"overlays": len(overlays)})
    mats = {str(getattr(o, "texture", "")).lower() for o in overlays if getattr(o, "texture", None)}
    if run_env and len(overlays) >= n_min and len(mats) < int(val(dec, "overlay_material_min")):
        rep.add("N6", f"overlay 只有 {len(mats)} 种材质（{', '.join(sorted(mats)) or '无'}），至少 3 种",
                "同一种贴花铺满地面会被一眼看出来。", "换材质、改 tint、改缩放。")
    if run_env and route is not None and overlays:
        far = 0
        for o in overlays:
            try:
                org = getattr(o, "origin", None)
                c0 = (np.array([float(org.x), float(org.y)]) if hasattr(org, "x")
                      else np.array([float(x) for x in str(org).split()][:2])) / U
            except (ValueError, TypeError, AttributeError, IndexError):
                continue
            if Point(c0[0], c0[1]).distance(route) > float(val(dec, "scene_depth_bands_m")[0]):
                far += 1
        share = far / len(overlays)
        low = float(_opt(dec, "overlay_beyond_25m", 0.0) or 0.0)
        if share < low:
            rep.add("N6", f"只有 {share:.0%} 的 overlay 在路线 25 m 之外，下限 {low:.0%}",
                    "只把贴花堆在玩家脚下，远处的铺装和墙根还是空白的。",
                    "把 overlay 铺到 25 m 以外的地面、墙根、路口。", extra={"share": round(share, 3)})
    # 地面顶面材质要和写的一致（KIT-U57）
    _check_ground_top_materials(rep, surface_id, tris, reg, dec)
    # 天空盒：要有、缩放要对、覆盖半径要够
    sky_cam = [e for e in md.ents if e["classname"].lower() == "sky_camera"]
    area_out = sum(g["poly"].area for g in grounds)
    if run_env and area_out >= float(val(dec, "outdoor_site_min_m2")):
        if not sky_cam:
            rep.add("N6", f"室外地面 {area_out:.0f} m²，但地图里没有 sky_camera",
                    "没有 3D 天空盒时远景只能靠 2D 天空贴图，抬头和远看都穿帮。",
                    "放一个 sky_camera，缩放按 standards 里的值，远景楼放进天空盒。")
        else:
            try:
                scale = float(sky_cam[0]["scale"] or 0) or 16.0
            except (TypeError, ValueError, KeyError):
                # 读不出 scale：按引擎默认的 16 算，让下面那条“低于下限”把它报出来，不悄悄放过。
                scale = 16.0
            lo_scale = float(val(dec, "sky_camera_min_scale"))
            if scale < lo_scale:
                rep.add("N6", f"sky_camera 缩放 {scale:g}，低于 {lo_scale:g}",
                        "缩放太小等于把远景拉近，天空盒里的楼会显得很大。",
                        "按原版做法用 32（官方 24 张图全是 32）。", extra={"scale": scale})
            ext = _sky_extent(md, sky_cam[0], scale)
            lo_ext = float(val(dec, "sky_camera_min_extent_m"))
            if ext is None:
                rep.add("N6", "地图里有 sky_camera，但 3D 天空盒里一块几何都没有",
                        "空的天空盒和没有天空盒一样：远景楼、地形都没放进去。",
                        "把设计写的 place: skybox 的远景楼、地形按缩放放进天空盒。")
            elif ext < lo_ext:
                rep.add("N6", f"天空盒只覆盖到 {ext:.0f} m，下限 {lo_ext:.0f} m",
                        "天空盒范围小于场地时，远处抬头就是 2D 天空或黑边，和“外面还有一座城”对不上。",
                        "把天空盒地形、远景楼往外铺到设计写的可见范围。", extra={"extent_m": round(ext)})
    # 种植区植被：冠幅覆盖要够（KIT-U58：区分可走开阔草坪与不可走抬高种植台，补齐落入种植区的真实植被模型）
    _check_planting_coverage(rep, surface_id, md, reg, outdoor, dec)
    # 远景楼：place / facade / color 三件都要有；写 main 的必须在主图里建出来
    for st in design.structs.values():
        d = st.get("data") or {}
        if (d.get("grade") or st.get("grade")) != "远景":
            continue
        for k in ("place", "facade", "color"):
            if not d.get(k):
                rep.add("N4", f"远景楼 {st['id']} 没写 {k}", "远景只靠立面贴图和颜色；没写就只能是一个灰块。",
                        f"在结构体里写 {k}（place 取 main/skybox）。", extra={"structure": st["id"]})
        if d.get("place") == "main" and not any(r["id"] == f"structure:{st['id']}" and not r["poly"].is_empty for r in reg):
            rep.add("N8", f"远景楼 {st['id']} 写的是 main（建在主图里），但地图里找不到它",
                    "写 main 的远景楼不放进天空盒，必须在主图里真的建出来。", "按设计建出来，或把 place 改成 skybox。")
    # N5 总量在 check() 里单独跑：它不依赖室外场地，纯室内关也要算。


_VEG_MODEL_RE = re.compile(
    r"(?:^|[/_\-])(foliage|tree|trees|bush|bushes|shrub|hedge|palm|ginkgo|bamboo|"
    r"pine|oak|maple|cypress|willow|metaseq|fern|grass|vine|ivy|weed|flower|forest|canopy)(?:[/_\-\d.]|$)",
    re.I,
)


_VEG_CATEGORIES = frozenset({"vegetation", "tree", "trees", "bush", "shrub", "hedge", "foliage", "plant"})


def _is_veg_model(model_path: str, cat_map: dict) -> bool:
    m = model_path.lower().replace("\\", "/")
    cat = cat_map.get(m)
    if cat is not None:
        return cat in _VEG_CATEGORIES
    return "props_foliage/" in m or bool(_VEG_MODEL_RE.search(m))


def _load_model_categories() -> dict:
    cat_map = {}
    try:
        from project import rd, root
        models_p = root() / "work" / "models.json"
        if models_p.is_file():
            rows = rd(models_p)
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and row.get("path") and row.get("category"):
                        cat_map[str(row["path"]).lower().replace("\\", "/")] = str(row["category"]).lower()
    except Exception:
        pass
    return cat_map


_PLANTING_BED_WORDS = ("plant", "shrub", "bush", "hedge", "bed", "forest", "tree")
_LAWN_WORDS = ("grass", "lawn")


def _needs_planting_canopy(g, gtype_map: dict) -> bool:
    """KIT-U58：可走开阔草坪（raw_surface 含 grass/lawn 且 ground_types 明确 walkable=True）免 60% 树冠硬闸，
    保留禁黄土、顶面材质对账与 detail props 三道红线；不可走抬高种植台/树池/灌木带仍 100% 严守 60% 树冠下限。"""
    if g.get("surface") != "planting":
        return False
    raw = str(g.get("raw_surface") or "").strip().lower()
    if not raw or any(w in raw for w in _PLANTING_BED_WORDS):
        return True
    if any(w in raw for w in _LAWN_WORDS):
        gdef = gtype_map.get(raw)
        if isinstance(gdef, dict) and gdef.get("walkable") is True:
            return False
    return True


def _check_planting_coverage(rep, surface_id, md, reg, outdoor, dec, cat_map=None):
    """KIT-U58：检查需要树冠覆盖的种植区，计入 scenery(tree/tree_line/hedge) 与落入种植区/归属 ground 的真实植被模型。"""
    gtypes_raw = _opt(dec, "ground_types", []) or []
    gtype_map = {str(gt["id"]).lower(): gt for gt in gtypes_raw if isinstance(gt, dict) and gt.get("id")}
    planting_grounds = [g for g in outdoor if _needs_planting_canopy(g, gtype_map)]
    if not planting_grounds:
        return
    if cat_map is None:
        cat_map = _load_model_categories()
    boxes = []
    for vm in md.visible_models():
        src = vm["src"]
        org = src.get("origin", [0, 0, 0])
        ox, oy = float(org[0]) / U, float(org[1]) / U
        o = owner(reg, ox, oy, None)
        in_scenery_veg = (o is not None and o["kind"] == "scenery" and o.get("type") in ("tree", "tree_line", "hedge"))
        if not in_scenery_veg:
            mpath = str(src.get("model") or "")
            if not _is_veg_model(mpath, cat_map):
                continue
            pt = Point(ox, oy)
            in_ground_veg = (o is not None and o["kind"] == "ground") or any(g["poly"].contains(pt) for g in planting_grounds)
            if not in_ground_veg:
                continue
        lo, hi = vm["lo"] / U, vm["hi"] / U
        boxes.append(Polygon([(lo[0], lo[1]), (hi[0], lo[1]), (hi[0], hi[1]), (lo[0], hi[1])]))
    union_boxes = unary_union(boxes) if boxes else None
    lo_cov = float(val(dec, "planting_coverage_min"))
    for g in planting_grounds:
        cover = union_boxes.intersection(g["poly"]).area / max(g["poly"].area, 1e-6) if union_boxes is not None else 0.0
        if cover < lo_cov:
            label = f"{g['area_id']}/{g['id']}" if g.get("area_id") else g["id"]
            rep.add(surface_id, f"种植区 {label} 的树冠只盖住 {cover:.0%}，下限 {lo_cov:.0%}",
                    "抬高的种植台没有植被时，看起来就是一块黄土台。",
                    "按设计补树/草/绿篱；树要模型，不要柱加冠盒。",
                    extra={"cover": round(cover, 3), "ground": label})


def _budget(c, rep, md, dec):
    """N5：全关三角面总量 + 笔刷面/笔刷账。纯室内关也要算，所以不放进取景判断里。"""
    cat_map = _load_model_categories()
    prop_tris, unresolved = 0, 0
    veg_tris, other_tris = 0, 0
    by_model = {}
    for p in getattr(md.bsp, "props", []) or []:
        mi = md.content.model(p.model)
        if mi and mi.get("tris"):
            t = int(mi["tris"])
            prop_tris += t
            ml = p.model.lower().replace("\\", "/")
            is_v = _is_veg_model(ml, cat_map)
            if is_v:
                veg_tris += t
            else:
                other_tris += t
            rec = by_model.setdefault(ml, [0, t, is_v])
            rec[0] += 1
        else:
            unresolved += 1
    if unresolved:
        rep.uncovered("N5", "static_props", f"{unresolved} 个静态道具的模型读不出三角面（不在资源母表里）")
    top5 = [
        {"model": ml, "count": cnt, "tris": t, "total_tris": cnt * t, "kind": "vegetation" if is_v else "building_or_prop"}
        for ml, (cnt, t, is_v) in sorted(by_model.items(), key=lambda kv: -(kv[1][0] * kv[1][1]))[:5]
    ]
    veg_share = (veg_tris / prop_tris) if prop_tris > 0 else 0.0
    top_txt = ""
    if prop_tris > 0:
        top_txt = "、".join(f"{Path(r['model']).name}×{r['count']}={r['total_tris']/1e4:.1f}万" for r in top5[:3])
        rep.notes.append(
            f"N5 静态道具三角面构成：总 {prop_tris/1e4:.1f} 万（植被/树木 {veg_tris/1e4:.1f} 万 / {veg_share:.0%}，建筑与道具 {other_tris/1e4:.1f} 万 / {1-veg_share:.0%}；Top: {top_txt}）"
        )
    totals = (("model_tris_total_max", sum(len(m["tris"]) for m in md.visible_models()), "可见模型三角面"),
              ("displacement_tris_max", sum(len(d["tris"]) for d in md.displacements()), "位移三角面"),
              ("static_prop_tris_max", prop_tris, "静态道具三角面"))
    veg_warn = float(_opt(dec, "n5_veg_share_warn", 0.75))
    for cap, tot, label in totals:
        limit = float(_opt(dec, cap, float("inf")))
        extra = {"total": tot}
        if cap == "static_prop_tris_max":
            extra.update({"veg_tris": veg_tris, "other_tris": other_tris,
                          "veg_share": round(veg_share, 4), "top5_models": top5})
        if tot > limit:
            what_msg = f"全关{label} {tot}，超过上限 {limit:.0f}"
            if cap == "static_prop_tris_max" and veg_share > veg_warn and top_txt:
                what_msg += f"（其中植被/树木占比 {veg_share:.0%}，Top: {top_txt}）"
            rep.add("N5", what_msg, "总量超了就是帧率超了；按档位削减远处的做法。",
                    "先减远景和 mid 的细节，再谈近处（若植被占比过高，优先换低面树/LOD 树并控密，把面数配额留给核心建筑）。", extra=extra)
        elif cap == "static_prop_tris_max" and limit < float("inf"):
            if tot > limit * 0.5 and veg_share > veg_warn:
                rep.add("N5", f"静态道具已占上限 {tot/limit:.0%}（{tot/1e4:.1f} 万/{limit/1e4:.0f} 万），其中植被/树木占比达 {veg_share:.0%}（预警线 {veg_warn:.0%}）",
                        "原版高模树过度密铺会迅速吃光全关三角面配额，反过来挤压核心建筑立面 prop_static 套件预算。",
                        "将中远景林带换为低面原版树/带 LOD 树种并控制种植间距，把三角面配额留给核心建筑与地标。",
                        severity="WARN", extra=extra)
    rep.ran("N5")


def _sky_extent(md, cam, scale):
    """天空盒覆盖半径（米）：天空盒里离相机最远的一块几何，按相机缩放折算回主图。"""
    import numpy as np
    sb_leafs = _skybox_leafs(md)
    if not sb_leafs:
        return None
    origin = np.array([float(x) for x in str(cam["origin"]).split()] or [0, 0, 0])
    far = 0.0
    for leaf in sb_leafs:
        for corner in (leaf.mins, leaf.maxes):
            far = max(far, float(np.linalg.norm(np.array(list(corner)) - origin)))
    return far / U * scale if far else None


def _views(c, rep, tris, idx, occl, reg, design, dec):
    """N3：设计写的视点要成立；被挡住时区分是设计写错还是生成线没建。"""
    import numpy as np
    reach_u = float(val(dec, "scene_view_reach_m")) * U
    reach_m = reach_u / U
    hit_share_min = float(val(dec, "scene_view_hit_share_min"))
    reg_by_id = {r["id"]: r for r in reg}
    for area_key, a in design.areas.items():
        aid = a.get("id") or area_key
        data = a["data"]
        for v in data.get("views") or []:
            at, fov = v.get("at"), v.get("fov_deg")
            if not at or not isinstance(fov, (int, float)):
                continue
            p = design.area_pt(at[0], at[1]) + [0, 0, 64]
            atm = _shift_xy(design, at[0], at[1])
            yaw = float(v.get("yaw_deg") or 0)
            half = float(fov) / 2
            near_occl = np.intersect1d(idx.near(p[0], p[1], reach_u), occl)
            # Horizontal sightline toward structures/scenery: flat ground tops well below eye level cannot block a building
            if len(near_occl):
                skip_h = np.array([
                    (tris.kind[j] == "face" and abs(tris.nz[j]) > 0.7 and tris.ctr[j, 2] < p[2] - 8.0)
                    or (tris.kind[j] == "model" and any(w in str(tris.mat[j]) for w in ("fence", "railing", "grate")))
                    for j in near_occl
                ], bool)
                horiz_occl = near_occl[~skip_h]
            else:
                horiz_occl = near_occl
            d, hit = cast(tris, horiz_occl, p, reach_u)
            # Solid triangles near eye for true 3D line-of-sight checks (ground & upper-story building visibility)
            solid_near = near_occl[np.array([tris.kind[j] in ("face", "model") for j in near_occl], bool)] if len(near_occl) else np.zeros(0, np.int64)
            ground_tris = near_occl[np.array([tris.kind[j] == "face" and abs(tris.nz[j]) > 0.5 for j in near_occl], bool)] if len(near_occl) else np.zeros(0, np.int64)
            world_horiz = horiz_occl[np.array([tris.kind[j] == "face" for j in horiz_occl], bool)] if len(horiz_occl) else np.zeros(0, np.int64)
            models_near = None
            for ref in v.get("sees") or []:
                kind, _, name = str(ref).partition(":")
                # Prefer the target belonging to the view's own area when multiple areas share ground/scenery names (e.g. G_road)
                o = next((r for r in reg if r["id"] == f"{kind}:{name}" and r.get("area_id") == aid), None)
                if o is None:
                    o = next((r for r in reg if r["id"] == f"{kind}:{name}"), None)
                if o is None or o["poly"].is_empty:
                    continue
                if o["kind"] == "ground":
                    # Ground is a low surface around/ahead of eye: check FOV wedge intersection + true 3D sightlines
                    # to sampled points on the ground polygon (avoids nearby paving masking road behind it in 1D cast).
                    wedge_pts = [atm]
                    n_arc = max(8, int(math.ceil((half + 5) * 2 / 5.0)))
                    for k_arc in range(n_arc + 1):
                        ang_d = yaw - (half + 5) + (2 * (half + 5)) * (k_arc / n_arc)
                        rad = math.radians(ang_d)
                        wedge_pts.append((atm[0] + math.cos(rad) * reach_m, atm[1] + math.sin(rad) * reach_m))
                    wedge = Polygon(wedge_pts)
                    in_fov = o["poly"].intersection(wedge)
                    if in_fov.is_empty or in_fov.area < 1.0:
                        q = o["poly"].centroid
                        az = math.degrees(math.atan2(q.y - atm[1], q.x - atm[0])) % 360
                        rep.add("N3", f"视点 {v.get('id')} 的 {ref} 不在 fov 里（方位 {az:.0f}°，朝向 {yaw:g}°）",
                                "fov 里看不到的东西不能算“这里应该看到”。", "改 yaw 或 fov，或者把它从 sees 里去掉。")
                        continue
                    gz = (o["z0"] + 0.5) * U
                    sample_pts = []
                    for a_off in np.linspace(-half, half, 9):
                        rad = math.radians(yaw + float(a_off))
                        for dist_m in (3.0, 7.0, 14.0, 24.0, 36.0):
                            sx, sy = atm[0] + math.cos(rad) * dist_m, atm[1] + math.sin(rad) * dist_m
                            if o["poly"].contains(Point(sx, sy)):
                                sample_pts.append((sx * U, sy * U, gz))
                                break
                    if not sample_pts:
                        rp = in_fov.representative_point()
                        sample_pts.append((rp.x * U, rp.y * U, gz))
                    g_got = 0
                    for tx, ty, tz in sample_pts:
                        vec = np.array([tx - p[0], ty - p[1], tz - p[2]], float)
                        dist_t = float(np.linalg.norm(vec))
                        if dist_t < 1.0:
                            g_got += 1
                            continue
                        u_dir = vec / dist_t
                        # Cast through the target ground elevation: first hit must be a built ground face near target height
                        d_hit, k_hit = _ray(tris, solid_near, p, u_dir, dist_t + 32.0)
                        if k_hit >= 0 and tris.kind[k_hit] == "face" and abs(tris.nz[k_hit]) > 0.5:
                            hit_pt = p + u_dir * d_hit
                            if o["z0"] - 0.8 <= hit_pt[2] / U <= o["z1"] + 0.8 and o["poly"].buffer(1.0).contains(Point(hit_pt[0] / U, hit_pt[1] / U)):
                                g_got += 1
                        elif k_hit < 0 and len(ground_tris):
                            # Ray missed sloped surface height slightly: confirm built ground exists directly below (tx, ty)
                            d_dn, k_dn = _ray(tris, ground_tris, np.array([tx, ty, p[2]], float), np.array([0.0, 0.0, -1.0]), max(128.0, abs(p[2] - tz) + 128.0))
                            if k_dn >= 0:
                                g_got += 1
                    if g_got / len(sample_pts) < hit_share_min:
                        rep.add("N3", f"视点 {v.get('id')} 的 {ref} 在俯视视锥内未检测到可见地面（可见 {g_got}/{len(sample_pts)}）",
                                "账上有、几何里没有或被遮挡：视点前方应看得到该地面分区。",
                                "按设计建出该地面分区，或清理视点前方遮挡。", extra={"ref": ref})
                    continue
                q = o["poly"].centroid
                az = math.degrees(math.atan2(q.y - atm[1], q.x - atm[0])) % 360
                if abs((az - yaw + 180) % 360 - 180) > half + 5:
                    rep.add("N3", f"视点 {v.get('id')} 的 {ref} 不在 fov 里（方位 {az:.0f}°，朝向 {yaw:g}°）",
                            "fov 里看不到的东西不能算“这里应该看到”。", "改 yaw 或 fov，或者把它从 sees 里去掉。")
                    continue
                width = max(o["poly"].bounds[2] - o["poly"].bounds[0], o["poly"].bounds[3] - o["poly"].bounds[1])
                dq = max(o["poly"].distance(Point(atm[0], atm[1])), 0.5)
                if angle_deg(width, dq) < 1.0:
                    rep.add("N3", f"视点 {v.get('id')} 的 {ref} 只有 {angle_deg(width, dq):.1f}° 宽，太细看不出",
                            "角宽不到 1° 的东西在画面上只有几个像素。", "拉到更近的视点，或者换一件更显眼的东西。")
                    continue
                inside = [i for i in range(360) if abs((i - az + 180) % 360 - 180) <= angle_deg(width, dq) / 2]
                if not inside:
                    continue
                got = 0
                for i in inside:
                    j = int(hit[i])
                    if j >= 0 and _owner_at(tris, reg, j) is o:
                        got += 1
                share = got / len(inside)
                if share >= hit_share_min:
                    continue
                # True 3D real-mesh sightline check along the target polygon's actual visible azimuth span in FOV
                # (eye-level horizontal ray first, plus upward-pitched ray for tall buildings/trees above low hedges)
                eye_z_m = p[2] / U
                if models_near is None:
                    models_near = _near_models(tris, p, reach_u, skip_trans=True)
                if len(world_horiz) or len(models_near):
                    # Find actual 2D ray intersections from eye to target polygon inside FOV (2° step)
                    profile_rays = []
                    for a_off in np.arange(-half - 4.0, half + 4.1, 2.0):
                        ang_d = (yaw + float(a_off)) % 360.0
                        rad = math.radians(ang_d)
                        seg2d = LineString([atm, (atm[0] + math.cos(rad) * reach_m, atm[1] + math.sin(rad) * reach_m)])
                        inter = seg2d.intersection(o["poly"])
                        if not inter.is_empty:
                            d_poly = Point(atm[0], atm[1]).distance(inter)
                            if 0.5 <= d_poly <= reach_m:
                                profile_rays.append((rad, d_poly))
                    real_ok, real_tot = 0, 0
                    target_veg = o["id"] if (o["kind"] == "scenery" and o.get("type") in VEG_TYPES) else None
                    target_z_u = min(o["z1"] - 0.8, max(eye_z_m + 2.5, o["z1"] * 0.65)) * U if o["z1"] > eye_z_m + 1.5 else p[2]
                    for rad, d_poly in profile_rays:
                        real_tot += 1
                        u_h = np.array([math.cos(rad), math.sin(rad), 0.0], float)
                        _, _, ho, _ = _ray_real(tris, world_horiz, models_near, p, u_h, reach_u, reg, reg_by_id, target_veg_id=target_veg)
                        if ho is o or (ho is not None and ho["id"] == o["id"]):
                            real_ok += 1
                            continue
                        if o["z1"] > eye_z_m + 1.5:
                            dz_u = target_z_u - p[2]
                            dist_u = math.hypot(d_poly * U, dz_u)
                            if dist_u > 16.0 and math.degrees(math.asin(max(-1.0, min(1.0, dz_u / dist_u)))) <= 35.0:
                                u_up = np.array([math.cos(rad) * d_poly * U, math.sin(rad) * d_poly * U, dz_u], float) / dist_u
                                _, _, ho2, _ = _ray_real(tris, world_horiz, models_near, p, u_up, reach_u, reg, reg_by_id, target_veg_id=target_veg)
                                if ho2 is o or (ho2 is not None and ho2["id"] == o["id"]):
                                    real_ok += 1
                    if real_tot and (real_ok / real_tot) >= hit_share_min:
                        continue
                blocked, blockers = None, []
                blocked_label = None
                for i in inside:
                    j = int(hit[i])
                    if j < 0 or tris.kind[j] == "sky":
                        continue
                    hit_obj = _owner_at(tris, reg, j)
                    if hit_obj is not None and hit_obj["kind"] == "ground" and tris.kind[j] == "model":
                        lbl = f"地面上的模型 {tris.mat[j]}（{hit_obj['id']}）"
                    else:
                        lbl = hit_obj["id"] if hit_obj is not None else f"未登记的面（{tris.mat[j]}）"
                    blockers.append(lbl)
                    if blocked is None and hit_obj is not None:
                        blocked = hit_obj
                        blocked_label = lbl
                if not blockers:
                    # 这个方向本来就打到天空：设计写的“这里应该看到”在地图上什么都没有。
                    rep.add("N3", f"视点 {v.get('id')} 的 {ref} 那个方向是空的（画面里找不到，也没有东西挡）",
                            "账上有、几何里没有：设计写的这件东西没建，或者这段场地整个没做。",
                            "按设计建出来；不要用别的墙或远景顶替。", extra={"ref": ref})
                elif blocked is None:
                    # 有东西挡着，但挡的都不是登记对象：这是生成线多建/乱建的，不是设计写错。
                    rep.add("N3", f"视点 {v.get('id')} 看 {ref} 时被未登记的东西挡住了（{blockers[0]}）",
                            "设计写的视点在账上成立，但地图里多出来的几何挡在前面：这是生成线的问题。",
                            "把挡视线的东西删掉或挪开；要保留就先在设计里登记它并改视点。",
                            extra={"ref": ref, "blocked_by": blockers[:4]})
                elif blocked["id"] != o["id"]:
                    rep.add("N3", f"视点 {v.get('id')} 看 {ref} 时被更近的 {blocked_label or blocked['id']} 挡住了（只有 {share:.0%} 看得到）",
                            "设计写的视点在自己写的对象之间就看不到，说明布局或视点写错了。",
                            "移视点、改 yaw，或者调布局。", extra={"blocked_by": blocked_label or blocked["id"]})
                else:
                    # 第一命中就是它自己，但覆盖不够：多半是它太小、只露出一条边，或者部分被削平。
                    rep.add("N3", f"视点 {v.get('id')} 的 {ref} 画面里根本找不到",
                            "账上有、几何里没有：要么没建，要么被删了。", "按设计建出来。", extra={"ref": ref})


def _site_approval(c, rep, design, dec):
    """N7：场地账要拍过板；没拍板不算覆盖（不判失败，让 G9 的覆盖完整性把它拦住）。"""
    try:
        import manage
        unit = f"L{c.level:02d}/site"
        files = manage.units().get(unit)
        if not files:
            rep.uncovered("N7", unit, "没有 site 单元：先 kit init --upgrade")
            return
        state = manage.approval_state(unit, files)
        if state == "已拍板":
            rep.ran("N7")
            rep.object_checked("N7", unit)
        elif state == "拍板后已修改":
            rep.add("N7", "场地账拍板后改过（远景、景物、地面、视点、开阔声明）", "改过的场地账没有重新拍板，等于生成线按一个没批的版本建。",
                    "重新跑 kit page、交负责人，然后 kit approve L<nn>/site（若为已获授权的条目内纠错且未触及核心设计红线，可用 kit approve L<nn>/site --fix-of <条目ID> 落章）。")
        else:
            rep.uncovered("N7", unit, "场地账还没拍板：kit approve L<nn>/site")
    except Exception as e:  # noqa: BLE001  —— 拍板状态读不了不能把技术检查整体带崩
        rep.uncovered("N7", "site", f"读不了拍板记录：{e}")
