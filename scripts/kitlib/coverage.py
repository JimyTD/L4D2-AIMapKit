"""Issue-ledger deviations and per-object static-uncoverage verdicts for kit status."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from project import KitError, rd, root

CLOSED = ("已关闭", "已驳回")


def ledgers(project: Path | None = None) -> list[tuple[str, dict]]:
    r = project or root()
    out = []
    main = r / "issues.json"
    if main.exists():
        out.append(("issues.json", rd(main)))
    for gap in sorted((r / "work").glob("L[0-9]*/gaps.json")):
        out.append((gap.relative_to(r).as_posix(), rd(gap)))
    for name, data in out:
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise KitError(f"{name} 应为对象数组")
    return out


def issues(project: Path | None = None) -> list[dict]:
    return [item for _, data in ledgers(project) for item in data]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def coverage_issues(project: Path | None = None) -> list[str]:
    """D1: fixed items must have evidence, a regress field and a hash matching the named BSP."""
    out = []
    r = project or root()
    fixed = [item for item in issues(project) if item.get("status") == "已修复"]
    if any(not item.get("evidence") for item in fixed):
        out.append(f"已修复但没有 evidence：{sum(1 for item in fixed if not item.get('evidence'))} 条")
    missing_regress = sum(1 for item in fixed if "regress" not in item or not isinstance(item["regress"], list))
    if missing_regress:
        out.append(f"已修复但缺 regress 字段：{missing_regress} 条")
    stale = 0
    for item in fixed:
        em = item.get("evidence_map") or {}
        if not isinstance(em, dict) or not em.get("bsp") or not em.get("sha256"):
            continue
        bsp = r / str(em["bsp"])
        if not bsp.exists() or sha256(bsp) != em["sha256"]:
            stale += 1
    if stale:
        out.append(f"已修复但 evidence_map.sha256 和当前地图不一致：{stale} 条")
    user_open = sum(1 for item in issues(project) if item.get("to") == "user" and item.get("status") not in CLOSED)
    if user_open:
        out.append(f"交给用户的未关闭条目：{user_open} 条")
    todo = r / "TODO.md"
    if todo.exists():
        sources = [r / "issues.json"] + list((r / "work").glob("L[0-9]*/gaps.json"))
        newest = max((p.stat().st_mtime for p in sources if p.exists()), default=0.0)
        if todo.stat().st_mtime <= newest:
            out.append("TODO.md 比台账旧：跑 kit todo")
    return out


def unsupported(project: Path | None = None) -> dict[str, list[str]]:
    """D2: check -> object ids taken from verify.json's per-object reasons."""
    out: dict[str, list[str]] = {}
    for report in sorted(((project or root()) / "work").glob("L[0-9]*/verify.json")):
        data = rd(report)
        for check in data.get("checks", []):
            if check.get("state") != "unsupported":
                continue
            for reason in check.get("reasons", []):
                obj = reason.get("object") if isinstance(reason, dict) else None
                if isinstance(obj, str) and obj:
                    out.setdefault(check["id"], []).append(obj)
    return {key: sorted(set(value)) for key, value in out.items()}


def verdicts(project: Path | None = None) -> list[dict]:
    rows = []
    r = project or root()
    for report in sorted((r / "work").glob("L[0-9]*/uncovered.json")):
        data = rd(report)
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise KitError(f"{report.relative_to(r).as_posix()} 应为对象数组")
        rows.extend(data)
    return rows


def uncovered_issues(project: Path | None = None) -> list[str]:
    """D2: every unsupported object must have a verdict; a verdict with problems must link an issue."""
    declared = verdicts(project)
    seen = {(row.get("check"), row.get("object")) for row in declared}
    missing = [(check, obj) for check, objects in unsupported(project).items() for obj in objects
               if (check, obj) not in seen]
    out = []
    if missing:
        sample = "、".join(f"{check}:{obj}" for check, obj in missing[:3])
        out.append(f"uncovered.json 缺 {len(missing)} 个对象的结论：{sample}")
    bad_issues = [row for row in declared if row.get("verdict") == "有问题" and not row.get("issue")]
    if bad_issues:
        out.append(f"uncovered.json 标“有问题”但没登记条目：{len(bad_issues)} 条")
    bad_ok = [row for row in declared if row.get("verdict") == "无问题" and not (row.get("reason") or row.get("why"))]
    if bad_ok:
        out.append(f"uncovered.json 标“无问题”但缺理由（why/reason）：{len(bad_ok)} 条")
    reopen_tripped = [item for item in issues(project)
                      if item.get("status") not in CLOSED and int(item.get("reopen_count", 0) or 0) >= 3]
    if reopen_tripped:
        out.append(f"触发 3 次重开自动熔断（须交负责人查根因）：{len(reopen_tripped)} 条")
    return out
