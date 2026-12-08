"""Native face-role materials and named wall kit bindings."""

from dataclasses import dataclass
from math import pi

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from mathutils import Matrix


FACE_ROLE = "builderpro_face_slot"
ROOF_ROLE = "builderpro_roof_face"
ROLE_MARKER = "builderpro_role_material"
WALL_SLOTS = (*range(1, 9), 82, 83)
WALL_ROLES = {f"WALL_{letter}": slot for letter, slot in zip("ABCDEFGHIJ", WALL_SLOTS)}
BASE_ROLES = tuple(f"BASE_{letter}" for letter in "ABCD")
ROOF_ROLES = ('ROOF_FLAT', 'ROOF_SLOPE')
BASE_ITEMS = tuple((role, role.replace('_', ' ').title(), "") for role in BASE_ROLES)
WALL_ITEMS = tuple((role, role.replace('_', ' ').title(), "") for role in WALL_ROLES)
FACE_ITEMS = (*WALL_ITEMS, *BASE_ITEMS, ('ROOF_FLAT', "Flat roof face", ""), ('ROOF_SLOPE', "Sloped roof face", ""))
ROLE_LABELS = {role: label for role, label, _ in FACE_ITEMS}
WALL_AXES = (
    ('BUILDERPRO', "Z up · −Y outward", "BuilderPro wall part coordinates"),
    ('AUTO_BUILDING', "Y up · +Z outward", "Auto-Building wall part coordinates"),
)
WALL_AXIS_ROTATION = (pi / 2, 0.0, 0.0)
WALL_AXIS_TRANSFORM = Matrix.Rotation(WALL_AXIS_ROTATION[0], 4, 'X')
WALL_ORIGINS = (
    ('MODULE', "Module origin", "Use the collection instance origin or remove the kit's shared shelf translation"),
    ('LEGACY', "Collection coordinates", "Keep the original scene coordinates relative to the collection offset"),
)


@dataclass(frozen=True)
class FaceAssignment:
    slot: int = 0
    roof: bool = False
    finish: object = None
    material_role: bool = False


def finish_key(role):
    return f"builderpro_finish_{role.lower()}"


def wall_base_key(slot):
    return f"builderpro_wall_base_{slot}"


def wall_axes_key(slot):
    return f"builderpro_wall_axes_{slot}"


def wall_origin_key(slot):
    return f"builderpro_wall_origin_{slot}"


def wall_center_key(slot):
    return f"builderpro_wall_center_origin_{slot}"


def default_wall_origin(axes):
    return 'MODULE' if axes == 'AUTO_BUILDING' else 'LEGACY'


def source_wall_origin(source, slot):
    return source.get(wall_origin_key(slot), default_wall_origin(source.get(wall_axes_key(slot))))


def wall_origin_options(operator, source, slot, new_binding):
    keys = (('axes', wall_axes_key(slot)), ('origin', wall_origin_key(slot)), ('center_origin', wall_center_key(slot)))
    changes = {key: getattr(operator, field) for field, key in keys
               if operator.properties.is_property_set(field, ghost=False)}
    if new_binding:
        changes.setdefault(wall_origin_key(slot), 'MODULE')
    return changes


def material_role(material):
    role = material.get(ROLE_MARKER) if material is not None else None
    return role if isinstance(role, str) and role in ROLE_LABELS else None


def has_role_materials(data):
    return any(material_role(mat) is not None for mat in data.materials)


def face_assignments(source):
    data = source.data
    tags = [data.attributes.get(key) for key in (FACE_ROLE, ROOF_ROLE)]
    for tag in tags:
        if tag is not None and (tag.domain != 'FACE' or tag.data_type != 'INT'):
            raise ValueError(f"{tag.name} must be an integer face attribute")
    wall, roofs = (tag.data if tag is not None else None for tag in tags)
    materials = list(data.materials)
    resolved = {}
    for index, material in enumerate(materials):
        role = material_role(material)
        if role is not None:
            slot = WALL_ROLES.get(role, 0)
            base = source.get(wall_base_key(slot), 'BASE_A') if slot else role
            if slot and base not in BASE_ROLES:
                raise ValueError(f"{ROLE_LABELS[role]} must use Wall Finish A–D")
            roof = role in ROOF_ROLES
            finish = source.get(finish_key(base)) or ("Roof" if roof else "Wall")
            if not isinstance(finish, (str, bpy.types.Material)) or (isinstance(finish, bpy.types.Material)
                                                                     and material_role(finish) is not None):
                raise ValueError(f"{ROLE_LABELS[base]} finish must be a material")
            resolved[index] = FaceAssignment(slot, roof, finish, True)
    assignments = []
    for face in data.polygons:
        assignment = resolved.get(face.material_index)
        if assignment is None:
            i = face.index
            material = materials[face.material_index] if face.material_index < len(materials) else None
            assignment = FaceAssignment(wall[i].value if wall is not None else 0,
                                        bool(roofs[i].value) if roofs is not None else False, material)
        assignments.append(assignment)
    return assignments


