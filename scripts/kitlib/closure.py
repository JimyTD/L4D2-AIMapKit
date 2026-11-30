"""Release dependency closure. Validation has no development filesystem fallback.

Supported: BSP roots, Source MDL companions/materials/includes, VMT texture/include
keys, literal VScript Includes/Precache calls. Dynamic script expressions are public
unknowns. Official archives must be locked by archive content hash and provenance.
"""
from __future__ import annotations

import hashlib
import re
import tempfile
from pathlib import Path, PurePosixPath

from project import KitError


def digest(data):
    return hashlib.sha256(data).hexdigest()


def path_key(path):
    p = str(path).replace("\\", "/").lower()
    if p.startswith("/") or ":" in p or ".." in PurePosixPath(p).parts:
        raise KitError(f"不安全的资源路径：{path}")
    return p


class Layer:
    def __init__(self, name, files, identity=None):
        self.name, self.files, self.identity = name, files, identity or {}

    def read(self, path):
        value = self.files.get(path)
        return value() if callable(value) else value


def archive_layer(path, name):
    from srctools.vpk import VPK
    path = Path(path).resolve()
    vp = VPK(path)
    files = {}
    for f in vp:
        k = path_key(f.filename)
        if k in files and files[k]() != f.read():
            raise KitError(f"同一 VPK 命名空间冲突：{k}")
        files[k] = f.read
    # Multi-part VPK data is part of the locked identity, not only the directory.
    parts = [path]
    if path.stem.endswith("_dir"):
        parts += sorted(path.parent.glob(path.stem[:-4] + "_[0-9][0-9][0-9].vpk"))
    hashes = {p.name: digest(p.read_bytes()) for p in parts}
    return Layer(name, files, {"path": str(path), "parts": hashes,
                               "sha256": digest(repr(sorted(hashes.items())).encode())})


def locked_vanilla(config):
    """No scan of addons/raw game directories. Order must carry explicit evidence."""
    out = []
    for row in config.get("vanilla_layers", []):
        layer = archive_layer(row["path"], "vanilla:" + row["id"])
        if not row.get("provenance") or layer.identity["sha256"] != row.get("sha256"):
            raise KitError(f"原版来源未确认或指纹改变：{row.get('id')}")
        layer.identity["provenance"] = row["provenance"]
        out.append(layer)
    if len(out) > 1 and not config.get("precedence_evidence"):
        raise KitError("原版跨层覆盖规则未确认：缺 precedence_evidence")
    return out


def bsp_view(data, map_name):
    """Reopen actual BSP bytes and read its own namespace and dependency roots."""
    from srctools.bsp import BSP
    with tempfile.TemporaryDirectory(prefix="kit_closure_") as tmp:
        p = Path(tmp) / (map_name + ".bsp")
        p.write_bytes(data)
        bsp = BSP(p)
        packed = {}
        for f in bsp.pakfile.infolist():
            k = path_key(f.filename)
            value = bsp.pakfile.read(f)
            if k in packed and packed[k] != value:
                raise KitError(f"BSP 内嵌资源冲突：{map_name}/{k}")
            packed[k] = value
        roots = [(p.model, "static prop", int(p.solidity) == 6) for p in bsp.props]
        for t in bsp.textures:
            if not t.lower().startswith(("tools/", "__")):
                roots.append((material(t), "BSP texture", False))
        for o in bsp.overlays:
            roots.append((material(o.texture.mat), "BSP overlay", False))
        unknown = []
        for e in bsp.ents.entities:
            # Supported FGD-class defaults are engine-loaded roots even when the
            # BSP omits a model key. Random item/melee choices remain explicit unknowns.
            from verify import SUPPLY_FGD_MODELS
            cls = e["classname"].lower()
            if cls in SUPPLY_FGD_MODELS and cls not in ("weapon_spawn", "weapon_melee_spawn") and not e["model"].lower().endswith(".mdl"):
                roots.append((SUPPLY_FGD_MODELS[cls], "FGD model default: " + cls, False))
            if cls in ("weapon_spawn", "weapon_item_spawn", "weapon_melee_spawn", "upgrade_spawn"):
                unknown.append("FGD/运行武器或物品变体未全部覆盖：" + cls)
            for k, v in e.items():
                if not v:
                    continue
                if k.lower() == "vscripts":
                    roots += [(script(s), "entity vscripts", False) for s in v.split()]
                elif k.lower() == "texture" and e["classname"] == "infodecal":
                    roots.append((material(v), "infodecal", False))
                elif re.search(r"\.(mdl|vmt|vtf|nut|wav|mp3)$", v, re.I):
                    if v.lower().endswith(".nut"):
                        v = script(v)
                    elif v.lower().endswith((".wav", ".mp3")):
                        v = "sound/" + v.lstrip("*#@><^)}!?&~+ ") if not v.startswith("sound/") else v
                    roots.append((v, f"entity {k}", v.lower().endswith(".mdl") and
                                  e["classname"].startswith("prop_physics")))
                elif k.lower() in ("message", "soundscape") and e["classname"] in ("ambient_generic", "env_soundscape"):
                    unknown.append(f"{e['classname']} 命名声音/音景：{v}")
            for o in e.outputs:
                if o.input.lower() in ("runscriptcode", "runscriptfile"):
                    if o.input.lower() == "runscriptfile":
                        roots.append((script(o.params), "I/O RunScriptFile", False))
                    else:
                        unknown.append("I/O RunScriptCode 动态依赖")
        return Layer("bsp:" + map_name, packed), roots, unknown


