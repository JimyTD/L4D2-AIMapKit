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


def model_provenance(detail):
    """Classify the actual resolver source, never model names or path prefixes.

    The existing archive label does not authenticate Valve authorship; it does
    establish that the selected resource came from the configured game archive.
    """
    kind = (detail or {}).get("kind")
    if kind == "game_archive_source_unconfirmed":
        return "stock_archive"
    if kind in ("BSP", "development_raw"):
        return "project"
    return "unknown"


def card_topology(mesh):
    """Weld render seams, count open edges and reject any closed component.

    Opposite-facing duplicate card triangles are one geometric face. Components
    share edges, so touching a card at one vertex cannot hide a closed trunk.
    """
    V, T = mesh
    _, weld = np.unique(np.round(V, 5), axis=0, return_inverse=True)
    faces = np.unique(np.sort(weld[T], axis=1), axis=0)
    faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2])]
    parents = list(range(len(faces)))
    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    edges = {}
    for i, face in enumerate(faces):
        for a, b in ((face[0], face[1]), (face[1], face[2]), (face[0], face[2])):
            ids = edges.setdefault((int(a), int(b)), [])
            if ids:
                parents[root(i)] = root(ids[0])
            ids.append(i)
    components = {root(i) for i in range(len(faces))}
    nonclosed = {root(ids[0]) for ids in edges.values() if len(ids) != 2}
    # Peel boundary faces: an open card sharing an edge with a closed trunk must
    # not make the trunk disappear into an apparently open whole component.
    from collections import deque
    counts = {edge: len(ids) for edge, ids in edges.items()}
    face_edges = [[] for _ in faces]
    for edge, ids in edges.items():
        for i in ids:
            face_edges[i].append(edge)
    active = set(range(len(faces)))
    queue = deque(ids[0] for ids in edges.values() if len(ids) == 1)
    while queue:
        i = queue.popleft()
        if i not in active:
            continue
        active.remove(i)
        for edge in face_edges[i]:
            counts[edge] -= 1
            if counts[edge] == 1:
                queue.extend(j for j in edges[edge] if j in active)
    return {"open_edges": sum(len(ids) == 1 for ids in edges.values()),
            "closed_components": len(components - nonclosed), "components": len(components),
            "closed_core_faces": len(active), "weld_decimals": 5, "faces": len(faces),
            # a foliage card set is flat: a bench or crate has real thickness and must not pass as cards
            "thickness_units": float(np.ptp(np.round(V, 5), axis=0).min()) if len(V) else 0.0}


