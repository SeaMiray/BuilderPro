"""Verify world-space migration and effective replacement of numbered legacy parts."""

from math import isclose, radians
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock

import bpy
from mathutils import Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import extension
from extension import edge_modules, facade_kits, modules, wall_roles, workspace
from extension.wall_layout import source_layout


def fixture_box(collection, name, box, marker=None, legacy=False):
    part = facade_kits.Component()
    part.box(*box, '')
    vertices = [(x, z, -y) if legacy else (x, y, z) for x, y, z in part.vertices]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(x/scale, y/scale, z/scale) for x, y, z in vertices], [], part.faces)
    if marker:
        mesh.materials.append(marker)
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    return obj


def inputs(tree, name, kind, value):
    tree.interface.new_socket(name=name, in_out='INPUT', socket_type=kind).default_value = value


def legacy_shell():
    source_mesh = bpy.data.meshes.new('Oblique legacy walls')
    source_mesh.from_pydata([(-8, 0, 0), (0, 0, 0), (8, .95, 0), (-8, 0, 4), (0, 0, 4), (8, .95, 4)],
                           [], [(0, 1, 4, 3), (1, 2, 5, 4)])
    for mat in (id_a, id_b):
        source_mesh.materials.append(mat)
    source_mesh.polygons[1].material_index = 1
    crease = source_mesh.attributes.new(edge_modules.CREASE_EDGE, 'FLOAT', 'EDGE')
    for edge in source_mesh.edges:
        if edge.key == (1, 4):
            crease.data[edge.index].value = .4
    source = bpy.data.objects.new(source_mesh.name, source_mesh)
    context.collection.objects.link(source)
    source.rotation_euler.z = radians(31)
    source.scale = (.35, 1.8, 1.65)
    source.location = (2, -3, 5)
    modifier = source.modifiers.new('Legacy migration test', 'NODES')
    modifier.node_group = graph
    for socket in graph.interface.items_tree:
        if socket.item_type == 'SOCKET' and socket.in_out == 'INPUT' and socket.socket_type in (
                'NodeSocketMaterial', 'NodeSocketCollection', 'NodeSocketBool'):
            if socket.default_value is not None:
                modifier.properties.inputs[socket.identifier]['value'] = socket.default_value
    modifier.properties.inputs[mapping.identifier]['type'] = 2
    modifier.properties.inputs[mapping.identifier]['attribute_name'] = edge_modules.CREASE_EDGE
    return source


def slot_indices(obj, slot):
    return [i for i, item in enumerate(obj.data.attributes[modules.MODULE_SLOT].data) if item.value == slot]


def placed_collections(obj):
    return {node.inputs['Collection'].default_value for node in modules.placement_modifier(obj).node_group.nodes
            if node.type == 'COLLECTION_INFO'}


extension.register()
context = bpy.context
units = context.scene.unit_settings
units.system, units.scale_length = 'METRIC', .5
scale = units.scale_length
id_a, id_b, marker, finish = [bpy.data.materials.new(name) for name in
                                ('Legacy ID A', 'Legacy ID B', 'Embedded marker', 'Plain wall finish')]
surface = bpy.data.collections.new('Markerless legacy decor')
decor = fixture_box(surface, 'Shelf decor', (-.34, .34, -.06, 0, -.41, .41), legacy=True)
decor.location = (3, -18, 2)
opening = bpy.data.collections.new('Legacy opening kit')
opening.instance_offset = (-6, -17, 1)
frame = fixture_box(opening, 'Shelf frame', (-.44, .44, -.025, .073, -.48, .48), legacy=True)
cut = fixture_box(opening, 'Shelf cutter', (-.42, .42, -.23, .26, -.46, .46), marker, legacy=True)
frame.location = cut.location = opening.instance_offset

graph = bpy.data.node_groups.new('Synthetic Auto-Building settings', 'GeometryNodeTree')
graph.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
graph.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
graph.links.new(graph.nodes.new('NodeGroupInput').outputs['Geometry'], graph.nodes.new('NodeGroupOutput').inputs['Geometry'])
mapping = graph.interface.new_socket(name='Ledge/Pillar/Crease Mapping', in_out='INPUT', socket_type='NodeSocketFloat')
for label, value in (('ID_WallA', id_a), ('ID_WallB', id_b), ('ID_Boolean', marker),
                     ('ID_RoofFlat', None), ('ID_RoofSlope', None), ('Shader Empty Wall A', finish)):
    inputs(graph, label, 'NodeSocketMaterial', value)
