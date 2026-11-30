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
