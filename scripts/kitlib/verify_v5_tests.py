"""Positive and negative regressions for the approved v5 verify fixes."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from srctools.vmf import VMF
import verify
import checkcontract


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


def run():
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromModule(__import__(__name__)))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(run())
