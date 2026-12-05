"""Piecewise planar roofs generated from non-rectangular footprints."""

from collections import defaultdict
from math import atan2, floor, tan

from mathutils import Vector
from mathutils.geometry import tessellate_polygon

from .authored_roofs import dress_authored_roof
from .drainage import EaveRun
from .geometry import offset_polygon, segments


EPSILON = 1e-6
THICKNESS = 0.12


def turn(a, b):
    return a.x * b.y - a.y * b.x


def is_convex(outline):
    points = [Vector(p) for p in outline]
    edges = [b - a for a, b in segments(points)]
    return all(turn(edges[i - 1], edge) >= -EPSILON for i, edge in enumerate(edges))


def clip(polygon, distance):
    """Clip a convex polygon to a half-plane defined by signed distance."""
    result = []
    for a, b in segments(polygon):
        da, db = distance(a), distance(b)
        da = 0 if abs(da) < EPSILON else da
        db = 0 if abs(db) < EPSILON else db
        if da >= 0:
            result.append(a)
        if (da < 0 < db) or (db < 0 < da):
            if tuple(a) <= tuple(b):
                result.append(a.lerp(b, da / (da - db)))
            else:
                result.append(b.lerp(a, db / (db - da)))
    return result


def coordinate(point):
    return tuple(round(v, 6) for v in point)


def merge_cells(cells):
    edges = set()
    for cell in cells:
        path = list(dict.fromkeys(coordinate(point) for point in cell))
        if len(path) < 3:
            continue
        if sum(a[0] * b[1] - a[1] * b[0] for a, b in segments(path)) < 1e-8:
            continue
        for a, b in segments(path):
            if (b, a) in edges:
                edges.remove((b, a))
            else:
                edges.add((a, b))
    outgoing = defaultdict(set)
    for a, b in edges:
        outgoing[a].add(b)
    result = []
    while edges:
        start, following = min(edges)
        path = [start]
        previous, current = start, following
        while True:
            edges.remove((previous, current))
            outgoing[previous].remove(current)
            if current == start:
                break
            path.append(current)
            next_steps = outgoing[current]
            if not next_steps:
                raise ValueError("The clipped roof has an open boundary")
            incoming = Vector(current) - Vector(previous)

            def bend(point):
                onward = Vector(point) - Vector(current)
                return atan2(turn(incoming, onward), incoming.dot(onward))

            previous, current = current, max(sorted(next_steps), key=bend)
        if len(path) >= 3:
            result.append(path)
    return result


def welded_paths(cells):
    """Share intersections calculated from independent roof planes."""
    tolerance = 1e-5
    buckets = defaultdict(list)
    for face in cells:
        path = []
        for x, y in face:
            i, j = floor(x / tolerance), floor(y / tolerance)
            existing = next((point for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                             for point in buckets[i + dx, j + dy]
                             if abs(x - point[0]) < tolerance and abs(y - point[1]) < tolerance), None)
            if existing is None:
                existing = (x, y)
                buckets[i, j].append(existing)
            path.append(existing)
        yield list(dict.fromkeys(path))


def roof_panels(outline, perimeter, style, pitch, front, gable_end_first):
    points = [Vector(p) for p in outline]
    outside = [Vector(p) for p in perimeter]
    slope = tan(pitch)
    if style == "HIP":
        if not is_convex(outline):
            raise ValueError("Use a gable or shed roof for a concave footprint")
        distances = []
        for a, b in segments(points):
            axis = (b - a).normalized()
            inward = Vector((-axis.y, axis.x))
            intercept = inward.dot(a)
            if not any((inward - n).length < EPSILON and abs(k - intercept) < EPSILON for n, k in distances):
                distances.append((inward, intercept))
        facets = []
        for n, k in distances:
            cell = outside
            for m, l in distances:
                if m != n or l != k:
                    cell = clip(cell, lambda p: (m - n).dot(p) + k - l)
                    if len(cell) < 3:
                        break
            if len(cell) >= 3:
                facets.append([coordinate(p) for p in cell])
        return facets, lambda p: min((n.dot(Vector(p)) - k) * slope for n, k in distances), None

    along = (Vector(front[1]) - Vector(front[0])).normalized()
    across = along if gable_end_first and style == "GABLE" else Vector((-along.y, along.x))
    minimum = min(across.dot(p) for p in points)
    maximum = max(across.dot(p) for p in points)
    if style == "SHED":
        return [perimeter], lambda p: (across.dot(Vector(p)) - minimum) * slope, None
    middle = (minimum + maximum) / 2
    triangles = tessellate_polygon([[Vector((*p, 0)) for p in outside]])
    cells = []
    for triangle in triangles:
        a, b, c = (outside[i] for i in triangle)
        cells.append((a, b, c) if turn(b - a, c - a) > 0 else (a, c, b))
    if not cells:
        raise ValueError("The gable roof perimeter could not be triangulated")
    facets = []
    for sign in (-1, 1):
        facets.extend(merge_cells([clip(cell, lambda p: sign * (across.dot(p) - middle)) for cell in cells]))
    return (facets, lambda p: min(across.dot(Vector(p)) - minimum, maximum - across.dot(Vector(p))) * slope,
            lambda p: across.dot(Vector(p)) - middle)


