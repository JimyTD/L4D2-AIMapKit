"""Interior blind review (G6 item 9, check R4): Kit picks the camera, the session renders, the answers come back
raw, Kit judges.

    kit blind plan <level> --shots shots.json --round <name>
        checks every shot against the pose Kit computes from the design, re-encodes the pictures under random
        names, crops the design's reference photos, and writes work/L<nn>/blind/<round>/handed/ (task.json + img/,
        the only thing the sub-agent gets) and plan.json (seed, poses, picture fingerprints; no room names).
    kit blind collect <level> --round <name>
        reads handed/answers.json, recomputes which group was which room from the seed and the design, judges,
        and writes work/L<nn>/interior-review.json.

Nothing a session writes is taken as a conclusion: `kit verify` (R4) recomputes the whole judgement from
plan.json, answers.json and the design every time, and the record only says which round and which picture
(`visual_sha`) it was. A round stays valid while the map's visual_sha and the design's review projection stay
the same: a full compile of the VMF that passed the quick one does not need a new review.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import secrets
import shutil
from pathlib import Path

import numpy as np
import blind_feature

from project import KitError, rd, rel, root, wr

U = 1 / 0.0254
EYE_U = 64.0
POS_TOL_U = 1.0
ANG_TOL_DEG = 1.0
HEDGE = ("像", "差不多", "类似", "大概", "可能", "似乎", "好像", "风格接近", "看起来")
SUPER = (
    "房间", "空间", "室内", "场所", "建筑", "地方", "屋子", "区域", "地点", "房子", "大楼",
    "大厅", "室内大厅", "通道", "过道", "室内通道", "室内过道",
)
ACCEPT_SUFFIXES = (
    "大厅", "走廊", "通道", "过道", "前厅", "展厅", "门厅", "入口", "出口",
    "间", "室", "厅", "区", "廊", "馆", "房", "店", "库", "场", "站", "台",
)
ACCEPT_NEG_RE = re.compile(r"(?:不是|并非|不像|非|没有|无|没|不)")
BASIS = ("see", "read", "guess")
RESULTS = ("same", "diff", "unsure")
PHOTO_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
LEGACY_PLAN = "kit.blind-plan/2"
SCHEMA_PLAN = "kit.blind-plan/3"
SCHEMA_RECORD = "kit.interior-review/2"
STOP_ROUNDS = 3  # a room that failed on this many different pictures stops retrying and goes to G9

PROMPT = """每组是一个房间：`image` 那张是游戏画面；`questions` 里每项另有 `photo` 一张，是实景照片里框出的一块。
按给出的顺序逐组做，不要跳组，不要猜组与组之间的关系。

第一问（只看 `image`）：这是什么房间、平时做什么用？一句普通话，不超过 20 字，写进 identified_as。
  再写 basis：see（靠形状、布局、家具、材料、比例看出来）/ read（唯一依据是画面上可读的字）/ guess（没有可靠依据）。
  不许写“看起来像”“可能是”。
第二问（`questions` 里每一项）：`image` 和这一项的 `photo` 在题目问的那一项上一样吗？三选一写进 result：
  same / diff（note 里写差在哪，不超过 15 字）/ unsure（看不出、没有、被挡）。
  不许用“像”“差不多”“风格接近”作答。判断不了就是 unsure。
不要读图里的文字回答第二问。不要根据文件名、编号、顺序推断任何东西。
判读尺度（Source/L4D2 游戏风格与防放水双边红线）：
- 按 Source/L4D2 游戏低模与平光渲染的主体结构、核心功能件、色族与宏观排布判读；不要因照片里有活人/行人、动态光照投影、实时反光倒影，或毫米/厘米级五金冲孔细纹而苛判 diff。
- 防放水红线：若游戏画面空荡、缺失核心功能件或地标、模型退化为粗糙几何方块/乐高块、材质明显错配（黑顶/发花/错色族）、或宏观排布与数量明显不符，一律必须判 diff 或 unsure，绝不放过。