for label, kit in (('Wall A Collection', surface), ('Wall B', opening), ('Modular Parts', surface)):
    inputs(graph, label, 'NodeSocketCollection', kit)
inputs(graph, 'Wall A Use Boolean ?', 'NodeSocketBool', False)
inputs(graph, 'Wall B Use Boolean ?', 'NodeSocketBool', True)

original = legacy_shell()
extension.select(context, original)
context.view_layer.update()
matrix_before = original.matrix_world.copy()
vertices_before = [v.co.copy() for v in original.data.vertices]
materials_before = tuple(original.data.materials)
assert bpy.ops.builderpro.migrate_auto_building(reuse_wall_kits=True, hide_originals=False, convert_supports=False,
                                               convert_interiors=False, gutters=False) == {'FINISHED'}
result = context.object
shell = result['builderpro_source']
assert original.matrix_world == matrix_before and [v.co for v in original.data.vertices] == vertices_before
assert tuple(original.data.materials) == materials_before and original.modifiers[0].node_group == graph
assert not original.hide_get() and original.data.attributes.get(edge_modules.EDGE_MODULE) is None
assert (decor.location - Vector((3, -18, 2))).length < .001
converted_edge, = [edge for edge, tag in zip(shell.data.edges, shell.data.attributes[edge_modules.EDGE_MODULE].data)
                   if tag.value == 50]
assert converted_edge.key == (1, 4)
assert abs((shell.data.vertices[4].co - shell.data.vertices[1].co).length*scale - 4*1.65*scale) <= .001
assert (original.data.polygons[0].normal.dot(original.data.polygons[1].normal) > .95
        and shell.data.polygons[0].normal.dot(shell.data.polygons[1].normal) < .95)
assert [wall_roles.material_role(shell.data.materials[face.material_index]) for face in shell.data.polygons] == ['WALL_A', 'WALL_B']
assert shell[wall_roles.finish_key('BASE_A')] == finish
assert source_layout(shell, 1).mounting == 'SURFACE' and shell.get(modules.cutter_material_key(1)) is None
assert source_layout(shell, 2).mounting == 'OPENING' and shell[modules.cutter_material_key(2)] == marker
assert {surface, opening} <= placed_collections(result)
assert len(slot_indices(result, 1)) == len(slot_indices(result, 2)) == 1
assert 'Modular Parts' in shell['builderpro_migration']['review_components']
width = (matrix_before.to_3x3() @ Vector((8, .95, 0)).normalized()).length*.84
opening_layout = source_layout(shell, 2)
assert isclose(opening_layout.opening_width, width, abs_tol=.001)
assert isclose(opening_layout.opening_height, .92*1.65, abs_tol=.001)
assert sum(face.material_index == result.data.materials.find(finish.name) for face in result.data.polygons) >= 2

# The imported roles remain authoritative if a newer file omits the legacy numeric face tags.
for name in (modules.FACE_ROLE, modules.ROOF_ROLE):
    shell.data.attributes.remove(shell.data.attributes[name])
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert len(slot_indices(result, 1)) == len(slot_indices(result, 2)) == 1
assert any(mat and mat.get('builderpro_role') == 'Reveal' for mat in result.data.materials)
layout = MagicMock()
workspace.BUILDERPRO_PT_legacy.draw(SimpleNamespace(layout=layout), context)
assert {kwargs['text'].split()[0] for _, kwargs in layout.column.return_value.operator.call_args_list} == {'9', '10', '49', '50', '51'}
assert layout.box.return_value.label.call_count >= 2

# After tilting enough to invalidate the world-vertical family, keep the crease as a review item.
tilted = legacy_shell()
tilted.rotation_euler.x = radians(20)
extension.select(context, tilted)
assert bpy.ops.builderpro.migrate_auto_building(hide_originals=False, convert_supports=False,
                                               convert_interiors=False, gutters=False) == {'FINISHED'}
