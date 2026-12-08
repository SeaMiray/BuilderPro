"""Verify use-specific window reservations and retained editable-copy fixtures."""

from math import isclose
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy
from mathutils.bvhtree import BVHTree

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import extension
from extension import assembly_preview, equipment_kits, facade_kits, modules, wall_roles
from extension.equipment_placement import Envelope
from extension.geometry import generate


def create_part(name, dimensions, collection=None):
    part = facade_kits.Component()
    left, right, front, back, low, high = dimensions
    part.box(left, right, front, back, low, high, '')
    data = bpy.data.meshes.new(name)
    data.from_pydata(part.vertices, [], part.faces)
    obj = bpy.data.objects.new(name, data)
    if collection is not None:
        collection.objects.link(obj)
    return obj


def world_vertices(obj, role):
    faces = [face for face in obj.data.polygons if (mat := obj.data.materials[face.material_index]) is not None
             and mat.get('builderpro_role') == role]
    return {tuple(round(value * scale, 4) for value in obj.matrix_world @ obj.data.vertices[index].co)
            for face in faces for index in face.vertices}


def bound_kits(obj):
    return {node.inputs['Collection'].default_value for node in modules.placement_modifier(obj).node_group.nodes
            if node.type == 'COLLECTION_INFO'}


def channel_points(obj, key):
    mesh = obj.data
    channel = mesh.get(modules.NAMED_CHANNELS, {}).get(key) if isinstance(key, str) else key
    return {tuple(round(value * scale, 4) for value in obj.matrix_world @ mesh.vertices[i].co)
            for i, item in enumerate(mesh.attributes[modules.MODULE_SLOT].data) if item.value == channel}


def assert_windows(outline, settings):
    frame = ((-.40, .40), (-.09, .035), (-.48, .48))
    profile = [(-.36, -.43), (.36, -.43), (.36, .43), (-.36, .43)]
    result = generate(outline, **extension.footprint_settings(settings),
                      modules={frozenset((a, b)): 1 for a, b in extension.geometry.segments(outline)},
                      profiles={1: profile}, centered_profiles={1}, equipment_bounds={1: frame})
    layout = result.equipment
    protected = {'entry', 'storefront', 'canopy', 'porch', 'step', 'garage', 'house_balcony',
                 'balcony_slab', 'balcony_rail', 'deck', 'downpipe', 'scupper'}
    placed = []
    for i, (point, rotation, slot) in enumerate(result.anchors):
        if slot != 1:
            continue
        matching = [wall for wall in layout.walls if abs(wall.yaw - rotation[2]) < .001
                    and abs(wall.local(point)[1] + settings['window_setback']) < .001]
        wall, = matching
        x, y, z = wall.local(point)
        sx, _, sz = result.anchor_scales.get(i, (1, 1, 1))
        box = Envelope(wall, x+frame[0][0]*sx, x+frame[0][1]*sx, z+frame[2][0]*sz, z+frame[2][1]*sz,
                       y-frame[1][1], y-frame[1][0], 'test_custom_window')
        assert all(not box.overlaps(blocker) for blocker in layout.obstacles if blocker.kind in protected)
        assert all(not box.overlaps(part) for part in layout.placements)
        placed.append(box)
    assert placed and any(box.wall == layout.walls[0] for box in placed)
    assert any(obstacle.kind in ('entry', 'storefront') for obstacle in layout.obstacles)
    if settings['frontage'] == 'APARTMENT':
        assert any(obstacle.kind == 'balcony_rail' for obstacle in layout.obstacles)
    return len(placed)


def manual_outlet(obj, lower=False):
    reports = obj.data['builderpro_drain_report']
    keys = [key for key, row in reports.items() if key.startswith('A') == lower and row['status'] == 'AUTO'
            and key.removeprefix('A').isdigit()]
    assert keys, dict(reports)
    key = keys[0]
    position = reports[key]['fraction']
    assert bpy.ops.builderpro.move_drain(side=int(key.removeprefix('A')), position=position,
                                       lower_roof=lower) == {'FINISHED'}
    assert obj.data['builderpro_drain_report'][key]['status'] == 'MANUAL'
    return key, position


extension.register()
context = bpy.context
units = context.scene.unit_settings
units.system, units.scale_length = 'METRIC', .5
scale = units.scale_length