def material(p):
    p = path_key(p)
    return (p if p.startswith("materials/") else "materials/" + p).removesuffix(".vmt") + ".vmt"


def script(p):
    p = path_key(p)
    return (p if p.startswith("scripts/vscripts/") else "scripts/vscripts/" + p).removesuffix(".nut") + ".nut"


TEXTURE_KEYS = {"$basetexture", "$basetexture2", "$bumpmap", "$bumpmap2", "$normalmap",
                "$detail", "$envmapmask", "$blendmodulatetexture", "$lightwarptexture",
                "$selfillummask", "$phongexponenttexture", "$dudvmap", "$flowmap"}


def dependencies(path, data, read):
    edges, unknown = [], []
    if path.endswith(".mdl"):
        from srctools.filesys import VirtualFileSystem
        from srctools.mdl import Model
        fs = VirtualFileSystem({path: data})
        model = Model(fs, fs[path])
        # MDL files with vertices require the platform's VVD and DX90 topology.
        if model.total_verts:
            edges += [(path[:-4] + ext, "render companion", False) for ext in (".vvd", ".dx90.vtx")]
        for tex in sorted({t for skin in model.skins for t in skin}):
            choices = [material(d.rstrip("/") + "/" + tex if d else tex) for d in model.cdmaterials]
            if not choices:
                choices = [material(tex)]
            found = next((q for q in choices if read(q) is not None), None)
            edges.append((found or choices[0], "model material", False))
        edges += [(m.filename, "included model", False) for m in model.included_models]
        # Present optional PHY/ANI are retained; an absent optional file isn't invented.
        for ext in (".phy", ".ani"):
            q = path[:-4] + ext
            if read(q) is not None:
                edges.append((q, "optional companion present", False))
    elif path.endswith(".vmt"):
        from srctools import Keyvalues
        kv = Keyvalues.parse(data.decode("utf-8-sig"), path, allow_escapes=False)
        for node in kv.iter_tree():
            if node.has_children():
                continue
            k, v = node.name.lower(), node.value
            if k in TEXTURE_KEYS or (k == "$envmap" and v.lower() != "env_cubemap"):
                q = path_key(v)
                edges.append(((q if q.startswith("materials/") else "materials/" + q).removesuffix(".vtf") + ".vtf", k, False))
            elif k == "include":
                edges.append((material(v), "VMT include", False))
            elif k == "$fallbackmaterial":
                edges.append((material(v), k, False))
    elif path == "addoninfo.txt" or path.startswith("missions/") and path.endswith(".txt"):
        from srctools import Keyvalues
        kv = Keyvalues.parse(data.decode("utf-8-sig"), path, allow_escapes=False)
        for node in kv.iter_tree():
            if node.has_children():
                continue
            value = node.value
            if node.name.lower() == "map":
                edges.append(("maps/" + value + ".bsp", "mission map", False))
            elif re.search(r"\.(vmt|vtf|mdl|nut|wav|mp3|jpg|png)$", value, re.I):
                edges.append((script(value) if value.endswith(".nut") else value, "plugin config", False))
            elif node.name.lower() == "image":
                edges.append(("materials/" + value.removesuffix(".vtf") + ".vtf", "mission image", False))
    elif path.endswith(".nut"):
        text = data.decode("utf-8-sig")
        calls = re.findall(r"\b(IncludeScript|DoIncludeScript|PrecacheModel|PrecacheSound|PrecacheScriptSound)\s*\(\s*([^\n,)]+)", text)
        for fn, expr in calls:
            match = re.fullmatch(r'"([^"\n]+)"\s*', expr)
            if not match:
                unknown.append(f"{path}: {fn} 动态表达式 {expr[:80]}")
                continue
            value = match[1]
            if "IncludeScript" in fn:
                edges.append((script(value), fn, False))
            elif fn == "PrecacheModel":
                edges.append((value, fn, False))
            elif fn == "PrecacheSound" and value.lower().endswith((".wav", ".mp3")):
                edges.append(("sound/" + value, fn, False))
            else:
                unknown.append(f"{path}: 命名声音 {value}")
        # No general VScript interpreter: expose other runtime loads/concatenation.
        if re.search(r"\+|format\s*\(|DispatchSpawn|CreateByClassname|SetModel|EmitSound", text):
            unknown.append(f"{path}: 动态构造/运行调用未覆盖")
    return edges, unknown


