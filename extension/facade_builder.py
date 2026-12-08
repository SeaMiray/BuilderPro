"""Facade wall panel, window opening, shutter and accessory placement builders."""

from math import atan2, ceil, cos, hypot, pi, sin

from .balconies import house_balcony
from .construction_facades import fit_wall
from .construction_features import concrete_canopy, garage_opening
from .cutters import WallCut, WallDepth
from .decks import fit_deck
from .entrances import fit_porch, service_entry
from .equipment_placement import Envelope, Wall
from .facade_bands import section_faces
from .facade_kits import (ALUMINUM_SASH, EXHAUST_VENT_SLOT, FROSTED_SASH, OUTDOOR_UNIT, ROLLER_SHUTTER,
                          SERVICE_METER, SHUTTER_POCKET, TIMBER_SASH, WALL_AC, WINDOW_GRILLE, WOOD_GRILLE,
                          Component, component_bounds, entry_door, house_shutter, service_door, sized_sash)
from . import lighting
from .mesh_core import cut_panel, inside_loop, recess, vent_recess


def fit_profile(profile, width, height):
    xs, zs = zip(*profile)
    old_width, old_height = max(xs) - min(xs), max(zs) - min(zs)
    if min(old_width, old_height) < 0.001:
        raise ValueError("An opening profile must have measurable width and height")
    sx = width / old_width
    sz = height / old_height
    return [(x * sx, z * sz) for x, z in profile], (sx, 1.0, sz)


def fit_custom_bay(profile, a, b, sill, head, height, width, fit, centered, visible):
    span = b - a
    shape, factors = profile, None
    if fit:
        shape, factors = fit_profile(profile, min(width, span - .40), head - sill)
    sx, _, sz = factors or (1, 1, 1)
    xs, zs = zip(*shape)
    center = (a + b) / 2 - (min(xs) + max(xs)) / 2 if centered or fit else (a + b) / 2
    center_z = (sill + head) / 2 - (min(zs) + max(zs)) / 2 if centered or fit else (sill + head) / 2
    if visible:
        xs = (*xs, *(x * sx for x in visible[0]))
        zs = (*zs, *(z * sz for z in visible[2]))
    bounds = center + min(xs), center + max(xs), center_z + min(zs), center_z + max(zs)
    if bounds[0] < a + .19 or bounds[1] > b - .19 or bounds[2] <= .04 or bounds[3] >= height - .04:
        return None
    return (center, center_z), [(center + x, center_z + z) for x, z in shape], factors, bounds


def add_opening(mesh, boundary, openings, project, role, rotation, slot, scale, use_cutter,
                depth=WallDepth(), uv_at=None, smooth=False, project_uv=None, omit_sides=()):
    placements = [(tuple(project(*center, depth.setback)), rotation, scale) for center, _ in openings]
    if use_cutter:
        mesh.cuts.append(WallCut([tuple(project(*p)) for p in boundary],
                                 [tuple(project(*p, depth.thickness)) for p in boundary], role, slot, placements,
                                 uv=project_uv, smooth=smooth, omit_sides=omit_sides))
    else:
        cut_panel(mesh, boundary, [loop for _, loop in openings], project, role, uv_at=uv_at, smooth=smooth)
        for _, loop in openings:
            recess(mesh, loop, project, depth.setback)
    for position, angles, factors in placements:
        if factors is not None:
            mesh.anchor_scales[len(mesh.anchors)] = factors
        mesh.anchors.append((position, angles, slot))


def frontage_box(mesh, project, left, right, bottom, top, outer, inner, role):
    outline = [(left, bottom), (right, bottom), (right, top), (left, top)]
    front = [project(*p, outer) for p in outline]
    back = [project(*p, inner) for p in outline]
    mesh.face(front, role)
    mesh.face(back[::-1], role)
    for i in range(4):
        j = (i + 1) % 4
        mesh.face([front[j], front[i], back[i], back[j]], role)


