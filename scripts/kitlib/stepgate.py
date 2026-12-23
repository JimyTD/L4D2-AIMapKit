"""Atomic step state machine, chained stamps (build/L<nn>/stamps/G<k>.json),
hard sequential gate, and deterministic rework impact propagation (kit impact).
"""

from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path

from project import KitError, rd, root, wr

STEPS = ("G3", "G4", "G5", "G6", "G7", "G9")
IDX = {s: i for i, s in enumerate(STEPS)}


def _sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()[:16]


def _design_slice_sha(project: Path, L: str) -> str:
    ld = project / "design" / "detail" / L
    h = hashlib.sha256()
    for name in ("spec.json", "elements.json", "deliverables.json", "ident.json"):
        p = ld / name
        if p.exists():
            if name == "spec.json":
                try:
                    d = rd(p)
                    d.pop("standards", None)
                    h.update(json.dumps(d, ensure_ascii=False, sort_keys=True).encode("utf-8"))
                except Exception:
                    h.update(p.read_bytes())
            else:
                h.update(p.read_bytes())
    return h.hexdigest()[:16]


def stamps_dir(project: Path, L: str) -> Path:
    return project / "build" / L / "stamps"


def stamp_path(project: Path, L: str, step: str) -> Path:
    return stamps_dir(project, L) / f"{step.upper()}.json"


def state_path(project: Path, L: str) -> Path:
    return project / "work" / L / "step-state.json"


def override_path(project: Path, L: str) -> Path:
    return project / "work" / L / "step-override.json"


def has_user_override(project: Path, L: str, step: str) -> bool:
    p = override_path(project, L)
    if not p.exists():
        return False
    try:
        data = rd(p)
        entry = data.get(step.upper()) if isinstance(data, dict) else None
        return isinstance(entry, dict) and bool(entry.get("approval")) and bool(entry.get("reason"))
    except Exception:
        return False


def load_stamp(project: Path, L: str, step: str) -> dict | None:
    p = stamp_path(project, L, step)
    if not p.exists():
        return None
    try:
        d = rd(p)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def compute_state(level: int, project: Path | None = None, write_file: bool = False) -> dict:
    r = project or root()
    L = f"L{level:02d}"
    dsha = _design_slice_sha(r, L)
    steps_info = {}
    prev_sha = ""
    chain_broken = False
    current = "G3"
    picked = False

    for s in STEPS:
        st = load_stamp(r, L, s)
        if st is None:
            status = "pending" if not picked else "locked"
            reason = "尚未通过本步核验"
            if not picked:
                current = s
                picked = True
            chain_broken = True
        elif chain_broken:
            status = "stale"
            reason = "上游步骤未通过或已过期"
        elif st.get("status") == "stale":
            status = "stale"
            reason = st.get("stale_reason") or "已标过期，需重新核验"
            if not picked:
                current = s
                picked = True
            chain_broken = True
        elif dsha and st.get("design_sha") and st.get("design_sha") != dsha:
            status = "stale"
            reason = "设计数据（spec/deliverables/ident）在落章后已修改"
            if not picked:
                current = s
                picked = True
            chain_broken = True
        elif prev_sha and st.get("upstream_stamp_sha") and st.get("upstream_stamp_sha") != prev_sha:
            status = "stale"
            reason = "上游步骤落章指纹已变化"
            if not picked:
                current = s
                picked = True
            chain_broken = True
        elif st.get("passed"):
            status = "passed"
            reason = ""
            prev_sha = str(st.get("stamp_sha") or _sha_bytes(json.dumps(st, sort_keys=True).encode("utf-8")))
        else:
            status = "active"
            reason = "本步核验未通过"
            if not picked:
                current = s
                picked = True
            chain_broken = True
        steps_info[s] = {"status": status, "reason": reason, "stamp_sha": (st or {}).get("stamp_sha", "")}

    if not picked:
        current = "G9"
    prev_watchdog = None
    sp = state_path(r, L)
    if sp.exists():
        try:
            old_st = rd(sp)
            if isinstance(old_st, dict) and old_st.get("current_step") == current and isinstance(old_st.get("watchdog"), dict):
                prev_watchdog = old_st["watchdog"]
        except Exception:
            pass
    state = {
        "schema": "kit.step-state/1.0",
        "level": L,
        "current_step": current,
        "design_sha": dsha,
        "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "steps": steps_info,
        **({"watchdog": prev_watchdog} if prev_watchdog else {}),
    }
    if write_file:
        sp.parent.mkdir(parents=True, exist_ok=True)
        wr(sp, state)
    return state


def check_gate(level: int, target_step: str, project: Path | None = None, enforce: bool = True) -> list[str]:
    r = project or root()
    L = f"L{level:02d}"
    step = target_step.upper()
    if step not in IDX:
        return [f"未知步骤：{step}"]
    if not enforce or step == "G3" or has_user_override(r, L, step):
        return []
    st = compute_state(level, project=r)
    has_any_stamp = any(stamp_path(r, L, s).exists() for s in STEPS) or state_path(r, L).exists()
    if not has_any_stamp:
        return []
    errs = []
    for prev in STEPS[:IDX[step]]:
        info = st["steps"].get(prev, {})
        if info.get("status") != "passed":
            errs.append(f"前序步骤 {prev} 状态为 {info.get('status', 'pending')}（{info.get('reason') or '未通过'}），当前唯一允许步骤为 {st['current_step']}，禁止跨步执行 {step}")
            break
    return errs


