"""Footprint reading, mesh assembly pipeline and district staging."""

from dataclasses import dataclass
from math import isclose, radians

import bpy
from mathutils import Matrix, Vector

from . import (assembly_transfer, construction_facades, edge_modules, equipment_kits, facade_kits,
               foundations, kit_library, lighting, modules, roof_kits, wall_layout, wall_roles)
from .construction_methods import EQUIPMENT_SETTINGS, defaults_for
from .cutters import WallDepth, apply_cuts, marker_faces, read_cutter, wall_cutter
from .district import LOT_EDIT_KEYS, ROOF_KEYS, apply_lot_edits, recipe
from .geometry import FACADE_DETAIL_SLOT, HORIZONTAL_SLOT, VERTICAL_SLOT, generate
from .materials import material
from .partitions import SHELL_PARTITION_SETTINGS
from .shell import DRESSING_SLOTS, generate_shell, is_shell
from .supports import SHELL_SUPPORT_SETTINGS
from .wall_variants import read_wall_candidates
from .warping import collection_bounds_points, collection_parts, wall_collection_transform, wall_helper_transform


VERSION = 1


def read_outline(source, meters_per_unit, depsgraph=None, use_evaluated=False):
    eval_obj = eval_mesh = None
    try:
        if use_evaluated and depsgraph is not None:
            eval_obj = source.evaluated_get(depsgraph)
            eval_mesh = eval_obj.to_mesh()
            data = eval_mesh
        else:
            data = source.data
        if source.type != 'MESH' or source.mode != 'OBJECT' or len(data.polygons) != 1:
            raise ValueError("Select an object-mode mesh containing one footprint face")
        world = source.matrix_world
        coordinates = [world @ data.vertices[i].co for i in data.polygons[0].vertices]
        origin = world.translation.copy()
        origin.z = coordinates[0].z
        if any(abs(p.z - origin.z) * meters_per_unit > 0.001 for p in coordinates):
            raise ValueError("The footprint face must be horizontal within 1 mm")
        points = [((p.x - origin.x) * meters_per_unit,
                   (p.y - origin.y) * meters_per_unit) for p in coordinates]
        return origin, points
    finally:
        if eval_obj is not None and eval_mesh is not None:
            eval_obj.to_mesh_clear()


def footprint_module_slots(source, outline, collections, data=None):
    edge_slots = {}
    data = data or source.data
    if collections:
        boundary = dict(zip(data.polygons[0].vertices, outline))
        slots = data.attributes.get(modules.EDGE_ROLE)
        if slots is not None and (slots.data_type != 'INT' or slots.domain != 'EDGE'):
            raise ValueError("The wall slot attribute must be an integer edge attribute")
        for edge in data.edges:
            slot = slots.data[edge.index].value if slots is not None else 1
            a, b = edge.vertices
            if slot in wall_roles.WALL_SLOTS and slot in collections and a in boundary and b in boundary:
                edge_slots[frozenset((boundary[a], boundary[b]))] = slot
    return edge_slots


def generate_from_footprint(source, scale, settings, collections, profiles, cutters, drain_overrides, depth,
                            visible_bounds, inherited=None, depsgraph=None):
    if inherited is None:
        origin, outline = read_outline(source, scale, depsgraph, settings.get("use_evaluated_source", False))
        edge_slots = footprint_module_slots(source, outline, collections)
    else:
        outline, edge_slots = inherited.outline, inherited.slots
        origin = source.matrix_world.translation.copy()
    t_fn = foundations.terrain_sampler(settings.get("terrain_object", ""), depsgraph, scale, origin)
    bounds = {}
    equipment = (settings.get("outdoor_socket") or settings.get("equipment_ventilation")
                 or any(settings.get(key) for key in equipment_kits.CATEGORIES))
    equipment_bounds = {}
    for slot, collection in collections.items():
        wall_part = slot in wall_roles.WALL_SLOTS or slot == FACADE_DETAIL_SLOT
        sash = slot in facade_kits.SASH_SPECS
        if not (wall_part or sash or (equipment and (isinstance(slot, str) or slot in facade_kits.PARTS))):
            continue
        points = visible_bounds.get(slot)
        if points is None:
            points = [point * scale for point in modules.collection_points(collection)]
        if points:
            envelope = tuple((min(axis), max(axis)) for axis in zip(*points))
            if wall_part:
                bounds[slot] = envelope[0]
            equipment_bounds[slot] = envelope
    centered_profiles = {slot for slot in profiles if wall_roles.source_wall_origin(source, slot) == 'MODULE'
                         or source.get(wall_roles.wall_center_key(slot), False)}
    return origin, generate(outline, **settings, modules=edge_slots, slots=collections.keys(),
                            profiles=profiles, cutter_slots=cutters, drain_overrides=drain_overrides,
                            module_bounds=bounds, depth=depth, equipment_bounds=equipment_bounds,
                            centered_profiles=centered_profiles, terrain_fn=t_fn,
                            skip_facades=inherited.replaced if inherited is not None else ())


