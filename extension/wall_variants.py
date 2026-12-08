"""Candidate measurements and shared visual/cutter placement for wall slots."""

from dataclasses import dataclass
from functools import cmp_to_key
from math import ceil
from random import Random

import bpy
from mathutils import Matrix, Vector
from mathutils.geometry import intersect_line_line_2d

from .cutters import marker_faces, validated_solid
from .edge_bending import compare_members
from .facade_kits import Component
from .geometry import fit_profile, inside_loop, segments
from .wall_roles import WALL_AXIS_TRANSFORM, source_wall_origin, wall_axes_key, wall_center_key
from .warping import collection_module_origin, collection_parts, object_parts


UP = Vector((0, 0, 1))


@dataclass
class WallCandidate:
    profile: list
    cutter: object = None
    parts: tuple = ()
    shift: tuple = (0, 0, 0)
    surface_profile: list | None = None


@dataclass
class WallPlacement:
    center: tuple
    outline: list
    position: tuple
    rotation: tuple
    factors: tuple
    cutter_transform: tuple
    candidate: int
    inset: float
    visual_offset: tuple


def rectangle_bounds(points):
    xs, zs = zip(*points)
    return min(xs), max(xs), min(zs), max(zs)


def bounds_profile(points):
    left, right, low, high = rectangle_bounds([(p.x, p.z) for p in points])
    if min(right-left, high-low) < .001:
        raise ValueError("Wall alternatives need measurable width and height")
    return [(left, low), (right, low), (right, high), (left, high)]


def read_wall_candidates(source, slot, collection, scale, depsgraph, marker, shared_profile, shared_cutter):
    """Match Collection Info's child order and reset direct objects to their local coordinates."""
    members = sorted([*collection.children, *collection.objects], key=cmp_to_key(compare_members))
    if len({member.name for member in members}) != len(members):
        raise ValueError(f"Name the alternatives in wall slot {slot} uniquely")
    rotation = WALL_AXIS_TRANSFORM if source.get(wall_axes_key(slot)) == 'AUTO_BUILDING' else Matrix.Identity(4)
    result = []
    for member in members:
        shift = Vector((0, 0, 0))
        if isinstance(member, bpy.types.Collection):
            if source_wall_origin(source, slot) == 'MODULE':
                shift = rotation.to_3x3() @ (member.instance_offset - collection_module_origin(member, depsgraph))
                shift *= scale
            parts = list(collection_parts(member, scale, depsgraph, rotation))
        else:
            parts = list(object_parts(member, scale, depsgraph, rotation))
        visible = []
        for vertices, triangles, _ in parts:
            indices = {i for face, _, material, _ in triangles if marker is None or material != marker for i in face}
            visible.extend(vertices[i] for i in indices)
        if not visible:
            raise ValueError(f"Wall alternative {member.name} has no visible mesh")
        if source.get(wall_center_key(slot), False):
            a, b, c, d = rectangle_bounds([(p.x, p.z) for p in visible])
            shift.x = -(a + b)/2
            shift.z = -(c + d)/2
        for vertices, _, _ in parts:
            for vertex in vertices:
                vertex += shift
        cutter = shared_cutter
        if marker is not None:
            vertices, faces = marker_faces(parts, marker)
            if faces:
                cutter = validated_solid(vertices, faces, f"Wall alternative {member.name} cutter")
            parts = [(vertices, [tri for tri in triangles if tri[2] != marker], divisions)
                     for vertices, triangles, divisions in parts]
        visible_profile = bounds_profile(visible)
        profile = bounds_profile(cutter.vertices) if cutter is not None else (shared_profile or visible_profile)
        result.append(WallCandidate(profile, cutter, tuple(parts), tuple(shift), visible_profile))
    return tuple(result)


def profile_cutter(profile, depth):
    part = Component()
    part.profile(profile, -depth, depth, "")
    return validated_solid(list(map(Vector, part.vertices)), part.faces, "Wall opening")


def opening_grid(boundary, part_width, part_height, bay_width, floor_height, layout, face_index):
    if layout.coverage == 0:
        return
    left, right, low, high = rectangle_bounds(boundary)
    width, height = right-left, high-low
    columns = rows = 1
    if layout.pattern == 'GRID':
        reserved_width, reserved_height = part_width + .16, part_height + .16
        grid_width = max(layout.spacing_x or bay_width, reserved_width)
        grid_height = max(layout.spacing_z or floor_height, reserved_height)
        columns = max(1, min(ceil(width/grid_width-.5), int(width/reserved_width)))
        rows = max(1, min(ceil(height/grid_height-.5), int(height/reserved_height)))
    if columns*rows > 256:
        raise ValueError("Split a wall face or increase the spacing before placing over 256 wall modules")
    cell_x, cell_z = width/columns, height/rows
    random = Random(layout.seed + face_index*1_000_003) if layout.coverage < 1 else None
    for row in range(rows):
        for column in range(columns):
            if random is None or random.random() < layout.coverage:
                yield row*columns+column, (left+(column+.5)*cell_x, low+(row+.5)*cell_z), (cell_x, cell_z)


