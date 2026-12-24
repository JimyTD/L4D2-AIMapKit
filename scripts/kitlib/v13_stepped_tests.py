"""v13: shared structure extension pruning and stepped/terrace buildings (shell.tiers, z-interval overlap,
multi-floor entrance elevation, under_area/over_area). Uses temporary copies of the selftest sample."""

from __future__ import annotations

import json
import shutil

from selftest import L, edit, fresh, kit, with_items

FENCE_FIVE = {"挡什么": "2 m 围栏", "玩家翻越": "不能", "感染者翻越": "不能", "视线": "能看穿", "理由": "平台边缘"}
FENCE_CROSS = {"survivor": False, "infected": False, "sight": "through", "method": "fence"}


def _rect_facades(w, h, levels):
    lens = [h, w, h, w]
    sides = ["west", "north", "east", "south"]
    return [{"edge": i, "side": sides[i], "len_m": lens[i],
             "runs": [{"s": [0, lens[i]], "unit": "blank", "count": 1, "levels": list(levels)}], "src": "@made"}
            for i in range(4)]


def _test_extension_pruning() -> int:
    bad = 0
    tmp, proj = fresh()
    try:
        def add_extra_door(d):
            f1 = next(f for f in d["floors"] if f["level"] == 1)
            f1["spaces"].append({"id": "r_extra", "kind": "room", "rects": [[15, 0.3, 29.7, 4.5]], "use": "x", "src": "@made"})
            f1["doors"].append({"id": "d_re", "between": ["h1", "r_extra"], "at": [15.0, 2.4], "axis": "v",
                                "width": 1.2, "height": 2.4, "state": "open", "kind": "door", "src": "@made"})
            f1["doors"].append({"id": "d_east_out", "between": ["r_extra", "outside"], "at": [30.0, 2.4], "axis": "v",
                                "width": 1.4, "height": 2.4, "state": "open", "kind": "door", "src": "@made"})
            d["shell"]["entrances"].append({"id": "east_out", "edge": 1, "level": 1, "s": 2.4, "w_m": 1.4, "h_m": 2.4,
                                            "steps": {"count": 3, "riser_m": 0.15}, "door": "d_east_out", "to": "yard", "src": "@made"})
            d["shell"]["facades"][1]["runs"] = [{"s": [0, 12], "unit": "blank", "count": 1, "levels": [1, 2]}]
            d["interiors"].append(with_items([{"id": "i_re", "space": [1, "r_extra"], "is": "门房", "now": "空置", "must": "",
                                               "src": "@made"}])[0])
            d["interiors"][-1]["items"][0]["expect"] = 31
            d["atmosphere"].append({"id": "at_re", "scope": [[1, "r_extra"]], "text": "门房", "src": "@made"})
            d["route"]["must_reach"].append([1, "r_extra"])

        edit(proj, f"{L}/structures/A.json", add_extra_door)
        edit(proj, "design/plan/campaign.json", lambda d: d.update({
            "levels": 2,
            "curve": d["curve"] + [{"level": 2, "tension": 3, "line": "L2"}],
        }))
        l2_plan = json.loads((proj / "design/plan/levels/L1.json").read_text(encoding="utf-8"))
        l2_plan["id"] = 2
        (proj / "design/plan/levels/L2.json").write_text(json.dumps(l2_plan, ensure_ascii=False), encoding="utf-8")

        l2 = proj / "design/detail/L02"
        (l2 / "structures").mkdir(parents=True)
        (l2 / "areas").mkdir(parents=True)
        shutil.copy(proj / L / "events.json", l2 / "events.json")
        shutil.copy(proj / L / "areas/yard.json", l2 / "areas/yard.json")
        edit(proj, "design/detail/L02/areas/yard.json", lambda d: d.update({"level": 2}))
        shutil.copy(proj / L / "layout.json", l2 / "layout.json")
        edit(proj, "design/detail/L02/layout.json", lambda d: d.update({
            "level": 2,
            "areas": [{"id": "yard", "file": "design/detail/L02/areas/yard.json"}],
            "structures": [{"id": "A", "file": "design/detail/L02/structures/A.json", "z0_m": 0.45}],
        }))

        a_src = json.loads((proj / f"{L}/structures/A.json").read_text(encoding="utf-8"))
        ext = {
            "extends": f"{L}/structures/A.json",
            "level": 2,
            "remove": ["r_extra", "d_re", "d_east_out", "i_re", "at_re"],
            "objects": a_src["objects"],
            "route": {"path": a_src["route"]["path"],
                      "must_reach": [], "must_not_reach": []},
            "plan_refs": a_src["plan_refs"],
            "plan_deviations": [],
            "questions": [],
        }
        (l2 / "structures/A.json").write_text(json.dumps(ext, ensure_ascii=False), encoding="utf-8")

        kit(proj, "plan", "build")
        code1, out1 = kit(proj, "detail", "structure", "design/detail/L02/structures/A.json")
        code2, out2 = kit(proj, "detail", "area", "design/detail/L02/areas/yard.json")
        code3, out3 = kit(proj, "detail", "layout", "design/detail/L02/layout.json")
        code4, out4 = kit(proj, "spec", "2")
        lb = json.loads((l2 / "layout.build.json").read_text(encoding="utf-8")) if (l2 / "layout.build.json").exists() else {}
        ent_ids = {e["entrance"] for e in lb.get("entrances", [])}
        ok = (code1 == 0 and code2 == 0 and code3 == 0 and code4 == 0
              and "east_out" not in ent_ids and "west" in ent_ids)
        print(("OK   " if ok else "FAIL ") + "v13 正样本1：扩展裁剪关闭非本关外门并排除 layout.entrances"
              + ("" if ok else f"\n{out1[-300:]}\n{out2[-300:]}\n{out3[-300:]}\n{out4[-300:]}\nents={ent_ids}"))
        bad += 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad


