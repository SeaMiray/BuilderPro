"""Verify editable floor outlines, imported slab levels and variant furniture."""

import sys
from collections import Counter
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory

import bmesh
import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.interiors import FLOOR_GUIDE
from extension.modules import MODULE_SLOT, MODULE_VARIANT
from extension.partitions import PARTITION_DIMENSIONS, PARTITION_GUIDE


extension.register()
context = bpy.context


def mesh_object(name, vertices, edges, faces, collection=None):
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, edges, faces)
    obj = bpy.data.objects.new(name, data)
    if collection is not None:
        collection.objects.link(obj)
    return obj


def floor_tops(building):
    areas = {}
    for face in building.data.polygons:
        mat = building.data.materials[face.material_index]
        if mat and mat.get('builderpro_role') == 'Floor' and face.normal.z > .99:
            level = round(face.center.z, 3)
            areas[level] = areas.get(level, 0) + face.area
    return areas


upper = [(-4, -4), (4, -4), (4, 4), (-4, 4)]
void = [(-1, -1), (1, -1), (1, 1), (-1, 1)]
lower = [(-3, -3), (3, -3), (3, 3), (-3, 3)]
loops = [(0.22, lower), (3.07, upper), (3.07, void)]
verts = [(*xy, z) for z, boundary in loops for xy in boundary]
ends = [(i + j, i + (j + 1) % 4) for i in range(0, len(verts), 4) for j in range(4)]
source = mesh_object('Split levels with an opening', verts, ends, [], context.collection)
extension.select(context, source)
context.tool_settings.mesh_select_mode = (False, True, False)
assert bpy.ops.object.mode_set(mode='EDIT') == {'FINISHED'}
assert bpy.ops.mesh.select_all(action='SELECT') == {'FINISHED'}
assert bpy.ops.builderpro.tag_floor_guides() == {'FINISHED'}
assert bpy.ops.object.mode_set(mode='OBJECT') == {'FINISHED'}

furniture = bpy.data.collections.new('Separate furniture units')
for name, width in (('Furniture 1', .25), ('Furniture 2', .36), ('Furniture 3 oversized', 25)):
    obj = mesh_object(name, [(-width, -.25, 0), (width, -.25, 0), (width, .25, .62), (-width, .25, .62)],
                      [], [(0, 1, 2, 3)], furniture)
    obj.location = (20, -20, 10)
assert bpy.ops.builderpro.bind_module(slot=14, collection_name=furniture.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(auto_interior=True, interior_slab_thickness=.16, interior_pick_variants=True,
                                 interior_detail_spacing=1.10, interior_seed=19) == {'FINISHED'}
building = context.object
areas = floor_tops(building)
assert areas.keys() == {0.22, 3.07}
assert isclose(areas[0.22], 36, abs_tol=1e-5) and isclose(areas[3.07], 60, abs_tol=1e-5)


def furniture_layout():
    mesh = building.data
    return {tuple(mesh.vertices[i].co): mesh.attributes[MODULE_VARIANT].data[i].value
            for i, slot in enumerate(mesh.attributes[MODULE_SLOT].data) if slot.value == 14}


placed = furniture_layout()
assert len(placed) > 20 and Counter(placed.values()).keys() == {0, 1}
assert all((abs(x) > 1 or abs(y) > 1) for x, y, z in placed if z > 3)
assert bpy.ops.builderpro.generate() == {'FINISHED'} and furniture_layout() == placed
assert bpy.ops.builderpro.generate(interior_seed=20) == {'FINISHED'} and furniture_layout() != placed
assert bpy.ops.builderpro.generate(interior_detail_spacing=1.8) == {'FINISHED'}
assert len(furniture_layout()) < len(placed)
assert bpy.ops.builderpro.bake() == {'FINISHED'}
baked = context.object
assert max(abs(v.co.x) for v in baked.data.vertices) < 4.01
assert max(abs(v.co.y) for v in baked.data.vertices) < 4.01

extension.select(context, source)
assert bpy.ops.object.mode_set(mode='EDIT') == {'FINISHED'}
edit = bmesh.from_edit_mesh(source.data)
for vert in edit.verts:
    if vert.co.z > 3:
        vert.co.z += .37
bmesh.update_edit_mesh(source.data)
assert bpy.ops.object.mode_set(mode='OBJECT') == {'FINISHED'}
extension.select(context, building)
assert bpy.ops.builderpro.generate() == {'FINISHED'} and set(floor_tops(building)) == {0.22, 3.44}

legacy_floors_vertices, legacy_floors_faces = [], []
for size, z in ((3, .05), (2.7, 2.63)):
    base = len(legacy_floors_vertices)
    legacy_floors_vertices.extend((x, y, plane) for plane in (z - .18, z)
                                  for x, y in ((-size, -size), (size, -size), (size, size), (-size, size)))
    legacy_floors_faces.extend(tuple(base + k for k in f) for f in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
                                                                  (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)))
