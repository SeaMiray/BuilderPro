"""Verify equipment models, placement, physical pipe joins, units and named overrides."""

from collections import Counter
from math import isclose
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy
from mathutils import Euler, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension import equipment_kits, facade_kits, modules, roof_kits
from extension.geometry import generate
from extension.kit_library import NAMED_ACCESSORY


PORTS = {
    'equip.duct_terminal': ((0, -.034, .04), (0, -.102, -.005)),
    'equip.duct_wall': ((0, -.034, -.080), (0, .002, 0)),
    'equip.duct_elbow': ((0, -.034, -equipment_kits.DUCT_REACH), (equipment_kits.DUCT_REACH, -.034, 0)),
    'equip.slim_duct': ((0, -.034, -.50), (0, -.034, .50)),
}


def equipment_key(key):
    return equipment_kits.SOCKET if key == facade_kits.OUTDOOR_SOCKET else key


def duct_connections(mesh):
    parts = []
    for index, (origin, rotation, key) in enumerate(mesh.anchors):
        if key in PORTS:
            scale = mesh.anchor_scales.get(index, (1, 1, 1))
            transform = Euler(rotation).to_matrix()
            ends = [Vector(origin) + transform @ Vector(tuple(a*b for a, b in zip(point, scale)))
                    for point in PORTS[key]]
            parts.append((key, ends))
    terminals = [i for i, (key, _) in enumerate(parts) if key == 'equip.duct_terminal']
    linked = {i: set() for i in range(len(parts))}
    for i, (key, ends) in enumerate(parts):
        join = ends[:1] if key in ('equip.duct_terminal', 'equip.duct_wall') else ends
        for endpoint in join:
            neighbors = []
            for j, (other_key, other_ends) in enumerate(parts):
                connect = other_ends[:1] if other_key in ('equip.duct_terminal', 'equip.duct_wall') else other_ends
                if i != j and any((endpoint-other).length < .005 for other in connect):
                    neighbors.append(j)
            assert len(neighbors) == 1, (key, endpoint, neighbors)
            linked[i].update(neighbors)
    assert len(terminals) == len(mesh.equipment.units) == len(mesh.equipment.routes)
    for i in terminals:
        seen = {i}
        pending = [i]
        while pending:
            fresh = linked[pending.pop()] - seen
            seen.update(fresh)
            pending.extend(fresh)
        assert sum(parts[j][0] == 'equip.duct_wall' for j in seen) == 1
        assert sum(parts[j][0] == 'equip.duct_terminal' for j in seen) == 1
        terminal = parts[i][1][1]
        [unit] = [box for wall, _, _, _, box in mesh.equipment.units
                  if box.x0 <= wall.local(terminal)[0] <= box.x1
                  and box.y0 <= wall.local(terminal)[1] <= box.y1 and box.z0 <= terminal.z <= box.z1]
        assert terminal.z >= unit.z1-.13, terminal
    for _, _, start_z, _, end_z in mesh.equipment.routes:
        assert end_z > start_z and any(isclose(end_z, level*2.82+2.2) for level in range(2))


base = dict(floors=2, height=2.82, bay_width=2.8, window_width=1.35, pitch=.5, eave=.45,
            foundation=.22, floor_slabs=True, parapet=.48, porch_depth=1.2, deck_depth=1.0,
            outdoor_socket=True, equipment_ventilation=True, **dict.fromkeys(equipment_kits.CATEGORIES, True))
outline = [(0, 0), (11, 0), (11, 8), (0, 8)]
placed = set()
for era, frontage, style, seed in (('SHOWA', 'HOUSE', 'GABLE', 0), ('HEISEI', 'HOUSE', 'FLAT', 0),
                                    ('HEISEI', 'HOUSE', 'HIP', 1), ('HEISEI', 'HOUSE', 'GABLE', 2),
                                    ('HEISEI', 'APARTMENT', 'FLAT', 7)):
    mesh = generate(outline, **base, era_details=era, frontage=frontage, style=style, seed=seed,
                    rain_gutters=style != 'FLAT', flat_roof_drains=style == 'FLAT')
    layout = mesh.equipment
    assert layout.unrouted == 0
    assert layout.units and layout.routes
    if frontage == 'APARTMENT':
        assert any(isclose(route[-1], 5.02) for route in layout.routes)
    duct_connections(mesh)
    keys = Counter(equipment_key(key) for _, _, key in mesh.anchors)
    placed.update(keys.keys() & equipment_kits.KITS.keys())
    assert keys['equip.intake_hood'] == keys['equip.exhaust_cap'] == base['floors']
    assert keys['equip.storm_basin'] == len([row for row in mesh.drain_paths if row[2] is not None])
    protected = {'opening', 'entry', 'downpipe', 'scupper', 'deck', 'porch', 'foundation', 'foundation_flashing',
                 'balcony_rail', 'balcony_slab', 'step'}
    duct_boxes = [box for box in layout.obstacles if box.kind == 'duct']
    for box in (*layout.placements, *duct_boxes):
        for other in layout.obstacles:
            if other.kind not in protected:
                continue
            if box.kind == 'equip.overflow' and other.kind == 'balcony_slab' and box.wall == other.wall:
                # The spout throat enters the edge it mounts to.
                assert box.y0 >= .85
            else:
                assert not box.overlaps(other), (box, other)
            if box.wall == other.wall and box.y0 < other.y1 and box.y1 > other.y0 and other.kind != 'balcony_slab':
                assert box.x1 <= other.x0 or box.x0 >= other.x1 or box.z0 >= other.z1 or box.z1 <= other.z0
    for point, _, slot in mesh.anchors:
        heights = {'equip.intercom': 1.35, 'equip.mailbox': 1.15, 'equip.entry_light': 2.05}
        if slot in heights:
            assert isclose(point[2] - layout.ground, heights[slot])
        if equipment_key(slot) in (equipment_kits.SOCKET, 'equip.ev_outlet'):
            assert .45 <= point[2] - layout.ground <= .55