def render_polygon_roof(mesh, outline, top, style, pitch, eave, slots, wall_sides, drain_overrides,
                        foundation, gable_end_first, settings, receivers):
    front = next((a, b) for a, b in segments(outline) if wall_sides[frozenset((a, b))][0] == "1")
    perimeter = offset_polygon(outline, eave) if eave > 0 else outline
    if not perimeter:
        raise ValueError("Reduce the eave overhang for this footprint")
    cells, height, ridge_plane = roof_panels(outline, perimeter, style, pitch, front, gable_end_first)
    if not cells:
        raise ValueError("No roof planes are available for this footprint")
    node_ids, roofs, rims = {}, [], {}
    for face, path in enumerate(welded_paths(cells)):
        if len(path) < 3:
            continue
        lower = [(*p, top + height(p)) for p in path]
        upper = [Vector((x, y, z + THICKNESS)) for x, y, z in lower]
        ids = [node_ids.setdefault(p, len(node_ids)) for p in path]
        roofs.append((face, ids, upper))
        mesh.face(upper, "Roof")
        mesh.face(lower[::-1], "Roof")
        for i, pair in enumerate(segments(ids)):
            j = (i + 1) % len(ids)
            key = frozenset(pair)
            if key in rims:
                del rims[key]
            else:
                rims[key] = [lower[i], lower[j], upper[j], upper[i]]
    for strip in rims.values():
        mesh.face(strip, "Trim")

    for a, b in segments(outline):
        parts = [a, b]
        if ridge_plane:
            da, db = ridge_plane(a), ridge_plane(b)
            if da * db < 0:
                parts.insert(1, tuple(Vector(a).lerp(Vector(b), da / (da - db))))
        for p, q in zip(parts, parts[1:]):
            heights = (max(0, height(p)), max(0, height(q)))
            if max(heights) > EPSILON:
                poly = [(*p, top), (*q, top), (*q, top + heights[1]), (*p, top + heights[0])]
                mesh.face(list(dict.fromkeys(poly)), "Wall")

    used_sides = set()
    wall_edges = list(segments(outline))
    overhang_edges = [(Vector(a), Vector(b) - Vector(a)) for a, b in segments(perimeter)]

    def resolve(downhill, index):
        eave_a, eave_b = downhill.start.to_2d(), downhill.end.to_2d()
        direction = (eave_b - eave_a).normalized()
        for edge_index, (start, run) in enumerate(overhang_edges):
            if max(abs(turn(run, p - start)) for p in (eave_a, eave_b)) > 1e-4 * run.length:
                continue
            if not all(-1e-4 <= (p - start).dot(run) <= run.length_squared + 1e-4
                       for p in (eave_a, eave_b)):
                continue
            a, b = wall_edges[edge_index]
            side, first = wall_sides[frozenset((a, b))]
            key = f"{side}.{index + 1}" if index is not None and side in used_sides else side
            if index is not None:
                used_sides.add(side)
            av, bv = Vector(a), Vector(b)
            wall_length = (bv - av).dot(direction)
            low = max(0.0, (eave_a - av).dot(direction))
            high = min(wall_length, (eave_b - av).dot(direction))
            blockers = tuple((left - low, right - low) for left, right in mesh.drain_blockers.get((a, b), ()))
            head, end = av + direction * low, av + direction * high
            if high - low > 0.2:
                return EaveRun(tuple(downhill.start), tuple(downhill.end), key, (*head, top), (*end, top),
                               a == first, -foundation, blockers, (low / wall_length, high / wall_length), THICKNESS)
            break
        return EaveRun(tuple(downhill.start), tuple(downhill.end), f"R{index + 1}" if index is not None else "",
                       None, None, fascia_depth=THICKNESS)

    dress_authored_roof(mesh, roofs, [], {}, slots, settings, drain_overrides,
                        eave_resolver=resolve, receivers=receivers, deck_drop=THICKNESS)
