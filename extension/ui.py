"""BuilderPro's input dialog and interactive viewport preview."""

import blf
import bpy
import gpu
from bpy.app.handlers import persistent
from bpy.props import (BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty,
                       IntVectorProperty, StringProperty)
from bpy_extras.view3d_utils import location_3d_to_region_2d, region_2d_to_origin_3d, region_2d_to_vector_3d
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from .district import LOT_EDIT_KEYS, LOT_SETTING_KEYS, TOWNSCAPES
from . import CONSTRUCTION_FINISHES, inspector, lighting, slant_setbacks, workspace
from .building_ui import draw_method_mix
from .construction_methods import DISTRICT_ERAS, ERAS, METHOD_ITEMS, METHOD_LABELS, METHOD_MIXES, MIX_WEIGHTS
from .balconies import BALCONY_STYLES
from .drainage import GUTTER_PROFILES
from .equipment_kits import CATEGORIES
from .facade_bands import BAND_MODES
from .facade_kits import ENTRY_STYLES, RAFTER_CUTS, WINDOW_STYLES
from .geometry import FOUNDATION_JOINTS
from .soffit import SOFFIT_MODES
from .preview import DistrictPreview
from .roof_kits import ROOF_COVERS


NAVIGATION = {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM',
              'MOUSEROTATE', 'MOUSESMARTZOOM', 'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE',
              'NUMPAD_1', 'NUMPAD_2', 'NUMPAD_3', 'NUMPAD_4', 'NUMPAD_5', 'NUMPAD_6', 'NUMPAD_7',
              'NUMPAD_8', 'NUMPAD_9', 'NUMPAD_0', 'NUMPAD_PERIOD', 'NUMPAD_PLUS', 'NUMPAD_MINUS'}
ACTIVE_PREVIEW = None


def selected_existing_count(context):
    sources = {obj.get("builderpro_source") if obj.get("builderpro_version") else obj
               for obj in context.selected_objects if obj.type == 'MESH'}
    sources.discard(None)
    return sum(obj.get("builderpro_source") in sources for obj in context.scene.objects
               if obj.get("builderpro_batch"))


def fill(shader, rectangle, color):
    x, y, w, h = rectangle
    batch = batch_for_shader(shader, 'TRI_FAN', {"pos": ((x, y), (x + w, y),
                                                       (x + w, y + h), (x, y + h))})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)


def text(value, x, y, size, rgba):
    blf.color(0, *rgba)
    blf.size(0, size)
    blf.position(0, x, y, 0)
    blf.draw(0, value)


