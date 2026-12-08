"""Place interior modules on tagged faces of authored building shells."""

from collections import defaultdict
from functools import cmp_to_key
from math import atan2, pi
from random import Random

import bpy
from mathutils import Matrix, Vector
from mathutils.geometry import intersect_line_line_2d

from .edge_bending import compare_members
from .foundations import enclosing_loops
from .geometry import (INTERIOR_DOOR_SLOT, INTERIOR_SLOT, MAX_ANCHORS, footprint, inside_loop, offset_polygon,
                       partition_layout, partition_volume, partitions, placement_grid, populate_interior, scan_spans, segments)
from .interior_sections import (FLOOR_LEVEL_TOLERANCE, build_floor_slab, ceiling_query, floor_bands, floor_regions,
                                nested_regions, trace_loops)
from .partitions import fit_partitions
from .warping import collection_bounds_points, object_bounds_points


FLOOR_ROLE = "builderpro_floor_face"
FLOOR_GUIDE = "builderpro_floor_guide"


def interior_bounds(collection, scale, depsgraph, picking=False):
    if picking:
        members = sorted([*collection.children, *collection.objects], key=cmp_to_key(compare_members))
        if len({member.name for member in members}) != len(members):
            raise ValueError("Name interior alternatives uniquely to preserve their order")
        geometry = ((i, collection_bounds_points(member, depsgraph) if isinstance(member, bpy.types.Collection)
                     else object_bounds_points(member, depsgraph, Matrix.Identity(4), ())) for i, member in enumerate(members))
    else:
        geometry = ((None, collection_bounds_points(collection, depsgraph)),)
    variants = []
    for index, positions in geometry:
        corners = [point * scale for point in positions]
        if not corners:
            continue
        xs, ys, zs = zip(*corners)
        variants.append((index, (min(xs), max(xs), min(ys), max(ys)), min(zs), max(zs)))
    if not variants:
        raise ValueError("Interior slot 14 requires measurable mesh geometry")
    return variants


def prepared_floor(points, index):
    origin = points[0]
    if any(abs(p.z - origin.z) > 0.001 for p in points):
        raise ValueError(f"Tagged floor face {index + 1} must be horizontal within 1 mm")
    edges = [b.xy - a.xy for a, b in segments(points)]
    longest = max(edge.length_squared for edge in edges)
    axis = next(edge for edge in edges if edge.length_squared >= longest * (1 - 1e-6)).normalized()
    if axis.x < -1e-7 or (abs(axis.x) <= 1e-7 and axis.y < 0):
        axis.negate()
    inward = Vector((-axis.y, axis.x))
    outline = footprint([(axis.dot(p.xy - origin.xy), inward.dot(p.xy - origin.xy)) for p in points],
                        f"Floor face {index + 1}", 0.001, 0.001)
    return outline, origin, axis, inward


def centered_extent(low, high, spacing):
    midpoint = (low + high) / 2
    half_width = max(1, int((high - low) / spacing + 1e-8)) * spacing / 2
    return midpoint - half_width, midpoint + half_width + 1e-8


