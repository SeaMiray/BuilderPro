"""Attach plinths and downpipes to marked edges on an authored shell."""

import sys
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory

import bmesh
import bpy
from mathutils.bvhtree import BVHTree

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.facade_kits import FOUNDATION_VENT_SLOT
from extension.foundations import FOUNDATION_EDGE
from extension.geometry import FOUNDATION_FLASHING_SLOT
from extension.shell import ROOF_ROLE


extension.register()
context = bpy.context
context.scene.unit_settings.system = 'METRIC'
context.scene.unit_settings.scale_length = 0.5
finish_name = "Original shell siding"


def assembly(name, vertices, edges, faces, roof_faces=()):
    data = bpy.data.meshes.new(name)
    data.from_pydata([(2 * x, 2 * y, 2 * z) for x, y, z in vertices], edges, faces)
    data.materials.append(bpy.data.materials.get(finish_name) or bpy.data.materials.new(finish_name))
    if roof_faces:
        marks = data.attributes.new(ROOF_ROLE, 'INT', 'FACE')
        for i in roof_faces:
            marks.data[i].value = 1
    source = bpy.data.objects.new(name, data)
    context.collection.objects.link(source)
    source.location = (3, -6, 1)
    extension.select(context, source)
    return source


def mark_edges(source, indices, enabled=True):
    extension.select(context, source)
    bpy.context.tool_settings.mesh_select_mode = (False, True, False)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='DESELECT')
    edit = bmesh.from_edit_mesh(source.data)
    for edge in edit.edges:
        if edge.index in indices:
            edge.select_set(True)
    assert bpy.ops.builderpro.tag_foundation(enabled=enabled) == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')


def points(building, role):
    data = building.data
    return {tuple(data.vertices[i].co * 0.5) for face in data.polygons
            if data.materials[face.material_index].get('builderpro_role') == role for i in face.vertices}


def near(a, b):
    return isclose(a, b, abs_tol=1e-5)


def lowest(building, role, region=lambda x, y: True):
    return min(z for x, y, z in points(building, role) if region(x, y))


base = [(0, 0), (8, 0), (8, 6), (0, 6)]
coordinates = [(*p, z) for z in (0.7, 3.8) for p in base]
coordinates += [(-0.35, -0.35, 3.68), (8.35, -0.35, 3.68),
                (8.35, 6.35, 3.68), (-0.35, 6.35, 3.68), (4, 3, 5.2)]
faces = [(i, (i + 1) % 4, (i + 1) % 4 + 4, i + 4) for i in range(4)]
faces += [(i + 8, (i + 1) % 4 + 8, 12) for i in range(4)]
coordinates += [(x + 15, y, z) for x, y, z in coordinates]
faces += [tuple(i + 13 for i in face) for face in faces]
source = assembly('Authored foundation', coordinates, [], faces, (4, 5, 6, 7, 12, 13, 14, 15))
boundary = [edge.index for edge in source.data.edges if max(edge.vertices) < 4]
assert len(boundary) == 4
assert bpy.ops.builderpro.generate(rain_gutters=True) == {'FINISHED'}
building = context.object
without = lowest(building, 'Downspout', lambda x, y: x < 10)
assert near(without, lowest(building, 'Downspout', lambda x, y: x > 10))
assert not points(building, 'Foundation')

mark_edges(source, boundary)
assert sum(item.value for item in source.data.attributes[FOUNDATION_EDGE].data) == 4
assert bpy.ops.builderpro.generate(rain_gutters=True, foundation=0.36, foundation_projection=0.12,
                                 foundation_offset=-0.16, ventilation_parts=True) == {'FINISHED'}
building = context.object
plinth = points(building, 'Foundation')
assert near(min(x for x, _, _ in plinth), -0.12) and near(max(y for _, y, _ in plinth), 6.12)
assert near(lowest(building, 'Foundation'), 0.18)
assert near(lowest(building, 'Downspout', lambda x, y: x < 10), without - 0.52)
assert near(lowest(building, 'Downspout', lambda x, y: x > 10), without)
for x, y, z in points(building, 'Downspout'):
    if x < 10 and z < 0.54:
        assert x < -0.12 or x > 8.12 or y < -0.12 or y > 6.12
