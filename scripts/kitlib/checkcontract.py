"""Per-rule semantic/dependency fingerprints and explicit coverage states.

Old totals cannot stand in for missing rules. Version depends on relevant checker
functions and declared library files, not a random Kit commit or KB addition.
"""
from __future__ import annotations

import ast
import hashlib
import json
import importlib.metadata
from functools import lru_cache
from pathlib import Path

from project import KIT, level_dir, root

GROUP_FUNCTIONS = {
    "fresh": ["check_fresh"], "compile": ["check_compile"], "geometry": ["check_geometry", "check_ground"],
    "walk": ["play", "check_walk", "check_corridors"], "doors": ["play", "check_doors"],
    "logic": ["check_logic"], "interact": ["play", "check_interact"],
    "entities": ["check_entities"], "supply": ["check_supply"], "supply_support": ["check_supply_support"], "hazard": ["check_hazard"],
    "level": ["check_level"], "resources": ["check_resources", "check_ident"], "text": ["check_text"],
    "models": ["check_models"], "placement": ["check_visible", "check_placement", "check_mount_heights", "check_orientation"],
    "looks": ["check_looks"], "dressing": ["check_dressing", "check_interior_review"], "light": ["check_light"], "vis": ["check_vis"],
    # 场景组在 scenery.py 里：规则版本按那个文件的哈希算依赖（见 rule_version）
    "scenery_plan": [], "scenery_geo": [], "scenery_view": [], "scenery_surface": [], "scenery_visual": [],
}
RUNTIME_IDS = {"A7", "H3"}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def file_hash(path):
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


