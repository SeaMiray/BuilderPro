"""Module collections and their Geometry Nodes instancing modifier."""

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from mathutils import Vector

from .decks import DECK_SLOTS
from .construction_facades import EQUIPMENT as METHOD_EQUIPMENT, PARTS as METHOD_PARTS
from .equipment_kits import KITS, LIGHTING_KITS
from .drainage import (EAVE_ELBOW_SLOT, GUTTER_COLLECTOR_SLOT, GUTTER_HANGER_SLOT, GUTTER_STOP_SLOT,
                       OFFSET_PIPE_SLOT, PIPE_BRACKET_SLOT, STRAIGHT_PIPE_SLOT)
from .edge_modules import EDGE_SLOTS, NATIVE_TRIMS, TRIM_SLOTS
from .entrances import PORCH_LANDING_SLOT, PORCH_TREAD_SLOT
from .facade_bands import BAND_SLOT, FLASHING_SLOT
from .facade_kits import (HIP_TIMBER_SLOT, OUTDOOR_SOCKET, PURLIN_SLOT, RIDGE_BEAM_SLOT, VALLEY_TIMBER_SLOT, VENT_KITS,
                          WALL_PLATE_SLOT, collection_for)
from .foundations import FOUNDATION_EDGE
from .geometry import (FOUNDATION_FLASHING_SLOT, INTERIOR_DOOR_SLOT, INTERIOR_SLOT, RAFTER_SLOT, SUPPORT_BASE_SLOT,
                       SUPPORT_POST_SLOT, footprint)
from .interiors import FLOOR_GUIDE, FLOOR_ROLE
from .kit_library import NAMED_ACCESSORY
from .partitions import PARTITION_GUIDE, PASSAGE, SOLID
from .roof_kits import EAVES, MODULAR_SLOTS, RIDGE
from .shell import ACCESSORY_ROLE, DRESSING_ROLE, DRESSING_SLOTS, FACE_ROLE, ROOF_ROLE, accessory_layers, is_shell
from .soffit import SOFFIT_VENT_SLOT
from .supports import POST, ROW, SUPPORT_EDGE, SUPPORT_YAW
from .wall_roles import (WALL_AXES, WALL_ORIGINS, WALL_ROLES, WALL_SLOTS, default_wall_origin, face_assignments,
                         material_index, material_role, wall_axes_key, wall_base_key, wall_center_key, wall_origin_key,
                         wall_origin_options)
from .warping import collection_bounds_points


EDGE_ROLE = "builderpro_wall_slot"
MODULE_SLOT = "builderpro_module_slot"
MODULE_ROTATION = "builderpro_module_rotation"
MODULE_SCALE = "builderpro_module_scale"
MODULE_OFFSET = "builderpro_module_visual_offset"
FITTED_SLOT = "builderpro_fitted_slot"
FITTED_SCALE = "builderpro_fitted_scale"
BANK_INDEX = "builderpro_prototype_index"
LOD_DETAIL = "builderpro_lod_detail"
LOD_INPUT = "builderpro_viewport_lod_input"
MODULE_VARIANT = "builderpro_module_variant"
TREE_KEY = "builderpro_placement_tree"
WINDOW_SLOTS = 8
NAMED_CHANNELS = "builderpro_named_channels"
EQUIPMENT_ITEMS = tuple((key, title, key) for key, (title, _) in KITS.items()) + tuple(
    (key,METHOD_PARTS[key][0],key) for key in METHOD_EQUIPMENT)
BINDABLE_SLOTS = (*range(1, INTERIOR_SLOT + 1), EAVES, RIDGE, *range(17, 27),
                  RAFTER_SLOT, GUTTER_STOP_SLOT, GUTTER_COLLECTOR_SLOT,
                  PURLIN_SLOT, RIDGE_BEAM_SLOT, WALL_PLATE_SLOT, GUTTER_HANGER_SLOT, PIPE_BRACKET_SLOT, *VENT_KITS,
                  SOFFIT_VENT_SLOT, BAND_SLOT, FLASHING_SLOT, PORCH_LANDING_SLOT, PORCH_TREAD_SLOT, *DECK_SLOTS,
                  *EDGE_SLOTS[2:], DRESSING_SLOTS[1], SUPPORT_POST_SLOT, SUPPORT_BASE_SLOT, FOUNDATION_FLASHING_SLOT,
                  INTERIOR_DOOR_SLOT, *WALL_SLOTS[-2:], STRAIGHT_PIPE_SLOT, OFFSET_PIPE_SLOT, EAVE_ELBOW_SLOT,
                  HIP_TIMBER_SLOT, VALLEY_TIMBER_SLOT)
VENT_PRESETS = tuple(zip(('WALL_HOOD', 'GABLE_LOUVER', 'FOUNDATION_GRILLE'), VENT_KITS))


def collections(source, target, owner=None):
    owner = source if owner is None else owner
    result = {}
    for slot in (*BINDABLE_SLOTS, *MODULAR_SLOTS, *KITS, *LIGHTING_KITS, *METHOD_EQUIPMENT):
        collection = source.get(collection_key(slot))
        if collection is None:
            continue
        if not isinstance(collection, bpy.types.Collection):
            raise ValueError(f"Module slot {slot} must point to a collection")
        pending = [collection]
        visited = set()
        while pending:
            current = pending.pop()
            if current in visited:
                continue
            visited.add(current)
            for obj in current.all_objects:
                if obj == owner or obj == target or obj.get("builderpro_source") == owner:
                    raise ValueError(f"Module slot {slot} includes the footprint or a building made from it")
                if obj.instance_collection:
                    pending.append(obj.instance_collection)
        if collection.all_objects:
            result[slot] = collection
    return result