def footprint_settings(settings):
    return {key: value for key, value in settings.items()
            if key not in ("street_finish", "conform_wall_parts", "preset_overrides",
                           "window_setback", "cut_wall_thickness", "auto_interior",
                           "interior_slab_thickness", "interior_pick_variants", "edge_bevel_normals",
                           *SHELL_SUPPORT_SETTINGS, *SHELL_PARTITION_SETTINGS)}


def build_uv_map(mesh, geometry, name):
    kit_library.box_uv(mesh, name, geometry.vertices, overrides=geometry.uvs)
    for channel_name, overrides in getattr(geometry, "uv_channels", {}).items():
        if not overrides or not mesh.polygons:
            continue
        layer = mesh.uv_layers.new(name=channel_name, do_init=False)
        zero = [0.0] * (len(mesh.loops) * 2)
        layer.uv.foreach_set('vector', zero)
        for face_idx, coords in overrides.items():
            if face_idx < len(mesh.polygons):
                poly = mesh.polygons[face_idx]
                for corner_i, uv in zip(poly.loop_indices, coords):
                    layer.uv[corner_i].vector = uv
    if name in mesh.uv_layers:
        base_layer = mesh.uv_layers[name]
        mesh.uv_layers.active = base_layer
        base_layer.active_render = True


def builtin_module(slot, scale, cover, bank=None):
    name = equipment_kits.SOCKET if slot == facade_kits.OUTDOOR_SOCKET else slot
    if name in equipment_kits.KITS or name in equipment_kits.LIGHTING_KITS:
        return equipment_kits.collection_for(name, scale, bank)
    if name in construction_facades.PARTS:
        return construction_facades.collection_for(name, scale, bank)
    if slot in facade_kits.PARTS:
        return facade_kits.collection_for(slot, scale, bank)
    if slot in roof_kits.DETAILS:
        return roof_kits.detail_collection(slot, scale, bank)
    if isinstance(slot, str):
        return facade_kits.fitted_collection(slot, scale, bank)
    return roof_kits.collection_for(slot, cover, scale, bank)


def district_detail(slot):
    if not isinstance(slot, str):
        return slot in (roof_kits.FIELD, roof_kits.EAVES, roof_kits.RIDGE)
    if slot.startswith('equip.'):
        return slot not in ('equip.eco_tank', 'equip.eco_pump', 'equip.lp_cylinders')
    return slot in ('method.tie_hole', 'method.smart_meter', 'method.stainless_vent',
                    'roof.sleeve_tile', 'roof.snow_guard')