assert bpy.data.materials[finish_name] in building.data.materials[:]
assert all(poly.material_index == 0 for poly in source.data.polygons)
grilles = [i for i, item in enumerate(building.data.attributes[extension.modules.MODULE_SLOT].data)
           if item.value == FOUNDATION_VENT_SLOT]
assert len(grilles) == 4
assert all(near(building.data.vertices[i].co.z * 0.5, 0.36) for i in grilles)

with TemporaryDirectory() as folder:
    path = str(Path(folder) / 'Authored foundation.blend')
    label = building.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    building = bpy.data.objects[label]
    extension.select(context, building)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert points(building, 'Foundation') == plinth
    assert bpy.ops.builderpro.generate(foundation=0) == {'FINISHED'}
    assert not points(building, 'Foundation') and near(lowest(building, 'Downspout'), without)
    source = building['builderpro_source']

mark_edges(source, boundary[-1:], enabled=False)
prior = building.data
try:
    bpy.ops.builderpro.generate(foundation=0.36)
except RuntimeError as error:
    assert 'Foundation boundaries must form closed loops' in str(error)
else:
    raise AssertionError('An open foundation loop was accepted')
assert building.data == prior

courtyard = [(2, 2), (6, 2), (6, 4), (2, 4)]
separate = [(8.3, 0), (11, 0), (11, 2), (8.3, 2)]
outlines = [(*p, 1) for loop in (base, courtyard, separate) for p in loop]
rings = [(start + i, start + (i + 1) % 4) for start in (0, 4, 8) for i in range(4)]
source = assembly('Courtyard and detached wing', outlines, rings, [])
mark_edges(source, range(12))
assert bpy.ops.builderpro.generate(foundation_projection=0.1, foundation_offset=-0.13) == {'FINISHED'}
building = context.object
assert any(near(y, 2.1) and near(z, 0.65) for _, y, z in points(building, 'Foundation'))
bvh = BVHTree.FromPolygons([v.co for v in building.data.vertices], [tuple(face.vertices) for face in building.data.polygons])
assert bvh.ray_cast((8, 6, 0), (0, 0, 1))[0] is None
assert bvh.ray_cast((2, 2, 0), (0, 0, 1))[0] is not None
assert bvh.ray_cast((20, 2, 0), (0, 0, 1))[0] is not None

custom = bpy.data.collections.new('Custom foundation flashing')
custom.objects.link(bpy.data.objects.new('Flashing module', bpy.data.objects['Cube'].data))
extension.select(context, source)
assert bpy.ops.builderpro.bind_module(slot=FOUNDATION_FLASHING_SLOT, collection_name=custom.name) == {'FINISHED'}
extension.select(context, building)
assert bpy.ops.builderpro.generate(foundation_projection=0.1, foundation_joint='VENTED',
                                 ventilation_parts=True) == {'FINISHED'}
assert points(building, 'Foundation Joint') and near(lowest(building, 'Foundation'), 0.65)
custom_slots = [item.value for item in building.data.attributes[extension.modules.MODULE_SLOT].data]
assert custom_slots.count(FOUNDATION_FLASHING_SLOT) == 12 and FOUNDATION_VENT_SLOT not in custom_slots

try:
    bpy.ops.builderpro.generate(foundation_projection=0.2)
except RuntimeError as error:
    assert 'Foundation outlines intersect' in str(error)
else:
    raise AssertionError('Overlapping foundations were accepted')

source.data.vertices[0].co.z += 0.03
source.data.update()
try:
    bpy.ops.builderpro.generate()
except RuntimeError as error:
    assert 'foundation edges at the same height' in str(error)
else:
    raise AssertionError('Nonlevel contact edges were accepted')

extension.unregister()
print('BuilderPro authored foundation checks passed')
