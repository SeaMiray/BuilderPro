"""Evaluate exact mesh differences against individual solid wall sections."""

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


@dataclass(frozen=True)
class WallDepth:
    setback: float = 0.15
    thickness: float = 0.18


def read_cutter(obj, scale, slot, depth=WallDepth()):
    if not isinstance(obj, bpy.types.Object) or obj.type != 'MESH':
        raise ValueError(f"Solid cutter {slot} must be a mesh")
    vertices = [vertex.co * scale for vertex in obj.data.vertices]
    faces = [tuple(face.vertices) for face in obj.data.polygons]
    uses = defaultdict(list)
    volume = 0.0
    for face in faces:
        for a, b in zip(face, face[1:] + face[:1]):
            uses[min(a, b), max(a, b)].append(a < b)
        a = vertices[face[0]]
        for j in range(1, len(face) - 1):
            volume += a.dot(vertices[face[j]].cross(vertices[face[j + 1]]))
    if not uses or any(sorted(directions) != [False, True] for directions in uses.values()):
        raise ValueError(f"Solid cutter {slot} must be closed and consistently wound")
    if abs(volume) < 1e-8:
        raise ValueError(f"Solid cutter {slot} must enclose a volume")
    if volume < 0:
        faces = [face[::-1] for face in faces]
    if (min(v.y for v in vertices) >= depth.thickness - depth.setback - 0.005
            or max(v.y for v in vertices) <= -depth.setback + 0.005):
        raise ValueError(f"Solid cutter {slot} does not reach the wall")
    return Cutter(vertices, faces)


def is_wall_face(points, planes):
    return any(all(abs(direction.dot(point) - distance) < 1e-5 for point in points)
               for direction, distance in planes)


def emit_warped_cut(geometry, data, planes, cut):
    edit = bmesh.new()
    try:
        edit.from_mesh(data)
        for face in edit.faces:
            face.material_index = 0 if is_wall_face([vertex.co for vertex in face.verts], planes) else 1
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
            geometry.face([mapped[vertex] for vertex in face.verts],
                          "Reveal" if face.material_index else cut.role)
    finally:
        edit.free()


def apply_cuts(context, geometry, cutters):
    if not geometry.cuts:
        return
    objects = []
    meshes = []
    try:
        for label in ("Wall", "Cutter"):
            data = bpy.data.meshes.new(f"BuilderPro Temporary {label}")
            meshes.append(data)
            obj = bpy.data.objects.new(data.name, data)
            objects.append(obj)
            context.scene.collection.objects.link(obj)
        wall, tool = objects
        boolean = wall.modifiers.new("Opening", 'BOOLEAN')
        boolean.operation = 'DIFFERENCE'
        boolean.solver = 'EXACT'
        boolean.object = tool
        for cut in geometry.cuts:
            size = len(cut.front)
            wall_faces = [tuple(range(size)), tuple(reversed(range(size, size * 2)))]
            for i in range(size):
                j = (i + 1) % size
                wall_faces.append((j, i, i + size, j + size))
            wall_points = [Vector(point) for point in cut.front + cut.back]
            planes = []
            for indices in wall_faces:
                points = [wall_points[i] for i in indices]
                direction = normal(points)
                planes.append((direction, direction.dot(points[0])))
            cutter = cutters[cut.slot]
            coords, faces = [], []
            for origin, euler, scale in cut.placements:
                rotation = Euler(euler).to_matrix()
                offset = len(coords)
                position = Vector(origin)
                factors = scale if scale is not None else (1, 1, 1)
                coords.extend(position + rotation @ Vector(tuple(a * b for a, b in zip(v, factors)))
                              for v in cutter.vertices)
                faces.extend(tuple(offset + i for i in face) for face in cutter.faces)
            for obj, points, polygons in ((wall, wall_points, wall_faces), (tool, coords, faces)):
                obj.data.clear_geometry()
                obj.data.from_pydata(points, [], polygons)
                obj.data.update()
                obj.update_tag(refresh={'DATA'})
            depsgraph = context.evaluated_depsgraph_get()
            output = wall.evaluated_get(depsgraph).data
            if cut.surface is not None:
                emit_warped_cut(geometry, output, planes, cut)
                continue
            for face in output.polygons:
                points = [output.vertices[i].co for i in face.vertices]
                geometry.face(points, cut.role if is_wall_face(points, planes) else "Reveal")
    finally:
        for obj in objects:
            bpy.data.objects.remove(obj, do_unlink=True)
        for data in meshes:
            bpy.data.meshes.remove(data)