def fit_sliding_prototype(node, link, prototype, sizing, y):
    width, height, stile, scale = sizing
    realize = node('GeometryNodeRealizeInstances', -510, y-64)
    link(prototype, realize.inputs["Geometry"])
    offset = node('ShaderNodeCombineXYZ', -280, y-210)
    position = node('GeometryNodeInputPosition', -1040, y-150)
    axes = node('ShaderNodeSeparateXYZ', -890, y-150)
    link(position.outputs["Position"], axes.inputs[0])
    for i,(axis,length,inner) in enumerate((('X',width,.012+stile*.58),('Z',height,0))):
        center = y-180-i*180
        value = axes.outputs[axis]
        magnitude = node('ShaderNodeMath', -710, center)
        magnitude.operation = 'ABSOLUTE'
        link(value, magnitude.inputs[0])
        sign = node('ShaderNodeMath', -710, center-65)
        sign.operation = 'SIGN'
        link(value, sign.inputs[0])
        distance = node('ShaderNodeMapRange', -550, center)
        distance.clamp = True
        distance.inputs["From Min"].default_value = inner/scale
        distance.inputs["From Max"].default_value = (.5-1.58*stile)/scale
        distance.inputs["To Max"].default_value = (length-1)/2/scale
        link(magnitude.outputs[0], distance.inputs["Value"])
        shift = node('ShaderNodeMath', -385, center)
        shift.operation = 'MULTIPLY'
        link(distance.outputs[0], shift.inputs[0])
        link(sign.outputs[0], shift.inputs[1])
        link(shift.outputs[0], offset.inputs[axis])
    deform = node('GeometryNodeSetPosition', -220, y-70)
    link(realize.outputs["Geometry"], deform.inputs["Geometry"])
    link(offset.outputs[0], deform.inputs["Offset"])
    return deform.outputs["Geometry"]


def hide_cutter_faces(node, link, prototype, material, y):
    unwrap = node('GeometryNodeRealizeInstances', -100, y - 185)
    selector = node('GeometryNodeMaterialSelection', -330, y - 185)
    selector.inputs["Material"].default_value = material
    visible = node('GeometryNodeSeparateGeometry', 110, y - 185)
    visible.domain = 'FACE'
    link(prototype, unwrap.inputs["Geometry"])
    link(unwrap.outputs[0], visible.inputs["Geometry"])
    link(selector.outputs["Selection"], visible.inputs["Selection"])
    return visible.outputs["Inverted"]


def filtered_wall_alternatives(node, link, prototype, material, count, y):
    # Realizing the entire collection here would collapse its candidate indices.
    group = node('GeometryNodeGeometryToInstance', 350, y)
    index = node('GeometryNodeInputIndex', -780, y)
    for candidate in reversed(range(count)):
        row = y - 260*candidate
        match = node('ShaderNodeMath', -605, row)
        match.operation = 'COMPARE'
        match.inputs[1].default_value = candidate
        match.inputs[2].default_value = .1
        link(index.outputs["Index"], match.inputs[0])
        one = node('GeometryNodeSeparateGeometry', -445, row)
        one.domain = 'INSTANCE'
        link(prototype, one.inputs["Geometry"])
        link(match.outputs[0], one.inputs["Selection"])
        visible = hide_cutter_faces(node, link, one.outputs["Selection"], material, row)
        link(visible, group.inputs["Geometry"])
    return group.outputs["Instances"]


