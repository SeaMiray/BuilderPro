"""Exercise the sidebar routes, native Blender creases and live assembly drafts."""

from pathlib import Path
import sys
from types import SimpleNamespace

import bmesh
import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension import assembly_preview, edge_modules, modules, wall_layout, wall_roles, workspace
from extension.facade_kits import Component


class LayoutRecorder:
    """Record the same layout calls that a foreground N panel makes."""

    def __init__(self, rows=None):
        self.rows = [] if rows is None else rows

    def row(self, **_):
        return LayoutRecorder(self.rows)

    column = row
    box = row

    def label(self, *, text, **_):
        self.rows.append(('label', text))

    def operator(self, idname, *, text="", **_):
        category, name = idname.split('.')
        getattr(getattr(bpy.ops, category), name).get_rna_type()
        properties = SimpleNamespace()
        self.rows.append((idname, text, properties))
        return properties


extension.register()
context = bpy.context
panels = workspace.CLASSES[1:]
assert tuple(panel.bl_label for panel in panels) == ('Setup', 'Walls', 'Trims', 'Roofs & Drainage',
                                                    'Equipment', 'Extra', 'Legacy')
assert all(panel.bl_parent_id == 'BUILDERPRO_PT_launch' for panel in panels)


def draw(panel):
    layout = LayoutRecorder()
    panel.draw(SimpleNamespace(layout=layout), context)
    return layout.rows


def cube(name):
    bpy.ops.mesh.primitive_cube_add(size=4)
    source = context.object
    source.name = name
    return source


def collection(name, width):
    result = bpy.data.collections.new(name)
    data = bpy.data.meshes.new(name)
    data.from_pydata([(-width/2, -.12, -.4), (width/2, -.12, -.4), (width/2, -.12, .4), (-width/2, -.12, .4)],
                     [], [(0, 1, 2, 3)])
    result.objects.link(bpy.data.objects.new(name, data))
    return result


def select_edges(data, *pairs):
    context.tool_settings.mesh_select_mode = (False, True, False)
    bpy.ops.mesh.select_all(action='DESELECT')
    editable = bmesh.from_edit_mesh(data)
    editable.verts.index_update()
    for edge in editable.edges:
        if tuple(sorted(vertex.index for vertex in edge.verts)) in pairs:
            edge.select_set(True)
    bmesh.update_edit_mesh(data, loop_triangles=False, destructive=False)


def edge_pairs(source):
    horizontal = next(edge.key for edge in source.data.edges if abs(
        (source.data.vertices[edge.vertices[0]].co - source.data.vertices[edge.vertices[1]].co).z) < .001)
    vertical = next(edge.key for edge in source.data.edges if abs(
        (source.data.vertices[edge.vertices[0]].co - source.data.vertices[edge.vertices[1]].co).z) > 1)
    return horizontal, vertical


def anchor_count(obj, slot):
    attrs = obj.data.attributes.get(modules.MODULE_SLOT)
    return sum(item.value == slot for item in attrs.data) if attrs is not None else 0


source = cube('Workspace shell')
horizontal, vertical = edge_pairs(source)
trim = collection('Initial trim', .6)
new_trim = collection('Replacement trim', .4)
trim_c = edge_modules.HORIZONTAL_TRIMS[2]
source[modules.collection_key(trim_c)] = trim
bpy.ops.object.mode_set(mode='EDIT')
select_edges(source.data, horizontal)
# This is Blender's actual Shift+E operator.
assert bpy.ops.transform.edge_crease(value=.25) == {'FINISHED'}
values, directions, slots = workspace.selected_trim_state(source)
assert values == {.25} and directions == {'Horizontal'} and slots == {trim_c}
assert edge_modules.NATIVE_TRIMS not in source
bpy.ops.object.mode_set(mode='OBJECT')
assert bpy.ops.builderpro.generate() == {'FINISHED'}
target = context.object
assert anchor_count(target, trim_c) > 0 and edge_modules.NATIVE_TRIMS not in source

