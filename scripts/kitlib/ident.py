"""要素表 ident：熟悉这里的人靠哪几样东西认出这是哪儿（references/format/structure.md、area.md 的“要素表”）。

  check_entries  kit detail structure / area 核验单个文件里的要素表
  level          kit spec 汇总整关要素表（design/detail/L<nn>/ident.json），查每个文件都写了、地标有要素
  run_check      kit ident：编译前核对 ident.done.json 写的做法在 VMF 里、落在要素的位置上
  gate           kit verify 的门槛：要素表没做齐时只报还差哪几条，不跑技术检查
  describe       kit detail describe：按视点从设计数据生成画面描述（不写地名），给 D6 生图对比用

已有 D6 拍板记录的关（approvals.json 里有 L<nn>/D6）缺要素表只提醒，不判失败。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from shapely import affinity
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import nearest_points, unary_union

from geo import solid_parts
from project import KIT, KitError, decision_items, level_dir, rd, rel, root, sources, wr

SINGLE = ("颜色", "图案", "比例", "文字", "相对位置")  # a single thing
PATCH = ("疏密", "高低", "范围")  # a patch of many things (trees, lawn, paving)
ROOM_TYPES = SINGLE + PATCH + ("数量",)  # 室内比对项还能数：窗洞几列、几级台阶
READS = re.compile(r"写|读|念|文字|名字|是什么|房间身份|牌子|门牌|招牌")  # an ask that gives itself away
OUT_OF_BOUNDS_ASK = re.compile(
    r"操作人员|工作人员|行人|顾客|员工|人影|路人|倒影|光斑|反光|映出|亮面"
)  # dynamic people or real-time reflection/specular questions beyond static Source/L4D2 flat-lit geometry
SUPER = (
    "房间", "空间", "室内", "场所", "建筑", "地方", "屋子", "区域", "地点", "房子", "大楼",
    "大厅", "室内大厅", "通道", "过道", "室内通道", "室内过道",
)  # accept 写成这些等于没写
AERIAL_ONLY_INCOMPARABLE = ("文字", "高低", "疏密")
INSIDE = ("core", "space", "fixture", "object", "interior")  # parts a facade-only structure does not have
LANDMARK_GRADES = ("官方", "确认")
MADE_WITH = ("material", "model", "entity")
U = 0.0254


def text(v):
    return isinstance(v, str) and bool(v.strip())


def _num(v):
    return type(v) in (int, float) and math.isfinite(v)


def _pts(v, n):
    return isinstance(v, list) and len(v) >= n and all(
        isinstance(p, (list, tuple)) and len(p) >= 2 and _num(p[0]) and _num(p[1]) for p in v)


def dec(key):
    """A project standard, or the Kit start value when the project has not added the item yet."""
    for i in decision_items():
        if i["id"] == key and i.get("value") is not None:
            return i["value"]
    for i in rd(KIT / "assets" / "decisions-template.json")["items"]:
        if i["id"] == key and i.get("start") is not None:
            return i["start"]
    raise KitError(f"待决定列表 standards/decisions.json 的 {key} 还没有值")


def is_look_source(srcs, r):
    s = srcs.get(r)
    return bool(s) and s.get("grade") != "无关" and "look" in (s.get("use") or [])


def is_aerial_source(src) -> bool:
    return isinstance(src, dict) and src.get("type") == "panorama" and "航拍" in (src.get("title") or "")


# ---------------------------------------------------------------- single file

def area_targets(spec):
    t = {f"ground:{g.get('id')}" for g in spec.get("ground", [])}
    for kind, coll in (("fixture", "fixtures"), ("object", "objects"), ("marking", "markings"), ("blocker", "blockers"),
                       ("boundary", "boundary"), ("passage", "passages")):
        t |= {f"{kind}:{x.get('id')}" for x in spec.get(coll, [])}
    t |= {f"structure:{g.get('outline')}" for g in spec.get("structures", [])}
    return t


def structure_targets(spec):
    sh = spec.get("shell", {}) or {}
    t = {"shell"}
    for part, prefix in [(sh, "")] + [(tier, f"{tier.get('id')}/") for tier in sh.get("tiers", [])]:
        t |= {f"facade:{prefix}{f.get('edge')}" for f in part.get("facades", [])}
        t |= {f"entrance:{e.get('id')}" for e in part.get("entrances", [])}
        t |= {f"roof_box:{r.get('id')}" for r in part.get("roof_boxes", [])}
    t |= {f"core:{c.get('id')}" for c in spec.get("cores", [])}
    for fl in spec.get("floors", []):
        t |= {f"space:{fl.get('level')}/{s.get('id')}" for s in fl.get("spaces", [])}
    for kind, coll in (("fixture", "fixtures"), ("object", "objects"), ("interior", "interiors")):
        t |= {f"{kind}:{x.get('id')}" for x in spec.get(coll, [])}
    return t


def check_entries(ok, spec, targets, srcs, faces, area_mode=False, facade_only=False):
    """faces: outline edge counts. Structure file: {"": main outline, "<tier id>": tier}; area file: {outline: n}."""
    if "ident" not in spec:
        return
    rows = spec["ident"]
    G = "要素表"
    if not isinstance(rows, list):
        ok(G, "ident 是数组", False)
        return
    if not rows:
        ok(G, "要素表为空时写了 ident_why（为什么这里没有能认出的东西）", text(spec.get("ident_why")))
    seen = set()
    for e in rows:
        if not isinstance(e, dict):
            ok(G, "要素表每条是对象", False)
            continue
        eid = e.get("id", "?")
        ok(G, f"{eid}：id 在本文件唯一", text(eid) and eid not in seen)
        seen.add(eid)
        miss = [k for k in ("what", "why") if not text(e.get(k))]
        ok(G, f"{eid} 写了看到什么（what）和为什么靠它认出（why）", not miss, "缺 " + "、".join(miss) if miss else "")
        refs = e.get("refs") or []
        bad = [r for r in refs if not is_look_source(srcs, r)]
        ok(G, f"{eid} 有照片，且资料存在、用途含 look", bool(refs) and not bad, "、".join(bad) if bad else ("缺 refs" if not refs else ""))
        cmp = e.get("compare") or []
        wrong = [c for c in cmp if c not in SINGLE + PATCH]
        ok(G, f"{eid} 要比的项从固定词里选（{'、'.join(SINGLE)}；成片的：{'、'.join(PATCH)}）", bool(cmp) and not wrong,
           "、".join(map(str, wrong)) if wrong else ("缺 compare" if not cmp else ""))
        if refs and not bad and all(is_aerial_source(srcs.get(r)) for r in refs):
            aerial_bad = [c for c in cmp if c in ("文字", "图案")]
            ok(G, f"{eid} 全为高空航拍参照时不在 compare 中考文字/图案（须补地面眼高照或改比对项）",
               not aerial_bad, "、".join(aerial_bad))
        ok(G, f"{eid} 写了 geometry（影响几何写 true）", isinstance(e.get("geometry"), bool))
        by = e.get("by") or []
        own = [k for k in ("at", "line", "poly") if k in e]
        ok(G, f"{eid} 有承载它的元素（by）、自带位置（at/line/poly），或写了 how", bool(by) or bool(own) or text(e.get("how")),
           "没有承载元素：生成线不知道做在哪")
        atm = [b for b in by if isinstance(b, str) and b.startswith("atmosphere")]
        ok(G, f"{eid} 不靠氛围文字承载", not atm, "、".join(atm))
        unknown = [b for b in by if b not in targets and b not in atm]
        ok(G, f"{eid} 的 by 指向本文件里实际存在的元素", not unknown, "、".join(map(str, unknown)))
        if facade_only:
            inner = [b for b in by if isinstance(b, str) and b.split(":", 1)[0] in INSIDE]
            ok(G, f"{eid}：外立面级只写朝向路线的外壳，不引用内部", not inner, "、".join(inner))
        if "at" in e:
            size = e.get("size_m")
            ok(G, f"{eid} 自带点位写了 at 和 size_m", _pts([e["at"]], 1) and isinstance(size, list) and len(size) == 3
               and all(_num(v) and v > 0 for v in size))
        if "line" in e:
            ok(G, f"{eid} 自带线写了 line 和 width_m", _pts(e["line"], 2) and _num(e.get("width_m")) and e["width_m"] > 0)
        if "poly" in e:
            ok(G, f"{eid} 自带范围 poly 至少 3 个点", _pts(e["poly"], 3) and Polygon(e["poly"]).area > 0)
            if any(c in PATCH for c in cmp):
                h = e.get("h_m")
                ok(G, f"{eid} 成片的写了 density（每 100 m² 几个）和 h_m 高度区间",
                   _num(e.get("density")) and e["density"] > 0 and isinstance(h, list) and len(h) == 2
                   and all(_num(v) for v in h) and 0 <= h[0] <= h[1])
        face = e.get("face")
        if face is not None:
            if area_mode:
                outs = [b.split(":", 1)[1] for b in by if isinstance(b, str) and b.startswith("structure:")]
                valid = len(outs) == 1 and isinstance(face, int) and 0 <= face < faces.get(outs[0], 0)
            elif isinstance(face, int):
                valid = 0 <= face < faces.get("", 0)
            else:
                tid, _, k = str(face).rpartition("/")
                valid = k.isdigit() and int(k) < faces.get(tid, 0)
            ok(G, f"{eid} 的 face 是轮廓上存在的一条外墙边", valid, str(face))


def check_refs(ok, group, label, refs, srcs):
    bad = [r for r in refs or [] if r not in srcs or srcs[r].get("grade") == "无关"]
    if refs:
        ok(group, f"{label} 引用的照片存在", not bad, "、".join(bad))


def check_markings(ok, spec, area, srcs, check_src):
    for mk in spec.get("markings", []):
        mid = mk.get("id", "?")
        if "line" in mk:
            good = _pts(mk["line"], 2) and _num(mk.get("width_m")) and mk["width_m"] > 0
            shp = LineString(mk["line"]).buffer(mk.get("width_m", 0) / 2) if good else None
        else:
            good = _pts(mk.get("poly"), 3)
            shp = Polygon(mk["poly"]) if good else None
        ok("标线", f"{mid} 写了 line 加 width_m，或 poly", good)
        ok("标线", f"{mid} 写了颜色", text(mk.get("color")))
        if shp is not None:
            ok("标线", f"{mid} 在范围内", area.buffer(0.5).contains(shp))
        refs = mk.get("refs") or []
        bad = [r for r in refs if not is_look_source(srcs, r)]
        ok("标线", f"{mid} 有照片，且资料存在、用途含 look", bool(refs) and not bad, "、".join(bad))
        check_src(f"标线 {mid}", mk)


# ---------------------------------------------------------------- level summary (kit spec)

def approved_before(level):
    """The level has a whole-level (D6) approval record: it was designed before the element table existed."""
    p = root() / "design" / "approvals.json"
    return p.exists() and f"L{level:02d}/D6" in rd(p)


def landmarks(level, lvl):
    """[(name, kind, ref)] from the plan's landmarks (outline id strings or {name, kind, ref, why}) and grades.json."""
    out = []
    for x in lvl.get("landmarks") or []:
        if isinstance(x, str):
            out.append((x, "structure", x))
        elif isinstance(x, dict) and x.get("ref"):
            out.append((x.get("name") or x["ref"], x.get("kind") or "structure", x["ref"]))
    gp = level_dir(level) / "grades.json"
    if gp.exists():
        for s in rd(gp).get("structures", []):
            if s.get("landmark"):
                ref = s.get("outline") or s.get("id")
                if not any(r == ref or r == s.get("id") for _, k, r in out if k == "structure"):
                    out.append((s.get("id") or ref, "structure", ref))
    return out


