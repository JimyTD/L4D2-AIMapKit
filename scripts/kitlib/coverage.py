"""Issue-ledger deviations and per-object static-uncoverage verdicts for kit status."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from project import KitError, rd, root

CLOSED = ("已关闭", "已驳回")


def ledgers() -> list[tuple[str, dict]]:
    r = root()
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


def issues() -> list[dict]:
    return [item for _, data in ledgers() for item in data]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def coverage_issues() -> list[str]:
    """D1: fixed items must have evidence, a regress field and a hash matching the named BSP."""
    out = []
    r = root()
    fixed = [item for item in issues() if item.get("status") == "已修复"]
    if any(not item.get("evidence") for item in fixed):
        out.append(f"已修复但没有 evidence：{sum(1 for item in fixed if not item.get('evidence'))} 条")
    if any(not isinstance(item.get("regress"), list) for item in fixed):
        out.append(f"已修复但缺 regress 字段：{sum(1 for item in fixed if not isinstance(item.get('regress'), list))} 条")
    if any(isinstance(item.get("regress"), list) and not item["regress"] for item in fixed):
        out.append(f"已修复但缺 regress 字段：{sum(1 for item in fixed if isinstance(item.get('regress'), list) and not item['regress'])} 条")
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
    user_open = sum(1 for item in issues() if item.get("to") == "user" and item.get("status") not in CLOSED)
    if user_open:
        out.append(f"交给用户的未关闭条目：{user_open} 条")
    todo = r / "TODO.md"
    if todo.exists():
        sources = [r / "issues.json"] + list((r / "work").glob("L[0-9]*/gaps.json"))
        newest = max((p.stat().st_mtime for p in sources if p.exists()), default=0.0)
        if todo.stat().st_mtime <= newest:
            out.append("TODO.md 比台账旧：跑 kit todo")
    return out


def unsupported() -> dict[str, list[str]]:
    """D2: check -> object ids taken from verify.json's per-object reasons."""
    out: dict[str, list[str]] = {}
    for report in sorted((root() / "work").glob("L[0-9]*/verify.json")):
        data = rd(report)
        for check in data.get("checks", []):
            if check.get("state") != "unsupported":
                continue
            for reason in check.get("reasons", []):
                obj = reason.get("object") if isinstance(reason, dict) else None
                if isinstance(obj, str) and obj:
                    out.setdefault(check["id"], []).append(obj)
    return {key: sorted(set(value)) for key, value in out.items()}


def verdicts() -> list[dict]:
    rows = []
    for report in sorted((root() / "work").glob("L[0-9]*/uncovered.json")):
        data = rd(report)
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise KitError(f"{report.relative_to(root()).as_posix()} 应为对象数组")
        rows.extend(data)
    return rows


def uncovered_issues() -> list[str]:
    """D2: every unsupported object must have a verdict; a verdict with problems must link an issue."""
    declared = verdicts()
    seen = {(row.get("check"), row.get("object")) for row in declared}
    missing = [(check, obj) for check, objects in unsupported().items() for obj in objects
               if (check, obj) not in seen]
    out = []
    if missing:
        sample = "、".join(f"{check}:{obj}" for check, obj in missing[:3])
        out.append(f"uncovered.json 缺 {len(missing)} 个对象的结论：{sample}")
    bad_issues = [row for row in declared if row.get("verdict") == "有问题" and not row.get("issue")]
    if bad_issues:
        out.append(f"uncovered.json 标“有问题”但没登记条目：{len(bad_issues)} 条")
    return out


def completion() -> dict:
    """D3: completion signal for G9, without changing passed or C7."""
    reports = sorted((root() / "work").glob("L[0-9]*/verify.json"))
    data = rd(reports[-1]) if reports else {}
    pending = unsupported()
    rows = verdicts()
    covered = {(row.get("check"), row.get("object")) for row in rows}
    missing = [(check, obj) for check, objects in pending.items() for obj in objects
               if (check, obj) not in covered]
    problems = [row for row in rows if row.get("verdict") == "有问题"]
    only_uncovered = bool(pending) and data.get("failed", 0) == 0
    return {
        "passed": bool(data.get("passed")),
        "complete": bool(data.get("passed")) or (only_uncovered and not missing and not problems),
        "uncovered_count": sum(len(objects) for objects in pending.values()),
        "missing_count": len(missing),
        "problem_count": len(problems),
    }