def wall_part_geometry(source, collections, primary, surface_slots, scale, depth, depsgraph, conform,
                       alternative_slots=()):
    transforms, profile_transforms, cutters = {}, {}, {}
    markers, visible_bounds, visual_parts = {}, {}, {}
    identity = Matrix.Identity(4)
    for slot, collection in collections.items():
        if slot not in wall_roles.WALL_SLOTS:
            if slot in DRESSING_SLOTS and (cutter := source.get(modules.cutter_key(slot))) is not None:
                if not isinstance(cutter, bpy.types.Object) or cutter.type != 'MESH':
                    raise ValueError(f"Solid cutter {slot} must be a mesh")
                cutters[slot] = read_cutter(cutter, scale, slot, depth)
            continue
        axes = source.get(wall_roles.wall_axes_key(slot), 'BUILDERPRO')
        rotation = wall_roles.WALL_AXIS_TRANSFORM if axes == 'AUTO_BUILDING' else identity
        mode = wall_roles.source_wall_origin(source, slot)
        alternatives = slot in alternative_slots
        origin, placement = wall_collection_transform(collection, rotation, depsgraph, mode == 'MODULE' and not alternatives)
        center = Vector((0, 0, 0))
        centered = source.get(wall_roles.wall_center_key(slot), False) and not alternatives
        marker = source.get(modules.cutter_material_key(slot))
        measure = origin is not None or centered
        parts = None
        if marker is not None:
            if not isinstance(marker, bpy.types.Material):
                raise ValueError(f"Embedded cutter material in wall slot {slot} must be a material")
            markers[slot] = marker
            visible = []
            if not alternatives:
                parts = list(collection_parts(collection, scale, depsgraph, placement))
                visible = list(modules.visible_points(parts, marker))
                if not visible:
                    raise ValueError(f"Wall slot {slot} needs visible mesh faces in addition to its cutter")
        elif measure:
            visible = [point * scale for point in collection_bounds_points(collection, depsgraph, placement, exact=True)]
        else:
            visible = []
        if centered and visible:
            xs, _, zs = zip(*visible)
            shift = Vector(((min(xs) + max(xs)) / 2, 0, (min(zs) + max(zs)) / 2))
            center = shift / scale
            placement = Matrix.Translation(-center) @ placement
            points = (point for vertices, _, _ in parts for point in vertices) if parts is not None else iter(visible)
            for point in points:
                point -= shift
        if visible:
            visible_bounds[slot] = visible
        if placement != identity:
            transforms[slot] = placement
        if parts is not None:
            cutter_vertices, cutter_faces = marker_faces(parts, marker)
            if not cutter_faces:
                raise ValueError(f"No faces use the embedded cutter material in wall slot {slot}")
            if slot in primary and slot not in surface_slots:
                cutters[slot] = wall_cutter(cutter_vertices, cutter_faces, slot, depth)
            if conform:
                visual_parts[slot] = [(vertices, [tri for tri in triangles if tri[2] != marker], divisions)
                                      for vertices, triangles, divisions in parts]
        if slot in primary and slot not in surface_slots:
            if (cutter := source.get(modules.cutter_key(slot))) is not None:
                if not isinstance(cutter, bpy.types.Object) or cutter.type != 'MESH':
                    raise ValueError(f"Solid cutter {slot} must be a mesh")
                helper = wall_helper_transform(cutter, rotation, origin, center, depsgraph)
                cutters[slot] = read_cutter(cutter, scale, slot, depth, helper)
            profile = source.get(modules.profile_key(slot))
            if isinstance(profile, bpy.types.Object):
                profile_transforms[slot] = wall_helper_transform(profile, rotation, origin, center, depsgraph)
    return transforms, profile_transforms, cutters, markers, visible_bounds, visual_parts