def _setup_stepped_project(proj):
    edit(proj, "design/plan/rooms.json", lambda d: d["R0"].update({"room": [10, 2], "exit": [10, 3.1]}))
    code, out = kit(proj, "plan", "build")
    assert code == 0, out
    edit(proj, "sources/geodata/world.json", lambda w: w.update({"buildings": [
        {"id": "A_base", "name": "A 基座", "levels": 1, "poly": [[0, 0], [30, 0], [30, 20], [0, 20], [0, 0]]},
        {"id": "A", "name": "A 主体", "levels": 2, "poly": [[0, 0], [20, 0], [20, 12], [0, 12], [0, 0]]},
        {"id": "G_gate", "name": "门楼", "levels": 1, "poly": [[24, 6], [29, 6], [29, 14], [24, 14], [24, 6]]},
    ]}))

    a_doc = {
        "title": "退台楼 A", "id": "A", "level": 1, "name": "退台楼 A", "outline": "A", "grade": "可进入",
        "frame": {"origin": [0, 0], "u_angle_deg": 0, "corner": "西南角"},
        "module": {"type": "func_instance", "origin": "frame.origin", "z0": "1F 楼面", "x_axis": "u", "y_axis": "v"},
        "storeys": [{"level": 1, "elevation_m": 0.0, "height_m": 4.5},
                    {"level": 2, "elevation_m": 4.5, "height_m": 4.5}],
        "storeys_src": "@oral", "slab_m": 0.15,
        "src_defs": {"oral": {"grade": "确认", "refs": ["S0001"]}, "made": {"grade": "改动", "why": "自测退台样例"}},
        "shell": {
            "wall_m": 0.24, "parapet_m": 1.1,
            "units": {"win": {"type": "window", "w_m": 1.5, "h_m": 1.5, "sill_m": 0.9}},
            "facades": _rect_facades(20, 12, [2]),
            "roof_boxes": [],
            "entrances": [{"id": "e_2f", "edge": 2, "level": 2, "s": 6.0, "w_m": 1.6, "h_m": 2.8,
                           "steps": {"count": 0, "riser_m": 0.0}, "door": "d_2f", "to": "terrace", "src": "@made"}],
            "tiers": [{
                "id": "base_1f", "outline": "A_base", "levels": [1], "parapet_m": 1.1,
                "facades": _rect_facades(30, 20, [1]),
                "entrances": [{"id": "e_1f", "edge": 0, "level": 1, "s": 10.0, "w_m": 1.6, "h_m": 2.4,
                               "steps": {"count": 0, "riser_m": 0.0}, "state": "locked", "src": "@made"}],
                "roof_boxes": [],
            }],
        },
        "cores": [{
            "id": "st", "kind": "stair", "depth": "full", "levels": [1, 2], "rect": [0.3, 0.3, 6.5, 3.0],
            "stair": {"run_axis": "u", "start_end": "min", "first_flight_side": "min", "flight_w_u": 48, "gap_u": 10,
                      "riser_u": 7.4, "risers_per_storey": 24, "tread_u": 11, "landing_u": 61,
                      "floor_landing_u": 61, "mid_landing_u": 62},
            "doors": [
                {"id": "d_st1", "level": 1, "to": "h1", "at": [1.0, 3.1], "axis": "u", "width": 1.6, "height": 2.8, "state": "open", "kind": "door"},
                {"id": "d_st2", "level": 2, "to": "c2", "at": [1.0, 3.1], "axis": "u", "width": 1.6, "height": 2.8, "state": "open", "kind": "door"},
            ],
            "src": "@made",
        }],
        "floors": [
            {"level": 1, "walls": {"interior_m": 0.2},
             "spaces": [{"id": "h1", "kind": "hall", "rects": [[0.3, 3.2, 29.7, 19.7]], "use": "1F 大厅", "src": "@made"}],
             "doors": [], "closed_doors": []},
            {"level": 2, "walls": {"interior_m": 0.2},
             "spaces": [
                 {"id": "r_start", "kind": "room", "rects": [[7.0, 0.3, 13.0, 3.0]], "use": "2F 起点房", "src": "@made"},
                 {"id": "c2", "kind": "corridor", "rects": [[0.3, 3.2, 19.7, 11.7]], "use": "2F 走廊", "src": "@made"},
             ],
             "doors": [
                 {"id": "d_s2", "between": ["r_start", "c2"], "at": [10.0, 3.1], "axis": "u", "width": 1.6, "height": 2.8, "state": "open", "kind": "door", "src": "@made"},
                 {"id": "d_2f", "between": ["c2", "outside"], "at": [20.0, 6.0], "axis": "v", "width": 1.6, "height": 2.8, "state": "open", "kind": "door", "src": "@made"},
             ],
             "closed_doors": []},
        ],
        "objects": [
            {"id": "o_gun", "kind": "item_spawn", "level": 2, "in": "r_start", "at": [9.0, 2.0], "size_m": [1, 0.5, 0.8],
             "blocks": False, "see_through": True, "vault": False,
             "items": [{"entity": "weapon_rifle_spawn", "count": 4}], "what": "起点主武器", "plan": ["item:0", "room:R0"], "src": "@made"},
            {"id": "o_med", "kind": "item_spawn", "level": 2, "in": "r_start", "at": [11.0, 2.0], "size_m": [1, 0.5, 0.8],
             "blocks": False, "see_through": True, "vault": False,
             "items": [{"entity": "weapon_first_aid_kit_spawn", "count": 4}], "what": "起点医疗包", "plan": ["item:0", "room:R0"], "src": "@made"},
            {"id": "o_btn_a", "kind": "button", "level": 2, "in": "c2", "at": [12.0, 6.0], "size_m": [0.5, 0.5, 1.0],
             "blocks": False, "see_through": True, "vault": False,
             "what": "机关", "fires": ["ev_yard"], "plan": ["play:1"], "src": "@made"},
        ],
        "fixtures": [],
        "atmosphere": [{"id": "at_all", "scope": ["shell", [1, "st"], [2, "st"], [1, "h1"], [2, "r_start"], [2, "c2"]], "text": "退台建筑", "src": "@made"}],
        "interiors": with_items([
            {"id": "i_st", "space": ["core", "st"], "is": "楼梯间", "now": "可通行", "must": "", "src": "@made"},
            {"id": "i_h1", "space": [1, "h1"], "is": "一楼门厅", "now": "空旷", "must": "", "src": "@made"},
            {"id": "i_r0", "space": [2, "r_start"], "is": "起点安全屋", "now": "有补给", "must": "", "src": "@made"},
            {"id": "i_c2", "space": [2, "c2"], "is": "二层走廊", "now": "通向平台", "must": "", "src": "@made"},
        ]),
        "route": {"path": [[2, "r_start"], [2, "c2"], ["core", "st"], [1, "h1"], ["core", "st"], [2, "c2"], "outside"],
                  "must_reach": [], "must_not_reach": []},
        "plan_refs": [{"ref": "room:R0", "at": "o_med"}, {"ref": "section:A", "at": "c2"},
                      {"ref": "item:0", "at": "o_med"}, {"ref": "play:1", "at": "o_btn_a"}],
        "plan_deviations": [], "questions": [],
        "ident": [], "ident_why": "自测样例：虚构",
    }
    (proj / L / "structures/A.json").write_text(json.dumps(a_doc, ensure_ascii=False), encoding="utf-8")

    g_doc = {
        "title": "门楼 G", "id": "G", "level": 1, "name": "门楼 G", "outline": "G_gate", "grade": "外立面",
        "frame": {"origin": [24, 6], "u_angle_deg": 0, "corner": "西南角"},
        "module": {"type": "func_instance", "origin": "frame.origin", "z0": "1F 楼面", "x_axis": "u", "y_axis": "v"},
        "storeys": [{"level": 1, "elevation_m": 0.0, "height_m": 4.0}],
        "storeys_src": "@made",
        "slab_m": 0.15,
        "src_defs": {"made": {"grade": "改动", "why": "门楼叠合样例"}},
        "shell": {
            "wall_m": 0.24, "parapet_m": 1.0, "units": {},
            "facades": _rect_facades(5, 8, [1]),
            "roof_boxes": [],
            "entrances": [{"id": "g_lock", "edge": 0, "level": 1, "s": 4.0, "w_m": 1.4, "h_m": 2.4, "state": "locked", "src": "@made"}],
        },
        "ident": [], "ident_why": "自测样例：虚构",
    }
    (proj / L / "structures/G.json").write_text(json.dumps(g_doc, ensure_ascii=False), encoding="utf-8")

    terrace = {
        "id": "yard", "level": 1, "title": "2F 平台开放区",
        "area": [[20, 0], [50, 0], [50, 20], [20, 20], [20, 0]],
        "src_defs": {"made": {"grade": "改动", "why": "2F 平台开放区样例"}},
        "structures": [
            {"outline": "A_base", "name": "A 基座", "grade": "可进入", "file": f"{L}/structures/A.json", "under_area": True, "src": "@made"},
            {"outline": "A", "name": "A 主体", "grade": "可进入", "file": f"{L}/structures/A.json", "src": "@made"},
            {"outline": "G_gate", "name": "门楼 G", "grade": "外立面", "file": f"{L}/structures/G.json", "src": "@made"},
        ],
        "ground": [{"id": "G1", "surface": "road", "material": "concrete/road_asphalt", "elev_m": 5.1,
                    "polys": [[[20, 0], [50, 0], [50, 20], [20, 20], [20, 0]]], "src": "@made"}],
        "fixtures": [],
        "atmosphere": [{"id": "at_y", "scope": ["area"], "text": "2F 露天平台", "src": "@made"}],
        "blockers": [],
        "passages": [],
        "visible_extent": [[-20, -30], [90, -30], [90, 70], [-20, 70]],
        "vista_sectors": [],
        "scenery": [
            {"id": "plat_trees", "type": "tree_line", "tier": "near", "line": [[20, -12], [50, -12]], "width_m": 6,
             "size_m": [30, 6, 8], "count": 8, "spacing_m": 3.5, "material": "nature/blendgrassdirt001a",
             "color": "树绿", "boundary_kind": "tree_line", "src": "@made"},
            {"id": "plat_shed", "type": "building_row", "tier": "near", "line": [[20, 40], [50, 40]], "width_m": 10,
             "size_m": [30, 10, 6], "material": "concrete/office_wall", "color": "灰",
             "boundary_kind": "building_row", "src": "@made"},
        ],
        "views": [{"id": "v_plat", "at": [30, 4], "yaw_deg": 90, "fov_deg": 80,
                   "sees": ["scenery:plat_trees", "scenery:plat_shed", "ground:G1"]}],
        "boundary": [
            {"id": "b1", "kind": "barrier", "boundary_kind": "tree_line", "from": [20, 0], "to": [50, 0], "h_m": 1.9, "view": "南侧栏杆",
             "five": {**FENCE_FIVE, "感染者翻越": "能"}, "cross": {**FENCE_CROSS, "infected": "ai"}, "src": "@made"},
            {"id": "b2", "kind": "exit", "boundary_kind": "building_row", "from": [50, 0], "to": [50, 20], "view": "东侧出口", "beyond": [55, 10], "leads_to": "end", "src": "@made"},
            {"id": "b3", "kind": "barrier", "boundary_kind": "building_row", "from": [50, 20], "to": [20, 20], "h_m": 1.9, "view": "北侧栏杆",
             "five": {**FENCE_FIVE, "感染者翻越": "能"}, "cross": {**FENCE_CROSS, "infected": "ai"}, "src": "@made"},
            {"id": "b4", "kind": "barrier", "boundary_kind": "fence", "from": [20, 20], "to": [20, 12], "h_m": 1.9, "view": "西侧栏杆",
             "five": {**FENCE_FIVE, "感染者翻越": "能"}, "cross": {**FENCE_CROSS, "infected": "ai"}, "src": "@made"},
            {"id": "b5", "kind": "building", "from": [20, 12], "to": [20, 0], "ref": "A", "view": "A 主体东墙", "src": "@made"},
        ],
        "spawns": [{"id": "SP1", "at": [25, -5], "note": "南侧刷怪", "when": "always", "src": "@made"}],
        "objects": [
            {"id": "o_ev_molo", "kind": "item_spawn", "at": [22, 16], "size_m": [0.8, 0.8, 0.5],
             "blocks": False, "see_through": True, "vault": False,
             "items": [{"entity": "weapon_molotov_spawn", "count": 4}], "what": "平台补给", "plan": ["event:0"], "src": "@made"},
            {"id": "o_btn", "kind": "button", "at": [22, 10], "size_m": [0.5, 0.5, 1.0],
             "blocks": False, "see_through": True, "vault": False,
             "what": "触发平台事件", "fires": ["ev_yard"], "plan": [], "src": "@made"},
            {"id": "o_med_end", "kind": "item_spawn", "at": [48, 18], "size_m": [0.8, 0.8, 0.5],
             "blocks": False, "see_through": True, "vault": False,
             "items": [{"entity": "weapon_first_aid_kit_spawn", "count": 4}], "what": "终点医疗包", "plan": [], "src": "@made"},
        ],
        "links": [{"id": "Lout", "at": [20.0, 6.0], "file": f"{L}/structures/A.json", "door": "d_2f"}],
        "route": {"main": [[20.4, 6.0], [22.0, 10.0], [22.0, 16.0], [51.5, 10.0]], "alts": [],
                  "must_reach": {}, "must_not_reach": {"out": [55.0, 10.0]}},
        "plan_refs": [{"ref": "room:R1", "at": "b2"}, {"ref": "event:0", "at": "o_ev_molo"},
                      {"ref": "block:0", "at": "b1"}, {"ref": "spawn:0", "at": "SP1"}],
        "plan_deviations": [], "questions": [],
        "ident": [], "ident_why": "自测样例：虚构",
    }
    (proj / L / "areas/yard.json").write_text(json.dumps(terrace, ensure_ascii=False), encoding="utf-8")

    edit(proj, f"{L}/layout.json", lambda d: d.update({
        "default_ground_m": 0.6,
        "structures": [
            {"id": "A", "file": f"{L}/structures/A.json", "z0_m": 0.6},
            {"id": "G", "file": f"{L}/structures/G.json", "z0_m": 5.1},
        ],
    }))
    edit(proj, f"{L}/events.json", lambda d: d.update({
        "events": [{"id": "ev_yard", "name": "平台尸潮", "type": "PanicEvent", "until": "", "plan": ["event:0"],
                    "src": {"grade": "确认", "refs": ["S0001"]}}],
    }))
    edit(proj, f"{L}/grades.json", lambda d: d.update({
        "structures": [
            {"id": "A", "outline": "A", "grade": "可进入", "landmark": False, "open_floors": [1, 2], "spaces_guess": 3, "doors_guess": 2, "cores_guess": 1},
            {"id": "G", "outline": "G_gate", "grade": "外立面", "landmark": False, "open_floors": [], "spaces_guess": 0, "doors_guess": 0, "cores_guess": 0},
        ],
    }))
    kit(proj, "plan", "build")


