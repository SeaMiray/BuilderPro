"""Generate each construction/period pairing and preserve authored equipment choices."""

from inspect import signature
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

import bpy
from mathutils import Euler, Vector
from mathutils.geometry import intersect_line_line_2d

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import extension
from extension import equipment_kits, facade_kits, modules, starter_templates
from extension.construction_methods import ERAS, METHOD_KEYS
from extension.district import apply_lot_edits, recipe
from extension.geometry import generate
from extension.preview import DistrictPreview


ANALOG = facade_kits.SERVICE_METER
SMART = 'method.smart_meter'
EV = 'equip.ev_outlet'
YAGI = 'equip.uhf_antenna'
DISH = 'equip.satellite_dish'
DESIGN = 'equip.design_antenna'
WALL_TAP = 'equip.wall_tap'
STANDING = 'equip.standing_tap'
GAS = 'equip.gas_heater'
LP = {GAS, 'equip.lp_cylinders'}
CITY = {GAS, 'equip.gas_meter'}
ECO = {'equip.eco_tank', 'equip.eco_pump'}
SIGNATURE = {ANALOG, SMART, EV, YAGI, DISH, DESIGN, WALL_TAP, STANDING} | LP | CITY | ECO

# Independent acceptance table, in Showa / Heisei / Reiwa order.
EXPECTED = {
    'TRADITIONAL_WOOD': ({ANALOG, WALL_TAP, YAGI} | LP, {ANALOG, WALL_TAP, YAGI} | CITY,
                         {ANALOG, WALL_TAP, YAGI} | CITY),
    'WOOD_FRAME': ({ANALOG, WALL_TAP, YAGI} | LP, {ANALOG, STANDING, DISH} | CITY,
                   {SMART, EV, STANDING, DESIGN} | ECO),
    'TWO_BY_FOUR': ({ANALOG, WALL_TAP, YAGI} | LP, {ANALOG, STANDING, DISH} | CITY,
                    {SMART, EV, STANDING, DESIGN} | ECO),
    'LIGHT_STEEL_PREFAB': ({ANALOG, WALL_TAP, YAGI} | LP, {SMART, EV, STANDING, DESIGN} | CITY,
                           {SMART, EV, STANDING, DESIGN} | ECO),
    'HEAVY_STEEL_ALC': ({ANALOG, WALL_TAP, YAGI} | LP, {ANALOG, WALL_TAP, DISH} | CITY,
                        {SMART, EV, WALL_TAP, DESIGN} | CITY),
    'RC': ({ANALOG, WALL_TAP, YAGI} | CITY, {ANALOG, WALL_TAP, DISH} | CITY,
           {SMART, EV, WALL_TAP, DESIGN} | CITY),
}


def inventory(mesh):
    reverse = {value: key for key, value in mesh.get(modules.NAMED_CHANNELS, {}).items()}
    channel = mesh.attributes[modules.MODULE_SLOT]
    return {reverse.get(item.value, item.value) for item in channel.data if item.value}


def collections(obj):
    return {node.inputs['Collection'].default_value for node in modules.placement_modifier(obj).node_group.nodes
            if node.type == 'COLLECTION_INFO'}


def geometry(outline, settings):
    return generate(outline, **{key: value for key, value in settings.items() if key in generation_keys})


def assert_clear(mesh):
    plan = mesh.equipment
    protected = {'opening', 'entry', 'downpipe', 'scupper', 'deck', 'porch', 'foundation',
                 'foundation_flashing', 'balcony_rail', 'balcony_slab', 'step', 'lower_roof'}
    for box in plan.placements:
        for obstruction in plan.obstacles:
            if obstruction.kind in protected:
                if box.kind == 'equip.overflow' and obstruction.kind == 'balcony_slab' and box.wall == obstruction.wall:
                    continue  # The spout's throat seats in the slab edge.
                assert not box.overlaps(obstruction), (box, obstruction)
        for wall in plan.walls:
            if wall == box.wall:
                continue
            # Recheck concave returns and the exposed ends of cross walls.
            corners = box.corners()
            assert not any(intersect_line_line_2d(a, b, Vector(wall.a), Vector(wall.b)) is not None
                           for a, b in zip(corners, corners[1:] + corners[:1])), (box, wall)
    raised = [mesh.vertices[index] for face, role in zip(mesh.faces, mesh.roles)
              if role in ('Rooftop Penthouse', 'Rooftop Vent Chase') for index in face]
    if raised:
        blocked = tuple((min(coords), max(coords)) for coords in zip(*raised))
        for point, rotation, key in mesh.anchors:
            if key not in (YAGI, DISH):
                continue
            transform = Euler(rotation).to_matrix()
            x, y, z = equipment_kits.bounds(key)
            corners = [Vector(point) + transform @ Vector((a, b, c)) for a in x for b in y for c in z]
            assert any(max(coords) <= low or min(coords) >= high for coords, (low, high)
                       in zip(zip(*corners), blocked)), (key, point, blocked)


