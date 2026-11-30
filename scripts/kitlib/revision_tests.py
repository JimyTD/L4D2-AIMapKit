"""Isolated positive/negative regression samples for the five revision packages."""
from __future__ import annotations

import contextlib
import io
import tempfile
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import closure
import capabilities
import numpy as np
import vmap
import kb
import watercheck


class WaterTests(unittest.TestCase):
    def test_full_column_gap_solid_and_hole(self):
        from shapely.geometry import Polygon
        poly = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
        self.assertFalse(watercheck.missing_column(poly, 0, 10, [solid((0, 0, 0), (10, 10, 10))]))
        self.assertTrue(watercheck.missing_column(poly, 0, 10, []))
        self.assertTrue(watercheck.missing_column(poly, 0, 10, [solid((0, 0, 0), (10, 10, 4)),
                                                               solid((0, 0, 5), (10, 10, 10))]))
        hole = Polygon(poly.exterior.coords, [[(3, 3), (7, 3), (7, 7), (3, 7)]])
        waters = [solid((0, 0, 0), (3, 10, 10)), solid((7, 0, 0), (10, 10, 10)),
                  solid((3, 0, 0), (7, 3, 10)), solid((3, 7, 0), (7, 10, 10))]
        self.assertFalse(watercheck.missing_column(hole, 0, 10, waters))
        self.assertFalse(watercheck.valid_water({"bottom_m": 3, "surface_m": 3}))
        self.assertFalse(watercheck.valid_water({"bottom_m": 0, "surface_m": float("nan")}))
        self.assertTrue(watercheck.valid_water({"bottom_m": 0, "surface_m": 1}))

    def test_sloped_hazard_touch_not_bbox_projection(self):
        shape = solid((0, 0, 0), (100, 100, 110))
        shape.planes = np.vstack([shape.planes, [1, 0, -1, 0], [-1, 0, 1, 10]])
        projection = watercheck.touch_projection(shape, 0)
        self.assertAlmostEqual(projection.area / 10000, .36, places=4)
        # A thin slab touching the established band is valid, no full-height fill.
        thin = watercheck.touch_projection(solid((0, 0, 5), (100, 100, 6)), 0)
        self.assertAlmostEqual(thin.area, 10000)

    def test_hazard_parameters_clients_disabled_and_good(self):
        from collections import defaultdict
        from types import SimpleNamespace
        from verify import Report, check_hazard
        design = SimpleNamespace(ox=0, oy=0, ground0=0, areas={"yard": {"data": {"ground": [
            {"id": "danger", "surface": "hazard", "polys": [[(0, 0), (.254, 0), (.254, .254), (0, .254)]], "elev_m": 0}]}}})
        def exercise(**changes):
            e = defaultdict(str, classname="trigger_hurt", damage="500", damagetype="16384", spawnflags="3", StartDisabled="0")
            e.update(changes)
            md = SimpleNamespace(ents=[e], entity_solids=lambda cls: [(e, [solid((0, 0, 5), (10, 10, 6))])])
            c = SimpleNamespace(rep=Report(), dec=lambda key: [{"id": "hazard", "hazard": {"trigger": "trigger_hurt", "damage": 500, "damagetype": 16384}}])
            check_hazard(c, md, design)
            return c.rep
        self.assertFalse(exercise().findings)
        for bad in ({"spawnflags": "2"}, {"StartDisabled": "1"}, {"damage": "1"}, {"damagetype": "0"}):
            self.assertTrue(exercise(**bad).findings)


