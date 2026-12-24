"""Optional item evidence. The design owns the target, Kit owns the camera and requests the pixels."""

import hashlib
import fnmatch
import itertools
import json
import math
from pathlib import Path
import subprocess
import shutil
import tempfile

import numpy as np
from PIL import Image
from shapely.geometry import Point, Polygon

from project import KitError, local, root

SIZE = (960, 600)
U = 1 / .0254
TEXT_MIN_PX = 12.0
TEXT_MIN_AREA_PX2 = 144.0
TEXT_CROSS_BLDG_DIST_M = 20.0
TEXT_ROOM_MARGIN_M = 8.0


def _orient_cw(a, b, c, nout):
    """Orient triangle (a, b, c) to canonical Source CW front-facing winding (-cross(b-a, c-a) · nout >= 0)."""
    if nout is not None and float(np.dot(-np.cross(b - a, c - a), nout)) < 0:
        return (a, c, b)
    return (a, b, c)


def scene(md, patterns):
    """Feature-only visibility mesh. Entity brush faces must be transformed into map space."""
    import vmap
    from blind import _translucent
    text, opaque, materials = [], [], {}
    def marked(mat):
        return any(fnmatch.fnmatchcase(mat.lower(), p.lower()) for p in patterns)

    for ent, model in md.bsp.bmodels.items():
        world = ent['classname'] == 'worldspawn'
        matrix, origin = vmap.rot(ent['angles']), vmap.vec(ent['origin'])
        for face in model.faces:
            if not face.texinfo or len(face.edges) < 3:
                continue
            mat = face.texinfo.mat.lower()
            if marked(mat):
                dest = text
            elif mat.startswith('tools/') or _translucent(md, mat, materials):
                continue
            else:
                dest = opaque
            vertices = np.array([list(edge.a) for edge in face.edges])
            if not world:
                vertices = vertices @ matrix + origin
            c_sum = np.zeros(3)
            for i in range(1, len(vertices) - 1):
                c_sum += np.cross(vertices[i] - vertices[0], vertices[i + 1] - vertices[0])
            n_len = float(np.linalg.norm(c_sum))
            nout = (-c_sum / n_len) if n_len > 1e-9 else None
            dest.extend(_orient_cw(vertices[0], vertices[i], vertices[i + 1], nout) for i in range(1, len(vertices) - 1))
    # Decals and overlays can label an otherwise anonymous wall.
    for o in md.bsp.overlays:
        if o.texture and marked(o.texture.mat):
            org, u, v = map(lambda p: np.array(list(p)), (o.origin, o.basis_u, o.basis_v))
            a, b, c, d = [org+p.x*u+p.y*v for p in (o.uv1, o.uv2, o.uv3, o.uv4)]
            nout = np.array(list(o.normal), float)
            text.extend((_orient_cw(a, b, c, nout), _orient_cw(a, c, d, nout)))
    for ent in md.ents:
        if ent['classname'] == 'infodecal' and marked(ent['texture']):
            p = vmap.vec(ent['origin'])
            for axis in np.eye(3)*16:
                side = np.roll(axis, 1)
                # Decals carry no explicit surface normal in BSP ents: emit both sides so backface culling never drops them.
                q0, q1, q2, q3 = p - axis - side, p + axis - side, p + axis + side, p - axis + side
                text.extend(((q0, q1, q2), (q0, q2, q3), (q0, q2, q1), (q0, q3, q2)))
    models = list(md.visible_models())
    # The regular visible_models iterator excludes moving door leaves for D1. Here the
    # closed-state leaf can be the target or an occluder in front of a different target.
    for ent in md.ents:
        if ent['classname'].startswith('prop_door') and ent['model'].lower().endswith('.mdl'):
            model = md.content.model(ent['model']) or {}
            if model.get('mesh'):
                verts, tris = model['mesh']
                verts = verts @ vmap.rot(ent['angles']) + vmap.vec(ent['origin'])
                models.append({'src': {'model': ent['model']}, 'verts': verts, 'tris': tris,
                               'skin': int(ent['skin'] or 0),
                               'can_hide_text': ent['rendermode'] in ('', '0') and ent['renderamt'] in ('', '255'),
                               'lo': verts.min(0), 'hi': verts.max(0)})
    for m in models:
        info = md.content.model(m['src']['model']) or {}
        skins = info.get('material_skins', [])
        names = set(info.get('materials', []))
        for skin in skins:
            for folder in info.get('material_folders', []):
                names.update((folder.strip('/\\')+'/'+name).replace('\\','/').strip('/') for name in skin)
        if any(marked(mat) for mat in names):
            text.extend(m['verts'][m['tris']])
        elif m.get('can_hide_text'):
            from capabilities import foliage_evidence
            ev = foliage_evidence(md.content, info, m['skin'])
            if ev['materials'] and all(s.get('path') and not s.get('reason') and not s['alpha'] for s in ev['materials']):
                opaque.extend(m['verts'][m['tris']])
    return np.asarray(text,float).reshape(-1,3,3), np.asarray(opaque,float).reshape(-1,3,3), models


