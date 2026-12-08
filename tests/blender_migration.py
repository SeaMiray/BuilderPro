"""Verify the local Auto-Building conversion with a synthetic modifier."""

import sys
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory

import bmesh
import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension import wall_roles
from extension.edge_modules import EDGE_MODULE, EDGE_REVIEW
from extension.foundations import FOUNDATION_BASIS, FOUNDATION_EDGE
from extension.migration import MAPPED_EDGE_WEIGHT, crease_slot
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
creases = {frozenset((0, 1)): 0.20, frozenset((1, 5)): 0.55, frozenset((6, 7)): 0.90}
old_id = bpy.data.materials.new('ID_WallA')
seed_input = group.interface.new_socket(name='Master Seed', in_out='INPUT', socket_type='NodeSocketInt')
seed_input.default_value = 732
mapping = group.interface.new_socket(name='Ledge/Pillar/Crease Mapping', in_out='INPUT', socket_type='NodeSocketFloat')
for key, data in (('ID_WallA', custom_wall), ('ID_WallB', other_wall), ('ID_RoofFlat', legacy_roof), ('ID_RoofSlope', None)):
    socket = group.interface.new_socket(name=key, in_out='INPUT', socket_type='NodeSocketMaterial')
    socket.default_value = data
for key, socket_type, value in (('Wall A Density', 'NodeSocketFloat', 0.7),
                                ('Wall A Seed', 'NodeSocketInt', 19),
                                ('Wall A Offset X', 'NodeSocketFloat', 0.25),
                                ('Wall A Offset Y', 'NodeSocketFloat', -0.1),
                                ('Wall B Snapping (Center, Bottom, Top, Left, Right)', 'NodeSocketInt', 1)):
    group.interface.new_socket(name=key, in_out='INPUT', socket_type=socket_type).default_value = value

ground_sockets = {key: group.interface.new_socket(name=key, in_out='INPUT', socket_type='NodeSocketFloat')
                  for key in ('Ground Extrusion', 'Ground Width', 'Ground Z_Offset')}


def legacy_object(name, bad_roof=False):
    mesh = bpy.data.meshes.new(name)
    corners = [(-4, -3), (4, -3), (4, 3), (-4, 3)]
    verts = [(*point, z) for z in (0, 3) for point in corners]
    if bad_roof:
        verts[-1] = (-4, 3, 3.2)
    mesh.from_pydata(verts, [], [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5),
                                 (2, 3, 7, 6), (3, 0, 4, 7)])
    mesh.attributes.new("crease_edge", 'FLOAT', 'EDGE').data.foreach_set(
        "value", [creases.get(frozenset(edge.vertices), 0.0) for edge in mesh.edges])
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
    mod.properties.inputs[mapping.identifier]['type'] = 2
    mod.properties.inputs[mapping.identifier]['attribute_name'] = "crease_edge"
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
edge_values = shell.data.attributes["crease_edge"].data
assert {frozenset(edge.vertices): round(item.value, 2) for edge, item in zip(shell.data.edges, edge_values)
        if item.value} == creases
slots_by_edge = {frozenset(edge.vertices): item.value for edge, item in
                 zip(shell.data.edges, shell.data.attributes[EDGE_MODULE].data) if item.value}
assert slots_by_edge == {frozenset((6, 7)): 56}
assert shell['builderpro_migration']['classified_edges'] == 1
assert list(shell['builderpro_migration']['review_edge_numbers']) == [
    index for index, (edge, item) in enumerate(zip(shell.data.edges, edge_values), 1)
    if item.value and frozenset(edge.vertices) not in slots_by_edge]
for family, expected in (('HORIZONTAL', [0, 9, 49, 49, 52, 53, 53]),
                         ('VERTICAL', [0, 10, 50, 50, 54, 55, 55]),
                         ('TOP', [0, 51, 51, 51, 56, 56, 56])):
    assert [crease_slot(family, value) for value in (0, 0.20, 0.25, 0.50, 0.501, 0.75, 1)] == expected
assert shell.data.uv_layers.active.name == original.data.uv_layers.active.name
assert all((a.co + shell.location - original.matrix_world @ b.co).length < 1e-5
           for a, b in zip(shell.data.vertices, original.data.vertices))
