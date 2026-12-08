"""Read-only ground elevations in project metres. No generator or project state is needed."""

from __future__ import annotations

import json
import math
from functools import lru_cache

import numpy as np
import shapely
from shapely import union_all
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import nearest_points

STEP_M = 0.5
MODES = ("profile", "points", "steps")


def sloped(zone):
    return any(key in zone for key in MODES)


def is_steps(zone):
    return "steps" in zone


def polygon(part):
    return Polygon(part["shell"], part.get("holes", [])) if isinstance(part, dict) else Polygon(part)


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def coordinates(value, size, count):
    if not isinstance(value, list) or len(value) < count or not all(
        isinstance(row, list) and len(row) == size and all(finite(v) for v in row) for row in value
    ):
        raise ValueError(f"至少 {count} 组有限的 {size} 维坐标")
    return np.asarray(value, dtype=float)


class Profile:
    def __init__(self, data):
        if not isinstance(data, dict):
            raise ValueError("profile 须包含 line 和 z_m")
        line = coordinates(data.get("line"), 2, 2)
        heights = data.get("z_m")
        if not isinstance(heights, list) or len(heights) != len(line) or not all(finite(v) for v in heights):
            raise ValueError("profile.z_m 必须与 line 等长，且全部有限")
        self.start = line[:-1]
        self.delta = np.diff(line, axis=0)
        self.length2 = np.sum(self.delta ** 2, axis=1)
        if np.any(self.length2 == 0):
            raise ValueError("profile.line 有零长度线段")
        self.base = np.asarray(heights[:-1])
        self.rise = np.diff(heights)
        self.slope_pct = float(np.max(100 * np.abs(self.rise) / np.sqrt(self.length2)))
        self.knots = list(map(tuple, line))

    def place(self, x, y):
        """(index of the nearest line segment, fraction along it 0..1)."""
        delta = np.array([x, y]) - self.start
        fraction = np.clip(np.sum(delta * self.delta, axis=1) / self.length2, 0, 1)
        residual = delta - fraction[:, None] * self.delta
        i = int(np.argmin(np.sum(residual ** 2, axis=1)))
        return i, float(fraction[i])

    def __call__(self, x, y):
        i, fraction = self.place(x, y)
        return float(self.base[i] + fraction * self.rise[i])


class Steps(Profile):
    """Stairs: the same line as profile, but the height rises in discrete treads of riser_m.

    Generators build treads to match, so B3 compares tread tops with the map and judges the riser
    against step_max instead of the ramp slope against max_route_slope_pct."""

    def __init__(self, data):
        super().__init__(data)
        riser = data.get("riser_m")
        if not finite(riser) or riser <= 0:
            raise ValueError("steps.riser_m 必须是正数（米）")
        self.counts = np.maximum(1, np.round(np.abs(self.rise) / riser)).astype(int)
        self.risers = np.abs(self.rise) / self.counts
        self.riser_m = float(np.max(self.risers))

    def __call__(self, x, y):
        i, fraction = self.place(x, y)
        # the first riser is climbed immediately: fraction 0 is the lower landing, above it tread 1
        tread = math.ceil(fraction * self.counts[i] - 1e-9)
        return float(self.base[i] + math.copysign(tread * self.risers[i], self.rise[i]))