def _target(design, space, target):
    key, poly, base, top, sid, lv, sp = space
    st = design.structs[sid]
    floor = next(f for f in st['data']['floors'] if f['level'] == lv)
    if isinstance(target, dict) and set(target) == {'door'} and isinstance(target['door'], str):
        doors = [d for d in floor.get('doors', []) if d['id'] == target['door'] and sp['id'] in d['between']]
        if len(doors) != 1:
            raise KitError(f'{key}：补图目标门不在本房间或不唯一')
        door = doors[0]
        ends = np.asarray(door['segment_m'], float)
        z = float(door.get('sill_m', 0))
        # Include both leaves, the jamb and the area just above the lintel.
        tangent = ends[1] - ends[0]
        tangent /= np.linalg.norm(tangent)
        normal = np.array([-tangent[1], tangent[0]])
        xy = [p + n * normal for p in (ends[0] - .10*tangent, ends[1] + .10*tangent) for n in (-.20, .20)]
        if poly.distance(Point(*design.s_xy(st, *ends.mean(0)))) > .5*U:
            raise KitError(f'{key}：目标门几何不在本房间边界')
        heights = [z, min((top-base)/U, z + door['height_m'] + .30)]
    elif isinstance(target, dict) and set(target) == {'box_m'}:
        try:
            bounds = np.asarray(target['box_m'], float)
        except (ValueError, TypeError):
            raise KitError(f'{key}：box_m 需要两个三维角点') from None
        if bounds.shape != (2, 3) or not np.isfinite(bounds).all() or not (bounds[1] > bounds[0]).all():
            raise KitError(f'{key}：box_m 需要有体积的有限三维范围')
        lo, hi = bounds
        xy = list(itertools.product((lo[0], hi[0]), (lo[1], hi[1])))
        heights = [lo[2], hi[2]]
        footprint = Polygon([design.s_xy(st, *p) for p in (xy[0], xy[1], xy[3], xy[2])])
        if not poly.buffer(1).covers(footprint) or lo[2] < 0 or base+hi[2]*U > top+1:
            raise KitError(f'{key}：补图目标范围超出本房间')
    else:
        raise KitError(f'{key}：feature_target 须指定门或本房间内的 box_m')
    bounds = np.array([[*design.s_xy(st, *p), base + h*U] for p in xy for h in heights])
    if not np.isfinite(bounds).all() or heights[0] >= heights[1]:
        raise KitError(f'{key}：目标几何无效')
    return bounds


def _camera_coords(points, pose):
    yaw, pitch = np.radians([pose['yaw'], pose['pitch']])
    horizontal = np.array([math.cos(yaw), math.sin(yaw), 0.])
    side = np.array([-horizontal[1], horizontal[0], 0.])
    vertical = np.array([0., 0., 1.])
    basis = [horizontal*math.cos(pitch)-vertical*math.sin(pitch), side,
             horizontal*math.sin(pitch)+vertical*math.cos(pitch)]
    return (points - pose['pos']) @ np.array(basis).T


