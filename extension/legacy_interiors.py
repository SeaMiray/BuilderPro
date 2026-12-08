"""Recover editable floor outlines and furniture settings from Auto-Building."""

from collections import defaultdict
from dataclasses import dataclass, field
from math import atan2, isfinite
from statistics import median

import bpy
from mathutils import Vector

from .interior_sections import FLOOR_LEVEL_TOLERANCE, floor_bands, shared_section
from .legacy_evaluation import evaluated_mesh, input_sockets, socket_value
from .partitions import PartitionGuide, wide_spans


@dataclass
class InteriorMigration:
    levels: list = field(default_factory=list)
    partitions: list = field(default_factory=list)
    settings: dict = field(default_factory=dict)
    review: list = field(default_factory=list)
    dressing: bool = False


def measured_floors(mesh, marker, basis, scale):
    faces = {}
    vertex_faces = defaultdict(set)
    materials = {i for i, mat in enumerate(mesh.materials) if mat and mat.name == marker.name}
    for polygon in mesh.polygons:
        if polygon.material_index not in materials:
            continue
        faces[polygon.index] = tuple(polygon.vertices)
        for index in polygon.vertices:
            vertex_faces[index].add(polygon.index)
    coordinates = {i: basis @ mesh.vertices[i].co * scale for i in vertex_faces}
    surfaces, thicknesses = [], []
    while faces:
        pending = [next(iter(faces))]
        polygons = []
        vertices = set()
        while pending:
            indices = faces.pop(pending.pop(), ())
            if not indices:
                continue
            polygons.append(indices)
            for index in indices:
                if index not in vertices:
                    vertices.add(index)
                    pending.extend(vertex_faces[index])
        high = max(coordinates[i].z for i in vertices)
        planes = [[tuple(coordinates[i].xy) for i in poly] for poly in polygons
                  if all(high - coordinates[i].z <= FLOOR_LEVEL_TOLERANCE for i in poly)]
        planes = [poly for poly in planes if abs(sum(x * v - y * u for (x, y), (u, v) in
                                                   zip(poly, poly[1:] + poly[:1]))) > 1e-8]
        if planes:
            surfaces.extend((high, plane) for plane in planes)
            thicknesses.append(high - min(coordinates[i].z for i in vertices))
    return surfaces, thicknesses


def measured_partitions(mesh, marker, width):
    materials = {i for i, mat in enumerate(mesh.materials) if mat and mat.name == marker.name}
    sides = defaultdict(list)
    for face in mesh.polygons:
        if face.material_index not in materials or abs(face.normal.z) > 0.002:
            continue
        points = [mesh.vertices[i].co for i in face.vertices]
        low, high = min(p.z for p in points), max(p.z for p in points)
        if high - low < 0.35:
            continue
        axis = Vector((face.normal.y, -face.normal.x)).normalized()
        if axis.x < -1e-5 or (abs(axis.x) <= 1e-5 and axis.y < 0):
            axis.negate()
        across = Vector((-axis.y, axis.x))
        stations = [axis.dot(p.xy) for p in points]
        left, right = min(stations), max(stations)
        area = (right - left) * (high - low)
        if right - left < width * 2 or abs(face.area - area) > max(0.001, area * 0.005):
            continue
        offset = sum(across.dot(p.xy) for p in points) / len(points)
        key = tuple(round(v, 3) for v in (atan2(axis.y, axis.x), left, right, low, high))
        sides[key].append((offset, across.dot(face.normal.xy), axis, across, left, right, low, high))
    runs = defaultdict(list)
    for matches in sides.values():
        for i, (offset, direction, axis, across, left, right, low, high) in enumerate(matches):
            for other, opposite, *_ in matches[i + 1:]:
                if direction * opposite > -0.95 or abs(abs(offset - other) - width) > 0.003:
                    continue
                center = (offset + other) / 2
                key = tuple(round(v, 3) for v in (atan2(axis.y, axis.x), center, low, high))
                runs[key].append((left, right, axis, across * center, low, high, abs(offset - other)))
    for segments in runs.values():
        segments.sort(key=lambda entry: entry[0])
        left, right, axis, origin, low, high, thickness = segments[0]
        for a, b, *_ in segments[1:]:
            if a <= right + 0.001:
                right = max(right, b)
            else:
                yield origin + axis * left, origin + axis * right, low, high, thickness
                left, right = a, b
        yield origin + axis * left, origin + axis * right, low, high, thickness


