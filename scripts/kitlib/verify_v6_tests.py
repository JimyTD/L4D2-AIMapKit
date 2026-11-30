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


def run():
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(__import__(__name__)))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run())
