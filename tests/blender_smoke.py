"""Run from the project root with Blender -b --factory-startup --python-exit-code 1."""

import importlib
import sys
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
from mathutils import Euler, Vector


sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
addon = importlib.import_module("extension")
addon.register()

scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 0.5
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
footprint = bpy.context.object
assert round(footprint.dimensions.x * 0.5, 6) == 8
untouched = bpy.data.objects["Cube"]
untouched_mesh = untouched.data
assert bpy.ops.builderpro.generate(style='GABLE') == {'FINISHED'}
building = bpy.context.object
mesh = building.data
assert building["builderpro_source"] == footprint
assert {mat["builderpro_role"] for mat in mesh.materials} == {
    "Wall", "Roof", "Reveal", "Frame", "Glass", "Foundation", "Floor", "Trim",
}
assert len(mesh.uv_layers["UVMap"].uv) == len(mesh.loops)
assert max(vertex.co.z for vertex in mesh.vertices) * 0.5 > 7
assert bpy.ops.builderpro.generate(floors=4, style='FLAT', parapet=0.5, trim=0.16,
                                  corner_posts=0.22) == {'FINISHED'}
assert bpy.context.object == building
assert building["builderpro_settings"]["floors"] == 4
assert "Support" in {mat["builderpro_role"] for mat in building.data.materials}
assert bpy.ops.builderpro.bake() == {'FINISHED'}
baked = bpy.context.object
assert baked.data != building.data
assert baked.get("builderpro_version") is None
assert len(baked.data.polygons) == len(building.data.polygons)
assert untouched.data == untouched_mesh

kit = bpy.data.collections.new("Custom Window Kit")
part = bpy.data.objects.new("Custom Window Component", untouched_mesh)
kit.objects.link(part)
addon.select(bpy.context, footprint)
assert bpy.ops.builderpro.bind_module(slot=2, collection_name=kit.name) == {'FINISHED'}
assert bpy.ops.builderpro.bind_module(slot=9, collection_name=kit.name) == {'FINISHED'}
assert bpy.ops.builderpro.bind_module(slot=10, collection_name=kit.name) == {'FINISHED'}
for slot in (11, 12, 13, 14):
    assert bpy.ops.builderpro.bind_module(slot=slot, collection_name=kit.name) == {'FINISHED'}
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_mode(type='EDGE')
bpy.ops.mesh.select_all(action='DESELECT')
import bmesh
editable = bmesh.from_edit_mesh(footprint.data)
editable.edges.ensure_lookup_table()
editable.edges[0].select_set(True)
assert bpy.ops.builderpro.tag_wall(slot=2) == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
addon.select(bpy.context, building)
assert bpy.ops.builderpro.generate() == {'FINISHED'}
modifier = addon.modules.placement_modifier(building)
assert modifier is not None
assert len(building.data.attributes[addon.modules.MODULE_SLOT].data) == len(building.data.vertices)
slots = [item.value for item in building.data.attributes[addon.modules.MODULE_SLOT].data]
assert slots.count(2) in (8, 12)
assert slots.count(9) == 40
assert slots.count(10) == 16
assert slots.count(11) == 0
assert slots.count(12) == 4
assert slots.count(13) == 24
assert slots.count(14) == 16
anchors = sum(value > 0 for value in slots)
depsgraph = bpy.context.evaluated_depsgraph_get()
evaluated = building.evaluated_get(depsgraph)
assert not list(evaluated.modifiers[0].node_warnings)
surface_faces = len(evaluated.data.polygons)
assert sum(item.is_instance and item.object.original == part for item in depsgraph.object_instances) == anchors
assert bpy.ops.builderpro.bake() == {'FINISHED'}
assert len(bpy.context.object.data.polygons) == surface_faces + anchors * len(part.data.polygons)
assert not getattr(modifier.properties.inputs, modifier.node_group["builderpro_realize_input"]).value
addon.select(bpy.context, building)
assert bpy.ops.builderpro.generate(style='GABLE', tile_spacing=0.5, tile_row_spacing=0.4,
                                  partition_spacing=2) == {'FINISHED'}