class BUILDERPRO_OT_open(bpy.types.Operator):
    bl_idname = "builderpro.open"
    bl_label = "Open BuilderPro"
    bl_description = "Set up and preview a district in the 3D Viewport"

    era: EnumProperty(name="Period", items=DISTRICT_ERAS)
    construction_mix: EnumProperty(name="Construction mix",items=METHOD_MIXES,default='MIXED')
    method_weights: IntVectorProperty(size=6,min=0,max=100,default=MIX_WEIGHTS)
    townscape: EnumProperty(name="Townscape", items=TOWNSCAPES)
    seed: IntProperty(name="Seed", min=0, default=0)
    houses: IntProperty(name="Houses", min=0, max=100, soft_max=10, default=6)
    shops: IntProperty(name="Shop houses", min=0, max=100, soft_max=10, default=2)
    apartments: IntProperty(name="Apartments", min=0, max=100, soft_max=10, default=2)
    keep_existing: BoolProperty(name="Start from existing designs", default=True)
    viewport_lod: BoolProperty(name="Viewport LOD", description="Simplify distant details on unselected preview lots")
    layout_source: EnumProperty(name="Footprints", items=[
        ('SELECTED', "Selected meshes", "Use selected footprints and district buildings"),
        ('STREET', "Create a street", "Create rows of lots facing the street through the 3D cursor"),
    ])
    street_count: IntProperty(name="Lots per side", min=1, max=50, default=8)
    street_both: BoolProperty(name="Build on both sides", default=True)
    street_varied: BoolProperty(name="Vary lot sizes and setbacks", default=True)
    lot_width: FloatProperty(name="Base lot width (m)", min=4, max=25, default=8)
    lot_depth: FloatProperty(name="Base lot depth (m)", min=4, max=35, default=7)
    lot_gap: FloatProperty(name="Minimum gap between walls (m)", min=0, max=20, default=2.5)
    street_width: FloatProperty(name="Street width between walls (m)", min=4, max=40, default=10)
    street_curve_name: StringProperty(name="Street curve (optional)", default="",
                                      description="Curve object for winding street lot layout")
    street_slope: FloatProperty(name="Road slope grade", default=0.0, min=-0.30, max=0.30,
                                description="Longitudinal road slope grade (rise/run)")
    street_terrain_name: StringProperty(name="Street terrain (optional)", default="")
    slant_enabled: BoolProperty(name="Apply slant-line setbacks", default=False)
    north_angle: FloatProperty(name="True north direction", subtype='ANGLE', default=0.0)

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D' and context.mode == 'OBJECT'

    def invoke(self, context, event):
        self.existing_count = selected_existing_count(context)
        if not self.properties.is_property_set("layout_source", ghost=False):
            self.layout_source = 'SELECTED' if any(o.type == 'MESH' for o in context.selected_objects) else 'STREET'
        kinds = {obj.get("builderpro_settings", {}).get("street_style", "STANDARD")
                 for obj in context.selected_objects if obj.get("builderpro_batch")}
        if len(kinds) == 1 and not self.properties.is_property_set("townscape", ghost=False):
            self.townscape = kinds.pop()
        return context.window_manager.invoke_props_dialog(self, width=510, title="BuilderPro",
                                                          confirm_text="Preview district")

    def draw(self, context):
        layout = self.layout
        selection = sum(obj.type == 'MESH' for obj in context.selected_objects)
        layout.prop(self, "layout_source", expand=True)
        if self.layout_source == 'SELECTED' and not selection:
            layout.label(text="Select at least one footprint to start.", icon='INFO')
            return
        layout.use_property_split = True
        layout.use_property_decorate = False
        if self.layout_source == 'STREET':
            block = layout.box()
            count = self.street_count * (2 if self.street_both else 1)
            block.label(text=f"{count} lots along global X, centered at the 3D cursor", icon='PIVOT_CURSOR')
            for prop in ("street_count", "street_both", "street_varied", "lot_width", "lot_depth", "lot_gap",
                         "street_width", "street_slope"):
                block.prop(self, prop)
            block.prop_search(self, "street_curve_name", bpy.data, "objects")
            block.prop_search(self, "street_terrain_name", bpy.data, "objects")
        else:
            layout.label(text=f"{selection} selected footprint or building meshes", icon='OUTLINER_OB_MESH')
        layout.prop(self, "era")
        layout.prop(self, "townscape")
        layout.prop(self, "seed")
        layout.prop(self, "slant_enabled")
        if self.slant_enabled:
            layout.prop(self, "north_angle")
        layout.prop(self, "viewport_lod")
        if self.layout_source == 'SELECTED' and getattr(self, 'existing_count', 0):
            layout.prop(self, "keep_existing")
        mix = layout.box()
        mix.label(text="Building mix")
        column = mix.column(align=True)
        for prop in ("houses", "shops", "apartments"):
            column.prop(self, prop, slider=True)
        draw_method_mix(layout,self)

    def execute(self, context):
        region = next((region for region in context.area.regions if region.type == 'WINDOW'), None)
        if region is None:
            return {'CANCELLED'}
        try:
            with context.temp_override(region=region):
                street_count = self.street_count if self.layout_source == 'STREET' else 0
                result = bpy.ops.builderpro.preview_district('INVOKE_DEFAULT', era=self.era, seed=self.seed,
                                                            houses=self.houses, shops=self.shops,
                                                            apartments=self.apartments, townscape=self.townscape,
                                                            construction_mix=self.construction_mix,
                                                            method_weights=tuple(self.method_weights),
                                                            viewport_lod=self.viewport_lod,
                                                            slant_enabled=self.slant_enabled,
                                                            north_angle=self.north_angle,
                                                            keep_existing=self.keep_existing, street_count=street_count,
                                                            street_both=self.street_both, street_varied=self.street_varied,
                                                            street_curve_name=self.street_curve_name,
                                                            street_slope=self.street_slope,
                                                            street_terrain_name=self.street_terrain_name,
                                                            street_dimensions=(
                                                                self.lot_width, self.lot_depth, self.lot_gap,
                                                                self.street_width))
        except RuntimeError as error:
            self.report({'ERROR'}, str(error).removeprefix("Error: ").strip())
            return {'CANCELLED'}
        return {'FINISHED'} if 'RUNNING_MODAL' in result else {'CANCELLED'}


