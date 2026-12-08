"""Verify Item 12: Procedural Auto-Massing (including overhang supports) and Use Evaluated Source Mesh."""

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

# 1. Auto-Massing styles produce valid role-tagged 3D shells + overhang pilotis places auto support posts
for style in ('STEPPED_TOWER', 'L_WING', 'T_WING', 'U_COURT', 'STACKED_SETBACK'):
    assert bpy.ops.builderpro.auto_massing(massing_style=style, floors=3, auto_build=False) == {'FINISHED'}
    obj = bpy.context.object
    assert addon.shell.is_shell(obj)
    assert addon.wall_roles.has_role_materials(obj.data)
    assert bpy.ops.builderpro.generate(parapet=0.45, metal_coping=True) == {'FINISHED'}
    rep = addon.inspector.inspect_building(bpy.context, bpy.context.object)
    assert rep.metrics["error_count"] == 0, f"Massing {style} errors: {rep.issues}"

assert bpy.ops.builderpro.auto_massing(massing_style='OVERHANG_PILOTIS', floors=2, auto_build=True) == {'FINISHED'}
pilotis_built = bpy.context.object
assert "Support" in {m.get("builderpro_role") for m in pilotis_built.data.materials} or (
    addon.geometry.SUPPORT_POST_SLOT in [i.value for i in pilotis_built.data.attributes[addon.modules.MODULE_SLOT].data]
), "OVERHANG_PILOTIS with auto_overhang_supports should place vertical supports"

# 2. Use Evaluated Mesh on a footprint with a Bevel modifier (chamfered octagonal footprint -> HIP roof)
fp = addon.create_footprint(scene.collection, Vector((20, 0, 0)), 8.0, 8.0, 1.0, name="ModFP")
bevel = fp.modifiers.new("CornerBevel", 'BEVEL')
bevel.affect = 'VERTICES'
bevel.offset_type = 'OFFSET'
bevel.width = 1.2
bevel.segments = 1

addon.select(bpy.context, fp)
assert bpy.ops.builderpro.generate(use_evaluated_source=True, style='HIP', floors=1) == {'FINISHED'}
mod_built = bpy.context.object
# Beveled square has 8 sides -> HIP drain report has 8 sides!
assert len(mod_built.data.get("builderpro_drain_report", {})) == 0  # rain_gutters was off; check roof slopes = 8
roof_slopes = [p for p in mod_built.data.polygons
               if mod_built.data.materials[p.material_index].get("builderpro_role") == "Roof" and p.normal.z > 0.1]
assert len(roof_slopes) == 8, f"Expected 8 beveled hip facets from evaluated modifier, got {len(roof_slopes)}"

# Verify Use Evaluated Mesh on an authored shell with Solidify / Array / Mirror modifier
shell_m = bpy.data.meshes.new("HalfMass")
# Half box mirrored across X=0
import bmesh
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=4.0)
for v in bm.verts:
    v.co.x += 2.0
    v.co.z += 2.0
bm.to_mesh(shell_m)
bm.free()
half_obj = bpy.data.objects.new("HalfMass", shell_m)
scene.collection.objects.link(half_obj)
addon.select(bpy.context, half_obj)
assert bpy.ops.builderpro.prepare_face_roles() == {'FINISHED'}
for p in half_obj.data.polygons:
    p.material_index = addon.wall_roles.material_index(half_obj.data, 'ROOF_FLAT' if p.normal.z > 0.9 else 'WALL_A')
mirror = half_obj.modifiers.new("MirrorX", 'MIRROR')
mirror.use_axis = (True, False, False)
mirror.use_bisect_axis = (True, False, False)
assert bpy.ops.builderpro.generate(use_evaluated_source=True) == {'FINISHED'}
mirrored_built = bpy.context.object
xs = [v.co.x for v in mirrored_built.data.vertices]
assert min(xs) < -3.5 and max(xs) > 3.5, f"Expected mirrored span -4..+4, got {min(xs)}..{max(xs)}"

print("AUTO-MASSING & EVALUATED SOURCE TEST PASSED")
