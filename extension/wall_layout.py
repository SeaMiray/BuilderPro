"""Editable placement parameters for a wall module slot on a shell."""

from dataclasses import asdict, dataclass

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty


@dataclass(frozen=True)
class WallLayout:
    pattern: str = 'GRID'
    mounting: str = 'OPENING'
    spacing_x: float = 0
    spacing_z: float = 0
    offset_x: float = 0
    offset_z: float = 0
    vertical: str = 'CENTER'
    horizontal: str = 'CENTER'
    coverage: float = 1
    seed: int = 0


def layout_key(slot):
    return f"builderpro_wall_layout_{slot}"


def source_layout(source, slot):
    return WallLayout(**dict(source.get(layout_key(slot), {})))


def source_object(context):
    obj = context.object
    if obj is not None and obj.get("builderpro_version"):
        return obj.get("builderpro_source")
    return obj


def load_slot(self, context):
    if not getattr(self, '_layout_open', False):
        return
    source = source_object(context)
    if source is not None:
        for key, value in asdict(source_layout(source, self.slot)).items():
            setattr(self, key, value)
        self.inherit = layout_key(self.slot) not in source


class BUILDERPRO_OT_wall_layout(bpy.types.Operator):
    bl_idname = "builderpro.wall_layout"
    bl_label = "BuilderPro: Set Wall Slot Layout"
    bl_description = "Set placement for a module slot on tagged wall faces"
    bl_options = {'UNDO'}

    slot: IntProperty(name="Wall slot", min=1, max=8, default=1, update=load_slot)
    inherit: BoolProperty(name="Use building defaults", default=False)
    pattern: EnumProperty(name="Placement", items=[
        ('GRID', "Grid", "Repeat the module across each wall face"),
        ('SINGLE', "One per face", "Place one module on each selected wall face"),
    ])
    mounting: EnumProperty(name="Mounting", items=[
        ('OPENING', "Cut opening", "Cut a recess or use the assigned cutter"),
        ('SURFACE', "Wall surface", "Attach a rigid collection without cutting the wall"),
    ])
    spacing_x: FloatProperty(name="Horizontal spacing (m)", min=0, max=30, precision=3,
                             description="Zero uses the building bay spacing")
    spacing_z: FloatProperty(name="Vertical spacing (m)", min=0, max=30, precision=3,
                             description="Zero uses the building floor height")
    offset_x: FloatProperty(name="Horizontal offset (m)", min=-100, max=100, precision=3)
    offset_z: FloatProperty(name="Vertical offset (m)", min=-100, max=100, precision=3)
    vertical: EnumProperty(name="Vertical alignment", items=[
        ('CENTER', "Center", "Center the openings vertically"),
        ('BOTTOM', "Bottom", "Align the lowest opening to the bottom with clearance"),
        ('TOP', "Top", "Align the highest opening to the top with clearance"),
    ])
    horizontal: EnumProperty(name="Horizontal alignment", items=[
        ('CENTER', "Center", "Center the modules horizontally"),
        ('LEFT', "Left", "Align to the left when viewed from outside"),
        ('RIGHT', "Right", "Align to the right when viewed from outside"),
    ])
    coverage: FloatProperty(name="Coverage", subtype='FACTOR', default=1, min=0, max=1,
                            description="Fraction of candidates to retain with deterministic sampling")
    seed: IntProperty(name="Placement seed", min=0)

    @classmethod
    def poll(cls, context):
        from .shell import ACCESSORY_ROLE, FACE_ROLE

        source = source_object(context)
        return (context.mode == 'OBJECT' and source is not None and source.type == 'MESH'
                and source.is_editable and context.object.is_editable
                and any(key in source.data.attributes for key in (FACE_ROLE, ACCESSORY_ROLE)))

    def invoke(self, context, event):
        self._layout_open = True
        load_slot(self, context)
        return context.window_manager.invoke_props_dialog(self, width=520, confirm_text="Apply wall layout")

    def draw(self, context):
        self.layout.use_property_split = True
        self.layout.prop(self, "slot")
        self.layout.prop(self, "inherit")
        values = self.layout.column()
        values.enabled = not self.inherit
        values.prop(self, "mounting")
        values.prop(self, "pattern")
        if self.pattern == 'GRID':
            values.prop(self, "spacing_x")
            values.prop(self, "spacing_z")
        for key in ("horizontal", "vertical", "offset_x", "offset_z", "coverage"):
            values.prop(self, key)
        if 0 < self.coverage < 1:
            values.prop(self, "seed")

    def execute(self, context):
        from . import BuildStage, apply_build, generation_defaults, report_build_warnings

        source = source_object(context)
        target = context.object
        key = layout_key(self.slot)
        before = dict(source[key]) if key in source else None
        if self.inherit:
            if key in source:
                del source[key]
        else:
            source[key] = {name: getattr(self, name) for name in WallLayout.__dataclass_fields__}
        if source == target:
            return {'FINISHED'}
        stage = BuildStage()
        committed = False
        try:
            settings = generation_defaults() | dict(target["builderpro_settings"])
            context.view_layer.update()
            data = stage.prepare(context, source, target, settings, target.get("builderpro_drain_overrides"))
            apply_build(context.collection, source, settings, data, target)
            committed = True
            report_build_warnings(self, data[1])
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        finally:
            if not committed:
                if before is not None:
                    source[key] = before
                elif key in source:
                    del source[key]
            stage.clean()
        return {'FINISHED'}