extension.register()
ctx = bpy.context
defaults = extension.generation_defaults()
generation_keys = set(signature(generate).parameters) - {'outline'}
wide = [(-9, -7), (9, -7), (9, 7), (-9, 7)]
tee = [(-8, -5), (8, -5), (8, 0), (3, 0), (3, 8), (-3, 8), (-3, 0), (-8, 0)]
era_ids = [key for key, _, _ in ERAS]
stage = extension.DistrictStage()
try:
    for method_index, method in enumerate(METHOD_KEYS):
        for era_index, era in enumerate(era_ids):
            key = f'{method}-{era}'
            kind = 'APARTMENT' if method == 'RC' else 'HOUSE'
            edits = dict(construction_method=method, period=era, kind=kind, renovated=False)
            source = extension.create_footprint(ctx.collection, (method_index*22, era_index*20, 0), 18, 14, 1, name=key)
            ctx.view_layer.update()
            lot = extension.DistrictLot(source, None, key, wide)
            draft = stage.build(ctx, lot, 42, 'MIXED', (1, 1, 1), lot_edits=edits)
            assert draft.identity == (kind, era, False)
            assert draft.settings['construction_method'] == method and draft.settings['era_details'] == era
            actual = inventory(draft.data[1]) & SIGNATURE
            expected = EXPECTED[method][era_index]
            assert actual == expected, (key, actual - expected, expected - actual)
            assert all(draft.settings[flag] for flag in ('equipment_electric', 'equipment_water', 'equipment_antenna'))
            placed = geometry(wide, draft.settings)
            assert_clear(placed)
            assert {part for _, _, part in placed.anchors} & SIGNATURE == expected
            if method == 'TRADITIONAL_WOOD':
                assert draft.settings['gutter_profile'] == ('CHAIN' if era == 'SHOWA' else 'HALF_ROUND')
            print(f'RECIPE {key} {", ".join(sorted("analog meter" if part == ANALOG else part for part in actual))}')
finally:
    stage.clean()

# Legacy mix has stable Showa/Heisei sampling. An explicit Reiwa lot uses the modern details.
modern, _, period, renovated = recipe(wide, 'reiwa-auto', 42, 'REIWA', (1, 0, 0), defaults)
assert period == 'REIWA' and not renovated and modern['construction_method'] == 'AUTO'
assert modern['soffit_mode'] == 'HORIZONTAL_VENTED' and modern['gutter_profile'] == 'BOX'
modern.update(style='GABLE', roof_cover='METAL', rain_gutters=True, flat_roof_drains=False)
modern_mesh = geometry(wide, modern)
assert 'Soffit Vent Recess' in modern_mesh.roles
assert any(part == 'drain.box_hanger' for _, _, part in modern_mesh.anchors)

renovation_edits = dict(construction_method='TRADITIONAL_WOOD', period='SHOWA', kind='HOUSE', renovated=True)
settings, *identity = recipe(wide, 'partial', 42, 'MIXED', (1, 0, 0), defaults, lot_edits=renovation_edits)
assert identity == ['HOUSE', 'SHOWA', True] and settings['era'] == 'SHOWA' and settings['era_details'] == 'HEISEI'
assert settings['gutter_profile'] == 'CHAIN' and settings['roof_cover'].startswith('KAWARA_')
assert {part for _, _, part in geometry(wide, settings).anchors} & SIGNATURE == EXPECTED['TRADITIONAL_WOOD'][1]
edits = {'equipment_water': False, 'gutter_profile': 'BOX', 'equipment_antenna': False}
settings = apply_lot_edits(settings, edits)
assert all(settings[key] == value for key, value in edits.items())
assert not ({part for _, _, part in geometry(wide, settings).anchors} & (LP | CITY | ECO | {WALL_TAP, YAGI}))

for method, era in (('TRADITIONAL_WOOD', 'SHOWA'), ('WOOD_FRAME', 'REIWA'), ('RC', 'REIWA')):
    settings, *_ = recipe(tee, 'concave', 18, era, (1, 0, 0), defaults, lot_edits={
        'construction_method': method, 'period': era, 'kind': 'HOUSE', 'renovated': False})
    building = geometry(tee, settings)
    assert building.equipment.placements
    assert_clear(building)