def _check_courtyards(proj):
    from types import SimpleNamespace
    from unittest.mock import patch
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union
    import geo
    import ident
    from scenery import registry

    ld = proj / L
    def read(name):
        return json.loads((ld / name).read_text(encoding="utf-8"))

    before = read("structures/A.build.json")["shell"]
    courtyard = box(7, 5, 9, 7)
    small = box(15, 8, 16, 9)

    def add_holes(world):
        for building in world["buildings"]:
            if building["id"] in ("A", "A_base"):
                holes = [list(courtyard.exterior.coords)]
                if building["id"] == "A_base":
                    holes.append(list(small.exterior.coords))
                building["poly"] = {"shell": building["poly"], "holes": holes}

    edit(proj, "sources/geodata/world.json", add_holes)
    code, output = kit(proj, "detail", "structure", f"{L}/structures/A.json")
    shell = read("structures/A.build.json")["shell"]
    area_code, area_output = kit(proj, "detail", "area", f"{L}/areas/yard.json")
    yard = read("areas/yard.build.json")
    buildings = {b["outline"]: b for b in yard["structures"]}
    declared = {r["id"]: r["poly"] for r in registry(SimpleNamespace(areas={"yard": {"data": yard}}))}
    # An unnamed tagged outer way must not refill its relation's courtyard in the building union.
    nodes = [(0, 0), (10, 0), (10, 10), (0, 10), (4, 4), (4.5, 4), (4.5, 5), (4, 5)]
    raw = {"nodes": {str(i): [x, y, {}] for i, (x, y) in enumerate(nodes)},
           "ways": {"a": [list("01230"), {"building": "yes"}], "b": [list("45674"), {}]},
           "relations": {"c": [[["way", "a", "outer"], ["way", "b", "inner"]],
                               {"type": "multipolygon", "building": "yes"}]}}
    with patch.object(geo, "to_xy", lambda x, y: (x, y)), patch.object(geo, "geo_conf", return_value={}):
        osm = geo._load_osm(raw)
    cases = [("穿入庭院的房间触发轮廓检查", code != 0 and "FAIL [轮廓] 1F h1 在外墙内皮以内" in output),
             ("开放区带孔轮廓正常导出", area_code == 0),
             ("OSM 外环成员不填回小内院", [b.id for b in osm.buildings] == ["relation/c"]
              and osm.buildings[0].geom.equals(box(0, 0, 10, 10).difference(box(4, 4, 4.5, 5)))),
             ("无孔楼沿用单环", "holes_m" not in buildings["G_gate"] and "holes_m" not in before)]
    for oid, part, old, holes in [("A", shell, before, [courtyard]),
                                  ("A_base", shell["tiers"][0], before["tiers"][0], [courtyard, small])]:
        exterior = [e["from_m"] for e in part["edges"]]
        expected = Polygon(exterior, [p.exterior.coords for p in holes])
        solid = Polygon(exterior, part.get("holes_m"))
        cases += [(f"{oid} 楼壳与登记占地扣除每个内环", solid.equals(expected) and declared[f"structure:{oid}"].equals(expected)),
                  (f"{oid} 内部图斑与楼体仅共边", courtyard.intersection(solid).area == 0),
                  (f"{oid} 要素核验区域保留内环", unary_union([Polygon(r) for r in ident._rings(solid)]).equals(expected)),
                  (f"{oid} 外环及门窗边号稳定", all(part[k] == old[k] for k in ("edges", "openings", "entrances")))]
    for label, ok in cases:
        print(("OK   " if ok else "FAIL ") + "建筑内环：" + label)
    if area_code:
        print(area_output[-800:])
    return sum(not ok for _, ok in cases)


