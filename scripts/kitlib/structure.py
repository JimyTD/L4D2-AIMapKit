"""kit detail structure: check one structure file (references/format/structure.md).

Shell first, interior only where needed. A structure may be split into a shell file plus one file per
floor ("parts" in the shell file); they are merged before checking. Writes next to the source JSON:
  <id>.check.json  check report
  <id>.build.json  build-facing data: facade openings expanded one by one, spaces, doors, closed doors,
                   walls, stairs and objects, all explicit, metres plus Hammer units, sources resolved
  <id>.html        self-contained review page for people
Numbers that differ between maps come from standards/decisions.json.
"""

from __future__ import annotations

import html
import json
import math
import heapq
import re
import sys
from collections import deque
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import nearest_points, unary_union

import fmt
import imagery
from geo import load, solid_parts
from project import KIT, UNIT_M, KitError, decisions, decisions_stamp, plan_level, rel, root, sources

GRADES = {"实测", "确认", "推断", "假设", "改动"}
SPACE_KINDS = {"corridor", "room", "hall", "service", "balcony", "void"}
VOID_EDGES = {"rail", "parapet", "wall"}
VOID_TOPS = {"skylight", "slab"}
DOOR_STATES = {"open", "locked", "blocked", "event_open"}
DOOR_KINDS = {"door", "opening", "shutter", "gate"}
OBJ_KINDS = {"button", "item_spawn", "saferoom_door", "alarm", "clutter_block", "prop", "event_door", "fire", "elevator", "mounted_gun", "infected"}
FIXTURE_KINDS = {"furniture", "equipment", "partition", "clutter", "plant", "structure"}
PASSABLE = {"open", "event_open"}
FIVE = ("挡什么", "玩家翻越", "感染者翻越", "视线", "理由")
DOOR_ON_EDGE_TOL = 0.35  # m: a door segment may sit this far off the shared edge (drawing tolerance)
OBJECT_PLAN_PREFIX = ("play:", "item:", "event:", "room:")
# interior intent (references/format/structure.md "室内意图"): what every entry must say. Any other field
# (older drafts wrote first_sight, has, surfaces, seen, same_as) is accepted and ignored.
INTERIOR_NEED = ("is", "now")


def m2u(m):
    return m / UNIT_M


def plan_refs_valid(lvl):
    """Every plan entry a design file may point at (references/format/common.md, plan_refs)."""
    valid = {f"room:{lvl['start_room']}", f"room:{lvl['end_room']}"} | {f"section:{s['key']}" for s in lvl["sections"]}
    for k in ("events", "items", "blocks", "spawns", "holds"):
        valid |= {f"{k[:-1]}:{i}" for i in range(len(lvl.get(k, [])))}
    valid |= {f"play:{p['id']}" for p in lvl.get("plays", [])}
    return valid


def merge_parts(spec, path):
    """A structure split into files: the shell file lists "parts" (floor files next to it); each part
    holds {"floors": [...], "objects": [...], "fixtures": [...], "atmosphere": [...], "interiors": [...]} for its floors."""
    for part in spec.pop("parts", []):
        d = json.loads((path.parent / part).read_text(encoding="utf-8"))
        for k in ("floors", "objects", "fixtures", "atmosphere", "interiors", "plan_refs", "questions", "plan_deviations"):
            spec.setdefault(k, []).extend(d.get(k, []))
        if "ident" in d:  # a structure without an element table stays without one
            spec.setdefault("ident", []).extend(d["ident"])
        spec.setdefault("src_defs", {}).update(d.get("src_defs", {}))
    return spec


# A later level adds to a shared structure with an extension file in its own folder ("extends": the writer's file).
# The extension inherits the shell and geometry; it may add floors, spaces, doors, cores, fixtures, atmosphere and interiors,
# replace them by id, or drop them with "remove". Objects, route and plan coverage are the extension's own.
EXT_FORBIDDEN = ("shell", "frame", "frames", "outline", "storeys", "storeys_src", "slab_m", "module", "grade", "parts")
EXT_OWN = ("objects", "plan_refs", "route", "questions", "plan_deviations")


def _merge_by_id(base, add, drop):
    out = [x for x in base if x.get("id") not in drop]
    idx = {x.get("id"): i for i, x in enumerate(out)}
    for x in add:
        if x.get("id") in idx:
            out[idx[x["id"]]] = x
        else:
            out.append(x)
    return out


def base_file(rel: str) -> str:
    """Root-relative path of the writer's file behind a structure file (itself when it is not an extension)."""
    d = json.loads((root() / rel).read_text(encoding="utf-8"))
    return d.get("extends", rel).replace("\\", "/")


def load_spec(path) -> dict:
    """Read a structure file ready for checking: parts merged, and an extension merged onto its base."""
    path = Path(path)
    spec = json.loads(path.read_text(encoding="utf-8"))
    if "extends" not in spec:
        return merge_parts(spec, path)
    bad = [k for k in EXT_FORBIDDEN if k in spec]
    if bad:
        raise KitError(f"{path.name} 是扩展文件，不能写 {', '.join(bad)}：外壳和坐标归写入关，要改就找写入关")
    bpath = root() / spec["extends"]
    if not bpath.exists():
        raise KitError(f"{path.name} 的 extends 指向的文件不存在：{spec['extends']}")
    base = merge_parts(json.loads(bpath.read_text(encoding="utf-8")), bpath)
    drop = set(spec.get("remove", []))
    out = {k: v for k, v in base.items() if k not in EXT_OWN}
    if "shell" in out:
        out["shell"] = json.loads(json.dumps(out["shell"]))
    out.update({k: spec[k] for k in EXT_OWN if k in spec})
    out["level"] = spec["level"]
    out["id"] = spec.get("id", base["id"])
    out["title"] = spec.get("title", base.get("title", "") + f"（第 {spec['level']} 关扩展）")
    out["extends"] = spec["extends"]
    out["src_defs"] = {**base.get("src_defs", {}), **spec.get("src_defs", {})}
    out["own_src_defs"] = list(spec.get("src_defs", {}))
    if drop:
        for sh_part in [out.get("shell", {}), *out.get("shell", {}).get("tiers", [])]:
            for e in sh_part.get("entrances", []):
                if e.get("door") in drop:
                    e.pop("door", None)
                    e.pop("to", None)
                    e["state"] = "blocked"
    for k in ("cores", "fixtures", "atmosphere", "interiors", "ident"):
        if k == "ident" and k not in base and k not in spec:
            continue
        out[k] = _merge_by_id(base.get(k, []), spec.get(k, []), drop)
    if "shell_features" in spec and "shell" in out:
        base_feats = out["shell"].get("features", []) or []
        out["shell"]["features"] = _merge_by_id(base_feats, spec.get("shell_features") or [], drop)
    if "ident_why" in spec:
        out["ident_why"] = spec["ident_why"]
    if drop:
        for c in out.get("cores", []):
            c["doors"] = [d for d in c.get("doors", []) if d.get("id") not in drop and d.get("to") not in drop]
    floors = {f["level"]: json.loads(json.dumps(f)) for f in base.get("floors", [])}
    for f in floors.values():
        for k in ("spaces", "doors", "closed_doors"):
            f[k] = [x for x in f.get(k, []) if x.get("id") not in drop]
    spec_levels = {f["level"] for f in spec.get("floors", [])}
    if drop:
        for lv in list(floors):
            if lv not in spec_levels and not any(floors[lv].get(k) for k in ("spaces", "doors", "closed_doors")):
                del floors[lv]
    for f in spec.get("floors", []):
        if f["level"] not in floors:
            floors[f["level"]] = f
            continue
        g = floors[f["level"]]
        for k in ("spaces", "doors", "closed_doors"):
            g[k] = _merge_by_id(g.get(k, []), f.get(k, []), drop)
        for k, v in f.items():
            if k not in ("spaces", "doors", "closed_doors", "level"):
                g[k] = v
    out["floors"] = [floors[k] for k in sorted(floors)]
    return merge_parts(out, path)


class Frame:
    def __init__(self, origin, u_angle_deg):
        a = math.radians(u_angle_deg)
        self.o = origin
        self.u = (math.cos(a), math.sin(a))
        self.v = (-math.sin(a), math.cos(a))

    def xy(self, u, v):
        return (self.o[0] + self.u[0] * u + self.v[0] * v, self.o[1] + self.u[1] * u + self.v[1] * v)

    def local(self, x, y):
        dx, dy = x - self.o[0], y - self.o[1]
        return (dx * self.u[0] + dy * self.u[1], dx * self.v[0] + dy * self.v[1])

    def local_polygon(self, poly):
        return Polygon([self.local(*p) for p in poly.exterior.coords],
                       [[self.local(*p) for p in ring.coords] for ring in poly.interiors])


def layout_shift(entry):
    """Compression shift of a structure entry in layout.json (format/level.md); [0, 0] when absent."""
    sx, sy = entry.get("shift_m") or (0, 0)
    return (sx, sy)


def level_frame(spec, name=None, shift=(0, 0)):
    """Frame in level-world metres: the structure's main frame (or sub-frame `name`) moved by its layout shift."""
    fr = spec["frames"][name] if name else spec["frame"]
    return Frame((fr["origin"][0] + shift[0], fr["origin"][1] + shift[1]), fr["u_angle_deg"])


def rbox(r):
    u0, v0, u1, v1 = r
    return box(min(u0, u1), min(v0, v1), max(u0, u1), max(v0, v1))


def is_open_single(c):
    return isinstance(c, dict) and (c.get("stair") or {}).get("style") == "open_single"


def _unit_vec(vec):
    if not isinstance(vec, (list, tuple)) or len(vec) != 2:
        return None
    dx, dy = float(vec[0]), float(vec[1])
    L = math.hypot(dx, dy)
    return (dx / L, dy / L) if L > 1e-9 else None


def door_dir(d):
    if d.get("dir") is not None:
        return _unit_vec(d["dir"])
    if d.get("angle_deg") is not None:
        a = math.radians(float(d["angle_deg"]))
        return (math.cos(a), math.sin(a))
    ax = d.get("axis")
    if ax == "u":
        return (1.0, 0.0)
    if ax == "v":
        return (0.0, 1.0)
    return None


def door_axis_label(d, dx, dy):
    if d.get("axis") in ("u", "v") and d.get("dir") is None and d.get("angle_deg") is None:
        return d["axis"]
    return "u" if abs(dx) >= abs(dy) else "v"


def door_seg(d):
    (u, v), w = d["at"], d["width"]
    vec = door_dir(d)
    if vec is None:
        return LineString([(u, v), (u, v)])
    dx, dy = vec
    return LineString([(u - dx * w / 2, v - dy * w / 2), (u + dx * w / 2, v + dy * w / 2)])


def flight_end_at(flt, which):
    ep = flt[which]
    return ep.get("at_main") or ep["at"]


def flight_end_normal(flt, which):
    ep = flt[which]
    return _unit_vec(ep.get("normal_main") or ep.get("normal"))


def _match_open_door(c, flt, which, tol=DOOR_ON_EDGE_TOL):
    ep = flt.get(which) or {}
    lv, sp_id = ep.get("level"), ep.get("space")
    if lv is None or not sp_id or ep.get("at") is None:
        return None
    p_ep = Point(flight_end_at(flt, which))
    best = None
    for d in c.get("doors", []):
        if d.get("level") != lv or d.get("to") != sp_id or d.get("at") is None:
            continue
        dist = Point(at_of(d)).distance(p_ep)
        if dist <= tol and (best is None or dist < best[0]):
            best = (dist, d)
    return best[1] if best else None


def _find_open_flight(core_obj, node_a, node_b):
    for flt in (core_obj.get("stair") or {}).get("flights", []):
        ef, et = flt.get("from") or {}, flt.get("to") or {}
        nf, nt = (ef.get("level"), ef.get("space")), (et.get("level"), et.get("space"))
        if nf == node_a and nt == node_b:
            return flt, "from", "to"
        if nt == node_a and nf == node_b:
            return flt, "to", "from"
    return None, None, None


def expand_closed(fl):
    """closed_doors may hold rows: a run of equal bays along one axis, one shut door per bay."""
    out = []
    for c in fl.get("closed_doors", []):
        if "count" not in c:
            out.append(c)
            continue
        step = (c["to"] - c["from"]) / c["count"]
        for i in range(c["count"]):
            if i in c.get("skip", []):
                continue
            mid = c["from"] + (i + 0.5) * step
            out.append({"id": f"{c['id']}{i + 1:02d}", "on": c["on"], "axis": c["axis"], "frame": c.get("frame"),
                        "at": [mid, c["line"]] if c["axis"] == "u" else [c["line"], mid],
                        "width": c["width"], "height": c["height"], "label": c.get("label", ""), "src": c["src"], "row": c["id"]})
    fl["closed_doors"] = out


def edges_of(poly):
    pts = list(poly.exterior.coords)
    return [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]


def facade_openings(spec, fp, facades=None, tier_id=None):
    """Expand facade runs into individual openings (edge, level, bay)."""
    edges = edges_of(fp)
    units = spec["shell"]["units"]
    out = []
    for f in (spec["shell"]["facades"] if facades is None else facades):
        if f["edge"] >= len(edges):
            continue
        (x0, y0), (x1, y1) = edges[f["edge"]]
        L = math.hypot(x1 - x0, y1 - y0)
        d = ((x1 - x0) / L, (y1 - y0) / L)
        n = (d[1], -d[0])  # outward normal for a clockwise ring is checked in check()
        for ri, r in enumerate(f["runs"]):
            if r["unit"] == "blank":
                continue
            s0, s1 = r["s"]
            step = (s1 - s0) / r["count"]
            for lv in r["levels"]:
                for i in range(r["count"]):
                    s = s0 + (i + 0.5) * step
                    u = units[r["unit"]]
                    oid = f"{tier_id}_e{f['edge']}r{ri}L{lv}b{i + 1}" if tier_id else f"e{f['edge']}r{ri}L{lv}b{i + 1}"
                    rec = {"id": oid, "edge": f["edge"], "level": lv, "unit": r["unit"],
                           "s_m": round(s, 3), "bay_m": round(step, 3),
                           "center_m": [round(x0 + d[0] * s, 3), round(y0 + d[1] * s, 3)],
                           "dir": [round(d[0], 5), round(d[1], 5)], "normal": [round(n[0], 5), round(n[1], 5)],
                           **{k: v for k, v in u.items() if k != "note"}}
                    if tier_id:
                        rec["tier"] = tier_id
                    out.append(rec)
    return out