def landmarks_of(spec) -> set:
    """地标结构体的 id 集合（grades.json 的 `landmark`，没有 grades.json 时看 spec 自己的 `landmark`）。

    比对项要覆盖地标里的每一个空间，所以这里只回答“哪些结构体是地标”，不关心它长什么样。"""
    out = {s["id"] for s in spec.get("structures") or [] if isinstance(s, dict) and s.get("landmark")}
    lv = spec.get("level")
    gp = level_dir(lv) / "grades.json" if type(lv) is int else None
    if gp is not None and gp.exists():
        for s in rd(gp).get("structures") or []:
            if isinstance(s, dict) and s.get("landmark") and s.get("id"):
                out.add(s["id"])
    return out


def _region(kind, spec, e, shift, world, outline_shifts=None):
    """Where the entry is, in level-world metres (structure frames and the layout shift applied), or None.

    For area entries whose `by` references `structure:<outline>`, `outline_shifts` supplies that
    structure's layout `shift_m` so the entry's region aligns with the compiled shifted building."""
    from structure import level_frame, rbox
    parts = []
    ol_shifts = outline_shifts or {}

    def frame(name=None):
        return level_frame(spec, name, shift)

    def local_poly(poly, name=None):
        f = frame(name)
        return Polygon([f.xy(*p) for p in poly.exterior.coords])

    def outline_geom(oid, moved):
        g = world.by_id()[oid].geom
        if moved:
            return affinity.translate(g, *shift)
        osh = ol_shifts.get(oid)
        if osh and (abs(osh[0]) > 1e-6 or abs(osh[1]) > 1e-6):
            return affinity.translate(g, *osh)
        return g

    def item(coll, iid):
        return next((x for x in spec.get(coll, []) if x.get("id") == iid), None)

    for b in e.get("by") or []:
        k, _, rest = str(b).partition(":")
        try:
            if kind == "area":
                if k == "ground":
                    from groundz import polygon
                    parts += [polygon(p) for p in item("ground", rest)["polys"]]
                elif k in ("fixture", "object"):
                    x = item(k + "s", rest)
                    parts.append(Point(x["at"]).buffer(max((x.get("size_m") or [1, 1])[:2]) / 2 + 1))
                elif k == "marking":
                    x = item("markings", rest)
                    parts.append(LineString(x["line"]).buffer(x.get("width_m", 0.2) / 2 + 1) if "line" in x else Polygon(x["poly"]))
                elif k in ("blocker", "passage"):
                    parts.append(LineString(item(k + "s", rest)["line"]).buffer(1.5))
                elif k == "boundary":
                    x = item("boundary", rest)
                    parts.append(LineString([x["from"], x["to"]]).buffer(1.5))
                elif k == "structure":
                    parts.append(outline_geom(rest, False))
                continue
            sh = spec.get("shell", {})
            if k == "shell":
                parts.append(outline_geom(spec["outline"], True))
            elif k == "facade":
                tid, _, edge = rest.rpartition("/")
                oid = next(t["outline"] for t in sh.get("tiers", []) if t.get("id") == tid) if tid else spec["outline"]
                c = list(outline_geom(oid, True).exterior.coords)
                parts.append(LineString([c[int(edge)], c[int(edge) + 1]]).buffer(3))
            elif k == "entrance":
                for part in [sh] + sh.get("tiers", []):
                    x = next((en for en in part.get("entrances", []) if en.get("id") == rest), None)
                    if x is None:
                        continue
                    oid = part.get("outline", spec["outline"])
                    c = list(outline_geom(oid, True).exterior.coords)
                    seg = LineString([c[x["edge"]], c[x["edge"] + 1]])
                    parts.append(seg.interpolate(x.get("s", 0)).buffer(3))
                    break
            elif k == "roof_box":
                x = next(r for part in [sh] + sh.get("tiers", []) for r in part.get("roof_boxes", []) if r.get("id") == rest)
                parts.append(local_poly(rbox(x["rect"])))
            elif k == "core":
                x = item("cores", rest)
                parts.append(local_poly(rbox(x["rect"])) if x.get("rect") else outline_geom(spec["outline"], True))
            elif k in ("space", "interior"):
                if k == "interior":
                    lv, sid = item("interiors", rest)["space"]
                else:
                    lv, _, sid = rest.partition("/")
                if lv == "core":
                    x = item("cores", sid)
                    parts.append(local_poly(rbox(x["rect"])) if x.get("rect") else outline_geom(spec["outline"], True))
                    continue
                fl = next(f for f in spec.get("floors", []) if str(f.get("level")) == str(lv))
                sp = next(s for s in fl.get("spaces", []) if s.get("id") == sid)
                polys = [Polygon(sp["poly"])] if sp.get("poly") else [rbox(r) for r in sp.get("rects", [])]
                parts += [local_poly(p, sp.get("frame")) for p in polys]
            elif k in ("fixture", "object"):
                x = item(k + "s", rest)
                pt = frame(x.get("frame")).xy(*x["at"])
                parts.append(Point(pt).buffer(max((x.get("size_m") or [1, 1])[:2]) / 2 + 1))
        except (KeyError, StopIteration, IndexError, TypeError, ValueError):
            continue
    xy = (lambda p: frame().xy(*p)) if kind == "structure" else (lambda p: tuple(p[:2]))
    try:
        if "at" in e:
            parts.append(Point(xy(e["at"])).buffer(max(e.get("size_m", [1, 1])[:2]) / 2 + 1))
        if "line" in e:
            parts.append(LineString([xy(p) for p in e["line"]]).buffer(e.get("width_m", 0.2) / 2 + 1))
        if "poly" in e:
            parts.append(Polygon([xy(p) for p in e["poly"]]))
    except (TypeError, ValueError, IndexError):
        pass
    parts = [p for p in parts if not p.is_empty]
    return unary_union(parts) if parts else None