def interior_on_floor(mesh, points, index, settings, part_bounds, holes=(), triangles=(), guides=()):
    loop, origin, axis, inward = prepared_floor(points, index)
    voids = [[(axis.dot(Vector(p) - origin.xy), inward.dot(Vector(p) - origin.xy)) for p in hole] for hole in holes]
    boundaries = [loop, *voids]
    spacing = settings["partition_spacing"]
    thickness = settings.get("partition_thickness", 0.10)
    half = thickness / 2
    room_height = settings["height"]
    headroom = None
    if triangles and (spacing or part_bounds):
        def to_local(point):
            offset = point - origin
            return Vector((axis.dot(offset.xy), inward.dot(offset.xy), offset.z))

        headroom = ceiling_query(triangles, to_local)
    obstacles = fit_partitions(mesh, guides, origin, axis, inward, boundaries, triangles, settings)
    walls = []
    if spacing and not obstacles:
        for row, left, right in partition_layout(loop, spacing):
            free = [(left, right)]
            scan_rows = [row - half, row, row + half]
            scan_rows.extend(y + delta for boundary in boundaries for _, y in boundary
                             if abs(y - row) < half for delta in (-1e-7, 1e-7))
            for line in scan_rows:
                hits = sorted(x for boundary in boundaries for span in scan_spans(boundary, line) for x in span)
                free = [(max(left, a), min(right, b)) for left, right in free
                        for a, b in zip(hits[::2], hits[1::2]) if min(right, b) - max(left, a) >= 1.35]
            walls.extend((row, a, b) for a, b in free)

    def world(x, y, z):
        return (*(origin.xy + axis * x + inward * y), origin.z + z)

    active_walls = []
    grid_2d = settings.get("partition_grid_2d", False)
    door_w = settings.get("partition_door_width", 0.90)
    door_h = min(settings.get("partition_door_height", 2.10), room_height - 0.15)
    for row, left, right in walls:
        ceiling = headroom(left + 0.10, right - 0.10, row - half, row + half) if headroom else room_height
        height = min(ceiling, room_height)
        if height >= 1.20:
            if not grid_2d:
                partitions(mesh, [(row, left, right)], 0, height, project=world, thickness=thickness)
            elif right - left > 0.25:
                s_left, s_right = left + 0.10, right - 0.10
                doorway = None
                if s_right - s_left >= door_w + 0.35 and height - 0.12 >= door_h:
                    mid = (s_left + s_right) * 0.5
                    doorway = (mid - door_w * 0.5, mid + door_w * 0.5, door_h)
                    if INTERIOR_DOOR_SLOT in mesh.slots:
                        mesh.anchor_scales[len(mesh.anchors)] = (door_w, thickness, door_h)
                        mesh.anchors.append((world(mid, row, 0), (0, 0, atan2(axis.y, axis.x)), INTERIOR_DOOR_SLOT))
                partition_volume(mesh, s_left, s_right, row, 0, height - 0.12, thickness, world, doorway)
            active_walls.append((row, left, right))

    if grid_2d and spacing and not obstacles:
        rotated_loop = [(y, x) for x, y in loop]
        for col_x, low_y, high_y in partition_layout(rotated_loop, spacing):
            def world_y(u, v, z, cx=col_x):
                return world(cx + v, u, z)
            if headroom:
                height = min(headroom(col_x - half, col_x + half, low_y + 0.10, high_y - 0.10), room_height)
            else:
                height = room_height
            if height >= 1.20 and high_y - low_y > 0.25:
                s_low, s_high = low_y + 0.10, high_y - 0.10
                doorway = None
                if s_high - s_low >= door_w + 0.35 and height - 0.12 >= door_h:
                    mid = (s_low + s_high) * 0.5
                    doorway = (mid - door_w * 0.5, mid + door_w * 0.5, door_h)
                    if INTERIOR_DOOR_SLOT in mesh.slots:
                        mesh.anchor_scales[len(mesh.anchors)] = (door_w, thickness, door_h)
                        mesh.anchors.append((world(col_x, mid, 0), (0, 0, atan2(inward.y, inward.x)), INTERIOR_DOOR_SLOT))
                partition_volume(mesh, s_low, s_high, 0.0, 0, height - 0.12, thickness, world_y, doorway)

    if (wall_thick := settings.get("interior_wall_thickness", 0.0)) > 0:
        inner = offset_polygon(loop, -wall_thick)
        if inner:
            for a, b in segments(inner):
                p0, p1 = world(a[0], a[1], 0), world(b[0], b[1], 0)
                q1, q0 = world(b[0], b[1], room_height), world(a[0], a[1], room_height)
                mesh.face([p1, p0, q0, q1], "Interior Wall")
    if part_bounds is None:
        return
    xs, ys = zip(*loop)
    max_x, max_y = max(xs) - min(xs), max(ys) - min(ys)
    part_bounds = [(pick, (left, right, low, high), bottom, top)
                   for pick, (left, right, low, high), bottom, top in part_bounds
                   if right - left + 0.10 < max_x and high - low + 0.10 < max_y]
    if not part_bounds:
        return
    sizes = [((right - left) / 2, (high - low) / 2) for _, (left, right, low, high), _, _ in part_bounds]
    grid = settings.get("interior_detail_spacing", 0) or settings["detail_spacing"]
    pitch_x = max(grid, 2 * max(x for x, _ in sizes) + 0.10)
    pitch_y = max(grid, 2 * max(y for _, y in sizes) + 0.10)
    boundary = [(Vector(a), Vector(b)) for outline in boundaries for a, b in segments(outline)]
    rotation = (0, 0, atan2(axis.y, axis.x))
    # Small rooms still receive a center candidate. The exact containment check controls placement.
    bounds = (*centered_extent(min(xs), max(xs), pitch_x), *centered_extent(min(ys), max(ys), pitch_y))
    seed = settings.get("interior_seed", 0) + index
    random = Random(seed ^ 0x9e3779b9)

    def fits(x, y, variant):
        half_x, half_y = sizes[variant]
        size_x, size_y = half_x + 0.05, half_y + 0.05
        corners = [Vector((x + dx, y + dy)) for dx, dy in
                   ((-size_x, -size_y), (size_x, -size_y), (size_x, size_y), (-size_x, size_y))]
        if not all(inside_loop(*corner, loop) and not any(inside_loop(*corner, hole) for hole in voids)
                   for corner in corners):
            return False
        if any(abs(hole[0][0] - x) < size_x and abs(hole[0][1] - y) < size_y for hole in voids):
            return False
        if any(intersect_line_line_2d(a, b, c, d) is not None
               for a, b in boundary for c, d in segments(corners)):
            return False
        if any(left < x + size_x and right > x - size_x and abs(y - row) < size_y + half
               for row, left, right in active_walls):
            return False
        if any(any(inside_loop(*corner, box) for corner in corners)
               or any(abs(p.x - x) < size_x and abs(p.y - y) < size_y for p in box)
               or any(intersect_line_line_2d(a, b, c, d) is not None
                      for a, b in segments(box) for c, d in segments(corners)) for box in obstacles):
            return False
        _, _, bottom, top = part_bounds[variant]
        return headroom is None or headroom(x - half_x, x + half_x, y - half_y, y + half_y) >= top - bottom + 0.01

    def candidates():
        for x, y in placement_grid(bounds, pitch_x, 0, 0, pitch_y):
            start = random.randrange(len(part_bounds)) if len(part_bounds) > 1 else 0
            for offset in range(len(part_bounds)):
                variant = (start + offset) % len(part_bounds)
                if fits(x, y, variant):
                    yield x, y, variant
                    break

    rand_rot = settings.get("interior_random_rot", False)
    jit = settings.get("interior_jitter", 0.0)
    for x, y, variant in populate_interior(candidates(), settings.get("interior_density_min", 1),
                                          settings.get("interior_density_max", 1), seed):
        if len(mesh.anchors) >= MAX_ANCHORS:
            raise ValueError("Increase the interior module spacing or split the shell")
        pick, (left, right, low, high), bottom, _ = part_bounds[variant]
        if pick is not None:
            mesh.anchor_variants[len(mesh.anchors)] = pick
        jx = random.uniform(-jit, jit) * 0.5 if jit > 0 else 0.0
        jy = random.uniform(-jit, jit) * 0.5 if jit > 0 else 0.0
        yaw_z = rotation[2] + (random.choice((0.0, pi * 0.5, pi, pi * 1.5)) if rand_rot else 0.0)
        mesh.anchors.append((world(x + jx - (left + right) / 2, y + jy - (low + high) / 2, -bottom),
                             (rotation[0], rotation[1], yaw_z), INTERIOR_SLOT))


