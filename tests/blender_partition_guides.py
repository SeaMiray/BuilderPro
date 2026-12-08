"""Check floor clipping, doorway fitting, ceiling clearance and furniture collisions."""

import sys
from math import isclose
from pathlib import Path

import bmesh
import bpy
from mathutils.bvhtree import BVHTree

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.geometry import INTERIOR_DOOR_SLOT, INTERIOR_SLOT
from extension.modules import MODULE_SCALE, MODULE_SLOT


extension.register()
context = bpy.context
outer = [(0, 0), (8, 0), (8, 6), (0, 6)]
hole = [(5, 2), (6.5, 2), (6.5, 4), (5, 4)]
coords = [(*p, .4) for p in (*outer, *hole)]
coords.extend(((0, 1, .4), (8, 1, .4), (1, 3, .4), (8, 3, .4), (2, 4.3, .4), (4, 5.5, .4)))
coords.extend((*p, 3.10) for p in outer)
edges = [(a + i, a + (i + 1) % 4) for a in (0, 4) for i in range(4)]
edges += [(8, 9), (10, 11), (12, 13)]
data = bpy.data.meshes.new('Indoor partition layout')
data.from_pydata(coords, edges, [(14, 15, 16, 17)])
source = bpy.data.objects.new(data.name, data)
context.collection.objects.link(source)
extension.select(context, source)
context.tool_settings.mesh_select_mode = (False, True, False)
assert bpy.ops.object.mode_set(mode='EDIT') == {'FINISHED'}


def select_edges(predicate):
    assert bpy.ops.mesh.select_all(action='DESELECT') == {'FINISHED'}
    for edge in bmesh.from_edit_mesh(source.data).edges:
        if predicate(tuple(sorted(v.index for v in edge.verts))):
            edge.select_set(True)


select_edges(lambda ends: ends[1] < 8)
assert bpy.ops.builderpro.tag_floor_guides() == {'FINISHED'}
select_edges(lambda ends: ends == (8, 9))
assert bpy.ops.builderpro.tag_partition(kind='PASSAGE') == {'FINISHED'}
select_edges(lambda ends: ends in ((10, 11), (12, 13)))
assert bpy.ops.builderpro.tag_partition(kind='SOLID') == {'FINISHED'}
assert bpy.ops.object.mode_set(mode='OBJECT') == {'FINISHED'}

for slot in (INTERIOR_DOOR_SLOT, INTERIOR_SLOT):
    kit = bpy.data.collections.new(f'Fixture kit {slot}')
    data = bpy.data.meshes.new(kit.name)
    width = .50 if slot == INTERIOR_DOOR_SLOT else .20
    data.from_pydata([(-width, -.12, 0), (width, -.12, 0), (width, .12, .65), (-width, .12, .65)],
                     [], [(0, 1, 2, 3)])
    kit.objects.link(bpy.data.objects.new(kit.name, data))
    assert bpy.ops.builderpro.bind_module(slot=slot, collection_name=kit.name) == {'FINISHED'}

assert bpy.ops.builderpro.generate(auto_interior=True, height=3, partition_thickness=.20, partition_door_width=1.04,
                                 partition_door_height=2.15, interior_detail_spacing=.68) == {'FINISHED'}
target = context.object


def near(x, y):
    return isclose(x, y, abs_tol=2e-5)


def role_bvh(building, role):
    mesh = building.data
    return BVHTree.FromPolygons([v.co for v in mesh.vertices], [tuple(f.vertices) for f in mesh.polygons
                                 if (mat := mesh.materials[f.material_index]) and mat.get('builderpro_role') == role])


mesh = target.data
parts = [i for i, item in enumerate(mesh.attributes[MODULE_SLOT].data) if item.value == INTERIOR_DOOR_SLOT]
assert len(parts) == 1
i = parts[0]
assert all(near(a, b) for a, b in zip(mesh.vertices[i].co, (4, 1, .4)))
assert all(near(a, b) for a, b in zip(mesh.attributes[MODULE_SCALE].data[i].vector, (1.04, .20, 2.15)))
wall = role_bvh(target, 'Partition')
assert wall.ray_cast((4, .5, 1.2), (0, 1, 0), 1)[0] is None
assert wall.ray_cast((4, .5, 2.8), (0, 1, 0), 1)[0] is not None
assert wall.ray_cast((2, .5, 1.2), (0, 1, 0), 1)[0] is not None
assert wall.ray_cast((5.75, 2.5, 1.2), (0, 1, 0), 1)[0] is None
assert wall.ray_cast((4, 2.5, 1.2), (0, 1, 0), 1)[0] is not None
assert wall.ray_cast((7, 2.5, 1.2), (0, 1, 0), 1)[0] is not None
assert wall.ray_cast((7, 2.5, 3.2), (0, 1, 0), 1)[0] is None
diagonal = wall.ray_cast((3.3, 4.4, 1.2), (-.6, 1, 0), 1)[0]
assert diagonal is not None and near((diagonal.x - 3) * -.6 + diagonal.y - 4.9, -.1 * (1.36 ** .5))
chairs = [mesh.vertices[i].co for i, item in enumerate(mesh.attributes[MODULE_SLOT].data) if item.value == INTERIOR_SLOT]
assert len(chairs) > 8 and all(abs(p.y - 1) > .26 for p in chairs)
assert bpy.ops.builderpro.generate(partition_door_width=.72) == {'FINISHED'}
wall = role_bvh(target, 'Partition')
assert wall.ray_cast((4.45, .5, 1.2), (0, 1, 0), 1)[0] is not None

extension.select(context, source)
assert bpy.ops.object.mode_set(mode='EDIT') == {'FINISHED'}
select_edges(lambda ends: ends == (8, 9))
assert bpy.ops.builderpro.tag_partition(kind='NONE') == {'FINISHED'}
assert bpy.ops.object.mode_set(mode='OBJECT') == {'FINISHED'}
extension.select(context, target)
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert all(item.value != INTERIOR_DOOR_SLOT for item in target.data.attributes[MODULE_SLOT].data)

extension.unregister()
print('BuilderPro partition guide and doorway checks passed')