def role_material(role):
    name = f"BuilderPro · ID · {ROLE_LABELS[role]}"
    material = bpy.data.materials.get(name)
    if material is not None and material.get(ROLE_MARKER) == role:
        return material
    material = bpy.data.materials.new(name)
    material[ROLE_MARKER] = role
    if role in WALL_ROLES:
        material.diffuse_color = (0.28, 0.48 + (WALL_SLOTS.index(WALL_ROLES[role]) % 4) * 0.11, 0.72, 1)
    elif role in ROOF_ROLES:
        material.diffuse_color = (0.77, 0.28, 0.18, 1)
    else:
        material.diffuse_color = (0.72, 0.57 - BASE_ROLES.index(role) * 0.07, 0.34, 1)
    return material


def material_index(data, role):
    for index, mat in enumerate(data.materials):
        if mat is not None and mat.get(ROLE_MARKER) == role:
            return index
    if not data.materials:
        data.materials.append(None)
    data.materials.append(role_material(role))
    return len(data.materials) - 1


class BUILDERPRO_OT_prepare_face_roles(bpy.types.Operator):
    bl_idname = "builderpro.prepare_face_roles"
    bl_label = "BuilderPro: Add Role Materials"
    bl_description = "Add named BuilderPro face roles to the mesh material slots"
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (context.mode == 'OBJECT' and obj is not None and obj.type == 'MESH' and obj.data.is_editable
                and not obj.get("builderpro_version"))

    def execute(self, context):
        for role in ROLE_LABELS:
            material_index(context.object.data, role)
        return {'FINISHED'}


class BUILDERPRO_OT_assign_face_role(bpy.types.Operator):
    bl_idname = "builderpro.assign_face_role"
    bl_label = "BuilderPro: Assign Face Role"
    bl_options = {'REGISTER', 'UNDO'}

    role: EnumProperty(name="Face role", items=FACE_ITEMS)

    @classmethod
    def poll(cls, context):
        obj = context.edit_object
        return obj is not None and obj.data.is_editable and not obj.get("builderpro_version")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=380, confirm_text="Assign face role")

    def draw(self, context):
        self.layout.prop(self, "role")

    def execute(self, context):
        data = context.edit_object.data
        mesh = bmesh.from_edit_mesh(data)
        selected = [face for face in mesh.faces if face.select and not face.hide]
        if not selected:
            self.report({'ERROR'}, "Select at least one shell face")
            return {'CANCELLED'}
        index = material_index(data, self.role)
        tags = [layer for name in (FACE_ROLE, ROOF_ROLE) if (layer := mesh.faces.layers.int.get(name)) is not None]
        for face in selected:
            face.material_index = index
            for layer in tags:
                face[layer] = 0
        bmesh.update_edit_mesh(data, loop_triangles=False, destructive=False)
        return {'FINISHED'}


def load_wall_role(operator, context):
    from .assembly_preview import draft_property
    from .modules import collection_key
    from .wall_layout import source_object

    if not getattr(operator, '_binding_open', False):
        return
    source = source_object(context)
    slot = WALL_ROLES.get(operator.role)
    if slot is not None:
        collection = draft_property(source, collection_key(slot))
        operator.collection_name = collection.name if isinstance(collection, bpy.types.Collection) else ""
        operator.base = draft_property(source, wall_base_key(slot), 'BASE_A')
        operator.axes = draft_property(source, wall_axes_key(slot), 'BUILDERPRO')
        operator.origin = draft_property(source, wall_origin_key(slot),
                                         default_wall_origin(operator.axes) if collection else 'MODULE')
        operator.center_origin = draft_property(source, wall_center_key(slot), False)
    else:
        material = draft_property(source, finish_key(operator.role))
        operator.material_name = material.name if isinstance(material, bpy.types.Material) else ""


