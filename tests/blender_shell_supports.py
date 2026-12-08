"""Exercise authored support guides and the migration's temporary measurement scene."""

import sys
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory

import bmesh
import bpy
from mathutils import Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.geometry import SUPPORT_BASE_SLOT, SUPPORT_POST_SLOT
from extension.modules import MODULE_ROTATION, MODULE_SCALE, MODULE_SLOT
from extension.supports import POST, SUPPORT_EDGE, SUPPORT_SIZE


extension.register()
context = bpy.context


def shell_object(name, verts, edges, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, edges, faces)
    obj = bpy.data.objects.new(name, mesh)
    context.collection.objects.link(obj)
    extension.select(context, obj)
    return obj


def near(value, expected):
    return isclose(value, expected, abs_tol=1e-5)


def tagged(obj, keys, operator, **kwargs):
    extension.select(context, obj)
    context.tool_settings.mesh_select_mode = (False, True, False)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='DESELECT')
    edit = bmesh.from_edit_mesh(obj.data)
    for edge in edit.edges:
        if frozenset(v.index for v in edge.verts) in keys:
            edge.select_set(True)
    assert operator(**kwargs) == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')


def parts(obj, slot):
    data = obj.data
    return [(tuple(data.vertices[i].co), tuple(data.attributes[MODULE_SCALE].data[i].vector),
             tuple(data.attributes[MODULE_ROTATION].data[i].vector))
            for i, mark in enumerate(data.attributes[MODULE_SLOT].data) if mark.value == slot]


def edit_role_points(obj, role):
    data = obj.data
    return {tuple(data.vertices[i].co) for face in data.polygons if data.materials[face.material_index]
            and data.materials[face.material_index].get('builderpro_role') == role for i in face.vertices}


