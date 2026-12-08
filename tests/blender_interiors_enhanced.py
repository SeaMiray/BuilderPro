"""Verify Item 11D: Interior wall thickness, 2D partitions with doorways, open shell slicing, random furniture rot/jitter and stairs."""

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

# Furniture & interior door kits
furn_col = bpy.data.collections.new("FurnKit")
fm = bpy.data.meshes.new("Chair")
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=0.5)
bm.to_mesh(fm)
bm.free()
furn_col.objects.link(bpy.data.objects.new("Chair", fm))

door_col = bpy.data.collections.new("DoorKit")
door_col.objects.link(bpy.data.objects.new("IntDoor", fm))

# 1. Footprint building with interior_wall_thickness, partition_grid_2d, stairs, random rot & jitter
fp = addon.create_footprint(scene.collection, Vector((0, 0, 0)), 10.0, 8.0, 1.0, name="IntEnhFP")
addon.select(bpy.context, fp)
assert bpy.ops.builderpro.bind_module(slot=addon.geometry.INTERIOR_SLOT, collection_name=furn_col.name) == {'FINISHED'}
assert bpy.ops.builderpro.bind_module(slot=addon.geometry.INTERIOR_DOOR_SLOT, collection_name=door_col.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(
    floors=3,
    floor_slabs=True,
    partition_spacing=2.6,
    partition_grid_2d=True,
    interior_wall_thickness=0.14,
    interior_stairs=True,
    interior_random_rot=True,
    interior_jitter=0.15,
) == {'FINISHED'}
built = bpy.context.object
roles = {m.get("builderpro_role") for m in built.data.materials}
assert "Interior Wall" in roles, f"Missing Interior Wall: {roles}"
assert "Stairs" in roles, f"Missing Stairs: {roles}"
assert "Partition" in roles, f"Missing Partition: {roles}"

slots = [i.value for i in built.data.attributes[addon.modules.MODULE_SLOT].data]
assert addon.geometry.INTERIOR_DOOR_SLOT in slots, "2D partition grid should auto-place interior doors"
rots = [i.vector[:] for i, s in zip(built.data.attributes[addon.modules.MODULE_ROTATION].data, slots) if s == addon.geometry.INTERIOR_SLOT]
assert len({round(r[2], 3) for r in rots}) > 1, "Expected varied random interior Z rotations"

# 2. Non-manifold / open shell floor extraction when interior_allow_open_shell=True
open_m = bpy.data.meshes.new("OpenTubeShell")
bm = bmesh.new()
# Create a 4-wall vertical box with NO bottom or top cap (open non-manifold shell!)
vs_b = [bm.verts.new((x, y, 0.0)) for x, y in ((-4, -4), (4, -4), (4, 4), (-4, 4))]
vs_t = [bm.verts.new((x, y, 6.5)) for x, y in ((-4, -4), (4, -4), (4, 4), (-4, 4))]
for i in range(4):
    j = (i + 1) % 4
    bm.faces.new((vs_b[i], vs_b[j], vs_t[j], vs_t[i]))
bm.to_mesh(open_m)
bm.free()
open_obj = bpy.data.objects.new("OpenTubeShell", open_m)
scene.collection.objects.link(open_obj)
addon.select(bpy.context, open_obj)
assert bpy.ops.builderpro.generate(
    auto_interior=True,
    interior_allow_open_shell=True,
    floors=2,
    height=2.8,
) == {'FINISHED'}
open_built = bpy.context.object
assert "Floor" in {m.get("builderpro_role") for m in open_built.data.materials if m is not None}

print("ENHANCED INTERIORS TEST PASSED")
