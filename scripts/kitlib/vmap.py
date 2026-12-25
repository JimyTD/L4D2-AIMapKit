"""The final compiled map as kit verify sees it: collision solids, entities, wiring, compile log, resources.

kit verify reads only what the game reads (the BSP and the files it packs or the game ships), the VMF the
BSP was compiled from (for freshness and for prop_static entries vbsp may have dropped), and the compile log.
It never reads a generator's code or intermediate data.

Geometry facts used here (checked on the installed game, 2026-11):
  - A BSP brush is the intersection of its sides' half-spaces n.p <= d; vbsp adds the axial bevel planes, so a
    box intersects a brush exactly when, for every side, the box's lowest point along n is below d. This is how
    the engine traces player boxes.
  - A brush entity's model is stored in the entity's own frame; the engine places it with the entity's origin
    and angles at run time (a func_button with angles 0 -155 0 has axis-aligned planes in the BSP).
  - Model collision is the .phy file: one or more convex pieces, vertices in metres, axes (x, -z, y) relative to
    the model; a model without .phy has no collision unless solidity is "bounding box".
  - What the player sees of a model is its render mesh: vertices in the .vvd (LOD 0, after the fixup table),
    triangles in the .dx90.vtx, mapped through the .mdl's body parts (model vertexindex / 48 + mesh vertexoffset
    + the strip group vertex's origMeshVertID). Collision and mesh are separate: a crate's .phy can sit higher
    than its mesh, and a decoration with solid 0 has a mesh and no collision at all.
  - Face winding in the BSP is clockwise seen from the front, so the outward normal is minus the winding normal.
"""

from __future__ import annotations

import hashlib
import math
import re
import struct
from functools import lru_cache
from pathlib import Path

import numpy as np

from project import KitError, game_dir

CONTENT = ("update", "left4dead2_dlc3", "left4dead2_dlc2", "left4dead2_dlc1", "left4dead2")
EPS = 0.05

# contents bits (public/bspflags.h)
C_SOLID, C_WINDOW, C_GRATE, C_PLAYERCLIP, C_MOVEABLE, C_DETAIL, C_MONSTER, C_TRANSLUCENT = 0x1, 0x2, 0x8, 0x10000, 0x4000, 0x8000000, 0x2000000, 0x10000000
MASK_PLAYER = C_SOLID | C_WINDOW | C_GRATE | C_PLAYERCLIP  # MASK_PLAYERSOLID without monsters
MASK_SIGHT = C_SOLID | C_WINDOW | C_GRATE | C_MOVEABLE     # what a +use trace is stopped by (no player clip)
DISP_INFO_FLAG_NO_PHYSICS_COLL = 0x40000000
DISP_INFO_FLAG_NO_HULL_COLL = 0x20000000
DISP_INFO_FLAG_NO_RAY_COLL = 0x10000000
SURF_SKY2D, SURF_SKY, SURF_TRANS, SURF_NODRAW = 0x2, 0x4, 0x10, 0x80

# brush entities that never collide with a player
NONSOLID_BRUSH = ("trigger_", "func_illusionary", "func_areaportal", "func_occluder", "func_precipitation",
                  "func_dustmotes", "func_dustcloud", "func_smokevolume", "env_", "info_", "logic_", "func_nav_",
                  "func_playerinfected_clip", "func_ladder", "func_simpleladder", "func_viscluster", "func_lod")


def need_srctools():
    try:
        import srctools  # noqa: F401
        import scipy  # noqa: F401
    except ImportError:
        raise KitError("kit verify 需要 srctools 和 scipy：用 kit.local.json 里的 python 运行（kit doctor 的依赖清单）") from None


def rot(angles: str | tuple) -> np.ndarray:
    """3x3 matrix M with world = local @ M (srctools convention, pitch yaw roll in degrees)."""
    from srctools.math import Angle, Matrix
    if isinstance(angles, str):
        p = [float(x) for x in (angles.split() + ["0", "0", "0"])[:3]] if angles.strip() else [0, 0, 0]
    else:
        p = list(angles)
    m = Matrix.from_angle(Angle(*p))
    return np.array([[m[i, j] for j in range(3)] for i in range(3)])


def vec(s, default=(0.0, 0.0, 0.0)):
    try:
        v = [float(x) for x in str(s).split()]
        return np.array(v[:3]) if len(v) >= 3 else np.array(default, float)
    except ValueError:
        return np.array(default, float)


class Solid:
    """One convex collision piece in world space: planes (n, d) with inside n.p <= d, and its AABB."""
    __slots__ = ("planes", "lo", "hi", "contents", "src", "verts", "group", "idx")

    def __init__(self, planes, lo, hi, contents, src, verts=None, group=None):
        self.planes = np.asarray(planes, float)
        self.lo, self.hi = np.asarray(lo, float), np.asarray(hi, float)
        self.contents, self.src, self.verts, self.group = contents, src, verts, group
        self.idx = -1

    def vertices(self):
        if self.verts is None:
            self.verts = plane_vertices(self.planes)
        return self.verts

    def moved(self, M, t):
        """This solid moved by world' = world @ M + t (used for movers at their other stops)."""
        n = self.planes[:, :3] @ M
        v = self.vertices() @ M + t
        d = self.planes[:, 3] + n @ t
        lo, hi = v.min(0), v.max(0)
        P = np.vstack([np.c_[n, d], axial(lo, hi)])
        return Solid(P, lo, hi, self.contents, self.src, v, self.group)


class DispMesh:
    """One displacement surface in world space: lightweight triangle mesh with player/sight collision flags."""
    __slots__ = ("verts", "tris", "lo", "hi", "contents", "flags", "player_coll", "sight_coll", "src", "group", "idx")

    def __init__(self, verts, tris, lo, hi, contents, flags, player_coll, sight_coll, src):
        self.verts = np.asarray(verts, float)
        self.tris = np.asarray(tris, np.int64)
        self.lo, self.hi = np.asarray(lo, float), np.asarray(hi, float)
        self.contents = int(contents)
        self.flags = int(flags)
        self.player_coll = bool(player_coll)
        self.sight_coll = bool(sight_coll)
        self.src = src
        self.group = None
        self.idx = -1

    def has_tris_near(self, lo, hi):
        return len(near_tris(self.verts, self.tris, lo, hi)) > 0


def axial(lo, hi):
    return np.array([[1, 0, 0, hi[0]], [-1, 0, 0, -lo[0]], [0, 1, 0, hi[1]], [0, -1, 0, -lo[1]], [0, 0, 1, hi[2]], [0, 0, -1, -lo[2]]], float)


def plane_vertices(P):
    """Corners of the convex region n.p <= d (all plane triples, kept if inside)."""
    from itertools import combinations
    n, d = P[:, :3], P[:, 3]
    idx = np.array(list(combinations(range(len(P)), 3)))
    if not len(idx):
        return np.zeros((0, 3))
    A = n[idx]
    det = np.linalg.det(A)
    ok = np.abs(det) > 1e-9
    A, b = A[ok], d[idx[ok]]
    pts = np.linalg.solve(A, b[..., None])[..., 0]
    inside = np.all(pts @ n.T <= d + 0.01, axis=1)
    pts = pts[inside]
    return np.unique(np.round(pts, 3), axis=0) if len(pts) else pts