def build_mesh(context, source, settings, collections, tree_cache=None, drain_overrides=None, bank=None,
               cut_cache=None):
    units = context.scene.unit_settings
    scale = units.scale_length if units.system != 'NONE' else 1.0
    depth = WallDepth(settings["window_setback"], settings["cut_wall_thickness"])
    if settings.get("interior_density_min", 1) > settings.get("interior_density_max", 1):
        raise ValueError("The minimum interior density must be at most the maximum density")
    authored = is_shell(source)
    assignments = wall_roles.face_assignments(source) if authored else None
    if authored:
        collections = collections.copy()
        for key in set(modules.shell_equipment_keys(source)) - {""} - collections.keys():
            library = equipment_kits if key in equipment_kits.KITS else construction_facades
            collections[key] = library.collection_for(key, scale)
    layouts = {slot: wall_layout.source_layout(source, slot) for slot in collections
               if authored and (slot in wall_roles.WALL_SLOTS or slot in DRESSING_SLOTS)}
    surface_slots = {slot for slot, layout in layouts.items() if layout.mounting == 'SURFACE'}
    alternative_slots = {slot for slot in wall_roles.WALL_SLOTS
                         if slot in layouts and layouts[slot].part_selection != 'COLLECTION'}
    primary = collections
    if authored:
        used = {assignment.slot for assignment in assignments if not assignment.roof}
        primary = {slot: collection for slot, collection in collections.items() if slot in used}
    has_wall_parts = any(slot in collections for slot in (*wall_roles.WALL_SLOTS, *DRESSING_SLOTS))
    depsgraph = context.evaluated_depsgraph_get() if (
        authored or has_wall_parts or settings.get("use_evaluated_source") or settings.get("terrain_object")
    ) else None
    transforms, helpers, cutters, markers, visible_bounds, visual_parts = (
        wall_part_geometry(source, collections, primary, surface_slots, scale, depth, depsgraph,
                           authored and settings["conform_wall_parts"], alternative_slots)
        if has_wall_parts else ({}, {}, {}, {}, {}, {}))
    fit_slots = {slot for slot in primary if slot not in alternative_slots
                 and (settings["fit_windows"] or (slot in layouts and layouts[slot].fit_size))}
    profile_slots = {slot: collection for slot, collection in primary.items()
                     if slot not in surface_slots or slot not in alternative_slots}
    profiles = modules.read_profiles(source, profile_slots, scale, fit_slots, cutters, surface_slots,
                                     visible_bounds, depsgraph, transforms, helpers)
    alternatives = {slot: read_wall_candidates(source, slot, collections[slot], scale, depsgraph, markers.get(slot),
                                                profiles.get(slot), cutters.get(slot))
                    for slot in alternative_slots}
    inherited = assembly_transfer.inherited_facades(source, scale, settings, assignments, collections, layouts) if authored else None
    if authored:
        origin = source.matrix_world.translation.copy()
        accessory_bounds = visible_bounds | {slot: [Vector((x, 0, z)) for x, z in parts[0].profile]
                                             for slot, parts in alternatives.items()}
        base_geometry = None
        if inherited is not None:
            inherited_kits = {key: coll for key, coll in collections.items() if key not in (HORIZONTAL_SLOT, VERTICAL_SLOT)}
            _, base_geometry = generate_from_footprint(source, scale, footprint_settings(settings), inherited_kits,
                                                        profiles, cutters, drain_overrides, depth, visible_bounds,
                                                        inherited)
            if inherited.default_slot in inherited_kits:
                sash_slots = (facade_kits.TIMBER_SASH, facade_kits.ALUMINUM_SASH, facade_kits.FROSTED_SASH)
                for index in base_geometry.fitted_parts:
                    point, rotation, slot = base_geometry.anchors[index]
                    if slot in sash_slots:
                        base_geometry.anchors[index] = point, rotation, inherited.default_slot
        geometry = generate_shell(source, scale, collections, profiles, settings, cutters,
                                  depsgraph, depth, drain_overrides, layouts,
                                  modules.wall_accessory_profiles(source, collections, scale, depsgraph, accessory_bounds,
                                                                  assignments, transforms),
                                  visual_parts, assignments, transforms, alternatives, base_geometry,
                                  inherited.kept_faces if inherited is not None else ())
    else:
        origin, geometry = generate_from_footprint(source, scale, footprint_settings(settings), collections, profiles,
                                                  cutters, drain_overrides, depth, visible_bounds, depsgraph=depsgraph)
    apply_cuts(context, geometry, cutters, cut_cache)
    mesh = bpy.data.meshes.new("BuilderPro Geometry")
    try:
        vertices = geometry.vertices + [point for point, _, _ in geometry.anchors]
        if scale != 1:
            vertices = [(x / scale, y / scale, z / scale) for x, y, z in vertices]
        mesh.from_pydata(vertices, [], geometry.faces)
        if geometry.drain_report:
            mesh["builderpro_drain_report"] = geometry.drain_report
        if inherited is not None:
            mesh["builderpro_footprint_drain_sides"] = True
        if geometry.accessory_conflicts:
            mesh["builderpro_accessory_conflicts"] = geometry.accessory_conflicts
        if geometry.unbound_edges:
            mesh["builderpro_unbound_edges"] = geometry.unbound_edges
        if geometry.short_edges:
            mesh["builderpro_short_edges"] = geometry.short_edges
        if geometry.equipment and geometry.equipment.unrouted:
            mesh["builderpro_unrouted_ac"] = geometry.equipment.unrouted
        mesh.update()
        roles = list(dict.fromkeys(geometry.roles))
        effective_finish = settings["street_finish"]
        if settings.get("reno_repaint") and effective_finish in ("DEFAULT", "PLASTER", "SHIKKUI", "TIMBER"):
            effective_finish = "LAP_PAINT"
        for role in roles:
            mesh.materials.append(material(role, effective_finish) if isinstance(role, str) else role)
        material_indices = {role: index for index, role in enumerate(roles)}
        mesh.polygons.foreach_set("material_index", [material_indices[r] for r in geometry.roles])
        authored_uv = source.data.uv_layers.active if authored else None
        build_uv_map(mesh, geometry, authored_uv.name if authored_uv else "UVMap")
        if geometry.smooth:
            mesh.polygons.foreach_set("use_smooth", [index in geometry.smooth for index in range(len(geometry.faces))])
        tree = None
        if geometry.anchors:
            fitted = geometry.fitted_parts
            render_keys = [fitted.get(i, slot) for i, (_, _, slot) in enumerate(geometry.anchors)]
            channels = modules.named_channels((None, None, slot) for slot in render_keys)
            if channels:
                mesh[modules.NAMED_CHANNELS] = channels
            slot_values = [0] * len(geometry.vertices)
            rotations = [0.0] * (3 * len(geometry.vertices))
            scales = [1.0] * (3 * len(geometry.vertices))
            for index, (_, euler, slot) in enumerate(geometry.anchors):
                slot_values.append(channels.get(slot, slot))
                rotations.extend(euler)
                scales.extend(geometry.anchor_scales.get(index, (1.0, 1.0, 1.0)))
            mesh.attributes.new(modules.MODULE_SLOT, 'INT', 'POINT').data.foreach_set("value", slot_values)
            mesh.attributes.new(modules.MODULE_ROTATION, 'FLOAT_VECTOR', 'POINT').data.foreach_set("vector", rotations)
            mesh.attributes.new(modules.MODULE_SCALE, 'FLOAT_VECTOR', 'POINT').data.foreach_set("vector", scales)
            fitted_attributes = bool(fitted) or bank is not None
            if fitted_attributes:
                mesh.attributes.new(modules.FITTED_SLOT, 'INT', 'POINT').data.foreach_set(
                    "value", [0] * len(geometry.vertices) + [channels.get(slot, slot) for slot in render_keys])
                fitted_scales = list(scales)
                for i in fitted:
                    index = 3 * (len(geometry.vertices) + i)
                    fitted_scales[index:index + 3] = (1.0, 1.0, 1.0)
                mesh.attributes.new(modules.FITTED_SCALE, 'FLOAT_VECTOR', 'POINT').data.foreach_set("vector", fitted_scales)
            variant_slots = frozenset(channels.get(geometry.anchors[index][2], geometry.anchors[index][2])
                                      for index in geometry.anchor_variants)
            if variant_slots:
                picks = [0] * len(geometry.vertices)
                picks.extend(geometry.anchor_variants.get(index, 0) for index in range(len(geometry.anchors)))
                mesh.attributes.new(modules.MODULE_VARIANT, 'INT', 'POINT').data.foreach_set("value", picks)
            if geometry.anchor_offsets:
                offsets = [0.0] * (3 * len(vertices))
                for i, offset in geometry.anchor_offsets.items():
                    start = 3 * (len(geometry.vertices) + i)
                    offsets[start:start + 3] = [value / scale for value in offset]
                mesh.attributes.new(modules.MODULE_OFFSET, 'FLOAT_VECTOR', 'POINT').data.foreach_set("vector", offsets)
            used, sash_sizes, bank_indices = {}, {}, {}
            for slot in dict.fromkeys(render_keys):
                channel = channels.get(slot, slot)
                name = equipment_kits.SOCKET if slot == facade_kits.OUTDOOR_SOCKET else slot
                if name in collections:
                    used[channel] = collections[name]
                elif slot in geometry.sash_sources:
                    used[channel] = geometry.sash_sources[slot]
                    _, family, _, width, height = slot.split('/')
                    stile = facade_kits.SASH_SPECS[int(family)]['stile']
                    sash_sizes[channel] = (float(width), float(height), stile, scale)
                elif bank is not None and channel not in variant_slots:
                    bank_indices[slot] = 1 + builtin_module(slot, scale, settings["roof_cover"], bank)
                else:
                    used[channel] = builtin_module(slot, scale, settings["roof_cover"])
            active_bank = bank.collection if bank_indices else None
            if active_bank is not None:
                vertex_count = len(geometry.vertices)
                mesh.attributes.new(modules.BANK_INDEX, 'INT', 'POINT').data.foreach_set(
                    "value", [0] * vertex_count + [bank_indices.get(slot, 0) for slot in render_keys])
                detail_keys = {slot for slot in bank_indices if district_detail(slot)}
                mesh.attributes.new(modules.LOD_DETAIL, 'BOOLEAN', 'POINT').data.foreach_set(
                    "value", [False] * vertex_count + [slot in detail_keys for slot in render_keys])
            active_markers = {slot: markers[slot] for slot in used if slot in markers}
            wall_alternative_counts = {slot: len(alternatives[slot]) for slot in used.keys() & alternatives.keys()}
            active_transforms = {slot: transforms[slot] for slot in used.keys() & transforms.keys()}
            transform_key = tuple(sorted((slot, tuple(map(tuple, transform)))
                                         for slot, transform in active_transforms.items()))
            key = (tuple(sorted(used.items())), variant_slots, tuple(sorted(active_markers.items())), transform_key,
                   fitted_attributes, tuple(sorted(sash_sizes.items())), active_bank,
                   tuple(sorted(wall_alternative_counts.items())), bool(geometry.anchor_offsets))
            tree = tree_cache.get(key) if tree_cache is not None else None
            if tree is None:
                tree = modules.build_tree(used, variant_slots, active_markers, active_transforms, fitted_attributes,
                                          sash_sizes, active_bank, wall_alternative_counts, bool(geometry.anchor_offsets))
                if tree_cache is not None:
                    tree_cache[key] = tree
    except Exception:
        bpy.data.meshes.remove(mesh)
        raise
    return origin, mesh, tree