def wall_role_changes(operator, source):
    from .assembly_preview import draft_property
    from .modules import collection_key

    slot = WALL_ROLES.get(operator.role)
    if slot is None:
        name = operator.material_name.strip()
        material = bpy.data.materials.get(name) if name else None
        if name and (material is None or material_role(material) is not None):
            raise ValueError("Choose a finish material from the scene")
        return {finish_key(operator.role): material}

    changes = {}
    key = collection_key(slot)
    if operator.properties.is_property_set("collection_name", ghost=False):
        name = operator.collection_name.strip()
        collection = bpy.data.collections.get(name) if name else None
        if name and collection is None:
            raise ValueError(f"Collection not found: {name}")
        changes[key] = collection
    if operator.properties.is_property_set("base", ghost=False):
        changes[wall_base_key(slot)] = operator.base
    changes.update(wall_origin_options(operator, source, slot, bool(changes.get(key))
                                       and draft_property(source, key) is None))
    return changes


def apply_wall_changes(operator, context, source, target, changes):
    from . import BuildStage, apply_build, generation_defaults, report_build_warnings
    from .assembly_preview import active_for, write_properties
    from .modules import collections

    if not changes:
        return {'FINISHED'}
    if (preview := active_for(source)) is not None:
        preview.configure(changes)
        return {'FINISHED'}

    previous = {}
    for key in changes:
        value = source.get(key)
        previous[key] = value.to_dict() if callable(getattr(value, 'to_dict', None)) else value
    committed = False
    stage = BuildStage() if target is not None else None
    try:
        write_properties(source, changes)
        if target is not None:
            context.view_layer.update()
            settings = generation_defaults() | dict(target["builderpro_settings"])
            data = stage.prepare(context, source, target, settings, target.get("builderpro_drain_overrides"))
            apply_build(context.collection, source, settings, data, target)
            report_build_warnings(operator, data[1])
        else:
            collections(source, None)
        committed = True
    except ValueError as error:
        operator.report({'ERROR'}, str(error))
        return {'CANCELLED'}
    finally:
        if not committed:
            write_properties(source, previous)
        if stage is not None:
            stage.clean()
    return {'FINISHED'}


class BUILDERPRO_OT_wall_collections(bpy.types.Operator):
    bl_idname = "builderpro.wall_collections"
    bl_label = "BuilderPro: Wall Collections and Finishes"
    bl_options = {'UNDO'}

    role: EnumProperty(name="Face role", items=FACE_ITEMS, update=load_wall_role)
    base: EnumProperty(name="Wall finish", items=BASE_ITEMS)
    axes: EnumProperty(name="Part orientation", items=WALL_AXES)
    origin: EnumProperty(name="Part origin", items=WALL_ORIGINS)
    center_origin: BoolProperty(name="Center Origin", description="Center the origin on visible part bounds in X and Z")
    collection_name: StringProperty(name="Collection")
    material_name: StringProperty(name="Finish material")

    @classmethod
    def poll(cls, context):
        from .assembly_preview import active_for
        from .shell import is_shell
        from .wall_layout import source_object

        source = source_object(context)
        return ((context.mode == 'OBJECT' or active_for(source) is not None) and source is not None and source.type == 'MESH'
                and source.is_editable and context.object.is_editable and is_shell(source))

    def invoke(self, context, event):
        self._binding_open = True
        load_wall_role(self, context)
        return context.window_manager.invoke_props_dialog(self, width=480, confirm_text="Apply wall settings")

    def draw(self, context):
        self.layout.use_property_split = True
        self.layout.prop(self, "role")
        if self.role in WALL_ROLES:
            self.layout.prop_search(self, "collection_name", bpy.data, "collections")
            self.layout.prop(self, "base")
            self.layout.prop(self, "axes")
            self.layout.prop(self, "origin")
            self.layout.prop(self, "center_origin")
        else:
            self.layout.prop_search(self, "material_name", bpy.data, "materials")

    def execute(self, context):
        from . import building_source

        try:
            source, target = building_source(context)
            changes = wall_role_changes(self, source)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return apply_wall_changes(self, context, source, target, changes)