window = bpy.data.collections.new('Owner window fixture')
create_part('Owner window frame', tuple(value/scale for value in (-.40, .40, -.09, .035, -.48, .48)), window)
cutter = create_part('Owner solid opening', tuple(value/scale for value in (-.36, .36, -.24, .30, -.43, .43)))
socket = bpy.data.collections.new('Owner socket fixture')
create_part('Owner outdoor socket', tuple(value/scale for value in (-.04, .04, -.065, 0, -.060, .060)), socket)

required = {
    'HOUSE': ('Entry Door', 'Service Door', 'Deck Board', 'Porch Tile', 'Balcony Waterproofing', 'Soffit', 'Gutter'),
    'SHOP': ('Glass', 'Canopy', 'Parapet Coping', 'Downspout'),
    'APARTMENT': ('Entry Door', 'Foundation', 'Frame', 'Soffit', 'Gutter'),
}
common = dict(era_details='HEISEI', floors=2, bay_width=2.7, height=2.9, foundation=.33,
              rain_gutters=True, gutter_profile='BOX', soffit_mode='HORIZONTAL_VENTED', band_mode='MAKU_ITA',
              outdoor_socket=True, ventilation_parts=True, fit_windows=True)
fixtures = (
    ('HOUSE', dict(style='GABLE', porch_depth=.95, deck_depth=.9, deck_side=3, service_door_side=2,
                  balcony_depth=1.05, balcony_side=1)),
    ('SHOP', dict(style='FLAT', flat_roof_drains=True, parapet=.53, metal_coping=True, rain_gutters=False)),
    ('APARTMENT', dict(style='GABLE', lower_roof_depth=.94, lower_roof_side=3)),
)
names = {}
for index, (frontage, specific) in enumerate(fixtures):
    outline = [(-6, -4), (6, -4), (6, 4), (-6, 4)]
    plot = extension.create_footprint(context.collection, (36*index, -3, 2), 12, 8, scale, name=frontage)
    extension.select(context, plot)
    assert bpy.ops.builderpro.bind_module(slot=1, collection_name=window.name, cutter_name=cutter.name) == {'FINISHED'}
    assert bpy.ops.builderpro.bind_equipment(kit=equipment_kits.SOCKET, collection_name=socket.name) == {'FINISHED'}
    assert bpy.ops.builderpro.generate(frontage=frontage, **(common | specific)) == {'FINISHED'}
    original = context.object
    positions = [i for i, item in enumerate(original.data.attributes[modules.MODULE_SLOT].data) if item.value == 1]
    assert positions and {window, socket} <= bound_kits(original), (frontage, len(positions), bound_kits(original))
    assert_windows(outline, dict(original['builderpro_settings']))
    for role in required[frontage]:
        assert world_vertices(original, role), (frontage, role)
    # The visible window anchor is inside a real solid opening, not behind an intact wall.
    front = next(original.data.vertices[i].co for i in positions if original.data.vertices[i].co.y < -7.6)
    tree = BVHTree.FromPolygons([v.co for v in original.data.vertices], [p.vertices[:] for p in original.data.polygons])
    assert tree.ray_cast((front.x, -8.05, front.z), (0, 1, 0), .6)[0] is None

    drain, location = manual_outlet(original, lower=frontage == 'APARTMENT')
    original_mesh = original.data
    assert bpy.ops.builderpro.make_assembly_shell(hide_original=False) == {'FINISHED'}
    copied = context.object
    source = copied['builderpro_source']
    assert source[modules.collection_key(1)] == window and source[modules.cutter_key(1)] == cutter
    assert source[modules.collection_key(equipment_kits.SOCKET)] == socket
    assert {window, socket} <= bound_kits(copied)
    assert channel_points(copied, 1) == channel_points(original, 1)
    assert channel_points(copied, facade_kits.OUTDOOR_SOCKET) == channel_points(original, facade_kits.OUTDOOR_SOCKET)
    assert isclose(copied['builderpro_drain_overrides'][drain], location, abs_tol=1e-6)
    assert copied.data['builderpro_drain_report'][drain]['status'] == 'MANUAL'
    assert isclose(copied.data['builderpro_drain_report'][drain]['fraction'], location, abs_tol=1e-6)
    for role in (*required[frontage], 'Facade Band', 'Band Flashing', 'Roof', 'Lower Roof', 'Soffit Vent Recess', 'Downspout'):
        assert world_vertices(copied, role) == world_vertices(original, role), (frontage, role)
    assert world_vertices(copied, 'Facade Band') and world_vertices(copied, 'Band Flashing')
    if frontage == 'HOUSE':
        assert channel_points(copied, facade_kits.FOUNDATION_VENT_SLOT)
        assert channel_points(copied, facade_kits.FOUNDATION_VENT_SLOT) == channel_points(original, facade_kits.FOUNDATION_VENT_SLOT)
    assert bpy.ops.builderpro.move_drain(side=int(drain.removeprefix('A')), position=location,
                                       lower_roof=drain.startswith('A')) == {'FINISHED'}
    assert original.data == original_mesh and original['builderpro_source'] == plot and not original.hide_get()
    names[frontage] = copied.name, drain, location
    print(f'CUSTOM WINDOWS {frontage}: {len(positions)} anchors, manual drain {drain} at {location:.3f}')