def _planes(coords, aspect, fov=90.):
    # Positive values are inside each half-space.
    depth, side, up = coords.T
    extent = depth*math.tan(math.radians(fov/2))
    return np.stack([depth, extent+side, extent-side, extent/aspect+up, extent/aspect-up], axis=-1)


def _target_probes(bounds, pose):
    # Four vertical edges in XY product order. Trace to the middle and four quarters of
    # the target face facing the camera, not through the target to its far side.
    faces = [bounds[[a*2, b*2, b*2+1, a*2+1]] for a, b in ((0, 1), (2, 3), (0, 2), (1, 3))]
    face = min(faces, key=lambda f: np.linalg.norm(f.mean(0)-pose['pos']))
    mid = face.mean(0)
    return np.vstack([mid, mid+.7*(face-mid)])


def cameras(design, entry, sizes, projection, scene=None):
    spaces = {s[0]: s for s in design.spaces()}
    result = {}
    for key, row in projection.items():
        for item in row['items']:
            if 'feature_target' not in item:
                continue
            token = (key, item['id'])
            if token in result:
                raise KitError(f'{key}：补图比对项编号重复')
            bounds = _target(design, spaces[key], item['feature_target'])
            original = entry[key]
            w, h = sizes[key]
            # KIT-U35: allow supplementary view whenever the target is not fully inside the entry frustum,
            # OR spans < 32 px on either axis in the entry shot, OR its entry-camera sightline is occluded.
            orig_coords = _camera_coords(bounds, original)
            orig_planes = _planes(orig_coords, w / h, original['fov'])
            all_inside = bool((orig_planes > 1e-5).all())
            orig_span = (
                np.ptp(orig_coords[:, 1:] / np.maximum(orig_coords[:, :1], 1e-6), axis=0)
                * w / (2 * math.tan(math.radians(original['fov'] / 2)))
            ) if all_inside else np.zeros(2)
            big_enough = bool(all_inside and (orig_span >= 32).all())
            orig_blocked = False
            if all_inside and big_enough and scene is not None:
                _, occ_tris, sc_models = scene
                orig_blocked = _sight_blocked(original, bounds, occ_tris, sc_models)
            if all_inside and big_enough and not orig_blocked:
                raise KitError(f'{key}/{item["id"]}：目标已在进门图画幅内清晰可见，无需补图')
            centre = bounds.mean(axis=0)
            eye = np.array(original['pos'])
            inside = spaces[key][1].representative_point()
            d_eye = eye[:2] - centre[:2]
            d_in = np.array([inside.x, inside.y]) - centre[:2]
            directions = [d_eye, d_in]
            radius = np.linalg.norm(bounds-centre, axis=1).max()
            candidates = [eye]
            for direction in directions:
                length = np.linalg.norm(direction)
                if length > .01:
                    heading = math.atan2(direction[1], direction[0])
                    for scale in (2., 2.5, 3., 4., 6.):
                        for angle in (0, 10, -10, 20, -20, 35, -35):
                            a = heading+math.radians(angle)
                            xy = centre[:2]+scale*radius*np.array([math.cos(a), math.sin(a)])
                            candidates.append(np.r_[xy, eye[2]])
            # KIT-U39: append closer scales (1.2, 1.5) and reverse/orthogonal directions after legacy candidates
            # so existing valid camera picks remain stable while tight rooms / text-avoidance gain clean angles.
            for direction in directions:
                length = np.linalg.norm(direction)
                if length > .01:
                    heading = math.atan2(direction[1], direction[0])
                    for scale in (1.2, 1.5):
                        for angle in (0, 10, -10, 20, -20, 35, -35):
                            a = heading + math.radians(angle)
                            xy = centre[:2] + scale * radius * np.array([math.cos(a), math.sin(a)])
                            candidates.append(np.r_[xy, eye[2]])
            extra_dirs = []
            if np.linalg.norm(d_eye) > .01:
                extra_dirs.extend([-d_eye, np.array([-d_eye[1], d_eye[0]]), np.array([d_eye[1], -d_eye[0]])])
            for direction in extra_dirs:
                heading = math.atan2(direction[1], direction[0])
                for scale in (1.2, 1.5, 2., 2.5, 3., 4.):
                    for angle in (0, 15, -15, 30, -30):
                        a = heading + math.radians(angle)
                        xy = centre[:2] + scale * radius * np.array([math.cos(a), math.sin(a)])
                        candidates.append(np.r_[xy, eye[2]])
            n_blocked = 0
            n_text = 0
            room_poly = spaces[key][1]
            for pos in candidates:
                if not room_poly.contains(Point(*pos[:2])):
                    continue
                dx, dy, dz = centre-pos
                pose = {'pos': np.round(pos, 4).tolist(), 'yaw': round(math.degrees(math.atan2(dy, dx)), 4),
                        'pitch': round(-math.degrees(math.atan2(dz, math.hypot(dx, dy))), 4), 'fov': 90.}
                coords = _camera_coords(bounds, pose)
                # At least 32 pixels across both dimensions of the full target on the output.
                accepted = False
                for fov in (45., 60., 90.):
                    pose['fov'] = fov
                    span = np.ptp(coords[:,1:]/np.maximum(coords[:,:1], 1e-6), axis=0)*SIZE[0]/(2*math.tan(math.radians(fov/2)))
                    if not (_planes(coords, SIZE[0]/SIZE[1], fov) > 1).all() or not (span >= 32).all():
                        continue
                    if scene is not None:
                        try:
                            check_sight(pose, bounds, *scene, room_poly=room_poly)
                        except KitError as e:
                            msg = str(e)
                            if '文字' in msg:
                                n_text += 1
                            else:
                                n_blocked += 1
                            continue
                    result[token] = (pose, bounds)
                    accepted = True
                    break
                if accepted:
                    break
            else:
                if n_text and n_blocked:
                    reason = f'{n_text} 个清晰机位因画幅含可见文字被拒，{n_blocked} 个机位视线被遮挡'
                elif n_text:
                    reason = f'{n_text} 个清晰机位因画幅含可见文字被拒（不能匿名交题）'
                elif n_blocked:
                    reason = f'{n_blocked} 个机位到目标的视线被遮挡'
                else:
                    reason = '目标不能完整入画'
                raise KitError(f'{key}/{item["id"]}：没有通过核验的补充机位（{reason}）')
    return result


