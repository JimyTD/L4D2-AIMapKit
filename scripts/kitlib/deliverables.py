"""Single-source mid-granularity deliverables table (design/detail/L<nn>/deliverables.json)
and independent BSP verification (check DL1).

- Derived automatically by kit spec from structure/area/layout JSON (never hand-maintained twice).
- Stable category-prefixed IDs: S- (ground/site), B- (building shell & facade features),
  V- (vegetation/scenery groups), P- (outdoor fixtures/objects), R- (interior rooms), E- (environment).
- Coarse 10-category closed set with Kit heuristics + project-level standards/model-categories.json
  override + work/models.json category declaration.
- Full 3D coordinate alignment (level_frame rotation + layout origin_m shift + floor z-band + sky_camera scale).
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import math
import re
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon, box as sbox
from shapely.ops import unary_union

from project import rd, root, wr

U = 0.0254  # 1 Hammer unit = 0.0254 m
COORD_MAX_U = 16384.0
STEP_RANK = {"G3": 3, "G4": 4, "G5": 5, "G6": 6, "G7": 7, "G9": 9}
CATEGORIES = (
    "tree",
    "bush",
    "vehicle",
    "lamp",
    "sign",
    "door_win",
    "furniture",
    "equipment",
    "arch_prop",
    "clutter",
)
MODEL_ONLY_CATEGORIES = {"tree", "bush", "vehicle", "furniture", "lamp"}
NO_SINGLE_BOX_CATEGORIES = {"tree", "bush", "vehicle"}
DELIVERABLE_PROP_CLASSES = frozenset({
    "prop_dynamic",
    "prop_dynamic_override",
    "prop_dynamic_ornament",
    "prop_physics",
    "prop_physics_override",
    "prop_physics_multiplayer",
    "prop_door_rotating",
    "prop_door_rotating_checkpoint",
    "prop_car_alarm",
    "prop_health_cabinet",
    "prop_fuel_barrel",
    "prop_mounted_machine_gun",
    "prop_minigun",
    "prop_minigun_l4d1",
    "prop_wall_breakable",
})

VANILLA_HEURISTICS: list[tuple[str, str]] = [
    ("*props_foliage*tree*", "tree"),
    ("*props_foliage*oak*", "tree"),
    ("*props_foliage*pine*", "tree"),
    ("*props_foliage*palm*", "tree"),
    ("*props_foliage*cypress*", "tree"),
    ("*props_foliage*birch*", "tree"),
    ("*props_foliage*bush*", "bush"),
    ("*props_foliage*hedge*", "bush"),
    ("*props_foliage*shrub*", "bush"),
    ("*props_foliage*fern*", "bush"),
    ("*props_foliage*ivy*", "bush"),
    ("*props_vehicles/*", "vehicle"),
    ("*props_lighting/*", "lamp"),
    ("*lamp*", "lamp"),
    ("*streetlight*", "lamp"),
    ("*light_fixture*", "lamp"),
    ("*props_signs/*", "sign"),
    ("*sign*", "sign"),
    ("*props_doors/*", "door_win"),
    ("*props_windows/*", "door_win"),
    ("*props_furniture/*", "furniture"),
    ("*props_interiors/*table*", "furniture"),
    ("*props_interiors/*chair*", "furniture"),
    ("*props_interiors/*desk*", "furniture"),
    ("*props_interiors/*bed*", "furniture"),
    ("*props_interiors/*sofa*", "furniture"),
    ("*props_interiors/*couch*", "furniture"),
    ("*props_interiors/*shelf*", "furniture"),
    ("*props_interiors/*shelving*", "furniture"),
    ("*props_interiors/*cabinet*", "furniture"),
    ("*props_interiors/*counter*", "furniture"),
    ("*props_interiors/*locker*", "furniture"),
    ("*props_interiors/*bench*", "furniture"),
    ("*props_equipment/*", "equipment"),
    ("*props_machinery/*", "equipment"),
    ("*props_industrial/*", "equipment"),
    ("*vending*", "equipment"),
    ("*generator*", "equipment"),
    ("*props_buildings/*", "arch_prop"),
    ("*props_urban/*fence*", "arch_prop"),
    ("*props_urban/*railing*", "arch_prop"),
    ("*props_urban/*gate*", "arch_prop"),
    ("*props_street/*bollard*", "arch_prop"),
    ("*props_crates/*", "clutter"),
    ("*props_junk/*", "clutter"),
    ("*props_debris/*", "clutter"),
]


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(s or "").strip()).strip("_") or "item"


def _load_model_categories(project: Path | None = None, level: int | None = None) -> tuple[dict[str, str], list[tuple[str, str]]]:
    r = project or root()
    exact: dict[str, str] = {}
    globs: list[tuple[str, str]] = []

    def ingest_models_file(p: Path):
        if not p.exists():
            return
        try:
            data = rd(p)
        except Exception:
            return
        rows = data if isinstance(data, list) else data.get("models", []) if isinstance(data, dict) else []
        for row in rows:
            if not isinstance(row, dict):
                continue
            path = str(row.get("path") or "").replace("\\", "/").lower().lstrip("/")
            cat = str(row.get("category") or "").strip().lower()
            if path and cat in CATEGORIES:
                exact[path] = cat

    ingest_models_file(r / "work" / "models.json")
    if level is not None:
        ingest_models_file(r / "work" / f"L{level:02d}" / "models.json")

    std = r / "standards" / "model-categories.json"
    if std.exists():
        try:
            data = rd(std)
            entries = data.get("models", data) if isinstance(data, dict) else {}
            if isinstance(entries, dict):
                for pat, cat in entries.items():
                    c = str(cat or "").strip().lower()
                    p = str(pat or "").replace("\\", "/").lower().lstrip("/")
                    if c not in CATEGORIES or not p:
                        continue
                    if any(ch in p for ch in "*?["):
                        globs.append((p, c))
                    else:
                        exact[p] = c
        except Exception:
            pass
    return exact, globs


def classify_model(model_path: str, exact: dict[str, str] | None = None,
                   globs: list[tuple[str, str]] | None = None,
                   project: Path | None = None, level: int | None = None) -> str:
    p = str(model_path or "").replace("\\", "/").lower().lstrip("/")
    if not p:
        return "unknown"
    if exact is None or globs is None:
        exact, globs = _load_model_categories(project, level)
    if p in exact:
        return exact[p]
    for pat, cat in globs:
        if fnmatch.fnmatch(p, pat):
            return cat
    for pat, cat in VANILLA_HEURISTICS:
        if fnmatch.fnmatch(p, pat):
            return cat
    return "unknown"


def is_degenerate_box_mesh(tris: int | None, category: str) -> bool:
    if category not in NO_SINGLE_BOX_CATEGORIES:
        return False
    return tris is not None and tris <= 12


def _clean_ring(ring) -> list[list[float]]:
    if isinstance(ring, list) and len(ring) >= 3 and isinstance(ring[0], (list, tuple)) and len(ring[0]) >= 2:
        try:
            return [[round(float(p[0]), 3), round(float(p[1]), 3)] for p in ring]
        except (TypeError, ValueError):
            return []
    return []


def _extract_regions(poly) -> list[dict]:
    """Parse single ring, dict(shell, holes), [dict], mixed [dict, ring, ...], or multi-ring list into
    faithful [{"shell": [[x,y],...], "holes": [[[x,y],...]]}, ...] without ever concatenating rings."""
    if not poly:
        return []
    if isinstance(poly, dict):
        sh = _clean_ring(poly.get("shell"))
        if not sh:
            return []
        holes = [h for h in (_clean_ring(hr) for hr in (poly.get("holes") or [])) if h]
        return [{"shell": sh, **({"holes": holes} if holes else {})}]
    if isinstance(poly, list):
        # Single ring: [[x, y], [x, y], ...]
        if len(poly) >= 3 and isinstance(poly[0], (list, tuple)) and len(poly[0]) >= 2 and isinstance(poly[0][0], (int, float)):
            sh = _clean_ring(poly)
            return [{"shell": sh}] if sh else []
        # List of sub-polygons (each may be a dict{shell,holes} or a ring list)
        out: list[dict] = []
        for sub in poly:
            out.extend(_extract_regions(sub))
        return out
    return []


def _poly_pts(poly) -> list[list[float]]:
    regs = _extract_regions(poly)
    return regs[0]["shell"] if regs else []


def _regions_to_shapely(regions: list[dict]):
    geoms = []
    for rg in regions or []:
        sh = rg.get("shell") or []
        if len(sh) < 3:
            continue
        holes = [h for h in (rg.get("holes") or []) if len(h) >= 3]
        p = Polygon(sh, holes)
        if not p.is_valid:
            p = p.buffer(0)
        if not p.is_empty:
            geoms.append(p)
    return unary_union(geoms) if geoms else Polygon()


def _struct_world_origin(s: dict, layout_origin_m: list[float] | None = None) -> tuple[float, float]:
    d = s.get("data", {})
    frame = d.get("frame") or {}
    orig = frame.get("origin") or [0.0, 0.0]
    ox, oy = float(orig[0]), float(orig[1])
    sh = s.get("shift_m")
    if isinstance(sh, (list, tuple)) and len(sh) >= 2:
        return ox + float(sh[0]), oy + float(sh[1])
    # Fallback for compressed levels whose spec.json has origin_hammer (already includes shift_m)
    oh = s.get("origin_hammer")
    if isinstance(oh, (list, tuple)) and len(oh) >= 2 and isinstance(layout_origin_m, (list, tuple)) and len(layout_origin_m) >= 2:
        return float(layout_origin_m[0]) + float(oh[0]) * U, float(layout_origin_m[1]) + float(oh[1]) * U
    return ox, oy


def _struct_world_poly(s: dict, local_pts: list[list[float]], layout_origin_m: list[float] | None = None) -> list[list[float]]:
    d = s.get("data", {})
    frame = d.get("frame") or {}
    ang = math.radians(float(frame.get("u_angle_deg", 0.0)))
    ca, sa = math.cos(ang), math.sin(ang)
    ox, oy = _struct_world_origin(s, layout_origin_m)
    out = []
    for u, v in local_pts:
        wx = ox + u * ca - v * sa
        wy = oy + u * sa + v * ca
        out.append([round(wx, 3), round(wy, 3)])
    return out


def _struct_footprint_world(s: dict, layout_origin_m: list[float] | None = None) -> list[list[float]]:
    d = s.get("data", {})
    shell = d.get("shell") or {}
    edges = shell.get("edges") or []
    pts = []
    for e in edges:
        fm = e.get("from_m")
        if isinstance(fm, (list, tuple)) and len(fm) >= 2:
            pts.append([float(fm[0]), float(fm[1])])
    if len(pts) >= 3:
        return _struct_world_poly(s, pts, layout_origin_m)
    return []


def _struct_height_m(s: dict) -> float:
    d = s.get("data", {})
    storeys = d.get("storeys") or []
    if not storeys:
        return 4.0
    top = max(float(st.get("elevation_m", 0.0)) + float(st.get("height_m", 3.5)) for st in storeys)
    return round(top + float((d.get("shell") or {}).get("parapet_m", 0.0)), 3)


def _validate_group_tol(ok, label: str, count: int, gtol, max_tol: float, singleton: bool) -> dict | None:
    if gtol is None:
        return None
    if singleton or count <= 1:
        if ok:
            ok("交付细目", f"{label} 为单体，禁止设置 group_tol", False, f"count={count}")
        return None
    if not isinstance(gtol, dict):
        if ok:
            ok("交付细目", f"{label} 的 group_tol 应为对象", False, str(gtol))
        return None
    min_ratio = float(gtol.get("min_ratio", 1.0 - max_tol))
    min_cover = float(gtol.get("min_area_cover", 0.5))
    min_allowed = round(1.0 - max_tol, 4)
    if ok:
        ok("交付细目", f"{label} 群组允差 min_ratio ≥ {min_allowed:g}（上限 {max_tol:.0%}）",
           min_ratio >= min_allowed - 1e-6 and min_ratio <= 1.0, f"min_ratio={min_ratio}")
        ok("交付细目", f"{label} 群组覆盖率 min_area_cover 在 (0, 1] 内",
           0.0 < min_cover <= 1.0, f"min_area_cover={min_cover}")
    return {"min_ratio": min_ratio, "min_area_cover": min_cover,
            **({"must_have": gtol["must_have"]} if gtol.get("must_have") else {})}


def derive(spec: dict, dec: dict, ok=None) -> dict:
    level = int(spec.get("level", 1))
    max_tol = float(dec.get("deliverable_group_tol_max", 0.25))
    layout_origin_m = (spec.get("layout") or {}).get("origin_m")
    margin_u = float(dec.get("map_margin_u", 1024.0) or 1024.0)
    max_main_u = COORD_MAX_U - margin_u

    def _outside_main_bounds(regs: list[dict]) -> bool:
        if not regs or not isinstance(layout_origin_m, (list, tuple)) or len(layout_origin_m) < 2:
            return False
        ox, oy = float(layout_origin_m[0]), float(layout_origin_m[1])
        for rg in regs:
            for pt in rg.get("shell") or []:
                if abs((float(pt[0]) - ox) / U) > max_main_u or abs((float(pt[1]) - oy) / U) > max_main_u:
                    return True
        return False

    items: list[dict] = []
    seen_ids: set[str] = set()
    spec_outlines: set[str] = set()
    scenery_bldg_outlines: set[str] = set()
    scenery_bldg_geoms: list = []
    far_shown_by_outline: dict[str, dict] = {}

    def add_item(item: dict):
        base = item["id"]
        uid, n = base, 2
        while uid in seen_ids:
            uid = f"{base}_{n}"
            n += 1
        item["id"] = uid
        seen_ids.add(uid)
        items.append(item)

    for s in spec.get("structures", []):
        sid = s["id"]
        d = s.get("data", {})
        if d.get("outline"):
            spec_outlines.add(str(d["outline"]).strip())
        z0 = float(s.get("z0_m", 0.0))
        fp = _struct_footprint_world(s, layout_origin_m)
        h = _struct_height_m(s)
        if fp:
            add_item({
                "id": f"B-{_slug(sid)}-shell",
                "step": "G5",
                "kind": "building_shell",
                "name": f"{d.get('name', sid)} 外壳与立面",
                "source_keys": [f"{sid}/shell"],
                "place": "main",
                "region_m": fp,
                "z_band_m": [round(z0 - 0.5, 3), round(z0 + h + 1.0, 3)],
                "count": 1,
                "group_tol": None,
                "done_criteria": {"no_whitebox": True, "min_faces": 1},
            })
        all_feats = list((d.get("shell") or {}).get("features", []) or [])
        for tier in (d.get("shell") or {}).get("tiers", []) or []:
            if isinstance(tier, dict) and tier.get("features"):
                all_feats.extend(tier["features"])
        for feat in all_feats:
            if not isinstance(feat, dict):
                continue
            fid = str(feat.get("id") or "feat")
            f_count = int(feat.get("count", 1) or 1)
            gtol = _validate_group_tol(ok, f"{sid}/shell/features/{fid}", f_count, feat.get("group_tol"),
                                       max_tol, singleton=(f_count <= 1))
            cat = str(feat.get("category") or "").strip().lower()
            if cat and ok:
                ok("交付细目", f"{sid}/shell/features/{fid} 品类合法", cat in CATEGORIES, cat)
            f_region = _struct_world_poly(s, feat["poly"], layout_origin_m) if feat.get("poly") else fp
            add_item({
                "id": f"B-{_slug(sid)}-{_slug(fid)}",
                "step": str(feat.get("deliver_step") or "G5").upper(),
                "kind": "facade_feature",
                "name": str(feat.get("what") or feat.get("name") or fid),
                "source_keys": [f"{sid}/shell_feature/-/{fid}"],
                "place": "main",
                "region_m": f_region,
                "z_band_m": [round(z0 - 0.5, 3), round(z0 + h + 1.0, 3)],
                "count": f_count,
                "group_tol": gtol,
                "done_criteria": {
                    "no_whitebox": True,
                    **({"required_category": cat, "model_only": cat in MODEL_ONLY_CATEGORIES} if cat in CATEGORIES else {"min_faces": 1}),
                },
            })
        storeys = {int(st["level"]): (float(st.get("elevation_m", 0.0)), float(st.get("height_m", 3.5)))
                   for st in d.get("storeys", []) if isinstance(st, dict) and "level" in st}
        floors = d.get("floors", {})
        fl_list = floors.values() if isinstance(floors, dict) else floors
        space_geom = {}
        for fl in fl_list:
            lv = fl.get("level")
            elev, fh = storeys.get(int(lv), (0.0, 3.5)) if isinstance(lv, int) else (0.0, 3.5)
            for sp in fl.get("spaces", []):
                if sp.get("kind") in ("void", "visible_only"):
                    continue
                poly_local = _clean_ring(sp.get("poly_m"))
                if poly_local:
                    poly_w = _struct_world_poly(s, poly_local, layout_origin_m)
                    space_geom[(lv, sp.get("id"))] = (poly_w, [round(z0 + elev - 0.2, 3), round(z0 + elev + fh + 0.2, 3)])
                    continue
                rects = sp.get("rects_m") or sp.get("rects") or []
                pts = []
                for rc in rects:
                    if isinstance(rc, (list, tuple)) and len(rc) == 4:
                        x0, y0, x1, y1 = [float(v) for v in rc]
                        pts.extend([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
                if pts:
                    xs = [p[0] for p in pts]
                    ys = [p[1] for p in pts]
                    poly_w = _struct_world_poly(s, [[min(xs), min(ys)], [max(xs), min(ys)], [max(xs), max(ys)], [min(xs), max(ys)]], layout_origin_m)
                    space_geom[(lv, sp.get("id"))] = (poly_w, [round(z0 + elev - 0.2, 3), round(z0 + elev + fh + 0.2, 3)])
        for it in d.get("interiors", []) or []:
            if not isinstance(it, dict):
                continue
            if it.get("empty") is True and not it.get("must_props"):
                continue
            sp_ref = it.get("space")
            if not (isinstance(sp_ref, list) and len(sp_ref) == 2):
                continue
            lv, sp_id = sp_ref[0], sp_ref[1]
            if (lv, sp_id) not in space_geom:
                continue
            poly_w, z_band = space_geom[(lv, sp_id)]
            _validate_group_tol(ok, f"{sid}/interior/{lv}/{sp_id}", 1, it.get("group_tol"), max_tol, singleton=True)
            must_props = []
            for mp in it.get("must_props") or []:
                if not isinstance(mp, dict):
                    continue
                cat = str(mp.get("category") or "").strip().lower()
                cnt = int(mp.get("min", 1) or 1)
                if ok:
                    ok("交付细目", f"{sid}/interior/{lv}/{sp_id} must_props 品类合法",
                       cat in CATEGORIES and cnt >= 1, f"{cat}:{cnt}")
                if cat in CATEGORIES and cnt >= 1:
                    must_props.append({"category": cat, "min": cnt})
            if must_props:
                add_item({
                    "id": f"R-{_slug(sid)}-{_slug(str(lv))}-{_slug(sp_id)}",
                    "step": "G6",
                    "kind": "room_dressing",
                    "name": f"{d.get('name', sid)} {lv}F {sp_id}（{it.get('is', '')}）",
                    "source_keys": [f"{sid}/interior/{lv}/{it.get('id', sp_id)}"],
                    "place": "main",
                    "region_m": poly_w,
                    "z_band_m": z_band,
                    "count": 1,
                    "group_tol": None,
                    "done_criteria": {"must_props": must_props},
                })

    for a in spec.get("areas", []):
        aid = a["id"]
        ad = a.get("data", {})
        for g in ad.get("ground", []) or []:
            if not isinstance(g, dict):
                continue
            gid = str(g.get("id") or "ground")
            regs = _extract_regions(g.get("polys"))
            if not regs:
                continue
            elev = float(g.get("elev_m", 0.0) or 0.0)
            add_item({
                "id": f"S-{_slug(aid)}-{_slug(gid)}",
                "step": "G5",
                "kind": "ground_zone",
                "name": f"{aid} 地面 {gid}（{g.get('surface', '')}）",
                "source_keys": [f"{aid}/ground/-/{gid}"],
                "place": "main",
                "region_m": regs[0]["shell"],
                "regions_m": regs,
                "z_band_m": [round(elev - 1.5, 3), round(elev + 3.0, 3)],
                "count": 1,
                "group_tol": None,
                "done_criteria": {"no_whitebox": True, "min_faces": 1},
            })
        for sc in ad.get("scenery", []) or []:
            if not isinstance(sc, dict):
                continue
            scid = str(sc.get("id") or "scenery")
            stype = str(sc.get("type") or "").lower()
            tier_s = str(sc.get("tier") or "").lower()
            cnt = int(sc.get("count", 1) or 1)
            is_veg = stype in ("tree", "tree_line", "hedge")
            req_cat = "tree" if stype in ("tree", "tree_line") else ("bush" if stype == "hedge" else ("vehicle" if stype == "parking" else None))
            singleton = (stype == "building_row") or (cnt <= 1)
            gtol = _validate_group_tol(ok, f"{aid}/scenery/{scid}", cnt, sc.get("group_tol"), max_tol, singleton=singleton)
            sc_regs = _extract_regions(sc.get("poly"))
            pts = sc_regs[0]["shell"] if sc_regs else []
            if not sc_regs and sc.get("line"):
                ln = sc["line"]
                if isinstance(ln, list) and len(ln) >= 2:
                    line_pts = [(float(p[0]), float(p[1])) for p in ln]
                    sz = sc.get("size_m") if isinstance(sc.get("size_m"), (list, tuple)) else []
                    w_m = float(sc.get("width_m") or (sz[1] if len(sz) >= 2 and sz[1] else 0.0) or 4.0)
                    half_w = max(w_m / 2.0, 0.5)
                    buf = LineString(line_pts).buffer(half_w, cap_style=2, join_style=2)
                    if not buf.is_empty and isinstance(buf, Polygon):
                        pts = [[round(float(x), 3), round(float(y), 3)] for x, y in list(buf.exterior.coords)[:-1]]
                    else:
                        xs = [p[0] for p in line_pts]
                        ys = [p[1] for p in line_pts]
                        pts = [[min(xs) - half_w, min(ys) - half_w], [max(xs) + half_w, min(ys) - half_w],
                               [max(xs) + half_w, max(ys) + half_w], [min(xs) - half_w, max(ys) + half_w]]
                    sc_regs = [{"shell": pts}]
            if not sc_regs and sc.get("at"):
                x, y = float(sc["at"][0]), float(sc["at"][1])
                sx, sy = (sc.get("size_m") or [4.0, 4.0])[:2]
                hx, hy = max(float(sx) / 2, 1.5), max(float(sy) / 2, 1.5)
                pts = [[x - hx, y - hy], [x + hx, y - hy], [x + hx, y + hy], [x - hx, y + hy]]
                sc_regs = [{"shell": pts}]
            if not sc_regs:
                continue
            raw_place = str(sc.get("place") or "").strip().lower()
            if raw_place:
                place = raw_place
            elif tier_s == "sky" or (tier_s == "far" and _outside_main_bounds(sc_regs)):
                place = "skybox"
            else:
                place = "main"
            step = "G7" if place == "skybox" else str(sc.get("deliver_step") or "G5").upper()
            if stype in ("building_row", "building", "landmark"):
                if sc.get("outline"):
                    scenery_bldg_outlines.add(str(sc["outline"]).strip())
                m_out = re.match(r"^out_(\d+)$", scid)
                if m_out:
                    scenery_bldg_outlines.add(f"way/{m_out.group(1)}")
                sg = _regions_to_shapely(sc_regs)
                if not sg.is_empty:
                    scenery_bldg_geoms.append(sg)
            elev = float(sc.get("elev_m", 0.0) or 0.0)
            sz = sc.get("size_m") or [4.0, 4.0, 10.0]
            h_m = float(sz[2]) if len(sz) >= 3 else 12.0
            add_item({
                "id": f"V-{_slug(aid)}-{_slug(scid)}",
                "step": step,
                "kind": "vegetation_group" if is_veg else "scenery_item",
                "name": str(sc.get("what") or scid),
                "source_keys": [f"{aid}/scenery/-/{scid}"],
                "place": place,
                "region_m": pts,
                **({"regions_m": sc_regs} if len(sc_regs) > 1 or any(rg.get("holes") for rg in sc_regs) else {}),
                "z_band_m": [round(elev - 2.0, 3), round(elev + h_m + 6.0, 3)],
                "count": cnt,
                "group_tol": gtol,
                "done_criteria": {
                    "no_whitebox": True,
                    **({"required_category": req_cat, "model_only": req_cat in MODEL_ONLY_CATEGORIES} if req_cat else {"min_faces": 1}),
                },
            })
        for fx in ad.get("fixtures", []) or []:
            if not isinstance(fx, dict):
                continue
            fid = str(fx.get("id") or "fx")
            cnt = int(fx.get("count", 1) or 1)
            gtol = _validate_group_tol(ok, f"{aid}/fixture/{fid}", cnt, fx.get("group_tol"), max_tol, singleton=(cnt <= 1))
            cat = str(fx.get("category") or "").strip().lower()
            if cat and ok:
                ok("交付细目", f"{aid}/fixture/{fid} 品类合法", cat in CATEGORIES, cat)
            if not (fx.get("at") and (cat or fx.get("count", 1) > 1 or fx.get("deliver_step"))):
                continue
            x, y = float(fx["at"][0]), float(fx["at"][1])
            sz = fx.get("size_m") or [2.0, 2.0, 3.0]
            hx, hy = max(float(sz[0]) / 2, 1.0), max(float(sz[1]) / 2, 1.0)
            add_item({
                "id": f"P-{_slug(aid)}-{_slug(fid)}",
                "step": str(fx.get("deliver_step") or "G5").upper(),
                "kind": "site_fixture",
                "name": str(fx.get("what") or fid),
                "source_keys": [f"{aid}/fixture/-/{fid}"],
                "place": "main",
                "region_m": [[x - hx, y - hy], [x + hx, y - hy], [x + hx, y + hy], [x - hx, y + hy]],
                "z_band_m": [-2.0, round(float(sz[2]) + 4.0, 3) if len(sz) >= 3 else 6.0],
                "count": cnt,
                "group_tol": gtol,
                "done_criteria": {
                    "no_whitebox": True,
                    **({"required_category": cat, "model_only": cat in MODEL_ONLY_CATEGORIES} if cat in CATEGORIES else {"min_faces": 1}),
                },
            })
        # Outdoor area.objects with explicit deliver_step / category / count > 1
        for obj in ad.get("objects", []) or []:
            if not isinstance(obj, dict):
                continue
            oid = str(obj.get("id") or "obj")
            cnt = int(obj.get("count", 1) or 1)
            gtol = _validate_group_tol(ok, f"{aid}/object/{oid}", cnt, obj.get("group_tol"), max_tol, singleton=(cnt <= 1))
            cat = str(obj.get("category") or "").strip().lower()
            if cat and ok:
                ok("交付细目", f"{aid}/object/{oid} 品类合法", cat in CATEGORIES, cat)
            if not (cat or obj.get("deliver_step") or cnt > 1):
                continue
            sz = obj.get("size_m") or [2.0, 2.0, 3.0]
            pts_o = []
            if obj.get("at"):
                x, y = float(obj["at"][0]), float(obj["at"][1])
                hx, hy = max(float(sz[0]) / 2, 1.0), max(float(sz[1]) / 2, 1.0)
                pts_o = [[x - hx, y - hy], [x + hx, y - hy], [x + hx, y + hy], [x - hx, y + hy]]
            elif obj.get("path_m") and len(obj["path_m"]) >= 2:
                xs = [float(p[0]) for p in obj["path_m"]]
                ys = [float(p[1]) for p in obj["path_m"]]
                pts_o = [[min(xs) - 2.0, min(ys) - 2.0], [max(xs) + 2.0, min(ys) - 2.0],
                         [max(xs) + 2.0, max(ys) + 2.0], [min(xs) - 2.0, max(ys) + 2.0]]
            if not pts_o:
                continue
            add_item({
                "id": f"P-{_slug(aid)}-{_slug(oid)}",
                "step": str(obj.get("deliver_step") or "G5").upper(),
                "kind": "site_object",
                "name": str(obj.get("what") or oid),
                "source_keys": [f"{aid}/object/-/{oid}"],
                "place": "main",
                "region_m": pts_o,
                "z_band_m": [-2.0, round(float(sz[2]) + 4.0, 3) if len(sz) >= 3 else 6.0],
                "count": cnt,
                "group_tol": gtol,
                "done_criteria": {
                    "no_whitebox": True,
                    **({"required_category": cat, "model_only": cat in MODEL_ONLY_CATEGORIES} if cat in CATEGORIES else {"min_faces": 1}),
                },
            })
        # Collect distant structures from area.structures (deduped across areas below)
        for st in ad.get("structures", []) or []:
            if not isinstance(st, dict) or st.get("grade") != "远景":
                continue
            outline = str(st.get("outline") or "").strip()
            if not outline:
                continue
            fp_far = _clean_ring(st.get("footprint_m"))
            if not fp_far:
                continue
            src_key = f"{aid}/shown_structure/-/{outline}"
            if outline in far_shown_by_outline:
                if src_key not in far_shown_by_outline[outline]["source_keys"]:
                    far_shown_by_outline[outline]["source_keys"].append(src_key)
            else:
                raw_p_far = str(st.get("place") or "").strip().lower()
                if raw_p_far:
                    far_place = raw_p_far
                elif st.get("tier") == "sky" or _outside_main_bounds([{"shell": fp_far}]):
                    far_place = "skybox"
                else:
                    far_place = "main"
                far_shown_by_outline[outline] = {
                    "outline": outline,
                    "name": str(st.get("name") or outline),
                    "footprint_m": fp_far,
                    "height_m": float(st.get("height_m") or (float(st.get("levels") or 4) * 3.3)),
                    "place": far_place,
                    "deliver_step": st.get("deliver_step"),
                    "source_keys": [src_key],
                }

    # Emit deduplicated distant area.structures while preventing double-counting with spec.structures or scenery buildings
    for outline, info in far_shown_by_outline.items():
        if outline in spec_outlines or outline in scenery_bldg_outlines:
            continue
        fg = Polygon(info["footprint_m"])
        if not fg.is_valid:
            fg = fg.buffer(0)
        if not fg.is_empty and scenery_bldg_geoms:
            dup_iou = False
            for sg in scenery_bldg_geoms:
                if not fg.intersects(sg):
                    continue
                inter = fg.intersection(sg).area
                union = fg.union(sg).area
                if union > 1e-6 and (inter / union) >= 0.5:
                    dup_iou = True
                    break
            if dup_iou:
                continue
        place = info["place"]
        step = "G7" if place == "skybox" else str(info.get("deliver_step") or "G5").upper()
        add_item({
            "id": f"V-far-{_slug(outline)}",
            "step": step,
            "kind": "distant_building",
            "name": info["name"],
            "source_keys": info["source_keys"],
            "place": place,
            "region_m": info["footprint_m"],
            "z_band_m": [-2.0, round(info["height_m"] + 4.0, 3)],
            "count": 1,
            "group_tol": None,
            "done_criteria": {"no_whitebox": True, "min_faces": 1},
        })

    env = (spec.get("layout") or {}).get("environment") or spec.get("environment")
    if isinstance(env, dict) and env:
        add_item({
            "id": "E-level-environment",
            "step": "G7",
            "kind": "environment",
            "name": "关卡环境、光照、音景与天空盒基线",
            "source_keys": ["layout/environment"],
            "place": "main",
            "region_m": [],
            "z_band_m": None,
            "count": 1,
            "group_tol": None,
            "done_criteria": {
                "require_soundscape": bool(env.get("soundscape", True)),
                "require_sky_camera": bool(env.get("skybox", False)),
                "require_light": bool(env.get("light", True)),
            },
        })

    payload_body = json.dumps(items, ensure_ascii=False, sort_keys=True).encode("utf-8")
    sha = hashlib.sha256(payload_body).hexdigest()[:16]
    return {
        "schema": "kit.deliverables/1.0",
        "level": level,
        "sha": sha,
        "count": len(items),
        "items": items,
    }


def write(spec: dict, level_dir: Path, dec: dict, ok=None) -> dict:
    data = derive(spec, dec, ok=ok)
    p = level_dir / "deliverables.json"
    text = json.dumps(data, ensure_ascii=False, indent=1)
    if not p.exists() or p.read_text(encoding="utf-8") != text:
        p.write_text(text, encoding="utf-8")
    return data


def _md_ents(md):
    return getattr(md, "ents", None) or getattr(md, "entities", None) or []


def _sky_camera_params(md) -> tuple[tuple[float, float, float], float] | None:
    for ent in _md_ents(md):
        if str(ent.get("classname", "")).lower() == "sky_camera":
            orig = str(ent.get("origin", "0 0 0")).split()
            if len(orig) >= 3:
                try:
                    sc = float(ent.get("scale", 16) or 16)
                    return (float(orig[0]), float(orig[1]), float(orig[2])), sc
                except ValueError:
                    pass
    return None


def _bsp_props_inventory(md, project: Path, level: int) -> list[dict]:
    exact, globs = _load_model_categories(project, level)
    out = []
    content = getattr(md, "content", None)
    tris_cache: dict[str, int | None] = {}

    def _model_tris(model_path: str, fallback=None) -> int | None:
        if fallback is not None:
            return fallback
        key = model_path.lower()
        if key in tris_cache:
            return tris_cache[key]
        t = None
        if content is not None and hasattr(content, "model"):
            mi = content.model(model_path)
            if isinstance(mi, dict) and not mi.get("broken") and mi.get("mesh"):
                _, T = mi["mesh"]
                if T is not None:
                    t = int(len(T))
        tris_cache[key] = t
        return t

    bsp_props = getattr(getattr(md, "bsp", None), "props", None)
    if bsp_props is None:
        bsp_props = getattr(md, "props", None) or []
    for prop in bsp_props:
        m = str(getattr(prop, "model", "") or "")
        o = getattr(prop, "origin", None)
        if o is None:
            continue
        pos = (float(o.x), float(o.y), float(o.z)) if hasattr(o, "x") else (float(o[0]), float(o[1]), float(o[2]))
        cat = classify_model(m, exact=exact, globs=globs)
        tris = _model_tris(m, getattr(prop, "tris", None))
        out.append({"pos": pos, "model": m.lower(), "category": cat, "tris": tris})
    for ent in _md_ents(md):
        cls = str(ent.get("classname", "")).lower()
        if cls not in DELIVERABLE_PROP_CLASSES:
            continue
        m = str(ent.get("model", "") or "")
        if not m or m.startswith("*") or not m.lower().endswith(".mdl"):
            continue
        parts = str(ent.get("origin", "")).split()
        if len(parts) < 3:
            continue
        try:
            pos = (float(parts[0]), float(parts[1]), float(parts[2]))
        except ValueError:
            continue
        cat = classify_model(m, exact=exact, globs=globs)
        out.append({"pos": pos, "model": m.lower(), "category": cat, "tris": _model_tris(m)})
    return out


def _bsp_visible_face_points(md, whitebox: list[str]) -> list[tuple[float, float, float]]:
    if hasattr(md, "visible_face_points"):
        return list(md.visible_face_points)
    pts = []
    bsp = getattr(md, "bsp", None)
    if bsp is None:
        return pts
    wb = [w.lower() for w in (whitebox or [])]

    def _skip_mat(mat_name: str) -> bool:
        m = str(mat_name or "").replace("\\", "/").lower()
        return m.startswith("tools/") or any(fnmatch.fnmatch(m, pat) for pat in wb)

    moved = {}
    if hasattr(bsp, "bmodels") and hasattr(bsp, "ents"):
        import vmap
        for ent, bm in bsp.bmodels.items():
            if ent is bsp.ents.spawn:
                continue
            bm_faces = getattr(bm, "faces", None) or ()
            if not len(bm_faces):
                continue
            o, M = vmap.vec(ent["origin"]), vmap.rot(ent["angles"] or "0 0 0")
            for f in bm_faces:
                moved[id(f)] = (o, M)

    for f, fpts, _nrm, ti in md.faces():
        if 0 <= int(getattr(f, "_dispinfo_ind", -1) or -1) < 10 ** 6:
            continue
        if ti is None or _skip_mat(getattr(ti, "mat", "")):
            continue
        t = moved.get(id(f))
        if t is not None:
            fpts = fpts @ t[1] + t[0]
        ctr = fpts.mean(axis=0)
        pts.append((float(ctr[0]), float(ctr[1]), float(ctr[2])))

    if hasattr(md, "displacements"):
        for d in md.displacements():
            src = d.get("src") or {}
            if _skip_mat(src.get("material", "")):
                continue
            verts = d.get("verts")
            tris = d.get("tris")
            if verts is None or tris is None or not len(tris):
                continue
            ctrs = verts[tris].mean(axis=1)
            for c0 in ctrs:
                pts.append((float(c0[0]), float(c0[1]), float(c0[2])))
    return pts


def _poly_hammer(region_m: list[list[float]], origin_m: list[float], place: str,
                 sky_cam: tuple[tuple[float, float, float], float] | None,
                 regions_m: list[dict] | None = None):
    regs = regions_m if regions_m else ([{"shell": region_m}] if region_m and len(region_m) >= 3 else [])
    if not regs:
        return None, 0.0, 1.0
    ox, oy = float(origin_m[0]), float(origin_m[1])
    scale = 1.0
    z_off = 0.0
    sx = sy = 0.0
    if place == "skybox":
        if sky_cam is None:
            return None, 0.0, 1.0
        (sx, sy, z_off), sc = sky_cam
        scale = 1.0 / max(sc, 1.0)

    def xform(ring):
        out = [((float(p[0]) - ox) / U, (float(p[1]) - oy) / U) for p in ring]
        if place == "skybox":
            out = [(sx + x * scale, sy + y * scale) for x, y in out]
        return out

    polys = []
    for rg in regs:
        sh = rg.get("shell") or []
        if len(sh) < 3:
            continue
        holes = [xform(h) for h in (rg.get("holes") or []) if len(h) >= 3]
        p = Polygon(xform(sh), holes)
        if not p.is_valid:
            p = p.buffer(0)
        if not p.is_empty:
            polys.append(p)
    if not polys:
        return None, 0.0, 1.0
    return unary_union(polys), z_off, scale


def _spatial_coverage(poly: Polygon, hit_xy: list[tuple[float, float]], target_count: int = 4) -> float:
    if not hit_xy or poly.is_empty:
        return 0.0
    minx, miny, maxx, maxy = poly.bounds
    w, h = maxx - minx, maxy - miny
    if w < 1e-3 or h < 1e-3:
        return 1.0
    max_grid = max(2, min(6, int(math.ceil(math.sqrt(max(target_count, 4))))))
    # Diagonal/slender strips (poly fills < 50% of its world AABB): align the grid to the polygon's
    # minimum rotated rectangle (OBB) so diagonal tree lines aren't penalized by empty off-diagonal AABB corners.
    if poly.area < 0.5 * (w * h):
        mrr = poly.minimum_rotated_rectangle
        if isinstance(mrr, Polygon) and not mrr.is_empty:
            rc = list(mrr.exterior.coords)[:4]
            if len(rc) == 4:
                p0, p1, p2 = rc[0], rc[1], rc[2]
                e0 = (p1[0] - p0[0], p1[1] - p0[1])
                e1 = (p2[0] - p1[0], p2[1] - p1[1])
                l0 = math.hypot(e0[0], e0[1])
                l1 = math.hypot(e1[0], e1[1])
                if l0 >= 1e-3 and l1 >= 1e-3:
                    if l0 >= l1:
                        ox, oy = p0
                        ux, uy, L = e0[0] / l0, e0[1] / l0, l0
                        vx, vy, W = e1[0] / l1, e1[1] / l1, l1
                    else:
                        ox, oy = p1
                        ux, uy, L = e1[0] / l1, e1[1] / l1, l1
                        vx, vy, W = -e0[0] / l0, -e0[1] / l0, l0
                    def _to_uv(pt):
                        dx0, dy0 = pt[0] - ox, pt[1] - oy
                        return (dx0 * ux + dy0 * uy, dx0 * vx + dy0 * vy)
                    uv_hits = [_to_uv(pt) for pt in hit_xy]
                    # Slender strip (e.g. 4 m wide tree_line): partition along the main axis into nu bins
                    if L / max(W, 1e-3) >= 2.5 and W <= 320.0:
                        nu = max(2, min(max(target_count, 2), 6, int(round(L / 256.0)) or 2))
                        du = L / nu
                        hit_bins = sum(
                            1 for iu in range(nu)
                            if any((iu * du - 1e-3 <= u <= (iu + 1) * du + 1e-3) and (-16.0 <= v <= W + 16.0)
                                   for u, v in uv_hits)
                        )
                        return hit_bins / nu
                    nu = max(2, min(max_grid, int(round(L / 256.0)) or 2))
                    nv = max(2, min(max_grid, int(round(W / 256.0)) or 2))
                    du, dv = L / nu, W / nv
                    # Transform polygon exterior (or all constituent polygons) into UV space for exact cell intersection
                    geoms = list(poly.geoms) if hasattr(poly, "geoms") else [poly]
                    uv_polys = []
                    for gp in geoms:
                        if not isinstance(gp, Polygon) or gp.is_empty:
                            continue
                        ext = [_to_uv(pt) for pt in gp.exterior.coords]
                        hls = [[_to_uv(pt) for pt in ring.coords] for ring in gp.interiors]
                        up = Polygon(ext, hls)
                        if not up.is_valid:
                            up = up.buffer(0)
                        if not up.is_empty:
                            uv_polys.append(up)
                    if uv_polys:
                        uv_poly = unary_union(uv_polys)
                        valid_cells = hit_cells = 0
                        for iu in range(nu):
                            for iv in range(nv):
                                cell = sbox(iu * du, iv * dv, (iu + 1) * du, (iv + 1) * dv)
                                if not cell.intersects(uv_poly):
                                    continue
                                valid_cells += 1
                                if any((iu * du <= u <= (iu + 1) * du) and (iv * dv <= v <= (iv + 1) * dv)
                                       for u, v in uv_hits):
                                    hit_cells += 1
                        return hit_cells / max(valid_cells, 1)
    nx = max(2, min(max_grid, int(round(w / 256.0)) or 2))
    ny = max(2, min(max_grid, int(round(h / 256.0)) or 2))
    dx, dy = w / nx, h / ny
    valid_cells = 0
    hit_cells = 0
    for ix in range(nx):
        for iy in range(ny):
            cell = sbox(minx + ix * dx, miny + iy * dy, minx + (ix + 1) * dx, miny + (iy + 1) * dy)
            if not cell.intersects(poly):
                continue
            valid_cells += 1
            if any((minx + ix * dx <= x <= minx + (ix + 1) * dx) and (miny + iy * dy <= y <= miny + (iy + 1) * dy)
                   for x, y in hit_xy):
                hit_cells += 1
    return hit_cells / max(valid_cells, 1)


def check_bsp(c, md, design, step: str, project: Path | None = None, work_dir: Path | None = None) -> dict:
    r = project or root()
    level = int(c.level)
    L = f"L{level:02d}"
    dp = r / "design" / "detail" / L / "deliverables.json"
    if not dp.exists():
        return {"skipped": True, "cleared": 0, "missing": 0, "exempt": 0, "entries": []}
    data = rd(dp)
    items = data.get("items", [])
    wd = work_dir or getattr(c, "out_dir", None) or (r / "work" / L)
    exc_p = wd / "deliverables.exceptions.json"
    exceptions = rd(exc_p) if exc_p.exists() else {}
    if not isinstance(exceptions, dict):
        exceptions = {}

    rank_now = STEP_RANK.get(step.upper(), 9)
    origin_m = (c.spec.get("layout") or {}).get("origin_m") or [0.0, 0.0]
    sky_cam = _sky_camera_params(md)
    props = _bsp_props_inventory(md, r, level)
    whitebox = c.dec("whitebox_materials") if hasattr(c, "dec") else []
    face_pts = _bsp_visible_face_points(md, whitebox)

    entries = []
    missing_count = 0
    cleared_count = 0
    exempt_count = 0

    for it in items:
        it_step = str(it.get("step", "G5")).upper()
        if STEP_RANK.get(it_step, 5) > rank_now:
            continue
        did = it["id"]
        exc = exceptions.get(did)
        if isinstance(exc, dict) and exc.get("approval") and exc.get("reason"):
            exempt_count += 1
            entries.append({"id": did, "step": it_step, "status": "exempt", "reason": exc["reason"]})
            continue

        crit = it.get("done_criteria") or {}
        kind = it.get("kind")
        place = str(it.get("place", "main")).lower()
        ok_item = True
        reason = ""

        if kind == "environment":
            ents = _md_ents(md)
            if crit.get("require_soundscape") and not any(str(e.get("classname", "")).lower().startswith("env_soundscape") for e in ents):
                ok_item, reason = False, "缺少 env_soundscape 音景实体"
            elif crit.get("require_sky_camera") and sky_cam is None:
                ok_item, reason = False, "缺少 sky_camera 3D 天空盒相机"
            elif crit.get("require_light") and not any(str(e.get("classname", "")).lower().startswith("light") for e in ents):
                ok_item, reason = False, "缺少光源实体"
        else:
            poly, z_off, scale = _poly_hammer(it.get("region_m") or [], origin_m, place, sky_cam, regions_m=it.get("regions_m"))
            if poly is None:
                ok_item, reason = False, "3D 天空盒缺少 sky_camera 或区域无效" if place == "skybox" else "细目区域多边形无效"
            else:
                zb = it.get("z_band_m")
                z_lo = (z_off + (zb[0] / U) * scale) if zb else -1e9
                z_hi = (z_off + (zb[1] / U) * scale) if zb else 1e9
                buf_poly = poly.buffer(24.0 * scale)
                in_props = [p for p in props if z_lo <= p["pos"][2] <= z_hi and buf_poly.contains(Point(p["pos"][0], p["pos"][1]))]
                if kind == "room_dressing" and crit.get("must_props"):
                    lacks = []
                    for mp in crit["must_props"]:
                        cat, need = mp["category"], int(mp["min"])
                        got = sum(1 for p in in_props if p["category"] == cat and not is_degenerate_box_mesh(p["tris"], cat))
                        if got < need:
                            lacks.append(f"{cat} 实有 {got}/{need}")
                    if lacks:
                        ok_item, reason = False, "室内必备品类不足：" + "；".join(lacks)
                elif crit.get("required_category"):
                    cat = crit["required_category"]
                    matched = [p for p in in_props if p["category"] == cat and not is_degenerate_box_mesh(p["tris"], cat)]
                    cnt = int(it.get("count", 1) or 1)
                    gtol = it.get("group_tol") or {}
                    min_ratio = float(gtol.get("min_ratio", 1.0)) if cnt > 1 else 1.0
                    need = max(1, int(math.ceil(cnt * min_ratio)))
                    if len(matched) < need:
                        ok_item, reason = False, f"品类 {cat} 模型不足：实有 {len(matched)} / 需 ≥ {need}（禁止用笔刷/非同类模型顶替）"
                    elif cnt > 1:
                        min_cov = float(gtol.get("min_area_cover", 0.5))
                        cov = _spatial_coverage(poly, [(p["pos"][0], p["pos"][1]) for p in matched], target_count=cnt)
                        if cov < min_cov:
                            ok_item, reason = False, f"群组分布覆盖不足：实测 {cov:.0%} < 下限 {min_cov:.0%}（不能堆在角落凑数）"
                else:
                    face_hits = sum(1 for x, y, z in face_pts if z_lo <= z <= z_hi and buf_poly.contains(Point(x, y)))
                    if face_hits < int(crit.get("min_faces", 1)) and not in_props:
                        ok_item, reason = False, f"区域内未检测到有效非白盒可见面或模型（step={it_step}, place={place}）"

        if ok_item:
            cleared_count += 1
            entries.append({"id": did, "step": it_step, "status": "cleared"})
        else:
            missing_count += 1
            entries.append({"id": did, "step": it_step, "status": "missing", "reason": reason})
            if getattr(c, "rep", None) is not None:
                c.rep.add("DL1", f"交付细目 {did}（{it.get('name', '')}）未销账：{reason}",
                          "交付细目表为最小交付单元，缺 1 个编号即禁止进下一步、开盲审或送审。",
                          f"按 design/detail/{L}/deliverables.json 补齐编号 {did} 后重新编译并核验。",
                          key=(it.get("source_keys") or [did])[0])

    if getattr(c, "rep", None) is not None and entries:
        c.rep.ran("DL1", len(entries))
    result = {
        "schema": "kit.deliverables-check/1.0",
        "level": level,
        "step": step.upper(),
        "deliverables_sha": data.get("sha"),
        "cleared": cleared_count,
        "missing": missing_count,
        "exempt": exempt_count,
        "entries": entries,
    }
    if wd is not None:
        wd.mkdir(parents=True, exist_ok=True)
        wr(wd / "deliverables-check.json", result)
    return result