def create_footprint(collection, location, width, depth, scale, *, opposite=False, name="Building Footprint"):
    x, y = width / (2 * scale), depth / (2 * scale)
    corners = [(-x, -y, 0), (x, -y, 0), (x, y, 0), (-x, y, 0)]
    if opposite:
        corners = corners[2:] + corners[:2]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(corners, [], [(0, 1, 2, 3)])
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj.location = location
    obj.display_type = 'WIRE'
    obj.hide_render = True
    return obj


def select(context, obj):
    for selected in context.selected_objects:
        selected.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


def replace_build_geometry(target, prepared, edge_bevel=False):
    origin, mesh, tree = prepared
    if target.data != mesh:
        old = target.data
        target.data = mesh
        if old.users == 0:
            bpy.data.meshes.remove(old)
    target.location = origin
    modifier = modules.placement_modifier(target)
    old_tree = target.get(modules.TREE_KEY)
    if tree is not None:
        if modifier is None:
            modifier = target.modifiers.new("BuilderPro Modules", 'NODES')
            target.modifiers.move(len(target.modifiers) - 1, 0)
        modifier.node_group = tree
        target[modules.TREE_KEY] = tree
    elif old_tree is not None:
        if modifier is not None:
            target.modifiers.remove(modifier)
        del target[modules.TREE_KEY]
    if old_tree is not None and old_tree != tree and old_tree.users == 0:
        bpy.data.node_groups.remove(old_tree)
    bevel = target.modifiers.get("BuilderPro Bevel")
    wn = target.modifiers.get("BuilderPro WeightedNormal")
    if edge_bevel:
        if bevel is None:
            bevel = target.modifiers.new("BuilderPro Bevel", 'BEVEL')
            bevel.width = 0.008
            bevel.segments = 1
            bevel.limit_method = 'ANGLE'
            bevel.angle_limit = radians(35)
        if wn is None:
            wn = target.modifiers.new("BuilderPro WeightedNormal", 'WEIGHTED_NORMAL')
            wn.keep_sharp = True
    else:
        if wn is not None:
            target.modifiers.remove(wn)
        if bevel is not None:
            target.modifiers.remove(bevel)


