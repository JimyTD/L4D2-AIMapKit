"""Isolated positive/negative regression samples for the five revision packages."""
from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import closure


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