assert "Partition" in {mat["builderpro_role"] for mat in building.data.materials}
slots = [item.value for item in building.data.attributes[addon.modules.MODULE_SLOT].data]
angles = [item.vector[:] for item in building.data.attributes[addon.modules.MODULE_ROTATION].data]
tile_indices = [index for index, slot in enumerate(slots) if slot == 11]
assert len(tile_indices) > 100
tile_normals = [Euler(angles[index]).to_matrix() @ Vector((0, 0, 1)) for index in tile_indices]
assert min(v.y for v in tile_normals) < -0.49
assert max(v.y for v in tile_normals) > 0.49
assert len(set(round(building.data.vertices[i].co.z, 4) for i in tile_indices)) > 4
assert bpy.ops.builderpro.generate(style='HIP', rain_gutters=True) == {'FINISHED'}
assert {"Gutter", "Downspout", "Gutter Fitting"} <= {
    mat["builderpro_role"] for mat in building.data.materials
}
assert bpy.ops.builderpro.generate(style='GABLE', rain_gutters=False) == {'FINISHED'}

profile_mesh = bpy.data.meshes.new("Pointed Arch Profile")
profile_mesh.from_pydata([(-1, 0, -1), (1, 0, -1), (1, 0, 0.4), (0, 0, 1.2), (-1, 0, 0.4)],
                         [], [(0, 1, 2, 3, 4)])
profile = bpy.data.objects.new("Pointed Arch Profile", profile_mesh)
addon.select(bpy.context, footprint)
assert bpy.ops.builderpro.bind_module(slot=2, collection_name=kit.name,
                                     profile_name=profile.name) == {'FINISHED'}
addon.select(bpy.context, building)
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert all(len(polygon.vertices) == 4 for polygon in building.data.polygons
           if building.data.materials[polygon.material_index]["builderpro_role"] == "Reveal")
assert any(len(polygon.vertices) == 3
           and building.data.materials[polygon.material_index]["builderpro_role"] == "Wall"
           for polygon in building.data.polygons)
slots = [item.value for item in building.data.attributes[addon.modules.MODULE_SLOT].data]

shell_mesh = bpy.data.meshes.new("Sloped Walls")
shell_mesh.from_pydata([(-6, 0, 0), (6, 0, 0), (6, 1, 6), (-6, 1, 6),
                       (6, 4, 0), (6, 4, 6)], [], [(0, 1, 2, 3), (1, 4, 5, 2)])
shell = bpy.data.objects.new("Sloped Walls", shell_mesh)
scene.collection.objects.link(shell)
shell.location = (13, 7, 2)
shell.rotation_euler.z = 0.35
wall_material = bpy.data.materials.new("Original Plaster")
shell_mesh.materials.append(wall_material)
uv_layer = shell_mesh.uv_layers.new(name="Source UV")
for index in shell_mesh.polygons[1].loop_indices:
    uv_layer.uv[index].vector = (0.125, 0.375)
addon.select(bpy.context, shell)
assert bpy.ops.builderpro.bind_module(slot=3, collection_name=kit.name,
                                     profile_name=profile.name) == {'FINISHED'}
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_mode(type='FACE')
bpy.ops.mesh.select_all(action='DESELECT')
editable = bmesh.from_edit_mesh(shell_mesh)
editable.faces.ensure_lookup_table()
editable.faces[0].select_set(True)
assert bpy.ops.builderpro.tag_wall(slot=3, domain='FACE') == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
assert bpy.ops.builderpro.generate(bay_width=2.7) == {'FINISHED'}
dressed = bpy.context.object
assert dressed.location[:] == shell.location[:]
assert len(shell_mesh.polygons) == 2
assert shell_mesh.materials[0] == dressed.data.materials[0]
dressed_slots = dressed.data.attributes[addon.modules.MODULE_SLOT].data
assert sum(item.value == 3 for item in dressed_slots) == 2
authored_face = next(face for face in dressed.data.polygons
                     if len(face.vertices) == 4 and dressed.data.materials[face.material_index] == wall_material)
assert all(dressed.data.uv_layers["Source UV"].uv[index].vector[:] == (0.125, 0.375)
           for index in authored_face.loop_indices)
