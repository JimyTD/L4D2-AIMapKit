"""Positive/negative regressions for frozen v6 X1-X5."""
import unittest
from types import SimpleNamespace

import numpy as np
import capabilities
import verify
from revision_tests import cube_mesh, solid


def model_row(source="BSP", cls="prop_static", mesh=None, shapes=None, **raw):
    r = {"classname": cls, **raw}
    return {"id": "static:0", "kind": "static_prop", "raw": r,
            "model": "models/fixture.mdl", "origin": np.zeros(3),
            "mesh": mesh if mesh is not None else cube_mesh((0, 0, 28), (40, 40, 30)),
            "parse_support": "rigid_lod0", "collision_precision": "PHY",
            "collision_shapes": shapes if shapes is not None else [solid((0, 0, 0), (40, 40, 60))],
            "model_source_detail": {"kind": source},
            "configuration": capabilities.configuration(r)}


def audit(rows, design=None):
    c = SimpleNamespace(rep=verify.Report(), dec=lambda k: 2, step="G9")
    capabilities.check(c, SimpleNamespace(object_inventory=lambda: rows), design)
    return c.rep


def design_objects(objects):
    return SimpleNamespace(objects=lambda: objects)


class HelperFamilyTests(unittest.TestCase):
    """A design object named o_x maps to a body plus helpers; only the body carries the blocking requirement."""

    def rows(self, spawner_name=None):
        body = model_row(cls="prop_dynamic", targetname="o_bar_door", solid="6")
        body["id"], body["model"] = "entity:1", "models/fixture_door.mdl"
        helper = model_row(cls="weapon_ammo_spawn", targetname=spawner_name or "o_bar_9",
                           model="models/props/terror/ammo_stack.mdl")
        helper["id"], helper["model"] = "entity:2", "models/props/terror/ammo_stack.mdl"
        helper["configuration"] = capabilities.configuration({"classname": "weapon_ammo_spawn"})
        return body, helper

    def test_body_and_helper_pass_and_spawner_is_display_only(self):
        body, helper = self.rows()
        design = design_objects([("c/object/-/o_bar", "c", {"id": "o_bar", "blocks": True}, None, None)])
        r = audit([body, helper], design)
        blocks = [f for f in r.findings if f["check"] == "A5" and "要求挡玩家" in f["what"]]
        self.assertFalse(blocks)
        self.assertEqual(helper["use_evidence"]["spawner_display_model"], "models/props/terror/ammo_stack.mdl")
        self.assertTrue(any(x["object"] == "entity:2" and x["state"] == "pending_runtime"
                            for x in r.coverage.get("A7", [])))

    def test_helper_alone_still_fails_once(self):
        _, helper = self.rows()
        design = design_objects([("c/object/-/o_bar", "c", {"id": "o_bar", "blocks": True}, None, None)])
        r = audit([helper], design)
        blocks = [f for f in r.findings if f["check"] == "A5" and "要求挡玩家" in f["what"]]
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["key"], "c/object/-/o_bar")


class StockSurfaceTests(unittest.TestCase):
    def test_same_mesh_archive_warn_embedded_raw_fail_unknown_uncovered(self):
        for source, severity in (("game_archive_source_unconfirmed", "WARN"), ("BSP", "FAIL"),
                                 ("development_raw", "FAIL")):
            with self.subTest(source=source):
                r = audit([model_row(source)])
                gaps = [f for f in r.findings if f["check"] == "A6"]
                self.assertTrue(gaps)
                self.assertEqual({f["severity"] for f in gaps}, {severity})
                self.assertTrue(gaps[0]["samples"])
        for source in ("missing", "unknown", None):
            with self.subTest(source=source):
                r = audit([model_row(source)])
                self.assertFalse(any(f["check"] == "A6" for f in r.findings))
                self.assertTrue(r.coverage["A6"])

    def test_matching_surfaces_no_warning(self):
        row = model_row("game_archive_source_unconfirmed", shapes=[solid((0, 0, 28), (40, 40, 30))])
        self.assertFalse(any(f["check"] == "A6" for f in audit([row]).findings))
        row["model_source_detail"] = {"kind": "unknown"}
        self.assertTrue(audit([row]).coverage["A6"])


