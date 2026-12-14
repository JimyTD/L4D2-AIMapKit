"""Tests for open_single stairs (schema, frame normalisation, void trimming, vdesign/verify, HTML, and real-VBSP walk)."""

from __future__ import annotations

import json
import math
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

from shapely.geometry import LineString, Polygon

from selftest import edit, fresh, game_dir, kit, with_items

UNIT_M = 0.0254

BLOCKED_FIVE = {
    "挡什么": "检修门暂时锁闭",
    "玩家翻越": "不能",
    "感染者翻越": "不能",
    "视线": "看不穿",
    "理由": "单线主楼梯测试",
}
BLOCKED_CROSS = {"survivor": False, "infected": "no", "sight": "blocked", "method": "locked"}


def _rect_facades(w, h, levels):
    lens = [h, w, h, w]
    sides = ["west", "north", "east", "south"]
    return [{"edge": i, "side": sides[i], "len_m": lens[i],
             "runs": [{"s": [0, lens[i]], "unit": "blank", "count": 1, "levels": list(levels)}], "src": "@made"}
            for i in range(4)]


def _setup_open_single_project(proj: Path):
    """Create a 3-storey octagonal-atrium structure with open_single flights (sub-frame, landings, shutter, blocked door)."""
    edit(proj, "design/plan/rooms.json", lambda d: d["R0"].update({"room": [16.0, -4.0], "exit": [0.0, 8.0]}))
    code, out = kit(proj, "plan", "build")
    assert code == 0, out

    edit(proj, "sources/geodata/world.json", lambda w: w.update({"buildings": [
        b for b in w.get("buildings", []) if b.get("id") != "A"
    ] + [
        {"id": "A", "name": "中庭楼 A", "levels": 3, "poly": [[0, -8], [20, -8], [20, 12], [0, 12], [0, -8]]},
    ]}))
    edit(proj, "design/detail/L01/events.json", lambda d: d.update({
        "events": d["events"] + [{"id": "ev_shutter", "name": "开启梯口卷帘", "type": "Effect",
                                  "what": "开启 2F 梯口卷帘", "plan": [], "until": "", "src": "@made"}],
    }))
    # Adapt yard.json minimally to touch A's [0, -8]..[20, 12] shell at world [0, 8]
    yard = json.loads((proj / "design/detail/L01/areas/yard.json").read_text(encoding="utf-8"))
    yard["area"] = [[0, 4], [0, 12], [20, 12], [56, 12], [56, 26], [-10, 26], [-10, 4], [0, 4]]
    yard["ground"][0]["polys"] = [[[0, 4], [0, 12], [20, 12], [56, 12], [56, 26], [-10, 26], [-10, 4], [0, 4]]]
    for seg in yard["boundary"]:
        if seg["id"] == "s2":
            seg["to"] = [20, 12]
        elif seg["id"] == "s3":
            seg["from"] = [20, 12]
    yard["links"] = [{"id": "Lout", "at": [0.0, 8.0], "file": "design/detail/L01/structures/A.json", "door": "d_out"}]
    (proj / "design/detail/L01/areas/yard.json").write_text(json.dumps(yard, ensure_ascii=False), encoding="utf-8")

    # Octagonal void centered at (10, 10) with vertices at 45 deg
    void_poly = [[8.0, 6.0], [12.0, 6.0], [14.0, 8.0], [14.0, 12.0], [12.0, 14.0], [8.0, 14.0], [6.0, 12.0], [6.0, 8.0]]
    # 1F->2F diagonal flight along 45 deg (dir = (1/sqrt(2), 1/sqrt(2))), placed in rotated sub-frame "diag"
    # In main coords: from (6.0, 6.0)? No, let's attach 1F lower at (7.0, 7.0) on edge (6,8)-(8,6) and 2F upper at (13.0, 13.0) on edge (12,14)-(14,12)?
    # Wait: (7, 7) -> (13, 13): horiz = sqrt(72) = 8.48528 m.
    # Put lower_1f space bounding South-West octagonal edge [(6,8), (8,6)] on its NE boundary:
    # lower_1f polygon: [0.3, 0.3], [8.0, 0.3], [8.0, 6.0], [6.0, 8.0], [0.3, 8.0] -> NE boundary edge from (8,6) to (6,8), midpoint (7,7)!
    # Put upper_2f polygon touching NE octagonal edge [(12,14), (14,12)] -> from (12,14) to (14,12), midpoint (13,13)!
    # Wait: upper_2f needs to not overlap void_poly (to_level=3)!
    # upper_2f: [[12.0, 14.0], [14.0, 12.0], [19.7, 12.0], [19.7, 19.7], [12.0, 19.7]] -> SW boundary is [(14,12), (12,14)], midpoint (13,13), outside void!
    # Let's check distance from (7,7) to (13,13): 8.485281 m.
    # With landing_from_u=24, landing_to_u=24, risers=22, riser_u=4.2/UNIT_M/22 = 7.5161, tread_u=13.62:
    # expect_m = (24 + 21*13.62 + 24) * 0.0254 = 334.02 * 0.0254 = 8.4841 m (diff 0.001 m!).
    # Sub-frame "diag" with origin [7.0, 7.0], u_angle_deg = 45:
    # In sub-frame "diag":
    # from.at = [0.0, 0.0], from.normal = [1.0, 0.0] -> main at=(7,7), normal=(cos45, sin45) = (0.7071, 0.7071) (outward from lower_1f into void, along dir!).
    # to.at = [8.485281, 0.0], to.normal = [-1.0, 0.0] -> main at=(13,13), normal=(-0.7071, -0.7071) (outward from upper_2f into void, opposite dir!).
    d45 = 1.0 / math.sqrt(2.0)
    horiz_12 = math.hypot(6.0, 6.0)
    riser_12 = (4.2 / UNIT_M) / 22
    tread_12 = (horiz_12 / UNIT_M - 48.0) / 21.0

    # Second flight on same 1F->2F (parallel/opposite on SE side) with blocked door at bottom:
    # From 1F se_1f boundary [(12,6), (14,8)] midpoint (13,7) -> 2F nw_2f boundary [(6,12), (8,14)]?
    # Better: parallel along -u on 1F->2F? Wait: (13,7) to (13,13) is 6.0 m north!
    # Wait: se_1f at South side [(8, 0.3)..(12,6)] -> [(8,6), (12,6)] midpoint (10,6) -> upper_2f_n [(8,14), (12,14)]? No, avoid crossing void or keep it clean:
    # Let's make 1F east_1f: [[14.0, 0.3], [19.7, 0.3], [19.7, 8.0], [14.0, 8.0]], touching void edge [(14,8), (12,6)]?
    # Actually, let's put f12_b from 1F south_1f [(8.5, 6.0)..(11.5, 6.0)] at [11.0, 6.0] going North? No, that enters upper_2f_n only if upper_2f_n is at y>=14 (8 m > 6 m).
    # Even simpler: f12_b runs parallel-opposite to f23 on 2F->3F, AND let's put a second flight f12_b from 1F gallery_e_1f [(14.0, 8.5)..(14.0, 11.5)] midpoint (14.0, 9.5) to 2F upper_w_2f [(6.0, 9.5)]? No, that crosses f12_a in XY, which is fine geometrically, or keep them non-crossing:
    # Let's put f12_b along West->East on South side of void:
    # Wait: if void is y in [6,14], we have space on North/South/East/West!
    # 1F->2F f12_b: from 1F se_1f (at [14.0, 8.0]..[14.0, 12.0], wait (14, 10.0)) to 2F ne_2f? If distance = 5.5 m, let's place f12_b from 1F south_1f edge y=6.0 at [11.0, 6.0] to 2F mid_2f? No, let's place f12_b from 1F (14.0, 8.5) normal (-1, 0) to 2F? No, 2F has upper_2f at x>=12, y>=12 and west_2f at x<=6, y>=6!
    # Wait: on 2F, west_2f can be [[0.3, 6.0], [6.0, 8.0], [6.0, 12.0], [0.3, 12.0]]? No, if west_2f is at x=6.0, y=8..12, then f12_b from lower_1f (x=6.0? no, se_1f x=14.0) would be 8m. What if f12_b goes from 1F south_1f (x=8..12, y=6.0) at [10.0, 6.0] normal (0, 1) to 2F north_2f? Distance 8 m, fine! Or 2F balcony_n at y=14.0!
    # Even better: 2F->3F flight f23 goes from 2F upper_2f edge x=14..19.7, y=12.0 at (17.0, 12.0) normal (0, -1) South to 3F top_3f edge y=6.0 at (17.0, 6.0) normal (0, 1)!
    # Let's check 3.6 m rise (2F->3F): 6.0 m horizontal, 20 risers * 7.0866 u, tread_u = (6.0/0.0254)/19 = 12.43 u.
    # And 1F->2F f12_b (blocked door at bottom): from 1F east_1f edge x=14.0 at (14.0, 10.0) normal (-1, 0) to 2F west_2f edge x=6.0 at (6.0, 10.0) normal (1, 0)? Wait: x=14->6 is 8.0 m. That tests TWO flights on the same 1F->2F storey pair (f12_a diagonal in sub-frame, f12_b Westbound with blocked door) PLUS f23 on 2F->3F (Southbound, opposite Y)!
    # Let's verify 1F/2F/3F spaces do not overlap void_poly (y in [6, 14], x in [6, 14]):
    # 1F:
    #  - lower_1f: [[0.3, 0.3], [8.0, 0.3], [8.0, 6.0], [6.0, 8.0], [0.3, 8.0]] (doesn't overlap void_poly, shares edge [(8,6),(6,8)]!)
    #  - south_1f: [[8.0, 0.3], [19.7, 0.3], [19.7, 6.0], [8.0, 6.0]] (shares [(8,6),(12,6)] with void, shares x=8,y=0.3..6 with lower_1f!)
    #  - east_1f:  [[14.0, 8.0], [19.7, 8.0], [19.7, 12.0], [14.0, 12.0]]? Wait: connect east_1f to south_1f via [[14.0, 6.0], [19.7, 6.0], [19.7, 12.0], [14.0, 12.0]]? Careful: (12,6)-(14,8) is diagonal corner of void, so [[14.0, 8.0], [19.7, 8.0], [19.7, 12.0], [14.0, 12.0]] doesn't overlap void! Let's connect south_1f and east_1f with a door or keep east_1f accessible from south_1f? Wait: south_1f only goes up to y=6.0, east_1f starts at y=8.0 (gap 2m at diagonal). If we make east_1f = [[14.0, 8.0], [19.7, 8.0], [19.7, 12.0], [14.0, 12.0]] and put a corner polygon [[12.0, 6.0], [19.7, 6.0], [19.7, 8.0], [14.0, 8.0]] in south_1f, then south_1f shares edge (14.0, 8.0)-(19.7, 8.0) with east_1f!
    # Let's check south_1f polygon: [[8.0, 0.3], [19.7, 0.3], [19.7, 8.0], [14.0, 8.0], [12.0, 6.0], [8.0, 6.0]].
    # Wait: check intersection with void_poly: void_poly has edge (12,6)-(14,8), and south_1f goes (14,8)->(12,6), zero area intersection!
    # Let's check doors on 1F:
    #  - d_in: lower_1f <-> outside at [0.0, 2.0], axis="v"
    #  - d_ls: lower_1f <-> south_1f at [8.0, 2.0], axis="v"
    #  - d_out: south_1f <-> outside at [19.7? No, 20.0, 2.0], wait south_1f right edge is 19.7 -> shell wall is 0.24 -> 20.0 - 0.24 = 19.76, actually in structure.py outside doors sit at shell boundary 20.0 or 0.0! Let's check how A.json puts outside doors: let's set wall_m=0.24 and spaces up to 19.7, and DOOR_ON_EDGE_TOL = 0.35 so [0.0, 2.0] and [20.0, 2.0] are within 0.30 <= 0.35 of 0.3 / 19.7!
    #  - d_se: south_1f <-> east_1f at [16.5, 8.0], axis="u"
    # 2F spaces (must NOT overlap void_poly!):
    #  - upper_2f: [[12.0, 14.0], [14.0, 12.0], [19.7, 12.0], [19.7, 19.7], [12.0, 19.7]] (shares [(14,12),(12,14)] with void; f12_a lands at (13, 13))
    #  - west_2f (visible_only=True, or connected via blocked f12_b): [[0.3, 8.0], [6.0, 8.0], [6.0, 12.0], [0.3, 12.0]] -> f12_b lands at (6.0, 10.0), shares edge [(6,8),(6,12)] with void! Let's mark west_2f visible_only=True so it doesn't require route passability!
    #  - gallery_2f: [[14.0, 8.0], [19.7, 8.0], [19.7, 12.0], [14.0, 12.0]] (connected to upper_2f via d_ug2 at [17.0, 12.0], wait: f23 starts at [17.0, 12.0] on upper_2f? Then gallery_2f shouldn't occupy [14..19.7, 8..12] right under f23!).
    #  Let's instead put f23 from upper_2f edge y=14.0 at [10.0, 14.0]? No, upper_2f has x in [12, 19.7]. Put top_3f at [[12.0, 0.3], [19.7, 0.3], [19.7, 8.0], [14.0, 8.0], [12.0, 6.0]] and f23 from upper_2f edge y=12.0 at [17.0, 12.0] (normal [0, -1]) to top_3f edge y=8.0 at [17.0, 8.0] (normal [0, 1])!
    #  Let's check f23 distance: 12.0 - 8.0 = 4.0 m! Rise = 3.6 m (2F 4.2 -> 3F 7.8):
    #  risers = 20, riser_u = (3.6 / UNIT_M) / 20 = 7.0866 <= 8.0!
    #  tread_u = (4.0 / UNIT_M) / 19 = 8.288!
    #  And top_3f doesn't overlap void_poly (it's outside void_poly's SE corner (12,6)-(14,8))!
    #  Wait: what about 2F void_through_m? Since f23 goes across x=17, y=12->8 (which is East of void_poly x=14), upper_2f doesn't overlap void_poly, and top_3f doesn't overlap void_poly!
    #  Even better: to make sure void_edges_m on 2F has BOTH upper_2f edge trimmed at (13, 13) AND a long continuous void edge (e.g. upper_2f touching [(8,14),(12,14)] + [(12,14),(14,12)]), let's make upper_2f = [[8.0, 14.0], [12.0, 14.0], [14.0, 12.0], [19.7, 12.0], [19.7, 19.7], [8.0, 19.7]]!
    #  Look how great that is: upper_2f touches void along BOTH [(8,14),(12,14)] (length 4.0 m) AND [(12,14),(14,12)] (diagonal 2.828 m)!
    #  When f12_a (width 2.0 m) attaches at midpoint (13, 13) of [(12,14),(14,12)]:
    #  - Total diagonal length = 2.828 m, cut width = 2.0 m -> leaves two stubs of 0.414 m >= 0.3 m each (plus the 4.0 m top edge)!
    #  - If we use width = 2.4 m, stubs would be (2.828 - 2.4)/2 = 0.214 m < 0.3 m (so diagonal stubs drop cleanly while the 4.0 m edge stays)! Let's test width = 2.0 m here so BOTH 0.414 m stubs survive AND test < 0.3 m drop in our dedicated `_trim_void_polyline` unit test!

    horiz_23 = 4.0
    riser_23 = (3.6 / UNIT_M) / 20
    tread_23 = (horiz_23 / UNIT_M) / 19.0
    horiz_12b = 8.0
    riser_12b = (4.2 / UNIT_M) / 22
    tread_12b = (horiz_12b / UNIT_M) / 21.0

    struct_doc = {
        "title": "敞开单跑中庭测试楼", "id": "A", "level": 1, "name": "敞开单跑中庭测试楼", "outline": "A",
        "grade": "可进入",
        "frame": {"origin": [0.0, -8.0], "u_angle_deg": 0.0, "corner": "西南角"},
        "frames": {
            "diag": {"origin": [7.0, -1.0], "u_angle_deg": 45.0, "note": "45度斜梯局部坐标"},
        },
        "module": {"type": "func_instance", "origin": "frame.origin", "z0": "1F 楼面", "x_axis": "u", "y_axis": "v"},
        "storeys": [
            {"level": 1, "elevation_m": 0.0, "height_m": 4.2},
            {"level": 2, "elevation_m": 4.2, "height_m": 3.6},
            {"level": 3, "elevation_m": 7.8, "height_m": 4.0},
        ],
        "storeys_src": "@made", "slab_m": 0.15,
        "src_defs": {"made": {"grade": "改动", "why": "敞开单跑斜梯自测"}},
        "shell": {
            "wall_m": 0.24, "parapet_m": 1.1,
            "units": {"win": {"type": "window", "w_m": 1.5, "h_m": 1.5, "sill_m": 0.9}},
            "facades": _rect_facades(20.0, 20.0, [1, 2, 3]),
            "roof_boxes": [],
            "entrances": [
                {"id": "e_out", "edge": 0, "level": 1, "s": 16.0, "w_m": 1.6, "h_m": 2.7,
                 "steps": {"count": 0, "riser_m": 0.0}, "door": "d_out", "to": "yard", "src": "@made"},
            ],
        },
        "cores": [{
            "id": "stair_main", "kind": "stair", "depth": "full", "levels": [1, 2, 3], "section": True,
            "above": {"build": "3F 封到屋面以下", "build_risers": 10, "five": BLOCKED_FIVE, "cross": BLOCKED_CROSS},
            "doors": [
                {"id": "d_shutter_top", "level": 2, "to": "upper_2f", "at": [horiz_12, 0.0], "frame": "diag",
                 "dir": [0.0, 1.0], "width": 2.0, "height": 2.7, "state": "event_open", "kind": "shutter", "src": "@made"},
                {"id": "d_blocked_b", "level": 1, "to": "east_1f", "at": [14.0, 10.0], "angle_deg": 90.0,
                 "width": 1.6, "height": 2.7, "state": "blocked", "kind": "door",
                 "five": BLOCKED_FIVE, "cross": BLOCKED_CROSS, "src": "@made"},
            ],
            "stair": {
                "style": "open_single",
                "flights": [
                    {
                        "id": "f12_a", "frame": "diag", "risers": 22, "riser_u": riser_12, "tread_u": tread_12,
                        "flight_w_u": 2.0 / UNIT_M, "landing_from_u": 24, "landing_to_u": 24, "rail_h_m": 1.1,
                        "from": {"level": 1, "space": "lower_1f", "at": [0.0, 0.0], "normal": [1.0, 0.0]},
                        "to": {"level": 2, "space": "upper_2f", "at": [horiz_12, 0.0], "normal": [-1.0, 0.0]},
                    },
                    {
                        "id": "f12_b", "risers": 22, "riser_u": riser_12b, "tread_u": tread_12b,
                        "flight_w_u": 1.6 / UNIT_M, "landing_from_u": 0, "landing_to_u": 0, "rail_h_m": 1.0,
                        "from": {"level": 1, "space": "east_1f", "at": [14.0, 10.0], "normal": [-1.0, 0.0]},
                        "to": {"level": 2, "space": "west_2f", "at": [6.0, 10.0], "normal": [1.0, 0.0]},
                    },
                    {
                        "id": "f23", "risers": 20, "riser_u": riser_23, "tread_u": tread_23,
                        "flight_w_u": 2.0 / UNIT_M, "landing_from_u": 0, "landing_to_u": 0, "rail_h_m": 1.1,
                        "from": {"level": 2, "space": "upper_2f", "at": [17.0, 12.0], "normal": [0.0, -1.0]},
                        "to": {"level": 3, "space": "top_3f", "at": [17.0, 8.0], "normal": [0.0, 1.0]},
                    },
                ],
            },
            "src": "@made",
        }],
        "floors": [
            {
                "level": 1, "walls": {"interior_m": 0.2},
                "spaces": [
                    {"id": "lower_1f", "kind": "hall", "poly": [[0.3, 0.3], [8.0, 0.3], [8.0, 6.0], [6.0, 8.0], [0.3, 8.0]], "use": "1F 西南厅", "src": "@made"},
                    {"id": "south_1f", "kind": "corridor", "poly": [[8.0, 0.3], [19.7, 0.3], [19.7, 8.0], [14.0, 8.0], [12.0, 6.0], [8.0, 6.0]], "use": "1F 南廊", "src": "@made"},
                    {"id": "west_1f", "kind": "corridor", "poly": [[0.3, 8.0], [6.0, 8.0], [6.0, 12.0], [8.0, 14.0], [8.0, 19.7], [0.3, 19.7]], "use": "1F 西出口廊", "src": "@made"},
                    {"id": "east_1f", "kind": "room", "poly": [[14.0, 8.0], [19.7, 8.0], [19.7, 12.0], [14.0, 12.0]], "use": "1F 东室", "visible_only": True, "src": "@made"},
                    {"id": "court", "kind": "void", "poly": void_poly, "use": "八角中庭挑空",
                     "void": {"to_level": 3, "edge": "rail", "rail_h_m": 1.1, "top": "slab", "src": "@made"}, "src": "@made"},
                ],
                "doors": [
                    {"id": "d_lw", "between": ["lower_1f", "west_1f"], "at": [3.0, 8.0], "axis": "u", "width": 1.6, "height": 2.7, "state": "open", "kind": "door", "src": "@made"},
                    {"id": "d_out", "between": ["west_1f", "outside"], "at": [0.0, 16.0], "axis": "v", "width": 1.6, "height": 2.7, "state": "open", "kind": "door", "src": "@made"},
                    {"id": "d_ls", "between": ["lower_1f", "south_1f"], "at": [8.0, 2.0], "axis": "v", "width": 1.6, "height": 2.7, "state": "open", "kind": "door", "src": "@made"},
                    {"id": "d_se", "between": ["south_1f", "east_1f"], "at": [16.5, 8.0], "axis": "u", "width": 1.4, "height": 2.4, "state": "blocked", "kind": "door",
                     "five": BLOCKED_FIVE, "cross": BLOCKED_CROSS, "src": "@made"},
                ],
                "closed_doors": [],
            },
            {
                "level": 2, "walls": {"interior_m": 0.2},
                "spaces": [
                    {"id": "upper_2f", "kind": "hall", "poly": [[8.0, 14.0], [12.0, 14.0], [14.0, 12.0], [19.7, 12.0], [19.7, 19.7], [8.0, 19.7]], "use": "2F 北东环廊", "src": "@made"},
                    {"id": "west_2f", "kind": "hall", "poly": [[0.3, 8.0], [6.0, 8.0], [6.0, 12.0], [8.0, 14.0], [8.0, 19.7], [0.3, 19.7]], "use": "2F 西看台", "visible_only": True, "src": "@made"},
                ],
                "doors": [
                    {"id": "d_uw", "between": ["upper_2f", "west_2f"], "at": [8.0, 16.5], "axis": "v", "width": 1.4, "height": 2.4, "state": "blocked", "kind": "door",
                     "five": BLOCKED_FIVE, "cross": BLOCKED_CROSS, "src": "@made"},
                ],
                "closed_doors": [],
            },
            {
                "level": 3, "walls": {"interior_m": 0.2},
                "spaces": [
                    {"id": "top_3f", "kind": "hall", "poly": [[12.0, 0.3], [19.7, 0.3], [19.7, 8.0], [14.0, 8.0], [12.0, 6.0]], "use": "3F 顶台", "src": "@made"},
                ],
                "doors": [], "closed_doors": [],
            },
        ],
        "objects": [
            {"id": "o_gun", "kind": "item_spawn", "level": 3, "in": "top_3f", "at": [15.0, 3.0], "size_m": [1, 0.5, 0.8],
             "blocks": False, "see_through": True, "vault": False,
             "items": [{"entity": "weapon_rifle_spawn", "count": 4}], "what": "起点主武器", "plan": ["item:0", "room:R0"], "src": "@made"},
            {"id": "o_med", "kind": "item_spawn", "level": 3, "in": "top_3f", "at": [17.0, 3.0], "size_m": [1, 0.5, 0.8],
             "blocks": False, "see_through": True, "vault": False,
             "items": [{"entity": "weapon_first_aid_kit_spawn", "count": 4}], "what": "起点医疗包", "plan": ["item:0", "room:R0"], "src": "@made"},
            {"id": "o_btn", "kind": "button", "level": 2, "in": "upper_2f", "at": [14.0, 15.0], "size_m": [0.4, 0.4, 1.0],
             "blocks": False, "see_through": True, "vault": False,
             "fires": ["ev_btn", "ev_shutter"], "what": "2F 卷帘开关", "plan": ["play:1"], "src": "@made"},
            {"id": "o_shutter", "kind": "event_door", "door": "d_shutter_top", "opened_by": "ev_shutter",
             "level": 2, "at": [13.0, 13.0], "size_m": [2.0, 0.1, 2.4], "what": "2F 梯口事件卷帘", "src": "@made",
             "blocks": True, "see_through": False, "vault": False, "in": "upper_2f"},
        ],
        "fixtures": [],
        "route": {
            "path": [[3, "top_3f"], ["core", "stair_main"], [2, "upper_2f"], ["core", "stair_main"], [1, "lower_1f"], [1, "south_1f"], [1, "lower_1f"], [1, "west_1f"], "outside"],
            "must_reach": [],
            "must_not_reach": [[1, "east_1f"], [2, "west_2f"]],
        },
        "interiors": with_items([
            {"id": "i_l1", "space": [1, "lower_1f"], "is": "1F 西南厅", "now": "通畅", "src": "@made"},
            {"id": "i_s1", "space": [1, "south_1f"], "is": "1F 南廊", "now": "通畅", "src": "@made"},
            {"id": "i_w1", "space": [1, "west_1f"], "is": "1F 西出口廊", "now": "通畅", "src": "@made"},
            {"id": "i_e1", "space": [1, "east_1f"], "is": "1F 东室", "now": "封堵", "src": "@made"},
            {"id": "i_c1", "space": [1, "court"], "is": "八角中庭", "now": "挑空栏杆", "src": "@made"},
            {"id": "i_u2", "space": [2, "upper_2f"], "is": "2F 环廊", "now": "通畅", "src": "@made"},
            {"id": "i_w2", "space": [2, "west_2f"], "is": "2F 西看台", "now": "只看得到", "src": "@made"},
            {"id": "i_t3", "space": [3, "top_3f"], "is": "3F 顶台", "now": "起点平台", "src": "@made"},
            {"id": "i_st", "space": ["core", "stair_main"], "is": "中庭敞开斜梯", "now": "三段串联三层", "src": "@made"},
        ]),
        "atmosphere": [
            {"id": "at_all", "scope": ["shell", [1, "lower_1f"], [1, "south_1f"], [1, "west_1f"], [1, "east_1f"], [1, "court"],
                                       [2, "upper_2f"], [2, "west_2f"], [3, "top_3f"]],
             "text": "中庭测试", "src": "@made"},
        ],
        "plan_refs": [
            {"ref": "room:R0", "at": "top_3f"},
            {"ref": "item:0", "at": "o_gun"},
            {"ref": "play:1", "at": "o_btn"},
            {"ref": "section:A", "at": "upper_2f"},
        ],
        "plan_deviations": [],
        "questions": [],
        "ident": [],
        "ident_why": "自测样例：虚构",
    }
    s_path = proj / "design/detail/L01/structures/A.json"
    s_path.write_text(json.dumps(struct_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    edit(proj, "design/detail/L01/layout.json", lambda d: d.update({
        "structures": [{"id": "A", "file": "design/detail/L01/structures/A.json", "z0_m": 0.0}],
    }))


def _test_positive_chain() -> int:
    bad = 0
    tmp, proj = fresh()
    try:
        _setup_open_single_project(proj)
        for name, args in [
            ("structure", ["detail", "structure", str(proj / "design/detail/L01/structures/A.json")]),
            ("area", ["detail", "area", str(proj / "design/detail/L01/areas/yard.json")]),
            ("layout", ["detail", "layout", str(proj / "design/detail/L01/layout.json")]),
            ("spec", ["spec", "1"]),
            ("page", ["page", "1"]),
        ]:
            code, out = kit(proj, *args)
            ok = code == 0 and "Traceback" not in out
            print(("OK   " if ok else "FAIL ") + f"open_single 正样本：{name}" + ("" if ok else "\n" + out[-600:]))
            bad += 0 if ok else 1

        bld = json.loads((proj / "design/detail/L01/structures/A.build.json").read_text(encoding="utf-8"))
        core = bld["cores"][0]
        f2 = next(f for f in bld["floors"] if f["level"] == 2)
        shutter_door = next((d for d in f2["doors"] if d["id"] == "d_shutter_top"), None)
        flights = (core.get("stair") or {}).get("flights", [])
        f12_a = next((f for f in flights if f["id"] == "f12_a"), None)

        # 1. Export schema & sub-frame normalisation check
        ok_exp = (
            "rect" not in core and "rect_u" not in core
            and (core.get("stair") or {}).get("style") == "open_single"
            and len(flights) == 3
            and f12_a is not None
            and abs(f12_a["from"]["at_m"][0] - 7.0) < 0.01 and abs(f12_a["from"]["at_m"][1] - 7.0) < 0.01
            and abs(f12_a["to"]["at_m"][0] - 13.0) < 0.01 and abs(f12_a["to"]["at_m"][1] - 13.0) < 0.01
            and abs(f12_a["from"]["normal"][0] - math.sqrt(0.5)) < 0.01
            and abs(f12_a["to"]["normal"][0] + math.sqrt(0.5)) < 0.01
            and len(f12_a["route_pts_m"]) == 4
            and shutter_door is not None
            and shutter_door.get("core_door") is True
            and abs(shutter_door["center_m"][0] - 13.0) < 0.01
            and abs(shutter_door["normal_m"][0] + math.sqrt(0.5)) < 0.01
        )
        print(("OK   " if ok_exp else "FAIL ") + "open_single 导出字段与子坐标换算正确")
        bad += 0 if ok_exp else 1

        # 2. Octagonal void_edges_m trimming check on 2F (diagonal edge [(14,12),(12,14)] trimmed at (13,13) width 2.0m -> two ~0.414m pieces)
        ve2 = [e for e in f2.get("void_edges_m", []) if e.get("beside") == "upper_2f"]
        ve_lens = sorted(round(LineString(e["line_m"]).length, 3) for e in ve2)
        ok_trim = len(ve2) == 2 and abs(ve_lens[0] - 0.664) < 0.05 and abs(ve_lens[1] - 4.768) < 0.05
        print(("OK   " if ok_trim else "FAIL ") + f"open_single 45°挑空边裁剪：保留段长 {ve_lens}")
        bad += 0 if ok_trim else 1

        # 3. HTML output sanity
        html_txt = (proj / "design/detail/L01/structures/A.html").read_text(encoding="utf-8")
        ok_html = "open_single" in html_txt and "o.rect_m||o.rect" in html_txt and "x.stair.style!=='open_single'" in html_txt
        print(("OK   " if ok_html else "FAIL ") + "open_single 评审页渲染脚本包含 open_single 适配")
        bad += 0 if ok_html else 1

        # 4. vdesign.Design & verify.build_region integration
        import project as _prj
        import vdesign as _vd
        import verify as _vf
        _prj.USED.clear()
        old_env = os.environ.get("KIT_PROJECT")
        os.environ["KIT_PROJECT"] = str(proj)
        _prj.root.cache_clear()
        try:
            spec_data = json.loads((proj / "design/detail/L01/spec.json").read_text(encoding="utf-8"))
            elems_data = json.loads((proj / "design/detail/L01/elements.json").read_text(encoding="utf-8"))["elements"]
            design = _vd.Design(spec_data, elems_data)
            wps = design.waypoints()
            wp_keys = {k for k, _, _, kind in wps if kind == "route"}
            sc_core = design.space_center("A", ["core", "stair_main"])
            reg_fn, reg = _vf.build_region(design, SimpleNamespace(dec=lambda k: {"walk_corridor_m": 2.5, "ground_types": []}.get(k, 0)))
            # Check that a point on the diagonal stair midpoint (10m, 10m) is covered by build_region
            from shapely.geometry import Point as _Pt
            wx, wy = design.s_xy(design.structs["A"], 10.0, 10.0)
            ok_vd = (
                "A/core/stair_main/f12_a" in wp_keys
                and "A/core/stair_main/f23" in wp_keys
                and sc_core is not None and sc_core[0] == "A/core/-/stair_main"
                and reg is not None and reg.contains(_Pt(wx, wy)) and reg_fn(wx, wy)
            )
            print(("OK   " if ok_vd else "FAIL ") + "open_single vdesign.waypoints/space_center 与 verify.build_region 覆盖梯段")
            bad += 0 if ok_vd else 1
        finally:
            if old_env is None:
                os.environ.pop("KIT_PROJECT", None)
            else:
                os.environ["KIT_PROJECT"] = old_env
            _prj.root.cache_clear()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad


def _test_trim_unit() -> int:
    import structure as _st
    void_poly = Polygon([(0, 0), (6, 0), (6, 4), (0, 4)])
    # Polyline along top edge (0,4)->(6,4):
    # Cut 1 at x=3.0 width 2.0 (leaves [0,2] len 2.0 and [4,6] len 2.0)
    # Cut 2 near left edge at x=0.2 width 0.3 -> leaves [0.0, 0.05] len 0.05 < 0.3 (dropped!), and [0.35, 2.0] len 1.65
    ln = LineString([(0.0, 4.0), (6.0, 4.0)])
    eps = [
        ((3.0, 4.0), (0.0, -1.0), 2.0),
        ((0.2, 4.0), (0.0, -1.0), 0.3),
    ]
    out = _st._trim_void_polyline(ln, void_poly, 0.2, eps)
    lens = sorted(round(LineString(pts).length, 3) for pts in out)
    ok = len(out) == 2 and abs(lens[0] - 1.65) < 0.01 and abs(lens[1] - 2.0) < 0.01
    print(("OK   " if ok else "FAIL ") + f"open_single _trim_void_polyline 短残段(<0.3m)剔除与分段：{lens}")
    return 0 if ok else 1


def _test_negative_cases() -> int:
    bad = 0
    S = "design/detail/L01/structures/A.json"
    cases = [
        ("起点法线朝向空间内侧", "楼梯约定",
         lambda d: d["cores"][0]["stair"]["flights"][0]["from"].__setitem__("normal", [-1.0, 0.0])),
        ("终点法线未背向梯段", "楼梯约定",
         lambda d: d["cores"][0]["stair"]["flights"][0]["to"].__setitem__("normal", [1.0, 0.0])),
        ("起终点水平距离与踏步平台不匹配", "踏步深与平台",
         lambda d: d["cores"][0]["stair"]["flights"][2].__setitem__("tread_u", 20.0)),
        ("梯段起点偏离空间边界", "边界上",
         lambda d: d["cores"][0]["stair"]["flights"][2]["from"].__setitem__("at", [17.0, 12.8])),
        ("路线直接跨过未配对敞开楼梯", "梯段畅通",
         lambda d: d["route"].__setitem__("path", ["outside", [1, "lower_1f"], ["core", "stair_main"], [3, "top_3f"]])),
        ("梯段起终楼层顺序错误", "from < to",
         lambda d: d["cores"][0]["stair"]["flights"][2]["from"].__setitem__("level", 3)),
        ("敞开楼梯踏步超过上限", "踏步高",
         lambda d: d["cores"][0]["stair"]["flights"][2].__setitem__("riser_u", 12.0)),
        ("楼梯门未对准梯段端点", "门在交界上",
         lambda d: d["cores"][0]["doors"][0].__setitem__("at", [8.485, 1.0])),
        ("above.build_risers 超过最大踏步数", "build_risers",
         lambda d: d["cores"][0]["above"].__setitem__("build_risers", 99)),
    ]
    for what, expect_substr, mut in cases:
        tmp, proj = fresh()
        try:
            _setup_open_single_project(proj)
            edit(proj, S, mut)
            code, out = kit(proj, "detail", "structure", str(proj / S))
            line = next((ln for ln in out.splitlines() if ln.startswith("FAIL") and expect_substr in ln), "")
            caught = code != 0 and bool(line) and "Traceback" not in out
            print(("OK   " if caught else "MISS ") + f"open_single 坏样本：{what}" + (f" → {line[:100]}" if caught else f"\n{out[-500:]}"))
            bad += 0 if caught else 1
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return bad


def _test_vbsp_walk() -> int:
    real_g = game_dir()
    vbsp = Path(real_g, "bin", "vbsp.exe") if real_g else None
    if not real_g or not vbsp.exists():
        print("NOTE 本机没找到游戏或 vbsp.exe：open_single 真实 VBSP 行走样本跳过")
        return 0
    try:
        import numpy as np
        import srctools  # noqa: F401
        import scipy  # noqa: F401
        from srctools import Vec
        from srctools.vmf import Output, Solid, Side, UVAxis, VMF
        import vlogic
        import vmap
        import verify as _vf
        import vsamples
    except ImportError:
        print("NOTE 缺 srctools/scipy/numpy：open_single 真实 VBSP 行走样本跳过")
        return 0

    bad = 0
    tmp, proj = fresh()
    try:
        _setup_open_single_project(proj)
        code, out = kit(proj, "detail", "structure", str(proj / "design/detail/L01/structures/A.json"))
        assert code == 0, out
        bld = json.loads((proj / "design/detail/L01/structures/A.build.json").read_text(encoding="utf-8"))
        flt = next(f for f in bld["cores"][0]["stair"]["flights"] if f["id"] == "f12_a")
        f2 = next(f for f in bld["floors"] if f["level"] == 2)
        shutter_door = next(d for d in f2["doors"] if d["id"] == "d_shutter_top")

        vmf = VMF()
        U = 1.0 / UNIT_M
        # Sealed skybox enclosing [0..20, 0..20, -2..16] m
        def box_brush(lo_m, hi_m, mat="concrete/blacktop_ext_01", ent=None):
            s = vmf.make_prism(Vec(lo_m[0] * U, lo_m[1] * U, lo_m[2] * U),
                               Vec(hi_m[0] * U, hi_m[1] * U, hi_m[2] * U), mat=mat).solid
            (ent.solids if ent is not None else vmf.brushes).append(s)
            return s

        for lo, hi in [
            ((-1, -1, -1), (21, 21, 0)), ((-1, -1, 13), (21, 21, 14)),
            ((-1, -1, 0), (0, 21, 13)), ((20, -1, 0), (21, 21, 13)),
            ((0, -1, 0), (20, 0, 13)), ((0, 20, 0), (20, 21, 13)),
        ]:
            box_brush(lo, hi, mat="tools/toolsskybox")

        # 1F floor lower_1f slab (z 0) and 2F upper_2f slab (z 4.05..4.20, matching diagonal [(12,14),(14,12)] edge)
        box_brush((0.3, 0.3, -0.15), (12.0, 12.0, 0.0))
        box_brush((8.0, 14.0, 4.05), (19.7, 19.7, 4.20))
        box_brush((14.0, 12.0, 4.05), (19.7, 14.0, 4.20))

        # Build open_single flight f12_a: landings + stepped treads + rails along sides
        p_f = flt["from"]["at_m"]
        p_t = flt["to"]["at_m"]
        fwd = flt["dir"]
        side_n = (-fwd[1], fwd[0])
        lf_m, lt_m = flt["landing_from_m"], flt["landing_to_m"]
        start = (p_f[0] + fwd[0] * lf_m, p_f[1] + fwd[1] * lf_m)
        end = (p_t[0] - fwd[0] * lt_m, p_t[1] - fwd[1] * lt_m)
        fw_m = flt["flight_w_m"]
        risers = flt["risers"]
        z0, z1 = flt["from"]["elevation_m"], flt["to"]["elevation_m"]
        rise = (z1 - z0) / risers

        def oriented_quad(pa, pb, cmin, cmax, zlo, zhi, mat="concrete/blacktop_ext_01"):
            # Build an 8-corner convex prism via srctools Solid.from_planes? Or axis-aligned step chunks along centerline:
            # Using 6 planes in srctools is exact for rotated 45 deg flight treads!
            dx, dy = pb[0] - pa[0], pb[1] - pa[1]
            segL = math.hypot(dx, dy)
            ux, uy = dx / segL, dy / segL
            vx, vy = -uy, ux
            def mk_side(p0, p1, p2):
                return Side(vmf, planes=[p0, p1, p2], mat=mat, uaxis=UVAxis(1, 0, 0), vaxis=UVAxis(0, -1, 0))
            def pt(s_m, c_m, z_m):
                return Vec((pa[0] + ux * s_m + vx * c_m) * U, (pa[1] + uy * s_m + vy * c_m) * U, z_m * U)
            b00, b10, b11, b01 = pt(0, cmin, zlo), pt(segL, cmin, zlo), pt(segL, cmax, zlo), pt(0, cmax, zlo)
            t00, t10, t11, t01 = pt(0, cmin, zhi), pt(segL, cmin, zhi), pt(segL, cmax, zhi), pt(0, cmax, zhi)
            s = Solid(vmf, sides=[
                mk_side(t00, t01, t11),  # top (+z)
                mk_side(b00, b10, b11),  # bottom (-z)
                mk_side(b00, t00, t10),  # side cmin
                mk_side(b11, t11, t01),  # side cmax
                mk_side(b01, t01, t00),  # start
                mk_side(b10, t10, t11),  # end
            ])
            vmf.brushes.append(s)
            return s

        # Keep void edge rails along upper_2f to test void rail blocking without obstructing stair mouth
        for ve in f2.get("void_edges_m", []):
            if ve.get("beside") != "upper_2f":
                continue
            coords = ve["line_m"]
            for a, b in zip(coords, coords[1:]):
                if math.hypot(b[0] - a[0], b[1] - a[1]) >= 0.05:
                    oriented_quad(a, b, -0.04, 0.04, 4.20, 5.30, mat="metal/metalwall001a")

        if lf_m > 0:
            oriented_quad(p_f, start, -fw_m / 2, fw_m / 2, z0 - 0.15, z0)
        if lt_m > 0:
            oriented_quad(end, p_t, -fw_m / 2, fw_m / 2, z1 - 0.15, z1)
        # Diagonal triangular fill for upper_2f corner [(12,14),(14,14),(14,12)] outside the stair landing
        def tri_slab(p0, p1, p2, zlo, zhi, mat="concrete/blacktop_ext_01"):
            pts_lo = [Vec(p[0] * U, p[1] * U, zlo * U) for p in (p0, p1, p2)]
            pts_hi = [Vec(p[0] * U, p[1] * U, zhi * U) for p in (p0, p1, p2)]
            def mkt(a, b, c):
                return Side(vmf, planes=[a, b, c], mat=mat, uaxis=UVAxis(1, 0, 0), vaxis=UVAxis(0, -1, 0))
            vmf.brushes.append(Solid(vmf, sides=[
                mkt(pts_hi[0], pts_hi[1], pts_hi[2]),  # top
                mkt(pts_lo[2], pts_lo[1], pts_lo[0]),  # bottom
                mkt(pts_lo[1], pts_hi[1], pts_hi[0]),  # p0->p1 outward (+Y)
                mkt(pts_lo[2], pts_hi[2], pts_hi[1]),  # p1->p2 outward (+X)
                mkt(pts_lo[0], pts_hi[0], pts_hi[2]),  # p2->p0 outward (-X,-Y)
            ]))
        tri_slab((12.0, 14.0), (14.0, 14.0), (14.0, 12.0), 4.05, 4.20)
        for k in range(risers - 1):
            t0, t1 = k / (risers - 1), (k + 1) / (risers - 1)
            pa = (start[0] + (end[0] - start[0]) * t0, start[1] + (end[1] - start[1]) * t0)
            pb = (start[0] + (end[0] - start[0]) * t1, start[1] + (end[1] - start[1]) * t1)
            top_z = z0 + (k + 1) * rise
            oriented_quad(pa, pb, -fw_m / 2, fw_m / 2, top_z - max(0.15, rise), top_z)

        # Event shutter across d_shutter_top
        seg = shutter_door["segment_m"]
        sn = shutter_door["normal_m"]
        sh_ent = vmf.create_ent("func_movelinear", targetname="atrium-d_shutter_top",
                                origin=f"{shutter_door['center_m'][0]*U:.2f} {shutter_door['center_m'][1]*U:.2f} {z1*U:.2f}",
                                movedir="-90 0 0", movedistance=str(math.ceil(shutter_door["height_m"] * U)),
                                speed="64", startposition="0", spawnflags="0")
        # Build shutter solid with 6 planes
        pa, pb = seg[0], seg[1]
        dx, dy = pb[0] - pa[0], pb[1] - pa[1]
        segL = math.hypot(dx, dy)
        ux, uy = dx / segL, dy / segL
        vx, vy = -uy, ux
        def spt(s_m, c_m, z_m):
            return Vec((pa[0] + ux * s_m + vx * c_m) * U, (pa[1] + uy * s_m + vy * c_m) * U, z_m * U)
        def mks(p0, p1, p2):
            return Side(vmf, planes=[p0, p1, p2], mat="metal/metalshutters001a", uaxis=UVAxis(1, 0, 0), vaxis=UVAxis(0, -1, 0))
        hz0, hz1 = z1, z1 + shutter_door["height_m"]
        b00, b10, b11, b01 = spt(0, -0.05, hz0), spt(segL, -0.05, hz0), spt(segL, 0.05, hz0), spt(0, 0.05, hz0)
        t00, t10, t11, t01 = spt(0, -0.05, hz1), spt(segL, -0.05, hz1), spt(segL, 0.05, hz1), spt(0, 0.05, hz1)
        sh_ent.solids.append(Solid(vmf, sides=[
            mks(t00, t01, t11), mks(b00, b10, b11), mks(b00, t00, t10),
            mks(b11, t11, t01), mks(b01, t01, t00), mks(b10, t10, t11),
        ]))
        relay = vmf.create_ent("logic_relay", targetname="@ev_ev_shutter")
        relay.add_out(Output("OnTrigger", "atrium-d_shutter_top", "Open"))
        vmf.create_ent("info_player_start", origin=f"{5.5*U:.1f} {5.5*U:.1f} 4")

        vmf_p = tmp / "open_stair.vmf"
        with vmf_p.open("w", encoding="utf-8") as fh:
            vmf.export(fh)
        vsamples.run_vbsp(vmf_p, vbsp, Path(real_g))
        bsp_p = vmf_p.with_suffix(".bsp")

        data = vmap.MapData(bsp_p)
        graph = vlogic.Graph(data)
        sim = vlogic.Sim(data, graph)
        walker = _vf.Walker(SimpleNamespace(dec=lambda k: {"step_max": 18, "walk_drop_max_u": 120, "stand_height": 72, "crouch_height": 36}.get(k, 0)),
                            data, None, lambda x, y: 0 <= x <= 20 * U and 0 <= y <= 20 * U, sim)
        p_lo = np.array([(p_f[0] - fwd[0] * 0.8) * U, (p_f[1] - fwd[1] * 0.8) * U, z0 * U])
        p_hi = np.array([(p_t[0] + fwd[0] * 0.8) * U, (p_t[1] + fwd[1] * 0.8) * U, z1 * U])
        e_lo = walker.floor_near(p_lo, dz=8, stand=True)
        e_hi = walker.floor_near(p_hi, dz=8, stand=True)
        assert e_lo is not None and e_hi is not None, f"端点无承托: {e_lo}, {e_hi}"
        # Shutter closed blocks both directions
        blocked_up = e_hi not in walker.bfs([e_lo], stand_only=True)
        blocked_dn = e_lo not in walker.bfs([e_hi], stand_only=True)
        # Open shutter via relay
        r_ent, = data.named("@ev_ev_shutter")
        sim.fire(r_ent, {"ontrigger"}, "open_single_test")
        walker.reset()
        pass_up = e_hi in walker.bfs([e_lo], stand_only=True)
        pass_dn = e_lo in walker.bfs([e_hi], stand_only=True)
        # Void edge rail on 2F at (10, 14) blocks walking into void (10, 13)
        p_2f_in = np.array([10.0 * U, 14.8 * U, z1 * U])
        p_void = np.array([10.0 * U, 12.8 * U, z1 * U])
        e_2f = walker.floor_near(p_2f_in, dz=8, stand=True)
        # Check that void center doesn't even have 2F floor and rail blocks crossing
        up_2f = walker.bfs([e_2f], stand_only=True) if e_2f else {}
        rail_blocks_void = all(math.hypot(n[0] * 16 - 10.0 * U, n[1] * 16 - 12.8 * U) > 20.0 or n[2] < z1 * U - 20.0 for n in up_2f)
        ok = blocked_up and blocked_dn and pass_up and pass_dn and rail_blocks_void
        print(("OK   " if ok else "FAIL ")
              + f"open_single 真实 VBSP 行走：闭门阻挡({blocked_up}/{blocked_dn}) 开门站姿双向通({pass_up}/{pass_dn}) 挑空栏杆阻挡({rail_blocks_void})")
        bad += 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad


def run() -> int:
    bad = 0
    bad += _test_trim_unit()
    bad += _test_positive_chain()
    bad += _test_negative_cases()
    bad += _test_vbsp_walk()
    return bad
