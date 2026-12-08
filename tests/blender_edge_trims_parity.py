"""Verify Item 9: CURVE sweep profiles, Use Wall Booleans, 90-degree corner bending, per-variant bounds, Top Edge & Roof Crease."""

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

# 1. Closed & Open CURVE sweep profiles
assert bpy.ops.builderpro.add_starter(kind='PARTS') == {'FINISHED'}
curve_obj = next(o for o in bpy.data.objects if o.get(addon.starter_templates.KIND) == 'PROFILE_CURVE')
res_closed = addon.edge_modules.check_profile(curve_obj, 1.0, addon.edge_modules.HORIZONTAL_TRIMS[0], 'XY')
assert len(res_closed[0]) >= 4 and res_closed[2] is True

open_curve_data = bpy.data.curves.new("OpenProfileCurve", 'CURVE')
open_curve_data.dimensions = '2D'
sp = open_curve_data.splines.new('POLY')
sp.points.add(2)
sp.points[0].co = (0.0, 0.0, 0.0, 1.0)
sp.points[1].co = (0.08, 0.04, 0.0, 1.0)
sp.points[2].co = (0.12, 0.12, 0.0, 1.0)
sp.use_cyclic_u = False
open_curve = bpy.data.objects.new("OpenProfileCurve", open_curve_data)
scene.collection.objects.link(open_curve)
res_open = addon.edge_modules.check_profile(open_curve, 1.0, addon.edge_modules.HORIZONTAL_TRIMS[1], 'XY')
assert len(res_open[0]) == 3 and res_open[2] is False

# 2. Shell with Use Wall Booleans (opening cuts edge trim) + 90° miter_corners + Curve sweep + Top Edge & Roof Crease
shell_mesh = bpy.data.meshes.new("TrimParityShell")
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=4.0)
for v in bm.verts:
    v.co.z += 2.0
bm.to_mesh(shell_mesh)
bm.free()

shell = bpy.data.objects.new("TrimParityShell", shell_mesh)
scene.collection.objects.link(shell)
addon.select(bpy.context, shell)
assert bpy.ops.builderpro.prepare_face_roles() == {'FINISHED'}

wall_slot = addon.wall_roles.WALL_ROLES['WALL_A']
for p in shell.data.polygons:
    if p.normal.z > 0.9:
        p.material_index = addon.wall_roles.material_index(shell.data, 'ROOF_FLAT')
    elif p.normal.z < -0.9:
        p.material_index = addon.wall_roles.material_index(shell.data, 'BASE_A')
    else:
        p.material_index = addon.wall_roles.material_index(shell.data, 'WALL_A')

# Window kit for wall slot
win_col = bpy.data.collections.new("TrimBoolWin")
win_m = bpy.data.meshes.new("WinM")
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=1.0)
for v in bm.verts:
    v.co.y *= 0.2
bm.to_mesh(win_m)
bm.free()
win_obj = bpy.data.objects.new("WinObj", win_m)
win_col.objects.link(win_obj)
shell[addon.modules.collection_key(wall_slot)] = win_col
shell[addon.wall_layout.layout_key(wall_slot)] = {"pattern": 'SINGLE', "mounting": 'OPENING'}

# Add an interior horizontal mid-wall edge to test use_wall_booleans cutting across opening
bpy.ops.object.mode_set(mode='EDIT')
bm = bmesh.from_edit_mesh(shell.data)
bm.faces.ensure_lookup_table()
front_face = next(f for f in bm.faces if f.normal.y < -0.9)
front_edges = list(front_face.edges)
vert_edges = [e for e in front_edges if abs(e.verts[0].co.z - e.verts[1].co.z) > 1.0]
sub = bmesh.ops.subdivide_edges(bm, edges=vert_edges, cuts=1)
mid_verts = [ele for ele in sub["geom"] if isinstance(ele, bmesh.types.BMVert)]
assert len(mid_verts) == 2
res = bmesh.ops.connect_vert_pair(bm, verts=mid_verts)
crease = bm.edges.layers.float.new(addon.edge_modules.CREASE_EDGE)
bm.edges.ensure_lookup_table()
mid_edge = next(e for e in bm.edges if all(abs(v.co.z - 2.0) < 0.05 and v.co.y < -1.9 for v in e.verts))
mid_edge[crease] = 0.05
top_edge = next(e for e in bm.edges if all(v.co.z > 3.9 for v in e.verts))
top_edge[crease] = 1.0
bmesh.update_edit_mesh(shell.data)
bpy.ops.object.mode_set(mode='OBJECT')