交回 answers.json：
{"round": "<task.json 里的 round>", "groups": [
  {"group": "g01", "identified_as": "…", "basis": "see|read|guess",
   "items": [{"id": "<questions[].id>", "result": "same|diff|unsure", "note": "…"}]}]}"""


def _sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _sha_json(v) -> str:
    return hashlib.sha256(json.dumps(v, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _normalise(deg) -> float:
    return (float(deg) + 180.0) % 360.0 - 180.0


def _norm(s) -> str:
    return re.sub(r"[\s，。、！？,.!?“”\"']+", "", str(s or "")).lower()


def _negated_hit(said: str, token: str) -> bool:
    """True if `token` appears in `said` ONLY immediately preceded by a negation word."""
    found = False
    for m in re.finditer(re.escape(token), said):
        found = True
        prefix = said[max(0, m.start() - 3):m.start()]
        if not re.search(r"(?:不是|并非|不像|没有|非|无|没|不)$", prefix):
            return False
    return found


def _accept_matches(said: str, accept_raw: list[str]) -> bool:
    """Deterministic accept matcher supporting:
    1) exact normalized substring (excluding immediate negation);
    2) unordered '+' morpheme co-occurrence (e.g. '闸机+大厅', >=2 tokens, >=1 non-superclass specific token);
    3) >=3-char compound words ending in a space suffix allowing <=6 non-negated intervening characters
       (e.g. '值班室' matches '值班登记室', while '办公大厅' still fails '值班室')."""
    if not said:
        return False
    super_norm = {_norm(s) for s in SUPER}
    for raw in accept_raw:
        if not isinstance(raw, str) or not raw.strip():
            continue
        if "+" in raw:
            toks = [_norm(t) for t in raw.split("+") if _norm(t)]
            if len(toks) >= 2 and any(len(t) >= 2 and t not in super_norm for t in toks):
                if all((t in said and not _negated_hit(said, t)) for t in toks):
                    return True
            continue
        w = _norm(raw)
        if not w:
            continue
        if w in said and not _negated_hit(said, w):
            return True
        if len(w) >= 3:
            for suf in ACCEPT_SUFFIXES:
                if w.endswith(suf) and len(w) > len(suf):
                    stem = w[:-len(suf)]
                    if len(stem) >= 2 and stem not in super_norm:
                        for m in re.finditer(rf"{re.escape(stem)}(.{{0,6}}){re.escape(suf)}", said):
                            prefix = said[max(0, m.start() - 3):m.start()]
                            mid = m.group(1)
                            if not re.search(r"(?:不是|并非|不像|没有|非|无|没|不)$", prefix) and not ACCEPT_NEG_RE.search(mid):
                                return True
                    break
    return False


# ---------------------------------------------------------------- what is reviewed

def interiors(design) -> dict:
    """{target key: (interior entry, structure id)}. A stair seen on several floors is reviewed once, on its lowest
    floor. A standable floor with a void above it is still reviewed."""
    keys = {}
    for key, poly, z0, z1, sid, lv, sp in design.spaces():
        if sp.get("kind") == "void" or sp.get("visible_only"):
            continue
        keys.setdefault((sid, lv, sp.get("id")), key)
    out = {}
    for sid, st in design.structs.items():
        for e in st["data"].get("interiors") or []:
            sp = e.get("space")
            if not (isinstance(sp, list) and len(sp) == 2):
                continue
            if sp[0] == "core":
                cands = sorted((lv, k) for (s, lv, i), k in keys.items() if s == sid and i == sp[1])
                if cands:
                    out[cands[0][1]] = (e, sid)
            elif (sid, sp[0], sp[1]) in keys:
                out[keys[(sid, sp[0], sp[1])]] = (e, sid)
    return out


def targets(design) -> list:
    """Every space that must have a review: each standable built space, stairs once."""
    seen, out = set(), []
    for key, poly, z0, z1, sid, lv, sp in sorted(design.spaces(), key=lambda s: (s[4], str(s[5]), s[0])):
        if sp.get("kind") == "void" or sp.get("visible_only"):
            continue
        ident = (sid, sp.get("id")) if sp.get("core") else (sid, lv, sp.get("id"))
        if ident in seen:
            continue
        seen.add(ident)
        out.append(key)
    return out


def review_projection(design) -> dict:
    """{key: what the reviewer is asked about this room}: accept words and the items. A changed item makes the
    round stale exactly as a changed picture does."""
    ints = interiors(design)
    out = {}
    for key in targets(design):
        e = (ints.get(key) or ({}, None))[0]
        out[key] = {"accept": e.get("accept") or [], "items": [
            {**{k: it.get(k) for k in ("id", "ask", "type", "photo", "expect", "tolerance")},
             **({"feature_target": it["feature_target"]} if "feature_target" in it else {})}
            for it in e.get("items") or [] if isinstance(it, dict)]}
    return out


# ---------------------------------------------------------------- poses from the design

def poses(design) -> dict:
    """{key: pose}: one entry camera per reviewed space, computed from the design, so a shots.json that does not
    match is a moved camera, not a new round.

    1 m inside a door of the space (a door to a route space first), eye height 64 u, looking at the space's
    representative point, level, fov 90. A space with no door: its representative point, looking along the long
    side of its bounding rectangle."""
    from shapely.geometry import Point
    route = {}
    for sid, st in design.structs.items():
        path = (st["data"].get("route") or {}).get("path") or []
        route[sid] = {p[1] for p in path if isinstance(p, list) and len(p) == 2}
    out = {}
    spaces = {s[0]: s for s in design.spaces()}
    for key in targets(design):
        _, poly, z0, z1, sid, lv, sp = spaces[key]
        st = design.structs[sid]
        c = poly.representative_point()
        cx, cy = c.x, c.y
        best = None
        for fl in st["data"].get("floors", []):
            if fl.get("level") != lv:
                continue
            for dr in fl.get("doors", []):
                btw = dr.get("between") or []
                if sp.get("id") not in btw or not dr.get("segment_m"):
                    continue
                other = next((b for b in btw if b != sp.get("id")), None)
                rank = 0 if other in route.get(sid, set()) or other == "outside" else 1
                a = np.array(design.s_xy(st, *dr["segment_m"][0]))
                b = np.array(design.s_xy(st, *dr["segment_m"][-1]))
                m = (a + b) / 2
                n = np.array([-(b - a)[1], (b - a)[0]])
                ln = float(np.linalg.norm(n))
                if ln < 1e-6:
                    continue
                n /= ln
                if n @ (np.array([cx, cy]) - m) < 0:
                    n = -n
                # KIT-U35: adaptive entry depth so shallow rooms (depth < 2 m) never overshoot representative_point
                # and flip the camera 180° back toward the doorway.
                d_c = float(n @ (np.array([cx, cy]) - m))
                step = min(U, max(0.25 * U, 0.35 * d_c)) if d_c > 1e-3 else 0.25 * U
                if d_c > 1e-3 and step >= d_c - 1.0:
                    step = max(0.1 * U, 0.35 * d_c)
                pt_cam = m + n * step
                if not poly.contains(Point(float(pt_cam[0]), float(pt_cam[1]))):
                    found = None
                    for frac in (0.75, 0.5, 0.35, 0.25, 0.15):
                        cp = m + n * (step * frac)
                        if poly.contains(Point(float(cp[0]), float(cp[1]))):
                            found = cp
                            break
                    if found is None:
                        vec_mc = np.array([cx, cy]) - m
                        for frac in (0.35, 0.25, 0.5, 0.15):
                            cp = m + vec_mc * frac
                            if poly.contains(Point(float(cp[0]), float(cp[1]))):
                                found = cp
                                break
                    if found is not None:
                        pt_cam = found
                cand = (rank, str(dr.get("id")), pt_cam)
                if best is None or cand[:2] < best[:2]:
                    best = cand
        if best is not None:
            px, py = float(best[2][0]), float(best[2][1])
            yaw = math.degrees(math.atan2(cy - py, cx - px))
        else:
            px, py = cx, cy
            mrr = list(poly.minimum_rotated_rectangle.exterior.coords)
            e1 = np.subtract(mrr[1], mrr[0])
            e2 = np.subtract(mrr[2], mrr[1])
            e = e1 if np.linalg.norm(e1) >= np.linalg.norm(e2) else e2
            yaw = math.degrees(math.atan2(e[1], e[0]))
        out[key] = {"pos": [round(px, 2), round(py, 2), round(z0 + EYE_U, 2)], "yaw": round(_normalise(yaw), 2),
                    "pitch": 0.0, "fov": 90.0}
    return out


# ---------------------------------------------------------------- readable text in view

def _translucent(md, mat, cache):
    if mat not in cache:
        data = md.content.read(f"materials/{mat}.vmt") or b""
        cache[mat] = bool(re.search(rb'\$(translucent|alphatest)"?\s+"?1', data, re.I))
    return cache[mat]


def scene_tris(md, patterns):
    """(text triangles, occluding triangles) as Nx3x3 arrays: faces, overlays and models whose material matches
    the text patterns (decisions.json text_materials), and every other opaque, drawn face. Built once per map."""
    import fnmatch
    pats = [p.lower() for p in patterns]
    is_text = lambda m: any(fnmatch.fnmatch(m, p) for p in pats)  # noqa: E731
    text, occ, cache = [], [], {}
    for f, pts, nout, ti in md.faces():
        m = ti.mat.lower()
        tris = [(pts[0], pts[i], pts[i + 1]) for i in range(1, len(pts) - 1)]
        if is_text(m):
            text += tris
        elif not m.startswith("tools/") and not _translucent(md, m, cache):
            occ += tris
    for o in md.bsp.overlays:
        m = o.texture.mat.lower() if o.texture else ""
        if not is_text(m):
            continue
        org = np.array([o.origin.x, o.origin.y, o.origin.z])
        bu = np.array([o.basis_u.x, o.basis_u.y, o.basis_u.z])
        bv = np.array([o.basis_v.x, o.basis_v.y, o.basis_v.z])
        q = [org + p.x * bu + p.y * bv for p in (o.uv1, o.uv2, o.uv3, o.uv4)]
        text += [(q[0], q[1], q[2]), (q[0], q[2], q[3])]
    for e in md.ents:
        if e["classname"] == "infodecal" and is_text(str(e["texture"]).lower()):
            p = np.array([float(x) for x in str(e["origin"]).split()])
            for ax in range(3):  # a decal sticks to the nearest surface: a small cross stands in for it
                d = np.zeros(3)
                d[ax] = 16
                d2 = np.roll(d, 1)
                text += [(p - d - d2, p + d - d2, p + d + d2), (p - d - d2, p + d + d2, p - d + d2)]
    for vm in md.visible_models():
        mi = md.content.model(vm["src"].get("model") or "") or {}
        if any(is_text(str(m)) for m in mi.get("materials") or []):
            V, T = vm["verts"], vm["tris"]
            text += [tuple(V[t]) for t in T]
    as_arr = lambda x: np.array(x, float).reshape(-1, 3, 3)  # noqa: E731
    return as_arr(text), as_arr(occ)


def _hits(a, D, tris):
    """Nearest hit distance per ray (rows of D) against Nx3x3 triangles; inf where none."""
    if not len(tris) or not len(D):
        return np.full(len(D), np.inf)
    p0, e1, e2 = tris[:, 0], tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    out = np.full(len(D), np.inf)
    s = a - p0
    q = np.cross(s, e1)
    for i, d in enumerate(D):
        h = np.cross(d, e2)
        det = np.einsum("ij,ij->i", e1, h)
        ok = np.abs(det) > 1e-9
        inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        u = np.einsum("ij,ij->i", s, h) * inv
        v = (q @ d) * inv
        t = np.einsum("ij,ij->i", e2, q) * inv
        good = ok & (u >= 0) & (u <= 1) & (v >= 0) & (u + v <= 1) & (t > 1e-3)
        if good.any():
            out[i] = t[good].min()
    return out


def text_rays(pose, text, occ) -> int:
    """How many sample rays from this camera reach readable text before anything opaque: horizontal ±60°,
    vertical ±30°, 5° apart, over the whole sight distance. An entry camera that can read a sign is not a blind
    review: the answer would be the sign."""
    if not len(text):
        return 0
    a = np.asarray(pose["pos"], float)
    yaw, pitch = math.radians(pose["yaw"]), math.radians(pose.get("pitch", 0))
    D = []
    for dy in range(-60, 61, 5):
        for dp in range(-30, 31, 5):
            y, p = yaw + math.radians(dy), pitch + math.radians(dp)
            D.append([math.cos(p) * math.cos(y), math.cos(p) * math.sin(y), math.sin(p)])
    D = np.array(D)
    t_text = _hits(a, D, text)
    see = np.isfinite(t_text)
    if not see.any():
        return 0
    idx = np.nonzero(see)[0]
    t_occ = _hits(a, D[idx], occ)
    return int((t_occ >= t_text[idx] - 0.5).sum())


# ---------------------------------------------------------------- anonymity

# Only activate fixture vocabulary when an accept label or use_type names the corresponding use.
_USE_CLUES = (
    (("门卫", "值班"), ("值班台",)),
    (("门禁", "检票"), ("闸机", "刷卡")),
    (("剧场", "舞台", "观众席"), ("台口", "侧幕", "池座")),
    (("餐厅", "餐馆", "食堂", "就餐", "取餐"), ("出餐", "菜单", "备餐", "回收台")),
    (("后厨", "厨房"), ("炒灶", "炒锅", "炒制", "灶位", "灶台", "锅口", "排烟罩")),
    (("微波暗室",), ("吸波",)),
)
_ROOM_TYPES = ("楼梯间", "值班室", "实验室", "观众席", "储物间", "营业厅", "走廊", "门厅", "餐厅")


def _purpose_parts(label: str) -> set:
    parts = set()
    for word in re.findall(r"[\u3400-\u9fff]+|[a-z][a-z0-9]*", label):
        if len(word) < 2:
            continue
        parts.add(word)
        # Keep a named room type at the end of a compound. For productive names such as
        # 烘焙室 or 就餐区, keep the purpose before the suffix. Do not generate arbitrary n-grams.
        for ending in _ROOM_TYPES:
            if word.endswith(ending):
                prefix = word[:-len(ending)]
                if len(prefix) >= 2:
                    parts.add(prefix)
                parts.add(ending)
                word = ending
                break
        stem = re.sub(r"(?:用房|房间|室|区|间|店|站)$", "", word)
        if len(stem) >= 2:
            parts.add(stem)
    for uses, clues in _USE_CLUES:
        matched = {use for use in uses if use in label}
        if matched:
            parts.update(matched)
            parts.update(clues)
    return parts


def words(design, *, for_asks=False) -> set:
    """Room keys, identifiers and accept labels. For questions also include purpose words and clues."""
    out = set()
    ints = interiors(design)
    for key, _poly, _z0, _z1, sid, lv, sp in design.spaces():
        out.add(key.lower())
        out |= {w.lower() for w in re.split(r"[/_\-\s.]+", key) if len(w) >= 3 and not w.isdigit()}
        if isinstance(sp.get("id"), str) and len(sp["id"]) >= 2:  # "s1" in a file name reads as this room
            out.add(sp["id"].lower())
    for key, (e, sid) in ints.items():
        if len(str(sid)) >= 2:  # a one-letter id is a letter in every other word; it cannot be searched for
            out.add(str(sid).lower())
        if isinstance(e.get("id"), str) and len(e["id"]) >= 3:
            out.add(e["id"].lower())
        labels = [w.strip().lower() for w in e.get("accept") or [] if isinstance(w, str) and w.strip()]
        super_low = {s.lower() for s in SUPER}
        expanded = []
        for lbl in labels:
            if "+" in lbl:
                parts = [p.strip() for p in lbl.split("+") if p.strip()]
                expanded.extend(p for p in parts if len(p) >= 2 and p not in super_low)
            else:
                expanded.append(lbl)
        out.update(expanded)
        if for_asks:
            use_type = e.get("use_type")
            if isinstance(use_type, str) and len(use_type.strip()) >= 2:
                use_type = use_type.strip().lower()
                expanded.append(use_type)
                out.add(use_type)
            for label in expanded:
                out.update(_purpose_parts(label))
    return {w for w in out if w and w not in {"space", "core"}}


def leaks(text, ws) -> list:
    low = str(text).lower()
    hit = []
    for w in ws:
        if re.fullmatch(r"[\x00-\x7f]+", w):
            if re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", low):
                hit.append(w)
        elif w in low:
            hit.append(w)
    return sorted(hit)


def _dhash(path) -> int:
    from PIL import Image
    with Image.open(path) as im:
        return _dhash_pixels(im)


def _dhash_pixels(im) -> int:
    im = im.convert("L").resize((9, 8))
    px = list(im.getdata())
    return sum(1 << i for i in range(64) if px[(i // 8) * 9 + i % 8] > px[(i // 8) * 9 + i % 8 + 1])


def _pixels(src, box=None):
    from PIL import Image
    with Image.open(src) as source:
        im = source.convert('RGB')
    if box:
        w, h = im.size
        im = im.crop((int(box[0] * w), int(box[1] * h), max(int(box[2] * w), int(box[0] * w) + 1),
                      max(int(box[3] * h), int(box[1] * h) + 1)))
    return Image.frombytes('RGB', im.size, im.tobytes())


def _reencode(src: Path, dst: Path, box=None) -> None:
    """PNG re-saved from pixels only: no original name, path, metadata or chunks survive."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    _pixels(src, box).save(dst, 'PNG')