def build_tree(used, variant_slots=(), cutter_materials=None, transforms=None, fitted=False,
               sash_sizes=None, bank=None, wall_alternative_counts=None, visual_offsets=False):
    cutter_materials = cutter_materials or {}
    sash_sizes = sash_sizes or {}
    transforms = transforms or {}
    wall_alternative_counts = wall_alternative_counts or {}
    tree = bpy.data.node_groups.new("BuilderPro · Module Placement", 'GeometryNodeTree')
    try:
        tree.interface.new_socket(name="Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.interface.new_socket(name="Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
        realize = tree.interface.new_socket(name="Realize for mesh copy", in_out='INPUT',
                                            socket_type='NodeSocketBool')
        realize.default_value = False
        tree["builderpro_realize_input"] = realize.identifier

        def node(kind, x, y):
            item = tree.nodes.new(kind)
            item.location = (x, y)
            return item

        link = tree.links.new
        source = node('NodeGroupInput', -800, 150)
        output = node('NodeGroupOutput', 850, 150)
        slot_field = node('GeometryNodeInputNamedAttribute', -800, -40)
        slot_field.data_type = 'INT'
        slot_field.inputs["Name"].default_value = FITTED_SLOT if fitted else MODULE_SLOT
        surface = node('GeometryNodeSeparateGeometry', -310, 170)
        surface.domain = 'POINT'
        link(source.outputs["Geometry"], surface.inputs["Geometry"])
        mask = slot_field.outputs["Attribute"]
        if bank is not None or any(slot < 0 for slot in used):
            magnitude = node('ShaderNodeMath', -560, 100)
            magnitude.operation = 'ABSOLUTE'
            link(mask, magnitude.inputs[0])
            mask = magnitude.outputs[0]
        link(mask, surface.inputs["Selection"])

        rotation = node('GeometryNodeInputNamedAttribute', -800, -230)
        rotation.data_type = 'FLOAT_VECTOR'
        rotation.inputs["Name"].default_value = MODULE_ROTATION
        euler = node('FunctionNodeEulerToRotation', -590, -230)
        link(rotation.outputs["Attribute"], euler.inputs["Euler"])
        scale = node('GeometryNodeInputNamedAttribute', -800, -410)
        scale.data_type = 'FLOAT_VECTOR'
        scale.inputs["Name"].default_value = FITTED_SCALE if fitted else MODULE_SCALE
        if variant_slots:
            variant = node('GeometryNodeInputNamedAttribute', -800, -590)
            variant.data_type = 'INT'
            variant.inputs["Name"].default_value = MODULE_VARIANT
        join = node('GeometryNodeJoinGeometry', 260, 150)
        link(surface.outputs["Inverted"], join.inputs["Geometry"])
        points = surface.outputs["Selection"]
        if visual_offsets:
            offset = node('GeometryNodeInputNamedAttribute', -540, 250)
            offset.data_type = 'FLOAT_VECTOR'
            offset.inputs["Name"].default_value = MODULE_OFFSET
            position = node('GeometryNodeSetPosition', -260, 250)
            link(points, position.inputs["Geometry"])
            link(offset.outputs["Attribute"], position.inputs["Offset"])
            points = position.outputs["Geometry"]
        if bank is not None:
            low_detail = tree.interface.new_socket(name="Simplify district preview", in_out='INPUT',
                                                   socket_type='NodeSocketBool')
            tree[LOD_INPUT] = low_detail.identifier
            index = node('GeometryNodeInputNamedAttribute', -560, 0)
            index.data_type = 'INT'
            index.inputs["Name"].default_value = BANK_INDEX
            pick = node('ShaderNodeMath', -385, 0)
            pick.operation = 'SUBTRACT'
            pick.inputs[1].default_value = 1
            link(index.outputs["Attribute"], pick.inputs[0])
            kit = node('GeometryNodeCollectionInfo', -330, 370)
            kit.inputs["Collection"].default_value = bank
            kit.inputs["Separate Children"].default_value = True
            kit.inputs["Reset Children"].default_value = True
            place = node('GeometryNodeInstanceOnPoints', -70, 370)
            place.inputs["Pick Instance"].default_value = True
            link(points, place.inputs["Points"])
            detail = node('GeometryNodeInputNamedAttribute', -600, 620)
            detail.data_type = 'BOOLEAN'
            detail.inputs["Name"].default_value = LOD_DETAIL
            omit = node('FunctionNodeBooleanMath', -420, 620)
            omit.operation = 'NAND'
            link(detail.outputs["Attribute"], omit.inputs[0])
            link(source.outputs[low_detail.name], omit.inputs[1])
            keep = node('FunctionNodeBooleanMath', -245, 620)
            keep.operation = 'AND'
            link(omit.outputs[0], keep.inputs[0])
            link(index.outputs["Attribute"], keep.inputs[1])
            link(keep.outputs[0], place.inputs["Selection"])
            link(pick.outputs[0], place.inputs["Instance Index"])
            link(kit.outputs[0], place.inputs["Instance"])
            link(euler.outputs[0], place.inputs["Rotation"])
            link(scale.outputs["Attribute"], place.inputs["Scale"])
            link(place.outputs[0], join.inputs[0])
        for row, (slot, collection) in enumerate(sorted(used.items())):
            y = -430 - row * 370
            equals = node('ShaderNodeMath', -560, y)
            equals.operation = 'COMPARE'
            equals.inputs[1].default_value = slot
            equals.inputs[2].default_value = 0.1
            link(slot_field.outputs["Attribute"], equals.inputs[0])
            kit = node('GeometryNodeCollectionInfo', -330, y)
            kit.inputs["Collection"].default_value = collection
            instances = node('GeometryNodeInstanceOnPoints', -70, y)
            if slot in variant_slots:
                kit.inputs["Separate Children"].default_value = True
                kit.inputs["Reset Children"].default_value = True
                instances.inputs["Pick Instance"].default_value = True
                link(variant.outputs["Attribute"], instances.inputs["Instance Index"])
            link(points, instances.inputs["Points"])
            link(equals.outputs[0], instances.inputs["Selection"])
            prototype = kit.outputs[0]
            if slot in sash_sizes:
                prototype = fit_sliding_prototype(node, link, prototype, sash_sizes[slot], y)
            if slot in transforms:
                orient = node('GeometryNodeTransform', -205, y - 70)
                orient.inputs["Rotation"].default_value = transforms[slot].to_euler()
                orient.inputs["Translation"].default_value = transforms[slot].translation
                link(prototype, orient.inputs["Geometry"])
                prototype = orient.outputs["Geometry"]
            if slot in cutter_materials:
                if slot in wall_alternative_counts:
                    prototype = filtered_wall_alternatives(node, link, prototype, cutter_materials[slot],
                                                           wall_alternative_counts[slot], y)
                else:
                    prototype = hide_cutter_faces(node, link, prototype, cutter_materials[slot], y)
            link(prototype, instances.inputs["Instance"])
            link(euler.outputs[0], instances.inputs["Rotation"])
            link(scale.outputs["Attribute"], instances.inputs["Scale"])
            link(instances.outputs[0], join.inputs[0])

        realized = node('GeometryNodeRealizeInstances', 460, -70)
        link(join.outputs[0], realized.inputs["Geometry"])
        switch = node('GeometryNodeSwitch', 660, 150)
        switch.input_type = 'GEOMETRY'
        link(source.outputs[realize.name], switch.inputs["Switch"])
        link(join.outputs[0], switch.inputs["False"])
        link(realized.outputs[0], switch.inputs["True"])
        link(switch.outputs[0], output.inputs["Geometry"])
    except Exception:
        bpy.data.node_groups.remove(tree)
        raise
    return tree


def set_viewport_lod(modifier, enabled):
    if modifier is not None and (key := modifier.node_group.get(LOD_INPUT)):
        value = getattr(modifier.properties.inputs, key)
        if value.value != enabled:
            value.value = enabled
            modifier.id_data.update_tag()


def placement_modifier(obj):
    tree = obj.get(TREE_KEY)
    if tree is not None:
        return next((m for m in obj.modifiers if m.type == 'NODES' and m.node_group == tree), None)
    return None


def collection_key(slot):
    if isinstance(slot, str):
        return f"builderpro_collection_{slot}"
    if slot in WALL_SLOTS:
        return f"builderpro_window_{slot}"
    if slot <= 10:
        return f"builderpro_edge_{slot}"
    return f"builderpro_module_{slot}"


def profile_key(slot):
    return f"builderpro_profile_{slot}"


def cutter_key(slot):
    return f"builderpro_cutter_{slot}"


def cutter_material_key(slot):
    return f"builderpro_cutter_material_{slot}"


def visible_points(parts, marker):
    for vertices, triangles, _ in parts:
        indices = {index for face, _, material, _ in triangles if marker is None or material != marker for index in face}
        yield from (vertices[i] for i in indices)


def bounds_profile(points, scale):
    xs, zs = zip(*[(point.x * scale, point.z * scale) for point in points])
    left, right, low, high = min(xs), max(xs), min(zs), max(zs)
    if right - left < 0.001 or high - low < 0.001:
        raise ValueError("Window parts must have width and height in their local XZ plane")
    return [(left, low), (right, low), (right, high), (left, high)]


def collection_points(collection):
    return [obj.matrix_world @ Vector(corner) - collection.instance_offset
            for obj in collection.all_objects if obj.type == 'MESH' for corner in obj.bound_box]


def named_channels(anchors):
    keys = sorted({key for _, _, key in anchors if isinstance(key, str)})
    return {key: -i for i, key in enumerate(keys, 1)}


def shell_equipment_keys(source):
    layer = source.data.attributes.get(NAMED_ACCESSORY)
    if layer is None:
        return ()
    if layer.domain != 'FACE' or layer.data_type != 'STRING':
        raise ValueError('Named equipment must be a string face attribute')
    keys = [item.value.decode('ascii', errors='replace') for item in layer.data]
    if any(key and key not in KITS and key not in METHOD_EQUIPMENT for key in keys):
        raise ValueError('Unknown named equipment on a shell wall')
    return keys


def wall_accessory_profiles(source, slots, scale, depsgraph, visible_bounds=None, assignments=None, transforms=None):
    attrs = source.data.attributes
    tagged = attrs.get(ACCESSORY_ROLE)
    dressings = attrs.get(DRESSING_ROLE)
    tagged, dressings = (tag if tag is not None and tag.domain == 'FACE' and tag.data_type == 'INT' else None
                         for tag in (tagged, dressings))
    named = shell_equipment_keys(source)
    if tagged is None and dressings is None and not named:
        return {}
    assignments = assignments if assignments is not None else face_assignments(source)
    transforms = transforms or {}
    accessory_slots, primary_slots = set(), set()
    for i, assignment in enumerate(assignments):
        available = [slot for slot in accessory_layers(tagged, dressings, i) if slot in slots]
        if named and named[i]:
            available.append(named[i])
        if available:
            accessory_slots.update(available)
            if (slot := assignment.slot) in slots and slot in WALL_SLOTS:
                primary_slots.add(slot)
    result, measured = {}, {}
    for slot in sorted(accessory_slots | primary_slots, key=str):
        if visible_bounds is not None and slot in visible_bounds:
            result[slot] = bounds_profile(visible_bounds[slot], 1.0)
            continue
        collection = slots[slot]
        transform = transforms.get(slot)
        key = collection, tuple(map(tuple, transform)) if transform is not None else None
        if key not in measured:
            points = list(collection_bounds_points(collection, depsgraph, transform, exact=slot in WALL_SLOTS))
            measured[key] = bounds_profile(points, scale) if points else None
        profile = measured[key]
        if profile is not None:
            result[slot] = profile
        elif slot in accessory_slots:
            raise ValueError(f"Wall accessory slot {slot} requires measurable mesh geometry")
    return result


def read_profiles(source, slots, scale, fit_slots, cutters, surface_slots=(), visible_bounds=None, depsgraph=None,
                  transforms=None, helper_transforms=None):
    result = {}
    transforms = transforms or {}
    helper_transforms = helper_transforms or {}
    for slot, collection in slots.items():
        if slot not in WALL_SLOTS:
            continue
        transform = transforms.get(slot)
        points = visible_bounds.get(slot) if visible_bounds is not None else None
        if slot in surface_slots:
            factor = 1.0 if points is not None else scale
            if points is None:
                points = list(collection_bounds_points(collection, depsgraph, transform, exact=True))
            if not points:
                raise ValueError(f"Surface mounting requires measurable geometry in wall slot {slot}")
            result[slot] = bounds_profile(points, factor)
            continue
        if slot in cutters:
            result[slot] = bounds_profile(cutters[slot].vertices, 1.0)
            continue
        profile = source.get(profile_key(slot))
        if profile is None:
            if points:
                result[slot] = bounds_profile(points, 1.0)
            elif slot in fit_slots:
                measured = list(collection_bounds_points(collection, depsgraph, transform, exact=True))
                if not measured:
                    raise ValueError(f"Fit requires a profile or measurable mesh geometry in window slot {slot}")
                result[slot] = bounds_profile(measured, scale)
            continue
        if not isinstance(profile, bpy.types.Object) or profile.type != 'MESH' or len(profile.data.polygons) != 1:
            raise ValueError(f"Opening profile {slot} must be a mesh with one face")
        points = [profile.data.vertices[index].co for index in profile.data.polygons[0].vertices]
        if slot in helper_transforms:
            points = [helper_transforms[slot] @ point for point in points]
        if any(abs(point.y) * scale > 0.001 for point in points):
            plane = "XY" if source.get(wall_axes_key(slot)) == 'AUTO_BUILDING' else "XZ"
            raise ValueError(f"Opening profile {slot} must lie on the local {plane} plane")
        result[slot] = footprint([(point.x * scale, point.z * scale) for point in points],
                                 f"Opening profile {slot}", 0.001, 0.001)
    return result


def load_module_binding(operator, context):
    if not getattr(operator, '_binding_open', False):
        return
    from .assembly_preview import draft_property
    from .wall_layout import source_object

    source = source_object(context)
    if source is None:
        return
    slot = operator.slot
    for field, key in (("collection_name", collection_key(slot)), ("profile_name", profile_key(slot)),
                       ("cutter_name", cutter_key(slot)), ("cutter_material_name", cutter_material_key(slot))):
        binding = draft_property(source, key)
        setattr(operator, field, binding.name if isinstance(binding, bpy.types.ID) else "")
    if slot not in WALL_SLOTS:
        return
    operator.axes = draft_property(source, wall_axes_key(slot), 'BUILDERPRO')
    default_origin = default_wall_origin(operator.axes) if draft_property(source, collection_key(slot)) else 'MODULE'
    operator.origin = draft_property(source, wall_origin_key(slot), default_origin)
    operator.center_origin = draft_property(source, wall_center_key(slot), False)


def opening_binding_changes(operator, source, slot, collection):
    from .assembly_preview import draft_property

    changes = {}
    for field, key in (("profile_name", profile_key(slot)), ("cutter_name", cutter_key(slot))):
        if not operator.properties.is_property_set(field, ghost=False):
            continue
        name = getattr(operator, field).strip()
        helper = bpy.data.objects.get(name) if name else None
        if name and (slot not in WALL_SLOTS or helper is None or helper.type != 'MESH'
                     or helper == source or (collection is not None and helper in tuple(collection.all_objects))):
            raise ValueError("Use a separate mesh outside the visible window collection")
        changes[key] = helper
    if operator.properties.is_property_set("cutter_material_name", ghost=False):
        name = operator.cutter_material_name.strip()
        marker = bpy.data.materials.get(name) if name else None
        if name and (slot not in WALL_SLOTS or marker is None):
            raise ValueError("Choose an existing cutter material for a wall slot")
        changes[cutter_material_key(slot)] = marker
    if sum(changes.get(key, draft_property(source, key)) is not None
           for key in (profile_key(slot), cutter_key(slot), cutter_material_key(slot))) > 1:
        raise ValueError("Choose one opening profile, solid cutter or embedded cutter material")
    return changes


def write_bindings(source, changes):
    from .assembly_preview import active_for, write_properties

    if (preview := active_for(source)) is not None:
        preview.configure(changes)
    else:
        write_properties(source, changes)


class BUILDERPRO_OT_bind_module(bpy.types.Operator):
    bl_idname = "builderpro.bind_module"
    bl_label = "BuilderPro: Bind Module Collection"
    bl_options = {'REGISTER', 'UNDO'}

    slot: IntProperty(name="Module slot", default=1, min=1, max=max(BINDABLE_SLOTS), update=load_module_binding,
                      description=("1–8 windows, 9 horizontal edge, 10 vertical corner, 11 roof tiles, "
                                   "12 roof detail, 13 facade detail, 14 interior, "
                                   "15 eaves tiles, 16 ridge caps, 17 shutter pocket, 18 window grille, "
                                   "19 outdoor AC, 20 storefront shutter, 21 electric meter, 22 timber grille, "
                                   "23 timber sash, 24 aluminum sash, 25 frosted sash, 26 wall-mounted AC, "
                                   "27 rafter, 28 gutter stop end, 29 gutter collector, 30 purlin, "
                                   "31 ridge beam, 32 wall plate, 33 gutter hanger, 34 pipe bracket, "
                                   "35 wall hood, 36 gable louver, 37 foundation grille, 38 soffit vent, "
                                   "39 facade band, 40 band flashing, 41 porch landing, 42 porch tread, "
                                   "43 deck board, 44 beam, 45 post, 46 footing, 47 fascia, 48 step, "
                                   "49 horizontal B, 50 vertical B, 51 top edge, 52–56 separate profile assignments, "
                                   "57 secondary facade dressing, 58 lower roof post, 59 post base, 60 foundation flashing, "
                                   "61 interior door, 62–71 horizontal Trim A–J, 72–81 vertical Trim A–J, 82–83 walls I–J, "
                                   "84 straight rain pipe, 85 offset pipe, 86 eaves elbow, 87 hip timber, 88 valley timber"))
    vent_preset: EnumProperty(name="Collection source", items=[
        ('CUSTOM', "Scene collection", "Choose an existing collection"),
        ('WALL_HOOD', "Round wall vent hood", "Use the shared BuilderPro wall hood"),
        ('GABLE_LOUVER', "Gable louver", "Use the shared BuilderPro gable louver"),
        ('FOUNDATION_GRILLE', "Foundation grille", "Use the shared BuilderPro foundation grille"),
        ('OUTDOOR_SOCKET', "Weatherproof double outlet", "Use the shared outlet on a tagged shell wall"),
    ])
    collection_name: StringProperty(name="Collection", description="Collection name, or empty to clear")
    profile_name: StringProperty(name="Opening profile", description="Optional mesh outline on the local XZ plane")
    cutter_name: StringProperty(name="Solid cutter", description="Optional closed mesh in module coordinates")
    cutter_material_name: StringProperty(name="Embedded cutter material",
                                         description="Closed faces in the collection with this material cut the wall")
    axes: EnumProperty(name="Part orientation", items=WALL_AXES)
    origin: EnumProperty(name="Part origin", items=WALL_ORIGINS)
    center_origin: BoolProperty(name="Center Origin", description="Center the origin on visible part bounds in X and Z")

    @classmethod
    def poll(cls, context):
        from .assembly_preview import active_for_object

        obj = context.object
        return (obj is not None and obj.type == 'MESH' and obj.is_editable
                and ((context.mode == 'OBJECT' and not obj.get("builderpro_version"))
                     or active_for_object(obj) is not None))

    def draw(self, context):
        self.layout.prop(self, "slot")
        if self.slot in WALL_SLOTS or self.slot in VENT_KITS:
            self.layout.prop(self, "vent_preset")
        if self.vent_preset == 'CUSTOM' or (self.slot not in WALL_SLOTS and self.slot not in VENT_KITS):
            self.layout.prop_search(self, "collection_name", bpy.data, "collections")
        if self.slot in WALL_SLOTS:
            self.layout.prop(self, "axes")
            self.layout.prop(self, "origin")
            self.layout.prop(self, "center_origin")
            self.layout.prop_search(self, "profile_name", bpy.data, "objects")
            self.layout.prop_search(self, "cutter_name", bpy.data, "objects")
            self.layout.prop_search(self, "cutter_material_name", bpy.data, "materials")

    def invoke(self, context, event):
        self._binding_open = True
        load_module_binding(self, context)
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        from .assembly_preview import draft_property
        from .wall_layout import source_object

        source = source_object(context)
        if self.slot not in BINDABLE_SLOTS:
            self.report({'ERROR'}, f"Choose a bindable module slot between 1 and {max(BINDABLE_SLOTS)}")
            return {'CANCELLED'}
        name = self.collection_name.strip()
        key = collection_key(self.slot)
        profile_ref = profile_key(self.slot)
        cutter_ref = cutter_key(self.slot)
        marker_ref = cutter_material_key(self.slot)
        preset = dict(VENT_PRESETS).get(self.vent_preset) if self.slot in WALL_SLOTS or self.slot in VENT_KITS else None
        if self.vent_preset == 'OUTDOOR_SOCKET':
            if self.slot not in WALL_SLOTS or not is_shell(source):
                self.report({'ERROR'}, "Use a wall slot on a tagged shell for the weatherproof outlet")
                return {'CANCELLED'}
            preset = OUTDOOR_SOCKET
        if preset and self.slot in VENT_KITS and preset != self.slot:
            self.report({'ERROR'}, "Use the matching vent type in automatic vent slots 35–37")
            return {'CANCELLED'}
        if name or preset:
            units = context.scene.unit_settings
            scale = units.scale_length if units.system != 'NONE' else 1.0
            collection = collection_for(preset, scale) if preset else bpy.data.collections.get(name)
            if collection is None:
                self.report({'ERROR'}, f"Collection not found: {name}")
                return {'CANCELLED'}
            try:
                updates = opening_binding_changes(self, source, self.slot, collection)
            except ValueError as error:
                self.report({'ERROR'}, str(error))
                return {'CANCELLED'}
            if self.slot in WALL_SLOTS:
                updates.update(wall_origin_options(self, source, self.slot, draft_property(source, key) is None
                                                   and not preset))
            updates[key] = collection
            if self.slot in TRIM_SLOTS:
                updates[NATIVE_TRIMS] = True
        else:
            updates = dict.fromkeys((key, profile_ref, cutter_ref, marker_ref, wall_origin_key(self.slot),
                                     wall_center_key(self.slot)))
        write_bindings(source, updates)
        return {'FINISHED'}


def load_equipment_binding(operator, context):
    if getattr(operator, '_binding_open', False):
        from .assembly_preview import draft_property
        from .wall_layout import source_object

        source = source_object(context)
        if source is not None:
            collection = draft_property(source, collection_key(operator.kit))
            operator.collection_name = collection.name if isinstance(collection, bpy.types.Collection) else ""


class BUILDERPRO_OT_bind_equipment(bpy.types.Operator):
    bl_idname = "builderpro.bind_equipment"
    bl_label = "BuilderPro: Bind Equipment Collection"
    bl_description = "Replace a built-in named exterior equipment kit on this building"
    bl_options = {'UNDO'}

    kit: EnumProperty(name="Equipment", items=EQUIPMENT_ITEMS, update=load_equipment_binding)
    collection_name: StringProperty(name="Collection", description="Leave empty to restore the built-in kit")

    @classmethod
    def poll(cls, context):
        return BUILDERPRO_OT_bind_module.poll(context)

    def draw(self, context):
        self.layout.prop(self, "kit")
        self.layout.prop_search(self, "collection_name", bpy.data, "collections")

    def invoke(self, context, event):
        self._binding_open = True
        load_equipment_binding(self, context)
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        from .wall_layout import source_object

        source = source_object(context)
        key = collection_key(self.kit)
        name = self.collection_name.strip()
        if not name:
            write_bindings(source, {key: None})
            return {'FINISHED'}
        collection = bpy.data.collections.get(name)
        if collection is None or not any(obj.type == 'MESH' for obj in collection.all_objects):
            self.report({'ERROR'}, "Choose a collection with mesh geometry")
            return {'CANCELLED'}
        if any(obj == source or obj.get("builderpro_source") == source for obj in collection.all_objects):
            self.report({'ERROR'}, "The collection contains this building or its source")
            return {'CANCELLED'}
        write_bindings(source, {key: collection})
        return {'FINISHED'}


class BUILDERPRO_OT_tag_equipment(bpy.types.Operator):
    bl_idname = "builderpro.tag_equipment"
    bl_label = "BuilderPro: Assign Wall Equipment"
    bl_description = "Assign a named accessory to each selected wall face"
    bl_options = {'UNDO'}

    kit: EnumProperty(name="Equipment", items=(('CLEAR', 'Clear equipment', ''), *EQUIPMENT_ITEMS))

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and context.edit_object is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        data = context.edit_object.data
        bm = bmesh.from_edit_mesh(data)
        faces = [face for face in bm.faces if face.select and not face.hide]
        if not faces or (self.kit != 'CLEAR' and any(abs(face.normal.z) > .96 for face in faces)):
            self.report({'ERROR'}, "Select exterior wall faces")
            return {'CANCELLED'}
        layer = bm.faces.layers.string.get(NAMED_ACCESSORY)
        if layer is None:
            if self.kit == 'CLEAR':
                return {'FINISHED'}
            layer = bm.faces.layers.string.new(NAMED_ACCESSORY)
        value = b'' if self.kit == 'CLEAR' else self.kit.encode('ascii')
        for face in bm.faces:
            if face.select and not face.hide:
                face[layer] = value
        bmesh.update_edit_mesh(data, loop_triangles=False, destructive=False)
        return {'FINISHED'}


class BUILDERPRO_OT_tag_wall(bpy.types.Operator):
    bl_idname = "builderpro.tag_wall"
    bl_label = "BuilderPro: Set Selected Wall Slots"
    bl_options = {'REGISTER', 'UNDO'}

    slot: IntProperty(name="Wall slot", default=1, min=0, max=max(WALL_SLOTS),
                      description="Zero clears the selected assignment")
    domain: EnumProperty(name="Assign to", items=[
        ('EDGE', "Footprint edges", "Generate a facade from each selected footprint edge"),
        ('FACE', "Shell faces", "Add modules to selected faces of an existing building shell"),
        ('ACCESSORY', "Shell face accessories", "Add a surface-mounted module alongside the main wall slot"),
    ])

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and context.edit_object is not None

    def invoke(self, context, event):
        if not self.properties.is_property_set("domain", ghost=False) and context.tool_settings.mesh_select_mode[2]:
            self.domain = 'FACE'
        return context.window_manager.invoke_props_dialog(self, width=410, confirm_text="Assign slot")

    def draw(self, context):
        self.layout.prop(self, "domain")
        self.layout.prop(self, "slot")

    def execute(self, context):
        if self.slot and self.slot not in WALL_SLOTS:
            self.report({'ERROR'}, "Choose Wall A–J (slots 1–8, 82–83) or zero to clear")
            return {'CANCELLED'}
        data = context.edit_object.data
        mesh = bmesh.from_edit_mesh(data)
        elements = mesh.edges if self.domain == 'EDGE' else mesh.faces
        name = {'EDGE': EDGE_ROLE, 'FACE': FACE_ROLE, 'ACCESSORY': ACCESSORY_ROLE}[self.domain]
        if not mark_selected(elements, name, self.slot):
            self.report({'ERROR'}, "Select at least one edge or face for the current assignment mode")
            return {'CANCELLED'}
        if name == FACE_ROLE:
            obj = context.edit_object
            role_by_slot = {slot: role for role, slot in WALL_ROLES.items()}
            for face in elements:
                if not face.select or face.hide or face.material_index >= len(data.materials):
                    continue
                role = material_role(data.materials[face.material_index])
                if role is not None and self.slot:
                    face.material_index = material_index(data, role_by_slot[self.slot])
                    if roof := elements.layers.int.get(ROOF_ROLE):
                        face[roof] = 0
                elif role in WALL_ROLES:
                    base = obj.get(wall_base_key(WALL_ROLES[role]), 'BASE_A')
                    face.material_index = material_index(data, base)
        if name == ACCESSORY_ROLE:
            layer = elements.layers.int[name]
            if not any(item[layer] for item in elements):
                elements.layers.int.remove(layer)
        bmesh.update_edit_mesh(data, loop_triangles=False, destructive=False)
        return {'FINISHED'}


def mark_selected(elements, name, value):
    if not any(item.select and not item.hide for item in elements):
        return False
    layer = elements.layers.int.get(name) or elements.layers.int.new(name)
    for item in elements:
        if item.select and not item.hide:
            item[layer] = value
    return True


class BUILDERPRO_OT_tag_roof(bpy.types.Operator):
    bl_idname = "builderpro.tag_roof"
    bl_label = "BuilderPro: Set Selected Roof Faces"
    bl_options = {'REGISTER', 'UNDO'}

    enabled: BoolProperty(name="Use as roof", default=True)

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and context.edit_object is not None

    def execute(self, context):
        data = context.edit_object.data
        mesh = bmesh.from_edit_mesh(data)
        elements = mesh.faces
        if not mark_selected(elements, ROOF_ROLE, int(self.enabled)):
            self.report({'ERROR'}, "Select at least one roof face")
            return {'CANCELLED'}
        wall = elements.layers.int.get(FACE_ROLE)
        for face in elements:
            if not face.select or face.hide or face.material_index >= len(data.materials):
                continue
            role = material_role(data.materials[face.material_index])
            if role is not None and self.enabled:
                face.material_index = material_index(data, 'ROOF_FLAT' if abs(face.normal.z) > .999 else 'ROOF_SLOPE')
            elif role in ('ROOF_FLAT', 'ROOF_SLOPE'):
                old_slot = face[wall] if wall is not None else 0
                restored = next((name for name, slot in WALL_ROLES.items() if slot == old_slot), 'BASE_A')
                face.material_index = material_index(data, restored)
        layer = elements.layers.int.get(ROOF_ROLE)
        if not self.enabled and not any(face[layer] for face in elements):
            elements.layers.int.remove(layer)
        bmesh.update_edit_mesh(data, loop_triangles=False, destructive=False)
        return {'FINISHED'}


class BUILDERPRO_OT_tag_floor(bpy.types.Operator):
    bl_idname = "builderpro.tag_floor"
    bl_label = "BuilderPro: Set Interior Floor Faces"
    bl_description = "Assign selected shell faces as floors for interior parts and partitions"
    bl_options = {'REGISTER', 'UNDO'}

    enabled: BoolProperty(name="Use as interior floor", default=True)

    @classmethod
    def poll(cls, context):
        obj = context.edit_object
        return context.mode == 'EDIT_MESH' and obj is not None and obj.is_editable and not obj.get("builderpro_version")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=425, confirm_text="Apply floor assignment")

    def execute(self, context):
        data = context.edit_object.data
        faces = bmesh.from_edit_mesh(data).faces
        if not mark_selected(faces, FLOOR_ROLE, int(self.enabled)):
            self.report({'ERROR'}, "Select at least one floor face")
            return {'CANCELLED'}
        bmesh.update_edit_mesh(data, loop_triangles=False, destructive=False)
        return {'FINISHED'}