def awning(mesh, project, length, z):
    outline = ((0.16, -0.79, z - 0.20), (length - 0.16, -0.79, z - 0.20),
               (length - 0.16, 0.015, z), (0.16, 0.015, z))
    top = [project(x, y, depth) for x, depth, y in outline]
    bottom = [project(x, y - 0.065, depth) for x, depth, y in outline]
    mesh.face(top, "Metal Awning")
    mesh.face(bottom[::-1], "Metal Awning")
    for i in range(4):
        j = (i + 1) % 4
        mesh.face([bottom[i], bottom[j], top[j], top[i]], "Metal Awning")


def sill_flashing(mesh, point, left, right, sill, role):
    profile = ((.009, -.006), (-.060, -.022), (-.060, -.036), (-.067, -.036),
               (-.067, -.015), (.009, .002))
    for face in section_faces(*[[point(x, sill + z, y) for y, z in profile] for x in (left - .021, right + .021)]):
        mesh.face(face, role)


def facade_component(mesh, project, draw, x, z, setback, role, *args):
    part = Component()
    draw(part, *args)
    finishes = {'Wood Rail': role, 'Frosted Glass': 'Glass', 'Dark Steel': 'Frame', 'Zinc': 'Window Sill Flashing'}
    for indices, material in zip(part.faces, part.roles):
        mesh.face([project(x + u, z + w, setback + v) for i in indices for u, v, w in (part.vertices[i],)],
                  role if role == 'House Shutter' else finishes.get(material, role))


