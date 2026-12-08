"""Verify the four starter routes and use their parts in a real assembly."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import extension
from extension import assembly_preview, edge_modules, modules, starter_templates, wall_roles, workspace
from extension.construction_methods import METHOD_KEYS, defaults_for


def assert_uv(mesh):
    assert len(mesh.polygons) > 0
    layer = mesh.uv_layers['UVMap']
    assert len(layer.uv) == len(mesh.loops)
    assert any(loop.vector.length > 0 for loop in layer.uv)
    assert all(face.area > 0 for face in mesh.polygons)


def select_edge(source, test):
    context.tool_settings.mesh_select_mode = (False, True, False)
    bpy.ops.mesh.select_all(action='DESELECT')
    editable = bmesh.from_edit_mesh(source.data)
    next(edge for edge in editable.edges if all(test(v.co) for v in edge.verts)).select_set(True)
    bmesh.update_edit_mesh(source.data, loop_triangles=False, destructive=False)


def run_starters(buttons):
    result = {}
    for idname, properties in buttons:
        assert idname == 'builderpro.add_starter'
        before = set(context.scene.collection.children)
        assert bpy.ops.builderpro.add_starter(kind=properties.kind) == {'FINISHED'}
        root, = set(context.scene.collection.children) - before
        assert root[starter_templates.KIND] == properties.kind and root[starter_templates.OWNER]
        result[properties.kind] = root
        assert set(context.selected_objects) == previous_selection and context.object == original
        assert set(other.objects) == other_objects
        assert all(obj.library is None for obj in root.all_objects)
    return result


extension.register()
context = bpy.context
current = context.scene
current.unit_settings.system = 'METRIC'
current.unit_settings.scale_length = scale = .5
current.cursor.location = cursor = Vector((4.25, -9.75, 2.5))

# Run from an active collection shared by two scenes and put a user-owned name in the way.
shared = bpy.data.collections.new("BuilderPro · Starter shell")
current.collection.children.link(shared)
other = bpy.data.scenes.new('Unaffected scene')
other.collection.children.link(shared)
original = bpy.data.objects['Cube']
shared.objects.link(original)
original['user data'] = 'keep'
bpy.data.objects['Camera'].select_set(True)
context.view_layer.active_layer_collection = context.view_layer.layer_collection.children[shared.name]
previous_selection = set(context.selected_objects)
original_matrix = original.matrix_world.copy()
original_points = [v.co.copy() for v in original.data.vertices]
other_objects = set(other.objects)

# Route through the Phase 7 Setup drawing and pass its actual operator properties to Blender.
layout = MagicMock()
buttons = []


def record_button(idname, **_):
    properties = SimpleNamespace()
    buttons.append((idname, properties))
    return properties


layout.box.return_value.operator.side_effect = record_button
workspace.BUILDERPRO_PT_setup.draw(SimpleNamespace(layout=layout), context)
assert {props.kind for _, props in buttons} == {'SHELL', 'METHODS', 'ORIENTATION', 'PARTS'} and len(buttons) == 4
roots = run_starters(buttons)
shell, = roots['SHELL'].objects
assert (shell.location - cursor).length < 1e-6
assert {wall_roles.material_role(mat) for mat in shell.data.materials if mat} == set(wall_roles.ROLE_LABELS)
assignments = wall_roles.face_assignments(shell)
assert [(face.normal.y, assignment.slot) for face, assignment in zip(shell.data.polygons, assignments)
        if assignment.slot] == [(-1.0, 1)]
assert sum(assignment.roof for assignment in assignments) == 1
assert_uv(shell.data)
assert all(abs((max(v.co[i] for v in shell.data.vertices) - min(v.co[i] for v in shell.data.vertices)) * scale
               - length) < 1e-6 for i, length in enumerate((6, 4, 3)))

models = {obj['builderpro_settings']['construction_method']: obj for obj in roots['METHODS'].objects
          if 'builderpro_source' in obj}
assert set(models) == set(METHOD_KEYS)
assert len([obj for obj in roots['METHODS'].objects if obj.type == 'FONT']) == 6
assert len({len(obj.data.polygons) for obj in models.values()}) == 6
for method, model in models.items():
    profile = defaults_for(method, 'HEISEI')
    settings = model['builderpro_settings']
    assert all(settings[key] == profile[key] for key in ('era', 'style', 'street_finish', 'roof_cover', 'soffit_mode'))
    assert model['builderpro_source'] in tuple(roots['METHODS'].objects)
    assert modules.placement_modifier(model) is not None
    assert_uv(model.data)

checker = roots['ORIENTATION']
directions = {'+X': Vector((1, 0, 0)), '−Y': Vector((0, -1, 0)), '+Z': Vector((0, 0, 1))}
assert len([obj for obj in checker.objects if obj.type == 'FONT' and '1 m' in obj.data.body]) == 3
for obj in checker.objects:
    if obj.type == 'MESH':
        direction = directions.pop(obj[starter_templates.KIND])
        points = [(obj.location - cursor + vertex.co) * scale for vertex in obj.data.vertices]
        tip = max(points, key=direction.dot)
        assert (tip - direction).length < 1e-6 and abs(min(map(direction.dot, points))) < 1e-6
        assert_uv(obj.data)
assert not directions

part_root = roots['PARTS']
parts = {child[starter_templates.KIND]: child for child in part_root.children}
assert set(parts) == {'WINDOW', 'DOOR', 'TILE', 'TRIM'}
for part in parts.values():
    assert part[starter_templates.OWNER] == part_root[starter_templates.OWNER]
    obj, = part.objects
    assert (obj.location - part.instance_offset).length < 1e-6
    assert_uv(obj.data)
door = parts['DOOR'].objects[0]
assert abs(min(v.co.z for v in door.data.vertices)) < 1e-6
assert abs(max(v.co.z for v in door.data.vertices)*scale - 2.1) < 1e-6
profiles = {obj.get(starter_templates.KIND): obj for obj in part_root.objects if starter_templates.KIND in obj}
curve = profiles['PROFILE_CURVE'].data
spline, = curve.splines
assert curve.dimensions == '2D' and spline.use_cyclic_u and len(spline.points) >= 4
profile = profiles['PROFILE_MESH']
assert [tuple(p.co[:3]) for p in spline.points] == [tuple(v.co) for v in profile.data.vertices]
assert edge_modules.check_profile(profile, scale, edge_modules.HORIZONTAL_TRIMS[0], 'XY')[0]
assert_uv(profile.data)

objects_before = {obj: (obj.name, obj.matrix_world.copy(), obj.data) for obj in current.objects}
current.cursor.location.x += 80
second = run_starters(buttons)
owners = {root[starter_templates.OWNER] for root in (*roots.values(), *second.values())}
assert len(owners) == 8
assert all((obj.name, obj.matrix_world, obj.data) == state for obj, state in objects_before.items())
assert bpy.data.collections[shared.name] == shared and original['user data'] == 'keep'
assert original.matrix_world == original_matrix and [v.co for v in original.data.vertices] == original_points

# Use Phase 7 Walls and Trims on the first shell with live preview enabled.
context.view_layer.active_layer_collection = context.view_layer.layer_collection.children[roots['SHELL'].name]
extension.select(context, shell)
preview = assembly_preview.AssemblyPreview(context, shell, None)
assembly_preview.ACTIVE = preview
preview.begin(context)
assert preview.error == '' and context.edit_object == shell
display = preview.display
window = parts['WINDOW']
marker = window[starter_templates.CUTTER_MATERIAL]
assert bpy.ops.builderpro.wall_workspace(role='WALL_A', collection_name=window.name, origin='MODULE',
                                       cutter_material_name=marker.name) == {'FINISHED'}
assert preview.refresh(context) and preview.display == display
assert shell.get(modules.collection_key(1)) is None
assert any(material and material.get('builderpro_role') == 'Reveal' for material in display.data.materials)
tree = BVHTree.FromPolygons([v.co for v in display.data.vertices], [p.vertices[:] for p in display.data.polygons])
direction = (0, 1, 0)
assert tree.ray_cast((0, -5, 3), direction, 2)[0] is None
assert tree.ray_cast((2, -5, 3), direction, 2)[0] is not None

first, second_channel = edge_modules.HORIZONTAL_TRIMS[:2]
select_edge(shell, lambda p: p.y == -4 and p.z == 6)
assert bpy.ops.builderpro.set_trim_channel(channel='A') == {'FINISHED'}
assert bpy.ops.builderpro.edge_layout(slot=str(first), lock_slot=True, collection_name=parts['TRIM'].name) == {'FINISHED'}
select_edge(shell, lambda p: p.y == 4 and p.z == 6)
assert bpy.ops.builderpro.set_trim_channel(channel='B') == {'FINISHED'}
assert bpy.ops.builderpro.edge_layout(slot=str(second_channel), lock_slot=True, mode='PROFILE',
                                      profile_name=profile.name, profile_axes='XY') == {'FINISHED'}
assert preview.refresh(context) and preview.display == display and not preview.error
assert any(value.value == first for value in display.data.attributes[modules.MODULE_SLOT].data)
assert profile.data.materials[0] in tuple(display.data.materials)
assert bpy.ops.builderpro.finish_assembly(apply_preview=True) == {'FINISHED'}
building = context.object
assert building['builderpro_source'] == shell
assert shell[modules.cutter_material_key(1)] == marker
assert shell[edge_modules.layout_key(second_channel)]['profile'] == profile
assert bpy.ops.builderpro.bake() == {'FINISHED'}
assert marker not in tuple(context.object.data.materials[p.material_index] for p in context.object.data.polygons)

# Ownership and custom references also survive saving and opening the file again.
with TemporaryDirectory() as folder:
    filename = str(Path(folder) / 'Starter templates.blend')
    names = building.name, shell.name, window.name
    bpy.ops.wm.save_as_mainfile(filepath=filename)
    bpy.ops.wm.open_mainfile(filepath=filename)
    context = bpy.context
    assert {c[starter_templates.OWNER] for c in context.scene.collection.children if starter_templates.OWNER in c} == owners
    assert set(bpy.data.scenes['Unaffected scene'].objects.keys()) == {'Cube'}
    model, source = (bpy.data.objects[name] for name in names[:2])
    assert model['builderpro_source'] == source and source[modules.collection_key(1)].name == names[2]
    extension.select(context, model)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}

extension.unregister()
print('BuilderPro four starter routes, six methods, meter axes, UV/profile, live cuts and trims, isolation and reload passed')
