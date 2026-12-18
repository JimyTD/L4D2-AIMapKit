"""Controller watchdog and operational summaries: kit health, kit brief, kit dashboard."""

from __future__ import annotations

import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from project import KitError, level_dir, rd, root

STEP_ORDER = ("G3", "G4", "G5", "G6", "G7", "G9")
WORK_PROCS = ("vbsp.exe", "vvis.exe", "vrad.exe", "studiomdl.exe", "blender.exe", "vbsp", "vvis", "vrad", "blender")
STEP_GROUP_MAP = {
    "G3": ("fresh", "compile", "geometry", "walk", "doors"),
    "G4": ("logic", "level", "interact", "entities", "supply", "hazard"),
    "G5": ("resources", "text", "models", "looks", "scenery_plan", "scenery_geo", "scenery_view", "scenery_surface"),
    "G6": ("placement", "dressing", "supply_support"),
    "G7": ("light", "vis", "scenery_visual"),
    "G9": (),
}


def active_work_processes() -> list[str]:
    """Detect running compile/render tools so watchdog never kills an active long build."""
    found = []
    try:
        if sys.platform.startswith("win"):
            out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=10)
            for line in (out.stdout or "").splitlines():
                name = line.split(",")[0].strip().strip('"').lower()
                if name in WORK_PROCS:
                    found.append(name)
        else:
            out = subprocess.run(["ps", "-eo", "comm="], capture_output=True, text=True, timeout=10)
            for line in (out.stdout or "").splitlines():
                name = line.strip().lower()
                if name in WORK_PROCS:
                    found.append(name)
    except (OSError, subprocess.SubprocessError):
        return []
    return sorted(set(found))


def _latest_mtime(paths: list[Path]) -> float:
    best = 0.0
    for p in paths:
        try:
            if p.exists():
                best = max(best, p.stat().st_mtime)
        except OSError:
            continue
    return best


def _level_dirs(project: Path, level: int | None = None) -> list[Path]:
    base = project / "design" / "detail"
    if level is not None:
        ld = base / f"L{level:02d}"
        return [ld] if ld.exists() else []
    return sorted(base.glob("L[0-9]*")) if base.exists() else []


def _step_state(project: Path, L: str) -> dict:
    p = project / "work" / L / "step-state.json"
    if p.exists():
        try:
            data = rd(p)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    stamps_dir = project / "build" / L / "stamps"
    passed = []
    for s in STEP_ORDER:
        if (stamps_dir / f"{s}.json").exists():
            passed.append(s)
    current = "G3"
    for s in STEP_ORDER:
        if s not in passed:
            current = s
            break
    else:
        current = "G9"
    return {"level": L, "current_step": current, "steps": {s: {"status": "passed" if s in passed else "pending"} for s in STEP_ORDER}}


def _open_issues_for(project: Path, L: str | None = None, role: str | None = None) -> list[dict]:
    import coverage
    out = []
    for item in coverage.issues(project):
        if item.get("status") in coverage.CLOSED:
            continue
        if L:
            text = f"{item.get('to', '')} {item.get('id', '')} {item.get('element', '')}"
            if L not in text and f"L{int(L[1:]):d}" not in text and item.get("to") != "user":
                continue
        if role and role not in ("controller", "user"):
            to = str(item.get("to") or "")
            if role == "design" and "设计" not in to and "design" not in to and "修订" not in to:
                continue
            if role == "build" and "生成" not in to and "build" not in to:
                continue
        out.append(item)
    return out


def _locks(project: Path) -> list[dict]:
    ldir = project / ".kit-locks"
    if not ldir.exists():
        return []
    rows = []
    for f in sorted(ldir.glob("*.json")):
        try:
            d = rd(f)
            if isinstance(d, dict):
                d.setdefault("name", f.stem)
                rows.append(d)
        except Exception:
            rows.append({"name": f.stem, "corrupt": True})
    return rows


