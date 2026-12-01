"""Generate the project's four-block TODO.md from issues.json and every level's gaps.json."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from project import KitError, rd, root

HEADER = "由 kit todo 生成，不手改"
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


def value(item: dict, key: str, kind: type = str):
    got = item.get(key)
    return got if isinstance(got, kind) and got else None


def blocks(rows: list[tuple[str, dict]]) -> list[str]:
    waiting, accepting, active, done = [], defaultdict(list), defaultdict(list), 0
    for source, item in rows:
        status = value(item, "status") or "待处理"
        if status in CLOSED:
            done += 1
            continue
        identity = value(item, "id") or f"{source}#{len(rows)}"
        owner = value(item, "to") or "未写接收方"
        if status == "已修复" and isinstance(item.get("regress"), list) and item["regress"]:
            for task in item["regress"]:
                if isinstance(task, str) and task:
                    accepting[task].append((identity, item))
            continue
        if owner == "user":
            waiting.append((identity, item, source))
            continue
        active[owner].append((identity, item))

    out = ["## 等你定", ""]
    if waiting:
        for identity, item, source in waiting:
            out.append(f"- {identity}：{value(item, 'problem') or '（没写问题）'}")
            out.append(f"  - 建议和挡住什么：{value(item, 'note') or '（没写）'}")
            out.append(f"  - 详情文件：{value(item, 'evidence') or source}")
    else:
        out.append("无")

    out += ["", "## 等你验收", ""]
    if accepting:
        for task in sorted(accepting):
            out.append(f"- {task}：进游戏测什么")
            for identity, item in accepting[task]:
                detail = value(item, "problem") or "（没写测什么）"
                out.append(f"  - {identity}：{detail}")
    else:
        out.append("无")

    out += ["", "## 开发中", ""]
    if active:
        for owner in sorted(active):
            out.append(f"- {owner}")
            for identity, item in active[owner]:
                status = value(item, "status") or "待处理"
                out.append(f"  - {identity}：{status}；{value(item, 'problem') or '（没写问题）'}")
    else:
        out.append("无")

    out += ["", "## 已关闭", "", f"{done} 条", ""]
    return out


def render(project: Path | None = None) -> str:
    rows = []
    for source, data in ledgers(project):
        for item in data:
            rows.append((source, item))
    return HEADER + "\n\n# 待办\n\n" + "\n".join(blocks(rows))


def todo(project: Path | None = None) -> int:
    path = (project or root()) / "TODO.md"
    text = render(project)
    if path.exists():
        old = path.read_text(encoding="utf-8")
        if not old.startswith(HEADER):
            print("项目已有手写 TODO.md：不覆盖，先把条目迁到 issues.json 和各关 gaps.json")
            return 1
        if old == text:
            print("TODO.md 已是最新")
            return 0
    path.write_text(text, encoding="utf-8")
    print("已写 TODO.md")
    return 0
