"""Curved and sloped/terrain-following street lot generators for district layouts."""

from math import atan2
from random import Random

from mathutils import Vector


def _ordered_polyline(edges, verts):
    """Order mesh edges from an evaluated curve into a continuous vertex chain."""
    adj = {}
    for a, b in edges:
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    if not adj:
        return []
    start = next((idx for idx, nbs in adj.items() if len(nbs) == 1), next(iter(adj)))
    chain = [verts[start].co.copy()]
    visited = {start}
    prev = start
    cur = adj[start][0]
    while True:
        chain.append(verts[cur].co.copy())
        visited.add(cur)
        nxt = next((n for n in adj[cur] if n != prev and n not in visited), None)
        if nxt is None:
            break
        prev, cur = cur, nxt
    return chain


def street_elevation(x, y, along_dist, slope_grade, terrain_fn=None):
    """Return base Z elevation in meters along a sloped road or terrain sampler."""
    if terrain_fn is not None:
        return float(terrain_fn(x, y))
    return float(along_dist * slope_grade)


def sample_curve_street(curve_obj, depsgraph, count, width, depth, gap, street_width,
                        both_sides, seed, varied, scale, slope_grade=0.0, terrain_fn=None):
    """Yield (world_pos, lot_width, lot_depth, yaw, key, opposite, along_dist) along curve_obj."""
    if curve_obj is None or depsgraph is None:
        return
    eval_obj = curve_obj.evaluated_get(depsgraph)
    eval_mesh = None
    try:
        eval_mesh = eval_obj.to_mesh()
        if not eval_mesh or not eval_mesh.vertices or not eval_mesh.edges:
            raise ValueError(f"Curve '{curve_obj.name}' has no evaluated spline segments")
        mat = curve_obj.matrix_world
        pts = _ordered_polyline([e.vertices[:] for e in eval_mesh.edges], eval_mesh.vertices)
        world_pts = [mat @ p for p in pts]
    finally:
        if eval_mesh is not None:
            eval_obj.to_mesh_clear()

    if len(world_pts) < 2:
        raise ValueError(f"Curve '{curve_obj.name}' must have at least two points")

    cum_len = [0.0]
    for a, b in zip(world_pts, world_pts[1:]):
        cum_len.append(cum_len[-1] + ((b.to_2d() - a.to_2d()).length * scale))
    total_len = cum_len[-1]
    if total_len < 1.0:
        raise ValueError(f"Curve '{curve_obj.name}' is too short for street lots")

    def sample_at(dist):
        d = max(0.0, min(total_len, dist))
        for i in range(len(cum_len) - 1):
            d0, d1 = cum_len[i], cum_len[i + 1]
            if d <= d1 + 1e-6 or i == len(cum_len) - 2:
                span = max(1e-6, d1 - d0)
                t = (d - d0) / span
                p = world_pts[i].lerp(world_pts[i + 1], t)
                seg = (world_pts[i + 1].to_2d() - world_pts[i].to_2d())
                tang = seg.normalized() if seg.length > 1e-6 else Vector((1.0, 0.0))
                norm = Vector((-tang.y, tang.x))
                return p, tang, norm
        return world_pts[-1], Vector((1.0, 0.0)), Vector((0.0, 1.0))

    for row, sign in enumerate((1, -1) if both_sides else (1,)):
        rng = Random(2 * seed + row)
        widths = [max(4.0, width * rng.uniform(0.75, 1.25)) for _ in range(count)] if varied else [width] * count
        gaps = [gap + rng.uniform(0, min(width * 0.18, 1.5)) for _ in range(count - 1)] if varied else [gap] * (count - 1)
        need = sum(widths) + sum(gaps)
        offset0 = max(0.0, (total_len - need) * 0.5)
        cursor_d = offset0
        for index, (lw, g) in enumerate(zip(widths, [*gaps, 0.0]), 1):
            center_d = min(total_len, cursor_d + lw * 0.5)
            ld = max(4.0, depth * rng.uniform(0.84, 1.18)) if varied else depth
            setback = rng.choice((0.0, 0.0, 0.4, 0.8, 1.4)) if varied else 0.0
            base_pt, tang, norm = sample_at(center_d)
            lateral = sign * ((street_width + ld) * 0.5 + setback) / scale
            px = base_pt.x + norm.x * lateral
            py = base_pt.y + norm.y * lateral
            base_z = base_pt.z if abs(slope_grade) < 1e-6 and terrain_fn is None else (
                street_elevation(px * scale, py * scale, center_d, slope_grade, terrain_fn) / scale
            )
            yaw = atan2(tang.y, tang.x)
            key = f"{'North' if row == 0 else 'South'} lot {index:02}"
            yield Vector((px, py, base_z)), lw, ld, yaw, key, (row == 1), center_d
            cursor_d += lw + g
