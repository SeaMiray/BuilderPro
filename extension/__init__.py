"""BuilderPro Blender operators."""

from dataclasses import dataclass
from math import radians

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

from . import facade_kits, kit_library, migration, modules, roof_kits, wall_layout
from .cutters import WallDepth, apply_cuts, read_cutter
from .district import LOT_EDIT_KEYS, ROOF_KEYS, TOWNSCAPES, apply_lot_edits, recipe
from .geometry import FACADE_DETAIL_SLOT, generate
from .shell import FACE_ROLE, generate_shell, is_shell


VERSION = 1
PALETTE = {
    "Wall": (0.54, 0.45, 0.35, 1),
    "Reveal": (0.42, 0.35, 0.29, 1),
    "Frame": (0.095, 0.078, 0.065, 1),
    "Glass": (0.27, 0.38, 0.42, 1),
    "Roof": (0.15, 0.16, 0.17, 1),
    "Foundation": (0.37, 0.36, 0.34, 1),
    "Floor": (0.31, 0.26, 0.21, 1),
    "Trim": (0.22, 0.20, 0.18, 1),
    "Support": (0.42, 0.37, 0.31, 1),
    "Partition": (0.65, 0.60, 0.51, 1),
    "Gutter": (0.17, 0.155, 0.14, 1),
    "Downspout": (0.22, 0.20, 0.17, 1),
    "Gutter Fitting": (0.16, 0.145, 0.13, 1),
    "Entry Door": (0.16, 0.105, 0.073, 1),
    "Canopy": (0.22, 0.29, 0.23, 1),
    "Roof Seam": (0.115, 0.134, 0.139, 1),
    "Valley Flashing": (0.13, 0.15, 0.152, 1),
    "Shutter Guide": (0.15, 0.085, 0.045, 1),
    "Metal Awning": (0.18, 0.20, 0.20, 1),
    "Lower Roof": (0.16, 0.17, 0.18, 1),
}

FINISHES = {
    "PLASTER": ((0.62, 0.52, 0.38, 1), (0.77, 0.68, 0.55, 1), 0.72),
    "TIMBER": ((0.24, 0.13, 0.077, 1), (0.44, 0.28, 0.17, 1), 0.58),
    "METAL": ((0.34, 0.37, 0.35, 1), (0.48, 0.52, 0.49, 1), 0.43),
    "TILE": ((0.44, 0.32, 0.25, 1), (0.62, 0.49, 0.39, 1), 0.62),
}


def wall_finish(mat, shader, finish):
    dark, light, roughness = FINISHES[finish]
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    uv = nodes.new('ShaderNodeTexCoord').outputs['UV']
    if finish == "TILE":
        pattern = nodes.new('ShaderNodeTexBrick')
        pattern.inputs['Scale'].default_value = 1
        pattern.inputs['Brick Width'].default_value = 0.22
        pattern.inputs['Row Height'].default_value = 0.065
        pattern.inputs['Mortar Size'].default_value = 0.003
        pattern.inputs['Color1'].default_value = dark
        pattern.inputs['Color2'].default_value = light
        pattern.inputs['Mortar'].default_value = (0.23, 0.21, 0.18, 1)
        color, relief = pattern.outputs["Color"], pattern.outputs["Fac"]
    else:
        if finish == "PLASTER":
            pattern = nodes.new('ShaderNodeTexNoise')
            pattern.inputs['Scale'].default_value = 56
        else:
            pattern = nodes.new('ShaderNodeTexWave')
            pattern.bands_direction = 'Y' if finish == "TIMBER" else 'X'
            pattern.inputs['Scale'].default_value = 2.8 if finish == "TIMBER" else 1.7
        relief = pattern.outputs['Fac']
        ramp = nodes.new('ShaderNodeValToRGB')
        ramp.color_ramp.elements[0].color = dark
        ramp.color_ramp.elements[1].color = light
        links.new(relief, ramp.inputs['Fac'])
        color = ramp.outputs['Color']
    links.new(uv, pattern.inputs["Vector"])
    links.new(color, shader.inputs["Base Color"])
    bump = nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value = 0.25
    bump.inputs['Distance'].default_value = 0.002
    bump.invert = finish == "TILE"
    links.new(relief, bump.inputs['Height'])
    links.new(bump.outputs['Normal'], shader.inputs['Normal'])
    shader.inputs['Roughness'].default_value = roughness
    mat.diffuse_color = light