@lru_cache(None)
def rule_version(cid):
    import verify
    group = verify.CHECKS[cid][0]
    tree = ast.parse((KIT / "scripts/kitlib/verify.py").read_text(encoding="utf-8"))
    definitions = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    names, todo = set(), list(GROUP_FUNCTIONS[group])
    while todo:
        name = todo.pop()
        if name in names or name not in definitions:
            continue
        names.add(name)
        todo += [n.id for n in ast.walk(definitions[name]) if isinstance(n, ast.Name) and n.id in definitions]
    code = {n: ast.dump(definitions[n], include_attributes=False) for n in sorted(names)}
    dependencies = ["project.py", "vdesign.py", "groundz.py"]
    if group not in ("fresh",):
        dependencies += ["vmap.py"]
    if group in ("walk", "doors", "logic", "interact", "entities", "level"):
        dependencies += ["vlogic.py", "fmt.py"]
    if group == "supply":
        dependencies += ["fmt.py"]
    if group.startswith("scenery_"):
        dependencies += ["scenery.py"]
    if cid == "DL1":
        dependencies += ["deliverables.py"]
    if cid in ("A5", "A6", "A7", "P3"):
        dependencies += ["capabilities.py"]
    if cid in ("H1", "H2", "H3"):
        dependencies += ["watercheck.py"]
    if cid == "R3":
        dependencies += ["ident.py"]
    if cid == "R4":
        dependencies += ["blind.py", "blind_feature.py"]
    versions = {p: file_hash(KIT / "scripts/kitlib" / p) for p in dependencies}
    for package in (("srctools", "numpy", "scipy", "shapely") if group != "fresh" else ()):
        try:
            versions["package:" + package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions["package:" + package] = None
    return {"revision": 2, "semantic_sha256": fingerprint({"id": cid, "title": verify.CHECKS[cid], "code": code}),
            "dependencies": versions}


def required_rules(step):
    import verify
    groups = []
    for s, gs in verify.STEP_GROUPS:
        groups += gs
        if s == step:
            break
    else:
        raise ValueError("不支持的发布步骤")
    return [cid for cid, (group, _) in verify.CHECKS.items() if group in groups and cid not in RUNTIME_IDS]


def result(cid, rep, pending=False):
    count = rep.counts.get(cid, 0)
    coverage = rep.coverage.get(cid, [])
    unsupported = [r for r in coverage if r["state"] == "unsupported"]
    runtime = [r for r in coverage if r["state"] == "pending_runtime"]
    failures = [f for f in rep.findings if f["check"] == cid and f["severity"] == "FAIL"]
    if failures:
        state = "fail"
    elif pending or unsupported:
        state = "unsupported"
    elif runtime:
        state = "pending_runtime"
    elif count > 0:
        state = "pass"
    elif cid in rep.na:
        state = "not_applicable"
    else:
        state = "unsupported"
        unsupported = [{"state": state, "reason": "零对象/零错误，尚无完整适用母表证据", "object": None}]
    reasons = unsupported + runtime
    if pending:
        reasons += [{"state": "unsupported", "reason": "待完整编译；不混为内容失败", "object": None}]
    objects = rep.objects.get(cid)
    unsupported_objects = {r.get("object") for r in unsupported}
    runtime_objects = {r.get("object") for r in runtime}
    applicable = len(objects | unsupported_objects | runtime_objects) if objects is not None else count + len(unsupported_objects | runtime_objects)
    covered = len(objects - unsupported_objects) if objects is not None else count
    return {"state": state, "applicable": applicable, "covered": covered,
            "uncovered": len(unsupported_objects), "pending_runtime": len(runtime_objects), "reasons": reasons,
            "evidence": rep.na.get(cid) if state == "not_applicable" else [f for f in rep.findings if f["check"] == cid]}


def input_manifest(c, md=None):
    import verify
    paths = [c.bsp_path, c.vmf_path, c.log_path, level_dir(c.level) / "spec.json", level_dir(c.level) / "elements.json"]
    paths += verify.instance_files(c.vmf_path) if c.vmf_path else []
    paths += list(getattr(c, "rule_input_paths", []))
    if c.rep.provisional:
        paths += [KIT / "assets/decisions-template.json"]
    files = {str(Path(p).resolve()): file_hash(p) for p in paths if p is not None}
    values = {i["id"]: i.get("value") for i in c.items.values() if i["id"] in c.used}
    return {"files": files, "decisions": values, "overrides": c.overrides,
            "resources": dict(md.content.reads) if md else {}}


def consume(report, n, bsp):
    """Actual step's required IDs, versions, inputs and mixed coverage, fail closed."""
    from vmap import MapData
    from project import decision_items, level_items
    why = []
    try:
        required = required_rules(report.get("step"))
    except ValueError:
        return ["报告没有有效实际步骤"]
    rows = {r["id"]: r for r in report.get("checks", [])}
    if len(rows) != len(report.get("checks", [])):
        why.append("报告含重复检查 ID")
    md = None
    vanilla = None
    for cid in required:
        row = rows.get(cid)
        if row is None:
            why.append(f"{cid} 必验规则缺失")
            continue
        if row.get("rule_version") != rule_version(cid):
            why.append(f"{cid} 规则/依赖版本过期或缺失")
        if row.get("state") not in ("pass", "not_applicable") or row.get("uncovered", 0):
            why.append(f"{cid} 静态必要条件未通过/未覆盖")
        if row.get("state") == "pass" and row.get("covered", 0) <= 0:
            why.append(f"{cid} 零覆盖不能标 pass")
        if row.get("state") == "not_applicable" and (not row.get("evidence") or row.get("applicable", 0)):
            why.append(f"{cid} 不适用缺完整母表证据")
        inputs = row.get("inputs")
        if not inputs or row.get("input_sha256") != fingerprint(inputs):
            why.append(f"{cid} 缺有效输入内容指纹")
            continue
        mandatory = [bsp, level_dir(n) / "spec.json", level_dir(n) / "elements.json"]
        if any(str(Path(p).resolve()) not in inputs.get("files", {}) for p in mandatory):
            why.append(f"{cid} 缺本次 BSP/设计输入绑定")
        current = dict(inputs)
        current["files"] = {p: file_hash(p) for p in inputs.get("files", {})}
        values = {i["id"]: i.get("value") for i in level_items(decision_items(), n)}
        current["decisions"] = {k: values.get(k) for k in inputs.get("decisions", {})}
        current["overrides"] = {k: values.get(k) for k in inputs.get("overrides", {})}
        if inputs.get("resources"):
            if md is None:
                md = MapData(bsp)
            if vanilla is None:
                import closure
                from project import local
                vanilla = closure.locked_vanilla(local().get("release", {}))
            resources = {}
            for p in inputs["resources"]:
                value = md.content.read(p)
                if value is None:
                    value = next((d for layer in vanilla if (d := layer.read(p)) is not None), None)
                resources[p] = hashlib.sha256(value).hexdigest() if value is not None else None
            current["resources"] = resources
        if fingerprint(current) != row["input_sha256"]:
            changed = [kind + ":" + p for kind in ("files", "resources", "decisions", "overrides")
                       for p, h in inputs.get(kind, {}).items() if current.get(kind, {}).get(p) != h]
            why.append(f"{cid} 实际输入内容改变：" + "、".join(changed[:3]))
    return sorted(set(why))
