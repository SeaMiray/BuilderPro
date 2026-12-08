"""Check embedded cutter geometry, module visibility and transferred opening sizes."""

import sys
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
from mathutils.bvhtree import BVHTree

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.modules import MODULE_SLOT
from extension.shell import FACE_ROLE
from extension.wall_layout import source_layout


extension.register()
context = bpy.context
marker = bpy.data.materials.new('Opening marker')
trim = bpy.data.materials.new('Window trim')


def boxes(name, specs):
    vertices, faces, indices = [], [], []
    for (left, right), (near, far), (low, high), material_slot in specs:
        i = len(vertices)
        vertices.extend((x, y, z) for z in (low, high) for x, y in ((left, near), (right, near), (right, far), (left, far)))
        faces.extend(tuple(i + v for v in face) for face in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
                                                            (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)))
        indices.extend([material_slot] * 6)
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, [], faces)
    data.materials.append(marker)
    data.materials.append(trim)
    data.polygons.foreach_set('material_index', indices)
    return data


def tree(mesh):
    return BVHTree.FromPolygons([v.co for v in mesh.vertices], [tuple(p.vertices) for p in mesh.polygons])


def roles(mesh):
    return {mesh.materials[p.material_index] for p in mesh.polygons if mesh.materials}


kit = bpy.data.collections.new('Combined window kit')
module_data = boxes('Trim with embedded solid', [((-.5, .5), (-.24, .1), (-.4, .4), 0),
                                                ((.48, .58), (-.14, -.1), (-.44, .44), 1)])
