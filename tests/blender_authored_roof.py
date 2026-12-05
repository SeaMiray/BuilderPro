"""Verify material-preserving placement on a concave, sloped roof in Blender."""

import sys
from collections import Counter
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.shell import ROOF_ROLE
from extension.drainage import GUTTER_HANGER_SLOT, PIPE_BRACKET_SLOT


extension.register()
roof_mesh = bpy.data.meshes.new("L-shaped roof")
outline = ((0, 0), (8, 0), (8, 2), (3, 2), (3, 6), (0, 6))
roof_mesh.from_pydata([(x, y, 3 + 0.4 * y) for x, y in outline], [], [tuple(range(len(outline)))])
roof_mesh.materials.append(bpy.data.materials.new("Authored roof material"))
roof_uv = roof_mesh.uv_layers.new(name="Roof UV")
for index in range(len(roof_mesh.loops)):
    roof_uv.uv[index].vector = (0.2, 0.6)
roof = bpy.data.objects.new("L-shaped roof", roof_mesh)
bpy.context.collection.objects.link(roof)
extension.select(bpy.context, roof)
bpy.ops.object.mode_set(mode='EDIT')
bm = bmesh.from_edit_mesh(roof_mesh)
next(iter(bm.faces)).select_set(True)
assert bpy.ops.builderpro.tag_roof() == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
assert roof_mesh.attributes[ROOF_ROLE].data[0].value == 1

equipment = bpy.data.collections.new("Roof equipment")
equipment.objects.link(bpy.data.objects.new("Roof equipment component", bpy.data.objects["Cube"].data))
assert bpy.ops.builderpro.bind_module(slot=12, collection_name=equipment.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(roof_cover="KAWARA_IBUSHI", detail_spacing=1.4) == {'FINISHED'}
building = bpy.context.object
mesh = building.data
assert len(mesh.polygons) == 1
assert mesh.materials[0] == roof_mesh.materials[0]
assert all((value.vector - Vector((0.2, 0.6))).length < 1e-6 for value in mesh.uv_layers["Roof UV"].uv)
slots = [item.value for item in mesh.attributes[extension.modules.MODULE_SLOT].data]
counts = Counter(slots)
assert counts[11] > 200 and counts[12] > 2
assert counts[15] > 0 and not counts[16]
angles = mesh.attributes[extension.modules.MODULE_ROTATION].data
roof_normal = Vector((0, -0.4, 1)).normalized()
for index, slot in enumerate(slots):
    if slot == 0:
        continue
    x, y, z = mesh.vertices[index].co
    assert x < 3.0001 or y < 2.0001
    assert abs(z - (3 + 0.4 * y)) < 2e-5
    direction = Euler(angles[index].vector[:]).to_matrix() @ Vector((0, 0, 1))
    assert direction.dot(roof_normal if slot in (11, 15) else Vector((0, 0, 1))) > 0.99999
assert bpy.ops.builderpro.bake() == {'FINISHED'}
assert len(bpy.context.object.data.polygons) > 100

extension.select(bpy.context, building)
assert bpy.ops.builderpro.generate(rain_gutters=True) == {'FINISHED'}
assert any(entry["status"] == "NO_WALL" for entry in building.data["builderpro_drain_report"].values())
assert "Gutter" in {mat.get("builderpro_role") for mat in building.data.materials if mat}
assert bpy.ops.builderpro.generate(rafter_spacing=0.455, purlin_spacing=1.35) == {'FINISHED'}
framed_mesh = building.data
framed = Counter(item.value for item in framed_mesh.attributes[extension.modules.MODULE_SLOT].data)
assert framed[extension.facade_kits.RAFTER_SLOT] > 0 and framed[extension.facade_kits.PURLIN_SLOT] > 0

extension.select(bpy.context, roof)
bpy.ops.object.mode_set(mode='EDIT')
assert bpy.ops.builderpro.tag_roof(enabled=False) == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
assert ROOF_ROLE not in roof_mesh.attributes


def build_authored(name, vertices, faces, tagged):
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, [], faces)
    obj = bpy.data.objects.new(name, data)
    bpy.context.collection.objects.link(obj)
    layer = data.attributes.new(ROOF_ROLE, 'INT', 'FACE')
    for index in tagged:
        layer.data[index].value = 1
    extension.select(bpy.context, obj)
    assert bpy.ops.builderpro.generate(roof_cover="KAWARA_IBUSHI", rain_gutters=True) == {'FINISHED'}
    return bpy.context.object.data