class Points:
    def __init__(self, data, region):
        from scipy.spatial import Delaunay, QhullError

        if not hasattr(shapely, "constrained_delaunay_triangles"):
            raise ValueError("points 需要当前依赖中的 Shapely 2.1 或更新版")
        if not isinstance(data, dict):
            raise ValueError("points 须包含 at")
        xyz = coordinates(data.get("at"), 3, 3)
        self.knots = [tuple(row[:2]) for row in xyz]
        if len(set(self.knots)) != len(xyz) or any(not region.covers(Point(*xy)) for xy in self.knots):
            raise ValueError("points.at 的 XY 不得重复，且须在分区内")
        try:
            t = Delaunay(xyz[:, :2])
        except QhullError as exc:
            raise ValueError("points.at 至少需要 3 个不共线的测点") from exc
        hull = Polygon(xyz[t.convex_hull.ravel(), :2]).convex_hull
        heights = dict(zip(self.knots, xyz[:, 2]))

        def height(xy):
            if xy not in heights:
                # At a constrained boundary outside the measured hull, extend the nearest hull edge.
                p = Point(xy)
                q = xy if hull.covers(p) else tuple(nearest_points(hull, p)[0].coords[0])
                i = int(t.find_simplex(q, tol=1e-9))
                if i < 0:
                    raise ValueError("无法在测点三角网求分区边界标高")
                affine = t.transform[i]
                uv = affine[:2] @ (q - affine[2])
                heights[xy] = np.r_[uv, 1 - uv.sum()] @ xyz[t.simplices[i], 2]
            return heights[xy]

        self.region = region
        self.tris = []
        self.slope_pct = 0.0
        for tri in shapely.constrained_delaunay_triangles(region).geoms:
            vertices = list(tri.exterior.coords)[:3]
            nodes = list(dict.fromkeys(vertices + [xy for xy in self.knots if tri.distance(Point(xy)) < 1e-9]))
            faces = [vertices] if len(nodes) == 3 else [[nodes[i] for i in face] for face in Delaunay(nodes).simplices]
            for face in faces:
                a, b, c = np.array(face)
                h = float(height(face[0]))
                gradient = np.linalg.solve([b - a, c - a], [height(face[1]) - h, height(face[2]) - h])
                self.tris.append((Polygon(face), a, h, gradient))
                self.slope_pct = max(self.slope_pct, float(100 * np.linalg.norm(gradient)))
        self.knots = list(heights)

    def __call__(self, x, y):
        p = Point(x, y)
        if not self.region.covers(p):
            p = nearest_points(self.region, p)[0]
        tri, a, h, gradient = min(self.tris, key=lambda face: face[0].distance(p))
        return float(h + (np.array(p.coords[0]) - a) @ gradient)


@lru_cache(maxsize=128)
def _surface(signature):
    data = json.loads(signature)
    if "profile" in data:
        return Profile(data["profile"])
    if "steps" in data:
        return Steps(data["steps"])
    region = union_all([polygon(part) for part in data["polys"]])
    if not region.is_valid or region.is_empty:
        raise ValueError("points 分区多边形无效")
    return Points(data["points"], region)


def surface(zone):
    if sum(key in zone for key in ("elev_m", *MODES)) != 1:
        raise ValueError("坡面分区须在 elev_m、profile、points、steps 中选一种")
    keys = ("profile",) if "profile" in zone else ("steps",) if "steps" in zone else ("points", "polys")
    return _surface(json.dumps({key: zone[key] for key in keys}, sort_keys=True))


def z(area_data, x, y):
    """Elevation for a ground zone, or for a point covered by an area's ground polygons.

    A full area yields its default_ground_m (0 when omitted) outside its ground polygons.
    Give a zone directly when sampling its boundary or snapping to that specific zone.
    """
    if "ground" not in area_data:
        return surface(area_data)(x, y) if sloped(area_data) else area_data.get("elev_m")
    p = Point(x, y)
    for zone in area_data["ground"]:
        if any(polygon(part).covers(p) for part in zone["polys"]):
            return z(zone, x, y)
    return area_data.get("default_ground_m", 0)


def lines(geometry):
    if geometry.geom_type in ("LineString", "LinearRing") and not geometry.is_empty:
        yield geometry
    elif hasattr(geometry, "geoms"):
        for g in geometry.geoms:
            yield from lines(g)


def line_samples(geometry):
    for line in lines(geometry):
        coords = list(line.coords)
        for a, b in zip(coords, coords[1:]):
            n = max(1, math.ceil(math.dist(a, b) / STEP_M))
            yield from map(tuple, np.linspace(a, b, n + 1))


def grid(region):
    """Half-metre grid, with an interior point even in sub-grid pieces and in narrow strips."""
    if region.is_empty:
        return
    if region.geom_type != "Polygon":
        for part in region.geoms:
            yield from grid(part)
        return
    yield tuple(region.representative_point().coords[0])
    x0, y0, x1, y1 = region.bounds
    for x in np.linspace(x0, x1, max(2, math.ceil((x1 - x0) / STEP_M) + 1)):
        strip = region.intersection(LineString([(x, y0), (x, y1)]))
        for line in lines(strip):
            n = max(1, math.ceil(line.length / STEP_M))
            for k in range(n):
                p = line.interpolate((k + 0.5) / n, normalized=True)
                if region.contains(p):
                    yield p.x, p.y
