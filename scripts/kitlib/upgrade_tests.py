"""Targeted self-tests for KIT-U01..KIT-U09 upgrade rules and deterministic scripts."""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
from contextlib import redirect_stdout
from pathlib import Path


def _expect(bad: list[int], what: str, passed: bool, detail="") -> None:
    print(("OK   " if passed else "FAIL ") + what + ("" if passed else f"：{detail}"))
    if not passed:
        bad[0] += 1


def test_u02_ops() -> int:
    import ops
    import agents

    bad = [0]
    tmp = Path(tempfile.mkdtemp(prefix="kit_u02_"))
    try:
        (tmp / "PROJECT.md").write_text("# test\n", encoding="utf-8")
        (tmp / "design" / "detail" / "L01").mkdir(parents=True)
        (tmp / "work" / "L01").mkdir(parents=True)
        (tmp / "logs").mkdir(parents=True)
        (tmp / "logs" / "L01-build.md").write_text("## 节1\n旧\n## 节2\n最新推进内容\n", encoding="utf-8")
        (tmp / "work" / "L01" / "step-state.json").write_text(
            json.dumps({"level": "L01", "current_step": "G5", "steps": {"G3": {"status": "passed"}, "G4": {"status": "passed"}, "G5": {"status": "active"}}}),
            encoding="utf-8",
        )
        (tmp / "work" / "L01" / "verify.json").write_text(
            json.dumps({"checks": [
                {"id": "W1", "group": "walk", "state": "pass"},
                {"id": "N8", "group": "scenery_geo", "state": "fail"},
                {"id": "R4", "group": "dressing", "state": "fail"},
            ]}),
            encoding="utf-8",
        )
        (tmp / "issues.json").write_text(
            json.dumps([{"id": "I-1", "to": "L01 生成", "status": "待处理", "problem": "测试项", "reopen_count": 3}]),
            encoding="utf-8",
        )
        buf = io.StringIO()
        with redirect_stdout(buf):
            ops.health(level=1, as_json=True, project=tmp)
        h = json.loads(buf.getvalue())
        _expect(bad, "kit health：识别熔断状态并建议 escalate_user",
                h["levels"][0]["state"] == "circuit_breaker" and h["levels"][0]["action"] == "escalate_user", h)

        buf = io.StringIO()
        with redirect_stdout(buf):
            ops.dashboard(level=1, as_json=True, project=tmp)
        d = json.loads(buf.getvalue())
        _expect(bad, "kit dashboard：严格定位最早阻塞步为 G5（先于 G6）",
                d["levels"][0]["first_blocking_step"] == "G5" and "N8" in d["levels"][0]["steps"]["G5"]["fail_ids"], d)

        buf = io.StringIO()
        with redirect_stdout(buf):
            ops.brief("build", level=1, project=tmp)
        btext = buf.getvalue()
        _expect(bad, "kit brief：输出唯一当前步、相关条目与日志末节",
                "唯一当前步：G5" in btext and "I-1" in btext and "最新推进内容" in btext, btext)

        blk = agents.block()
        _expect(bad, "kit agents 同步写入第一原则与纯监工红线",
                "第一原则（用户角色）" in blk and "总控（纯监工）" in blk and "无放行权" in blk, blk[:200])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad[0]


def run() -> int:
    return test_u02_ops()
