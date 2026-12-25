"""Project management commands: init, doctor, status, approve, sources, check campaign.

Progress is computed from the project's files, never from memory: a step is done when its outputs exist,
its check report has no failures and (where the step needs one) an approval is recorded for the current
file fingerprint. Approvals live in design/approvals.json: {unit: {"sha": <fingerprint>, "date", "note"}}.
A unit whose files changed after approval is reported as "changed since approval".
"""

from __future__ import annotations

import datetime
import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

from project import KIT, KitError, rd, root, wr

SOURCE_USES = ("geodata", "structure", "look", "game", "asset")
SOURCE_GRADES = ("实测", "官方", "网络", "存疑", "无关", "确认")
SOURCE_TYPES = ("photo", "panorama", "video", "web", "geodata", "game", "oral")
REALISM = ("replica", "inspired", "fictional")


# ---------------------------------------------------------------- init

def init(target: Path, name: str) -> int:
    target = target.resolve()
    if target.exists() and any(target.iterdir()):
        raise KitError(f"{target} 不是空目录；kit init 只建新项目")
    template = KIT / "assets" / "project-template"
    shutil.copytree(template, target, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("AGENTS.md"))
    dec = rd(KIT / "assets" / "decisions-template.json")
    wr(target / "standards" / "decisions.json", dec)
    for f in ("PROJECT.md", "README.md"):
        p = target / f
        p.write_text(p.read_text(encoding="utf-8").replace("{{NAME}}", name), encoding="utf-8")
    import agents
    (target / "AGENTS.md").write_text(agents.block(), encoding="utf-8")
    print(f"项目骨架建在 {target}；下一步 kit doctor --project {target}")
    return 0


# ---------------------------------------------------------------- doctor

def _run(cmd):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr) else ""
    except (OSError, subprocess.SubprocessError):
        return None


def _probe_optional_mesh_gen_env(project_dir: Path | None = None, gpu_query=None) -> dict:
    """Read-only hardware & mesh_generator status probe for kit doctor (never blocks exit code on missing GPU)."""
    import project as proj_mod

    r = Path(project_dir) if project_dir is not None else root()
    gpu_info = None
    if gpu_query is not None:
        gpu_info = gpu_query()
    else:
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=3, encoding="utf-8", errors="replace",
            )
            if out.returncode == 0 and out.stdout.strip():
                parts = [p.strip() for p in out.stdout.strip().splitlines()[0].split(",")]
                if len(parts) >= 3:
                    gpu_info = {
                        "name": parts[0],
                        "total_gb": round(float(parts[1]) / 1024.0, 1),
                        "free_gb": round(float(parts[2]) / 1024.0, 1),
                    }
        except Exception:
            gpu_info = None
    disk_free_gb = None
    try:
        disk_free_gb = round(shutil.disk_usage(r if r.exists() else r.parent).free / (1024.0 ** 3), 1)
    except Exception:
        disk_free_gb = None
    mg_state, mg_error = "未启用（null，走原版/CC0/Blender）", None
    try:
        cmd = proj_mod.mesh_generator_config(r)
        if cmd:
            mg_state = f"已锁定（{len(cmd)} 段命令）"
    except KitError as exc:
        mg_state = "格式非法"
        mg_error = str(exc)
    return {"gpu": gpu_info, "disk_free_gb": disk_free_gb, "mesh_generator": mg_state, "mesh_generator_error": mg_error}


def doctor(write: bool) -> int:
    """List what the design line needs and what is missing. Writes nothing unless --write (then it only fills
    detected paths into kit.local.json). It never installs anything: the agent asks the user first."""
    req = rd(KIT / "assets" / "requirements.json")
    lp = root() / "kit.local.json"
    local = rd(lp) if lp.exists() else {}
    rows, missing = [], []

    def row(item, ok, have, how):
        rows.append((item, ok, have))
        if not ok:
            missing.append({"item": item, "how": how})

    row("Python ≥ 3.10", sys.version_info >= (3, 10), platform.python_version(), req["python"])
    for mod, pip in req["python_packages"].items():
        try:
            m = __import__(mod)
            row(f"Python 包 {pip}", True, getattr(m, "__version__", "已装"), "")
        except ImportError:
            row(f"Python 包 {pip}", False, "缺", f"{sys.executable} -m pip install {pip}")
    for tool, how in req["tools"].items():
        v = _run([tool, "--version"]) if tool != "git-lfs" else _run(["git", "lfs", "version"])
        row(tool, v is not None, v or "缺", how)
    game = Path(local.get("game_dir", "")) if local.get("game_dir") else None
    if not game or not (game / "bin" / "left4dead2.fgd").exists():
        for c in req["game_dir_candidates"]:
            if (Path(c) / "bin" / "left4dead2.fgd").exists():
                game = Path(c)
                break
    gok = bool(game) and (game / "bin" / "left4dead2.fgd").exists()
    row("L4D2 本体（读实体定义和原版地图）", gok, str(game) if gok else "找不到", req["game"])
    atools = gok and (game / "bin" / "vbsp.exe").exists() and (game / "bin" / "hammer.exe").exists()
    row("L4D2 Authoring Tools（Hammer、编译工具）", atools, "有" if atools else "缺", req["authoring_tools"])
    for k in ("python", "agents"):
        row(f"kit.local.json 的 {k}", k in local, json.dumps(local.get(k), ensure_ascii=False) if k in local else "没写", "P0 问用户后写")
    for item, ok, have in rows:
        print(f"{'OK  ' if ok else 'MISS'} {item}: {have}")
    opt = _probe_optional_mesh_gen_env(root())
    if opt["gpu"]:
        g = opt["gpu"]
        print(f"OPT  可选本地 3D 生成硬件（GPU）: {g['name']}（总显存 {g['total_gb']} GB / 当前空闲 {g['free_gb']} GB；建议 ≥12 GB 且不抢占前台）")
    else:
        print("OPT  可选本地 3D 生成硬件（GPU）: 未检测到可查询独显（不影响必装流程，可走原版/CC0/Blender）")
    if opt["disk_free_gb"] is not None:
        print(f"INFO 项目所在磁盘剩余空间: {opt['disk_free_gb']} GB（启用本地 3D 后端建议留 ≥40 GB）")
    if opt["mesh_generator_error"]:
        print(f"WARN kit.local.json 的 mesh_generator: {opt['mesh_generator_error']}（请改为 null 或固定命令参数列表）")
    else:
        print(f"OPT  kit.local.json 的 mesh_generator: {opt['mesh_generator']}")
    if write and gok:
        local.setdefault("python", sys.executable)
        local["game_dir"] = str(game)
        wr(lp, local)
        print("已写 kit.local.json：game_dir、python")
    if missing:
        print("\n缺的依赖（整理成一张清单请用户批准，批准后再装；游戏和 Authoring Tools 由用户在 Steam 里装）：")
        for m in missing:
            print(f"- {m['item']}：{m['how']}")
        return 1
    print("依赖齐全")
    return 0


# ---------------------------------------------------------------- fingerprints and approvals

DELIV_META_ITEM_KEYS = ("group_tol", "deliver_step", "category")


def _strip_deliverables_meta(obj, kind: str = "auto"):
    """Return a deep copy of design JSON with pure deliverables-only metadata stripped so adding
    shell.features / shell_features / must_props / group_tol / deliver_step / category / environment
    never invalidates approved D6/site geometry & gameplay fingerprints."""
    if not isinstance(obj, dict):
        return obj
    d = json.loads(json.dumps(obj))
    if kind == "spec" or d.get("schema") == "detail.spec/1.0":
        d.pop("standards", None)
        d.pop("environment", None)
        if isinstance(d.get("layout"), dict):
            d["layout"].pop("environment", None)
        for s in d.get("structures") or []:
            if isinstance(s, dict) and isinstance(s.get("data"), dict):
                s["data"] = _strip_deliverables_meta(s["data"], "structure")
        for a in d.get("areas") or []:
            if isinstance(a, dict) and isinstance(a.get("data"), dict):
                a["data"] = _strip_deliverables_meta(a["data"], "area")
        return d
    # Structure or extension file
    if kind == "structure" or "shell" in d or "shell_features" in d or "interiors" in d:
        d.pop("shell_features", None)
        if isinstance(d.get("shell"), dict):
            d["shell"].pop("features", None)
            for t in d["shell"].get("tiers") or []:
                if isinstance(t, dict):
                    t.pop("features", None)
        for it in d.get("interiors") or []:
            if isinstance(it, dict):
                it.pop("must_props", None)
                it.pop("group_tol", None)
        for coll in ("fixtures", "objects"):
            for item in d.get(coll) or []:
                if isinstance(item, dict):
                    for mk in DELIV_META_ITEM_KEYS:
                        item.pop(mk, None)
    # Area file
    if kind == "area" or "scenery" in d or "ground" in d:
        gtol_qs = set()
        for sc in d.get("scenery") or []:
            if isinstance(sc, dict):
                gt = sc.get("group_tol")
                if isinstance(gt, dict):
                    if isinstance(gt.get("src"), dict) and gt["src"].get("question"):
                        gtol_qs.add(gt["src"]["question"])
                    if gt.get("question"):
                        gtol_qs.add(gt["question"])
                sc.pop("group_tol", None)
                sc.pop("deliver_step", None)
        for coll in ("fixtures", "objects"):
            for item in d.get(coll) or []:
                if isinstance(item, dict):
                    gt = item.get("group_tol")
                    if isinstance(gt, dict):
                        if isinstance(gt.get("src"), dict) and gt["src"].get("question"):
                            gtol_qs.add(gt["src"]["question"])
                        if gt.get("question"):
                            gtol_qs.add(gt["question"])
                    for mk in DELIV_META_ITEM_KEYS:
                        item.pop(mk, None)
        for st in d.get("structures") or []:
            if isinstance(st, dict):
                st.pop("deliver_step", None)
                # Strip OSM courtyard holes_m derived by area.export on shown_structure representatives
                # (never touches real building shell.holes_m under spec.structures[].data.shell)
                st.pop("holes_m", None)
        if gtol_qs and isinstance(d.get("questions"), list):
            rest_blob = json.dumps({k: v for k, v in d.items() if k != "questions"}, ensure_ascii=False)
            only_gtol = {q for q in gtol_qs if f'"{q}"' not in rest_blob}
            if only_gtol:
                d["questions"] = [q for q in d["questions"] if not (isinstance(q, dict) and q.get("id") in only_gtol)]
    # Layout file
    if kind == "layout" or "origin_m" in d:
        d.pop("environment", None)
    return d


def _projected_bytes(p: Path, raw: bytes | None = None) -> bytes:
    blob = raw if raw is not None else p.read_bytes()
    if p.suffix.lower() == ".json":
        try:
            d = json.loads(blob.decode("utf-8"))
            if isinstance(d, dict):
                d = _strip_deliverables_meta(d)
                return json.dumps(d, ensure_ascii=False, sort_keys=True).encode("utf-8")
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass
    return blob.replace(b"\r\n", b"\n")


def _projected_sha(paths) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        p = Path(p)
        if p.exists():
            h.update(p.relative_to(root()).as_posix().encode())
            h.update(_projected_bytes(p))
    return h.hexdigest()[:16]


def _spec_design_bytes(p: Path) -> bytes:
    """spec.json without its embedded standards: the D6 approval covers the design, not the standards list
    (a changed standard is tracked by the check reports, and would otherwise reopen every level's D6)."""
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return p.read_bytes()
    d = _strip_deliverables_meta(d, "spec")
    return json.dumps(d, ensure_ascii=False, sort_keys=True).encode("utf-8")


def _spec_blind_bytes_from_dict(d: dict) -> bytes:
    """D6 blind-review scope projection: strip pure deliverables metadata plus outdoor areas[].data.scenery
    and areas[].data.views (and their exclusive questions), while keeping structures/interiors/routes/events/
    ground/objects/fixtures intact. Changes to scenery/views still invalidate L<nn>/site (never bypassed),
    without forcing a redo of indoor D6 blind review."""
    d = _strip_deliverables_meta(d, "spec")
    for a in d.get("areas") or []:
        ad = a.get("data") if isinstance(a, dict) else None
        if not isinstance(ad, dict):
            continue
        # Outdoor fixture `count` is a deliverables model-count annotation within an already-fixed at/size_m/blocks/vault bbox;
        # adding/editing fixture geometry or cover (at/size_m/blocks/vault) still invalidates D6 blind review.
        for fx in ad.get("fixtures") or []:
            if isinstance(fx, dict):
                fx.pop("count", None)
        sc_qs = set()
        for sc in ad.get("scenery") or []:
            if isinstance(sc, dict):
                src = sc.get("src")
                if isinstance(src, dict) and src.get("question"):
                    sc_qs.add(src["question"])
        ad.pop("scenery", None)
        for vw in ad.get("views") or []:
            if isinstance(vw, dict):
                src = vw.get("src")
                if isinstance(src, dict) and src.get("question"):
                    sc_qs.add(src["question"])
        ad.pop("views", None)
        if sc_qs and isinstance(ad.get("questions"), list):
            rest_blob = json.dumps({k: v for k, v in ad.items() if k != "questions"}, ensure_ascii=False)
            only_sc = {q for q in sc_qs if f'"{q}"' not in rest_blob}
            if only_sc:
                ad["questions"] = [q for q in ad["questions"] if not (isinstance(q, dict) and q.get("id") in only_sc)]
    return json.dumps(d, ensure_ascii=False, sort_keys=True).encode("utf-8")