def material(role, finish="DEFAULT"):
    finish = finish if role == "Wall" else "DEFAULT"
    name = f"BuilderPro · {role}" if finish == "DEFAULT" else f"BuilderPro · Wall · {finish.title()}"
    existing = bpy.data.materials.get(name)
    if existing and existing.get("builderpro_role") == role:
        return existing
    mat = bpy.data.materials.new(name)
    mat["builderpro_role"] = role
    mat.diffuse_color = PALETTE[role]
    mat.use_nodes = True
    shader = mat.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = PALETTE[role]
    if role == "Glass":
        shader.inputs["Transmission Weight"].default_value = 0.9
        shader.inputs["Roughness"].default_value = 0.15
    if role in ("Roof Seam", "Valley Flashing"):
        shader.inputs["Metallic"].default_value = 0.65
        shader.inputs["Roughness"].default_value = 0.45
    if finish in FINISHES:
        wall_finish(mat, shader, finish)
    return mat


def read_outline(source, meters_per_unit):
    if source.type != 'MESH' or source.mode != 'OBJECT' or len(source.data.polygons) != 1:
        raise ValueError("Select an object-mode mesh containing one footprint face")
    world = source.matrix_world
    coordinates = [world @ source.data.vertices[i].co for i in source.data.polygons[0].vertices]
    origin = world.translation.copy()
    origin.z = coordinates[0].z
    if any(abs(p.z - origin.z) * meters_per_unit > 0.001 for p in coordinates):
        raise ValueError("The footprint face must be horizontal within 1 mm")
    points = [((p.x - origin.x) * meters_per_unit,
               (p.y - origin.y) * meters_per_unit) for p in coordinates]
    return origin, points


def generate_from_footprint(source, scale, settings, collections, profiles, cutters, drain_overrides, depth):
    origin, outline = read_outline(source, scale)
    edge_slots = {}
    if collections:
        boundary = dict(zip(source.data.polygons[0].vertices, outline))
        slots = source.data.attributes.get(modules.EDGE_ROLE)
        if slots is not None and (slots.data_type != 'INT' or slots.domain != 'EDGE'):
            raise ValueError("The wall slot attribute must be an integer edge attribute")
        for edge in source.data.edges:
            slot = slots.data[edge.index].value if slots is not None else 1
            a, b = edge.vertices
            if slot <= modules.WINDOW_SLOTS and slot in collections and a in boundary and b in boundary:
                edge_slots[frozenset((boundary[a], boundary[b]))] = slot
    bounds = {}
    if settings["rain_gutters"] or settings["flat_roof_drains"]:
        for slot, collection in collections.items():
            if slot <= modules.WINDOW_SLOTS or slot == FACADE_DETAIL_SLOT:
                xs = [point.x * scale for point in modules.collection_points(collection)]
                if xs:
                    bounds[slot] = (min(xs), max(xs))
    return origin, generate(outline, **settings, modules=edge_slots, slots=collections.keys(),
                            profiles=profiles, cutter_slots=cutters, drain_overrides=drain_overrides,
                            module_bounds=bounds, depth=depth)


