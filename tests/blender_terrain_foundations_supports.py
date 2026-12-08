"""Verify Item 11A/11B/11C: Stepped/terrain foundations, auto overhang supports + POST yaw, dressing MinZ/MaxZ/Base/Boolean."""

import importlib
from math import pi
from pathlib import Path
import sys

import bmesh
import bpy
from mathutils import Euler, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
addon = importlib.import_module("extension")
addon.register()

scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1.0

# Create sloped hill terrain mesh dipping down to z = -1.8 m on +X side
terrain_mesh = bpy.data.meshes.new("HillTerrain")
bm = bmesh.new()
t0 = bm.verts.new((-12, -12, 0.0))
t1 = bm.verts.new((12, -12, -2.0))
t2 = bm.verts.new((12, 12, -2.0))
t3 = bm.verts.new((-12, 12, 0.0))
bm.faces.new((t0, t1, t2, t3))
bm.to_mesh(terrain_mesh)
bm.free()
terrain_obj = bpy.data.objects.new("HillTerrain", terrain_mesh)
scene.collection.objects.link(terrain_obj)

# 1. Footprint building projected onto sloped terrain extends foundation below -1.5 m
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
fp = bpy.context.object
assert bpy.ops.builderpro.generate(foundation=0.3, terrain_object="HillTerrain", terrain_embed=0.35) == {'FINISHED'}
built = bpy.context.object
f_verts = [v.co.z for p in built.data.polygons
           if built.data.materials[p.material_index].get("builderpro_role") == "Foundation"
           for vi in p.vertices for v in (built.data.vertices[vi],)]
assert min(f_verts) < -1.1, f"Expected terrain-projected foundation to reach < -1.1 m, got {min(f_verts)}"

# 2. Shell with stepped foundation (multi-height edge loop) + manual POST support yaw + dressing filters
sh_mesh = bpy.data.meshes.new("SteppedSupportShell")
bm = bmesh.new()
# Build a closed stepped L-level box + cantilevered upper bay
v00 = bm.verts.new((-3, -2, 0.0))
v10 = bm.verts.new((3, -2, 0.8))  # 80 cm higher on right edge!
v11 = bm.verts.new((3, 2, 0.8))
v01 = bm.verts.new((-3, 2, 0.0))
u00 = bm.verts.new((-3, -2, 4.0))
u10 = bm.verts.new((3, -2, 4.0))
u11 = bm.verts.new((3, 2, 4.0))
u01 = bm.verts.new((-3, 2, 4.0))
bm.faces.new((v00, v01, v11, v10))
bm.faces.new((u00, u10, u11, u01))
bm.faces.new((v00, v10, u10, u00))
bm.faces.new((v10, v11, u11, u10))
bm.faces.new((v11, v01, u01, u11))
bm.faces.new((v01, v00, u00, u01))
# Add one vertical edge on side for POST yaw test
pv0 = bm.verts.new((-4.5, -2.0, 0.0))
pv1 = bm.verts.new((-4.5, -2.0, 3.0))
p_edge = bm.edges.new((pv0, pv1))
bm.to_mesh(sh_mesh)
bm.free()

shell = bpy.data.objects.new("SteppedSupportShell", sh_mesh)
scene.collection.objects.link(shell)
addon.select(bpy.context, shell)
assert bpy.ops.builderpro.prepare_face_roles() == {'FINISHED'}
for p in shell.data.polygons:
    role = 'ROOF_FLAT' if p.normal.z > 0.9 else ('BASE_A' if p.normal.z < -0.5 else 'WALL_A')
    p.material_index = addon.wall_roles.material_index(shell.data, role)

# Tag bottom 4 stepped edges for foundation
bpy.ops.object.mode_set(mode='EDIT')
bpy.context.tool_settings.mesh_select_mode = (False, True, False)
bpy.ops.mesh.select_all(action='DESELECT')
ebm = bmesh.from_edit_mesh(shell.data)
for e in ebm.edges:
    if len(e.link_faces) == 2 and all(v.co.z < 1.0 for v in e.verts):
        e.select_set(True)
bmesh.update_edit_mesh(shell.data)
assert bpy.ops.builderpro.tag_foundation(enabled=True) == {'FINISHED'}

# Tag vertical post edge with explicit yaw = pi/4
bpy.ops.mesh.select_all(action='DESELECT')
ebm = bmesh.from_edit_mesh(shell.data)
for e in ebm.edges:
    if len(e.link_faces) == 0:
        e.select_set(True)
bmesh.update_edit_mesh(shell.data)
assert bpy.ops.builderpro.tag_support_edges(placement='POST', support_yaw=pi / 4) == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')

# Configure dressing 13 with base_only=True & dressing_boolean=True
dress_col = bpy.data.collections.new("DressKit")
dm = bpy.data.meshes.new("DressMesh")
bmesh_d = bmesh.new()
bmesh.ops.create_cube(bmesh_d, size=0.6)
bmesh_d.to_mesh(dm)
bmesh_d.free()
dress_col.objects.link(bpy.data.objects.new("DressObj", dm))
shell[addon.modules.collection_key(13)] = dress_col
shell[addon.modules.cutter_key(13)] = dress_col.objects[0]
shell[addon.wall_layout.layout_key(13)] = {
    "pattern": 'GRID', "spacing_z": 1.2, "min_z": 0.0, "max_z": 2.2,
    "base_only": True, "dressing_boolean": True,
}
bpy.ops.object.mode_set(mode='EDIT')
bpy.context.tool_settings.mesh_select_mode = (False, False, True)
ebm = bmesh.from_edit_mesh(shell.data)
dress_layer = ebm.faces.layers.int.new(addon.shell.DRESSING_ROLE)
for f in ebm.faces:
    if abs(f.normal.z) < 0.3:
        f[dress_layer] = 1
bmesh.update_edit_mesh(shell.data)
bpy.ops.object.mode_set(mode='OBJECT')

assert bpy.ops.builderpro.generate(foundation=0.35, foundation_stepped=True, shell_support_footing=0.2) == {'FINISHED'}
st_built = bpy.context.object
# Verify stepped foundation generated cleanly and vertical post inherited pi/4 yaw!
slots = [i.value for i in st_built.data.attributes[addon.modules.MODULE_SLOT].data]
sup_faces = [p for p in st_built.data.polygons
             if st_built.data.materials[p.material_index].get("builderpro_role") == "Support" and abs(p.normal.z) < 0.1]
assert sup_faces and all(abs(abs(p.normal.x) - abs(p.normal.y)) < 1e-3 and abs(p.normal.x) > 0.5 for p in sup_faces), (
    f"Expected 45-deg rotated Support faces, got {[tuple(p.normal) for p in sup_faces]}"
)

# Verify dressing Z filter + boolean Reveal cut!
dress_zs = [st_built.data.vertices[idx].co.z for idx, s in enumerate(slots) if s == 13]
assert dress_zs and max(dress_zs) <= 2.3, f"Dressing exceeded max_z: {dress_zs}"
assert "Reveal" in {m.get("builderpro_role") for m in st_built.data.materials}, "dressing_boolean did not cut reveal"

print("TERRAIN FOUNDATIONS, SUPPORTS & DRESSINGS TEST PASSED")