class StockPlacementTests(unittest.TestCase):
    def placement(self, source, cls, z=0, phy_z=12):
        from collections import defaultdict
        import vmap
        verts, tris = cube_mesh((0, 0, z), (20, 20, z + 20))
        kind = "prop_static" if cls == "prop_static" else "prop_entity"
        src = {"kind": kind, "entity": cls, "model": "models/fixture.mdl", "index": 0}
        prop = solid((0, 0, phy_z), (20, 20, phy_z + 20))
        prop.src = src
        floor = solid((-100, -100, -16), (100, 100, 0))
        floor.src = {"kind": "brush", "materials": ["concrete/floor"]}
        mesh = {"src": src, "verts": verts, "tris": tris, "lo": verts.min(0), "hi": verts.max(0),
                "solid": True, "phys_lo": phy_z}
        md = SimpleNamespace(content=SimpleNamespace(source=lambda m: {"kind": source}),
                             solids=lambda: [floor, prop], visible_models=lambda: [mesh],
                             displacements=lambda: [])
        values = defaultdict(lambda: 2, hanging_models=[], model_overlap_max_u=4,
                             model_brush_intersect_max_u=4, ground_snap_tol_u=2)
        c = SimpleNamespace(rep=verify.Report(), dec=values.__getitem__)
        attached = set()
        settled = verify.check_visible(c, md, None, attached)
        verify.check_placement(c, md, None, settled, attached)
        return c.rep

    def test_stock_static_dynamic_and_physics_rest_warn_runtime(self):
        for cls in ("prop_static", "prop_dynamic", "prop_physics", "prop_physics_override"):
            with self.subTest(cls=cls):
                r = self.placement("game_archive_source_unconfirmed", cls)
                findings = [f for f in r.findings if f["check"] == "P3"]
                self.assertTrue(findings)
                self.assertEqual({f["severity"] for f in findings}, {"WARN"})
                self.assertEqual(bool(r.coverage.get("A7")), cls.startswith("prop_physics"))

    def test_visible_floating_fails_even_when_phy_rests_and_custom_physics_unchanged(self):
        for cls in ("prop_static", "prop_dynamic", "prop_physics"):
            with self.subTest(cls=cls):
                r = self.placement("game_archive_source_unconfirmed", cls, z=8, phy_z=0)
                self.assertTrue(any(f["check"] == "P3" and f["severity"] == "FAIL" for f in r.findings))
        for source in ("BSP", "development_raw", "unknown"):
            r = self.placement(source, "prop_physics")
            self.assertTrue(any(f["check"] == "P3" and f["severity"] == "FAIL" for f in r.findings))


class SurfaceLineTests(unittest.TestCase):
    def test_rotated_upper_seam_is_not_exposed_lower_table(self):
        import vmap
        lower = cube_mesh((0, 0, 0), (40, 40, 30))
        upper = cube_mesh((40 / 3, 0, 100), (40 / 3 + 50, 40, 104))
        rotation = vmap.rot((0, 315, 0))
        mesh = (np.vstack([lower[0], upper[0]]) @ rotation, np.vstack([lower[1], upper[1] + 8]))
        mi = {"pieces": [lower[0], cube_mesh((40 / 3, 0, 0), (40 / 3 + 50, 40, 104))[0]]}
        shapes = vmap.model_solids(mi, np.zeros(3), rotation, {})
        # Original unshifted ray lies exactly on the upper mesh seam and misses it;
        # its shifted partner sees the upper surface, so the lower one is hidden.
        p = mesh[0][mesh[1][10]].mean(0).reshape(1, 3)
        raw = vmap.axis_hits(*mesh, p, 2)[0]
        shifted = vmap.axis_hits(*mesh, p + vmap.JITTER, 2)[0]
        self.assertLess(np.nanmax(raw), 100)
        self.assertGreater(np.nanmax(shifted), 100)
        gaps, _, samples = capabilities.surface_gaps(mesh, shapes, 2)
        self.assertFalse(gaps)
        self.assertGreater(samples, 0)

    def test_real_full_box_over_table_still_fails(self):
        row = model_row("BSP")
        self.assertTrue(any(f["check"] == "A6" and f["severity"] == "FAIL" for f in audit([row]).findings))


class TriggerFamilyTests(unittest.TestCase):
    def test_trigger_does_not_block_but_body_still_must_and_unknown_uncovered(self):
        design = SimpleNamespace(objects=lambda: [("yard/object/-/gate", "yard", {"id": "gate", "blocks": True}, np.zeros(3), None)])
        def brush(cls, name, **raw):
            return {"id": name, "kind": "brush", "model": None, "origin": np.zeros(3),
                    "raw": {"classname": cls, "targetname": name, **raw}, "parse_support": "convex_brush",
                    "configuration": capabilities.configuration({"classname": cls, **raw}),
                    "collision_shapes": [solid((0, 0, 0), (10, 10, 10))]}
        for cls in ("trigger_once", "trigger_multiple", "trigger_hurt", "info_changelevel"):
            with self.subTest(cls=cls):
                body = brush("func_brush", "yard-gate", solidity="2")
                trigger = brush(cls, "yard-gate_touch")
                self.assertFalse(any(f["check"] == "A5" for f in audit([body, trigger], design).findings))
                body["configuration"] = capabilities.configuration({"classname": "func_brush", "solidity": "1"})
                r = audit([body, trigger], design)
                self.assertEqual(len([f for f in r.findings if f["check"] == "A5"]), 1)
        unknown = brush("unknown_brush_fixture", "yard-gate_near")
        self.assertTrue(audit([unknown], design).coverage["A5"])