base = [(0, 0, 0.4), (8, 0, 0.4), (8, 6, 0.4), (0, 6, 0.4)]
vert = [*base, (0, -1.4, 0.12), (0, -1.4, 2.65), (1, -1.2, 2.7), (5, -1.2, 3.1)]
source = shell_object('Support guides', vert, [(4, 5), (6, 7)], [(0, 3, 2, 1)])
tagged(source, {frozenset((i, (i + 1) % 4)) for i in range(4)}, bpy.ops.builderpro.tag_foundation)
tagged(source, {frozenset((4, 5))}, bpy.ops.builderpro.tag_support_edges, placement='POST')
tagged(source, {frozenset((6, 7))}, bpy.ops.builderpro.tag_support_edges, placement='ROW')
module_collections = {}
for slot in (SUPPORT_POST_SLOT, SUPPORT_BASE_SLOT):
    collection = bpy.data.collections.new(f'Custom support module {slot}')
    collection.objects.link(bpy.data.objects.new(collection.name, bpy.data.objects['Cube'].data))
    module_collections[slot] = collection
    assert bpy.ops.builderpro.bind_module(slot=slot, collection_name=collection.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(foundation=0.36, foundation_offset=-0.12, shell_support_footing=0.10,
                                 shell_support_width=0.16, shell_support_depth=0.14) == {'FINISHED'}
building = context.object
posts = sorted(parts(building, SUPPORT_POST_SLOT))
bases = sorted(parts(building, SUPPORT_BASE_SLOT))
assert len(posts) == len(bases) == 4
for index, ((center, size, yaw), (foot, foot_size, foot_yaw)) in enumerate(zip(posts, bases)):
    assert center[:2] == foot[:2] and yaw == foot_yaw
    assert near(foot[2], 0.12 if index == 0 else -0.08)
    assert near(center[2], foot[2] + 0.10) and near(foot_size[2], 0.10)
    assert near(size[0], 0.16) and near(size[1], 0.14)
    assert near(center[2] + size[2], (2.65, 2.7, 2.9, 3.1)[index])
info = extension.modules.placement_modifier(building).node_group
used = {node.inputs['Collection'].default_value for node in info.nodes if node.bl_idname == 'GeometryNodeCollectionInfo'}
assert set(module_collections.values()) <= used
assert bpy.ops.builderpro.generate(foundation=0.46) == {'FINISHED'}
assert near(min(point[2] for point, _, _ in parts(building, SUPPORT_BASE_SLOT)), -0.18)

tagged(source, {frozenset((6, 7))}, bpy.ops.builderpro.tag_support_edges, placement='NONE')
extension.select(context, building)
assert bpy.ops.builderpro.generate() == {'FINISHED'} and len(parts(building, SUPPORT_POST_SLOT)) == 1

legacy_group = bpy.data.node_groups.new('Independent support fixture', 'GeometryNodeTree')
legacy_group.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
legacy_group.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
for label in ('ID_WallA', 'ID_RoofFlat', 'ID_RoofSlope'):
    legacy_group.interface.new_socket(name=label, in_out='INPUT', socket_type='NodeSocketMaterial')
kit_input = legacy_group.interface.new_socket(name='Support Pillars', in_out='INPUT', socket_type='NodeSocketCollection')
realize_input = legacy_group.interface.new_socket(name='Realize Instances', in_out='INPUT', socket_type='NodeSocketBool')
height_input = legacy_group.interface.new_socket(name='Ground Z_Offset', in_out='INPUT', socket_type='NodeSocketFloat')
input_node = legacy_group.nodes.new('NodeGroupInput')
output = legacy_group.nodes.new('NodeGroupOutput')
collection_info = legacy_group.nodes.new('GeometryNodeCollectionInfo')
collection_info.inputs['Separate Children'].default_value = True
collection_info.inputs['Reset Children'].default_value = True
translate = legacy_group.nodes.new('GeometryNodeTransform')
translate.inputs['Rotation'].default_value = (0, 0, 0.4)
lift = legacy_group.nodes.new('ShaderNodeMath')
lift.operation = 'MULTIPLY_ADD'
lift.inputs[1].default_value = 2.0
lift.inputs[2].default_value = 0.5
translation = legacy_group.nodes.new('ShaderNodeCombineXYZ')
translation.inputs['X'].default_value = 3.0
translation.inputs['Y'].default_value = -1.0
realize = legacy_group.nodes.new('GeometryNodeRealizeInstances')
switch = legacy_group.nodes.new('GeometryNodeSwitch')
switch.input_type = 'GEOMETRY'
join = legacy_group.nodes.new('GeometryNodeJoinGeometry')
for from_socket, to_socket in ((input_node.outputs['Geometry'], join.inputs[0]),
                               (input_node.outputs['Ground Z_Offset'], lift.inputs[0]),
                               (lift.outputs[0], translation.inputs['Z']),
                               (translation.outputs[0], translate.inputs['Translation']),
                               (input_node.outputs['Support Pillars'], collection_info.inputs['Collection']),
                               (collection_info.outputs[0], translate.inputs[0]),
                               (translate.outputs[0], realize.inputs[0]),
                               (translate.outputs[0], switch.inputs['False']),
                               (realize.outputs[0], switch.inputs['True']),
                               (input_node.outputs['Realize Instances'], switch.inputs['Switch']),
                               (switch.outputs[0], join.inputs[0]), (join.outputs[0], output.inputs[0])):
    legacy_group.links.new(from_socket, to_socket)

legacy_mesh = bpy.data.meshes.new('Legacy post geometry')
legacy_mesh.from_pydata([(x, y, z) for z in (0, 2) for x, y in ((-.1, -.18), (.1, -.18), (.1, .18), (-.1, .18))], [],
                       [(0, 3, 2, 1), (4, 5, 6, 7), *((i, (i+1)%4, (i+1)%4+4, i+4) for i in range(4))])
legacy_kit = bpy.data.collections.new('Legacy support kit')
legacy_part = bpy.data.objects.new('Original stock post', legacy_mesh)
legacy_part.location = (0, -20, 0.7)
legacy_kit.objects.link(legacy_part)
legacy = shell_object('Legacy shell with supports', base, [], [(0, 3, 2, 1)])
legacy.location = (11, -4, 2)
legacy.rotation_euler.z = 0.2
legacy.scale.z = 1.5
modifier = legacy.modifiers.new('Legacy support setup', 'NODES')
modifier.node_group = legacy_group
modifier.properties.inputs[kit_input.identifier]['value'] = legacy_kit
modifier.properties.inputs[realize_input.identifier]['value'] = False
modifier.properties.inputs[height_input.identifier]['value'] = 0.25
context.view_layer.update()
expected = legacy.matrix_world.to_3x3() @ Vector((3, -1, 1)) + legacy.location
assert bpy.ops.builderpro.migrate_auto_building(hide_originals=False) == {'FINISHED'}
converted = context.object
shell = converted['builderpro_source']
assert shell['builderpro_migration']['converted_supports'] == 1
assert 'support_review' not in shell['builderpro_migration']
assert modifier.properties.inputs[kit_input.identifier]['value'] == legacy_kit
assert modifier.properties.inputs[realize_input.identifier]['value'] is False
assert all(not entry.name.startswith('BuilderPro · Temporary support') for group in
           (bpy.data.objects, bpy.data.collections, bpy.data.meshes, bpy.data.materials) for entry in group)
marked = [e for e in shell.data.edges if shell.data.attributes[SUPPORT_EDGE].data[e.index].value == POST]
assert len(marked) == 1
low, high = sorted((shell.data.vertices[i].co for i in marked[0].vertices), key=lambda p: p.z)
assert (low + shell.location - expected).length < 1e-5 and near(high.z - low.z, 3)
dimensions = shell.data.attributes[SUPPORT_SIZE].data[marked[0].index].vector
assert all(near(a, b) for a, b in zip(dimensions, (0.2, 0.36, 0.6)))
assert near(min(p[2] for p in edit_role_points(converted, 'Support')), low.z)

extension.select(context, shell)
assert bpy.ops.builderpro.bind_module(slot=SUPPORT_POST_SLOT, collection_name=module_collections[SUPPORT_POST_SLOT].name) == {'FINISHED'}
extension.select(context, converted)
assert bpy.ops.builderpro.generate(shell_support_imported_size=False, shell_support_width=0.22,
                                 shell_support_depth=0.26) == {'FINISHED'}
[(point, size, angles)] = parts(converted, SUPPORT_POST_SLOT)
assert all(near(a, b) for a, b in zip(size, (0.22, 0.26, 3))) and near(angles[2], 0.6)
with TemporaryDirectory() as folder:
    path = str(Path(folder) / 'Independent support migration.blend')
    bpy.data.libraries.write(path, {converted})
    with bpy.data.libraries.load(path) as (library, _):
        assert legacy.name not in library.objects and 'Original stock post' not in library.objects
        assert legacy_group.name not in library.node_groups and legacy_kit.name not in library.collections

extension.select(context, legacy)
assert bpy.ops.builderpro.migrate_auto_building(convert_foundation=False, hide_originals=False) == {'FINISHED'}
zero_offset = context.object
assert zero_offset.location == legacy.location
assert near(min(p[2] for p in edit_role_points(zero_offset, 'Support')), 0.75)
extension.select(context, legacy)
assert bpy.ops.builderpro.migrate_auto_building(convert_supports=False, hide_originals=False) == {'FINISHED'}
assert SUPPORT_EDGE not in context.object['builderpro_source'].data.attributes
extension.unregister()
print('BuilderPro authored and legacy support checks passed')
