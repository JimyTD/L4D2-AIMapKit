"""kit detail layout: put a level's structures and open areas into one map (references/format/level.md).

Reads design/detail/L<n>/layout.json and checks:
  - compression decision is written down (used or not, with reasons and references);
  - every placed building has its file, sits at its real position unless compression moves it,
    and footprints do not overlap;
  - the whole piece fits the map's coordinate range with the margin from standards/decisions.json;
  - every building entrance lands on the ground outside it: outside ground elevation + steps
    = the building's 1F floor elevation, and each step is no higher than step_max.
Writes layout.check.json and layout.build.json (Hammer placement of every instance).

"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from shapely.geometry import Point, Polygon
from shapely.affinity import translate
from shapely.ops import unary_union

from area import gpoly
from geo import load
from project import COORD_MAX_U, decisions, decisions_stamp, root, sources
from structure import layout_shift, level_frame, m2u


def entrance_points(b, shift=(0, 0)):
    """Level-world position of each shell entrance (after the layout shift), and a point 1.2 m outside it."""
    fr = level_frame(b, shift=shift)
    out = []
    for part in [b["shell"], *b["shell"].get("tiers", [])]:
        edges = part.get("edges", [])
        if not edges:
            continue
        poly = Polygon([s["from_m"] for s in edges], part.get("holes_m"))
        for e in part.get("entrances", []):
            if not e.get("door") and e.get("state") in ("locked", "blocked"):
                continue
            ed = edges[e["edge"]]
            (x0, y0), (x1, y1) = ed["from_m"], ed["to_m"]
            L = ed["len_m"]
            d = ((x1 - x0) / L, (y1 - y0) / L)
            p = (x0 + d[0] * e["s"], y0 + d[1] * e["s"])
            # ring is clockwise in local frame: outward normal is to the left of travel
            n = (-d[1], d[0])
            q = (p[0] + n[0] * 1.2, p[1] + n[1] * 1.2)
            if poly.contains(Point(q)):
                q = (p[0] - n[0] * 1.2, p[1] - n[1] * 1.2)
            out.append((e, fr.xy(*p), fr.xy(*q)))
    return out


def check(spec, dec, srcs):
    res = []

    def ok(group, name, passed, detail=""):
        res.append({"group": group, "check": name, "pass": bool(passed), "detail": detail})

    ori = spec.get("orientation", {})
    ok("朝向", "写明整关是否旋转", isinstance(ori.get("rotate_deg"), (int, float)))
    ok("朝向", "写明理由（斜放的楼会多出 bevel 面，要说明为什么接受或怎么转）", bool(ori.get("why")))
    comp = spec.get("compression", {})
    ok("压缩", "写明是否压缩", isinstance(comp.get("used"), bool))
    ok("压缩", "写明理由", bool(comp.get("why")))
    ok("压缩", "写明参考", bool(comp.get("refs")))
    for r in comp.get("refs", []):
        if r.startswith("S"):
            ok("压缩", f"参考 {r} 存在", r in srcs)
        else:
            ok("压缩", f"参考文件 {r.split('#')[0]} 存在", (root() / r.split("#")[0]).exists())
    if comp.get("used"):
        ok("压缩", "用了压缩时给出刚性块和平移（由 kit detail compress 核验）", bool(comp.get("file")) and (root() / comp["file"]).exists())

    world = load()
    bmap = world.by_id()
    sites = {}
    for s in spec["areas"]:
        p = root() / s["file"]
        ok("开放区", f"{s['id']} 文件存在", p.exists())
        bj = p.with_suffix("").with_suffix(".build.json")
        ok("开放区", f"{s['id']} 有搭建数据", bj.exists())
        if bj.exists():
            sites[s["id"]] = json.loads(bj.read_text(encoding="utf-8"))
    from groundz import z
    ground = []
    for sid, sd in sites.items():
        for g in sd["ground"]:
            ground.append((sid, g, unary_union([gpoly(p) for p in g["polys"]])))

    placed, slices, all_geoms, ents = [], [], [], []
    for b in spec["structures"]:
        p = root() / b["file"]
        bj = p.with_suffix("").with_suffix(".build.json")
        ok("结构体", f"{b['id']} 搭建数据存在", bj.exists())
        if not bj.exists():
            continue
        data = json.loads(bj.read_text(encoding="utf-8"))
        shift = b.get("shift_m", [0, 0])
        ok("结构体", f"{b['id']} 不压缩时位置就是真实位置", comp.get("used") or shift == [0, 0], str(shift))
        sxy = layout_shift(b)
        geom = bmap[data["outline"]].geom
        if sxy != (0, 0):
            geom = translate(geom, *sxy)
        z0 = b["z0_m"]
        stoi = {s["level"]: s for s in data.get("storeys", [])}

        def z_range(levels):
            sts = [stoi[lv] for lv in levels if lv in stoi]
            if not sts:
                return (z0, z0)
            return (z0 + min(s["elevation_m"] for s in sts), z0 + max(s["elevation_m"] + s["height_m"] for s in sts))

        tiers = data.get("shell", {}).get("tiers", [])
        if tiers:
            tier_lvs = {lv for t in tiers for lv in t.get("levels", [])}
            main_lvs = [lv for lv in stoi if lv not in tier_lvs]
            if main_lvs:
                zlo, zhi = z_range(main_lvs)
                slices.append((b["id"], b["id"], geom, zlo, zhi))
                all_geoms.append(geom)
            for t in tiers:
                tgeom = bmap[t["outline"]].geom
                if sxy != (0, 0):
                    tgeom = translate(tgeom, *sxy)
                tzlo, tzhi = z_range(t.get("levels", []))
                slices.append((b["id"], f"{b['id']}({t['id']})", tgeom, tzlo, tzhi))
                all_geoms.append(tgeom)
        else:
            zlo, zhi = z_range(list(stoi))
            slices.append((b["id"], b["id"], geom, zlo, zhi))
            all_geoms.append(geom)
        placed.append((b, data))

    def ground_at(pt, floor_z, self_bid):
        pt_obj = Point(pt)
        all_hits = [(z(zone, *pt), f"{sid}/{zone['id']}") for sid, zone, g in ground if g.buffer(0.05).contains(pt_obj)]
        low_hits = [h for h in all_hits if h[0] <= floor_z + 0.05]
        if low_hits:
            return max(low_hits)
        roof_hits = [(zhi, f"{lbl} 顶面") for bid, lbl, sg, _, zhi in slices
                     if bid != self_bid and zhi <= floor_z + 0.05 and sg.buffer(0.05).contains(pt_obj)]
        if roof_hits:
            return max(roof_hits)
        if all_hits:
            return max(all_hits)
        return (spec["default_ground_m"], "未设计区域（default_ground_m）")

    for b, data in placed:
        sxy = layout_shift(b)
        z0 = b["z0_m"]
        stoi = {s["level"]: s for s in data.get("storeys", [])}
        for e, door, outside in entrance_points(data, sxy):
            lv = e.get("level", 1)
            floor_z = z0 + stoi.get(lv, {}).get("elevation_m", 0.0)
            ge, gname = ground_at(outside, floor_z, b["id"])
            steps = e.get("steps", {"count": 0, "riser_m": 0})
            top = ge + steps["count"] * steps["riser_m"]
            ok("标高", f"{b['id']} 出入口 {e['id']}：门外地面 {ge:.2f} m（{gname}）+ {steps['count']} 级 × {steps['riser_m']} m = {lv}F {floor_z:.2f} m",
               abs(top - floor_z) <= 0.01, f"差 {top - floor_z:+.2f} m")
            ents.append({"building": b["id"], "entrance": e["id"], "at_m": [round(door[0], 2), round(door[1], 2)],
                         "ground_m": ge, "ground_from": gname, "steps": steps, "floor_m": round(floor_z, 3), "ok": abs(top - floor_z) <= 0.01})
            if steps["count"]:
                ok("标高", f"{b['id']} 出入口 {e['id']} 台阶高 ≤ {dec['step_max']} 单位", m2u(steps["riser_m"]) <= dec["step_max"], f"{m2u(steps['riser_m']):.1f} 单位")
    for i, (bid_a, lbl_a, ga, zlo_a, zhi_a) in enumerate(slices):
        for bid_c, lbl_c, gc, zlo_c, zhi_c in slices[i + 1:]:
            if bid_a == bid_c:
                continue
            if not (zhi_a <= zlo_c + 0.02 or zhi_c <= zlo_a + 0.02):
                ok("总图", f"{lbl_a} 与 {lbl_c} 不重叠", ga.intersection(gc).area < 0.5)

    allg = unary_union(all_geoms + [Polygon(sd["area"]) for sd in sites.values()])
    ox, oy = spec["origin_m"]
    x0, y0, x1, y1 = allg.bounds
    lim = COORD_MAX_U - dec["map_margin_u"]
    ext = max(abs(m2u(x0 - ox)), abs(m2u(x1 - ox)), abs(m2u(y0 - oy)), abs(m2u(y1 - oy)))
    ok("总图", f"整片在地图范围内（±{lim} 单位）", ext <= lim, f"最远 {ext:.0f} 单位")
    lvl = spec.get("level_extent_m")
    if lvl:
        far = max(abs(m2u(x - ox)) for x in (lvl[0], lvl[2]))
        far = max(far, max(abs(m2u(y - oy)) for y in (lvl[1], lvl[3])))
        ok("总图", f"整关路线范围在地图范围内（±{lim} 单位）", far <= lim, f"最远 {far:.0f} 单位")
    return res, placed, ents


def export(spec, placed, ents):
    ox, oy = spec["origin_m"]
    from groundz import sloped
    import project

    def site_has_slopes(site):
        build = (project.root() / site["file"]).with_suffix(".build.json")
        return build.is_file() and any(sloped(zone) for zone in project.rd(build).get("ground", []))

    ground_note = ("地面标高按 ground 分区求值。" if any(site_has_slopes(site) for site in spec["areas"])
                   else "地面标高直接用 elev_m。")
    insts = []
    for b, data in placed:
        fx, fy = data["frame"]["origin"]
        sx, sy = b.get("shift_m", [0, 0])
        insts.append({
            "id": b["id"], "file": b["file"], "build": str(Path(b["file"]).with_suffix("").with_suffix(".build.json")).replace("\\", "/"),
            "grade": data.get("grade", "可进入"),
            "origin_hammer": [round(m2u(fx + sx - ox), 1), round(m2u(fy + sy - oy), 1), round(m2u(b["z0_m"]), 1)],
            "angles_hammer": [0, round(data["frame"]["u_angle_deg"] % 360, 3), 0],
            "z0_m": b["z0_m"],
            **({"shift_m": [sx, sy]} if (abs(sx) > 1e-6 or abs(sy) > 1e-6) else {}),
        })
    return {
        "schema": "detail.layout/1.0",
        "level": spec["level"],
        "convention": "Hammer x = (东 米 - origin_m.x) / 0.0254；Hammer y = (北 米 - origin_m.y) / 0.0254；z = 标高 米 / 0.0254。"
                      "结构体模块（func_instance）的原点放在 origin_hammer，yaw = angles_hammer[1]，模块内 +X 是结构体 u 轴、+Y 是 v 轴、z=0 是 1F 楼面。"
                      "开放区文件的坐标是世界米，按同一公式换算，" + ground_note,
        "origin_m": spec["origin_m"], "origin_why": spec.get("origin_why", ""), "default_ground_m": spec["default_ground_m"],
        "compression": spec["compression"],
        **({"environment": spec["environment"]} if "environment" in spec else {}),
        "instances": insts,
        "entrances": ents,
        "areas": spec["areas"],
    }


def run(p: Path) -> int:
    import project
    project.USED.clear()
    spec = json.loads(p.read_text(encoding="utf-8"))
    res, placed, ents = check(spec, decisions(), sources())
    out = export(spec, placed, ents)
    p.with_suffix("").with_suffix(".build.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    failed = [r for r in res if not r["pass"]]
    p.with_suffix("").with_suffix(".check.json").write_text(json.dumps({"spec": p.name, "passed": len(res) - len(failed), "failed": len(failed), **decisions_stamp(), "results": res},
                                                         ensure_ascii=False, indent=1), encoding="utf-8")
    for r in res:
        if not r["pass"] or "-v" in sys.argv:
            print(("PASS " if r["pass"] else "FAIL ") + f"[{r['group']}] {r['check']}" + (f" | {r['detail']}" if r["detail"] else ""))
    print(f"{p.name}: {len(res) - len(failed)}/{len(res)} passed")
    return len(failed)


if __name__ == "__main__":
    sys.exit(1 if sum(run(Path(a)) for a in sys.argv[1:] if not a.startswith("-")) else 0)