def recess_poly(o, fp):
    """Footprint of a facade balcony recess: the bay width along the wall, recess_m deep into the building."""
    c, d = o["center_m"], o["dir"]
    n = o["normal"]
    if fp.contains(Point(c[0] + n[0] * 0.3, c[1] + n[1] * 0.3)):
        inward = n
    else:
        inward = (-n[0], -n[1])
    w, r = o["w_m"] / 2, o.get("recess_m", 0)
    p0 = (c[0] - d[0] * w, c[1] - d[1] * w)
    p1 = (c[0] + d[0] * w, c[1] + d[1] * w)
    return Polygon([p0, p1, (p1[0] + inward[0] * r, p1[1] + inward[1] * r), (p0[0] + inward[0] * r, p0[1] + inward[1] * r)])


def opening_access(m):
    """FORMAT 10.5: what the generator does with each facade opening.
    walk: a balcony recess that is a walkable interior space (cut, open);
    view: a window or recess with an interior space behind it (cut, glazed);
    none: nothing behind it (painted on the facade skin, no brush cut)."""
    groups = [(m["openings"], m["fp"])] + [(t["openings"], t["fp"]) for t in m.get("tiers", []) if t["fp"] is not None]
    for openings, fp_used in groups:
        for o in openings:
            fl = m["floors"].get(o["level"])
            acc = "none"
            if fl:
                if o["type"] == "balcony":
                    rec = recess_poly(o, fp_used)
                    hits = [s for s in fl["spaces"] if not s.get("core") and s["geom"].intersection(rec).area > 0.05]
                    if any(s["kind"] == "balcony" and not s.get("visible_only") for s in hits):
                        acc = "walk"
                    elif hits:
                        acc = "view"
                else:
                    c, n = o["center_m"], o["normal"]
                    probe = [Point(c[0] - n[0] * 0.6, c[1] - n[1] * 0.6), Point(c[0] + n[0] * 0.6, c[1] + n[1] * 0.6)]
                    if any(s["geom"].buffer(0.3).contains(q) for s in fl["spaces"] for q in probe):
                        acc = "view"
            o["access"] = acc


def brushside_estimate(spec, m, dec):
    """Design-time face estimate (FORMAT 10.7), coefficients in standards/decisions.json brushside_estimate."""
    k = dec["brushside_estimate"]
    footprints = [m["fp"], *(t["fp"] for t in m.get("tiers", []) if t["fp"] is not None)]
    edges = sum(len(r.coords) - 1 for fp in footprints for r in [fp.exterior, *fp.interiors])
    spaces = sum(1 for fl in m["floors"].values() for s in fl["spaces"] if not s.get("core"))
    doors = sum(1 for fl in m["floors"].values() for d in fl["doors"] if not d.get("core_door"))
    cores = sum(1 for c in spec.get("cores", []))
    all_openings = m["openings"] + [o for t in m.get("tiers", []) for o in t["openings"]]
    cut_b = sum(1 for o in all_openings if o["type"] == "balcony" and o["access"] != "none")
    cut_w = sum(1 for o in all_openings if o["type"] != "balcony" and o["access"] != "none")
    faces = (k["base"] + k["per_edge"] * edges + k["per_space"] * spaces + k["per_door"] * doors + k["per_core"] * cores
             + k["per_cut_balcony"] * cut_b + k["per_cut_window"] * cut_w)
    a = spec["frame"]["u_angle_deg"] % 90
    skew = min(a, 90 - a) > 1.0
    bevel = round(faces * k["bevel_ratio"]) if skew else 0
    return {"faces": faces, "bevel": bevel, "total": faces + bevel, "skewed": skew,
            "counts": {"edges": edges, "spaces": spaces, "doors": doors, "cores": cores, "cut_balconies": cut_b, "cut_windows": cut_w,
                       "painted": sum(1 for o in all_openings if o["access"] == "none")}}


def to_main(spec, fr, frame_id, pts):
    """Map points from a sub-frame (spec['frames'][frame_id]) into the main frame."""
    if not frame_id:
        return pts
    f = spec["frames"][frame_id]
    sub = Frame(tuple(f["origin"]), f["u_angle_deg"])
    return [fr.local(*sub.xy(*p)) for p in pts]


def normalise_frames(spec, fr):
    """Rewrite every element that names a sub-frame into main-frame polygons and points,
    so the rest of the checker only ever sees one frame."""
    for fl in spec["floors"]:
        for sp in fl.get("spaces", []):
            if sp.get("frame"):
                sp["polys"] = [to_main(spec, fr, sp["frame"], [(r[0], r[1]), (r[2], r[1]), (r[2], r[3]), (r[0], r[3])]) for r in sp["rects"]]
        for coll in ("doors", "closed_doors"):
            for d in fl.get(coll, []):
                if d.get("frame") and "count" not in d:
                    f = spec["frames"][d["frame"]]
                    a = math.radians(f["u_angle_deg"] - spec["frame"]["u_angle_deg"])
                    d["seg_main"] = [to_main(spec, fr, d["frame"], [p])[0] for p in door_seg(d).coords]
                    d["at_main"] = to_main(spec, fr, d["frame"], [d["at"]])[0]
                    d["angle_rel"] = a
    for c in spec.get("cores", []):
        for d in c.get("doors", []):
            if d.get("frame"):
                f = spec["frames"][d["frame"]]
                a = math.radians(f["u_angle_deg"] - spec["frame"]["u_angle_deg"])
                d["seg_main"] = [to_main(spec, fr, d["frame"], [p])[0] for p in door_seg(d).coords]
                d["at_main"] = to_main(spec, fr, d["frame"], [d["at"]])[0]
                d["angle_rel"] = a
        if is_open_single(c):
            for flt in (c.get("stair") or {}).get("flights", []):
                for which in ("from", "to"):
                    ep = flt.get(which)
                    if not isinstance(ep, dict):
                        continue
                    fname = ep.get("frame") or flt.get("frame")
                    if fname and ep.get("at") is not None:
                        ep["at_main"] = to_main(spec, fr, fname, [ep["at"]])[0]
                    if fname and ep.get("normal") is not None:
                        p0, p1 = to_main(spec, fr, fname, [(0.0, 0.0), tuple(ep["normal"])])
                        ep["normal_main"] = _unit_vec((p1[0] - p0[0], p1[1] - p0[1]))
    for coll in ("objects", "fixtures"):
        for o in spec.get(coll, []):
            if o.get("frame"):
                o["at_main"] = to_main(spec, fr, o["frame"], [o["at"]])[0]


def narrow_width(s):
    """Width of the narrowest part of a space: thinnest rectangle for rect spaces, else the
    short side of the minimum rotated rectangle."""
    if s.get("rects") and not s.get("frame") and not s.get("poly"):
        return min(min(abs(r[2] - r[0]), abs(r[3] - r[1])) for r in s["rects"])
    if s.get("frame") and s.get("rects"):
        return min(min(abs(r[2] - r[0]), abs(r[3] - r[1])) for r in s["rects"])
    mrr = s["geom"].minimum_rotated_rectangle
    c = list(mrr.exterior.coords)
    return min(math.dist(c[0], c[1]), math.dist(c[1], c[2]))


def seg_of(d):
    return LineString(d["seg_main"]) if d.get("seg_main") else door_seg(d)


def at_of(o):
    return o.get("at_main") or o["at"]


def build(spec):
    world = load()
    bld = world.outline(spec["outline"])
    fr = Frame(tuple(spec["frame"]["origin"]), spec["frame"]["u_angle_deg"])
    fp = fr.local_polygon(bld.geom)
    spec.setdefault("floors", [])
    spec.setdefault("cores", [])
    normalise_frames(spec, fr)
    floors = {}
    spec.setdefault("floors", [])
    spec.setdefault("cores", [])
    default_walls = spec["floors"][0]["walls"] if spec["floors"] else {"interior_m": 0.2}
    for fl in spec["floors"]:
        fl = json.loads(json.dumps(fl))
        fl.setdefault("doors", [])
        fl.setdefault("spaces", [])
        expand_closed(fl)
        for c in fl["closed_doors"]:
            if c.get("frame") and "seg_main" not in c:
                c["seg_main"] = [to_main(spec, fr, c["frame"], [p])[0] for p in door_seg(c).coords]
                c["at_main"] = to_main(spec, fr, c["frame"], [c["at"]])[0]
        floors[fl["level"]] = fl
    open_single_cores = []
    for c in spec["cores"]:
        if is_open_single(c):
            open_single_cores.append(c)
            for d in c.get("doors", []):
                lv = d.get("level")
                if lv in floors:
                    floors[lv]["doors"].append({**d, "between": [c["id"], d["to"]], "core_door": True, "core_style": "open_single"})
            continue
        lvls = c["levels"] if c["depth"] == "full" else c["visible_levels"]
        for lv in lvls:
            fl = floors.setdefault(lv, {"level": lv, "walls": default_walls, "spaces": [], "doors": [], "closed_doors": [],
                                        "core_only": True, "title": "只有楼梯间"})
            fl["spaces"].append({"id": c["id"], "kind": "stair", "rects": [c["rect"]], "use": c.get("use", ""), "src": c["src"],
                                 "core": True, "depth": c["depth"]})
            for d in c.get("doors", []):
                if d["level"] == lv:
                    fl["doors"].append({**d, "between": [c["id"], d["to"]], "core_door": True})
    for fl in floors.values():
        for sp in fl["spaces"]:
            if sp.get("polys"):
                sp["geom"] = unary_union([Polygon(p) for p in sp["polys"]])
            elif sp.get("poly"):
                sp["geom"] = Polygon(sp["poly"])
            else:
                sp["geom"] = unary_union([rbox(r) for r in sp["rects"]])
    bmap = world.by_id()
    tiers = []
    tier_by_lv = {}
    for t in spec.get("shell", {}).get("tiers", []):
        tid = t.get("id", "")
        tout = t.get("outline")
        if tout in bmap:
            tbld = world.outline(tout)
            tfp = fr.local_polygon(tbld.geom)
            topenings = facade_openings(spec, tfp, t.get("facades", []), tier_id=tid)
        else:
            tbld, tfp, topenings = None, None, []
        entry = {"raw": t, "id": tid, "outline": tout, "levels": list(t.get("levels", [])),
                 "bld": tbld, "fp": tfp, "openings": topenings}
        tiers.append(entry)
        for lv in entry["levels"]:
            tier_by_lv.setdefault(lv, entry)
    return {"world": world, "bld": bld, "fr": fr, "fp": fp, "floors": floors,
            "openings": facade_openings(spec, fp), "tiers": tiers, "tier_by_lv": tier_by_lv,
            "open_single_cores": open_single_cores,
            "fp_for": lambda lv: tier_by_lv[lv]["fp"] if lv in tier_by_lv and tier_by_lv[lv]["fp"] is not None else fp}