front_faces = [face for face in dressed.data.polygons
               if len(face.vertices) == 3 and dressed.data.materials[face.material_index] == wall_material]
# The visible wall area excludes exactly two apertures of 0.9 m² each.
from math import hypot

assert abs(sum(face.area for face in front_faces) * 0.25 - (6 * hypot(0.5, 3) - 1.8)) < 2e-5
assert set(authored_face.edge_keys).intersection(edge for face in front_faces for edge in face.edge_keys)

addon.select(bpy.context, dressed)
assert bpy.ops.builderpro.generate(fit_windows=True, window_width=0.8) == {'FINISHED'}
dressed_slots = dressed.data.attributes[addon.modules.MODULE_SLOT].data
scales = dressed.data.attributes[addon.modules.MODULE_SCALE].data
fit_scales = [scale.vector[:] for slot, scale in zip(dressed_slots, scales) if slot.value == 3]
assert len(fit_scales) == 2
assert all(abs(x - 0.8) < 1e-6 and y == 1.0 and z > 1.0 for x, y, z in fit_scales)
bpy.context.view_layer.update()
depsgraph = bpy.context.evaluated_depsgraph_get()
assert not list(addon.modules.placement_modifier(dressed.evaluated_get(depsgraph)).node_warnings)
evaluated_scales = [item.matrix_world.to_scale() for item in depsgraph.object_instances
                    if item.is_instance and item.parent and item.parent.original == dressed]
assert len(evaluated_scales) == 2
assert all(abs(value.x - 0.8) < 1e-5 and abs(value.y - 1) < 1e-5 and value.z > 1
           for value in evaluated_scales)

cutter_mesh = bpy.data.meshes.new("Tapered Window Cutter")
cutter_mesh.from_pydata([(-1, -.4, -1), (1, -.4, -1), (1, -.4, 1), (-1, -.4, 1),
                         (-.45, .2, -.45), (.45, .2, -.45), (.45, .2, .45), (-.45, .2, .45)],
                        [], [(0, 1, 2, 3), (7, 6, 5, 4), (1, 0, 4, 5), (2, 1, 5, 6),
                             (3, 2, 6, 7), (0, 3, 7, 4)])
cutter_object = bpy.data.objects.new("Tapered Window Cutter", cutter_mesh)
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
cut_source = bpy.context.object
assert bpy.ops.builderpro.bind_module(slot=1, collection_name=kit.name,
                                     cutter_name=cutter_object.name) == {'FINISHED'}
count_before = len(bpy.data.objects)
assert bpy.ops.builderpro.generate(floors=1, fit_windows=False, style='FLAT') == {'FINISHED'}
cut_building = bpy.context.object
assert len(bpy.data.objects) == count_before + 1
assert not any(obj.name.startswith("BuilderPro Temporary ") for obj in bpy.data.objects)
result = cut_building.data
reveals = [p for p in result.polygons if result.materials[p.material_index]["builderpro_role"] == "Reveal"]
assert reveals and any(abs(p.normal.x) > 0.1 and abs(p.normal.y) > 0.1 for p in reveals)
wall_faces = [p for p in result.polygons if result.materials[p.material_index]["builderpro_role"] == "Wall"]
assert wall_faces
# Distinct cross-sections at the outer and inner faces prove the cutter was evaluated in 3D.
outer_levels = {round(result.vertices[i].co.z, 3) for p in reveals for i in p.vertices
                if abs(result.vertices[i].co.y + 6.0) < 1e-4}
inner_levels = {round(result.vertices[i].co.z, 3) for p in reveals for i in p.vertices
                if abs(result.vertices[i].co.y + 5.64) < 1e-4}
assert len(outer_levels) == len(inner_levels) == 2 and outer_levels != inner_levels, (
    outer_levels, inner_levels, bpy.context.scene.cursor.location[:], cut_source.location[:],
    [(round(p.center.x, 2), round(p.center.y, 2)) for p in reveals][:16])

def roof_kit_collections(building):
    tree = addon.modules.placement_modifier(building).node_group
    return {node.inputs["Collection"].default_value for node in tree.nodes
            if node.bl_idname == "GeometryNodeCollectionInfo"}


