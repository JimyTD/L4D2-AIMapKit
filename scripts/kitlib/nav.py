"""kit nav: stage loose .bsp/.nav for in-game nav_generate/nav_edit, collect .nav back, and clean loose files.

Loose files in <game_dir>/left4dead2/maps/ always override addons/*.vpk in L4D2. Leaving a .bsp or .nav
in maps/ after nav editing will silently shadow subsequent VPK releases. This module manages the lifecycle:
  kit nav stage <level>   copy build/L<nn>/<map>.bsp (or extract from VPK) + existing nav/<map>.nav into maps/
  kit nav collect <level> copy maps/<map>.nav back to nav/<map>.nav and remove loose .bsp/.nav from maps/
  kit nav clean           remove leftover loose .bsp/.nav for project maps (refuses if maps/*.nav is newer)
"""

from __future__ import annotations

import re
import os
import uuid
import json
from pathlib import Path

from project import KitError, campaign, game_dir, rd, root
from closure import archive_layer, digest, path_key


def _game_dir(arg_dir: str | None) -> Path:
    if arg_dir:
        g = Path(arg_dir).resolve()
    else:
        g = game_dir()
    if not g or not g.exists():
        raise KitError("找不到游戏目录：请在 kit.local.json 配置 game_dir，或传 --game-dir <目录>")
    return g


def _addons_dir(g: Path, arg_addons: str | None) -> Path:
    return Path(arg_addons).resolve() if arg_addons else (g / "left4dead2" / "addons")


def _level_bsp(n: int) -> Path | None:
    bd = root() / "build" / f"L{n:02d}"
    if not bd.exists():
        return None
    cands = sorted(bd.glob("*.bsp"))
    named = [p for p in cands if re.search(rf"c\d+m{n}$", p.stem, re.I)]
    cands = named or cands
    return cands[0] if len(cands) == 1 else None


def _vpk_candidates(addons_dir: Path, vpk_arg: str | None) -> list[Path]:
    if vpk_arg:
        p = Path(vpk_arg).resolve()
        if not p.exists():
            raise KitError(f"找不到指定的 VPK 文件：{p}")
        return [p]
    if not addons_dir.exists():
        return []
    out: list[Path] = []
    rel_p = root() / "release" / "release.json"
    if rel_p.exists():
        try:
            name = rd(rel_p).get("name")
            if name and (addons_dir / f"{name}.vpk").exists():
                out.append(addons_dir / f"{name}.vpk")
        except (OSError, ValueError):
            pass
    for p in sorted(addons_dir.glob("*.vpk")):
        if p not in out:
            out.append(p)
    return out


def _map_from_vpk(vpk_path: Path, n: int) -> str | None:
    from srctools.vpk import VPK
    try:
        vpk = VPK(vpk_path)
    except Exception:
        return None
    # 1) Prefer missions/*.txt coop block "<n>" { "Map" "<name>" }
    for f in vpk:
        fn = f.filename.replace("\\", "/").lower()
        if fn.startswith("missions/") and fn.endswith(".txt"):
            try:
                txt = f.read().decode("utf-8", errors="ignore")
            except Exception:
                continue
            m = re.search(rf'"{n}"\s*\{{[^}}]*?"Map"\s+"([^"]+)"', txt, re.S | re.I)
            if m:
                return m.group(1).strip()
    # 2) Fallback: maps/*c<x>m<n>.bsp
    bsps = []
    for f in vpk:
        fn = f.filename.replace("\\", "/")
        m = re.match(rf"^maps/([^/]*c\d+m{n})\.bsp$", fn, re.I)
        if m:
            bsps.append(m.group(1))
    if len(bsps) == 1:
        return bsps[0]
    return None


