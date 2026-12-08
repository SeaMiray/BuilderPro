"""Deform mesh collections along the measured length of a tagged path."""

from bisect import bisect_left, bisect_right
from collections import Counter
from functools import cmp_to_key
import re

import bpy
from mathutils import Matrix

from .warping import collection_parts, object_parts


EPSILON = 1e-7
NAME_DIGITS = re.compile(rb"[0-9]+")


def compare_members(a, b):
    """Match Collection Info's case-insensitive natural order, including Blender name suffixes."""
    first, second = a.name.encode(), b.name.encode()
    folded_first, folded_second = first.lower(), second.lower()
    i = j = pad_order = 0
    while i < len(first) and j < len(second):
        digits = NAME_DIGITS.match(first, i), NAME_DIGITS.match(second, j)
        if all(digits):
            number_a, number_b = (sample.group() for sample in digits)
            value_a, value_b = int(number_a), int(number_b)
            if value_a != value_b:
                return value_a - value_b
            pad_order = pad_order or len(number_a) - len(number_b)
            i, j = (sample.end() for sample in digits)
            continue
        char_a, char_b = folded_first[i], folded_second[j]
        if char_a != char_b:
            if char_a == ord(".") or char_b == ord("."):
                return -1 if char_a == ord(".") else 1
            return char_a - char_b
        i += 1
        j += 1
    return pad_order or (first > second) - (first < second)


def bend_parts(collection, scale, depsgraph, picking):
    if not picking:
        return (list(collection_parts(collection, scale, depsgraph)),)

    members = sorted([*collection.children, *collection.objects], key=cmp_to_key(compare_members))
    if len({member.name for member in members}) != len(members):
        raise ValueError("Name each bent collection alternative uniquely to preserve its order")
    return tuple(list(collection_parts(member, scale, depsgraph)) if isinstance(member, bpy.types.Collection)
                 else list(object_parts(member, scale, depsgraph, Matrix.Identity(4))) for member in members)


def joint(a, b):
    out = []
    for first, second in ((a.inward, b.inward), (a.upright, b.upright)):
        denom = max(0.25, 1.0 + first.dot(second))
        out.append((first + second) / denom)
    return tuple(out)


def path_frames(path, closed):
    start = joint(path[-1], path[0]) if closed else (path[0].inward, path[0].upright)
    end = start if closed else (path[-1].inward, path[-1].upright)
    return [start, *(joint(a, b) for a, b in zip(path, path[1:])), end]


def clip_at(points, boundary, keep_above):
    """Clip a triangle slice while carrying its face-corner UVs."""
    clipped = []
    for i, a in enumerate(points):
        b = points[(i + 1) % len(points)]
        distance_a, distance_b = a[0] - boundary, b[0] - boundary
        keep_a = distance_a >= 0 if keep_above else distance_a <= 0
        keep_b = distance_b >= 0 if keep_above else distance_b <= 0
        if keep_a:
            clipped.append(a)
        if keep_a != keep_b and distance_a and distance_b:
            t = distance_a / (distance_a - distance_b)
            xyz = (boundary, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)
            uv = a[3].lerp(b[3], t) if a[3] is not None else None
            clipped.append((*xyz, uv))
    return clipped


def check_section(path, frames, starts, ends, low, high, points):
    y_min, y_max = min(point[1] for point in points), max(point[1] for point in points)
    z_min, z_max = min(point[2] for point in points), max(point[2] for point in points)
    for index in range(bisect_right(ends, low + EPSILON), bisect_left(ends, high - EPSILON) + 1):
        span = path[index]
        before, after = frames[index:index + 2]
        shift_y = (after[0] - before[0]).dot(span.tangent)
        shift_z = (after[1] - before[1]).dot(span.tangent)
        minimum = min(y_min * shift_y, y_max * shift_y) + min(z_min * shift_z, z_max * shift_z)
        if ends[index] - starts[index] + minimum <= EPSILON:
            raise ValueError("The edge part folds inside the turn. Use a narrower part or a larger bend radius.")


def matching_seam_caps(parts, bounds):
    contours = [Counter(), Counter()]
    for vertices, triangles, _ in parts:
        for indices, *_ in triangles:
            points = [vertices[i] for i in indices]
            for axis_x, section in zip(bounds, contours):
                if all(abs(point.x - axis_x) <= EPSILON for point in points):
                    yz = [(round(point.y, 7), round(point.z, 7)) for point in points]
                    section.update(frozenset((a, b)) for a, b in zip(yz, yz[1:] + yz[:1]))
    first, last = ({edge for edge, count in section.items() if count == 1} for section in contours)
    return bool(first and first == last)


def bend_module(mesh, parts, path, frames, ends, station, reference, factor, offset_out, offset_up, budget,
                join_seam=False):
    starts = (0.0, *ends[:-1])
    for vertices, triangles, _ in parts:
        if not triangles:
            continue
        coordinates = [(station + point.x * factor - reference,
                        point.y - offset_out, point.z + offset_up) for point in vertices]
        low, high = max(0.0, min(point[0] for point in coordinates)), min(ends[-1], max(point[0] for point in coordinates))
        if high - low > EPSILON:
            check_section(path, frames, starts, ends, low, high, coordinates)
        for indices, uv, role, smooth in triangles:
            points = [(*coordinates[vertex], uv[i] if uv else None) for i, vertex in enumerate(indices)]
            low, high = min(point[0] for point in points), max(point[0] for point in points)
            if high < -EPSILON or low > ends[-1] + EPSILON:
                continue
            if join_seam and (high <= EPSILON or low >= ends[-1] - EPSILON):
                continue
            first = max(0, min(len(path) - 1, bisect_right(ends, max(0.0, low))))
            last = first if low == high else max(first, min(len(path) - 1, bisect_left(ends, min(ends[-1], high))))
            for index in range(first, last + 1):
                span = path[index]
                start, end = starts[index], ends[index]
                piece = clip_at(points, start, True) if low < start else points
                if high > end:
                    piece = clip_at(piece, end, False)
                if len(piece) < 3:
                    continue
                budget -= len(piece) - 2
                if budget < 0:
                    raise ValueError("Use simpler edge parts or widen their spacing to bend this shell")
                before, after = frames[index:index + 2]
                surface = []
                for x, y, z, _ in piece:
                    fraction = (x - start) / span.length
                    inward = before[0].lerp(after[0], fraction)
                    up = before[1].lerp(after[1], fraction)
                    surface.append(span.start.lerp(span.end, fraction) + inward * y + up * z)
                mesh.face(surface, role, [point[3] for point in piece] if uv is not None else None, smooth)
    return budget
