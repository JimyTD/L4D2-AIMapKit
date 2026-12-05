"""Positive and negative compiled-BSP regressions for I1 large-area search limit (250k columns) and conservative uncovered semantics."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import checkcontract
import vdesign
import verify
import vlogic
import vmap
import vsamples
from project import game_dir


U = 0.0254


def _m(x_u, y_u):
    return [x_u * U, y_u * U]


class I1LargeAreaTests(unittest.TestCase):
    @staticmethod
    def _ctx():
        values = {
            "walk_corridor_m": 1.5,
            "step_max": 18,
            "walk_drop_max_u": 128,
            "ground_types": [
                {"id": "road", "walkable": True},
                {"id": "water", "walkable": False},
            ],
        }
        return SimpleNamespace(rep=verify.Report(), dec=values.__getitem__)

    @staticmethod
    def _spec(area_u, ground_u, objects, extra_areas=None):
        area_m = [_m(x, y) for x, y in area_u]
        ground_m = [[_m(x, y) for x, y in poly] for poly in ground_u]
        areas = [{
            "id": "yard",
            "data": {
                "area": area_m,
                "route": {"main": [_m(-3200, 0), _m(-2200, 0)]},
                "ground": [{"surface": "road", "polys": ground_m, "elev_m": 0}],
                "objects": objects,
            },
        }]
        if extra_areas:
            areas.extend(extra_areas)
        return {
            "layout": {"origin_m": [0, 0]},
            "structures": [],
            "events": [],
            "start_room": {"piece": "yard", "room": _m(-3200, 0)},
            "end_room": {"piece": "yard", "room": _m(-2200, 0)},
            "areas": areas,
        }

    @classmethod
    def _compile_map(cls, tmp: Path, name: str, crouch_gap_u: int):
        m = vsamples.Map()
        # Main walkable west hall: x in [-3600, -1200], y in [-600, 1800], floor at z=0
        m.box((-3616, -616, -16), (3616, 1816, 0))
        # Pit under btn_far around (2500, -1400) -> instead put btn_far outside floor at y=-1600 where floor ends at y=-616,
        # and give it a narrow 16u pedestal at (2500, -1600) with no floor within 150u around it.
        # Add ceiling over the main hall and east hall
        m.box((-3616, -1816, 192), (3616, 1816, 208))
        # Outer walls enclosing [-3600, 3600] x [-600, 1800]
        m.box((-3616, -616, 0), (-3600, 1816, 192))
        m.box((3600, -616, 0), (3616, 1816, 192))
        m.box((-3600, -616, 0), (3600, -600, 192))
        m.box((-3600, 1800, 0), (3600, 1816, 192))

        # Divider wall at x = -1200 separating start/main route from the east buttons;
        # only passage is a low opening at y in [1400, 1600] with top z = crouch_gap_u (44u allows ducking 36u, blocks standing 72u; 24u blocks both).
        m.box((-1232, -600, 0), (-1200, 1400, 192))
        m.box((-1232, 1600, 0), (-1200, 1800, 192))
        m.box((-1232, 1400, crouch_gap_u), (-1200, 1600, 192))

        # Keep east zone mostly solid filler except a clear L-corridor to btn_crouch and btn_occluded so BFS stays fast
        m.box((-1200, -600, 0), (2200, 1200, 192))

        m.ent("info_player_start", origin="-3200 0 8")

        # 1. Reachable via crouch passage: btn_crouch at (2500, 500, 56)
        b_ok = m.ent("func_button", targetname="yard-btn_crouch", origin="2500 500 56", spawnflags="1025")
        m.box((2496, 496, 48), (2504, 504, 64), mat="tools/toolsnodraw", ent=b_ok)

        # 2. Sight-occluded button: btn_occluded at (2500, -200, 56) surrounded by 4 solid walls
        b_occ = m.ent("func_button", targetname="yard-btn_occluded", origin="2500 -200 56", spawnflags="1025")
        m.box((2496, -204, 48), (2504, -196, 64), mat="tools/toolsnodraw", ent=b_occ)
        for lo, hi in [
            ((2480, -220, 0), (2492, -180, 192)),
            ((2508, -220, 0), (2520, -180, 192)),
            ((2492, -220, 0), (2508, -208, 192)),
            ((2492, -192, 0), (2508, -180, 192)),
        ]:
            m.box(lo, hi)

        # 3. Sealed behind solid wall: btn_wall at (3100, 500, 56) inside a closed box room
        b_wall = m.ent("func_button", targetname="yard-btn_wall", origin="3100 500 56", spawnflags="1025")
        m.box((3096, 496, 48), (3104, 504, 64), mat="tools/toolsnodraw", ent=b_wall)
        for lo, hi in [
            ((2960, 360, 0), (2980, 640, 192)),
            ((3220, 360, 0), (3240, 640, 192)),
            ((2980, 360, 0), (3220, 380, 192)),
            ((2980, 620, 0), (3220, 640, 192)),
        ]:
            m.box(lo, hi)

        # 4. Beyond 96u use radius from any reachable floor: btn_far at (2500, -900, 56) outside south wall (wall at y=-600, distance 300u > 96u)
        b_far = m.ent("func_button", targetname="yard-btn_far", origin="2500 -900 56", spawnflags="1025")
        m.box((2496, -904, 48), (2504, -896, 64), mat="tools/toolsnodraw", ent=b_far)

        # 5. Button right inside the existing main-route corridor: btn_near at (-2400, 40, 56)
        b_near = m.ent("func_button", targetname="yard-btn_near", origin="-2400 40 56", spawnflags="1025")
        m.box((-2404, 36, 48), (-2396, 44, 64), mat="tools/toolsnodraw", ent=b_near)

        # 6. Small separate area button: gate-btn_gate at (-3400, 40, 56)
        b_gate = m.ent("func_button", targetname="gate-btn_gate", origin="-3400 40 56", spawnflags="1025")
        m.box((-3404, 36, 48), (-3396, 44, 64), mat="tools/toolsnodraw", ent=b_gate)

        vmf_path = tmp / f"{name}.vmf"
        with vmf_path.open("w", encoding="utf-8") as f:
            m.v.export(f)
        g = game_dir()
        bsp = vsamples.run_vbsp(vmf_path, g / "bin/vbsp.exe", g)
        if not bsp.is_file():
            raise AssertionError(vmf_path.with_suffix(".log").read_text(encoding="utf-8", errors="ignore")[-1500:])
        return vmap.MapData(bsp)

    def _run_case(self, md, area_u, ground_u, objects, extra_areas=None):
        spec = self._spec(area_u, ground_u, objects, extra_areas=extra_areas)
        design = vdesign.Design(spec, [])
        ctx = self._ctx()
        graph = vlogic.Graph(md)
        W, reach, sim, log, start = verify.play(ctx, md, design, graph)
        verify.check_interact(ctx, md, design, W, reach, sim, graph)
        return ctx.rep, W, reach, log

    def test_compiled_bsp_mid_tier_over_limit_and_audit(self):
        g = game_dir()
        if not g or not Path(g, "bin", "vbsp.exe").exists():
            self.skipTest("missing game vbsp.exe")

        # Mid-tier area: 8000u x 4000u = 32,000,000 u^2 = 222,222.22 cols (between 150k and 250k)
        mid_area = [(-4000, -2000), (4000, -2000), (4000, 2000), (-4000, 2000)]
        # Over-limit area: 9000u x 4200u = 37,800,000 u^2 = 262,500.00 cols (> 250k)
        over_area = [(-4500, -2100), (4500, -2100), (4500, 2100), (-4500, 2100)]

        with tempfile.TemporaryDirectory(prefix="kit_i1_250k_") as tmp_s:
            tmp = Path(tmp_s)
            md_ok = self._compile_map(tmp, "mid_crouch_ok", crouch_gap_u=44)
            md_blocked = self._compile_map(tmp, "mid_crouch_blocked", crouch_gap_u=24)

            # 1. Mid-tier (222k cols) positive: reaches btn_crouch only via 44u crouch opening
            rep, W, reach, log = self._run_case(
                md_ok, mid_area, [mid_area],
                [{"id": "btn_crouch", "kind": "button", "at": _m(2500, 500), "z_m": 56 * U}],
            )
            res = checkcontract.result("I1", rep)
            self.assertEqual(res["state"], "pass", res)
            self.assertEqual((res["applicable"], res["covered"], res["uncovered"]), (1, 1, 0))
            self.assertTrue(any(e["targetname"] == "yard-btn_crouch" for kind, e in log if kind == "use"))

            # Same mid-tier design on BSP where crouch opening is lowered to 24u (too low even to duck) -> FAIL
            rep_blk, _, _, _ = self._run_case(
                md_blocked, mid_area, [mid_area],
                [{"id": "btn_crouch", "kind": "button", "at": _m(2500, 500), "z_m": 56 * U}],
            )
            res_blk = checkcontract.result("I1", rep_blk)
            self.assertEqual(res_blk["state"], "fail", res_blk)
            self.assertEqual((res_blk["applicable"], res_blk["covered"], res_blk["uncovered"]), (1, 1, 0))

            # 2. Mid-tier negative cases: wall-blocked, sight-occluded, >96u out of reach, missing button
            for oid, expect_covering in (("btn_wall", False), ("btn_occluded", True), ("btn_far", False), ("btn_missing", False)):
                with self.subTest(mid_fail=oid):
                    rep_f, _, _, _ = self._run_case(
                        md_ok, mid_area, [mid_area],
                        [{"id": oid, "kind": "button", "at": _m(2500, 500), "z_m": 56 * U}],
                    )
                    res_f = checkcontract.result("I1", rep_f)
                    self.assertEqual(res_f["state"], "fail", res_f)
                    self.assertEqual((res_f["applicable"], res_f["covered"], res_f["uncovered"]), (1, 1, 0))
                    if expect_covering:
                        self.assertTrue(res_f["evidence"][0].get("covering"), res_f["evidence"][0])

            # 3. Over-limit (>250k) and empty ground: unreachable button stays conservatively uncovered only (no FAIL)
            for tag, ground in (("over_250k", [over_area]), ("empty_ground", [])):
                with self.subTest(uncovered_only=tag):
                    rep_u, _, _, _ = self._run_case(
                        md_ok, over_area, ground,
                        [{"id": "btn_crouch", "kind": "button", "at": _m(2500, 500), "z_m": 56 * U}],
                    )
                    res_u = checkcontract.result("I1", rep_u)
                    self.assertEqual(res_u["state"], "unsupported", res_u)
                    self.assertEqual((res_u["applicable"], res_u["covered"], res_u["uncovered"]), (1, 0, 1))
                    self.assertEqual(res_u["evidence"], [])
                    self.assertEqual(len(res_u["reasons"]), 1)

            # 4. Over-limit + missing button simultaneously: independent FAIL AND conservative uncovered preserved
            rep_both, _, _, _ = self._run_case(
                md_ok, over_area, [over_area],
                [{"id": "btn_missing", "kind": "button", "at": _m(2500, 500), "z_m": 56 * U}],
            )
            res_both = checkcontract.result("I1", rep_both)
            self.assertEqual(res_both["state"], "fail", res_both)
            self.assertEqual((res_both["applicable"], res_both["covered"], res_both["uncovered"]), (1, 0, 1))
            self.assertEqual(len(res_both["evidence"]), 1)
            self.assertIn("没有按约定命名的按钮", res_both["evidence"][0]["what"])
            self.assertEqual(len(res_both["reasons"]), 1)
            self.assertIn("250000", res_both["reasons"][0]["reason"])

            # 5. Over-limit + usable button inside existing searched domain (main route):
            # play() uses it normally, no FAIL reported, conservative uncovered still preserved.
            rep_near, _, _, log_near = self._run_case(
                md_ok, over_area, [over_area],
                [{"id": "btn_near", "kind": "button", "at": _m(-2400, 40), "z_m": 56 * U}],
            )
            res_near = checkcontract.result("I1", rep_near)
            self.assertTrue(any(e["targetname"] == "yard-btn_near" for kind, e in log_near if kind == "use"))
            self.assertEqual(res_near["state"], "unsupported", res_near)
            self.assertEqual((res_near["applicable"], res_near["covered"], res_near["uncovered"]), (1, 0, 1))
            self.assertEqual(res_near["evidence"], [])
            self.assertEqual(len(res_near["reasons"]), 1)

            # 6. Mixed multi-area audit consistency: one covered area + one over-limit missing button
            gate_poly = [(-3500, -100), (-3200, -100), (-3200, 100), (-3500, 100)]
            gate_area = {
                "id": "gate",
                "data": {
                    "area": [_m(x, y) for x, y in gate_poly],
                    "route": {"main": [_m(-3400, 0), _m(-3200, 0)]},
                    "ground": [{"surface": "road", "polys": [[_m(x, y) for x, y in gate_poly]], "elev_m": 0}],
                    "objects": [{"id": "btn_gate", "kind": "button", "at": _m(-3400, 40), "z_m": 56 * U}],
                },
            }
            rep_mix, _, _, _ = self._run_case(
                md_ok, over_area, [over_area],
                [{"id": "btn_missing", "kind": "button", "at": _m(2500, 500), "z_m": 56 * U}],
                extra_areas=[gate_area],
            )
            res_mix = checkcontract.result("I1", rep_mix)
            self.assertEqual(res_mix["state"], "fail", res_mix)
            self.assertEqual((res_mix["applicable"], res_mix["covered"], res_mix["uncovered"]), (2, 1, 1))
            self.assertEqual(len(res_mix["evidence"]), 1)
            self.assertEqual(len(res_mix["reasons"]), 1)

    def test_exact_250000_column_cap_boundary(self):
        width_u = 7200.0
        for cols, expect_uncovered in ((249999.0, False), (250000.0, False), (250001.0, True)):
            with self.subTest(cols=cols):
                height_u = cols * (verify.Walker.GRID ** 2) / width_u
                poly = [(0.0, 0.0), (width_u, 0.0), (width_u, height_u), (0.0, height_u)]
                spec = self._spec(poly, [poly], [{"id": "btn", "kind": "button", "at": _m(100, 100), "z_m": 1.0}])
                ctx = self._ctx()
                verify.build_region(vdesign.Design(spec, []), ctx)
                self.assertEqual(bool(ctx.rep.coverage.get("I1")), expect_uncovered)


def run():
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(__import__(__name__)))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run())