# ---------------------------------------------------------------- the round layout (recomputed, never stored)

CANARY_ASK = "两张图显示的是同一个局部吗？"
CANARY_PROMPT = ("\n若一组只问两张图是否显示同一个局部，第一问可留空，basis 写 see。"
                 "逐题比较图里的可见内容，同一个局部答 same，不同局部答 diff。")
CANARY_SAME_MAX = 4
CANARY_DIFF_MIN = 24


def _round_prompt(schema):
    if schema == LEGACY_PLAN:
        return PROMPT
    return PROMPT.replace("是实景照片里框出的一块。", "是用于比较的参考画面。") + CANARY_PROMPT


def _structured_crop(crop):
    """Require edges in both directions, spread across the crop after suppressing pixel noise."""
    from PIL import ImageFilter
    grey = np.asarray(crop.convert("L").resize((64, 64)).filter(ImageFilter.GaussianBlur(1)), dtype=np.int16)
    for axis in (0, 1):
        edges = np.abs(np.diff(grey, axis=axis, append=np.take(grey, [-1], axis=axis))) >= 18
        rows, cols = np.where(edges.reshape(4, 16, 4, 16).sum(axis=(1, 3)) >= 8)
        if len(rows) < 4 or len(set(rows)) < 2 or len(set(cols)) < 2:
            return False
    return True


def _canary_distances(anchor, same, different):
    return (anchor ^ same).bit_count() <= CANARY_SAME_MAX and (anchor ^ different).bit_count() >= CANARY_DIFF_MIN


