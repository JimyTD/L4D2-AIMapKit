"""Executable positive and negative samples for the three verify bug fixes."""
from __future__ import annotations

import contextlib
import io
import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import vmap
import verify
import numpy as np
import checkcontract
import watercheck


class WaterPartitionTests(unittest.TestCase):
    def concave(self):
        from shapely.geometry import Polygon
        angles = np.arange(24) * 2 * np.pi / 24
        radii = np.random.default_rng(42).uniform(.5, 10, 24)
        return Polygon(np.c_[radii * np.cos(angles), radii * np.sin(angles)])

    def footprint(self, prisms):
        from shapely.geometry import MultiPoint
        from shapely.ops import unary_union
        return unary_union([MultiPoint(p.vertices()[:, :2]).convex_hull for p in prisms])

    def box(self, lo, hi):
        lo, hi = np.array(lo), np.array(hi)
        return vmap.Solid(vmap.axial(lo, hi), lo, hi, watercheck.WATER, {})

    def test_concave_polygon_old_gap_now_covered(self):
        from shapely.ops import triangulate, unary_union
        poly = self.concave()
        old = unary_union([t for t in triangulate(poly) if poly.covers(t)])
        self.assertGreater(poly.difference(old).area, 1)
        prisms = watercheck.column_prisms(poly, 0, 10)
        # Solid vertices retain the existing .001u rounding; compare triangulation
        # itself at the strict area tolerance and rebuilt solids at that rounding.
        import shapely
        cover = unary_union(list(shapely.constrained_delaunay_triangles(poly).geoms))
        self.assertLessEqual(poly.symmetric_difference(cover).area, watercheck.ERROR_U ** 2)
        self.assertLess(poly.symmetric_difference(self.footprint(prisms)).area, poly.length * watercheck.ERROR_U)
        self.assertFalse(watercheck.missing_column(poly, 0, 10, [self.box((-10, -10, 0), (10, 10, 10))]))

    def test_holes_and_disconnected_polygons(self):
        from shapely.geometry import Polygon, MultiPolygon
        hole = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)],
                       [[(3, 3), (7, 3), (7, 7), (3, 7)]])
        prisms = watercheck.column_prisms(hole, 0, 10)
        self.assertLessEqual(hole.symmetric_difference(self.footprint(prisms)).area, watercheck.ERROR_U ** 2)
        waters = [self.box((0, 0, 0), (3, 10, 10)), self.box((7, 0, 0), (10, 10, 10)),
                  self.box((3, 0, 0), (7, 3, 10)), self.box((3, 7, 0), (7, 10, 10))]
        self.assertFalse(watercheck.missing_column(hole, 0, 10, waters))
        other = Polygon([(20, 0), (22, 0), (22, 2), (20, 2)])
        poly = MultiPolygon([hole, other])
        self.assertLessEqual(poly.symmetric_difference(self.footprint(watercheck.column_prisms(poly, 0, 10))).area,
                             watercheck.ERROR_U ** 2)

    def test_invalid_and_limits_remain_unsupported(self):
        from shapely.geometry import Polygon
        with self.assertRaisesRegex(watercheck.UnsupportedGeometry, "几何无效"):
            watercheck.column_prisms(Polygon([(0, 0), (10, 10), (0, 10), (10, 0)]), 0, 10)
        angles = np.arange(4100) * 2 * np.pi / 4100
        huge = Polygon(np.c_[100 * np.cos(angles), 100 * np.sin(angles)])
        with self.assertRaisesRegex(watercheck.UnsupportedGeometry, "4096"):
            watercheck.column_prisms(huge, 0, 10)
        with self.assertRaisesRegex(watercheck.UnsupportedGeometry, "64"):
            watercheck.cell(np.tile([1, 0, 0, 10], (65, 1)))

    def test_real_column_gaps_still_fail(self):
        from shapely.geometry import Polygon
        poly = Polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
        for waters in ([], [self.box((0, 0, 0), (10, 10, 4)), self.box((0, 0, 6), (10, 10, 10))],
                       [self.box((0, 0, 0), (9, 10, 10))]):
            self.assertTrue(watercheck.missing_column(poly, 0, 10, waters))

    def test_h2_reports_gap_failure(self):
        for width, expected in ((10, "pass"), (9, "fail")):
            shape = self.box((0, 0, 0), (width, 10, 10))
            brush = SimpleNamespace(contents=SimpleNamespace(value=watercheck.WATER))
            md = SimpleNamespace(bsp=SimpleNamespace(ents=SimpleNamespace(spawn=object())),
                                 _brush_lists=lambda: ([brush], []), _brush_solid=lambda br, src: shape)
            rep = verify.Report()
            ctx = SimpleNamespace(rep=rep, dec=lambda key: [{"id": "water", "requires_water": True}])
            design = SimpleNamespace(ox=0, oy=0, areas={"area": {"data": {"ground": [
                {"id": "ground", "surface": "water", "water": {"bottom_m": 0, "surface_m": .254},
                 "polys": [[(0, 0), (.254, 0), (.254, .254), (0, .254)]]}]}}})
            watercheck.check(ctx, md, design)
            self.assertEqual(checkcontract.result("H2", rep)["state"], expected)
            self.assertEqual(checkcontract.result("H3", rep)["state"], "pending_runtime")