class Closure:
    def __init__(self, layers):
        self.layers = layers
        self.records, self.edges, self.failures, self.unknown = {}, [], [], []

    def resolve(self, path):
        for layer in self.layers:
            value = layer.read(path)
            if value is not None:
                return value, layer
        return None, None

    def walk(self, roots):
        queue = list(roots)
        required_phy = set()
        while queue:
            raw, parent, phy = queue.pop(0)
            try:
                p = path_key(raw)
            except KitError as exc:
                self.failures.append(str(exc))
                continue
            self.edges.append({"from": parent, "to": p})
            if phy and p.endswith(".mdl"):
                required_phy.add(p)
            if p in self.records:
                continue
            data, layer = self.resolve(p)
            if not data:
                self.failures.append(f"必需资源缺失或为空：{p} <- {parent}")
                continue
            self.records[p] = {"source": layer.name, "sha256": digest(data), "bytes": len(data), "resolved": False}
            try:
                deps, unknown = dependencies(p, data, lambda q: self.resolve(q)[0])
                self.unknown += unknown
                self.records[p]["resolved"] = True
                queue += [(q, p + ":" + why, req) for q, why, req in deps]
            except Exception as exc:
                self.failures.append(f"解析失败 {p}: {type(exc).__name__}: {exc}")
        for mdl in required_phy:
            q = mdl[:-4] + ".phy"
            data, layer = self.resolve(q)
            if not data:
                self.failures.append(f"碰撞要求缺 PHY：{mdl}")
            elif q not in self.records:
                self.records[q] = {"source": layer.name, "sha256": digest(data), "bytes": len(data), "resolved": True}
            self.edges.append({"from": mdl + ":collision requirement", "to": q})
        # Source header checksums independently bind MDL/VVD/VTX/PHY versions.
        # Verified official overlays can legitimately inherit unchanged companions;
        # simply finding similarly named files isn't enough to join them.
        for p, row in list(self.records.items()):
            if p.endswith(".mdl"):
                mdl_data = self.resolve(p)[0]
                checksum = mdl_data[8:12] if mdl_data[:4] == b"IDST" and len(mdl_data) >= 12 else None
                for ext in (".phy", ".vvd", ".dx90.vtx", ".ani"):
                    r = self.records.get(p[:-4] + ext)
                    if not r:
                        continue
                    data = self.resolve(p[:-4] + ext)[0]
                    offset = {".phy": 12, ".vvd": 8, ".dx90.vtx": 16}.get(ext)
                    coherent = checksum is not None and offset is not None and len(data) >= offset + 4 and data[offset:offset + 4] == checksum
                    r["mdl_checksum_verified"] = coherent
                    if checksum is not None and offset is not None and not coherent:
                        self.failures.append(f"模型伴随内容版本不符：{p} / {ext}")
                    if r["source"] != row["source"] and not coherent:
                        self.failures.append(f"模型伴随来源不一致且未证实内容版本：{p} / {ext}")
        return self.report()

    def report(self):
        return {"schema": "kit.closure/1", "status": "fail" if self.failures else
                "covered_static_pass" if self.unknown else "static_closure_pass",
                "runtime": "pending_runtime", "layers": [{"name": l.name, **l.identity} for l in self.layers],
                "resources": self.records, "edges": self.edges, "failures": self.failures,
                "unsupported": sorted(set(self.unknown))}