def _rings(geom):
    if geom is None:
        return None
    geom = geom.simplify(0.2)
    polys = [geom] if geom.geom_type == "Polygon" else [g for g in getattr(geom, "geoms", []) if g.geom_type == "Polygon"]
    return [[[round(x, 2), round(y, 2)] for x, y in part.exterior.coords] for p in polys for part in solid_parts(p)]


def _routes(src, kinds):
    lines = []
    for pid, spec in src.items():
        if kinds[pid] != "area":
            continue
        r = spec.get("route", {})
        lines += [r["main"]] + [a["path"] for a in r.get("alts", [])]
    return [LineString(x) for x in lines if len(x) > 1]


def _face_seen(foot, i, routes, rng):
    """Some route point is in front of the wall within rng metres and the straight line to it does not cross the building."""
    c = list(foot.exterior.coords)
    (x0, y0), (x1, y1) = c[i][:2], c[i + 1][:2]
    mid = Point((x0 + x1) / 2, (y0 + y1) / 2)
    L = math.hypot(x1 - x0, y1 - y0) or 1
    n = ((y1 - y0) / L, -(x1 - x0) / L)
    if foot.contains(Point(mid.x + n[0] * 0.5, mid.y + n[1] * 0.5)):
        n = (-n[0], -n[1])
    start = Point(mid.x + n[0] * 0.3, mid.y + n[1] * 0.3)
    inner = foot.buffer(-0.1)
    for line in routes:
        steps = max(int(line.length / 2), 1)
        for k in range(steps + 1):
            p = line.interpolate(k / steps, normalized=True)
            dx, dy = p.x - mid.x, p.y - mid.y
            if dx * n[0] + dy * n[1] > 0 and math.hypot(dx, dy) <= rng and not LineString([start, p]).intersects(inner):
                return True
    return False


def level(level_no, lay, src, kinds, shifts, lvl, ok, warn):
    """Cross-file element-table checks for kit spec; returns the level summary written to design/detail/L<nn>/ident.json."""
    from geo import load
    world = load()
    old = approved_before(level_no)
    G = "要素表"
    # KIT-U40 (P-kit-ident-area-structure-shift-20261224): map every shifted structure outline
    # (main + tiers) to its layout shift_m so area entries referencing `by: structure:<outline>` align.
    outline_shifts: dict[str, tuple[float, float]] = {}
    for pid, s in src.items():
        if kinds.get(pid) != "structure":
            continue
        sh = shifts.get(pid, (0.0, 0.0))
        if abs(float(sh[0])) <= 1e-6 and abs(float(sh[1])) <= 1e-6:
            continue
        sh_t = (float(sh[0]), float(sh[1]))
        if s.get("outline"):
            outline_shifts[str(s["outline"])] = sh_t
        for t in (s.get("shell") or {}).get("tiers") or []:
            if isinstance(t, dict) and t.get("outline"):
                outline_shifts[str(t["outline"])] = sh_t

    def need(name, passed, detail=""):
        if old:
            if not passed:
                warn(f"[{G}] {name}" + (f" | {detail}" if detail else "") + "（本关 D6 拍板早于要素表，只提醒）")
        else:
            ok(G, name, passed, detail)

    missing = [pid for pid in src if "ident" not in src[pid]]
    need("每个结构体和开放区都写了要素表（确实没有能认出的东西写 ident: [] 和 ident_why）", not missing, "、".join(missing))
    entries = []
    from project import sources
    srcs = sources()
    for pid, spec in src.items():
        for e in spec.get("ident") or []:
            if not isinstance(e, dict) or not text(e.get("id")):
                continue
            geom = _region(kinds[pid], spec, e, shifts.get(pid, (0, 0)), world, outline_shifts=outline_shifts)
            row = {"key": f"{pid}/ident/-/{e['id']}", "owner": pid, "piece": kinds[pid]}
            row.update({k: e[k] for k in ("id", "what", "why", "refs", "compare", "by", "face", "geometry", "at", "size_m",
                                          "line", "width_m", "poly", "density", "h_m", "how") if k in e})
            row["region_m"] = _rings(geom)
            if kinds[pid] == "area":
                hit_sh = [
                    outline_shifts[b.split(":", 1)[1]]
                    for b in (e.get("by") or [])
                    if isinstance(b, str) and b.startswith("structure:") and b.split(":", 1)[1] in outline_shifts
                ]
                if hit_sh:
                    row["shifted_m"] = [round(hit_sh[0][0], 3), round(hit_sh[0][1], 3)]
            entries.append(row)
    # landmarks: each has entries, and its photos are official or confirmed
    marks = []
    for name, kind, ref in landmarks(level_no, lvl):
        if kind == "area":
            rows = [r for r in entries if r["owner"] == ref]
        else:
            owners = {pid for pid, s in src.items() if kinds[pid] == "structure" and (
                pid == ref or s.get("outline") == ref or any(t.get("outline") == ref for t in s.get("shell", {}).get("tiers", [])))}
            rows = [r for r in entries if r["owner"] in owners or f"structure:{ref}" in (r.get("by") or [])]
        for r in rows:
            r["landmark"] = True
        marks.append({"name": name, "kind": kind, "ref": ref, "entries": [r["key"] for r in rows]})
        need(f"地标 {name} 有要素表条目", bool(rows))
        weak = [r["key"] for r in rows if not any((srcs.get(x) or {}).get("grade") in LANDMARK_GRADES for x in r.get("refs") or [])]
        need(f"地标 {name} 的要素都有“官方”或“确认”等级的照片", not weak, "、".join(weak))
    # facades named by an entry should be seen from the route (a reminder only)
    routes = _routes(src, kinds)
    rng = dec("ident_preview_range_m")
    for r in entries:
        face = r.get("face")
        if face is None or not routes:
            continue
        try:
            spec = src[r["owner"]]
            if r["piece"] == "area":
                oid = next(b.split(":", 1)[1] for b in r["by"] if b.startswith("structure:"))
                osh = outline_shifts.get(oid, (0.0, 0.0))
                g_oid = world.by_id()[oid].geom
                foot = affinity.translate(g_oid, *osh) if (abs(osh[0]) > 1e-6 or abs(osh[1]) > 1e-6) else g_oid
                i = int(face)
            else:
                tid, _, k = str(face).rpartition("/")
                oid = next(t["outline"] for t in spec["shell"].get("tiers", []) if t.get("id") == tid) if tid else spec["outline"]
                foot, i = affinity.translate(world.by_id()[oid].geom, *shifts.get(r["owner"], (0, 0))), int(k)
            if not _face_seen(foot, i, routes, rng):
                warn(f"[{G}] {r['key']} 的 face {face} 从路线上看不到（{rng:g} m 内没有正对它的路线点）：确认是不是写错了边")
        except (KeyError, StopIteration, IndexError, ValueError):
            continue
    for r in entries:
        if r.get("region_m") is None and not text(r.get("how")):
            ok(G, f"{r['key']} 能从承载元素或自带位置定出在哪", False)
    body = {"level": level_no, "entries": entries, "landmarks": marks}
    body["sha"] = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
    return body