# Full-wall mode remains available for kits intended to replace the whole facade.
legacy = extension.create_footprint(context.collection, (112, 0, 0), 12, 8, scale, name='Full wall')
extension.select(context, legacy)
assert bpy.ops.builderpro.bind_module(slot=1, collection_name=window.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(frontage='HOUSE', custom_window_mode='FULL_WALL') == {'FINISHED'}
assert channel_points(context.object, 1) and not world_vertices(context.object, 'Entry Door')

with TemporaryDirectory() as folder:
    filename = str(Path(folder) / 'custom-frontages.blend')
    bpy.ops.wm.save_as_mainfile(filepath=filename)
    bpy.ops.wm.open_mainfile(filepath=filename)
    context = bpy.context
    window, socket = (bpy.data.collections[name] for name in ('Owner window fixture', 'Owner socket fixture'))
    for frontage, (name, side, fraction) in names.items():
        obj = bpy.data.objects[name]
        extension.select(context, obj)
        assert bpy.ops.builderpro.generate() == {'FINISHED'}
        assert {window, socket} <= bound_kits(obj)
        assert isclose(obj.data['builderpro_drain_report'][side]['fraction'], fraction, abs_tol=1e-6)
        assert all(world_vertices(obj, role) for role in required[frontage])

    house = bpy.data.objects[names['HOUSE'][0]]
    house_source = house['builderpro_source']
    original_source = house_source['builderpro_assembly_origin']
    replacement = bpy.data.collections.new('Replacement just for the copy')
    create_part('Copy socket replacement', tuple(value/scale for value in (-.042, .042, -.073, 0, -.06, .06)), replacement)
    extension.select(context, house)
    preview = assembly_preview.AssemblyPreview(context, house_source, house)
    assembly_preview.ACTIVE = preview
    preview.begin(context)
    assert not preview.error and socket in bound_kits(preview.display)
    assert bpy.ops.builderpro.bind_equipment(kit=equipment_kits.SOCKET, collection_name=replacement.name) == {'FINISHED'}
    assert preview.refresh(context) and replacement in bound_kits(preview.display)
    assert preview.display.data['builderpro_drain_report'][names['HOUSE'][1]]['status'] == 'MANUAL'
    assert house_source[modules.collection_key(equipment_kits.SOCKET)] == socket
    assert bpy.ops.builderpro.finish_assembly(apply_preview=True) == {'FINISHED'}
    assert replacement in bound_kits(house) and original_source[modules.collection_key(equipment_kits.SOCKET)] == socket

    original_roof = world_vertices(house, 'Roof')
    original_door = world_vertices(house, 'Entry Door')
    source = house['builderpro_source']
    face = next(p for p in source.data.polygons if p.normal.x > .99 and p.center.z > 7 and len(p.vertices) == 4
                and wall_roles.material_role(source.data.materials[p.material_index]) == 'WALL_A')
    face.material_index = wall_roles.material_index(source.data, 'BASE_B')
    extension.select(context, house)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert world_vertices(house, 'Roof') == original_roof and world_vertices(house, 'Entry Door') == original_door

extension.unregister()
print('BuilderPro custom frontages, clearance, editable fixtures, named equipment and manual drainage checks passed')