for roof_type in ('GABLE', 'HIP'):
    assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
    assert bpy.ops.builderpro.generate(style=roof_type, roof_cover='KAWARA_IBUSHI') == {'FINISHED'}
    ceramic_building = bpy.context.object
    tile_slots = Counter(item.value for item in ceramic_building.data.attributes[addon.modules.MODULE_SLOT].data)
    assert tile_slots[11] > 400 and tile_slots[15] > 35 and tile_slots[16] > 20
    roof_parts = roof_kit_collections(ceramic_building)
    assert len(roof_parts) == 3
    if roof_type == 'GABLE':
        gable_parts = roof_parts
    else:
        assert roof_parts == gable_parts
for collection in gable_parts:
    tile = collection.objects[0]
    face_edges = Counter(edge for face in tile.data.polygons for edge in face.edge_keys)
    assert set(face_edges.values()) == {2}
assert bpy.ops.builderpro.generate(style='SHED', roof_cover='METAL') == {'FINISHED'}
assert addon.modules.placement_modifier(ceramic_building) is None
assert "Roof Seam" in {mat["builderpro_role"] for mat in ceramic_building.data.materials}
assert bpy.ops.builderpro.generate(rain_gutters=True) == {'FINISHED'}
assert ceramic_building.data["builderpro_drain_report"]["1"]["status"] == 'AUTO'
previous = ceramic_building.data
try:
    bpy.ops.builderpro.move_drain(side=1, position=0.5)
except RuntimeError as error:
    assert "conflicts" in str(error)
else:
    raise AssertionError("A downpipe was placed over a window")
assert ceramic_building.data == previous
assert bpy.ops.builderpro.move_drain(side=1, position=0.95) == {'FINISHED'}
assert ceramic_building.data["builderpro_drain_report"]["1"]["status"] == 'MANUAL'
assert abs(ceramic_building.data["builderpro_drain_report"]["1"]["fraction"] - 0.95) < 1e-5
assert bpy.ops.builderpro.generate(eave=0.5) == {'FINISHED'}
assert ceramic_building.data["builderpro_drain_report"]["1"]["status"] == 'MANUAL'
assert bpy.ops.builderpro.generate(style='FLAT', flat_roof_drains=True, parapet=0.48) == {'FINISHED'}
assert bpy.ops.builderpro.move_drain(side=2, position=0.88) == {'FINISHED'}
assert list(ceramic_building.data["builderpro_drain_report"].keys()) == ["2"]
assert ceramic_building.data["builderpro_drain_report"]["2"]["status"] == 'MANUAL'

from extension.geometry import generate, partition_layout, polygon_grid
from extension.drainage import outlet_position

settings = dict(floors=1, height=3, bay_width=2.7, window_width=1.25,
                style="FLAT", pitch=0.5, eave=0.4, foundation=0.2, floor_slabs=True)
concave = [(0, 0), (5, 0), (5, 2), (3, 2), (3, 4), (0, 4)]
assert generate(concave, **settings).faces
points = list(polygon_grid(concave, 0.7, 0.2, 42))
assert points and points == list(polygon_grid(concave, 0.7, 0.2, 42))
assert points != list(polygon_grid(concave, 0.7, 0.2, 43))
assert all(x < 3 or y < 2 for x, y in points)
assert list(partition_layout(concave, 1.3)) == [(4 / 3, 0, 5), (8 / 3, 0, 3)]
assert outlet_position(8, [(0, 0.6), (2, 6)]) == (7.86, "AUTO")
assert outlet_position(8, [(0, 8)]) == (None, "BLOCKED")
assert outlet_position(8, [(2, 6)], 0.5)[1] == "FALLBACK"


def topology(mesh, role):
    edges = Counter()
    adjacency = defaultdict(set)
    for face, face_role in zip(mesh.faces, mesh.roles):
        if face_role == role:
            for a, b in zip(face, face[1:] + face[:1]):
                edges[tuple(sorted((a, b)))] += 1
                adjacency[a].add(b)
                adjacency[b].add(a)
    unseen = set(adjacency)
    components = 0
    while unseen:
        components += 1
        pending = [unseen.pop()]
        while pending:
            neighbors = adjacency[pending.pop()] & unseen
            unseen.difference_update(neighbors)
            pending.extend(neighbors)
    return components, set(edges.values())


