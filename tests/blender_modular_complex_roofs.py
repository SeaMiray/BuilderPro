"""Verify Item 10: Authored flat roof parapet/scupper, tile stagger/chaos, eave extend, 4-piece Modular roof, concave HIP & multi-ridge GABLE."""

import importlib
from collections import Counter
from math import cos
from pathlib import Path
import sys

import bmesh
import bpy
from mathutils import Vector
from mathutils.geometry import normal

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
addon = importlib.import_module("extension")
addon.register()
from extension.geometry import generate, segments

scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1.0

# 1. Authored shell with flat roof + AUTO construction method gets parapet, coping, and scupper drain!
flat_shell_m = bpy.data.meshes.new("AuthoredFlatShell")
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=1.0)
for v in bm.verts:
    v.co.x *= 6.0
    v.co.y *= 5.0
    v.co.z = (v.co.z + 0.5) * 3.5
bm.to_mesh(flat_shell_m)
bm.free()
flat_shell = bpy.data.objects.new("AuthoredFlatShell", flat_shell_m)
scene.collection.objects.link(flat_shell)
addon.select(bpy.context, flat_shell)
assert bpy.ops.builderpro.prepare_face_roles() == {'FINISHED'}
for p in flat_shell.data.polygons:
    role = 'ROOF_FLAT' if p.normal.z > 0.9 else ('BASE_A' if p.normal.z < -0.9 else 'WALL_A')
    p.material_index = addon.wall_roles.material_index(flat_shell.data, role)
assert bpy.ops.builderpro.generate(construction_method='AUTO', parapet=0.6, metal_coping=True, flat_roof_drains=True) == {'FINISHED'}
flat_built = bpy.context.object
roles = {m.get("builderpro_role") for m in flat_built.data.materials}
assert {"Parapet Coping", "Downspout", "Trim"} <= roles, f"Missing flat roof parts: {roles}"

# 2. Authored sloped roof + authored_eave_extend
gable_m = bpy.data.meshes.new("AuthoredGableExtend")
verts = [
    (-3, -3, 0), (3, -3, 0), (3, 3, 0), (-3, 3, 0),
    (-3, -3, 3), (3, -3, 3), (3, 3, 3), (-3, 3, 3),
    (-3, 0, 4.8), (3, 0, 4.8),
]
faces = [
    (0, 3, 2, 1),
    (0, 1, 5, 4), (1, 2, 6, 9, 5), (2, 3, 7, 6), (3, 0, 4, 8, 7),
    (4, 5, 9, 8), (6, 7, 8, 9),
]
gable_m.from_pydata(verts, [], faces)
gable_obj = bpy.data.objects.new("AuthoredGableExtend", gable_m)
scene.collection.objects.link(gable_obj)
addon.select(bpy.context, gable_obj)
assert bpy.ops.builderpro.prepare_face_roles() == {'FINISHED'}
for p in gable_obj.data.polygons:
    role = 'ROOF_SLOPE' if p.normal.z > 0.3 else ('BASE_A' if p.normal.z < -0.9 else 'WALL_A')
    p.material_index = addon.wall_roles.material_index(gable_obj.data, role)
assert bpy.ops.builderpro.generate(authored_eave_extend=0.65, roof_cover='METAL') == {'FINISHED'}
ext_built = bpy.context.object
assert min(v.co.y for v in ext_built.data.vertices) < -3.4, "authored_eave_extend did not push eave outward"

# 3. MODULAR 4-piece roof & tile stagger / chaos
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
assert bpy.ops.builderpro.generate(
    style='GABLE', roof_cover='MODULAR',
    tile_spacing=0.35, tile_row_spacing=0.32,
    tile_chaos_pos=0.01, tile_chaos_rot=0.05, tile_chaos_scale=0.05
) == {'FINISHED'}
mod_b = bpy.context.object
channels = dict(mod_b.data.get(addon.modules.NAMED_CHANNELS, {}))
assert {"roof.mod_middle", "roof.mod_side", "roof.mod_corner_out"} <= set(channels), f"Got channels {channels}"

# Stagger on ceramic kawara
addon.select(bpy.context, mod_b)
assert bpy.ops.builderpro.generate(
    style='GABLE', roof_cover='KAWARA_IBUSHI',
    tile_stagger=0.5, tile_chaos_pos=0.01
) == {'FINISHED'}

# 4. Concave Polygon Hip Roofs (L, T, U shapes, with eave=0 and eave=0.25)
L_SHAPE = [(0, 0), (9, 0), (9, 3), (4, 3), (4, 7), (0, 7)]
T_SHAPE = [(0, 0), (10, 0), (10, 4), (7, 4), (7, 9), (3, 9), (3, 4), (0, 4)]
U_SHAPE = [(0, 0), (10, 0), (10, 8), (7, 8), (7, 3), (3, 3), (3, 8), (0, 8)]
for shape_pts, label in ((L_SHAPE, "L"), (T_SHAPE, "T"), (U_SHAPE, "U")):
    for eave in (0.0, 0.25):
        res = generate(shape_pts, floors=1, height=3.0, bay_width=2.7, window_width=1.25,
                       style='HIP', pitch=0.5, eave=eave, foundation=0.2, floor_slabs=True,
                       rain_gutters=True, roof_cover='SLATE')
        rf = [f for f, role in zip(res.faces, res.roles) if role in ("Roof", "Trim")]
        counts = Counter(tuple(sorted(edge)) for face in rf for edge in segments(face))
        assert counts and set(counts.values()) == {2}, f"{label} eave={eave} non-manifold: {Counter(counts.values())}"
        upper_normals = [normal([Vector(res.vertices[i]) for i in f]) for f in rf if res.roles[res.faces.index(f)] == "Roof"]
        slope_faces = [n for n in upper_normals if n.z > 0.1]
        assert len(slope_faces) == len(shape_pts), f"{label} expected {len(shape_pts)} roof slopes, got {len(slope_faces)}"
        assert all(abs(n.z - cos(0.5)) < 1e-4 for n in slope_faces)
        assert "Valley Flashing" in set(res.roles)

# 5. Multi-Ridge Intersecting Gable on L-shape & T-shape
for shape_pts, label in ((L_SHAPE, "L"), (T_SHAPE, "T")):
    res_g = generate(shape_pts, floors=1, height=3.0, bay_width=2.7, window_width=1.25,
                     style='GABLE', pitch=0.5, eave=0.25, foundation=0.2, floor_slabs=True,
                     rain_gutters=True, multi_ridge_gable=True)
    rf = [f for f, role in zip(res_g.faces, res_g.roles) if role in ("Roof", "Trim")]
    counts = Counter(tuple(sorted(edge)) for face in rf for edge in segments(face))
    assert counts and set(counts.values()) == {2}, f"Multi-gable {label} non-manifold: {Counter(counts.values())}"
    assert "Valley Flashing" in set(res_g.roles), f"Multi-gable {label} should produce Valley Flashing"

print("MODULAR & COMPLEX ROOFS TEST PASSED")
