"""Generate building surfaces in meters in the footprint's coordinate frame."""

from math import atan2, ceil, hypot, pi, tan
from random import Random

from .construction_methods import fittings_period
from .cutters import WallCut, WallDepth
from .drainage import EaveRun, downpipe, gutters, outlet_position, sweep
from .equipment_placement import Envelope, EquipmentLayout, Wall
from .facade_bands import MAX_PROJECTION, fit_bands, prepare_runs, section_faces, section_points
from .facade_builder import *  # noqa: F401,F403
from .facade_kits import (ALUMINUM_SASH, EXHAUST_VENT_SLOT, FOUNDATION_VENT_SLOT, FROSTED_SASH, GABLE_VENT_SLOT,
                          HIP_TIMBER_SLOT, JOINT_TIMBER_DEPTH, JOINT_TIMBER_HALF_WIDTH, OUTDOOR_UNIT,
                          PURLIN_SLOT, RAFTER_DEPTH, RAFTER_SLOT, RIDGE_BEAM_SLOT, ROLLER_SHUTTER, SERVICE_METER,
                          SHUTTER_POCKET, TIMBER_SASH, WALL_AC, WALL_PLATE_DEPTH, WALL_PLATE_SLOT, WINDOW_GRILLE,
                          WOOD_GRILLE, Component, component_bounds, entry_door, house_shutter, service_door,
                          sized_rafter, sized_sash)
from . import lighting, slant_setbacks
from .mesh_core import *  # noqa: F401,F403
from .roof_builder import *  # noqa: F401,F403
from .roof_kits import CERAMIC_COVERS, EAVES, MODULAR_SLOTS, RIDGE, RIDGE_LENGTH, WORK_COURSE, WORK_WIDTH
from .soffit import extend_fascia, fit_soffit


