"""Where the project is and what it has decided.

Every kit script reads project paths and numbers through this module, never from constants.
The project root is the directory that holds PROJECT.md and standards/decisions.json; kit.py
sets KIT_PROJECT from --project, otherwise the root is searched upward from the current directory.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
UNIT_M = 0.0254  # engine convention: 1 unit = 1 inch (references/engine-facts.md)
RUN_SPEED_U = 220  # survivor run speed, units per second (references/engine-facts.md)
COORD_MAX_U = 16384


class KitError(RuntimeError):
    """A problem the user or agent must fix (missing file, undecided value); printed without a traceback."""


@lru_cache(None)
def root() -> Path:
    env = os.environ.get("KIT_PROJECT")
    if env:
        p = Path(env).resolve()
        if not (p / "PROJECT.md").exists():
            raise KitError(f"{p} 不是项目目录（缺 PROJECT.md）")
        return p
    here = Path.cwd().resolve()
    for p in [here, *here.parents]:
        if (p / "PROJECT.md").exists() and (p / "standards" / "decisions.json").exists():
            return p
    raise KitError("找不到项目目录：在项目目录里运行，或加 --project <目录>")


def rd(p) -> dict:
    return json.loads(Path(p).read_text(encoding="utf-8"))


def wr(p, data) -> None:
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


@lru_cache(None)
def decision_items() -> list:
    return rd(root() / "standards" / "decisions.json")["items"]


class Decisions(dict):
    """id -> value of every decided item. Reading an undecided one stops the script with the step that owns it."""

    def __getitem__(self, key):
        USED.add(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        USED.add(key)
        return super().get(key, default)

    def __missing__(self, key):
        item = next((i for i in decision_items() if i["id"] == key), None)
        where = "（列表里没有这一项，从 Kit 的 assets/decisions-template.json 补上）" if item is None else (
            f"（{item['step']} 定）" if item.get("step") else "")
        raise KitError(f"待决定列表 standards/decisions.json 的 {key} 还没有值{where}")


@lru_cache(None)
def decisions() -> dict:
    return Decisions({i["id"]: i["value"] for i in decision_items() if i.get("value") is not None})


USED: set = set()  # ids of the standards this process actually read (a check report records them)


def level_items(items, level) -> list:
    """decisions.json items as one level sees them. map_budget_ratio keeps only this level's approved entries
    (and request_max only when it has one), so approving another level's budget exception does not make this
    level's check reports, generator inputs or verify reports look stale."""
    view = []
    for item in items:
        value = item.get("value")
        if item["id"] == "map_budget_ratio" and isinstance(value, dict):
            own = [e for e in value.get("approved") or [] if int(e.get("level") or 0) == int(level)]
            kept = {k: v for k, v in value.items() if k not in ("approved", "request_max")}
            if own:
                kept = {**value, "approved": own}
            item = {**item, "value": kept}
        view.append(item)
    return view


def decisions_fp(ids=None, items=None, level=None) -> str:
    """Fingerprint of the values of the given standards (default: the ones read so far in this process).
    Only values count, not why/status/notes. kit status recomputes it over the same ids. With a level, the
    values are the ones that level sees (level_items)."""
    import hashlib
    ids = sorted(USED if ids is None else ids)
    items = items if items is not None else decision_items()
    if level is not None:
        items = level_items(items, level)
    allv = {i["id"]: i.get("value") for i in items}
    vals = {k: allv.get(k) for k in ids}
    return hashlib.sha256(json.dumps(vals, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def decisions_stamp(level=None) -> dict:
    """What a check report stores: the standards it read and the fingerprint of their values."""
    return {"decisions_used": sorted(USED), "decisions_fp": decisions_fp(level=level)}


def need(key: str):
    return decisions()[key]


def budget_goal(value, level: int):
    """Budget ratio to check against, and the user-approved exception if one is recorded.

    value is decisions.json map_budget_ratio: a bare number (old projects) or
    {"goal", "warn", "fail", "request_max", "approved": [{"level", "ratio", "date", "by", "why"}]}.
    An exception counts only within request_max, and only with the user's words and date, so a
    fabricated entry shows up in review instead of silently loosening the budget.
    """
    if not isinstance(value, dict):
        return value, None
    goal = value["goal"]
    for entry in value.get("approved") or []:
        if int(entry.get("level") or 0) != int(level):
            continue
        ratio = entry.get("ratio")
        if not isinstance(ratio, (int, float)):
            raise KitError(f"map_budget_ratio.approved 里第 {level} 关的 ratio 不是数字")
        if not entry.get("why") or not entry.get("date"):
            raise KitError(f"map_budget_ratio.approved 第 {level} 关缺 why（负责人原话）或 date")
        request_max = value.get("request_max")
        if request_max is not None and ratio > request_max:
            raise KitError(
                f"第 {level} 关预算按 {ratio:.0%} 申请，超过可申请上限 {request_max:.0%}："
                "超这么多必须缩范围或降级，不能申请例外")
        return max(goal, ratio), entry
    return goal, None


@lru_cache(None)
def local() -> dict:
    p = root() / "kit.local.json"
    return rd(p) if p.exists() else {}


def mesh_generator_config(project_dir: Path | None = None) -> list[str] | None:
    """Validate and return project-locked mesh_generator command list from kit.local.json (None when disabled)."""
    p = (Path(project_dir) if project_dir is not None else root()) / "kit.local.json"
    cfg = rd(p) if p.exists() else {}
    if "mesh_generator" not in cfg or cfg["mesh_generator"] is None:
        return None
    cmd = cfg["mesh_generator"]
    if not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) and x.strip() for x in cmd):
        raise KitError("kit.local.json 的 mesh_generator 必须为 null（禁用）或非空字符串命令参数列表（项目级唯一锁死，禁止各关私换）")
    return list(cmd)


def game_dir() -> Path | None:
    g = local().get("game_dir")
    return Path(g) if g else None


@lru_cache(None)
def campaign() -> dict:
    p = root() / "design" / "plan" / "campaign.json"
    return rd(p) if p.exists() else {}


def geo_conf() -> dict:
    return campaign().get("geo", {})


@lru_cache(None)
def sources() -> dict:
    p = root() / "sources" / "index.json"
    return {i["id"]: i for i in rd(p)} if p.exists() else {}


def plan_path() -> Path:
    return root() / "design" / "plan" / "data" / "levels.json"


@lru_cache(None)
def plan() -> dict:
    p = plan_path()
    if not p.exists():
        raise KitError("还没有规划数据 design/plan/data/levels.json：先跑 kit plan build")
    return rd(p)


def plan_level(level: int):
    d = plan()
    for lv in d["levels"]:
        if lv["id"] == level:
            return d, lv
    raise KitError(f"规划数据里没有第 {level} 关")


def level_dir(level: int) -> Path:
    return root() / "design" / "detail" / f"L{level:02d}"


def events(level: int):
    p = level_dir(level) / "events.json"
    if not p.exists():
        return None
    return {e["id"]: e for e in rd(p)["events"]}


def rel(p) -> str:
    try:
        return Path(p).resolve().relative_to(root()).as_posix()
    except ValueError:
        return str(p)