class KnowledgeTests(unittest.TestCase):
    def test_default_complete_show_and_unfiltered_index(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            kb.show_cmd(["elevator"])
            kb.list_cmd()
            kb.search_cmd(["可重复呼叫"])
        text = stream.getvalue()
        for expected in ("preconditions:", "procedures:", "variants:", "limitations:", "keys:", "speed", "water_slow_and_lethal"):
            self.assertIn(expected, text)

    def test_adoption_change_ack_deletion_unrelated_and_old_content(self):
        with tempfile.TemporaryDirectory(prefix="kit_kb_revision_") as tmp:
            base = Path(tmp)
            entries = base / "kb"
            entries.mkdir()
            path = entries / "elevator.json"
            original = kb.load_entry("elevator")
            path.write_text(json.dumps(original), encoding="utf-8")
            product = base / "work" / "L01" / "delivery.json"
            product.parent.mkdir(parents=True)
            product.write_text("{}", encoding="utf-8")
            conf = base / "kit.local.json"
            conf.write_text("{}", encoding="utf-8")
            with patch.object(kb, "root", lambda: base), patch.object(kb, "ENTRIES_DIR", entries), \
                    patch.object(kb, "local", lambda: json.loads(conf.read_text(encoding="utf-8"))):
                with contextlib.redirect_stdout(io.StringIO()):
                    kb.adopt_cmd("elevator", "work/L01/delivery.json", "lift", "原版案例", ["已有升降设计"], ["L01", "L02"])
                self.assertEqual(kb.adoption_impacts(), [])
                (entries / "unrelated.json").write_text("{}", encoding="utf-8")
                self.assertEqual(kb.adoption_impacts(), [])
                current = dict(original, variants=["changed variant"])
                path.write_text(json.dumps(current), encoding="utf-8")
                self.assertEqual(len(kb.adoption_impacts()), 1)
                loc = json.loads(conf.read_text(encoding="utf-8"))
                loc["kit_seen"] = "acknowledged-current"
                conf.write_text(json.dumps(loc), encoding="utf-8")
                self.assertEqual(len(kb.adoption_impacts()), 1)
                with contextlib.redirect_stdout(io.StringIO()) as stream:
                    kb.show_cmd(["elevator"], version=kb.content_hash(original), record_path="work/L01/delivery.json")
                    kb.adoption_notice()
                self.assertIn("work/L01/delivery.json", stream.getvalue())
                self.assertIn("L02", stream.getvalue())
                path.unlink()
                self.assertIn("删除", kb.adoption_impacts()[0]["reason"])


def cube_mesh(lo, hi):
    V = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])], float)
    T = np.array([[0, 2, 3], [0, 3, 1], [4, 5, 7], [4, 7, 6], [0, 1, 5], [0, 5, 4],
                  [2, 6, 7], [2, 7, 3], [0, 4, 6], [0, 6, 2], [1, 3, 7], [1, 7, 5]])
    return V, T


def solid(lo, hi):
    lo, hi = np.array(lo, float), np.array(hi, float)
    return vmap.Solid(vmap.axial(lo, hi), lo, hi, vmap.C_SOLID, {})


class CapabilityTests(unittest.TestCase):
    def test_effective_collision_frozen_debris_unknown(self):
        frozen = capabilities.configuration({"classname": "prop_physics", "spawnflags": "8"})
        self.assertTrue(frozen["player"] and frozen["initial_frozen"])
        debris = capabilities.configuration({"classname": "prop_physics", "spawnflags": "4"})
        self.assertFalse(debris["player"])
        self.assertTrue(debris["world"])
        self.assertFalse(capabilities.configuration({"classname": "unknown_prop"})["supported"])
        self.assertFalse(capabilities.configuration({"classname": "prop_dynamic", "solid": "0"})["player"])

    def test_table_local_box_and_filebox(self):
        table = cube_mesh((0, 0, 28), (40, 40, 30))
        good, _, samples = capabilities.surface_gaps(table, [solid((0, 0, 28), (40, 40, 30))], 2)
        self.assertFalse(good)
        self.assertGreater(samples, 0)
        bad, _, _ = capabilities.surface_gaps(table, [solid((0, 0, 0), (40, 40, 60))], 2)
        self.assertTrue(bad)
        box = cube_mesh((0, 0, 30), (10, 10, 42))
        self.assertFalse(capabilities.surface_gaps(box, [solid((0, 0, 30), (10, 10, 42))], 2)[0])
        # A high backboard affects its own XY, not the entire tabletop.
        self.assertFalse(capabilities.surface_gaps(table, [solid((0, 0, 28), (40, 40, 30)),
                                                          solid((0, 39, 30), (40, 40, 60))], 2)[0])

    def test_associated_blocker_not_nearby_wall(self):
        row = {"mesh": cube_mesh((0, 0, 0), (10, 10, 10))}
        wall = {"raw": {"targetname": "wall"}, "model": None, "configuration": {"supported": True, "player": True},
                "collision_shapes": [solid((0, 0, 0), (10, 10, 10))], "id": "brush:1"}
        self.assertFalse(capabilities.replacement_shapes(row, [row, wall], "room", "object")[0])
        wall["raw"]["targetname"] = "room-object_collision"
        self.assertTrue(capabilities.replacement_shapes(row, [row, wall], "room", "object")[0])
        wall["collision_shapes"] = [solid((0, 0, 0), (5, 5, 5))]
        self.assertFalse(capabilities.replacement_shapes(row, [row, wall], "room", "object")[0])

    def test_volumetric_nocollision_missing_phy_and_planar_sticker(self):
        from types import SimpleNamespace
        from verify import Report
        def exercise(mesh, shapes, parse="rigid_lod0", solid_mode="0"):
            row = {"id": "static:0", "raw": {"classname": "prop_static", "solid": solid_mode},
                   "model": "models/sample.mdl", "origin": np.zeros(3), "mesh": mesh,
                   "parse_support": parse, "collision_shapes": shapes, "collision_precision": "PHY",
                   "configuration": capabilities.configuration({"classname": "prop_static", "solid": solid_mode})}
            c = SimpleNamespace(rep=Report(), dec=lambda k: 2)
            capabilities.check(c, SimpleNamespace(object_inventory=lambda: [row]), None)
            return c.rep
        furniture = cube_mesh((0, 0, 0), (40, 40, 30))
        self.assertTrue(exercise(furniture, []).findings)
        self.assertTrue(exercise(furniture, [], solid_mode="6").findings)
        unknown = exercise(furniture, [], parse="unsupported_mesh")
        self.assertTrue(unknown.coverage["A5"])
        sticker = (np.array([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]], float),
                   np.array([[0, 1, 2], [0, 2, 3]]))
        self.assertFalse(exercise(sticker, []).findings)


