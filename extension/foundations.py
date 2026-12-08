"""Fit foundations and ground-level drainage to explicitly marked shell edges."""

from collections import defaultdict
from dataclasses import dataclass

import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import intersect_line_line_2d, intersect_point_line

from .geometry import fit_foundation, fit_foundation_flashing, foundation_outline, inside_loop, segments
from .interior_sections import trace_loops


FOUNDATION_EDGE = "builderpro_foundation_edge"
FOUNDATION_BASIS = "builderpro_foundation_basis"


def terrain_sampler(terrain_name, depsgraph, scale, origin_world):
    """Build a vertical raycast sampler against a scene mesh in local-origin meter coordinates."""
    if not terrain_name:
        return None
    terrain = bpy.data.objects.get(terrain_name)
    if terrain is None or terrain.type != 'MESH' or depsgraph is None:
        return None
    bvh = BVHTree.FromObject(terrain, depsgraph)
    if bvh is None:
        return None
    t_world = terrain.matrix_world.copy()
    t_inv = t_world.inverted()
    down = (t_inv.to_3x3() @ Vector((0.0, 0.0, -1.0))).normalized()

    def sample(x_m, y_m, fallback_m):
        top_w = origin_world + Vector((x_m / scale, y_m / scale, fallback_m / scale + 500.0 / scale))
        top_l = t_inv @ top_w
        hit, _, _, _ = bvh.ray_cast(top_l, down, 2000.0 / scale)
        if hit is None:
            return fallback_m
        hit_w = t_world @ hit
        return (hit_w.z - origin_world.z) * scale

    return sample


def enclosing_loops(loops, label="Foundation"):
    edges = [[(Vector(a), Vector(b)) for a, b in segments(loop)] for loop in loops]
    bounds = [(min(x for x, _ in loop), min(y for _, y in loop), max(x for x, _ in loop), max(y for _, y in loop))
              for loop in loops]
    for i, (x0, y0, x1, y1) in enumerate(bounds):
        for j in range(i + 1, len(bounds)):
            u0, v0, u1, v1 = bounds[j]
            if x0 > u1 or x1 < u0 or y0 > v1 or y1 < v0:
                continue
            first, second = edges[i], edges[j]
            for a, b in first:
                for c, d in second:
                    if intersect_line_line_2d(a, b, c, d) is not None:
                        raise ValueError(f"{label} outlines intersect. Review their boundaries or reduce the offset.")
                    for p, u, v in ((a, c, d), (c, a, b)):
                        nearest, fraction = intersect_point_line(p, u, v)
                        if 0 <= fraction <= 1 and (nearest - p).length_squared < 1e-12:
                            raise ValueError(f"{label} outlines touch. Review their boundaries or reduce the offset.")
    return [{j for j, other in enumerate(loops) if j != i and inside_loop(*loop[0], other)}
            for i, loop in enumerate(loops)]


@dataclass
class FoundationContact:
    datum: float
    ground: float
    top: float
    edges: list

    def on_wall(self, wall_start, wall_end, ground, blockers):
        if abs(ground - self.datum) > 0.04:
            return None
        start, end = (Vector(point[:2]) for point in (wall_start, wall_end))
        axis = (end - start).normalized()
        across = Vector((-axis.y, axis.x))
        length = (end - start).length
        for a, b, projected in self.edges:
            left, right = Vector(a) - start, Vector(b) - start
            first, last = axis.dot(left), axis.dot(right)
            if (first <= 0.04 and last >= length - 0.04
                    and abs(across.dot(left)) < 0.035 and abs(across.dot(right)) < 0.035):
                projection = -across.dot(Vector(projected) - Vector(a))
                step = (self.top, projection) if projection > 1e-6 else None
                return self.ground, tuple((u + first, v + first) for u, v in blockers[(a, b)]), step
        return None


def plan_foundation(pairs, projection, basis=None):
    low = min(p.z for pair in pairs for p in pair)
    high = max(p.z for pair in pairs for p in pair)
    if high - low > 0.001:
        raise ValueError("Assign foundation edges at the same height within 1 mm")
    datum = low
    adjacency = defaultdict(set)
    for a, b in pairs:
        start, end = tuple(a.to_2d()), tuple(b.to_2d())
        if start == end or end in adjacency[start]:
            raise ValueError("Foundation edges must be unique and have nonzero length")
        adjacency[start].add(end)
        adjacency[end].add(start)
    loops = trace_loops(adjacency, datum, "Foundation")
    nesting = enclosing_loops(loops)
    loops = [loop[::-1] if len(parents) % 2 else loop for loop, parents in zip(loops, nesting)]
    if basis is None or not projection:
        perimeters = [foundation_outline(loop, projection) for loop in loops]
    else:
        determinant = basis.determinant()
        if abs(determinant) <= 1e-10:
            raise ValueError("The foundation projection needs a nonzero horizontal scale")
        inverse = basis.inverted()
        width = projection if determinant > 0 else -projection
        perimeters = [[tuple(basis @ Vector(p)) for p in foundation_outline(
            [tuple(inverse @ Vector(v)) for v in loop], width)] for loop in loops]
    if projection and enclosing_loops(perimeters) != nesting:
        raise ValueError("The foundation offset closes a courtyard or overlaps another foundation")
    return datum, loops, perimeters, nesting


