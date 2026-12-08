"""Verify Quality Inspector issue detection, viewport focus, quick fixes and zero errors on 6 methods."""

import importlib
from pathlib import Path
import sys

import bmesh
import bpy
from mathutils import Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
addon = importlib.import_module("extension")
addon.register()

scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1.0

# 1. All 6 construction methods must inspect with 0 errors.
for idx, (method, _label, _) in enumerate(addon.construction_methods.METHODS):
    fp = addon.create_footprint(scene.collection, Vector((idx * 12.0, 0.0, 0.0)), 8.0, 6.0, 1.0, name=f"Method_{method}")
    addon.select(bpy.context, fp)
    assert bpy.ops.builderpro.generate(construction_method=method, seed=10 + idx) == {'FINISHED'}
    b = bpy.context.object
    rep = addon.inspector.inspect_building(bpy.context, b)
    assert rep.metrics["error_count"] == 0, f"{method} errors: {rep.issues}"
    assert rep.metrics["triangles"] > 10
    assert rep.metrics["instances"] > 0

# 2. Test operator execution, focus, and report storage.
assert bpy.ops.builderpro.inspect_building(scope='ACTIVE') == {'FINISHED'}
assert bpy.ops.builderpro.inspect_building(scope='SCENE') == {'FINISHED'}
last_b = bpy.context.object
assert "builderpro_last_inspection" in last_b
assert bpy.ops.builderpro.focus_issue(object_name=last_b.name, issue_index=0) == {'FINISHED'}

# 3. Inject defects onto a mesh and verify detection + quick fixes.
mesh = bpy.data.meshes.new("BrokenBuildingMesh")
bm = bmesh.new()
# Cube with inverted normals (inward) + degenerate face + duplicate Z-fighting face + loose vert
v0 = bm.verts.new((-2, -2, 0))
v1 = bm.verts.new((2, -2, 0))
v2 = bm.verts.new((2, 2, 0))
v3 = bm.verts.new((-2, 2, 0))
v4 = bm.verts.new((-2, -2, 3))
v5 = bm.verts.new((2, -2, 3))
v6 = bm.verts.new((2, 2, 3))
v7 = bm.verts.new((-2, 2, 3))
# Inverted winding closed box
bm.faces.new((v0, v1, v2, v3))
bm.faces.new((v7, v6, v5, v4))
bm.faces.new((v1, v0, v4, v5))
bm.faces.new((v2, v1, v5, v6))
bm.faces.new((v3, v2, v6, v7))
bm.faces.new((v0, v3, v7, v4))
# Degenerate zero-area face
d0 = bm.verts.new((0, 0, 5))
d1 = bm.verts.new((0, 0, 5))
d2 = bm.verts.new((0.0001, 0, 5))
bm.faces.new((d0, d1, d2))
# Loose vertex
bm.verts.new((10, 10, 10))
bm.to_mesh(mesh)
bm.free()

mat_used = bpy.data.materials.new("UsedMat")
mat_unused = bpy.data.materials.new("UnusedMat")
mesh.materials.append(mat_used)
mesh.materials.append(mat_unused)

broken = bpy.data.objects.new("BrokenMeshObj", mesh)
scene.collection.objects.link(broken)
broken.scale = (-1.0, 2.0, 1.0)
addon.select(bpy.context, broken)
bpy.context.view_layer.update()

rep = addon.inspector.inspect_building(bpy.context, broken)
codes = {issue.code for issue in rep.issues}
assert {"NEGATIVE_SCALE", "MISSING_UV", "DEGENERATE_FACES", "INVERTED_NORMALS",
        "LOOSE_VERTICES", "UNUSED_MATERIALS"} <= codes, f"Missing expected codes in {codes}"

# Also add duplicate Z-fighting plane on a clean mesh to verify Z_FIGHTING detection & cleanup
zf_mesh = bpy.data.meshes.new("ZFightMesh")
bm = bmesh.new()
va = bm.verts.new((0, 0, 0))
vb = bm.verts.new((2, 0, 0))
vc = bm.verts.new((2, 2, 0))
vd = bm.verts.new((0, 2, 0))
bm.faces.new((va, vb, vc, vd))
va2 = bm.verts.new((0, 0, 0.0002))
vb2 = bm.verts.new((2, 0, 0.0002))
vc2 = bm.verts.new((2, 2, 0.0002))
vd2 = bm.verts.new((0, 2, 0.0002))
bm.faces.new((va2, vb2, vc2, vd2))
bm.to_mesh(zf_mesh)
bm.free()
zf_obj = bpy.data.objects.new("ZFightObj", zf_mesh)
scene.collection.objects.link(zf_obj)
zf_rep = addon.inspector.inspect_building(bpy.context, zf_obj)
assert "Z_FIGHTING" in {i.code for i in zf_rep.issues}
assert bpy.ops.builderpro.quick_fix_all(object_name=zf_obj.name) == {'FINISHED'}
assert len(zf_obj.data.polygons) == 1

# Run quick fix all on broken object and check resolution
assert bpy.ops.builderpro.quick_fix_all(object_name=broken.name) == {'FINISHED'}
fixed_rep = addon.inspector.inspect_building(bpy.context, broken)
assert fixed_rep.metrics["error_count"] == 0, f"Remaining errors after fix: {fixed_rep.issues}"
assert len(broken.data.materials) == 1
assert len(broken.data.uv_layers) == 1
assert broken.scale[:] == (1.0, 1.0, 1.0)

# inspect_scene must skip hidden wire source footprints (no false MISSING_UV)
sources = {o.get("builderpro_source").name for o in scene.objects if o.get("builderpro_source")}
assert sources
scene_reports = addon.inspector.inspect_scene(bpy.context)
assert not ({r.object_name for r in scene_reports} & sources)

print("INSPECTOR TEST PASSED")
