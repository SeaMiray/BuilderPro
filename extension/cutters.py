"""Evaluate exact mesh differences for the solid wall sections of one building."""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass

import bmesh
import bpy
from mathutils import Euler, Vector
from mathutils.geometry import normal


@dataclass
class Cutter:
    vertices: list
    faces: list


@dataclass
class WallCut:
    front: list
    back: list
    role: object
    slot: int
    placements: list
    surface: object = None
    uv: object = None
    smooth: bool = False
    omit_sides: tuple = ()
    cutter_slots: tuple = ()


@dataclass(frozen=True)
class WallDepth:
    setback: float = 0.15
    thickness: float = 0.18


def read_cutter(obj, scale, slot, depth=WallDepth(), transform=None):
    if not isinstance(obj, bpy.types.Object) or obj.type != 'MESH':
        raise ValueError(f"Solid cutter {slot} must be a mesh")
    vertices = [(transform @ vertex.co if transform is not None else vertex.co) * scale
                for vertex in obj.data.vertices]
    faces = [tuple(face.vertices) for face in obj.data.polygons]
    return wall_cutter(vertices, faces, slot, depth)


def marker_faces(parts, marker):
    vertices, faces = [], []
    for points, triangles, _ in parts:
        indices = {}
        for face, _, material, _ in triangles:
            if material != marker:
                continue
            mapped = []
            for i in face:
                if i not in indices:
                    indices[i] = len(vertices)
                    vertices.append(points[i])
                mapped.append(indices[i])
            faces.append(tuple(mapped))
    return vertices, faces


def validated_solid(vertices, faces, label):
    uses = defaultdict(list)
    volume = 0.0
    for face in faces:
        for a, b in zip(face, face[1:] + face[:1]):
            uses[min(a, b), max(a, b)].append(a < b)
        a = vertices[face[0]]
        for j in range(1, len(face) - 1):
            volume += a.dot(vertices[face[j]].cross(vertices[face[j + 1]]))
    if not uses or any(sorted(directions) != [False, True] for directions in uses.values()):
        raise ValueError(f"{label} must be closed and consistently wound")
    if abs(volume) < 1e-8:
        raise ValueError(f"{label} must enclose a volume")
    if volume < 0:
        faces = [face[::-1] for face in faces]
    return Cutter(vertices, faces)


def wall_cutter(vertices, faces, slot, depth):
    cutter = validated_solid(vertices, faces, f"Solid cutter {slot}")
    if (min(v.y for v in vertices) >= depth.thickness - depth.setback - 0.005
            or max(v.y for v in vertices) <= -depth.setback + 0.005):
        raise ValueError(f"Solid cutter {slot} does not reach the wall")
    return cutter


def is_wall_face(points, planes):
    return any(all(abs(direction.dot(point) - distance) < 1e-5 for point in points)
               for direction, distance in planes)


def emit_warped_cut(geometry, polygons, planes, cut):
    edit = bmesh.new()
    try:
        vertices = {}
        for points in polygons:
            wall = is_wall_face(points, planes)
            if wall and cut.omit_sides and is_wall_face(points, [planes[i] for i in cut.omit_sides]):
                continue
            corners = []
            for p in points:
                key = tuple(p)
                if key not in vertices:
                    vertices[key] = edit.verts.new(p)
                corners.append(vertices[key])
            face = edit.faces.new(corners)
            face.material_index = 0 if wall else 1
        boundary = [Vector(point) for point in cut.front]
        exterior = [(a, b - a) for a, b in zip(boundary, boundary[1:] + boundary[:1])]

        def on_original_edge(edge):
            a, b = (vertex.co for vertex in edge.verts)
            if max(abs(a.y), abs(b.y)) > 1e-6:
                return False
            return any((a - origin).cross(direction).length_squared <= 1e-12 * direction.length_squared
                       and (b - origin).cross(direction).length_squared <= 1e-12 * direction.length_squared
                       for origin, direction in exterior)

        bmesh.ops.triangulate(edit, faces=list(edit.faces))
        # Keep the authored exterior perimeter intact so adjacent source faces retain shared edges.
        for _ in range(5):
            edges = [edge for edge in edit.edges if edge.calc_length() > 0.28 and not on_original_edge(edge)]
            if not edges:
                break
            if len(edit.faces) + 6 * len(edges) > 100_000:
                raise ValueError("Split this curved wall or simplify its cutter")
            bmesh.ops.subdivide_edges(edit, edges=edges, cuts=1, use_grid_fill=True)
        mapped = {vertex: cut.surface.project(vertex.co.x, vertex.co.z, vertex.co.y) for vertex in edit.verts}
        for face in edit.faces:
            uv = None
            if cut.uv is not None and not face.material_index:
                planar = [vertex.co for vertex in face.verts]
                if is_wall_face(planar, planes[:1]):
                    uv = cut.uv(planar)
            geometry.face([mapped[vertex] for vertex in face.verts],
                          "Reveal" if face.material_index else cut.role, uv,
                          cut.smooth and not face.material_index)
    finally:
        edit.free()