def _fit_stepped_foundation(mesh, pairs, depth, offset, projection, terrain_fn, embed):
    """Build per-edge stepped/sloped foundation walls anchored to edge Z or terrain Z."""
    thickness = max(0.24, projection + 0.18)
    edges = []
    min_ground = float('inf')
    for a, b in pairs:
        run = (b - a).to_2d()
        if run.length < 0.001:
            continue
        axis = run.normalized()
        outward = Vector((axis.y, -axis.x))
        a2, b2 = a.to_2d(), b.to_2d()
        pa, pb = a2 + outward * projection, b2 + outward * projection
        ia, ib = a2 - outward * (thickness - projection), b2 - outward * (thickness - projection)
        ta, tb = a.z + offset, b.z + offset
        la_def, lb_def = a.z + offset - depth, b.z + offset - depth
        la = min(la_def, terrain_fn(pa.x, pa.y, la_def) - embed) if terrain_fn else la_def
        lb = min(lb_def, terrain_fn(pb.x, pb.y, lb_def) - embed) if terrain_fn else lb_def
        min_ground = min(min_ground, la, lb)
        top_pts = [(*pa, ta), (*pb, tb), (*ib, tb), (*ia, ta)]
        bot_pts = [(*ia, la), (*ib, lb), (*pb, lb), (*pa, la)]
        mesh.face(top_pts, "Foundation")
        mesh.face(bot_pts, "Foundation")
        mesh.face([(*pa, la), (*pb, lb), (*pb, tb), (*pa, ta)], "Foundation")
        mesh.face([(*ib, lb), (*ia, la), (*ia, ta), (*ib, tb)], "Foundation")
        mesh.face([(*ia, la), (*pa, la), (*pa, ta), (*ia, ta)], "Foundation")
        mesh.face([(*pb, lb), (*ib, lb), (*ib, tb), (*pb, tb)], "Foundation")
        edges.append((tuple(a2), tuple(b2), tuple(pa)))
    datum = min(p.z for pair in pairs for p in pair)
    if min_ground == float('inf'):
        min_ground = datum + offset - depth
    return FoundationContact(datum, min_ground, datum + offset, edges)


def fit_shell_foundation(mesh, source, vertices, matrix, settings, depsgraph=None, scale=1.0):
    data = source.data
    tag = data.attributes.get(FOUNDATION_EDGE)
    if tag is None:
        return None
    if tag.data_type != 'INT' or tag.domain != 'EDGE':
        raise ValueError("Foundation assignments must be an integer edge attribute")
    depth = settings["foundation"]
    if depth <= 0:
        return None
    pairs = [(vertices[a], vertices[b]) for edge in data.edges if tag.data[edge.index].value
             for a, b in (edge.vertices,)]
    if not pairs:
        return None
    projection = settings["foundation_projection"]
    offset = settings["foundation_offset"]
    embed = settings.get("terrain_embed", 0.25)
    t_fn = terrain_sampler(settings.get("terrain_object", ""), depsgraph, scale, source.matrix_world.translation)
    stepped = settings.get("foundation_stepped", False)
    low_z = min(p.z for pair in pairs for p in pair)
    high_z = max(p.z for pair in pairs for p in pair)
    if (stepped or t_fn is not None) and high_z - low_z > 0.001:
        return _fit_stepped_foundation(mesh, pairs, depth, offset, projection, t_fn, embed)
    stored_basis = source.get(FOUNDATION_BASIS)
    basis = matrix.to_2x2() @ Matrix((stored_basis[:2], stored_basis[2:])) if stored_basis else None
    datum, loops, perimeters, nesting = plan_foundation(pairs, projection, basis)
    vented_joint = settings["foundation_joint"] == 'VENTED' and depth - offset > 0.06
    vents = settings["ventilation_parts"] and depth >= 0.18 and not vented_joint
    for i, parents in enumerate(nesting):
        if len(parents) % 2:
            continue
        region = [i, *(j for j, ancestors in enumerate(nesting) if ancestors == parents | {i})]
        fit_foundation(mesh, [loops[j] for j in region], [perimeters[j] for j in region], datum, depth, offset,
                       lambda _a, _b: vents, cap_at_wall=False, vented_joint=vented_joint, projection=projection,
                       terrain_fn=t_fn, terrain_embed=embed)
    if vented_joint:
        fit_foundation_flashing(mesh, loops, datum)
    edges = [(a, b, p) for loop, perimeter in zip(loops, perimeters) for (a, b), p in zip(segments(loop), perimeter)]
    ground_z = datum + offset - depth
    if t_fn is not None and edges:
        ground_z = min(ground_z, *(t_fn(p[0], p[1], ground_z) - embed for _, _, p in edges))
    return FoundationContact(datum, ground_z, datum + offset, edges)
