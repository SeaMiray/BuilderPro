"""Module collections and their Geometry Nodes instancing modifier."""

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from mathutils import Vector

from .drainage import GUTTER_COLLECTOR_SLOT, GUTTER_HANGER_SLOT, GUTTER_STOP_SLOT, PIPE_BRACKET_SLOT
from .facade_kits import PURLIN_SLOT, RIDGE_BEAM_SLOT, WALL_PLATE_SLOT
from .geometry import INTERIOR_SLOT, RAFTER_SLOT, footprint
from .shell import ACCESSORY_ROLE, FACE_ROLE, ROOF_ROLE


EDGE_ROLE = "builderpro_wall_slot"
MODULE_SLOT = "builderpro_module_slot"
MODULE_ROTATION = "builderpro_module_rotation"
MODULE_SCALE = "builderpro_module_scale"
TREE_KEY = "builderpro_placement_tree"
WINDOW_SLOTS = 8
BINDABLE_SLOTS = (*range(1, INTERIOR_SLOT + 1), RAFTER_SLOT, GUTTER_STOP_SLOT, GUTTER_COLLECTOR_SLOT,
                  PURLIN_SLOT, RIDGE_BEAM_SLOT, WALL_PLATE_SLOT, GUTTER_HANGER_SLOT, PIPE_BRACKET_SLOT)


def collections(source, target):
    result = {}
    for slot in BINDABLE_SLOTS:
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
                if obj == source or obj == target or obj.get("builderpro_source") == source:
                    raise ValueError(f"Module slot {slot} includes the footprint or a building made from it")
                if obj.instance_collection:
                    pending.append(obj.instance_collection)
        if collection.all_objects:
            result[slot] = collection
    return result


def build_tree(used):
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
        slot_field.inputs["Name"].default_value = MODULE_SLOT
        surface = node('GeometryNodeSeparateGeometry', -310, 170)
        surface.domain = 'POINT'
        link(source.outputs["Geometry"], surface.inputs["Geometry"])
        link(slot_field.outputs["Attribute"], surface.inputs["Selection"])

        rotation = node('GeometryNodeInputNamedAttribute', -800, -230)
        rotation.data_type = 'FLOAT_VECTOR'
        rotation.inputs["Name"].default_value = MODULE_ROTATION
        euler = node('FunctionNodeEulerToRotation', -590, -230)
        link(rotation.outputs["Attribute"], euler.inputs["Euler"])
        scale = node('GeometryNodeInputNamedAttribute', -800, -410)
        scale.data_type = 'FLOAT_VECTOR'
        scale.inputs["Name"].default_value = MODULE_SCALE
        join = node('GeometryNodeJoinGeometry', 260, 150)
        link(surface.outputs["Inverted"], join.inputs["Geometry"])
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
            link(surface.outputs["Selection"], instances.inputs["Points"])
            link(equals.outputs[0], instances.inputs["Selection"])
            link(kit.outputs[0], instances.inputs["Instance"])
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


def placement_modifier(obj):
    tree = obj.get(TREE_KEY)
    if tree is not None:
        return next((m for m in obj.modifiers if m.type == 'NODES' and m.node_group == tree), None)
    return None


def collection_key(slot):
    if slot <= WINDOW_SLOTS:
        return f"builderpro_window_{slot}"
    if slot <= 10:
        return f"builderpro_edge_{slot}"
    return f"builderpro_module_{slot}"


def profile_key(slot):
    return f"builderpro_profile_{slot}"


def cutter_key(slot):
    return f"builderpro_cutter_{slot}"


def bounds_profile(points, scale):
    xs, zs = zip(*[(point.x * scale, point.z * scale) for point in points])
    left, right, low, high = min(xs), max(xs), min(zs), max(zs)
    if right - left < 0.001 or high - low < 0.001:
        raise ValueError("Window parts must have width and height in their local XZ plane")
    return [(left, low), (right, low), (right, high), (left, high)]


def collection_points(collection):
    return [obj.matrix_world @ Vector(corner) - collection.instance_offset
            for obj in collection.all_objects if obj.type == 'MESH' for corner in obj.bound_box]


def wall_accessory_profiles(source, slots, scale):
    attrs = source.data.attributes
    tagged = attrs.get(ACCESSORY_ROLE)
    if tagged is None or tagged.domain != 'FACE' or tagged.data_type != 'INT':
        return {}
    accessory_slots = {item.value for item in tagged.data if item.value in slots and 1 <= item.value <= WINDOW_SLOTS}
    if not accessory_slots:
        return {}
    primary = attrs.get(FACE_ROLE)
    primary_slots = set()
    if primary is not None and primary.domain == 'FACE' and primary.data_type == 'INT':
        primary_slots = {a.value for a, b in zip(primary.data, tagged.data)
                         if b.value in accessory_slots and a.value in slots and 1 <= a.value <= WINDOW_SLOTS}
    result, measured = {}, {}
    for slot in sorted(accessory_slots | primary_slots):
        collection = slots[slot]
        if collection not in measured:
            points = collection_points(collection)
            measured[collection] = bounds_profile(points, scale) if points else None
        profile = measured[collection]
        if profile is not None:
            result[slot] = profile
        elif slot in accessory_slots:
            raise ValueError(f"Wall accessory slot {slot} requires measurable mesh geometry")
    return result


