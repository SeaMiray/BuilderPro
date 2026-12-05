"""Verify the local Auto-Building conversion with a synthetic modifier."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.shell import openings_for_face
from extension.wall_layout import WallLayout, layout_key, source_layout


extension.register()
group = bpy.data.node_groups.new('Legacy interface fixture', 'GeometryNodeTree')
group.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
group.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
group.links.new(group.nodes.new('NodeGroupInput').outputs['Geometry'], group.nodes.new('NodeGroupOutput').inputs['Geometry'])
custom_wall = bpy.data.materials.new('Custom wall marker')
other_wall = bpy.data.materials.new('Other wall marker')
legacy_roof = bpy.data.materials.new('Custom roof marker')
old_id = bpy.data.materials.new('ID_WallA')
seed_input = group.interface.new_socket(name='Master Seed', in_out='INPUT', socket_type='NodeSocketInt')
seed_input.default_value = 732
for key, data in (('ID_WallA', custom_wall), ('ID_WallB', other_wall), ('ID_RoofFlat', legacy_roof), ('ID_RoofSlope', None)):
    socket = group.interface.new_socket(name=key, in_out='INPUT', socket_type='NodeSocketMaterial')
    socket.default_value = data
for key, socket_type, value in (('Wall A Density', 'NodeSocketFloat', 0.7),
                                ('Wall A Seed', 'NodeSocketInt', 19),
                                ('Wall A Offset X', 'NodeSocketFloat', 0.25),
                                ('Wall A Offset Y', 'NodeSocketFloat', -0.1),
                                ('Wall B Snapping (Center, Bottom, Top, Left, Right)', 'NodeSocketInt', 1)):
    group.interface.new_socket(name=key, in_out='INPUT', socket_type=socket_type).default_value = value


def legacy_object(name, bad_roof=False):
    mesh = bpy.data.meshes.new(name)
    corners = [(-4, -3), (4, -3), (4, 3), (-4, 3)]
    verts = [(*point, z) for z in (0, 3) for point in corners]
    if bad_roof:
        verts[-1] = (-4, 3, 3.2)
    mesh.from_pydata(verts, [], [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5),
                                 (2, 3, 7, 6), (3, 0, 4, 7)])
    for data in (old_id, custom_wall, legacy_roof, other_wall):
        mesh.materials.append(data)
    mesh.polygons.foreach_set('material_index', [0, 2, 1, 0, 1, 3])
    for layer_index in range(2):
        uv = mesh.uv_layers.new(name=f'Test UV {layer_index}')
        for i, value in enumerate(uv.uv):
            value.vector = (i / 32, layer_index / 4)
    mesh.uv_layers.active_index = 1
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    mod = obj.modifiers.new('Legacy building', 'NODES')
    mod.node_group = group
    for socket in group.interface.items_tree:
        if socket.item_type == 'SOCKET' and socket.socket_type == 'NodeSocketMaterial' and socket.default_value:
            mod.properties.inputs[socket.identifier]['value'] = socket.default_value
    return obj


original = legacy_object('Legacy building')
original.scale.x = -1.2
original.location = (7, 4, 2)
invalid = legacy_object('Z invalid building', bad_roof=True)
extension.select(bpy.context, original)
invalid.select_set(True)
before = set(bpy.data.objects)
before_meshes = set(bpy.data.meshes)
try:
    bpy.ops.builderpro.migrate_auto_building()
except RuntimeError as error:
    assert 'planar' in str(error)
else:
    raise AssertionError('A non-planar roof was accepted')
assert set(bpy.data.objects) == before and set(bpy.data.meshes) == before_meshes
assert not original.hide_get() and not original.hide_render

invalid.select_set(False)
assert bpy.ops.builderpro.migrate_auto_building(sash='TIMBER') == {'FINISHED'}
building = bpy.context.object
shell = building['builderpro_source']
assert original.hide_get() and original.hide_render and original.modifiers[0].node_group == group
assert len(shell.modifiers) == 0 and shell.hide_get() and shell.hide_render
assert building['builderpro_settings']['seed'] == 732
assert tuple(building.location) == tuple(original.location)
assert [item.value for item in shell.data.attributes[extension.modules.FACE_ROLE].data] == [0, 0, 1, 0, 1, 2]
assert [item.value for item in shell.data.attributes[extension.modules.ROOF_ROLE].data] == [0, 1, 0, 0, 0, 0]
assert list(shell['builderpro_migration']['review_face_numbers']) == [1, 4]
assert shell.data.uv_layers.active.name == original.data.uv_layers.active.name
assert all((a.co + shell.location - original.matrix_world @ b.co).length < 1e-5
           for a, b in zip(shell.data.vertices, original.data.vertices))
assert [tuple(v.vector) for v in shell.data.uv_layers.active.uv[:4]] == [
    tuple(v.vector) for v in reversed(original.data.uv_layers.active.uv[:4])]
assert all(material.get('builderpro_role') for material in shell.data.materials)
wall_a = source_layout(shell, 1)
wall_b = source_layout(shell, 2)
assert wall_a.pattern == wall_b.pattern == 'SINGLE'
assert wall_a.seed == 19 and abs(wall_a.coverage - 0.7) < 1e-6 and abs(wall_a.offset_x - 0.25) < 1e-6
assert abs(wall_a.offset_z + 0.1) < 1e-6 and wall_b.vertical == 'BOTTOM'
assert list(shell['builderpro_migration']['review_wall_slots']) == [1]  # Source has a reflected, nonuniform transform.
assert bpy.ops.builderpro.generate() == {'FINISHED'}

boundary = [(0, 0), (8, 0), (8, 5), (0, 5)]
profile = [(-0.6, -0.7), (0.6, -0.7), (0.6, 0.7), (-0.6, 0.7)]
single = list(openings_for_face(boundary, profile, 2.7, 2.9,
                                WallLayout(pattern='SINGLE', vertical='TOP', offset_x=0.25, offset_z=-0.10)))
assert len(single) == 1 and abs(single[0][0][0] - 4.25) < 1e-6 and abs(single[0][0][1] - 4.12) < 1e-6
for side, expected in (('LEFT', 0.68), ('RIGHT', 7.32)):
    aligned = list(openings_for_face(boundary, profile, 2.7, 2.9, WallLayout(pattern='SINGLE', horizontal=side)))
    assert len(aligned) == 1 and abs(aligned[0][0][0] - expected) < 1e-6
grid = WallLayout(spacing_x=2, spacing_z=2, coverage=0.5, seed=42)
assert list(openings_for_face(boundary, profile, 2.7, 2.9, grid)) == list(openings_for_face(boundary, profile, 2.7, 2.9, grid))
assert 0 < len(list(openings_for_face(boundary, profile, 2.7, 2.9, grid))) < 8
assert not list(openings_for_face(boundary, profile, 2.7, 2.9, WallLayout(pattern='SINGLE', offset_x=8)))

def anchors(slot):
    attr = building.data.attributes[extension.modules.MODULE_SLOT].data
    return [tuple(building.data.vertices[i].co) for i, item in enumerate(attr) if item.value == slot]


before_b = anchors(2)
assert len(before_b) == 1
assert bpy.ops.builderpro.wall_layout(slot=1, pattern='GRID', spacing_x=2, coverage=1) == {'FINISHED'}
assert len(anchors(1)) > 2 and anchors(2) == before_b
assert bpy.ops.builderpro.wall_layout(slot=2, mounting='SURFACE', pattern='SINGLE', horizontal='RIGHT') == {'FINISHED'}
assert len(anchors(2)) == 1 and abs(anchors(2)[0][0] - 4.8) < 1e-6
mesh = building.data
assert sum(all(abs(mesh.vertices[i].co.x - 4.8) < 1e-6 for i in face.vertices) for face in mesh.polygons) == 1
assert bpy.ops.builderpro.wall_layout(slot=2, coverage=0) == {'FINISHED'}
assert not anchors(2) and anchors(1)
assert bpy.ops.builderpro.wall_layout(slot=2, inherit=True) == {'FINISHED'}
assert layout_key(2) not in shell and anchors(2)

with TemporaryDirectory() as directory:
    path = str(Path(directory) / 'independent.blend')
    bpy.data.libraries.write(path, {building})
    with bpy.data.libraries.load(path) as (source, result):
        assert set(source.objects) == {shell.name, building.name, 'BuilderPro · Timber sliding sash'}
        assert group.name not in source.node_groups
        assert old_id.name not in source.materials and custom_wall.name not in source.materials
        result.objects = [building.name]
    imported = result.objects[0]
    bpy.context.collection.objects.link(imported)
    bpy.context.collection.objects.link(imported['builderpro_source'])
    extension.select(bpy.context, imported)
    assert source_layout(imported['builderpro_source'], 1).spacing_x == 2
    assert bpy.ops.builderpro.generate() == {'FINISHED'}

extension.unregister()
print('BuilderPro migration checks passed')
