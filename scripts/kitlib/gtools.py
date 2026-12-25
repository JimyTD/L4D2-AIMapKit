"""Deterministic generation & delivery helper checks replacing manual-checks.md busywork (KIT-U06).

All BSP-side tools read compiled maps/design data directly (never generator private intermediates)
to preserve verification independence.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import math
import re
from pathlib import Path

from project import KitError, level_dir, rd, rel, root, wr

U = 0.0254


def art_check(project: Path | None = None) -> int:
    """G0 deterministic check: standards/art.md exists, referenced Sxxxx sources exist, G0 decisions filled."""
    r = project or root()
    art = r / "standards" / "art.md"
    bad = []
    if not art.exists():
        bad.append("缺少 standards/art.md")
    else:
        text = art.read_text(encoding="utf-8")
        idx_p = r / "sources" / "index.json"
        valid_s = {s.get("id") for s in (rd(idx_p) if idx_p.exists() else []) if isinstance(s, dict)}
        for sid in sorted(set(re.findall(r"\bS\d{4}\b", text))):
            if valid_s and sid not in valid_s:
                bad.append(f"standards/art.md 引用了不存在的资料 {sid}")
    dec_p = r / "standards" / "decisions.json"
    if dec_p.exists():
        for item in rd(dec_p).get("items", []):
            if item.get("step") == "G0" and item.get("value") is None:
                bad.append(f"G0 待决定项 {item.get('id')} 尚未填值")
    for b in bad:
        print("FAIL " + b)
    print(f"art check: {len(bad)} 个问题")
    return 1 if bad else 0


def refs_check(level: int, project: Path | None = None) -> int:
    """G2 deterministic check: refs.json source references exist and landmark references are official/confirmed."""
    r = project or root()
    L = f"L{level:02d}"
    rp = r / "work" / "refs" / "refs.json"
    if not rp.exists():
        rp = r / "work" / L / "refs.json"
    if not rp.exists():
        print(f"FAIL 找不到 refs.json（work/refs/refs.json 或 work/{L}/refs.json）")
        return 1
    data = rd(rp)
    idx_p = r / "sources" / "index.json"
    idx = {s.get("id"): s for s in (rd(idx_p) if idx_p.exists() else []) if isinstance(s, dict)}
    bad = []
    types = data.get("types", data if isinstance(data, list) else [])
    for row in types:
        if not isinstance(row, dict):
            continue
        rid = row.get("id") or row.get("name") or "?"
        refs = row.get("refs") or []
        for sid in refs:
            if sid not in idx:
                bad.append(f"{rid} 引用了不存在的资料 {sid}")
            elif row.get("landmark") and idx[sid].get("grade") not in ("官方", "实测", "确认"):
                bad.append(f"地标 {rid} 引用的 {sid} 等级为 {idx[sid].get('grade')}（需官方/实测/确认）")
    for b in bad:
        print("FAIL " + b)
    print(f"refs check {L}: {len(types)} 项，{len(bad)} 个问题")
    return 1 if bad else 0


def model_check(level: int | None = None, project: Path | None = None) -> int:
    """G5 deterministic check: verify models.json entries have valid coarse category and size_u."""
    import deliverables
    r = project or root()
    candidates = [r / "work" / "models.json"]
    if level is not None:
        candidates.append(r / "work" / f"L{level:02d}" / "models.json")
    found = [p for p in candidates if p.exists()]
    if not found:
        print("FAIL 找不到 work/models.json")
        return 1
    bad = []
    total = 0
    for p in found:
        data = rd(p)
        rows = data if isinstance(data, list) else data.get("models", [])
        for row in rows:
            if not isinstance(row, dict):
                continue
            total += 1
            mp = str(row.get("path") or "")
            cat = str(row.get("category") or "").strip().lower()
            if not mp:
                bad.append(f"{p.name} 存在缺 path 的条目")
            if cat and cat not in deliverables.CATEGORIES:
                bad.append(f"{mp} 的 category={cat} 不在 10 类粗闭集内")
            sz = row.get("size_u")
            if sz is not None and (not isinstance(sz, list) or len(sz) != 3 or any(float(v) <= 0 for v in sz)):
                bad.append(f"{mp} 的 size_u 非正三元组：{sz}")
            tm = row.get("text_materials")
            if tm is not None and (not isinstance(tm, list) or not all(isinstance(x, str) and x.strip() for x in tm)):
                bad.append(f"{mp} 的 text_materials 须为非空字符串列表：{tm}")
    for b in bad:
        print("FAIL " + b)
    print(f"model check: {total} 个模型，{len(bad)} 个问题")
    return 1 if bad else 0


def invalidate(level: int, project: Path | None = None) -> int:
    """G9 deterministic diff between build/L<nn>/parts.json and work/L<nn>/delivered/parts.json -> invalidated.json."""
    r = project or root()
    L = f"L{level:02d}"
    cur_p = r / "build" / L / "parts.json"
    prev_p = r / "work" / L / "delivered" / "parts.json"
    if not cur_p.exists():
        raise KitError(f"缺少 {rel(cur_p)}")
    cur = {row.get("key"): row for row in rd(cur_p) if isinstance(row, dict) and row.get("key")}
    prev = {row.get("key"): row for row in rd(prev_p) if isinstance(row, dict) and row.get("key")} if prev_p.exists() else {}
    changed_keys = []
    nav_invalid = not prev_p.exists()
    for k in sorted(set(cur) | set(prev)):
        a, b = prev.get(k), cur.get(k)
        if a != b:
            changed_keys.append(k)
            if a is None or b is None or a.get("bbox_u") != b.get("bbox_u") or a.get("blocks") != b.get("blocks"):
                nav_invalid = True
    out = {
        "schema": "kit.invalidated/1.0",
        "level": level,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "nav_redo": nav_invalid,
        "changed_keys": changed_keys,
    }
    out_p = r / "work" / L / "invalidated.json"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    wr(out_p, out)
    print(f"invalidate {L}: 变动 {len(changed_keys)} 个 key，导航重做={'是' if nav_invalid else '否'}；{out_p.name}")
    return 0


def delivery_draft(level: int, project: Path | None = None) -> int:
    """G9 deterministic delivery message summary built from verify.json + deliverables-check.json."""
    r = project or root()
    L = f"L{level:02d}"
    vp = r / "work" / L / "verify.json"
    if not vp.exists():
        raise KitError(f"缺少 work/{L}/verify.json：先跑 kit verify {level}")
    v = rd(vp)
    dl_p = r / "work" / L / "deliverables-check.json"
    dl = rd(dl_p) if dl_p.exists() else None
    checks = v.get("checks", [])
    n_pass = sum(1 for c in checks if c.get("state") == "pass")
    n_fail = sum(1 for c in checks if c.get("state") == "fail")
    n_unc = len(v.get("static_uncovered") or [])
    lines = [
        f"# {L} G9 成品交付草稿（脚本自动生成）",
        "",
        f"- 地图：`{v.get('map', {}).get('bsp', '?')}`（sha256: `{str(v.get('map', {}).get('bsp_sha256', ''))[:16]}`）",
        f"- 编译模式：{v.get('build', {}).get('mode', '?')}；错误 {n_fail} 条；静态未覆盖 {n_unc} 项",
        f"- 硬标准检查：通过 {n_pass} / 失败 {n_fail} / 静态未覆盖 {n_unc}",
    ]
    if dl:
        lines.append(f"- 交付细目销账：通过 {dl.get('cleared', 0)} / 缺失 {dl.get('missing', 0)} / 豁免 {dl.get('exempt', 0)}")
    ident = v.get("ident")
    if isinstance(ident, dict):
        lines.append(f"- 外观要素表（R3）：必做 {ident.get('must', 0)}，通过 {ident.get('complete', 0)}，"
                     f"不一样 {len(ident.get('different') or [])}，不可比 {len(ident.get('incomparable') or [])}，"
                     f"放弃 {len(ident.get('dropped') or [])}")
    out_p = r / "work" / L / "delivery-draft.md"
    out_p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


def locate(level: int, x: float, y: float, z: float, project: Path | None = None) -> int:
    """G10 deterministic coordinate lookup: map getpos (x,y,z) in Hammer units to nearest parts.json keys."""
    r = project or root()
    L = f"L{level:02d}"
    pp = r / "build" / L / "parts.json"
    if not pp.exists():
        raise KitError(f"缺少 build/{L}/parts.json")
    rows = rd(pp)
    hits = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        bb = row.get("bbox_u")
        if not (isinstance(bb, list) and len(bb) == 2 and len(bb[0]) == 3 and len(bb[1]) == 3):
            continue
        lo, hi = bb
        dx = max(lo[0] - x, 0.0, x - hi[0])
        dy = max(lo[1] - y, 0.0, y - hi[1])
        dz = max(lo[2] - z, 0.0, z - hi[2])
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        hits.append((dist, row.get("key", "?"), row.get("what") or row.get("kind") or ""))
    hits.sort(key=lambda t: t[0])
    for dist, k, desc in hits[:5]:
        tag = "命中" if dist < 1e-3 else f"距 {dist:.1f}u"
        print(f"- {k}（{tag}）{desc}")
    if not hits:
        print("parts.json 中无可定位 bbox_u 条目")
    return 0


def handover_gen(level: int, project: Path | None = None) -> int:
    """G10 deterministic human-todo.json generator from invalidated.json + followups.json."""
    r = project or root()
    L = f"L{level:02d}"
    inv_p = r / "work" / L / "invalidated.json"
    inv = rd(inv_p) if inv_p.exists() else {"nav_redo": True, "changed_keys": []}
    tasks = []
    if inv.get("nav_redo", True):
        tasks.append({"id": f"{L}-nav", "kind": "nav", "what": f"进游戏生成或复核 {L} 导航网格（.nav）", "result": None})
    tasks.append({"id": f"{L}-playtest-route", "kind": "playtest", "what": f"从起点试走到终点核对手感、光照、音效与导演节奏", "result": None})
    for i, k in enumerate(inv.get("changed_keys", [])[:20], 1):
        tasks.append({"id": f"{L}-chg-{i}", "kind": "regression", "key": k, "what": f"回归改动元素 {k}", "result": None})
    out_p = r / "work" / L / "human-todo.json"
    out_p.parent.mkdir(parents=True, exist_ok=True)
    wr(out_p, tasks)
    print(f"handover gen {L}: 写出 {len(tasks)} 条人工任务至 work/{L}/human-todo.json")
    return 0