for style, outlets in (("FLAT", 0), ("SHED", 1), ("GABLE", 2), ("HIP", 4)):
    for rectangle in ([(0, 0), (8, 0), (8, 6), (0, 6)], [(0, 0), (5, 0), (5, 5), (0, 5)],
                      [(0, 0), (0, 6), (-8, 6), (-8, 0)]):
        result = generate(rectangle, **dict(settings, style=style), rain_gutters=True, slots=(11,))
        assert topology(result, "Downspout") == (outlets, {2} if outlets else set()), style
        if outlets:
            assert topology(result, "Gutter") == (1 if style == "HIP" else outlets, {2}), (
                style, rectangle, topology(result, "Gutter"), result.drain_report)
            assert len([anchor for anchor in result.anchors if anchor[2] == 11]) > 25
parapet = generate([(0, 0), (8, 0), (8, 6), (0, 6)], **settings, parapet=0.5)
assert topology(parapet, "Trim") == (1, {2})
with_scupper = generate([(0, 0), (8, 0), (8, 6), (0, 6)], **settings,
                        parapet=0.5, flat_roof_drains=True)
assert topology(with_scupper, "Downspout") == (1, {2})
scupper_faces = [face for face, role in zip(with_scupper.faces, with_scupper.roles)
                 if role == "Reveal" and all(with_scupper.vertices[i][2] > 3.16 for i in face)]
assert len(scupper_faces) == 4
assert any({round(with_scupper.vertices[i][1], 3) for i in face} == {0.0, 0.15} for face in scupper_faces)
clockwise = generate([(0, 0), (0, 6), (8, 6), (8, 0)], **dict(settings, style='HIP'),
                     rain_gutters=True, drain_overrides={"1": 0.04})
assert clockwise.drain_report["1"]["status"] == "MANUAL"
assert abs(clockwise.drain_report["1"]["fraction"] - 0.04) < 1e-6

try:
    generate([(0, 0), (5, 5), (0, 5), (5, 0)], **settings)
except ValueError:
    pass
else:
    raise AssertionError("A self-crossing footprint must be rejected")

with TemporaryDirectory() as directory:
    path = str(Path(directory) / "roundtrip.blend")
    footprint_name, building_name = footprint.name, building.name
    cut_source_name, cut_building_name = cut_source.name, cut_building.name
    moved_name = ceramic_building.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    building = bpy.data.objects[building_name]
    assert building["builderpro_source"] == bpy.data.objects[footprint_name]
    assert building["builderpro_settings"]["floors"] == 4
    addon.select(bpy.context, building)
    assert bpy.ops.builderpro.generate('INVOKE_DEFAULT', section='ROOF') == {'FINISHED'}
    assert building["builderpro_settings"]["floors"] == 4
    assert "section" not in building["builderpro_settings"] and "section" not in addon.generation_defaults()
    assert addon.modules.placement_modifier(building) is not None
    assert [item.value for item in building.data.attributes[addon.modules.MODULE_SLOT].data] == slots
    assert bpy.data.objects["Sloped Walls"]["builderpro_profile_3"].name == "Pointed Arch Profile"
    assert bpy.data.objects[cut_source_name]["builderpro_cutter_1"].name == "Tapered Window Cutter"
    cut_building = bpy.data.objects[cut_building_name]
    addon.select(bpy.context, cut_building)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert "Reveal" in {mat["builderpro_role"] for mat in cut_building.data.materials}
    moved = bpy.data.objects[moved_name]
    addon.select(bpy.context, moved)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert moved.data["builderpro_drain_report"]["2"]["status"] == "MANUAL"
    addon.select(bpy.context, building["builderpro_source"])
    for slot in (2, 9, 10, 11, 12, 13, 14):
        assert bpy.ops.builderpro.bind_module(slot=slot, collection_name="") == {'FINISHED'}
    addon.select(bpy.context, building)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert addon.modules.placement_modifier(building) is None
    assert addon.modules.MODULE_SLOT not in building.data.attributes

addon.unregister()
print("BuilderPro smoke checks passed")