def write_summary(level_no, body):
    p = level_dir(level_no) / "ident.json"
    if not body["entries"] and not p.exists():
        return
    if not p.exists() or rd(p) != body:  # unchanged content keeps its time
        wr(p, body)


def load_summary(level_no):
    p = level_dir(level_no) / "ident.json"
    return rd(p) if p.exists() else None


# ---------------------------------------------------------------- before compiling (kit ident)

def _vmf_contents(vmf_path):
    """Materials on brushes, props and named entities of the map and its instances, in map Hammer units."""
    from vmap import read_vmf_entities
    out = {"brushes": [], "props": [], "ents": []}

    def walk(path, origin, yaw, fix, depth):
        a = math.radians(yaw)

        def tf(x, y):
            return (origin[0] + x * math.cos(a) - y * math.sin(a), origin[1] + x * math.sin(a) + y * math.cos(a))

        def box(solid):
            lo, hi = solid.get_bbox()
            pts = [tf(x, y) for x in (lo.x, hi.x) for y in (lo.y, hi.y)]
            return Polygon(pts).convex_hull, origin[2] + lo.z, origin[2] + hi.z

        vmf = read_vmf_entities(Path(path), [], "VMF")
        for solid in vmf.brushes:
            out["brushes"].append(({s.mat.lower() for s in solid.sides}, *box(solid)))
        for ent in vmf.entities:
            cls = ent["classname"].lower()
            name = ent["targetname"]
            if name and fix:
                name = fix(name)
            pos = None
            if ent["origin"]:
                x, y, z = (float(v) for v in ent["origin"].split()[:3])
                pos = (*tf(x, y), origin[2] + z)
            if cls == "func_instance" and ent["file"] and depth < 4:
                sub = (Path(path).parent / ent["file"]).resolve()
                if sub.exists():
                    style, iname = ent["fixup_style"] or "0", ent["targetname"]
                    sub_fix = (None if style == "2" or not iname else
                               (lambda n, iname=iname: f"{iname}-{n}") if style == "0" else (lambda n, iname=iname: f"{n}-{iname}"))
                    yaw2 = yaw + float((ent["angles"] or "0 0 0").split()[1])
                    walk(sub, pos or origin, yaw2, sub_fix, depth + 1)
                continue
            shapes = []
            for solid in ent.solids:
                shp, z0, z1 = box(solid)
                out["brushes"].append(({s.mat.lower() for s in solid.sides}, shp, z0, z1))
                shapes.append(shp)
            if ent["model"].lower().endswith(".mdl") and pos:
                out["props"].append((ent["model"].lower().replace("\\", "/"), pos, float(ent["modelscale"] or 1)))
            if name:
                where = unary_union(shapes) if shapes else (Point(pos[:2]) if pos else None)
                out["ents"].append((name.lower(), ent["targetname"].lower(), where))

    walk(vmf_path, (0.0, 0.0, 0.0), 0.0, None, 0)
    return out


def _model_height_m(model):
    import game
    try:
        return game.model_info(model)["size_u"][2] * U
    except Exception:  # custom or missing model: the height is not checked, and the report says so
        for d in root().iterdir():
            p = d / model
            if d.is_dir() and p.is_file():
                try:
                    from srctools.filesys import RawFileSystem
                    from srctools.mdl import Model
                    fs = RawFileSystem(d)
                    md = Model(fs, fs[model])
                    return (md.hull_max.z - md.hull_min.z) * U
                except Exception:
                    return None
        return None


