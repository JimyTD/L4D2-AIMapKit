"""Controller watchdog and operational summaries: kit health, kit brief, kit dashboard."""

from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from project import KitError, level_dir, rd, root, wr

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
            text = f"{item.get('to', '')} {item.get('id', '')} {item.get('element', '')} {item.get('problem', '')}"
            lv_short = f"L{int(L[1:]):d}"
            if L not in text and lv_short not in text:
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


def watchdog_config(project: Path | None = None) -> dict:
    """Read watchdog defaults from kit.local.json agents block (defaults: enabled=auto_handoff, interval=30m, stale=30m)."""
    r = project or root()
    lp = r / "kit.local.json"
    agents = {}
    if lp.exists():
        try:
            loc = rd(lp)
            if isinstance(loc, dict) and isinstance(loc.get("agents"), dict):
                agents = loc["agents"]
        except Exception:
            pass
    enabled = agents.get("watchdog")
    if enabled is None:
        enabled = bool(agents.get("auto_handoff", True))
    interval = int(agents.get("watchdog_interval_min", 30) or 30)
    stale = int(agents.get("watchdog_stale_min", interval) or interval)
    return {"enabled": bool(enabled), "interval_min": max(1, interval), "stale_min": max(1, stale)}


def record_watchdog(level: int, event: str, note: str = "", project: Path | None = None) -> dict:
    """Persist wake/replace/reset counters into work/L<nn>/step-state.json so watchdog never relies on memory."""
    import stepgate
    r = project or root()
    L = f"L{level:02d}"
    st = stepgate.compute_state(level, project=r, write_file=False)
    cur = st.get("current_step", "G3")
    wd = dict(st.get("watchdog") or {})
    if wd.get("step") != cur:
        wd = {"step": cur, "consecutive_wakes": 0, "consecutive_replacements": 0}
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")
    if event == "wake":
        wd["consecutive_wakes"] = int(wd.get("consecutive_wakes", 0) or 0) + 1
        wd["last_wake_at"] = now_iso
    elif event == "replace":
        wd["consecutive_replacements"] = int(wd.get("consecutive_replacements", 0) or 0) + 1
        wd["consecutive_wakes"] = 0
        wd["last_replace_at"] = now_iso
    elif event == "reset":
        wd = {"step": cur, "consecutive_wakes": 0, "consecutive_replacements": 0, "reset_at": now_iso}
    else:
        raise KitError(f"未知看门狗事件：{event}")
    if note:
        wd["note"] = note
    st["watchdog"] = wd
    sp = stepgate.state_path(r, L)
    sp.parent.mkdir(parents=True, exist_ok=True)
    wr(sp, st)
    return wd


