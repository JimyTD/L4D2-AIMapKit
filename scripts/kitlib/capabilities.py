"""BSP object facts, separate collision geometry from effective configuration.

Bounded static interpretation of FGD defaults. No physics or gameplay simulator.
Mesh support: rigid default body/skin LOD0 MDL+VVD+DX90 VTX; PHY convex pieces.
"""
from __future__ import annotations

import math
import re
import numpy as np


PROP_DYNAMIC = {"prop_dynamic", "prop_dynamic_override"}
PROP_PHYSICS = {"prop_physics", "prop_physics_override", "prop_physics_multiplayer"}


def number(raw, key, default=0):
    value = float(raw.get(key.lower(), default) or default)
    if not math.isfinite(value):
        raise ValueError(f"{key} 非有限值")
    return value


def configuration(raw):
    r = {k.lower(): v for k, v in raw.items()}
    cls = r.get("classname", "")
    f = int(number(r, "spawnflags"))
    out = {"supported": True, "collision_mode": None, "player": None, "world": None,
           "physics_objects": None, "physical_entity": cls in PROP_PHYSICS,
           "initial_frozen": False, "breakable_config": None, "pickup_config": None,
           "evidence": "base.fgd prop_static_base/prop_dynamic_base/BasePropPhysics"}
    if cls == "prop_static" or cls in PROP_DYNAMIC:
        solid = int(number(r, "solid", 6))
        if solid not in (0, 2, 6):
            out.update(supported=False, reason="未知模型碰撞模式")
            return out
        enabled = solid != 0 and not (cls in PROP_DYNAMIC and f & 256)
        out.update(collision_mode=solid, player=enabled, world=enabled, physics_objects=enabled,
                   breakable_config=(number(r, "health") > 0) if cls == "prop_dynamic_override" else None,
                   pickup_config=False)
    elif cls in PROP_PHYSICS:
        out.update(collision_mode=6, player=not bool(f & (4 | 4096)), world=True,
                   physics_objects=None if f & (4 | 4096) else True,
                   initial_frozen=bool(f & 8) or number(r, "damagetoenablemotion") > 0 or number(r, "forcetoenablemotion") > 0,
                   pickup_config=not bool(f & 512))
    elif cls in ("worldspawn", "func_detail", "func_brush", "func_breakable", "func_door", "func_movelinear", "func_tracktrain"):
        enabled = not (cls == "func_brush" and int(number(r, "solidity")) == 1) and not (cls == "func_movelinear" and f & 8)
        out.update(collision_mode="brush", player=enabled, world=enabled, physics_objects=enabled,
                   breakable_config=number(r, "health") > 0 if cls == "func_breakable" else False, pickup_config=False)
    elif cls == "env_player_blocker":
        enabled = int(number(r, "initialstate", 1)) != 0 and int(number(r, "blocktype")) in (0, 1, 4)
        out.update(collision_mode="blocker", player=enabled, world=False, physics_objects=False,
                   breakable_config=False, pickup_config=False)
    else:
        out.update(supported=False, reason="实体类碰撞/能力语义不在本批支持范围")
    if r.get("collisiongroup") not in (None, "", "0") or r.get("overridescript") or r.get("parentname"):
        out.update(supported=False, reason="碰撞组覆盖、物理覆盖脚本或父子运行变换未覆盖")
    return out


def populate(md, row):
    import vmap
    row["configuration"] = configuration(row["raw"])
    row["model_source"] = None
    row["mesh"], row["phy_shapes"], row["hull_fallback"] = None, [], []
    row["phy_present"], row["parse_support"] = False, "not_model"
    if not row.get("model"):
        if row["kind"] == "brush":
            row["parse_support"] = "convex_brush" if row.get("shape") is not None else "unsupported_brush"
            row["collision_shapes"] = [row["shape"]] if row.get("shape") else []
        elif row["raw"].get("classname") == "env_player_blocker":
            r = row["raw"]
            lo = vmap.vec(r.get("mins") or r.get("boxmins")) + row["origin"]
            hi = vmap.vec(r.get("maxs") or r.get("boxmaxs")) + row["origin"]
            row["collision_shapes"] = [vmap.Solid(vmap.axial(lo, hi), lo, hi, vmap.C_PLAYERCLIP, {"object": row["id"]})]
            row["parse_support"] = "blocker_box"
        return
    mdl = row["model"]
    mi = md.content.model(mdl)
    row["model_source"] = md.content.where(mdl)
    if not mi or mi.get("broken"):
        row["parse_support"] = "missing_or_broken_model"
        return
    row["phy_present"] = mi.get("phy_present", bool(mi.get("pieces")))
    row["phy_error"] = mi.get("phy_error")
    row["parse_support"] = "rigid_lod0" if mi.get("mesh") is not None else "unsupported_mesh"
    r = {k.lower(): v for k, v in row["raw"].items()}
    if r.get("body") not in (None, "", "0") or r.get("defaultanim") or r.get("randomanimation") == "1":
        row["parse_support"] = "animated_or_nondefault_body"
    if mi.get("mesh") is not None:
        V, T = mi["mesh"]
        row["mesh"] = (V @ row["rotation"] + row["origin"], T)
    src = {"object": row["id"], "model": mdl}
    if mi.get("pieces"):
        row["phy_shapes"] = vmap.model_solids(mi, row["origin"], row["rotation"], src)
    row["hull_fallback"] = vmap.model_solids(mi, row["origin"], row["rotation"], src, bbox=True)
    row["collision_shapes"] = (row["hull_fallback"] if row["configuration"].get("collision_mode") == 2 else row["phy_shapes"])
    row["collision_precision"] = "hull_configured" if row["configuration"].get("collision_mode") == 2 else "PHY"
    if row["configuration"].get("breakable_config") is None:
        # A positive model prop_data health is static evidence, not a break simulation.
        health = re.search(r'"?health"?\s+"?([\d.]+)', mi.get("keyvalues") or "", re.I)
        row["configuration"]["breakable_config"] = float(health[1]) > 0 if health else None
    ent = row.get("entity")
    row["unfreeze_wiring"] = []
    if ent and ent["targetname"]:
        row["unfreeze_wiring"] = [f"{e['targetname'] or e['classname']}.{o.output} -> {o.input}"
            for e in md.ents for o in e.outputs if o.target.lower() == ent["targetname"].lower()
            and o.input.lower() in ("enablemotion", "wake")]