def _clipped_triangle(coords, fov, far=None):
    """Clip in camera space before perspective division (including triangles crossing the eye)."""
    poly = list(coords)
    aspect = SIZE[0]/SIZE[1]
    extent = math.tan(math.radians(fov/2))
    planes = [([1, 0, 0], -1e-5), ([extent, 1, 0], 0), ([extent, -1, 0], 0),
              ([extent/aspect, 0, 1], 0), ([extent/aspect, 0, -1], 0)]
    if far is not None:
        planes.append(([-1, 0, 0], far))
    for normal, offset in planes:
        result = []
        for a, b in zip(poly[-1:]+poly[:-1], poly):
            x, y = np.dot(a, normal)+offset, np.dot(b, normal)+offset
            if (x >= 0) != (y >= 0):
                result.append(a+(b-a)*x/(x-y))
            if y >= 0:
                result.append(b)
        poly = result
    return np.array(poly)


def _text_in_frame(pose, text, occ, room_poly=None):
    """Conservative occlusion proof with KIT-U39 readability boundaries:
    1) Backface culling (Source CW front-facing triangles only);
    2) Cross-building distant outdoor filter (dist > 20 m AND outside room_poly buffered by 8 m);
    3) Minimum readable screen projection on merged unoccluded polygons (min(w, h) >= 12 px and area >= 144 px^2).
    Strictly preserves all readable indoor/same-room signage (<= 20 m or inside room+8 m)."""
    from shapely.ops import unary_union
    if not len(text):
        return False
    aspect = SIZE[0]/SIZE[1]
    extent = math.tan(math.radians(pose['fov'] / 2))
    room_buf = room_poly.buffer(TEXT_ROOM_MARGIN_M * U) if room_poly is not None else None

    def visible_triangles(tris):
        coords = _camera_coords(tris.reshape(-1, 3), pose).reshape(-1, 3, 3)
        planes = _planes(coords.reshape(-1, 3), aspect, pose['fov']).reshape(-1, 3, 5)
        mask = (planes.max(axis=1) >= 0).all(axis=1)
        return coords[mask], mask

    texts, text_mask = visible_triangles(text)
    if not len(texts):
        return False
    texts_world = text[text_mask]
    blockers, _ = visible_triangles(occ)
    visible_rems = []
    for tri, wtri in zip(texts, texts_world):
        # 1) Backface culling: in right-handed camera space [forward, left, up], Source CW front normal is
        #    -cross(v1-v0, v2-v0); facing camera (vector -tri.mean(0)) iff cross(v1-v0, v2-v0) · tri.mean(0) > 0.
        if float(np.dot(np.cross(tri[1] - tri[0], tri[2] - tri[0]), tri.mean(0))) <= 0.0:
            continue
        clipped = _clipped_triangle(tri, pose['fov'])
        if len(clipped) < 3:
            continue
        # 2) Cross-building distant outdoor text filter (> 20 m AND outside this room + 8 m margin)
        dist_m = float(clipped[:, 0].min()) / U
        if room_buf is not None and dist_m > TEXT_CROSS_BLDG_DIST_M:
            wctr = wtri.mean(0)
            if not room_buf.contains(Point(float(wctr[0]), float(wctr[1]))):
                continue
        uv = clipped[:, 1:]/clipped[:, :1]
        region = Polygon(uv)
        if region.area == 0:
            continue
        far = clipped[:,0].min()-.5
        near = blockers[blockers[:,:,0].min(1) < far]
        # Reject triangles outside this text's projected bounding box before clipping.
        lo, hi = uv.min(0), uv.max(0)
        z = near[:,:,0]
        near = near[((near[:,:,1:] >= lo*z[:,:,None]).any(1) & (near[:,:,1:] <= hi*z[:,:,None]).any(1)).all(1)]
        covers = []
        for other in near:
            face = _clipped_triangle(other, pose['fov'], far)
            if len(face) >= 3:
                p = Polygon(face[:,1:]/face[:,:1])
                if p.area and p.is_valid:
                    covers.append(p)
        rem = region.difference(unary_union(covers)) if covers else region
        if not rem.is_empty and rem.area > 1e-12:
            visible_rems.append(rem)
    if not visible_rems:
        return False
    # 3) Evaluate merged unoccluded polygons so a 2-triangle sign is measured as one sign, not halved.
    merged = unary_union(visible_rems)
    geoms = list(merged.geoms) if hasattr(merged, 'geoms') else [merged]
    uv_w = 2.0 * extent
    uv_h = 2.0 * extent / aspect
    uv_area_full = uv_w * uv_h
    px_area_full = float(SIZE[0] * SIZE[1])
    for g in geoms:
        if g.is_empty or g.area <= 1e-12:
            continue
        min_u, min_v, max_u, max_v = g.bounds
        px_w = (max_u - min_u) / uv_w * SIZE[0]
        px_h = (max_v - min_v) / uv_h * SIZE[1]
        px_area = g.area / uv_area_full * px_area_full
        if min(px_w, px_h) >= TEXT_MIN_PX and px_area >= TEXT_MIN_AREA_PX2:
            return True
    return False