class FoliageTests(unittest.TestCase):
    @staticmethod
    def cards():
        return (np.array([[0, 0, 0], [10, 0, 0], [10, 0, 10], [0, 0, 10],
                          [5, -5, 1], [5, 5, 1], [5, 5, 9], [5, -5, 9]], float),
                np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]]))

    def evidence(self, mesh=None, slots=None, files=None, skin=0):
        mesh = mesh if mesh is not None else self.cards()
        mi = {"mesh": mesh, "mesh_material_slots": np.zeros(len(mesh[1]), int) if slots is None else slots,
              "material_skins": [["leaves", "trunk"], ["trunk", "leaves"]], "material_folders": ["fixture"]}
        files = files if files is not None else {
            "materials/fixture/leaves.vmt": b'VertexLitGeneric { "$alphatest" "1" }',
            "materials/fixture/trunk.vmt": b'VertexLitGeneric { "$alphatest" "0" }'}
        return capabilities.foliage_evidence(SimpleNamespace(read=lambda p: files.get(p)), mi, skin)

    def report(self, evidence, mesh=None, blocks=False):
        row = model_row(mesh=mesh if mesh is not None else self.cards(), shapes=[], solid="0", targetname="yard-plant")
        row["foliage_evidence"] = evidence
        design = SimpleNamespace(objects=lambda: [("yard/object/-/plant", "yard", {"id": "plant", "blocks": blocks}, np.zeros(3), None)])
        return audit([row], design)

    def test_alpha_open_cards_warn_and_explicit_blocks_still_fail(self):
        ev = self.evidence()
        self.assertTrue(ev["eligible"])
        self.assertGreater(ev["open_edges"], 0)
        r = self.report(ev)
        self.assertEqual({f["severity"] for f in r.findings if f["check"] == "A5"}, {"WARN"})
        self.assertTrue(any(f["check"] == "A5" and f["severity"] == "FAIL" for f in self.report(ev, blocks=True).findings))

    def test_opaque_triangle_closed_trunk_even_alpha_and_selected_opaque_skin_fail(self):
        for ev in (self.evidence(slots=np.array([0, 0, 0, 1])), self.evidence(skin=1)):
            self.assertFalse(ev["eligible"])
            self.assertTrue(any(f["check"] == "A5" and f["severity"] == "FAIL" for f in self.report(ev).findings))
        cards, trunk = self.cards(), cube_mesh((20, 0, 0), (30, 10, 20))
        mesh = (np.vstack([cards[0], trunk[0]]), np.vstack([cards[1], trunk[1] + len(cards[0])]))
        ev = self.evidence(mesh)
        self.assertGreater(ev["closed_components"], 0)
        self.assertFalse(ev["eligible"])
        self.assertTrue(any(f["check"] == "A5" and f["severity"] == "FAIL" for f in self.report(ev, mesh).findings))
        # An alpha card shares a trunk edge, opening the whole connected component.
        # Boundary peeling still reveals the closed trunk underneath it.
        v, t = trunk
        connected = (np.vstack([v, [15, 0, 5]]), np.vstack([t, [0, 1, 8]]))
        ev = self.evidence(connected)
        self.assertEqual(ev["closed_components"], 0)
        self.assertGreater(ev["closed_core_faces"], 0)
        self.assertFalse(ev["eligible"])

    def test_translucent_patch_includes_and_missing_material_never_exempt(self):
        files = {"materials/fixture/leaves.vmt": b'Patch { "include" "materials/fixture/base.vmt" }',
                 "materials/fixture/base.vmt": b'VertexLitGeneric { "$translucent" "1" }'}
        self.assertTrue(self.evidence(files=files)["eligible"])
        for bad in ({}, {"materials/fixture/leaves.vmt": b'Patch { "include" "materials/fixture/missing.vmt" }'}):
            ev = self.evidence(files=bad)
            self.assertFalse(ev["eligible"])
            self.assertTrue(ev["reason"])
            self.assertTrue(any(f["check"] == "A5" and f["severity"] == "FAIL" for f in self.report(ev).findings))

    def test_real_archive_material_mapping_and_populate(self):
        import io
        import zipfile
        import vmap
        with zipfile.ZipFile(io.BytesIO(), "w") as archive:
            content = vmap.Content(SimpleNamespace(pakfile=archive))
            for path in ("models/props_foliage/mall_bush01.mdl", "models/props_foliage/urban_tree_base_bushes01.mdl"):
                with self.subTest(model=path):
                    mi = content.model(path)
                    self.assertIsNotNone(mi)
                    self.assertNotIn("broken", mi)
                    self.assertEqual(len(mi["mesh_material_slots"]), len(mi["mesh"][1]))
                    row = model_row(shapes=[], solid="0")
                    row.update(model=path, rotation=np.eye(3))
                    capabilities.populate(SimpleNamespace(content=content, ents=[]), row)
                    self.assertTrue(row["foliage_evidence"]["eligible"])
                    r = audit([row])
                    self.assertFalse(any(f["check"] == "A5" and f["severity"] == "FAIL" for f in r.findings))
            # bench001 is alpha tested throughout but ships a PHY: a bench, never foliage cards.
            mi = content.model("models/props_urban/bench001.mdl")
            evidence = capabilities.foliage_evidence(content, mi, 0)
            self.assertTrue(evidence["phy_present"])
            self.assertTrue(all(m["alpha"] for m in evidence["materials"]))
            self.assertFalse(evidence["eligible"])


def run():
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(__import__(__name__)))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run())
