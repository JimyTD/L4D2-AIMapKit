"""Isolated positive/negative regression samples for Kit revisions."""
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
import nav
import checkcontract
import runtimeproof


class NavTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="kit_nav_revision_")
        self.base = Path(self.temp.name)
        self.proj, self.game = self.base / "project", self.base / "game"
        self.proj.mkdir()
        self.game.mkdir()
        self.maps = self.game / "left4dead2" / "maps"
        build = self.proj / "build" / "L01"
        build.mkdir(parents=True)
        (build / "sample_c1m1.bsp").write_bytes(b"BSP-one")
        self.patch = patch.object(nav, "root", lambda: self.proj)
        self.patch.start()
        self.stream = contextlib.redirect_stdout(io.StringIO())
        self.stream.__enter__()

    def tearDown(self):
        self.stream.__exit__(None, None, None)
        self.patch.stop()
        self.temp.cleanup()

    def stage(self, **kwargs):
        return nav.stage(1, str(self.game), **kwargs)

    def collect(self, **kwargs):
        return nav.collect(1, str(self.game), **kwargs)

    def test_ascii_views_cfg_stage_copies_exact_bytes(self):
        src = self.proj / "build/L01/views/sample_c1m1_views.cfg"
        src.parent.mkdir()
        data = b'// ASCII comment\r\nsetpos 1 2 3\r\nbind "v" "exec sample_c1m1_views"\r\n'
        src.write_bytes(data)
        self.assertEqual(self.stage(), 0)
        dst = self.game / "left4dead2/cfg" / src.name
        self.assertEqual(dst.read_bytes(), data)
        self.assertEqual(src.read_bytes(), data)
        self.assertEqual(list(dst.parent.glob("*.tmp")), [])

    def test_non_ascii_views_cfg_stage_refuses_without_cfg_artifact(self):
        src = self.proj / "build/L01/views/sample_c1m1_views.cfg"
        src.parent.mkdir()
        data = b'// ' + "注释".encode("utf-8") + b'\nexec sample_c1m1_views\n'
        src.write_bytes(data)
        with self.assertRaises(nav.KitError) as caught:
            self.stage()
        self.assertIn(str(src), str(caught.exception))
        self.assertIn("偏移 3（从 0 开始）", str(caught.exception))
        self.assertIn("0xE6", str(caught.exception))
        self.assertEqual(src.read_bytes(), data)
        self.assertFalse((self.game / "left4dead2/cfg").exists())

    def test_non_ascii_views_cfg_preserves_existing_target(self):
        src = self.proj / "build/L01/sample_c1m1_views.cfg"
        dst = self.game / "left4dead2/cfg" / src.name
        dst.parent.mkdir(parents=True)
        dst.write_bytes(b"original target\n")
        for data, offset in ((b"\xef\xbb\xbfsetpos 1 2 3", 0),
                             (b"setpos 1 2 3\n\xff", 13),
                             ("setpos 1 2 3".encode("utf-16"), 0)):
            with self.subTest(data=data):
                src.write_bytes(data)
                with self.assertRaises(nav.KitError) as caught:
                    nav._copy_views_cfg(1, "sample_c1m1", self.game)
                self.assertIn(f"偏移 {offset}（从 0 开始）", str(caught.exception))
                self.assertEqual(dst.read_bytes(), b"original target\n")
                self.assertEqual(src.read_bytes(), data)
                self.assertEqual(sorted(p.name for p in dst.parent.iterdir()), [dst.name])

    def test_ascii_views_cfg_fallback_and_missing_file(self):
        self.assertIsNone(nav._copy_views_cfg(1, "sample_c1m1", self.game))
        self.assertFalse((self.game / "left4dead2/cfg").exists())
        src = self.proj / "build/L01/views/other_views.cfg"
        src.parent.mkdir()
        src.write_bytes(b"setpos 4 5 6\n")
        dst = nav._copy_views_cfg(1, "sample_c1m1", self.game)
        self.assertEqual(dst.name, src.name)
        self.assertEqual(dst.read_bytes(), src.read_bytes())

    def test_ascii_views_cfg_failed_replace_leaves_no_partial_file(self):
        src = self.proj / "build/L01/sample_c1m1_views.cfg"
        src.write_bytes(b"setpos 1 2 3\n")
        dst = self.game / "left4dead2/cfg" / src.name
        dst.parent.mkdir(parents=True)
        dst.write_bytes(b"original target\n")
        with patch.object(nav.os, "replace", side_effect=OSError("sample locked target")):
            with self.assertRaises(OSError):
                nav._copy_views_cfg(1, "sample_c1m1", self.game)
        self.assertEqual(dst.read_bytes(), b"original target\n")
        self.assertEqual(sorted(p.name for p in dst.parent.iterdir()), [dst.name])

    def test_edited_nav_collect_build_rename_and_target_binding(self):
        self.stage()
        (self.maps / "sample_c1m1.nav").write_bytes(b"NAV-edited")
        (self.proj / "build/L01/sample_c1m1.bsp").rename(self.proj / "build/L01/new_c1m1.bsp")
        self.assertEqual(self.collect(), 0)
        self.assertEqual((self.proj / "nav/sample_c1m1.nav").read_bytes(), b"NAV-edited")
        self.assertFalse((self.maps / "sample_c1m1.bsp").exists())
        self.assertEqual(json.loads(nav._project_manifest(1).read_text(encoding="utf-8"))["state"], "cleaned")

    def test_explicit_package_overrides_old_build_and_nav_selection(self):
        from srctools.vpk import VPK
        vp = self.base / "new.vpk"
        with VPK(vp, mode="w") as v:
            v.add_file("missions/sample.txt", b'"1" { "Map" "new_c1m1" }')
            v.add_file("maps/new_c1m1.bsp", b"NEW-package-BSP")
            v.add_file("maps/new_c1m1.nav", b"PACKAGE-NAV")
        (self.proj / "nav").mkdir()
        (self.proj / "nav/new_c1m1.nav").write_bytes(b"REPO-NAV")
        with self.assertRaises(nav.KitError):
            self.stage(vpk_arg=str(vp))
        self.stage(vpk_arg=str(vp), nav_source="vpk")
        self.assertEqual((self.maps / "new_c1m1.bsp").read_bytes(), b"NEW-package-BSP")
        self.assertEqual((self.maps / "new_c1m1.nav").read_bytes(), b"PACKAGE-NAV")

    def test_explicit_missing_map_no_fallback_and_same_map_different_bsp(self):
        from srctools.vpk import VPK
        vp = self.base / "new.vpk"
        with VPK(vp, mode="w") as v:
            v.add_file("maps/other.bsp", b"OTHER")
        with self.assertRaises(nav.KitError):
            self.stage(vpk_arg=str(vp))
        with VPK(vp, mode="w") as v:
            v.add_file("maps/sample_c1m1.bsp", b"NEW-same-map")
        self.stage(vpk_arg=str(vp))
        self.assertEqual((self.maps / "sample_c1m1.bsp").read_bytes(), b"NEW-same-map")
        (self.maps / "sample_c1m1.nav").write_bytes(b"NAV")
        (self.maps / "sample_c1m1.bsp").write_bytes(b"replacement")
        with self.assertRaises(nav.KitError):
            self.collect()
        self.assertTrue((self.maps / "sample_c1m1.nav").exists())

    def test_target_updated_and_write_failure_preserve_loose(self):
        self.stage()
        (self.maps / "sample_c1m1.nav").write_bytes(b"NAV")
        target = self.proj / "nav/sample_c1m1.nav"
        target.parent.mkdir()
        target.write_bytes(b"OTHERS")
        with self.assertRaises(nav.KitError):
            self.collect()
        target.unlink()
        original = nav._atomic_bytes
        def fail_target(path, data):
            if path == target:
                raise PermissionError("locked target")
            return original(path, data)
        with patch.object(nav, "_atomic_bytes", fail_target), self.assertRaises(nav.KitError):
            self.collect()
        self.assertTrue((self.maps / "sample_c1m1.bsp").exists())
        self.assertTrue((self.maps / "sample_c1m1.nav").exists())

    def test_missing_binding_unbound_nav_and_cross_project(self):
        self.maps.mkdir(parents=True)
        (self.maps / "sample_c1m1.nav").write_bytes(b"UNBOUND")
        with self.assertRaises(nav.KitError):
            self.stage()
        with self.assertRaises(nav.KitError):
            self.collect()
        with self.assertRaises(nav.KitError):
            nav.clean(str(self.game))
        (self.maps / "sample_c1m1.nav").unlink()
        self.stage()
        other = self.base / "other"
        (other / "build/L01").mkdir(parents=True)
        (other / "build/L01/sample_c1m1.bsp").write_bytes(b"OTHER")
        with patch.object(nav, "root", lambda: other):
            with self.assertRaises(nav.KitError):
                self.stage()
            self.assertEqual(nav.clean(str(self.game)), 0)
        self.assertEqual((self.maps / "sample_c1m1.bsp").read_bytes(), b"BSP-one")

    def test_partial_delete_retry_and_changed_nav_protection(self):
        self.stage()
        loose = self.maps / "sample_c1m1.nav"
        loose.write_bytes(b"EDITED")
        original = Path.unlink
        def locked(path, *args, **kwargs):
            if path == loose:
                raise PermissionError("locked NAV")
            return original(path, *args, **kwargs)
        with patch.object(Path, "unlink", locked), self.assertRaises(nav.KitError):
            self.collect()
        self.assertFalse((self.maps / "sample_c1m1.bsp").exists())
        manifest = json.loads(nav._project_manifest(1).read_text(encoding="utf-8"))
        self.assertEqual(manifest["state"], "cleanup_pending")
        self.assertEqual(manifest["output_sha256"], closure.digest(b"EDITED"))
        loose.write_bytes(b"NEW-EDIT")
        with self.assertRaises(nav.KitError):
            nav.clean(str(self.game))
        self.assertEqual(loose.read_bytes(), b"NEW-EDIT")
        loose.write_bytes(b"EDITED")
        self.assertEqual(nav.clean(str(self.game)), 0)
        self.assertFalse(loose.exists())


