"""Dress selected faces of a user-authored building shell."""

from collections import Counter, defaultdict
from dataclasses import replace
from itertools import count
from json import loads

from mathutils import Euler, Matrix, Vector
from mathutils.geometry import normal

from .authored_roofs import ROOF_DECK, dress_authored_roof
from . import construction_facades, equipment_kits
from .construction_methods import PROFILES, equipment_choices, equipment_state, fittings_period
from .cutters import WallCut, WallDepth
from .edge_modules import EDGE_MODULE, fit_edges
from .equipment_placement import mount_roof_antenna
from .foundations import FOUNDATION_EDGE, fit_shell_foundation, terrain_sampler
from .facade_kits import SERVICE_METER, WALL_AC, component_bounds, fitted_collection, legacy_sash_slot, sized_sash
from .geometry import (FACADE_DETAIL_SLOT, INTERIOR_SLOT, BuildingMesh, MAX_ANCHORS, add_opening, cut_panel,
                       fit_profile, footprint, recess, segments)
from .interiors import FLOOR_GUIDE, FLOOR_ROLE, interior_bounds, interior_on_floor, interiors_from_shell
from .kit_library import NAMED_ACCESSORY
from .partitions import PARTITION_GUIDE, partition_guides
from .supports import SUPPORT_EDGE, fit_shell_supports
from .wall_layout import WallLayout, layout_key, source_layout
from .wall_roles import FACE_ROLE, ROOF_ROLE, WALL_SLOTS, face_assignments, has_role_materials, source_wall_origin, wall_center_key
from .wall_variants import (WallCandidate, aligned_center, opening_grid, outline_fits, plan_wall_placements,
                            profile_cutter, rectangle_bounds)
from .warping import (MAX_PART_TRIANGLES, QuadSurface, collection_parts, conform_module, curved_wall,
                      tessellate_quad_module, wall_uv_projection)


ACCESSORY_ROLE = "builderpro_face_accessory_slot"
DRESSING_ROLE = "builderpro_face_dressing_layers"
DRESSING_SLOTS = (FACADE_DETAIL_SLOT, 57)
UP = Vector((0, 0, 1))


def is_shell(source):
    return len(source.data.polygons) > 1 or any(
        tag in source.data.attributes for tag in (FACE_ROLE, ACCESSORY_ROLE, ROOF_ROLE, EDGE_MODULE, FLOOR_ROLE,
                                                   DRESSING_ROLE, FOUNDATION_EDGE, SUPPORT_EDGE, FLOOR_GUIDE,
                                                   PARTITION_GUIDE, NAMED_ACCESSORY)) or has_role_materials(source.data)


def accessory_layers(accessories, dressings, face_index):
    if accessories is not None and (slot := accessories.data[face_index].value) in WALL_SLOTS:
        yield slot
    if dressings is not None:
        mask = dressings.data[face_index].value
        yield from (slot for index, slot in enumerate(DRESSING_SLOTS) if mask & (1 << index))


def openings_for_face(boundary, profile, bay_width, floor_height, layout=WallLayout(), face_index=0,
                      center_profile=False):
    left, right, bottom, top = rectangle_bounds(profile)
    edges = [(Vector(a), Vector(b)) for a, b in segments(boundary)]
    for _, origin, cell in opening_grid(boundary, right-left, top-bottom, bay_width, floor_height, layout, face_index):
        center = aligned_center(origin, cell, profile, layout, center_profile)
        loop = [(center[0] + x, center[1] + z) for x, z in profile]
        if outline_fits(loop, boundary, edges):
            yield center, loop


def accessory_positions(candidates, primary, primary_profile, factors):
    blocked = []
    for (x, z), opening in primary:
        shape = list(opening)
        if primary_profile:
            sx, _, sz = factors or (1, 1, 1)
            shape.extend((x + dx * sx, z + dz * sz) for dx, dz in primary_profile)
        blocked.append(rectangle_bounds(shape))
    safe = []
    gap = 0.04
    for center, outline in candidates:
        x0, x1, z0, z1 = rectangle_bounds(outline)
        if not any(x0 < b + gap and x1 > a - gap and z0 < d + gap and z1 > c - gap for a, b, c, d in blocked):
            safe.append((center, outline))
    return safe


