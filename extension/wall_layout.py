"""Editable placement parameters for a wall module slot on a shell."""

from dataclasses import asdict, dataclass

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

from .wall_roles import WALL_SLOTS, has_role_materials


PART_SELECTIONS = (
    ('COLLECTION', "Whole collection", "Use the collection as one part"),
    ('ORDERED', "Ordered", "Cycle through alternatives in name order"),
    ('RANDOM', "Random", "Select one alternative per placement using the placement seed"),
)
DEFORM_MODES = (
    ('NONE', "Off", "Place parts normally across the wall"),
    ('QUAD_FIT', "Deform & tessellate quad", "Map and subdivide the module across any 4-sided wall face"),
)
DEFORM_DEPTH_MODES = (
    ('CONSTANT', "Constant", "Preserve module relief depth in meters"),
    ('RELATIVE', "Relative", "Scale relief depth proportionally to quad dimensions"),
)


@dataclass(frozen=True)
class WallLayout:
    pattern: str = 'GRID'
    mounting: str = 'OPENING'
    opening_width: float = 0
    opening_height: float = 0
    fit_size: bool = False
    spacing_x: float = 0
    spacing_z: float = 0
    offset_x: float = 0
    offset_z: float = 0
    vertical: str = 'CENTER'
    horizontal: str = 'CENTER'
    coverage: float = 1
    seed: int = 0
    part_selection: str = 'COLLECTION'
    random_mirror: bool = False
    offset_y: float = 0
    offset_random: float = 0
    offset_seed: int = 0
    ignore_incline: bool = False
    deform_mode: str = 'NONE'
    deform_inset: float = 0.0
    deform_subdivision: int = 0
    deform_smooth: bool = False
    deform_depth_mode: str = 'CONSTANT'
    min_z: float = -1000.0
    max_z: float = 1000.0
    base_only: bool = False
    dressing_boolean: bool = False

    @property
    def needs_part_placement(self):
        return (self.part_selection != 'COLLECTION' or self.random_mirror or self.ignore_incline
                or bool(self.offset_y or self.offset_random))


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
    from .assembly_preview import draft_property
    if not getattr(self, '_layout_open', False):
        return
    source = source_object(context)
    if source is not None:
        saved = draft_property(source, layout_key(self.slot))
        values = asdict(WallLayout(**dict(saved or {})))
        if saved is None and self.slot in WALL_SLOTS and has_role_materials(source.data):
            values["pattern"] = 'SINGLE'
        for key, value in values.items():
            setattr(self, key, value)
        self.inherit = saved is None


def draw_wall_layout(layout, operator, slot):
    if slot in WALL_SLOTS:
        layout.prop(operator, "mounting")
        layout.prop(operator, "deform_mode")
        if operator.deform_mode == 'QUAD_FIT':
            layout.prop(operator, "deform_inset")
            layout.prop(operator, "deform_subdivision")
            layout.prop(operator, "deform_smooth")
            layout.prop(operator, "deform_depth_mode")
            return
        layout.prop(operator, "part_selection")
        layout.prop(operator, "random_mirror")
        layout.prop(operator, "offset_y")
        layout.prop(operator, "offset_random")
        if operator.offset_random:
            layout.prop(operator, "offset_seed")
        layout.prop(operator, "ignore_incline")
        if operator.mounting == 'OPENING':
            for key in ("fit_size", "opening_width", "opening_height"):
                layout.prop(operator, key)
    layout.prop(operator, "pattern")
    if operator.pattern == 'GRID':
        layout.prop(operator, "spacing_x")
        layout.prop(operator, "spacing_z")
    for key in ("horizontal", "vertical", "offset_x", "offset_z", "coverage"):
        layout.prop(operator, key)
    if 0 < operator.coverage < 1 or operator.part_selection == 'RANDOM' or operator.random_mirror:
        layout.prop(operator, "seed")
    if slot not in WALL_SLOTS:
        for key in ("min_z", "max_z", "base_only", "dressing_boolean"):
            layout.prop(operator, key)


