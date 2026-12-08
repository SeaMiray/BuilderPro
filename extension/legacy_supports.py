"""Measure legacy support placements with disposable box markers."""

from collections import defaultdict
from math import atan2, isfinite

import bpy
from mathutils import Vector

from .geometry import MAX_ANCHORS
from .legacy_evaluation import evaluated_mesh, input_sockets, socket_value
from .warping import collection_bounds_points, part_transform


def probe_geometry(data, bounds):
    (x0, x1), (y0, y1), (z0, z1) = bounds
    data.from_pydata([(x, y, z) for z in (z0, z1) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], [],
                    [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
    data.polygons[3].material_index = 2
    data.polygons[5].material_index = 1


def measure_guides(data, matrix, marker_names, scale):
    materials = {i: marker_names[mat.name] for i, mat in enumerate(data.materials)
                 if mat and mat.name in marker_names}
    adjacency = defaultdict(set)
    sides = [set(), set(), set()]
    for polygon in data.polygons:
        side = materials.get(polygon.material_index)
        if side is None:
            continue
        sides[side].update(polygon.vertices)
        for a, b in polygon.edge_keys:
            adjacency[a].add(b)
            adjacency[b].add(a)
    guides, skipped, approximated = [], 0, 0
    while adjacency:
        if len(guides) + skipped >= MAX_ANCHORS:
            raise ValueError("This building has too many legacy supports to transfer together")
        queue = [next(iter(adjacency))]
        region = set()
        while queue:
            index = queue.pop()
            if index in adjacency:
                region.add(index)
                queue.extend(adjacency.pop(index))
        points = {i: matrix @ data.vertices[i].co for i in region}
        measured = measure_box(points, region & sides[1], region & sides[2], scale)
        if measured is None:
            skipped += 1
        else:
            guide, is_approximation = measured
            guides.append(guide)
            approximated += is_approximation
    return guides, skipped, approximated


def measure_box(points, left, right, scale):
    if not left or not right:
        return None
    low = min(p.z for p in points.values())
    high = max(p.z for p in points.values())
    if (high - low) * scale < 0.001:
        return None
    tolerance = min(0.002 / scale, (high - low) * 0.1)
    bottom = [p.to_2d() for p in points.values() if p.z <= low + tolerance]
    top = [p.to_2d() for p in points.values() if p.z >= high - tolerance]
    center = sum(bottom, Vector((0, 0))) / len(bottom)
    upper = sum(top, Vector((0, 0))) / len(top)
    # A clipped or sloping support still has a useful placement envelope.
    approximation = (center - upper).length * scale > 0.002
    start = sum((points[i].to_2d() for i in left), Vector((0, 0))) / len(left)
    end = sum((points[i].to_2d() for i in right), Vector((0, 0))) / len(right)
    axis = (end - start).normalized()
    across = Vector((-axis.y, axis.x))
    xy = [p.to_2d() for p in points.values()]
    along = [p.dot(axis) for p in xy]
    across_points = [p.dot(across) for p in xy]
    x0, x1 = min(along), max(along)
    y0, y1 = min(across_points), max(across_points)
    sx, sy = x1 - x0, y1 - y0
    if min(sx, sy) * scale < 0.001:
        return None
    center = axis * ((x0 + x1) / 2) + across * ((y0 + y1) / 2)
    return ((*center, low), (*center, high), (sx, sy, atan2(axis.y, axis.x))), approximation


def capture_supports(context, original, modifier, scale, transfer_height_offset):
    sockets = input_sockets(modifier)
    socket = sockets.get("Support Pillars")
    source = socket_value(modifier, socket) if socket is not None else None
    if not isinstance(source, bpy.types.Collection):
        return [], []
    depsgraph = context.evaluated_depsgraph_get()
    objects = tuple(source.all_objects)
    transform = None
    review = []
    try:
        if len(objects) == 1 and objects[0].type == 'MESH':
            obj = objects[0]
            evaluated = obj.evaluated_get(depsgraph)
            points = tuple(evaluated.bound_box) if evaluated.data.vertices else ()
            transform = part_transform(obj, depsgraph)
        else:
            points = list(collection_bounds_points(source, depsgraph))
            review.append("Review support dimensions from this multi-object collection")
    except ValueError as error:
        return [], [str(error)]
    if not points or not all(isfinite(v) for p in points for v in p):
        return [], ["Source support collection needs measurable geometry"]
    bounds = [(min(p[i] for p in points), max(p[i] for p in points)) for i in range(3)]
    if any((high - low) * scale < 0.001 for low, high in bounds):
        return [], ["Source support collection needs width, depth and height"]

    marker = None
    probe = bpy.data.meshes.new("BuilderPro · Temporary support probe")
    collection = bpy.data.collections.new("BuilderPro · Temporary support probe")
    materials = []
    try:
        for _ in range(3):
            mat = bpy.data.materials.new("BuilderPro · Temporary support marker")
            materials.append(mat)
            probe.materials.append(mat)
        probe_geometry(probe, bounds)
        marker = bpy.data.objects.new(probe.name, probe)
        collection.objects.link(marker)
        if transform is not None:
            marker.matrix_world = transform
            collection.instance_offset = source.instance_offset
        overrides = {"Support Pillars": collection, "Realize Instances": True}
        if not transfer_height_offset:
            overrides["Ground Z_Offset"] = 0.0
        with evaluated_mesh(context, original, modifier, sockets, overrides) as data:
            matrix = original.matrix_world.to_3x3()
            guides, skipped, approximated = measure_guides(data, matrix, {mat.name: i for i, mat in enumerate(materials)}, scale)
    finally:
        if marker is not None:
            bpy.data.objects.remove(marker, do_unlink=True)
        bpy.data.collections.remove(collection)
        bpy.data.meshes.remove(probe)
        for mat in materials:
            bpy.data.materials.remove(mat)
    if skipped:
        review.append(f"Review {skipped} incomplete support placements")
    elif not guides:
        review.append("Source evaluation produced no support placements")
    if approximated:
        review.append(f"Review {approximated} irregular supports fitted to rectangular bounds")
    return guides, review