def collect(stage, bsps, vanilla, development, entry_scripts=()):
    """Collect only known dependencies, using development roots exclusively here."""
    stage = Path(stage)
    base = Layer("addon", {path_key(p.relative_to(stage)): p.read_bytes for p in stage.rglob("*") if p.is_file()})
    reports = {}
    for map_name, bsp_path in bsps.items():
        packed, roots, unknown = bsp_view(Path(bsp_path).read_bytes(), map_name)
        walker = Closure([packed, base, *vanilla, *development])
        configs = [(p, "plugin config root", False) for p in base.files if p == "addoninfo.txt" or p.startswith("missions/") and p.endswith(".txt")]
        walker.walk(roots + configs + [(script(s), "explicit entry", False) for s in entry_scripts])
        walker.unknown += unknown
        for p, row in walker.records.items():
            if row["source"].startswith("development:"):
                data, _ = walker.resolve(p)
                target = stage / p
                if target.exists() and target.read_bytes() != data:
                    walker.failures.append(f"插件共享命名空间冲突：{p}")
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
        reports[map_name] = walker.report()
    return reports


def validate(vpk_path, expected_bsps, vanilla, entry_scripts=(), expected_plugin=None, expected_resources=None):
    addon = archive_layer(vpk_path, "addon")
    reports = {}
    root_failures = []
    if addon.read("addoninfo.txt") is None or not any(p.startswith("missions/") and p.endswith(".txt") for p in addon.files):
        root_failures.append("插件配置根缺失")
    for path, expected_hash in (expected_plugin or {}).items():
        value = addon.read(path)
        if value is None or digest(value) != expected_hash:
            root_failures.append("插件配置根与收集输入不一致：" + path)
    for map_name, expected in expected_bsps.items():
        data = addon.read(f"maps/{map_name}.bsp")
        if data is None or digest(data) != digest(Path(expected).read_bytes()):
            reports[map_name] = {"status": "fail", "failures": ["包内 BSP 与最终根文件不一致"]}
            continue
        try:
            packed, roots, unknown = bsp_view(data, map_name)
            walker = Closure([packed, addon, *vanilla])
            configs = [(p, "plugin config root", False) for p in addon.files if p == "addoninfo.txt" or p.startswith("missions/") and p.endswith(".txt")]
            walker.walk(roots + configs + [(script(s), "explicit entry", False) for s in entry_scripts])
            walker.unknown += unknown
            # Static checks were run with these actual resource contents. A package
            # cannot silently substitute another model/PHY/material version while
            # keeping the same BSP and claiming that report still verifies it.
            for path, expected_hash in (expected_resources or {}).get(map_name, {}).items():
                value = walker.resolve(path)[0]
                actual_hash = digest(value) if value is not None else None
                if actual_hash != expected_hash:
                    walker.failures.append("包内有效资源与静态核验输入不一致：" + path)
            reports[map_name] = walker.report()
        except Exception as exc:
            reports[map_name] = {"status": "fail", "failures": [f"包内 BSP 解析失败：{exc}"]}
    return {"vpk": addon.identity, "maps": reports, "root_failures": root_failures,
            "passed": not root_failures and all(r["status"] != "fail" for r in reports.values()), "runtime": "pending_runtime"}