class ClosureTests(unittest.TestCase):
    def test_material_and_script_transitive(self):
        files = {"materials/a.vmt": b'LightmappedGeneric { "$basetexture" "a" }',
                 "materials/a.vtf": b"texture", "scripts/vscripts/a.nut": b'IncludeScript("b")',
                 "scripts/vscripts/b.nut": b"// complete literal entry"}
        good = closure.Closure([closure.Layer("addon", files)])
        self.assertEqual(good.walk([("materials/a.vmt", "root", False),
                                   ("scripts/vscripts/a.nut", "root", False)])["status"], "static_closure_pass")
        for missing in ("materials/a.vtf", "scripts/vscripts/b.nut"):
            bad = closure.Closure([closure.Layer("addon", {k: v for k, v in files.items() if k != missing})])
            self.assertEqual(bad.walk([("materials/a.vmt", "root", False),
                                      ("scripts/vscripts/a.nut", "root", False)])["status"], "fail")

    def test_model_companions_and_optional_phy(self):
        def deps(p, data, read):
            return ([("models/a.vvd", "companion", False), ("models/a.dx90.vtx", "companion", False)]
                    if p.endswith(".mdl") else []), []
        files = {"models/a.mdl": b"mdl", "models/a.vvd": b"vvd", "models/a.dx90.vtx": b"vtx"}
        with patch.object(closure, "dependencies", deps):
            good = closure.Closure([closure.Layer("addon", files)])
            self.assertEqual(good.walk([("models/a.mdl", "root", False)])["status"], "static_closure_pass")
            bad = closure.Closure([closure.Layer("addon", {k: v for k, v in files.items() if not k.endswith(".vvd")})])
            self.assertEqual(bad.walk([("models/a.mdl", "root", False)])["status"], "fail")
            phy = closure.Closure([closure.Layer("addon", files)])
            self.assertEqual(phy.walk([("models/a.mdl", "root", True)])["status"], "fail")
            mixed = closure.Closure([closure.Layer("addon", {"models/a.mdl": b"mdl"}),
                                     closure.Layer("vanilla:base", files)])
            self.assertEqual(mixed.walk([("models/a.mdl", "root", False)])["status"], "fail")

    def test_dev_cannot_mask_validation_and_dynamic_public(self):
        addon = closure.Layer("addon", {"scripts/vscripts/a.nut": b'IncludeScript(prefix + "b")'})
        walker = closure.Closure([addon])
        self.assertEqual(walker.walk([("scripts/vscripts/a.nut", "root", False)])["status"], "covered_static_pass")
        dev = closure.Layer("development:raw", {"materials/a.vtf": b"dev"})
        self.assertIsNotNone(closure.Closure([addon, dev]).resolve("materials/a.vtf")[0])
        self.assertIsNone(walker.resolve("materials/a.vtf")[0])

    def test_actual_archive_content_and_vanilla_lock(self):
        from srctools.vpk import VPK
        with tempfile.TemporaryDirectory(prefix="kit_revision_") as tmp:
            p = Path(tmp) / "sample.vpk"
            with VPK(p, mode="w") as vp:
                vp.add_file("materials/a.vmt", b'LightmappedGeneric { "$basetexture" "a" }')
                vp.add_file("materials/a.vtf", b"texture")
            layer = closure.archive_layer(p, "vanilla:sample")
            cfg = {"vanilla_layers": [{"id": "sample", "path": str(p), "sha256": layer.identity["sha256"],
                                       "provenance": "fictional test archive"}]}
            self.assertEqual(len(closure.locked_vanilla(cfg)), 1)
            self.assertEqual(closure.Closure([layer]).walk([("materials/a.vmt", "root", False)])["status"], "static_closure_pass")
            cfg["vanilla_layers"][0]["sha256"] = "changed"
            with self.assertRaises(closure.KitError):
                closure.locked_vanilla(cfg)


def run():
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(__import__(__name__)))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run())
