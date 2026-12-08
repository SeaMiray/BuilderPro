"""Check native material roles, named wall bindings and opening generation."""

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

import bmesh
import bpy
from mathutils.bvhtree import BVHTree

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import extension
from extension.modules import MODULE_SLOT, collection_key
from extension.wall_roles import FACE_ROLE, ROLE_MARKER, WALL_ROLES, face_assignments


extension.register()
context = bpy.context
mesh = bpy.data.meshes.new("Material roles shell")
corners = [(0, 0), (8, 0), (8, 6), (0, 6)]
mesh.from_pydata([(*p, z) for z in (0, 3.4) for p in corners], [],
                 [(3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)])
source = bpy.data.objects.new(mesh.name, mesh)
context.collection.objects.link(source)
extension.select(context, source)
context.tool_settings.mesh_select_mode = (False, False, True)


def select_faces(*indices):
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='DESELECT')
    edit = bmesh.from_edit_mesh(mesh)
    edit.faces.ensure_lookup_table()
    for index in indices:
        edit.faces[index].select_set(True)
    bmesh.update_edit_mesh(mesh)


select_faces(2)
assert bpy.ops.builderpro.assign_face_role(role='WALL_A') == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
assert [face.slot for face in face_assignments(source)] == [0, 0, 1, 0, 0, 0]
assert bpy.ops.builderpro.prepare_face_roles() == {'FINISHED'}
assert bpy.ops.builderpro.prepare_face_roles() == {'FINISHED'}
assert len(mesh.materials) == 17

# Assign the role through Blender's own material-slot operation.
select_faces(4)
source.active_material_index = next(i for i, mat in enumerate(mesh.materials) if mat and mat.get(ROLE_MARKER) == 'WALL_J')
assert bpy.ops.object.material_slot_assign() == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
mesh.materials[source.active_material_index].name = "Renamed Wall J role"
select_faces(3)
assert bpy.ops.builderpro.assign_face_role(role='BASE_C') == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
select_faces(1)
assert bpy.ops.builderpro.assign_face_role(role='ROOF_FLAT') == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
mesh.attributes.new(FACE_ROLE, 'INT', 'FACE').data[5].value = 2
assert [face.slot for face in face_assignments(source)] == [0, 0, 1, 0, 83, 2]

plaster = bpy.data.materials.new("Plaster finish")
wood = bpy.data.materials.new("Timber finish")
roof = bpy.data.materials.new("Metal roof finish")
marker = bpy.data.materials.new("Opening marker")
frame = bpy.data.materials.new("Visible frame")


def panel(name, height, with_cutter=False, auto_axes=False):
    kit = bpy.data.collections.new(name)
    data = bpy.data.meshes.new(name)
    vertices = [(-.55, -.20, -height / 2), (.55, -.20, -height / 2),
                (.55, -.20, height / 2), (-.55, -.20, height / 2)]
    faces = [(0, 1, 2, 3)]
    if with_cutter:
        vertices.extend((x, y, z) for z in (-.42, .42) for x, y in (
            (-.45, -.24), (.45, -.24), (.45, .16), (-.45, .16)))
        faces.extend(tuple(v + 4 for v in quad) for quad in (
            (0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)))
    if auto_axes:
        vertices = [(x, z, -y) for x, y, z in vertices]
    data.from_pydata(vertices, [], faces)
    data.materials.append(frame)
    if with_cutter:
        data.materials.append(marker)
        data.polygons.foreach_set("material_index", [0, 1, 1, 1, 1, 1, 1])
    kit.objects.link(bpy.data.objects.new(name, data))
    return kit


window = panel("Test window with cutter", 1.05, with_cutter=True, auto_axes=True)
door = panel("Test entrance", 2.0)
other = panel("Legacy wall part", .80)
assert bpy.ops.builderpro.bind_module(slot=1, collection_name=window.name, cutter_material_name=marker.name) == {'FINISHED'}
assert bpy.ops.builderpro.bind_module(slot=2, collection_name=other.name) == {'FINISHED'}
assert bpy.ops.builderpro.wall_collections(role='WALL_A', collection_name=window.name, base='BASE_B',
                                         axes='AUTO_BUILDING') == {'FINISHED'}
assert bpy.ops.builderpro.wall_collections(role='WALL_J', collection_name=door.name) == {'FINISHED'}
assert bpy.ops.builderpro.wall_collections(role='BASE_B', material_name=plaster.name) == {'FINISHED'}
assert bpy.ops.builderpro.wall_collections(role='BASE_C', material_name=wood.name) == {'FINISHED'}
assert bpy.ops.builderpro.wall_collections(role='ROOF_FLAT', material_name=roof.name) == {'FINISHED'}
assert bpy.ops.builderpro.wall_layout(slot=WALL_ROLES['WALL_J'], pattern='SINGLE', mounting='SURFACE',
                                     vertical='BOTTOM') == {'FINISHED'}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
building = context.object


def verify(result):
    data = result.data
    counts = Counter(attr.value for attr in data.attributes[MODULE_SLOT].data if attr.value)
    assert counts[1] == 1 and counts[83] == 1 and counts[2] > 1
    assert {plaster, wood, roof} <= set(data.materials)
    assert not any(material and material.get(ROLE_MARKER) for material in data.materials)
    aperture = BVHTree.FromPolygons([v.co for v in data.vertices], [tuple(p.vertices) for p in data.polygons])
    assert aperture.ray_cast((4, -1, 1.7), (0, 1, 0), 2)[0] is None
    assert aperture.ray_cast((4.7, -1, 1.7), (0, 1, 0), 2)[0] is not None


verify(building)
assert bpy.ops.builderpro.bake() == {'FINISHED'}
baked = context.object.data
front_frame = [face for face in baked.polygons if baked.materials[face.material_index] == frame
               and all(baked.vertices[index].co.y < 0 for index in face.vertices)]
assert len(front_frame) == 1 and abs(front_frame[0].normal.y) > .9999
assert all(baked.materials[face.material_index] != marker for face in baked.polygons)
assert abs(window.objects[0].data.vertices[0].co.z - .20) < 1e-6
extension.select(context, building)
bad = bpy.data.collections.new("Self-referencing collection")
bad.objects.link(source)
original = building.data
try:
    bpy.ops.builderpro.wall_collections(role='WALL_J', collection_name=bad.name)
except RuntimeError as error:
    assert "building" in str(error).lower(), str(error)
else:
    raise AssertionError("Binding a source mesh as a module should fail")
assert source[collection_key(83)] == door and building.data == original

assert bpy.ops.builderpro.wall_collections(role='WALL_A', base='BASE_C') == {'FINISHED'}
assert source[collection_key(1)] == window and plaster not in building.data.materials[:]
assert bpy.ops.builderpro.wall_collections(role='WALL_A', base='BASE_B') == {'FINISHED'}

extension.select(context, source)
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert context.object == building
verify(building)

with TemporaryDirectory() as directory:
    path = str(Path(directory) / "wall-roles.blend")
    name = building.name
    names = tuple(mat.name for mat in (plaster, wood, roof))
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    building = bpy.data.objects[name]
    plaster, wood, roof = (bpy.data.materials[name] for name in names)
    extension.select(context, building)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    verify(building)

extension.unregister()
print("BuilderPro wall material role checks passed")