def mount_surface(mesh, fitted, slot, tangent, upright, outward, project, surface, factors=None):
    rotation = tuple(Matrix((tangent, -outward, upright)).transposed().to_euler()) if surface is None else None
    for center, _ in fitted:
        if surface is None:
            point, angles = project(*center), rotation
        else:
            point, normal = surface.evaluate(*center)
            axis = (tangent - tangent.dot(normal) * normal).normalized()
            angles = tuple(Matrix((axis, -normal, normal.cross(axis))).transposed().to_euler())
        if factors is not None:
            mesh.anchor_scales[len(mesh.anchors)] = factors
        mesh.anchors.append((tuple(point), angles, slot))


def place_wall_parts(mesh, placements, slot, picking):
    for placement in placements:
        index = len(mesh.anchors)
        mesh.anchor_scales[index] = placement.factors
        if any(placement.visual_offset):
            mesh.anchor_offsets[index] = placement.visual_offset
        if picking:
            mesh.anchor_variants[index] = placement.candidate
        mesh.anchors.append((placement.position, placement.rotation, slot))


def cut_wall_parts(mesh, placements, candidates, cutters, slot, boundary, project, role, depth, surface,
                   uv_at, project_uv, smooth, shared):
    if any(candidates[p.candidate].cutter is not None for p in placements):
        keys = []
        for placement in placements:
            key = (slot, placement.candidate)
            if key not in cutters:
                part = candidates[placement.candidate]
                cutters[key] = part.cutter or profile_cutter(part.profile, depth.thickness + 3)
            keys.append(key)
        if surface is None:
            front = [project(*p) for p in boundary]
            back = [project(*p, depth.thickness) for p in boundary]
            uv = project_uv if uv_at else None
        else:
            front = [(x, 0, z) for x, z in boundary]
            back = [(x, depth.thickness, z) for x, z in boundary]
            uv = (lambda points: [uv_at(p.x, p.z) for p in points]) if uv_at else None
        omit = tuple(range(1, len(boundary)+2)) if shared else ()
        mesh.cuts.append(WallCut(front, back, role, slot, [p.cutter_transform for p in placements],
                                 surface, uv, smooth, omit, tuple(keys)))
    elif surface is not None:
        openings = [(p.center, p.outline) for p in placements]
        curved_wall(mesh, boundary, openings, surface, role, depth.setback, uv_at, smooth,
                    depths=[max(0, p.inset) for p in placements])
    else:
        cut_panel(mesh, boundary, [p.outline for p in placements], project, role, uv_at=uv_at, smooth=smooth)
        for placement in placements:
            recess(mesh, placement.outline, project, max(0, placement.inset))


def method_fittings(settings, slots, scale, roof_antenna=False):
    from .modules import collection_points

    method = settings.get('construction_method')
    choices = equipment_choices(method, fittings_period(settings), settings.get('seed', 0))
    electrical = [('equip.service_inlet', 'TOP'), ('equip.telecom_box', 'CENTER')]
    if choices.ev_outlet:
        electrical.append(('equip.ev_outlet', 'BOTTOM'))
    if choices.meter:
        electrical.append(('method.smart_meter' if choices.meter == 'SMART' else SERVICE_METER, 'CENTER'))
    water = [(choices.tap, 'GROUND' if choices.tap == 'equip.standing_tap' else 'BOTTOM')]
    if choices.hot_water == 'ECO':
        water.extend((('equip.eco_tank', 'GROUND'), ('equip.eco_pump', 'GROUND')))
    else:
        water.extend((('equip.gas_heater', 'CENTER'),
                      ('equip.lp_cylinders', 'GROUND') if choices.hot_water == 'LP' else ('equip.gas_meter', 'BOTTOM')))
    groups = (
        ('outdoor_socket',((equipment_kits.SOCKET,'BOTTOM'),)),
        ('equipment_electric',electrical),
        ('equipment_ac',((WALL_AC,'BOTTOM'),)),
        ('equipment_water',water),
        ('equipment_entry',(('equip.entry_light','TOP'),('equip.intercom','CENTER'),('equip.mailbox','CENTER'))),
        ('equipment_antenna',() if roof_antenna else (('equip.design_antenna','TOP'),)),
        ('equipment_ventilation',(('equip.intake_hood','TOP'),
                                  ('method.stainless_vent' if method=='RC' else 'equip.exhaust_cap','TOP'))),
    )
    result = {}
    for flag,parts in groups:
        if not settings.get(flag):
            continue
        for key,vertical in parts:
            if key in slots and (points:=collection_points(slots[key])):
                extent = tuple((min(v)*scale,max(v)*scale) for v in zip(*points))
            elif key in construction_facades.EQUIPMENT:
                extent = construction_facades.bounds(key)
            elif isinstance(key,int):
                extent = component_bounds(key)
            else:
                extent = equipment_kits.bounds(key)
            (a,b),_,(c,d)=extent
            result[key] = ([(a,c),(b,c),(b,d),(a,d)],vertical)
    return result