def build_mesh(context, source, settings, collections, tree_cache=None, drain_overrides=None):
    units = context.scene.unit_settings
    scale = units.scale_length if units.system != 'NONE' else 1.0
    depth = WallDepth(settings["window_setback"], settings["cut_wall_thickness"])
    authored = is_shell(source)
    layouts = {slot: wall_layout.source_layout(source, slot) for slot in collections
               if authored and slot <= modules.WINDOW_SLOTS}
    surface_slots = {slot for slot, layout in layouts.items() if layout.mounting == 'SURFACE'}
    primary = collections
    if authored:
        tags = source.data.attributes.get(FACE_ROLE)
        used = {tag.value for tag in tags.data} if tags and tags.data_type == 'INT' and tags.domain == 'FACE' else set()
        primary = {slot: collection for slot, collection in collections.items() if slot in used}
    cutter_objects = {slot: source.get(modules.cutter_key(slot)) for slot in primary if slot not in surface_slots}
    cutters = {slot: read_cutter(obj, scale, slot, depth) for slot, obj in cutter_objects.items() if obj}
    profiles = modules.read_profiles(source, primary, scale, settings["fit_windows"], cutters, surface_slots)
    if authored:
        origin = source.matrix_world.translation.copy()
        geometry = generate_shell(source, scale, collections, profiles, settings, cutters,
                                  context.evaluated_depsgraph_get(), depth, drain_overrides, layouts,
                                  modules.wall_accessory_profiles(source, collections, scale))
    else:
        shape_settings = {key: value for key, value in settings.items()
                          if key not in ("street_finish", "conform_wall_parts",
                                         "window_setback", "cut_wall_thickness")}
        origin, geometry = generate_from_footprint(source, scale, shape_settings, collections, profiles,
                                                  cutters, drain_overrides, depth)
    apply_cuts(context, geometry, cutters)
    mesh = bpy.data.meshes.new("BuilderPro Geometry")
    try:
        vertices = geometry.vertices + [point for point, _, _ in geometry.anchors]
        mesh.from_pydata([tuple(v / scale for v in point) for point in vertices], [], geometry.faces)
        if geometry.drain_report:
            mesh["builderpro_drain_report"] = geometry.drain_report
        if geometry.accessory_conflicts:
            mesh["builderpro_accessory_conflicts"] = geometry.accessory_conflicts
        mesh.update()
        roles = list(dict.fromkeys(geometry.roles))
        for role in roles:
            mesh.materials.append(material(role, settings["street_finish"]) if isinstance(role, str) else role)
        material_indices = {role: index for index, role in enumerate(roles)}
        mesh.polygons.foreach_set("material_index", [material_indices[r] for r in geometry.roles])
        authored_uv = source.data.uv_layers.active if authored else None
        uv = mesh.uv_layers.new(name=authored_uv.name if authored_uv else "UVMap")
        for polygon in mesh.polygons:
            if polygon.index in geometry.smooth:
                polygon.use_smooth = True
            original = geometry.uvs.get(polygon.index)
            if original is not None:
                for index, value in zip(polygon.loop_indices, original):
                    uv.uv[index].vector = value
                continue
            normal = polygon.normal
            axis = max(range(3), key=lambda i: abs(normal[i]))
            u, v = ((1, 2), (0, 2), (0, 1))[axis]
            for index in polygon.loop_indices:
                point = geometry.vertices[mesh.loops[index].vertex_index]
                uv.uv[index].vector = (point[u], point[v])
        tree = None
        if geometry.anchors:
            slot_values = [0] * len(geometry.vertices)
            rotations = [0.0] * (3 * len(geometry.vertices))
            scales = [1.0] * (3 * len(geometry.vertices))
            for index, (_, euler, slot) in enumerate(geometry.anchors):
                slot_values.append(slot)
                rotations.extend(euler)
                scales.extend(geometry.anchor_scales.get(index, (1.0, 1.0, 1.0)))
            mesh.attributes.new(modules.MODULE_SLOT, 'INT', 'POINT').data.foreach_set("value", slot_values)
            mesh.attributes.new(modules.MODULE_ROTATION, 'FLOAT_VECTOR', 'POINT').data.foreach_set(
                "vector", rotations)
            mesh.attributes.new(modules.MODULE_SCALE, 'FLOAT_VECTOR', 'POINT').data.foreach_set("vector", scales)
            used = {}
            for slot in sorted({slot for _, _, slot in geometry.anchors}):
                if slot in collections:
                    used[slot] = collections[slot]
                elif slot in facade_kits.PARTS:
                    used[slot] = facade_kits.collection_for(slot, scale)
                else:
                    used[slot] = roof_kits.collection_for(slot, settings["roof_cover"], scale)
            key = tuple(sorted(used.items()))
            tree = tree_cache.get(key) if tree_cache is not None else None
            if tree is None:
                tree = modules.build_tree(used)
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