def foliage_evidence(content, mi, skin):
    """Confirm alpha parameters for every rendered triangle's selected skin slot.

    A model that ships a collision model (PHY) is meant to block players, so it never counts as
    foliage cards even when all its materials are alpha tested (e.g. props_urban/bench001)."""
    from pathlib import PurePosixPath
    from srctools.vmt import Material
    from srctools.filesys import VirtualFileSystem
    cache = mi.setdefault("foliage_evidence_cache", {})
    if skin in cache:
        return cache[skin]
    phy_present = mi.get("phy_present", bool(mi.get("pieces")))
    evidence = {"eligible": False, "materials": [], "reason": None, "phy_present": phy_present}
    cache[skin] = evidence
    mesh, slots, skins = mi.get("mesh"), mi.get("mesh_material_slots"), mi.get("material_skins", [])
    if mesh is None or slots is None or not len(mesh[1]) or len(slots) != len(mesh[1]) or not 0 <= skin < len(skins):
        evidence["reason"] = "默认渲染三角面与所选 skin 材质映射无法确认"
        return evidence
    evidence.update(card_topology(mesh))
    for slot in np.unique(slots):
        rec = {"slot": int(slot), "path": None, "alpha": False}
        evidence["materials"].append(rec)
        if not 0 <= slot < len(skins[skin]):
            evidence["reason"] = "渲染三角面材质槽无法确认"
            continue
        tex = skins[skin][slot]
        for folder in mi.get("material_folders", []):
            path = str(PurePosixPath("materials", folder, tex).with_suffix(".vmt")).lower()
            data = content.read(path)
            if data:
                rec["path"] = path
                break
        else:
            evidence["reason"] = "渲染材质缺失，不能证明纯枝叶"
            continue
        try:
            mat = Material.parse(data.decode("utf-8-sig").splitlines(keepends=True), path)
            # Read includes through the same map/game resolver; retain their input
            # fingerprints. apply_patches supplies the library's recursion bound.
            files, todo = {path: data}, [mat]
            while todo:
                item = todo.pop()
                if item.shader.casefold() == "patch":
                    include = item["include"].replace("\\", "/").lower()
                    if include not in files:
                        incdata = content.read(include)
                        if not incdata:
                            raise ValueError("patch include 缺失")
                        files[include] = incdata
                        todo.append(Material.parse(incdata.decode("utf-8-sig").splitlines(keepends=True), include))
            mat = mat.apply_patches(VirtualFileSystem(files))
            for flag in ("$alphatest", "$translucent"):
                rec[flag] = str(mat.get(flag, "0"))
            rec["alpha"] = any(float(rec[flag]) != 0 for flag in ("$alphatest", "$translucent"))
        except Exception as exc:
            rec["reason"] = f"材质参数无法确认：{type(exc).__name__}: {exc}"
            evidence["reason"] = rec["reason"]
    evidence["eligible"] = (not evidence["reason"] and bool(evidence["materials"])
                            and all(m["alpha"] for m in evidence["materials"])
                            and not phy_present
                            and evidence["open_edges"] > 0 and evidence["closed_components"] == 0
                            and evidence["closed_core_faces"] == 0)
    return evidence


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
        if cls == "prop_physics_multiplayer" and int(number(r, "physicsmode")) != 1:
            out.update(supported=False, reason="multiplayer physicsmode 自动/非实心模式的运行碰撞未覆盖")
            return out
        out.update(collision_mode=6, player=not bool(f & (4 | 4096)), world=True,
                   physics_objects={"debris": False, "other": True} if f & (4 | 4096) else True,
                   initial_frozen=bool(f & 8) or number(r, "damagetoenablemotion") > 0 or number(r, "forcetoenablemotion") > 0,
                   pickup_config=False if f & 512 else None, pickup_not_prevented=not bool(f & 512))
    elif cls in ("prop_door_rotating", "prop_door_rotating_checkpoint"):
        out.update(collision_mode=6, player=True, world=True, physics_objects=True,
                   breakable_config=False if f & 524288 else None, pickup_config=False,
                   evidence="base.fgd prop_door_rotating；开局转角/门通行另由 D1 核验")
    elif cls == "func_door_rotating":
        out.update(collision_mode="brush", player=True, world=True, physics_objects=True,
                   breakable_config=False, pickup_config=False, physical_entity=False,
                   evidence="base.fgd func_door_rotating；转门按实心笔刷处理，开局转角与通行另由 D1 核验")
    elif cls == "func_illusionary":
        out.update(collision_mode=None, player=False, world=False, physics_objects=False,
                   breakable_config=False, pickup_config=False, physical_entity=False,
                   evidence="base.fgd func_illusionary；只画不挡，任何碰撞要求都不该落在它身上")
    elif cls == "func_nav_blocker":
        out.update(collision_mode=None, player=False, world=False, physics_objects=False,
                   breakable_config=False, pickup_config=False, physical_entity=False,
                   evidence="base.fgd func_nav_blocker；只切 AI 导航，不做碰撞")
    elif cls == "info_target" or (cls.startswith("weapon_") and cls.endswith("_spawn")):
        out.update(collision_mode=None, player=False, world=False, physics_objects=False,
                   breakable_config=False, pickup_config=False, physical_entity=False,
                   evidence="base.fgd info_target / weapon_spawn；点实体没有几何和碰撞，刷点是否落地另由 S2 核验")
    elif cls in ("worldspawn", "func_detail", "func_brush", "func_breakable", "func_door", "func_movelinear", "func_tracktrain", "func_button"):
        enabled = not (cls == "func_movelinear" and f & 8) and not (cls == "func_door" and f & 4)
        if cls == "func_brush":
            solidity = int(number(r, "solidity", 1))
            if solidity not in (0, 1, 2) or r.get("excludednpc") or number(r, "invert_exclusion"):
                out.update(supported=False, reason="未知 brush solidity 或 NPC 碰撞排除配置")
                return out
            enabled = solidity == 2 or (solidity == 0 and not number(r, "startdisabled"))
        out.update(collision_mode="brush", player=enabled, world=enabled, physics_objects=enabled,
                   breakable_config=number(r, "health") > 0 if cls == "func_breakable" else False, pickup_config=False)
    elif cls == "env_player_blocker":
        enabled = int(number(r, "initialstate", 1)) != 0 and int(number(r, "blocktype")) in (0, 1, 4)
        out.update(collision_mode="blocker", player=enabled, world=False, physics_objects=False,
                   breakable_config=False, pickup_config=False)
    elif cls in ("trigger_multiple", "trigger_once", "trigger_hurt", "trigger_push", "trigger_finale", "info_changelevel"):
        out.update(collision_mode="trigger", player=False, world=False, physics_objects=False,
                   breakable_config=False, pickup_config=False,
                   evidence="base.fgd Trigger/TriggerOnce/TriggerMultiple；left4dead2.fgd info_changelevel Disable Touch；触及体不是阻挡体，BSP brush contents 不代替实体碰撞模式")
    else:
        out.update(supported=False, reason="实体类碰撞/能力语义不在本批支持范围")
    if r.get("collisiongroup") not in (None, "", "0") or r.get("overridescript") or r.get("parentname"):
        out.update(supported=False, reason="碰撞组覆盖、物理覆盖脚本或父子运行变换未覆盖")
    return out


