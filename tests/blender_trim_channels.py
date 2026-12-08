"""Exercise Blender creases, trim bindings, and regenerated authored shells."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

import bmesh
import bpy
from mathutils import Euler, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import extension
from extension.edge_modules import CREASE_EDGE, EDGE_MODULE, HORIZONTAL_TRIMS, VERTICAL_TRIMS, edge_assignments
from extension.modules import MODULE_ROTATION, MODULE_SLOT, placement_modifier


extension.register()
context = bpy.context
coords = [(x, y, z) for z in (0, 3) for x, y in ((0, 0), (6, 0), (6, 4), (0, 4))]
faces = [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
data = bpy.data.meshes.new("Trim test shell")
data.from_pydata(coords, [], faces)
source = bpy.data.objects.new(data.name, data)
context.collection.objects.link(source)
extension.select(context, source)
context.tool_settings.mesh_select_mode = (False, True, False)
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='DESELECT')
editable = bmesh.from_edit_mesh(data)
editable.edges.ensure_lookup_table()
editable.edges[0].select_set(True)
bmesh.update_edit_mesh(data)
assert editable.edges.layers.float.get(CREASE_EDGE) is None
assert bpy.ops.builderpro.set_trim_channel(channel='A') == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
weights = data.attributes[CREASE_EDGE]
assert sum(abs(item.value - .05) < 1e-6 for item in weights.data) == 1

indices = {edge.key: edge.index for edge in data.edges}
weights.data.foreach_set("value", [{(0, 1): 0.2, (0, 4): 0.2, (4, 5): 1.0}.get(edge.key, 0)
                                  for edge in data.edges])


def collection(name, width):
    result = bpy.data.collections.new(name)
    item = bpy.data.meshes.new(name)
    item.from_pydata([(-width / 2, -.1, 0), (width / 2, -.1, 0), (width / 2, -.1, .05),
                      (-width / 2, -.1, .05)], [], [(0, 1, 2, 3)])
    result.objects.link(bpy.data.objects.new(name, item))
    return result


ledge = collection("Horizontal trim", .9)
column = collection("Vertical trim", .5)
new_ledge = collection("Replacement trim", .5)
horizontal, vertical, top = HORIZONTAL_TRIMS[2], VERTICAL_TRIMS[2], HORIZONTAL_TRIMS[-1]
assert bpy.ops.builderpro.edge_layout(slot=str(horizontal), collection_name=ledge.name) == {'FINISHED'}
assert bpy.ops.builderpro.bind_module(slot=vertical, collection_name=column.name) == {'FINISHED'}
assert bpy.ops.builderpro.bind_module(slot=HORIZONTAL_TRIMS[1], collection_name=ledge.name) == {'FINISHED'}
assert bpy.ops.builderpro.bind_module(slot=9, collection_name=ledge.name) == {'FINISHED'}

section = bpy.data.meshes.new("XY section")
section.from_pydata([(.02, 0, 0), (.16, 0, 0), (.16, .06, 0), (.02, .06, 0)], [], [(0, 1, 2, 3)])
material = bpy.data.materials.new("XY section material")
section.materials.append(material)
profile = bpy.data.objects.new(section.name, section)
assert bpy.ops.builderpro.edge_layout(slot=str(top), mode='PROFILE', profile_name=profile.name,
                                     profile_axes='XY') == {'FINISHED'}

assert bpy.ops.builderpro.generate() == {'FINISHED'}
building = context.object


def counts():
    return Counter(item.value for item in building.data.attributes[MODULE_SLOT].data if item.value)


assert counts() == {horizontal: 6, vertical: 6}
profile_faces = [face for face in building.data.polygons if building.data.materials[face.material_index] == material]
assert len(profile_faces) == 6
assert all(building.data.vertices[index].co.y < 0 for face in profile_faces for index in face.vertices)
for i, slot in enumerate(building.data.attributes[MODULE_SLOT].data):
    if slot.value == vertical:
        rotation = Euler(building.data.attributes[MODULE_ROTATION].data[i].vector)
        assert (rotation.to_matrix() @ Vector((1, 0, 0))).z > .9999

assert bpy.ops.builderpro.edge_layout(slot=str(horizontal), collection_name=new_ledge.name) == {'FINISHED'}
assert context.object == building and counts() == {horizontal: 12, vertical: 6}
tree = placement_modifier(building).node_group
assert {node.inputs["Collection"].default_value for node in tree.nodes if node.type == 'COLLECTION_INFO'} == {
    column, new_ledge}

weights = data.attributes[CREASE_EDGE]
weights.data[indices[(0, 1)]].value = .1999
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert counts() == {HORIZONTAL_TRIMS[1]: 6, vertical: 6}
data.attributes.new(EDGE_MODULE, 'INT', 'EDGE').data[indices[(0, 1)]].value = 9
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert counts() == {9: 6, vertical: 6}

extension.select(context, source)
context.tool_settings.mesh_select_mode = (False, True, False)
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='DESELECT')
editable = bmesh.from_edit_mesh(source.data)
editable.verts.index_update()
selected = next(edge for edge in editable.edges if {v.index for v in edge.verts} == {0, 1})
selected.select_set(True)
bmesh.update_edit_mesh(source.data)
assert bpy.ops.builderpro.set_trim_channel(channel='C') == {'FINISHED'}
assert abs(selected[editable.edges.layers.float[CREASE_EDGE]] - .25) < 1e-6
assert selected[editable.edges.layers.int[EDGE_MODULE]] == 0
assert bpy.ops.builderpro.set_trim_channel(channel='CLEAR') == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert context.object == building
assert [obj for obj in context.scene.objects if obj.get("builderpro_source") == source] == [building]
assert counts() == {vertical: 6}

# A diagonal above the orientation threshold also uses the vertical collection.
data.vertices[4].co.x = 1.4
data.update()
assert dict((edge.key, slot) for edge, slot in edge_assignments(
    source, [vertex.co for vertex in data.vertices]))[(0, 4)] == vertical
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert counts() == {vertical: 6}

with TemporaryDirectory() as directory:
    path = str(Path(directory) / "trim.blend")
    name = building.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    building = bpy.data.objects[name]
    extension.select(context, building)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert counts() == {vertical: 6}

extension.unregister()
print("BuilderPro native trim channel checks passed")