def surface_gaps(mesh, shapes, tolerance):
    """Compare local upward surfaces and their containing collision span at same XY.

    Three barycentric samples per upward triangle; maximum XY gap to its vertices is
    reported. This is sampled evidence, never exact surface coverage. Separate props
    sitting on this object are not merged into its mesh/collider.
    """
    import vmap
    V, T = mesh
    tri = V[T]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    norms = np.linalg.norm(n, axis=1)
    # Winding convention differs between meshes; use near-horizontal triangles and
    # deduplicate matching heights. Undersides cannot falsely count as table tops.
    keep = np.abs(n[:, 2]) > 0.95 * norms
    upper = tri[keep]
    if not len(upper):
        return [], 0.0, 0
    P = np.vstack([upper.mean(1), upper[:, 0] * .6 + upper[:, 1] * .2 + upper[:, 2] * .2,
                   upper[:, 0] * .2 + upper[:, 1] * .6 + upper[:, 2] * .2])
    if len(P) > 4096 or len(T) > 100000:
        return [], float("inf"), 0
    gaps, covered = [], 0
    for p in P:
        hits = vmap.axis_hits(V, T, p.reshape(1, 3), 2)[0]
        z = np.unique(np.round(hits[np.isfinite(hits)], 3))
        # Ascending pairs: the second crossing is a top. Open/ambiguous mesh isn't
        # inferred from a whole-model box; leave those surfaces unsupported.
        if len(z) % 2 or not len(z):
            continue
        tops = z[1::2]
        if np.min(np.abs(tops - p[2])) > .1:
            continue
        covered += 1
        for s in shapes:
            spans = vmap.solid_spans(s, p.reshape(1, 3) - vmap.JITTER, 2)[0]
            for lo, hi in spans:
                if lo <= p[2] + tolerance and hi >= p[2] - tolerance and hi > p[2] + tolerance:
                    gaps.append({"xy": p[:2].tolist(), "visible_z": float(p[2]), "collision_z": float(hi)})
    radius = float(np.max(np.linalg.norm(upper[:, :, :2] - upper.mean(1)[:, None, :2], axis=2)))
    return gaps, radius, covered


def replacement_shapes(row, rows, owner, object_id):
    """Only same design-element identity supplies an alternative collider.

    Coverage is recomputed over render vertices and triangle centroids. Independent
    blocks must be named for that object and supported/player-solid. No proximity
    fallback. This is sampled coverage with reported cardinality.
    """
    import vmap
    import vlogic
    if not owner or not object_id or not row.get("mesh"):
        return [], None
    shapes, identifiers = [], []
    for other in rows:
        if other is row or other.get("model"):
            continue
        name = other["raw"].get("targetname", "")
        cfg = other["configuration"]
        if name and vlogic.matches(name, owner, object_id) and cfg.get("supported") and cfg.get("player"):
            shapes += other.get("collision_shapes", [])
            identifiers.append(other["id"])
    if not shapes:
        return [], None
    V, T = row["mesh"]
    P = np.vstack([V[np.unique(T)], V[T].mean(1)])
    hit = np.zeros(len(P), dtype=bool)
    for s in shapes:
        hit |= vmap.point_in(P, s, eps=-2.0)
    evidence = {"objects": identifiers, "samples": len(P), "covered": int(hit.sum()), "ratio": float(hit.mean())}
    return (shapes if hit.all() else []), evidence