def _sig(made):
    return json.dumps(sorted(json.dumps(x, sort_keys=True, ensure_ascii=False) for x in made or []), ensure_ascii=False)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _crop_render_region(arr, side_by_side: bool):
    """For side-by-side (reference | render) pairs, isolate the right-hand game render half so the
    never-changing left reference photo never dilutes pixel-change statistics."""
    if side_by_side and arr.ndim == 3 and arr.shape[1] >= 32:
        return arr[:, arr.shape[1] // 2:, :]
    return arr


def images_substantially_same(
    path_a: Path,
    path_b: Path,
    *,
    side_by_side: bool = False,
    px_thresh: float = 5.0,
    max_diff_ratio: float = 0.002,
    max_p9995: float = 15.0,
    max_block_mean: float = 12.0,
    block_size: int = 16,
) -> tuple[bool, float, float]:
    """Dual-feature rendered-image comparison resilient to AA/SSAO micro-jitter yet sensitive to local edits.

    When `side_by_side=True`, only the right-hand rendered half is compared.
    Returns `(same, changed_pixel_ratio, max_block_mean_diff)` where `same` is True iff byte-identical OR:
      1) fraction of pixels with channel-max diff > 5 is < 0.2% (`max_diff_ratio`);
      2) 99.95th percentile of per-pixel max diff <= 15 (`max_p9995`);
      3) no 16x16 local tile has mean per-pixel max diff > 12 (`max_block_mean`).
    """
    if not (path_a.is_file() and path_b.is_file()):
        return False, 1.0, 255.0
    if file_sha256(path_a) == file_sha256(path_b):
        return True, 0.0, 0.0
    try:
        import numpy as np
        from PIL import Image
        with Image.open(path_a) as ia, Image.open(path_b) as ib:
            if ia.size != ib.size:
                return False, 1.0, 255.0
            arr_a = _crop_render_region(np.asarray(ia.convert("RGB"), dtype=np.float32), side_by_side)
            arr_b = _crop_render_region(np.asarray(ib.convert("RGB"), dtype=np.float32), side_by_side)
        per_px = np.abs(arr_a - arr_b).max(axis=2)
        changed_ratio = float((per_px > px_thresh).mean())
        p9995 = float(np.percentile(per_px, 99.95))
        h, w = per_px.shape
        bh, bw = h // block_size, w // block_size
        if bh >= 1 and bw >= 1:
            trimmed = per_px[:bh * block_size, :bw * block_size]
            blocks = trimmed.reshape(bh, block_size, bw, block_size).mean(axis=(1, 3))
            worst_block = float(blocks.max())
        else:
            worst_block = float(per_px.mean())
        same = (changed_ratio < max_diff_ratio) and (p9995 <= max_p9995) and (worst_block <= max_block_mean)
        return same, changed_ratio, worst_block
    except Exception:
        return False, 1.0, 255.0


def _resolve_project_file(path_str) -> Path | None:
    if not text(path_str):
        return None
    r = root()
    p = Path(path_str)
    if not p.is_absolute():
        p = r / p
    try:
        rp = p.resolve()
        if not rp.is_relative_to(r.resolve()):
            return None
        return rp if rp.is_file() else None
    except OSError:
        return None


def row_image_key(row: dict) -> str:
    """Per-entry picture fingerprint for deduplicating failed review rounds.

    Prefers the entry's own rendered image hash (`image_sha256` / `review_pair_sha256`) so re-submitting an
    unchanged side-by-side render never burns extra rounds; falls back to whole-map `visual_sha`/`bsp_sha256`
    for legacy review rows.
    """
    for k in ("eye_sha256", "image_sha256", "review_pair_sha256", "visual_sha", "bsp_sha256"):
        v = row.get(k)
        if text(v):
            return str(v).strip()
    return ""


def entry_design_sha(entry: dict | None) -> str:
    """Stable fingerprint of an ident entry's design specification & references.

    When design criteria (`compare`, `refs`, `what`, `region_m`) change, failed-round buckets automatically
    reset so prior failures under an older design do not permanently trip the 3-round breaker.
    """
    if not isinstance(entry, dict):
        return ""
    payload = {
        "what": entry.get("what"),
        "compare": sorted(str(x) for x in (entry.get("compare") or [])),
        "refs": sorted(str(x) for x in (entry.get("refs") or [])),
        "region_m": entry.get("region_m"),
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def approval_in_review_log(key: str, mode: str, approval: str) -> tuple[bool, str]:
    """Verify that a `dropped` or `deferred_to_g9` approval has a matching entry in `design/REVIEW-LOG.md`."""
    if not text(approval):
        return False, "缺少 approval 负责人同意原话"
    rlog = root() / "design" / "REVIEW-LOG.md"
    if not rlog.is_file():
        return False, "缺少 design/REVIEW-LOG.md：无负责人拍板留痕"
    content = rlog.read_text(encoding="utf-8", errors="ignore")
    if key in content:
        return True, ""
    return False, f"design/REVIEW-LOG.md 中找不到 {key} 的 {mode} 批准记录（禁止仅在 ident.done.json 自填 approval）"


def _pose_equal(p1, p2, pos_tol: float = 1.0, ang_tol: float = 1.0) -> bool:
    """Compare two camera poses (list/dict) within small float tolerances."""
    if p1 is None or p2 is None:
        return True
    try:
        if isinstance(p1, dict) and isinstance(p2, dict):
            pos1, pos2 = p1.get("pos"), p2.get("pos")
            if pos1 is not None and pos2 is not None:
                if math.dist([float(x) for x in pos1], [float(x) for x in pos2]) > pos_tol:
                    return False
            for k in ("yaw", "pitch", "fov"):
                if k in p1 and k in p2:
                    d = abs(float(p1[k]) - float(p2[k]))
                    if k == "yaw":
                        d = abs((d + 180.0) % 360.0 - 180.0)
                    if d > ang_tol:
                        return False
            return True
        return p1 == p2
    except (TypeError, ValueError):
        return p1 == p2


def _pick_render_image(row: dict) -> tuple[Path | None, bool]:
    """Prefer pure rendered `eye_image` / `eye` over side-by-side `image` / `review_image`.
    Returns `(resolved_path, is_side_by_side)`."""
    for k in ("eye_image", "eye"):
        p = _resolve_project_file(row.get(k))
        if p is not None:
            return p, False
    for k in ("image", "review_image"):
        p = _resolve_project_file(row.get(k))
        if p is not None:
            return p, True
    return None, False


def _same_as_prev_image(cur_row: dict, prev_row: dict) -> tuple[bool, str]:
    """Check whether current rendered image for an entry has no substantive visual change from `prev_row`.

    Uses pure render (`eye_image`/`eye`) when available, otherwise compares only the right render half of a
    side-by-side pair. Detects in-place file overwrite when `cur_p == prev_p` without an archived previous image.
    """
    cur_p, cur_sbs = _pick_render_image(cur_row)
    prev_sha = str(prev_row.get("eye_sha256") or prev_row.get("image_sha256") or prev_row.get("review_pair_sha256") or "").strip()
    cur_sha = str(cur_row.get("eye_sha256") or cur_row.get("image_sha256") or cur_row.get("review_pair_sha256") or "").strip()
    if not cur_sha and cur_p is not None:
        cur_sha = file_sha256(cur_p)
    if cur_sha and prev_sha and cur_sha == prev_sha:
        return True, "字节指纹完全一致（0.0% 像素变化）"
    prev_p = None
    prev_sbs = cur_sbs
    for k, sbs in (("prev_eye_image", False), ("prev_image", cur_sbs), ("eye_archive", False), ("image_archive", cur_sbs)):
        cand = _resolve_project_file(cur_row.get(k) or prev_row.get(k))
        if cand is not None:
            prev_p, prev_sbs = cand, sbs
            break
    if prev_p is None:
        prev_p, prev_sbs = _pick_render_image(prev_row)
    if cur_p is not None and prev_p is not None:
        if cur_p == prev_p:
            if not prev_sha:
                return True, "原地覆写同一路径且未归档上轮图档/指纹（请按轮次独立目录存图并写 image_sha256）"
            return False, ""
        same, ratio, worst_blk = images_substantially_same(prev_p, cur_p, side_by_side=(cur_sbs and prev_sbs))
        if same:
            return True, f"渲染区变更像素 {ratio:.2%} < 0.2% 且最大 16×16 块均差 {worst_blk:.1f} <= 12"
    return False, ""


def _reviews(level_no):
    p = root() / "work" / f"L{level_no:02d}" / "ident-review.json"
    rows = rd(p) if p.exists() else []
    return rows if isinstance(rows, list) else []


def review_evidence(level_no):
    path = root() / "work" / f"L{level_no:02d}" / "ident-review-evidence.json"
    try:
        rows = rd(path) if path.exists() else []
    except ValueError as exc:
        raise KitError(f"{rel(path)} 不是有效的 JSON") from exc
    by_picture = {}
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and text(row.get("id")) and text(row.get("visual_sha")):
            key = (row["id"], row["visual_sha"])
            by_picture[key] = None if key in by_picture else row.get("items")
    return by_picture


def _incomparable(answer):
    return isinstance(answer, str) and answer.strip().startswith("不可比")


def review_differences(row, compare):
    result = row.get("result") or {}
    if not isinstance(result, dict):
        return {}
    return {item: result.get(item) or "没答" for item in compare
            if not _incomparable(result.get(item)) and not str(result.get(item) or "").startswith("一样")}


def review_failed(row, compare):
    return bool(review_differences(row, compare))


def _norm_review_text(value) -> str:
    return re.sub(r"\s+", "", str(value or ""))


def _norm_result_text(result) -> tuple[str, int]:
    if isinstance(result, dict):
        parts = []
        val_len = 0
        for k in sorted(result.keys()):
            nv = _norm_review_text(result[k])
            val_len += len(nv)
            parts.append(f"{_norm_review_text(k)}:{nv}")
        return "|".join(parts), val_len
    if isinstance(result, str):
        ns = _norm_review_text(result)
        return ns, len(ns)
    return "", 0


def _entry_change_img_sha(row: dict) -> str:
    return str(row.get("eye_sha256") or row.get("image_sha256") or "").strip()


def detect_copy_pasted_reviews(entries: list[dict], reviews: list[dict], map_hash: str) -> dict | None:
    """Detect copy-pasted review prose across the current `map_hash` round and its immediately preceding round.

    Only inspects entries that have a review row for the current `map_hash` (never scans older historical rounds
    and excludes reused entries without a current-round row) whose `eye_sha256`/`image_sha256` actually changed
    relative to the immediately preceding round. Triggers when changed entries >= 4 and at least 3 entries
    (>= 50%) have verbatim-identical normalized `result` (>= 15 value chars) or `defect_note` (>= 10 chars)."""
    by_id: dict[str, list[tuple[int, dict]]] = {}
    for idx, row in enumerate(reviews):
        if isinstance(row, dict) and text(row.get("id")):
            by_id.setdefault(str(row["id"]), []).append((idx, row))
    changed_ids: list[str] = []
    res_dup_ids: list[str] = []
    note_dup_ids: list[str] = []
    for e in entries:
        key = e.get("key")
        seq = by_id.get(key)
        if not seq:
            continue
        cur_items = [(i, r) for i, r in seq if (r.get("visual_sha") or r.get("bsp_sha256")) == map_hash]
        if not cur_items:
            continue
        ci, cur = cur_items[-1]
        prev_items = [(i, r) for i, r in seq if i < ci and (r.get("visual_sha") or r.get("bsp_sha256")) != map_hash]
        if not prev_items:
            continue
        prev = prev_items[-1][1]
        cur_sha = _entry_change_img_sha(cur)
        prev_sha = _entry_change_img_sha(prev)
        if not cur_sha or not prev_sha or cur_sha == prev_sha:
            continue
        changed_ids.append(key)
        cur_res, cur_res_len = _norm_result_text(cur.get("result"))
        prev_res, _ = _norm_result_text(prev.get("result"))
        if cur_res_len >= 15 and cur_res == prev_res:
            res_dup_ids.append(key)
        cur_note = _norm_review_text(cur.get("defect_note"))
        prev_note = _norm_review_text(prev.get("defect_note"))
        if len(cur_note) >= 10 and cur_note == prev_note:
            note_dup_ids.append(key)
    n_changed = len(changed_ids)
    if n_changed < 4:
        return None
    res_hit = len(res_dup_ids) >= 3 and (len(res_dup_ids) / n_changed) >= 0.5
    note_hit = len(note_dup_ids) >= 3 and (len(note_dup_ids) / n_changed) >= 0.5
    if not (res_hit or note_hit):
        return None
    return {
        "changed_count": n_changed,
        "changed_ids": changed_ids,
        "result_hit": res_hit,
        "result_dup_ids": res_dup_ids,
        "result_ratio": len(res_dup_ids) / n_changed,
        "note_hit": note_hit,
        "note_dup_ids": note_dup_ids,
        "note_ratio": len(note_dup_ids) / n_changed,
    }


@dataclass
class Review:
    differences: dict = field(default_factory=dict)
    incomparable: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)

    @property
    def status(self):
        if self.differences:
            return "different"
        if self.errors:
            return "pending"
        return "incomparable" if self.incomparable else "complete"


def assess_review(row, entry, evidence):
    """Use the independent record of which references were shown and what each can establish."""
    compare = entry.get("compare") or []
    result = row.get("result")
    assessed = Review(review_differences(row, compare))
    if not isinstance(result, dict):
        assessed.errors.append("result 必须逐项填写，禁止整条答不可比")
        return assessed
    picture = row.get("visual_sha")
    facts = evidence.get((entry["key"], picture)) if text(picture) else None
    for item, answer in result.items():
        if not _incomparable(answer):
            continue
        allow_general = item in ("图案", "比例")
        allow_aerial_only = item in AERIAL_ONLY_INCOMPARABLE
        if item not in compare or not (allow_general or allow_aerial_only):
            assessed.errors.append(f"{item} 禁止答不可比，仅限 compare 里的图案、比例（全航拍参照物理受限时另允许文字、高低、疏密）")
            continue
        refs = facts.get(item) if isinstance(facts, dict) else None
        if not isinstance(refs, dict) or not refs or set(entry.get("refs") or []) - refs.keys():
            assessed.errors.append(f"{item} 不可比缺当前 visual_sha 的逐项独立审阅，须列出全部设计参照和已采用的补照")
            continue
        prefix = re.match(r"^不可比\s*[：:]\s*", answer.strip())
        details = {}
        duplicate = False
        parts = re.split(r"[；;\n]", answer.strip()[prefix.end():]) if prefix else []
        for part in parts:
            label, _, detail = part.strip().replace("：", ":", 1).partition(":")
            if label.strip() in details:
                duplicate = True
            details[label.strip()] = detail.strip()
        needed = details.pop("缺", "")
        if duplicate or set(details) != set(refs) or not all(map(text, details.values())) or not text(needed):
            assessed.errors.append(f"{item} 不可比须写每张参照的物理原因及缺什么证据（缺：…）")
            continue
        srcs, errors = sources(), []
        for ref, verdict in refs.items():
            src = srcs.get(ref, {})
            aerial = is_aerial_source(src)
            if verdict == "航拍" and aerial and re.search(r"分辨率|像素|俯角|俯视|透视|拍摄距离", details[ref]):
                continue
            if allow_general and verdict in ("遮挡", "裁切") and verdict in details[ref]:
                continue
            if allow_aerial_only:
                errors.append(f"{item} 仅在全部参照均为航拍且物理受限时可答不可比，{ref} 不能答不可比")
                continue
            errors.append(f"{item} 的参照 {ref} 按可判处理，不能答不可比")
        if errors:
            assessed.errors.extend(errors)
        else:
            assessed.incomparable[item] = {"reasons": details, "needed": needed}
    return assessed


def write_review_status(path, original, statuses, visual_sha):
    """Annotate the existing list without changing any of the generator's build or approval fields."""
    if not isinstance(original, list) or not path.is_file():
        return
    rows = [{**row, **statuses[row["id"]], "review_visual_sha": visual_sha}
            if isinstance(row, dict) and row.get("id") in statuses else row for row in original]
    if rows == original:
        return
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        temp_path = Path(tmp.name)
        try:
            tmp.write(json.dumps(rows, ensure_ascii=False, indent=1) + "\n")
            tmp.close()
            if rd(path) == original:
                os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)