def apply_build(collection, source, settings, prepared, target=None):
    if target is None:
        target = bpy.data.objects.new("BuilderPro Building", prepared[1])
        collection.objects.link(target)
    replace_build_geometry(target, prepared, edge_bevel=settings.get("edge_bevel_normals", False))
    target["builderpro_version"] = VERSION
    target["builderpro_source"] = source
    target["builderpro_settings"] = settings
    lighting.update_scene_lighting_materials(settings.get("time_of_day", 'DAY'))
    return target


def generation_defaults():
    op_cls = bpy.types.BUILDERPRO_OT_generate
    props = bpy.ops.builderpro.generate.get_rna_type().properties
    return {key: props[key].default for key in op_cls.setting_names}


def building_source(context, match_existing=False):
    target = context.object
    version = target.get("builderpro_version")
    if version is None and (match_existing or target.get(edge_modules.NATIVE_TRIMS)
                            or wall_roles.has_role_materials(target.data)):
        matches = [obj for obj in context.scene.objects if obj.get("builderpro_source") == target]
        if len(matches) > 1:
            raise ValueError("Select which generated building to update")
        if matches:
            target = matches[0]
            version = target.get("builderpro_version")
    if version is None:
        return target, None
    if version != VERSION:
        raise ValueError("This building requires a different BuilderPro version")
    source = target.get("builderpro_source")
    if not isinstance(source, bpy.types.Object) or source.type != 'MESH' or source.name not in context.scene.objects:
        raise ValueError("The building's source footprint is missing from this scene")
    return source, target


def failed_outlets(mesh):
    return sum(outlet["status"] in {'BLOCKED', 'SHORT', 'FALLBACK', 'NO_WALL'} or outlet.get("long_span", False)
               for entry in mesh.get("builderpro_drain_report", {}).values()
               for outlet in entry.get("outlets", {'1': entry}).values())