legacy_floor_model = mesh_object('Fixture floor output', legacy_floors_vertices, [], legacy_floors_faces, context.collection)
wall_vertices, wall_faces = [], []
for x0, x1, y0, y1 in ((-2, 0, -.09, .09), (0, 2, -.09, .09), (-2, 2, 2.99, 3.17)):
    base = len(wall_vertices)
    wall_vertices.extend((x, y, z) for z in (-.13, 2.40) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)))
    wall_faces.extend(tuple(base + k for k in f) for f in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
                                                         (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)))
legacy_wall_model = mesh_object('Fixture wall output', wall_vertices, [], wall_faces, context.collection)
legacy = mesh_object('Legacy open shell', [(-5, -4, 0), (5, -4, 0), (5, -4, 5.4), (-5, -4, 5.4)],
                     [], [(0, 1, 2, 3)], context.collection)
legacy.location = (12, -7, 4)
legacy_group = bpy.data.node_groups.new('Legacy interior fixture', 'GeometryNodeTree')
for socket in ('ID_WallA', 'ID_RoofFlat', 'ID_RoofSlope', 'Shader Interior Floor', 'Shader Interior Walls'):
    legacy_group.interface.new_socket(name=socket, in_out='INPUT', socket_type='NodeSocketMaterial')
legacy_group.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
legacy_group.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
values = {'Interior': (True, 'Bool'), 'Interior Dressing': (furniture, 'Collection'),
          'Dressing Density Distance Min': (1.5, 'Float'), 'Dressing Density Distance Max': (.2, 'Float'),
          'Dressing Seed': (41, 'Int'), 'Ground Z_Offset': (.35, 'Float'), 'Interior Wall Thickness': (.08, 'Float')}
for name, (value, type_name) in values.items():
    legacy_group.interface.new_socket(name=name, in_out='INPUT', socket_type='NodeSocket' + type_name).default_value = value
inputs = legacy_group.nodes.new('NodeGroupInput')
outputs = legacy_group.nodes.new('NodeGroupOutput')
floor_source = legacy_group.nodes.new('GeometryNodeObjectInfo')
floor_source.inputs['Object'].default_value = legacy_floor_model
move = legacy_group.nodes.new('GeometryNodeTransform')
direction = legacy_group.nodes.new('ShaderNodeCombineXYZ')
mark = legacy_group.nodes.new('GeometryNodeSetMaterial')
join = legacy_group.nodes.new('GeometryNodeJoinGeometry')
for first, second in ((inputs.outputs['Ground Z_Offset'], direction.inputs['Z']),
                      (direction.outputs[0], move.inputs['Translation']), (floor_source.outputs['Geometry'], move.inputs[0]),
                      (move.outputs[0], mark.inputs['Geometry']), (inputs.outputs['Shader Interior Floor'], mark.inputs['Material']),
                      (mark.outputs[0], join.inputs[0]), (inputs.outputs['Geometry'], join.inputs[0]),
                      (join.outputs[0], outputs.inputs[0])):
    legacy_group.links.new(first, second)