def failed_rounds(rows, key, compare, entry: dict | None = None):
    """Distinct rendered pictures on which this entry's eye-level comparison came out different.

    Bucketed by `(key, entry_design_sha)` when `entry` is provided (so updating design/references automatically
    resets the failure count) and keyed by per-entry `eye_sha256`/`image_sha256`/`review_pair_sha256`."""
    cur_dsha = entry_design_sha(entry) if entry is not None else ""
    want_cmp = set(compare or [])
    out = set()
    for r in rows:
        if r.get("id") != key:
            continue
        if cur_dsha and text(r.get("entry_design_sha")) and str(r.get("entry_design_sha")).strip() != cur_dsha:
            continue
        if r.get("compare") is not None and want_cmp and set(r.get("compare") or []) != want_cmp:
            continue
        if review_failed(r, compare):
            k = row_image_key(r)
            if k:
                out.add(k)
    return out


def _spec_outline_shifts(spec: dict) -> dict[str, tuple[float, float]]:
    """Extract `{outline: (dx, dy)}` for every shifted structure (main + tiers) in spec.json."""
    out: dict[str, tuple[float, float]] = {}
    for s in spec.get("structures") or []:
        sh = s.get("shift_m")
        if not (isinstance(sh, (list, tuple)) and len(sh) >= 2):
            continue
        dx, dy = float(sh[0]), float(sh[1])
        if abs(dx) <= 1e-6 and abs(dy) <= 1e-6:
            continue
        d = s.get("data") or {}
        if d.get("outline"):
            out[str(d["outline"])] = (dx, dy)
        for t in (d.get("shell") or {}).get("tiers") or []:
            if isinstance(t, dict) and t.get("outline"):
                out[str(t["outline"])] = (dx, dy)
    return out


def _entry_legacy_area_shift(e: dict, outline_shifts: dict[str, tuple[float, float]]) -> tuple[float, float]:
    """Fallback shift for legacy ident.json area entries lacking `shifted_m` (without double-shifting)."""
    if e.get("piece") != "area" or e.get("shifted_m") or not outline_shifts:
        return (0.0, 0.0)
    bys = [b for b in (e.get("by") or []) if isinstance(b, str)]
    if not bys or not all(b.startswith("structure:") for b in bys):
        return (0.0, 0.0)
    found = {outline_shifts[b.split(":", 1)[1]] for b in bys if b.split(":", 1)[1] in outline_shifts}
    if len(found) == 1:
        return next(iter(found))
    return (0.0, 0.0)