def _sight_blocked(pose, bounds, occ, models) -> bool:
    from blind import _hits
    origin = np.array(pose['pos'])
    # Use the near target face, not a ray through a closed door to its centre.
    probes = _target_probes(bounds, pose)
    rays = probes-origin
    lengths = np.linalg.norm(rays, axis=1)
    directions = rays/np.maximum(lengths[:, None], 1e-9)
    lo, hi = np.minimum(origin, bounds.min(0))-1, np.maximum(origin, bounds.max(0))+1
    occluders = [occ[(occ.max(1)>=lo).all(1) & (occ.min(1)<=hi).all(1)]] if len(occ) else []
    for m in models:
        if np.all(m['hi']>=lo) and np.all(m['lo']<=hi):
            occluders.append(m['verts'][m['tris']])
    if not occluders:
        return False
    merged = np.concatenate(occluders)
    if not len(merged):
        return False
    return bool(np.any(_hits(origin, directions, merged) < lengths-1))


def check_sight(pose, bounds, text, occ, models, room_poly=None):
    if _sight_blocked(pose, bounds, occ, models):
        raise KitError('补充机位到目标的视线被遮挡')
    if _text_in_frame(pose, text, occ, room_poly=room_poly):
        raise KitError('补充机位画幅可能包含可见文字材质，不能匿名交题')