hip_vertices = [(-.4, -.4, 3), (8.4, -.4, 3), (8.4, 6.4, 3), (-.4, 6.4, 3),
                (3, 3, 4.7), (5, 3, 4.7)]
hip_faces = [(0, 1, 5, 4), (1, 2, 5), (2, 3, 4, 5), (3, 0, 4)]
wall_outline = [(0, 0), (8, 0), (8, 6), (0, 6)]
hip_vertices.extend((x, y, z) for z in (0, 3.2) for x, y in wall_outline)
hip_faces.extend((i + 6, (i + 1) % 4 + 6, (i + 1) % 4 + 10, i + 10) for i in range(4))
hip = build_authored("Authored hip", hip_vertices, hip_faces, range(4))
hip_slots = Counter(item.value for item in hip.attributes[extension.modules.MODULE_SLOT].data)
assert hip_slots[15] > 40 and hip_slots[16] > 35
assert len(hip["builderpro_drain_report"]) == 4
assert all(entry["status"] == "AUTO" for entry in hip["builderpro_drain_report"].values())
gutter_edges = Counter(edge for p in hip.polygons
                       if hip.materials[p.material_index] and hip.materials[p.material_index].get("builderpro_role") == "Gutter"
                       for edge in p.edge_keys)
assert set(gutter_edges.values()) == {2}
assert "Downspout" in {mat.get("builderpro_role") for mat in hip.materials if mat}
assert "Valley Flashing" not in {mat.get("builderpro_role") for mat in hip.materials if mat}
hip_building = bpy.context.object
chosen_eave = next(iter(hip["builderpro_drain_report"].keys()))
assert bpy.ops.builderpro.move_drain(side=int(chosen_eave[1:]), position=0.6) == {'FINISHED'}
assert hip_building.data["builderpro_drain_report"][chosen_eave]["status"] == "MANUAL"
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert abs(hip_building.data["builderpro_drain_report"][chosen_eave]["fraction"] - 0.6) < 1e-6
assert bpy.ops.builderpro.generate(rafter_spacing=0.455, rain_gutters=False) == {'FINISHED'}
structure = Counter(item.value for item in hip_building.data.attributes[extension.modules.MODULE_SLOT].data)
assert structure[extension.facade_kits.RIDGE_BEAM_SLOT] == 1
assert structure[extension.facade_kits.WALL_PLATE_SLOT] == 4

valley = build_authored("Authored valley", [(0, 0, 4.5), (8, 0, 4.5), (8, 3, 3), (0, 3, 3),
                                          (8, 6, 4.5), (0, 6, 4.5)], [(0, 1, 2, 3), (3, 2, 4, 5)],
                       range(2))
valley_slots = Counter(item.value for item in valley.attributes[extension.modules.MODULE_SLOT].data)
assert not valley_slots[15] and not valley_slots[16]
assert all(abs(valley.vertices[i].co.y - 3.0) >= 0.18 for i, slot in
           enumerate(valley.attributes[extension.modules.MODULE_SLOT].data) if slot.value == 11)
assert len([p for p in valley.polygons if valley.materials[p.material_index]
            and valley.materials[p.material_index].get("builderpro_role") == "Valley Flashing"]) == 2
assert "builderpro_drain_report" not in valley
assert bpy.ops.builderpro.generate(rafter_spacing=0.455) == {'FINISHED'}
structure = Counter(item.value for item in bpy.context.object.data.attributes[extension.modules.MODULE_SLOT].data)
assert not structure[extension.facade_kits.RIDGE_BEAM_SLOT] and not structure[extension.facade_kits.WALL_PLATE_SLOT]

fascia_points = [(0, 0, 3), (8, 0, 3), (8, 3, 4.5), (0, 3, 4.5),
                 (0, 0, 2.88), (4, 0, 2.88), (8, 0, 2.88), (4, 0, 3)]
panels = [(0, 1, 2, 3), (4, 5, 7, 0), (5, 6, 1, 7)]
covered = build_authored("Roof with a continuous fascia", fascia_points, panels, (0,))
support_slots = Counter(item.value for item in covered.attributes[extension.modules.MODULE_SLOT].data)
assert support_slots[GUTTER_HANGER_SLOT] > 8 and not support_slots[PIPE_BRACKET_SLOT]
partial = build_authored("Roof with a partial fascia", fascia_points, panels[:-1], (0,))
assert all(item.value != GUTTER_HANGER_SLOT for item in partial.attributes[extension.modules.MODULE_SLOT].data)

extension.unregister()
print("BuilderPro authored roof checks passed")