assert [tuple(v.vector) for v in shell.data.uv_layers.active.uv[:4]] == [
    tuple(v.vector) for v in reversed(original.data.uv_layers.active.uv[:4])]
assert [wall_roles.material_role(shell.data.materials[face.material_index]) for face in shell.data.polygons] == [
    None, 'ROOF_FLAT', 'WALL_A', None, 'WALL_A', 'WALL_B']
wall_a = source_layout(shell, 1)
wall_b = source_layout(shell, 2)
assert wall_a.pattern == wall_b.pattern == 'SINGLE'
assert wall_a.seed == 19 and abs(wall_a.coverage - 0.7) < 1e-6 and abs(wall_a.offset_x - 0.25) < 1e-6
assert abs(wall_a.offset_z + 0.1) < 1e-6 and wall_b.vertical == 'BOTTOM'
assert list(shell['builderpro_migration']['review_wall_slots']) == [1]  # Source has a reflected, nonuniform transform.
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert bpy.ops.builderpro.review_migrated_edges() == {'FINISHED'}
assert bpy.context.edit_object == shell and bpy.context.mode == 'EDIT_MESH'
selected = {frozenset(v.index for v in edge.verts) for edge in bmesh.from_edit_mesh(shell.data).edges if edge.select}
assert selected == creases.keys() - slots_by_edge.keys()
assert bpy.ops.builderpro.tag_shell_edge(slot='0') == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
assert EDGE_REVIEW not in shell.data.attributes
extension.select(bpy.context, building)
assert not bpy.ops.builderpro.review_migrated_edges.poll()

custom = legacy_object('Custom edge mapping')
native = custom.data.attributes["crease_edge"]
native.data.foreach_set("value", [0.0] * len(native.data))
custom.data.attributes.new("edge_choice", 'FLOAT', 'EDGE').data.foreach_set(
    "value", [0.5 if frozenset(edge.vertices) == frozenset((6, 7)) else 0.0 for edge in custom.data.edges])
custom.modifiers[0].properties.inputs[mapping.identifier]['attribute_name'] = "edge_choice"
for convert in (False, True):
    extension.select(bpy.context, custom)
    assert bpy.ops.builderpro.migrate_auto_building(convert_edges=convert, hide_originals=False) == {'FINISHED'}
    result = bpy.context.object["builderpro_source"]
    assert sum(item.value for item in result.data.attributes[MAPPED_EDGE_WEIGHT].data) == 0.5
    if convert:
        assert [item.value for item in result.data.attributes[EDGE_MODULE].data if item.value] == [51]
    else:
        assert EDGE_MODULE not in result.data.attributes and len(result["builderpro_migration"]["review_edge_numbers"]) == 1
extension.select(bpy.context, building)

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


def legacy_ground(name, offsets=((0, 0, 0),), *, closed=True, depth=0.5):
    vertices, faces = [], []
    for x, y, z in offsets:
        i = len(vertices)
        vertices.extend((x + u, y + v, z + h) for h in (0, 3) for u, v in ((0, 0), (5, 0), (5, 3), (0, 3)))
        faces.extend(tuple(k + i for k in face) for face in ((4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5),
                                                             (2, 3, 7, 6), (3, 0, 4, 7)))
        if closed:
            faces.append((i, i + 3, i + 2, i + 1))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.materials.append(bpy.data.materials.get('ID_EmptyWallA') or bpy.data.materials.new('ID_EmptyWallA'))
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    modifier = obj.modifiers.new('Ground inputs', 'NODES')
    modifier.node_group = group
    for socket, value in zip(ground_sockets.values(), (depth, 0.12, 0.25)):
        modifier.properties.inputs[socket.identifier]['value'] = value
    extension.select(bpy.context, obj)
    return obj


def close(a, b):
    return isclose(a, b, abs_tol=1e-5)


def foundation_vertices(obj):
    return {tuple(obj.data.vertices[i].co) for face in obj.data.polygons
            if obj.data.materials[face.material_index].get('builderpro_role') == 'Foundation' for i in face.vertices}