def facade(mesh, start, end, base, height, bay_width, window_width, module, detail_slot, profile=None,
           fit=False, use_cutter=False, frontage="NONE", level=0, module_bounds=None,
           era_details="NONE", variation=0, street_style="STANDARD", depth=WallDepth(), covered=False,
           wall_vent=False, band_gaps=None, porch=None, deck=None, balcony_settings=None, service_settings=None,
           window_style='SLIDING', entry_style='SWING', garage=None, center_profile=False,
           custom_windows=False, window_envelope=None, slant_boundary=None, terrace_access=False,
           reno_aluminum_sash=False):
    custom_slot = module if custom_windows else 0
    custom_profile = profile if custom_windows else None
    if custom_windows:
        module, profile = 0, None
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = hypot(dx, dy)
    dx, dy = dx / length, dy / length
    count = min(256, max(1, ceil(length / bay_width - 0.5)))
    if garage is not None and not module:
        count = min(count, max(1, int(length / 2.63)))
    if module and not fit:
        reserved = max(x for x, _ in profile) - min(x for x, _ in profile) if profile else window_width
        count = max(1, min(count, int(length / (reserved + 0.4))))
    step = length / count
    width = window_width if module else min(window_width, step - 0.4)
    sill, head = height * 0.30, height * 0.79

    def wall_point(x, z, inset=0):
        return (start[0] + dx * x - dy * inset, start[1] + dy * x + dx * inset, base + z)

    point = wall_point
    cladding_openings = []
    wall_openings = []
    method = mesh.construction_method
    surface = slant_boundary if slant_boundary is not None else [(0, 0), (length, 0), (length, height), (0, height)]

    def in_slant(ox0, ox1, oz0, oz1, margin=0.06):
        if slant_boundary is None:
            return True
        return all(inside_loop(px, pz, slant_boundary)
                   for px in (ox0 - margin, ox1 + margin)
                   for pz in (oz0 - margin, oz1 + margin))

    def cladding():
        if method != 'AUTO':
            fit_wall(mesh, method, mesh.era, wall_point, surface, cladding_openings, height, base)

    def panel(a, b, low, high, role="Wall", inset=0):
        if slant_boundary is not None and role == "Wall":
            return
        mesh.face([point(a, low, inset), point(b, low, inset),
                   point(b, high, inset), point(a, high, inset)], role)

    blockers = mesh.drain_blockers.setdefault((start, end), [])
    sill_role = 'Window Sill Flashing' if era_details != 'NONE' or frontage == 'HOUSE' or window_style != 'SLIDING' else 'Frame'
    angles = (0, 0, atan2(dy, dx))
    wall = Wall(start, end)
    equipment = mesh.equipment if (mesh.equipment and wall in mesh.equipment.by_wall) else None

    def reserve(left, right, low, high, y0, y1, kind):
        if equipment:
            equipment.reserve(wall, left, right, base + low, base + high, y0, y1, kind)

    def install(slot, x, z, sx=1.0, sz=1.0, inset=0):
        if sx != 1.0 or sz != 1.0:
            mesh.anchor_scales[len(mesh.anchors)] = (sx, 1.0, sz)
        mesh.anchors.append((point(x, z, inset), angles, slot))
        if equipment:
            if slot in (OUTDOOR_UNIT, WALL_AC):
                equipment.service_units(wall, x, base + z, level, slot)
            else:
                (left, right), (back, front), (low, high) = equipment.bounds.get(slot) or component_bounds(slot)
                reserve(x + left * sx, x + right * sx, z + low * sz, z + high * sz,
                        -front - inset, -back - inset, 'existing_fitting')

    def side_part(slot, a, b, left, right, z, nominal_width, scale_z, min_width=None):
        width = min(nominal_width, max(left - a, b - right) - 0.22)
        if width < (min_width if min_width is not None else nominal_width):
            return None
        x = right + 0.055 + width / 2 if b - right >= left - a else left - 0.055 - width / 2
        install(slot, x, z, width / nominal_width, scale_z)
        blockers.append((x - width / 2, x + width / 2))
        return x, width

    if not profile and (width < 0.35 or width > step - 0.39):
        if slant_boundary is not None:
            cut_panel(mesh, slant_boundary, [], wall_point, "Wall")
        else:
            panel(0, length, 0, height)
        cladding()
        return
    center_height = (sill + head) / 2
    origin_x = 0
    factors = None
    if profile and fit and step > 0.50:
        profile, factors = fit_profile(profile, min(window_width, step - 0.4), head - sill)
    if profile:
        if center_profile or fit:
            xs, zs = zip(*profile)
            origin_x = -(min(xs) + max(xs)) / 2
            center_height -= (min(zs) + max(zs)) / 2
        if any(abs(x + origin_x) > step / 2 - 0.19 or not 0.04 < z + center_height < height - 0.04
               for x, z in profile):
            if slant_boundary is not None:
                cut_panel(mesh, slant_boundary, [], wall_point, "Wall")
            else:
                panel(0, length, 0, height)
            cladding()
            return

    if detail_slot:
        for index in range(1, count):
            if slant_boundary is not None and not inside_loop(index * step, height * 0.58, slant_boundary):
                continue
            mesh.anchors.append((point(index * step, height * 0.58, -0.02),
                                 (0, 0, atan2(dy, dx)), detail_slot))
            if module_bounds and detail_slot in module_bounds:
                low, high = module_bounds[detail_slot]
                blockers.append((index * step + low, index * step + high))
                detail = equipment.bounds.get(detail_slot) if equipment else None
                if detail:
                    _, (back, front), (z0, z1) = detail
                    reserve(index * step + low, index * step + high, height * .58 + z0, height * .58 + z1,
                            .02 - front, .02 - back, 'existing_fitting')

    if profile:
        openings = []
        for index in range(count):
            center = (index + 0.5) * step + origin_x
            opening = [(center + x, center_height + z) for x, z in profile]
            if slant_boundary is not None and not all(inside_loop(px, pz, slant_boundary) for px, pz in opening):
                continue
            cladding_openings.append(opening)
            openings.append(((center, center_height), opening))
            if band_gaps is not None and max(z for _, z in opening) > height - 0.17:
                band_gaps.append((min(x for x, _ in opening) - 0.02, max(x for x, _ in opening) + 0.02))
            xs = [x for x, _ in profile]
            if module_bounds and module in module_bounds:
                fit_x = factors[0] if factors else 1
                xs.extend(x * fit_x for x in module_bounds[module])
            blockers.append((center + min(xs), center + max(xs)))
            low, high = min(z for _, z in opening), max(z for _, z in opening)
            sill_flashing(mesh, point, min(x for x, _ in opening), max(x for x, _ in opening), low, sill_role)
            visible = equipment.bounds.get(module) if equipment else None
            if visible:
                _, (back, front), (z0, z1) = visible
                factor_z = factors[2] if factors else 1
                low, high = min(low, center_height + z0 * factor_z), max(high, center_height + z1 * factor_z)
                reach = max(.004, -back - depth.setback)
            else:
                reach = .004
            reserve(center + min(xs), center + max(xs), low, high, -.20, reach, 'opening')
        if slant_boundary is not None:
            cut_panel(mesh, slant_boundary, [op for _, op in openings], point, "Wall")
        else:
            add_opening(mesh, [(0, 0), (length, 0), (length, height), (0, height)], openings, point,
                        "Wall", (0, 0, atan2(dy, dx)), module, factors, use_cutter, depth,
                        omit_sides=(1, 2, 3, 4, 5))
        cladding()
        return

    canopy = None
    if not covered and level == 0 and not module and frontage in ('HOUSE', 'SHOP') and street_style == 'MASUDA':
        z = min(height - .035, max(head, 2.1) + .27)
        if in_slant(0.20, length - 0.20, z - 0.10, z + 0.12, 0.0):
            canopy = z, True
            blockers.append((.16, length - .16))
            reserve(.16, length - .16, z - .28, z + .14, 0, .90, 'canopy')
    elif not covered and frontage == 'SHOP' and level == 0 and not module:
        z = min(height - .12, max(head, 2.1) + .08)
        if in_slant(0.24, length - 0.24, z, z + 0.10, 0.0):
            canopy = z, False
            blockers.append((.22, length - .22))
            reserve(.22, length - .22, z, z + .10, -.01, .83, 'canopy')

    shop_window_index = count - 1 if count > 2 else 0
    shop_window_index = shop_window_index if custom_slot and shop_window_index != count // 2 else None
    reserved = set()
    if custom_slot:
        if frontage == 'APARTMENT' and level > 0:
            reserved.update(range(count))
        elif frontage == 'SHOP' and level == 0:
            reserved.update(index for index in range(count) if index != shop_window_index)
        if service_settings or balcony_settings or deck or (frontage != 'NONE' and level == 0):
            reserved.add(count // 2)
        if garage is not None:
            reserved.add(0)
    order = sorted(range(count), key=lambda index: index not in reserved) if reserved else range(count)
    for index in order:
        point = wall_point
        a, b = index * step, (index + 1) * step
        if garage is not None and index == 0 and not module and step >= 2.63 and in_slant(a + .16, b - .16, 0.02, min(height - .30, 2.39), 0.02):
            left, right = a + .16, b - .16
            head = min(height - .30, 2.39)
            for x0, x1, low, high in ((a, left, 0, height), (right, b, 0, height), (left, right, head, height)):
                panel(x0, x1, low, high)
            garage_opening(mesh, point, left, right, head, garage)
            opening_q = [(left, 0), (right, 0), (right, head), (left, head)]
            cladding_openings.append(opening_q)
            if slant_boundary is not None:
                wall_openings.append(opening_q)
            blockers.append((left - .13, right + .13))
            reserve(left, right, -garage, head, -2.05, 1.06, 'garage')
            continue
        is_shop = frontage == "SHOP" and level == 0 and not module
        shop_window = is_shop and index == shop_window_index
        is_shop = is_shop and not shop_window
        is_entry = frontage != "NONE" and level == 0 and index == count // 2 and not module
        balcony = (frontage == "APARTMENT" and level > 0 and not module and step >= 1.3
                   and in_slant(a + 0.24, b - 0.24, 0.02, 0.97, 0.02))
        side_door = bool(service_settings and not module and index == count // 2 and step >= 1.10)
        inner = False
        bay_balcony = False
        if (balcony_settings and index == count // 2 and not module and step >= 1.5
                and in_slant(a + .11, b - .11, 0.02, min(height - 0.15, 2.1), 0.02)):
            reach, kind, inner, outline = balcony_settings
            bay_balcony = house_balcony(mesh, wall_point, a + .11, b - .11, reach, kind, inner, height, outline,
                                        (start, end), angles[2])
            if bay_balcony and inner:
                panel(a, a + .11, 0, height)
                panel(b - .11, b, 0, height)
                a, b = a + .11, b - .11
                cladding_openings.append([(a, 0), (b, 0), (b, height), (a, height)])

                def point(x, z, inset=0, back=reach):
                    return wall_point(x, z, inset + back)

        opening_width = step - 0.44 if is_shop else min(width, 1.10) if is_entry else width
        if side_door:
            opening_width = min(.88, step - .28)
        if bay_balcony:
            opening_width = min(b - a - .28, max(1.20, width))
        deck_door = False
        if deck and index == count // 2 and not module and not is_entry and not is_shop and not side_door:
            deck_width = min(step - 0.16, max(1.85, opening_width + 0.36))
            center = (a + b) / 2
            deck_door = fit_deck(mesh, point, center - deck_width / 2, center + deck_width / 2, deck[0],
                                 deck[1], angles, deck[2], (start, end), deck[3])
        modern = era_details in ('HEISEI', 'REIWA')
        if custom_slot and not (is_shop or is_entry or side_door or balcony or bay_balcony or deck_door):
            normal_profile = [(-width / 2, (sill - head) / 2), (width / 2, (sill - head) / 2),
                              (width / 2, (head - sill) / 2), (-width / 2, (head - sill) / 2)]
            placement = fit_custom_bay(custom_profile or normal_profile, a, b, sill, head,
                                       height, window_width, fit, center_profile, window_envelope)
            if placement is not None and equipment is not None:
                x0, x1, z0, z1 = placement[3]
                back, front = window_envelope[1] if window_envelope else (0, 0)
                box = Envelope(wall, x0, x1, base + z0, base + z1,
                               -front - depth.setback, -back - depth.setback, 'custom_window')
                band = [item for item in equipment.by_wall[wall] if item.kind == 'facade_band']
                if not equipment.clear(box, ignore=band):
                    placement = None
            if placement is not None:
                center, opening, scale_factors, bounds = placement
                bay = [(a, 0), (b, 0), (b, height), (a, height)]
                cladding_openings.append(opening)
                if slant_boundary is not None:
                    wall_openings.append(opening)
                if band_gaps is not None and bounds[3] > height - .17:
                    band_gaps.append((bounds[0] - .02, bounds[1] + .02))
                blockers.append(bounds[:2])
                reach = max(.004, -window_envelope[1][0] - depth.setback) if window_envelope else .004
                reserve(*bounds, -.20, reach, 'opening')
                sill_flashing(mesh, point, min(x for x, _ in opening), max(x for x, _ in opening),
                              min(z for _, z in opening), sill_role)
                add_opening(mesh, bay, [(center, opening)], point, 'Wall', angles, custom_slot,
                            scale_factors, use_cutter, depth, omit_sides=(1, 2, 3, 4, 5))
                cooling = (method == 'AUTO' and modern) or (equipment and equipment.settings.get('equipment_ac'))
                if cooling and level == 0 and step >= 1.75 and bounds[2] >= .71 and index == variation // 11 % count:
                    station = (a + b) / 2
                    install(OUTDOOR_UNIT, station, .092)
                    blockers.append((station - .39, station + .39))
                continue
            if shop_window:
                is_shop = True
        sweep_window = (modern and level == 0 and not (is_entry or side_door or is_shop or module)
                        and (deck_door or (frontage == 'HOUSE' and width >= 1.60 and window_style in ('SLIDING', 'MIXED'))))
        access = is_entry or side_door or balcony or bay_balcony or deck_door or sweep_window or (terrace_access and index == count // 2)
        opening_sill = 0.06 if access else 0.17 if is_shop else sill
        opening_head = min(height - (0.26 if side_door or sweep_window else .22), max(head, 2.1)) if access or is_shop else head
        service = (era_details != "NONE" and frontage == "NONE" and not module and not access
                   and index == variation // 5 % count and (level == 0 or variation % 3 == 0))
        if service:
            opening_width = min(width, 0.85)
            opening_sill = max(sill, max(0.54 * height, head - 0.70))
        style = window_style
        if access:
            style = 'SLIDING'
        elif style == 'MIXED':
            style = 'CASEMENT' if service or width < .91 else ('FIX', 'DOUBLE_HUNG', 'BAY')[variation % 3]
        elif method == 'TWO_BY_FOUR' and style == 'DOUBLE_HUNG' and base == 0 and frontage == 'HOUSE' and index % 3 == 0:
            style = 'BAY'
        left, right = a + (step - opening_width) / 2, b - (step - opening_width) / 2
        if slant_boundary is not None and not in_slant(left, right, opening_sill, opening_head):
            continue
        if module_bounds and module in module_bounds:
            center = (a + b) / 2
            low, high = module_bounds[module]
            blockers.append((min(left, center + low), max(right, center + high)))
        else:
            blockers.append((left, right))
        if equipment:
            lo, hi = blockers[-1]
            visible = equipment.bounds.get(module)
            reach = max(.004, -visible[1][0] - depth.setback) if visible else .004
            if style == 'BAY':
                reach = max(reach, .216 - depth.setback)
            reserve(lo, hi, opening_sill, opening_head, -.20, max(.60, reach) if access else reach,
                    'storefront' if is_shop else 'entry' if access else 'opening')
        xs, zs = (a, left, right, b), (0, opening_sill, opening_head, height)
        for column, (x1, x2) in enumerate(zip(xs, xs[1:])):
            for row, (z1, z2) in enumerate(zip(zs, zs[1:])):
                vent = (wall_vent and not module and not access and index == variation % count and (column, row) == (1, 2)
                        and x2 - x1 >= 0.26 and z2 - z1 >= 0.24 and in_slant(x1, x2, z1, z2, 0.02))
                if vent:
                    x, z = (x1 + x2) / 2, (z1 + z2) / 2
                    opening = [(x + 0.078 * cos(i * pi / 8), z + 0.078 * sin(i * pi / 8)) for i in range(16)]
                    vent_recess(mesh, [(x1, z1), (x2, z1), (x2, z2), (x1, z2)], opening, point, "Wall", 0.09)
                    install(EXHAUST_VENT_SLOT, x, z)
                    blockers.append((x - 0.12, x + 0.12))
                elif (column, row) != (1, 1):
                    panel(x1, x2, z1, z2)
        opening = [(left, opening_sill), (right, opening_sill), (right, opening_head), (left, opening_head)]
        cladding_openings.append(opening)
        if slant_boundary is not None:
            wall_openings.append(opening)
        inset = depth.setback
        recess(mesh, opening, point, inset)
        if not (is_entry or side_door or is_shop):
            sill_flashing(mesh, point, left, right, opening_sill, sill_role)
        if module:
            mesh.anchors.append((point((a + b) / 2, (sill + head) / 2, inset),
                                 (0, 0, atan2(dy, dx)), module))
            continue
        frame = 0.055
        if (is_entry and not is_shop) or side_door:
            if side_door:
                facade_component(mesh, point, service_door, (left + right) / 2, opening_sill, inset,
                                 'Service Door', opening_width, opening_head - opening_sill)
            else:
                facade_component(mesh, point, entry_door, (left + right) / 2, opening_sill, inset,
                                 'Entry Door', opening_width, opening_head - opening_sill, entry_style)
                mesh.entry_lamps.append((point, (left + right) / 2, opening_head + 0.14, inset))
                mesh.entry_lamp_yaws[point] = angles[2]
        elif not is_shop and (era_details != "NONE" or style != 'SLIDING' or bay_balcony or sweep_window):
            sash = (FROSTED_SASH if service else TIMBER_SASH
                    if (not reno_aluminum_sash and (era_details == "SHOWA" or method == 'TRADITIONAL_WOOD'))
                    else ALUMINUM_SASH)
            center_x, center_z = (left + right) / 2, (opening_sill + opening_head) / 2
            sx, sz = opening_width, opening_head - opening_sill
            if sash in mesh.slots:
                (x0, x1), _, (z0, z1) = mesh.module_envelopes.get(sash) or component_bounds(sash)
                if min(x1 - x0, z1 - z0) < .001:
                    raise ValueError(f'Module slot {sash} needs width and height in the local XZ plane')
                sx, sz = sx / (x1 - x0), sz / (z1 - z0)
                center_x -= sx * (x0 + x1) / 2
                center_z -= sz * (z0 + z1) / 2
            else:
                mesh.fitted_parts[len(mesh.anchors)] = sized_sash(sash, style, sx, sz)
            install(sash, center_x, center_z, sx, sz, inset)
        else:
            panel(left, right, opening_sill, opening_sill + frame, "Frame", inset)
            panel(left, right, opening_head - frame, opening_head, "Frame", inset)
            panel(left, left + frame, opening_sill + frame, opening_head - frame, "Frame", inset)
            panel(right - frame, right, opening_sill + frame, opening_head - frame, "Frame", inset)
            if is_shop:
                panel(left + frame, right - frame, opening_sill + frame, opening_head - frame, "Glass", inset + .025)
            else:
                middle = (left + right) / 2
                low, high = opening_sill + frame, opening_head - frame
                panel(left + frame, middle - .025, low, high, "Glass", inset + .026)
                panel(middle + .025, right - frame, low, high, "Glass", inset + .046)
                frontage_box(mesh, point, middle - .025, middle + .025, low, high, inset + .008, inset + .052, "Frame")
        if not (is_entry or side_door):
            mesh.window_openings.append((
                point, left, right, opening_sill, opening_head, level, index, mesh.side_index,
                'SHOP' if is_shop else frontage, inset
            ))
            eff_open = lighting.effective_shutter_open({
                "time_of_day": mesh.time_of_day,
                "shutter_open_ratio": mesh.shutter_open_ratio,
            })
            has_shutter = is_shop or (
                era_details == "SHOWA" and frontage == "HOUSE"
                and not (balcony or is_entry or sweep_window or side_door or deck_door)
            )
            if has_shutter and eff_open < 0.98:
                close_frac = 1.0 - eff_open
                sh_top = opening_head
                sh_low = opening_head - (opening_head - opening_sill) * close_frac
                sh_inset = inset - 0.025 if not is_shop else inset - 0.015
                if mesh.separate_shutters:
                    install("equip.shutter_leaf", (left + right) / 2, (sh_low + sh_top) / 2,
                            opening_width, max(0.05, sh_top - sh_low), inset - 0.02)
                else:
                    frontage_box(mesh, point, left + 0.02, right - 0.02, sh_low, sh_top,
                                 sh_inset - 0.02, sh_inset, "House Shutter")
        if side_door:
            ground, outline = service_settings
            service_entry(mesh, point, left, right, opening_head, ground, outline, (start, end), angles[2])
            mesh.entry_intervals[(start, end)] = (left - .20, right + .20)
            reserve(left - .15, right + .15, opening_head + .04, opening_head + .19, 0, .45, 'canopy')
            continue
        if sweep_window:
            facade_component(mesh, point, house_shutter, (left + right) / 2, opening_head, 0,
                             'House Shutter', opening_width, opening_head - opening_sill)
            blockers.append((left - .06, right + .06))
            reserve(left - .06, right + .06, opening_head, opening_head + .217, 0, .15, 'existing_fitting')
        if bay_balcony:
            continue
        if is_entry:
            mesh.entry_intervals[(start, end)] = (left - 0.27, right + 0.27)
            if equipment:
                equipment.entries.append((wall, (left + right) / 2))
            if method == 'RC':
                slab_z = min(height - .064, opening_head + .15)
                concrete_canopy(mesh, point, max(a + .03, left - .32), min(b - .03, right + .32), slab_z)
                reserve(left - .32, right + .32, slab_z - .125, slab_z + .045, 0, .86, 'canopy')
            fitted = porch and fit_porch(mesh, point, max(a + 0.04, left - 0.18), min(b - 0.04, right + 0.18),
                                         porch[0], opening_sill, porch[1], angles[2], porch[2], (start, end), porch[3])
            if not fitted:
                frontage_box(mesh, point, left - 0.06, right + 0.06, -0.08, 0.055, -0.38, 0.00, "Foundation")
                reserve(left - .06, right + .06, -.08, .055, 0, .38, 'step')
        if deck_door:
            mesh.entry_intervals[(start, end)] = (left - 0.27, right + 0.27)
        if is_shop:
            middle = (left + right) / 2
            panel(middle - 0.025, middle + 0.025, opening_sill + frame, opening_head - frame, "Frame", inset)
        if balcony:
            balcony_left, balcony_right = a + 0.24, b - 0.24
            blockers.append((balcony_left, balcony_right))
            if equipment:
                slab = equipment.reserve(wall, balcony_left, balcony_right, base - .16, base + .025, -.02, .86, 'balcony_slab')
                equipment.balconies.append((wall, balcony_left, balcony_right, base, slab))
                reserve(balcony_left - .012, balcony_right + .012, .025, .97, .81, .87, 'balcony_rail')
            frontage_box(mesh, point, balcony_left, balcony_right, -0.16, 0.025, -0.86, 0.02, "Foundation")
            frontage_box(mesh, point, balcony_left, balcony_right, 0.92, 0.97, -0.87, -0.81, "Frame")
            count_rails = max(2, ceil((balcony_right - balcony_left) / 0.14))
            for upright in range(count_rails + 1):
                x = balcony_left + (balcony_right - balcony_left) * upright / count_rails
                frontage_box(mesh, point, x - 0.012, x + 0.012, 0.025, 0.94, -0.859, -0.829, "Frame")
        if (era_details == "NONE" and not (equipment and equipment.settings.get('equipment_ac'))) or deck_door or sweep_window:
            continue
        if ((street_style == "TATSUNO" and era_details == "SHOWA" or method == 'TRADITIONAL_WOOD')
                and frontage != "NONE"
                and level == 0 and not is_entry and index % 2 == 0):
            install(WOOD_GRILLE, (left + right) / 2, (opening_sill + opening_head) / 2,
                    (opening_width + 0.06) / 1.16, (opening_head - opening_sill + 0.07) / 1.24)
        elif is_shop and era_details != "NONE":
            z_scale = (opening_head - opening_sill) / 1.18
            install(ROLLER_SHUTTER, (left + right) / 2, opening_head - 0.178 * z_scale,
                    (opening_width + 0.06) / 2.02, z_scale)
        elif (is_entry and method == 'AUTO' and era_details in ('SHOWA', 'HEISEI')
              and (era_details == 'HEISEI' or not (equipment and equipment.settings.get('equipment_electric')))):
            side_part(SERVICE_METER, a, b, left, right, 1.30, 0.26, 1)
        elif era_details == "SHOWA" and frontage == "HOUSE" and not (balcony or is_entry):
            pocket = side_part(SHUTTER_POCKET, a, b, left, right, (opening_sill + opening_head) / 2,
                               0.69, (opening_head - opening_sill) / 1.32, 0.36)
            if pocket:
                x, span = pocket
                for z in (opening_sill, opening_head):
                    reserve(min(left - .03, x - span / 2), max(right + .03, x + span / 2), z - .017, z + .017,
                            -.005, .084, 'shutter_guide')
                    frontage_box(mesh, point, min(left - 0.03, x - span / 2),
                                 max(right + 0.03, x + span / 2), z - 0.017, z + 0.017,
                                 -0.084, 0.005, "Shutter Guide")
        elif era_details != "NONE" and not balcony and level == 0 and (index + variation) % 2 == 0:
            install(WINDOW_GRILLE, (left + right) / 2, (opening_sill + opening_head) / 2,
                    (opening_width + 0.06) / 1.16, (opening_head - opening_sill + 0.07) / 1.24)
        if (method == 'AUTO' and modern or (equipment and equipment.settings.get('equipment_ac'))) and not is_entry and not is_shop and step >= 1.75:
            if balcony and (index + variation) % 2 == 0:
                x = a + 0.68
                install(OUTDOOR_UNIT, x, 0.028)
                blockers.append((x - 0.39, x + 0.39))
            elif level == 0 and index == variation // 11 % count and opening_sill >= 0.71:
                x = (left + right) / 2
                if service and opening_sill >= 1.1:
                    install(WALL_AC, x, opening_sill - 0.72)
                else:
                    install(OUTDOOR_UNIT, x, 0.092)
                blockers.append((x - 0.39, x + 0.39))
    point = wall_point
    if slant_boundary is not None:
        cut_panel(mesh, slant_boundary, wall_openings, point, "Wall")
    cladding()
    if canopy is not None:
        z, regional = canopy
        if regional:
            awning(mesh, point, length, z)
        else:
            frontage_box(mesh, point, .22, length - .22, z, z + .10, -.83, .01, 'Canopy')
