"""Verify Instanced Hierarchy bake (shared linked Mesh datablocks) and pre-export cleanup."""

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

assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
fp = bpy.context.object
assert bpy.ops.builderpro.generate(
    construction_method='WOOD_FRAME',
    style='GABLE',
    rain_gutters=True,
    equipment_electric=True,
    equipment_ac=True,
    equipment_entry=True,
) == {'FINISHED'}
building = bpy.context.object

# Test SINGLE_MESH backwards-compatibility
addon.select(bpy.context, building)
assert bpy.ops.builderpro.bake(bake_mode='SINGLE_MESH', clean_for_export=True) == {'FINISHED'}
single = bpy.context.object
assert single.type == 'MESH'
assert not single.modifiers
assert single.get("builderpro_version") is None

# Test INSTANCED_HIERARCHY
addon.select(bpy.context, building)
assert bpy.ops.builderpro.bake(bake_mode='INSTANCED_HIERARCHY', clean_for_export=True) == {'FINISHED'}
root = bpy.context.object
assert root.type == 'EMPTY'
mesh_children = [c for c in root.children if c.type == 'MESH']
assert len(mesh_children) > 20, f"Expected >20 instanced children, got {len(mesh_children)}"

base_children = [c for c in mesh_children if c.name.endswith("· Base")]
assert len(base_children) == 1
base = base_children[0]
# Zero loose anchor vertices on baked base mesh
bm = bmesh.new()
bm.from_mesh(base.data)
loose = [v for v in bm.verts if not v.link_faces and not v.link_edges]
bm.free()
assert len(loose) == 0, f"Base mesh still had {len(loose)} loose vertices"

inst_children = [c for c in mesh_children if c != base]
unique_inst_meshes = {c.data.as_pointer() for c in inst_children}
assert len(unique_inst_meshes) < len(inst_children), "Expected shared linked Mesh datablocks across instances"
assert all(min(c.scale) >= 0 for c in inst_children), "Negative object scale should not leak into export hierarchy"
assert all(len(c.data.uv_layers) >= 1 for c in mesh_children), "Every exported mesh must have a UV layer"

# Verify inspector passes with 0 errors on the instanced hierarchy
rep = addon.inspector.inspect_building(bpy.context, root)
assert rep.metrics["error_count"] == 0, f"Instanced export had inspector errors: {rep.issues}"

# Test standalone cleanup operator
bpy.ops.mesh.primitive_plane_add()
plane = bpy.context.object
plane.scale = (-1.0, 1.0, 1.0)
plane.data.materials.append(bpy.data.materials.new("Used"))
plane.data.materials.append(bpy.data.materials.new("Unused"))
while plane.data.uv_layers:
    plane.data.uv_layers.remove(plane.data.uv_layers[0])
addon.select(bpy.context, plane)
assert bpy.ops.builderpro.export_cleanup() == {'FINISHED'}
assert plane.scale[:] == (1.0, 1.0, 1.0)
assert len(plane.data.materials) == 1
assert len(plane.data.uv_layers) == 1

print("INSTANCED BAKE TEST PASSED")