def run_check(level_no, vmf, step):
    from verify import vmf_sha
    summary = load_summary(level_no)
    if not summary:
        raise KitError(f"没有 {rel(level_dir(level_no) / 'ident.json')}：先跑 kit spec {level_no}（本关没有要素表就不用跑 kit ident）")
    step = step.upper()
    geometry_only = step in ("G3", "G4")
    scope = [e for e in summary["entries"] if e.get("geometry") or not geometry_only]
    spec = rd(level_dir(level_no) / "spec.json")
    ox, oy = spec["layout"]["origin_m"]
    outline_shifts = _spec_outline_shifts(spec)
    work = root() / "work" / f"L{level_no:02d}"
    done_p = work / "ident.done.json"
    done_rows = rd(done_p) if done_p.exists() else []
    done = {r.get("id"): r for r in done_rows if isinstance(r, dict)}
    reviews = _reviews(level_no)
    evidence = review_evidence(level_no)
    found = _vmf_contents(vmf)
    tol_u = dec("ident_place_tol_m") / U
    dens_tol = dec("ident_density_tol")
    results = []
    for e in scope:
        key, problems, notes, status = e["key"], [], [], "ok"
        row = done.get(key)
        compare = e.get("compare") or []
        failed = failed_rounds(reviews, key, compare, entry=e)
        review = None
        if row is None:
            problems.append("ident.done.json 里没有这一条：写清在 VMF 里用什么做的")
        elif row.get("done") == "dropped":
            status = "dropped"
            if not (text(row.get("reason")) and text(row.get("approval"))):
                problems.append("放弃（dropped）要写理由 reason 和负责人同意记录 approval")
            else:
                ok_ap, why_ap = approval_in_review_log(key, "dropped", row.get("approval"))
                if not ok_ap:
                    problems.append(why_ap)
        elif row.get("done") == "deferred_to_g9":
            status = "deferred_to_g9"
            if not (text(row.get("reason")) and text(row.get("approval"))):
                problems.append("带入 G9 终验（deferred_to_g9）要写理由 reason 和负责人明确同意原话 approval")
            else:
                if len(failed) < 3:
                    problems.append(f"带入 G9 终验（deferred_to_g9）仅限已满 3 轮熔断项（当前仅 {len(failed)} 轮不同画面）")
                ok_ap, why_ap = approval_in_review_log(key, "deferred_to_g9", row.get("approval"))
                if not ok_ap:
                    problems.append(why_ap)
        else:
            made = row.get("made_with") or []
            if not made or not all(isinstance(x, dict) and len([k for k in MADE_WITH if text(x.get(k))]) == 1 for x in made):
                problems.append("made_with 每项写且只写 material、model、entity 之一")
                made = []
            if e.get("region_m"):
                region = unary_union([Polygon([((x - ox) / U, (y - oy) / U) for x, y in ring]) for ring in e["region_m"]])
                ldx, ldy = _entry_legacy_area_shift(e, outline_shifts)
                if abs(ldx) > 1e-6 or abs(ldy) > 1e-6:
                    region = affinity.translate(region, ldx / U, ldy / U)
            else:
                region = None
                problems.append("设计没给出位置（只有 how）：交设计线补位置")
            near = region.buffer(tol_u) if region is not None else None
            for x in made:
                if near is None:
                    break
                if text(x.get("material")):
                    mat = x["material"].lower()
                    hit = any(mat in mats and shp.intersects(near) for mats, shp, _, _ in found["brushes"])
                    if not hit:
                        problems.append(f"材质 {x['material']} 在 VMF 里没有落在这一条的位置上")
                elif text(x.get("model")):
                    mdl = x["model"].lower().replace("\\", "/")
                    inside = [p for p in found["props"] if p[0] == mdl and near.contains(Point(p[1][:2]))]
                    if not inside:
                        problems.append(f"模型 {x['model']} 在 VMF 里没有摆在这一条的位置上")
                    elif "poly" in e and _num(e.get("density")):
                        area_m2 = region.area * U * U
                        per100 = len(inside) / area_m2 * 100 if area_m2 else 0
                        lo, hi = e["density"] * (1 - dens_tol), e["density"] * (1 + dens_tol)
                        if not lo <= per100 <= hi:
                            problems.append(f"模型 {x['model']} 的疏密 {per100:.1f} 个/100 m²，设计 {e['density']}（容差 ±{dens_tol:.0%}）")
                        if isinstance(e.get("h_m"), list):
                            h = _model_height_m(mdl)
                            if h is None:
                                notes.append(f"读不到 {x['model']} 的尺寸，高度没查")
                            else:
                                hs = [h * p[2] for p in inside]
                                out = [v for v in hs if not e["h_m"][0] - 0.05 <= v <= e["h_m"][1] + 0.05]
                                if out:
                                    problems.append(f"模型 {x['model']} 有 {len(out)}/{len(hs)} 个高度不在 {e['h_m']} m 内")
                else:
                    want = x["entity"].lower()
                    hit = [w for name, raw, w in found["ents"] if want in (name, raw)]
                    if not hit:
                        problems.append(f"VMF 里没有名为 {x['entity']} 的实体")
                    elif not any(w is None or w.intersects(near) for w in hit):
                        problems.append(f"实体 {x['entity']} 不在这一条的位置上")
            last = next((r for r in reversed(reviews) if r.get("id") == key), None)
            review = assess_review(last, e, evidence) if last is not None else None
            first_r = next((r for r in reviews if r.get("id") == key and r.get("pose") is not None), None)
            if first_r is not None and row.get("pose") is not None:
                if not _pose_equal(first_r.get("pose"), row.get("pose")) and not text(row.get("reframe_reason")):
                    problems.append("相对首轮眼高机位（pose）发生改动但未写 reframe_reason：禁止暗改机位绕过比对")
            if review and review.differences:
                if _sig(made) == _sig(last.get("made_with")):
                    problems.append("上次眼高比对没过，这次做法（made_with）没变：要换做法")
                if not text(row.get("changed")):
                    problems.append("上次眼高比对没过：changed 写一句这次改了什么")
                same_img, why_same = _same_as_prev_image(row, last)
                if same_img:
                    problems.append(f"上次眼高比对没过，但当前渲染图与上轮画面无实质变化（{why_same}）：须真改画面重渲，禁止空转重审")
        if len(failed) >= 3 and status not in ("dropped", "deferred_to_g9") and (review is None or review.differences or not review.incomparable):
            status = "stopped"
            notes.append(f"已比对 {len(failed)} 轮不同画面仍不一样：触发熔断硬停（绝不自动放行），交负责人逐条裁决（继续返工 / dropped / deferred_to_g9）")
            problems = []
        if review:
            if review.status == "incomparable":
                status = "incomparable"
                notes.append("眼高比对有不可比项：" + "、".join(review.incomparable))
        if problems:
            status = "missing"
        results.append({"key": key, "what": e.get("what"), "status": status, "problems": problems, "notes": notes,
                        "review_errors": review.errors if review else [],
                        "made_with": (row or {}).get("made_with")})
    bad = [r for r in results if r["status"] == "missing" or r["review_errors"]]
    rec = {"level": level_no, "step": step, "scope": "geometry" if geometry_only else "all", "vmf": rel(vmf),
           "vmf_sha": vmf_sha(vmf), "ident_sha": summary["sha"], "passed": not bad, "entries": results}
    wr(work / "ident-check.json", rec)
    for r in results:
        if r["status"] != "ok" or r["notes"] or r["review_errors"]:
            print(f"{'差 ' if r['status'] == 'missing' or r['review_errors'] else '注 '}{r['key']}（{r['what']}）："
                  + "；".join(r["problems"] + r["review_errors"] + r["notes"]))
    print(f"kit ident L{level_no:02d}（{step}，{'只查 geometry 条目' if geometry_only else '全部条目'}）：{len(results)} 条，"
          f"{'全部做了' if not bad else f'还差 {len(bad)} 条，先补完再编译'}；{rel(work / 'ident-check.json')}")
    return 1 if bad else 0