units = bpy.context.scene.unit_settings
units.system = 'METRIC'
units.scale_length = 0.5
legacy = legacy_ground('Scaled and reflected ground')
legacy.scale = (-2, 1.5, 1.25)
legacy.location = (11, -4, 2)
assert bpy.ops.builderpro.migrate_auto_building(hide_originals=False) == {'FINISHED'}
converted = bpy.context.object
base = converted['builderpro_source']
assert close(converted.location.z, 2.3125) and tuple(legacy.location) == (11, -4, 2)
assert FOUNDATION_BASIS in base and sum(item.value for item in base.data.attributes[FOUNDATION_EDGE].data) == 4
assert 'foundation_review' not in base['builderpro_migration']
settings = converted['builderpro_settings']
assert close(settings['foundation'], 0.3125) and close(settings['foundation_projection'], 0.09)
plinth = foundation_vertices(converted)
assert close(min(x for x, _, _ in plinth), -10.24) and close(max(y for _, y, _ in plinth), 4.68)
assert close(min(z for _, _, z in plinth), -0.625)
assert bpy.ops.builderpro.generate(foundation_projection=0.15) == {'FINISHED'}
plinth = foundation_vertices(converted)
assert close(min(x for x, _, _ in plinth), -10.4) and close(max(y for _, y, _ in plinth), 4.8)

extension.select(bpy.context, legacy)
assert bpy.ops.builderpro.migrate_auto_building(convert_foundation=False, hide_originals=False) == {'FINISHED'}
plain = bpy.context.object
assert tuple(plain.location) == tuple(legacy.location)
assert FOUNDATION_EDGE not in plain['builderpro_source'].data.attributes

overlap = legacy_ground('Overlapping ground', ((0, 0, 0), (3, 0.75, 0)))
assert bpy.ops.builderpro.migrate_auto_building(hide_originals=False) == {'FINISHED'}
converted = bpy.context.object
base = converted['builderpro_source']
assert len(base.data.vertices) == len(overlap.data.vertices) + 2
assert len(base.data.polygons) == len(overlap.data.polygons)
assert sum(item.value for item in base.data.attributes[FOUNDATION_EDGE].data) == 8
assert 'foundation_review' not in base['builderpro_migration']
assert bpy.ops.builderpro.generate(foundation_joint='VENTED') == {'FINISHED'}
assert any(mat.get('builderpro_role') == 'Foundation Flashing' for mat in converted.data.materials)

with TemporaryDirectory() as directory:
    path = str(Path(directory) / 'Ground-only migration.blend')
    previous = foundation_vertices(converted)
    bpy.data.libraries.write(path, {converted})
    with bpy.data.libraries.load(path) as (source, result):
        assert group.name not in source.node_groups and overlap.name not in source.objects
        result.objects = [converted.name]
    imported = result.objects[0]
    bpy.context.collection.objects.link(imported)
    bpy.context.collection.objects.link(imported['builderpro_source'])
    extension.select(bpy.context, imported)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert foundation_vertices(imported) == previous

legacy_ground('Open base', closed=False)
assert bpy.ops.builderpro.migrate_auto_building(hide_originals=False) == {'FINISHED'}
open_copy = bpy.context.object
assert FOUNDATION_EDGE not in open_copy['builderpro_source'].data.attributes
assert open_copy['builderpro_source']['builderpro_migration']['foundation_review']
assert not foundation_vertices(open_copy)

legacy_ground('Detached raised underside', ((0, 0, 0.4), (8, 0, 0.95)))
assert bpy.ops.builderpro.migrate_auto_building(hide_originals=False) == {'FINISHED'}
raised = bpy.context.object
raised_shell = raised['builderpro_source'].data
assert {i for edge, tag in zip(raised_shell.edges, raised_shell.attributes[FOUNDATION_EDGE].data)
        if tag.value for i in edge.vertices} == {0, 1, 2, 3}
assert close(min(z for _, _, z in foundation_vertices(raised)), -0.1)

legacy_ground('Disabled ground', depth=-0.25)
assert bpy.ops.builderpro.migrate_auto_building(hide_originals=False) == {'FINISHED'}
disabled = bpy.context.object
assert close(disabled.location.z, 0.25) and disabled['builderpro_settings']['foundation'] == 0
assert FOUNDATION_EDGE not in disabled['builderpro_source'].data.attributes

extension.unregister()
print('BuilderPro migration checks passed')
