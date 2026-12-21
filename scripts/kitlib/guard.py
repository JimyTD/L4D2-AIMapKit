"""Cross-line governance tools: controlled issue ledger (kit issue), role-based file ownership guard
(kit guard commit), and crash-safe PID/TTL mutex locks (kit lock) (KIT-U07).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from project import KitError, rd, root, wr

VALID_STATUSES = ("待处理", "已答复", "已修复", "已驳回", "已关闭")


def _sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if sys.platform.startswith("win"):
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, timeout=5)
            return str(pid) in (out.stdout or "")
        os.kill(pid, 0)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- kit lock

def lock_dir(project: Path | None = None) -> Path:
    return (project or root()) / ".kit-locks"


def lock_clean_stale(project: Path | None = None) -> int:
    ld = lock_dir(project)
    if not ld.exists():
        print("lock clean-stale: 无锁目录")
        return 0
    now = time.time()
    removed = 0
    for f in sorted(ld.glob("*.json")):
        try:
            d = rd(f)
            pid = int(d.get("pid", 0) or 0)
            exp = float(d.get("expires_at", 0) or 0)
            stale = (exp > 0 and now > exp) or (pid > 0 and not _pid_alive(pid))
        except Exception:
            stale = True
        if stale:
            f.unlink(missing_ok=True)
            removed += 1
    print(f"lock clean-stale: 清理 {removed} 个过期/死进程锁")
    return 0


def lock_acquire(name: str, holder: str, ttl_minutes: int = 120, project: Path | None = None) -> int:
    lock_clean_stale(project)
    ld = lock_dir(project)
    ld.mkdir(parents=True, exist_ok=True)
    p = ld / f"{name}.json"
    if p.exists():
        d = rd(p)
        raise KitError(f"锁 {name} 已被 {d.get('holder', '?')}（pid={d.get('pid', '?')}）占用，不可并发")
    now = time.time()
    rec = {
        "name": name,
        "holder": holder,
        "pid": os.getpid(),
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "expires_at": now + ttl_minutes * 60.0,
    }
    wr(p, rec)
    print(f"已获取锁：{name}（holder={holder}, ttl={ttl_minutes}m）")
    return 0


def lock_release(name: str, project: Path | None = None) -> int:
    p = lock_dir(project) / f"{name}.json"
    if p.exists():
        p.unlink()
        print(f"已释放锁：{name}")
    else:
        print(f"锁 {name} 不存在")
    return 0


# ---------------------------------------------------------------- kit guard commit

SHARED_ALLOWED = ("issues.json", "TODO.md", "design/REVIEW-LOG.md", "sources/")


def _allowed_for_role(role: str, level: int | None, path_str: str) -> bool:
    p = path_str.replace("\\", "/").lstrip("./")
    if any(p == s or p.startswith(s) for s in SHARED_ALLOWED):
        return True
    L = f"L{level:02d}" if level is not None else None
    if role == "controller":
        return p.startswith(("design/plan/", "PROJECT.md", "HUMAN.md", "kit.local.json", "logs/", "standards/decisions.json"))
    if role in ("design", "revision"):
        if L and p.startswith((f"design/detail/{L}/", f"logs/{L}-design.md")):
            return True
        return p in ("design/approvals.json", "PROJECT.md")
    if role == "build":
        if p.startswith("design/detail/") and p.endswith("/followups.closed.json"):
            return True
        if p.startswith("design/"):
            return False
        return p.startswith(("work/", "build/", "tools/", "materials/", "models/", "standards/art.md",
                             "standards/decisions.json", "standards/model-categories.json", "logs/", "PROJECT.md"))
    return False


def guard_commit(role: str, level: int | None = None, paths: list[str] | None = None,
                 project: Path | None = None) -> int:
    r = project or root()
    if paths is None:
        out = subprocess.run(["git", "-C", str(r), "diff", "--cached", "--name-only"],
                             capture_output=True, text=True, encoding="utf-8", timeout=15)
        paths = [ln.strip() for ln in (out.stdout or "").splitlines() if ln.strip()]
    bad = [p for p in paths if not _allowed_for_role(role, level, p)]
    if bad:
        print(f"FAIL 角色 {role} 越权修改以下文件：")
        for b in bad:
            print(f"  - {b}")
        return 1
    print(f"OK   guard commit（role={role}）：{len(paths)} 个文件全部符合归属白名单")
    return 0


# ---------------------------------------------------------------- kit issue

def _ledger_path(r: Path, ledger: str) -> Path:
    return r / ledger


def issue_add(item_id: str, to: str, problem: str, element: str = "", ledger: str = "issues.json",
              project: Path | None = None) -> int:
    r = project or root()
    p = _ledger_path(r, ledger)
    rows = rd(p) if p.exists() else []
    if any(row.get("id") == item_id for row in rows):
        raise KitError(f"台账中已存在条目 {item_id}")
    reopen = 0
    if element:
        prior = [row for row in rows if row.get("element") == element]
        if any(row.get("status", "待处理") not in ("已关闭", "已驳回") for row in prior):
            raise KitError(f"元素 {element} 已有未关闭条目，禁止重复开单")
        reopen = len(prior)
    rec = {
        "id": item_id,
        "to": "user" if reopen >= 3 else to,
        "status": "待处理",
        "problem": problem,
        "element": element,
        "reopen_count": reopen,
        "created_at": datetime.date.today().isoformat(),
    }
    if reopen >= 3:
        rec["note"] = "触发 3 次重开自动熔断，须交负责人查根因"
    rows.append(rec)
    p.parent.mkdir(parents=True, exist_ok=True)
    wr(p, rows)
    print(f"已登记条目 {item_id}（to={rec['to']}, reopen_count={reopen}）")
    return 0


def issue_set(item_id: str, new_status: str, actor: str, evidence: str = "", bsp: str = "",
              regress: list[str] | None = None, note: str = "", ledger: str = "issues.json",
              project: Path | None = None) -> int:
    r = project or root()
    if new_status not in VALID_STATUSES:
        raise KitError(f"非法状态 {new_status}（可选：{', '.join(VALID_STATUSES)}）")
    p = _ledger_path(r, ledger)
    if not p.exists():
        raise KitError(f"找不到台账 {ledger}")
    rows = rd(p)
    row = next((x for x in rows if x.get("id") == item_id), None)
    if row is None:
        raise KitError(f"找不到条目 {item_id}")
    old = row.get("status", "待处理")
    if new_status in ("已修复", "已驳回") and actor != "receiver":
        raise KitError("只有接收方（--actor receiver）可以把条目改成已修复或已驳回")
    if new_status == "已关闭" and actor not in ("finder", "user"):
        raise KitError("只有发现方或用户（--actor finder/user）可以关闭条目")
    if new_status == "已修复":
        if not evidence:
            raise KitError("标“已修复”必须提供 --evidence 路径")
        ev_p = Path(evidence) if Path(evidence).is_absolute() else r / evidence
        if not ev_p.exists():
            raise KitError(f"证据文件不存在：{evidence}")
        if not bsp:
            raise KitError("标“已修复”必须提供 --bsp 绑定当前地图 SHA256")
        bsp_p = Path(bsp) if Path(bsp).is_absolute() else r / bsp
        if not bsp_p.exists():
            raise KitError(f"指定的 BSP 不存在：{bsp}")
        row["evidence"] = evidence
        row["evidence_map"] = {"bsp": bsp, "sha256": _sha256(bsp_p)}
        row["regress"] = list(regress or [])
    if new_status == "待处理" and old in ("已修复", "已驳回"):
        rc = int(row.get("reopen_count", 0) or 0) + 1
        row["reopen_count"] = rc
        if rc >= 3:
            row["to"] = "user"
            row["note"] = (note or row.get("note") or "") + " [触发第 3 次重开自动熔断，交用户查根因]"
    elif note:
        row["note"] = note
    row["status"] = new_status
    wr(p, rows)
    print(f"条目 {item_id}：{old} → {new_status}（reopen_count={row.get('reopen_count', 0)}, to={row.get('to')}）")
    return 0
