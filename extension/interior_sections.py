"""Slice watertight shell meshes into floor regions, including interior voids."""

from collections import Counter, defaultdict
from math import hypot

from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt

from .geometry import cut_panel, footprint, inside_loop, segments


SECTION_TOLERANCE = 0.000001
FLOOR_LEVEL_TOLERANCE = 0.001


def floor_bands(items):
    bands = []
    for height, item in sorted(items, key=lambda entry: entry[0]):
        if not bands or height - bands[-1][0] > FLOOR_LEVEL_TOLERANCE:
            bands.append((height, []))
        bands[-1][1].append(item)
    return bands


def _bridge_open_adjacency(adjacency, z):
    """Attempt to close open wall chains (degree-1 vertices) by greedy shortest endpoint pairing."""
    odd = sorted(v for v, nbrs in adjacency.items() if len(nbrs) == 1)
    while len(odd) >= 2:
        a = odd.pop(0)
        b = min(odd, key=lambda pt: (Vector(pt) - Vector(a)).length_squared)
        odd.remove(b)
        if b not in adjacency[a]:
            adjacency[a].add(b)
            adjacency[b].add(a)
    # Remove any isolated or degree!=2 stragglers cleanly so trace_loops handles valid components.
    stale = [v for v, nbrs in adjacency.items() if len(nbrs) != 2]
    for v in stale:
        for nbr in list(adjacency.get(v, ())):
            adjacency[nbr].discard(v)
        adjacency.pop(v, None)


def section_loops(triangles, elevation, allow_open=False):
    adjacency = defaultdict(set)
    for triangle in triangles:
        crossings = []
        for a, b in segments(triangle):
            if (a.z > elevation) != (b.z > elevation):
                low, high = (a, b) if a.z < b.z else (b, a)
                t = (elevation - low.z) / (high.z - low.z)
                crossings.append((round(low.x + (high.x - low.x) * t, 6),
                                  round(low.y + (high.y - low.y) * t, 6)))
        if len(crossings) == 2 and crossings[0] != crossings[1]:
            a, b = crossings
            adjacency[a].add(b)
            adjacency[b].add(a)
    if allow_open and any(len(n) != 2 for n in adjacency.values()):
        _bridge_open_adjacency(adjacency, elevation)
    return trace_loops(adjacency, elevation)


def trace_loops(adjacency, elevation, label="Floor"):
    if any(len(neighbors) != 2 for neighbors in adjacency.values()):
        raise ValueError(f"{label} boundaries must form closed loops near height {elevation:.3f} m")
    loops = []
    while adjacency:
        start = min(adjacency)
        point = min(adjacency[start])
        outline = [start]
        previous = start
        while point != start:
            outline.append(point)
            neighbor, = adjacency.pop(point) - {previous}
            previous, point = point, neighbor
        del adjacency[start]
        corners = []
        for i, (x, y) in enumerate(outline):
            a, b = outline[i - 1], outline[(i + 1) % len(outline)]
            dx, dy = x - a[0], y - a[1]
            ex, ey = b[0] - x, b[1] - y
            if dx * ex + dy * ey <= 0 or abs(dx * ey - dy * ex) > SECTION_TOLERANCE * hypot(dx + ex, dy + ey):
                corners.append((x, y))
        loops.append(footprint(corners, f"{label} outline at {elevation:.3f} m", SECTION_TOLERANCE, 0.0001))
    return loops


def shared_section(sections, elevation, crossed=(), *, union=False, label="Floor"):
    outer, *rest = sections
    if not union and (not outer or any(not section for section in rest)):
        return []
    if not crossed and all(part == outer for part in rest):
        return outer
    points, edges = [], []
    for section in (*sections, crossed):
        for loop in section:
            offset = len(points)
            points.extend(loop)
            edges.extend((offset + i, offset + (i + 1) % len(loop)) for i in range(len(loop)))
    points, _, faces, *_ = delaunay_2d_cdt([Vector(p) for p in points], edges, [], 0, SECTION_TOLERANCE, False)
    boundary = Counter()
    combine = any if union else all
    for face in faces:
        triangle = [tuple(points[i]) for i in face]
        x, y = (sum(p[axis] for p in triangle) / len(triangle) for axis in (0, 1))
        if (combine(sum(inside_loop(x, y, loop) for loop in section) % 2 for section in sections)
                and not any(inside_loop(x, y, outline) for outline in crossed)):
            boundary.update(frozenset(edge) for edge in segments(triangle))
    adjacency = defaultdict(set)
    for pair, count in boundary.items():
        if count == 1 and len(pair) == 2:
            a, b = pair
            adjacency[a].add(b)
            adjacency[b].add(a)
    return trace_loops(adjacency, elevation, label)