def report_build_warnings(operator, mesh):
    warnings = []
    if count := failed_outlets(mesh):
        warnings.append(f"{count} drain positions need review")
    elbows = sum(outlet.get("eaves_elbows") == "PROCEDURAL"
                 for report in mesh.get("builderpro_drain_report", {}).values()
                 for outlet in report.get("outlets", {"1": report}).values())
    if elbows:
        warnings.append(f"{elbows} outlets use generated pipe fittings")
    if count := mesh.get("builderpro_accessory_conflicts"):
        warnings.append(f"{count} wall accessories skipped to keep openings clear")
    if count := mesh.get("builderpro_unrouted_ac"):
        warnings.append(f"{count} AC line covers need a clear wall route")
    if count := mesh.get("builderpro_unbound_edges"):
        warnings.append(f"{count} tagged edges need a collection or profile")
    if count := mesh.get("builderpro_short_edges"):
        warnings.append(f"{count} tagged edges were too short for their parts")
    if warnings:
        operator.report({'WARNING'}, " · ".join(warnings))


@dataclass
class DistrictLot:
    source: object
    target: object
    key: str
    outline: list


@dataclass
class DistrictDraft:
    lot: DistrictLot
    settings: dict
    data: tuple
    identity: tuple
    drain_overrides: dict
    lot_edits: dict


def district_lots(context, sources=None):
    if sources is None:
        sources = {obj.get("builderpro_source") if obj.get("builderpro_version") else obj
                   for obj in context.selected_objects if obj.type == 'MESH'}
    if None in sources or any(source.name not in context.scene.objects for source in sources):
        raise ValueError("A selected building is missing its source footprint")
    existing = {}
    for obj in context.scene.objects:
        if obj.get("builderpro_batch"):
            existing.setdefault(obj.get("builderpro_source"), []).append(obj)
    units = context.scene.unit_settings
    scale = units.scale_length if units.system != 'NONE' else 1
    context.view_layer.update()
    for source in sorted(sources, key=lambda item: item.name_full):
        try:
            matches = existing.get(source, [])
            if len(matches) > 1:
                raise ValueError("More than one district building refers to this footprint")
            target = matches[0] if matches else None
            if target is not None and (target.get("builderpro_version") != VERSION or not target.is_editable):
                raise ValueError("The district building is read-only or uses a different version")
            if is_shell(source):
                raise ValueError("A district requires footprint faces; this mesh is an authored shell")
            _, outline = read_outline(source, scale)
            key = (target.get("builderpro_lot_key", source.name_full) if target is not None else
                   source.get("builderpro_lot_key", source.name_full))
        except ValueError as error:
            raise ValueError(f"{source.name}: {error}") from error
        yield DistrictLot(source, target, key, outline)


class BuildStage:
    def __init__(self):
        self.meshes = set()
        self.trees = {}
        self.materials_before = set(bpy.data.materials)
        self.collections_before = set(bpy.data.collections)
        self.bank = None

    def prepare(self, context, source, target, settings, overrides=None, owner=None, cut_cache=None):
        try:
            data = build_mesh(context, source, settings, modules.collections(source, target, owner), self.trees,
                              drain_overrides=overrides, bank=self.bank, cut_cache=cut_cache)
        except ValueError as error:
            raise ValueError(f"{source.name}: {error}") from error
        self.meshes.add(data[1])
        return data

    def clean(self):
        for mesh in self.meshes:
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        self.meshes.clear()
        for tree in self.trees.values():
            if tree.users == 0:
                bpy.data.node_groups.remove(tree)
        self.trees.clear()
        kit_library.discard_unused(self.collections_before)
        for mat in set(bpy.data.materials) - self.materials_before:
            if mat.users == 0 and (mat.get("builderpro_role") or mat.get(kit_library.KIT_TAG)):
                bpy.data.materials.remove(mat)