# Configure Trim A (HORIZONTAL_TRIMS[0]) with open CURVE profile + use_wall_booleans=True
trim_a = addon.edge_modules.HORIZONTAL_TRIMS[0]
shell[addon.edge_modules.NATIVE_TRIMS] = True
shell[addon.edge_modules.layout_key(trim_a)] = {
    "mode": 'PROFILE',
    "profile": open_curve,
    "profile_axes": 'XY',
    "use_wall_booleans": True,
    "uv_scale": 2.0,
}

# Configure ROOF_CREASE_SLOT (84) with a bent 2-variant collection + miter_corners=True
var_col = bpy.data.collections.new("TrimVarCol")
for name, length in (("A_Short", 0.5), ("B_Long", 1.2)):
    vm = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co.x *= length
        v.co.y *= 0.12
        v.co.z *= 0.12
    bm.to_mesh(vm)
    bm.free()
    var_col.objects.link(bpy.data.objects.new(name, vm))

roof_crease = addon.edge_modules.ROOF_CREASE_SLOT
shell[addon.modules.collection_key(roof_crease)] = var_col
shell[addon.edge_modules.layout_key(roof_crease)] = {
    "mode": 'REPEAT',
    "part_selection": 'ORDERED',
    "bend_mesh": True,
    "miter_corners": True,
    "scale_y": 1.2,
    "scale_random": 0.1,
    "offset_jitter": 0.01,
}

bpy.context.view_layer.update()
assert bpy.ops.builderpro.generate() == {'FINISHED'}
built = bpy.context.object
# Open curve split across center opening -> left piece ends <= -0.45 and right piece starts >= +0.45 (leaving window clear!)
trim_verts_front = [
    v.co.x for p in built.data.polygons
    if (m := built.data.materials[p.material_index]) is not None and m.get("builderpro_role") == "Edge Trim"
    for vi in p.vertices for v in (built.data.vertices[vi],)
]
assert any(x < -0.5 for x in trim_verts_front) and any(x > 0.5 for x in trim_verts_front)
assert not any(-0.35 < x < 0.35 for x in trim_verts_front), "use_wall_booleans failed to clear the opening!"

# Also verify 90° miter bending did not collapse or error when bending around corner edges
bpy.ops.object.mode_set(mode='OBJECT')
bm2 = bmesh.new()
bmesh.ops.create_cube(bm2, size=4.0)
for v in bm2.verts:
    v.co.z += 2.0
corner_m = bpy.data.meshes.new("CornerBendShell")
bm2.to_mesh(corner_m)
bm2.free()
corner_shell = bpy.data.objects.new("CornerBendShell", corner_m)
scene.collection.objects.link(corner_shell)
addon.select(bpy.context, corner_shell)
assert bpy.ops.builderpro.prepare_face_roles() == {'FINISHED'}
for p in corner_shell.data.polygons:
    p.material_index = addon.wall_roles.material_index(corner_shell.data, 'ROOF_FLAT' if p.normal.z > 0.9 else 'WALL_A')
bpy.ops.object.mode_set(mode='EDIT')
cbm = bmesh.from_edit_mesh(corner_shell.data)
ccrease = cbm.edges.layers.float.new(addon.edge_modules.CREASE_EDGE)
for e in cbm.edges:
    if all(v.co.z > 3.9 for v in e.verts):
        e[ccrease] = 0.15  # Trim B
bmesh.update_edit_mesh(corner_shell.data)
bpy.ops.object.mode_set(mode='OBJECT')
trim_b = addon.edge_modules.HORIZONTAL_TRIMS[1]
corner_shell[addon.edge_modules.NATIVE_TRIMS] = True
corner_shell[addon.modules.collection_key(trim_b)] = var_col
corner_shell[addon.edge_modules.layout_key(trim_b)] = {
    "mode": 'REPEAT',
    "part_selection": 'ORDERED',
    "bend_mesh": True,
    "miter_corners": True,
}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
cb_built = bpy.context.object
assert len(cb_built.data.polygons) > 12

print("EDGE TRIMS PARITY TEST PASSED")