def assign_boundary(operator, context, attribute):
    data = context.edit_object.data
    edges = bmesh.from_edit_mesh(data).edges
    if not mark_selected(edges, attribute, int(operator.enabled)):
        operator.report({'ERROR'}, "Select the edges that form the boundary")
        return {'CANCELLED'}
    layer = edges.layers.int.get(attribute)
    if not operator.enabled and not any(edge[layer] for edge in edges):
        edges.layers.int.remove(layer)
    bmesh.update_edit_mesh(data, loop_triangles=False, destructive=False)
    return {'FINISHED'}


class BUILDERPRO_OT_tag_floor_guides(bpy.types.Operator):
    bl_idname = "builderpro.tag_floor_guides"
    bl_label = "BuilderPro: Set Floor Boundaries"
    bl_description = "Use closed, level edge loops as the top outline of interior slabs"
    bl_options = {'REGISTER', 'UNDO'}

    enabled: BoolProperty(name="Use as floor boundary", default=True)

    @classmethod
    def poll(cls, context):
        return BUILDERPRO_OT_tag_floor.poll(context)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=425, confirm_text="Apply floor boundaries")

    def execute(self, context):
        return assign_boundary(self, context, FLOOR_GUIDE)


class BUILDERPRO_OT_tag_partition(bpy.types.Operator):
    bl_idname = "builderpro.tag_partition"
    bl_label = "BuilderPro: Set Partition Guides"
    bl_description = "Use level edges on a floor as interior walls with optional doorways"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Partition", items=[
        ('SOLID', "Solid wall", "Build a partition across the selected guide"),
        ('PASSAGE', "Wall with doorway", "Place a centered passage and optional door module"),
        ('NONE', "Clear partition assignment", "Remove the partition assignment from the selected edges"),
    ])

    @classmethod
    def poll(cls, context):
        return BUILDERPRO_OT_tag_floor.poll(context)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=425, confirm_text="Apply partition guides")

    def execute(self, context):
        data = context.edit_object.data
        edges = bmesh.from_edit_mesh(data).edges
        value = {'SOLID': SOLID, 'PASSAGE': PASSAGE, 'NONE': 0}[self.kind]
        if not mark_selected(edges, PARTITION_GUIDE, value):
            self.report({'ERROR'}, "Select the partition guide edges")
            return {'CANCELLED'}
        layer = edges.layers.int.get(PARTITION_GUIDE)
        if not value and not any(edge[layer] for edge in edges):
            edges.layers.int.remove(layer)
        bmesh.update_edit_mesh(data, loop_triangles=False, destructive=False)
        return {'FINISHED'}


