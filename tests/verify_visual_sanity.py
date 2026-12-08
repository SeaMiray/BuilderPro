"""Automated mesh sanity and optional visual render verification for all 6 construction methods."""

import argparse
import importlib
from pathlib import Path
import sys

import bpy
from mathutils import Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
addon = importlib.import_module("extension")
addon.register()


def parse_args():
    if "--" not in sys.argv:
        return argparse.Namespace(render_dir="")
    parser = argparse.ArgumentParser()
    parser.add_argument("--render-dir", default="")
    return parser.parse_args(sys.argv[sys.argv.index("--") + 1:])


args = parse_args()
scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1.0

buildings = []
for idx, (method, label, _) in enumerate(addon.construction_methods.METHODS):
    col = scene.collection
    loc = Vector((idx * 14.0, 0.0, 0.0))
    fp = addon.create_footprint(col, loc, 8.5, 6.8, 1.0, name=f"Sanity_{method}_FP")
    addon.select(bpy.context, fp)
    settings = addon.generation_defaults() | addon.defaults_for(method, 'HEISEI') | {
        "construction_method": method,
        "seed": 100 + idx,
    }
    stage = addon.BuildStage()
    try:
        bpy.context.view_layer.update()
        prepared = stage.prepare(bpy.context, fp, None, settings)
        target = addon.apply_build(col, fp, settings, prepared)
        target.name = f"Sanity_{method}"
        buildings.append(target)
    finally:
        stage.clean()

bpy.context.view_layer.update()
for b in buildings:
    report = addon.inspector.inspect_building(bpy.context, b)
    m = report.metrics
    assert m["error_count"] == 0, f"{b.name} had errors: {report.issues}"
    assert m["triangles"] > 0, f"{b.name} has zero triangles"
    assert m["uv_layers"] >= 1, f"{b.name} missing UV map"
    assert m["materials"] >= 2, f"{b.name} missing materials"

# District mix sanity check
district_fps = []
for i in range(6):
    fp = addon.create_footprint(scene.collection, Vector((i * 12.0, 20.0, 0.0)), 8.0, 7.0, 1.0, name=f"Dist_{i}")
    fp["builderpro_lot_key"] = f"dist_{i}"
    district_fps.append(fp)
bpy.ops.object.select_all(action='DESELECT')
for fp in district_fps:
    fp.select_set(True)
bpy.context.view_layer.objects.active = district_fps[0]
assert bpy.ops.builderpro.generate_district(era='MIXED', construction_mix='MIXED', seed=77) == {'FINISHED'}
bpy.context.view_layer.update()
district_buildings = [o for o in scene.objects if o.get("builderpro_batch")]
assert len(district_buildings) == 6
for b in district_buildings:
    rep = addon.inspector.inspect_building(bpy.context, b)
    assert rep.metrics["error_count"] == 0, f"District building {b.name} had errors: {rep.issues}"

if args.render_dir:
    out_dir = Path(args.render_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cam_data = bpy.data.cameras.new("SanityCam")
    cam_obj = bpy.data.objects.new("SanityCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj
    scene.render.resolution_x = 640
    scene.render.resolution_y = 360
    scene.render.engine = 'BLENDER_WORKBENCH'
    cam_obj.location = (35.0, -28.0, 18.0)
    cam_obj.rotation_euler = (1.1, 0.0, 0.0)
    scene.render.filepath = str(out_dir / "overview.png")
    bpy.ops.render.render(write_still=True)

print(f"VISUAL SANITY OK: {len(buildings)} methods + {len(district_buildings)} district buildings, 0 errors")