class FilterTests(unittest.TestCase):
    def setUp(self):
        from srctools.vmf import VMF
        self.vmf = VMF()

    def ent(self, name, cls="filter_activator_team", **values):
        return self.vmf.create_ent(cls, targetname=name, **values)

    def md(self):
        by_name = {}
        for ent in self.vmf.entities:
            by_name.setdefault(ent["targetname"].lower(), []).append(ent)
        return SimpleNamespace(by_name=by_name)

    def test_team_and_negation(self):
        for team, negated, expected in ((2, 0, True), (3, 0, False), (2, 1, False), (3, 1, True)):
            name = f"team_{team}_{negated}"
            self.ent(name, filterteam=team, Negated=negated)
            self.assertEqual(verify.survivor_filter(self.md(), name), (expected, ""))
        self.ent("defaults")
        self.assertEqual(verify.survivor_filter(self.md(), "DEFAULTS"), (True, ""))

    def test_class_name_multi(self):
        self.ent("team", filterteam=2)
        self.ent("infected", filterteam=3)
        self.ent("class", "filter_activator_class", filterclass="player")
        self.ent("class_wild", "filter_activator_class", filterclass="pla*")
        self.ent("class_exclude", "filter_activator_class", filterclass="player", Negated=1)
        self.ent("name", "filter_activator_name", filtername="*")
        self.ent("named", "filter_activator_name", filtername="named_survivor")
        self.ent("and", "filter_multi", Filter01="team", Filter02="class", Filter03="name")
        self.ent("or", "filter_multi", filtertype=1, Filter01="infected", Filter02="and")
        self.ent("negated", "filter_multi", Filter01="team", Negated=1)
        self.ent("bad_and", "filter_multi", Filter01="infected", Filter02="team")
        self.ent("unknown_or", "filter_multi", filtertype=1, Filter01="team", Filter02="missing")
        for name in ("class", "class_wild", "name", "and", "or"):
            self.assertEqual(verify.survivor_filter(self.md(), name), (True, ""))
        for name in ("class_exclude", "negated", "bad_and"):
            self.assertEqual(verify.survivor_filter(self.md(), name), (False, ""))
        for name in ("named", "unknown_or"):
            self.assertIsNone(verify.survivor_filter(self.md(), name)[0])

    def test_unknown_filters(self):
        self.ent("duplicate")
        self.ent("duplicate")
        self.ent("unknown", "filter_unknown")
        self.ent("bad_team", filterteam="invalid")
        self.ent("bad_choice", filterteam=7)
        self.ent("bad_negation", Negated=2)
        self.ent("bad_class", "filter_activator_class", filterclass="p?ayer")
        self.ent("empty", "filter_multi")
        self.ent("bad_mode", "filter_multi", filtertype=2, Filter01="bad_team")
        self.ent("cycle", "filter_multi", Filter01="cycle")
        for name in ("missing", "duplicate", "unknown", "bad_team", "bad_choice", "bad_negation", "bad_class", "empty", "bad_mode", "cycle"):
            with self.subTest(name=name):
                value, reason = verify.survivor_filter(self.md(), name)
                self.assertIsNone(value)
                self.assertTrue(reason)

    def test_h1_uses_filter_and_keeps_runtime_pending(self):
        lo, hi = np.array([0, 0, 0]), np.array([10, 10, 40])
        shape = vmap.Solid(vmap.axial(lo, hi), lo, hi, 0, {})
        for team, negated, name, expected in ((2, 0, "team", "pass"), (3, 0, "team", "fail"),
                                              (2, 1, "team", "fail"), (2, 0, "missing", "unsupported")):
            with self.subTest(team=team, negated=negated, name=name):
                self.vmf.entities.clear()
                self.ent("team", filterteam=team, Negated=negated)
                trigger = self.ent("hurt", "trigger_hurt", filtername=name, damage=100)
                md = self.md()
                md.ents = list(self.vmf.entities)
                md.entity_solids = lambda cls: [(trigger, [shape])]
                rep = verify.Report()
                ctx = SimpleNamespace(rep=rep, dec=lambda key: [{"id": "hazard", "hazard": {"damage": 100}}])
                design = SimpleNamespace(ox=0, oy=0, ground0=0, areas={"area": {"data": {"ground": [
                    {"id": "ground", "surface": "hazard", "polys": [[(0, 0), (.254, 0), (.254, .254), (0, .254)]]}]}}})
                verify.check_hazard(ctx, md, design)
                self.assertEqual(checkcontract.result("H1", rep)["state"], expected)
                self.assertEqual(checkcontract.result("H3", rep)["state"], "pending_runtime")