module = bpy.data.objects.new(module_data.name, module_data)
kit.objects.link(module)
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
source = context.object
assert bpy.ops.builderpro.bind_module(slot=1, collection_name=kit.name, cutter_material_name=marker.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(floors=1, style='FLAT', foundation=0, floor_slabs=False) == {'FINISHED'}
building = context.object
assert any(mat.get('builderpro_role') == 'Reveal' for mat in building.data.materials)
front = [building.data.vertices[i].co for i, slot in enumerate(building.data.attributes[MODULE_SLOT].data)
         if slot.value == 1 and building.data.vertices[i].co.y < -2.8]
assert front
hole = front[0]
origin = (hole.x, -4, hole.z)
assert tree(building.data).ray_cast(origin, (0, 1, 0), 2)[0] is None
assert tree(building.data).ray_cast((hole.x, -4, hole.z + .48), (0, 1, 0), 2)[0] is not None
assert bpy.ops.builderpro.bake() == {'FINISHED'}
baked = context.object
assert trim in roles(baked.data) and marker not in roles(baked.data)
assert tree(baked.data).ray_cast(origin, (0, 1, 0), 2)[0] is None
assert len(module_data.polygons) == 12 and len([p for p in module_data.polygons if p.material_index == 0]) == 6

extension.select(context, building)
previous = building.data
module.data = boxes('Marker moved behind the wall', [((-.5, .5), (.3, .5), (-.4, .4), 0),
                                                     ((.48, .58), (-.14, -.1), (-.44, .44), 1)])
try:
    bpy.ops.builderpro.generate()
except RuntimeError as error:
    assert 'does not reach the wall' in str(error)
else:
    raise AssertionError('A marker outside the wall was accepted')
assert building.data == previous
module.data = module_data

with TemporaryDirectory() as directory:
    path = str(Path(directory) / 'Embedded module.blend')
    bpy.data.libraries.write(path, {building})
    with bpy.data.libraries.load(path) as (library, result):
        result.objects = [building.name]
    loaded = result.objects[0]
    context.collection.objects.link(loaded)
    loaded_source = loaded['builderpro_source']
    context.collection.objects.link(loaded_source)
    extension.select(context, loaded)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert bpy.ops.builderpro.bake() == {'FINISHED'}
    assert all(mat.name.split('.')[0] != marker.name for mat in roles(context.object.data) if mat)

warped_data = bpy.data.meshes.new('Warped wall')
warped_data.from_pydata([(0, 0, 0), (6, 0, 0), (6, -.45, 3), (0, 0, 3)], [], [(0, 1, 2, 3)])
warped_data.attributes.new(FACE_ROLE, 'INT', 'FACE').data[0].value = 1
warped = bpy.data.objects.new('Warped wall', warped_data)
context.collection.objects.link(warped)
extension.select(context, warped)
assert bpy.ops.builderpro.bind_module(slot=1, collection_name=kit.name, cutter_material_name=marker.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
warped_building = context.object
assert trim in roles(warped_building.data) and marker not in roles(warped_building.data)
assert any(mat and mat.get('builderpro_role') == 'Reveal' for mat in warped_building.data.materials)
assert bpy.ops.builderpro.wall_layout(slot=1, mounting='SURFACE') == {'FINISHED'}
assert bpy.ops.builderpro.bake() == {'FINISHED'}
assert trim in roles(context.object.data) and marker not in roles(context.object.data)

legacy_kit = bpy.data.collections.new('Legacy XY kit')
legacy_shape = boxes('Legacy XY window', [((-.41, .41), (-.59, .59), (-.14, .14), 0)])
legacy_kit.objects.link(bpy.data.objects.new(legacy_shape.name, legacy_shape))
legacy_tree = bpy.data.node_groups.new('Legacy marker interface fixture', 'GeometryNodeTree')
for name, direction, socket_type in (('Geometry', 'INPUT', 'NodeSocketGeometry'),
                                     ('Geometry', 'OUTPUT', 'NodeSocketGeometry'),
                                     ('ID_RoofFlat', 'INPUT', 'NodeSocketMaterial'),
                                     ('ID_RoofSlope', 'INPUT', 'NodeSocketMaterial')):
    legacy_tree.interface.new_socket(name=name, in_out=direction, socket_type=socket_type)
wall_mat = bpy.data.materials.new('Legacy wall')
for name, value, type_name in (('ID_WallA', wall_mat, 'NodeSocketMaterial'),
                               ('ID_Boolean', marker, 'NodeSocketMaterial'),
                               ('Wall A Collection', legacy_kit, 'NodeSocketCollection'),
                               ('Wall A Use Boolean ?', True, 'NodeSocketBool')):
    legacy_tree.interface.new_socket(name=name, in_out='INPUT', socket_type=type_name).default_value = value
legacy_tree.links.new(legacy_tree.nodes.new('NodeGroupInput').outputs['Geometry'],
                      legacy_tree.nodes.new('NodeGroupOutput').inputs['Geometry'])
raw = bpy.data.meshes.new('Legacy wall surface')
raw.from_pydata([(0, 0, 0), (6, 0, 0), (6, 0, 3), (0, 0, 3)], [], [(0, 1, 2, 3)])
raw.materials.append(wall_mat)
legacy = bpy.data.objects.new(raw.name, raw)
context.collection.objects.link(legacy)
modifier = legacy.modifiers.new('Synthetic module sizing fixture', 'NODES')
modifier.node_group = legacy_tree
for item in legacy_tree.interface.items_tree:
    if item.item_type == 'SOCKET' and item.in_out == 'INPUT' and item.name not in ('Geometry', 'ID_RoofFlat', 'ID_RoofSlope'):
        modifier.properties.inputs[item.identifier]['value'] = item.default_value
extension.select(context, legacy)
assert bpy.ops.builderpro.migrate_auto_building(hide_originals=False) == {'FINISHED'}
converted = context.object
shell = converted['builderpro_source']
layout = source_layout(shell, 1)
assert isclose(layout.opening_width, 0.82, abs_tol=1e-6) and isclose(layout.opening_height, 1.18, abs_tol=1e-6)
reveals = [converted.data.vertices[i].co for face in converted.data.polygons
           if converted.data.materials[face.material_index].get('builderpro_role') == 'Reveal' for i in face.vertices]
assert isclose(max(v.x for v in reveals) - min(v.x for v in reveals), 0.82, abs_tol=1e-5)
assert isclose(max(v.z for v in reveals) - min(v.z for v in reveals), 1.18, abs_tol=1e-5)
with TemporaryDirectory() as directory:
    path = str(Path(directory) / 'Opening sizes only.blend')
    bpy.data.libraries.write(path, {converted})
    with bpy.data.libraries.load(path) as (library, _):
        assert legacy_kit.name not in library.collections and legacy_tree.name not in library.node_groups

cut_toggle = next(item for item in legacy_tree.interface.items_tree if item.name == 'Wall A Use Boolean ?')
modifier.properties.inputs[cut_toggle.identifier]['value'] = False
extension.select(context, legacy)
assert bpy.ops.builderpro.migrate_auto_building(hide_originals=False) == {'FINISHED'}
uncut = context.object
assert source_layout(uncut['builderpro_source'], 1).mounting == 'SURFACE'
assert not any(mat and mat.get('builderpro_role') == 'Reveal' for mat in uncut.data.materials)

extension.unregister()
print('BuilderPro embedded cutter and transferred opening checks passed')