def wall_section(cut, cutters):
    size = len(cut.front)
    front = tuple(range(size))
    back = tuple(reversed(range(size, size * 2)))
    sides = []
    for i in front:
        j = (i + 1) % size
        sides.append((j, i, i + size, j + size))
    wall_faces = [front, back, *sides]
    wall_points = [Vector(point) for point in cut.front + cut.back]
    planes = []
    for indices in wall_faces:
        points = [wall_points[i] for i in indices]
        direction = normal(points)
        planes.append((direction, direction.dot(points[0])))
    tool_points, tool_faces = [], []
    keys = cut.cutter_slots or (cut.slot,) * len(cut.placements)
    for key, (origin, euler, scale) in zip(keys, cut.placements):
        cutter = cutters[key]
        rotation = Euler(euler).to_matrix()
        offset = len(tool_points)
        position = Vector(origin)
        sx, sy, sz = scale if scale is not None else (1, 1, 1)
        points = [position + rotation @ Vector((v.x*sx, v.y*sy, v.z*sz)) for v in cutter.vertices]
        if cut.cutter_slots and any(all(direction.dot(p)-distance >= -.001 for p in points)
                                    for direction, distance in planes[:2]):
            raise ValueError(f"The opening cutter for wall slot {cut.slot} no longer reaches the wall. Check its depth offset.")
        tool_points.extend(points)
        if sx*sy*sz < 0:
            tool_faces.extend(tuple(offset + i for i in reversed(face)) for face in cutter.faces)
        else:
            tool_faces.extend(tuple(offset + i for i in face) for face in cutter.faces)
    return wall_points, wall_faces, tool_points, tool_faces, planes


def evaluate_difference(context, vertices, faces, tools, tool_faces):
    objects = []
    meshes = []
    try:
        for label, coords, polygons in (("Wall", vertices, faces), ("Cutter", tools, tool_faces)):
            data = bpy.data.meshes.new(f"BuilderPro Temporary {label}")
            meshes.append(data)
            data.from_pydata(coords, [], polygons)
            data.update()
            obj = bpy.data.objects.new(data.name, data)
            objects.append(obj)
            context.scene.collection.objects.link(obj)
        wall, tool = objects
        boolean = wall.modifiers.new("Opening", 'BOOLEAN')
        boolean.operation = 'DIFFERENCE'
        boolean.solver = 'EXACT'
        boolean.object = tool
        output = wall.evaluated_get(context.evaluated_depsgraph_get()).data
        positions = [vertex.co.copy() for vertex in output.vertices]
        return [[positions[i] for i in face.vertices] for face in output.polygons]
    finally:
        for obj in objects:
            bpy.data.objects.remove(obj, do_unlink=True)
        for data in meshes:
            bpy.data.meshes.remove(data)


def evaluate_wall_batch(context, sections, cutters):
    vertices, faces, tools, tool_faces = [], [], [], []
    starts, offsets, planes_by_wall = [], [], []
    batch_end = 0.0
    # Isolate the operands of each wall before joining them for the Exact solver.
    # Packing both the cutter and the wall prevents an overlong tool reaching another wall.
    for cut in sections:
        wall, sides, tool, polygons, planes = wall_section(cut, cutters)
        low = min(v.x for v in (*wall, *tool))
        high = max(v.x for v in (*wall, *tool))
        offset = Vector((batch_end - low, -wall[0].y, -wall[0].z)) if len(sections) > 1 else Vector((0, 0, 0))
        starts.append(batch_end - .5)
        offsets.append(offset)
        planes_by_wall.append(planes)
        batch_end += high - low + 1.0
        faces.extend(tuple(len(vertices) + i for i in side) for side in sides)
        tool_faces.extend(tuple(len(tools) + i for i in side) for side in polygons)
        vertices.extend(v + offset for v in wall)
        tools.extend(v + offset for v in tool)

    results = [[] for _ in sections]
    for points in evaluate_difference(context, vertices, faces, tools, tool_faces):
        index = bisect_right(starts, points[0].x) - 1 if len(starts) > 1 else 0
        results[index].append([p - offsets[index] for p in points])
    for cut, polygons in zip(sections, results):
        originals = [Vector(p) for p in cut.front + cut.back]
        # The solver used a translated float mesh. Restore its uncut source
        # corners exactly so two independently cut faces still weld at the seam.
        for points in polygons:
            for i, p in enumerate(points):
                for corner in originals:
                    if (p - corner).length_squared <= 1e-9:
                        points[i] = corner
                        break
    return list(zip(results, planes_by_wall))


def cut_results(context, cuts, cutters, cache):
    if cache is None:
        return (evaluate_wall_batch(context, cuts, cutters) if cuts else ()), ()
    cutter_keys = {}
    keys, pending = [], {}
    for cut in cuts:
        slots = cut.cutter_slots or (cut.slot,)
        for slot in slots:
            if slot not in cutter_keys:
                cutter = cutters[slot]
                cutter_keys[slot] = tuple(map(tuple, cutter.vertices)), tuple(cutter.faces)
        key = (tuple(cut.front), tuple(cut.back), tuple(cut.placements), tuple(cutter_keys[slot] for slot in slots))
        keys.append(key)
        if key not in cache:
            pending[key] = cut
    added = dict(zip(pending, evaluate_wall_batch(context, tuple(pending.values()), cutters))) if pending else {}
    return [added[key] if key in added else cache[key] for key in keys], keys


def apply_cuts(context, geometry, cutters, cache=None):
    results, keys = cut_results(context, geometry.cuts, cutters, cache)
    for cut, (polygons, planes) in zip(geometry.cuts, results):
        if cut.surface is not None:
            emit_warped_cut(geometry, polygons, planes, cut)
            continue
        omit = [planes[i] for i in cut.omit_sides]
        for points in polygons:
            wall = is_wall_face(points, planes)
            if wall and omit and is_wall_face(points, omit):
                continue
            uv = cut.uv(points) if cut.uv is not None and wall and is_wall_face(points, planes[:1]) else None
            geometry.face(points, cut.role if wall else "Reveal", uv, cut.smooth and wall)
    if cache is not None:
        cache.clear()
        cache.update(zip(keys, results))
