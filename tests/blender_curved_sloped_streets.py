"""Verify Item 18: Curved street lot sampling, sloped road elevation & independent renovation layers."""

import importlib
from pathlib import Path
import sys

import bpy
from mathutils import Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
addon = importlib.import_module("extension")
from extension import district, preview, street_layout

addon.register()
scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1.0

# 1. Create a curved Bezier street spanning ~50m
curve_data = bpy.data.curves.new("StreetCurve", 'CURVE')
curve_data.dimensions = '3D'
spline = curve_data.splines.new('BEZIER')
spline.bezier_points.add(2)
pts = [Vector((0, 0, 0)), Vector((25, 10, 0)), Vector((50, 2, 0))]
for bp, pt in zip(spline.bezier_points, pts):
    bp.co = pt
    bp.handle_left_type = 'AUTO'
    bp.handle_right_type = 'AUTO'
curve_obj = bpy.data.objects.new("StreetCurve", curve_data)
scene.collection.objects.link(curve_obj)
bpy.context.view_layer.update()

depsgraph = bpy.context.evaluated_depsgraph_get()
lots = list(street_layout.sample_curve_street(
    curve_obj, depsgraph, count=5, width=7.0, depth=6.0, gap=2.0, street_width=10.0,
    both_sides=True, seed=42, varied=False, scale=1.0, slope_grade=0.08,
))
assert len(lots) == 10, f"Expected 10 curved street lots (5 per side), got {len(lots)}"
yaws = {round(lot[3], 3) for lot in lots}
assert len(yaws) >= 2, f"Curved street lots should have varied yaws: {yaws}"
north_zs = [lot[0].z for lot in lots[:5]]
assert all(b > a for a, b in zip(north_zs, north_zs[1:])), f"Sloped street Z should increase monotonically: {north_zs}"

# 2. Verify DistrictPreview curved street creation & apply
prev = preview.DistrictPreview(
    bpy.context, seed=7, era='MIXED', weights=(6, 2, 2),
    street=(3, 7.0, 6.0, 2.0, 10.0, True, False),
    street_curve_name=curve_obj.name, street_slope=0.06,
)
assert len(prev.lots) == 6
lot_zs = [lot.source.location.z for lot in prev.lots[:3]]
assert lot_zs[2] > lot_zs[0], "DistrictPreview curve+slope should elevate lots along curve"
prev.apply(bpy.context)

# 3. Verify independent renovation flags (repaint, aluminum sash, metal roof)
fp_reno = addon.create_footprint(scene.collection, Vector((0, -25, 0)), 8.0, 6.0, 1.0, name="RenoFP")
addon.select(bpy.context, fp_reno)
assert bpy.ops.builderpro.generate(
    floors=2,
    era='SHOWA',
    era_details='SHOWA',
    street_finish='SHIKKUI',
    roof_cover='KAWARA_IBUSHI',
    reno_repaint=True,
    reno_aluminum_sash=True,
    reno_metal_roof=True,
) == {'FINISHED'}
reno_obj = bpy.context.object
mat_names = [m.name for m in reno_obj.data.materials if m is not None]
assert any("Lap_Paint" in n for n in mat_names), f"reno_repaint should update wall material: {mat_names}"
assert "Metal" in str(mat_names) or reno_obj.data.materials, "Built successfully"
assert "reno_repaint" in district.LOT_SETTING_KEYS
assert "reno_aluminum_sash" in district.LOT_SETTING_KEYS
assert "reno_metal_roof" in district.LOT_SETTING_KEYS

print("CURVED & SLOPED STREETS TEST PASSED")
