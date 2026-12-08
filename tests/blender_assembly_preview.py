"""Exercise the authored-shell preview while its source remains editable."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

import bmesh
import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import extension
from extension import assembly_preview
from extension.edge_modules import CREASE_EDGE, HORIZONTAL_TRIMS
from extension.modules import MODULE_SLOT, collection_key, placement_modifier
from extension.wall_roles import material_index


extension.register()
context = bpy.context


def shell(name, offset):
    data = bpy.data.meshes.new(name)
    corners = [(0, 0), (6, 0), (6, 4), (0, 4)]
    data.from_pydata([(*p, z) for z in (0, 3) for p in corners], [],
                    [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
    obj = bpy.data.objects.new(name, data)
    obj.location.x = offset
    context.collection.objects.link(obj)
    data.polygons[1].material_index = material_index(data, 'ROOF_FLAT')
    data.polygons[2].material_index = material_index(data, 'WALL_A')
    uv = data.uv_layers.new(name="Assembly UV")
    uv.uv.foreach_set("vector", [.20, .70] * len(uv.uv))
    weights = data.attributes.new(CREASE_EDGE, 'FLOAT', 'EDGE')
    weights.data.foreach_set("value", [.05 if edge.key == (4, 5) else 0 for edge in data.edges])
    extension.select(context, obj)
    assert bpy.ops.builderpro.wall_collections(role='WALL_A', collection_name=wall.name) == {'FINISHED'}
    assert bpy.ops.builderpro.wall_layout(slot=1, mounting='SURFACE', pattern='SINGLE') == {'FINISHED'}
    assert bpy.ops.builderpro.edge_layout(slot=str(trim), collection_name=ledge.name) == {'FINISHED'}
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    return obj, context.object


def kit(name, width, height):
    result = bpy.data.collections.new(name)
    data = bpy.data.meshes.new(name)
    data.from_pydata([(-width / 2, -.1, -height / 2), (width / 2, -.1, -height / 2),
                      (width / 2, -.1, height / 2), (-width / 2, -.1, height / 2)], [], [(0, 1, 2, 3)])
    result.objects.link(bpy.data.objects.new(name, data))
    return result


def begin(source, building):
    extension.select(context, building)
    session = assembly_preview.AssemblyPreview(context, source, building)
    assembly_preview.ACTIVE = session
    session.begin(context)
    assert context.edit_object == source and not session.error, session.error
    assert building.hide_get() and session.display.hide_select
    return session


def counts(obj):
    return Counter(item.value for item in obj.data.attributes[MODULE_SLOT].data if item.value)


def notify():
    bmesh.update_edit_mesh(source.data, loop_triangles=False, destructive=False)
    context.view_layer.update()


wall = kit("Original window", 1, 1)
new_wall = kit("Replacement window", 1.25, .7)
ledge = kit("Original ledge", .9, .15)
new_ledge = kit("Replacement ledge", .5, .15)
trim = HORIZONTAL_TRIMS[0]
source, building = shell("First authored shell", 0)
other_source, other = shell("Second authored shell", 14)
previous, other_mesh = building.data, other.data

session = begin(source, building)
assert counts(session.display) == {1: 1, trim: 6}
assert "Assembly UV" in session.display.data.uv_layers
edit = bmesh.from_edit_mesh(source.data)
edit.verts.ensure_lookup_table()
edge = next(edge for edge in edit.edges if {v.index for v in edge.verts} == {4, 5})
edge.select_set(True)
notify()
assert session.dirty and not session.refresh(context)
assert session.updates == 1, "Selection caused an unnecessary rebuild"

assert bpy.ops.builderpro.edge_layout(slot=str(trim), collection_name=new_ledge.name) == {'FINISHED'}
assert bpy.ops.builderpro.wall_collections(role='WALL_A', collection_name=new_wall.name) == {'FINISHED'}
assert source[collection_key(trim)] == ledge and source[collection_key(1)] == wall
assert session.refresh(context)
assert counts(session.display) == {1: 1, trim: 12}
tree = placement_modifier(session.display).node_group
assert {node.inputs["Collection"].default_value for node in tree.nodes if node.type == 'COLLECTION_INFO'} == {
    new_wall, new_ledge}

edge[edit.edges.layers.float[CREASE_EDGE]] = 0
notify()
assert session.refresh(context) and counts(session.display) == {1: 1}
before_error = session.display.data
edit.verts[4].co.z += .25
notify()
assert not session.refresh(context) and "planar" in session.error
assert session.display.data == before_error and building.data == previous
assembly_preview.suspend_assembly_for_undo(context.scene)
assert session.display is None
edit.verts[4].co.z -= .25
notify()
assembly_preview.invalidate_assembly(context.scene)
assert session.refresh(context) and not session.error
assert bpy.ops.builderpro.finish_assembly(apply_preview=False) == {'FINISHED'}
assert assembly_preview.ACTIVE is None and building.data == previous and other.data == other_mesh
assert not building.hide_get() and source[collection_key(1)] == wall
assert all(not obj.name.startswith("Preview ·") for obj in bpy.data.objects)

session = begin(source, building)
assert counts(session.display) == {1: 1}, "Control mesh edits should remain after cancel"
assert bpy.ops.builderpro.wall_collections(role='WALL_A', collection_name=new_wall.name) == {'FINISHED'}
edit = bmesh.from_edit_mesh(source.data)
for vertex in edit.verts:
    if vertex.co.x > 0:
        vertex.co.x += .75
notify()
assert session.refresh(context)
assert bpy.ops.builderpro.finish_assembly() == {'FINISHED'}
assert context.object == building and counts(building) == {1: 1} and other.data == other_mesh
assert source[collection_key(1)] == new_wall and not building.hide_get()
assert max(v.co.x for v in building.data.vertices) == 6.75
assert all(not mesh.name.startswith("BuilderPro · Edit input") for mesh in bpy.data.meshes)

with TemporaryDirectory() as directory:
    session = begin(source, building)
    assert bpy.ops.builderpro.wall_collections(role='WALL_A', collection_name=wall.name) == {'FINISHED'}
    path = str(Path(directory) / 'assembly.blend')
    bpy.ops.wm.save_as_mainfile(filepath=path)
    assert assembly_preview.ACTIVE is None and source[collection_key(1)] == new_wall
    assert all(not col.name.startswith("BuilderPro · Assembly Preview") for col in bpy.data.collections)

extension.unregister()
print("BuilderPro assembly preview checks passed")