def health(level: int | None = None, stale_minutes: int = 30, as_json: bool = False,
           project: Path | None = None) -> int:
    """Controller watchdog heartbeat check: inspect active processes, step state, staleness and blockers."""
    r = project or root()
    procs = active_work_processes()
    locks = _locks(r)
    now = time.time()
    rows = []
    for ld in _level_dirs(r, level):
        L = ld.name
        st = _step_state(r, L)
        cur = st.get("current_step", "G3")
        watch_files = [
            r / "logs" / f"{L}-build.md",
            r / "logs" / f"{L}-design.md",
            r / "work" / L / "verify.json",
            r / "work" / L / "step-state.json",
            r / "build" / L / "stamps" / f"{cur}.json",
        ]
        mt = _latest_mtime(watch_files)
        idle_min = round((now - mt) / 60.0, 1) if mt > 0 else None
        issues = _open_issues_for(r, L)
        user_wait = [i for i in issues if i.get("to") == "user"]
        reopen_trip = [i for i in issues if int(i.get("reopen_count", 0) or 0) >= 3]
        replaces = int((st.get("watchdog") or {}).get("consecutive_replacements", 0) or 0)
        if reopen_trip or replaces >= 2:
            state, action = "circuit_breaker", "escalate_user"
        elif user_wait:
            state, action = "waiting_user", "notify_user"
        elif procs:
            state, action = "active_process", "skip"
        elif idle_min is not None and idle_min > stale_minutes:
            state, action = "idle_stale", "wake_or_replace"
        else:
            state, action = "active", "skip"
        rows.append({
            "level": L,
            "current_step": cur,
            "state": state,
            "action": action,
            "idle_minutes": idle_min,
            "user_blockers": len(user_wait),
            "circuit_breakers": len(reopen_trip),
            "consecutive_replacements": replaces,
        })
    payload = {
        "checked_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "active_processes": procs,
        "locks": locks,
        "levels": rows,
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    print(f"kit health @ {payload['checked_at']}")
    print(f"活跃编译/渲染进程：{', '.join(procs) if procs else '无'}")
    print(f"当前互斥锁：{len(locks)} 个" + ("" if not locks else "（" + "、".join(l.get("name", "?") for l in locks) + "）"))
    if not rows:
        print("尚无详设/生成关卡")
        return 0
    for row in rows:
        idle = "无记录" if row["idle_minutes"] is None else f"{row['idle_minutes']} min"
        print(f"- {row['level']} | 当前步 {row['current_step']} | 状态 {row['state']} | 建议 {row['action']} | 距上次推进 {idle}"
              + (f" | 待用户 {row['user_blockers']}" if row["user_blockers"] else "")
              + (f" | 熔断 {row['circuit_breakers']}" if row["circuit_breakers"] else ""))
    return 0


def _last_log_section(log_path: Path, max_lines: int = 35) -> list[str]:
    if not log_path.exists():
        return []
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    starts = [i for i, ln in enumerate(lines) if ln.startswith("## ")]
    sec = lines[starts[-1]:] if starts else lines[-max_lines:]
    return sec[:max_lines]


def brief(role: str, level: int | None = None, project: Path | None = None) -> int:
    """Emit a minimal handoff packet for a new/resumed session without reading full logs/ledgers."""
    r = project or root()
    L = f"L{level:02d}" if level is not None else None
    print(f"# 接班包：{role}" + (f" / {L}" if L else ""))
    if L:
        st = _step_state(r, L)
        print(f"- 唯一当前步：{st.get('current_step', 'G3')}")
        steps_line = "  ".join(f"{s}:{st.get('steps', {}).get(s, {}).get('status', 'pending')}" for s in STEP_ORDER)
        print(f"- 步骤链：{steps_line}")
    else:
        for ld in _level_dirs(r):
            st = _step_state(r, ld.name)
            print(f"- {ld.name} 当前步：{st.get('current_step', 'G3')}")
    issues = _open_issues_for(r, L, role)
    print(f"- 未关闭相关条目：{len(issues)} 条")
    for it in issues[:12]:
        print(f"  - {it.get('id', '?')} [{it.get('status', '待处理')}] -> {it.get('to', '?')}：{str(it.get('problem', ''))[:90]}")
    import kb
    print("- KB 提醒：")
    kb.adoption_notice()
    if L:
        log_name = f"{L}-design.md" if role in ("design", "revision") else f"{L}-build.md"
        sec = _last_log_section(r / "logs" / log_name)
        if sec:
            print(f"- 日志末节（logs/{log_name}）：")
            for ln in sec:
                print("  " + ln)
    return 0


def _step_of_check(check: dict) -> str:
    grp = str(check.get("group") or "")
    cid = str(check.get("id") or "")
    if cid == "S2":
        return "G6"
    if cid in ("N6a",):
        return "G5"
    if cid in ("N6b",):
        return "G7"
    for step, groups in STEP_GROUP_MAP.items():
        if grp in groups:
            return step
    return "G9"


def dashboard(level: int | None = None, as_json: bool = False, project: Path | None = None) -> int:
    """Strictly step-ordered (G3->G4->G5->G6->G7->G9) level status dashboard."""
    r = project or root()
    out_levels = []
    for ld in _level_dirs(r, level):
        L = ld.name
        st = _step_state(r, L)
        vp = r / "work" / L / "verify.json"
        vdata = rd(vp) if vp.exists() else {}
        by_step = {s: {"pass": 0, "fail": 0, "warn": 0, "unsupported": 0, "pending_full": 0, "fail_ids": []} for s in STEP_ORDER}
        for chk in vdata.get("checks", []):
            s = _step_of_check(chk)
            bucket = by_step.setdefault(s, {"pass": 0, "fail": 0, "warn": 0, "unsupported": 0, "pending_full": 0, "fail_ids": []})
            state = chk.get("state")
            if state == "fail":
                bucket["fail"] += 1
                bucket["fail_ids"].append(chk.get("id", "?"))
            elif state == "unsupported":
                bucket["unsupported"] += 1
            elif state == "pending_full":
                bucket["pending_full"] += 1
            elif state == "pass":
                bucket["pass"] += 1
        deliv_p = ld / "deliverables.json"
        deliv_total = len(rd(deliv_p).get("items", [])) if deliv_p.exists() else None
        first_blocking = next((s for s in STEP_ORDER if by_step[s]["fail"] > 0), None)
        out_levels.append({
            "level": L,
            "current_step": st.get("current_step", "G3"),
            "deliverables_total": deliv_total,
            "first_blocking_step": first_blocking,
            "steps": by_step,
        })
    if as_json:
        print(json.dumps({"levels": out_levels}, ensure_ascii=False, indent=2))
        return 0
    print("# kit dashboard（按 G3 → G4 → G5 → G6 → G7 → G9 严格排序）")
    if not out_levels:
        print("尚无详设/生成关卡")
        return 0
    for lv in out_levels:
        blk = lv["first_blocking_step"] or "无失败项"
        dt = f"，交付细目 {lv['deliverables_total']} 条" if lv["deliverables_total"] is not None else ""
        print(f"\n## {lv['level']}（当前步：{lv['current_step']}；最早阻塞步：{blk}{dt}）")
        for s in STEP_ORDER:
            b = lv["steps"][s]
            ids = (" [" + ", ".join(b["fail_ids"][:8]) + "]") if b["fail_ids"] else ""
            print(f"  {s}: pass={b['pass']} fail={b['fail']} unsupported={b['unsupported']} pending_full={b['pending_full']}{ids}")
    return 0