def populate(md, row):
    import vmap
    try:
        row["configuration"] = configuration(row["raw"])
    except (ValueError, TypeError) as exc:
        row["configuration"] = {"supported": False, "reason": "配置参数无法解释：" + str(exc),
                                 "player": None, "world": None, "physics_objects": None}
    row["model_source"] = None
    row["mesh"], row["phy_shapes"], row["hull_fallback"] = None, [], []
    row["phy_present"], row["parse_support"] = False, "not_model"
    if not row.get("model"):
        if row["kind"] == "brush":
            row["parse_support"] = "convex_brush" if row.get("shape") is not None else "unsupported_brush"
            row["brush_shapes"] = [row["shape"]] if row.get("shape") else []
            row["collision_shapes"] = list(row["brush_shapes"])
            if row.get("shape") and row["configuration"].get("supported"):
                cfg = row["configuration"]
                cfg["player"] = bool(cfg.get("player") and row["shape"].contents & vmap.MASK_PLAYER)
                cfg["world"] = bool(cfg.get("world") and row["shape"].contents & (vmap.C_SOLID | vmap.C_WINDOW | vmap.C_GRATE))
                cfg["physics_objects"] = cfg["world"]
        elif row["raw"].get("classname") == "env_player_blocker":
            r = row["raw"]
            lo = vmap.vec(r.get("mins") or r.get("boxmins")) + row["origin"]
            hi = vmap.vec(r.get("maxs") or r.get("boxmaxs")) + row["origin"]
            row["collision_shapes"] = [vmap.Solid(vmap.axial(lo, hi), lo, hi, vmap.C_PLAYERCLIP, {"object": row["id"]})]
            row["parse_support"] = "blocker_box"
        if row["configuration"].get("supported") and not any(row["configuration"].get(k) for k in ("player", "world", "physics_objects")):
            row["collision_shapes"] = []
        return
    mdl = row["model"]
    mi = md.content.model(mdl)
    row["model_source"] = md.content.where(mdl)
    row["model_source_detail"] = md.content.source(mdl)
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
        try:
            row["foliage_evidence"] = foliage_evidence(md.content, mi, int(number(r, "skin")))
        except (ValueError, TypeError) as exc:
            row["foliage_evidence"] = {"eligible": False, "reason": "skin 无法解释：" + str(exc)}
    src = {"object": row["id"], "model": mdl}
    if mi.get("pieces"):
        row["phy_shapes"] = vmap.model_solids(mi, row["origin"], row["rotation"], src)
    row["hull_fallback"] = vmap.model_solids(mi, row["origin"], row["rotation"], src, bbox=True)
    row["collision_shapes"] = (row["hull_fallback"] if row["configuration"].get("collision_mode") == 2 else row["phy_shapes"])
    if not any(row["configuration"].get(k) for k in ("player", "world", "physics_objects")):
        row["collision_shapes"] = []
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
        line = p.reshape(1, 3) + vmap.JITTER
        hits = vmap.axis_hits(V, T, line, 2)[0]
        z = np.unique(np.round(hits[np.isfinite(hits)], 3))
        # Ascending pairs: the second crossing is a top. Open/ambiguous mesh isn't
        # inferred from a whole-model box; leave those surfaces unsupported.
        if len(z) % 2 or not len(z):
            continue
        # Only the exposed upper surface at this XY is a standing/table surface.
        # Drawer interiors/undersides beneath another visible surface aren't it.
        # This is local XY, never a model-wide highest point or AABB comparison.
        tops = z[-1:]
        if np.min(np.abs(tops - p[2])) > .1:
            continue
        covered += 1
        for s in shapes:
            spans = vmap.solid_spans(s, p.reshape(1, 3), 2)[0]
            for lo, hi in spans:
                if lo <= p[2] + tolerance and hi >= p[2] - tolerance and hi > p[2] + tolerance:
                    gaps.append({"xy": line[0, :2].tolist(), "visible_z": float(p[2]), "collision_z": float(hi)})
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
    from verify import SUPPLY_PLACEMENT_ENTITIES
    rep = c.rep
    rows = md.object_inventory()
    c.object_facts = rows
    requirements = {}
    block_groups = {}
    for key, owner, obj, p, lv in design.objects() if design else []:
        for row in rows:
            name = row["raw"].get("targetname", "")
            if name and vlogic.matches(name, owner, obj["id"]):
                requirements[row["id"]] = (key, obj, owner)
    nmodels, surfaces, runtime_objects, static_objects = 0, 0, 0, 0
    for row in rows:
        if not row.get("model"):
            key, requirement, owner = requirements.get(row["id"], (None, {}, None))
            row["use_evidence"] = {"key": key, "requirements": requirement}
            cfg = row["configuration"]
            # Raw brush objects are audited before effective collision filtering.
            # Known trigger-only brushes have no static blocking capability even
            # when compiled brush contents is SOLID. Unknown classes stay uncovered.
            brush_object = row["kind"] == "brush"
            blocker = row["raw"].get("classname") == "env_player_blocker"
            entity_candidate = row["kind"] == "entity" and not row["raw"].get("model", "").startswith("*") and (
                row["raw"].get("classname", "").startswith("prop_") or requirement.get("blocks") is True or requirement.get("breakable"))
            applicable = brush_object or blocker or entity_candidate
            if applicable:
                static_objects += 1
                rep.object_checked("A5", row["id"])
                if not cfg.get("supported"):
                    rep.uncovered("A5", row["id"], cfg.get("reason", "brush/blocker 配置未覆盖"))
                elif row["parse_support"] not in ("convex_brush", "blocker_box"):
                    rep.uncovered("A5", row["id"], "brush/blocker 真实几何未覆盖")
                elif requirement.get("blocks") is True and cfg.get("collision_mode") != "trigger":
                    group = block_groups.setdefault(key, {"ok": False, "rows": []})
                    group["rows"].append(row["id"])
                    group["ok"] = group["ok"] or bool(cfg.get("player"))
            # BSP spawners do not prove the spawned item's runtime capability.
            # Keep these omissions visible instead of reporting no pickup objects.
            if row["kind"] == "entity" and row["raw"].get("classname") in SUPPLY_PLACEMENT_ENTITIES:
                runtime_objects += 1
                rep.runtime("A7", row["id"], "武器/物品刷点已存在；生成物的碰撞、物理、拾取与 AI 使用待运行，未声称配置已全验")
            if row["kind"] == "brush" and requirement.get("breakable"):
                if not cfg.get("supported"):
                    pass  # Already recorded as unsupported above.
                elif cfg.get("breakable_config") is True:
                    runtime_objects += 1
                    rep.runtime("A7", row["id"], "brush 已配置破坏，实际破坏及后续触发待运行")
                else:
                    helpers = [r for r in rows if requirements.get(r["id"], (None,))[0] == key
                               and r["configuration"].get("breakable_config") is True]
                    if helpers:
                        rep.uncovered("A5", row["id"], "存在同元素破坏辅助实体，但与本体破坏的关联/覆盖尚未证实")
                    else:
                        rep.add("A5", f"{key} 要求破坏但 brush 配置明确不可破", "声明不能代替破坏机制。", "落实可破实体或有证据的替代机制。", key=key)
            continue
        conf = row["configuration"]
        key, requirement, owner = requirements.get(row["id"], (None, {}, None))
        row["use_evidence"] = {"key": key, "requirements": requirement}
        if row["raw"].get("classname", "").lower() in SUPPLY_PLACEMENT_ENTITIES:
            # The FGD default model of a spawner is display-only: the spawner itself has no geometry
            # or collision, so A5 must not ask it to block or carry surfaces. S2 checks where it lands.
            row["use_evidence"]["spawner_display_model"] = row["model"]
            if requirement.get("blocks") is True:
                block_groups.setdefault(key, {"ok": False, "rows": []})["rows"].append(row["id"])
            runtime_objects += 1
            rep.runtime("A7", row["id"], "武器/物品刷点带 FGD 默认显示模型；刷点本体的碰撞、物理、拾取与生成物 AI 使用待运行，静态不按有形物件要求碰撞")
            continue
        nmodels += 1
        static_objects += 1
        if conf.get("physical_entity") or conf.get("breakable_config") or conf.get("pickup_config"):
            runtime_objects += 1
            rep.runtime("A7", row["id"], "打飞/解冻/破坏/拾取及 AI 使用仍需运行证据")
        if row["parse_support"] != "rigid_lod0" or not conf["supported"]:
            rep.uncovered("A5", row["id"], row.get("parse_support") + "; " + conf.get("reason", ""))
            if getattr(c, "step", "G9") in ("G6", "G7", "G9") and not row["raw"].get("classname", "").startswith("prop_door"):
                rep.uncovered("A6", row["id"], "模型网格/碰撞配置未覆盖，不能证明无承载表面或表面一致")
            continue
        rep.object_checked("A5", row["id"])
        mesh = row["mesh"]
        V, T = mesh
        planar = np.linalg.matrix_rank(V[np.unique(T)] - V[np.unique(T)].mean(0), tol=.05) < 3
        # Planar stickers/surface decoration are a geometry-backed exception. No
        # general size/name/furniture exemption, blocks=false/vault do not disable it.
        foliage = row.get("foliage_evidence", {}).get("eligible", False)
        collision_required = not planar and (not foliage or requirement.get("blocks") is True)
        if foliage and row["model"].lower() not in getattr(c, "foliage_warned", set()):
            warned = getattr(c, "foliage_warned", set())
            warned.add(row["model"].lower())
            c.foliage_warned = warned
            rep.add("A5", f"{row['id']} 纯枝叶卡片不默认要求碰撞",
                    "全部渲染三角面使用 alpha test 或半透明材质，焊接网格有开放边且没有闭合实体部分。",
                    "保持枝叶可进入；明确挡路要求仍核验本体及已关联阻挡。同一个模型只提醒一次。", severity="WARN",
                    key=key, where=row["origin"], entity={"model": row["model"]},
                    extra={"foliage_evidence": row["foliage_evidence"]})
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
        if requirement.get("blocks") is True:
            group = block_groups.setdefault(key, {"ok": False, "rows": []})
            group["rows"].append(row["id"])
            group["ok"] = group["ok"] or bool(conf.get("player")) or bool(alternatives)
        if conf.get("physics_objects") is None:
            rep.uncovered("A5", row["id"], "碎屑对相关物理对象的碰撞组细分未覆盖")
        if requirement.get("breakable"):
            if conf.get("breakable_config") is False:
                rep.add("A5", f"{key} 要求破坏但配置明确不可破", "声明不能代替破坏实现。", "实现并验证破坏机制。", key=key)
            elif conf.get("breakable_config") is None:
                rep.uncovered("A5", row["id"], "破坏要求缺静态能力证据")
        if getattr(c, "step", "G9") not in ("G6", "G7", "G9"):
            continue
        if row["raw"].get("classname", "").startswith("prop_door"):
            continue
        if row.get("collision_shapes") and not planar:
            surfaces += 1
            rep.object_checked("A6", row["id"])
            gaps, radius, samples = surface_gaps(mesh, row["collision_shapes"], float(c.dec("ground_snap_tol_u")))
            row["surface_sample_radius_u"] = radius
            source = model_provenance(row.get("model_source_detail"))
            if source == "unknown":
                rep.uncovered("A6", row["id"], "模型实际来源无法确认，表面判定未覆盖；保留采样证据")
            if gaps:
                row["surface_gap_samples"] = gaps[:8]
                if source != "unknown":
                    stock = source == "stock_archive"
                    rep.add("A6", f"{row['id']} 可见局部台面上方被本体碰撞盖住",
                            "原版简化碰撞与外观不一致，保持原版" if stock else "整盒碰撞会令玩家悬在可见台面上方。",
                            "保持原版模型，结合样点检查实际摆放。" if stock else "台面、高背板等分开建碰撞，保留合理台面摆件。",
                            key=key, severity="WARN" if stock else "FAIL",
                            where=[*gaps[0]["xy"], gaps[0]["visible_z"]],
                            extra={"samples": gaps[:8], "sample_radius_u": radius})
            if not samples:
                rep.uncovered("A6", row["id"], "缺可判定的闭合局部承载表面或超过采样支持范围")
            if row["collision_precision"] == "hull_configured":
                rep.uncovered("A6", row["id"], "hull/AABB 是已配置回退，不能代替精确 PHY 表面证据")
        elif collision_required:
            rep.uncovered("A6", row["id"], "缺可用碰撞几何，无法比较表面")
    for key, group in block_groups.items():
        if key and not group["ok"]:
            rep.add("A5", f"{key} 要求挡玩家但有效配置不挡玩家",
                    "有 PHY 不代表挡玩家；刷点、导航阻挡、info_target 这类辅助体不单独承担挡路要求。",
                    "修正本体或同元素里真正挡玩家的实体。", key=key, extra={"objects": group["rows"]})
    if not static_objects:
        rep.inapplicable("A5", "完整 BSP 实体/static prop/刷体母表无静态碰撞能力对象或明确能力要求")
    if not nmodels:
        rep.inapplicable("A6", "完整 BSP 实体/static prop 母表无模型局部承载表面")
    if not runtime_objects:
        rep.inapplicable("A7", "完整对象配置母表没有已配置物理/破坏/拾取对象；未知能力仍在 A5 未覆盖")
    if not surfaces and nmodels:
        rep.inapplicable("A6", "完整对象母表无受支持的非平面局部承载对象；解析失败仍列未覆盖")


def public_facts(rows):
    """Persist raw mother table and independently measured geometry provenance."""
    from closure import digest
    out = []
    for row in rows:
        rec = {k: v for k, v in row.items() if k not in ("entity", "rotation", "shape", "mesh", "phy_shapes", "hull_fallback", "collision_shapes", "brush_shapes")}
        rec["geometry"] = {}
        for field in ("phy_shapes", "hull_fallback", "collision_shapes", "brush_shapes"):
            rec["geometry"][field] = [{"planes": s.planes, "lo": s.lo, "hi": s.hi} for s in row.get(field, [])]
        if row.get("mesh"):
            V, T = row["mesh"]
            rec["geometry"]["visible_mesh"] = {"vertices": len(V), "triangles": len(T),
                                                  "sha256": digest(V.tobytes() + T.tobytes())}
        out.append(rec)
    return out