def projecting_walls(triangles, low, high):
    """Exclude any XY region crossed by the shell within the slab thickness."""
    for triangle in triangles:
        if min(p.z for p in triangle) >= high or max(p.z for p in triangle) <= low:
            continue
        polygon = clip_axis(list(triangle), 2, low, 1)
        polygon = clip_axis(polygon, 2, high, -1)
        outline = [(p.x, p.y) for p in polygon]
        if abs(sum(a * d - b * c for (a, b), (c, d) in segments(outline))) > 1e-8:
            yield outline


def floor_regions(data, vertices, floors, storey_height, thickness, allow_open=False):
    """Return (floor top, floor bottom, boundary, holes) for each derived zone."""
    edge_uses = Counter(frozenset(edge) for face in data.polygons for edge in face.edge_keys)
    if not allow_open and any(count != 2 for count in edge_uses.values()):
        raise ValueError("Automatic floors require a closed shell. Tag existing floor faces for an open shell.")
    data.calc_loop_triangles()
    triangles = [tuple(vertices[index] for index in tri.vertices) for tri in data.loop_triangles]
    elevations = sorted({p.z for tri in triangles for p in tri})
    if not elevations:
        return
    base, top = elevations[0], elevations[-1]
    for level in range(floors):
        z = base + (0.02 if not level else level * storey_height)
        if z + 0.10 >= top:
            break
        low = max(z - thickness, base + 0.002)
        sections = [section_loops(triangles, height, allow_open=allow_open) for height in (low - 0.0001, z + 0.0001)]
        if allow_open and (not sections[0] or not sections[1]):
            continue
        loops = shared_section(sections, z, tuple(projecting_walls(triangles, low, z)))
        for outer, holes in nested_regions(loops):
            yield z, low, outer, holes


def nested_regions(loops):
    parents = [{other for other, enclosing in enumerate(loops)
                if other != index and inside_loop(*loop[0], enclosing)} for index, loop in enumerate(loops)]
    for index, loop in enumerate(loops):
        if len(parents[index]) % 2 == 0:
            yield loop, [loops[other] for other, lineage in enumerate(parents) if lineage == parents[index] | {index}]


def build_floor_slab(mesh, outer, holes, low, high):
    cut_panel(mesh, outer, holes, lambda x, y: (x, y, high), "Floor", exact_vertices=True)
    cut_panel(mesh, outer, holes, lambda x, y: (x, y, low), "Floor", reverse=True, exact_vertices=True)
    for boundary in (outer, *(hole[::-1] for hole in holes)):
        for start, end in segments(boundary):
            mesh.face([(*start, low), (*end, low), (*end, high), (*start, high)], "Floor")


def clip_axis(polygon, axis, limit, direction):
    output = []
    for a, b in segments(polygon):
        first = direction * (a[axis] - limit)
        second = direction * (b[axis] - limit)
        if first >= 0:
            output.append(a)
        if first * second < 0:
            output.append(a.lerp(b, first / (first - second)))
    return output


def ceiling_query(triangles, to_local):
    overhead = []
    for triangle in triangles:
        a, b, c = (to_local(p) for p in triangle)
        if max(a.z, b.z, c.z) <= 0.001 or abs((b - a).cross(c - a).z) <= 1e-8:
            continue
        plane = clip_axis([a, b, c], 2, 0.001, 1)
        xs, ys, _ = zip(*plane)
        overhead.append((min(xs), max(xs), min(ys), max(ys), plane))

    def available(left, right, near, far):
        height = float("inf")
        for min_x, max_x, min_y, max_y, plane in overhead:
            if max_x < left or min_x > right or max_y < near or min_y > far:
                continue
            area = clip_axis(plane, 0, left, 1)
            area = clip_axis(area, 0, right, -1)
            area = clip_axis(area, 1, near, 1)
            area = clip_axis(area, 1, far, -1)
            if area:
                height = min(height, *(point.z for point in area))
        return height

    return available