class ContractTests(unittest.TestCase):
    def test_io_missing_fgd_and_confirmed_empty_graph(self):
        from collections import defaultdict
        from types import SimpleNamespace
        from verify import Report, check_logic
        import vlogic
        source = defaultdict(str, classname="logic_relay", targetname="sample")
        graph = SimpleNamespace(edges=[(source, "ontrigger", "!self", "trigger", "", 0, -1)], targets=lambda *args: [])
        rep = Report()
        with patch.object(vlogic, "fgd", lambda: None), patch.object(vlogic, "vanilla_classes", lambda *args: None):
            check_logic(SimpleNamespace(rep=rep), SimpleNamespace(ents=[]), None, graph)
        self.assertEqual(checkcontract.result("L2", rep)["state"], "unsupported")
        graph.edges = []
        rep = Report()
        with patch.object(vlogic, "fgd", lambda: None), patch.object(vlogic, "vanilla_classes", lambda *args: None):
            check_logic(SimpleNamespace(rep=rep), SimpleNamespace(ents=[]), None, graph)
        self.assertEqual(checkcontract.result("L2", rep)["state"], "not_applicable")

    def test_required_rule_consumer_valid_then_missing_stale_mixed_input(self):
        import project
        with tempfile.TemporaryDirectory(prefix="kit_consumer_") as tmp:
            base = Path(tmp)
            level = base / "design"
            level.mkdir()
            bsp = base / "sample.bsp"
            paths = [bsp, level / "spec.json", level / "elements.json"]
            for p in paths:
                p.write_bytes(b"sample input")
            inputs = {"files": {str(p.resolve()): checkcontract.file_hash(p) for p in paths},
                      "decisions": {}, "overrides": {}, "resources": {}}
            rows = [{"id": cid, "rule_version": checkcontract.rule_version(cid), "state": "pass", "covered": 1,
                     "uncovered": 0, "inputs": inputs, "input_sha256": checkcontract.fingerprint(inputs)}
                    for cid in checkcontract.required_rules("G4")]
            report = {"passed": True, "step": "G4", "checks": rows}
            with patch.object(checkcontract, "level_dir", lambda n: level), patch.object(project, "decision_items", lambda: []):
                self.assertEqual(checkcontract.consume(report, 1, bsp), [])
                removed = rows.pop()
                self.assertTrue(checkcontract.consume(report, 1, bsp))
                rows.append(removed)
                rows[0]["uncovered"] = 1
                self.assertTrue(checkcontract.consume(report, 1, bsp))
                rows[0]["uncovered"] = 0
                old = rows[0]["rule_version"]
                rows[0]["rule_version"] = {"revision": 1}
                self.assertTrue(checkcontract.consume(report, 1, bsp))
                rows[0]["rule_version"] = old
                bsp.write_bytes(b"same filename, different content")
                self.assertTrue(any("实际输入" in s for s in checkcontract.consume(report, 1, bsp)))

    def test_zero_mixed_fail_and_runtime(self):
        from verify import Report
        r = Report()
        self.assertEqual(checkcontract.result("H1", r)["state"], "unsupported")
        r.inapplicable("H1", "complete dry mother table")
        self.assertEqual(checkcontract.result("H1", r)["state"], "not_applicable")
        r.ran("H1")
        r.uncovered("H1", "sloped", "parse failure")
        self.assertEqual(checkcontract.result("H1", r)["state"], "unsupported")
        r.add("H1", "bad", "why", "fix")
        self.assertEqual(checkcontract.result("H1", r)["state"], "fail")
        r.runtime("A7", "physical", "runtime needed")
        self.assertEqual(checkcontract.result("A7", r)["state"], "pending_runtime")
        self.assertNotIn("A6", checkcontract.required_rules("G4"))
        self.assertIn("A6", checkcontract.required_rules("G9"))

    def test_old_true_missing_rule_rejected(self):
        with tempfile.TemporaryDirectory(prefix="kit_contract_") as tmp:
            p = Path(tmp) / "sample.bsp"
            p.write_bytes(b"BSP")
            why = checkcontract.consume({"passed": True, "step": "G4", "checks": []}, 1, p)
            self.assertTrue(any("A5" in x for x in why))
            self.assertTrue(any("H2" in x for x in why))

    def test_runtime_inheritance_shared_dependencies_and_no_old_pass(self):
        self.assertEqual(runtimeproof.validate({"result": "pass"})["state"], "unsupported")
        self.assertEqual(runtimeproof.validate({"result": "pass", "nav_sha256": 42, "dependencies": []})["state"], "unsupported")
        rec = {k: "evidence" for k in runtimeproof.REQUIRED}
        rec.update(package_sha256="a"*64, bsp_sha256="b"*64, nav_sha256=None,
                   result="pass", dependencies={"shared-script": "c"*64, "trigger-chain": "d"*64})
        self.assertEqual(runtimeproof.inherit(rec, rec["dependencies"], "scope reviewed")["state"], "pass")
        changed = dict(rec["dependencies"], **{"shared-script": "e"*64})
        self.assertEqual(runtimeproof.inherit(rec, changed, "scope reviewed")["state"], "pending_runtime")
        self.assertEqual(runtimeproof.inherit(rec, rec["dependencies"], None)["state"], "unsupported")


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
    def test_brush_defaults_and_multiplayer_modes(self):
        self.assertFalse(capabilities.configuration({"classname": "func_brush"})["player"])
        self.assertTrue(capabilities.configuration({"classname": "func_brush", "solidity": "2", "startdisabled": "1"})["player"])
        self.assertFalse(capabilities.configuration({"classname": "func_brush", "solidity": "0", "startdisabled": "1"})["player"])
        self.assertFalse(capabilities.configuration({"classname": "func_brush", "solidity": "9"})["supported"])
        self.assertFalse(capabilities.configuration({"classname": "prop_physics_multiplayer"})["supported"])
        self.assertTrue(capabilities.configuration({"classname": "prop_physics_multiplayer", "physicsmode": "1"})["player"])
        self.assertFalse(capabilities.configuration({"classname": "prop_physics_multiplayer", "physicsmode": "2"})["supported"])
        self.assertFalse(capabilities.configuration({"classname": "trigger_multiple"})["player"])
        changelevel = capabilities.configuration({"classname": "info_changelevel"})
        self.assertTrue(changelevel["supported"])
        self.assertFalse(changelevel["player"])

    def test_unmodeled_brush_and_spawner_coverage(self):
        from types import SimpleNamespace
        from verify import Report
        row = {"id": "brush:0", "kind": "brush", "raw": {"classname": "unknown_brush"}, "model": None,
               "brush_contents": vmap.C_SOLID, "parse_support": "convex_brush", "configuration": {"supported": False, "reason": "unknown"}}
        spawn = {"id": "entity:0", "kind": "entity", "raw": {"classname": "weapon_item_spawn"}, "model": None,
                 "configuration": {"supported": False}}
        rep = Report()
        capabilities.check(SimpleNamespace(rep=rep), SimpleNamespace(object_inventory=lambda: [row, spawn]), None)
        self.assertEqual(checkcontract.result("A5", rep)["state"], "unsupported")
        self.assertEqual(checkcontract.result("A7", rep)["state"], "pending_runtime")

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
        self.assertEqual(checkcontract.result("A6", unknown)["state"], "unsupported")
        sticker = (np.array([[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0]], float),
                   np.array([[0, 1, 2], [0, 2, 3]]))
        self.assertFalse(exercise(sticker, []).findings)