class BUILDERPRO_OT_tag_foundation(bpy.types.Operator):
    bl_idname = "builderpro.tag_foundation"
    bl_label = "BuilderPro: Set Foundation Edges"
    bl_description = "Use closed, level edge loops as the contact line between the shell and its foundation"
    bl_options = {'REGISTER', 'UNDO'}

    enabled: BoolProperty(name="Use as foundation boundary", default=True)

    @classmethod
    def poll(cls, context):
        return BUILDERPRO_OT_tag_floor.poll(context)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=425, confirm_text="Apply foundation assignment")

    def execute(self, context):
        return assign_boundary(self, context, FOUNDATION_EDGE)


class BUILDERPRO_OT_tag_support_edges(bpy.types.Operator):
    bl_idname = "builderpro.tag_support_edges"
    bl_label = "BuilderPro: Set Support Guides"
    bl_description = "Use selected edges to place vertical supports or rows of posts"
    bl_options = {'REGISTER', 'UNDO'}

    placement: EnumProperty(name="Support placement", items=[
        ('POST', "Individual support", "Use each vertical edge as the base-to-top span of one support"),
        ('ROW', "Support row", "Use each edge as the top of a row of supports rising from grade"),
        ('NONE', "Clear support assignment", "Remove the support assignment from the selected edges"),
    ])
    support_yaw: FloatProperty(name="Post rotation", subtype='ANGLE', default=0.0,
                               description="Rotation around Z for individual support posts")

    @classmethod
    def poll(cls, context):
        return BUILDERPRO_OT_tag_floor.poll(context)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=425, confirm_text="Apply support assignment")

    def execute(self, context):
        data = context.edit_object.data
        edges = bmesh.from_edit_mesh(data).edges
        value = {'POST': POST, 'ROW': ROW, 'NONE': 0}[self.placement]
        if not mark_selected(edges, SUPPORT_EDGE, value):
            self.report({'ERROR'}, "Select the guide edges for the supports")
            return {'CANCELLED'}
        if self.placement == 'POST' and abs(self.support_yaw) > 1e-6:
            yaw_layer = edges.layers.float.get(SUPPORT_YAW) or edges.layers.float.new(SUPPORT_YAW)
            for edge in edges:
                if edge.select and not edge.hide:
                    edge[yaw_layer] = self.support_yaw
        layer = edges.layers.int.get(SUPPORT_EDGE)
        if not value and not any(edge[layer] for edge in edges):
            edges.layers.int.remove(layer)
        bmesh.update_edit_mesh(data, loop_triangles=False, destructive=False)
        return {'FINISHED'}