def health(level: int | None = None, stale_minutes: int | None = None, as_json: bool = False,
           project: Path | None = None, record_wake: bool = False, record_replace: bool = False,
           reset_watchdog: bool = False, note: str = "") -> int:
    """Controller watchdog heartbeat check: inspect active processes, step state, staleness and blockers."""
    r = project or root()
    wcfg = watchdog_config(r)
    if stale_minutes is None:
        stale_minutes = wcfg["stale_min"]
    if record_wake or record_replace or reset_watchdog:
        if level is None:
            raise KitError("记录看门狗计数必须指定 --level <关号>")
        ev = "reset" if reset_watchdog else ("replace" if record_replace else "wake")
        wd = record_watchdog(level, ev, note=note, project=r)
        if not as_json:
            print(f"已更新 L{level:02d} 看门狗计数（{ev}）：step={wd['step']} wakes={wd['consecutive_wakes']} replacements={wd['consecutive_replacements']}")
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
        vp = r / "work" / L / "verify.json"
        vdata = rd(vp) if vp.exists() else {}
        r3_stopped = len(((vdata.get("ident") or {}).get("stopped") or [])) if isinstance(vdata, dict) else 0
        r4_stopped = len(((vdata.get("blind_summary") or {}).get("stopped") or [])) if isinstance(vdata, dict) else 0
        wd_blk = st.get("watchdog") or {}
        wakes = int(wd_blk.get("consecutive_wakes", 0) or 0)
        replaces = int(wd_blk.get("consecutive_replacements", 0) or 0)
        if reopen_trip or replaces >= 2 or r3_stopped > 0 or r4_stopped > 0:
            state, action = "circuit_breaker", "escalate_user"
        elif procs:
            state, action = "active_process", "skip"
        elif wakes >= 2:
            state, action = "unresponsive", "replace_session"
        elif idle_min is not None and idle_min <= stale_minutes:
            state, action = "active", "skip"
        elif user_wait:
            state, action = "waiting_user", "notify_user"
        elif idle_min is not None and idle_min > stale_minutes:
            state, action = "idle_stale", "wake"
        else:
            state, action = "active", "skip"
        rows.append({
            "level": L,
            "current_step": cur,
            "state": state,
            "action": action,
            "idle_minutes": idle_min,
            "user_blockers": len(user_wait),
            "circuit_breakers": len(reopen_trip) + r3_stopped + r4_stopped,
            "r3_stopped": r3_stopped,
            "r4_stopped": r4_stopped,
            "consecutive_wakes": wakes,
            "consecutive_replacements": replaces,
        })
    has_active_work = any(row["state"] not in ("waiting_user", "circuit_breaker") for row in rows)
    recommended_heartbeat = "ACTIVE" if (wcfg["enabled"] and has_active_work) else "PAUSED"
    payload = {
        "checked_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "watchdog": {**wcfg, "recommended_status": recommended_heartbeat},
        "active_processes": procs,
        "locks": locks,
        "levels": rows,
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    print(f"kit health @ {payload['checked_at']}")
    print(f"看门狗策略：{'开启' if wcfg['enabled'] else '关闭'}（默认每 {wcfg['interval_min']} min 巡检，空闲阈值 {stale_minutes} min；建议定时任务状态：{recommended_heartbeat}）")
    print(f"活跃编译/渲染进程：{', '.join(procs) if procs else '无'}")
    print(f"当前互斥锁：{len(locks)} 个" + ("" if not locks else "（" + "、".join(l.get("name", "?") for l in locks) + "）"))
    if not rows:
        print("尚无详设/生成关卡")
        return 0
    for row in rows:
        idle = "无记录" if row["idle_minutes"] is None else f"{row['idle_minutes']} min"
        print(f"- {row['level']} | 当前步 {row['current_step']} | 状态 {row['state']} | 建议 {row['action']} | 距上次推进 {idle}"
              + (f" | 已唤醒 {row['consecutive_wakes']}/2" if row["consecutive_wakes"] else "")
              + (f" | 已换班 {row['consecutive_replacements']}/2" if row["consecutive_replacements"] else "")
              + (f" | 待用户 {row['user_blockers']}" if row["user_blockers"] else "")
              + (f" | 熔断 {row['circuit_breakers']}" if row["circuit_breakers"] else "")
              + (f"（R3:{row['r3_stopped']}）" if row.get("r3_stopped") else "")
              + (f"（R4:{row['r4_stopped']}）" if row.get("r4_stopped") else ""))
    return 0


def _last_log_section(log_path: Path, max_lines: int = 35) -> list[str]:
    if not log_path.exists():
        return []
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    starts = [i for i, ln in enumerate(lines) if ln.startswith("## ")]
    sec = lines[starts[-1]:] if starts else lines[-max_lines:]
    return sec[:max_lines]


def trivial_fixes_for(project: Path, level_tag: str | None = None) -> list[dict]:
    """Collect `[规则自动纠错]` records from design/REVIEW-LOG.md (optionally filtered to one level `L<nn>`)."""
    rlog = project / "design" / "REVIEW-LOG.md"
    out: list[dict] = []
    if rlog.is_file():
        pat = re.compile(r"^-\s*\[规则自动纠错\]\s+(\S+)\s+(\S+)\s+trivial_fix:(\S+)\s+sha:(\S+)(?:（改动：([^）]*)）)?[：:]?(.*)$")
        for ln in rlog.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = pat.match(ln.strip())
            if not m:
                continue
            unit, dt, iid, sha, diff_s, note = m.groups()
            if level_tag and not unit.startswith(f"{level_tag}/"):
                continue
            out.append({
                "unit": unit, "date": dt, "issue_id": iid, "sha": sha,
                "diff": (diff_s or "").strip(), "note": (note or "").strip(),
            })
    return out


ROLE_IRON_RULES: dict[str, list[str]] = {
    "controller": [
        "纯监工不干执行活：不写业务代码、不碰 Kit、不跑生成/编译、不替执行线排查、不读长对话。",
        "零放行权与零私设口径权：步骤推进全听脚本硬闸；仅跨关定案 scope=engineering 工程参数，严禁把技术阈值推给老板。",
        "看门狗巡检防误杀：每次先跑 kit health 查活进程与锁，正常推进跳过，连催 2 次不动再换班，连换 2 次熔断报用户。",
        "熔断与拍板收口：遇 R3/R4 3 轮熔断或重开 3 次，汇总跨线根因与选项呈报老板裁决，分派后即撒手。",
    ],
    "design": [
        "唯一真源、先查实再写：绝不编造虚假 vista/假照片或为过脚本核验填假数据。",
        "交付内容必须进正本与细目：要生成线造出的建筑、大件、植被与群组允差全部结构化登记，不留口头要求。",
        "严守步骤与停顿边界：不做 G 步骤执行活、不替生成线排查；只在规定停顿点集中问用户。",
        "技术错误内部闭环：规范/坐标/结构自洽错误直接修闭，不拿纯工程数值去请示老板。",
    ],
    "build": [
        "谨慎编译、攒批修闭：先离线读完 verify.json/VMF/BSP 一次改齐再编译，严禁单点改坐标轮番往 build/tmp/ 试探编译。",
        "严禁绕闸与造假：不改设计文件、不缩放非门扇模型、不暗改首轮机位、不原图重交空转、不手写盲审结论。",
        "第 2 轮视觉失败派外援：R3 或 R4 连续第 2 轮未过（进第 3 轮前）先派 agents.main 看图开像素级整改单（与下轮盲审严格隔离、严禁写入 handed/）。",
        "按单步硬闸收口：G5 → G6 → G7 严禁混跑；静态检查与本步细目 100% 销账后再开 R3/R4 盲审，3 轮熔断停手交老板裁决。",
    ],
    "revision": [
        "严守批准边界：只改问题清单里已登记且用户同意修订的条目，不顺手改未批设计、不结束等修订的会话。",
        "严禁为过检填假数据：所有补注须基于事实与参照，不放宽判据、不造虚假 vista/照片引用。",
        "区分受控纠错与重拍：合规纯数据纠错走 kit approve <单元> --fix-of <条目ID>，触及玩法/路线/核心几何必须交用户重拍。",
        "改完闭环核验：重跑 kit spec 与受影响核验，更新本线日志与交接后再结项交回。",
    ],
}


def brief(role: str, level: int | None = None, project: Path | None = None) -> int:
    """Emit a minimal handoff packet for a new/resumed session without reading full logs/ledgers."""
    r = project or root()
    L = f"L{level:02d}" if level is not None else None
    print(f"# 接班包：{role}" + (f" / {L}" if L else ""))
    rules = ROLE_IRON_RULES.get(role) or ROLE_IRON_RULES.get(str(role).lower())
    if rules:
        print(f"## 角色铁律（{role}）")
        for rule in rules:
            print(f"- {rule}")
    cur_step = None
    if L:
        st = _step_state(r, L)
        cur_step = st.get("current_step", "G3")
        print(f"- 唯一当前步：{cur_step}")
        steps_line = "  ".join(f"{s}:{st.get('steps', {}).get(s, {}).get('status', 'pending')}" for s in STEP_ORDER)
        print(f"- 步骤链：{steps_line}")
        vp = r / "work" / L / "verify.json"
        if vp.exists():
            try:
                vdata = rd(vp)
            except Exception:
                vdata = {}
            fail_counts: dict[str, int] = {}
            fail_by_cid: dict[str, list[str]] = {}
            for f in vdata.get("findings") or []:
                if f.get("severity", "FAIL") == "FAIL":
                    cid = str(f.get("check") or "?")
                    fail_counts[cid] = fail_counts.get(cid, 0) + 1
                    fail_by_cid.setdefault(cid, []).append(str(f.get("title") or f.get("what") or "")[:90])
            step_fails = []
            step_fail_cids = []
            for chk in vdata.get("checks") or []:
                if chk.get("state") == "fail" and _step_of_check(chk) == cur_step:
                    cid = str(chk.get("id") or "?")
                    cnt = fail_counts.get(cid)
                    step_fails.append(f"{cid}({cnt})" if cnt else cid)
                    step_fail_cids.append(cid)
            if step_fails:
                print(f"- 当前步（{cur_step}）失败摘要：{'、'.join(step_fails)}")
                core_lines = []
                for cid in step_fail_cids:
                    for msg in fail_by_cid.get(cid, [])[:2]:
                        core_lines.append(f"  - [{cid}] {msg}")
                        if len(core_lines) >= 5:
                            break
                    if len(core_lines) >= 5:
                        break
                for cl in core_lines:
                    print(cl)
            else:
                print(f"- 当前步（{cur_step}）失败摘要：0 项失败")
    else:
        for ld in _level_dirs(r):
            st = _step_state(r, ld.name)
            print(f"- {ld.name} 当前步：{st.get('current_step', 'G3')}")
    issues = _open_issues_for(r, L, role)
    fixed_issues = [it for it in issues if str(it.get("status") or "").strip() == "已修复"]
    active_pairs = [(idx_i, it) for idx_i, it in enumerate(issues) if str(it.get("status") or "").strip() != "已修复"]

    def _issue_prio(pair: tuple[int, dict]) -> tuple[int, str, int]:
        idx_i, it = pair
        stt = str(it.get("status") or "待处理").strip()
        if stt == "待处理":
            rank = 0
        elif stt.startswith("已答复"):
            rank = 1
        elif stt == "已驳回":
            rank = 2
        else:
            rank = 3
        # Newest first within the same status bucket: descending date (if any), then descending ledger order
        dt = str(it.get("updated_at") or it.get("created_at") or "")
        inv_dt = "".join(chr(0x10FFFF - ord(ch)) for ch in dt[:19]) if dt else "\U0010ffff"
        return (rank, inv_dt, -idx_i)

    active_pairs.sort(key=_issue_prio)
    active_issues = [it for _, it in active_pairs]
    tail_note = f"（另已修复待关闭 {len(fixed_issues)} 条，已折叠）" if fixed_issues else ""
    print(f"- 待办相关条目：{len(active_issues)} 条{tail_note}")
    for it in active_issues[:12]:
        print(f"  - {it.get('id', '?')} [{it.get('status', '待处理')}] -> {it.get('to', '?')}：{str(it.get('problem', ''))[:90]}")
    import kb
    print("- KB 提醒：")
    kb.adoption_notice()
    if role in ("controller", "build"):
        tfixes = trivial_fixes_for(r, L)
        if tfixes:
            print(f"- 规则自动纠错汇总（待 G9 交付「只是告诉你的」明示给老板）：{len(tfixes)} 条")
            for tf in tfixes[-6:]:
                print(f"  - {tf['unit']} ({tf['issue_id']}): {tf['diff'] or tf['note']}")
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
        r3_stopped = len(((vdata.get("ident") or {}).get("stopped") or [])) if isinstance(vdata, dict) else 0
        r4_stopped = len(((vdata.get("blind_summary") or {}).get("stopped") or [])) if isinstance(vdata, dict) else 0
        tfixes = trivial_fixes_for(r, L)
        out_levels.append({
            "level": L,
            "current_step": st.get("current_step", "G3"),
            "deliverables_total": deliv_total,
            "first_blocking_step": first_blocking,
            "r3_stopped": r3_stopped,
            "r4_stopped": r4_stopped,
            "trivial_fixes": tfixes,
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
        stop_tag = ""
        if lv.get("r3_stopped") or lv.get("r4_stopped"):
            stop_tag = f"；熔断 R3={lv.get('r3_stopped', 0)}/R4={lv.get('r4_stopped', 0)}"
        tf_list = lv.get("trivial_fixes") or []
        tf_tag = f"；规则自动纠错 {len(tf_list)} 条（G9 须汇总）" if tf_list else ""
        print(f"\n## {lv['level']}（当前步：{lv['current_step']}；最早阻塞步：{blk}{dt}{stop_tag}{tf_tag}）")
        for s in STEP_ORDER:
            b = lv["steps"][s]
            ids = (" [" + ", ".join(b["fail_ids"][:8]) + "]") if b["fail_ids"] else ""
            print(f"  {s}: pass={b['pass']} fail={b['fail']} unsupported={b['unsupported']} pending_full={b['pending_full']}{ids}")
        if tf_list:
            print("  规则自动纠错记录（G9 交付明示）：" + "；".join(f"{x['unit']}[{x['issue_id']}:{x['diff']}]" for x in tf_list[-5:]))
    return 0