class ClosureTests(unittest.TestCase):
    def test_actual_vpk_missing_script_root_and_config_hash(self):
        from srctools.vpk import VPK
        with tempfile.TemporaryDirectory(prefix="kit_final_vpk_") as tmp:
            base = Path(tmp)
            bsp = base / "sample.bsp"
            bsp.write_bytes(b"BSP final bytes")
            config = b'AddonInfo { addonversion "1" }'
            def pack(include_script=True, config_bytes=config):
                vp = base / "sample.vpk"
                with VPK(vp, mode="w") as v:
                    v.add_file("maps/sample.bsp", bsp.read_bytes())
                    v.add_file("addoninfo.txt", config_bytes)
                    v.add_file("missions/sample.txt", b'mission { Map "sample" }')
                    v.add_file("scripts/vscripts/a.nut", b'IncludeScript("b")')
                    if include_script:
                        v.add_file("scripts/vscripts/b.nut", b"// literal")
                return vp
            roots = (closure.Layer("bsp:sample", {}), [("scripts/vscripts/a.nut", "BSP script", False)], [])
            with patch.object(closure, "bsp_view", lambda data, name: roots):
                expected = {"addoninfo.txt": closure.digest(config)}
                self.assertTrue(closure.validate(pack(), {"sample": bsp}, [], expected_plugin=expected)["passed"])
                bindings = {"sample": {"scripts/vscripts/b.nut": closure.digest(b"different static-check input")}}
                self.assertFalse(closure.validate(pack(), {"sample": bsp}, [], expected_plugin=expected, expected_resources=bindings)["passed"])
                self.assertFalse(closure.validate(pack(False), {"sample": bsp}, [], expected_plugin=expected)["passed"])
                self.assertFalse(closure.validate(pack(config_bytes=b"changed config"), {"sample": bsp}, [], expected_plugin=expected)["passed"])

    def test_verified_official_overlay_companion_checksums(self):
        def deps(p, data, read):
            return ([("models/a.vvd", "companion", False), ("models/a.dx90.vtx", "companion", False)]
                    if p.endswith(".mdl") else []), []
        mdl = b"IDST" + b"\x00"*4 + b"HASH"
        vvd = b"IDSV" + b"\x00"*4 + b"HASH"
        vtx = b"\x00"*16 + b"HASH"
        with patch.object(closure, "dependencies", deps):
            update = closure.Layer("vanilla:update", {"models/a.mdl": mdl})
            base = closure.Layer("vanilla:base", {"models/a.vvd": vvd, "models/a.dx90.vtx": vtx})
            self.assertEqual(closure.Closure([update, base]).walk([("models/a.mdl", "root", False)])["status"], "static_closure_pass")
            base.files["models/a.vvd"] = vvd[:-4] + b"BAD!"
            self.assertEqual(closure.Closure([update, base]).walk([("models/a.mdl", "root", False)])["status"], "fail")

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
        deps, _ = closure.dependencies("materials/backslash.vmt", br'LightmappedGeneric { "$basetexture" "models\props\texture" }', lambda p: None)
        self.assertEqual(deps[0][0], "materials/models/props/texture.vtf")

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
