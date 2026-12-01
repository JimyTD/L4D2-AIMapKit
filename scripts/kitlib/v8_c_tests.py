"""Focused checks for kit todo: four blocks, grouping and handwritten-file protection."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

import todo


ISSUES = [
    {"id": "u1", "to": "user", "status": "待处理", "problem": "要不要换路线", "note": "建议换；挡住 D3", "evidence": "design/REVIEW-LOG.md"},
    {"id": "r1", "status": "已修复", "problem": "门扇太窄", "regress": ["C2"], "regress_why": "进游戏从主路线过门"},
    {"id": "r2", "status": "已修复", "problem": "按钮没反应", "regress": []},
    {"id": "d1", "to": "design", "status": "待处理", "problem": "封路高度不对"},
    {"id": "x1", "to": "build", "status": "已关闭", "problem": "先例已核"},
]
GAPS = [
    {"id": "g1", "to": "user", "status": "已答复", "problem": "取舍未定", "note": "建议甲；挡住 G4", "evidence": "work/L01/review.html"},
    {"id": "g2", "status": "已修复", "problem": "换关实体", "regress": ["C1", "C2"], "regress_why": "走到终点换关"},
    {"id": "g3", "to": "build", "status": "已修复", "problem": "提示没加", "regress": []},
]


def write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def run() -> int:
    bad = 0
    tmp = Path(tempfile.mkdtemp(prefix="kit_v8_todo_"))

    def expect(what, passed, detail=""):
        nonlocal bad
        print(("OK   " if passed else "FAIL ") + "kit todo：" + what + ("" if passed else f"\n{detail[-800:]}"))
        bad += 0 if passed else 1

    try:
        os.environ["KIT_PROJECT"] = str(tmp)
        (tmp / "PROJECT.md").write_text("# 测试项目\n", encoding="utf-8")
        (tmp / "standards").mkdir()
        (tmp / "standards" / "decisions.json").write_text('{"items": []}', encoding="utf-8")
        write(tmp / "issues.json", ISSUES)
        write(tmp / "work" / "L01" / "gaps.json", GAPS)
        code = todo.todo()
        text = (tmp / "TODO.md").read_text(encoding="utf-8")
        expect("生成四块和文件头", code == 0 and text.startswith(todo.HEADER)
               and all(head in text for head in ("## 等你定", "## 等你验收", "## 开发中", "## 已关闭")), text)
        expect("等你定列出 to=user 未关闭条目及详情文件",
               "u1：要不要换路线" in text and "design/REVIEW-LOG.md" in text
               and "g1：取舍未定" in text and "work/L01/review.html" in text, text)
        expect("等你验收按 G10 任务分组，不列空 regress",
               "- C1：进游戏测什么" in text and "- C2：进游戏测什么" in text
               and text.count("g2") == 2 and "r2" not in text and "未写接收方" not in text, text)
        expect("开发中按接收方分组，已关闭只给数量",
               "- design" in text and "d1：待处理" in text and "r2" not in text
               and "x1" not in text and "1 条" in text, text)

        (tmp / "TODO.md").write_text("# 手写清单\n不要覆盖。\n", encoding="utf-8")
        code = todo.todo()
        text = (tmp / "TODO.md").read_text(encoding="utf-8")
        expect("手写 TODO.md 不覆盖并提示迁移", code == 1 and text == "# 手写清单\n不要覆盖。\n", text)

        (tmp / "work" / "L01" / "gaps.json").write_text("{}", encoding="utf-8")
        try:
            todo.ledgers()
            expect("台账格式坏样本报错", False)
        except todo.KitError:
            expect("台账格式坏样本报错", True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return bad


if __name__ == "__main__":
    raise SystemExit(1 if run() else 0)