class BUILDERPRO_OT_tag_facade_dressing(bpy.types.Operator):
    bl_idname = "builderpro.tag_facade_dressing"
    bl_label = "BuilderPro: Set Facade Dressing Faces"
    bl_options = {'REGISTER', 'UNDO'}

    layer: EnumProperty(name="Dressing", items=[
        ('PRIMARY', "Primary", "Use collection slot 13"),
        ('SECONDARY', "Secondary", "Use collection slot 57"),
    ])
    enabled: BoolProperty(name="Place on selected faces", default=True)
    @classmethod
    def poll(cls, context):
        return BUILDERPRO_OT_tag_floor.poll(context)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=425, confirm_text="Apply dressing assignment")

    def execute(self, context):
        data = context.edit_object.data
        faces = bmesh.from_edit_mesh(data).faces
        if not any(face.select and not face.hide for face in faces):
            self.report({'ERROR'}, "Select at least one facade face")
            return {'CANCELLED'}
        attr = faces.layers.int.get(DRESSING_ROLE) or faces.layers.int.new(DRESSING_ROLE)
        flag = 1 if self.layer == 'PRIMARY' else 2
        for face in faces:
            if face.select and not face.hide:
                face[attr] = (face[attr] | flag) if self.enabled else (face[attr] & ~flag)
        bmesh.update_edit_mesh(data, loop_triangles=False, destructive=False)
        return {'FINISHED'}