def box_hits(centers, half, s: Solid, eps=EPS):
    """Bool per center: the axis-aligned box (centre, half extents) overlaps solid s."""
    n, d = s.planes[:, :3], s.planes[:, 3]
    r = np.abs(n) @ np.asarray(half, float)
    return np.all(centers @ n.T - r < d - eps, axis=1)


def point_in(points, s: Solid, eps=EPS):
    n, d = s.planes[:, :3], s.planes[:, 3]
    return np.all(points @ n.T < d - eps, axis=1)


def _seg_hits_tris(a, b, V, T, eps=0.5):
    seg = b - a
    L = float(np.linalg.norm(seg))
    if L < 1e-6:
        return False
    lo = np.minimum(a, b) - 1.0
    hi = np.maximum(a, b) + 1.0
    tris = near_tris(V, T, lo, hi)
    if not len(tris):
        return False
    A, B, C = V[tris[:, 0]], V[tris[:, 1]], V[tris[:, 2]]
    e1 = B - A
    e2 = C - A
    pvec = np.cross(seg, e2)
    det = np.einsum("ij,ij->i", e1, pvec)
    ok = np.abs(det) > 1e-9
    if not ok.any():
        return False
    e1, e2, pvec, det, A = e1[ok], e2[ok], pvec[ok], det[ok], A[ok]
    inv_det = 1.0 / det
    tvec = a - A
    u = np.einsum("ij,ij->i", tvec, pvec) * inv_det
    ok2 = (u >= -1e-5) & (u <= 1.0 + 1e-5)
    if not ok2.any():
        return False
    e1, e2, tvec, inv_det, u = e1[ok2], e2[ok2], tvec[ok2], inv_det[ok2], u[ok2]
    qvec = np.cross(tvec, e1)
    v = np.einsum("ij,ij->i", seg, qvec) * inv_det
    t = np.einsum("ij,ij->i", e2, qvec) * inv_det
    t_eps = min(0.49, eps / L)
    return bool(((v >= -1e-5) & (u + v <= 1.0 + 1e-5) & (t >= t_eps) & (t <= 1.0 - t_eps)).any())


def seg_hits(a, b, s: Solid | DispMesh, eps=0.5):
    """Does segment a->b pass through solid s (deeper than eps)?"""
    if isinstance(s, DispMesh):
        return _seg_hits_tris(a, b, s.verts, s.tris, eps)
    t0, t1 = 0.0, 1.0
    dvec = b - a
    for nx, ny, nz, d in s.planes:
        nrm = np.array([nx, ny, nz])
        den = nrm @ dvec
        num = d - eps - nrm @ a
        if abs(den) < 1e-12:
            if num < 0:
                return False
            continue
        t = num / den
        if den < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def tris_box_overlap(tv, half):
    """Bool per triangle in tv (M, 3, 3): overlaps axis-aligned box [-half, half]."""
    if not len(tv):
        return np.zeros(0, dtype=bool)
    half = np.asarray(half, float)
    if (half <= 0).any():
        return np.zeros(len(tv), dtype=bool)
    keep = (tv.min(1) <= half).all(1) & (tv.max(1) >= -half).all(1)
    if not keep.any():
        return keep
    idx = np.flatnonzero(keep)
    sub = tv[idx]
    e0 = sub[:, 1] - sub[:, 0]
    e1 = sub[:, 2] - sub[:, 1]
    e2 = sub[:, 0] - sub[:, 2]
    n = np.cross(e0, sub[:, 2] - sub[:, 0])
    d = np.einsum("ij,ij->i", n, sub[:, 0])
    ok = np.abs(d) < (np.abs(n) @ half)
    edges = np.stack([e0, e1, e2], axis=1)
    for ax in range(3):
        u, v = (ax + 1) % 3, (ax + 2) % 3
        eu, ev = edges[:, :, u], edges[:, :, v]
        p = -ev[:, :, None] * sub[:, None, :, u] + eu[:, :, None] * sub[:, None, :, v]
        r = np.abs(ev) * half[u] + np.abs(eu) * half[v]
        ok &= ((p.min(2) < r) & (p.max(2) > -r)).all(1)
    out = np.zeros(len(tv), dtype=bool)
    out[idx[ok]] = True
    return out


def penetration(a: Solid, b: Solid):
    """Overlap depth of two convex solids along the best separating face normal (0 if apart). Edge-edge axes
    are not tried, so near edges the depth can be over-stated, never under-stated."""
    va, vb = a.vertices(), b.vertices()
    if not len(va) or not len(vb):
        return 0.0
    axes = np.vstack([a.planes[:, :3], b.planes[:, :3]])
    pa, pb = va @ axes.T, vb @ axes.T
    ov = np.minimum(pa.max(0) - pb.min(0), pb.max(0) - pa.min(0))
    return float(max(0.0, ov.min()))


def overlap(a, b):
    """(depth, axis) of two convex solids over their face normals: depth > 0 overlap, < 0 the gap between them."""
    va, vb = a.vertices(), b.vertices()
    if not len(va) or not len(vb):
        return -1e9, np.array([0, 0, 1.0])
    axes = np.vstack([a.planes[:, :3], b.planes[:, :3]])
    pa, pb = va @ axes.T, vb @ axes.T
    ov = np.minimum(pa.max(0) - pb.min(0), pb.max(0) - pa.min(0))
    i = int(np.argmin(ov))
    return float(ov[i]), axes[i]


def overlap_plan(a, b):
    """Overlap depth of two convex solids over their non-vertical face normals only (how far they are into each
    other side by side); thin pieces at the same height still show their real plan overlap."""
    va, vb = a.vertices(), b.vertices()
    if not len(va) or not len(vb):
        return -1e9
    axes = np.vstack([a.planes[:, :3], b.planes[:, :3]])
    axes = axes[np.abs(axes[:, 2]) < 0.7]
    if not len(axes):
        return -1e9
    pa, pb = va @ axes.T, vb @ axes.T
    return float(np.minimum(pa.max(0) - pb.min(0), pb.max(0) - pa.min(0)).min())


def top_at(s, x, y):
    """Height of the top of convex solid s above plan point (x, y), or None if (x, y) is outside it in plan."""
    n, d = s.planes[:, :3], s.planes[:, 3]
    up = n[:, 2] > 1e-6
    side = np.abs(n[:, 2]) <= 1e-6
    if (n[side, 0] * x + n[side, 1] * y > d[side] + 0.01).any():
        return None
    if not up.any():
        return None
    return float(np.min((d[up] - n[up, 0] * x - n[up, 1] * y) / n[up, 2]))


class Grid:
    """XY bucket index over solids."""

    def __init__(self, solids, cell=256.0):
        self.cell, self.b, self.solids = cell, {}, solids
        for i, s in enumerate(solids):
            s.idx = i
            for k in self._keys(s.lo, s.hi):
                self.b.setdefault(k, []).append(i)

    def _keys(self, lo, hi):
        c = self.cell
        for x in range(int(math.floor(lo[0] / c)), int(math.floor(hi[0] / c)) + 1):
            for y in range(int(math.floor(lo[1] / c)), int(math.floor(hi[1] / c)) + 1):
                yield (x, y)

    def query(self, lo, hi, mask=None, keep=None):
        out = set()
        for k in self._keys(lo, hi):
            out.update(self.b.get(k, ()))
        res = []
        for i in out:
            s = self.solids[i]
            if not ((s.lo <= hi).all() and (s.hi >= lo).all()):
                continue
            if mask is not None:
                if isinstance(s, DispMesh):
                    if mask == MASK_PLAYER and not s.player_coll:
                        continue
                    if mask == MASK_SIGHT and not s.sight_coll:
                        continue
                    if mask not in (MASK_PLAYER, MASK_SIGHT) and not (s.contents & mask):
                        continue
                elif not (s.contents & mask):
                    continue
            if keep is None or keep(s):
                res.append(s)
        return res