class BUILDERPRO_OT_wall_layout(bpy.types.Operator):
    bl_idname = "builderpro.wall_layout"
    bl_label = "BuilderPro: Set Wall Slot Layout"
    bl_description = "Set placement for a module slot on tagged wall faces"
    bl_options = {'UNDO'}

    slot: IntProperty(name="Wall slot", min=1, max=max(WALL_SLOTS), default=1, update=load_slot,
                      description="Wall slots 1–8 and 82–83 or facade dressing slots 13 and 57")
    inherit: BoolProperty(name="Use building defaults", default=False)
    pattern: EnumProperty(name="Placement", items=[
        ('GRID', "Grid", "Repeat the module across each wall face"),
        ('SINGLE', "One per face", "Place one module on each selected wall face"),
    ])
    mounting: EnumProperty(name="Mounting", items=[
        ('OPENING', "Cut opening", "Cut a recess or use the assigned cutter"),
        ('SURFACE', "Wall surface", "Attach a rigid collection without cutting the wall"),
    ])
    opening_width: FloatProperty(name="Opening width (m)", min=0, max=20, precision=3,
                                 description="Zero uses the building width when fitting window modules")
    opening_height: FloatProperty(name="Opening height (m)", min=0, max=20, precision=3,
                                  description="Zero uses the building height when fitting window modules")
    fit_size: BoolProperty(name="Fit this wall's modules", description="Use the opening dimensions for this slot")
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
    part_selection: EnumProperty(name="Part selection", items=PART_SELECTIONS, default='COLLECTION')
    random_mirror: BoolProperty(name="Random mirror X", description="Deterministically reflect the part and its opening")
    offset_y: FloatProperty(name="Outward offset (m)", min=-2, max=2, precision=3,
                            description="Positive moves the part toward the outside of the wall")
    offset_random: FloatProperty(name="Depth jitter (m)", min=0, max=2, precision=3,
                                 description="Maximum random shift in either depth direction")
    offset_seed: IntProperty(name="Depth seed", min=0)
    ignore_incline: BoolProperty(name="Keep upright", description="Keep wall parts vertical on an inclined wall")
    deform_mode: EnumProperty(name="Full-face deform", items=DEFORM_MODES, default='NONE')
    deform_inset: FloatProperty(name="Inset margin (m)", default=0.0, min=0.0, max=2.0, precision=3)
    deform_subdivision: IntProperty(name="Tessellation subdivision", default=0, min=0, max=4)
    deform_smooth: BoolProperty(name="Smooth deformed faces", default=False)
    deform_depth_mode: EnumProperty(name="Relief depth", items=DEFORM_DEPTH_MODES, default='CONSTANT')
    min_z: FloatProperty(name="Min height Z (m)", default=-1000.0, min=-1000.0, max=1000.0)
    max_z: FloatProperty(name="Max height Z (m)", default=1000.0, min=-1000.0, max=1000.0)
    base_only: BoolProperty(name="Ground floor only", default=False)
    dressing_boolean: BoolProperty(name="Cut wall with dressing", default=False)

    @classmethod
    def poll(cls, context):
        from .assembly_preview import active_for
        from .shell import ACCESSORY_ROLE, DRESSING_ROLE, FACE_ROLE

        source = source_object(context)
        return ((context.mode == 'OBJECT' or active_for(source) is not None) and source is not None and source.type == 'MESH'
                and source.is_editable and context.object.is_editable
                and (has_role_materials(source.data)
                     or any(key in source.data.attributes for key in (FACE_ROLE, ACCESSORY_ROLE, DRESSING_ROLE))))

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
        draw_wall_layout(values, self, self.slot)

    def execute(self, context):
        from . import BuildStage, apply_build, generation_defaults, report_build_warnings
        from .assembly_preview import active_for
        from .shell import DRESSING_SLOTS

        source = source_object(context)
        target = context.object
        if self.slot not in WALL_SLOTS and self.slot not in DRESSING_SLOTS:
            self.report({'ERROR'}, "Choose wall slot 1–8, 82–83 or facade dressing slot 13 or 57")
            return {'CANCELLED'}
        key = layout_key(self.slot)
        layout = None if self.inherit else {name: getattr(self, name) for name in WallLayout.__dataclass_fields__}
        if (preview := active_for(source)) is not None:
            preview.configure({key: layout})
            return {'FINISHED'}
        before = dict(source[key]) if key in source else None
        if self.inherit:
            if key in source:
                del source[key]
        else:
            source[key] = layout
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