def _crop_canary(groups, rng, token, image_for):
    """Pick two structured crops using only the entry images in this round."""
    from PIL import Image

    side = rng.choice((112, 128, 144))
    compression = rng.choice((3, 5, 7))
    group_order = list(groups)
    rng.shuffle(group_order)
    candidates = []
    for group in group_order:
        image = _pixels(image_for(group))
        shortest = min(image.size)
        boxes = set()
        for width in (shortest // 2, 2 * shortest // 3):
            if width < 48:
                continue
            for x in (0, (image.width - width) // 2, image.width - width):
                for y in (0, (image.height - width) // 2, image.height - width):
                    boxes.add((x, y, x + width, y + width))
        boxes = sorted(boxes)
        rng.shuffle(boxes)
        for box in boxes:
            crop = image.crop(box)
            if not _structured_crop(crop):
                continue
            anchor = crop.resize((160, 160), Image.Resampling.LANCZOS)
            option = crop.resize((side, side), Image.Resampling.LANCZOS)
            anchor_hash, option_hash = _dhash_pixels(anchor), _dhash_pixels(option)
            for other, other_box, other_anchor_hash, other_option_hash in candidates:
                if group is other and (box[0] < other_box[2] and other_box[0] < box[2]
                                       and box[1] < other_box[3] and other_box[1] < box[3]):
                    continue
                if _canary_distances(other_anchor_hash, other_option_hash, option_hash):
                    matching = _pixels(image_for(other)).crop(other_box)
                    anchor = matching.resize((160, 160), Image.Resampling.LANCZOS)
                    same, different = matching.resize((side, side), Image.Resampling.LANCZOS), option
                elif _canary_distances(anchor_hash, option_hash, other_option_hash):
                    same = option
                    different = _pixels(image_for(other)).crop(other_box).resize((side, side), Image.Resampling.LANCZOS)
                else:
                    continue
                choices = [("same", same), ("diff", different)]
                rng.shuffle(choices)
                g = {"key": None, "image": f"{token()}.png", "questions": []}
                images = {g["image"]: anchor}
                for i, (answer, pixels) in enumerate(choices, 1):
                    name = f"{token()}.png"
                    images[name] = pixels
                    g["questions"].append({"id": f"q{i}", "ask": CANARY_ASK, "correct": answer, "file": name})
                return g, images, compression
            candidates.append((group, box, anchor_hash, option_hash))
    return None, {}, compression


def _photo_canary(proj, rng, token):
    """Preserve the original draw order and layout for /2 rounds."""
    pool = []
    for key in sorted(proj):
        for it in proj[key]["items"]:
            if (it.get("photo") or {}).get("ref") and it.get("type"):
                pool.append((key, it))
    pairs = [(a, b) for a in pool for b in pool if a[0] != b[0] and a[1]["type"] == b[1]["type"]
             and json.dumps(a[1].get("expect")) != json.dumps(b[1].get("expect"))]
    if not pairs:
        return None
    (ka, ia), (_, ib) = pairs[rng.randrange(len(pairs))]
    right, wrong = [{"item": ia["id"], "ask": ia.get("ask"), "photo": ia["photo"]["ref"], "box": ia["photo"].get("box"),
                     "correct": "same"},
                    {"item": ib["id"], "ask": ia.get("ask"), "photo": ib["photo"]["ref"], "box": ib["photo"].get("box"),
                     "correct": "diff"}]
    if rng.random() < 0.5:
        right, wrong = wrong, right
    qs = [{"id": f"q{i}", **q, "file": f"{token()}.png"} for i, q in enumerate((right, wrong), 1)]
    # /2 drew the insertion position before the group image's name.
    position = rng.randrange(len(proj) + 1)
    return position, {"key": None, "canary_of": ka, "image": f"{token()}.png", "questions": qs}


def layout(design, seed: str, *, schema=LEGACY_PLAN, image_for=None, projection=None) -> dict:
    """Everything about a round that would give the answers away, recomputed from the seed and the design:
    group order, which group is which room, which question is which item, and the canary.

    {"groups": [{"group", "key" | None, "image", "questions": [{"id", "item" | None, "photo", "box", "correct"}]}],
     "canary": [group ids] | "unavailable"}"""
    rng = random.Random(seed)
    proj = review_projection(design) if projection is None else projection
    keys = sorted(proj)
    rng.shuffle(keys)
    token = lambda: "".join(rng.choice("0123456789abcdef") for _ in range(12))  # noqa: E731
    groups = []
    for key in keys:
        qs = []
        for i, it in enumerate(proj[key]["items"], 1):
            ph = it.get("photo") or {}
            qs.append({"id": f"q{i}", "item": it.get("id"), "ask": it.get("ask"), "photo": ph.get("ref"),
                       "box": ph.get("box"), "file": f"{token()}.png"})
        groups.append({"key": key, "image": f"{token()}.png", "questions": qs})
    canary = "unavailable"
    images, compression = {}, None
    if schema == LEGACY_PLAN:
        picked = _photo_canary(proj, rng, token)
        if picked:
            groups.insert(*picked)
            canary = []
    elif image_for is not None:
        group, images, compression = _crop_canary(groups, rng, token, image_for)
        if group:
            groups.insert(rng.randrange(len(groups) + 1), group)
            canary = []
    for i, g in enumerate(groups, 1):
        g["group"] = f"g{i:02d}"
        if g["key"] is None:
            canary.append(g["group"])
    result = {"groups": groups, "canary": canary}
    if schema == SCHEMA_PLAN:
        result.update(canary_images=images, canary_compression=compression)
    return result


def _canary_task(group):
    return {"group": group["group"], "image": f"img/{group['image']}", "questions": [
        {"id": q["id"], "ask": q["ask"], "photo": f"img/{q['file']}"} for q in group["questions"]]}


def _source_file(ref):
    idx = root() / "sources" / "index.json"
    for s in (rd(idx) if idx.exists() else []):
        if s.get("id") == ref:
            p = root() / "sources" / str(s.get("path") or "")
            if p.is_file() and p.suffix.lower() in PHOTO_EXT and "look" in (s.get("use") or []) and s.get("grade") != "无关":
                return p
            return None
    return None


def round_dir(level: int, name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", name or ""):
        raise KitError("--round 只用字母、数字、点、横线、下划线")
    return root() / "work" / f"L{level:02d}" / "blind" / name


def text_patterns():
    from ident import dec
    return dec("text_materials")


def _has_features(projection):
    return any('feature_target' in it for row in projection.values() for it in row['items'])


def _image_size(path):
    from PIL import Image
    with Image.open(path) as im:
        return im.size


def _feature_records(cams, pictures):
    return [{'room_key': key, 'item': item, 'pose': pose, 'bounds': bounds.tolist(),
             'pixels_sha256': hashlib.sha256(pictures[key, item].tobytes()).hexdigest()}
            for (key, item), (pose, bounds) in sorted(cams.items())]


FEATURE_PROMPT = '\n第一问只看组里的 image。第二问有 view 时用该图与本题 photo 比对，否则用组里的 image。'


def _pose_matches(pose, want):
    try:
        pos = np.asarray(pose['pos'], float)
        angles = [float(pose[k]) for k in ('yaw', 'pitch', 'fov')]
        yaw, pitch, fov = angles
        return (pos.shape == (3,) and np.linalg.norm(pos-want['pos']) <= POS_TOL_U and
                all(math.isfinite(v) for v in angles) and abs(_normalise(yaw-want['yaw'])) <= ANG_TOL_DEG and
                abs(pitch-want['pitch']) <= ANG_TOL_DEG and abs(fov-want['fov']) <= ANG_TOL_DEG)
    except (ValueError, TypeError, KeyError):
        return False


def _room_design_sha(projection: dict, key: str) -> str:
    return _sha_json(projection.get(key) or {})


def _room_feature_views(fviews, key: str) -> list[dict]:
    """Extract normalized per-room feature-view records from `_feature_records()` (`list[dict]`)."""
    if isinstance(fviews, list):
        rows = [fv for fv in fviews if isinstance(fv, dict) and fv.get("room_key") == key]
        return sorted(rows, key=lambda r: (str(r.get("item") or ""), str(r.get("pixels_sha256") or "")))
    return []


def _round_entry_image(round_out: Path, pl: dict, lay_group: dict) -> Path | None:
    """Locate the encoded entry PNG for a room in a previous round (handed/img, reused/, or waived/)."""
    reused = (pl.get("reused_rooms") or {}).get(lay_group["key"])
    if isinstance(reused, dict) and reused.get("entry_png"):
        p = round_out / reused["entry_png"]
        return p if p.is_file() else None
    waived = (pl.get("waived_rooms") or {}).get(lay_group["key"])
    if isinstance(waived, dict) and waived.get("entry_png"):
        p = round_out / waived["entry_png"]
        return p if p.is_file() else None
    p = round_out / "handed" / "img" / lay_group["image"]
    return p if p.is_file() else None


def _group_entry_path(round_out: Path, pl: dict, lay_group: dict) -> Path:
    reused = (pl.get("reused_rooms") or {}).get(lay_group["key"])
    if isinstance(reused, dict) and reused.get("entry_png"):
        return round_out / reused["entry_png"]
    waived = (pl.get("waived_rooms") or {}).get(lay_group["key"])
    if isinstance(waived, dict) and waived.get("entry_png"):
        return round_out / waived["entry_png"]
    return round_out / "handed" / "img" / lay_group["image"]


def _verify_round_raw_integrity(level: int, round_name: str, design, _seen=None, _memo=None) -> dict | None:
    """Verify an earlier collected round's raw files, canary, and per-room judge results without requiring
    current map `visual_sha` match (used for per-room incremental reuse in KIT-U29).

    Returns `{round, visual_sha, design_sha, rooms: {key: {...}}}` or `None` if missing/corrupt/canary failed.
    """
    seen = set() if _seen is None else set(_seen)
    if round_name in seen:
        return None
    memo = {} if _memo is None else _memo
    if round_name in memo:
        return memo[round_name]
    seen.add(round_name)
    out = round_dir(level, round_name)
    plan_p, handed = out / "plan.json", out / "handed"
    ans_p = handed / "answers.json"
    if not (plan_p.exists() and ans_p.exists()):
        return None
    try:
        pl = rd(plan_p)
        answers = rd(ans_p)
    except (OSError, ValueError):
        return None
    schema = pl.get("schema")
    if schema not in (LEGACY_PLAN, SCHEMA_PLAN):
        return None
    listed = pl.get("handed") or {}
    files = sorted(p.relative_to(handed).as_posix() for p in handed.rglob("*") if p.is_file()) if handed.exists() else []
    for f in files:
        if f == "answers.json":
            continue
        if f not in listed or _sha(handed / f) != listed[f]:
            return None
    for f in listed:
        if f not in files:
            return None
    reused_files = pl.get("reused_files") or {}
    for rf, want_h in reused_files.items():
        rp = out / rf
        if not rp.is_file() or _sha(rp) != want_h:
            return None
    waived_files = pl.get("waived_files") or {}
    for wf, want_h in waived_files.items():
        wp = out / wf
        if not wp.is_file() or _sha(wp) != want_h:
            return None
    reused_map = pl.get("reused_rooms") or {}
    waived_map = pl.get("waived_rooms") or {}
    frozen_proj = pl.get("frozen_projection") if isinstance(pl.get("frozen_projection"), dict) else None
    frozen_req = set(pl.get("frozen_required") or []) if isinstance(pl.get("frozen_required"), list) else None
    try:
        lay = layout(design, pl["seed"], schema=schema,
                     image_for=lambda g: _group_entry_path(out, pl, g),
                     projection=frozen_proj)
    except Exception:
        return None
    pending_keys = [g["key"] for g in lay["groups"]
                    if g["key"] is not None and g["key"] not in reused_map and g["key"] not in waived_map]
    rooms_eval = {}
    raw_by_key = {}
    origin_by_key = {}
    if pending_keys:
        sub_groups = [g for g in lay["groups"] if g["key"] is None or g["key"] in pending_keys]
        sub_lay = {**lay, "groups": sub_groups}
        rooms_p, p2 = judge(design, pl["seed"], answers, layout_data=sub_lay,
                            projection=frozen_proj, req_keys=frozen_req)
        if p2:
            return None
        ans_by_gid = {g.get("group"): g for g in (answers.get("groups") or []) if isinstance(g, dict)}
        for g in sub_groups:
            if g["key"] is None:
                continue
            k = g["key"]
            r = rooms_p[k]
            tr = (pl.get("shots") or {}).get(k, {}).get("text_rays", 0)
            r["view_ok"] = not tr
            if tr:
                r["reasons"].append(f"进门机位有 {tr} 条视线读得到字：认出来也可能是读出来的")
            rooms_eval[k] = r
            raw_by_key[k] = ans_by_gid.get(g["group"])
            origin_by_key[k] = (round_name, g["group"])
    cache_prev = {}
    for k, rec in reused_map.items():
        src_rnd = rec.get("from_round")
        if not src_rnd:
            return None
        if src_rnd not in cache_prev:
            cache_prev[src_rnd] = _verify_round_raw_integrity(level, src_rnd, design, seen, memo)
        src_info = cache_prev[src_rnd]
        if src_info is None or k not in src_info["rooms"]:
            return None
        sr = src_info["rooms"][k]
        if not sr["ok"]:
            return None
        rooms_eval[k] = dict(sr["room"])
        raw_by_key[k] = sr["raw_answer"]
        origin_by_key[k] = (sr["origin_round"], sr["origin_group"])
    for k, rec in waived_map.items():
        src_rnd = rec.get("from_round")
        if not src_rnd:
            return None
        if src_rnd not in cache_prev:
            cache_prev[src_rnd] = _verify_round_raw_integrity(level, src_rnd, design, seen, memo)
        src_info = cache_prev[src_rnd]
        if src_info is None or k not in src_info["rooms"]:
            return None
        sr = src_info["rooms"][k]
        rooms_eval[k] = dict(sr["room"])
        raw_by_key[k] = sr["raw_answer"]
        origin_by_key[k] = (sr["origin_round"], sr["origin_group"])
    proj_saved = pl.get("room_design_shas") or {}
    proj_now = review_projection(design)
    proj_ref = frozen_proj if frozen_proj is not None else proj_now
    fviews = pl.get("feature_views") or []
    out_rooms = {}
    for g in lay["groups"]:
        if g["key"] is None:
            continue
        k = g["key"]
        if k not in rooms_eval:
            continue
        shot = (pl.get("shots") or {}).get(k) or {}
        ent_p = _round_entry_image(out, pl, g)
        if ent_p is None:
            return None
        orig_r, orig_g = origin_by_key[k]
        out_rooms[k] = {
            "ok": room_ok(rooms_eval[k]),
            "room": rooms_eval[k],
            "pose": shot.get("pose"),
            "text_rays": shot.get("text_rays", 0),
            "room_design_sha": proj_saved.get(k) or _room_design_sha(proj_ref, k),
            "entry_png": ent_p,
            "origin_round": orig_r,
            "origin_group": orig_g,
            "raw_answer": raw_by_key.get(k),
            "feature_views": _room_feature_views(fviews, k),
        }
    result = {"round": round_name, "visual_sha": pl.get("visual_sha"), "design_sha": pl.get("design_sha"), "rooms": out_rooms}
    memo[round_name] = result
    return result


def _load_previous_round_info(level: int, design) -> dict | None:
    rec_p = root() / "work" / f"L{level:02d}" / "interior-review.json"
    if not rec_p.exists():
        return None
    try:
        rec = rd(rec_p)
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict) or rec.get("schema") != SCHEMA_RECORD or not rec.get("round"):
        return None
    return _verify_round_raw_integrity(level, str(rec["round"]), design)


def plan(level: int, shots_path: Path, round_name: str, design, md, visual: dict) -> int:
    import stepgate
    gate_errs = stepgate.blind_gate(level)
    if gate_errs:
        raise KitError("室内盲审硬闸拦截：" + "；".join(gate_errs))
    out = round_dir(level, round_name)
    if (out / "plan.json").exists():
        raise KitError(f"{rel(out)} 已经出过题：换一个 --round，不覆盖已经交出去的一轮")
    if visual["unresolved"]:
        raise KitError("这些材质读不出来，画面指纹不完整，不能出题：" + "、".join(visual["unresolved"][:12]))
    try:
        shots = rd(shots_path)
    except (OSError, ValueError) as e:
        raise KitError(f"{shots_path} 读不出来：{e}")
    if not isinstance(shots, dict) or not isinstance(shots.get("shots"), list):
        raise KitError('shots.json 应为 {"visual_sha": "<渲染时 kit blind poses 给的>", "shots": [{"room_key", "pose", "file"}]}')
    if set(shots) & {'feature_views', 'feature_shots'} or any(isinstance(s, dict) and set(s) & {'feature_target', 'view', 'feature_views'} for s in shots['shots']):
        raise KitError('补图由 Kit 调用本机渲染器生成，不能从 shots.json 提交')
    if shots.get("visual_sha") != visual["visual_sha"]:
        raise KitError("shots.json 不是在当前地图上渲染的（visual_sha 不同）：按 kit blind poses 重新渲染")
    want = poses(design)
    got, bad = {}, []
    for s in shots["shots"]:
        key, pose = s.get("room_key"), s.get("pose") or {}
        if key not in want:
            bad.append(f"{key}：不是要审的空间")
            continue
        if key in got:
            bad.append(f"{key}：交了两张")
            continue
        w = want[key]
        try:
            dpos = float(np.linalg.norm(np.subtract(pose["pos"], w["pos"])))
            dang = max(abs(_normalise(float(pose["yaw"]) - w["yaw"])), abs(float(pose.get("pitch", 0)) - w["pitch"]),
                       abs(float(pose.get("fov", 90)) - w["fov"]))
        except (KeyError, TypeError, ValueError):
            bad.append(f"{key}：pose 要写 pos、yaw、pitch、fov")
            continue
        if not math.isfinite(dpos) or not math.isfinite(dang) or dpos > POS_TOL_U or dang > ANG_TOL_DEG:
            bad.append(f"{key}：机位和 Kit 算的差 {dpos:.1f} u / {dang:.1f}°（上限 {POS_TOL_U} u / {ANG_TOL_DEG}°）")
            continue
        f = Path(str(s.get("file") or ""))
        f = f if f.is_absolute() else root() / f
        if not f.is_file():
            bad.append(f"{key}：{s.get('file')} 不存在")
            continue
        got[key] = f
    miss = sorted(set(want) - set(got))
    if miss:
        bad.append("没有画面：" + "、".join(miss))
    if bad:
        raise KitError("shots.json 和 Kit 算的机位对不上：\n- " + "\n- ".join(bad[:30]))
    import prefilter
    img_bad = []
    for key, f in sorted(got.items()):
        errs = prefilter.check_image_health(f)
        if errs:
            img_bad.append(f"{key}（{f.name}）：" + "；".join(errs))
    if img_bad:
        raise KitError("盲审前脚本硬筛拦下废图（不浪费大模型盲审）：\n- " + "\n- ".join(img_bad[:30]))
    out_handed = out / "handed"
    if out_handed.exists() and any(out_handed.iterdir()):
        raise KitError('handed/ 已有文件：请用新轮次，避免把旧画面或标注一起交题')
    import tempfile
    tmp_enc = Path(tempfile.mkdtemp(prefix="kit-blind-enc-"))
    out.parent.mkdir(parents=True, exist_ok=True)
    # KIT-U61: stage every artifact inside a sibling temporary directory and only publish to `out`
    # after all validations succeed, so failed `kit blind plan` calls leave zero empty/partial directories.
    stage = Path(tempfile.mkdtemp(prefix=f".plan-tmp-{round_name}-", dir=out.parent))
    handed = stage / "handed"
    committed = False
    try:
        # Pre-reencode all entry images to clean RGB PNGs once so canary generation in plan()
        # and canary verification in evaluate() always consume byte-identical RGB pixels.
        enc_png = {}
        for k, src_f in sorted(got.items()):
            dst_p = tmp_enc / f"{hashlib.sha256(k.encode()).hexdigest()[:16]}.png"
            _reencode(src_f, dst_p)
            enc_png[k] = dst_p
        seed = secrets.token_hex(16)
        lay = layout(design, seed, schema=SCHEMA_PLAN, image_for=lambda g: enc_png[g["key"]])
        if lay["canary"] == "unavailable":
            raise KitError("canary 不可判：当轮进门图找不到结构清楚且差异足够的两块画面")
        task = {"round": round_name, "instructions": _round_prompt(SCHEMA_PLAN), "groups": []}
        shots_rec = {}
        text, occ = scene_tris(md, text_patterns())
        projection = review_projection(design)
        cams, pictures = {}, {}
        if _has_features(projection):
            if any(not _pose_matches(s['pose'], want[s['room_key']]) for s in shots['shots']):
                raise KitError('补图轮次的进门机位需要完整的 pos/yaw/pitch/fov')
            submitted = {s['room_key']: s['pose'] for s in shots['shots']}
            cams = blind_feature.cameras(design, submitted, {k: _image_size(enc_png[k]) for k in got}, projection,
                                         blind_feature.scene(md, text_patterns()))
            pictures = blind_feature.render(md, visual, level, cams)
            task['instructions'] += FEATURE_PROMPT
        # KIT-U29: per-room incremental reuse & anti-idle gate against the last collected round
        import ident as ident_mod
        prev_info = _load_previous_round_info(level, design)
        waivers = load_waivers(level)
        cur_fviews = _feature_records(cams, pictures) if cams else []
        reused_rooms = {}
        reused_files = {}
        waived_rooms = {}
        waived_files = {}
        unchanged_failed = []
        reused_dir = stage / "reused"
        waived_dir = stage / "waived"
        if prev_info is not None:
            for g in lay["groups"]:
                if g["key"] is None:
                    continue
                k = g["key"]
                pr = prev_info["rooms"].get(k)
                if pr is None:
                    continue
                cur_png = enc_png[k]
                cur_tr = text_rays(want[k], text, occ)
                cur_dsha = _room_design_sha(projection, k)
                cur_pose = submitted[k] if cams else want[k]
                cur_fv = _room_feature_views(cur_fviews, k)
                same_img, ratio, mabs = ident_mod.images_substantially_same(pr["entry_png"], cur_png)
                same_design = (cur_dsha == pr["room_design_sha"])
                same_pose = _pose_matches(cur_pose, pr["pose"]) if pr.get("pose") else True
                same_fv = (cur_fv == pr.get("feature_views", []))
                if pr["ok"] and same_img and same_design and same_pose and same_fv and cur_tr == 0:
                    reused_dir.mkdir(parents=True, exist_ok=True)
                    dst = reused_dir / g["image"]
                    dst.write_bytes(cur_png.read_bytes())
                    rel_r = f"reused/{g['image']}"
                    reused_files[rel_r] = _sha(dst)
                    reused_rooms[k] = {
                        "from_round": pr["origin_round"],
                        "from_group": pr["origin_group"],
                        "room_design_sha": cur_dsha,
                        "entry_png": rel_r,
                        "entry_png_sha256": reused_files[rel_r],
                        "diff_ratio": round(ratio, 5),
                        "mean_abs": round(mabs, 3),
                    }
                elif (not pr["ok"]) and same_img and same_design and same_pose and same_fv and cur_tr == pr.get("text_rays", 0):
                    wv = waivers.get(k)
                    waived_ok = False
                    if wv is not None and cur_tr == 0:
                        fail_cnt = len(room_failed_rounds(level, k, cur_dsha))
                        ok_w, wmode, _werr = check_waiver(k, wv, pr["room"], fail_cnt)
                        if ok_w:
                            waived_ok = True
                            waived_dir.mkdir(parents=True, exist_ok=True)
                            dst_w = waived_dir / g["image"]
                            dst_w.write_bytes(cur_png.read_bytes())
                            rel_w = f"waived/{g['image']}"
                            waived_files[rel_w] = _sha(dst_w)
                            waived_rooms[k] = {
                                "from_round": pr["origin_round"],
                                "from_group": pr["origin_group"],
                                "mode": wmode,
                                "room_design_sha": cur_dsha,
                                "entry_png": rel_w,
                                "entry_png_sha256": waived_files[rel_w],
                                "diff_ratio": round(ratio, 5),
                                "mean_abs": round(mabs, 3),
                            }
                    if not waived_ok:
                        unchanged_failed.append(f"{k}（变更像素 {ratio:.2%}，均差 {mabs:.2f}/255）")
        if unchanged_failed:
            raise KitError("以下上轮盲审未通过的房间进门图无实质变化，禁止空转重审（请先真改画面重渲）：\n- " + "\n- ".join(unchanged_failed[:30]))
        pending_keys = {g["key"] for g in lay["groups"]
                        if g["key"] is not None and g["key"] not in reused_rooms and g["key"] not in waived_rooms}
        photos_bad = []
        for g in lay["groups"]:
            if g["key"] is None:
                if not pending_keys:
                    continue
                folder = handed / "img"
                folder.mkdir(parents=True, exist_ok=True)
                for filename, pixels in lay["canary_images"].items():
                    pixels.save(folder / filename, "PNG", compress_level=lay["canary_compression"])
                task["groups"].append(_canary_task(g))
                continue
            src_key = g["key"]
            if src_key in reused_rooms:
                shots_rec[src_key] = {"pose": submitted[src_key] if cams else want[src_key],
                                      "source_sha256": _sha(got[src_key]),
                                      "text_rays": text_rays(want[src_key], text, occ)}
                if cams:
                    shots_rec[src_key]["entry_png_sha256"] = reused_rooms[src_key]["entry_png_sha256"]
                continue
            if src_key in waived_rooms:
                shots_rec[src_key] = {"pose": submitted[src_key] if cams else want[src_key],
                                      "source_sha256": _sha(got[src_key]),
                                      "text_rays": text_rays(want[src_key], text, occ),
                                      "entry_png_sha256": waived_rooms[src_key]["entry_png_sha256"]}
                continue
            dst_img = handed / "img" / g["image"]
            dst_img.parent.mkdir(parents=True, exist_ok=True)
            dst_img.write_bytes(enc_png[src_key].read_bytes())
            tg = {"group": g["group"], "image": f"img/{g['image']}", "questions": []}
            for q in g["questions"]:
                pf = _source_file(q["photo"])
                if pf is None:
                    photos_bad.append(f"{q['photo']}（资料库里没有这张照片，或不是 look 用途的图片文件）")
                    continue
                _reencode(pf, handed / "img" / q["file"], q.get("box"))
                if bin(_dhash(handed / "img" / q["file"]) ^ _dhash(dst_img)).count("1") < 6:
                    photos_bad.append(f"{src_key} 的画面和参考照片 {q['photo']} 几乎一样：交的是照片，不是游戏画面")
                tg["questions"].append({"id": q["id"], "ask": q["ask"], "photo": f"img/{q['file']}"})
                token = blind_feature.binding(g, q)
                if token in pictures:
                    view = 'img/'+blind_feature.filename(g, q)
                    pictures[token].save(handed/view, 'PNG')
                    if (_dhash(handed/view) ^ _dhash(handed/'img'/q['file'])).bit_count() < 6:
                        raise KitError('补充画面和参考照片几乎一样')
                    tg['questions'][-1]['view'] = view
            task["groups"].append(tg)
            if g["key"]:
                shots_rec[g["key"]] = {"pose": want[g["key"]], "source_sha256": _sha(got[g["key"]]),
                                       "text_rays": text_rays(want[g["key"]], text, occ)}
                if cams:
                    shots_rec[g['key']]['pose'] = submitted[g['key']]
                    shots_rec[g['key']]['entry_png_sha256'] = _sha(dst_img)
        if photos_bad:
            raise KitError("参考照片不能用：\n- " + "\n- ".join(sorted(set(photos_bad))[:20]))
        leak = set(leaks(json.dumps(task, ensure_ascii=False), words(design)))
        ask_words = words(design, for_asks=True)
        for group in task["groups"]:
            for question in group["questions"]:
                leak.update(leaks(question["ask"], ask_words))
        if leak:
            raise KitError("题目里出现了房间名、编号或用途词（" + "、".join(sorted(leak)) + "）：改设计里的 ask，再出题")
        wr(handed / "task.json", task)
        if not pending_keys:
            wr(handed / "answers.json", {"round": round_name, "groups": []})
        files = sorted(p.relative_to(handed).as_posix() for p in handed.rglob("*") if p.is_file())
        room_design_shas = {k: _room_design_sha(projection, k) for k in want}
        frozen_targets = sorted(want)
        frozen_required = sorted(required(design))
        wr(stage / "plan.json", {"schema": SCHEMA_PLAN, "level": level, "round": round_name, "seed": seed,
                                 "visual_sha": visual["visual_sha"], "geom_sha": visual["geom_sha"],
                                 "design_sha": _sha_json(projection), "room_design_shas": room_design_shas,
                                 "frozen_projection": projection, "frozen_targets": frozen_targets,
                                 "frozen_required": frozen_required,
                                 "shots": shots_rec,
                                 **({'feature_views': _feature_records(cams, pictures)} if cams else {}),
                                 **({"reused_rooms": reused_rooms, "reused_files": reused_files} if reused_rooms else {}),
                                 **({"waived_rooms": waived_rooms, "waived_files": waived_files} if waived_rooms else {}),
                                 "handed": {f: _sha(handed / f) for f in files if f != "answers.json"}})
        if out.exists():
            if not any(p.is_file() for p in out.rglob("*")):
                shutil.rmtree(out)
                stage.rename(out)
            else:
                for child in stage.iterdir():
                    shutil.move(str(child), str(out / child.name))
                shutil.rmtree(stage, ignore_errors=True)
        else:
            stage.rename(out)
        committed = True
    finally:
        shutil.rmtree(tmp_enc, ignore_errors=True)
        if not committed:
            shutil.rmtree(stage, ignore_errors=True)
    if not pending_keys:
        w_msg = f"、合法豁免跳过 {len(waived_rooms)} 间" if waived_rooms else ""
        print(f"本轮已复用上轮通过 {len(reused_rooms)} 间{w_msg}（0 间需重审），已自动写出 answers.json；直接跑 kit blind collect {level} --round {round_name} 收卷")
    else:
        re_msg = f"，复用上轮已过 {len(reused_rooms)} 间" if reused_rooms else ""
        w_msg = f"，豁免跳过 {len(waived_rooms)} 间" if waived_rooms else ""
        print(f"出题 {len(task['groups'])} 组（待审 {len(pending_keys)} 间，含 canary {len(lay['canary']) if isinstance(lay['canary'], list) else 0} 组{re_msg}{w_msg}）：{rel(out_handed)}")
        print("只把 handed/ 交给看不到设计的主模型档子 agent；答案存成 handed/answers.json，再跑 kit blind collect")
    return 0


def print_poses(design, visual) -> int:
    print(json.dumps({"visual_sha": visual["visual_sha"],
                      "shots": [{"room_key": k, "pose": p, "file": ""} for k, p in poses(design).items()]},
                     ensure_ascii=False, indent=1))
    return 0


# ---------------------------------------------------------------- judge

def judge(design, seed: str, answers, *, layout_data=None, projection=None, req_keys=None) -> tuple[dict, list]:
    """({key: {"use_ok", "form_ok", "reasons"}}, round-level problems) from the raw answers. The only inputs are
    what was asked (recomputed from the seed) and what the sub-agent said."""
    proj = review_projection(design) if projection is None else projection
    lay = layout(design, seed, projection=proj) if layout_data is None else layout_data
    req_set = (required(design) if design is not None else set()) if req_keys is None else set(req_keys)
    problems = []
    if not isinstance(answers, dict) or not isinstance(answers.get("groups"), list):
        return {}, ['answers.json 应为 {"round", "groups": [...]}']
    by = {}
    for g in answers["groups"]:
        gid = g.get("group") if isinstance(g, dict) else None
        if gid in by:
            problems.append(f"answers.json 里 {gid} 答了两次")
        by[gid] = g
    want_ids = {g["group"] for g in lay["groups"]}
    extra = sorted(str(x) for x in set(by) - want_ids)
    if extra:
        problems.append("answers.json 里有题目里没有的组：" + "、".join(extra))
    out = {}
    canary = []
    for g in lay["groups"]:
        a = by.get(g["group"])
        if a is None:
            problems.append(f"{g['group']} 没有答案")
            continue
        res = {}
        for it in a.get("items") or []:
            if not isinstance(it, dict) or it.get("result") not in RESULTS:
                problems.append(f"{g['group']} 有一项的 result 不是 same / diff / unsure")
                continue
            res[it.get("id")] = it["result"]
        qids = {q["id"] for q in g["questions"]}
        if set(res) != qids:
            problems.append(f"{g['group']} 的逐项答案和题目对不上（要 {sorted(qids)}，答了 {sorted(map(str, res))}）")
        if g["key"] is None:
            canary.append([res.get(q["id"]) == q["correct"] for q in g["questions"]])
            continue
        key = g["key"]
        said = _norm(a.get("identified_as"))
        basis = a.get("basis")
        accept_raw = [x for x in proj[key]["accept"] if isinstance(x, str) and _norm(x)]
        reasons = []
        if basis not in BASIS:
            problems.append(f"{g['group']} 的 basis 不是 see / read / guess")
        if basis != "see":
            reasons.append(f"依据是 {basis or '没写'}：读字或猜出来的不算认得出")
        if not said:
            reasons.append("没写这是什么房间")
        elif any(h in str(a.get("identified_as")) for h in HEDGE):
            reasons.append(f"答成“{a.get('identified_as')}”：带了含糊词")
        elif said in {_norm(s) for s in SUPER}:
            reasons.append(f"答成“{a.get('identified_as')}”：只说了是个房间")
        elif not accept_raw:
            reasons.append("设计没写 accept：判不了用途对不对")
        elif not _accept_matches(said, accept_raw):
            reasons.append(f"答成“{a.get('identified_as')}”，设计是 {'、'.join(proj[key]['accept'])}")
        use_ok = not reasons
        items = proj[key]["items"]
        form_ok = None
        if items:
            notsame = [f"{q['item']}：{res.get(q['id']) or '没答'}" for q in g["questions"] if res.get(q["id"]) != "same"]
            form_ok = not notsame and set(res) == qids
            if notsame:
                reasons.append("像不像：" + "；".join(notsame))
        elif key in req_set:
            form_ok = False
            reasons.append("这间要比像不像，设计没写比对项")
        out[key] = {"use_ok": use_ok, "form_ok": form_ok, "reasons": reasons}
    if lay["canary"] == "unavailable":
        problems.append("这一轮没有 canary：不可判" if "canary_images" in lay else
                        "这一轮没有 canary（设计里没有同一 type、期望不同的两条比对项）：不可判")
    elif any(not all(c) for c in canary):
        problems.append("canary 答错（同一个局部须答 same，不同局部须答 diff）" if "canary_images" in lay else
                        "canary 答错（正确照片没答 same，或错配照片没答 diff）：这一轮的答案不是看图答的")
    return out, problems


def required(design, ints=None) -> set:
    """Rooms that must carry likeness items: the first space of each room type in the level's piece order, every
    space of a landmark structure, and every entry that says `must`."""
    from ident import landmarks_of
    ints = interiors(design) if ints is None else ints
    order = list(design.spec.get("piece_order") or [])
    marks = landmarks_of(design.spec)
    seen, out = set(), set()
    rank = {sid: i for i, sid in enumerate(order)}
    spaces = {s[0]: s for s in design.spaces()}
    for key in sorted(ints, key=lambda k: (rank.get(ints[k][1], 1e9), k)):
        e, sid = ints[key]
        kind = e.get("use_type") or spaces[key][6].get("kind")
        if kind not in seen or sid in marks or e.get("must"):
            out.add(key)
        seen.add(kind)
    return out


def _verify_features(level, round_name, design, visual, md, pl, handed, want, projection, lay):
    from PIL import Image
    task = rd(handed/'task.json')
    groups = lay['groups']
    out = handed.parent
    reused_map = pl.get("reused_rooms") or {}
    waived_map = pl.get("waived_rooms") or {}
    sizes = {
        g['key']: _image_size(_group_entry_path(out, pl, g))
        for g in groups if g['key'] is not None
    }
    if md is None:
        raise KitError('补充画面重算需要当前 BSP')
    entry = {key: pl['shots'][key]['pose'] for key in want}
    cams = blind_feature.cameras(design, entry, sizes, projection, blind_feature.scene(md, text_patterns()))
    pictures = blind_feature.render(md, visual, level, cams)
    if pl['level'] != level or pl['round'] != round_name or pl.get('feature_views') != _feature_records(cams, pictures):
        raise KitError('补图记录的地图、目标、机位或像素与当前重算不符')
    expected = {'round': round_name, 'instructions': _round_prompt(pl['schema']) + FEATURE_PROMPT, 'groups': []}
    allowed = {'task.json', 'answers.json'}
    pending_keys = {g['key'] for g in groups if g['key'] is not None and g['key'] not in reused_map and g['key'] not in waived_map}
    for g in groups:
        if g['key'] is None and pl['schema'] == SCHEMA_PLAN:
            if not pending_keys:
                continue
            expected['groups'].append(_canary_task(g))
            allowed.update('img/' + name for name in lay['canary_images'])
            continue
        if g['key'] in reused_map or g['key'] in waived_map:
            continue
        group = {'group': g['group'], 'image': 'img/'+g['image'], 'questions': []}
        allowed.add(group['image'])
        if _sha(handed/group['image']) != pl['shots'][g['key'] or g['canary_of']].get('entry_png_sha256'):
            raise KitError('原进门图或核对组进门图绑定不符')
        for q in g['questions']:
            question = {'id': q['id'], 'ask': q['ask'], 'photo': 'img/'+q['file']}
            allowed.add(question['photo'])
            reference = _source_file(q['photo'])
            if reference is None:
                raise KitError('原比对项的参考照片已不可用')
            crop = _pixels(reference, q.get('box'))
            with Image.open(handed/question['photo']) as im:
                if im.size != crop.size or im.mode != 'RGB' or im.tobytes() != crop.tobytes():
                    raise KitError('原参考照片裁框或核对组错配绑定不符')
            token = blind_feature.binding(g, q)
            if token in pictures:
                view = 'img/'+blind_feature.filename(g, q)
                allowed.add(view)
                question['view'] = view
                with Image.open(handed/view) as im:
                    if im.format != 'PNG' or im.mode != 'RGB' or im.info or im.size != blind_feature.SIZE or im.tobytes() != pictures[token].tobytes():
                        raise KitError('匿名补图与当前 BSP 在绑定机位重渲的像素不符')
            group['questions'].append(question)
        expected['groups'].append(group)
    if task != expected or any(p.relative_to(handed).as_posix() not in allowed for p in handed.rglob('*') if p.is_file()):
        raise KitError('补图的匿名题目、比对项、文件或核对组绑定不符')


def evaluate(level: int, round_name: str, design, visual, md=None) -> dict:
    out = round_dir(level, round_name)
    plan_p, handed = out / "plan.json", out / "handed"
    ans_p = handed / "answers.json"
    problems, stale = [], []
    if not plan_p.exists():
        return {"problems": [f"缺 {rel(plan_p)}：这一轮没出过题"], "stale": [], "rooms": {}}
    pl = rd(plan_p)
    schema = pl.get("schema")
    if schema not in (LEGACY_PLAN, SCHEMA_PLAN):
        problems.append("plan.json 不是这一版的格式：重新出题")
    if pl.get("visual_sha") != visual["visual_sha"]:
        stale.append("画面变了（visual_sha 不同）：几何或可见材质改过")
    projection = review_projection(design)
    if pl.get("design_sha") != _sha_json(projection):
        stale.append("设计里的 accept 或比对项改过")
    want = poses(design)
    for key, s in (pl.get("shots") or {}).items():
        w = want.get(key)
        if w is None or not _pose_matches(s.get('pose'), w):
            stale.append(f"{key} 的机位和现在的设计对不上")
    for key in set(want) - set(pl.get("shots") or {}):
        stale.append(f"{key} 这一轮没审（新加的空间）")
    files = sorted(p.relative_to(handed).as_posix() for p in handed.rglob("*") if p.is_file()) if handed.exists() else []
    listed = pl.get("handed") or {}
    for f in files:
        if f == "answers.json":
            continue
        if f not in listed:
            problems.append(f"handed/ 里多了题目以外的文件 {f}")
        elif _sha(handed / f) != listed[f]:
            problems.append(f"handed/{f} 出题后被改过")
    for f in listed:
        if f not in files:
            problems.append(f"handed/{f} 不见了")
    reused_map = pl.get("reused_rooms") or {}
    reused_files = pl.get("reused_files") or {}
    for rf, want_h in reused_files.items():
        rp = out / rf
        if not rp.is_file():
            problems.append(f"{rf} 不见了")
        elif _sha(rp) != want_h:
            problems.append(f"{rf} 出题后被改过")
    waived_map = pl.get("waived_rooms") or {}
    waived_files = pl.get("waived_files") or {}
    for wf, want_h in waived_files.items():
        wp = out / wf
        if not wp.is_file():
            problems.append(f"{wf} 不见了")
        elif _sha(wp) != want_h:
            problems.append(f"{wf} 出题后被改过")
    lay = None
    pending_keys = set()
    if not (stale or problems) and schema == SCHEMA_PLAN:
        from PIL import Image
        try:
            lay = layout(design, pl["seed"], schema=schema,
                         image_for=lambda g: _group_entry_path(out, pl, g))
            if lay["canary"] == "unavailable":
                raise KitError("当轮进门图找不到合格画面对：不可判")
            pending_keys = {g["key"] for g in lay["groups"]
                            if g["key"] is not None and g["key"] not in reused_map and g["key"] not in waived_map}
            if pending_keys:
                g = next(g for g in lay["groups"] if g["key"] is None)
                task = rd(handed / "task.json")
                task_groups = [entry for entry in task["groups"] if entry["group"] == g["group"]]
                if task_groups != [_canary_task(g)] or not task["instructions"].startswith(_round_prompt(schema)):
                    raise KitError("匿名核对题与重算不符")
                for filename, pixels in lay["canary_images"].items():
                    with Image.open(handed / "img" / filename) as im:
                        if im.format != "PNG" or im.mode != "RGB" or im.info or im.size != pixels.size or im.tobytes() != pixels.tobytes():
                            raise KitError("匿名核对图与重算不符")
        except (KitError, OSError, KeyError, TypeError, ValueError) as e:
            problems.append(f"canary 核验失败：{e}")
    if not (stale or problems):
        try:
            if _has_features(projection):
                if lay is None:
                    lay = layout(design, pl["seed"])
                _verify_features(level, round_name, design, visual, md, pl, handed, want, projection, lay)
            elif 'feature_views' in pl or any('view' in q for g in rd(handed/'task.json')['groups'] for q in g['questions']):
                problems.append('本轮设计没有绑定补充画面')
        except (KitError, OSError, KeyError, TypeError, ValueError) as e:
            problems.append(f'补图核验失败：{e}')
    ws = words(design)
    for f in files:
        hit = leaks(f, ws)
        if hit:
            problems.append(f"handed/{f} 的名字里有房间名或用途词（{'、'.join(hit)}）")
    if not ans_p.exists():
        problems.append(f"缺 {rel(ans_p)}：答案还没收回")
        return {"problems": problems, "stale": stale, "rooms": {}, "plan": pl}
    try:
        answers = rd(ans_p)
    except (OSError, ValueError) as e:
        problems.append(f"answers.json 读不出来：{e}")
        return {"problems": problems, "stale": stale, "rooms": {}, "plan": pl}
    if isinstance(answers, dict) and answers.get("round") != pl.get("round"):
        problems.append("answers.json 的 round 不是这一轮")
    hit = leaks(json.dumps(answers, ensure_ascii=False), {w for w in ws if re.fullmatch(r"[\x00-\x7f]+", w)})
    if hit:
        problems.append("answers.json 里出现了房间编号（" + "、".join(hit) + "）：答题的人知道这是哪一间")
    if schema == SCHEMA_PLAN and lay is None:
        return {"problems": problems, "stale": stale, "rooms": {}, "plan": pl}
    rooms = {}
    if reused_map or waived_map:
        import ident as ident_mod
        if lay is None:
            lay = layout(design, pl["seed"])
            pending_keys = {g["key"] for g in lay["groups"]
                            if g["key"] is not None and g["key"] not in reused_map and g["key"] not in waived_map}
        if pending_keys:
            sub_groups = [g for g in lay["groups"] if g["key"] is None or g["key"] in pending_keys]
            sub_lay = {**lay, "groups": sub_groups}
            rooms_p, p2 = judge(design, pl["seed"], answers, layout_data=sub_lay)
            rooms.update(rooms_p)
            problems += p2
        elif answers.get("groups"):
            problems.append("本轮无待审房间但 answers.json 非空")
        src_cache = {}
        eval_memo = {}
        for rk, rec in sorted(reused_map.items()):
            src_rnd = rec.get("from_round")
            if not src_rnd or src_rnd == round_name:
                problems.append(f"复用房间 {rk} 缺少合法来源轮次 from_round")
                continue
            if src_rnd not in src_cache:
                src_cache[src_rnd] = _verify_round_raw_integrity(level, src_rnd, design, {round_name}, eval_memo)
            sinfo = src_cache[src_rnd]
            if sinfo is None or rk not in sinfo["rooms"]:
                problems.append(f"复用房间 {rk} 的来源轮次 {src_rnd} 校验失败或不存在")
                continue
            sr = sinfo["rooms"][rk]
            if not sr["ok"]:
                problems.append(f"复用房间 {rk} 在来源轮次 {src_rnd} 未通过，禁止复用")
                continue
            if _room_design_sha(projection, rk) != sr["room_design_sha"]:
                problems.append(f"复用房间 {rk} 的设计比对项已变，不能复用 {src_rnd}")
                continue
            cur_shot = (pl.get("shots") or {}).get(rk) or {}
            if sr.get("pose") and not _pose_matches(cur_shot.get("pose"), sr["pose"]):
                problems.append(f"复用房间 {rk} 的进门机位与 {src_rnd} 不符，不能复用")
                continue
            if sr.get("text_rays", 0) or cur_shot.get("text_rays", 0):
                problems.append(f"复用房间 {rk} 存在可读文字视线（text_rays != 0），不能复用")
                continue
            cur_rfv = _room_feature_views(pl.get("feature_views") or [], rk)
            if cur_rfv != sr.get("feature_views", []):
                problems.append(f"复用房间 {rk} 的补充画面（feature_views）与 {src_rnd} 不符，须重新盲审")
                continue
            cur_ep = out / str(rec.get("entry_png") or "")
            if not cur_ep.is_file():
                problems.append(f"复用房间 {rk} 缺当前重渲进门图 {rec.get('entry_png')}")
                continue
            same_img, ratio, mabs = ident_mod.images_substantially_same(sr["entry_png"], cur_ep)
            if not same_img:
                problems.append(f"复用房间 {rk} 当前重渲图与 {src_rnd} 差异过大（变更像素 {ratio:.2%}、均差 {mabs:.2f}/255），须重新盲审")
                continue
            rooms[rk] = dict(sr["room"])
        cur_waivers = load_waivers(level)
        for wk, rec in sorted(waived_map.items()):
            src_rnd = rec.get("from_round")
            if not src_rnd or src_rnd == round_name:
                problems.append(f"豁免房间 {wk} 缺少合法来源轮次 from_round")
                continue
            if src_rnd not in src_cache:
                src_cache[src_rnd] = _verify_round_raw_integrity(level, src_rnd, design, {round_name}, eval_memo)
            sinfo = src_cache[src_rnd]
            if sinfo is None or wk not in sinfo["rooms"]:
                problems.append(f"豁免房间 {wk} 的来源轮次 {src_rnd} 校验失败或不存在")
                continue
            sr = sinfo["rooms"][wk]
            cur_shot = (pl.get("shots") or {}).get(wk) or {}
            if sr.get("text_rays", 0) or cur_shot.get("text_rays", 0):
                problems.append(f"豁免房间 {wk} 存在可读文字视线（text_rays != 0），严禁豁免跳过")
                continue
            wv = cur_waivers.get(wk)
            if wv is None:
                problems.append(f"豁免房间 {wk} 在 work/L{level:02d}/blind/waivers.json 中已无有效登记")
                continue
            fail_cnt = len(room_failed_rounds(level, wk, _room_design_sha(projection, wk)))
            ok_w, _wmode, werr = check_waiver(wk, wv, sr["room"], fail_cnt)
            if not ok_w:
                problems.append(f"豁免房间 {wk} 豁免校验未通过：{werr}")
                continue
            cur_ep = out / str(rec.get("entry_png") or "")
            if not cur_ep.is_file():
                problems.append(f"豁免房间 {wk} 缺当前重渲进门图 {rec.get('entry_png')}")
                continue
            same_img, ratio, mabs = ident_mod.images_substantially_same(sr["entry_png"], cur_ep)
            if not same_img:
                problems.append(f"豁免房间 {wk} 当前画面已实质变化（变更像素 {ratio:.2%}），须重新盲审而非沿用豁免")
                continue
            # Preserve original FAILED room verdict (never launder into passed); R4/G9 enforces waiver & G9 listing.
            rooms[wk] = dict(sr["room"])
    else:
        rooms, p2 = judge(design, pl["seed"], answers, layout_data=lay)
        problems += p2
    input_files: set[Path] = {plan_p}
    if handed.exists():
        for f in files:
            input_files.add(handed / f)
    if ans_p.exists():
        input_files.add(ans_p)
    for rf in reused_files:
        rp = out / rf
        if rp.is_file():
            input_files.add(rp)
    for wf in waived_files:
        wp = out / wf
        if wp.is_file():
            input_files.add(wp)
    for rk, rec in list(reused_map.items()) + list(waived_map.items()):
        sr_name = rec.get("from_round")
        if sr_name:
            sdir = round_dir(level, sr_name)
            for cand in (sdir / "plan.json", sdir / "handed" / "answers.json"):
                if cand.is_file():
                    input_files.add(cand)
    for key, r in rooms.items():
        tr = (pl.get("shots") or {}).get(key, {}).get("text_rays", 0)
        r["view_ok"] = not tr
        if tr:
            r["reasons"].append(f"进门机位有 {tr} 条视线读得到字：认出来也可能是读出来的")
    return {"problems": problems, "stale": stale, "rooms": rooms, "plan": pl,
            "reused_rooms": sorted(reused_map), "waived_rooms": sorted(waived_map),
            "input_files": sorted(input_files)}


def room_ok(r) -> bool:
    return bool(r.get("use_ok")) and r.get("form_ok") is not False and bool(r.get("view_ok"))


def _history_path(level: int) -> Path:
    return root() / "work" / f"L{level:02d}" / "blind" / "history.json"


def _waivers_path(level: int) -> Path:
    return root() / "work" / f"L{level:02d}" / "blind" / "waivers.json"


def room_failed_rounds(level: int, key: str, room_design_sha: str | None = None) -> set[str]:
    """Deduplicated failed-picture hashes for one room in `blind/history.json`.

    Supports both legacy `list[str]` (visual_sha) and KIT-U32 structured rows `{pic_sha, room_design_sha, round}`.
    When `room_design_sha` is given, structured rows from an older room design are ignored (auto-reset on design change).
    """
    hp = _history_path(level)
    if not hp.is_file():
        return set()
    try:
        hist = rd(hp)
    except (OSError, ValueError):
        return set()
    rows = hist.get(key) if isinstance(hist, dict) else None
    if not isinstance(rows, list):
        return set()
    out = set()
    for row in rows:
        if isinstance(row, str) and row.strip():
            out.add(row.strip())
        elif isinstance(row, dict):
            if room_design_sha and row.get("room_design_sha") and row["room_design_sha"] != room_design_sha:
                continue
            pic = str(row.get("pic_sha") or row.get("visual_sha") or "").strip()
            if pic:
                out.add(pic)
    return out


def load_waivers(level: int) -> dict[str, dict]:
    """Load `work/L<nn>/blind/waivers.json` (accepts dict `{room_key: {...}}` or list `[{"id": room_key, ...}]`)."""
    wp = _waivers_path(level)
    if not wp.is_file():
        return {}
    try:
        raw = rd(wp)
    except (OSError, ValueError):
        return {}
    if isinstance(raw, dict):
        return {str(k): v for k, v in raw.items() if isinstance(v, dict)}
    if isinstance(raw, list):
        out = {}
        for row in raw:
            if isinstance(row, dict) and (row.get("id") or row.get("room_key")):
                out[str(row.get("id") or row.get("room_key"))] = row
        return out
    return {}


def check_waiver(key: str, waiver: dict, room_res: dict, failed_count: int) -> tuple[bool, str, str]:
    """Validate an R4 owner decision entry in `blind/waivers.json`.

    Returns `(ok, mode, error_msg)` where `mode` is `"dropped"` or `"deferred_to_g9"`.
    Strictly forbids waiving `view_ok == False` (doorway text leak) and cross-checks `design/REVIEW-LOG.md`.
    """
    import ident as ident_mod
    mode = str(waiver.get("mode") or waiver.get("decision") or "").strip()
    if mode not in ("dropped", "deferred_to_g9"):
        return False, "", f"waivers.json 中 {key} 的 mode 非法（仅允许 dropped 或 deferred_to_g9）"
    if not bool(room_res.get("view_ok", True)):
        return False, mode, f"{key} 存在进门视线读字（view_ok=False），严禁通过 waivers.json 豁免"
    reason = waiver.get("reason")
    approval = waiver.get("approval")
    if not (ident_mod.text(reason) and ident_mod.text(approval)):
        return False, mode, f"{key} 的 {mode} 豁免缺少 reason 或 approval（负责人原话）"
    if mode == "deferred_to_g9" and failed_count < STOP_ROUNDS:
        return False, mode, f"{key} 仅失败 {failed_count} 轮（未满 {STOP_ROUNDS} 轮熔断），禁止登记 deferred_to_g9"
    ok_ap, why_ap = ident_mod.approval_in_review_log(key, mode, str(approval))
    if not ok_ap:
        return False, mode, why_ap
    return True, mode, ""


def collect(level: int, round_name: str, design, md, visual: dict) -> int:
    ev = evaluate(level, round_name, design, visual, md)
    if ev["problems"] or ev["stale"]:
        raise KitError("这一轮不能收：\n- " + "\n- ".join((ev["stale"] + ev["problems"])[:30]))
    work = root() / "work" / f"L{level:02d}"
    hist_p = _history_path(level)
    hist = rd(hist_p) if hist_p.exists() else {}
    pl = ev.get("plan") or {}
    shots = pl.get("shots") or {}
    rd_shas = pl.get("room_design_shas") or {}
    proj_now = review_projection(design)
    for key, r in ev["rooms"].items():
        if not room_ok(r):
            sh = shots.get(key) or {}
            pic_sha = str(sh.get("entry_png_sha256") or sh.get("source_sha256") or visual["visual_sha"])
            r_dsha = rd_shas.get(key) or _room_design_sha(proj_now, key)
            rows = hist.setdefault(key, [])
            seen_pics = {
                (x.get("pic_sha") if isinstance(x, dict) else x)
                for x in rows
                if not (isinstance(x, dict) and x.get("room_design_sha") and x["room_design_sha"] != r_dsha)
            }
            if pic_sha not in seen_pics:
                rows.append({"pic_sha": pic_sha, "room_design_sha": r_dsha, "round": round_name, "visual_sha": visual["visual_sha"]})
    wr(hist_p, hist)
    wr(work / "interior-review.json", {"schema": SCHEMA_RECORD, "level": level, "round": round_name,
                                       "visual_sha": visual["visual_sha"], "geom_sha": visual["geom_sha"]})
    good = sum(1 for r in ev["rooms"].values() if room_ok(r))
    print(f"室内盲审 {good}/{len(ev['rooms'])} 间过（Kit 从原始答案算的；kit verify 的 R4 每次重算）")
    round2_rooms: list[str] = []
    for key, r in sorted(ev["rooms"].items()):
        if not room_ok(r):
            print(f"  {key}：" + "；".join(r["reasons"][:4]))
            r_dsha = rd_shas.get(key) or _room_design_sha(proj_now, key)
            if len(room_failed_rounds(level, key, r_dsha)) == 2:
                round2_rooms.append(key)
    if round2_rooms:
        print(
            f"【第2轮失败提醒】以下 {len(round2_rooms)} 间房已连续 2 轮不同画面未过（下轮将触发 3 轮熔断）："
            + "、".join(round2_rooms[:8]) + ("…" if len(round2_rooms) > 8 else "")
            + "；请先派 agents.main 看当前进门图与参照照片开像素级整改单（与下轮匿名盲审严格隔离，整改单严禁写入 handed/）。"
        )
    return 0
