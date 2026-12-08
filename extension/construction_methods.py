"""Residential appearance profiles. Period and building use are independent of construction."""

from dataclasses import dataclass
from math import radians


ERAS = (('SHOWA', 'Showa', 'Showa-era fittings'), ('HEISEI', 'Heisei', 'Heisei-era fittings'),
        ('REIWA', 'Reiwa', 'Reiwa-era fittings'))
DISTRICT_ERAS = (('MIXED', 'Mixed periods', 'Draw periods independently for each lot'), *ERAS)
METHODS = (
    ('TRADITIONAL_WOOD', 'Traditional timber', 'Exposed timber framing, wainscot and tiled eaves'),
    ('WOOD_FRAME', 'Post-and-beam timber', 'Japanese timber house with siding and a pitched roof'),
    ('TWO_BY_FOUR', '2×4 platform framing', 'Lap siding, window casing and a roof dormer'),
    ('LIGHT_STEEL_PREFAB', 'Light steel prefab', 'Modular panels and a recessed balcony'),
    ('HEAVY_STEEL_ALC', 'Heavy steel with ALC', 'ALC panels, rooftop stair enclosure and a built-in garage'),
    ('RC', 'Reinforced concrete', 'Exposed concrete, formwork joints and tie holes'),
)
METHOD_ITEMS = (('AUTO', 'Manual / legacy', 'Use the individual settings'), *METHODS)
METHOD_KEYS = tuple(item[0] for item in METHODS)
ERA_KEYS = {key for key, _, _ in ERAS}
METHOD_LABELS = {key: label for key,label,_ in METHODS}
METHOD_MIXES = (('LEGACY','Manual / legacy','Use the existing townscape recipes'),
                ('MIXED','Construction mix','Draw construction methods using the six weights below'))
MIX_WEIGHTS = (1, 6, 1, 3, 3, 2)
EQUIPMENT_SETTINGS = ('outdoor_socket','equipment_electric','equipment_ac','equipment_water',
                      'equipment_entry','equipment_antenna','equipment_ventilation','ventilation_parts')


def equipment_state(settings):
    return [settings.get('construction_method','AUTO'),settings.get('era','HEISEI'),
            *[bool(settings.get(key)) for key in EQUIPMENT_SETTINGS], fittings_period(settings)]


def fittings_period(settings):
    detail = settings.get('era_details')
    return detail if detail in ERA_KEYS else settings.get('era', 'HEISEI')


@dataclass(frozen=True)
class EquipmentChoices:
    meter: str
    ev_outlet: bool
    hot_water: str
    tap: str
    antenna: str


def equipment_choices(method, era, seed):
    if method == 'AUTO' and era == 'HEISEI':
        # Preserve the seeded equipment variants in manual Heisei builds.
        return EquipmentChoices('', True, 'ECO' if seed % 3 == 1 else 'CITY',
                                'equip.standing_tap' if seed % 2 else 'equip.wall_tap',
                                ('equip.uhf_antenna', 'equip.satellite_dish', 'equip.design_antenna')[seed % 3])

    traditional = method == 'TRADITIONAL_WOOD'
    showa = era == 'SHOWA'
    prefab = method == 'LIGHT_STEEL_PREFAB'
    smart = (era == 'REIWA' and not traditional) or (era == 'HEISEI' and prefab)
    hot_water = 'CITY'
    if showa and method != 'RC':
        hot_water = 'LP'
    elif era == 'REIWA' and method in ('AUTO', 'WOOD_FRAME', 'TWO_BY_FOUR', 'LIGHT_STEEL_PREFAB'):
        hot_water = 'ECO'
    wall_tap = showa or traditional or method in ('HEAVY_STEEL_ALC', 'RC')
    antenna = ('equip.uhf_antenna' if showa or traditional else
               'equip.design_antenna' if era == 'REIWA' or prefab else 'equip.satellite_dish')
    return EquipmentChoices('SMART' if smart else 'ANALOG', smart, hot_water,
                            'equip.wall_tap' if wall_tap else 'equip.standing_tap', antenna)


@dataclass(frozen=True)
class ConstructionProfile:
    roofs: tuple
    cover: str
    pitch: float
    eave: float
    soffit: str
    drainage: str
    facade: str
    finish: str
    window: str
    reveal: float
    foundation_type: str
    foundation_depth: float
    balcony: str
    equipment: tuple
    settings: dict


