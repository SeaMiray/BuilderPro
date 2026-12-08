"""Verify shell slicing, void preservation and deterministic furniture density."""

import sys
from collections import Counter
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.interiors import FLOOR_ROLE
from extension.modules import MODULE_SLOT


extension.register()
context = bpy.context
outside = [(-4, -4), (4, -4), (4, 4), (-4, 4)]
inside = [(-1.1, -1.1), (1.1, -1.1), (1.1, 1.1), (-1.1, 1.1)]
coords = [(*pair, z) for z in (-0.4, 7.2) for pair in (*outside, *inside)]
faces = []
for i in range(4):
    j = (i + 1) % 4
    faces.extend([(i, j, j + 8, i + 8), (i + 4, i + 12, j + 12, j + 4),
                  (i, i + 4, j + 4, j), (i + 8, j + 8, j + 12, i + 12)])
shell = bpy.data.meshes.new("Shell with courtyard")
shell.from_pydata(coords, [], faces)
source = bpy.data.objects.new(shell.name, shell)
context.collection.objects.link(source)
extension.select(context, source)
chair = bpy.data.meshes.new("Furniture kit")
chair.from_pydata([(-0.25, -0.2, 0), (0.25, -0.2, 0), (0.25, 0.2, 0.8), (-0.25, 0.2, 0.8)], [], [(0, 1, 2, 3)])
collection = bpy.data.collections.new("Furniture kit")
collection.objects.link(bpy.data.objects.new(chair.name, chair))
assert bpy.ops.builderpro.bind_module(slot=14, collection_name=collection.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(auto_interior=True, floors=3, height=2.6, detail_spacing=0.82) == {'FINISHED'}
target = context.object


def anchors():
    mesh = target.data
    values = mesh.attributes.get(MODULE_SLOT)
    if values is None:
        return set()
    return {tuple(mesh.vertices[i].co) for i, item in enumerate(values.data) if item.value == 14}


mesh = target.data
tops = {}
slabs = [p for p in mesh.polygons if (mat := mesh.materials[p.material_index]) and mat.get("builderpro_role") == "Floor"]
assert all(count == 2 for count in Counter(edge for face in slabs for edge in face.edge_keys).values())
for face in slabs:
    if face.normal.z > 0.99:
        z = round(face.center.z, 3)
        tops[z] = tops.get(z, 0) + face.area
        assert abs(face.center.x) >= 1.1 or abs(face.center.y) >= 1.1
assert set(tops) == {-0.38, 2.2, 4.8}
assert all(isclose(area, 64 - 2.2**2, abs_tol=2e-5) for area in tops.values()), tops
full = anchors()
assert len(full) > 100 and {round(z, 3) for _, _, z in full} == set(tops)
assert all(abs(x) >= 1.4 or abs(y) >= 1.35 for x, y, _ in full)

assert bpy.ops.builderpro.generate(interior_density_min=0.4, interior_density_max=0.4, interior_seed=73) == {'FINISHED'}
reduced = anchors()
assert len(full) / 4 < len(reduced) < len(full) * 0.55 and reduced < full
assert bpy.ops.builderpro.generate() == {'FINISHED'} and anchors() == reduced
assert bpy.ops.builderpro.generate(interior_seed=74) == {'FINISHED'} and anchors() != reduced
assert bpy.ops.builderpro.generate(interior_density_min=0, interior_density_max=0) == {'FINISHED'} and not anchors()
previous = target.data
try:
    bpy.ops.builderpro.generate(interior_density_min=0.8, interior_density_max=0.2)
except RuntimeError as error:
    assert "minimum interior density" in str(error)
else:
    raise AssertionError("A backwards density range was accepted")
assert target.data == previous
assert bpy.ops.builderpro.generate(interior_seed=73, interior_density_min=0.4, interior_density_max=0.4) == {'FINISHED'}
assert anchors() == reduced

with TemporaryDirectory() as folder:
    name = target.name
    path = str(Path(folder) / "auto-interior.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    target = bpy.data.objects[name]
    source = target["builderpro_source"]
    shell = source.data
    extension.select(context, target)
    assert bpy.ops.builderpro.generate() == {'FINISHED'} and anchors() == reduced
    assert bpy.ops.builderpro.generate(partition_spacing=1.1) == {'FINISHED'}
    partitions = [p for p in target.data.polygons
                  if (mat := target.data.materials[p.material_index]) and mat.get("builderpro_role") == "Partition"]
    assert partitions
    assert all(abs(p.center.x) >= 1.1 or abs(p.center.y) >= 1.1 for p in partitions)
    # An explicit floor tag overrides derived floors even if extraction remains checked.
    shell.attributes.new(FLOOR_ROLE, 'INT', 'FACE').data[2].value = 1
    assert bpy.ops.builderpro.generate(partition_spacing=0, interior_density_min=1, interior_density_max=1) == {'FINISHED'}
    assert {round(z, 3) for _, _, z in anchors()} == {-0.4}
    assert all(not mat or mat.get("builderpro_role") != "Floor" for mat in target.data.materials)

open_mesh = bpy.data.meshes.new("Open shell check")
open_mesh.from_pydata(coords, [], faces[1:])
open_shell = bpy.data.objects.new(open_mesh.name, open_mesh)
context.collection.objects.link(open_shell)
extension.select(context, open_shell)
try:
    bpy.ops.builderpro.generate(auto_interior=True)
except RuntimeError as error:
    assert "closed shell" in str(error)
else:
    raise AssertionError("Open mesh accepted for automatic slicing")
assert context.object == open_shell

def footprint_sides_at_height(name, rings, thickness):
    data = bpy.data.meshes.new(name)
    sides = [(3, 2, 1, 0)]
    for ring in range(len(rings) - 1):
        a = ring * 4
        for i in range(4):
            j = (i + 1) % 4
            sides.append((a + i, a + j, a + j + 4, a + i + 4))
    sides.append(tuple(range(len(rings) * 4 - 4, len(rings) * 4)))
    data.from_pydata([vertex for ring in rings for vertex in ring], [], sides)
    obj = bpy.data.objects.new(name, data)
    context.collection.objects.link(obj)
    extension.select(context, obj)
    assert bpy.ops.builderpro.generate(auto_interior=True, floors=2, height=2.6,
                                      interior_slab_thickness=thickness) == {'FINISHED'}
    return context.object.data


def square(half, z):
    return [(-half, -half, z), (half, -half, z), (half, half, z), (-half, half, z)]


tapered = footprint_sides_at_height("Outward wall slope", [square(3, 0), square(4, 5.2)], 0.30)
floor_points = [tapered.vertices[v].co for p in tapered.polygons
                if (mat := tapered.materials[p.material_index]) and mat.get("builderpro_role") == "Floor" for v in p.vertices]
assert all(max(abs(p.x), abs(p.y)) <= 3 + p.z / 5.2 + 1e-6 for p in floor_points)
assert any(isclose(p.z, 2.6, abs_tol=1e-5) and max(abs(p.x), abs(p.y)) > 3.42 for p in floor_points)

step = footprint_sides_at_height("Stepped storey", [square(4, 0), square(4, 2.6), square(2, 2.6), square(2, 5.2)], 0.12)
floor_points = [step.vertices[v].co for p in step.polygons
                if (mat := step.materials[p.material_index]) and mat.get("builderpro_role") == "Floor" for v in p.vertices]
assert max(max(abs(p.x), abs(p.y)) for p in floor_points if p.z < 0.1) == 4
assert max(max(abs(p.x), abs(p.y)) for p in floor_points if p.z > 2.4) == 2

shaft = bpy.data.meshes.new("Shifting shaft inside slab depth")
shaft_points = []
for z, offset in ((0, -2), (2.2, -2), (2.6, 2), (5.2, 2)):
    shaft_points.extend(square(4, z))
    shaft_points.extend((x + offset, y, height) for x, y, height in square(0.5, z))
shaft_faces = []
for i in range(4):
    j = (i + 1) % 4
    shaft_faces.extend([(i, i + 4, j + 4, j), (i + 24, j + 24, j + 28, i + 28)])
    for offset in (0, 8, 16):
        a, b = i + offset, j + offset
        shaft_faces.extend([(a, b, b + 8, a + 8), (a + 4, a + 12, b + 12, b + 4)])
shaft.from_pydata(shaft_points, [], shaft_faces)
shaft_object = bpy.data.objects.new(shaft.name, shaft)
context.collection.objects.link(shaft_object)
extension.select(context, shaft_object)
assert bpy.ops.builderpro.generate(auto_interior=True, floors=2, height=2.6, interior_slab_thickness=0.4) == {'FINISHED'}
mesh = context.object.data
upper_area = sum(p.area for p in mesh.polygons
                 if isclose(p.center.z, 2.6, abs_tol=1e-5) and p.normal.z > 0.99
                 and (material := mesh.materials[p.material_index]) and material.get("builderpro_role") == "Floor")
assert isclose(upper_area, 59, abs_tol=0.005), upper_area

footprint_sides_at_height("Low enclosed volume", [square(2, 0), square(2, 0.65)], 0.12)
target = context.object
source = target["builderpro_source"]
extension.select(context, source)
assert bpy.ops.builderpro.bind_module(slot=14, collection_name="Furniture kit") == {'FINISHED'}
extension.select(context, target)
assert bpy.ops.builderpro.generate(partition_spacing=0.8) == {'FINISHED'}
assert not anchors() and all(not material or material.get("builderpro_role") != "Partition" for material in target.data.materials)

extension.unregister()
print("BuilderPro automatic interior checks passed")