def check(spec, m, dec, srcs, plan_level):
    res = []
    events = fmt.load_events(spec["level"])

    def ok(group, name, passed, detail=""):
        res.append({"group": group, "check": name, "pass": bool(passed), "detail": detail})

    facade_only = spec.get("grade", "可进入") == "外立面"
    need = ["id", "level", "name", "outline", "frame", "module", "storeys", "shell", "src_defs"]
    if not facade_only:
        need += ["cores", "floors", "objects", "fixtures", "atmosphere", "interiors", "route", "plan_refs", "plan_deviations", "questions"]
    for k in need:
        ok("格式", f"顶层字段 {k}", k in spec)
    if facade_only:
        for k in ("cores", "floors", "objects", "fixtures"):
            ok("只建需要的", f"外立面级的楼没有 {k}", not spec.get(k))
    defs = spec.get("src_defs", {})
    qids = {q["id"] for q in spec.get("questions", [])}
    used_q = set()

    def src_of(item):
        s = item.get("src")
        if isinstance(s, str) and s.startswith("@"):
            return defs.get(s[1:])
        return s

    def check_src(label, item):
        s = src_of(item)
        if not s:
            ok("来源", f"{label} 有来源", False, "缺")
            return
        g = s.get("grade")
        why = []
        if g not in GRADES:
            why.append(f"等级 {g} 不合法")
        if g in ("实测", "确认", "推断") and not s.get("refs"):
            why.append("缺 refs")
        if g in ("推断", "改动") and not s.get("why"):
            why.append("缺 why")
        if g == "假设" and not s.get("question"):
            why.append("假设缺问题")
        for r in s.get("refs", []):
            if re.fullmatch(r"S\d{4}", r):
                if r not in srcs or srcs[r]["grade"] == "无关":
                    why.append(f"资料 {r} 不存在或无关")
            elif not r.startswith(fmt.REF_PREFIXES):
                why.append(f"不认识的引用 {r}")
        if s.get("question"):
            used_q.add(s["question"])
            if s["question"] not in qids:
                why.append(f"问题 {s['question']} 不存在")
        ok("来源", f"{label}（{g}）", not why, "；".join(why))

    fp = m["fp"]
    edges = edges_of(fp)
    tol = DOOR_ON_EDGE_TOL
    stoi = {s["level"]: s for s in spec["storeys"]}

    # ---- shell ----
    sh = spec["shell"]
    bmap = m["world"].by_id()
    if not facade_only:
        check_src("层高", {"src": spec.get("storeys_src")})
    has_tiers = bool(sh.get("tiers"))
    tier_levels_all = set()
    seen_tids = set()
    for t in sh.get("tiers", []):
        tid = t.get("id")
        ok("外壳", f"tier {tid} id 唯一且非空", isinstance(tid, str) and bool(tid) and tid not in seen_tids)
        seen_tids.add(tid)
        ok("外壳", f"tier {tid} 轮廓 {t.get('outline')} 在地理数据里", t.get("outline") in bmap)
        tlvs = t.get("levels", [])
        ok("外壳", f"tier {tid} levels 非空且在 storeys 中",
           isinstance(tlvs, list) and len(tlvs) > 0 and all(isinstance(lv, int) and lv in stoi for lv in tlvs))
        overlap_lv = [lv for lv in tlvs if lv in tier_levels_all]
        ok("外壳", f"tier {tid} levels 与其他 tier 不重叠", not overlap_lv, str(overlap_lv) if overlap_lv else "")
        tier_levels_all.update(lv for lv in tlvs if isinstance(lv, int))
    main_levels = set(stoi) - tier_levels_all

    def check_shell_part(part_sh, part_fp, part_openings, allowed_levels, pfx=""):
        part_edges = edges_of(part_fp)
        facades = part_sh.get("facades", [])
        ok("外壳", f"{pfx}立面覆盖每一段外墙（{len(part_edges)} 段）", sorted(f["edge"] for f in facades) == list(range(len(part_edges))),
           ",".join(str(f["edge"]) for f in facades))
        for f in facades:
            if f["edge"] >= len(part_edges):
                continue
            (x0, y0), (x1, y1) = part_edges[f["edge"]]
            L = math.hypot(x1 - x0, y1 - y0)
            ok("外壳", f"{pfx}立面 {f['edge']}（{f['side']}）长度对得上", abs(L - f["len_m"]) < 0.3, f"{L:.2f} / {f['len_m']} m")
            check_src(f"{pfx}立面 {f['edge']}", f)
            per_level = {}
            for r in f["runs"]:
                ok("外壳", f"{pfx}立面 {f['edge']} 单元 {r['unit']} 已定义", r["unit"] == "blank" or r["unit"] in sh["units"])
                ok("外壳", f"{pfx}立面 {f['edge']} 段 {r['s']} 在墙长内", -0.05 <= r["s"][0] < r["s"][1] <= L + 0.05)
                if r["unit"] in sh["units"]:
                    bay = (r["s"][1] - r["s"][0]) / r["count"]
                    w = sh["units"][r["unit"]].get("w_m", 0)
                    ok("外壳", f"{pfx}立面 {f['edge']} 段 {r['s']} 开间 {bay:.2f} m 放得下 {r['unit']}（{w} m）", w <= bay - 0.2)
                for lv in r["levels"]:
                    ok("外壳", f"{pfx}立面 {f['edge']} 段 {r['s']} 的楼层 {lv} 存在", lv in stoi)
                    if has_tiers:
                        ok("外壳", f"{pfx}立面 {f['edge']} 段 {r['s']} 的楼层 {lv} 属于该轮廓", lv in allowed_levels)
                    per_level.setdefault(lv, []).append(tuple(r["s"]))
            for lv, segs in per_level.items():
                segs.sort()
                ok("外壳", f"{pfx}立面 {f['edge']} {lv}F 各段不重叠", all(a[1] <= b[0] + 0.01 for a, b in zip(segs, segs[1:])))
        for rb in part_sh.get("roof_boxes", []):
            ok("外壳", f"{pfx}出屋面 {rb['id']} 在外墙线内", rbox(rb["rect"]).difference(part_fp).area < 0.1)
            check_src(f"{pfx}出屋面 {rb['id']}", rb)
        for e in part_sh.get("entrances", []):
            if has_tiers:
                ok("外壳", f"{pfx}出入口 {e['id']} 所在楼层 {e.get('level')} 属于该轮廓", e.get("level") in allowed_levels)
            if e["edge"] >= len(part_edges):
                ok("外壳", f"{pfx}出入口 {e['id']} 外墙边存在", False, str(e["edge"]))
                continue
            (x0, y0), (x1, y1) = part_edges[e["edge"]]
            L = math.hypot(x1 - x0, y1 - y0)
            p = (x0 + (x1 - x0) / L * e["s"], y0 + (y1 - y0) / L * e["s"])
            fl = m["floors"].get(e["level"], {})
            if e.get("door"):
                d = next((d for d in fl.get("doors", []) if d["id"] == e["door"]), None)
                dp = at_of({"at": d["at"], "at_main": d.get("at_main")}) if d else None
                ok("外壳", f"{pfx}出入口 {e['id']} 对应内部门 {e['door']}", d is not None and Point(p).distance(Point(dp)) <= tol,
                   f"距离 {Point(p).distance(Point(dp)):.2f} m" if d else "找不到")
            else:
                ok("外壳", f"{pfx}出入口 {e['id']} 没有内部时写明关着", e.get("state") in ("locked", "blocked"), str(e.get("state")))
            check_src(f"{pfx}出入口 {e['id']}", e)
            clash = [o for o in part_openings if o["edge"] == e["edge"] and o["level"] == e["level"]
                     and abs(o["s_m"] - e["s"]) < (o.get("w_m", o["bay_m"]) + e["w_m"]) / 2]
            ok("外壳", f"{pfx}出入口 {e['id']} 不和立面窗重叠", not clash, ",".join(o["id"] for o in clash))

    check_shell_part(sh, fp, m["openings"], main_levels)
    if sh.get("features") is not None:
        feats = sh.get("features")
        ok("外壳", "shell.features 是数组", isinstance(feats, list))
        if isinstance(feats, list):
            import deliverables as _dl
            seen_fids = set()
            for idx_f, ft in enumerate(feats):
                if not isinstance(ft, dict):
                    ok("外壳", f"shell.features[{idx_f}] 是对象", False)
                    continue
                fid = ft.get("id")
                ok("外壳", f"shell.features[{idx_f}] 有唯一 id", bool(fid) and fid not in seen_fids, str(fid or ""))
                if fid:
                    seen_fids.add(fid)
                cat = str(ft.get("category") or "").strip().lower()
                if cat:
                    ok("外壳", f"shell.features/{fid} 品类合法", cat in _dl.CATEGORIES, cat)
    for t in m.get("tiers", []):
        if t["fp"] is not None:
            check_shell_part(t["raw"], t["fp"], t["openings"], set(t["levels"]), pfx=f"tier {t['id']} ")
    if has_tiers:
        ent_ids = [e["id"] for e in sh.get("entrances", [])] + [e["id"] for t in sh.get("tiers", []) for e in t.get("entrances", [])]
        ok("外壳", "各轮廓出入口 id 不重名", len(ent_ids) == len(set(ent_ids)))
        rb_ids = [rb["id"] for rb in sh.get("roof_boxes", [])] + [rb["id"] for t in sh.get("tiers", []) for rb in t.get("roof_boxes", [])]
        ok("外壳", "各轮廓出屋面 id 不重名", len(rb_ids) == len(set(rb_ids)))
    slab_m = spec.get("slab_m", 0.15)
    all_facades = list(sh["facades"]) + [f for t in sh.get("tiers", []) for f in t.get("facades", [])]
    for uid, u in sh["units"].items():
        top = u.get("sill_m", 0) + u.get("h_m", u.get("window_h_m", 0))
        used = sorted({lv for f in all_facades for r in f["runs"] if r["unit"] == uid for lv in r["levels"]})
        for lv in used[:1]:
            pass
        lows = [stoi[lv]["height_m"] - slab_m for lv in used if lv in stoi]
        if lows and u.get("type") == "window":
            ok("外壳", f"窗 {uid} 窗台高加窗高不超过净高", top <= min(lows) + 0.01, f"{top:.2f} / {min(lows):.2f} m")
    floor_ids = {}
    for lv, fl in m["floors"].items():
        for s in fl["spaces"]:
            floor_ids[(lv, s["id"])] = s

    # ---- element table (ident): what people recognise this building by ----
    import ident
    faces = {"": len(edges_of(m["fp"]))}
    faces.update({t["id"]: len(edges_of(t["fp"])) for t in m.get("tiers", []) if t["fp"] is not None})
    ident.check_entries(ok, spec, ident.structure_targets(spec), srcs, faces, facade_only=facade_only)

    if facade_only:
        raw = json.dumps({k: v for k, v in spec.items() if k != "src_defs"}, ensure_ascii=False)
        for name in defs:
            ok("来源", f"来源定义 @{name} 有元素引用", f'"@{name}"' in raw)
        check_src("层高", {"src": spec.get("storeys_src")})
        return res

    # ---- interior ----
    all_openings = m["openings"] + [o for t in m.get("tiers", []) for o in t["openings"]]
    ids_all = set()
    ids_all |= {c["id"] for c in spec.get("cores", []) if "id" in c}
    ids_all |= {d["id"] for c in spec.get("cores", []) for d in c.get("doors", []) if "id" in d}
    for lv, fl in sorted(m["floors"].items()):
        fp_lv = m["fp_for"](lv)
        sp = {s["id"]: s for s in fl["spaces"]}
        ids_all |= set(sp) | {d["id"] for d in fl["doors"]} | {c["id"] for c in fl["closed_doors"]}
        for s in fl["spaces"]:
            if s.get("core"):
                continue
            ok("格式", f"{lv}F 空间 {s['id']} 类型合法", s["kind"] in SPACE_KINDS, s["kind"])
            check_src(f"{lv}F 空间 {s['id']}", s)
            out = s["geom"].difference(fp_lv.buffer(-sh["wall_m"] + 0.05)).area
            ok("轮廓", f"{lv}F {s['id']} 在外墙内皮以内", out < 0.05, f"超出 {out:.2f} m²" if out >= 0.05 else "")
            if s["kind"] == "balcony":
                ok("轮廓", f"{lv}F 阳台 {s['id']} 贴着外墙", s["geom"].distance(fp_lv.boundary) <= sh["wall_m"] + 0.4)
                if s.get("opening"):
                    oo = next((o for o in all_openings if o["id"] == s["opening"]), None)
                    ok("阳台", f"{lv}F 阳台 {s['id']} 对应的外壳开口 {s['opening']} 存在且同层", oo is not None and oo["level"] == lv, s["opening"])
                    if oo is not None:
                        rec = recess_poly(oo, fp_lv)
                        diff = s["geom"].symmetric_difference(rec).area
                        ok("阳台", f"{lv}F 阳台 {s['id']} 和外壳阳台凹进重合", diff <= 0.25 * rec.area, f"差 {diff:.2f} m²")
        # facade balcony recesses must not eat into non-balcony interior spaces on this floor
        for o in all_openings:
            if o["level"] != lv or o.get("type") != "balcony":
                continue
            rec = recess_poly(o, fp_lv)
            for s in fl["spaces"]:
                if s.get("core") or s["kind"] in ("balcony", "void") or s.get("visible_only"):
                    continue
                ia = s["geom"].intersection(rec).area
                ok("阳台", f"{lv}F 外壳阳台 {o['id']} 不吃进 {s['id']}", ia < 0.1, f"{ia:.2f} m²" if ia >= 0.1 else "")
        names = list(sp)
        worst = (0.0, "")
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                a = sp[names[i]]["geom"].intersection(sp[names[j]]["geom"]).area
                if a > worst[0]:
                    worst = (a, f"{names[i]} × {names[j]}")
        ok("不重叠", f"{lv}F 空间互不重叠", worst[0] < 0.05, f"{worst[0]:.2f} m² {worst[1]}" if worst[0] else "")
        segs = []
        for d in fl["doors"]:
            a, b = d["between"]
            is_open_door = d.get("core_style") == "open_single"
            if not d.get("core_door"):
                check_src(f"{lv}F 门 {d['id']}", d)
                ok("格式", f"{lv}F 门 {d['id']} 类型合法", d.get("kind") in DOOR_KINDS, str(d.get("kind")))
            elif is_open_door:
                if d.get("src") is not None:
                    check_src(f"{lv}F 门 {d['id']}", d)
                ok("格式", f"{lv}F 门 {d['id']} 类型合法", d.get("kind") in DOOR_KINDS, str(d.get("kind")))
                ok("格式", f"{lv}F 门 {d['id']} 方向合法", door_dir(d) is not None)
            ok("格式", f"{lv}F 门 {d['id']} 状态合法", d["state"] in DOOR_STATES, d["state"])
            if is_open_door:
                if b not in sp:
                    ok("门在交界上", f"{lv}F 门 {d['id']} 连接的空间存在", False, f"{a} / {b}")
                    continue
                if door_dir(d) is None:
                    continue
                seg = seg_of(d)
                segs.append((d["id"], seg))
                on_b = seg.difference(sp[b]["geom"].boundary.buffer(tol)).length < 0.05
                core_obj = next((x for x in m.get("open_single_cores", []) if x["id"] == a), None)
                matches = []
                if core_obj:
                    for flt in (core_obj.get("stair") or {}).get("flights", []):
                        for which in ("from", "to"):
                            ep = flt.get(which) or {}
                            if ep.get("level") == lv and ep.get("space") == b and ep.get("at") is not None:
                                matches.append(Point(at_of(d)).distance(Point(flight_end_at(flt, which))))
                near_end = bool(matches) and min(matches) <= tol
                ok("门在交界上", f"{lv}F 门 {d['id']}（{a} ↔ {b}）", on_b and near_end,
                   "" if (on_b and near_end) else ("未对准梯段端点" if not near_end else "不在空间边界上"))
                if d["state"] == "blocked":
                    miss = [k for k in FIVE if not d.get("five", {}).get(k)]
                    ok("封路", f"{lv}F 封堵 {d['id']} 五件事齐全", not miss, "缺 " + "、".join(miss) if miss else "")
                    fmt.check_cross(ok, f"{lv}F 封堵 {d['id']}", d)
                continue
            if a not in sp or (b not in ("outside", "closed") and b not in sp):
                ok("门在交界上", f"{lv}F 门 {d['id']} 连接的空间存在", False, f"{a} / {b}")
                continue
            seg = seg_of(d)
            segs.append((d["id"], seg))
            on_a = seg.difference(sp[a]["geom"].boundary.buffer(tol)).length < 0.05
            if b == "outside":
                on_b = seg.difference(fp_lv.boundary.buffer(sh["wall_m"] + tol)).length < 0.05
            elif b == "closed":
                on_b = True
            else:
                on_b = seg.difference(sp[b]["geom"].boundary.buffer(tol)).length < 0.05
            ok("门在交界上", f"{lv}F 门 {d['id']}（{a} ↔ {b}）", on_a and on_b)
            if b == "closed":
                ok("只建需要的", f"{lv}F 门 {d['id']} 后面不建：门必须关着", d["state"] in ("locked", "blocked"), d["state"])
            if d["state"] == "blocked":
                miss = [k for k in FIVE if not d.get("five", {}).get(k)]
                ok("封路", f"{lv}F 封堵 {d['id']} 五件事齐全", not miss, "缺 " + "、".join(miss) if miss else "")
                fmt.check_cross(ok, f"{lv}F 封堵 {d['id']}", d)
        for c in fl["closed_doors"]:
            check_src(f"{lv}F 关着的门 {c['id']}", c) if not c.get("row") or c["id"].endswith("01") else None
            if c["on"] not in sp:
                ok("门在交界上", f"{lv}F 关着的门 {c['id']} 所在空间存在", False, c["on"])
                continue
            seg = seg_of(c)
            ok("门在交界上", f"{lv}F 关着的门 {c['id']} 在 {c['on']} 的墙上", seg.difference(sp[c["on"]]["geom"].boundary.buffer(tol)).length < 0.05)
            segs.append((c["id"], seg))
        clash = [(x[0], y[0]) for i, x in enumerate(segs) for y in segs[i + 1:] if x[1].distance(y[1]) < 0.15]
        ok("门在交界上", f"{lv}F 门互不重叠", not clash, ", ".join(f"{a}/{b}" for a, b in clash[:5]))

    # ---- graph ----
    open_core_map = {c["id"]: c for c in m.get("open_single_cores", [])}
    enclosed_core_ids = {c["id"] for c in spec["cores"] if c["id"] not in open_core_map}

    def node(lv, sid):
        return ("core", sid) if sid in enclosed_core_ids else (lv, sid)

    graph, door_of = {"outside": set()}, {}
    for lv, fl in m["floors"].items():
        for s in fl["spaces"]:
            graph.setdefault(node(lv, s["id"]), set())
        for d in fl["doors"]:
            if d.get("core_style") == "open_single":
                continue
            a, b = d["between"]
            if b == "closed":
                continue
            na, nb = node(lv, a), ("outside" if b == "outside" else node(lv, b))
            door_of[frozenset((na, nb))] = d
            if d["state"] in PASSABLE:
                graph[na].add(nb)
                graph.setdefault(nb, set()).add(na)
    open_flight_edges = {}
    for cid, c in open_core_map.items():
        for flt in (c.get("stair") or {}).get("flights", []):
            ef, et = flt.get("from") or {}, flt.get("to") or {}
            na = (ef.get("level"), ef.get("space"))
            nb = (et.get("level"), et.get("space"))
            if None in na or None in nb or na not in graph or nb not in graph:
                continue
            df = _match_open_door(c, flt, "from", tol)
            dt = _match_open_door(c, flt, "to", tol)
            passable = (df is None or df["state"] in PASSABLE) and (dt is None or dt["state"] in PASSABLE)
            open_flight_edges.setdefault(cid, []).append((flt, na, nb, df, dt, passable))
            if passable:
                graph[na].add(nb)
                graph[nb].add(na)

    # an elevator links its landings like a door that spans floors
    for o in spec.get("objects", []):
        if o["kind"] != "elevator":
            continue
        stops = [(int(lv), sid) for lv, sid in o.get("landings", {}).items()]
        for i, (la, sa) in enumerate(stops):
            for lb, sb in stops[i + 1:]:
                na, nb = node(la, sa), node(lb, sb)
                graph.setdefault(na, set()).add(nb)
                graph.setdefault(nb, set()).add(na)

    def as_node(p):
        if p == "outside":
            return "outside"
        return ("core", p[1]) if p[0] == "core" else node(p[0], p[1])

    rt = spec["route"]
    raw_path = rt["path"]
    path = [as_node(p) for p in raw_path]
    used_open_doors = []
    for i, p in enumerate(raw_path):
        if isinstance(p, list) and p[0] == "core" and p[1] in open_core_map:
            cid = p[1]
            if i == 0 or i + 1 >= len(raw_path):
                ok("连通", f"路线不能以敞开楼梯 {cid} 开头或结尾", False)
                continue
            prev_s, next_s = raw_path[i - 1], raw_path[i + 1]
            if prev_s == "outside" or next_s == "outside" or prev_s[0] == "core" or next_s[0] == "core":
                ok("连通", f"路线 {prev_s} → ('core', '{cid}') → {next_s} 两侧必须为楼层空间", False)
                continue
            na, nb = (prev_s[0], prev_s[1]), (next_s[0], next_s[1])
            flt, w_in, w_out = _find_open_flight(open_core_map[cid], na, nb)
            df = _match_open_door(open_core_map[cid], flt, w_in, tol) if flt else None
            dt = _match_open_door(open_core_map[cid], flt, w_out, tol) if flt else None
            passable = flt is not None and (df is None or df["state"] in PASSABLE) and (dt is None or dt["state"] in PASSABLE)
            ok("连通", f"路线 {na} → ('core', '{cid}') → {nb} 之间梯段畅通", passable)
            for dd in (df, dt):
                if dd is not None:
                    used_open_doors.append(dd)
    for i, (x, y) in enumerate(zip(path, path[1:])):
        px, py = raw_path[i], raw_path[i + 1]
        if (isinstance(px, list) and px[0] == "core" and px[1] in open_core_map) or (isinstance(py, list) and py[0] == "core" and py[1] in open_core_map):
            continue
        ok("连通", f"路线 {x} → {y} 之间有开着的门", y in graph.get(x, set()))
    start_node = path[0] if path and not (isinstance(raw_path[0], list) and raw_path[0][0] == "core" and raw_path[0][1] in open_core_map) else None
    seen = {start_node} if start_node is not None else set()
    q = deque([start_node]) if start_node is not None else deque()
    while q:
        for nb in graph.get(q.popleft(), ()):
            if nb not in seen:
                seen.add(nb)
                q.append(nb)

    def _is_reachable(p):
        if isinstance(p, list) and p[0] == "core" and p[1] in open_core_map:
            cobj = open_core_map[p[1]]
            for flt in (cobj.get("stair") or {}).get("flights", []):
                for which in ("from", "to"):
                    ep = flt.get(which) or {}
                    enode = (ep.get("level"), ep.get("space"))
                    ed = _match_open_door(cobj, flt, which, tol)
                    if enode in seen and (ed is None or ed["state"] in PASSABLE):
                        return True
            return False
        return as_node(p) in seen

    for p in rt.get("must_reach", []):
        ok("连通", f"能走到 {p}", _is_reachable(p))
    for p in rt.get("must_not_reach", []):
        ok("走不到", f"走不到 {p}", not _is_reachable(p))

    # ---- only what is needed ----
    needed = set(path) | {as_node(p) for p in rt.get("must_reach", [])}
    # every walkable balcony states what its rail does (FORMAT 10.1): can players jump off?
    for lv, fl in m["floors"].items():
        for s in fl["spaces"]:
            if s["kind"] == "balcony" and node(lv, s["id"]) in needed:
                rl = s.get("rail")
                ok("翻越", f"{lv}F 阳台 {s['id']} 写了栏板（rail）", isinstance(rl, dict) and rl.get("h_m"))
                if isinstance(rl, dict):
                    fmt.check_cross(ok, f"{lv}F 阳台 {s['id']} 栏板", rl)
    for lv, fl in m["floors"].items():
        for s in fl["spaces"]:
            if s.get("core"):
                continue
            if s["kind"] == "void" or s.get("visible_only"):
                continue
            ok("只建需要的", f"{lv}F 内部空间 {s['id']} 会走进去（在路线上或 must_reach）", node(lv, s["id"]) in needed)

    # ---- voids (multi-storey openings) ----
    route_spaces = {(p[0], p[1]) for p in rt["path"] if p != "outside" and p[0] != "core"}
    roof_ids = {rb["id"]: rb for rb in sh.get("roof_boxes", []) + [r for t in sh.get("tiers", []) for r in t.get("roof_boxes", [])]}
    # void columns: (base level, top level, geometry, on route)
    columns = [(lv, s["void"].get("to_level", lv), s["geom"], (lv, s["id"]) in route_spaces)
               for lv, fl in m["floors"].items() for s in fl["spaces"] if s.get("void") and not s.get("core")]
    for lv, fl in m["floors"].items():
        wall = fl["walls"]["interior_m"] + 0.05
        for s in fl["spaces"]:
            if not s.get("visible_only"):
                continue
            near_route = [x["id"] for x in fl["spaces"] if (lv, x["id"]) in route_spaces and x["geom"].distance(s["geom"]) <= wall]
            near_void = [c for c in columns if c[0] <= lv <= c[1] and c[3] and c[2].distance(s["geom"]) <= wall]
            ok("只建需要的", f"{lv}F 只看得到的空间 {s['id']} 从路线上看得到（相邻，或隔着路线上的挑空）",
               bool(near_route or near_void), ",".join(near_route[:3]) or ("隔着挑空" if near_void else ""))
    for lv, fl in m["floors"].items():
        for s in fl["spaces"]:
            if s.get("core"):
                continue
            vd = s.get("void")
            if s["kind"] == "void":
                ok("挑空", f"{lv}F 只看得到的挑空 {s['id']} 写了 void", bool(vd))
            if not vd:
                continue
            top = vd.get("to_level")
            ok("挑空", f"{lv}F {s['id']} 贯通到的楼层 {top}F 存在且在本层之上", top in stoi and top > lv, str(top))
            ok("挑空", f"{lv}F {s['id']} 边缘做法合法", vd.get("edge") in VOID_EDGES and all(e.get("kind") in VOID_EDGES for e in vd.get("edges", [])), str(vd.get("edge")))
            if vd.get("edge") in ("rail", "parapet"):
                ok("挑空", f"{lv}F {s['id']} 栏杆写了高度", bool(vd.get("rail_h_m")))
            ok("挑空", f"{lv}F {s['id']} 顶部做法合法", vd.get("top") in VOID_TOPS, str(vd.get("top")))
            if vd.get("top") == "skylight":
                rb = roof_ids.get(vd.get("roof_box"))
                ok("挑空", f"{lv}F {s['id']} 采光顶 {vd.get('roof_box')} 存在且盖住挑空",
                   rb is not None and s["geom"].difference(rbox(rb["rect"]).buffer(0.3)).area < 0.5, str(vd.get("roof_box")))
            check_src(f"{lv}F 挑空 {s['id']}", {"src": vd.get("src") or s.get("src")})
            for up in range(lv + 1, (top or lv) + 1):
                fu = m["floors"].get(up)
                if not fu:
                    continue
                worst = max((x["geom"].intersection(s["geom"]).area, x["id"]) for x in fu["spaces"]) if fu["spaces"] else (0, "")
                ok("挑空", f"{lv}F {s['id']} 上方 {up}F 没有空间压进挑空", worst[0] < 0.05, f"{worst[0]:.2f} m² {worst[1]}" if worst[0] >= 0.05 else "")
            if s["kind"] == "void":
                seen_from = [x for x in fl["spaces"] if (lv, x["id"]) in route_spaces and x["geom"].distance(s["geom"]) <= fl["walls"]["interior_m"] + 0.05]
                for up in range(lv + 1, (top or lv) + 1):
                    fu = m["floors"].get(up, {"spaces": [], "walls": {"interior_m": 0.2}})
                    seen_from += [x for x in fu["spaces"] if (up, x["id"]) in route_spaces and x["geom"].distance(s["geom"]) <= fu["walls"]["interior_m"] + 0.05]
                ok("挑空", f"{lv}F 只看得到的挑空 {s['id']} 和路线上的空间相邻", bool(seen_from), ",".join(x["id"] for x in seen_from[:3]))
    for c in spec["cores"]:
        if c["depth"] == "full":
            ok("只建需要的", f"楼梯 {c['id']} 建完整：在路线上", ("core", c["id"]) in set(path))
        else:
            seen_by = [d for d in c.get("doors", []) if d["state"] == "blocked" and str(d.get("five", {}).get("视线", "")).startswith("能")]
            ok("只建需要的", f"楼梯 {c['id']} 只建可见段：有封堵写明“视线：能”", bool(seen_by))
        if c.get("above"):
            ok("只建需要的", f"楼梯 {c['id']} 往上封堵写明了要建多少", bool(c["above"].get("build")))
            br = c["above"].get("build_risers")
            max_r = max((flt.get("risers", 0) for flt in (c.get("stair") or {}).get("flights", [])), default=0) if is_open_single(c) else (c.get("stair") or {}).get("risers_per_storey", 99)
            ok("只建需要的", f"楼梯 {c['id']} 往上封堵写了要建的级数（build_risers）",
               isinstance(br, int) and 0 <= br <= max_r, str(br))
        if c["depth"] == "visible":
            ok("只建需要的", f"楼梯 {c['id']} 只看得到：写了 visible_levels", bool(c.get("visible_levels")))

    # ---- game scale ----
    cmin, smin = dec["corridor_min"], dec["squeeze_min"]
    for p in rt["path"]:
        if p == "outside" or p[0] == "core":
            continue
        s = next(s for s in m["floors"][p[0]]["spaces"] if s["id"] == p[1])
        w = m2u(narrow_width(s))
        need = smin if s.get("squeeze") else cmin
        ok("游戏尺度", f"路线空间 {p[0]}F {p[1]} 宽 ≥ {need} 单位" + ("（窄通道）" if s.get("squeeze") else ""), w >= need - 0.5, f"{w:.0f} 单位")
    route_doors = [door_of.get(frozenset((x, y))) for x, y in zip(path, path[1:])]
    for d in [x for x in route_doors if x is not None] + used_open_doors:
        wmin = smin if d.get("squeeze") else dec["route_door_w_min"]
        ok("游戏尺度", f"路线门 {d['id']} 宽 ≥ {wmin} 单位", m2u(d["width"]) >= wmin - 0.5, f"{m2u(d['width']):.0f} 单位")
        ok("游戏尺度", f"路线门 {d['id']} 高 ≥ {dec['route_door_h_min']} 单位", m2u(d.get("height", 2.1)) >= dec["route_door_h_min"] - 0.5,
           f"{m2u(d.get('height', 2.1)):.0f} 单位")
    slab = spec.get("slab_m", 0.15)
    for s in spec["storeys"]:
        hr = m2u(s["height_m"] - slab)
        ok("游戏尺度", f"{s['level']}F 净高 ≥ {dec['headroom_min']} 单位", hr >= dec["headroom_min"], f"{hr:.0f} 单位")

    # ---- stairs ----
    for c in spec["cores"]:
        check_src(f"楼梯 {c['id']}", c)
        st = c.get("stair")
        if not st:
            continue
        if is_open_single(c):
            lvls = c.get("levels") if c.get("depth") == "full" else c.get("visible_levels")
            ok("楼梯", f"{c['id']} 写了有效楼层列表",
               isinstance(lvls, list) and len(lvls) >= 2 and all(isinstance(lv, int) and lv in stoi for lv in lvls), str(lvls))
            flights = st.get("flights")
            ok("楼梯", f"{c['id']} 写了梯段列表 flights", isinstance(flights, list) and len(flights) >= 1)
            for d in c.get("doors", []):
                ok("楼梯约定", f"{c['id']} 门 {d.get('id')} 所在楼层 {d.get('level')} 存在", d.get("level") in m["floors"], str(d.get("level")))
            seen_fids = set()
            for flt in flights if isinstance(flights, list) else []:
                fid = flt.get("id")
                ok("楼梯", f"{c['id']} 梯段 id 唯一且非空", isinstance(fid, str) and bool(fid) and fid not in seen_fids, str(fid))
                if isinstance(fid, str) and fid:
                    seen_fids.add(fid)
                ep_f, ep_t = flt.get("from"), flt.get("to")
                ep_ok = isinstance(ep_f, dict) and isinstance(ep_t, dict)
                ok("楼梯", f"{c['id']}/{fid} 写了 from 和 to 端点", ep_ok)
                if not ep_ok:
                    continue
                lv_f, sp_f_id = ep_f.get("level"), ep_f.get("space")
                lv_t, sp_t_id = ep_t.get("level"), ep_t.get("space")
                lvs_ok = lv_f in stoi and lv_t in stoi and lv_f < lv_t
                ok("楼梯", f"{c['id']}/{fid} 起终楼层合法（from < to）", lvs_ok, f"{lv_f}F → {lv_t}F")
                sps_ok = (lv_f, sp_f_id) in floor_ids and (lv_t, sp_t_id) in floor_ids
                ok("楼梯", f"{c['id']}/{fid} 起终空间存在", sps_ok, f"{lv_f}F {sp_f_id} → {lv_t}F {sp_t_id}")
                risers = flt.get("risers")
                riser_u = flt.get("riser_u")
                tread_u = flt.get("tread_u")
                fw = flt.get("flight_w_u")
                lf = flt.get("landing_from_u", 0) or 0
                lt = flt.get("landing_to_u", 0) or 0
                ok("楼梯", f"{c['id']}/{fid} 梯段宽 ≥ {dec['stair_flight_w_min']} 单位", isinstance(fw, (int, float)) and fw >= dec["stair_flight_w_min"], f"{fw} 单位")
                ok("楼梯", f"{c['id']}/{fid} 踏步高 ≤ {dec['step_max']} 单位", isinstance(riser_u, (int, float)) and 0 < riser_u <= dec["step_max"], f"{riser_u} 单位")
                num_ok = isinstance(risers, int) and risers >= 1 and isinstance(tread_u, (int, float)) and tread_u > 0
                ok("楼梯", f"{c['id']}/{fid} 踏步数 ≥ 1 且踏步深 > 0", num_ok, f"{risers} 级 × {tread_u}")
                ok("楼梯", f"{c['id']}/{fid} 平台进深 ≥ 0", isinstance(lf, (int, float)) and lf >= 0 and isinstance(lt, (int, float)) and lt >= 0)
                if lvs_ok and isinstance(risers, int) and risers >= 1 and isinstance(riser_u, (int, float)):
                    need_u = m2u(stoi[lv_t]["elevation_m"] - stoi[lv_f]["elevation_m"])
                    tot_u = risers * riser_u
                    ok("楼梯", f"{c['id']}/{fid} {lv_f}F→{lv_t}F 踏步数 × 踏步高 = 高差", abs(tot_u - need_u) <= 1.0, f"{tot_u:.1f} / {need_u:.1f} 单位")
                if ep_f.get("at") is None or ep_t.get("at") is None:
                    ok("楼梯", f"{c['id']}/{fid} 起终点写了 at", False)
                    continue
                p_f, p_t = flight_end_at(flt, "from"), flight_end_at(flt, "to")
                horiz_m = math.hypot(p_t[0] - p_f[0], p_t[1] - p_f[1])
                ok("楼梯", f"{c['id']}/{fid} 起终点水平距离 > 0.1 m", horiz_m > 0.1, f"{horiz_m:.3f} m")
                if horiz_m > 0.1 and num_ok and isinstance(lf, (int, float)) and isinstance(lt, (int, float)):
                    expect_m = (lf + max(risers - 1, 0) * tread_u + lt) * UNIT_M
                    ok("楼梯", f"{c['id']}/{fid} 踏步深与平台和起点到终点水平距离一致", abs(horiz_m - expect_m) <= 0.30, f"{horiz_m:.3f} / {expect_m:.3f} m")
                if sps_ok and horiz_m > 0.1:
                    dir_u = ((p_t[0] - p_f[0]) / horiz_m, (p_t[1] - p_f[1]) / horiz_m)
                    sp_f, sp_t = floor_ids[(lv_f, sp_f_id)], floor_ids[(lv_t, sp_t_id)]
                    df_edge = sp_f["geom"].boundary.distance(Point(p_f))
                    dt_edge = sp_t["geom"].boundary.distance(Point(p_t))
                    ok("楼梯约定", f"{c['id']}/{fid} 起点在 {lv_f}F {sp_f_id} 边界上", df_edge <= tol, f"距离 {df_edge:.2f} m")
                    ok("楼梯约定", f"{c['id']}/{fid} 终点在 {lv_t}F {sp_t_id} 边界上", dt_edge <= tol, f"距离 {dt_edge:.2f} m")
                    n_f = flight_end_normal(flt, "from")
                    n_t = flight_end_normal(flt, "to")
                    if n_f is None or n_t is None:
                        ok("楼梯约定", f"{c['id']}/{fid} 起终点写了合法法线 normal", False)
                    else:
                        from_out = not sp_f["geom"].buffer(-0.02).contains(Point(p_f[0] + n_f[0] * 0.2, p_f[1] + n_f[1] * 0.2))
                        to_out = not sp_t["geom"].buffer(-0.02).contains(Point(p_t[0] + n_t[0] * 0.2, p_t[1] + n_t[1] * 0.2))
                        dot_f = n_f[0] * dir_u[0] + n_f[1] * dir_u[1]
                        dot_t = n_t[0] * dir_u[0] + n_t[1] * dir_u[1]
                        ok("楼梯约定", f"{c['id']}/{fid} 起点法线朝向梯段并指向空间外", from_out and dot_f >= 0.85,
                           f"out={from_out}, dot={dot_f:.3f}")
                        ok("楼梯约定", f"{c['id']}/{fid} 终点法线背向梯段并指向空间外", to_out and dot_t <= -0.85,
                           f"out={to_out}, dot={dot_t:.3f}")
            if c.get("above"):
                miss = [k for k in FIVE if not c["above"].get("five", {}).get(k)]
                ok("封路", f"{c['id']} 往上封堵五件事齐全", not miss, "缺 " + "、".join(miss) if miss else "")
                fmt.check_cross(ok, f"{c['id']} 往上封堵", c["above"])
            continue
        for k in ("run_axis", "start_end", "first_flight_side"):
            ok("楼梯约定", f"{c['id']} 写明 {k}", st.get(k) in (("u", "v") if k == "run_axis" else ("min", "max")), str(st.get(k)))
        r = c["rect"]
        ax = 0 if st["run_axis"] == "u" else 1
        lo, hi = min(r[ax], r[ax + 2]), max(r[ax], r[ax + 2])
        along = m2u(hi - lo)
        across = m2u(abs(r[3] - r[1]) if ax == 0 else abs(r[2] - r[0]))
        ok("楼梯", f"{c['id']} 梯段宽 ≥ {dec['stair_flight_w_min']} 单位", st["flight_w_u"] >= dec["stair_flight_w_min"], f"{st['flight_w_u']} 单位")
        ok("楼梯", f"{c['id']} 踏步高 ≤ {dec['step_max']} 单位", st["riser_u"] <= dec["step_max"], f"{st['riser_u']} 单位")
        ok("楼梯", f"{c['id']} 两跑加梯井放得进楼梯间宽", 2 * st["flight_w_u"] + st["gap_u"] <= across + 0.5,
           f"{2 * st['flight_w_u'] + st['gap_u']:.0f} / {across:.0f} 单位")
        run = (st["risers_per_storey"] // 2 - 1) * st["tread_u"] + 2 * st["landing_u"]
        ok("楼梯", f"{c['id']} 梯段加两端平台放得进楼梯间长", run <= along + 0.5, f"{run:.0f} / {along:.0f} 单位")
        fl_u, mid_u = st.get("floor_landing_u"), st.get("mid_landing_u")
        ok("楼梯", f"{c['id']} 写了楼层平台和中间平台进深", isinstance(fl_u, (int, float)) and isinstance(mid_u, (int, float)))
        if isinstance(fl_u, (int, float)) and isinstance(mid_u, (int, float)):
            exact = (st["risers_per_storey"] // 2 - 1) * st["tread_u"] + fl_u + mid_u
            ok("楼梯", f"{c['id']} 两平台加一跑正好等于楼梯间长", abs(exact - along) <= 1.0, f"{exact:.0f} / {along:.0f} 单位")
            ok("楼梯", f"{c['id']} 两个平台都不浅于梯段宽", min(fl_u, mid_u) >= st["flight_w_u"])
        ok("楼梯", f"{c['id']} 平台深 ≥ 梯段宽", st["landing_u"] >= st["flight_w_u"])
        for lv in sorted(stoi)[:-1]:
            h = m2u(stoi[lv]["height_m"])
            tot = st["risers_per_storey"] * st["riser_u"]
            ok("楼梯", f"{c['id']} {lv}F→{lv + 1}F 踏步数 × 踏步高 = 层高", abs(tot - h) <= 1, f"{tot:.1f} / {h:.1f} 单位")
            break
        if st.get("start_end") not in ("min", "max"):
            continue
        edge = hi if st["start_end"] == "max" else lo
        land = st["landing_u"] * UNIT_M
        for d in c.get("doors", []):
            pos = d["at"][ax]
            ok("楼梯约定", f"{c['id']} {d['level']}F 门开在楼层平台一端", abs(pos - edge) <= land + 0.15, f"离起跑端 {abs(pos - edge):.2f} m")
        if c.get("above"):
            miss = [k for k in FIVE if not c["above"].get("five", {}).get(k)]
            ok("封路", f"{c['id']} 往上封堵五件事齐全", not miss, "缺 " + "、".join(miss) if miss else "")
            fmt.check_cross(ok, f"{c['id']} 往上封堵", c["above"])
        for d in c.get("doors", []):
            if d["state"] == "blocked":
                fmt.check_cross(ok, f"楼梯 {c['id']} {d['level']}F 门 {d['id']}", d)

    # ---- objects ----
    obj_ids = set()
    for o in spec["objects"]:
        obj_ids.add(o["id"])
        ok("物件", f"{o['id']} 类型合法", o["kind"] in OBJ_KINDS, o["kind"])
        s = floor_ids.get((o["level"], o["in"]))
        ok("物件", f"{o['id']} 所在空间 {o['level']}F {o['in']} 存在", s is not None)
        if s is not None:
            ok("物件", f"{o['id']} 点位在 {o['in']} 内", s["geom"].buffer(0.6).contains(Point(at_of(o))))
        ok("物件", f"{o['id']} 写了尺寸和互动", bool(o.get("size_m")) and bool(o.get("what")))
        check_src(f"物件 {o['id']}", o)
        door_ids = {d["id"] for fl in m["floors"].values() for d in fl["doors"]}
        fmt.check_object(ok, f"物件 {o['id']}", o, events, door_ids)
        if o["kind"] == "clutter_block":
            fmt.check_cross(ok, f"堵路杂物 {o['id']}", o)
        if o["kind"] == "elevator":
            sh_poly = rbox(o["shaft"])
            fps = [fp] + [t["fp"] for t in m.get("tiers", []) if t["fp"] is not None]
            ok("物件", f"电梯 {o['id']} 井道贴着外墙或在楼内", any(p.distance(sh_poly) <= 0.3 or p.contains(sh_poly) for p in fps))
            for lv in o.get("stops", []):
                ok("物件", f"电梯 {o['id']} 停靠的 {lv}F 存在", lv in stoi)
                land = o.get("landings", {}).get(str(lv))
                ok("物件", f"电梯 {o['id']} {lv}F 停靠口连着空间 {land}", land is not None and (lv, land) in floor_ids, str(land))

    # ---- fixtures (tier 2) ----
    door_zones = {}
    for lv, fl in m["floors"].items():
        door_zones[lv] = unary_union([seg_of(d).buffer(0.9) for d in fl["doors"] if d["state"] in PASSABLE] or [Point(0, 0).buffer(0)])
    for fx in spec.get("fixtures", []):
        ok("构件", f"{fx['id']} 类型合法", fx["kind"] in FIXTURE_KINDS, fx["kind"])
        for k in ("blocks", "see_through", "vault"):
            ok("构件", f"{fx['id']} 写了 {k}", isinstance(fx.get(k), bool))
        s = floor_ids.get((fx["level"], fx["in"]))
        ok("构件", f"{fx['id']} 所在空间 {fx['level']}F {fx['in']} 存在", s is not None)
        if s is not None:
            L, W = fx["size_m"][0], fx["size_m"][1]
            rel = (spec["frames"][fx["frame"]]["u_angle_deg"] - spec["frame"]["u_angle_deg"]) if fx.get("frame") else 0
            a = math.radians(fx.get("yaw_deg", 0) + rel)
            cx, cy = at_of(fx)
            fp_fx = Polygon([(cx + math.cos(a) * x - math.sin(a) * y, cy + math.sin(a) * x + math.cos(a) * y)
                             for x, y in ((-L / 2, -W / 2), (L / 2, -W / 2), (L / 2, W / 2), (-L / 2, W / 2))])
            ok("构件", f"{fx['id']} 在 {fx['in']} 内", s["geom"].buffer(0.05).contains(fp_fx))
            if fx["blocks"]:
                ok("构件", f"{fx['id']} 不挡门口", not fp_fx.intersects(door_zones.get(fx["level"], Point(0, 0).buffer(0))))
        check_src(f"构件 {fx['id']}", fx)

    # ---- atmosphere (tier 3) ----
    covered = set()
    for a in spec.get("atmosphere", []):
        ok("氛围", f"{a['id']} 写了描述", bool(a.get("text")))
        for r in a.get("refs", []):
            ok("氛围", f"{a['id']} 参考图 {r} 存在", r in srcs and srcs[r]["grade"] != "无关")
        for sc in a["scope"]:
            covered.add("shell" if sc == "shell" else (sc[0], sc[1]))
    for lv, fl in m["floors"].items():
        for sp in fl["spaces"]:
            if sp.get("core") and sp.get("depth") == "visible":
                continue
            ok("氛围", f"{lv}F {sp['id']} 有氛围描述", (lv, sp["id"]) in covered)
    ok("氛围", "外壳有氛围描述", "shell" in covered)

    # ---- interiors: every built space says what room it is ----
    check_interiors(ok, spec, m, srcs, qids, used_q)

    # ---- plan ----
    plan, lvl = plan_level
    valid = plan_refs_valid(lvl)
    obj_plan = {p for o in spec["objects"] for p in o.get("plan", [])}
    for o in spec["objects"]:
        for p in o.get("plan", []):
            ok("规划落点", f"物件 {o['id']} 的规划条目 {p} 存在", p in valid)
    for r in spec["plan_refs"]:
        ok("规划落点", f"{r['ref']} → {r['at']}", r["ref"] in valid and (r["at"] in ids_all or r["at"] in obj_ids),
           "" if r["ref"] in valid else "规划里没有这一条")
        if r["ref"].startswith(OBJECT_PLAN_PREFIX):
            ok("物件", f"{r['ref']} 有物件点位", r["ref"] in obj_plan)
    for dv in spec.get("plan_deviations", []):
        ok("规划落点", f"偏差 {dv['id']} 写清了问题和提议", all(dv.get(k) for k in ("refs", "problem", "proposal")))
    for qq in spec.get("questions", []):
        ok("问题", f"{qq['id']} 有判断且被引用", bool(qq.get("judgment")) and qq["id"] in used_q)
    raw = json.dumps({k: v for k, v in spec.items() if k != "src_defs"}, ensure_ascii=False)
    # an extension inherits the writer's definitions; only its own must be used
    for name in spec.get("own_src_defs", defs):
        ok("来源", f"来源定义 @{name} 有元素引用", f'"@{name}"' in raw)
    return res


def _landmark(spec) -> bool:
    """grades.json of the structure's level marks it as a landmark (only then photos are required)."""
    from project import level_dir
    p = level_dir(spec["level"]) / "grades.json"
    if not p.exists():
        return False
    g = json.loads(p.read_text(encoding="utf-8"))
    return any(s.get("landmark") and (s.get("id") == spec["id"] or s.get("outline") == spec["outline"]) for s in g.get("structures", []))


def interior_targets(m):
    """Spaces that need an interior entry: every built space, stairwells walked through included.
    Returns {key: (kind, space)}; key is (level, id), or ("core", id) for a stair seen on several floors."""
    out = {}
    for lv, fl in m["floors"].items():
        for sp in fl["spaces"]:
            if sp.get("core"):
                out.setdefault(("core", sp["id"]), ("seen" if sp.get("depth") == "visible" else "full", sp))
            else:
                out[(lv, sp["id"])] = ("seen" if sp["kind"] == "void" or sp.get("visible_only") else "full", sp)
    for c in m.get("open_single_cores", []):
        out.setdefault(("core", c["id"]), ("seen" if c.get("depth") == "visible" else "full", c))
    return out


def check_interiors(ok, spec, m, srcs, qids, used_q):
    """One entry per built space saying what the room is and what became of it; that is all the format asks.
    Landmarks also need a photo or an open question. Layout, contents and looks are the build line's judgement."""
    targets = interior_targets(m)
    landmark = _landmark(spec)
    seen = {}
    for e in spec.get("interiors", []):
        eid = e.get("id", "?")
        sp = e.get("space")
        key = tuple(sp) if isinstance(sp, list) and len(sp) == 2 else None
        ok("室内", f"{eid} 指向的空间存在", key in targets, str(sp))
        if key not in targets:
            continue
        ok("室内", f"{eid}：一个空间只有一条室内意图", key not in seen, f"和 {seen.get(key)} 重复" if key in seen else "")
        seen[key] = eid
        miss = [k for k in INTERIOR_NEED if not e.get(k)]
        ok("室内", f"{eid} 写了是什么房间、出事后怎样", not miss, "缺 " + "、".join(miss) if miss else "")
        for q in [e.get("question")] + [b.get("question") for b in e.get("basis") or [] if isinstance(b, dict)]:
            if q in qids:
                used_q.add(q)  # a question hung on an interior entry counts as referenced
        refs = list(e.get("refs") or []) + [r for b in e.get("basis") or [] if isinstance(b, dict) for r in b.get("refs") or []]
        bad = [r for r in refs if r not in srcs or srcs[r]["grade"] == "无关"]
        if refs:
            ok("室内", f"{eid} 引用的照片存在", not bad, "、".join(bad))
        if landmark:
            q = e.get("question") or next((b.get("question") for b in e.get("basis") or [] if isinstance(b, dict) and b.get("question")), None)
            if q in qids:
                used_q.add(q)
            ok("室内", f"{eid}：地标的室内有照片，或挂了问题", bool(refs) or q in qids)
    for key in targets:
        where = f"楼梯间 {key[1]}" if key[0] == "core" else f"{key[0]}F {key[1]}"
        ok("室内", f"{where} 有室内意图", key in seen, "建出来的空间都要写，没有互动物也一样")
    check_interior_items(ok, spec, targets, seen, m, srcs)


def check_interior_items(ok, spec, targets, seen, m, srcs=None):
    """尺子 B 的比对项：设计写“这里应该看到什么”，每项带照片框和期望值；Kit 只校格式，判不出“像不像”。

    范围：每个房间类型（`space.kind`）首次出现的空间；地标结构体里的每个空间；写了 `must` 的空间。
    其余房间可以不写，不逼设计给储物间凑三项。"""
    import ident
    srcs = srcs or {}
    first = {}
    for key, (kind, space) in targets.items():
        first.setdefault(space.get("kind"), key)
    marks = set(interior_targets(m)) if _landmark(spec) else set()
    by_key = {tuple(e.get("space")): e for e in spec.get("interiors", []) if isinstance(e.get("space"), list)}
    asked = {}  # (ask, expect, ref, box) -> interior id
    for key, eid in seen.items():
        e = by_key.get(tuple(key))
        if e is None:
            continue
        kind = targets[key][1].get("kind")
        need = first.get(kind) == key or key in marks or e.get("must")
        why = "首次出现的房间类型" if first.get(kind) == key else ("地标" if key in marks else ("must" if e.get("must") else "可选"))
        acc = [w for w in e.get("accept") or [] if isinstance(w, str) and w.strip()] if isinstance(e.get("accept"), list) else []
        ok("室内比对项", f"{eid}：accept 写了 1–8 个可接受的用途说法（盲审拿它判认不认得出）", 1 <= len(acc) <= 8, f"{len(acc)} 个")
        superclass = [w for w in acc if w.strip() in ident.SUPER]
        ok("室内比对项", f"{eid}：accept 不是“房间”这类超类词（含大厅/通道/过道等空泛词）", not superclass, "、".join(superclass))
        bad_combo = []
        for w in acc:
            if "+" in w:
                parts = [p.strip() for p in w.split("+") if p.strip()]
                if len(parts) < 2 or not any(len(p) >= 2 and p not in ident.SUPER for p in parts):
                    bad_combo.append(w)
        ok("室内比对项", f"{eid}：accept 的 + 共现词素至少含 2 段且至少 1 个非超类特指词素", not bad_combo, "、".join(bad_combo))
        items = e.get("items") or []
        if not items:
            if need:
                ok("室内比对项", f"{eid}（{why}）有比对项 items", False,
                   '写 items：{"id", "ask", "type", "photo": {"ref", "box"}, "expect", "tolerance"}')
            continue
        floor = 2 if key in marks else 1
        ok("室内比对项", f"{eid}（{why}）的比对项不少于 {floor} 项", len(items) >= floor, f"{len(items)} 项")
        ids = set()
        numeric = 0
        for it in items:
            iid = it.get("id")
            ok("室内比对项", f"{eid}/{iid}：id 有、且本房间内唯一", ident.text(iid) and iid not in ids, f"重复 {iid}" if iid in ids else "")
            ids.add(iid)
            ok("室内比对项", f"{eid}/{iid}：type 取固定词表（{'、'.join(ident.ROOM_TYPES)}）",
               it.get("type") in ident.ROOM_TYPES, str(it.get("type")))
            ask = it.get("ask")
            ok("室内比对项", f"{eid}/{iid}：ask 是中性的，不带期望值也不让人读字",
               ident.text(ask) and not any(ch.isdigit() for ch in ask) and not ident.READS.search(ask), str(ask))
            oob = ident.OUT_OF_BOUNDS_ASK.search(ask) if isinstance(ask, str) else None
            ok("室内比对项", f"{eid}/{iid}：ask 不考静态地图无法表达的动态人物或实时反光/倒影",
               not oob, f"含越界词：{oob.group(0)}" if oob else "")
            ph = it.get("photo") or {}
            ref = ph.get("ref")
            ok("室内比对项", f"{eid}/{iid}：照片在资料库里且用途含 look", ident.is_look_source(srcs, ref), str(ref))
            box = ph.get("box")
            ok("室内比对项", f"{eid}/{iid}：照片框是 0–1 的 [x0, y0, x1, y1]",
               isinstance(box, list) and len(box) == 4 and all(ident._num(x) and 0 <= x <= 1 for x in box)
               and box[0] < box[2] and box[1] < box[3], str(box))
            exp, tol = it.get("expect"), it.get("tolerance", 0)
            ok("室内比对项", f"{eid}/{iid}：写了 expect 和 tolerance", exp is not None and ident._num(tol), f"{exp} / {tol}")
            if ident._num(exp) and exp != 0 and ident._num(tol) and it.get("type") != "数量" and tol >= 0.3 * abs(exp):
                ok("室内比对项", f"{eid}/{iid}：数值项容差小于期望值的 30%", False, f"expect {exp}，tolerance {tol}")
            if ident._num(exp) and exp != 0:
                numeric += 1
            sameness = (str(ask), json.dumps(exp, ensure_ascii=False), str(ref), json.dumps(box))
            ok("室内比对项", f"{eid}/{iid}：同一组问题不在两个房间重复",
               sameness not in asked, f"和 {asked[sameness]} 一模一样" if sameness in asked else "")
            asked.setdefault(sameness, eid)
        ok("室内比对项", f"{eid}：至少 1 个数值型比对项", numeric >= 1, "全是“有没有”式的项，换个房间也照样成立")


def route_points(spec, m):
    """Polyline per floor: door to door along the centreline of each route space (for the page only)."""
    path = spec["route"]["path"]
    per = {}

    def door(fl, a, b):
        return next((d for d in fl["doors"] if set(d["between"]) == {a, b}), None)

    open_core_map = {c["id"]: c for c in m.get("open_single_cores", [])}

    def core_endpoint_door(step_idx, cur_node, other_idx):
        if other_idx < 0 or other_idx >= len(path):
            return None
        other = path[other_idx]
        if isinstance(other, list) and other[0] == "core" and other[1] in open_core_map:
            far_idx = other_idx + (other_idx - step_idx)
            if 0 <= far_idx < len(path) and isinstance(path[far_idx], list) and path[far_idx][0] != "core":
                far_node = (path[far_idx][0], path[far_idx][1])
                flt, w_cur, _ = _find_open_flight(open_core_map[other[1]], cur_node, far_node)
                if flt:
                    md = _match_open_door(open_core_map[other[1]], flt, w_cur)
                    return md if md is not None else {"at": flight_end_at(flt, w_cur)}
        return None

    def centre_line(s, p):
        """Project p onto the long axis of the space (works for rects, sub-frame rects and polygons)."""
        g = s["geom"]
        if s.get("rects") and not s.get("frame") and not s.get("poly"):
            best = min(s["rects"], key=lambda r: rbox(r).distance(Point(p)))
            g = rbox(best)
        c = list(g.minimum_rotated_rectangle.exterior.coords)
        a, b, cc = c[0], c[1], c[2]
        if math.dist(a, b) < math.dist(b, cc):
            a, b = b, cc
        dx, dy = (b[0] - a[0]), (b[1] - a[1])
        L = math.hypot(dx, dy) or 1
        ux, uy = dx / L, dy / L
        ctr = g.centroid
        t = (p[0] - ctr.x) * ux + (p[1] - ctr.y) * uy
        t = max(-L / 2, min(L / 2, t))
        return (ctr.x + ux * t, ctr.y + uy * t)

    def poly_shortest(g, start_pt, end_pt):
        """Shortest polyline from start_pt to end_pt strictly inside g, preferring an inset safe zone."""
        g_ok = g.buffer(1e-6)

        def clamp_in(geom, pt):
            pt_obj = Point(pt)
            if geom.buffer(1e-6).contains(pt_obj):
                return (float(pt[0]), float(pt[1]))
            q = nearest_points(geom, pt_obj)[0]
            return (float(q.x), float(q.y))

        s0 = clamp_in(g, start_pt)
        e0 = clamp_in(g, end_pt)
        if math.dist(s0, e0) <= 1e-6:
            return [s0]

        def vis_path(poly, a, b):
            p_ok = poly.buffer(1e-6)
            if p_ok.covers(LineString([a, b])):
                return [a, b]
            verts = [a, b]
            for ring in [poly.exterior, *poly.interiors]:
                for x, y in list(ring.coords)[:-1]:
                    verts.append((float(x), float(y)))
            n = len(verts)
            dist_arr = [float("inf")] * n
            prev = [-1] * n
            dist_arr[0] = 0.0
            pq = [(0.0, 0)]
            while pq:
                d, u = heapq.heappop(pq)
                if d > dist_arr[u]:
                    continue
                if u == 1:
                    break
                pu = verts[u]
                for v in range(n):
                    if v == u:
                        continue
                    pv = verts[v]
                    nd = d + math.dist(pu, pv)
                    if nd >= dist_arr[v]:
                        continue
                    if p_ok.covers(LineString([pu, pv])):
                        dist_arr[v] = nd
                        prev[v] = u
                        heapq.heappush(pq, (nd, v))
            if prev[1] == -1:
                return None
            out = []
            cur = 1
            while cur != -1:
                out.append(verts[cur])
                cur = prev[cur]
            out.reverse()
            return out

        for inset in (0.7, 0.5, 0.3, 0.15, 0.05, 0.0):
            safe = g if inset == 0.0 else g.buffer(-inset, join_style=2)
            if safe.is_empty or safe.area <= 0.01:
                continue
            comps = [cm for cm in getattr(safe, "geoms", [safe]) if cm.geom_type == "Polygon" and cm.area > 0.01]
            best = None
            for comp in comps:
                s_in = clamp_in(comp, s0)
                e_in = clamp_in(comp, e0)
                if not (g_ok.covers(LineString([s0, s_in])) and g_ok.covers(LineString([e_in, e0]))):
                    continue
                mid = vis_path(comp, s_in, e_in)
                if mid is None:
                    continue
                full = [s0] + mid + [e0]
                length = sum(math.dist(u, v) for u, v in zip(full, full[1:]))
                if best is None or length < best[0]:
                    best = (length, full)
            if best is not None:
                return best[1]
        return [s0, e0]

    for i, p in enumerate(path):
        if p == "outside" or p[0] == "core":
            continue
        fl = m["floors"][p[0]]
        s = next(s for s in fl["spaces"] if s["id"] == p[1])
        pts = per.setdefault(p[0], [])
        nb = lambda j: "outside" if path[j] == "outside" else path[j][1]  # noqa: E731
        din = core_endpoint_door(i, (p[0], p[1]), i - 1) if i > 0 else None
        if din is None and i > 0:
            din = door(fl, p[1], nb(i - 1))
        dout = core_endpoint_door(i, (p[0], p[1]), i + 1) if i + 1 < len(path) else None
        if dout is None and i + 1 < len(path):
            dout = door(fl, p[1], nb(i + 1))
        c = s["geom"].centroid
        seg = []
        if din:
            a = tuple(din.get("at_main") or din["at"])
            seg += [a, centre_line(s, a)]
        else:
            seg.append((c.x, c.y))
        if dout:
            b = tuple(dout.get("at_main") or dout["at"])
            seg += [centre_line(s, b), b]
        g = s["geom"]
        g_ok = g.buffer(1e-6)
        inside = all(g_ok.contains(Point(q)) for q in seg) and (len(seg) < 2 or g_ok.covers(LineString(seg)))
        if not inside:
            if din and dout:
                seg = poly_shortest(g, seg[0], seg[-1])
            elif din:
                rp = g.representative_point()
                seg = poly_shortest(g, seg[0], (rp.x, rp.y))
            elif dout:
                rp = g.representative_point()
                seg = poly_shortest(g, (rp.x, rp.y), seg[-1])
            else:
                rp = g.representative_point()
                seg = [(rp.x, rp.y)]
        pts += seg
    for lv, pts in per.items():
        m["floors"][lv]["route_pts"] = [pts[0]] + [q for a, q in zip(pts, pts[1:]) if q != a]


def resolve_src(spec, s):
    if isinstance(s, str) and s.startswith("@"):
        return {"def": s[1:], **spec["src_defs"][s[1:]]}
    return s


def _trim_void_polyline(ln, void_geom, wall, eps):
    """Trim segments of a void/space boundary polyline where open_single stair flights attach."""
    if not eps:
        return [list(ln.coords)]
    coords = list(ln.coords)
    pieces = []
    for a, b in zip(coords, coords[1:]):
        seg_len = math.hypot(b[0] - a[0], b[1] - a[1])
        if seg_len < 1e-6:
            continue
        tx, ty = (b[0] - a[0]) / seg_len, (b[1] - a[1]) / seg_len
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        n_plus, n_minus = (-ty, tx), (ty, -tx)
        out_n = (n_plus if void_geom.distance(Point(mx + n_plus[0] * 0.05, my + n_plus[1] * 0.05))
                 <= void_geom.distance(Point(mx + n_minus[0] * 0.05, my + n_minus[1] * 0.05)) else n_minus)
        cuts = []
        for ep_at, ep_n, width_m in eps:
            if ep_n is None or out_n[0] * ep_n[0] + out_n[1] * ep_n[1] < 0.85:
                continue
            perp_dist = abs((ep_at[0] - a[0]) * out_n[0] + (ep_at[1] - a[1]) * out_n[1])
            if perp_dist > wall + DOOR_ON_EDGE_TOL + 0.15:
                continue
            tc = (ep_at[0] - a[0]) * tx + (ep_at[1] - a[1]) * ty
            lo, hi = max(0.0, tc - width_m / 2), min(seg_len, tc + width_m / 2)
            if hi > lo + 1e-6:
                cuts.append((lo, hi))
        cuts.sort()
        cur = 0.0
        for lo, hi in cuts:
            if lo > cur + 1e-6:
                pieces.append([(a[0] + tx * cur, a[1] + ty * cur), (a[0] + tx * lo, a[1] + ty * lo)])
            cur = max(cur, hi)
        if cur < seg_len - 1e-6:
            pieces.append([(a[0] + tx * cur, a[1] + ty * cur), (b[0], b[1])])
    merged = []
    for seg in pieces:
        if merged and math.dist(merged[-1][-1], seg[0]) < 1e-5:
            merged[-1].append(seg[1])
        else:
            merged.append(list(seg))
    return [pts for pts in merged if LineString(pts).length >= 0.3]


def export(spec, m, dec):
    """Build-facing data: nothing implied. Link 2's generator reads this file only."""
    U = lambda v: round(m2u(v), 1)  # noqa: E731
    R = lambda v: round(v, 3)  # noqa: E731
    stoi = {s["level"]: s for s in spec["storeys"]}
    open_door_normals = {}
    open_endpoints = {}
    for c in m.get("open_single_cores", []):
        for flt in (c.get("stair") or {}).get("flights", []):
            fw_u = flt.get("flight_w_u")
            if not isinstance(fw_u, (int, float)):
                continue
            for which in ("from", "to"):
                ep = flt.get(which) or {}
                lv_ep, sp_ep = ep.get("level"), ep.get("space")
                if lv_ep is None or not sp_ep or ep.get("at") is None:
                    continue
                ep_at = flight_end_at(flt, which)
                ep_n = flight_end_normal(flt, which)
                open_endpoints.setdefault((lv_ep, sp_ep), []).append((ep_at, ep_n, fw_u * UNIT_M))
                md = _match_open_door(c, flt, which)
                if md is not None and ep_n is not None:
                    open_door_normals[(lv_ep, md["id"])] = ep_n
    sh = spec["shell"]
    edges = edges_of(m["fp"])

    def courtyard_rings(footprint):
        # Project geometry is exported on a millimetre grid. Snap shared vertices there once,
        # before rotation, so a parcel and a courtyard keep the same boundary in either frame.
        return [[list(m["fr"].local(round(x, 3), round(y, 3))) for x, y in ring.coords]
                for ring in footprint.interiors]

    shell = {
        "wall_m": sh["wall_m"], "parapet_m": sh["parapet_m"],
        "edges": [{"index": i, "from_m": [R(a[0]), R(a[1])], "to_m": [R(b[0]), R(b[1])], "len_m": R(math.dist(a, b)),
                   "side": next((f["side"] for f in sh["facades"] if f["edge"] == i), "")} for i, (a, b) in enumerate(edges)],
        "units": sh["units"],
        "openings": m["openings"],
        "roof_boxes": [{**rb, "src": resolve_src(spec, rb.get("src"))} for rb in sh.get("roof_boxes", [])],
        "entrances": [{**e, "src": resolve_src(spec, e.get("src"))} for e in sh.get("entrances", [])],
        "facade_src": {f["edge"]: resolve_src(spec, f.get("src")) for f in sh["facades"]},
    }
    if sh.get("features"):
        shell["features"] = [
            {**ft, **({"src": resolve_src(spec, ft.get("src"))} if "src" in ft else {})}
            for ft in sh["features"] if isinstance(ft, dict)
        ]
    if m["bld"].geom.interiors:
        shell["holes_m"] = courtyard_rings(m["bld"].geom)
    if sh.get("tiers"):
        shell["tiers"] = []
        for t in m.get("tiers", []):
            tr = t["raw"]
            tedges = edges_of(t["fp"]) if t["fp"] is not None else []
            shell["tiers"].append({
                "id": t["id"],
                "outline": t["outline"],
                "levels": t["levels"],
                "parapet_m": tr.get("parapet_m", sh["parapet_m"]),
                "edges": [{"index": i, "from_m": [R(a[0]), R(a[1])], "to_m": [R(b[0]), R(b[1])], "len_m": R(math.dist(a, b)),
                           "side": next((f["side"] for f in tr.get("facades", []) if f["edge"] == i), "")}
                          for i, (a, b) in enumerate(tedges)],
                "openings": t["openings"],
                "roof_boxes": [{**rb, "src": resolve_src(spec, rb.get("src"))} for rb in tr.get("roof_boxes", [])],
                "entrances": [{**e, "src": resolve_src(spec, e.get("src"))} for e in tr.get("entrances", [])],
                "facade_src": {f["edge"]: resolve_src(spec, f.get("src")) for f in tr.get("facades", [])},
                **({"features": [
                    {**ft, **({"src": resolve_src(spec, ft.get("src"))} if "src" in ft else {})}
                    for ft in tr["features"] if isinstance(ft, dict)
                ]} if tr.get("features") else {}),
            })
            if t["fp"] is not None and t["fp"].interiors:
                shell["tiers"][-1]["holes_m"] = courtyard_rings(t["bld"].geom)
    floors = []
    void_cols = [(lv, s["void"]["to_level"], s["id"], s["geom"]) for lv, fl in m["floors"].items()
                 for s in fl["spaces"] if s.get("void") and s["void"].get("to_level")]
    for lv in stoi:
        if any(b < lv <= t for b, t, _, _ in void_cols) and lv not in m["floors"]:
            m["floors"][lv] = {"level": lv, "walls": {"interior_m": 0.2}, "spaces": [], "doors": [], "closed_doors": [],
                               "core_only": True, "title": "只有挑空"}
    for lv, fl in sorted(m["floors"].items()):
        wall = fl["walls"]["interior_m"]
        through = [(sid, g) for b, t, sid, g in void_cols if b < lv <= t]
        built = [s["geom"] for s in fl["spaces"]]
        net = unary_union(built)
        fp_lv = m["fp_for"](lv)
        ring = unary_union([g.buffer(wall, join_style=2) for g in built] or [Polygon()]).difference(net).intersection(fp_lv.buffer(-sh["wall_m"] + 0.01))
        # Above the base floor a void has no slab; the strip between it and a neighbouring space is a rail, not a wall.
        edges_out = []
        for sid, g in through:
            ring = ring.difference(g.buffer(wall + 0.02, join_style=2))
            base = next(s for b, t, i, gg in void_cols if i == sid for s in m["floors"][b]["spaces"] if s["id"] == sid)
            vd = base["void"]
            for s in fl["spaces"]:
                touch = g.boundary.intersection(s["geom"].buffer(wall + 0.05, join_style=2))
                for ln in getattr(touch, "geoms", [touch]):
                    if ln.is_empty or ln.length < 0.3 or ln.geom_type != "LineString":
                        continue
                    for pts in _trim_void_polyline(ln, g, wall, open_endpoints.get((lv, s["id"]), [])):
                        edges_out.append({"void": sid, "beside": s["id"], "kind": vd["edge"], "rail_h_m": vd.get("rail_h_m"),
                                          "line_m": [[R(x), R(y)] for x, y in pts]})
        solids = []
        for g in getattr(ring, "geoms", [ring]):
            if g.is_empty or g.area <= 0.01:
                continue
            for part in solid_parts(g) if fp_lv.interiors else [g]:
                solids.append([[R(x), R(y)] for x, y in part.exterior.coords])
        el = stoi[lv]["elevation_m"]
        fl_out = {
            "level": lv, "elevation_m": el, "elevation_u": U(el), "height_m": stoi[lv]["height_m"], "core_only": bool(fl.get("core_only")),
            "interior_wall_m": wall,
            "spaces": [{"id": s["id"], "kind": s["kind"], "use": s.get("use", ""), "core": bool(s.get("core")),
                        "poly_m": [[R(x), R(y)] for x, y in s["geom"].exterior.coords] if s["geom"].geom_type == "Polygon" else None,
                        "rects_m": [[R(x) for x in r] for r in s["rects"]] if not s.get("frame") and not s.get("poly") else None,
                        "rects_u": [[U(x) for x in r] for r in s["rects"]] if not s.get("frame") and not s.get("poly") else None,
                        "area_m2": round(s["geom"].area, 2), "squeeze": bool(s.get("squeeze")),
                        "void": s.get("void"),
                        "rail": s.get("rail"),
                        "visible_only": bool(s.get("visible_only")),
                        "src": resolve_src(spec, s.get("src"))} for s in fl["spaces"]],
            "doors": [{"id": d["id"], "between": d["between"], "state": d["state"], "kind": d.get("kind", "door"),
                       "axis": door_axis_label(d, *(door_dir(d) or (1.0, 0.0))),
                       "center_m": [R(x) for x in (d.get("at_main") or d["at"])], "segment_m": [[R(x) for x in p] for p in seg_of(d).coords],
                       "width_m": d["width"], "height_m": d.get("height", 2.1), "sill_m": 0.0,
                       "width_u": U(d["width"]), "height_u": U(d.get("height", 2.1)), "squeeze": bool(d.get("squeeze")),
                       "five": d.get("five"), "cross": d.get("cross"),
                       **({"core_door": True, "normal_m": [round(x, 6) for x in open_door_normals.get((lv, d["id"]), (0.0, 0.0))]}
                          if d.get("core_style") == "open_single" else {}),
                       "src": resolve_src(spec, d.get("src")) if d.get("src") else None} for d in fl["doors"]],
            "closed_doors": [{"id": c["id"], "on": c["on"], "axis": c["axis"], "center_m": [R(x) for x in (c.get("at_main") or c["at"])],
                              "segment_m": [[R(x) for x in p] for p in seg_of(c).coords], "width_m": c["width"], "height_m": c["height"],
                              "label": c.get("label", ""), "src": resolve_src(spec, c.get("src"))} for c in fl["closed_doors"]],
            "interior_walls_m": solids,
            "void_through_m": [{"space": sid, "poly_m": [[R(x), R(y)] for x, y in g.exterior.coords],
                                "note": "这一层在此范围内没有楼板（下面的挑空贯通上来）"} for sid, g in through],
            "void_edges_m": edges_out,
            "route_m": [[R(x), R(y)] for x, y in fl.get("route_pts", [])],
        }
        if lv in m.get("tier_by_lv", {}):
            fl_out["outline"] = m["tier_by_lv"][lv]["outline"]
        floors.append(fl_out)
    cores = []
    for c in spec.get("cores", []):
        st = c.get("stair")
        item = {k: c[k] for k in ("id", "kind", "depth", "rect") if k in c}
        if "rect" in c:
            item["rect_u"] = [U(x) for x in c["rect"]]
        item.update({"levels": c.get("levels", []) if c.get("depth") == "full" else c.get("visible_levels", []),
                     "doors": c.get("doors", []), "above": c.get("above"), "src": resolve_src(spec, c["src"]),
                     "section": bool(c.get("section"))})
        if is_open_single(c):
            flights_out = []
            for flt in st.get("flights", []):
                ep_f, ep_t = flt.get("from") or {}, flt.get("to") or {}
                if ep_f.get("at") is None or ep_t.get("at") is None:
                    continue
                p_f, p_t = flight_end_at(flt, "from"), flight_end_at(flt, "to")
                n_f = flight_end_normal(flt, "from") or (0.0, 0.0)
                n_t = flight_end_normal(flt, "to") or (0.0, 0.0)
                dx, dy = p_t[0] - p_f[0], p_t[1] - p_f[1]
                L = math.hypot(dx, dy)
                dir_u = (dx / L, dy / L) if L > 1e-9 else (1.0, 0.0)
                side_n = (-dir_u[1], dir_u[0])
                fw_u = flt["flight_w_u"]
                fw_m = fw_u * UNIT_M
                lf_u = flt.get("landing_from_u", 0) or 0
                lt_u = flt.get("landing_to_u", 0) or 0
                lf_m, lt_m = lf_u * UNIT_M, lt_u * UNIT_M
                risers, riser_u, tread_u = flt["risers"], flt["riser_u"], flt["tread_u"]
                el_f = stoi[ep_f["level"]]["elevation_m"] if ep_f.get("level") in stoi else 0.0
                el_t = stoi[ep_t["level"]]["elevation_m"] if ep_t.get("level") in stoi else 0.0
                hw = fw_m / 2
                footprint_m = [
                    [R(p_f[0] - side_n[0] * hw), R(p_f[1] - side_n[1] * hw)],
                    [R(p_t[0] - side_n[0] * hw), R(p_t[1] - side_n[1] * hw)],
                    [R(p_t[0] + side_n[0] * hw), R(p_t[1] + side_n[1] * hw)],
                    [R(p_f[0] + side_n[0] * hw), R(p_f[1] + side_n[1] * hw)],
                ]
                start_step = (p_f[0] + dir_u[0] * lf_m, p_f[1] + dir_u[1] * lf_m)
                end_step = (p_t[0] - dir_u[0] * lt_m, p_t[1] - dir_u[1] * lt_m)
                route_pts_m = [[R(p_f[0]), R(p_f[1]), R(el_f)]]
                if lf_m > 1e-4:
                    route_pts_m.append([R(start_step[0]), R(start_step[1]), R(el_f)])
                if lt_m > 1e-4:
                    route_pts_m.append([R(end_step[0]), R(end_step[1]), R(el_t)])
                route_pts_m.append([R(p_t[0]), R(p_t[1]), R(el_t)])
                flights_out.append({
                    "id": flt["id"],
                    "risers": risers,
                    "riser_u": riser_u,
                    "tread_u": tread_u,
                    "flight_w_u": fw_u,
                    "flight_w_m": R(fw_m),
                    "landing_from_u": lf_u,
                    "landing_to_u": lt_u,
                    "landing_from_m": R(lf_m),
                    "landing_to_m": R(lt_m),
                    "rise_u": round(risers * riser_u, 2),
                    "run_u": round(max(risers - 1, 0) * tread_u + lf_u + lt_u, 2),
                    "dir": [round(dir_u[0], 6), round(dir_u[1], 6)],
                    "yaw_deg": round(math.degrees(math.atan2(dir_u[1], dir_u[0])), 3),
                    "rail_h_m": flt.get("rail_h_m", 1.1),
                    "footprint_m": footprint_m,
                    "route_pts_m": route_pts_m,
                    "from": {
                        "level": ep_f.get("level"),
                        "space": ep_f.get("space"),
                        "at_m": [R(p_f[0]), R(p_f[1])],
                        "elevation_m": el_f,
                        "elevation_u": U(el_f),
                        "normal": [round(n_f[0], 6), round(n_f[1], 6)],
                    },
                    "to": {
                        "level": ep_t.get("level"),
                        "space": ep_t.get("space"),
                        "at_m": [R(p_t[0]), R(p_t[1])],
                        "elevation_m": el_t,
                        "elevation_u": U(el_t),
                        "normal": [round(n_t[0], 6), round(n_t[1], 6)],
                    },
                })
            item["stair"] = {
                "style": "open_single",
                "flights": flights_out,
                "convention": "敞开单跑斜梯。每跑从 from.at_m（标高 from.elevation_m）沿 dir 上到 to.at_m（标高 to.elevation_m），两端可带起终小平台 landing_from / landing_to，两侧设栏杆 rail_h_m。flight_w、tread、landing 为 Hammer 单位",
            }
        elif st:
            n = st["risers_per_storey"]
            item["stair"] = {**st, "flights_per_storey": 2, "risers_per_flight": n // 2, "storey_rise_u": round(n * st["riser_u"], 2),
                             "convention": "双跑。楼层平台在 start_end 端，第一跑从楼层平台出发、靠 first_flight_side 一侧沿 run_axis 向另一端上到中间平台，"
                                           "第二跑靠另一侧折返回到上一层平台。flight_w、gap、tread、landing 为 Hammer 单位"}
        cores.append(item)
    all_openings = m["openings"] + [o for t in m.get("tiers", []) for o in t["openings"]]
    stats = {
        "facade_openings": len(all_openings),
        "interior_spaces": sum(1 for fl in m["floors"].values() for s in fl["spaces"] if not s.get("core")),
        "closed_doors": sum(len(fl["closed_doors"]) for fl in m["floors"].values()),
        "doors": sum(len(fl["doors"]) for fl in m["floors"].values()),
        "stairs_full": sum(1 for c in spec.get("cores", []) if c["depth"] == "full"),
        "stairs_visible": sum(1 for c in spec.get("cores", []) if c["depth"] == "visible"),
        "objects": len(spec.get("objects", [])),
        "fixtures": len(spec.get("fixtures", [])),
        "floors_with_interior": sorted(lv for lv, fl in m["floors"].items() if not fl.get("core_only")),
        "floors_stair_only": sorted(lv for lv, fl in m["floors"].items() if fl.get("core_only")),
        "openings_access": {k: sum(1 for o in all_openings if o.get("access") == k) for k in ("walk", "view", "none")},
        "brushside_estimate": m.get("estimate"),
    }
    return {
        "schema": "detail.structure/1.0",
        "id": spec["id"], "name": spec["name"], "outline": spec["outline"],
        "extends": spec.get("extends"),
        "units": {"length": "米；带 _u 后缀的字段是 Hammer 单位", "unit_cm": dec["unit_cm"]},
        "frame": {**spec["frame"], "note": "局部坐标 (u, v)，米。世界坐标 = origin + u·û + v·v̂；û 的方向角 u_angle_deg 自正东逆时针，v̂ 为 û 逆时针转 90°"},
        "module": spec["module"],
        "storeys": spec["storeys"], "storeys_src": resolve_src(spec, spec.get("storeys_src")), "slab_m": spec.get("slab_m"),
        "shell": shell, "cores": cores, "floors": floors,
        "grade": spec.get("grade", "可进入"),
        "frames": spec.get("frames", {}),
        "objects": [{**{k: v for k, v in o.items() if k != "at_main"}, "at_m": [R(x) for x in at_of(o)], "src": resolve_src(spec, o.get("src"))}
                    for o in spec.get("objects", [])],
        "fixtures": [{**{k: v for k, v in o.items() if k != "at_main"}, "at_m": [R(x) for x in at_of(o)], "size_u": [U(x) for x in o["size_m"]],
                      "src": resolve_src(spec, o.get("src"))} for o in spec.get("fixtures", [])],
        "atmosphere": spec.get("atmosphere", []),
        "interiors": spec.get("interiors", []),
        **({"ident": spec["ident"]} if "ident" in spec else {}),
        **({"ident_why": spec["ident_why"]} if "ident_why" in spec else {}),
        "stats": stats,
        "route": spec.get("route"), "plan_refs": spec.get("plan_refs", []),
        "plan_deviations": spec.get("plan_deviations", []), "questions": spec.get("questions", []),
    }


def page_sources(exp):
    """The source index entries referenced anywhere in the exported data, for the page's links."""
    srcs = sources()
    used = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "refs" and isinstance(v, list):
                    used.update(x for x in v if isinstance(x, str))
                else:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(exp)
    return {k: {"grade": v["grade"], "url": v.get("url", ""), "path": rel(root() / "sources" / v["path"]), "note": v.get("note", "")}
            for k, v in srcs.items() if k in used}


def write_page(spec, m, res, exp, out_html):
    outlines = [m["bld"].geom, *(t["bld"].geom for t in m["tiers"] if t["bld"] is not None)]
    minx, miny, maxx, maxy = unary_union(outlines).bounds
    sat = imagery.data_url(minx - 6, miny - 6, maxx + 6, maxy + 6, px_per_m=8.0, bright=1.7)
    sub = page_sources(exp)
    tpl = (KIT / "assets" / "review-pages" / "structure.html").read_text(encoding="utf-8")
    page = (tpl.replace("__TITLE__", html.escape(spec.get("title") or spec["name"]))
            .replace("__ROOT__", json.dumps(root_rel(out_html)))
            .replace("__DATA__", json.dumps(exp, ensure_ascii=False))
            .replace("__CHECKS__", json.dumps({"passed": sum(r["pass"] for r in res), "results": res}, ensure_ascii=False))
            .replace("__SAT__", json.dumps(sat))
            .replace("__SOURCES__", json.dumps(sub, ensure_ascii=False)))
    out_html.write_text(page, encoding="utf-8")


def root_rel(out_html):
    """Relative path from a generated page back to the project root (pages link to sources/)."""
    depth = len(Path(out_html).resolve().parent.relative_to(root()).parts)
    return "../" * depth


def run(p: Path) -> int:
    import project
    project.USED.clear()
    spec = load_spec(p)
    dec = decisions()
    m = build(spec)
    opening_access(m)
    res = check(spec, m, dec, sources(), plan_level(spec["level"]))
    # the face estimate is checked against the budget for the whole level (spec.py), not per building
    m["estimate"] = brushside_estimate(spec, m, dec)
    if spec.get("route"):
        route_points(spec, m)
    exp = export(spec, m, dec)
    stem = str(p.with_suffix(""))
    Path(stem + ".build.json").write_text(json.dumps(exp, ensure_ascii=False, indent=1), encoding="utf-8")
    write_page(spec, m, res, exp, Path(stem + ".html"))
    failed = [r for r in res if not r["pass"]]
    rep = {"spec": p.name, "passed": len(res) - len(failed), "failed": len(failed), **decisions_stamp(), "results": res}
    p.with_suffix(".check.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in res:
        if not r["pass"] or "-v" in sys.argv:
            print(("PASS " if r["pass"] else "FAIL ") + f"[{r['group']}] {r['check']}" + (f" | {r['detail']}" if r["detail"] else ""))
    print(f"{p.name}: {rep['passed']}/{len(res)} passed")
    return len(failed)


if __name__ == "__main__":
    sys.exit(1 if sum(run(Path(a)) for a in sys.argv[1:] if not a.startswith("-")) else 0)