def generate(outline, floors, height, bay_width, window_width, style, pitch, eave,
             foundation, floor_slabs, parapet=0, trim=0, corner_posts=0, modules=None,
             slots=(), tile_spacing=0.34, tile_row_spacing=0.30, detail_spacing=3.0, seed=0,
             partition_spacing=0, profiles=None, fit_windows=False, cutter_slots=(), rain_gutters=False,
             frontage="NONE", roof_cover="DEFAULT", drain_overrides=None, module_bounds=None,
             flat_roof_drains=False, era_details="NONE", street_style="STANDARD", gable_end_first=False,
             depth=WallDepth(), lower_roof_depth=0, lower_roof_pitch=0.22, lower_roof_side=1,
             rafter_spacing=0, purlin_spacing=1.8, gutter_fall=3, gutter_span=12, roof_bearings=True,
             drain_supports=True, ventilation_parts=False, soffit_mode='OPEN', band_mode='LEGACY',
             porch_depth=0, deck_depth=0, deck_side=3,
             interior_density_min=1, interior_density_max=1, interior_seed=0, interior_detail_spacing=0,
             foundation_projection=0, foundation_offset=0, lower_post_spacing=0, foundation_joint='PLAIN',
             partition_thickness=0.10, outdoor_socket=False, metal_coping=False,
             equipment_electric=False, equipment_ac=False, equipment_water=False, equipment_entry=False,
             equipment_antenna=False, equipment_ventilation=False, equipment_bounds=None,
             gutter_profile='HALF_ROUND', rafter_cut='PLUMB', rake_trim=False, ridge_vent=False,
             snow_guards=False, ceramic_details=False, balcony_depth=0, balcony_side=1,
             balcony_style='WALL_COPING', balcony_recess=False, service_door_side=0,
             window_style='SLIDING', entry_style='SWING', construction_method='AUTO', era='HEISEI',
             roof_dormer=False, built_in_garage=False, rooftop_penthouse=False, centered_profiles=(),
             custom_window_mode='WINDOWS', skip_facades=(),
             time_of_day='DAY', interior_depth_mode='NONE', occupancy_rate=-1.0, lighting_seed=0,
             shutter_open_ratio=-1.0, separate_shutters=False,
             tile_stagger=0.0, tile_chaos_pos=0.0, tile_chaos_rot=0.0, tile_chaos_scale=0.0,
             authored_eave_extend=0.0, multi_ridge_gable=False,
             foundation_stepped=False, terrain_object="", terrain_embed=0.25, terrain_fn=None,
             auto_overhang_supports=False, interior_wall_thickness=0.0, partition_grid_2d=False,
             interior_allow_open_shell=False, interior_random_rot=False, interior_jitter=0.0,
             interior_stairs=False, use_evaluated_source=False,
             slant_enabled=False, slant_mode='AUTO', road_slant_enabled=True, road_width=4.0,
             road_setback=0.5, road_slant_slope='1.25', north_slant_enabled=True, north_angle=0.0,
             north_base_height='5.0', north_slant_slope=1.25, north_boundary_offset=0.5,
             solar_panels=False, storefront_details=False, apartment_details=False,
             traditional_details=False, site_kit=False, reno_repaint=False,
             reno_aluminum_sash=False, reno_metal_roof=False):
    modules = modules or {}
    profiles = profiles or {}
    front_edge = frozenset(outline[:2])
    wall_sides = {frozenset((a, b)): (str(index), a) for index, (a, b) in enumerate(segments(outline), 1)}
    outline = footprint(outline)
    if deck_depth and frontage in ("HOUSE", "NONE") and not 1 <= deck_side <= len(outline):
        raise ValueError("The deck side does not exist on this footprint")
    if balcony_depth and frontage == 'HOUSE' and not 1 <= balcony_side <= len(outline):
        raise ValueError("The balcony side does not exist on this footprint")
    if service_door_side and not 2 <= service_door_side <= len(outline):
        raise ValueError("Choose a side or rear footprint edge for the service entrance")
    annex = None
    annex_height = height if floors > 1 else height - 0.34
    if lower_roof_depth > 0:
        if lower_roof_depth < 0.4:
            raise ValueError("The lower roof projection must be at least 40 cm")
        annex = next(((a, b, key, a == first) for a, b in segments(outline)
                      for key, first in (wall_sides[frozenset((a, b))],) if key == str(lower_roof_side)), None)
        if annex is None:
            raise ValueError("The lower roof side does not exist on this footprint")
        a, b, _, _ = annex
        if hypot(b[0] - a[0], b[1] - a[1]) < 0.8:
            raise ValueError("The lower roof needs a side at least 80 cm long")
        if annex_height - lower_roof_depth * tan(lower_roof_pitch) < 1.45:
            raise ValueError("Reduce lower roof pitch or projection to leave clearance underneath")
    if floors * len(outline) * max(1, ceil(max(
            hypot(b[0] - a[0], b[1] - a[1]) for a, b in segments(outline)
    ) / bay_width)) > 30_000:
        raise ValueError("Reduce the floor count or increase the bay spacing")

    mesh = BuildingMesh(slots=slots, gutter_fall=gutter_fall, gutter_span=gutter_span, rafter_spacing=rafter_spacing,
                        purlin_spacing=purlin_spacing, roof_bearings=roof_bearings, drain_supports=drain_supports,
                        gutter_profile=gutter_profile, rafter_cut=rafter_cut, rake_trim=rake_trim, ridge_vent=ridge_vent,
                        snow_guards=snow_guards, ceramic_details=ceramic_details,
                        traditional=era_details == 'SHOWA' or construction_method == 'TRADITIONAL_WOOD')
    mesh.construction_method, mesh.era = construction_method, era
    mesh.module_envelopes = equipment_bounds or {}
    mesh.roof_dormer, mesh.rooftop_penthouse = roof_dormer, rooftop_penthouse
    mesh.time_of_day = time_of_day
    mesh.interior_depth_mode = interior_depth_mode
    mesh.shutter_open_ratio = shutter_open_ratio
    mesh.separate_shutters = separate_shutters
    mesh.tile_stagger = tile_stagger
    mesh.tile_chaos_pos = tile_chaos_pos
    mesh.tile_chaos_rot = tile_chaos_rot
    mesh.tile_chaos_scale = tile_chaos_scale
    front_edge_pts = next((s for s in segments(outline) if frozenset(s) == front_edge), outline[:2])
    slant = None
    resolved_slant = None
    floor_outlines = [outline] * floors
    actual_floors = floors
    if slant_enabled:
        slant = slant_setbacks.SlantEnvelope(outline, front_edge_pts, {
            "road_slant_enabled": road_slant_enabled,
            "road_width": road_width,
            "road_setback": road_setback,
            "road_slant_slope": road_slant_slope,
            "north_slant_enabled": north_slant_enabled,
            "north_angle": north_angle,
            "north_base_height": north_base_height,
            "north_slant_slope": north_slant_slope,
            "north_boundary_offset": north_boundary_offset,
        })
        if slant.planes:
            resolved_slant = slant.resolved_mode(construction_method, slant_mode)
            if resolved_slant == 'STEPPED_SETBACK':
                step_outlines = [outline]
                for lvl in range(1, floors):
                    clipped = slant.clip_footprint_at_z(step_outlines[-1], (lvl + 1) * height)
                    if clipped:
                        step_outlines.append(clipped)
                    else:
                        break
                floor_outlines = step_outlines
                actual_floors = len(floor_outlines)
    layout = list(partition_layout(outline, partition_spacing)) if floor_slabs and partition_spacing else []
    if len(layout) * actual_floors > MAX_ANCHORS:
        raise ValueError("Increase the interior partition spacing or reduce the floor count")
    top = actual_floors * height
    exposure = foundation - foundation_offset if foundation else 0
    projection = foundation_projection if foundation else 0
    vented_joint = foundation_joint == 'VENTED' and exposure > 0.06
    window_bays = (custom_window_mode == 'WINDOWS'
                   and (frontage != 'NONE' or deck_depth or service_door_side or built_in_garage))
    if (outdoor_socket or equipment_electric or equipment_ac or equipment_water or equipment_entry
            or equipment_antenna or equipment_ventilation or (window_bays and modules)):
        walls = sorted(segments(outline), key=lambda edge: int(wall_sides[frozenset(edge)][0]))
        settings = dict(outdoor_socket=outdoor_socket, equipment_electric=equipment_electric, equipment_ac=equipment_ac,
                        equipment_water=equipment_water, equipment_entry=equipment_entry, equipment_antenna=equipment_antenna,
                        equipment_ventilation=equipment_ventilation, foundation_projection=projection,
                        construction_method=construction_method)
        equipment = mesh.equipment = EquipmentLayout(mesh, (Wall(*side) for side in walls), -exposure, height, floors,
                                                     settings, equipment_bounds)
        for wall in equipment.walls:
            if foundation:
                equipment.reserve(wall, 0, wall.length, -exposure, foundation_offset,
                                  -.20, max(0, projection), 'foundation')
            if vented_joint:
                equipment.reserve(wall, 0, wall.length, -.020, .019, -.004, .025, 'foundation_flashing')
            if corner_posts:
                reach = corner_posts / 2
                for x in (0, wall.length):
                    equipment.reserve(wall, x - reach, x + reach, 0, top, -reach, reach, 'corner_post')
            if band_mode == 'MAKU_ITA' or trim:
                half = .18 if band_mode == 'MAKU_ITA' else trim / 2
                reach = MAX_PROJECTION if band_mode == 'MAKU_ITA' else trim / 2
                for level in range(1, floors):
                    equipment.reserve(wall, 0, wall.length, level * height - half, level * height + .035,
                                      0, reach, 'facade_band')
    if foundation > 0:
        perimeter = foundation_outline(outline, projection)
        mesh.foundation_step = (foundation_offset, projection) if projection > 0 else None

        def vent_allowed(a, b):
            return (ventilation_parts and foundation >= 0.18 and frontage != 'APARTMENT'
                    and not vented_joint and frozenset((a, b)) != front_edge and (annex is None or (a, b) != annex[:2]))

        fit_foundation(mesh, (outline,), (perimeter,), 0, foundation, foundation_offset, vent_allowed,
                       vented_joint=vented_joint, projection=projection,
                       terrain_fn=terrain_fn, terrain_embed=terrain_embed)
    vent_side = None
    if ventilation_parts and construction_method != 'RC':
        sides = [side for side in segments(outline) if frozenset(side) != front_edge
                 and frozenset(side) not in modules and (not annex or side != annex[:2])]
        if sides:
            vent_side = sides[seed % len(sides)]
    floor_outline = offset_polygon(outline, -0.025) if floor_slabs and floors > 1 else None
    stair_void = None
    if interior_stairs and floor_slabs and floors >= 2:
        active_fp = floor_outline or outline
        xs, ys = zip(*active_fp)
        cx, cy = (min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5
        if max(xs) - min(xs) >= 2.8 and max(ys) - min(ys) >= 2.0:
            box = [(cx - 1.15, cy - 0.50), (cx + 1.15, cy - 0.50), (cx + 1.15, cy + 0.50), (cx - 1.15, cy + 0.50)]
            if all(inside_loop(px, py, active_fp) for px, py in box):
                stair_void = box
    bands = (list(prepare_runs(outline, offset_polygon(outline, MAX_PROJECTION)))
             if band_mode == 'MAKU_ITA' and floors > 1 else ())
    band_gaps = {}
    door_w, door_h = 0.90, min(2.10, height)
    for level in range(actual_floors):
        z = level * height
        cur_outline = floor_outlines[level]
        cur_front_edge = front_edge if level == 0 else frozenset(cur_outline[:2])
        cur_floor_outline = (offset_polygon(cur_outline, -0.025) if floor_slabs and actual_floors > 1 else None) if cur_outline is not outline else floor_outline
        if resolved_slant == 'STEPPED_SETBACK' and level > 0:
            slant_setbacks.emit_roof_balcony_terrace(mesh, floor_outlines[level - 1], cur_outline, z)
        cur_stair_void = stair_void if (stair_void and all(inside_loop(px, py, cur_floor_outline or cur_outline) for px, py in stair_void)) else None
        if floor_slabs and (level or not foundation):
            if cur_stair_void and level > 0:
                fp_outer = cur_floor_outline or cur_outline
                cut_panel(mesh, fp_outer, [cur_stair_void], lambda x, y, top_z=z: (x, y, top_z), "Floor", exact_vertices=True)
                cut_panel(mesh, fp_outer, [cur_stair_void], lambda x, y, bot_z=z - 0.12: (x, y, bot_z), "Floor", reverse=True, exact_vertices=True)
                if cur_floor_outline is not None:
                    for sa, sb in segments(fp_outer):
                        mesh.face([(*sa, z - 0.12), (*sb, z - 0.12), (*sb, z), (*sa, z)], "Floor")
                for sa, sb in segments(cur_stair_void[::-1]):
                    mesh.face([(*sa, z - 0.12), (*sb, z - 0.12), (*sb, z), (*sa, z)], "Floor")
            else:
                mesh.slab(cur_floor_outline or cur_outline, z - 0.12, z, "Floor",
                          sides=level == 0 or cur_floor_outline is not None)
        if cur_stair_void and level < actual_floors - 1:
            sx0, sx1 = cur_stair_void[0][0] + 0.02, cur_stair_void[1][0] - 0.02
            sy0, sy1 = cur_stair_void[0][1] + 0.02, cur_stair_void[2][1] - 0.02
            steps_n = 12
            step_run = (sx1 - sx0) / steps_n
            step_rise = height / steps_n
            for si in range(steps_n):
                tx0, tx1 = sx0 + si * step_run, sx0 + (si + 1) * step_run
                sz0, sz1 = z + si * step_rise, z + (si + 1) * step_rise
                mesh.slab([(tx0, sy0), (tx1, sy0), (tx1, sy1), (tx0, sy1)], max(z, sz0 - 0.12), sz1, "Stairs")
            mesh.slab([(sx0, sy1 - 0.06), (sx1, sy1 - 0.06), (sx1, sy1), (sx0, sy1)],
                      z + 0.85, z + height + 0.90, "Stairs")
        cur_layout = layout if cur_outline is outline else (list(partition_layout(cur_outline, partition_spacing)) if floor_slabs and partition_spacing else [])
        if cur_layout:
            if not partition_grid_2d:
                partitions(mesh, cur_layout, z, height, thickness=partition_thickness)
            else:
                for row, left, right in cur_layout:
                    if right - left <= 0.25:
                        continue
                    s_left, s_right = left + 0.10, right - 0.10
                    doorway = None
                    if s_right - s_left >= door_w + 0.35 and height - 0.12 >= door_h:
                        mid = (s_left + s_right) * 0.5
                        doorway = (mid - door_w * 0.5, mid + door_w * 0.5, min(door_h, height - 0.15))
                        if INTERIOR_DOOR_SLOT in slots:
                            mesh.anchor_scales[len(mesh.anchors)] = (door_w, partition_thickness, doorway[2])
                            mesh.anchors.append(((mid, row, z), (0.0, 0.0, 0.0), INTERIOR_DOOR_SLOT))
                    partition_volume(mesh, s_left, s_right, row, z, height - 0.12, partition_thickness, doorway=doorway)
            if partition_grid_2d and partition_spacing:
                for col_x, low_y, high_y in partition_layout([(y, x) for x, y in cur_outline], partition_spacing):
                    if high_y - low_y <= 0.25:
                        continue
                    s_low, s_high = low_y + 0.10, high_y - 0.10
                    doorway = None
                    if s_high - s_low >= door_w + 0.35 and height - 0.12 >= door_h:
                        mid = (s_low + s_high) * 0.5
                        doorway = (mid - door_w * 0.5, mid + door_w * 0.5, min(door_h, height - 0.15))
                        if INTERIOR_DOOR_SLOT in slots:
                            mesh.anchor_scales[len(mesh.anchors)] = (door_w, partition_thickness, doorway[2])
                            mesh.anchors.append(((col_x, mid, z), (0.0, 0.0, pi * 0.5), INTERIOR_DOOR_SLOT))
                    partition_volume(mesh, s_low, s_high, 0.0, z, height - 0.12, partition_thickness,
                                     project=lambda u, v, pz, cx=col_x: (cx + v, u, pz), doorway=doorway)
        if interior_wall_thickness > 0:
            inner_wall = offset_polygon(cur_outline, -interior_wall_thickness)
            if inner_wall:
                for wa, wb in segments(inner_wall):
                    mesh.face([(*wb, z), (*wa, z), (*wa, z + height), (*wb, z + height)], "Interior Wall")
        if level and trim and not bands and cur_outline is outline:
            edge_band(mesh, cur_outline, z - trim / 2, z + trim / 2, trim / 2, "Trim")
        if INTERIOR_SLOT in slots and floor_slabs:
            spacing = interior_detail_spacing or detail_spacing
            rng_rot = Random(interior_seed + level + 77) if (interior_random_rot or interior_jitter > 0) else None
            candidates = ((x, y) for x, y in polygon_grid(cur_outline, spacing, 0.45, seed + level)
                          if all(not (left <= x <= right and abs(y - row) < 0.45) for row, left, right in cur_layout)
                          and (cur_stair_void is None or not inside_loop(x, y, cur_stair_void)))
            for x, y in populate_interior(candidates, interior_density_min, interior_density_max, interior_seed + level):
                jx = rng_rot.uniform(-interior_jitter, interior_jitter) * 0.4 if rng_rot and interior_jitter > 0 else 0.0
                jy = rng_rot.uniform(-interior_jitter, interior_jitter) * 0.4 if rng_rot and interior_jitter > 0 else 0.0
                yaw = rng_rot.choice((0.0, pi * 0.5, pi, pi * 1.5)) if rng_rot and interior_random_rot else 0.0
                mesh.anchors.append(((x + jx, y + jy, z), (0.0, 0.0, yaw), INTERIOR_SLOT))
        for side, (start, end) in enumerate(segments(cur_outline)):
            wall = frozenset((start, end))
            number = int(wall_sides[wall][0]) if wall in wall_sides else (side + 1)
            role = modules.get(wall, 0)
            if (level, number) in skip_facades:
                if mesh.equipment:
                    frame = Wall(start, end)
                    mesh.equipment.reserve(frame, 0, frame.length, z, z + height, -.20, 1, 'authored_wall')
                continue
            slant_boundary = None
            terrace_access = False
            if resolved_slant == 'SLOPED_ROOF':
                wall_poly = slant.clip_wall_polygon(start, end, z, z + height)
                if not wall_poly:
                    continue
                poly_area = 0.5 * abs(sum(pa[0] * pb[1] - pb[0] * pa[1] for pa, pb in segments(wall_poly)))
                if poly_area < hypot(end[0] - start[0], end[1] - start[1]) * height - 1e-2:
                    slant_boundary = wall_poly
            elif resolved_slant == 'STEPPED_SETBACK' and level > 0:
                mid = ((start[0] + end[0]) * 0.5, (start[1] + end[1]) * 0.5)
                if not slant_setbacks._point_on_segments(mid, floor_outlines[level - 1], tol=0.05):
                    terrace_access = True
            mesh.side_index = number
            facade(mesh, start, end, z, height, bay_width, window_width, role,
                   FACADE_DETAIL_SLOT if FACADE_DETAIL_SLOT in slots else 0, profiles.get(role),
                   fit_windows, role in cutter_slots,
                   frontage if wall == cur_front_edge else "NONE", level, module_bounds,
                   era_details, seed + side + level, street_style, depth,
                   center_profile=role in centered_profiles,
                   covered=level == 0 and annex is not None and (start, end) == annex[:2],
                   wall_vent=level == 0 and (start, end) == vent_side,
                   band_gaps=band_gaps.setdefault(level + 1, {}).setdefault((start, end), [])
                   if bands and level < actual_floors - 1 and profiles.get(role) and cur_outline is outline else None,
                   porch=(porch_depth, exposure, cur_outline, foundation_offset if projection > 0 else None)
                   if not level and porch_depth and frontage == "HOUSE" and wall == cur_front_edge else None,
                   deck=(deck_depth, exposure, cur_outline, max(0, projection))
                   if not level and deck_depth and number == deck_side and frontage in ("HOUSE", "NONE") else None,
                   balcony_settings=(balcony_depth, balcony_style, balcony_recess, cur_outline)
                   if level == 1 and (frontage == 'HOUSE' or construction_method == 'LIGHT_STEEL_PREFAB')
                      and balcony_depth > 0 and number == balcony_side and not slant_enabled else None,
                   service_settings=(exposure, cur_outline) if level == 0 and number == service_door_side else None,
                   window_style=window_style, entry_style=entry_style,
                   garage=exposure if built_in_garage and level == 0 and number == 1 else None,
                   custom_windows=bool(role and window_bays),
                   window_envelope=(equipment_bounds or {}).get(role),
                   slant_boundary=slant_boundary,
                   terrace_access=terrace_access,
                   reno_aluminum_sash=reno_aluminum_sash)
            if HORIZONTAL_SLOT in slots:
                dx, dy = end[0] - start[0], end[1] - start[1]
                count = max(1, ceil(hypot(dx, dy) / bay_width - 0.5))
                for index in range(count):
                    t = (index + 0.5) / count
                    ax, ay = start[0] + t * dx, start[1] + t * dy
                    if resolved_slant == 'SLOPED_ROOF' and z + height > slant.max_height_at(ax, ay):
                        continue
                    mesh.anchors.append(((ax, ay, z + height),
                                         (0, 0, atan2(dy, dx)), HORIZONTAL_SLOT))
            if VERTICAL_SLOT in slots and (resolved_slant != 'SLOPED_ROOF' or z + height * 0.5 <= slant.max_height_at(*start)):
                angle = atan2(end[1] - start[1], end[0] - start[0])
                mesh.anchors.append(((*start, z + height / 2), (0, 0, angle), VERTICAL_SLOT))
        if len(mesh.anchors) > MAX_ANCHORS:
            raise ValueError("Increase the module spacing or reduce the floor count")
    if vented_joint:
        fit_foundation_flashing(mesh, (outline,), 0)
    if bands:
        for level in range(1, actual_floors):
            if floor_outlines[level] is outline:
                fit_bands(mesh, bands, level * height, band_gaps.get(level, {}))
    if corner_posts:
        radius = corner_posts / 2
        if resolved_slant == 'STEPPED_SETBACK':
            for level, cur_out in enumerate(floor_outlines):
                for x, y in cur_out:
                    mesh.slab([(x - radius, y - radius), (x + radius, y - radius),
                               (x + radius, y + radius), (x - radius, y + radius)],
                              level * height, (level + 1) * height, "Support")
        else:
            for x, y in outline:
                post_top = min(top, slant.max_height_at(x, y)) if resolved_slant == 'SLOPED_ROOF' else top
                if post_top > 0.1:
                    mesh.slab([(x - radius, y - radius), (x + radius, y - radius),
                               (x + radius, y + radius), (x - radius, y + radius)],
                              0, post_top, "Support")
        for a, b in segments(outline):
            length = hypot(b[0] - a[0], b[1] - a[1])
            mesh.drain_blockers[(a, b)].extend(((0, radius), (length - radius, length)))
    overrides = drain_overrides or {}
    cover = "METAL" if reno_metal_roof else ("DEFAULT" if TILE_SLOT in slots else roof_cover)
    receivers = {}
    if annex is not None:
        a, b, side, forward = annex
        receiver = lower_roof(mesh, a, b, side, forward, annex_height, lower_roof_depth, lower_roof_pitch,
                              slots, tile_spacing, tile_row_spacing, detail_spacing, seed, cover,
                              rain_gutters, exposure, overrides, soffit_mode, lower_post_spacing)
        receivers[side] = receiver
        if mesh.equipment:
            wall = Wall(a, b)
            mesh.equipment.reserve(wall, -.17, wall.length + .17, receiver - lower_roof_depth * tan(lower_roof_pitch) - .20,
                                   receiver + .06, 0, lower_roof_depth, 'lower_roof')
    top_outline = floor_outlines[-1]
    top_wall_sides = wall_sides if top_outline is outline else {
        frozenset((a, b)): (str(i), a) for i, (a, b) in enumerate(segments(top_outline), 1)
    }
    if resolved_slant == 'SLOPED_ROOF':
        slant_setbacks.build_sloped_roof_envelope(mesh, outline, top, style, pitch, eave, slant,
                                                  front_edge_pts, gable_end_first, rain_gutters=rain_gutters)
    else:
        roof(mesh, top_outline, top, style, pitch, eave, parapet, slots, tile_spacing,
             tile_row_spacing, detail_spacing, seed, rain_gutters, exposure,
             cover, top_wall_sides, overrides, flat_roof_drains, gable_end_first, receivers, ventilation_parts,
             soffit_mode, metal_coping, multi_ridge_gable=multi_ridge_gable)
    if solar_panels or storefront_details or apartment_details or traditional_details or site_kit:
        from . import japanese_details
        if solar_panels:
            japanese_details.emit_solar_panels(mesh, top_outline, top, style, pitch, eave, north_angle)
        if storefront_details and frontage == 'SHOP':
            japanese_details.emit_storefront_details(mesh, outline, front_edge, height, actual_floors, seed)
        if apartment_details and frontage == 'APARTMENT':
            japanese_details.emit_apartment_details(mesh, outline, front_edge, height, actual_floors, seed)
        if traditional_details:
            japanese_details.emit_traditional_details(mesh, outline, front_edge, top, eave, actual_floors, height)
        if site_kit:
            japanese_details.emit_site_kit(mesh, outline, front_edge, exposure, seed)
    if mesh.equipment:
        stations = antenna_stations(mesh, top_outline) if equipment_antenna else ()
        period = fittings_period({'era': era, 'era_details': era_details})
        mesh.equipment.place_all(period, seed, parapet if style == 'FLAT' else 0,
                                 top + FLAT_ROOF_THICKNESS, stations)
    if resolved_slant == 'SLOPED_ROOF':
        filter_anchors(mesh, lambda pt, rot, slot: pt[2] <= slant.max_height_at(pt[0], pt[1]) - 0.05)
    elif resolved_slant == 'STEPPED_SETBACK':
        def keep_stepped(pt, rot, slot):
            if pt[2] <= height:
                return True
            if pt[2] > slant.max_height_at(pt[0], pt[1]) + 0.25:
                return False
            lvl = min(actual_floors - 1, max(0, int(pt[2] // height)))
            ol = floor_outlines[lvl]
            return inside_loop(pt[0], pt[1], ol) or any(
                hypot(pt[0] - px, pt[1] - py) <= 0.35 for px, py in ol
            ) or slant_setbacks._point_on_segments((pt[0], pt[1]), ol, tol=0.35)
        filter_anchors(mesh, keep_stepped)
    lighting.build_interior_depth(mesh, outline, {
        "time_of_day": time_of_day,
        "interior_depth_mode": interior_depth_mode,
        "occupancy_rate": occupancy_rate,
        "lighting_seed": lighting_seed or seed,
        "seed": seed,
    })
    if len(mesh.anchors) > MAX_ANCHORS:
        raise ValueError("Increase the module spacing or split the building")
    return mesh