def run() -> int:
    bad = _test_extension_pruning()

    # Positive sample 2: stepped building + stacked gatehouse + 2F terrace open area
    tmp, proj = fresh()
    try:
        _setup_stepped_project(proj)
        steps = [
            ("structure A", ["detail", "structure", f"{L}/structures/A.json"]),
            ("structure G", ["detail", "structure", f"{L}/structures/G.json"]),
            ("area yard", ["detail", "area", f"{L}/areas/yard.json"]),
            ("layout", ["detail", "layout", f"{L}/layout.json"]),
            ("spec", ["spec", "1"]),
            ("page", ["page", "1"]),
        ]
        all_ok = True
        fail_msg = ""
        for name, args in steps:
            code, out = kit(proj, *args)
            if code != 0 or "Traceback" in out:
                all_ok = False
                fail_msg += f"\n[{name}] {out[-500:]}"
        print(("OK   " if all_ok else "FAIL ") + "v13 正样本2：退台 + 叠合 + 2F平台开放区全链通过" + fail_msg)
        bad += 0 if all_ok else 1
        if all_ok:
            bad += _check_courtyards(proj)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # Negative sample 1: same-elevation overlap (G z0_m = 0.6 overlaps A base_1f [0.6, 5.1])
    tmp, proj = fresh()
    try:
        _setup_stepped_project(proj)
        kit(proj, "detail", "structure", f"{L}/structures/A.json")
        kit(proj, "detail", "structure", f"{L}/structures/G.json")
        kit(proj, "detail", "area", f"{L}/areas/yard.json")
        edit(proj, f"{L}/layout.json", lambda d: d["structures"][1].__setitem__("z0_m", 0.6))
        code, out = kit(proj, "detail", "layout", f"{L}/layout.json")
        line = next((ln for ln in out.splitlines() if ln.startswith("FAIL") and "不重叠" in ln), "")
        caught = code != 0 and bool(line) and "Traceback" not in out
        print(("OK   " if caught else "MISS ") + f"v13 坏样本1：同标高真重叠 → {line[:100]}")
        bad += 0 if caught else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # Negative sample 2: 2F space exceeds 2F stepped-in outline into 1F base outline
    tmp, proj = fresh()
    try:
        _setup_stepped_project(proj)
        edit(proj, f"{L}/structures/A.json",
             lambda d: next(f for f in d["floors"] if f["level"] == 2)["spaces"].append(
                 {"id": "r_out", "kind": "room", "rects": [[20.5, 1.0, 25.0, 4.0]], "use": "越界", "src": "@made"}))
        code, out = kit(proj, "detail", "structure", f"{L}/structures/A.json")
        line = next((ln for ln in out.splitlines() if ln.startswith("FAIL") and "在外墙内皮以内" in ln), "")
        caught = code != 0 and bool(line) and "Traceback" not in out
        print(("OK   " if caught else "MISS ") + f"v13 坏样本2：退台楼层越界 → {line[:100]}")
        bad += 0 if caught else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # Negative sample 3: 2F entrance outside elevation mismatch
    tmp, proj = fresh()
    try:
        _setup_stepped_project(proj)
        kit(proj, "detail", "structure", f"{L}/structures/A.json")
        kit(proj, "detail", "structure", f"{L}/structures/G.json")
        edit(proj, f"{L}/areas/yard.json", lambda d: d["ground"][0].__setitem__("elev_m", 3.0))
        kit(proj, "detail", "area", f"{L}/areas/yard.json")
        code, out = kit(proj, "detail", "layout", f"{L}/layout.json")
        line = next((ln for ln in out.splitlines() if ln.startswith("FAIL") and "[标高]" in ln and "e_2f" in ln), "")
        caught = code != 0 and bool(line) and "Traceback" not in out
        print(("OK   " if caught else "MISS ") + f"v13 坏样本3：2F 入口门外标高不匹配 → {line[:100]}")
        bad += 0 if caught else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    return bad