def check(c, md, design):
    import vlogic
    import vmap
    rep = c.rep
    rows = md.object_inventory()
    c.object_facts = rows
    requirements = {}
    for key, owner, obj, p, lv in design.objects() if design else []:
        for row in rows:
            name = row["raw"].get("targetname", "")
            if name and vlogic.matches(name, owner, obj["id"]):
                requirements[row["id"]] = (key, obj, owner)
    nmodels = 0
    for row in rows:
        if not row.get("model"):
            continue
        nmodels += 1
        conf = row["configuration"]
        key, requirement, owner = requirements.get(row["id"], (None, {}, None))
        row["use_evidence"] = {"key": key, "requirements": requirement}
        if row["parse_support"] != "rigid_lod0" or not conf["supported"]:
            rep.uncovered("A5", row["id"], row.get("parse_support") + "; " + conf.get("reason", ""))
            continue
        rep.ran("A5")
        mesh = row["mesh"]
        V, T = mesh
        planar = np.linalg.matrix_rank(V[np.unique(T)] - V[np.unique(T)].mean(0), tol=.05) < 3
        # Planar stickers/surface decoration are a geometry-backed exception. No
        # general size/name/furniture exemption, blocks=false/vault do not disable it.
        collision_required = not planar
        alternatives, association = replacement_shapes(row, rows, owner, requirement.get("id"))
        row["replacement_evidence"] = association
        if alternatives and not row.get("collision_shapes"):
            row["collision_shapes"] = alternatives
            row["collision_precision"] = "associated_blocker"
        if collision_required and (not any(conf.get(k) for k in ("player", "world", "physics_objects")) or
                                   not row.get("collision_shapes")) and not alternatives:
            rep.add("A5", f"有形物件 {row['id']} 无有效碰撞", "有形且能使用碰撞的物件默认有碰撞。",
                    "选择支持的碰撞实现；已有独立阻挡须建立对象关联并复算覆盖。", key=key, where=row["origin"],
                    entity={"model": row["model"], "class": row["raw"].get("classname")})
        if requirement.get("blocks") is True and conf.get("player") is False:
            rep.add("A5", f"{key} 要求挡玩家但有效配置不挡玩家", "有 PHY 不代表挡玩家，碎屑碰撞组另有语义。", "修正对应对象的碰撞配置。", key=key)
        if conf.get("physics_objects") is None:
            rep.uncovered("A5", row["id"], "碎屑对相关物理对象的碰撞组细分未覆盖")
        if requirement.get("breakable"):
            if conf.get("breakable_config") is False:
                rep.add("A5", f"{key} 要求破坏但配置明确不可破", "声明不能代替破坏实现。", "实现并验证破坏机制。", key=key)
            elif conf.get("breakable_config") is None:
                rep.uncovered("A5", row["id"], "破坏要求缺静态能力证据")
        if conf.get("physical_entity") or conf.get("breakable_config") or conf.get("pickup_config"):
            rep.runtime("A7", row["id"], "打飞/解冻/破坏/拾取及 AI 使用仍需运行证据")
        if row.get("collision_shapes") and not planar:
            rep.ran("A6")
            gaps, radius, samples = surface_gaps(mesh, row["collision_shapes"], float(c.dec("ground_snap_tol_u")))
            row["surface_sample_radius_u"] = radius
            if gaps:
                rep.add("A6", f"{row['id']} 可见局部台面上方被本体碰撞盖住", "整盒碰撞会令玩家悬在可见台面上方。",
                        "台面、高背板等分开建碰撞，保留合理台面摆件。", key=key,
                        where=[*gaps[0]["xy"], gaps[0]["visible_z"]], extra={"samples": gaps[:8], "sample_radius_u": radius})
            if not samples:
                rep.uncovered("A6", row["id"], "缺可判定的闭合局部承载表面或超过采样支持范围")
            if row["collision_precision"] == "hull_configured":
                rep.uncovered("A6", row["id"], "hull/AABB 是已配置回退，不能代替精确 PHY 表面证据")
        elif collision_required:
            rep.uncovered("A6", row["id"], "缺可用碰撞几何，无法比较表面")
    if not nmodels:
        for cid in ("A5", "A6", "A7"):
            rep.inapplicable(cid, "完整 BSP 实体/static prop 母表无模型对象")


def public_facts(rows):
    """Persist raw mother table and independently measured geometry provenance."""
    from closure import digest
    out = []
    for row in rows:
        rec = {k: v for k, v in row.items() if k not in ("entity", "rotation", "shape", "mesh", "phy_shapes", "hull_fallback", "collision_shapes")}
        rec["geometry"] = {}
        for field in ("phy_shapes", "hull_fallback", "collision_shapes"):
            rec["geometry"][field] = [{"planes": s.planes, "lo": s.lo, "hi": s.hi} for s in row.get(field, [])]
        if row.get("mesh"):
            V, T = row["mesh"]
            rec["geometry"]["visible_mesh"] = {"vertices": len(V), "triangles": len(T),
                                                  "sha256": digest(V.tobytes() + T.tobytes())}
        out.append(rec)
    return out