def gate(level_no, vmf, step):
    """kit verify runs its technical checks only after kit ident found every element of the table in this VMF."""
    summary = load_summary(level_no)
    if not summary or not summary.get("entries"):
        return None
    geometry_only = step in ("G3", "G4")
    need = [e for e in summary["entries"] if e.get("geometry") or not geometry_only]
    if not need:
        return None
    from verify import vmf_sha
    p = root() / "work" / f"L{level_no:02d}" / "ident-check.json"
    run = f"kit ident {level_no} --vmf <VMF> --step {step}"
    if not p.exists():
        return [f"还没跑 {run}：要素表 {len(need)} 条都没核对过"]
    rec = rd(p)
    if rec.get("vmf_sha") != vmf_sha(vmf):
        return [f"kit ident 核对的不是这份 VMF（VMF 或实例文件之后改过）：重跑 {run}"]
    if rec.get("ident_sha") != summary.get("sha"):
        return [f"要素表在 kit ident 之后改过：重跑 {run}"]
    if not geometry_only and rec.get("scope") != "all":
        return [f"kit ident 只查了 geometry 条目（G3、G4 的范围）：G5 起重跑 {run}"]
    rows = {r["key"]: r for r in rec.get("entries", [])}
    miss = [e for e in need if rows.get(e["key"], {}).get("status") not in ("ok", "dropped", "deferred_to_g9", "stopped", "incomparable")]
    if not miss:
        return None
    return [f"要素表还差 {len(miss)} 条"] + [f"{e['key']}（{e.get('what', '')}）：" + "；".join(rows.get(e["key"], {}).get("problems") or ["没核对"])
                                         for e in miss]


# ---------------------------------------------------------------- D6 image comparison (kit detail describe)

def _place_names(spec, plan_lvl, world):
    from project import campaign
    names = {campaign().get("title"), campaign().get("subtitle"), plan_lvl.get("name")}
    names |= {s.get("name") for s in plan_lvl.get("sections", [])}
    for s in spec["structures"]:
        names |= {s["data"].get("name"), s["data"].get("title")}
    for a in spec["areas"]:
        names.add(a["data"].get("title"))
        names |= {g.get("name") for g in a["data"].get("structures", [])}
    for b in world.buildings:
        names.add(b.name)
    return sorted((n for n in names if isinstance(n, str) and len(n.strip()) >= 2), key=len, reverse=True)


def _clean(s, names):
    s = str(s or "")
    for n in names:
        s = s.replace(n, "")
    return s.strip("，、；：（） ")


def describe(level_no):
    from geo import load
    from project import plan_level
    ld = level_dir(level_no)
    vp = ld / "preview.json"
    if not vp.exists():
        raise KitError(f"没有 {rel(vp)}：先写视点（[{{id, at, yaw_deg, photo}}]，见 D6）")
    views = rd(vp).get("views") or []
    cap = dec("ident_preview_views_max")
    if not views or len(views) > cap:
        raise KitError(f"视点要 1–{cap} 个，现在 {len(views)} 个")
    spec = rd(ld / "spec.json")
    _, lvl = plan_level(level_no)
    world = load()
    names = _place_names(spec, lvl, world)
    rng = dec("ident_preview_range_m")
    gtypes = {g["id"]: g for g in dec("ground_types")}
    summary = load_summary(level_no) or {"entries": []}
    things = []  # (geometry in level metres, text, ident key or None)
    outline_shifts = _spec_outline_shifts(spec)
    for a in spec["areas"]:
        d = a["data"]
        from groundz import polygon
        for g in d.get("ground", []):
            gt = gtypes.get(g.get("surface"), {})
            look = gt.get("look") or gt.get("name") or g.get("surface")
            things.append((unary_union([polygon(p) for p in g["polys"]]), f"地面：{look}", None))
        for mk in d.get("markings", []):
            shp = LineString(mk["line"]).buffer(0.5) if "line" in mk else Polygon(mk["poly"])
            w = f"，宽 {mk['width_m']} m" if mk.get("width_m") else ""
            things.append((shp, f"{mk.get('color', '')}色标线{w}（{mk.get('what', '')}）", None))
        for fx in d.get("fixtures", []):
            sz = "×".join(f"{v:g}" for v in fx.get("size_m", []))
            things.append((Point(fx["at"]), f"{fx.get('what', fx.get('kind'))}（约 {sz} m）", None))
        for o in d.get("objects", []):
            things.append((Point(o["at"]), str(o.get("what") or o.get("kind")), None))
        for b in d.get("boundary", []):
            if b.get("kind") == "barrier":
                things.append((LineString([b["from"], b["to"]]), f"{b.get('h_m', '')} m 高的{(b.get('five') or {}).get('挡什么', '围挡')}", None))
        for g in d.get("structures", []):
            if g.get("grade") == "远景" and g.get("outline") in world.by_id():
                g_geom = world.by_id()[g["outline"]].geom
                osh = outline_shifts.get(str(g["outline"]), (0.0, 0.0))
                if abs(osh[0]) > 1e-6 or abs(osh[1]) > 1e-6:
                    g_geom = affinity.translate(g_geom, *osh)
                things.append((g_geom, f"远处建筑，约 {g.get('height_m', '')} m 高：{g.get('look', '')}", None))
        for at in d.get("atmosphere", []):
            if "area" in at.get("scope", []):
                things.append((Polygon(d["area"]), f"整体氛围：{at.get('text', '')}", None))
    for s in spec["structures"]:
        d = s["data"]
        if d.get("outline") not in world.by_id():
            continue
        shift = tuple((s.get("shift_m") or [0, 0])[:2])
        foot = affinity.translate(world.by_id()[d["outline"]].geom, *shift)
        storeys = d.get("storeys") or []
        h = sum(x.get("height_m", 0) for x in storeys)
        units = sorted({u.get("type") for u in (d.get("shell", {}).get("units") or {}).values() if isinstance(u, dict)})
        things.append((foot, f"{len(storeys)} 层建筑，约 {h:.0f} m 高" + (f"，外墙有{'、'.join(units)}" if units else ""), None))
    for e in summary["entries"]:
        if e.get("region_m"):
            geom = unary_union([Polygon(r) for r in e["region_m"]])
            ldx, ldy = _entry_legacy_area_shift(e, outline_shifts)
            if abs(ldx) > 1e-6 or abs(ldy) > 1e-6:
                geom = affinity.translate(geom, ldx, ldy)
            things.append((geom, f"{e.get('what', '')}", e["key"]))
    out = []
    for v in views:
        at = Point(v["at"][:2])
        yaw = v.get("yaw_deg", 0)
        fov = v.get("fov_deg", 90)
        bands = {"近处": [], "中景": [], "远处": []}
        keys = []
        for geom, label, key in things:
            if geom.contains(at):
                dist, ok_dir = 0.0, True
            else:
                near = nearest_points(geom, at)[0]
                dist = at.distance(geom)
                pts = [near, geom.representative_point()] if geom.geom_type != "Point" else [geom]
                ok_dir = any(abs((math.degrees(math.atan2(p.y - at.y, p.x - at.x)) - yaw + 180) % 360 - 180) <= fov / 2 for p in pts)
            if dist > rng or not ok_dir:
                continue
            label = _clean(label, names)
            if not label:
                continue
            band = "近处" if dist < 15 else "中景" if dist < 60 else "远处"
            if label not in bands[band]:
                bands[band].append(label)
            if key:
                keys.append(key)
        lines = [f"写实照片，人眼高度约 1.7 m，水平视角 {fov}°。时间：{lvl.get('time') or '白天'}；天气：{lvl.get('weather') or '晴'}。",
                 "画面里从近到远："]
        lines += [f"{b}：" + "；".join(xs) for b, xs in bands.items() if xs]
        lines.append("只画上面写到的东西。")
        prompt = "\n".join(lines)
        out.append({"id": v["id"], "photo": v.get("photo"), "at": v["at"], "yaw_deg": yaw, "prompt": prompt,
                    "prompt_sha": hashlib.sha256(prompt.encode()).hexdigest()[:16], "ident": sorted(set(keys))})
    p = ld / "preview" / "prompts.json"
    wr(p, {"level": level_no, "views": out})
    for v in out:
        print(f"== 视点 {v['id']}（照片 {v['photo']}）\n{v['prompt']}\n")
    print(f"{len(out)} 个视点的描述写进 {rel(p)}；生图后按 D6 派子 agent 对照，结果写 {rel(ld / 'PREVIEW-REVIEW.json')}")
    return 0