def _resolve_map_name(n: int, vpk_arg: str | None = None, addons_dir: Path | None = None) -> str:
    if vpk_arg:
        p = Path(vpk_arg).resolve()
        mp = _map_from_vpk(p, n) if p.exists() else None
        if not mp:
            raise KitError(f"指定 VPK 中找不到第 {n} 关，不使用本地旧 build：{p}")
        _safe_map(mp)
        return mp
    # 1. Local build/L<nn>/<map>.bsp
    bsp = _level_bsp(n)
    if bsp:
        return bsp.stem

    # 2. release/release.json
    rel_p = root() / "release" / "release.json"
    if rel_p.exists():
        try:
            hist = rd(rel_p).get("history") or []
            for h in reversed(hist):
                for lv in h.get("levels") or []:
                    if lv.get("level") == n and lv.get("map"):
                        return str(lv["map"])
        except (OSError, ValueError):
            pass

    # 3. VPK (--vpk or addons/*.vpk)
    if vpk_arg or addons_dir:
        for vp in _vpk_candidates(addons_dir or Path(), vpk_arg):
            mp = _map_from_vpk(vp, n)
            if mp:
                return mp

    # 4. design/plan/levels/L<n>.json + campaign.json
    lv_p = root() / "design" / "plan" / "levels" / f"L{n}.json"
    if lv_p.exists():
        try:
            d = rd(lv_p)
            if d.get("map"):
                return str(d["map"])
        except (OSError, ValueError):
            pass
    camp = campaign()
    prefix = camp.get("map_prefix") or camp.get("prefix") or camp.get("short_name")
    if prefix:
        clean_prefix = re.sub(r"[^a-z0-9_]", "", str(prefix).lower())
        if clean_prefix:
            return f"{clean_prefix}_c1m{n}"

    # 5. nav/*c*m<n>.nav
    nav_dir = root() / "nav"
    if nav_dir.exists():
        cands = sorted(p.stem for p in nav_dir.glob("*.nav") if re.search(rf"c\d+m{n}$", p.stem, re.I))
        if len(cands) == 1:
            return cands[0]

    raise KitError(
        f"确定不了第 {n} 关的地图名：build/L{n:02d}/ 下没有 .bsp，"
        "release/release.json 或 VPK 里也找不到对应关卡（可传 --vpk <文件> 或 --addons <目录>）"
    )


def _safe_map(value):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise KitError(f"地图名不是安全文件名：{value}")


def _hash_file(p):
    try:
        return digest(p.read_bytes()) if p.is_file() else None
    except OSError as exc:
        raise KitError(f"文件指纹读取失败，保留现场：{p}：{exc}") from exc