class BUILDERPRO_OT_preview_district(bpy.types.Operator):
    bl_idname = "builderpro.preview_district"
    bl_label = "BuilderPro District Preview"
    bl_options = {'UNDO', 'BLOCKING', 'INTERNAL'}

    era: EnumProperty(items=DISTRICT_ERAS)
    construction_mix: EnumProperty(items=METHOD_MIXES)
    method_weights: IntVectorProperty(size=6,min=0,max=100,default=MIX_WEIGHTS)
    townscape: EnumProperty(items=TOWNSCAPES)
    seed: IntProperty(min=0, default=0)
    houses: IntProperty(min=0, default=6)
    shops: IntProperty(min=0, default=2)
    apartments: IntProperty(min=0, default=2)
    keep_existing: BoolProperty(default=False)
    viewport_lod: BoolProperty(default=False)
    slant_enabled: BoolProperty(default=False)
    north_angle: FloatProperty(default=0.0)
    street_count: IntProperty(min=0, max=50)
    street_both: BoolProperty(default=True)
    street_varied: BoolProperty(default=True)
    street_curve_name: StringProperty(default="")
    street_slope: FloatProperty(default=0.0)
    street_terrain_name: StringProperty(default="")
    street_dimensions: FloatVectorProperty(size=4, default=(8, 7, 2.5, 10))

    @classmethod
    def poll(cls, context):
        return (context.area is not None and context.area.type == 'VIEW_3D'
                and context.region is not None and context.region.type == 'WINDOW'
                and context.collection is not None and context.mode == 'OBJECT')

    def invoke(self, context, event):
        global ACTIVE_PREVIEW
        from .assembly_preview import ACTIVE as active_assembly

        if ACTIVE_PREVIEW is not None or active_assembly is not None:
            self.report({'WARNING'}, "A BuilderPro preview is already open")
            return {'CANCELLED'}
        try:
            street = (self.street_count, *self.street_dimensions, self.street_both,
                      self.street_varied) if self.street_count else None
            self.session = DistrictPreview(context, self.seed, self.era, (self.houses, self.shops, self.apartments),
                                           self.townscape, self.keep_existing, street,
                                           tuple(self.method_weights) if self.construction_mix=='MIXED' else None,
                                           self.viewport_lod, slant_enabled=self.slant_enabled,
                                           north_angle=self.north_angle,
                                           street_curve_name=self.street_curve_name,
                                           street_slope=self.street_slope,
                                           street_terrain_name=self.street_terrain_name)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.area = context.area
        self.region = context.region
        view = self.area.spaces.active.region_3d
        if street and view.view_perspective != 'CAMERA':
            positions = [lot.source.location for lot in self.session.lots]
            minimum = Vector(tuple(min(position[i] for position in positions) for i in range(3)))
            maximum = Vector(tuple(max(position[i] for position in positions) for i in range(3)))
            units = context.scene.unit_settings
            scale = units.scale_length if units.system != 'NONE' else 1
            view.view_location = (minimum + maximum) / 2 + Vector((0, 0, 3 / scale))
            view.view_distance = (maximum - minimum).length * 1.25 + 20 / scale
        self.status = ""
        self.moving_drain = False
        self.editing_lot = False
        self.handle = bpy.types.SpaceView3D.draw_handler_add(self.draw_preview, (), 'WINDOW', 'POST_PIXEL')
        ACTIVE_PREVIEW = self
        context.window_manager.modal_handler_add(self)
        self.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def overlay_layout(self):
        scale = self.overlay_scale()
        toolbar = next((region.width for region in self.area.regions if region.type == 'TOOLS'), 0)
        x = toolbar + 16 * scale if self.area.spaces.active.show_region_toolbar else 22 * scale
        y, width = 26 * scale, min(640 * scale, self.region.width - x - 22 * scale)
        buttons = {}
        lock = "Unlock lot" if self.session.active in self.session.locks else "Lock lot"
        labels = (("edit", "Edit lot  E", 0.14), ("reroll", "Reroll  R", 0.14), ("roof", "Roof only  H", 0.18),
                  ("lock", lock + "  L", 0.16), ("drain", "Drain  D", 0.14),
                  ("cancel", "Cancel", 0.11), ("apply", "Apply", 0.13))
        bar = width - (24 + 6 * (len(labels) - 1)) * scale
        start = x + 12 * scale
        for key, title, share in labels:
            w = bar * share
            buttons[key] = ((start, y + 12 * scale, w, 29 * scale), title)
            start += w + 6 * scale
        return (x, y, width, 130 * scale), buttons

    def overlay_scale(self):
        system_scale = bpy.context.preferences.system.ui_scale
        return max(0.7, min(2.0, system_scale, self.region.width / 620))

    def draw_preview(self):
        if bpy.context.area != self.area or bpy.context.region != self.region or self.session.closed:
            return
        panel, buttons = self.overlay_layout()
        x, y, w, h = panel
        scale = self.overlay_scale()
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        body = (0.90, 0.91, 0.93, 1)
        muted = (0.66, 0.71, 0.77, 1)
        gpu.state.blend_set('ALPHA')
        try:
            self.draw_selection(shader, scale)
            fill(shader, panel, (0.072, 0.089, 0.111, 0.98))
            fill(shader, (x, y + h - 3 * scale, w, 3 * scale), (0.31, 0.59, 0.71, 1))
            text("BuilderPro  ·  District preview", x + 13 * scale, y + 102 * scale, 17 * scale, body)
            warnings = self.session.warning_count()
            summary = f"{len(self.session.lots)} lots   ·   {len(self.session.locks)} locked   ·   Seed {self.session.seed}"
            if warnings:
                summary += f"   ·   {warnings} drains to review"
            if self.session.viewport_lod:
                summary += "   ·   LOD (V)"
            if self.session.time_of_day != 'DAY':
                summary += f"   ·   {self.session.time_of_day.title()} (T)"
            text(summary, x + 13 * scale, y + 81 * scale, 12 * scale, muted)
            selected = self.session.active
            if selected is None:
                description = "Click a building or press Tab to select a lot."
            else:
                lot = self.session.lots[selected]
                draft = self.session.lot_state(selected)
                kind = METHOD_LABELS.get(draft.settings.get("construction_method"),draft.identity[0].title())
                description = f"{lot.source.name}   ·   {kind}"
                if draft.lot_edits:
                    description += f"   ·   {len(draft.lot_edits)} manual settings"
            hint = self.status or ("Click a wall on the selected lot to move its downpipe."
                                   if self.moving_drain else description)
            text(hint, x + 13 * scale, y + 58 * scale, 12 * scale,
                 (0.91, 0.72, 0.48, 1) if self.status else body)
            for key, (rect, title) in buttons.items():
                bx, by, bw, _ = rect
                color = (0.19, 0.38, 0.52, 1) if key == "apply" or (
                    key == "drain" and self.moving_drain) or (
                    key == "edit" and self.editing_lot) else (0.15, 0.18, 0.22, 1)
                fill(shader, rect, color)
                label = title if w / scale > 490 else title.split("  ")[0]
                size = (12 if w / scale > 490 else 10) * scale
                blf.size(0, size)
                offset = (bw - blf.dimensions(0, label)[0]) / 2
                text(label, bx + max(3, offset), by + 9 * scale, size, body)
        finally:
            gpu.state.blend_set('NONE')

    def draw_selection(self, shader, scale):
        index = self.session.active
        bounds = self.session.bounds.get(index)
        if not bounds:
            return
        view = self.area.spaces.active.region_3d
        points = [location_3d_to_region_2d(self.region, view, corner) for corner in bounds]
        if not all(point is not None for point in points):
            return
        left, right = min(p.x for p in points) - 6 * scale, max(p.x for p in points) + 6 * scale
        low, high = min(p.y for p in points) - 6 * scale, max(p.y for p in points) + 6 * scale
        length, edge = min(16 * scale, (right - left) * 0.18, (high - low) * 0.18), 2 * scale
        color = (0.96, 0.73, 0.37, 0.95) if index in self.session.locks else (0.42, 0.80, 0.95, 0.95)
        for x, dx in ((left, 1), (right, -1)):
            for y, dy in ((low, 1), (high, -1)):
                fill(shader, (min(x, x + dx * length), y, length, edge), color)
                fill(shader, (x, min(y, y + dy * length), edge, length), color)

    def modal(self, context, event):
        if self.session.closed:
            return {'CANCELLED'}
        if self.editing_lot:
            return {'PASS_THROUGH'}
        if event.type in NAVIGATION or event.type.startswith('NDOF_'):
            return {'PASS_THROUGH'}
        if event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        commands = {'ESC': "cancel", 'RET': "apply", 'NUMPAD_ENTER': "apply",
                    'R': "reroll", 'H': "roof", 'L': "lock", 'D': "drain", 'E': "edit"}
        command = commands.get(event.type)
        self.status = ""
        if event.type == 'V':
            self.session.set_viewport_lod(not self.session.viewport_lod)
            self.status = "Preview detail: Selected lot" if self.session.viewport_lod else "Preview detail: Full"
        if event.type == 'T':
            preset = self.session.cycle_time_of_day(context)
            self.status = f"Time of day: {preset.replace('_', ' ').title()}"
        if event.type == 'TAB':
            start = self.session.active if self.session.active is not None else -1
            self.session.select((start + 1) % len(self.session.lots))
            self.moving_drain = False
        if event.type == 'LEFTMOUSE':
            coord = (event.mouse_x - self.region.x, event.mouse_y - self.region.y)
            panel, buttons = self.overlay_layout()
            for key, (rect, _) in buttons.items():
                if self.contains(rect, coord):
                    command = key
                    break
            if command is None and not self.contains(panel, coord):
                self.pick(context, coord)
        if command == "cancel":
            if event.type == 'ESC' and self.moving_drain:
                self.moving_drain = False
                self.area.tag_redraw()
                return {'RUNNING_MODAL'}
            self.dispose()
            return {'CANCELLED'}
        try:
            if command == "apply":
                count = self.session.apply(context)
                self.dispose()
                self.report({'INFO'}, f"Applied {count} building candidates")
                return {'FINISHED'}
            if command in {"reroll", "roof"}:
                self.moving_drain = False
                count = self.session.refresh(context, roofs_only=command == "roof")
                if not count:
                    self.status = "No unlocked lots in this selection."
            if command == "lock":
                self.moving_drain = False
                if not self.session.toggle_lock():
                    self.status = "Choose a building before locking."
            if command == "drain":
                if self.session.active is None or self.session.active in self.session.locks:
                    self.status = "Choose an unlocked building before moving a drain."
                else:
                    self.moving_drain = not self.moving_drain
            if command == "edit":
                self.moving_drain = False
                if self.session.active is None or self.session.active in self.session.locks:
                    self.status = "Choose an unlocked building before editing."
                else:
                    bpy.ops.builderpro.edit_preview_lot('INVOKE_DEFAULT')
        except ValueError as error:
            self.status = str(error)
        self.area.tag_redraw()
        return {'RUNNING_MODAL'}

    @staticmethod
    def contains(rect, coord):
        x, y, w, h = rect
        return x <= coord[0] <= x + w and y <= coord[1] <= y + h

    def pick(self, context, coord):
        if not self.contains((0, 0, self.region.width, self.region.height), coord):
            return
        view = self.area.spaces.active.region_3d
        origin = region_2d_to_origin_3d(self.region, view, coord, clamp=10000)
        direction = region_2d_to_vector_3d(self.region, view, coord)
        hit, location, _, _, obj, _ = context.scene.ray_cast(context.evaluated_depsgraph_get(), origin, direction)
        if self.moving_drain:
            active = self.session.active
            chosen = self.session.objects.get(active) or self.session.lots[active].target
            if not hit or obj.original != chosen:
                self.status = "Click a wall of the selected building."
                return
            try:
                self.session.move_drain(context, location)
                self.moving_drain = False
            except ValueError as error:
                self.status = str(error)
            return
        if not hit or not self.session.pick(obj.original):
            self.session.select(None)

    def dispose(self):
        global ACTIVE_PREVIEW
        self.session.close()
        if self.handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self.handle, 'WINDOW')
            self.handle = None
        if ACTIVE_PREVIEW == self:
            ACTIVE_PREVIEW = None
        self.area.tag_redraw()

    def cancel(self, context):
        self.dispose()