window = collection('Workspace glazing', .98)
replacement = collection('Draft glazing', .8)
equipment = collection('Draft tagged vent', .2)
finish = bpy.data.materials.new('Configured base finish')
part = Component()
part.box(-.48, .48, -.45, .40, -.38, .38, 'Cutter')
data = bpy.data.meshes.new('Draft opening tool')
data.from_pydata(part.vertices, [], part.faces)
cutter = bpy.data.objects.new(data.name, data)

old_mesh = target.data
preview = assembly_preview.AssemblyPreview(context, source, target)
assembly_preview.ACTIVE = preview
preview.begin(context)
assert preview.error == '' and target.hide_get()
display = preview.display
assert any(row[0] == 'builderpro.generate' for row in draw(workspace.BUILDERPRO_PT_setup))
wall_rows = draw(workspace.BUILDERPRO_PT_walls)
assert len([row for row in wall_rows if row[0] == 'builderpro.wall_workspace']) == 14
assert {row[2].role for row in wall_rows if row[0] == 'builderpro.assign_face_role'} == {
    *wall_roles.WALL_ROLES, *wall_roles.BASE_ROLES}
for panel in panels[3:]:
    draw(panel)

context.tool_settings.mesh_select_mode = (False, False, True)
bpy.ops.mesh.select_all(action='DESELECT')
editable = bmesh.from_edit_mesh(source.data)
next(face for face in editable.faces if face.normal.y < -.9).select_set(True)
bmesh.update_edit_mesh(source.data, loop_triangles=False, destructive=False)
assert bpy.ops.builderpro.assign_face_role(role='WALL_J') == {'FINISHED'}
assert bpy.ops.builderpro.wall_workspace(role='WALL_J', collection_name=window.name,
                                       base='BASE_B', axes='BUILDERPRO', origin='MODULE', center_origin=True,
                                       cutter_name=cutter.name, use_layout=True, pattern='SINGLE',
                                       fit_size=True, opening_width=.9, opening_height=1) == {'FINISHED'}
assert bpy.ops.builderpro.wall_workspace(role='BASE_B', material_name=finish.name) == {'FINISHED'}
assert bpy.ops.builderpro.bind_equipment(kit='equip.intake_hood', collection_name=equipment.name) == {'FINISHED'}
assert bpy.ops.builderpro.tag_equipment(kit='equip.intake_hood') == {'FINISHED'}
assert bpy.ops.builderpro.generate(construction_method='LIGHT_STEEL_PREFAB', era='REIWA',
                                   equipment_electric=True, window_setback=.17) == {'FINISHED'}
assert preview.refresh(context) and not preview.error and preview.display == display
assert preview.settings['construction_method'] == 'LIGHT_STEEL_PREFAB' and preview.settings['era'] == 'REIWA'
assert abs(preview.settings['window_setback'] - .17) < 1e-6
assert finish in display.data.materials[:] and anchor_count(display, 83) == 1
tree = modules.placement_modifier(display).node_group
assert {window, equipment} <= {node.inputs["Collection"].default_value for node in tree.nodes
                               if node.type == 'COLLECTION_INFO'}
assert source.get(modules.collection_key(83)) is None and target.data == old_mesh
assert target['builderpro_settings']['construction_method'] == 'AUTO'

# The Configure Building dialog updates its session while open and can roll it back.
saved = preview.settings.copy()
dialog = SimpleNamespace(_preview_session=preview, _initial_preview_settings=saved,
                         setting_names=extension.BUILDERPRO_OT_generate.setting_names,
                         **(saved | {"window_setback": .19}))
assert extension.BUILDERPRO_OT_generate.check(dialog, context)
assert preview.refresh(context) and preview.settings['window_setback'] == .19
extension.BUILDERPRO_OT_generate.cancel(dialog, context)
assert preview.refresh(context) and preview.settings == saved

assert bpy.ops.builderpro.bind_module(slot=83, collection_name=replacement.name,
                                     cutter_name=cutter.name) == {'FINISHED'}
assert preview.refresh(context) and preview.display == display and not preview.error
assert preview.changes[modules.collection_key(83)] == replacement
select_edges(source.data, horizontal, vertical)
editable = bmesh.from_edit_mesh(source.data)
editable.verts.index_update()
crease = editable.edges.layers.float[edge_modules.CREASE_EDGE]
next(edge for edge in editable.edges if tuple(sorted(v.index for v in edge.verts)) == vertical)[crease] = .55
bmesh.update_edit_mesh(source.data, loop_triangles=False, destructive=False)
assert workspace.selected_trim_state(source) == ({.25, .55}, {'Horizontal', 'Vertical'},
                                                 {trim_c, edge_modules.VERTICAL_TRIMS[5]})
