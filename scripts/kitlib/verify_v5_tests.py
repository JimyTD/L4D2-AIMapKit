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


def run():
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(__import__(__name__)))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run())