PROFILES = {
    'TRADITIONAL_WOOD': ConstructionProfile(
        ('GABLE','HIP'), 'KAWARA_IBUSHI', 34, .76, 'OPEN', 'CHAIN', 'SHIN_KABE', 'SHIKKUI', 'SLIDING',
        .105, 'RAISED_STRIP', .39, 'WALL_COPING', ('outdoor_socket','equipment_water','equipment_entry'),
        dict(rafter_spacing=.455, ceramic_details=True, entry_style='SLIDING', gable_end_first=True)),
    'WOOD_FRAME': ConstructionProfile(
        ('GABLE','HIP','SHED'), 'SLATE', 25, .48, 'HORIZONTAL_VENTED', 'BOX', 'SIDING', 'FIBER_CEMENT', 'MIXED',
        .13, 'VENTED_SLAB', .27, 'RAIL',
        ('outdoor_socket','equipment_ac','equipment_water','equipment_entry','equipment_antenna','equipment_ventilation'),
        dict(band_mode='MAKU_ITA', ridge_vent=True)),
    'TWO_BY_FOUR': ConstructionProfile(
        ('GABLE',), 'SLATE', 42, .34, 'HORIZONTAL', 'HALF_ROUND', 'LAP', 'LAP_PAINT', 'DOUBLE_HUNG',
        .16, 'SLAB', .29, 'RAIL', ('outdoor_socket','equipment_ac','equipment_entry','equipment_ventilation'),
        dict(lower_roof_depth=1.10, lower_post_spacing=2.5, porch_depth=.90, roof_dormer=True)),
    'LIGHT_STEEL_PREFAB': ConstructionProfile(
        ('SHED','FLAT','HIP'), 'METAL', 11, .31, 'HORIZONTAL', 'BOX', 'UNIT_PANELS', 'PREFAB_PANEL', 'FIX',
        .105, 'VENTED_SLAB', .30, 'GLASS',
        ('equipment_electric','equipment_ac','equipment_entry','equipment_antenna','equipment_ventilation'),
        dict(balcony_depth=1.08, balcony_recess=True, bay_width=2.80, window_width=1.67)),
    'HEAVY_STEEL_ALC': ConstructionProfile(
        ('FLAT',), 'DEFAULT', 5, 0, 'OPEN', 'SCUPPER', 'ALC', 'ALC_BOARD', 'FIX',
        .18, 'RAISED_SLAB', .36, 'RAIL', ('equipment_electric','equipment_ac','equipment_water','equipment_ventilation'),
        dict(floors=3, height=2.88, bay_width=3.48, parapet=.77, built_in_garage=True, rooftop_penthouse=True)),
    'RC': ConstructionProfile(
        ('FLAT',), 'DEFAULT', 5, 0, 'OPEN', 'SCUPPER', 'FORMWORK', 'CAST_CONCRETE', 'CASEMENT',
        .22, 'MONOLITHIC', .34, 'WALL_COPING', ('equipment_ac','equipment_entry','equipment_ventilation'),
        dict(frontage='APARTMENT', floors=3, height=2.82, parapet=.51)),
}


def defaults_for(method, era, roof=None, *, fittings_era=None):
    profile = PROFILES.get(method)
    fittings_era = era if fittings_era is None else fittings_era
    if profile is None:
        defaults = dict(era_details=fittings_era)
        if fittings_era == 'REIWA':
            defaults.update(soffit_mode='HORIZONTAL_VENTED', gutter_profile='BOX', ridge_vent=True)
        return defaults
    chosen = roof if roof in profile.roofs else profile.roofs[0]
    flat = chosen=='FLAT'
    result = dict.fromkeys(('outdoor_socket','equipment_electric','equipment_ac','equipment_water',
                            'equipment_entry','equipment_antenna','equipment_ventilation'), False)
    result.update(dict.fromkeys(profile.equipment, True))
    result.update(
        era=era, era_details=fittings_era, frontage='HOUSE', style=chosen, pitch=radians(profile.pitch),
        eave=0 if flat else profile.eave, soffit_mode='OPEN' if flat else profile.soffit,
        roof_cover='DEFAULT' if flat else profile.cover, street_finish=profile.finish,
        rain_gutters=not flat, flat_roof_drains=flat, gutter_profile='BOX' if flat else profile.drainage,
        parapet=.47 if flat else 0, metal_coping=flat, rake_trim=not flat, ridge_vent=False,
        ceramic_details=False, rafter_spacing=0, gable_end_first=False,
        foundation=profile.foundation_depth, foundation_joint='VENTED' if profile.foundation_type=='VENTED_SLAB' else 'PLAIN',
        foundation_projection=0 if profile.foundation_type=='MONOLITHIC' else .035,
        cut_wall_thickness=.24 if method=='RC' else .18, window_setback=profile.reveal, window_style=profile.window,
        window_width=1.30, bay_width=2.7, floors=2, height=2.85, entry_style='SWING',
        balcony_style=profile.balcony, balcony_depth=0, balcony_recess=False,
        lower_roof_depth=0, lower_post_spacing=0, porch_depth=0, roof_dormer=False,
        built_in_garage=False, rooftop_penthouse=False, band_mode='LEGACY', trim=0, ventilation_parts=True)
    result.update(profile.settings)
    result.update(equipment_electric=True, equipment_water=True, equipment_antenna=True)
    if fittings_era == 'SHOWA':
        result.update(equipment_ac=False, equipment_ventilation=False)
    if method=='LIGHT_STEEL_PREFAB':
        result['bay_width']=2.73 if era=='SHOWA' else 3.0
    if method=='WOOD_FRAME':
        if era=='SHOWA':
            result.update(street_finish='TIMBER', roof_cover='KAWARA_GLAZE', soffit_mode='PANEL',
                          gutter_profile='HALF_ROUND', window_style='SLIDING', band_mode='LEGACY')
        elif era=='REIWA':
            result['roof_cover']='METAL'
    if method == 'TRADITIONAL_WOOD' and era != 'SHOWA':
        result['gutter_profile'] = 'HALF_ROUND'
    return result