trim_rows = draw(workspace.BUILDERPRO_PT_trims)
assert ('label', 'Crease Mixed  ·  Mixed') in trim_rows
assert any(row[0] == 'label' and 'Unbound' in row[1] for row in trim_rows)

select_edges(source.data, horizontal)
assert bpy.ops.builderpro.edge_layout(slot=str(trim_c), collection_name=new_trim.name) == {'FINISHED'}
assert preview.refresh(context) and not preview.error
assert preview.changes[modules.collection_key(trim_c)] == new_trim
assert bpy.ops.builderpro.set_trim_channel(channel='CLEAR') == {'FINISHED'}
assert preview.refresh(context) and anchor_count(display, trim_c) == 0
assert source.get(edge_modules.NATIVE_TRIMS) is None
assert bpy.ops.builderpro.set_trim_channel(channel='C') == {'FINISHED'}
assert preview.refresh(context) and anchor_count(display, trim_c) > 0
assert bpy.ops.builderpro.finish_assembly(apply_preview=True) == {'FINISHED'}
assert target['builderpro_settings']['construction_method'] == 'LIGHT_STEEL_PREFAB'
assert source[modules.collection_key(83)] == replacement and source[modules.cutter_key(83)] == cutter
assert source[wall_layout.layout_key(83)]['pattern'] == 'SINGLE'
assert source[modules.collection_key(trim_c)] == new_trim
assert source[modules.collection_key('equip.intake_hood')] == equipment
assert any(row[0] == 'builderpro.bake' for row in draw(workspace.BUILDERPRO_PT_extra))

preview = assembly_preview.AssemblyPreview(context, source, target)
assembly_preview.ACTIVE = preview
preview.begin(context)
last_applied = target.data
assert bpy.ops.builderpro.generate(equipment_electric=False) == {'FINISHED'}
assert preview.refresh(context) and not preview.settings['equipment_electric']
assert bpy.ops.builderpro.bind_module(slot=83, collection_name=window.name) == {'FINISHED'}
assert bpy.ops.builderpro.finish_assembly(apply_preview=False) == {'FINISHED'}
assert target.data == last_applied and target['builderpro_settings']['equipment_electric']
assert source[modules.collection_key(83)] == replacement

# Legacy explicit assignment plus a crease on an unrelated edge.
legacy = cube('Legacy trim source')
horizontal, vertical = edge_pairs(legacy)
slots = legacy.data.attributes.new(edge_modules.EDGE_MODULE, 'INT', 'EDGE')
values = legacy.data.attributes.new(edge_modules.CREASE_EDGE, 'FLOAT', 'EDGE')
edge_indices = {edge.key: edge.index for edge in legacy.data.edges}
slots.data[edge_indices[horizontal]].value = 9
values.data[edge_indices[vertical]].value = .55
bpy.ops.object.mode_set(mode='EDIT')
select_edges(legacy.data, horizontal)
assert bpy.ops.builderpro.set_trim_channel(channel='CLEAR') == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
assert edge_modules.NATIVE_TRIMS not in legacy and not edge_modules.native_trims_enabled(legacy)
assert abs(legacy.data.attributes[edge_modules.CREASE_EDGE].data[edge_indices[vertical]].value - .55) < 1e-6
assert not list(edge_modules.edge_assignments(legacy, [v.co for v in legacy.data.vertices]))

# The legacy search operator accepts both extended wall numbers.
bpy.ops.object.mode_set(mode='EDIT')
context.tool_settings.mesh_select_mode = (False, False, True)
bpy.ops.mesh.select_all(action='SELECT')
for slot in (82, 83):
    assert bpy.ops.builderpro.tag_wall(slot=slot, domain='FACE') == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
assert all(face.value == 83 for face in legacy.data.attributes[wall_roles.FACE_ROLE].data)

extension.unregister()
print('BuilderPro seven-panel workspace, Shift+E, CLEAR, and live assembly checks passed')