def read_profiles(source, slots, scale, fit, cutters, surface_slots=()):
    result = {}
    for slot, collection in slots.items():
        if slot > WINDOW_SLOTS:
            continue
        if slot in surface_slots:
            points = collection_points(collection)
            if not points:
                raise ValueError(f"Surface mounting requires measurable geometry in wall slot {slot}")
            result[slot] = bounds_profile(points, scale)
            continue
        if slot in cutters:
            result[slot] = bounds_profile(cutters[slot].vertices, 1.0)
            continue
        profile = source.get(profile_key(slot))
        if profile is None:
            if fit:
                points = collection_points(collection)
                if not points:
                    raise ValueError(f"Fit requires a profile or measurable mesh geometry in window slot {slot}")
                result[slot] = bounds_profile(points, scale)
            continue
        if not isinstance(profile, bpy.types.Object) or profile.type != 'MESH' or len(profile.data.polygons) != 1:
            raise ValueError(f"Opening profile {slot} must be a mesh with one face")
        points = [profile.data.vertices[index].co for index in profile.data.polygons[0].vertices]
        if any(abs(point.y) * scale > 0.001 for point in points):
            raise ValueError(f"Opening profile {slot} must lie on the local XZ plane")
        result[slot] = footprint([(point.x * scale, point.z * scale) for point in points],
                                 f"Opening profile {slot}", 0.001, 0.001)
    return result


class BUILDERPRO_OT_bind_module(bpy.types.Operator):
    bl_idname = "builderpro.bind_module"
    bl_label = "BuilderPro: Bind Module Collection"
    bl_options = {'REGISTER', 'UNDO'}

    slot: IntProperty(name="Module slot", default=1, min=1, max=PIPE_BRACKET_SLOT,
                      description=("1–8 windows, 9 horizontal edge, 10 vertical corner, 11 roof tiles, "
                                   "12 roof detail, 13 facade detail, 14 interior, "
                                   "27 rafter, 28 gutter stop end, 29 gutter collector, 30 purlin, "
                                   "31 ridge beam, 32 wall plate, 33 gutter hanger, 34 pipe bracket"))
    collection_name: StringProperty(name="Collection", description="Collection name, or empty to clear")
    profile_name: StringProperty(name="Opening profile", description="Optional mesh outline on the local XZ plane")
    cutter_name: StringProperty(name="Solid cutter", description="Optional closed mesh in module coordinates")

    @classmethod
    def poll(cls, context):
        return (context.mode == 'OBJECT' and context.object and context.object.type == 'MESH'
                and not context.object.get("builderpro_version"))

    def draw(self, context):
        self.layout.prop(self, "slot")
        self.layout.prop_search(self, "collection_name", bpy.data, "collections")
        if self.slot <= WINDOW_SLOTS:
            self.layout.prop_search(self, "profile_name", bpy.data, "objects")
            self.layout.prop_search(self, "cutter_name", bpy.data, "objects")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        source = context.object
        if self.slot not in BINDABLE_SLOTS:
            self.report({'ERROR'}, "Choose a module slot in 1–14 or 27–34")
            return {'CANCELLED'}
        name = self.collection_name.strip()
        key = collection_key(self.slot)
        profile_ref = profile_key(self.slot)
        cutter_ref = cutter_key(self.slot)
        if name:
            collection = bpy.data.collections.get(name)
            if collection is None:
                self.report({'ERROR'}, f"Collection not found: {name}")
                return {'CANCELLED'}
            updates = {}
            for field, key_name in (("profile_name", profile_ref), ("cutter_name", cutter_ref)):
                if not self.properties.is_property_set(field, ghost=False):
                    continue
                value = getattr(self, field)
                helper = bpy.data.objects.get(value) if value else None
                if value and (self.slot > WINDOW_SLOTS or helper is None or helper.type != 'MESH'
                              or helper == source or any(obj == helper for obj in collection.all_objects)):
                    self.report({'ERROR'}, "Use a separate mesh outside the visible window collection")
                    return {'CANCELLED'}
                updates[key_name] = helper
            if all(updates.get(key_name, source.get(key_name)) for key_name in (profile_ref, cutter_ref)):
                self.report({'ERROR'}, "Choose either an opening profile or a solid cutter")
                return {'CANCELLED'}
            for key_name, helper in updates.items():
                if helper is not None:
                    source[key_name] = helper
                elif key_name in source:
                    del source[key_name]
            source[key] = collection
        else:
            for property_name in (key, profile_ref, cutter_ref):
                if property_name in source:
                    del source[property_name]
        return {'FINISHED'}


class BUILDERPRO_OT_tag_wall(bpy.types.Operator):
    bl_idname = "builderpro.tag_wall"
    bl_label = "BuilderPro: Set Selected Wall Slots"
    bl_options = {'REGISTER', 'UNDO'}

    slot: IntProperty(name="Wall slot", default=1, min=0, max=WINDOW_SLOTS,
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
        data = context.edit_object.data
        mesh = bmesh.from_edit_mesh(data)
        elements = mesh.edges if self.domain == 'EDGE' else mesh.faces
        name = {'EDGE': EDGE_ROLE, 'FACE': FACE_ROLE, 'ACCESSORY': ACCESSORY_ROLE}[self.domain]
        if not mark_selected(elements, name, self.slot):
            self.report({'ERROR'}, "Select at least one edge or face for the current assignment mode")
            return {'CANCELLED'}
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
        layer = elements.layers.int.get(ROOF_ROLE)
        if not self.enabled and not any(face[layer] for face in elements):
            elements.layers.int.remove(layer)
        bmesh.update_edit_mesh(data, loop_triangles=False, destructive=False)
        return {'FINISHED'}
