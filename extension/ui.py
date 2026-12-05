"""BuilderPro's input dialog and interactive viewport preview."""

import blf
import bpy
import gpu
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty
from bpy_extras.view3d_utils import location_3d_to_region_2d, region_2d_to_origin_3d, region_2d_to_vector_3d
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from .district import LOT_EDIT_KEYS, LOT_SETTING_KEYS, TOWNSCAPES
from .migration import auto_building_modifier
from .preview import DistrictPreview


ERAS = (('MIXED', "Showa and Heisei", "Mix the two periods"),
        ('SHOWA', "Showa", "Showa-era inspired"),
        ('HEISEI', "Heisei", "Heisei-era inspired"))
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

    era: EnumProperty(name="Period", items=ERAS)
    townscape: EnumProperty(name="Townscape", items=TOWNSCAPES)
    seed: IntProperty(name="Seed", min=0, default=0)
    houses: IntProperty(name="Houses", min=0, max=100, soft_max=10, default=6)
    shops: IntProperty(name="Shop houses", min=0, max=100, soft_max=10, default=2)
    apartments: IntProperty(name="Apartments", min=0, max=100, soft_max=10, default=2)
    keep_existing: BoolProperty(name="Start from existing designs", default=True)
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
                         "street_width"):
                block.prop(self, prop)
        else:
            layout.label(text=f"{selection} selected footprint or building meshes", icon='OUTLINER_OB_MESH')
        layout.prop(self, "era")
        layout.prop(self, "townscape")
        layout.prop(self, "seed")
        if self.layout_source == 'SELECTED' and getattr(self, 'existing_count', 0):
            layout.prop(self, "keep_existing")
        mix = layout.box()
        mix.label(text="Building mix")
        column = mix.column(align=True)
        for prop in ("houses", "shops", "apartments"):
            column.prop(self, prop, slider=True)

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
                                                            keep_existing=self.keep_existing, street_count=street_count,
                                                            street_both=self.street_both, street_varied=self.street_varied,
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

    era: EnumProperty(items=ERAS)
    townscape: EnumProperty(items=TOWNSCAPES)
    seed: IntProperty(min=0, default=0)
    houses: IntProperty(min=0, default=6)
    shops: IntProperty(min=0, default=2)
    apartments: IntProperty(min=0, default=2)
    keep_existing: BoolProperty(default=False)
    street_count: IntProperty(min=0, max=50)
    street_both: BoolProperty(default=True)
    street_varied: BoolProperty(default=True)
    street_dimensions: FloatVectorProperty(size=4, default=(8, 7, 2.5, 10))

    @classmethod
    def poll(cls, context):
        return (context.area is not None and context.area.type == 'VIEW_3D'
                and context.region is not None and context.region.type == 'WINDOW'
                and context.collection is not None and context.mode == 'OBJECT')

    def invoke(self, context, event):
        global ACTIVE_PREVIEW
        if ACTIVE_PREVIEW is not None:
            self.report({'WARNING'}, "A BuilderPro preview is already open")
            return {'CANCELLED'}
        try:
            street = (self.street_count, *self.street_dimensions, self.street_both,
                      self.street_varied) if self.street_count else None
            self.session = DistrictPreview(context, self.seed, self.era, (self.houses, self.shops, self.apartments),
                                           self.townscape, self.keep_existing, street)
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
            text(summary, x + 13 * scale, y + 81 * scale, 12 * scale, muted)
            selected = self.session.active
            if selected is None:
                description = "Click a building or press Tab to select a lot."
            else:
                lot = self.session.lots[selected]
                draft = self.session.lot_state(selected)
                kind = draft.identity[0].title()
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
        if index is None:
            return
        obj = self.session.objects.get(index) or self.session.lots[index].target
        if obj is None:
            return
        evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        view = self.area.spaces.active.region_3d
        points = [location_3d_to_region_2d(self.region, view, evaluated.matrix_world @ Vector(corner))
                  for corner in evaluated.bound_box]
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
    period: EnumProperty(name="Period", items=ERAS[1:])
    renovated: BoolProperty(name="Renovated")
    floors: IntProperty(name="Floors", min=1, max=80, soft_max=12)
    street_finish: EnumProperty(name="Facade finish", items=[
        ('DEFAULT', "Standard", ""), ('PLASTER', "Plaster", ""), ('TIMBER', "Timber boards", ""),
        ('METAL', "Metal siding", ""), ('TILE', "Ceramic tile", ""),
    ])
    style: EnumProperty(name="Roof form", items=[
        ('FLAT', "Flat", ""), ('GABLE', "Gable", ""), ('SHED', "Shed", ""), ('HIP', "Hip", ""),
    ])
    roof_cover: EnumProperty(name="Roof covering", items=[
        ('DEFAULT', "Plain roof", ""), ('KAWARA_IBUSHI', "Silver-grey Japanese tile", ""),
        ('KAWARA_GLAZE', "Glazed Japanese tile", ""), ('METAL', "Standing seam metal", ""),
    ])
    lower_roof_depth: FloatProperty(name="Lower roof depth (m)", min=0, max=4, default=0)
    lower_roof_side: IntProperty(name="Lower roof side", min=1, max=512, default=1)
    window_width: FloatProperty(name="Window width (m)", min=0.35, max=8, default=1.25)
    drainage: BoolProperty(name="Roof drainage")
    rafter_spacing: FloatProperty(name="Rafter spacing (m)", min=0, max=2, precision=3)
    purlin_spacing: FloatProperty(name="Purlin spacing (m)", min=0, max=5, default=1.8)
    roof_bearings: BoolProperty(name="Ridge and eave beams", default=True)
    gutter_fall: FloatProperty(name="Gutter fall (mm/m)", min=1, max=5, default=3)
    gutter_span: FloatProperty(name="Gutter per outlet (m)", min=0, max=60, default=12)
    drain_supports: BoolProperty(name="Gutter and pipe brackets", default=True)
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
        for prop in ("kind", "period", "renovated", "floors", "street_finish", "window_width"):
            building.prop(self, prop)
        if self.kind != self.initial["kind"] or self.period != self.initial["period"]:
            building.label(text="Other automatic settings will adapt to the new use or period.", icon='INFO')
        roof = controls.box()
        roof.label(text="Roof and drainage")
        roof.prop(self, "style")
        if self.style != 'FLAT' or self.lower_roof_depth > 0:
            roof.prop(self, "roof_cover")
            roof.prop(self, "rafter_spacing")
            if self.rafter_spacing:
                roof.prop(self, "purlin_spacing")
                roof.prop(self, "roof_bearings")
        roof.prop(self, "lower_roof_depth")
        if self.lower_roof_depth > 0:
            roof.prop(self, "lower_roof_side")
        roof.prop(self, "drainage")
        if self.drainage:
            roof.prop(self, "drain_supports")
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

    def draw(self, context):
        from .wall_layout import BUILDERPRO_OT_wall_layout

        row = self.layout.row()
        row.scale_y = 1.4
        row.operator("builderpro.open", icon='MOD_BUILD')
        self.layout.operator("builderpro.make_footprint", text="Create footprint", icon='ADD')
        if context.object is not None and auto_building_modifier(context.object) is not None:
            self.layout.operator("builderpro.migrate_auto_building", text="Migrate Auto-Building", icon='IMPORT')
        if BUILDERPRO_OT_wall_layout.poll(context):
            self.layout.operator("builderpro.wall_layout", text="Wall slot layout", icon='MOD_ARRAY')


@persistent
def close_before_file_change(_):
    if ACTIVE_PREVIEW is not None:
        ACTIVE_PREVIEW.dispose()


CLASSES = (BUILDERPRO_OT_open, BUILDERPRO_OT_preview_district, BUILDERPRO_OT_edit_preview_lot,
           BUILDERPRO_PT_launch)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.app.handlers.load_pre.append(close_before_file_change)
    bpy.app.handlers.save_pre.append(close_before_file_change)


def unregister():
    close_before_file_change(None)
    bpy.app.handlers.save_pre.remove(close_before_file_change)
    bpy.app.handlers.load_pre.remove(close_before_file_change)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