class BUILDERPRO_OT_edit_preview_lot(bpy.types.Operator):
    bl_idname = "builderpro.edit_preview_lot"
    bl_label = "Edit Lot"
    bl_options = {'INTERNAL'}

    kind: EnumProperty(name="Building use", items=[
        ('HOUSE', "Town house", ""), ('SHOP', "Shop house", ""), ('APARTMENT', "Low-rise apartment", ""),
    ])
    period: EnumProperty(name="Period", items=ERAS)
    construction_method: EnumProperty(name="Construction method",items=METHOD_ITEMS)
    roof_dormer: BoolProperty(name="Roof dormer",default=False)
    built_in_garage: BoolProperty(name="Built-in garage",default=False)
    rooftop_penthouse: BoolProperty(name="Rooftop stair enclosure",default=False)
    renovated: BoolProperty(name="Renovated")
    floors: IntProperty(name="Floors", min=1, max=80, soft_max=12)
    street_finish: EnumProperty(name="Facade finish", items=[
        ('DEFAULT', "Standard", ""), ('PLASTER', "Plaster", ""), ('TIMBER', "Timber boards", ""),
        ('METAL', "Metal siding", ""), ('TILE', "Ceramic tile", ""), ('NAMAKO_KABE', "Namako plaster", ""),
        *((key,label,"") for key,label,*_ in CONSTRUCTION_FINISHES),
    ])
    style: EnumProperty(name="Roof form", items=[
        ('FLAT', "Flat", ""), ('GABLE', "Gable", ""), ('SHED', "Shed", ""), ('HIP', "Hip", ""),
        ('IRIMOYA', "Irimoya (Hip-and-Gable)", ""),
    ])
    roof_cover: EnumProperty(name="Roof covering", items=ROOF_COVERS)
    lower_roof_depth: FloatProperty(name="Lower roof depth (m)", min=0, max=4, default=0)
    lower_roof_side: IntProperty(name="Lower roof side", min=1, max=512, default=1)
    window_width: FloatProperty(name="Window width (m)", min=0.35, max=8, default=1.25)
    drainage: BoolProperty(name="Roof drainage")
    rafter_spacing: FloatProperty(name="Rafter spacing (m)", min=0, max=2, precision=3)
    purlin_spacing: FloatProperty(name="Purlin spacing (m)", min=0, max=5, default=1.8)
    roof_bearings: BoolProperty(name="Ridge, hip, valley and eave members", default=True)
    gutter_fall: FloatProperty(name="Gutter fall (mm/m)", min=1, max=5, default=3)
    gutter_span: FloatProperty(name="Gutter per outlet (m)", min=0, max=60, default=12)
    drain_supports: BoolProperty(name="Gutter and pipe brackets", default=True)
    gutter_profile: EnumProperty(name="Gutter profile", items=GUTTER_PROFILES, default='HALF_ROUND')
    ventilation_parts: BoolProperty(name="Ventilation fittings", default=False)
    outdoor_socket: BoolProperty(name="Outdoor double outlet", default=False)
    equipment_electric: BoolProperty(name="Electrical equipment", default=False)
    equipment_ac: BoolProperty(name="Air conditioner line covers", default=False)
    equipment_water: BoolProperty(name="Hot water, gas and exterior plumbing", default=False)
    equipment_entry: BoolProperty(name="Entrance and exterior fittings", default=False)
    equipment_antenna: BoolProperty(name="TV antenna", default=False)
    equipment_ventilation: BoolProperty(name="Floor-by-floor ventilation fittings", default=False)
    metal_coping: BoolProperty(name="Metal parapet coping", default=False)
    soffit_mode: EnumProperty(name="Soffit", items=SOFFIT_MODES, default='OPEN')
    rafter_cut: EnumProperty(name="Rafter tail cut", items=RAFTER_CUTS, default='PLUMB')
    rake_trim: BoolProperty(name="Rake board and edge flashing", default=False)
    ridge_vent: BoolProperty(name="Ridge ventilation", default=False)
    snow_guards: BoolProperty(name="Snow guards", default=False)
    ceramic_details: BoolProperty(name="Ceramic ridge ends and verge tiles", default=False)
    band_mode: EnumProperty(name="Facade band", items=BAND_MODES, default='LEGACY')
    porch_depth: FloatProperty(name="Entry landing depth (m)", min=0, max=3, default=0)
    deck_depth: FloatProperty(name="Deck depth (m)", min=0, max=5, default=0)
    deck_side: IntProperty(name="Deck footprint side", min=1, max=512, default=3)
    balcony_depth: FloatProperty(name="Second-floor balcony depth (m)", min=0,max=3,default=0)
    balcony_side: IntProperty(name="Balcony footprint side", min=1,max=512,default=1)
    balcony_style: EnumProperty(name="Balcony guard", items=BALCONY_STYLES, default='WALL_COPING')
    balcony_recess: BoolProperty(name="Recess balcony into facade", default=False)
    service_door_side: IntProperty(name="Service entrance side", min=0,max=512,default=0)
    window_style: EnumProperty(name="Window type", items=WINDOW_STYLES, default='SLIDING')
    entry_style: EnumProperty(name="Entry door", items=ENTRY_STYLES, default='SWING')
    foundation_projection: FloatProperty(name="Foundation projection (m)", min=-0.15, max=0.30)
    foundation_offset: FloatProperty(name="Foundation top offset (m)", min=-0.50, max=0)
    foundation_joint: EnumProperty(name="Foundation joint", items=FOUNDATION_JOINTS, default='PLAIN')
    lower_post_spacing: FloatProperty(name="Lower roof post spacing (m)", min=0, max=12)
    slant_enabled: BoolProperty(name="Apply slant-line setbacks", default=False)
    slant_mode: EnumProperty(name="Slant cut mode", items=slant_setbacks.SLANT_MODES, default='AUTO')
    road_slant_enabled: BoolProperty(name="Road slant line", default=True)
    road_width: FloatProperty(name="Front road width (m)", default=4.0, min=1.0, max=40.0)
    road_setback: FloatProperty(name="Road setback (m)", default=0.5, min=0.0, max=15.0)
    road_slant_slope: EnumProperty(name="Road slant ratio", items=slant_setbacks.ROAD_SLANT_SLOPES, default='1.25')
    north_slant_enabled: BoolProperty(name="North slant line", default=True)
    north_angle: FloatProperty(name="True north direction", subtype='ANGLE', default=0.0)
    north_base_height: EnumProperty(name="North zone base height", items=slant_setbacks.NORTH_BASE_HEIGHTS, default='5.0')
    north_slant_slope: FloatProperty(name="North slant ratio", default=1.25, min=0.5, max=2.5)
    north_boundary_offset: FloatProperty(name="North setback (m)", default=0.5, min=0.0, max=15.0)
    edge_bevel_normals: BoolProperty(name="Edge bevel & weighted normals", default=False)
    solar_panels: BoolProperty(name="Rooftop solar panels", default=False)
    storefront_details: BoolProperty(name="Storefront signage & awning", default=False)
    apartment_details: BoolProperty(name="Apartment stair & corridor", default=False)
    traditional_details: BoolProperty(name="Traditional brackets & engawa", default=False)
    site_kit: BoolProperty(name="Site wall, fence & carport kit", default=False)
    reno_repaint: BoolProperty(name="Renovation: exterior repaint", default=False)
    reno_aluminum_sash: BoolProperty(name="Renovation: aluminum sashes", default=False)
    reno_metal_roof: BoolProperty(name="Renovation: metal reroof", default=False)
    time_of_day: EnumProperty(name="Time of day", items=lighting.TIME_OF_DAY_ITEMS, default='DAY')
    interior_depth_mode: EnumProperty(name="Interior depth", items=lighting.INTERIOR_DEPTH_MODES, default='NONE')
    occupancy_rate: FloatProperty(name="Lit room occupancy", default=-1.0, min=-1.0, max=1.0)
    lighting_seed: IntProperty(name="Lighting seed", default=0, min=0)
    shutter_open_ratio: FloatProperty(name="Shutter open ratio", default=-1.0, min=-1.0, max=1.0)
    separate_shutters: BoolProperty(name="Separate shutter instances", default=False)
    restore_auto: BoolProperty(name="Return this lot to automatic settings", default=False)

    @classmethod
    def poll(cls, context):
        owner = ACTIVE_PREVIEW
        return bool(owner and context.area == owner.area
                    and owner.session.active is not None and owner.session.active not in owner.session.locks)

    def invoke(self, context, event):
        if ACTIVE_PREVIEW.editing_lot:
            return {'CANCELLED'}
        self.owner = ACTIVE_PREVIEW
        self.index = self.owner.session.active
        base = self.owner.session.lot_state(self.index)
        self.lot_name = base.lot.source.name
        self.pinned = len(base.lot_edits)
        for key in LOT_SETTING_KEYS:
            setattr(self, key, base.settings[key])
        self.kind, self.period, self.renovated = base.identity
        self.drainage = bool(base.settings["rain_gutters"] or base.settings["flat_roof_drains"])
        self.restore_auto = False
        self.initial = {key: getattr(self, key) for key in LOT_EDIT_KEYS}
        self.owner.editing_lot = True
        result = context.window_manager.invoke_props_dialog(self, width=640, title="Edit Lot",
                                                           confirm_text="Update preview")
        if result != {'RUNNING_MODAL'}:
            self.release()
        return result

    def draw(self, context):
        layout = self.layout
        layout.label(text=self.lot_name, icon='OUTLINER_OB_MESH')
        layout.label(text="Changed settings stay fixed when this lot is rerolled.")
        if self.pinned:
            layout.prop(self, "restore_auto")
        layout.use_property_split = True
        layout.use_property_decorate = False
        controls = layout.split(factor=0.46)
        controls.enabled = not self.restore_auto
        building = controls.box()
        building.label(text="Facade")
        for prop in ("kind", "construction_method","period", "renovated", "floors", "street_finish", "window_width", "ventilation_parts"):
            building.prop(self, prop)
        if self.construction_method=='HEAVY_STEEL_ALC':
            building.prop(self,'built_in_garage')
        building.prop(self, "outdoor_socket")
        equipment = building.box()
        equipment.label(text="Equipment")
        for name in (*CATEGORIES, "equipment_ventilation"):
            equipment.prop(self, name)
        if self.floors > 1:
            building.prop(self, "band_mode")
        if self.kind == 'HOUSE':
            building.prop(self, "porch_depth")
            building.prop(self, "deck_depth")
            if self.deck_depth:
                building.prop(self, "deck_side")
            if self.floors>1:
                building.prop(self,"balcony_depth")
                if self.balcony_depth:
                    for prop in ("balcony_side","balcony_style","balcony_recess"):
                        building.prop(self,prop)
        for prop in ("service_door_side","window_style","entry_style"):
            building.prop(self,prop)
        building.prop(self, "foundation_projection")
        building.prop(self, "foundation_offset")
        building.prop(self, "foundation_joint")
        building.prop(self, "slant_enabled")
        if self.slant_enabled:
            building.prop(self, "slant_mode")
        building.prop(self, "time_of_day")
        building.prop(self, "interior_depth_mode")
        if self.kind != self.initial["kind"] or self.period != self.initial["period"]:
            building.label(text="Other automatic settings will adapt to the new use or period.", icon='INFO')
        roof = controls.box()
        roof.label(text="Roof and drainage")
        roof.prop(self, "style")
        if self.style == 'FLAT':
            roof.prop(self, "metal_coping")
            roof.prop(self,"rooftop_penthouse")
        if self.style != 'FLAT' or self.lower_roof_depth > 0:
            roof.prop(self, "roof_cover")
            roof.prop(self, "soffit_mode")
            if self.style=='GABLE':
                roof.prop(self,'roof_dormer')
            for prop in ("rake_trim","ridge_vent","snow_guards"):
                roof.prop(self,prop)
            if self.roof_cover.startswith('KAWARA'):
                roof.prop(self,'ceramic_details')
            roof.prop(self, "rafter_spacing")
            if self.rafter_spacing:
                roof.prop(self, "purlin_spacing")
                roof.prop(self, "roof_bearings")
                roof.prop(self, "rafter_cut")
        roof.prop(self, "lower_roof_depth")
        if self.lower_roof_depth > 0:
            roof.prop(self, "lower_roof_side")
            roof.prop(self, "lower_post_spacing")
        roof.prop(self, "drainage")
        if self.drainage:
            roof.prop(self, "drain_supports")
            roof.prop(self,"gutter_profile")
        if self.drainage and (self.style != 'FLAT' or self.lower_roof_depth > 0):
            roof.prop(self, "gutter_fall")
            roof.prop(self, "gutter_span")

    def execute(self, context):
        try:
            if ACTIVE_PREVIEW != self.owner or self.owner.session.closed:
                return {'CANCELLED'}
            edits = {key: getattr(self, key) for key, value in self.initial.items() if getattr(self, key) != value}
            self.owner.session.edit_lot(context, self.index, edits, reset=self.restore_auto)
            self.owner.status = "Lot returned to automatic settings." if self.restore_auto else ""
            return {'FINISHED'}
        except ValueError as error:
            self.owner.status = str(error)
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        finally:
            self.release()

    def cancel(self, context):
        self.release()

    def release(self):
        if ACTIVE_PREVIEW == self.owner:
            self.owner.editing_lot = False
            self.owner.area.tag_redraw()


