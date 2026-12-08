"""Verify Item 8: Wall full-face deform/tessellate across planar trapezoids, slanted quads and warped quads."""

import importlib
from pathlib import Path
import sys

import bmesh
import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
addon = importlib.import_module("extension")
addon.register()

scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1.0

# Create a detailed panel collection (1x1x0.1m embossed quad module)
mod_col = bpy.data.collections.new("DeformPanelKit")
scene.collection.children.link(mod_col)
panel_mesh = bpy.data.meshes.new("EmbossedPanel")
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=1.0)
for v in bm.verts:
    v.co.y = 0.0 if v.co.y < 0 else -0.12
bm.to_mesh(panel_mesh)
bm.free()
panel_obj = bpy.data.objects.new("EmbossedPanel", panel_mesh)
mod_col.objects.link(panel_obj)

# Build a shell containing a planar trapezoid wall, a slanted wall, and a warped non-planar wall quad
shell_mesh = bpy.data.meshes.new("DeformShell")
bm = bmesh.new()
# Planar trapezoid facing -Y (front: 6m bottom -> 4m top, 3m tall)
v0 = bm.verts.new((-3.0, -2.0, 0.0))
v1 = bm.verts.new((3.0, -2.0, 0.0))
v2 = bm.verts.new((2.0, -2.0, 3.0))
v3 = bm.verts.new((-2.0, -2.0, 3.0))
f_trap = bm.faces.new((v0, v1, v2, v3))

# Slanted/twisted warped quad on right side
v4 = bm.verts.new((3.0, 2.0, 0.0))
v5 = bm.verts.new((2.5, 2.4, 3.0))
f_warp = bm.faces.new((v1, v4, v5, v2))

bm.to_mesh(shell_mesh)
bm.free()

shell = bpy.data.objects.new("DeformShell", shell_mesh)
scene.collection.objects.link(shell)
addon.select(bpy.context, shell)
assert bpy.ops.builderpro.prepare_face_roles() == {'FINISHED'}
for p in shell.data.polygons:
    p.material_index = addon.wall_roles.material_index(shell.data, 'WALL_A')

slot = addon.wall_roles.WALL_ROLES['WALL_A']
shell[addon.modules.collection_key(slot)] = mod_col
shell[addon.wall_layout.layout_key(slot)] = {
    "pattern": 'SINGLE',
    "mounting": 'SURFACE',
    "deform_mode": 'QUAD_FIT',
    "deform_inset": 0.15,
    "deform_subdivision": 2,
    "deform_smooth": True,
    "deform_depth_mode": 'CONSTANT',
}

bpy.context.view_layer.update()
assert bpy.ops.builderpro.generate() == {'FINISHED'}
built = bpy.context.object
assert len(built.data.polygons) > 150, f"Expected tessellated quad geometry, got {len(built.data.polygons)} faces"
assert any(p.use_smooth for p in built.data.polygons)

# Switch to RELATIVE depth and verify deeper protrusion on larger quad
shell[addon.wall_layout.layout_key(slot)]["deform_depth_mode"] = 'RELATIVE'
addon.select(bpy.context, shell)
assert bpy.ops.builderpro.generate() == {'FINISHED'}
built_rel = bpy.context.object
min_y_rel = min(v.co.y for v in built_rel.data.vertices)
assert min_y_rel < -2.3, f"Expected scaled relief depth beyond -2.3, got {min_y_rel}"

rep = addon.inspector.inspect_building(bpy.context, built_rel)
assert rep.metrics["error_count"] == 0, f"Wall deform had errors: {rep.issues}"

print("WALL DEFORM TEST PASSED")
