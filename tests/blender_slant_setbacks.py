"""Verify Adopted Feature #7: Building Standards Act Slant-Line Setback Cuts (SLOPED_ROOF & STEPPED_SETBACK)."""

import importlib
from pathlib import Path
import sys

import bpy
from mathutils import Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
addon = importlib.import_module("extension")
from extension import inspector, slant_setbacks
from extension.geometry import ROOF_THICKNESS

addon.register()
scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1.0

# 1. SLOPED_ROOF mode (木造軸組: 母屋下がり)
fp1 = addon.create_footprint(scene.collection, Vector((0, 0, 0)), 8.0, 7.0, 1.0, name="SlantWoodFP")
addon.select(bpy.context, fp1)
assert bpy.ops.builderpro.generate(
    floors=3,
    height=2.8,
    style='GABLE',
    construction_method='TRADITIONAL_WOOD',
    slant_enabled=True,
    slant_mode='AUTO',  # should resolve to SLOPED_ROOF
    road_slant_enabled=True,
    road_width=4.0,
    road_setback=0.5,
    road_slant_slope='1.25',
    north_slant_enabled=True,
    north_angle=0.0,
    north_base_height='5.0',
    north_slant_slope=1.25,
    north_boundary_offset=0.5,
) == {'FINISHED'}
wood_obj = bpy.context.object
origin1, outline1 = addon.read_outline(fp1, 1.0)
env1 = slant_setbacks.SlantEnvelope(outline1, outline1[:2], wood_obj["builderpro_settings"])
assert env1.resolved_mode('TRADITIONAL_WOOD', 'AUTO') == 'SLOPED_ROOF'

wood_mesh = wood_obj.data
front_top = max(v.co.z for v in wood_mesh.vertices if v.co.y < outline1[0][1] + 0.3)
north_top = max(v.co.z for v in wood_mesh.vertices if v.co.y > outline1[2][1] - 0.3)
assert front_top < 7.2, f"Expected front road slant cut below 7.2m, got {front_top:.2f}m"
assert north_top < 6.8, f"Expected north slant cut below 6.8m, got {north_top:.2f}m"
for poly in wood_mesh.polygons:
    for vi in poly.vertices:
        v = wood_mesh.vertices[vi].co
        limit = env1.max_height_at(v.x, v.y) + ROOF_THICKNESS + 0.08
        assert v.z <= limit, f"Vertex ({v.x:.2f}, {v.y:.2f}, {v.z:.2f}) exceeded slant envelope {limit:.2f}"

wood_report = inspector.inspect_building(bpy.context, wood_obj)
wood_errors = [i for i in wood_report.issues if i.severity == 'ERROR']
assert not wood_errors, f"SLOPED_ROOF Inspector errors: {wood_errors}"

# 2. STEPPED_SETBACK mode (RC: セットバック・ルーフバルコニー)
fp2 = addon.create_footprint(scene.collection, Vector((20, 0, 0)), 10.0, 9.0, 1.0, name="SlantRCFP")
addon.select(bpy.context, fp2)
assert bpy.ops.builderpro.generate(
    floors=4,
    height=3.0,
    style='FLAT',
    construction_method='RC',
    slant_enabled=True,
    slant_mode='AUTO',  # should resolve to STEPPED_SETBACK
    road_slant_enabled=True,
    road_width=4.0,
    road_setback=0.5,
    road_slant_slope='1.25',
    north_slant_enabled=True,
    north_angle=0.0,
    north_base_height='5.0',
    north_slant_slope=1.25,
    north_boundary_offset=0.5,
) == {'FINISHED'}
rc_obj = bpy.context.object
rc_roles = {m.get("builderpro_role") for m in rc_obj.data.materials if m is not None}
assert "Balcony Waterproofing" in rc_roles, f"Missing Balcony Waterproofing: {rc_roles}"
assert "Balcony Parapet" in rc_roles, f"Missing Balcony Parapet: {rc_roles}"

ground_ys = [v.co.y for v in rc_obj.data.vertices if 0.2 <= v.co.z <= 2.8]
upper_ys = [v.co.y for v in rc_obj.data.vertices if v.co.z >= 9.2]
assert ground_ys and upper_ys
span_ground = max(ground_ys) - min(ground_ys)
span_upper = max(upper_ys) - min(upper_ys)
assert span_upper < span_ground - 0.5, f"Expected upper setback span {span_upper:.2f} < ground {span_ground:.2f}"

rc_report = inspector.inspect_building(bpy.context, rc_obj)
rc_errors = [i for i in rc_report.issues if i.severity == 'ERROR']
assert not rc_errors, f"STEPPED_SETBACK Inspector errors: {rc_errors}"

# 3. District shared north_angle
north_lot = addon.create_footprint(scene.collection, Vector((0, 20, 0)), 8.0, 7.0, 1.0, name="NorthLot")
south_lot = addon.create_footprint(scene.collection, Vector((0, 34, 0)), 8.0, 7.0, 1.0, opposite=True, name="SouthLot")
bpy.ops.object.select_all(action='DESELECT')
north_lot.select_set(True)
south_lot.select_set(True)
bpy.context.view_layer.objects.active = north_lot
assert bpy.ops.builderpro.generate_district(
    houses=1, shops=0, apartments=0,
    slant_enabled=True, north_angle=0.35,
) == {'FINISHED'}
built_district = [o for o in scene.objects if o.get("builderpro_batch")]
assert len(built_district) == 2
for b in built_district:
    s = b["builderpro_settings"]
    assert s["slant_enabled"] is True
    assert abs(s["north_angle"] - 0.35) < 1e-4

print("SLANT SETBACKS TEST PASSED")