def _spec_blind_sha(p: Path) -> str:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return hashlib.sha256(p.relative_to(root()).as_posix().encode() + _spec_blind_bytes_from_dict(d)).hexdigest()[:16]


def _d6_blind_scope_unchanged(ld: Path) -> bool:
    """True when current spec.json matches the last approved L<nn>/D6 on non-scenery blind-review scope."""
    sp = ld / "spec.json"
    if not sp.exists():
        return False
    a = approvals().get(f"{ld.name}/D6")
    if not a:
        return False
    cur = _spec_blind_sha(sp)
    if not cur:
        return False
    if a.get("blind_sha") and a["blind_sha"] == cur:
        return True
    # Fallback to git history matching recorded D6 sha (for levels approved before blind_sha existed)
    rel_p = sp.relative_to(root()).as_posix()
    try:
        revs = subprocess.run(["git", "-C", str(root()), "log", "--format=%H", "--", rel_p],
                              capture_output=True, text=True, timeout=20).stdout.split()
    except (OSError, subprocess.SubprocessError):
        return False
    want_sha = a.get("sha", "")
    for rev in revs[:200]:
        res = subprocess.run(["git", "-C", str(root()), "show", f"{rev}:{rel_p}"], capture_output=True, timeout=15)
        if res.returncode != 0:
            continue
        blob = res.stdout
        raw_sha = hashlib.sha256(rel_p.encode() + blob.replace(b"\r\n", b"\n")).hexdigest()[:16]
        try:
            d = json.loads(blob.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        proj_sha = hashlib.sha256(rel_p.encode() + json.dumps(_strip_deliverables_meta(d, "spec"), ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]
        if raw_sha != want_sha and proj_sha != want_sha:
            continue
        hist_blind = hashlib.sha256(rel_p.encode() + _spec_blind_bytes_from_dict(d)).hexdigest()[:16]
        return hist_blind == cur
    return False


def _sha(paths, legacy=False) -> str:
    """Fingerprint of a unit's files. legacy=True is the old way (spec.json hashed whole, standards included),
    kept only so approvals recorded before the change still count."""
    h = hashlib.sha256()
    for p in sorted(paths):
        p = Path(p)
        if p.exists():
            h.update(p.relative_to(root()).as_posix().encode())
            if p.name == "spec.json" and not legacy:
                h.update(_spec_design_bytes(p))
            else:
                h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def units() -> dict:
    """unit name -> source files (what the user approves). Generated files are not part of a unit."""
    r = root()
    u = {"P1": [r / "design" / "plan" / "campaign.json", r / "design" / "plan" / "DESIGN.md"]}
    u["P3"] = [r / "design" / "plan" / "rooms.json"]
    for f in sorted((r / "design" / "plan" / "levels").glob("L*.json")):
        u[f"P3/{f.stem}"] = [f]
    u["P4"] = [r / "design" / "plan" / "rooms.json"] + sorted((r / "design" / "plan" / "levels").glob("L*.json"))
    for ld in sorted((r / "design" / "detail").glob("L[0-9]*")):
        L = ld.name
        u[f"{L}/D1"] = [ld / "README.md", ld / "layout.json", ld / "events.json"]
        for kind in ("structures", "areas"):
            for f in sorted((ld / kind).glob("*.json")):
                if f.name.endswith((".build.json", ".check.json")) or "." in f.stem:
                    continue
                parts = [f] + [ld / kind / p for p in rd(f).get("parts", [])]
                u[f"{L}/{kind}/{f.stem}"] = parts
        u[f"{L}/D6"] = [ld / "spec.json"]
        site = [f for f in sorted((ld / "areas").glob("*.json"))
                if not f.name.endswith((".build.json", ".check.json")) and "." not in f.stem]
        if (ld / "grades.json").exists():
            site.insert(0, ld / "grades.json")
            # 远景楼、只有外立面的楼，场地账要的 place/facade/color 写在它们自己的结构体文件里：
            # 不纳入的话改了远景立面，场地账的拍板照样有效。
            try:
                for g in rd(ld / "grades.json").get("structures", []):
                    if g.get("grade") in ("外立面", "远景"):
                        f = ld / "structures" / f"{g.get('id')}.json"
                        if f.exists() and f not in site:
                            site.append(f)
            except (OSError, ValueError):
                pass
        if site:
            u[f"{L}/site"] = site
        if (ld / "deliverables.json").exists():
            u[f"{L}/deliverables"] = [ld / "deliverables.json"]
        if (ld / "spec.json").exists():
            wd = r / "work" / L
            bsp = _level_bsp(L)
            u[f"{L}/G4"] = [wd / "gaps.json"] + bsp
            u[f"{L}/G9"] = [wd / "delivered" / "parts.json"] + bsp
            u[f"{L}/G10"] = [wd / "human-todo.json"]
    if (r / "standards" / "art.md").exists():
        u["G0"] = [r / "standards" / "art.md"]
    return u


def _level_bsp(L: str) -> list:
    """The level's one map under build/L<nn>/ (same pick as kit verify); [] when there is none or several."""
    cands = sorted((root() / "build" / L).glob("*.bsp"))
    named = [p for p in cands if re.search(rf"c\d+m{_level_no(L)}$", p.stem)]
    cands = named or cands
    return cands if len(cands) == 1 else []


def approvals() -> dict:
    p = root() / "design" / "approvals.json"
    return rd(p) if p.exists() else {}


def _detail_inputs(ld: Path) -> list:
    """D6 审的是这些文件：布局、事件、每个结构体和开放区。核验报告和搭建数据不算。"""
    out = [ld / "layout.json", ld / "events.json"]
    for kind in ("structures", "areas"):
        for f in sorted((ld / kind).glob("*.json")):
            if f.name.endswith((".check.json", ".build.json")):
                continue
            out.append(f)
    return out


def d6_blockers(ld: Path, allow_trivial_blind: bool = False) -> list:
    """D6 能不能登记。返回没过的理由；空表示可以。12-09：盲审没重做、生成图对比只写 skipped，approve 照样登记。"""
    if not (ld / "spec.json").exists():
        return ["还没有 spec.json：先跑 kit spec"]
    ins = _detail_inputs(ld)
    out = []
    chk = ld / "spec.check.json"
    ok = _check_ok(chk)
    if ok is None:
        out.append("缺 spec.check.json：先跑 kit spec")
    elif not ok:
        out.append("spec 核验没过：先跑 kit spec 修完再交")
    elif not _newer(chk, ins):
        out.append("spec 核验过期：设计改过，重跑 kit spec")
    blind = ld / "BLIND-REVIEW.json"
    if not blind.exists():
        out.append("缺 BLIND-REVIEW.json：D6 盲审没做")
    elif not _newer(blind, ins):
        if (not allow_trivial_blind) and approval_state(f"{ld.name}/D6", [ld / "spec.json"]) != "已拍板" and not _d6_blind_scope_unchanged(ld):
            out.append("盲审过期：设计改过，重做盲审")
    else:
        try:
            bv = rd(blind)
        except (OSError, ValueError):
            bv = None
        if isinstance(bv, dict) and isinstance(bv.get("items"), list):
            allowed_kinds = {"data", "design", "presentation", "dismissed"}
            for item in bv["items"]:
                if not isinstance(item, dict):
                    continue
                k = item.get("kind")
                if k and k not in allowed_kinds:
                    out.append(f"BLIND-REVIEW.json 存在非法类别 {k}（仅允许 data/design/presentation/dismissed）")
                    break
                if k == "dismissed" and not str(item.get("reason") or item.get("why") or "").strip():
                    out.append("BLIND-REVIEW.json 的 dismissed 条目缺排除理由")
                    break
    prev = ld / "PREVIEW-REVIEW.json"
    if not prev.exists():
        out.append("缺 PREVIEW-REVIEW.json：生成图对比没做")
    else:
        try:
            pv = rd(prev)
        except (OSError, ValueError):
            pv = None
        if not isinstance(pv, dict):
            out.append('PREVIEW-REVIEW.json 格式不对：应为 {"views": [...]} 或 {"skipped": "理由"}')
        elif pv.get("skipped") is not None and not str(pv["skipped"]).strip():
            out.append("PREVIEW-REVIEW.json 的 skipped 没写理由")
        elif not pv.get("views") and pv.get("skipped") is None:
            out.append("PREVIEW-REVIEW.json 既没有视点结果也没有 skipped 理由")
        elif pv.get("views") and (ld / "preview" / "prompts.json").exists():
            try:
                pr = rd(ld / "preview" / "prompts.json")
                want_sha = {v.get("id"): v.get("prompt_sha") for v in (pr.get("views") or []) if isinstance(v, dict) and v.get("id") and v.get("prompt_sha")}
                got_sha = {v.get("id"): v.get("prompt_sha") for v in pv.get("views") if isinstance(v, dict) and v.get("id")}
                for vid, wsha in want_sha.items():
                    if vid in got_sha and got_sha[vid] and got_sha[vid] != wsha:
                        out.append(f"PREVIEW-REVIEW.json 视点 {vid} 的 prompt_sha 与当前 prompts.json 不一致（禁止沿用旧生图）")
                        break
            except Exception:
                pass
    return out


def g_blockers(unit: str, deep: bool = True) -> list:
    """G 单元能不能登记，返回没过的理由。deep=True 时在内存里重跑 kit verify（不读可改的 verify.json）；
    kit status 用 deep=False，只看文件在不在、新不新。"""
    r = root()
    if unit == "G0":
        open_ = [i["id"] for i in rd(r / "standards" / "decisions.json")["items"] if i.get("value") is None and i.get("step") == "G0"]
        return [f"待决定项还没定：{', '.join(open_)}"] if open_ else []
    L, step = unit.split("/")
    wd = r / "work" / L
    bsp = _level_bsp(L)
    out = []
    if step == "G10":
        p = wd / "human-todo.json"
        if not p.exists():
            return ["缺 work/" + L + "/human-todo.json：人工任务清单没写"]
        try:
            todo = rd(p)
        except (OSError, ValueError):
            return ["human-todo.json 读不了"]
        items = todo.get("items", []) if isinstance(todo, dict) else todo
        if not isinstance(items, list) or not items:
            out.append("human-todo.json 里没有任务")
        else:
            open_ = [str(x.get("id", "?")) for x in items if isinstance(x, dict) and x.get("result") is None]
            if open_:
                out.append(f"human-todo.json 还有 {len(open_)} 项没验（result 为 null）：{', '.join(open_[:8])}")
        if approval_state(f"{L}/G9", units().get(f"{L}/G9", [])) != "已拍板":
            out.append(f"{L}/G9 还没登记，或登记后地图又改过")
        return out
    if not bsp:
        return [f"build/{L}/ 里没有唯一的一张 BSP"]
    if step == "G4" and not (wd / "gaps.json").exists():
        out.append(f"缺 work/{L}/gaps.json（没有缺口也写空表 []）")
    if step == "G9" and not (wd / "delivered" / "parts.json").exists():
        out.append(f"缺 work/{L}/delivered/parts.json：交付构件记录没写")
    vj = wd / "verify.json"
    if not vj.exists() or vj.stat().st_mtime < bsp[0].stat().st_mtime:
        out.append(f"kit verify 没在当前地图上跑过：跑 kit verify {_level_no(L)} --step {step} --build full")
    if out or not deep:
        return out
    import verify
    res = verify.recompute(_level_no(L), step, bsp[0])
    if res.get("ident_gate"):
        return ["要素表没做齐：" + "；".join(res["ident_gate"][:5])]
    if res["build"]["mode"] != "full":
        out.append("这张地图是快速档编译的：完整编译后再登记")
    if not res["passed"]:
        out.append(f"kit verify 到 {step} 有 {res['fail']} 条错误：" + "；".join(f"{f['check']} {f['what'][:60]}" for f in res["findings"]
                                                                     if f["severity"] == "FAIL")[:400])
    if res["pending_full"]:
        out.append("还有待完整编译的项：" + "、".join(res["pending_full"]))
    if step == "G9" and (items := res.get("ident", {}).get("incomparable")):
        out.append(f"R3 有 {len(items)} 条要素含不可比项，待负责人处置，见 VERIFY.md 要素表。")
    if step == "G9" and (items := res.get("ident", {}).get("deferred_to_g9")):
        out.append(f"R3 有 {len(items)} 条带入 G9 终验的要素待负责人最终拍板（补修通过或改为 dropped），见 VERIFY.md 要素表。")
    if step == "G9" and (items := res.get("blind_summary", {}).get("deferred_to_g9")):
        out.append(f"R4 有 {len(items)} 间带入 G9 终验的房间待负责人最终拍板（补修通过或改为 dropped），见 work/{L}/blind/waivers.json。")
    if step == "G9" and not res["coverage_complete"]:
        out.append("静态覆盖没完成：" + "、".join(res["static_uncovered"]))
    return out


def site_blockers(ld: Path) -> list:
    """`kit approve L<nn>/site` 能不能登记：场地账写齐、扇区表没有空账、设计都在版本控制里。

    N7 认这个投影：批过的场地账再改，verify 立刻报“拍板后改过”。"""
    import scenery
    import vdesign
    spec_p, el_p = ld / "spec.json", ld / "elements.json"
    if not spec_p.exists():
        return ["还没有 spec.json：先跑 kit spec"]
    try:
        spec = rd(spec_p)
        els = rd(el_p).get("elements", []) if el_p.exists() else []
    except (OSError, ValueError):
        return ["spec.json / elements.json 读不了"]
    design = vdesign.Design(spec, els)
    out = scenery.approve_ready(design, int(ld.name.lstrip("L") or 0) if ld.name.startswith("L") else 0)
    files = units().get(f"{ld.name}/site") or []
    if files:
        out += _untracked(files)
    return out


def _untracked(paths) -> list:
    """设计文件必须被 git 跟踪：没跟踪的场地账没有可核的版本，拍板等于拍了个会变的东西。"""
    import subprocess
    r = root()
    if not (r / ".git").exists():
        return []
    files = [p for p in paths if Path(p).exists()]
    if not files:
        return []
    try:
        p = subprocess.run(["git", "ls-files", "--error-unmatch", "--", *[str(Path(f).relative_to(r).as_posix()) for f in files]],
                           cwd=str(r), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return []
    if p.returncode == 0:
        return []
    return ["场地账里有文件还没进版本控制（git add 后提交）：" + (p.stderr.strip().splitlines() or ["?"])[-1][:160]]


def _find_authorized_issue(issue_id: str) -> dict:
    """Verify that `--fix-of <issue_id>` references an existing ledger entry with recorded user authorization."""
    r = root()
    ledgers = [r / "issues.json"] + sorted((r / "work").glob("L*/gaps.json"))
    found = None
    for lp in ledgers:
        if not lp.exists():
            continue
        try:
            raw = rd(lp)
        except (OSError, ValueError):
            continue
        items = raw.get("items", []) if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            continue
        for it in items:
            if isinstance(it, dict) and str(it.get("id", "")).strip() == issue_id:
                found = it
                break
        if found is not None:
            break
    if found is None:
        raise KitError(f"--fix-of 指定的条目 {issue_id} 不存在于 issues.json 或 work/L*/gaps.json")
    has_quote = bool(str(found.get("quote") or "").strip())
    rlog = r / "design" / "REVIEW-LOG.md"
    in_rlog = rlog.exists() and (issue_id in rlog.read_text(encoding="utf-8", errors="ignore"))
    if not (has_quote or in_rlog):
        raise KitError(f"--fix-of 条目 {issue_id} 缺少用户授权依据（条目未写 quote 原话且 design/REVIEW-LOG.md 无对应批复记录）")
    return found


def _find_open_issue(issue_id: str) -> dict:
    """Verify that `--trivial-fix <issue_id>` references an existing, still-open ledger entry."""
    import coverage
    r = root()
    ledgers = [r / "issues.json"] + sorted((r / "work").glob("L*/gaps.json"))
    found = None
    for lp in ledgers:
        if not lp.exists():
            continue
        try:
            raw = rd(lp)
        except (OSError, ValueError):
            continue
        items = raw.get("items", []) if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            continue
        for it in items:
            if isinstance(it, dict) and str(it.get("id", "")).strip() == issue_id:
                found = it
                break
        if found is not None:
            break
    if found is None:
        raise KitError(f"--trivial-fix 指定的条目 {issue_id} 不存在于 issues.json 或 work/L*/gaps.json")
    stt = str(found.get("status") or "").strip()
    if stt in (set(coverage.CLOSED) | {"已修复", "已解决"}):
        raise KitError(f"--trivial-fix 条目 {issue_id} 状态已是「{stt}」（须为未关闭条目）")
    return found


TRIVIAL_META_KEYS = frozenset({"note", "why", "how", "src"})
TRIVIAL_GENERIC_STOP = frozenset({
    "房间", "空间", "室内", "场所", "建筑", "地方", "屋子", "区域", "地点", "房子", "大楼",
    "大厅", "室内大厅", "通道", "过道", "室内通道", "室内过道",
    "中心", "入口", "出口", "前厅", "门厅", "走廊",
    "一楼", "二楼", "三楼", "四楼", "一层", "二层", "三层", "四层",
})


def _is_empty_height(val) -> bool:
    if val is None or val == "":
        return True
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return float(val) == 0.0
    return False


def _is_valid_filled_height(val) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and 0.0 < float(val) <= 200.0


def _norm_cn(s: str) -> str:
    return re.sub(r"[\s，。、！？,.!?“”\"']+", "", str(s or "")).lower()


def _shares_specific_stem(new_word: str, anchors: list[str], super_norm: set[str]) -> bool:
    nw = _norm_cn(new_word)
    if len(nw) < 2:
        return False
    stop = super_norm | {_norm_cn(x) for x in TRIVIAL_GENERIC_STOP}
    anchor_norms = [_norm_cn(a) for a in anchors if _norm_cn(a)]
    for i in range(len(nw) - 1):
        sub = nw[i:i + 2]
        if sub in stop:
            continue
        if any(sub in an for an in anchor_norms):
            return True
    return False


def _check_trivial_accept(old_acc, new_acc, is_text: str, path: str, viols: list[str], diffs: list[str]) -> None:
    import ident
    if not (isinstance(old_acc, list) and isinstance(new_acc, list)):
        viols.append(f"{path}.accept 类型非法")
        return
    if not all(isinstance(x, str) and x.strip() for x in new_acc):
        viols.append(f"{path}.accept 含空词或非字符串")
        return
    old_s = [x.strip() for x in old_acc if isinstance(x, str) and x.strip()]
    new_s = [x.strip() for x in new_acc]
    if any(w not in new_s for w in old_s):
        viols.append(f"{path}.accept 禁止用 --trivial-fix 删除原有 accept 词")
        return
    added = [w for w in new_s if w not in old_s]
    if not added:
        return
    if len(new_s) > 8:
        viols.append(f"{path}.accept 总数 {len(new_s)} 超过 8 条上限")
        return
    if len(added) > 2:
        viols.append(f"{path}.accept 单次新增 {len(added)} 条超过 --trivial-fix 上限（每间最多追加 2 条）")
        return
    super_norm = {_norm_cn(x) for x in ident.SUPER}
    anchors = list(old_s) + ([is_text] if isinstance(is_text, str) and is_text.strip() else [])
    for w in added:
        wn = _norm_cn(w)
        if wn in super_norm:
            viols.append(f"{path}.accept 新增空泛超类词「{w}」")
            continue
        if "+" in w:
            parts = [p.strip() for p in w.split("+") if p.strip()]
            if len(parts) < 2 or not any(len(p) >= 2 and _norm_cn(p) not in super_norm for p in parts):
                viols.append(f"{path}.accept 新增非法 + 共现词素「{w}」")
                continue
        elif not _shares_specific_stem(w, anchors, super_norm):
            viols.append(f"{path}.accept 新增「{w}」与原 accept/is 无 >=2 字非超类共享词干（疑似跨用途放宽，须交用户批准）")
            continue
    diffs.append(f"{path}.accept(+{','.join(added)})")


def _check_trivial_feature_target(val, path: str, viols: list[str]) -> None:
    if not isinstance(val, dict):
        viols.append(f"{path}.feature_target 须为对象")
        return
    keys = set(val.keys())
    if keys == {"door"} and isinstance(val.get("door"), str) and val["door"].strip():
        return
    if keys == {"box_m"} and isinstance(val.get("box_m"), list) and len(val["box_m"]) == 2:
        lo, hi = val["box_m"]
        if (isinstance(lo, list) and isinstance(hi, list) and len(lo) == 3 and len(hi) == 3
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in lo + hi)
                and all(hi[i] > lo[i] for i in range(3))):
            return
    viols.append(f"{path}.feature_target 格式非法（仅允许 door 或合法 3D box_m）")


def _check_trivial_interior_items(old_items, new_items, path: str, viols: list[str], diffs: list[str]) -> None:
    if not (isinstance(old_items, list) and isinstance(new_items, list)):
        viols.append(f"{path}.items 类型变更")
        return
    if len(old_items) != len(new_items):
        viols.append(f"{path}.items 禁止增删比对项（{len(old_items)} -> {len(new_items)}）")
        return
    for idx, (oi, ni) in enumerate(zip(old_items, new_items)):
        if oi == ni:
            continue
        if not (isinstance(oi, dict) and isinstance(ni, dict)):
            viols.append(f"{path}.items[{idx}] 结构异常")
            continue
        if oi.get("id") != ni.get("id"):
            viols.append(f"{path}.items[{idx}].id 禁止更改")
            continue
        iid = oi.get("id") or str(idx)
        for k in sorted(set(oi.keys()) | set(ni.keys())):
            if oi.get(k) == ni.get(k):
                continue
            if k == "ask":
                if not (isinstance(oi.get(k), str) and isinstance(ni.get(k), str) and ni[k].strip()):
                    viols.append(f"{path}.items[{iid}].ask 须为非空字符串")
                else:
                    diffs.append(f"{path}/{iid}.ask")
            elif k == "feature_target":
                if k not in ni or ni[k] is None:
                    viols.append(f"{path}.items[{iid}].feature_target 禁止删除")
                else:
                    _check_trivial_feature_target(ni[k], f"{path}.items[{iid}]", viols)
                    diffs.append(f"{path}/{iid}.feature_target")
            elif k in TRIVIAL_META_KEYS:
                diffs.append(f"{path}/{iid}.{k}")
            else:
                viols.append(f"不允许用 --trivial-fix 修改 {path}.items[{iid}].{k}")


def _check_trivial_interiors(old_list, new_list, path: str, viols: list[str], diffs: list[str]) -> None:
    if not (isinstance(old_list, list) and isinstance(new_list, list)):
        viols.append(f"{path} 类型变更")
        return
    if len(old_list) != len(new_list):
        viols.append(f"{path} 禁止增删室内意图（{len(old_list)} -> {len(new_list)}）")
        return
    for idx, (oe, ne) in enumerate(zip(old_list, new_list)):
        if oe == ne:
            continue
        if not (isinstance(oe, dict) and isinstance(ne, dict)):
            viols.append(f"{path}[{idx}] 结构异常")
            continue
        if oe.get("id") != ne.get("id") or oe.get("space") != ne.get("space"):
            viols.append(f"{path}[{idx}] id/space 禁止变更")
            continue
        eid = oe.get("id") or str(idx)
        for k in sorted(set(oe.keys()) | set(ne.keys())):
            if oe.get(k) == ne.get(k):
                continue
            if k == "accept":
                _check_trivial_accept(oe.get("accept"), ne.get("accept"), str(oe.get("is") or ""), f"{path}[{eid}]", viols, diffs)
            elif k == "items":
                _check_trivial_interior_items(oe.get("items"), ne.get("items"), f"{path}[{eid}]", viols, diffs)
            elif k in TRIVIAL_META_KEYS:
                diffs.append(f"{path}[{eid}].{k}")
            else:
                viols.append(f"不允许用 --trivial-fix 修改 {path}[{eid}].{k}")


def _check_trivial_objects(old_list, new_list, path: str, viols: list[str], diffs: list[str]) -> None:
    if not (isinstance(old_list, list) and isinstance(new_list, list)):
        viols.append(f"{path} 类型变更")
        return
    if len(old_list) != len(new_list):
        viols.append(f"{path} 禁止增删物件（{len(old_list)} -> {len(new_list)}）")
        return
    for idx, (oo, no) in enumerate(zip(old_list, new_list)):
        if oo == no:
            continue
        if not (isinstance(oo, dict) and isinstance(no, dict)):
            viols.append(f"{path}[{idx}] 结构异常")
            continue
        if oo.get("id") != no.get("id"):
            viols.append(f"{path}[{idx}].id 禁止变更")
            continue
        oid = oo.get("id") or str(idx)
        kind_changed = oo.get("kind") != no.get("kind")
        for k in sorted(set(oo.keys()) | set(no.keys())):
            if oo.get(k) == no.get(k):
                continue
            if k == "kind":
                ok_pair = {oo.get("kind"), no.get("kind")} == {"item_spawn", "prop"}
                has_real_items = bool(oo.get("items")) or bool(no.get("items"))
                if ok_pair and not has_real_items:
                    diffs.append(f"{path}[{oid}].kind({oo.get('kind')}->{no.get('kind')})")
                else:
                    viols.append(f"{path}[{oid}].kind 变更（{oo.get('kind')}->{no.get('kind')}）涉及玩法或非空 items，禁止用 --trivial-fix")
            elif k == "items":
                # Only allow dropping/adding empty items=[] when fixing item_spawn <-> prop typo
                if kind_changed and (not oo.get("items")) and (not no.get("items")):
                    diffs.append(f"{path}[{oid}].items(empty)")
                else:
                    viols.append(f"不允许用 --trivial-fix 修改 {path}[{oid}].items（补给清单变更须交用户批准）")
            elif k == "what" and kind_changed and {oo.get("kind"), no.get("kind")} == {"item_spawn", "prop"}:
                diffs.append(f"{path}[{oid}].what")
            elif k in TRIVIAL_META_KEYS:
                diffs.append(f"{path}[{oid}].{k}")
            else:
                viols.append(f"不允许用 --trivial-fix 修改 {path}[{oid}].{k}")


def _check_trivial_list_items(old_list, new_list, path: str, viols: list[str], diffs: list[str],
                              allow_height_fill: tuple[str, ...] = (), id_key: str = "id") -> None:
    if not (isinstance(old_list, list) and isinstance(new_list, list)):
        viols.append(f"{path} 类型变更")
        return
    if len(old_list) != len(new_list):
        viols.append(f"{path} 禁止增删条目（{len(old_list)} -> {len(new_list)}）")
        return
    for idx, (oi, ni) in enumerate(zip(old_list, new_list)):
        if oi == ni:
            continue
        if not (isinstance(oi, dict) and isinstance(ni, dict)):
            viols.append(f"{path}[{idx}] 结构异常")
            continue
        if oi.get(id_key) != ni.get(id_key):
            viols.append(f"{path}[{idx}].{id_key} 禁止变更")
            continue
        eid = oi.get(id_key) or oi.get("outline") or str(idx)
        for k in sorted(set(oi.keys()) | set(ni.keys())):
            if oi.get(k) == ni.get(k):
                continue
            if k in allow_height_fill:
                if _is_empty_height(oi.get(k)) and _is_valid_filled_height(ni.get(k)):
                    diffs.append(f"{path}[{eid}].{k}(+{ni[k]})")
                else:
                    viols.append(f"{path}[{eid}].{k} 已有非空值（{oi.get(k)} -> {ni.get(k)}），禁止用 --trivial-fix 篡改已有高度")
            elif k in TRIVIAL_META_KEYS:
                diffs.append(f"{path}[{eid}].{k}")
            else:
                viols.append(f"不允许用 --trivial-fix 修改 {path}[{eid}].{k}")


def _check_trivial_structure_doc(old_s: dict, new_s: dict, prefix: str, viols: list[str], diffs: list[str]) -> None:
    for k in sorted(set(old_s.keys()) | set(new_s.keys())):
        if old_s.get(k) == new_s.get(k):
            continue
        if k == "interiors":
            _check_trivial_interiors(old_s.get(k), new_s.get(k), f"{prefix}.interiors", viols, diffs)
        elif k == "objects":
            _check_trivial_objects(old_s.get(k), new_s.get(k), f"{prefix}.objects", viols, diffs)
        elif k in ("fixtures", "ident", "atmosphere", "spawns"):
            _check_trivial_list_items(old_s.get(k), new_s.get(k), f"{prefix}.{k}", viols, diffs)
        elif k == "height_m" and old_s.get("grade") in ("外立面", "远景"):
            if _is_empty_height(old_s.get(k)) and _is_valid_filled_height(new_s.get(k)):
                diffs.append(f"{prefix}.height_m(+{new_s[k]})")
            else:
                viols.append(f"{prefix}.height_m 已有非空值，禁止用 --trivial-fix 修改")
        elif k in TRIVIAL_META_KEYS or k == "src_defs":
            diffs.append(f"{prefix}.{k}")
        else:
            viols.append(f"不允许用 --trivial-fix 修改 {prefix}.{k}")


def _check_trivial_area_doc(old_a: dict, new_a: dict, prefix: str, viols: list[str], diffs: list[str]) -> None:
    for k in sorted(set(old_a.keys()) | set(new_a.keys())):
        if old_a.get(k) == new_a.get(k):
            continue
        if k == "structures":
            _check_trivial_list_items(old_a.get(k), new_a.get(k), f"{prefix}.structures", viols, diffs,
                                      allow_height_fill=("height_m",), id_key="outline")
        elif k == "scenery":
            _check_trivial_list_items(old_a.get(k), new_a.get(k), f"{prefix}.scenery", viols, diffs,
                                      allow_height_fill=("h_m", "height_m"), id_key="id")
        elif k == "objects":
            _check_trivial_objects(old_a.get(k), new_a.get(k), f"{prefix}.objects", viols, diffs)
        elif k in ("ground", "fixtures", "ident", "atmosphere", "blockers", "passages", "spawns"):
            _check_trivial_list_items(old_a.get(k), new_a.get(k), f"{prefix}.{k}", viols, diffs)
        elif k in TRIVIAL_META_KEYS or k == "src_defs":
            diffs.append(f"{prefix}.{k}")
        else:
            viols.append(f"不允许用 --trivial-fix 修改 {prefix}.{k}")


def _check_trivial_fix_whitelist(unit: str, files, old_blobs: dict[str, bytes]) -> tuple[list[str], str]:
    """Strict mechanical field-level whitelist validator for `--trivial-fix`.
    Any key outside the 5 safe leaf categories or any collection length/id change is rejected by default."""
    r = root()
    viols: list[str] = []
    diffs: list[str] = []
    for f in sorted(files):
        p = Path(f)
        if not p.exists():
            viols.append(f"{p.name} 文件不存在")
            continue
        rp = p.relative_to(r).as_posix()
        old_raw = old_blobs.get(rp)
        cur_raw = p.read_bytes()
        if old_raw is not None and old_raw.replace(b"\r\n", b"\n") == cur_raw.replace(b"\r\n", b"\n"):
            continue
        if p.suffix.lower() != ".json" or old_raw is None:
            viols.append(f"{rp} 不是可比对的已拍板 JSON 文件，禁止用 --trivial-fix")
            continue
        try:
            old_d = json.loads(old_raw.decode("utf-8"))
            new_d = json.loads(cur_raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            viols.append(f"{rp} JSON 解析失败")
            continue
        if not (isinstance(old_d, dict) and isinstance(new_d, dict)):
            viols.append(f"{rp} 顶层不是对象")
            continue
        if p.name == "spec.json":
            old_cmp = {k: v for k, v in old_d.items() if k != "standards"}
            new_cmp = {k: v for k, v in new_d.items() if k != "standards"}
            for k in sorted(set(old_cmp.keys()) | set(new_cmp.keys())):
                if old_cmp.get(k) == new_cmp.get(k):
                    continue
                if k == "structures":
                    os_list, ns_list = old_cmp.get("structures") or [], new_cmp.get("structures") or []
                    if len(os_list) != len(ns_list):
                        viols.append("spec.structures 禁止增删结构体")
                        continue
                    for os_it, ns_it in zip(os_list, ns_list):
                        if os_it == ns_it:
                            continue
                        if not (isinstance(os_it, dict) and isinstance(ns_it, dict) and os_it.get("id") == ns_it.get("id")):
                            viols.append("spec.structures 结构体清单变更")
                            continue
                        sid = os_it.get("id")
                        for sk in sorted(set(os_it.keys()) | set(ns_it.keys())):
                            if os_it.get(sk) == ns_it.get(sk):
                                continue
                            if sk == "data" and isinstance(os_it.get("data"), dict) and isinstance(ns_it.get("data"), dict):
                                _check_trivial_structure_doc(os_it["data"], ns_it["data"], f"spec.structures[{sid}]", viols, diffs)
                            else:
                                viols.append(f"不允许用 --trivial-fix 修改 spec.structures[{sid}].{sk}")
                elif k == "areas":
                    oa_list, na_list = old_cmp.get("areas") or [], new_cmp.get("areas") or []
                    if len(oa_list) != len(na_list):
                        viols.append("spec.areas 禁止增删开放区")
                        continue
                    for oa_it, na_it in zip(oa_list, na_list):
                        if oa_it == na_it:
                            continue
                        if not (isinstance(oa_it, dict) and isinstance(na_it, dict) and oa_it.get("id") == na_it.get("id")):
                            viols.append("spec.areas 开放区清单变更")
                            continue
                        aid = oa_it.get("id")
                        for ak in sorted(set(oa_it.keys()) | set(na_it.keys())):
                            if oa_it.get(ak) == na_it.get(ak):
                                continue
                            if ak == "data" and isinstance(oa_it.get("data"), dict) and isinstance(na_it.get("data"), dict):
                                _check_trivial_area_doc(oa_it["data"], na_it["data"], f"spec.areas[{aid}]", viols, diffs)
                            else:
                                viols.append(f"不允许用 --trivial-fix 修改 spec.areas[{aid}].{ak}")
                else:
                    viols.append(f"不允许用 --trivial-fix 修改 spec.json.{k}")
        elif p.name == "grades.json":
            for k in sorted(set(old_d.keys()) | set(new_d.keys())):
                if old_d.get(k) == new_d.get(k):
                    continue
                if k == "structures":
                    _check_trivial_list_items(old_d.get(k), new_d.get(k), "grades.structures", viols, diffs,
                                              allow_height_fill=("height_m",), id_key="id")
                elif k in TRIVIAL_META_KEYS:
                    diffs.append(f"grades.{k}")
                else:
                    viols.append(f"不允许用 --trivial-fix 修改 grades.json.{k}")
        elif "/structures/" in rp:
            _check_trivial_structure_doc(old_d, new_d, p.stem, viols, diffs)
        elif "/areas/" in rp:
            _check_trivial_area_doc(old_d, new_d, p.stem, viols, diffs)
        else:
            viols.append(f"{rp} 不属于详设结构体/开放区/spec/grades，禁止用 --trivial-fix")
    summary = "; ".join(diffs[:8]) + ("…" if len(diffs) > 8 else "")
    return viols, (summary or "无字段差异")


def _check_unit_verify_clean(unit: str, files) -> list[str]:
    """Require current design check reports (.check.json) to exist, be up-to-date, and have 0 failures."""
    errs: list[str] = []
    r = root()
    all_files = [Path(x) for x in files]
    is_single_unit = bool(re.fullmatch(r"L\d+/(structures|areas)/[^/]+", unit))
    for f in sorted(files):
        p = Path(f)
        rp = p.relative_to(r).as_posix()
        if "/structures/" in rp or "/areas/" in rp:
            if "." in p.stem:
                continue
            chk = p.with_suffix(".check.json")
            ok = _check_ok(chk)
            if ok is None:
                errs.append(f"{rp} 缺核验报告 {chk.name}，请先重跑核验")
            elif not ok:
                errs.append(f"{rp} 核验未通过（{chk.name} failed > 0）")
            elif not _newer(chk, all_files if is_single_unit else [p]):
                errs.append(f"{rp} 核验报告 {chk.name} 过期，请先重跑核验")
    return errs


def _blobs_sha(rels_blobs: list[tuple[str, bytes]], mode: str) -> str:
    h = hashlib.sha256()
    for rp, blob in rels_blobs:
        h.update(rp.encode())
        if mode == "proj":
            h.update(_projected_bytes(root() / rp, raw=blob))
        elif mode == "spec_design" and Path(rp).name == "spec.json":
            try:
                d = json.loads(blob.decode("utf-8"))
                h.update(json.dumps(_strip_deliverables_meta(d, "spec"), ensure_ascii=False, sort_keys=True).encode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                h.update(blob.replace(b"\r\n", b"\n"))
        else:
            h.update(blob.replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def _load_approved_blobs(unit: str, files, rec: dict) -> dict[str, bytes]:
    """Locate the git commit matching a unit's last recorded approval and return {rel_posix: raw_bytes}."""
    r = root()
    paths = [Path(f) for f in sorted(files) if Path(f).exists()]
    if not paths:
        raise KitError(f"{unit} 没有可核对的源文件，无法使用 --fix-of")
    rels = [p.relative_to(r).as_posix() for p in paths]
    want_sha = rec.get("sha") or ""
    want_proj = rec.get("proj_sha") or ""
    try:
        revs = subprocess.run(["git", "-C", str(r), "log", "--format=%H", "--", *rels],
                              capture_output=True, text=True, timeout=20).stdout.split()
    except (OSError, subprocess.SubprocessError):
        revs = []
    for rev in revs[:200]:
        rels_blobs = []
        ok_all = True
        for rp in rels:
            try:
                res = subprocess.run(["git", "-C", str(r), "show", f"{rev}:{rp}"], capture_output=True, timeout=15)
            except (OSError, subprocess.SubprocessError):
                ok_all = False
                break
            if res.returncode != 0:
                ok_all = False
                break
            rels_blobs.append((rp, res.stdout))
        if not ok_all:
            continue
        if want_sha and (_blobs_sha(rels_blobs, "raw") == want_sha or _blobs_sha(rels_blobs, "spec_design") == want_sha):
            return dict(rels_blobs)
        if want_proj and _blobs_sha(rels_blobs, "proj") == want_proj:
            return dict(rels_blobs)
    raise KitError(f"{unit} 找不到上次拍板（sha:{want_sha}）对应的 git 历史版本，无法核验实质设计红线；请交用户常规拍板")


def _space_signatures(s: dict) -> dict:
    out = {}
    for fl in s.get("floors") or []:
        if not isinstance(fl, dict):
            continue
        fno = fl.get("floor", fl.get("level", "?"))
        for sp in fl.get("spaces") or []:
            if not isinstance(sp, dict):
                continue
            sid = str(sp.get("id") or sp.get("key") or "?")
            out[(fno, sid)] = {k: sp.get(k) for k in ("kind", "rect", "poly", "rects", "rects_m", "poly_m") if k in sp}
    return out


def _check_structure_blacklist(old_s: dict, new_s: dict, prefix: str) -> list[str]:
    bad = []
    oshell = old_s.get("shell") if isinstance(old_s.get("shell"), dict) else {}
    nshell = new_s.get("shell") if isinstance(new_s.get("shell"), dict) else {}
    for k in ("outer", "outer_m", "holes", "holes_m"):
        if oshell.get(k) != nshell.get(k):
            bad.append(f"{prefix} 外壳轮廓（shell.{k}）发生变更")
            break
    if old_s.get("route") != new_s.get("route"):
        bad.append(f"{prefix} 主路线（route）发生变更")
    if _space_signatures(old_s) != _space_signatures(new_s):
        bad.append(f"{prefix} 空间增删或房间几何（floors[].spaces）发生变更")
    return bad


def _check_area_blacklist(old_a: dict, new_a: dict, prefix: str) -> list[str]:
    bad = []
    oroute = old_a.get("route") if isinstance(old_a.get("route"), dict) else {}
    nroute = new_a.get("route") if isinstance(new_a.get("route"), dict) else {}
    if oroute.get("main") != nroute.get("main"):
        bad.append(f"{prefix} 主路线（route.main）发生变更")
    if old_a.get("exits") != new_a.get("exits"):
        bad.append(f"{prefix} 关卡出口（exits）发生变更")
    ob = [(b.get("id"), b.get("cross")) for b in (old_a.get("boundary") or []) if isinstance(b, dict)]
    nb = [(b.get("id"), b.get("cross")) for b in (new_a.get("boundary") or []) if isinstance(b, dict)]
    if ob != nb:
        bad.append(f"{prefix} 边界段或通行属性（boundary.cross）发生变更")
    return bad


def _check_layout_blacklist(old_l: dict, new_l: dict, prefix: str) -> list[str]:
    bad = []
    for k in ("origin_m", "north_deg"):
        if old_l.get(k) != new_l.get(k):
            bad.append(f"{prefix} 原点/朝向（{k}）发生变更")
    def _struct_shifts(lay):
        st = lay.get("structures")
        if isinstance(st, list):
            return [(x.get("id") if isinstance(x, dict) else x, x.get("shift_m") if isinstance(x, dict) else None) for x in st]
        if isinstance(st, dict):
            return sorted((k, v.get("shift_m") if isinstance(v, dict) else None) for k, v in st.items())
        return st
    if _struct_shifts(old_l) != _struct_shifts(new_l):
        bad.append(f"{prefix} 结构体清单或压缩平移（shift_m）发生变更")
    return bad


def _json_diff_keys(old_d: dict, new_d: dict) -> list[str]:
    keys = sorted(set(old_d.keys()) | set(new_d.keys()))
    changed = []
    for k in keys:
        if old_d.get(k) == new_d.get(k):
            continue
        if k == "shell" and isinstance(old_d.get(k), dict) and isinstance(new_d.get(k), dict):
            sub = sorted(sk for sk in (set(old_d[k]) | set(new_d[k])) if old_d[k].get(sk) != new_d[k].get(sk))
            changed.extend(f"shell.{sk}" for sk in sub)
        else:
            changed.append(k)
    return changed


def _check_fix_blacklist_and_diff(unit: str, files, old_blobs: dict[str, bytes]) -> tuple[list[str], str]:
    """Check core-design blacklist for `--fix-of` and return (violations, compact_diff_summary)."""
    r = root()
    violations: list[str] = []
    diff_parts: list[str] = []
    for f in sorted(files):
        p = Path(f)
        if not p.exists():
            continue
        rp = p.relative_to(r).as_posix()
        old_raw = old_blobs.get(rp)
        cur_raw = p.read_bytes()
        if old_raw is not None and old_raw.replace(b"\r\n", b"\n") == cur_raw.replace(b"\r\n", b"\n"):
            continue
        if p.suffix.lower() != ".json" or old_raw is None:
            diff_parts.append(p.name)
            continue
        try:
            old_d = json.loads(old_raw.decode("utf-8"))
            new_d = json.loads(cur_raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            diff_parts.append(p.name)
            continue
        if not (isinstance(old_d, dict) and isinstance(new_d, dict)):
            diff_parts.append(p.name)
            continue
        if p.name == "spec.json":
            old_cmp = {k: v for k, v in old_d.items() if k != "standards"}
            new_cmp = {k: v for k, v in new_d.items() if k != "standards"}
            if old_cmp.get("events") != new_cmp.get("events"):
                violations.append("spec.json 玩法事件（events）发生变更")
            if isinstance(old_cmp.get("layout"), dict) and isinstance(new_cmp.get("layout"), dict):
                violations += _check_layout_blacklist(old_cmp["layout"], new_cmp["layout"], "spec.layout")
            old_sts = {s.get("id"): s.get("data") for s in (old_cmp.get("structures") or []) if isinstance(s, dict) and isinstance(s.get("data"), dict)}
            new_sts = {s.get("id"): s.get("data") for s in (new_cmp.get("structures") or []) if isinstance(s, dict) and isinstance(s.get("data"), dict)}
            if set(old_sts) != set(new_sts):
                violations.append("spec.structures 结构体集合增删")
            for sid in sorted(set(old_sts) & set(new_sts)):
                violations += _check_structure_blacklist(old_sts[sid], new_sts[sid], f"structure:{sid}")
            old_ars = {a.get("id"): a.get("data") for a in (old_cmp.get("areas") or []) if isinstance(a, dict) and isinstance(a.get("data"), dict)}
            new_ars = {a.get("id"): a.get("data") for a in (new_cmp.get("areas") or []) if isinstance(a, dict) and isinstance(a.get("data"), dict)}
            if set(old_ars) != set(new_ars):
                violations.append("spec.areas 开放区集合增删")
            for aid in sorted(set(old_ars) & set(new_ars)):
                violations += _check_area_blacklist(old_ars[aid], new_ars[aid], f"area:{aid}")
            ch = _json_diff_keys(old_cmp, new_cmp)
        elif p.name == "events.json":
            if old_d.get("events") != new_d.get("events"):
                violations.append(f"{rp} 玩法事件（events）发生变更")
            ch = _json_diff_keys(old_d, new_d)
        elif p.name == "layout.json":
            violations += _check_layout_blacklist(old_d, new_d, rp)
            ch = _json_diff_keys(old_d, new_d)
        elif "/structures/" in rp:
            violations += _check_structure_blacklist(old_d, new_d, rp)
            ch = _json_diff_keys(old_d, new_d)
        elif "/areas/" in rp:
            violations += _check_area_blacklist(old_d, new_d, rp)
            ch = _json_diff_keys(old_d, new_d)
        else:
            ch = _json_diff_keys(old_d, new_d)
        if ch:
            diff_parts.append(f"{p.name}({','.join(ch[:6])}{'…' if len(ch) > 6 else ''})")
    summary = "; ".join(diff_parts[:6]) + ("…" if len(diff_parts) > 6 else "")
    return violations, (summary or "无字段差异")


def approve(names, note: str, fix_of: str = "", trivial_fix: str = "") -> int:
    u = units()
    names = [names] if isinstance(names, str) else list(names)
    # L<nn>/detail: the whole-level detail review (every structure and area of that level at once)
    expanded = []
    for n in names:
        if re.fullmatch(r"L\d+/detail", n):
            L = n.split("/")[0]
            parts = [k for k in u if k.startswith((f"{L}/structures/", f"{L}/areas/"))]
            if not parts:
                raise KitError(f"{L} 还没有结构体或开放区文件")
            expanded += parts
        else:
            expanded.append(n)
    names = list(dict.fromkeys(expanded))
    bad = [n for n in names if n not in u]
    if bad:
        raise KitError(f"没有单元 {', '.join(bad)}；kit status 列出全部单元")
    fix_of = (fix_of or "").strip()
    trivial_fix = (trivial_fix or "").strip()
    if fix_of and trivial_fix:
        raise KitError("--fix-of 与 --trivial-fix 互斥，请只传其一")
    fix_diffs: dict[str, str] = {}
    if fix_of:
        _find_authorized_issue(fix_of)
        prev_a = approvals()
        all_violations = []
        for unit in names:
            if unit not in prev_a:
                raise KitError(f"{unit} 尚未首次拍板，禁止使用 --fix-of 绕过首次拍板")
            old_blobs = _load_approved_blobs(unit, u[unit], prev_a[unit])
            viols, summary = _check_fix_blacklist_and_diff(unit, u[unit], old_blobs)
            all_violations.extend(f"[{unit}] {v}" for v in viols)
            fix_diffs[unit] = summary
        if all_violations:
            raise KitError("以下改动触及实质设计红线，禁止用 --fix-of 自动落章，请交用户二次拍板：\n- " + "\n- ".join(all_violations))
    elif trivial_fix:
        _find_open_issue(trivial_fix)
        prev_a = approvals()
        all_violations = []
        for unit in names:
            if not re.fullmatch(r"L\d+/(structures/[^/]+|areas/[^/]+|D6|site)", unit):
                raise KitError(f"{unit} 不支持 --trivial-fix（仅限详设 structures/areas/D6/site 单元）")
            if unit not in prev_a:
                raise KitError(f"{unit} 尚未首次拍板，禁止使用 --trivial-fix 绕过首次拍板")
            v_errs = _check_unit_verify_clean(unit, u[unit])
            if v_errs:
                all_violations.extend(f"[{unit}] {e}" for e in v_errs)
                continue
            old_blobs = _load_approved_blobs(unit, u[unit], prev_a[unit])
            viols, summary = _check_trivial_fix_whitelist(unit, u[unit], old_blobs)
            all_violations.extend(f"[{unit}] {v}" for v in viols)
            fix_diffs[unit] = summary
        if all_violations:
            raise KitError("以下改动超出 --trivial-fix 机械白名单，必须先经负责人批准再改：\n- " + "\n- ".join(all_violations))
    blocked = []
    for unit in names:
        if re.fullmatch(r"L\d+/site", unit):
            why = site_blockers(root() / "design" / "detail" / unit.split("/")[0])
            if why:
                blocked.append((unit, why))
        elif re.fullmatch(r"L\d+/D6", unit):
            ld = root() / "design" / "detail" / unit.split("/")[0]
            why = d6_blockers(ld, allow_trivial_blind=bool(trivial_fix))
            if why:
                blocked.append((unit, why))
        elif re.fullmatch(r"G0|L\d+/G(4|9|10)", unit):
            why = g_blockers(unit)
            if why:
                blocked.append((unit, why))
    if blocked:
        raise KitError("；".join(f"{unit} 不能登记：\n- " + "\n- ".join(why) for unit, why in blocked))
    a = approvals()
    for unit in names:
        rec = {"sha": _sha(u[unit]), "date": datetime.date.today().isoformat(), "note": note}
        if any(Path(f).suffix.lower() == ".json" for f in u[unit]):
            rec["proj_sha"] = _projected_sha(u[unit])
        if re.fullmatch(r"L\d+/D6", unit) and len(u[unit]) == 1:
            rec["blind_sha"] = _spec_blind_sha(u[unit][0])
        if fix_of:
            rec["mode"] = "authorized_fix"
            rec["fix_of"] = fix_of
            rec["diff_summary"] = fix_diffs.get(unit, "")
        elif trivial_fix:
            rec["mode"] = "trivial_fix"
            rec["fix_of"] = trivial_fix
            rec["diff_summary"] = fix_diffs.get(unit, "")
        a[unit] = rec
        if fix_of:
            print(f"已记录授权纠错落章：{unit}（fix_of={fix_of}，{a[unit]['sha']}，改动：{rec['diff_summary']}）")
        elif trivial_fix:
            print(f"已记录规则自动纠错落章：{unit}（trivial_fix={trivial_fix}，{a[unit]['sha']}，改动：{rec['diff_summary']}）")
        else:
            print(f"已记录拍板：{unit}（{a[unit]['sha']}）")
    wr(root() / "design" / "approvals.json", a)
    # Atomic REVIEW-LOG append + TODO refresh
    rlog = root() / "design" / "REVIEW-LOG.md"
    if rlog.parent.exists():
        existing = rlog.read_text(encoding="utf-8") if rlog.exists() else "# 评审与拍板记录\n"
        today = datetime.date.today().isoformat()
        if fix_of:
            add_lines = [
                f"- [授权纠错] {unit} {today} fix_of:{fix_of} sha:{a[unit]['sha']}（改动：{fix_diffs.get(unit, '')}）：{note or '按已批条目纠错落章'}"
                for unit in names
            ]
        elif trivial_fix:
            add_lines = [
                f"- [规则自动纠错] {unit} {today} trivial_fix:{trivial_fix} sha:{a[unit]['sha']}（改动：{fix_diffs.get(unit, '')}）：{note or '按机械白名单自动纠错落章'}"
                for unit in names
            ]
        else:
            add_lines = [f"- [拍板] {unit} {today} sha:{a[unit]['sha']}：{note or '已拍板'}" for unit in names]
        sep = "" if existing.endswith("\n") else "\n"
        rlog.write_text(existing + sep + "\n".join(add_lines) + "\n", encoding="utf-8")
    try:
        import todo as todo_mod
        tp = root() / "TODO.md"
        if tp.exists() and tp.read_text(encoding="utf-8").startswith(todo_mod.HEADER):
            todo_mod.todo(root())
    except Exception:
        pass
    # keep a compact snapshot of each approved level so kit page can show what changed after it
    import page as page_mod
    done = set()
    for unit in names:
        level = unit.split("/")[0]
        if level in done or not re.fullmatch(r"L\d+", level):
            continue
        done.add(level)
        ld = root() / "design" / "detail" / level
        if not (ld / "layout.json").is_file():
            continue
        folder = ld / "snapshots"
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{a[unit]['date']}-{unit.replace('/', '-')}-{a[unit]['sha'][:8]}.json"
        folder.joinpath(name).write_text(json.dumps(page_mod.snapshot(ld), ensure_ascii=False), encoding="utf-8")
    print("已同步追加 design/REVIEW-LOG.md 拍板记录；请提交改动")
    return 0


def approval_state(unit, files):
    a = approvals().get(unit)
    if not a:
        return "待拍板"
    if a["sha"] == _sha(files):
        return "已拍板"
    if a.get("proj_sha") and a["proj_sha"] == _projected_sha(files):
        return "已拍板"
    if any(Path(f).name == "spec.json" for f in files):
        # recorded before D6 stopped covering the embedded standards (the whole file was hashed)
        if a["sha"] == _sha(files, legacy=True):
            return "已拍板"
        if _legacy_design_unchanged(a["sha"], files):
            return "已拍板"
    if any(Path(f).suffix.lower() == ".json" for f in files) and _legacy_projected_unchanged(a["sha"], files):
        return "已拍板"
    return "拍板后已修改"


def _legacy_projected_unchanged(sha: str, files) -> bool:
    """Backward-compatible projection check for units approved before proj_sha existed (e.g. L01/site, L02/site):
    locate the git commit whose raw _sha matched `sha`, then compare _projected_sha of that commit with current files."""
    paths = [Path(f) for f in sorted(files) if Path(f).exists()]
    if not paths:
        return False
    rels = [p.relative_to(root()).as_posix() for p in paths]

    def git(*args, text=True):
        return subprocess.run(["git", "-C", str(root()), *args], capture_output=True, text=text, timeout=20).stdout
    try:
        gd = git("rev-parse", "--absolute-git-dir").strip()
        latest = git("log", "-1", "--format=%H", "--", *rels).strip()
    except (OSError, subprocess.SubprocessError):
        return False
    if not gd or not latest:
        return False
    cache_p = Path(gd) / "kit-legacy-approvals.json"
    try:
        cache = json.loads(cache_p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        cache = {}
    key = "proj:" + "|".join(rels) + f"@{sha}"
    cur_proj = _projected_sha(paths)
    hit = cache.get(key)
    if hit and hit.get("proj"):
        return hit["proj"] == cur_proj
    if hit and hit.get("missing_as_of") == latest:
        return False
    found_proj = None
    try:
        revs = git("log", "--format=%H", "--", *rels).split()
    except (OSError, subprocess.SubprocessError):
        revs = []
    for rev in revs[:200]:
        h_raw = hashlib.sha256()
        blobs = []
        ok_all = True
        for rp in rels:
            try:
                p_res = subprocess.run(["git", "-C", str(root()), "show", f"{rev}:{rp}"], capture_output=True, timeout=15)
            except (OSError, subprocess.SubprocessError):
                ok_all = False
                break
            if p_res.returncode != 0:
                ok_all = False
                break
            blob = p_res.stdout
            h_raw.update(rp.encode())
            h_raw.update(blob.replace(b"\r\n", b"\n"))
            blobs.append((rp, blob))
        if not ok_all or h_raw.hexdigest()[:16] != sha:
            continue
        h_proj = hashlib.sha256()
        for rp, blob in blobs:
            h_proj.update(rp.encode())
            h_proj.update(_projected_bytes(root() / rp, raw=blob))
        found_proj = h_proj.hexdigest()[:16]
        break
    cache[key] = {"proj": found_proj} if found_proj else {"missing_as_of": latest}
    try:
        cache_p.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    except OSError:
        pass
    return bool(found_proj) and found_proj == cur_proj


def _legacy_design_unchanged(sha: str, files) -> bool:
    """An old-style approval hashed the whole spec.json, standards included, so editing a standard broke it.
    Find the committed spec.json whose whole-file fingerprint is the recorded one, and compare its design part
    (standards dropped) with the current file. Read-only: approvals.json is not rewritten. False when the
    project has no git history for the file or no committed version matches.

    The search (git log plus up to 200 git show) runs once per recorded fingerprint: its answer (the design
    fingerprint of that old spec, or "not found" as of the file's latest commit) is cached in the project's git
    directory (.git/kit-legacy-approvals.json), outside the work tree, so it is never committed."""
    if len(files) != 1:
        return False
    p = Path(files[0])
    if not p.exists():
        return False
    rel = p.relative_to(root()).as_posix()

    def git(*args, text=True):
        return subprocess.run(["git", "-C", str(root()), *args], capture_output=True, text=text, timeout=20).stdout
    try:
        gd = git("rev-parse", "--absolute-git-dir").strip()
        latest = git("log", "-1", "--format=%H", "--", rel).strip()
    except (OSError, subprocess.SubprocessError):
        return False
    if not gd or not latest:
        return False
    cache_p = Path(gd) / "kit-legacy-approvals.json"
    try:
        cache = json.loads(cache_p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        cache = {}
    key = f"{rel}@{sha}"
    hit = cache.get(key)
    if hit and hit.get("design"):
        return hit["design"] == _sha([p])
    if hit and hit.get("missing_as_of") == latest:
        return False
    design = _legacy_search(rel, sha, git)
    cache[key] = {"design": design} if design else {"missing_as_of": latest}
    try:
        cache_p.write_text(json.dumps(cache, indent=1), encoding="utf-8")
    except OSError:
        pass
    return bool(design) and design == _sha([p])


def _legacy_search(rel: str, sha: str, git):
    """Design fingerprint (as _sha computes it now) of the committed spec.json whose whole-file fingerprint is sha."""
    try:
        revs = git("log", "--format=%H", "--", rel).split()
    except (OSError, subprocess.SubprocessError):
        return None
    for rev in revs[:200]:
        try:
            blob = git("show", f"{rev}:{rel}", text=False)
        except (OSError, subprocess.SubprocessError):
            return None
        h = hashlib.sha256(rel.encode() + blob.replace(b"\r\n", b"\n")).hexdigest()[:16]
        if h != sha:
            continue
        try:
            d = json.loads(blob.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        d = _strip_deliverables_meta(d, "spec")
        return hashlib.sha256(rel.encode() + json.dumps(d, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    return None


def _level_no(name: str) -> int:
    return int(re.sub(r"\D", "", name))


def compress_candidates(level: int) -> list:
    """Planned legs flagged as compression candidates (P3); D1 asks the user only when there are any."""
    f = root() / "design" / "plan" / "levels" / f"L{level}.json"
    if not f.exists():
        return []
    src = rd(f)
    legs = list(src.get("legs", [])) + [l for a in src.get("alts", []) for l in a.get("legs", [])]
    return [l for l in legs if l.get("compress")]


def shared_structures() -> list:
    """Outlines used by more than one level: safe rooms on a level boundary and indoor legs.
    The first level that uses one writes it; later levels only reference it."""
    p = root() / "design" / "plan" / "data" / "levels.json"
    if not p.exists():
        return []
    pl = rd(p)
    used = {}
    for lv in pl["levels"]:
        outs = set()
        for rid in (lv.get("start_room"), lv.get("end_room")):
            o = pl["rooms"].get(rid, {}).get("outline")
            if o:
                outs.add(o)
        for l in lv["legs"] + [l for a in lv.get("alts", []) for l in a["legs"]]:
            outs.update(l.get("refs") or [])
        for o in outs:
            used.setdefault(o, set()).add(lv["id"])
    names = {}
    for rid, rm in pl["rooms"].items():
        if rm.get("outline"):
            names[rm["outline"]] = rm.get("name") or rm.get("outline_name") or rm["outline"]
    for lv in pl["levels"]:
        for l in lv["legs"] + [l for a in lv.get("alts", []) for l in a["legs"]]:
            for o, n in zip(l.get("refs") or [], l.get("outline_names") or []):
                names.setdefault(o, n)
    return [{"outline": o, "name": names.get(o, o), "levels": sorted(ls), "writer": min(ls)}
            for o, ls in sorted(used.items(), key=lambda x: (min(x[1]), x[0])) if len(ls) > 1]


def writer_file(s: dict):
    """The writer level's structure file for a shared outline (root-relative), or None if not written yet."""
    d = root() / "design" / "detail" / f"L{s['writer']:02d}" / "structures"
    for f in sorted(d.glob("*.json")) if d.exists() else []:
        if f.name.endswith((".build.json", ".check.json")) or "." in f.stem:
            continue
        x = rd(f)
        if x.get("outline") == s["outline"] and "extends" not in x:
            return f.relative_to(root()).as_posix()
    return None


def writer_floors(rel_path: str) -> set:
    """Floors the writer's file has an interior for (parts included)."""
    f = root() / rel_path
    x = rd(f)
    fl = {k["level"] for k in x.get("floors", [])}
    for p in x.get("parts", []):
        fl |= {k["level"] for k in rd(f.parent / p).get("floors", [])}
    return fl


def indoor_through(level: int, outline: str) -> bool:
    """True when this level's planned route has an indoor leg inside the outline (it goes further in than a door)."""
    f = root() / "design" / "plan" / "levels" / f"L{level}.json"
    if not f.exists():
        return False
    src = rd(f)
    legs = list(src.get("legs", [])) + [l for a in src.get("alts", []) for l in a.get("legs", [])]
    return any(l.get("mode") in ("indoor", "upper", "underground") and outline in (l.get("refs") or []) for l in legs)


# ---------------------------------------------------------------- status

# pages an agent reads to work; a change in any of them means a running session should reread it
KIT_PAGES = ["SKILL.md", "references", "kb"]


def _kit_git(*args):
    try:
        out = subprocess.run(["git", "-C", str(KIT), *args], capture_output=True, text=True, encoding="utf-8", timeout=10)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def kit_notice() -> None:
    """Print the Kit version; when the Kit changed since this project last confirmed it, list the pages to reread.
    The confirmed version lives in kit.local.json (kit_seen), written by kit status --ack."""
    head = _kit_git("rev-parse", "--short", "HEAD")
    if not head:
        return
    lp = root() / "kit.local.json"
    loc = rd(lp) if lp.exists() else {}
    seen = loc.get("kit_seen")
    print(f"Kit 版本 {head}" + (f"（本项目上次确认 {seen}）" if seen and seen != head else ""))
    if not seen:
        print("本项目还没确认过 Kit 版本：按 SKILL.md 开工后跑 kit status --ack\n")
        return
    if seen == head:
        print()
        return
    changed = _kit_git("diff", "--name-only", seen, head, "--", *KIT_PAGES)
    if changed is None:
        print(f"读不到 {seen} 以来的改动：重读 SKILL.md 和当前步骤页，再跑 kit status --ack\n")
        return
    pages = [x for x in changed.splitlines() if x]
    if pages:
        print("Kit 更新过，这些页面改了，重读后跑 kit status --ack：")
        for x in pages:
            print(f"  {x}")
    print()


def ack() -> int:
    head = _kit_git("rev-parse", "--short", "HEAD")
    if not head:
        raise KitError("Kit 目录不是 git 仓库，没有版本可记")
    lp = root() / "kit.local.json"
    loc = rd(lp) if lp.exists() else {}
    loc["kit_seen"] = head
    wr(lp, loc)
    print(f"已记下：本项目按 Kit {head} 工作")
    return 0


def _check_ok(p):
    p = Path(p)
    if not p.exists():
        return None
    return rd(p).get("failed", 1) == 0


def _newer(out, inputs):
    """True when out exists and is at least as new as every existing input."""
    out = Path(out)
    if not out.exists():
        return False
    t = out.stat().st_mtime
    if not all(not Path(i).exists() or Path(i).stat().st_mtime <= t for i in inputs):
        return False
    # a check report records the standards it was checked against; changed values make it stale.
    # Reports written before this field existed carry no fingerprint and are judged by time only.
    if out.name.endswith(".check.json"):
        rep = rd(out)
        fp = rep.get("decisions_fp")
        # reports under design/detail/L<nn>/ are compared with the values that level sees
        level = next((int(part[1:]) for part in out.parts if re.fullmatch(r"L\d+", part)), None)
        if fp and "decisions_used" in rep and fp != _dec_fp(rep["decisions_used"], level):
            return False
    return True


def _handoff_current(ld: Path) -> bool:
    """The three handoff lists match what kit spec would write now. Compared by content, not file time:
    adding a source, closing a follow-up or editing an unrelated standard does not make them stale unless
    the lists themselves would change."""
    names = ("elements.json", "followups.json", "handoff.json")
    if not all((ld / n).exists() for n in names) or not (ld / "spec.json").exists():
        return False
    try:
        import handoff
        spec = rd(ld / "spec.json")
        spec["standards"] = rd(root() / "standards" / "decisions.json")["items"]
        fresh = handoff.build(spec, ld, rd(ld / "handoff.json").get("spec_passed", True))
    except Exception:  # anything unreadable: let kit spec rebuild and report it
        return False
    for n in names:
        old = rd(ld / n)
        new = fresh[n]
        if n == "handoff.json":
            old = {k: v for k, v in old.items() if k != "generated"}
            new = {k: v for k, v in new.items() if k != "generated"}
        if old != new:
            return False
    dp = ld / "deliverables.json"
    if dp.exists():
        try:
            import deliverables
            dec = {i["id"]: i.get("value") for i in rd(root() / "standards" / "decisions.json").get("items", []) if isinstance(i, dict) and "id" in i}
            fresh_dl = deliverables.derive(spec, dec)
            if rd(dp).get("sha") != fresh_dl.get("sha"):
                return False
        except Exception:
            return False
    return True


def _gaps_state(ld: Path) -> str:
    """Build-line gaps (references/steps/D7-handoff.md): every element must be a key of elements.json."""
    p = root() / "work" / ld.name / "gaps.json"
    if not p.exists():
        return ""
    try:
        gaps = rd(p)
    except json.JSONDecodeError as e:
        return f"{p.relative_to(root()).as_posix()} 不是合法 JSON：{e}"
    els = ld / "elements.json"
    keys = {e["key"] for e in rd(els)["elements"]} if els.exists() else set()
    bad = [str(g.get("id")) for g in gaps if g.get("element") not in (None, "") and g.get("element") not in keys]
    open_ = [g for g in gaps if g.get("status", "待处理") not in ("已关闭",)]
    design = [g for g in open_ if g.get("affects")]
    msg = f"{len(open_)} 条未关闭（其中影响玩法的 {len(design)} 条交设计）"
    if bad:
        msg += f"；element 在 elements.json 里找不到：{', '.join(bad[:10])}"
    return msg


def _dec_fp(ids, level=None):
    from project import decisions_fp
    return decisions_fp(ids, rd(root() / "standards" / "decisions.json")["items"], level)


def status() -> int:
    r = root()
    rows, nxt = [], None
    kit_notice()
    import kb
    kb.adoption_notice()
    import agents
    stale = agents.status_text(r)

    def add(step, state, hint=None, read=None):
        nonlocal nxt
        rows.append((step, state))
        if nxt is None and hint:
            nxt = (step, hint, read)

    lp = r / "kit.local.json"
    loc = rd(lp) if lp.exists() else {}
    p0 = all(k in loc for k in ("python", "game_dir", "agents"))
    add("P0 开项目", "完成" if p0 else "未完成：kit.local.json 缺 python / game_dir / agents", None if p0 else "跑 kit doctor，问用户 agent 配置", "P0-init")
    camp = r / "design" / "plan" / "campaign.json"
    if not camp.exists():
        add("P1 目标与规模", "未开始", "按问卷问用户，写 campaign.json 和 DESIGN.md 前几章", "P1-goals")
    else:
        st = approval_state("P1", units()["P1"])
        add("P1 目标与规模", st, None if st == "已拍板" else "交用户拍板", "P1-goals")
    src = r / "sources" / "index.json"
    n = len(rd(src)) if src.exists() else 0
    gd = (r / "sources" / "geodata" / "osm_raw.json").exists() or (r / "sources" / "geodata" / "world.json").exists()
    add("P2 资料", f"{n} 条资料；地理数据{'有' if gd else '没有'}", None if gd and n else "先采底：地理数据和每个地点的概况", "P2-sources")
    dec = rd(r / "standards" / "decisions.json")["items"]
    open_ = [i["id"] for i in dec if i.get("value") is None and i.get("step") == "P3"]
    gconf = rd(camp).get("geo", {}) if camp.exists() else {}
    real = (rd(camp).get("realism") if camp.exists() else None) != "fictional"
    base_ok = not open_ and (not real or bool(gconf.get("origin") and gconf.get("landmarks")))
    levels = sorted((r / "design" / "plan" / "levels").glob("L*.json"))
    want = rd(camp).get("levels", 0) if camp.exists() else 0
    pchk = r / "design" / "plan" / "reports" / "plan.check.json"
    plan_ok = _check_ok(pchk)
    plan_stale = bool(plan_ok) and not _newer(pchk, [])
    lv_states = {f.stem: approval_state(f"P3/{f.stem}", [f]) for f in levels}
    done3 = sum(1 for s in lv_states.values() if s == "已拍板")
    if not base_ok:
        miss = ", ".join(open_) or "geo.origin / geo.landmarks"
        add("P3 坐标与地基", f"待定：{miss}", "先定坐标和地基数值（只过脚本，不问用户）", "P3-levels")
    st_split = approval_state("P3", units()["P3"])
    if base_ok and st_split != "已拍板":
        add("P3 切关", st_split, "全战役切关和安全屋，用总览页交用户拍板", "P3-levels")
    add("P3 切关与关卡", f"{len(levels)}/{want} 关有源文件，{done3} 关已拍板；plan verify {'通过' if plan_ok else '未通过或未跑'}",
        None if done3 == want and want and plan_ok else "下一关的关卡设计（一关一拍板）", "P3-levels")
    if plan_stale:
        rows.append(("    plan verify", "过期：待决定列表里它用到的值改了"))
        if nxt is None:
            nxt = ("P3 plan verify", "跑 kit plan verify --no-render 重新核验（不用改规划）", "P3-levels")
    for k, s in lv_states.items():
        if s == "拍板后已修改":
            rows.append((f"    {k}", "拍板后已修改：重跑 plan build / verify，交用户重新拍板"))
    pdata = r / "design" / "plan" / "data" / "levels.json"
    if levels and not _newer(pdata, levels + [r / "design" / "plan" / "rooms.json"]):
        rows.append(("    levels.json", "过期：跑 kit plan build"))
    views = r / "design" / "plan" / "views" / "index.html"
    if pdata.exists() and not _newer(views, [pdata]):
        rows.append(("    规划视图", "过期：跑 kit plan render"))
    st4 = approval_state("P4", units()["P4"])
    add("P4 规划定稿", st4, None if st4 == "已拍板" else "全部关拍板后重画总览，交用户定稿", "P4-plan-final")
    d0 = [i["id"] for i in dec if i.get("value") is None and i.get("step") == "D0"]
    add("D0 详设准备", "完成" if not d0 else f"待定：{', '.join(d0)}",
        None if not d0 else "量原版定尺度目标、地面类型；登记共享结构体和主线分工（只过脚本，不拍板）", "D0-detail-prep")
    shared = shared_structures()
    for s in shared:
        rows.append((f"    共享 {s['name']}", f"第 {'、'.join(map(str, s['levels']))} 关用到；第 {s['writer']} 关写外壳和它用到的部分；"
                     "其他关不改它，要走得更深就在自己关里写扩展文件"))
    for ld in sorted((r / "design" / "detail").glob("L[0-9]*")):
        L = ld.name
        u = units()
        n = _level_no(L)
        lay = ld / "layout.json"
        est = ld / "grades.estimate.json"
        prep = (ld / "grades.json").exists() and lay.exists() and "compression" in rd(lay) and _check_ok(est)
        cands = compress_candidates(n)
        if cands:
            s1 = approval_state(f"{L}/D1", u[f"{L}/D1"])
            rows.append((f"{L} D1 关卡准备", f"{len(cands)} 段压缩候选；{s1}" if prep else f"未完成；{len(cands)} 段压缩候选"))
            if (not prep or s1 != "已拍板") and nxt is None:
                nxt = (f"{L} D1", "分级、分段、面数初估；出压缩对照图交用户拍板压缩", "D1-level-prep")
        else:
            rows.append((f"{L} D1 关卡准备", "完成（无压缩候选，不拍板）" if prep else "未完成：grades.json、layout.json 的 compression、kit detail estimate"))
            if not prep and nxt is None:
                nxt = (f"{L} D1", "分级、分段、面数初估、朝向（无压缩候选，不拍板）", "D1-level-prep")
        facade = {k for k in u if k.startswith(f"{L}/structures/") and rd(u[k][0]).get("grade") == "外立面"
                  and "extends" not in rd(u[k][0])}
        gfile = ld / "grades.json"
        gr = rd(gfile) if gfile.exists() else {}
        # a shared structure written by another level: this level only needs an extension file when it goes
        # further in than the writer did (floors the writer has no interior for, or an indoor leg through it)
        others = {s["outline"]: s for s in shared if s["writer"] != n}
        ext_rows = []
        want = set()
        for g in gr.get("structures", []):
            if g.get("grade") != "可进入":
                continue
            s = others.get(g.get("outline"))
            if not s:
                want.add(g["id"])
                continue
            wf = writer_file(s)
            have = writer_floors(wf) if wf else set()
            indoor = indoor_through(n, g["outline"])
            if set(g.get("open_floors", [])) - have or indoor:
                want.add(g["id"])
                ext_rows.append((g["id"], s, wf))
        want_files = {"structures": want,
                      "areas": {a["id"] for a in gr.get("areas", [])}}
        lv_missing, lv_fix, lv_todo = [], [], []
        for kind, step, page in (("structures", "D2", "D2-structures"), ("areas", "D3", "D3-areas")):
            ks = [k for k in u if k.startswith(f"{L}/{kind}/")]
            need_ok = [k for k in ks if k not in facade]
            missing = sorted(want_files[kind] - {k.split("/")[-1] for k in ks})
            stale, failed, todo, changed = [], [], [], []
            for k in ks:
                f = u[k][0]
                chk = f.with_suffix(".check.json")
                if not _newer(chk, u[k]):
                    stale.append(k.split("/")[-1])
                elif not _check_ok(chk):
                    failed.append(k.split("/")[-1])
                if k in facade:
                    continue
                s = approval_state(k, u[k])
                if s == "待拍板":
                    todo.append(k.split("/")[-1])
                elif s == "拍板后已修改":
                    changed.append(k.split("/")[-1])
            msg = f"{len(ks)} 个文件；拍板 {len(need_ok) - len(todo) - len(changed)}/{len(need_ok)}"
            if kind == "structures" and facade:
                msg += f"（{len(facade)} 个只有外壳，不拍板）"
            for lab, xs in (("还没写", missing), ("核验过期", stale), ("核验未过", failed), ("待拍板", todo), ("拍板后已修改", changed)):
                if xs:
                    msg += f"；{lab}：{', '.join(xs)}"
            rows.append((f"{L} {step} {'结构体' if kind == 'structures' else '开放区'}", msg))
            if kind == "structures":
                for sid, s, wf in ext_rows:
                    have = (ld / "structures" / f"{sid}.json").exists()
                    rows.append((f"    扩展 {sid}", f"共享结构体（第 {s['writer']} 关写入 {wf or '还没写'}）；本关走得更深，"
                                 f"在本关写扩展文件 structures/{sid}.json（extends 指向写入关的文件）" + ("：已写" if have else "：还没写")))
            lv_missing += missing
            lv_fix += stale + failed
            lv_todo += todo + changed
        # whole-level detail review: keep drawing without stopping; hand in once everything is drawn and passes
        facts = ld / "FACTS.md"
        confirmed = facts.exists() and "确认：" in facts.read_text(encoding="utf-8")[:300]
        drawn = any(k.startswith((f"{L}/structures/", f"{L}/areas/")) for k in u)
        if facts.exists() or (want_files["structures"] and not drawn):
            row = (f"{L} D2 结构事实", "已确认" if confirmed else ("已交，等用户回答" if facts.exists() else "还没交"))
            at = next(i for i, x in enumerate(rows) if x[0].startswith(f"{L} D2 结构体"))
            rows.insert(at, row)
        if nxt is None and want_files["structures"] and not facts.exists() and not drawn:
            nxt = (f"{L} D2", "写结构事实底稿 FACTS.md，再把要确认的事写成一条条“我判断是……对吗？”直接发给用户（消息里写全，不让用户看文件）", "D2-structures")
        elif nxt is None and want_files["structures"] and not confirmed and not drawn:
            nxt = (f"{L} D2", "结构事实已交，等用户回答；答完把回答按口述入库、改底稿、在 FACTS.md 开头写“确认：<日期>”，再开始画", "D2-structures")
        elif nxt is None and (lv_missing or lv_fix):
            nxt = (f"{L} D2/D3", "继续画、修核验，中途不停："
                   + "；".join(x for x in (f"还没写 {', '.join(lv_missing)}" if lv_missing else "",
                                           f"核验过期或未过 {', '.join(lv_fix)}" if lv_fix else "") if x),
                   "D2-structures" if any(m in want_files["structures"] for m in lv_missing) else "D3-areas")
        elif nxt is None and lv_todo:
            nxt = (f"{L} 整关详设", f"全部画完、核验全过：跑 kit page {_level_no(L)}，用整关页交用户；说可以后 kit approve {L}/detail", "D2-structures")
        spec = ld / "spec.json"
        ins = _detail_inputs(ld)
        if not spec.exists():
            rows.append((f"{L} D5 合成", "未合成"))
        elif not _newer(spec, ins) or not _newer(ld / "spec.check.json", ins):
            rows.append((f"{L} D5 合成", "过期：跑 kit spec"))
        elif not _handoff_current(ld):
            rows.append((f"{L} D5 合成", "交接清单过期或缺（elements / followups / handoff）：跑 kit spec"))
        else:
            rows.append((f"{L} D5 合成", "通过" if _check_ok(ld / "spec.check.json") else "spec 核验未通过"))
        s6 = approval_state(f"{L}/D6", u[f"{L}/D6"]) if spec.exists() else "—"
        if f"{L}/site" in u:
            ss = approval_state(f"{L}/site", u[f"{L}/site"])
            sblk = site_blockers(ld) if spec.exists() and ss != "已拍板" else []
            rows.append((f"{L} 场地账", ss + ("" if ss == "已拍板" else
                                               ("；前置齐，交负责人后 kit approve " + f"{L}/site" if not sblk else "；缺：" + "；".join(sblk[:4])))))
        rows.append((f"{L} D6 整关拍板", s6))
        if spec.exists():
            blk = d6_blockers(ld)
            rows.append((f"    {L} D6 前置", "齐" if not blk else f"缺 {len(blk)} 项：" + "；".join(blk)))
        gaps_msg = _gaps_state(ld)
        if gaps_msg:
            rows.append((f"    {L} 生成线缺口", gaps_msg))
        for step in ("G4", "G9", "G10"):
            unit = f"{L}/{step}"
            if unit not in u:
                continue
            st = approval_state(unit, u[unit])
            if st == "已拍板":
                rows.append((f"{L} {step} 拍板", st))
                continue
            blk = g_blockers(unit, deep=False)
            rows.append((f"{L} {step} 拍板", st + ("；前置齐（登记时重跑 kit verify）" if not blk else "；缺：" + "；".join(blk))))
        import stepgate
        if stepgate.state_path(r, L).exists() or any(stepgate.stamp_path(r, L, s).exists() for s in stepgate.STEPS):
            sg = stepgate.compute_state(n, project=r)
            chain_txt = " ".join(f"{s}:{sg['steps'][s]['status']}" for s in stepgate.STEPS)
            rows.append((f"{L} 生成当前步", f"{sg['current_step']}（{chain_txt}）"))
    if "G0" in units():
        st = approval_state("G0", units()["G0"])
        blk = [] if st == "已拍板" else g_blockers("G0")
        rows.append(("G0 美术规范", st + ("；缺：" + "；".join(blk) if blk else "")))
    pm = r / "PROJECT.md"
    for step, state in rows:
        print(f"{step:<22} {state}")
    if stale:
        print(stale)
    import coverage
    problems = coverage.coverage_issues(r) + coverage.uncovered_issues(r)
    print("问题清单")
    if problems:
        for item in problems:
            print(f"- {item}")
        print("明细看 TODO.md")
    else:
        print("无偏差；明细看 TODO.md")
    if nxt:
        print(f"\n下一步：{nxt[0]}：{nxt[1]}\n读：references/steps/{nxt[2]}.md")
    if pm.exists() and nxt and nxt[0].split()[0] not in pm.read_text(encoding="utf-8"):
        print("提醒：PROJECT.md 里没有提到当前步骤，更新它的“当前阶段”")
    return 0


# ---------------------------------------------------------------- sources

def _index():
    p = root() / "sources" / "index.json"
    return rd(p) if p.exists() else []


def sources_check() -> int:
    idx = _index()
    bad, seen = [], set()
    for s in idx:
        sid = s.get("id", "?")
        if not re.fullmatch(r"S\d{4}", sid):
            bad.append(f"{sid}: 编号格式应为 S0001")
        if sid in seen:
            bad.append(f"{sid}: 编号重复")
        seen.add(sid)
        for k in ("type", "path", "subject", "grade", "use", "date"):
            if not s.get(k):
                bad.append(f"{sid}: 缺 {k}")
        if s.get("type") and s["type"] not in SOURCE_TYPES:
            bad.append(f"{sid}: type {s['type']} 不认识")
        if s.get("grade") and s["grade"] not in SOURCE_GRADES:
            bad.append(f"{sid}: grade {s['grade']} 不认识")
        for u in s.get("use", []):
            if u not in SOURCE_USES:
                bad.append(f"{sid}: use {u} 不认识")
        if s.get("type") != "oral" and not (s.get("url") or s.get("origin")):
            bad.append(f"{sid}: 缺来源（url 或 origin）")
        if s.get("path") and not (root() / "sources" / s["path"]).exists():
            bad.append(f"{sid}: 文件 {s['path']} 不存在")
    # Check findings/*.md Sxxxx citations are valid and not marked 无关/存疑
    by_id = {s.get("id"): s for s in idx if isinstance(s, dict)}
    findings_dir = root() / "findings"
    if findings_dir.exists():
        for fmd in sorted(findings_dir.glob("*.md")):
            txt = fmd.read_text(encoding="utf-8", errors="ignore")
            for sid in sorted(set(re.findall(r"\bS\d{4}\b", txt))):
                if sid not in by_id:
                    bad.append(f"findings/{fmd.name}: 引用了不存在的资料 {sid}")
                elif by_id[sid].get("grade") in ("无关", "存疑"):
                    bad.append(f"findings/{fmd.name}: 引用了低等级资料 {sid}（{by_id[sid].get('grade')}）")
    weak = sum(1 for s in idx if s.get("grade") in ("无关", "存疑"))
    for b in bad:
        print("FAIL " + b)
    if idx and weak / len(idx) > 0.5:
        print(f"WARN 无关 + 存疑占 {weak}/{len(idx)}，超过一半：调研方式要改成先写问题再查（P2）")
    print(f"sources check: {len(idx)} 条，{len(bad)} 个问题")
    return 1 if bad else 0


def sources_find(subject=None, use=None) -> int:
    idx = [s for s in _index() if s.get("grade") != "无关"]
    if subject:
        idx = [s for s in idx if s.get("subject", "").startswith(subject)]
    if use:
        idx = [s for s in idx if use in s.get("use", [])]
    by = {}
    for s in idx:
        by.setdefault(s["subject"], []).append(s)
    for subj, ss in sorted(by.items()):
        print(f"{subj}（{len(ss)}）")
        for s in ss:
            print(f"  {s['id']} {s['grade']} {'/'.join(s.get('use', []))} {s['path']}  {s.get('note', '')[:60]}")
    f = root() / "findings"
    hits = sorted(p.relative_to(root()).as_posix() for p in f.glob("*.md") if not subject or p.stem.startswith(subject.split("/")[0]))
    if hits:
        print("结论文件：" + "、".join(hits))
    if not idx:
        print("没有匹配的资料")
    return 0


def sources_add(inbox: Path) -> int:
    """Merge candidate entries from a sub-agent inbox file into index.json with new ids."""
    idx = _index()
    nxt = max((int(s["id"][1:]) for s in idx), default=0) + 1
    cand = rd(inbox)
    for c in cand:
        c = {k: v for k, v in c.items() if k != "id"}
        c["id"] = f"S{nxt:04d}"
        c.setdefault("date", datetime.date.today().isoformat())
        idx.append(c)
        nxt += 1
    wr(root() / "sources" / "index.json", idx)
    print(f"合并 {len(cand)} 条，编号到 S{nxt - 1:04d}；下一步 kit sources check，然后删掉 {inbox.name}")
    return sources_check()


# ---------------------------------------------------------------- campaign

def check_campaign() -> int:
    p = root() / "design" / "plan" / "campaign.json"
    if not p.exists():
        raise KitError("没有 design/plan/campaign.json")
    c = rd(p)
    bad = []
    for k in ("title", "realism", "levels", "minutes_per_level", "pitch", "non_goals"):
        if c.get(k) in (None, "", []):
            bad.append(f"缺 {k}")
    if c.get("realism") not in REALISM:
        bad.append(f"realism 应为 {' / '.join(REALISM)}")
    m = c.get("minutes_per_level")
    if not (isinstance(m, list) and len(m) == 2 and m[0] <= m[1]):
        bad.append("minutes_per_level 应为 [下限, 上限]")
    if not isinstance(c.get("levels"), int) or c["levels"] < 1:
        bad.append("levels 应为正整数")
    curve = c.get("curve")
    if not isinstance(curve, list) or not curve:
        bad.append("缺 curve（体验曲线：每关 level、tension 1–5、line 一句话体验）")
    else:
        for x in curve:
            if not (isinstance(x.get("tension"), int) and 1 <= x["tension"] <= 5 and x.get("line")):
                bad.append(f"curve 第 {x.get('level')} 关要写 tension（1–5）和 line")
        if isinstance(c.get("levels"), int) and len(curve) != c["levels"]:
            bad.append(f"curve 有 {len(curve)} 关，和 levels={c['levels']} 对不上")
        if not c.get("curve_why"):
            bad.append("缺 curve_why（为什么这样起伏）")
    if c.get("realism") in ("replica", "inspired") and not c.get("geo", {}).get("bbox"):
        bad.append("真实地点要写 geo.bbox（P2 采地理数据用）")
    dec_p = root() / "standards" / "decisions.json"
    if dec_p.exists():
        sb = next((i.get("value") for i in rd(dec_p).get("items", []) if i.get("id") == "supply_base"), None)
        if not isinstance(sb, dict) or not isinstance(sb.get("before_event"), list) or not (
            isinstance(sb.get("safe_room"), list) or isinstance(sb.get("start_room"), list)
        ):
            bad.append("缺基础补给标准 supply_base（standards/decisions.json：safe_room 和 before_event 列表）")
    for b in bad:
        print("FAIL " + b)
    print(f"campaign check: {len(bad)} 个问题")
    if not bad:
        out = goals_page(c)
        print(f"P1 概要页：{out.relative_to(root()).as_posix()}")
    return 1 if bad else 0


def goals_page(c: dict) -> Path:
    """One-page P1 overview for the user: the tension curve plus one line per level."""
    import html
    e = html.escape
    curve = sorted(c["curve"], key=lambda x: x["level"])
    W, H, pad = 760, 260, 50
    n = len(curve)
    xs = [pad + (W - 2 * pad) * (i / max(n - 1, 1)) for i in range(n)]
    ys = [H - pad - (x["tension"] - 1) / 4 * (H - 2 * pad) for x in curve]
    grid = "".join(f'<path d="M{pad},{H - pad - (t - 1) / 4 * (H - 2 * pad):.1f} H{W - pad}" stroke="#e3e6ea"/>'
                   f'<text x="{pad - 10}" y="{H - pad - (t - 1) / 4 * (H - 2 * pad) + 4:.1f}" font-size="12" text-anchor="end" fill="#59636e">{t}</text>'
                   for t in range(1, 6))
    line = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    pts = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6" fill="#e5484d"/>'
                  f'<text x="{x:.1f}" y="{H - pad + 22}" font-size="13" text-anchor="middle" fill="#1f2328">第{v["level"]}关</text>'
                  for x, y, v in zip(xs, ys, curve))
    svg = (f'<svg viewBox="0 0 {W} {H}" width="100%">{grid}<path d="{line}" fill="none" stroke="#e5484d" stroke-width="3"/>{pts}'
           f'<text x="{pad - 36}" y="{pad - 18}" font-size="12" fill="#59636e">紧张程度</text></svg>')
    rows = "".join(f'<tr><td>第{v["level"]}关</td><td>{v["tension"]}</td><td>{e(v["line"])}</td></tr>' for v in curve)
    real = {"replica": "复刻", "inspired": "借景", "fictional": "虚构"}.get(c.get("realism"), c.get("realism"))
    m = c["minutes_per_level"]
    doc = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>{e(c["title"])} · 目标与规模</title>
<style>body{{margin:0;background:#f6f8fa;font:14px/1.6 'Microsoft YaHei','PingFang SC',sans-serif;color:#1f2328}}
main{{max-width:860px;margin:0 auto;padding:24px}}h1{{font-size:22px;margin:0 0 4px}}h2{{font-size:16px;margin:22px 0 8px}}
.card{{background:#fff;border:1px solid #d0d7de;border-radius:6px;padding:14px 18px}}.sub{{color:#59636e}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #eaeef2;padding:6px 8px;text-align:left;vertical-align:top}}th{{color:#59636e}}
dl{{display:grid;grid-template-columns:7em 1fr;gap:4px 12px;margin:0}}dt{{color:#59636e}}dd{{margin:0}}</style></head><body><main>
<h1>{e(c["title"])}</h1><div class="sub">{e(c.get("subtitle", ""))}</div>
<h2>目标与规模</h2><div class="card"><dl><dt>卖点</dt><dd>{e(c["pitch"])}</dd><dt>真实度</dt><dd>{e(real)}</dd>
<dt>关数</dt><dd>{c["levels"]} 关</dd><dt>每关时长</dt><dd>{m[0]}–{m[1]} 分钟</dd>
<dt>不做的</dt><dd>{"；".join(e(x) for x in c["non_goals"])}</dd></dl></div>
<h2>体验曲线</h2><div class="card">{svg}<p class="sub">{e(c.get("curve_why", ""))}</p></div>
<h2>每关一句话</h2><div class="card"><table><tr><th>关</th><th>紧张程度</th><th>体验</th></tr>{rows}</table></div>
</main></body></html>"""
    out = root() / "design" / "plan" / "views" / "overview-goals.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, encoding="utf-8")
    return out