class _EvaluatedProxy:
    def __init__(self, source, data):
        self._source = source
        self.data = data
        self.matrix_world = source.matrix_world
        self.name = source.name
        self.type = source.type
        self.mode = source.mode

    def get(self, key, default=None):
        return self._source.get(key, default)

    def __contains__(self, key):
        return key in self._source

    def __getitem__(self, key):
        return self._source[key]


def generate_shell(source, scale, slots, profiles, settings, cutters, depsgraph, depth=WallDepth(),
                   drain_overrides=None, layouts=None, accessory_profiles=None, visual_parts=None, assignments=None,
                   transforms=None, alternatives=None, inherited_mesh=None, inherited_faces=()):
    eval_obj = None
    eval_mesh = None
    if settings.get("use_evaluated_source") and depsgraph is not None:
        eval_obj = source.evaluated_get(depsgraph)
        eval_mesh = eval_obj.to_mesh()
        source_ref = _EvaluatedProxy(source, eval_mesh)
        assignments = face_assignments(source_ref)
    else:
        source_ref = source
    try:
        return _generate_shell_body(
            source_ref, scale, slots, profiles, settings, cutters, depsgraph, depth,
            drain_overrides, layouts, accessory_profiles, visual_parts, assignments,
            transforms, alternatives, inherited_mesh, inherited_faces
        )
    finally:
        if eval_obj is not None and eval_mesh is not None:
            eval_obj.to_mesh_clear()


