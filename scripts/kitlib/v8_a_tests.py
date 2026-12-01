"""Focused checks for kit agents: generated block, project area preservation and legacy migration."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import agents
from project import KitError


def run() -> int:
    bad = 0
    tmp = Path(tempfile.mkdtemp(prefix="kit_v8_agents_"))
    try:
        project = tmp / "project"
        shutil.copytree(Path(__file__).resolve().parents[2] / "assets" / "selftest-project", project)
        path = project / "AGENTS.md"
        legacy = "# 旧规则\n原样进入项目区。\n"
        path.write_text(legacy, encoding="utf-8")
        original = path.read_text(encoding="utf-8")

        def expect(what, passed):
            nonlocal bad
            print(("OK   " if passed else "FAIL ") + "kit agents：" + what)
            bad += 0 if passed else 1

        import os
        os.environ["KIT_PROJECT"] = str(project)
        code = agents.agents()
        generated = path.read_text(encoding="utf-8")
        expect("旧文件没有标记时整段进入项目区", code == 0 and generated.startswith(agents.block())
               and generated.split(agents.END, 1)[1].lstrip("\r\n") == legacy
               and legacy not in agents.block())

        addition = "\n## 项目补充\n逐字保留。\n"
        path.write_text(generated + addition, encoding="utf-8")
        text = path.read_text(encoding="utf-8")
        before_project = text[text.index(agents.END) + len(agents.END):].lstrip("\r\n")
        agents.agents()
        after = path.read_text(encoding="utf-8")
        after_project = after[after.index(agents.END) + len(agents.END):].lstrip("\r\n")
        expect("重写 Kit 区时项目区逐字不变", after_project == before_project and "逐字保留。" in after_project)

        path.write_text(after.replace("偏离 Kit", "偏离 KitX"), encoding="utf-8")
        expect("Kit 区被改后 status 报过期", agents.status_text() == "AGENTS.md 的 Kit 区过期：跑 kit agents")
        agents.agents()
        expect("跑 kit agents 后过期提示消失", agents.status_text() == "")

        path.write_text("前言\n" + agents.block() + "\n项目区\n", encoding="utf-8")
        try:
            agents.agents()
            expect("Kit 区前有内容时拒绝覆盖", False)
        except KitError:
            expect("Kit 区前有内容时拒绝覆盖", True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad


if __name__ == "__main__":
    raise SystemExit(1 if run() else 0)
