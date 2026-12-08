"""Check curved modules, UV interpolation, closed surfaces and rollback."""

import sys
from collections import Counter
from math import cos, isclose, pi, sin
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
from mathutils import Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.edge_modules import EDGE_MODULE, layout_key
from extension.modules import MODULE_SLOT


extension.register()
context = bpy.context
curve = [(3 * sin(-0.6 + 1.2 * i / 16), 3 * (1 - cos(-0.6 + 1.2 * i / 16)), 1) for i in range(17)]
coords = curve + [(curve[-1][0], 2, 1), (curve[0][0], 2, 1)]
data = bpy.data.meshes.new("Curved wall")
data.from_pydata(coords, [], [tuple(range(len(coords)))])
data.attributes.new(EDGE_MODULE, 'INT', 'EDGE').data.foreach_set(
    "value", [9 if edge.key[1] < len(curve) else 0 for edge in data.edges])
source = bpy.data.objects.new(data.name, data)
context.collection.objects.link(source)


def part(name, tint):
    data = bpy.data.meshes.new(name)
    data.from_pydata([(x, y, z) for x in (-0.5, 0.5) for y, z in
                      ((-0.16, 0), (0, 0), (0, 0.18), (-0.16, 0.18))],
                     [], [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5),
                          (2, 3, 7, 6), (3, 0, 4, 7)])
    uv = data.uv_layers.new(name="Timber grain")
    for i, corner in enumerate(data.loops):
        xyz = data.vertices[corner.vertex_index].co
        uv.uv[i].vector = (xyz.x + 0.5, xyz.z / 0.18)
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = tint
    data.materials.append(mat)
    for face in data.polygons:
        face.use_smooth = True
    return bpy.data.objects.new(name, data), mat


collection = bpy.data.collections.new("Bent collection")
obj, material = part("Bend skin", (0.4, 0.2, 0.1, 1))
collection.objects.link(obj)
extension.select(context, source)
assert bpy.ops.builderpro.bind_module(slot=9, collection_name=collection.name) == {'FINISHED'}
assert bpy.ops.builderpro.edge_layout(slot='9', mode='STRETCH', bend_mesh=True) == {'FINISHED'}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
target = context.object


def surface():
    mesh = target.data
    faces = [p for p in mesh.polygons if mesh.materials[p.material_index] == material]
    assert all(face.use_smooth for face in faces)
    assert all(uses == 2 for uses in Counter(edge for face in faces for edge in face.edge_keys).values())
    return faces


faces = surface()
assert len(faces) > 100 and MODULE_SLOT not in target.data.attributes
surface_vertices = {index for face in faces for index in face.vertices}
grains = {}
for face in faces:
    for i in face.loop_indices:
        vertex = target.data.loops[i].vertex_index
        uv = target.data.uv_layers.active.uv[i].vector
        grains.setdefault(vertex, []).append(tuple(uv))
assert all(any((target.data.vertices[i].co - Vector((x, y, z + 0.18))).length < 1e-5
               for i in surface_vertices) for x, y, z in curve)
for i in surface_vertices:
    if (target.data.vertices[i].co - Vector((*curve[8][:2], 1.18))).length < 1e-5:
        assert all(isclose(u, 0.5, abs_tol=2e-5) and isclose(v, 1, abs_tol=2e-5) for u, v in grains[i])

before = target.data
try:
    bpy.ops.builderpro.edge_layout(slot='9', mode='STRETCH', bend_mesh=True, offset_out=-6)
except RuntimeError as error:
    assert "folds inside" in str(error)
else:
    raise AssertionError("A part wider than the turn radius should fail")
assert target.data == before and source[layout_key(9)]["offset_out"] == 0

assert bpy.ops.builderpro.edge_layout(slot='9', spacing=1.1, bend_mesh=True) == {'FINISHED'}
assert len(surface()) > 30
with TemporaryDirectory() as folder:
    name = target.name
    path = str(Path(folder) / "bent.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    target = bpy.data.objects[name]
    material = bpy.data.materials["Bend skin"]
    extension.select(context, target)
    assert bpy.ops.builderpro.generate() == {'FINISHED'} and len(surface()) > 30

loop = bpy.data.meshes.new("Rounded cap")
points = [(2 * cos(2 * pi * i / 24), 2 * sin(2 * pi * i / 24), 2) for i in range(24)]
loop.from_pydata(points, [], [tuple(range(len(points)))])
loop.attributes.new(EDGE_MODULE, 'INT', 'EDGE').data.foreach_set("value", [9] * len(loop.edges))
source = bpy.data.objects.new(loop.name, loop)
context.collection.objects.link(source)
extension.select(context, source)
assert bpy.ops.builderpro.bind_module(slot=9, collection_name="Bent collection") == {'FINISHED'}
assert bpy.ops.builderpro.edge_layout(slot='9', mode='STRETCH', bend_mesh=True) == {'FINISHED'}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
target = context.object
assert len(surface()) > 160

choices = bpy.data.collections.new("Bend choices")
for name in ("Part 01", "Part 1", "Part.001", "屋根2", "Part 2", "屋根10", "Alpha"):
    obj, _ = part(name, (0.4, 0.2, 0.1, 1))
    choices.objects.link(obj)
long = bpy.data.meshes.new("Long variant edge")
long.from_pydata([(0, 0, 1), (11, 0, 1), (11, 2, 1), (0, 2, 1)], [], [(0, 1, 2, 3)])
long.attributes.new(EDGE_MODULE, 'INT', 'EDGE').data.foreach_set(
    "value", [9 if edge.key == (0, 1) else 0 for edge in long.edges])
source = bpy.data.objects.new(long.name, long)
context.collection.objects.link(source)
extension.select(context, source)
assert bpy.ops.builderpro.bind_module(slot=9, collection_name=choices.name) == {'FINISHED'}
assert bpy.ops.builderpro.edge_layout(slot='9', spacing=1.05, part_selection='ORDERED') == {'FINISHED'}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
target = context.object
context.view_layer.update()
instances = [(item.matrix_world.translation.x, item.instance_object.original.name)
             for item in context.evaluated_depsgraph_get().object_instances
             if item.is_instance and item.parent and item.parent.original == target]
rigid_order = [name for _, name in sorted(instances)]
assert len(set(rigid_order)) == len(choices.objects)
assert bpy.ops.builderpro.edge_layout(slot='9', spacing=1.05, part_selection='ORDERED', bend_mesh=True) == {'FINISHED'}
counts = {}
origin = min(x for x, _ in instances)
for face in target.data.polygons:
    material = target.data.materials[face.material_index]
    if material is not None:
        station = round((face.center.x - origin) / 1.05)
        counts.setdefault(station, Counter())[material.name] += 1
bent_order = [counts[i].most_common(1)[0][0] for i in sorted(counts)]
assert bent_order == rigid_order, (bent_order, rigid_order)

extension.unregister()
print("BuilderPro edge bending checks passed")