tilted_shell = context.object['builderpro_source']
assert edge_modules.EDGE_MODULE not in tilted_shell.data.attributes
assert len(tilted_shell['builderpro_migration']['review_edge_numbers']) == 1
assert source_layout(tilted_shell, 1).mounting == 'SURFACE'

base = dict(style='GABLE', floors=2, bay_width=2.95, window_width=1.25, seed=7)
cases = (
    dict(frontage='HOUSE', era_details='SHOWA'),
    dict(frontage='HOUSE', era_details='HEISEI'),
    dict(frontage='SHOP', era_details='SHOWA', street_style='TATSUNO'),
    dict(frontage='SHOP', era_details='HEISEI'),
    dict(frontage='APARTMENT', era_details='HEISEI', seed=0),
)
seen = set()
for index, settings in enumerate(cases):
    plot = extension.create_footprint(context.collection, (26*index, 20, 0), 12, 8, scale)
    extension.select(context, plot)
    initial = {}
    for slot in range(15, 27):
        kit = bpy.data.collections.new(f'Legacy numbered kit {index} {slot}')
        fixture_box(kit, kit.name, (-.41, .41, -.08, .02, -.55, .55))
        assert bpy.ops.builderpro.bind_module(slot=slot, collection_name=kit.name) == {'FINISHED'}
        initial[slot] = kit
    assert bpy.ops.builderpro.generate(**(base | settings)) == {'FINISHED'}
    building = context.object
    used = {slot: slot_indices(building, slot) for slot in initial}
    used = {slot: positions for slot, positions in used.items() if positions}
    assert used and all(initial[slot] in placed_collections(building) for slot in used)
    if index == 0:
        assert {15, 16, 17, 23} <= used.keys()
    seen.update(used)
    extension.select(context, plot)
    replacements = {}
    for slot in used:
        kit = bpy.data.collections.new(f'Replacement kit {index} {slot}')
        replacements[slot] = fixture_box(kit, kit.name, (-.35, .41, -.065, .04, -.54, .61))
        assert bpy.ops.builderpro.bind_module(slot=slot, collection_name=kit.name) == {'FINISHED'}
    extension.select(context, building)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    context.view_layer.update()
    visible = {instance.object.original for instance in context.evaluated_depsgraph_get().object_instances
               if instance.is_instance and instance.parent and instance.parent.original == building}
    assert set(replacements.values()) <= visible
    assert all(initial[slot] not in placed_collections(building) for slot in used)
assert seen == set(range(15, 27)), set(range(15, 27)) - seen

roof_data = bpy.data.meshes.new('Legacy pitched roof')
roof_data.from_pydata([(-4, -2.5, 2.7), (4, -2.5, 2.7), (4, 2.5, 2.7), (-4, 2.5, 2.7),
                       (-4, 0, 4.2), (4, 0, 4.2)], [], [(0, 1, 5, 4), (4, 5, 2, 3)])
roof_data.attributes.new(modules.ROOF_ROLE, 'INT', 'FACE').data.foreach_set('value', [1, 1])
roof = bpy.data.objects.new(roof_data.name, roof_data)
context.collection.objects.link(roof)
extension.select(context, roof)
for slot in (15, 16):
    assert bpy.ops.builderpro.bind_module(slot=slot, collection_name=initial[slot].name) == {'FINISHED'}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert all(slot_indices(context.object, slot) for slot in (15, 16))
assert {initial[15], initial[16]} <= placed_collections(context.object)

with TemporaryDirectory() as folder:
    filename = str(Path(folder) / 'Legacy slots.blend')
    name = result.name
    bpy.ops.wm.save_as_mainfile(filepath=filename)
    bpy.ops.wm.open_mainfile(filepath=filename)
    result = bpy.data.objects[name]
    context = bpy.context
    extension.select(context, result)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert source_layout(result['builderpro_source'], 1).mounting == 'SURFACE'
    assert len(slot_indices(result, 1)) == len(slot_indices(result, 2)) == 1

extension.unregister()
print('BuilderPro world edge classification, role materials, markerless surface mounting and slots 15–26 passed')