def minimal_bsp(path, entities):
    header_size = 8 + 64 * 16 + 4
    lumps = [(header_size, len(entities), 0, b"\0" * 4)] + [(0, 0, 0, b"\0" * 4)] * 63
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w"):
        pass
    pak = archive.getvalue()
    lumps[35] = (header_size + len(entities), 4, 0, b"\0" * 4)
    lumps[40] = (header_size + len(entities) + 4, len(pak), 0, b"\0" * 4)
    path.write_bytes(b"VBSP" + struct.pack("<i", 21) +
                     b"".join(struct.pack("<iii4s", *lump) for lump in lumps) +
                     struct.pack("<i", 0) + entities + struct.pack("<i", 0) + pak)


class EntityTextTests(unittest.TestCase):
    def test_bsp_vmf_and_all_reports(self):
        from srctools.vmf import VMF
        for raw, expected, bad in (("按这里开始".encode(), "按这里开始", False),
                                   (b"bad\xff\\xff", "bad\\xff\\xff", True)):
            with self.subTest(raw=raw), tempfile.TemporaryDirectory(prefix="kit_verify_v4_") as tmp:
                base = Path(tmp)
                bsp, vmf, log = [base / ("sample" + ext) for ext in (".bsp", ".vmf", ".log")]
                minimal_bsp(bsp, b'{"classname" "worldspawn"}\n{ "classname" "env_instructor_hint" '
                            b'"hint_caption" "' + raw + b'" "targetname" "' + raw + b'" }\n\0')
                with patch("vmap.game_dir", return_value=None):
                    md = vmap.MapData(bsp)
                self.assertEqual(md.ents[0]["hint_caption"], expected)
                vmf.write_bytes(b'world\n{\n"id" "1"\n"classname" "worldspawn"\n}\n'
                                b'entity\n{\n"id" "2"\n"classname" "env_instructor_hint"\n"hint_caption" "' + raw + b'"\n}\n')
                parsed = vmap.read_vmf_entities(vmf, md.entity_encoding, "VMF")
                self.assertEqual(parsed.entities[0]["hint_caption"], expected)
                if bad:
                    self.assertEqual(bytes.fromhex(md.entity_encoding[0]["raw_hex"]), raw)
                else:
                    self.assertFalse(md.entity_encoding)
                rep = verify.Report()
                rep.notes.append(md.ents[0]["hint_caption"])
                ctx = SimpleNamespace(rep=rep, md=md, build="quick", build_from="sample", build_why=[],
                                      out_dir=base, used=set(), object_facts=[dict(md.ents[0].items())])
                with patch("checkcontract.input_manifest", return_value={}), patch("capabilities.public_facts", side_effect=lambda x: x), \
                     patch("verify.rel", side_effect=lambda p: str(p)), patch("verify.vmf_sha", return_value="sample"), \
                     contextlib.redirect_stdout(io.StringIO()):
                    verify.write(ctx, 1, "G3", [], bsp, vmf, log, SimpleNamespace(only=None), 0)
                for name in ("object-facts.json", "verify.json", "verify-quick.json"):
                    report = json.loads((base / name).read_text(encoding="utf-8"))
                    self.assertEqual(bool(report["entity_encoding"]), bad)
                    self.assertIn(expected, (report["objects"][0]["hint_caption"] if name == "object-facts.json" else report["notes"][0]))
                self.assertIn(expected, (base / "VERIFY.md").read_text(encoding="utf-8"))

    def test_entity_keys_and_outputs(self):
        from srctools.vmf import VMF, Output
        vmf = VMF()
        raw = "中文".encode().decode("ascii", errors="surrogateescape")
        ent = vmf.create_ent("logic_relay", **{raw: raw})
        ent.outputs.append(Output(raw, raw, raw, raw))
        issues = []
        vmap.normalize_entities(vmf, issues, "BSP")
        self.assertEqual(ent["中文"], "中文")
        for field in ("output", "target", "input", "params"):
            self.assertEqual(getattr(ent.outputs[0], field), "中文")
        self.assertFalse(issues)


def run():
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(__import__(__name__)))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run())