# ---------------------------------------------------------------- models

def parse_phy(data: bytes):
    """Convex pieces of a .phy file as point arrays in model units (inches, model axes)."""
    pieces, _ = _parse_phy_detail(data)
    return pieces


def parse_phy_stats(data: bytes):
    """Summary stats of a .phy file: {hull_count, max_hull_tris, total_phy_tris}."""
    _, stats = _parse_phy_detail(data)
    return stats


def _parse_phy_detail(data: bytes):
    hs, _, ns, _ = struct.unpack_from("<iiii", data, 0)
    off, out, total_tris, max_hull_tris = hs, [], 0, 0
    for _ in range(ns):
        size, = struct.unpack_from("<i", data, off)
        s = off + 4
        surf = s + 28 if data[s:s + 4] == b"VPHY" else s
        root, = struct.unpack_from("<i", data, surf + 32)
        stack = [surf + root]
        while stack:
            nd = stack.pop()
            right, led = struct.unpack_from("<ii", data, nd)
            if right == 0:
                L = nd + led
                pto, _, _, ntri, _ = struct.unpack_from("<iiIhh", data, L)
                ntri_i = max(0, int(ntri))
                total_tris += ntri_i
                if ntri_i > max_hull_tris:
                    max_hull_tris = ntri_i
                idx = set()
                for t in range(ntri_i):
                    for e in range(3):
                        ed, = struct.unpack_from("<I", data, L + 16 + t * 16 + 4 + e * 4)
                        idx.add(ed & 0xFFFF)
                p = np.array([struct.unpack_from("<fff", data, L + pto + i * 16) for i in sorted(idx)])
                if len(p) >= 4:
                    out.append(np.c_[p[:, 0], p[:, 2], -p[:, 1]] / 0.0254)
            else:
                stack.append(nd + 28)
                stack.append(nd + right)
        off = s + size
    return out, {"hull_count": len(out), "max_hull_tris": max_hull_tris, "total_phy_tris": total_tris}


def vtx_tris(data: bytes):
    """Triangle count of LOD 0 from a .vtx file (OptimizedModel headers)."""
    nbp, bpo = struct.unpack_from("<ii", data, 28)
    tris = 0
    for sgsize in (33, 25):
        tris, good = 0, True
        try:
            for b in range(nbp):
                bp = bpo + b * 8
                nm, mo = struct.unpack_from("<ii", data, bp)
                for m in range(nm):
                    mp = bp + mo + m * 8
                    nl, lo = struct.unpack_from("<ii", data, mp)
                    if nl < 1:
                        continue
                    lp = mp + lo
                    nmesh, mso = struct.unpack_from("<ii", data, lp)
                    for k in range(nmesh):
                        hp = lp + mso + k * 9
                        nsg, sgo = struct.unpack_from("<ii", data, hp)
                        for g in range(nsg):
                            gp = hp + sgo + g * sgsize
                            _, _, ni, _ = struct.unpack_from("<iiii", data, gp)
                            if ni < 0 or ni % 3:
                                good = False
                            tris += ni // 3
        except struct.error:
            good = False
        if good:
            return tris
    return None


def vvd_full(data: bytes):
    """LOD 0 (positions Nx3, normals Nx3, uvs Nx2) of a .vvd file (model units and axes), fixups applied."""
    if not data or data[:4] != b"IDSV":
        return None
    n0, = struct.unpack_from("<i", data, 16)
    nfix, fixoff, vstart = struct.unpack_from("<iii", data, 48)

    def block(start, num):
        return np.frombuffer(data, dtype=np.float32, count=num * 12, offset=vstart + start * 48).reshape(num, 12)
    if not nfix:
        arr = block(0, n0)
    else:
        out = [block(src, num) for lod, src, num in (struct.unpack_from("<iii", data, fixoff + i * 12) for i in range(nfix)) if lod >= 0]
        arr = np.vstack(out) if out else np.zeros((0, 12), dtype=np.float32)
    return arr[:, 4:7].astype(float), arr[:, 7:10].astype(float), arr[:, 10:12].astype(float)


def vvd_verts(data: bytes):
    """LOD 0 vertex positions of a .vvd file (model units and axes), fixups applied."""
    full = vvd_full(data)
    return full[0] if full is not None else None