def render(md, visual, level, cams):
    """Only the locally selected renderer supplies pixels. No submitted feature image/path is consumed."""
    command = local().get('blind_feature_renderer')
    if not isinstance(command, list) or not command or not all(isinstance(s, str) and s for s in command) or not Path(command[0]).is_absolute():
        raise KitError('在本机 kit.local.json 配置 blind_feature_renderer（可信渲染命令参数列表）')
    if md is None or visual.get('unresolved'):
        raise KitError('补充机位需要可读的当前 BSP 和完整画面指纹')
    with tempfile.TemporaryDirectory(prefix='kit_feature_') as tmp:
        folder = Path(tmp)
        # The renderer reads an immutable copy of the same visual revision checked by Kit.
        import vmap
        bsp = folder/md.path.name
        shutil.copyfile(md.path, bsp)
        snapshot = vmap.visual_sha(vmap.MapData(bsp))
        if snapshot != visual:
            raise KitError('补图渲染前 BSP 或可见材质已变更')
        rendered, jobs = {}, []
        poses = {}
        for token, (pose, bounds) in cams.items():
            key = json.dumps(pose, sort_keys=True)
            if key not in poses:
                poses[key] = len(jobs)
                jobs.append({'pose': pose, 'output': str(folder/f'{len(jobs)}.png')})
            rendered[token] = poses[key]
        req = folder/'request.json'
        req.write_text(json.dumps({'bsp': str(bsp), 'visual_sha': visual['visual_sha'], 'level': level,
                                   'size': SIZE, 'views': jobs}), encoding='utf-8')
        try:
            subprocess.run([*command, str(req)], cwd=root(), check=True, stdout=subprocess.DEVNULL)
            pictures = []
            for job in jobs:
                with Image.open(job['output']) as im:
                    if im.format != 'PNG' or im.size != SIZE:
                        raise KitError('补图渲染器须返回指定画幅的 PNG')
                    pictures.append(Image.frombytes('RGB', SIZE, im.convert('RGB').tobytes()))
        except (OSError, subprocess.CalledProcessError) as e:
            raise KitError(f'本机补图渲染失败：{e}') from e
    return {token: pictures[i] for token, i in rendered.items()}


def filename(group, question):
    return hashlib.sha256(f"feature/{group['image']}/{question['id']}".encode()).hexdigest()[:20]+'.png'


def binding(group, question):
    if group['key'] is not None:
        return group['key'], question['item']
    own = next(q for q in group['questions'] if q['correct'] == 'same')
    return group['canary_of'], own['item']
