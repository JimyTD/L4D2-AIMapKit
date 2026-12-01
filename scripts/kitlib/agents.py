"""Generate the Kit-owned block in a project's AGENTS.md.

The text comes from SKILL.md and sessions.md. Everything after the end marker is the
project's own area and is never rewritten here.
"""

from __future__ import annotations

import re
from pathlib import Path

from project import KIT, KitError, root

BEGIN = "<!-- kit:begin -->"
END = "<!-- kit:end -->"
NOTE = "项目区写本项目的补充；要偏离 Kit 的写明“偏离 Kit：……”，在本项目以项目区为准。"


def section(name: str, heading: str) -> str:
    lines = (KIT / name).read_text(encoding="utf-8").splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == heading), None)
    if start is None:
        raise KitError(f"{name} 里没有“{heading}”")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start:end]).rstrip()


def block() -> str:
    hard = section("SKILL.md", "## 硬规则（违反就停下）")
    roles = section("references/sessions.md", "## 有哪些会话")
    text = "\n".join([BEGIN, "# 工作规则", "", hard, "", roles, "", NOTE, END])
    return re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)


def parts(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    if BEGIN not in text or END not in text:
        return "", text
    before, rest = text.split(BEGIN, 1)
    if before.strip():
        raise KitError(f"{path.name} 的 Kit 区前有内容；把内容移到项目区后再跑 kit agents")
    _, project = rest.split(END, 1)
    project = project.lstrip("\r\n")
    return text[:text.index(END) + len(END)], project


def status_text(project: Path | None = None) -> str:
    path = (project or root()) / "AGENTS.md"
    if not path.exists():
        return "AGENTS.md 的 Kit 区过期：跑 kit agents"
    current, _ = parts(path)
    return "" if current == block() else "AGENTS.md 的 Kit 区过期：跑 kit agents"


def agents(project: Path | None = None) -> int:
    path = (project or root()) / "AGENTS.md"
    if path.exists():
        current, project = parts(path)
        if not current:
            print("旧 AGENTS.md 没有 Kit 区：原内容整体放进项目区，请自己清理与 Kit 重复的规则")
    else:
        project = ""
    text = block() + ("\n" + project if project else "\n")
    path.write_text(text, encoding="utf-8")
    print("已写 AGENTS.md 的 Kit 区；项目区没改")
    return 0