def mdl_meshes(data: bytes):
    """{(body part, model): [first .vvd vertex of each mesh]} from a .mdl file."""
    nbp, bpi = struct.unpack_from("<ii", data, 232)
    out = {}
    for b in range(nbp):
        bp = bpi + b * 16
        _, nm, _, mi = struct.unpack_from("<iiii", data, bp)
        for m in range(nm):
            mp = bp + mi + m * 148
            nmesh, meshi, _, vindex = struct.unpack_from("<iiii", data, mp + 72)
            out[(b, m)] = [vindex // 48 + struct.unpack_from("<i", data, mp + meshi + k * 116 + 12)[0] for k in range(nmesh)]
    return out


VTX_VERT = np.dtype([("bw", "u1", 3), ("nb", "u1"), ("orig", "<u2"), ("bone", "u1", 3)])


JITTER = np.array([0.0137, 0.0071, 0.0029])  # keeps sample lines off shared triangle edges


def axis_hits(V, T, P, axis=2):
    """Where the lines through points P along one axis cross the triangles T of V: array (len(P), len(T)) of the
    coordinate along that axis, nan where a line misses a triangle."""
    a, b = [i for i in range(3) if i != axis]
    if not len(T) or not len(P):
        return np.full((len(P), len(T)), np.nan)
    A, B, C = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    x, y = P[:, a][:, None], P[:, b][:, None]
    with np.errstate(divide="ignore", invalid="ignore"):
        d = (B[:, b] - C[:, b]) * (A[:, a] - C[:, a]) + (C[:, a] - B[:, a]) * (A[:, b] - C[:, b])
        l1 = ((B[:, b] - C[:, b]) * (x - C[:, a]) + (C[:, a] - B[:, a]) * (y - C[:, b])) / d
        l2 = ((C[:, b] - A[:, b]) * (x - C[:, a]) + (A[:, a] - C[:, a]) * (y - C[:, b])) / d
        l3 = 1 - l1 - l2
        z = l1 * A[:, axis] + l2 * B[:, axis] + l3 * C[:, axis]
    hit = (np.abs(d) > 1e-9) & (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
    return np.where(hit, z, np.nan)


def near_tris(V, T, lo, hi):
    """Triangles of T whose box overlaps the box lo..hi."""
    if not len(T):
        return T
    tv = V[T]
    keep = (tv.min(1) <= hi).all(1) & (tv.max(1) >= lo).all(1)
    return T[keep]


def mesh_inside(V, T, P):
    """For points P: (inside, depth, axis). A point is inside a mesh when at least four of the six axis rays from it
    cross the mesh an odd number of times (open meshes such as a crate without a bottom still count); depth is the
    distance to the nearest crossing along those rays, axis the axis it was found on."""
    n = len(P)
    odd = np.zeros(n, int)
    depth = np.full(n, np.inf)
    ax = np.zeros(n, int)
    for k in range(3):
        H = axis_hits(V, T, P, k) - P[:, k][:, None]
        for sgn in (1, -1):
            Hs = np.where(sgn * H > 0, sgn * H, np.nan)
            cnt = (~np.isnan(Hs)).sum(1)
            odd += cnt % 2
            with np.errstate(all="ignore"):
                m = np.where(cnt % 2 == 1, np.nanmin(np.where(np.isnan(Hs), np.inf, Hs), axis=1), np.inf)
            better = m < depth
            depth = np.where(better, m, depth)
            ax = np.where(better, k, ax)
    return odd >= 4, depth, ax


def mesh_spans(V, T, P, axis, lo):
    """Per point of P, the spans [(a, b), ...] along one axis where the line through it is inside the mesh: the
    sorted crossings paired up. Meshes are often open where nobody looks (no bottom under a crate), so an odd
    number of crossings starts with the mesh's own lower bound lo on that axis."""
    H = axis_hits(V, T, P + JITTER, axis)
    out = []
    for row in H:
        z = np.unique(np.round(row[~np.isnan(row)], 2))
        if len(z) % 2:
            z = np.r_[min(lo, z[0]), z]
        out.append([(z[i], z[i + 1]) for i in range(0, len(z) - 1, 2)])
    return out


def solid_spans(s, P, axis):
    """Per point of P, the span along one axis where the line through it is inside convex solid s ([] or [(a, b)])."""
    n, d = s.planes[:, :3], s.planes[:, 3]
    Q = P + JITTER
    base = d[None, :] - Q @ n.T + Q[:, axis][:, None] * n[:, axis][None, :]
    nk = n[:, axis]
    out = []
    for row in base:
        par = np.abs(nk) < 1e-9
        if (row[par] < 0).any():
            out.append([])
            continue
        t = row[~par] / nk[~par]
        up, dn = t[nk[~par] > 0], t[nk[~par] < 0]
        a, b = (dn.max() if len(dn) else -1e9), (up.min() if len(up) else 1e9)
        out.append([(a, b)] if b > a else [])
    return out


def ray_points(lo, hi, axis, n=6):
    """n x n lines along one axis through the box lo..hi (inset half a unit)."""
    a, b = [i for i in range(3) if i != axis]
    P = np.zeros((n * n, 3))
    g = np.meshgrid(np.linspace(lo[a] + 0.5, hi[a] - 0.5, n), np.linspace(lo[b] + 0.5, hi[b] - 0.5, n))
    P[:, a], P[:, b], P[:, axis] = g[0].ravel(), g[1].ravel(), lo[axis]
    return P


def mesh_tris(mdl: bytes, vvd: bytes, vtx: bytes, material_slots=False):
    """(vertices Nx3, triangles Mx3) of the default body (model 0 of each body part), LOD 0, model space."""
    V = vvd_verts(vvd)
    if V is None or not len(V):
        return None
    meshes = mdl_meshes(mdl)
    slots = {}
    if material_slots:
        nb, bo = struct.unpack_from("<ii", mdl, 232)
        for b in range(nb):
            bp = bo + b * 16
            _, nm, _, mo = struct.unpack_from("<iiii", mdl, bp)
            if nm:
                mp = bp + mo
                nmesh, meshi = struct.unpack_from("<ii", mdl, mp + 72)
                slots[b] = [struct.unpack_from("<i", mdl, mp + meshi + k * 116)[0] for k in range(nmesh)]
    nbp, bpo = struct.unpack_from("<ii", vtx, 28)
    for sgsize in (33, 25):
        tris, triangle_slots, good = [], [], True
        try:
            for b in range(nbp):
                bp = bpo + b * 8
                nm, mo = struct.unpack_from("<ii", vtx, bp)
                if nm < 1:
                    continue
                mp = bp + mo
                nl, lo = struct.unpack_from("<ii", vtx, mp)
                if nl < 1:
                    continue
                lp = mp + lo
                nmesh, mso = struct.unpack_from("<ii", vtx, lp)
                starts = meshes.get((b, 0), [])
                for k in range(nmesh):
                    hp = lp + mso + k * 9
                    nsg, sgo = struct.unpack_from("<ii", vtx, hp)
                    base = starts[k] if k < len(starts) else 0
                    for g in range(nsg):
                        gp = hp + sgo + g * sgsize
                        nv, vo, ni, io = struct.unpack_from("<iiii", vtx, gp)
                        if nv < 0 or ni < 0 or ni % 3:
                            raise ValueError("strip group")
                        orig = np.frombuffer(vtx, dtype=VTX_VERT, count=nv, offset=gp + vo)["orig"].astype(np.int64)
                        idx = np.frombuffer(vtx, dtype=np.uint16, count=ni, offset=gp + io).astype(np.int64)
                        if len(idx) and idx.max() >= nv:
                            raise ValueError("index")
                        tris.append((orig[idx] + base).reshape(-1, 3))
                        if material_slots:
                            triangle_slots.append(np.full(len(idx) // 3, slots[b][k], dtype=np.int64))
        except (struct.error, ValueError):
            good = False
        if good:
            T = np.vstack(tris) if tris else np.zeros((0, 3), dtype=np.int64)
            valid = ((T >= 0) & (T < len(V))).all(1)
            if material_slots:
                S = np.concatenate(triangle_slots) if triangle_slots else np.zeros(0, dtype=np.int64)
                return V, T[valid], S[valid]
            return V, T[valid]
    return None


class Content:
    """Files the game can load for this map: the BSP's packed files first, then the game's content directories."""

    def __init__(self, bsp):
        from srctools.filesys import RawFileSystem, VPKFileSystem
        self.pak = {}
        z = bsp.pakfile
        for i in z.infolist():
            self.pak[i.filename.lower().replace("\\", "/")] = i
        self.zip = z
        g = game_dir()
        self.vpks, self.raws = [], []
        if g:
            for d in CONTENT:
                p = Path(g) / d / "pak01_dir.vpk"
                if p.exists():
                    self.vpks.append(VPKFileSystem(p))
                if (Path(g) / d).exists():
                    self.raws.append(RawFileSystem(Path(g) / d))
        self._models = {}
        self.reads = {}

    def where(self, path):
        """'pak' | 'game' | None (missing); 'empty' for a packed file of 0 bytes."""
        p = path.lower().replace("\\", "/")
        self.read(p)  # Include existence/content checks in the report's actual inputs.
        if p in self.pak:
            return "empty" if self.pak[p].file_size == 0 else "pak"
        for fs in self.vpks + self.raws:
            if p in fs:
                return "game"
        return None

    def source(self, path):
        p = path.lower().replace("\\", "/")
        if p in self.pak:
            return {"kind": "BSP", "path": p}
        for fs in self.vpks:
            if p in fs:
                return {"kind": "game_archive_source_unconfirmed", "path": str(fs.path)}
        for fs in self.raws:
            if p in fs:
                return {"kind": "development_raw", "path": str(Path(fs.path) / p)}
        return {"kind": "missing", "path": p}

    def read(self, path):
        from closure import digest
        p = path.lower().replace("\\", "/")
        if p in self.pak:
            data = self.zip.read(self.pak[p])
            self.reads[p] = digest(data)
            return data
        for fs in self.vpks + self.raws:
            if p in fs:
                with fs[p].open_bin() as f:
                    data = f.read()
                    self.reads[p] = digest(data)
                    return data
        self.reads[p] = None
        return None

    def model(self, path):
        """{hull_lo, hull_hi, pieces (list of point arrays) or [], static_ok, tris, materials} or None if missing."""
        p = path.lower().replace("\\", "/")
        if p in self._models:
            return self._models[p]
        res = None
        data = self.read(p)
        if data:
            try:
                from srctools.mdl import Flags, Model
                from srctools.filesys import VirtualFileSystem
                files = {p: data}
                for ext in (".phy", ".vvd", ".dx90.vtx"):
                    q = p[:-4] + ext
                    dq = self.read(q)
                    if dq:
                        files[q] = dq
                fs = VirtualFileSystem(files)
                md = Model(fs, fs[p])
                phy_error = None
                phy_stats = None
                try:
                    if p[:-4] + ".phy" in files:
                        pieces, phy_stats = _parse_phy_detail(files[p[:-4] + ".phy"])
                    else:
                        pieces = []
                except Exception as exc:
                    pieces, phy_stats, phy_error = [], None, f"{type(exc).__name__}: {exc}"
                vt = files.get(p[:-4] + ".dx90.vtx")
                mats = []
                for t in md.iter_textures():
                    mats.append(t.lower().replace("\\", "/"))
                res = {"hull_lo": np.array(list(md.hull_min), float), "hull_hi": np.array(list(md.hull_max), float),
                       "pieces": pieces, "static_ok": Flags.static_prop in md.flags and "prop_data" not in (md.keyvalues or ""),
                       "tris": vtx_tris(vt) if vt else None, "materials": mats,
                       "phy_present": p[:-4] + ".phy" in files, "phy_stats": phy_stats, "phy_error": phy_error,
                       "keyvalues": md.keyvalues, "mass": md.mass}
                res["material_skins"] = md.skins
                res["material_folders"] = md.cdmaterials
                vv = files.get(p[:-4] + ".vvd")
                try:
                    parsed = mesh_tris(data, vv, vt, material_slots=True) if vv and vt else None
                    res["mesh"] = parsed[:2] if parsed is not None else None
                    res["mesh_material_slots"] = parsed[2] if parsed is not None else None
                    full_v = vvd_full(vv) if vv else None
                    res["mesh_normals"] = full_v[1] if full_v is not None else None
                    res["mesh_uvs"] = full_v[2] if full_v is not None else None
                except Exception:  # an unreadable mesh only means the visible-mesh checks skip this model
                    res["mesh"] = None
                    res["mesh_normals"] = None
                    res["mesh_uvs"] = None
            except Exception as e:  # a broken model is reported as such, not as a crash
                res = {"broken": f"{type(e).__name__}: {e}"}
        self._models[p] = res
        return res


@lru_cache(None)
def hull_planes(pts_bytes, shape):
    from scipy.spatial import ConvexHull
    pts = np.frombuffer(pts_bytes).reshape(shape)
    try:
        h = ConvexHull(pts)
    except Exception:
        return None, None
    eq = np.unique(np.round(h.equations, 5), axis=0)
    return np.c_[eq[:, :3], -eq[:, 3]], pts[h.vertices]


def model_solids(minfo, origin, M, src, contents=C_SOLID, bbox=False, group=None):
    """World solids of a placed model: its convex collision pieces, or its hull box when bbox is True or it has
    no .phy (callers decide whether a box-only model collides)."""
    out = []
    pieces = [] if bbox else minfo.get("pieces") or []
    if not pieces:
        lo, hi = minfo["hull_lo"], minfo["hull_hi"]
        pieces = [np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])]
    for p in pieces:
        P, V = hull_planes(np.ascontiguousarray(p).tobytes(), p.shape)
        if P is None:
            continue
        n = P[:, :3] @ M
        v = V @ M + origin
        d = P[:, 3] + n @ origin
        lo, hi = v.min(0), v.max(0)
        out.append(Solid(np.vstack([np.c_[n, d], axial(lo, hi)]), lo, hi, contents, src, v, group))
    return out


def model_box(minfo, origin, M):
    """World AABB of a placed model's collision (or hull if it has none)."""
    pts = np.vstack(minfo["pieces"]) if minfo.get("pieces") else np.array(
        [[x, y, z] for x in (minfo["hull_lo"][0], minfo["hull_hi"][0]) for y in (minfo["hull_lo"][1], minfo["hull_hi"][1])
         for z in (minfo["hull_lo"][2], minfo["hull_hi"][2])])
    w = pts @ M + origin
    return w.min(0), w.max(0)


# ---------------------------------------------------------------- compile log

def last_runs(log_text: str):
    """Split a compile log that tools append to into the last vbsp, vvis and vrad runs (text of each, or '')."""
    lines = log_text.splitlines()
    starts = []
    for i, ln in enumerate(lines):
        low = ln.lower().strip()
        if re.match(r"loading .*\.vmf$", low):
            starts.append((i, "vbsp"))
        elif re.match(r"reading .*\.prt$", low):
            starts.append((i, "vvis"))
        elif re.match(r"loading .*\.bsp$", low) or ("vrad" in low and "valve software" in low):
            starts.append((i, "vrad"))
    out = {"vbsp": "", "vvis": "", "vrad": ""}
    for k, (i, kind) in enumerate(starts):
        j = starts[k + 1][0] if k + 1 < len(starts) else len(lines)
        out[kind] = "\n".join(lines[i:j])
    # vbsp prints 'bounds out of range' before its 'Loading' line in some builds: keep the lines just before it
    for k, (i, kind) in enumerate(starts):
        if kind == "vbsp" and out["vbsp"] and i == max(s for s, kd in starts if kd == "vbsp"):
            prev = starts[k - 1][0] + 1 if k else 0
            pre = [ln for ln in lines[prev:i] if "bounds out of range" in ln.lower() or "leak" in ln.lower()]
            if pre and k and starts[k - 1][1] != "vbsp":
                pre = []
            out["vbsp"] = "\n".join(pre + [out["vbsp"]])
    return out


# ---------------------------------------------------------------- the map

def entity_text(value, issues, source, field):
    """Undo Source's ASCII/surrogateescape decoding, without losing invalid bytes."""
    raw = value.encode("utf-8", errors="surrogateescape")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        display = raw.decode("utf-8", errors="backslashreplace")
        issues.append({"source": source, "field": field, "encoding": "invalid UTF-8",
                       "display": display, "raw_hex": raw.hex()})
        return display


def normalize_entities(vmf, issues, source):
    for index, ent in enumerate([vmf.spawn] + list(vmf.entities)):
        loc = f"{source}/entity:{index}"
        for key, value in list(ent.items()):
            k = entity_text(key, issues, loc, "key")
            v = entity_text(value, issues, loc, k)
            if k != key:
                del ent[key]
            ent[k] = v
        for i, output in enumerate(ent.outputs):
            for field in ("output", "target", "input", "params"):
                value = getattr(output, field)
                setattr(output, field, entity_text(value, issues, loc, f"output:{i}/{field}"))


def read_vmf_entities(path, issues, source):
    from srctools import Keyvalues
    from srctools.vmf import VMF
    tree = Keyvalues.parse(path.read_text(encoding="utf-8", errors="surrogateescape"))
    vmf = VMF.parse(tree)
    normalize_entities(vmf, issues, source)
    return vmf


# ---------------------------------------------------------------- what a reviewer sees

# entities whose keys change the picture (not the lighting lump: vrad rewrites that on every compile)
VISUAL_CLASSES = ("prop_dynamic", "prop_dynamic_override", "prop_physics", "prop_physics_override", "prop_physics_multiplayer",
                  "prop_door_rotating", "prop_door_rotating_checkpoint", "prop_static", "func_brush", "func_illusionary",
                  "func_door", "func_door_rotating", "func_movelinear", "func_breakable", "func_wall", "func_wall_toggle",
                  "infodecal", "env_sprite", "env_fog_controller", "env_sun", "shadow_control", "color_correction",
                  "env_tonemap_controller", "light", "light_spot", "light_environment", "sky_camera", "point_spotlight")
VISUAL_KEYS = ("model", "origin", "angles", "modelscale", "skin", "body", "rendercolor", "renderamt", "rendermode",
               "renderfx", "fademindist", "fademaxdist", "fadescale", "disablereceiveshadows", "parentname", "sequence",
               "defaultanim", "texture", "lowpriority", "startdisabled", "spawnflags", "fogenable", "fogstart", "fogend",
               "fogcolor", "fogcolor2", "fogmaxdensity", "farz", "_light", "_lighthdr", "_ambient", "_inner_cone", "_cone",
               "pitch", "style", "brightness", "scale", "filename", "maxweight", "fadeinduration", "rendercolor",
               "suncolor", "material", "size", "color", "angle", "use_angles", "targetname")


def _r(v, n=3):
    """A value as plain JSON: vectors, angles, colours and flags too (srctools gives all of these)."""
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, (int, float)):
        return round(float(v), n)
    if hasattr(v, "value") and isinstance(getattr(v, "value"), (int, float)):
        return int(v.value)
    try:
        return [_r(x, n) for x in v]
    except TypeError:
        return str(v)


def _vec(v):
    return _r(v)


def _review_entities(entities):
    rows = []
    for e in entities:
        cls = e["classname"].lower()
        if cls in VISUAL_CLASSES or cls.startswith("prop_"):
            rows.append([cls] + [[k, str(e[k]).strip().lower()] for k in VISUAL_KEYS if e[k] not in ("", None)])
    return sorted(rows, key=repr)


def review_projection(bsp, *, entities=None) -> dict:
    """The parts of a compiled map that change what a screenshot shows, without what vrad and vvis rewrite.

    Faces by plane, orientation, material and corners (no lightmap fields); static props by model, place, skin,
    tint and scale (no lighting, leaves or lightmap coords); detail props; overlays; displacement vertices (the
    DISPINFO / DISP_VERTS lumps read directly, srctools does not parse them); and the keys of the entities that
    draw something or set fog, sun, lights or colour correction. A quick and a full compile of one VMF project the
    same."""
    import struct as st_
    from srctools.bsp import BSP_LUMPS
    faces = []
    for f in bsp.faces:
        ti = f.texinfo
        pts = [_vec(e.a) for e in f.edges]
        faces.append([_vec(f.plane.normal), _r(f.plane.dist), bool(f.same_dir_as_plane), int(f._dispinfo_ind),
                      _r(f.vitamin_flags), ti.mat.lower() if ti is not None else "",
                      [_vec(ti.s_off), _r(ti.s_shift), _vec(ti.t_off), _r(ti.t_shift)] if ti is not None else None, pts])
    faces.sort(key=repr)
    props = sorted([[p.model.lower(), _vec(p.origin), _vec(p.angles), int(p.skin), _r(p.tint),
                     _r(p.scaling), _r(p.renderfx), _r(p.flags), _r(p.solidity)]
                    for p in bsp.props], key=repr)
    detail = []
    for d in bsp.detail_props:
        row = [type(d).__name__, _vec(d.origin), _vec(d.angles), _r(d.orientation)]
        if hasattr(d, "model"):
            row.append(str(d.model).lower())
        if hasattr(d, "sprite_scale"):
            row += [_r(d.sprite_scale), _r(d.dims_upper_left), _r(d.dims_lower_right),
                    _r(d.texcoord_upper_left), _r(d.texcoord_lower_right)]
        detail.append(row)
    detail.sort(key=repr)
    overlays = sorted([[o.texture.mat.lower() if o.texture else "", _vec(o.origin), _vec(o.normal), _vec(o.basis_u),
                        _vec(o.basis_v_flipped) if hasattr(o, "basis_v_flipped") else None,
                        [_r(o.u_min), _r(o.u_max), _r(o.v_min), _r(o.v_max)], [_vec(o.uv1), _vec(o.uv2), _vec(o.uv3), _vec(o.uv4)],
                        int(o.render_order)] for o in bsp.overlays], key=repr)
    di = bsp.lumps[BSP_LUMPS.DISPINFO].data
    dv = bsp.lumps[BSP_LUMPS.DISP_VERTS].data
    disp = []
    for i in range(len(di) // 176):
        sx, sy, sz, vs, _, pw = st_.unpack_from("<3fiii", di, i * 176)
        n = (2 ** pw + 1) ** 2 if 0 <= pw <= 4 else 0
        raw = dv[vs * 20:(vs + n) * 20]
        disp.append([[_r(sx), _r(sy), _r(sz)], pw, hashlib.sha256(raw).hexdigest()])
    disp.sort(key=repr)
    if entities is None:
        entities = _review_entities(bsp.ents.entities)
    return {"faces": faces, "props": props, "detail": detail, "overlays": overlays, "disp": disp, "entities": entities}


def _sha_json(v) -> str:
    import json as _json
    return hashlib.sha256(_json.dumps(v, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def material_shas(materials, read) -> tuple[dict, list]:
    """{material: sha256 of its VMT text plus the VTF headers it names} and the materials that could not be read.

    Only the first 1 KB of each VTF (size, format, version) and its last 64 KB (the top mip) go in: changing a
    texture changes these, hashing whole files of hundreds of MB does not buy more."""
    out, bad = {}, []
    for m in sorted(set(materials)):
        if not m or m.startswith("tools/"):
            continue
        vmt = read(f"materials/{m}.vmt")
        if vmt is None:
            bad.append(m)
            continue
        h = hashlib.sha256(vmt.replace(b"\r\n", b"\n"))
        for tex in re.findall(rb'\$(?:basetexture2?|bumpmap|detail|envmapmask|blendmodulatetexture)"?\s+"?([^"\s]+)', vmt, re.I):
            vtf = read(f"materials/{tex.decode('utf-8', 'ignore').lower().replace(chr(92), '/')}.vtf")
            if vtf is None:
                bad.append(f"{m} → {tex.decode('utf-8', 'ignore')}")
                continue
            h.update(vtf[:1024])
            h.update(vtf[-65536:])
        out[m] = h.hexdigest()
    return out, bad


def visual_sha(md) -> dict:
    """{"geom_sha", "visual_sha", "unresolved"}: geom_sha is review_projection alone; visual_sha adds what the
    materials it uses look like (VMT text, the textures' headers and top mips). A reviewed picture stays valid while
    visual_sha stays the same: a full compile of the VMF that passed the quick one does not need a new review."""
    proj = review_projection(md.bsp, entities=md.review_entities)
    geom = _sha_json(proj)
    mats = {f[5] for f in proj["faces"]} | {o[0] for o in proj["overlays"]}
    for row in proj["entities"]:
        if row[0] == "infodecal":
            mats |= {v for k, v in row[1:] if k == "texture"}
    shas, bad = material_shas(mats, md.content.read)
    return {"geom_sha": geom, "visual_sha": _sha_json({"geom": geom, "materials": shas}), "unresolved": sorted(bad)}


class MapData:
    def __init__(self, bsp_path: Path):
        need_srctools()
        from srctools.bsp import BSP
        self.path = bsp_path
        self.bsp = BSP(bsp_path)
        self.entity_encoding = []
        normalize_entities(self.bsp.ents, self.entity_encoding, "BSP")
        self.name = bsp_path.stem
        self.ents = list(self.bsp.ents.entities)
        # srctools removes brush entities' model keys when it first parses bmodels.
        # Keep the normalised as-loaded projection so check order cannot affect the fingerprint.
        self.review_entities = _review_entities(self.ents)
        self.by_name = {}
        for e in self.ents:
            if e["targetname"]:
                self.by_name.setdefault(e["targetname"].lower(), []).append(e)
        self.content = Content(self.bsp)
        self._solids = None
        self._visible = None
        self.notes = []

    # -- entities
    def named(self, name):
        n = name.lower()
        if n.endswith("*"):
            return [e for k, es in self.by_name.items() if k.startswith(n[:-1]) for e in es]
        return self.by_name.get(n, [])

    def children(self, name):
        n = name.lower()
        return [e for e in self.ents if e["parentname"].lower() == n]

    def world_model(self):
        return self.bsp.bmodels.get(self.bsp.ents.spawn)

    # -- brushes
    def _brush_lists(self):
        from srctools.bsp import VisLeaf
        def leaf_brushes(node):
            st, out = [node], {}
            while st:
                x = st.pop()
                if isinstance(x, VisLeaf):
                    for br in x.brushes:
                        out[id(br)] = br
                else:
                    st += [x.child_neg, x.child_pos]
            return out
        ent_of = {}
        for ent, bm in self.bsp.bmodels.items():
            if ent is self.bsp.ents.spawn:
                continue
            for k, br in leaf_brushes(bm.node).items():
                ent_of[k] = (ent, br)
        world = [br for k, br in leaf_brushes(self.world_model().node).items() if k not in ent_of]
        return world, list(ent_of.values())

    @staticmethod
    def _brush_solid(br, src, M=None, t=None):
        P = np.array([[s.plane.normal.x, s.plane.normal.y, s.plane.normal.z, s.plane.dist] for s in br.sides], float)
        n, d = P[:, :3], P[:, 3]
        lo, hi = np.full(3, -1e9), np.full(3, 1e9)
        for ax in range(3):
            e = np.zeros(3)
            e[ax] = 1
            hit_p = np.where(np.all(np.abs(n - e) < 1e-6, axis=1))[0]
            hit_n = np.where(np.all(np.abs(n + e) < 1e-6, axis=1))[0]
            if len(hit_p):
                hi[ax] = d[hit_p].min()
            if len(hit_n):
                lo[ax] = -d[hit_n].min()
        mats = sorted({s.texinfo.mat for s in br.sides if s.texinfo is not None and not s.is_bevel_plane})
        s = Solid(P, lo, hi, int(br.contents.value), {**src, "materials": mats[:4]})
        if M is not None:
            if not (np.abs(lo) < 1e8).all():
                return None
            s = s.moved(M, t)
        return s

    def solids(self):
        """All collision solids in their initial state, each with src describing what it is."""
        if self._solids is not None:
            return self._solids
        world, ents = self._brush_lists()
        out = []
        for br in world:
            s = self._brush_solid(br, {"kind": "brush", "entity": "worldspawn"})
            if s is not None and (np.abs(s.lo) < 1e8).all():
                out.append(s)
        for ent, br in ents:
            cls = ent["classname"]
            if cls.startswith(NONSOLID_BRUSH):
                continue
            if cls == "func_brush" and ent["solidity"] == "1":
                continue
            if cls == "func_movelinear" and int(ent["spawnflags"] or 0) & 8:
                continue
            o, M = vec(ent["origin"]), rot(ent["angles"] or "0 0 0")
            s = self._brush_solid(br, {"kind": "brush_entity", "entity": cls, "name": ent["targetname"], "hammerid": ent["hammerid"],
                                       "origin": [round(x, 1) for x in o]}, M, o)
            if s is not None:
                s.group = ent
                out.append(s)
        # models: static props
        for i, p in enumerate(self.bsp.props):
            if int(p.solidity) == 0:
                continue
            mi = self.content.model(p.model)
            if not mi or "broken" in mi:
                continue
            o = np.array([p.origin.x, p.origin.y, p.origin.z])
            M = rot((p.angles.pitch, p.angles.yaw, p.angles.roll))
            out += model_solids(mi, o, M, {"kind": "prop_static", "model": p.model, "index": i, "origin": [round(x, 1) for x in o]},
                                bbox=int(p.solidity) == 2)
        # models: entity props
        for e in self.ents:
            cls, mdl = e["classname"], e["model"]
            if not mdl.endswith(".mdl") or not cls.startswith(("prop_", "func_")):
                continue
            if cls.startswith(("prop_dynamic", "prop_door", "prop_physics", "prop_car", "prop_health", "prop_fuel", "prop_mounted", "prop_minigun")) is False:
                continue
            if cls.startswith("prop_dynamic") and (e["solid"] == "0" or int(e["spawnflags"] or 0) & 256):
                continue
            mi = self.content.model(mdl)
            if not mi or "broken" in mi:
                continue
            o, M = vec(e["origin"]), rot(e["angles"] or "0 0 0")
            for s in model_solids(mi, o, M, {"kind": "prop_entity", "entity": cls, "name": e["targetname"], "model": mdl,
                                             "hammerid": e["hammerid"], "origin": [round(x, 1) for x in o]},
                                  bbox=e["solid"] == "2"):
                s.group = e
                out.append(s)
        # player blockers
        for e in self.ents:
            cls = e["classname"]
            if cls not in ("env_player_blocker", "env_physics_blocker") or e["initialstate"] == "0":
                continue
            if (e["blocktype"] or "0") not in ("0", "1", "4"):
                continue
            o = vec(e["origin"])
            lo = vec(e["mins"] or e["boxmins"]) + o
            hi = vec(e["maxs"] or e["boxmaxs"]) + o
            s = Solid(axial(lo, hi), lo, hi, C_PLAYERCLIP, {"kind": "blocker", "entity": cls, "name": e["targetname"], "hammerid": e["hammerid"],
                                                              "origin": [round(x, 1) for x in o]})
            s.group = e
            out.append(s)
        self._solids = out
        return out

    def entity_solids(self, classname: str):
        """Brush solids of all entities with the given classname (including non-solid triggers), as [(ent, [Solid, ...])]."""
        from srctools.bsp import VisLeaf
        want = classname.lower()
        out = []
        for ent, bm in self.bsp.bmodels.items():
            if ent is self.bsp.ents.spawn or ent["classname"].lower() != want:
                continue
            st, brs = [bm.node], {}
            while st:
                x = st.pop()
                if isinstance(x, VisLeaf):
                    for br in x.brushes:
                        brs[id(br)] = br
                else:
                    st += [x.child_neg, x.child_pos]
            o, M = vec(ent["origin"]), rot(ent["angles"] or "0 0 0")
            sols = []
            for br in brs.values():
                s = self._brush_solid(br, {"kind": "brush_entity", "entity": ent["classname"], "name": ent["targetname"],
                                           "hammerid": ent["hammerid"], "origin": [round(x, 1) for x in o]}, M, o)
                if s is not None:
                    s.group = ent
                    sols.append(s)
            if sols:
                out.append((ent, sols))
        return out

    def object_inventory(self):
        """Full BSP mother table. Never derive audit input from solids()/visible_models()."""
        import capabilities
        rows = []
        for i, e in enumerate(self.ents):
            rows.append({"id": f"entity:{i}", "kind": "entity", "raw": dict(e.items()),
                         "entity": e, "model": e["model"] if e["model"].lower().endswith(".mdl") else None,
                         "origin": vec(e["origin"]), "rotation": rot(e["angles"] or "0 0 0")})
        for i, p in enumerate(self.bsp.props):
            rows.append({"id": f"static:{i}", "kind": "static", "raw": {
                "classname": "prop_static", "solid": str(int(p.solidity)), "flags": str(int(p.flags.value)),
                "skin": str(p.skin), "model": p.model}, "entity": None, "model": p.model,
                "origin": np.array(list(p.origin)), "rotation": rot((p.angles.pitch, p.angles.yaw, p.angles.roll))})
        world, ent_brushes = self._brush_lists()
        for i, (e, br) in enumerate([(self.bsp.ents.spawn, br) for br in world] + ent_brushes):
            o, M = (vec(e["origin"]), rot(e["angles"] or "0 0 0"))
            s = self._brush_solid(br, {"entity": e["classname"], "name": e["targetname"]},
                                  None if e is self.bsp.ents.spawn else M, o)
            rows.append({"id": f"brush:{i}", "kind": "brush", "raw": dict(e.items()),
                         "entity": e, "shape": s, "brush_contents": int(br.contents.value),
                         "model": None, "origin": o, "rotation": M})
        for row in rows:
            capabilities.populate(self, row)
        return rows

    def visible_models(self):
        """Every placed model as the player sees it, with or without collision: [{"src", "verts" (world),
        "tris", "lo", "hi", "solid"}]. Door leaves are left out (D1 measures them)."""
        if self._visible is not None:
            return self._visible
        out = []

        def add(mdl, o, M, src, solid):
            mi = self.content.model(mdl)
            if not mi or "broken" in mi or not mi.get("mesh"):
                return
            V, T = mi["mesh"]
            if not len(T):
                return
            W = V @ M + o
            used = W[np.unique(T)]
            phys = model_box(mi, o, M)[0][2] if solid and mi.get("pieces") else None
            out.append({"src": src, "verts": W, "tris": T, "lo": used.min(0), "hi": used.max(0), "solid": solid, "phys_lo": phys})
        for i, p in enumerate(self.bsp.props):
            o = np.array([p.origin.x, p.origin.y, p.origin.z])
            add(p.model, o, rot((p.angles.pitch, p.angles.yaw, p.angles.roll)),
                {"kind": "prop_static", "model": p.model, "index": i, "origin": [round(x, 1) for x in o]}, int(p.solidity) != 0)
        for e in self.ents:
            cls, mdl = e["classname"], e["model"]
            if not mdl.endswith(".mdl") or not cls.startswith("prop_") or cls.startswith("prop_door"):
                continue
            o = vec(e["origin"])
            solid = not (cls.startswith("prop_dynamic") and (e["solid"] == "0" or int(e["spawnflags"] or 0) & 256))
            add(mdl, o, rot(e["angles"] or "0 0 0"), {"kind": "prop_entity", "entity": cls, "name": e["targetname"], "model": mdl,
                                                       "hammerid": e["hammerid"], "origin": [round(x, 1) for x in o]}, solid)
        self._visible = out
        return out

    def displacements(self):
        """Displacement surfaces (terrain) as meshes, in the same form as visible_models() (src kind
        "displacement"): ddispinfo_t gives the start corner, the first vertex and the power; the vertex (x, y) is the
        face's corner quad interpolated (rows from the start corner along the first edge) plus its offset vector."""
        from srctools.bsp import BSP_LUMPS
        di = self.bsp.lumps[BSP_LUMPS.DISPINFO].data
        dv = np.frombuffer(self.bsp.lumps[BSP_LUMPS.DISP_VERTS].data, dtype=np.float32).reshape(-1, 5)
        out = []
        for i in range(len(di) // 176):
            sx, sy, sz, vs, _, pw, min_tess, _, disp_contents, face = struct.unpack_from("<3fiiiifiH", di, i * 176)
            if face >= len(self.bsp.faces):
                continue
            f = self.bsp.faces[face]
            C = np.array([[e.a.x, e.a.y, e.a.z] for e in f.edges], float)
            if len(C) != 4:
                continue
            flags = min_tess & 0xFFFFFFFF
            disp_contents = disp_contents & 0xFFFFFFFF
            ti = f.texinfo
            mat = ti.mat if ti is not None else ""
            surf_flags = ti.flags.value if ti is not None and hasattr(ti, "flags") else 0
            player_coll = (not (flags & DISP_INFO_FLAG_NO_HULL_COLL)) and bool(disp_contents & MASK_PLAYER)
            sight_coll = (not (flags & DISP_INFO_FLAG_NO_RAY_COLL)) and bool(disp_contents & MASK_SIGHT) and not (
                surf_flags & (SURF_TRANS | SURF_NODRAW | SURF_SKY | SURF_SKY2D)
            ) and not (disp_contents & (C_GRATE | C_TRANSLUCENT)) and not mat.lower().startswith("tools/")
            C = np.roll(C, -int(np.argmin(np.linalg.norm(C - [sx, sy, sz], axis=1))), axis=0)
            n = 2 ** pw + 1
            t = np.linspace(0, 1, n)
            Lr = C[0] + (C[1] - C[0]) * t[:, None]
            Rr = C[3] + (C[2] - C[3]) * t[:, None]
            base = Lr[:, None, :] + (Rr - Lr)[:, None, :] * t[None, :, None]
            v = dv[vs:vs + n * n]
            if len(v) < n * n:
                continue
            W = (base.reshape(-1, 3) + v[:, :3] * v[:, 3:4]).astype(float)
            idx = np.arange(n * n).reshape(n, n)
            a, b, c, d = idx[:-1, :-1].ravel(), idx[1:, :-1].ravel(), idx[1:, 1:].ravel(), idx[:-1, 1:].ravel()
            T = np.vstack([np.c_[a, b, c], np.c_[a, c, d]])
            out.append({"src": {"kind": "displacement", "face": face, "material": mat}, "verts": W, "tris": T,
                        "lo": W.min(0), "hi": W.max(0), "solid": player_coll, "terrain": True,
                        "contents": disp_contents, "flags": flags, "player_coll": player_coll, "sight_coll": sight_coll})
        return out

    # -- faces with their outward normal and texture axes
    def faces(self):
        for f in self.bsp.faces:
            ti = f.texinfo
            if ti is None or not f.edges:
                continue
            pts = np.array([[e.a.x, e.a.y, e.a.z] for e in f.edges])
            if len(pts) < 3:
                continue
            c = np.zeros(3)
            for i in range(1, len(pts) - 1):
                c += np.cross(pts[i] - pts[0], pts[i + 1] - pts[0])
            nn = np.linalg.norm(c)
            if nn < 1e-6:
                continue
            yield f, pts, -c / nn, ti