wall_source = legacy_group.nodes.new('GeometryNodeObjectInfo')
wall_source.inputs['Object'].default_value = legacy_wall_model
wall_move = legacy_group.nodes.new('GeometryNodeTransform')
wall_mark = legacy_group.nodes.new('GeometryNodeSetMaterial')
for first, second in ((direction.outputs[0], wall_move.inputs['Translation']),
                      (wall_source.outputs['Geometry'], wall_move.inputs[0]),
                      (wall_move.outputs[0], wall_mark.inputs['Geometry']),
                      (inputs.outputs['Shader Interior Walls'], wall_mark.inputs['Material']),
                      (wall_mark.outputs[0], join.inputs[0])):
    legacy_group.links.new(first, second)
modifier = legacy.modifiers.new('Legacy interior controls', 'NODES')
modifier.node_group = legacy_group
for item in legacy_group.interface.items_tree:
    if item.item_type == 'SOCKET' and item.name in values:
        modifier.properties.inputs[item.identifier]['value'] = values[item.name][0]
extension.select(context, legacy)
assert bpy.ops.builderpro.migrate_auto_building(hide_originals=False) == {'FINISHED'}
converted = context.object
shell = converted['builderpro_source']
assert shell['builderpro_migration']['converted_floor_levels'] == 2
assert shell['builderpro_migration']['converted_partitions'] == 1
partition, = [edge for edge in shell.data.edges if shell.data.attributes[PARTITION_GUIDE].data[edge.index].value]
assert {round(shell.data.vertices[i].co.x, 3) for i in partition.vertices} == {-2, 2}
width, height, _ = shell.data.attributes[PARTITION_DIMENSIONS].data[partition.index].vector
assert isclose(width, .18, abs_tol=1e-6) and isclose(height, 2.35, abs_tol=1e-6)
assert shell['builderpro_migration']['interior_dressing']
assert FLOOR_GUIDE in shell.data.attributes and len(shell.data.polygons) == 1
settings = converted['builderpro_settings']
assert settings['interior_pick_variants'] and settings['interior_seed'] == 41
assert isclose(settings['interior_density_min'], .45, abs_tol=1e-6)
assert isclose(settings['interior_slab_thickness'], .18, abs_tol=1e-6)
assert isclose(converted.location.z, 4.35, abs_tol=1e-5) and set(floor_tops(converted)) == {.05, 2.63}
assert all(not mat.name.startswith('BuilderPro · Temporary floor marker') for mat in bpy.data.materials)
assert bpy.ops.builderpro.generate(interior_slab_thickness=.26, partition_imported_dimensions=False,
                                 partition_thickness=.12) == {'FINISHED'}
assert set(floor_tops(converted)) == {.05, 2.63}
walls = {round(converted.data.vertices[i].co.y, 4) for polygon in converted.data.polygons
         if (material := converted.data.materials[polygon.material_index]) and material.get('builderpro_role') == 'Partition'
         for i in polygon.vertices}
assert walls == {-.06, .06}
with TemporaryDirectory() as folder:
    path = str(Path(folder) / 'Independent interior migration.blend')
    bpy.data.libraries.write(path, {converted})
    with bpy.data.libraries.load(path) as (library, result):
        assert legacy_group.name not in library.node_groups and floor_source.inputs['Object'].default_value.name not in library.objects
        assert legacy_wall_model.name not in library.objects
        assert furniture.name not in library.collections
        result.objects = [converted.name]
    imported = result.objects[0]
    context.collection.objects.link(imported)
    context.collection.objects.link(imported['builderpro_source'])
    extension.select(context, imported)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert floor_tops(imported) == floor_tops(converted)

extension.select(context, legacy)
assert bpy.ops.builderpro.migrate_auto_building(convert_interiors=False, hide_originals=False) == {'FINISHED'}
assert not floor_tops(context.object)

extension.unregister()
print('BuilderPro guided floors and interior migration checks passed')