def locate_partitions(capture, walls, basis, scale, slab_thickness):
    for start, end, low, high, width in walls:
        a, b = (basis @ Vector((*p, low)) * scale for p in (start, end))
        tangent = (b.xy - a.xy).normalized()
        across = Vector((-tangent.y, tangent.x))
        local_normal = Vector((start.y - end.y, end.x - start.x, 0)).normalized()
        thickness = abs(across.dot((basis @ local_normal).xy)) * width * scale
        top = (basis @ Vector((*start, high))).z * scale
        length = (b.xy - a.xy).length
        if thickness < 0.005 or length < 0.01:
            continue
        for level, outlines in capture.levels:
            if not a.z - 0.02 <= level <= a.z + slab_thickness + 0.06 or top - level < 0.30:
                continue
            frame = [[(tangent.dot(Vector(p) - a.xy), across.dot(Vector(p) - a.xy)) for p in loop]
                     for loop in outlines]
            spans = wide_spans(frame, length, thickness / 2)
            if sum(right - left for left, right in spans) > length * 0.75:
                capture.partitions.append(PartitionGuide(Vector((*a.xy, level)), Vector((*b.xy, level)),
                                                         thickness, top - level))
                break


def capture_interiors(context, original, modifier, scale, transfer_height_offset):
    capture = InteriorMigration()
    sockets = input_sockets(modifier)

    def value(name, default=None):
        return socket_value(modifier, sockets[name]) if name in sockets else default

    if not value("Interior"):
        return capture
    capture.dressing = isinstance(value("Interior Dressing"), bpy.types.Collection)
    if capture.dressing:
        capture.settings["interior_pick_variants"] = True
    limits = bpy.ops.builderpro.generate.get_rna_type().properties
    basis = original.matrix_world.to_3x3()
    if max(abs(axis.normalized().z) for axis in list(basis.col)[:2]) > 1e-5:
        capture.review.append("Floor outlines need a level source")
        return capture
    spacing = value("Dressing Density Distance Min", 2.0) * scale * min(basis.col[0].length, basis.col[1].length)
    area_scale = abs(basis.to_2x2().determinant()) * scale ** 2
    density = value("Dressing Density Distance Max", 10.0) / max(area_scale, 1e-12)
    if isfinite(spacing) and spacing > 0 and isfinite(density):
        limit = limits["interior_detail_spacing"]
        spacing = max(0.5, min(limit.hard_max, spacing))
        coverage = min(1.0, max(0.0, density * spacing ** 2))
        capture.settings.update(interior_detail_spacing=spacing, interior_density_min=coverage,
                                interior_density_max=coverage)
    seed = value("Dressing Seed", 0)
    if isinstance(seed, int):
        capture.settings["interior_seed"] = seed & 0x7fffffff
    if "Shader Interior Floor" not in sockets:
        capture.review.append("Select the floor boundaries on the migrated shell")
        return capture
    marker = bpy.data.materials.new("BuilderPro · Temporary floor marker")
    walls = []
    wall_marker = bpy.data.materials.new("BuilderPro · Temporary partition marker") if "Shader Interior Walls" in sockets else None
    try:
        overrides = {"Shader Interior Floor": marker, "Realize Instances": False}
        if wall_marker is not None:
            overrides["Shader Interior Walls"] = wall_marker
        if not transfer_height_offset:
            overrides["Ground Z_Offset"] = 0.0
        with evaluated_mesh(context, original, modifier, sockets, overrides) as data:
            surfaces, thicknesses = measured_floors(data, marker, basis, scale)
            width = abs(0.10 + value("Interior Wall Thickness", 0.0))
            if wall_marker is not None and isfinite(width) and width > 0.005:
                walls = list(measured_partitions(data, wall_marker, width))
    finally:
        bpy.data.materials.remove(marker)
        if wall_marker is not None:
            bpy.data.materials.remove(wall_marker)
    for elevation, polygons in floor_bands(surfaces):
        try:
            outlines = shared_section([[polygon] for polygon in polygons], elevation, union=True)
        except ValueError as error:
            capture.review.append(str(error))
            continue
        if outlines:
            capture.levels.append((elevation, outlines))
    if not capture.levels:
        capture.review.append("No level interior floors were found in the source output")
        return capture
    thickness = median(thicknesses)
    limit = limits["interior_slab_thickness"]
    applied = min(limit.hard_max, max(limit.hard_min, thickness))
    if abs(applied - thickness) > FLOOR_LEVEL_TOLERANCE or max(thicknesses) - min(thicknesses) > FLOOR_LEVEL_TOLERANCE:
        capture.review.append(f"Check floor thickness. Rebuilt slabs use {applied:.3f} m")
    locate_partitions(capture, walls, basis, scale, applied)
    capture.settings.update(auto_interior=True, interior_slab_thickness=applied)
    return capture