# A deliberate value equal to its current preset remains a manual choice when the period changes.
source = extension.create_footprint(ctx.collection, (100, 0, 0), 18, 14, 1, name='Manual equipment lot')
extension.select(ctx, source)
custom = bpy.data.collections.new('Owner wall tap')
mesh = bpy.data.meshes.new('Owner wall tap mesh')
part = facade_kits.Component()
part.box(-.06, .06, -.13, 0, -.075, .065, '')
mesh.from_pydata(part.vertices, [], part.faces)
custom.objects.link(bpy.data.objects.new(mesh.name, mesh))
assert bpy.ops.builderpro.bind_equipment(kit=WALL_TAP, collection_name=custom.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(construction_method='TRADITIONAL_WOOD', era='SHOWA',
                                   equipment_ventilation=False, gutter_profile='BOX') == {'FINISHED'}
building = ctx.object
assert ANALOG in inventory(building.data)
assert custom in collections(building)
assert bpy.ops.builderpro.generate(era='HEISEI') == {'FINISHED'}
assert not building['builderpro_settings']['equipment_ventilation']
assert not {'equip.intake_hood', 'equip.exhaust_cap'} & inventory(building.data)
assert building['builderpro_settings']['gutter_profile'] == 'BOX'
assert custom in collections(building)

# Even earlier files stored the actual values, before marking explicit preset overrides.
legacy_settings = dict(building['builderpro_settings'])
del legacy_settings['preset_overrides']
legacy_settings.update(equipment_water=False, equipment_electric=False, era_details='SHOWA', soffit_mode='PANEL')
building['builderpro_settings'] = legacy_settings
with TemporaryDirectory() as folder:
    path = str(Path(folder) / 'legacy-construction-equipment.blend')
    names = building.name, source.name, custom.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    ctx = bpy.context
    building, source = (bpy.data.objects[name] for name in names[:2])
    custom = bpy.data.collections[names[2]]
    assert dict(building['builderpro_settings']) == legacy_settings
    assert source[modules.collection_key(WALL_TAP)] == custom
    extension.select(ctx, building)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert all(building['builderpro_settings'][key] == value for key, value in legacy_settings.items())
    assert not (inventory(building.data) & (LP | CITY | ECO | {WALL_TAP, EV, SMART, ANALOG}))
    assert bpy.ops.builderpro.generate(equipment_water=True) == {'FINISHED'}
    assert custom in collections(building) and LP <= inventory(building.data)

# Edit Lot keeps a named kit and overrides across an era change, Apply and regeneration.
lot_source = extension.create_footprint(ctx.collection, (130, 0, 0), 18, 14, 1, name='District equipment lot')
extension.select(ctx, lot_source)
assert bpy.ops.builderpro.bind_equipment(kit=SMART, collection_name=custom.name) == {'FINISHED'}
preview = DistrictPreview(ctx, 42, 'SHOWA', (1, 0, 0))
try:
    preview.edit_lot(ctx, 0, {'construction_method': 'RC', 'equipment_water': False, 'equipment_antenna': False})
    preview.edit_lot(ctx, 0, {'period': 'REIWA'})
    assert {SMART, EV} <= inventory(preview.objects[0].data)
    assert not (inventory(preview.objects[0].data) & (LP | CITY | ECO | {YAGI, DISH, DESIGN}))
    assert custom in collections(preview.objects[0])
    assert preview.apply(ctx) == 1
finally:
    preview.close()
district = next(obj for obj in ctx.scene.objects if obj.get('builderpro_source') == lot_source)
extension.select(ctx, district)
assert bpy.ops.builderpro.generate_district(seed=55) == {'FINISHED'}
assert district['builderpro_era'] == 'REIWA' and not district['builderpro_settings']['equipment_water']
assert not district['builderpro_settings']['equipment_antenna'] and custom in collections(district)

# Directly authored role materials also use the same fittings period and reusable slots.
shell, = starter_templates.create_starter_shell(ctx).objects
extension.select(ctx, shell)
assert bpy.ops.builderpro.generate(construction_method='TRADITIONAL_WOOD', era='SHOWA') == {'FINISHED'}
assert {YAGI, WALL_TAP, ANALOG} | LP <= inventory(ctx.object.data)

extension.unregister()
print('BuilderPro 18 construction/period recipes, T-junction clearances, manual settings, and legacy kit bindings passed')
