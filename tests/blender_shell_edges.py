"""Verify authored-shell edge assignment, stretching and continuous profiles."""

import sys
from collections import Counter
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory

import bmesh
import bpy
from mathutils import Euler, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.edge_modules import EDGE_MODULE, layout_key
from extension.modules import MODULE_ROTATION, MODULE_SCALE, MODULE_SLOT


extension.register()
context = bpy.context
units = context.scene.unit_settings
units.system = 'METRIC'
units.scale_length = 0.5
coords = [(0, 0, 0), (4, 0, 0), (4, 3, 0), (0, 3, 0), (0, 0, 3), (4, 0, 3), (4, 3, 3), (0, 3, 3)]
faces = [(3, 2, 1, 0), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (4, 5, 6, 7)]
data = bpy.data.meshes.new("Edge shell")
data.from_pydata(coords, [], faces)
source = bpy.data.objects.new("Edge shell", data)
context.collection.objects.link(source)


def mark(slot, pairs=None):
    extension.select(context, source)
    context.tool_settings.mesh_select_mode = (False, True, False)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='DESELECT')
    editable = bmesh.from_edit_mesh(source.data)
    editable.verts.index_update()
    keys = {frozenset(pair) for pair in pairs} if pairs else None
    for edge in editable.edges:
        if keys is None or frozenset(vertex.index for vertex in edge.verts) in keys:
            edge.select_set(True)
    bmesh.update_edit_mesh(source.data)
    assert bpy.ops.builderpro.tag_shell_edge(slot=slot) == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')


mark('9', [(0, 1)])
mark('10', [(0, 4)])
mark('49', [(2, 3)])
mark('50', [(1, 5)])
mark('51', [(4, 5), (5, 6), (6, 7), (7, 4)])
assert Counter(item.value for item in data.attributes[EDGE_MODULE].data) == {0: 4, 9: 1, 10: 1, 49: 1, 50: 1, 51: 4}

stock = bpy.data.collections.new("Edge test collection")
component = bpy.data.meshes.new("Edge unit")
component.from_pydata([(-0.5, -0.1, 0), (0.5, -0.1, 0), (0.5, 0.1, 0), (-0.5, 0.1, 0)], [], [(0, 1, 2, 3)])
stock.objects.link(bpy.data.objects.new(component.name, component))
nested = bpy.data.collections.new("Edge nested test collection")
instance = bpy.data.objects.new("Nested edge part", None)
instance.instance_type = 'COLLECTION'
instance.instance_collection = stock
nested.objects.link(instance)
assert bpy.ops.builderpro.bind_module(slot=9, collection_name=stock.name) == {'FINISHED'}
assert bpy.ops.builderpro.bind_module(slot=10, collection_name=stock.name) == {'FINISHED'}
assert bpy.ops.builderpro.bind_module(slot=49, collection_name=stock.name) == {'FINISHED'}
assert bpy.ops.builderpro.bind_module(slot=50, collection_name=nested.name) == {'FINISHED'}
assert bpy.ops.builderpro.edge_layout(slot='9', spacing=0.75) == {'FINISHED'}
assert bpy.ops.builderpro.edge_layout(slot='50', mode='STRETCH', clearance=0.10) == {'FINISHED'}

profile_mesh = bpy.data.meshes.new("Cap profile")
profile_mesh.from_pydata([(0, -0.12, 0.02), (0, -0.02, 0.02), (0, -0.02, 0.07), (0, -0.12, 0.07)],
                         [], [(0, 1, 2, 3)])
profile_material = bpy.data.materials.new("User cap material")
profile_mesh.materials.append(profile_material)
profile = bpy.data.objects.new(profile_mesh.name, profile_mesh)
assert bpy.ops.builderpro.edge_layout(slot='51', mode='PROFILE', profile_name=profile.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
target = bpy.context.object


def anchors(slot):
    mesh = target.data
    return [index for index, item in enumerate(mesh.attributes[MODULE_SLOT].data) if item.value == slot]


for mirror in (False, True):
    if mirror:
        source.scale.x = -1
        assert bpy.ops.builderpro.generate() == {'FINISHED'}
    mesh = target.data
    assert all(isclose(abs(mesh.vertices[i].co.x), x) for i, x in zip(
        sorted(anchors(9), key=lambda i: abs(mesh.vertices[i].co.x)), (0.5, 2, 3.5)))
    assert len(anchors(9)) == 3 and len(anchors(50)) == 1
    vertical = anchors(50)[0]
    assert isclose(mesh.vertices[vertical].co.z, 1.5)
    assert isclose(mesh.attributes[MODULE_SCALE].data[vertical].vector.x, 2.6, abs_tol=1e-6)
    direction = Euler(mesh.attributes[MODULE_ROTATION].data[vertical].vector).to_matrix() @ Vector((1, 0, 0))
    assert direction.z > 0.99999
    caps = [polygon for polygon in mesh.polygons if mesh.materials[polygon.material_index] == profile_material]
    assert len(caps) == 16
    assert all(count == 2 for count in Counter(edge for face in caps for edge in face.edge_keys).values())
    xs = [mesh.vertices[index].co.x for face in caps for index in face.vertices]
    assert isclose(min(xs), -4.12 if mirror else -0.12, abs_tol=1e-5)
    assert isclose(max(xs), 0.12 if mirror else 4.12, abs_tol=1e-5)

old = target.data
original_layout = dict(source[layout_key(51)])
try:
    bpy.ops.builderpro.edge_layout(slot='51', mode='PROFILE', profile_name=target.name)
except RuntimeError as error:
    assert "separate mesh" in str(error)
else:
    raise AssertionError("A generated building cannot be its own extrusion section")
assert target.data == old and dict(source[layout_key(51)]) == original_layout
assert bpy.ops.builderpro.edge_layout(slot='9', mode='STRETCH', clearance=0.15) == {'FINISHED'}
assert target.data != old and len(anchors(9)) == 1
for slot in (9, 10, 49, 50):
    replacement = bpy.data.collections.new(f'Replacement edge {slot}')
    replacement.objects.link(bpy.data.objects.new(f'Replacement edge {slot}', component))
    assert bpy.ops.builderpro.edge_layout(slot=str(slot), mode='STRETCH', collection_name=replacement.name) == {'FINISHED'}
    modifier = extension.modules.placement_modifier(target)
    assert len(anchors(slot)) == 1
    assert any(node.type == 'COLLECTION_INFO' and node.inputs['Collection'].default_value == replacement
               for node in modifier.node_group.nodes)

with TemporaryDirectory() as folder:
    path = str(Path(folder) / "edges.blend")
    target_name = target.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    target = bpy.data.objects[target_name]
    source = target["builderpro_source"]
    assert source[layout_key(51)]["profile"].name == "Cap profile"
    extension.select(context, target)
    assert bpy.ops.builderpro.generate() == {'FINISHED'} and len(anchors(9)) == 1
    mark('52', [(0, 3)])
    extension.select(context, target)
    assert bpy.ops.builderpro.edge_layout(slot='9', clearance=1.5) == {'FINISHED'}
    assert target.data["builderpro_unbound_edges"] == 1 and target.data["builderpro_short_edges"] == 1
    assert bpy.ops.builderpro.bake() == {'FINISHED'}
    assert bpy.context.object.data.polygons
    mark('0')
    assert not any(item.value for item in source.data.attributes[EDGE_MODULE].data)
    extension.select(context, target)
    assert bpy.ops.builderpro.generate() == {'FINISHED'} and len(target.data.polygons) == 6

extension.unregister()
print("BuilderPro shell edge checks passed")
