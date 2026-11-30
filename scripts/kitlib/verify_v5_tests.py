"""Positive and negative regressions for the approved v5 verify fixes."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from srctools.vmf import VMF
import verify
import checkcontract
import vmap
import vlogic
import io
import zipfile
import tempfile
from pathlib import Path
import vdesign
import vsamples
from project import game_dir


class ClutterTests(unittest.TestCase):
    def check(self, obj, cls=None, reachable=True):
        vmf = VMF()
        if cls:
            vmf.create_ent(cls, targetname="yard-block", origin="0 0 48")
        md = SimpleNamespace(ents=list(vmf.entities), solids=lambda: [])
        design = SimpleNamespace(objects=lambda: [("yard/object/-/block", "yard", obj, np.array([0, 0, 48]), None)])
        ctx = SimpleNamespace(rep=verify.Report())
        with patch.object(verify, "use_from", return_value=(0, 0, 0) if reachable else None):
            verify.check_interact(ctx, md, design, None, {}, SimpleNamespace(unlocked=set()), None)
        verify.check_entities(ctx, md, design)
        return ctx.rep

    def test_breakable_fires_checked_by_e1_only(self):
        obj = {"id": "block", "kind": "clutter_block", "breakable": True, "fires": ["clear"], "what": "按推按钮"}
        rep = self.check(obj, "func_breakable")
        self.assertNotIn("I1", rep.counts)
        self.assertEqual(checkcontract.result("E1", rep)["state"], "pass")
        for cls in (None, "prop_static", "func_button"):
            with self.subTest(cls=cls):
                rep = self.check(obj, cls)
                self.assertNotIn("I1", rep.counts)
                self.assertEqual(checkcontract.result("E1", rep)["state"], "fail")

    def test_push_clutter_still_requires_usable(self):
        obj = {"id": "block", "kind": "clutter_block", "fires": ["clear"], "what": "打破"}
        self.assertEqual(checkcontract.result("I1", self.check(obj, "func_button"))["state"], "pass")
        self.assertEqual(checkcontract.result("I1", self.check(obj, "prop_static"))["state"], "fail")
        self.assertFalse(verify.needs_use({"kind": "clutter_block"}))
        self.assertTrue(verify.needs_use({"kind": "button", "breakable": True}))


class MeleeTests(unittest.TestCase):
    def setUp(self):
        self.archive = zipfile.ZipFile(io.BytesIO(), "w")
        self.addCleanup(self.archive.close)
        self.content = vmap.Content(SimpleNamespace(pakfile=self.archive))
        self.vmf = VMF()

    def ent(self, name):
        return self.vmf.create_ent("weapon_melee_spawn", melee_weapon=name, origin="0 0 0", spawnflags="2")

    def support(self, ent, floor=0):
        lo, hi = np.array([-100, -100, -32.]), np.array([100, 100, float(floor)])
        solid = vmap.Solid(vmap.axial(lo, hi), lo, hi, vmap.C_SOLID, {"kind": "brush", "materials": ["concrete/floor"]})
        md = SimpleNamespace(content=self.content, ents=[ent], visible_models=lambda: [], displacements=lambda: [],
                             solids=lambda: [solid])
        ctx = SimpleNamespace(rep=verify.Report(), dec=lambda k: 2)
        verify.check_supply_support(ctx, md, None)
        return ctx.rep

    def test_three_real_models_rest_and_sunk(self):
        for name in ("crowbar", "electric_guitar", "frying_pan"):
            with self.subTest(name=name):
                ent = self.ent(name)
                model, reason = verify.melee_model(SimpleNamespace(content=self.content), ent)
                self.assertFalse(reason)
                self.assertIn(name, model)
                mi = self.content.model(model)
                self.assertIsNotNone(mi)
                self.assertNotIn("broken", mi)
                verts, tris = mi["mesh"]
                ent["angles"] = "0 37 25"
                bottom = (verts @ vmap.rot(ent["angles"]))[np.unique(tris), 2].min()
                ent["origin"] = f"0 0 {-bottom}"
                self.assertEqual(checkcontract.result("S2", self.support(ent))["state"], "pass")
                ent["origin"] = f"0 0 {-bottom - 8}"
                self.assertEqual(checkcontract.result("S2", self.support(ent))["state"], "fail")

    def test_unknown_random_multiple_and_missing_default_uncovered(self):
        for name in ("unknown_melee_fixture", "any", "random", "crowbar,electric_guitar", ""):
            with self.subTest(name=name):
                rep = self.support(self.ent(name))
                row = checkcontract.result("S2", rep)
                self.assertEqual(row["state"], "unsupported")
                self.assertTrue(row["reasons"])
        self.assertEqual(vlogic.fgd()["weapon_melee_spawn"].kv["melee_weapon"].default, "any")

    def test_missing_script_model_or_mesh_uncovered(self):
        ent = self.ent("crowbar")
        for data in (None, b'MeleeWeaponData { "viewmodel" "x.mdl" }', b'MeleeWeaponData {'):
            with self.subTest(data=data), patch.object(self.content, "read", return_value=data):
                self.assertEqual(checkcontract.result("S2", self.support(ent))["state"], "unsupported")
        for model in (None, {"broken": "fixture"}, {"mesh": (np.empty((0, 3)), np.empty((0, 3), int))}):
            with self.subTest(model=model), patch.object(self.content, "model", return_value=model):
                self.assertEqual(checkcontract.result("S2", self.support(ent))["state"], "unsupported")


class InteractionRegionTests(unittest.TestCase):
    @staticmethod
    def spec():
        m = lambda x, y: [x * .0254, y * .0254]
        area = [m(0, 0), m(1200, 0), m(1200, 1200), m(0, 1200)]
        return {"layout": {"origin_m": [0, 0]}, "structures": [], "events": [],
                "start_room": {"piece": "yard", "room": m(120, 200)},
                "end_room": {"piece": "yard", "room": m(350, 200)},
                "areas": [{"id": "yard", "data": {"area": area,
                    "route": {"main": [m(120, 200), m(350, 200)], "must_reach": {"detour": m(400, 1000)}},
                    "ground": [{"surface": "road", "polys": [area], "elev_m": 0}],
                    "objects": [{"id": "button", "kind": "button", "at": m(900, 400), "z_m": 56 * .0254}]}}]}

    @staticmethod
    def ctx():
        values = {"walk_corridor_m": 1.5, "step_max": 18, "walk_drop_max_u": 128,
                  "ground_types": [{"id": "road", "walkable": True}, {"id": "water", "walkable": False}]}
        return SimpleNamespace(rep=verify.Report(), dec=values.__getitem__)

    def build(self, tmp, blocked):
        m = vsamples.Map()
        m.box((-16, -16, -16), (1216, 1216, 0))
        m.box((-16, -16, 192), (1216, 1216, 208))
        for lo, hi in [((-16, -16, 0), (0, 1216, 192)), ((1200, -16, 0), (1216, 1216, 192)),
                       ((0, -16, 0), (1200, 0, 192)), ((0, 1200, 0), (1200, 1216, 192)),
                       ((500, 0, 0), (532, 900, 192))]:
            m.box(lo, hi)
        m.ent("info_player_start", origin="120 200 8")
        b = m.ent("func_button", targetname="yard-button", origin="900 400 56", spawnflags="1025")
        m.box((896, 396, 48), (904, 404, 64), mat="tools/toolsnodraw", ent=b)
        if blocked:
            m.box((820, 320, 0), (980, 480, 192))
        path = Path(tmp) / ("blocked.vmf" if blocked else "detour.vmf")
        with path.open("w", encoding="utf-8") as f:
            m.v.export(f)
        g = game_dir()
        bsp = vsamples.run_vbsp(path, g / "bin/vbsp.exe", g)
        self.assertTrue(bsp.is_file(), path.with_suffix(".log").read_text()[-1500:])
        return vmap.MapData(bsp)

    def test_real_bsp_detour_pass_and_sealed_button_fail(self):
        with tempfile.TemporaryDirectory(prefix="kit_v5_i1_") as tmp:
            for blocked, expected in ((False, "pass"), (True, "fail")):
                with self.subTest(blocked=blocked):
                    md = self.build(tmp, blocked)
                    design = vdesign.Design(self.spec(), [])
                    ctx = self.ctx()
                    # The old domain excludes the button's usable positions.
                    old = self.spec()
                    old["areas"][0]["data"]["objects"] = []
                    _, reg = verify.build_region(vdesign.Design(old, []), self.ctx())
                    from shapely.geometry import Point
                    self.assertGreater(reg.distance(Point(900, 400)), verify.USE_RADIUS)
                    graph = vlogic.Graph(md)
                    W, reach, sim, log, start = verify.play(ctx, md, design, graph)
                    verify.check_interact(ctx, md, design, W, reach, sim, graph)
                    self.assertEqual(checkcontract.result("I1", ctx.rep)["state"], expected)
                    if not blocked:
                        self.assertTrue(any(n[1] * W.GRID > 900 for n in reach))
                    # A structure enclosing the original space retains the same I1 result.
                    sp = self.spec()
                    obj = sp["areas"][0]["data"]["objects"].pop()
                    obj["level"] = 1
                    sp["structures"] = [{"id": "room", "origin_hammer": [0, 0, 0], "angles_hammer": [0, 0, 0],
                        "data": {"objects": [obj], "floors": [{"level": 1, "elevation_m": 0, "height_m": 4.9,
                        "spaces": [{"id": "space", "poly_m": sp["areas"][0]["data"]["area"]}]}]}}]
                    for e in md.ents:
                        if e["classname"] == "func_button":
                            e["targetname"] = "room-button"
                    d2, c2 = vdesign.Design(sp, []), self.ctx()
                    g2 = vlogic.Graph(md)
                    w2, r2, s2, _, _ = verify.play(c2, md, d2, g2)
                    verify.check_interact(c2, md, d2, w2, r2, s2, g2)
                    self.assertEqual(checkcontract.result("I1", c2.rep)["state"], expected)

    def test_holes_nonwalkable_unrelated_areas_and_limits(self):
        sp = self.spec()
        data = sp["areas"][0]["data"]
        hole = [[20, 20], [25, 20], [25, 25], [20, 25]]
        data["ground"][0]["polys"] = [{"shell": data["area"], "holes": [hole]}]
        data["ground"].append({"surface": "water", "polys": [hole]})
        sp["areas"].append({"id": "other", "data": {"area": [[50, 50], [60, 50], [60, 60], [50, 60]],
                                                   "ground": [{"surface": "road", "polys": [[[50, 50], [60, 50], [60, 60], [50, 60]]]}]}})
        contains, _ = verify.build_region(vdesign.Design(sp, []), self.ctx())
        self.assertFalse(contains(22 / .0254, 22 / .0254))
        self.assertFalse(contains(55 / .0254, 55 / .0254))
        for bad in ([], [{"surface": "road", "polys": [[[0, 0], [500, 0], [500, 500], [0, 500]]]}]):
            ctx = self.ctx()
            data["ground"] = bad
            data["area"] = [[0, 0], [500, 0], [500, 500], [0, 500]]
            verify.build_region(vdesign.Design(sp, []), ctx)
            self.assertEqual(checkcontract.result("I1", ctx.rep)["state"], "unsupported")


def run():
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(__import__(__name__)))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run())