class BUILDERPRO_OT_make_footprint(bpy.types.Operator):
    bl_idname = "builderpro.make_footprint"
    bl_label = "BuilderPro: Create Footprint"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scale = context.scene.unit_settings.scale_length if context.scene.unit_settings.system != 'NONE' else 1
        obj = create_footprint(context.collection, context.scene.cursor.location, 8, 6, scale)
        select(context, obj)
        return {'FINISHED'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.collection is not None


def select(context, obj):
    for selected in context.selected_objects:
        selected.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


def apply_build(collection, source, settings, prepared, target=None):
    origin, mesh, tree = prepared
    if target is not None:
        old = target.data
        target.data = mesh
        if old.users == 0:
            bpy.data.meshes.remove(old)
    else:
        target = bpy.data.objects.new("BuilderPro Building", mesh)
        collection.objects.link(target)
    target.location = origin
    target["builderpro_version"] = VERSION
    target["builderpro_source"] = source
    target["builderpro_settings"] = settings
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
    return target


def generation_defaults():
    props = bpy.ops.builderpro.generate.get_rna_type().properties
    return {key: props[key].default for key in BUILDERPRO_OT_generate.__annotations__}


def failed_outlets(mesh):
    return sum(outlet["status"] in {'BLOCKED', 'SHORT', 'FALLBACK', 'NO_WALL'} or outlet.get("long_span", False)
               for entry in mesh.get("builderpro_drain_report", {}).values()
               for outlet in entry.get("outlets", {'1': entry}).values())


def report_build_warnings(operator, mesh):
    warnings = []
    if count := failed_outlets(mesh):
        warnings.append(f"{count} drain positions need review")
    if count := mesh.get("builderpro_accessory_conflicts"):
        warnings.append(f"{count} wall accessories skipped to keep openings clear")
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

    def prepare(self, context, source, target, settings, overrides=None):
        try:
            data = build_mesh(context, source, settings, modules.collections(source, target), self.trees,
                              drain_overrides=overrides)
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
    def build(self, context, lot, seed, era, weights, base=None, overrides=None, townscape="STANDARD",
              lot_edits=None):
        if lot_edits is None:
            lot_edits = stored_lot_edits(lot.target)
        defaults = generation_defaults()
        settings, *identity = recipe(lot.outline, lot.key, seed, era,
                                      weights if any(weights) else (1, 1, 1),
                                      defaults, base.identity if base else None, townscape, lot_edits)
        if base:
            settings = defaults | base.settings | {key: settings[key] for key in ROOF_KEYS}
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


class BUILDERPRO_OT_generate(bpy.types.Operator):
    bl_idname = "builderpro.generate"
    bl_label = "BuilderPro: Generate or Update Building"
    bl_options = {'REGISTER', 'UNDO'}

    floors: IntProperty(name="Floors", default=2, min=1, max=80)
    height: FloatProperty(name="Floor height (m)", default=2.9, min=2.0, max=15.0)
    bay_width: FloatProperty(name="Bay spacing (m)", default=2.7, min=0.8, max=20.0)
    window_width: FloatProperty(name="Window width (m)", default=1.25, min=0.35, max=8.0)
    window_setback: FloatProperty(name="Window setback (m)", default=0.15, min=0, max=1.5)
    cut_wall_thickness: FloatProperty(name="Solid-cut wall thickness (m)", default=0.18,
                                      min=0.025, max=1.5)
    style: EnumProperty(name="Roof", items=[
        ('FLAT', "Flat", ""), ('GABLE', "Gable", ""), ('SHED', "Shed", ""), ('HIP', "Hip", ""),
    ])
    pitch: FloatProperty(name="Roof pitch", subtype='ANGLE', default=radians(30),
                         min=radians(5), max=radians(65))
    eave: FloatProperty(name="Eave (m)", default=0.35, min=0, max=2)
    lower_roof_depth: FloatProperty(name="Lower roof projection (m)", default=0, min=0, max=4,
                                    description="Set zero to hide the lower roof")
    lower_roof_side: IntProperty(name="Lower roof footprint side", default=1, min=1, max=512)
    lower_roof_pitch: FloatProperty(name="Lower roof pitch", subtype='ANGLE', default=radians(13),
                                    min=radians(3), max=radians(45))
    rain_gutters: BoolProperty(name="Eaves gutters and downpipes", default=False,
                              description="Install gutters on the low eaves of pitched roofs")
    gutter_fall: FloatProperty(name="Gutter fall (mm/m)", default=3, min=1, max=5,
                               description="Fall from the ends toward the outlet on a level eave")
    gutter_span: FloatProperty(name="Gutter per outlet (m)", default=12, min=0, max=60,
                               description="Target length per outlet. Zero uses one outlet per eave")
    drain_supports: BoolProperty(name="Gutter and pipe brackets", default=True,
                                 description="Place hangers along the fascia and wall brackets on vertical pipes")
    rafter_spacing: FloatProperty(name="Rafter spacing (m)", default=0, min=0, max=2, precision=3,
                                 description="Maximum spacing across the roof slope. Zero disables rafters")
    purlin_spacing: FloatProperty(name="Purlin spacing (m)", default=1.8, min=0, max=5,
                                 description="Maximum horizontal spacing of the supports below rafters. Zero disables purlins")
    roof_bearings: BoolProperty(name="Ridge beams and wall plates", default=True,
                                description="Place horizontal beams beneath rafter ends and above supporting walls")
    flat_roof_drains: BoolProperty(name="Flat roof outlet", default=False,
                                  description="Install a scupper and downpipe on a clear facade")
    foundation: FloatProperty(name="Foundation (m)", default=0.22, min=0, max=4)
    floor_slabs: BoolProperty(name="Floor slabs", default=True)
    parapet: FloatProperty(name="Flat roof parapet (m)", default=0.0, min=0, max=2)
    trim: FloatProperty(name="Floor band height (m)", default=0.0, min=0, max=0.4)
    corner_posts: FloatProperty(name="Corner post width (m)", default=0.0, min=0, max=0.6)
    tile_spacing: FloatProperty(name="Roof tile spacing (m)", default=0.34, min=0.08, max=3)
    tile_row_spacing: FloatProperty(name="Roof tile course spacing (m)", default=0.30, min=0.08, max=3)
    detail_spacing: FloatProperty(name="Roof and interior detail spacing (m)", default=3, min=0.5, max=30)
    seed: IntProperty(name="Detail seed", default=0, min=0)
    partition_spacing: FloatProperty(name="Interior partition spacing (m)", default=0, min=0, max=30,
                                     description="Zero disables partitions")
    fit_windows: BoolProperty(name="Fit window modules", default=False,
                              description="Scale window width and height to the opening while preserving depth")
    conform_wall_parts: BoolProperty(name="Conform modules to warped walls", default=True,
                                     description="Bend parts across tagged non-planar wall quads")
    frontage: EnumProperty(name="Street frontage", items=[
        ('NONE', "Standard", ""), ('HOUSE', "Town house", ""), ('SHOP', "Shop house", ""),
        ('APARTMENT', "Low-rise apartment", ""),
    ])
    street_finish: EnumProperty(name="Facade finish", items=[
        ('DEFAULT', "Standard", ""), ('PLASTER', "Plaster", ""), ('TIMBER', "Timber boards", ""),
        ('METAL', "Metal siding", ""), ('TILE', "Ceramic tile", ""),
    ])
    era_details: EnumProperty(name="Facade fittings", items=[
        ('NONE', "No fittings", ""), ('SHOWA', "Showa-inspired", ""), ('HEISEI', "Heisei-inspired", ""),
    ])
    street_style: EnumProperty(name="Frontage style", items=TOWNSCAPES)
    gable_end_first: BoolProperty(name="Gable end faces street", default=False)
    roof_cover: EnumProperty(name="Roof covering", items=[
        ('DEFAULT', "Plain roof", ""),
        ('KAWARA_IBUSHI', "Silver-grey Japanese tile", ""),
        ('KAWARA_GLAZE', "Glazed Japanese tile", ""),
        ('METAL', "Standing seam metal", ""),
    ])

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.object and context.object.type == 'MESH'

    def execute(self, context):
        target = context.object
        version = target.get("builderpro_version")
        if version is not None and version != VERSION:
            self.report({'ERROR'}, "This building requires a different BuilderPro version")
            return {'CANCELLED'}
        source = target.get("builderpro_source") if version == VERSION else target
        if not source or source.name not in context.scene.objects:
            self.report({'ERROR'}, "The building's source footprint is missing from this scene")
            return {'CANCELLED'}
        if version == VERSION:
            for key, value in target.get("builderpro_settings", {}).items():
                if key in self.__annotations__ and not self.properties.is_property_set(key, ghost=False):
                    setattr(self, key, value)
        settings = {key: getattr(self, key) for key in self.__annotations__}
        context.view_layer.update()
        try:
            prepared = build_mesh(context, source, settings, modules.collections(source, target),
                                  drain_overrides=target.get("builderpro_drain_overrides"))
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        select(context, apply_build(context.collection, source, settings, prepared,
                                    target if version == VERSION else None))
        report_build_warnings(self, prepared[1])
        return {'FINISHED'}


class BUILDERPRO_OT_generate_district(bpy.types.Operator):
    bl_idname = "builderpro.generate_district"
    bl_label = "BuilderPro: Generate District"
    bl_options = {'REGISTER', 'UNDO'}

    seed: IntProperty(name="District seed", default=0, min=0)
    townscape: EnumProperty(name="Townscape", items=TOWNSCAPES)
    era: EnumProperty(name="Era", items=[
        ('MIXED', "Showa and Heisei", ""), ('SHOWA', "Showa-era inspired", ""),
        ('HEISEI', "Heisei-era inspired", ""),
    ])
    houses: IntProperty(name="House weight", default=6, min=0, max=100)
    shops: IntProperty(name="Shop house weight", default=2, min=0, max=100)
    apartments: IntProperty(name="Apartment weight", default=2, min=0, max=100)
    roofs_only: BoolProperty(name="Regenerate roofs only", default=False,
                             description="Change roof settings on existing district buildings")

    @classmethod
    def poll(cls, context):
        return (context.mode == 'OBJECT' and context.collection is not None and context.collection.is_editable
                and any(obj.type == 'MESH' for obj in context.selected_objects))

    def execute(self, context):
        weights = (self.houses, self.shops, self.apartments)
        if not any(weights) and not self.roofs_only:
            self.report({'ERROR'}, "Set a positive weight for at least one building type")
            return {'CANCELLED'}
        stage = DistrictStage()
        prepared = []
        locked = 0
        skipped = 0
        try:
            for lot in district_lots(context):
                if self.roofs_only and lot.target is None:
                    skipped += 1
                    continue
                if lot.target is not None and lot.target.get("builderpro_batch_locked"):
                    locked += 1
                    continue
                base = district_base(lot) if self.roofs_only else None
                prepared.append(stage.build(context, lot, self.seed, self.era, weights, base,
                                            townscape=self.townscape))
        except ValueError as error:
            stage.clean()
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        except Exception:
            stage.clean()
            raise
        try:
            for draft in prepared:
                apply_district_draft(context.collection, draft)
        finally:
            stage.clean()
        self.report({'INFO'}, f"Generated {len(prepared)} buildings; kept {locked} locked")
        if skipped:
            self.report({'INFO'}, f"{skipped} footprints have no existing district building to update")
        unresolved = sum(failed_outlets(draft.data[1]) for draft in prepared)
        if unresolved:
            self.report({'WARNING'}, f"{unresolved} drain positions need review")
        return {'FINISHED'}


class BUILDERPRO_OT_lock_district_lots(bpy.types.Operator):
    bl_idname = "builderpro.lock_district_lots"
    bl_label = "BuilderPro: Lock District Buildings"
    bl_options = {'REGISTER', 'UNDO'}

    locked: BoolProperty(name="Lock from regeneration", default=True)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and any(obj.get("builderpro_batch") for obj in context.selected_objects)

    def execute(self, context):
        for obj in context.selected_objects:
            if obj.get("builderpro_batch") and obj.is_editable:
                obj["builderpro_batch_locked"] = self.locked
        return {'FINISHED'}


class BUILDERPRO_OT_move_drain(bpy.types.Operator):
    bl_idname = "builderpro.move_drain"
    bl_label = "BuilderPro: Set Downpipe Position"
    bl_options = {'REGISTER', 'UNDO'}

    side: IntProperty(name="Footprint side", min=1, max=2_000_000, soft_max=512, default=1)
    position: FloatProperty(name="Position along side", subtype='FACTOR', min=0, max=1, default=0.5)
    automatic: BoolProperty(name="Automatic position", default=False)
    lower_roof: BoolProperty(name="Adjust the lower roof gutter", default=False)

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (context.mode == 'OBJECT' and obj and obj.is_editable and obj.type == 'MESH'
                and obj.get("builderpro_version") == VERSION and obj.get("builderpro_source"))

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        source = context.object.get("builderpro_source") if context.object else None
        self.layout.prop(self, "side", text="Roof edge index + 1" if source and is_shell(source) else "Footprint side")
        if source and not is_shell(source):
            self.layout.prop(self, "lower_roof")
        self.layout.prop(self, "automatic")
        if not self.automatic:
            self.layout.prop(self, "position", slider=True)

    def execute(self, context):
        target = context.object
        source = target["builderpro_source"]
        if source.name not in context.scene.objects:
            self.report({'ERROR'}, "The building's source footprint is missing from this scene")
            return {'CANCELLED'}
        side = f"E{self.side}" if is_shell(source) else f"A{self.side}" if self.lower_roof else str(self.side)
        settings = generation_defaults() | dict(target["builderpro_settings"])
        current = target.get("builderpro_drain_overrides", {})
        overrides = dict(current)
        if self.automatic:
            overrides.pop(side, None)
        else:
            if not is_shell(source) and not self.lower_roof and settings["style"] == 'FLAT':
                overrides = {key: value for key, value in overrides.items() if key.startswith("A")}
            overrides[side] = self.position
        context.view_layer.update()
        try:
            prepared = build_mesh(context, source, settings, modules.collections(source, target),
                                  drain_overrides=overrides)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        report = prepared[1].get("builderpro_drain_report", {}).get(side, {})
        if not self.automatic and report.get("status") != 'MANUAL':
            bpy.data.meshes.remove(prepared[1])
            if prepared[2] is not None:
                bpy.data.node_groups.remove(prepared[2])
            message = ("This roof cannot drain through the chosen side" if not report else
                       "The requested position conflicts with a balcony, window, canopy or wall end")
            self.report({'ERROR'}, message)
            return {'CANCELLED'}
        apply_build(context.collection, source, settings, prepared, target)
        target["builderpro_drain_overrides"] = overrides
        return {'FINISHED'}


class BUILDERPRO_OT_bake(bpy.types.Operator):
    bl_idname = "builderpro.bake"
    bl_label = "BuilderPro: Create Editable Mesh Copy"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (context.mode == 'OBJECT' and obj and obj.type == 'MESH'
                and obj.get("builderpro_version") == VERSION)

    def execute(self, context):
        source = context.object
        depsgraph = context.evaluated_depsgraph_get()
        modifier = modules.placement_modifier(source)
        realize = (getattr(modifier.properties.inputs, modifier.node_group["builderpro_realize_input"])
                   if modifier is not None else None)
        previous = realize.value if realize is not None else False
        try:
            if realize is not None and not previous:
                realize.value = True
                source.update_tag()
                depsgraph.update()
            mesh = bpy.data.meshes.new_from_object(source.evaluated_get(depsgraph),
                                                   preserve_all_data_layers=True, depsgraph=depsgraph)
        finally:
            if realize is not None and not previous:
                realize.value = previous
                source.update_tag()
        obj = bpy.data.objects.new(f"{source.name} · Mesh", mesh)
        context.collection.objects.link(obj)
        obj.matrix_world = source.matrix_world.copy()
        select(context, obj)
        return {'FINISHED'}


CLASSES = (BUILDERPRO_OT_make_footprint, modules.BUILDERPRO_OT_bind_module, migration.BUILDERPRO_OT_migrate_auto_building,
           wall_layout.BUILDERPRO_OT_wall_layout,
           modules.BUILDERPRO_OT_tag_wall, modules.BUILDERPRO_OT_tag_roof, BUILDERPRO_OT_generate,
           BUILDERPRO_OT_generate_district,
           BUILDERPRO_OT_lock_district_lots, BUILDERPRO_OT_move_drain, BUILDERPRO_OT_bake)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    from . import ui

    ui.register()


def unregister():
    from . import ui

    ui.unregister()
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