assert placed == set(equipment_kits.KITS), set(equipment_kits.KITS) - placed


def check_uv(collection):
    [obj] = list(collection.objects)
    data = obj.data
    uv = data.uv_layers['UVMap']
    assert len(uv.uv) == len(data.loops) > 0
    assert any(uv.uv[i].vector.length_squared > 0 for i in range(len(uv.uv)))
    return obj


for key, (_, draw) in equipment_kits.KITS.items():
    first = check_uv(equipment_kits.collection_for(key, 1))
    scaled = check_uv(equipment_kits.collection_for(key, .5))
    assert first.data != scaled.data
    for a, b in zip(first.data.vertices, scaled.data.vertices, strict=True):
        assert (a.co-b.co*.5).length < 1e-6
    print(f'EQUIPMENT {key} {draw.__name__} {len(first.data.vertices)} vertices {len(first.data.polygons)} faces')
for slot in facade_kits.PARTS:
    check_uv(facade_kits.collection_for(slot, .5))
for slot in roof_kits.NAMES:
    for cover in roof_kits.CERAMIC_COVERS:
        check_uv(roof_kits.collection_for(slot, cover, .5))


extension.register()
bpy.context.scene.unit_settings.system = 'METRIC'
bpy.context.scene.unit_settings.scale_length = .5
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
assert bpy.ops.builderpro.generate(style='FLAT', frontage='HOUSE', era_details='HEISEI', parapet=.48,
                                   metal_coping=True, flat_roof_drains=True, outdoor_socket=True,
                                   equipment_electric=True, equipment_water=True, equipment_entry=True,
                                   equipment_ac=True, equipment_antenna=True) == {'FINISHED'}
building = bpy.context.object
channels = dict(building.data[modules.NAMED_CHANNELS])
assert channels['equip.mailbox'] < 0 and len(set(channels.values())) == len(channels)
assert any(item.value == facade_kits.OUTDOOR_SOCKET for item in building.data.attributes[modules.MODULE_SLOT].data)
data = bpy.data.meshes.new('Handmade shell wall')
data.from_pydata([(0, 0, 0), (16, 0, 0), (16, 0, 5.6), (0, 0, 5.6)], [], [(0, 1, 2, 3)])
shell = bpy.data.objects.new('Handmade shell wall', data)
bpy.context.collection.objects.link(shell)
extension.select(bpy.context, shell)
bpy.context.tool_settings.mesh_select_mode = (False, False, True)
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='SELECT')
assert bpy.context.edit_object == shell
assert bpy.ops.builderpro.tag_equipment(kit='equip.mailbox') == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
assert sum(item.value == b'equip.mailbox' for item in shell.data.attributes[NAMED_ACCESSORY].data) == 1
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assembly = bpy.context.object


def instance_collections(building):
    tree = modules.placement_modifier(building).node_group
    return {node.inputs['Collection'].default_value for node in tree.nodes
            if node.bl_idname == 'GeometryNodeCollectionInfo'}


mail = equipment_kits.collection_for('equip.mailbox', .5)
assert mail in instance_collections(assembly)
override = bpy.data.collections.new('Custom mailbox')
replacement = bpy.data.meshes.new('Custom mailbox')
replacement.from_pydata([(-.28,-.17,-.16), (.28,-.17,-.16), (.28,-.17,.16), (-.28,-.17,.16)], [], [(0, 1, 2, 3)])
override.objects.link(bpy.data.objects.new('Custom mailbox', replacement))
extension.select(bpy.context, shell)
assert bpy.ops.builderpro.bind_equipment(kit='equip.mailbox', collection_name=override.name) == {'FINISHED'}
extension.select(bpy.context, assembly)
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert override in instance_collections(assembly) and mail not in instance_collections(assembly)
channel = assembly.data[modules.NAMED_CHANNELS]['equip.mailbox']
assert sum(item.value == channel for item in assembly.data.attributes[modules.MODULE_SLOT].data) == 1
assert bpy.ops.builderpro.bake() == {'FINISHED'}
assert any(len(face.vertices) == 4 and isclose(face.area, .56*.32, abs_tol=1e-5)
           for face in bpy.context.object.data.polygons)
with TemporaryDirectory() as directory:
    path = str(Path(directory) / 'equipment.blend')
    name = assembly.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    assembly = bpy.data.objects[name]
    extension.select(bpy.context, assembly)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert bpy.data.collections['Custom mailbox'] in instance_collections(assembly)
    extension.select(bpy.context, assembly['builderpro_source'])
    assert bpy.ops.builderpro.bind_equipment(kit='equip.mailbox', collection_name='') == {'FINISHED'}
    extension.select(bpy.context, assembly)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert equipment_kits.collection_for('equip.mailbox', .5) in instance_collections(assembly)

extension.unregister()
print('BuilderPro equipment checks passed')
