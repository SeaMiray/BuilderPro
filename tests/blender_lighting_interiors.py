"""Verify Day/Evening/Night lighting, game-ready interior depth, shutters and DistrictPreview cycling."""

import importlib
from pathlib import Path
import sys

import bpy
from mathutils import Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
addon = importlib.import_module("extension")
addon.register()

scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1.0

# 1. Default DAY build has zero interior depth overhead
fp = addon.create_footprint(scene.collection, Vector((0, 0, 0)), 8.0, 6.0, 1.0, name="LitFP")
addon.select(bpy.context, fp)
assert bpy.ops.builderpro.generate(frontage='HOUSE', floors=2, time_of_day='DAY', interior_depth_mode='NONE') == {'FINISHED'}
b = bpy.context.object
assert "UV_Interior" not in b.data.uv_layers
assert "UV_LightData" not in b.data.uv_layers

# 2. NIGHT build with INTERIOR_CARD emits UV_Interior, UV_LightData, Emissive mats while keeping UVMap active
addon.select(bpy.context, b)
assert bpy.ops.builderpro.generate(
    frontage='SHOP',
    floors=2,
    time_of_day='NIGHT',
    interior_depth_mode='INTERIOR_CARD',
    lighting_seed=7,
    shutter_open_ratio=0.25,
) == {'FINISHED'}
assert "UVMap" in b.data.uv_layers
assert b.data.uv_layers.active.name == "UVMap"
assert b.data.uv_layers["UVMap"].active_render
assert "UV_Interior" in b.data.uv_layers
assert "UV_LightData" in b.data.uv_layers

light_layer = b.data.uv_layers["UV_LightData"]
int_layer = b.data.uv_layers["UV_Interior"]
for uv_data in (light_layer, int_layer):
    for item in uv_data.uv:
        u, v = item.vector
        assert 0.0 <= u <= 1.0 and 0.0 <= v <= 1.0, f"Out-of-range UV ({u}, {v}) in {uv_data.name}"

mat_roles = {m.get("builderpro_role") for m in b.data.materials}
assert "Emissive Shop" in mat_roles or "Emissive Interior" in mat_roles
assert "House Shutter" in mat_roles
shop_mat = next((m for m in b.data.materials if m.get("builderpro_role") == "Emissive Shop"), None)
if shop_mat is not None:
    strength = shop_mat.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value
    assert strength > 0.5

# Check DAY switches emission off cleanly
addon.lighting.update_scene_lighting_materials('DAY')
if shop_mat is not None:
    assert shop_mat.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value == 0.0

# 3. BACKDROP_ROOM stays strictly within footprint XY bounds
fp_verts = [v.co.xy for v in fp.data.vertices]
min_x, max_x = min(p.x for p in fp_verts), max(p.x for p in fp_verts)
min_y, max_y = min(p.y for p in fp_verts), max(p.y for p in fp_verts)

addon.select(bpy.context, b)
assert bpy.ops.builderpro.generate(
    frontage='HOUSE',
    floors=2,
    time_of_day='EVENING',
    interior_depth_mode='BACKDROP_ROOM',
    lighting_seed=12,
    separate_shutters=True,
    shutter_open_ratio=0.30,
    era_details='SHOWA',
) == {'FINISHED'}
mat_roles = {m.get("builderpro_role") for m in b.data.materials}
assert "Interior Curtain" in mat_roles
assert "Emissive Interior" in mat_roles or "Interior Room" in mat_roles

# Verify all interior backdrop vertices remain inside footprint XY bounds (with wall inset)
int_mats = {i for i, m in enumerate(b.data.materials)
            if m.get("builderpro_role") in ("Emissive Interior", "Interior Room", "Interior Curtain")}
for poly in b.data.polygons:
    if poly.material_index in int_mats:
        for vi in poly.vertices:
            co = b.matrix_world @ b.data.vertices[vi].co
            assert min_x - 0.05 <= co.x <= max_x + 0.05 and min_y - 0.05 <= co.y <= max_y + 0.05, (
                f"Interior backdrop protruded outside footprint: {co}"
            )

# Check separable shutter instances & entry lamp anchors
channels = dict(b.data.get(addon.modules.NAMED_CHANNELS, {}))
assert "equip.shutter_leaf" in channels
assert "equip.entry_lamp" in channels

rep = addon.inspector.inspect_building(bpy.context, b)
assert rep.metrics["error_count"] == 0, f"Lighting build had errors: {rep.issues}"

# 4. Verify DistrictPreview.cycle_time_of_day
fp2 = addon.create_footprint(scene.collection, Vector((14.0, 0, 0)), 8.0, 6.0, 1.0, name="DistLitFP")
fp2["builderpro_lot_key"] = "dist_lit_1"
addon.select(bpy.context, fp2)
preview = addon.preview.DistrictPreview(bpy.context, seed=5, era='HEISEI', weights=(2, 1, 0))
try:
    assert preview.time_of_day == 'DAY'
    assert preview.cycle_time_of_day(bpy.context) == 'EVENING'
    assert preview.cycle_time_of_day(bpy.context) == 'NIGHT'
    assert "UV_Interior" in preview.objects[0].data.uv_layers
finally:
    preview.close()

print("LIGHTING & INTERIOR DEPTH TEST PASSED")