def record_stamp(level: int, step: str, passed: bool, vmf_sha: str = "", bsp_sha: str = "",
                 build_mode: str = "quick", project: Path | None = None,
                 coverage_complete: bool | None = None) -> dict:
    r = project or root()
    L = f"L{level:02d}"
    step = step.upper()
    if step not in IDX:
        raise KitError(f"未知步骤：{step}")
    if step == "G9" and coverage_complete is False:
        passed = False
    # Only write chained stamps once sequential tracking is active (starting from G3 or step-state exists)
    # so legacy one-shot calls at G6/G9 do not create a broken chain missing G3.
    if step != "G3" and not state_path(r, L).exists() and not stamp_path(r, L, "G3").exists():
        return {}
    prev_sha = ""
    if IDX[step] > 0:
        prev = load_stamp(r, L, STEPS[IDX[step] - 1])
        prev_sha = str((prev or {}).get("stamp_sha") or "")
    rec = {
        "schema": "kit.stamp/1.0",
        "level": L,
        "step": step,
        "passed": bool(passed),
        "status": "passed" if passed else "failed",
        "build_mode": build_mode,
        **({"coverage_complete": bool(coverage_complete)} if coverage_complete is not None else {}),
        "design_sha": _design_slice_sha(r, L),
        "upstream_stamp_sha": prev_sha,
        "vmf_sha": vmf_sha,
        "bsp_sha": bsp_sha,
        "written_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    rec["stamp_sha"] = _sha_bytes(json.dumps(rec, sort_keys=True).encode("utf-8"))
    p = stamp_path(r, L, step)
    p.parent.mkdir(parents=True, exist_ok=True)
    wr(p, rec)
    compute_state(level, project=r, write_file=True)
    return rec


def invalidate_from(level: int, earliest_step: str, reason: str, project: Path | None = None) -> dict:
    r = project or root()
    L = f"L{level:02d}"
    step = earliest_step.upper()
    if step not in IDX:
        raise KitError(f"未知步骤：{step}")
    for s in STEPS[IDX[step]:]:
        p = stamp_path(r, L, s)
        if p.exists():
            d = rd(p)
            if isinstance(d, dict):
                d["status"] = "stale"
                d["passed"] = False
                d["stale_reason"] = reason
                wr(p, d)
    return compute_state(level, project=r, write_file=True)


def blind_gate(level: int, project: Path | None = None) -> list[str]:
    r = project or root()
    L = f"L{level:02d}"
    errs = check_gate(level, "G6", project=r)
    dl_p = r / "work" / L / "deliverables-check.json"
    if dl_p.exists():
        dl = rd(dl_p)
        if int(dl.get("missing", 0) or 0) > 0:
            miss = [e["id"] for e in dl.get("entries", []) if e.get("status") == "missing"][:5]
            errs.append(f"交付细目未 100% 销账（缺 {dl['missing']} 条：{', '.join(miss)}），禁止开启室内盲审")
    return errs


IMPACT_RULES = [
    ("design/plan/", "P3", "G3", "规划变动：需核对引用关设计，下游生成从 G3 起标过期"),
    ("layout.json", "D5", "G3", "总图原点/朝向变动：从 D5 与 G3 起全部标过期（导航/试走作废）"),
    ("grades.json", "D1", "G5", "分级/地标变动：从 D1 与 G5 起标过期"),
    ("events.json", "D5", "G4", "事件变动：从 D5 与 G4 起标过期"),
    ("structures/", "D2", "G3", "结构体改动：回到 D2 核验，下游 G3 起标过期（未受影响房间按指纹复用）"),
    ("areas/", "D3", "G3", "开放区改动：回到 D3 核验，下游 G3 起标过期（未受影响房间按指纹复用）"),
    ("standards/art.md", "G0", "G5", "美术规范改动：G5→G7→G9 标过期"),
    ("work/style.json", "G5", "G5", "外观规则改动：G5→G7→G9 标过期"),
    ("dressing/", "G6", "G6", "室内布景改动：G6→G7→G9 标过期"),
    ("environment", "G7", "G7", "环境/光照改动：G7→G9 标过期"),
]


def impact(level: int, changed_paths: list[str], apply: bool = False, project: Path | None = None) -> int:
    r = project or root()
    L = f"L{level:02d}"
    earliest_g = None
    hits = []
    for cp in changed_paths:
        norm = str(cp).replace("\\", "/")
        for pat, d_step, g_step, desc in IMPACT_RULES:
            if pat in norm:
                hits.append({"path": norm, "design_step": d_step, "build_step": g_step, "desc": desc})
                if earliest_g is None or IDX[g_step] < IDX[earliest_g]:
                    earliest_g = g_step
                break
    if earliest_g is None and changed_paths:
        earliest_g = "G5"
    print(f"# kit impact {L}")
    for h in hits:
        print(f"- {h['path']} → 最早设计步 {h['design_step']} / 生成步 {h['build_step']}（{h['desc']}）")
    if earliest_g:
        downstream = " → ".join(STEPS[IDX[earliest_g]:])
        print(f"结论：生成线回拨至 {earliest_g}；下游 {downstream} 全部标过期（重跑时未变房间/细目按 visual_sha 指纹局部复用）。")
        if apply:
            st = invalidate_from(level, earliest_g, f"kit impact 回拨（{', '.join(changed_paths[:3])}）", project=r)
            print(f"已写入 step-state.json：current_step = {st['current_step']}")
    else:
        print("无受影响步骤")
    return 0
