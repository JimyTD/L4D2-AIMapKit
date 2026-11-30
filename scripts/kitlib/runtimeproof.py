"""Validate recorded runtime evidence and bounded dependency inheritance.

Never manufacture a PASS from compilation or an unchanged element key.
"""
from __future__ import annotations

import re

HASH = re.compile(r"^[0-9a-f]{64}$")
REQUIRED = ("starting_conditions", "operation", "expected", "actual", "evidence", "dependency_scope_evidence")


def validate(record):
    if not isinstance(record, dict):
        return {"state": "unsupported", "reason": "运行记录不是可核对的对象"}
    missing = [k for k in REQUIRED if not record.get(k)]
    for k in ("package_sha256", "bsp_sha256"):
        if not HASH.fullmatch(str(record.get(k, ""))):
            missing.append(k)
    # No NAV is an explicit version fact; an absent nav field is missing evidence.
    if "nav_sha256" not in record or (record["nav_sha256"] is not None and not HASH.fullmatch(str(record["nav_sha256"]))):
        missing.append("nav_sha256")
    deps = record.get("dependencies", {})
    if not isinstance(deps, dict) or not deps or any(not HASH.fullmatch(str(h)) for h in deps.values()):
        missing.append("dependencies")
    if missing:
        return {"state": "unsupported", "reason": "旧/缺证据运行记录不能迁移为 PASS：" + "、".join(missing)}
    if record.get("result") != "pass":
        return {"state": "pending_runtime" if record.get("result") is None else "fail", "reason": "运行未验或有实际反馈"}
    return {"state": "pass", "reason": "对应版本的实际操作/结果/证据完整；依赖范围由记录证据界定"}


def inherit(record, current_dependencies, scope_evidence):
    state = validate(record)
    if state["state"] != "pass":
        return state
    if not scope_evidence or not isinstance(current_dependencies, dict) or set(current_dependencies) != set(record["dependencies"]):
        return {"state": "unsupported", "reason": "影响范围待分析；不能只凭元素 key 继承或一律要求重玩整图"}
    changed = [p for p, h in current_dependencies.items() if h != record["dependencies"][p]]
    if changed:
        return {"state": "pending_runtime", "reason": "已知依赖改变，定点重验：" + "、".join(changed)}
    return {"state": "pass", "reason": "范围证据充分且全部相关依赖未变，可继承原运行证据"}