def _atomic_bytes(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    candidate = p.with_name(p.name + ".kit-" + uuid.uuid4().hex + ".tmp")
    try:
        candidate.write_bytes(data)
        os.replace(candidate, p)
    finally:
        if candidate.exists():
            candidate.unlink()


def _project_manifest(n):
    return root() / "work" / f"L{n:02d}" / "nav-stage.json"


def _binding(maps_dir, mp):
    return maps_dir / ".kit-nav" / (mp.lower() + ".json")


def _persist(manifest):
    data = json.dumps(manifest, ensure_ascii=False, indent=2).encode()
    try:
        _atomic_bytes(Path(manifest["project_manifest"]), data)
        _atomic_bytes(Path(manifest["binding"]), data)
    except OSError as exc:
        raise KitError(f"NAV 任务凭据持久化失败，保留现场：{exc}") from exc


def _load(n, maps_dir):
    p = _project_manifest(n)
    if not p.exists():
        raise KitError("缺 stage 任务绑定，拒绝收回/清理；先核实现场再 kit nav stage，未删除文件")
    m = rd(p)
    if m.get("project") != str(root().resolve()) or m.get("level") != n or m.get("game_maps") != str(maps_dir.resolve()):
        raise KitError("NAV stage 项目/关/实际游戏目录绑定不符，保留现场")
    _safe_map(m["map"])
    binding = _binding(maps_dir, m["map"])
    if m.get("binding") != str(binding.resolve()) or m.get("project_manifest") != str(p.resolve()):
        raise KitError("NAV stage 清单路径绑定不符")
    if m["state"] == "cleaned" and not binding.exists():
        return m
    if not binding.exists():
        raise KitError("缺游戏目录任务绑定，拒绝自动接管散装文件")
    other = rd(binding)
    if any(other.get(k) != m.get(k) for k in ("project", "level", "map", "session", "game_maps", "bsp_sha256")):
        raise KitError("同名地图由其他任务占用或绑定来源已改变，保留现场")
    if Path(m["target"]).resolve() != (root() / "nav" / f"{m['map']}.nav").resolve():
        raise KitError("stage 回收目标不在原始项目 nav/ 中")
    return m


def stage(n, game_dir_arg=None, addons_arg=None, vpk_arg=None, nav_source=None):
    from srctools.vpk import VPK
    g = _game_dir(game_dir_arg)
    maps_dir = (g / "left4dead2" / "maps").resolve()
    addons = _addons_dir(g, addons_arg)
    mp = _resolve_map_name(n, vpk_arg, addons)
    _safe_map(mp)
    local_bsp = _level_bsp(n)
    source_vpk, vpk_nav = None, None
    if vpk_arg or not local_bsp:
        candidates = []
        for vp in _vpk_candidates(addons, vpk_arg):
            try:
                vpk = VPK(vp)
                files = {path_key(f.filename): f for f in vpk}
                bsp = files.get(f"maps/{mp.lower()}.bsp")
                if bsp:
                    candidates.append((vp, bsp.read(), files.get(f"maps/{mp.lower()}.nav")))
            except Exception as exc:
                if vpk_arg:
                    raise KitError(f"指定 VPK 无法读取：{exc}") from exc
        if len(candidates) != 1:
            raise KitError("BSP 包来源缺失或有多个候选，必须用 --vpk 明确选择，不回退旧 build")
        source_vpk, bsp_data, nf = candidates[0]
        vpk_nav = nf.read() if nf else None
        identity = archive_layer(source_vpk, "nav-source").identity
        bsp_source = {"kind": "VPK", "path": str(source_vpk.resolve()), "sha256": identity["sha256"], "parts": identity["parts"]}
    else:
        bsp_data = local_bsp.read_bytes()
        bsp_source = {"kind": "build", "path": str(local_bsp.resolve()), "sha256": digest(bsp_data)}
    target = (root() / "nav" / f"{mp}.nav").resolve()
    candidates = {}
    if target.exists():
        candidates["repo"] = target.read_bytes()
    if vpk_nav is not None:
        candidates["vpk"] = vpk_nav
    if nav_source is None:
        if len(candidates) > 1:
            raise KitError("NAV 有仓库/包多个候选，请用 --nav-source repo|vpk|none 明确选择")
        nav_source = next(iter(candidates), "none")
    if nav_source != "none" and nav_source not in candidates:
        raise KitError(f"所选 NAV 来源不存在：{nav_source}")
    nav_data = candidates.get(nav_source)
    manifest_path = _project_manifest(n).resolve()
    if manifest_path.exists() and rd(manifest_path).get("state") != "cleaned":
        raise KitError("本关已有未结束 stage；先 collect/clean，不覆盖其来源和回收目标")
    binding = _binding(maps_dir, mp).resolve()
    if binding.exists() or any((maps_dir / f"{mp}{ext}").exists() for ext in (".bsp", ".nav")):
        raise KitError("同名 BSP/NAV 有绑定任务或无绑定残留，拒绝自动接管；保留文件")
    m = {"schema": "kit.nav-stage/1", "project": str(root().resolve()), "level": n, "map": mp,
         "session": uuid.uuid4().hex, "game_maps": str(maps_dir), "binding": str(binding),
         "project_manifest": str(manifest_path), "bsp_source": bsp_source, "bsp_sha256": digest(bsp_data),
         "nav_source": {"kind": {"repo": "仓库NAV", "vpk": "VPK NAV", "none": "无输入NAV"}[nav_source],
                        "path": str(target) if nav_source == "repo" else str(source_vpk) if nav_source == "vpk" else None,
                        "sha256": digest(nav_data) if nav_data is not None else None},
         "target": str(target), "target_initial_exists": target.exists(), "target_initial_sha256": _hash_file(target),
         "state": "staging", "cleanup": {"bsp": "pending", "nav": "pending"}}
    binding.parent.mkdir(parents=True, exist_ok=True)
    try:
        # Exclusive claim protects another project's task in the same game directory.
        with binding.open("x", encoding="utf-8") as f:
            json.dump(m, f, ensure_ascii=False)
        _persist(m)
        # Recheck loose files after claiming; do not overwrite unbound concurrent work.
        if any((maps_dir / f"{mp}{ext}").exists() for ext in (".bsp", ".nav")):
            raise KitError("stage 占用后出现同名散装文件，保留现场并拒绝写入")
        _atomic_bytes(maps_dir / f"{mp}.bsp", bsp_data)
        if nav_data is not None:
            _atomic_bytes(maps_dir / f"{mp}.nav", nav_data)
        m["state"] = "staged"
        _persist(m)
    except OSError as exc:
        raise KitError(f"stage 写入失败，保留任务清单与现场：{exc}") from exc
    print(f"kit nav stage：L{n:02d} {mp} 已放入 {maps_dir}；session {m['session']}")
    print(f"  BSP：{bsp_source['kind']} {bsp_source['path']}；NAV：{m['nav_source']['kind']}")
    print(f"  任务清单：{manifest_path}；绑定目标：{target}")
    cfg = _copy_views_cfg(n, mp, g)
    if cfg:
        print(f"  视点脚本：{cfg}")
    print(f"  人工下一步：按 HUMAN.md/RELEASE-GUIDE.md 在游戏内打开 {mp}，检查/生成/修补、保存 NAV；退出游戏后 kit nav collect {n}")
    print("  流转不证明 NAV 格式、连接或 AI 行为通过；未收回前散装文件会遮蔽 VPK。")
    return 0


def _cleanup(m):
    maps_dir = Path(m["game_maps"])
    if m.get("state") not in ("collected", "cleanup_pending", "cleaned") or not m.get("output_sha256"):
        raise KitError("新 NAV 尚未成功收回，拒绝 clean；请先 kit nav collect，保留文件")
    if _hash_file(Path(m["target"])) != m["output_sha256"]:
        raise KitError("已收回目标内容改变，旧清理凭据不能删除现场")
    expected = {"bsp": m["bsp_sha256"], "nav": m["output_sha256"]}
    # Preflight all remaining files; after a partial failure BSP may already be gone.
    for ext, sha in expected.items():
        p = maps_dir / f"{m['map']}.{ext}"
        if p.exists() and _hash_file(p) != sha:
            raise KitError(f"待清理 {ext.upper()} 内容又变，保留并重新 collect/分析")
    errors = []
    for ext, sha in expected.items():
        p = maps_dir / f"{m['map']}.{ext}"
        try:
            if p.exists():
                if _hash_file(p) != sha:
                    raise KitError("文件在清理前改变，拒绝删除")
                p.unlink()
            m["cleanup"][ext] = "removed"
        except (OSError, KitError) as exc:
            m["cleanup"][ext] = "error: " + str(exc)
            errors.append(str(exc))
        m["state"] = "cleanup_pending"
        _persist(m)
    if errors:
        raise KitError("已收回、清理待完成；凭本次输出 hash 重试 kit nav clean：" + "；".join(errors))
    m["state"] = "cleaned"
    _persist(m)
    try:
        Path(m["binding"]).unlink()
    except OSError as exc:
        raise KitError(f"散装已清理，绑定清理待重试 kit nav clean：{exc}") from exc
    print("kit nav：收回凭据有效，本次散装 BSP/NAV 清理成功（不表示 NAV 验收通过）")


def collect(n, game_dir_arg=None, keep_loose=False):
    g = _game_dir(game_dir_arg)
    maps_dir = (g / "left4dead2" / "maps").resolve()
    m = _load(n, maps_dir)
    if m["state"] in ("cleanup_pending", "cleaned"):
        if m["state"] == "cleaned":
            if Path(m["binding"]).exists():
                _cleanup(m)
            print("kit nav collect：本次收回/清理已完成，未接管新文件")
            return 0
        _cleanup(m)
        return 0
    if m["state"] not in ("staged", "collected"):
        raise KitError("stage 未完整写入，拒绝 collect，保留现场")
    bsp = maps_dir / f"{m['map']}.bsp"
    nav = maps_dir / f"{m['map']}.nav"
    if _hash_file(bsp) != m["bsp_sha256"]:
        raise KitError("散装地图身份/BSP 内容与本次 stage 不符，保留现场")
    if not nav.exists() or not nav.stat().st_size:
        raise KitError("缺本次保存的非空 NAV，未删除任何文件")
    target = Path(m["target"])
    expected_target = m.get("output_sha256") if m["state"] == "collected" else m["target_initial_sha256"]
    if _hash_file(target) != expected_target:
        raise KitError("回收目标被他人更新或删除，拒绝覆盖，保留现场")
    data = nav.read_bytes()
    try:
        _atomic_bytes(target, data)
        if _hash_file(target) != digest(data):
            raise KitError("回收写入内容未确认，保留现场")
        m.update(state="collected", output_sha256=digest(data))
        _persist(m)
    except OSError as exc:
        raise KitError(f"回收写入失败，未清理散装文件：{exc}") from exc
    print(f"kit nav collect：收回成功 {target}；输入 {m['nav_source']['sha256']}；输出 {m['output_sha256']}")
    if not keep_loose:
        _cleanup(m)
    else:
        print("  --keep-loose：已收回，清理待执行 kit nav clean；散装仍遮蔽 VPK")
    return 0


def clean(game_dir_arg=None):
    g = _game_dir(game_dir_arg)
    maps_dir = (g / "left4dead2" / "maps").resolve()
    own = []
    for p in sorted((maps_dir / ".kit-nav").glob("*.json")):
        m = rd(p)
        if m.get("project") == str(root().resolve()):
            own.append(_load(m["level"], maps_dir))
    bound = {m["map"].lower() for m in own}
    for mp in _all_project_maps():
        _safe_map(mp)
        if mp.lower() not in bound and not _binding(maps_dir, mp).exists() and any((maps_dir / f"{mp}{ext}").exists() for ext in (".bsp", ".nav")):
            raise KitError("无 stage 绑定的旧散装文件，拒绝误删；collect 也须有本次绑定，先人工核实来源")
    for m in own:
        _cleanup(m)
    if not own:
        print("kit nav clean：没有本项目待清理的绑定任务；未清理其他项目文件")
    return 0


def _extract_bsp_from_vpk(map_name: str, addons_dir: Path, vpk_arg: str | None, dest: Path) -> Path | None:
    from srctools.vpk import VPK
    target = f"maps/{map_name}.bsp".lower()
    for vp in _vpk_candidates(addons_dir, vpk_arg):
        try:
            vpk = VPK(vp)
        except Exception:
            continue
        for f in vpk:
            if f.filename.replace("\\", "/").lower() == target:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(f.read())
                return vp
    return None


def _copy_views_cfg(n: int, map_name: str, g: Path) -> Path | None:
    bd = root() / "build" / f"L{n:02d}"
    cands = [
        bd / "views" / f"{map_name}_views.cfg",
        bd / f"{map_name}_views.cfg",
    ]
    src = next((p for p in cands if p.exists()), None)
    if not src and (bd / "views").exists():
        cfgs = sorted((bd / "views").glob("*.cfg"))
        if len(cfgs) == 1:
            src = cfgs[0]
    if not src:
        return None
    data = src.read_bytes()
    non_ascii = next((i for i, byte in enumerate(data) if byte > 127), None)
    if non_ascii is not None:
        raise KitError(
            f"游戏 cfg 必须纯 ASCII，拒绝复制：{src}；"
            f"首个非 ASCII 字节偏移 {non_ascii}（从 0 开始），值 0x{data[non_ascii]:02X}"
        )
    cfg_dir = g / "left4dead2" / "cfg"
    dst = cfg_dir / src.name
    _atomic_bytes(dst, data)
    return dst



def _all_project_maps() -> dict[str, int | None]:
    """Return {map_name: level_num_or_None} for all known maps of this project."""
    found: dict[str, int | None] = {}

    build_dir = root() / "build"
    if build_dir.exists():
        for ld in sorted(build_dir.glob("L*")):
            m = re.match(r"^L(\d+)$", ld.name)
            lv = int(m.group(1)) if m else None
            for p in sorted(ld.glob("*.bsp")):
                found.setdefault(p.stem, lv)

    rel_p = root() / "release" / "release.json"
    if rel_p.exists():
        try:
            for h in rd(rel_p).get("history") or []:
                for item in h.get("levels") or []:
                    if item.get("map"):
                        found.setdefault(str(item["map"]), item.get("level"))
        except (OSError, ValueError):
            pass

    nav_dir = root() / "nav"
    if nav_dir.exists():
        for p in sorted(nav_dir.glob("*.nav")):
            m = re.search(r"c\d+m(\d+)$", p.stem, re.I)
            found.setdefault(p.stem, int(m.group(1)) if m else None)

    levels_dir = root() / "design" / "plan" / "levels"
    if levels_dir.exists():
        for p in sorted(levels_dir.glob("L*.json")):
            m = re.match(r"^L(\d+)$", p.stem)
            lv = int(m.group(1)) if m else None
            try:
                d = rd(p)
                if d.get("map"):
                    found.setdefault(str(d["map"]), lv)
            except (OSError, ValueError):
                pass

    return found