def floor_guide_regions(data, vertices, thickness, tags):
    if tags.domain != 'EDGE' or tags.data_type != 'INT':
        raise ValueError("Floor guide assignments must be an integer edge attribute")
    edges = []
    for edge in data.edges:
        if not tags.data[edge.index].value:
            continue
        a, b = (vertices[i] for i in edge.vertices)
        if abs(a.z - b.z) > FLOOR_LEVEL_TOLERANCE:
            raise ValueError(f"Floor guide edge {edge.index + 1} must be level within 1 mm")
        edges.append((min(a.z, b.z), (tuple(a.xy), tuple(b.xy))))
    for z, pairs in floor_bands(edges):
        adjacency = defaultdict(set)
        for a, b in pairs:
            if b == a or b in adjacency[a]:
                raise ValueError("Floor guide edges must be unique and have nonzero length")
            adjacency[a].add(b)
            adjacency[b].add(a)
        loops = trace_loops(adjacency, z)
        enclosing_loops(loops, "Floor")
        for outer, holes in nested_regions(loops):
            yield z, z - thickness, outer, holes


def interiors_from_shell(mesh, data, vertices, settings, part_bounds, guides=()):
    thickness = settings["interior_slab_thickness"]
    tags = data.attributes.get(FLOOR_GUIDE)
    if tags is not None:
        regions = list(floor_guide_regions(data, vertices, thickness, tags))
        data.calc_loop_triangles()
    else:
        regions = list(floor_regions(data, vertices, settings["floors"], settings["height"], thickness,
                                     allow_open=bool(settings.get("interior_allow_open_shell", False))))
    triangles = [tuple(vertices[i] for i in tri.vertices) for tri in data.loop_triangles] if regions else []
    for z, low, outer, holes in regions:
        start = len(mesh.faces)
        build_floor_slab(mesh, outer, holes, low, z)
        for face in mesh.faces[start:]:
            points = [mesh.vertices[i] for i in face]
            if len(points) == 3 and all(abs(point[2] - low) < 1e-7 for point in points):
                triangles.append(tuple(Vector(point) for point in points))
    for index, (z, _, outer, holes) in enumerate(regions):
        interior_on_floor(mesh, [Vector((*p, z)) for p in outer], index, settings, part_bounds, holes, triangles, guides)