def _generate_shell_body(source, scale, slots, profiles, settings, cutters, depsgraph, depth=WallDepth(),
                         drain_overrides=None, layouts=None, accessory_profiles=None, visual_parts=None, assignments=None,
                         transforms=None, alternatives=None, inherited_mesh=None, inherited_faces=()):
    bay_width, window_width, height = (settings[key] for key in ("bay_width", "window_width", "height"))
    conform = settings["conform_wall_parts"]
    data = source.data
    assignments = assignments if assignments is not None else face_assignments(source)
    accessories = data.attributes.get(ACCESSORY_ROLE)
    dressings = data.attributes.get(DRESSING_ROLE)
    named_accessories = data.attributes.get(NAMED_ACCESSORY)
    floors = data.attributes.get(FLOOR_ROLE)
    for tag in (accessories, floors, dressings):
        if tag is not None and (tag.data_type != 'INT' or tag.domain != 'FACE'):
            raise ValueError(f"{tag.name} must be an integer face attribute")
    matrix = source.matrix_world.to_3x3()
    mirrored = matrix.determinant() < 0
    vertices = [matrix @ vertex.co * scale for vertex in data.vertices]
    adjacent_walls = Counter()
    if cutters or alternatives:
        for polygon, assignment in zip(data.polygons, assignments):
            if not assignment.roof and abs(normal([vertices[i] for i in polygon.vertices]).z) < .75:
                adjacent_walls.update(polygon.edge_keys)
    uv_layer = data.uv_layers.active
    mesh = inherited_mesh or BuildingMesh(slots=slots, gutter_fall=settings["gutter_fall"], gutter_span=settings["gutter_span"],
                        rafter_spacing=settings["rafter_spacing"], purlin_spacing=settings["purlin_spacing"],
                        roof_bearings=settings["roof_bearings"], drain_supports=settings["drain_supports"],
                        gutter_profile=settings.get('gutter_profile','HALF_ROUND'),
                        rafter_cut=settings.get('rafter_cut','PLUMB'),rake_trim=settings.get('rake_trim',False),
                        ridge_vent=settings.get('ridge_vent',False),snow_guards=settings.get('snow_guards',False),
                        ceramic_details=settings.get('ceramic_details',False),traditional=settings.get('era_details')=='SHOWA')
    method = mesh.construction_method = settings.get('construction_method','AUTO')
    mesh.era = settings.get('era','HEISEI')
    mesh.roof_dormer = settings.get('roof_dormer',False)
    mesh.rooftop_penthouse = settings.get('rooftop_penthouse',False)
    mesh.tile_stagger = settings.get('tile_stagger', 0.0)
    mesh.tile_chaos_pos = settings.get('tile_chaos_pos', 0.0)
    mesh.tile_chaos_rot = settings.get('tile_chaos_rot', 0.0)
    mesh.tile_chaos_scale = settings.get('tile_chaos_scale', 0.0)
    mesh.transferred_rooftop = 'builderpro_assembly_origin' in source
    equipment = None
    if inherited_mesh is None and method in PROFILES and 'builderpro_method_equipment' in source:
        state,rows = loads(source['builderpro_method_equipment'])
        current = equipment_state(settings)
        if state == current or (state == current[:-1] and current[1] == current[-1]):
            equipment=rows
    antenna = None
    stations = []
    if inherited_mesh is None and method in PROFILES and equipment is None and settings.get('equipment_antenna'):
        antenna = equipment_choices(method, fittings_period(settings), settings.get('seed', 0)).antenna
        if antenna != 'equip.design_antenna':
            for face, assignment in zip(data.polygons, assignments):
                if assignment.roof:
                    points = [vertices[i] for i in face.vertices]
                    stations.extend(((a.z+b.z)/2, a, b) for a, b in segments(points)
                                    if (a-b).to_2d().length >= .48)
    pending_fittings = (method_fittings(settings, slots, scale, bool(stations))
                        if inherited_mesh is None and method in PROFILES and equipment is None else {})
    ground_fittings = []
    ground = min((v.z for v in vertices),default=0)
    module_parts = dict(visual_parts or {})
    transforms = transforms or {}
    alternatives = alternatives or {}
    sequences = defaultdict(count)
    layouts = layouts if layouts is not None else {slot: source_layout(source, slot) for slot in slots}
    accessory_profiles = accessory_profiles or {}
    budget = MAX_PART_TRIANGLES
    roof_faces, walls = [], []
    collect_eave_supports = ((settings["rain_gutters"] or mesh.roof_bearings or settings.get('soffit_mode','OPEN')!='OPEN')
                             and any(assignment.roof for assignment in assignments))
    manual_floors = floors is not None and any(item.value for item in floors.data)
    extract_floors = inherited_mesh is None and settings.get("auto_interior", False) and not manual_floors
    guides = partition_guides(data, vertices, scale, settings) if manual_floors or extract_floors else ()
    manual_ceiling = ()
    if manual_floors and guides:
        data.calc_loop_triangles()
        manual_ceiling = [tuple(vertices[i] for i in tri.vertices) for tri in data.loop_triangles]
    furnishing = (interior_bounds(slots[INTERIOR_SLOT], scale, depsgraph, settings["interior_pick_variants"])
                  if (manual_floors or extract_floors) and INTERIOR_SLOT in slots else None)
    for face, assignment in zip(data.polygons, assignments):
        if face.index in inherited_faces:
            continue
        indices = list(face.loop_indices)
        if mirrored:
            indices.reverse()
        vertex_ids = [data.loops[index].vertex_index for index in indices]
        points = [vertices[index] for index in vertex_ids]
        role = assignment.finish
        slot = assignment.slot
        source_uv = [tuple(uv_layer.uv[index].vector) for index in indices] if uv_layer else None
        if floors is not None and floors.data[face.index].value:
            if slot or assignment.roof or any(tag is not None and tag.data[face.index].value
                                              for tag in (accessories, dressings, named_accessories)):
                raise ValueError(f"Face {face.index + 1} has both an interior floor and a wall or roof assignment")
            mesh.face(points, role, source_uv, face.use_smooth)
            interior_on_floor(mesh, points, face.index, settings, furnishing, triangles=manual_ceiling, guides=guides)
            continue
        if assignment.roof:
            mesh.face(points, role, source_uv, face.use_smooth)
            roof_faces.append((face.index, vertex_ids, points))
            continue
        windows = []
        outward = normal(points)
        finish_role = role.get('builderpro_role') if not isinstance(role, str) and role is not None else role
        construction_wall = method in PROFILES and abs(outward.z) < .18 and finish_role in (None, 'Wall')
        if construction_wall and (role is None or finish_role == 'Wall'):
            role = 'Wall'
        supports_eave = collect_eave_supports and abs(outward.z) < 0.35
        if supports_eave:
            walls.append((points, windows))
        layers = [value for value in accessory_layers(accessories, dressings, face.index) if value in accessory_profiles]
        if named_accessories is not None and named_accessories.data[face.index].value:
            layers.append(named_accessories.data[face.index].value.decode('ascii'))
        if slot not in slots and not layers and not construction_wall:
            mesh.face(points, role, source_uv, face.use_smooth)
            continue
        if assignment.material_role and layout_key(slot) not in source:
            layout = WallLayout(pattern='SINGLE')
        else:
            layout = layouts.get(slot, WallLayout())
        surface_mount = layout.mounting == 'SURFACE'
        fit = not surface_mount and (settings["fit_windows"] or layout.fit_size)
        tangent = UP.cross(outward)
        if tangent.length < 0.1:
            raise ValueError(f"Face {face.index + 1} must be a wall, not a horizontal surface")
        tangent.normalize()
        upright = outward.cross(tangent)
        origin = points[0]
        warped = any(abs(outward.dot(p - origin)) > 0.001 for p in points)
        if warped and len(points) != 4:
            raise ValueError(f"Non-planar wall face {face.index + 1} must have four corners")
        plane = [tuple(Vector((tangent.dot(p - origin), upright.dot(p - origin)))) for p in points]
        original_corners = dict(zip(plane, points))
        boundary = footprint(plane, f"Wall face {face.index + 1}", 0.001, 0.001)
        advanced = slot in slots and layout.needs_part_placement
        advanced_accessories = any(value in WALL_SLOTS and layouts.get(value, WallLayout()).needs_part_placement
                                   for value in layers)
        surface = (QuadSurface(plane, points, f"Wall face {face.index + 1}")
                   if warped and (advanced or advanced_accessories) else None)

        def project(x, z, inset=0):
            if inset == 0 and (x, z) in original_corners:
                return original_corners[x, z]
            return tuple(origin + x * tangent + z * upright - inset * outward)

        def plan_parts(part_slot, part_layout, candidates, size, setback):
            centered = (size is not None or part_slot in alternatives or source_wall_origin(source, part_slot) == 'MODULE'
                        or source.get(wall_center_key(part_slot), False))
            return list(plan_wall_placements(boundary, part_layout, face.index, bay_width, height, size, candidates,
                                             sequences[part_slot], centered, tangent, outward, project, surface, setback))

        if slot in slots and len(points) == 4 and layout.deform_mode == 'QUAD_FIT':
            quad_surface = surface or QuadSurface(plane, points, f"Wall face {face.index + 1}")
            if slot not in module_parts:
                marker = source.get(f"builderpro_cutter_material_{slot}")
                raw_parts = list(collection_parts(slots[slot], scale, depsgraph, transforms.get(slot)))
                if marker is not None:
                    raw_parts = [(vs, [tri for tri in tris if tri[2] != marker], divs) for vs, tris, divs in raw_parts]
                module_parts[slot] = raw_parts
            if not module_parts[slot]:
                raise ValueError(f"Wall slot {slot} requires mesh geometry to deform")
            budget = tessellate_quad_module(
                mesh, module_parts[slot], quad_surface, layout.deform_inset, layout.deform_subdivision,
                layout.deform_smooth, layout.deform_depth_mode,
                0.0 if surface_mount else depth.setback, budget, role if isinstance(role, str) else "Wall"
            )
            continue

        factors = None
        fitted = []
        detailed_placements = []
        candidates = ()
        if slot in slots:
            profile = profiles.get(slot)
            if not profile:
                x, z = window_width / 2, height * 0.245
                profile = [(-x, -z), (x, -z), (x, z), (-x, z)]
            size = None
            if fit:
                x0, x1, z0, z1 = rectangle_bounds(boundary)
                width = min(layout.opening_width or window_width, x1 - x0 - 0.16)
                aperture_height = min(layout.opening_height or height * 0.49, z1 - z0 - 0.16)
                if width >= 0.1 and aperture_height >= 0.1:
                    size = (width, aperture_height)
                else:
                    profile = None
            if advanced and profile:
                candidates = alternatives.get(slot) or (WallCandidate(profile, cutters.get(slot)),)
                detailed_placements = plan_parts(slot, layout, candidates, size, 0 if surface_mount else depth.setback)
                fitted = [(p.center, p.outline) for p in detailed_placements]
            elif profile:
                if size is not None:
                    profile, factors = fit_profile(profile, *size)
                centered = fit or source_wall_origin(source, slot) == 'MODULE' or source.get(wall_center_key(slot), False)
                fitted = list(openings_for_face(boundary, profile, bay_width, height, layout, face.index, centered))
        extras = {}
        accessory_variants = {}
        occupied = []
        for accessory_slot in layers:
            named = isinstance(accessory_slot, str)
            options = ([WallLayout(pattern='SINGLE', mounting='SURFACE', horizontal=side)
                        for side in ('LEFT', 'RIGHT', 'CENTER')] if named
                       else [layouts.get(accessory_slot, WallLayout())])
            centered = accessory_slot in WALL_SLOTS and (source_wall_origin(source, accessory_slot) == 'MODULE'
                       or source.get(wall_center_key(accessory_slot), False))
            placements = []
            proposed = []
            for option in options:
                detailed = []
                if accessory_slot in WALL_SLOTS and option.needs_part_placement:
                    choices = alternatives.get(accessory_slot) or (WallCandidate(accessory_profiles[accessory_slot]),)
                    detailed = plan_parts(accessory_slot, replace(option, mounting='SURFACE'), choices, None, 0)
                    proposed = [(p.center, p.outline) for p in detailed]
                else:
                    proposed = list(openings_for_face(boundary, accessory_profiles[accessory_slot], bay_width, height,
                                                       option, face.index, centered))
                primary_outline = None if advanced else accessory_profiles.get(slot)
                placements = accessory_positions(proposed, fitted, primary_outline, factors)
                placements = accessory_positions(placements, occupied, None, None)
                if placements:
                    if detailed:
                        accessory_variants[accessory_slot] = [p for p in detailed if (p.center, p.outline) in placements]
                    break
            if placements:
                layer_layout = layouts.get(accessory_slot, WallLayout())
                if accessory_slot in DRESSING_SLOTS and (
                        layer_layout.min_z > -999.0 or layer_layout.max_z < 999.0 or layer_layout.base_only):
                    filtered = []
                    for p in placements:
                        wz = project(*p[0])[2]
                        if layer_layout.min_z <= wz <= layer_layout.max_z and (
                                not layer_layout.base_only or wz <= ground + height * 1.05):
                            filtered.append(p)
                    placements = filtered
                    if accessory_slot in accessory_variants:
                        kept_pairs = set(placements)
                        accessory_variants[accessory_slot] = [
                            p for p in accessory_variants[accessory_slot] if (p.center, p.outline) in kept_pairs
                        ]
                if placements:
                    extras[accessory_slot] = placements
                    occupied.extend(placements)
            mesh.accessory_conflicts += len(proposed) - len(placements)
        if construction_wall and not warped:
            for kit,(profile,vertical) in tuple(pending_fittings.items()):
                if kit in extras:
                    del pending_fittings[kit]
                    continue
                if vertical in ('BOTTOM', 'GROUND') and min(p.z for p in points)>ground+.20:
                    continue
                for horizontal in ('RIGHT','LEFT','CENTER'):
                    option=WallLayout(pattern='SINGLE',mounting='SURFACE',horizontal=horizontal,
                                      vertical='BOTTOM' if vertical == 'GROUND' else vertical)
                    proposals=list(openings_for_face(boundary,profile,bay_width,height,option,face.index))
                    proposals=accessory_positions(proposals,fitted,None if advanced else accessory_profiles.get(slot),factors)
                    proposals=accessory_positions(proposals,occupied,None,None)
                    if proposals:
                        if vertical == 'GROUND':
                            (x,z), _ = proposals[0]
                            yaw = tuple(Matrix((tangent, -outward, UP)).transposed().to_euler())
                            ground_fittings.append((kit, project(x,z), outward, yaw, profile[0][1]))
                        else:
                            extras[kit]=proposals
                        occupied.extend(proposals)
                        del pending_fittings[kit]
                        break
            construction_facades.fit_wall(mesh,method,mesh.era,project,boundary,
                                         [loop for _,loop in (*fitted,*occupied)],height,
                                         min(p.z for p in points)-ground)
        dressing_cuts_wall = any(
            s in DRESSING_SLOTS and layouts.get(s, WallLayout()).dressing_boolean and s in cutters
            for s in extras
        )
        if (not fitted or surface_mount) and not dressing_cuts_wall:
            mesh.face(points, role, source_uv, face.use_smooth)
        if not fitted and not extras:
            continue
        if fitted and not surface_mount:
            for _, opening_loop in fitted:
                oxs = [p[0] for p in opening_loop]
                ozs = [p[1] for p in opening_loop]
                mesh.opening_cut_volumes.append((
                    origin, tangent, upright, outward,
                    min(oxs) - 0.015, max(oxs) + 0.015, min(ozs) - 0.015, max(ozs) + 0.015,
                    depth.thickness + 0.20,
                ))
        if warped and surface is None:
            surface = QuadSurface(plane, points, f"Wall face {face.index + 1}")
        uv_at = wall_uv_projection(plane, source_uv) if source_uv and fitted and not surface_mount else None
        for accessory_slot, placements in extras.items():
            layer_layout = layouts.get(accessory_slot, WallLayout())
            if accessory_slot in DRESSING_SLOTS and layer_layout.dressing_boolean and accessory_slot in cutters:
                cut_rot = tuple(Matrix((tangent, -outward, upright)).transposed().to_euler())
                if warped:
                    mesh.cuts.append(WallCut(
                        [(x, 0, z) for x, z in boundary], [(x, depth.thickness, z) for x, z in boundary],
                        role if not fitted or surface_mount else "Wall", accessory_slot,
                        [((x, depth.setback, z), (0, 0, 0), None) for (x, z), _ in placements],
                        surface, None, face.use_smooth
                    ))
                else:
                    mesh.cuts.append(WallCut(
                        [project(x, z, 0) for x, z in boundary], [project(x, z, depth.thickness) for x, z in boundary],
                        role if not fitted or surface_mount else "Wall", accessory_slot,
                        [(project(*c, depth.setback), cut_rot, None) for c, _ in placements],
                        None, None, face.use_smooth
                    ))
            if accessory_slot in accessory_variants:
                place_wall_parts(mesh, accessory_variants[accessory_slot], accessory_slot, accessory_slot in alternatives)
            else:
                mount_surface(mesh, placements, accessory_slot, tangent, upright, outward, project, surface)
        if supports_eave and settings["rain_gutters"]:
            wall_point = surface.project if warped else project
            windows.extend([Vector(wall_point(*p)) for p in opening] for _, opening in (*fitted, *occupied))

        def project_uv(positions, uv=uv_at, base=origin, horizontal=tangent, vertical=upright):
            return [uv(horizontal.dot(p - base), vertical.dot(p - base)) for p in positions]

        if advanced:
            if detailed_placements and not surface_mount:
                shared = any(adjacent_walls[edge] > 1 for edge in face.edge_keys)
                cut_wall_parts(mesh, detailed_placements, candidates, cutters, slot, boundary, project, role, depth,
                               surface, uv_at, project_uv, face.use_smooth, shared)
            if surface is not None and conform and detailed_placements and not surface_mount and not layout.ignore_incline:
                for placement in detailed_placements:
                    parts = candidates[placement.candidate].parts
                    if not parts:
                        if slot not in module_parts:
                            module_parts[slot] = list(collection_parts(slots[slot], scale, depsgraph, transforms.get(slot)))
                        parts = module_parts[slot]
                    budget = conform_module(mesh, parts, placement.center, surface, placement.factors, budget,
                                            placement.inset)
            else:
                place_wall_parts(mesh, detailed_placements, slot, slot in alternatives)
            if len(mesh.anchors) > MAX_ANCHORS:
                raise ValueError("Increase the wall spacing or split the shell into separate buildings")
            continue
        anchor_start = len(mesh.anchors)
        size_key = None
        if fitted and factors and slot not in transforms and (sash_slot := legacy_sash_slot(slots[slot])):
            style = settings.get('window_style','SLIDING')
            size_key = sized_sash(sash_slot,'SLIDING' if style=='MIXED' else style,factors[0],factors[2])
        if surface_mount and fitted:
            mount_surface(mesh, fitted, slot, tangent, upright, outward, project, surface, factors)
        if fitted and not surface_mount and warped:
            if slot in cutters:
                shared = any(adjacent_walls[edge] > 1 for edge in face.edge_keys)
                mesh.cuts.append(WallCut([(x, 0, z) for x, z in boundary],
                                         [(x, depth.thickness, z) for x, z in boundary], role, slot,
                                         [((x, depth.setback, z), (0, 0, 0), factors) for (x, z), _ in fitted],
                                         surface, (lambda points, uv=uv_at: [uv(p.x, p.z) for p in points])
                                         if uv_at else None, face.use_smooth,
                                         tuple(range(1, len(boundary) + 2)) if shared else ()))
            else:
                curved_wall(mesh, boundary, fitted, surface, role, depth.setback, uv_at, face.use_smooth)
            if conform:
                key = size_key or slot
                if key not in module_parts:
                    collection = fitted_collection(size_key,scale) if size_key else slots[slot]
                    module_parts[key] = list(collection_parts(collection, scale, depsgraph, transforms.get(slot)))
                    if not module_parts[key]:
                        raise ValueError(f"Conforming window slot {slot} requires mesh components")
                for center, _ in fitted:
                    budget = conform_module(mesh, module_parts[key], center, surface, None if size_key else factors, budget,
                                            depth.setback)
            else:
                for center, _ in fitted:
                    point, surface_normal = surface.evaluate(*center)
                    axis = (tangent - tangent.dot(surface_normal) * surface_normal).normalized()
                    vertical = surface_normal.cross(axis)
                    angles = Matrix((axis, -surface_normal, vertical)).transposed().to_euler()
                    if factors is not None:
                        mesh.anchor_scales[len(mesh.anchors)] = factors
                    mesh.anchors.append((tuple(point - depth.setback * surface_normal), tuple(angles), slot))
        elif fitted and not surface_mount:
            rotation = tuple(Matrix((tangent, -outward, upright)).transposed().to_euler())

            shared = slot in cutters and any(adjacent_walls[edge] > 1 for edge in face.edge_keys)
            # Adjacent authored walls are a common exterior skin. The working cutter
            # volume still supplies the reveal, without inserting a separate closed pillar.
            omit_sides = tuple(range(1, len(boundary) + 2)) if shared else ()
            add_opening(mesh, boundary, fitted, project, role, rotation, slot, factors, slot in cutters, depth,
                        uv_at, face.use_smooth, project_uv if uv_at else None, omit_sides)
        if size_key:
            for i in range(anchor_start,len(mesh.anchors)):
                mesh.fitted_parts[i] = size_key
            if anchor_start < len(mesh.anchors) and '/SLIDING/' in size_key and min(factors[0],factors[2])>=.30:
                mesh.sash_sources[size_key] = slots[slot]
        if len(mesh.anchors) > MAX_ANCHORS:
            raise ValueError("Increase the wall spacing or split the shell into separate buildings")
    foundation = fit_shell_foundation(mesh, source, vertices, matrix, settings, depsgraph, scale) if inherited_mesh is None else None
    t_fn = terrain_sampler(settings.get("terrain_object", ""), depsgraph, scale, source.matrix_world.translation)
    for kit, point, outward, yaw, low in ground_fittings:
        clearance = max(0, settings['foundation_projection']) + .045 if foundation else .045
        ground_z = foundation.ground if foundation else ground
        mesh.anchors.append(((point[0]+outward.x*clearance, point[1]+outward.y*clearance, ground_z-low), yaw, kit))
    if inherited_mesh is None:
        fit_shell_supports(mesh, data, vertices, matrix, scale, settings, foundation, t_fn)
    if roof_faces:
        edge_ids = ({frozenset(edge.vertices): (edge.index, edge.vertices[0]) for edge in data.edges}
                    if settings["rain_gutters"] else {})
        layer = data.attributes.get(ROOF_DECK)
        if layer is not None and (layer.domain != 'FACE' or layer.data_type != 'FLOAT'):
            raise ValueError("Roof deck thickness must be a float face attribute")
        deck_depths = {index: layer.data[index].value * scale for index, _, _ in roof_faces} if layer else None
        dress_authored_roof(mesh, roof_faces, walls, edge_ids, slots, settings, drain_overrides or {},
                            foundation=foundation, deck_depths=deck_depths)
    if equipment:
        world_rotation=source.matrix_world.to_quaternion()
        for kit,point,rotation,size in equipment:
            mesh.anchor_scales[len(mesh.anchors)]=tuple(size)
            mesh.anchors.append((tuple(matrix @ Vector(point)*scale),
                                 tuple((world_rotation @ Euler(rotation).to_quaternion()).to_euler()),kit))
    if stations:
        mount_roof_antenna(mesh, antenna, stations)
    if extract_floors:
        interiors_from_shell(mesh, data, vertices, settings, furnishing, guides)
    fit_edges(mesh, source, vertices, mirrored, scale, slots, depsgraph)
    return mesh