class BUILDERPRO_PT_launch(bpy.types.Panel):
    bl_label = "BuilderPro"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BuilderPro"

    bl_options = {'HIDE_HEADER'}

    def draw(self, context):
        pass


def object_menu(self, context):
    self.layout.separator()
    self.layout.operator("builderpro.generate", text="BuilderPro · Configure Building", icon='MESH_CUBE')
    self.layout.operator("builderpro.assembly_preview", text="BuilderPro · Edit Assembly Preview", icon='MOD_BUILD')
    self.layout.operator("builderpro.open", text="BuilderPro · Preview District", icon='MOD_BUILD')


@persistent
def close_before_file_change(_):
    from .assembly_preview import stop_assembly
    from . import inspector

    inspector.REPORTS.clear()
    stop_assembly(bpy.context)
    if ACTIVE_PREVIEW is not None:
        ACTIVE_PREVIEW.dispose()


CLASSES = (BUILDERPRO_OT_open, BUILDERPRO_OT_preview_district, BUILDERPRO_OT_edit_preview_lot,
           BUILDERPRO_PT_launch, *workspace.CLASSES, *inspector.PANEL_CLASSES)


def register():
    from .assembly_preview import (BUILDERPRO_OT_assembly_preview, BUILDERPRO_OT_finish_assembly,
                                   assembly_depsgraph_update, invalidate_assembly, suspend_assembly_for_undo)

    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.utils.register_class(BUILDERPRO_OT_assembly_preview)
    bpy.utils.register_class(BUILDERPRO_OT_finish_assembly)
    bpy.app.handlers.depsgraph_update_post.append(assembly_depsgraph_update)
    bpy.app.handlers.undo_pre.append(suspend_assembly_for_undo)
    bpy.app.handlers.redo_pre.append(suspend_assembly_for_undo)
    bpy.app.handlers.undo_post.append(invalidate_assembly)
    bpy.app.handlers.redo_post.append(invalidate_assembly)
    bpy.app.handlers.load_pre.append(close_before_file_change)
    bpy.app.handlers.save_pre.append(close_before_file_change)
    bpy.types.VIEW3D_MT_object.append(object_menu)


def unregister():
    from .assembly_preview import (BUILDERPRO_OT_assembly_preview, BUILDERPRO_OT_finish_assembly,
                                   assembly_depsgraph_update, invalidate_assembly, suspend_assembly_for_undo)

    close_before_file_change(None)
    bpy.app.handlers.redo_post.remove(invalidate_assembly)
    bpy.app.handlers.undo_post.remove(invalidate_assembly)
    bpy.app.handlers.redo_pre.remove(suspend_assembly_for_undo)
    bpy.app.handlers.undo_pre.remove(suspend_assembly_for_undo)
    bpy.app.handlers.depsgraph_update_post.remove(assembly_depsgraph_update)
    bpy.utils.unregister_class(BUILDERPRO_OT_finish_assembly)
    bpy.utils.unregister_class(BUILDERPRO_OT_assembly_preview)
    bpy.types.VIEW3D_MT_object.remove(object_menu)
    bpy.app.handlers.save_pre.remove(close_before_file_change)
    bpy.app.handlers.load_pre.remove(close_before_file_change)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