class DistrictStage(BuildStage):
    def __init__(self):
        super().__init__()
        self.bank = kit_library.PrototypeBank()

    def build(self, context, lot, seed, era, weights, base=None, overrides=None, townscape="STANDARD",
              lot_edits=None, method_weights=None, district_overrides=None):
        if lot_edits is None:
            lot_edits = stored_lot_edits(lot.target)
        defaults = generation_defaults()
        settings, *identity = recipe(lot.outline, lot.key, seed, era,
                                      weights if any(weights) else (1, 1, 1),
                                      defaults, base.identity if base else None, townscape, lot_edits,
                                      method_weights, base.settings.get("construction_method", "AUTO") if base else None)
        if district_overrides:
            settings.update(district_overrides)
        if base:
            settings = defaults | base.settings | {key: settings[key] for key in ROOF_KEYS}
            if district_overrides:
                settings.update(district_overrides)
        return self.build_settings(context, lot, apply_lot_edits(settings, lot_edits), tuple(identity),
                                   overrides, lot_edits)

    def build_settings(self, context, lot, settings, identity, overrides=None, lot_edits=None):
        if overrides is None:
            overrides = dict(lot.target.get("builderpro_drain_overrides", {})) if lot.target else {}
        data = self.prepare(context, lot.source, lot.target, settings, overrides)
        return DistrictDraft(lot, settings, data, identity, overrides,
                             stored_lot_edits(lot.target) if lot_edits is None else lot_edits)

    def discard(self, draft):
        mesh = draft.data[1]
        if mesh.users == 0:
            self.meshes.discard(mesh)
            bpy.data.meshes.remove(mesh)


def stored_lot_edits(target):
    stored = target.get("builderpro_lot_edits", {}) if target is not None else {}
    return {key: value for key, value in stored.items() if key in LOT_EDIT_KEYS}


def district_base(lot):
    target = lot.target
    return DistrictDraft(lot, generation_defaults() | dict(target["builderpro_settings"]), (), (
        target["builderpro_building_kind"], target["builderpro_era"], target["builderpro_renovated"]),
        dict(target.get("builderpro_drain_overrides", {})), stored_lot_edits(target))


def apply_district_draft(collection, draft):
    lot = draft.lot
    kind, period, renovated = draft.identity
    building = apply_build(collection, lot.source, draft.settings, draft.data, lot.target)
    if lot.target is None:
        building.name = f"{lot.source.name} · {kind.title()}"
    building["builderpro_batch"] = True
    building["builderpro_lot_key"] = lot.key
    building["builderpro_building_kind"] = kind
    building["builderpro_era"] = period
    building["builderpro_renovated"] = renovated
    if draft.drain_overrides or "builderpro_drain_overrides" in building:
        building["builderpro_drain_overrides"] = draft.drain_overrides
    if draft.lot_edits or "builderpro_lot_edits" in building:
        building["builderpro_lot_edits"] = draft.lot_edits
    return building


PROFILE_OVERRIDES = {*EQUIPMENT_SETTINGS, 'style', 'soffit_mode', 'gutter_profile', 'ridge_vent', 'era_details'}


def keep_profile_overrides(operator, keys):
    overrides = PROFILE_OVERRIDES.intersection(keys)
    if overrides:
        overrides.update(filter(None, operator.preset_overrides.split(',')))
        operator.preset_overrides = ','.join(sorted(overrides))


def profile_fields(operator):
    return {key: getattr(operator, key) for key in PROFILE_OVERRIDES}


def capture_profile_edits(operator):
    previous = getattr(operator, '_profile_fields', None)
    if previous is not None:
        current = profile_fields(operator)
        keep_profile_overrides(operator, (key for key, value in current.items() if value != previous[key]))
        operator._profile_fields = current


def apply_profile_defaults(operator, saved, explicit=()):
    method, period = saved.get('construction_method', 'AUTO'), saved.get('era', 'HEISEI')
    base = generation_defaults()
    old_roof = saved.get('style')
    previous_roof = defaults_for(method, period).get('style', base['style'])
    previous = base | defaults_for(method, period, old_roof)
    if method == 'AUTO' and saved.get('era_details') == 'NONE':
        previous['era_details'] = 'NONE'
    explicit = set(explicit) | set(operator.preset_overrides.split(','))

    def customized(key):
        if key in explicit:
            return True
        if key not in saved:
            return False
        old, default = saved[key], previous[key] if key != 'style' else previous_roof
        return not isclose(old, default, rel_tol=1e-6, abs_tol=1e-7) if isinstance(default, float) else old != default

    roof = operator.style if customized('style') else None
    retained = []
    for key, value in defaults_for(operator.construction_method, operator.era, roof).items():
        if key == 'era':
            continue
        if customized(key):
            retained.append(key)
        else:
            setattr(operator, key, value)
    keep_profile_overrides(operator, retained)


def preview_profile_defaults(operator, _context):
    if getattr(operator, '_profile_dialog', False):
        capture_profile_edits(operator)
        method, period = operator._profile_identity
        saved = {key: getattr(operator, key) for key in operator.setting_names}
        saved.update(construction_method=method, era=period)
        apply_profile_defaults(operator, saved)
        operator._profile_identity = operator.construction_method, operator.era
        operator._profile_fields = profile_fields(operator)