def aligned_center(grid_point, cell, profile, layout, centered):
    left, right, low, high = rectangle_bounds(profile)
    x = grid_point[0] + layout.offset_x
    z = grid_point[1] + layout.offset_z
    if layout.horizontal == 'LEFT':
        x += .08 - left - cell[0]/2
    elif layout.horizontal == 'RIGHT':
        x += cell[0]/2 - right - .08
    elif centered:
        x -= (left+right)/2
    if layout.vertical == 'BOTTOM':
        z += .08 - low - cell[1]/2
    elif layout.vertical == 'TOP':
        z += cell[1]/2 - high - .08
    elif centered:
        z -= (low+high)/2
    return x, z


def outline_fits(loop, boundary, edges):
    if not all(inside_loop(x, z, boundary) for x, z in loop):
        return False
    hole_edges = [(Vector(a), Vector(b)) for a, b in segments(loop)]
    return not any(intersect_line_line_2d(a, b, c, d) is not None for a, b in edges for c, d in hole_edges)


def wall_frame(tangent, normal, upright):
    axis = UP.cross(normal).normalized() if upright else (tangent-tangent.dot(normal)*normal).normalized()
    up = UP if upright else normal.cross(axis)
    return Matrix((axis, up.cross(axis), up)).transposed()


def plan_wall_placements(boundary, layout, face_index, bay_width, floor_height, target_size, candidates, sequence,
                         centered, tangent, outward, project, surface, setback):
    prepared = []
    for candidate in candidates:
        profile = candidate.profile
        if layout.mounting == 'SURFACE' and candidate.surface_profile is not None:
            profile = candidate.surface_profile
        profile, factors = fit_profile(profile, *target_size) if target_size is not None else (profile, (1, 1, 1))
        a, b, c, d = rectangle_bounds(profile)
        prepared.append((profile, factors, b-a, d-c))
    width = max(item[2] for item in prepared)
    height = max(item[3] for item in prepared)
    if layout.ignore_incline:
        height /= -wall_frame(tangent, outward, True).col[1].dot(outward)
    edges = [(Vector(a), Vector(b)) for a, b in segments(boundary)]
    flat_frame = wall_frame(tangent, outward, False)
    for ordinal, cell_origin, cell in opening_grid(boundary, width, height, bay_width, floor_height, layout, face_index):
        key = (face_index + 1)*1_000_003 + ordinal*97
        if layout.part_selection == 'RANDOM':
            index = Random(layout.seed + key).randrange(len(candidates))
        elif layout.part_selection == 'ORDERED':
            index = next(sequence) % len(candidates)
        else:
            index = 0
        profile, (sx, _, sz), _, _ = prepared[index]
        if layout.random_mirror and Random(layout.seed + key + 17).getrandbits(1):
            sx = -sx
            profile = [(-x, z) for x, z in reversed(profile)]
        factors = (sx, 1, sz)
        reach = layout.offset_y
        if layout.offset_random:
            reach += Random(layout.offset_seed + key).uniform(-layout.offset_random, layout.offset_random)
        inset = setback - reach
        normal = surface.evaluate(*cell_origin)[1] if surface is not None else outward
        reference = flat_frame if surface is None else wall_frame(tangent, normal, False)
        frame = wall_frame(tangent, normal, layout.ignore_incline)
        local_rotation = reference.transposed() @ frame
        if layout.ignore_incline:
            direction = local_rotation.col[1]
            outline = []
            for x, z in profile:
                p = local_rotation @ Vector((x, 0, z))
                p -= direction*((p.y+inset)/direction.y)
                outline.append((p.x, p.z))
        else:
            outline = profile
        center = aligned_center(cell_origin, cell, outline, layout, centered)
        loop = [(center[0]+x, center[1]+z) for x, z in outline]
        if not outline_fits(loop, boundary, edges):
            continue
        if surface is not None:
            point, normal = surface.evaluate(*center)
            frame = wall_frame(tangent, normal, layout.ignore_incline)
            position = point - inset*normal
            local_rotation = wall_frame(tangent, normal, False).transposed() @ frame
            cutter = ((center[0], inset, center[1]), tuple(local_rotation.to_euler()), factors)
        else:
            position = Vector(project(*center, inset))
            cutter = (tuple(position), tuple(frame.to_euler()), factors)
        visual_shift = tuple(value*factor for value, factor in zip(candidates[index].shift, factors))
        visual_offset = tuple(frame @ Vector(visual_shift))
        yield WallPlacement(center, loop, tuple(position), tuple(frame.to_euler()), factors, cutter, index, inset,
                            visual_offset)
