"""Focused checks for the new status deviations and per-object uncovery verdicts."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

import coverage


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def run() -> int:
    bad = 0
    tmp = Path(tempfile.mkdtemp(prefix="kit_v8_status_"))

    def expect(what, passed, detail=""):
        nonlocal bad
        if not isinstance(detail, str):
            detail = repr(detail)
        print(("OK   " if passed else "FAIL ") + "kit status：" + what + ("" if passed else f"\n{detail[-800:]}"))
        bad += 0 if passed else 1

    try:
        os.environ["KIT_PROJECT"] = str(tmp)
        (tmp / "PROJECT.md").write_text("# 测试项目\n", encoding="utf-8")
        write(tmp / "standards" / "decisions.json", {"items": []})
        report = {"failed": 0, "passed": False, "checks": [
            {"id": "A5", "state": "unsupported", "reasons": [{"object": "brush:1"}, {"object": "brush:2"}]},
        ], "findings": []}
        write(tmp / "work" / "L01" / "verify.json", report)
        write(tmp / "issues.json", [
            {"id": "i2", "to": "user", "status": "待处理", "problem": "取舍"},
        ])
        problems = coverage.coverage_issues()
        expect("好样本：空 regress 不算偏差", not any("缺 regress 字段" in p for p in problems), problems)
        expect("坏样本：用户未关闭条目报出", any("交给用户的未关闭条目：1" in p for p in problems), problems)

        issues = json.loads((tmp / "issues.json").read_text(encoding="utf-8"))
        issues = [item for item in issues if item.get("id") != "i1"]
        issues.append({"id": "i3", "status": "已修复"})
        issues.append({"id": "i4", "status": "已修复", "evidence": "a.md", "regress": [], "evidence_map": {"bsp": "map.bsp", "sha256": "bad"}})
        write(tmp / "issues.json", issues)
        (tmp / "map.bsp").write_bytes(b"current map")
        problems = coverage.coverage_issues()
        text = " ".join(problems)
        expect("坏样本：缺 evidence、缺 regress、地图 hash 不一致都报出",
               "已修复但没有 evidence" in text and "已修复但缺 regress 字段" in text
               and "evidence_map.sha256 和当前地图不一致" in text, problems)
        (tmp / "TODO.md").write_text("# 手写 TODO\n", encoding="utf-8")
        import time as _time
        _time.sleep(0.01)
        (tmp / "issues.json").write_text(json.dumps(issues, ensure_ascii=False), encoding="utf-8")
        expect("坏样本：TODO.md 比台账旧报出", any("TODO.md 比台账旧" in p for p in coverage.coverage_issues()), problems)

        missing = coverage.uncovered_issues()
        expect("坏样本：uncovered.json 缺对象报出", any("缺 2 个对象的结论" in m for m in missing), missing)
        write(tmp / "work" / "L01" / "uncovered.json", [
            {"check": "A5", "object": "brush:1", "verdict": "无问题", "why": "同模型", "evidence": "最终地图复算"},
            {"check": "A5", "object": "brush:2", "verdict": "有问题", "why": "接触面高度不对", "evidence": "近景"},
        ])
        expect("坏样本：有问题但没有条目报出", any("没登记条目：1" in m for m in coverage.uncovered_issues()), missing)
        rows = json.loads((tmp / "work" / "L01" / "uncovered.json").read_text(encoding="utf-8"))
        rows[1]["verdict"] = "无问题"
        write(tmp / "work" / "L01" / "uncovered.json", rows)
        expect("好样本：每个对象都有结论后可完成", coverage.uncovered_issues() == []
               and coverage.completion()["complete"] is True, coverage.completion())
        expect("G9 判定不改 passed", coverage.completion()["passed"] is False, coverage.completion())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad


if __name__ == "__main__":
    raise SystemExit(1 if run() else 0)
