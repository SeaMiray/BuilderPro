"""BuilderPro Blender operators."""

from dataclasses import dataclass
from math import isclose, radians

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, IntVectorProperty, StringProperty
from mathutils import Matrix, Vector

from . import (assembly_transfer, auto_massing, edge_modules, equipment_kits, export_bake, facade_kits,
               foundations, inspector, kit_library, lighting, migration, modules, roof_kits, slant_setbacks,
               starter_templates, translations, wall_layout, wall_roles)
from .building_ui import SECTIONS, draw_building_settings, draw_method_mix
from .balconies import BALCONY_STYLES
from . import construction_facades
from .construction_methods import (DISTRICT_ERAS, EQUIPMENT_SETTINGS, ERAS, METHOD_ITEMS, METHOD_MIXES,
                                   MIX_WEIGHTS, PROFILES, defaults_for)
from .cutters import WallDepth, apply_cuts, marker_faces, read_cutter, wall_cutter
from .district import LOT_EDIT_KEYS, ROOF_KEYS, TOWNSCAPES, apply_lot_edits, recipe
from .drainage import GUTTER_PROFILES
from .facade_bands import BAND_MODES
from .geometry import FACADE_DETAIL_SLOT, FOUNDATION_JOINTS, HORIZONTAL_SLOT, VERTICAL_SLOT, WINDOW_MODULE_MODES, generate
from .facade_kits import ENTRY_STYLES, RAFTER_CUTS, WINDOW_STYLES
from .roof_kits import ROOF_COVERS
from .partitions import SHELL_PARTITION_SETTINGS
from .shell import DRESSING_SLOTS, generate_shell, is_shell
from .soffit import SOFFIT_MODES
from .supports import SHELL_SUPPORT_SETTINGS
from .wall_variants import read_wall_candidates
from .warping import collection_bounds_points, collection_parts, wall_collection_transform, wall_helper_transform


from .materials import CONSTRUCTION_FINISHES, FINISHES, PALETTE, material, wall_finish
from .pipeline import (PROFILE_OVERRIDES, VERSION, BuildStage, DistrictDraft, DistrictLot, DistrictStage,
                       apply_build, apply_district_draft, apply_profile_defaults, build_mesh, build_uv_map,
                       building_source, builtin_module, capture_profile_edits, create_footprint, district_base,
                       district_detail, district_lots, failed_outlets, footprint_module_slots, footprint_settings,
                       generate_from_footprint, generation_defaults, keep_profile_overrides, preview_profile_defaults,
                       profile_fields, read_outline, replace_build_geometry, report_build_warnings, select,
                       stored_lot_edits, wall_part_geometry)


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


class BUILDERPRO_OT_generate(bpy.types.Operator):
    bl_idname = "builderpro.generate"
    bl_label = "BuilderPro: Generate or Update Building"
    bl_options = {'REGISTER', 'UNDO'}

    construction_method: EnumProperty(name="Construction method",items=METHOD_ITEMS,update=preview_profile_defaults)
    era: EnumProperty(name="Period",items=ERAS,default='HEISEI',update=preview_profile_defaults)
    roof_dormer: BoolProperty(name="Roof dormer",default=False)
    built_in_garage: BoolProperty(name="Built-in garage",default=False)
    rooftop_penthouse: BoolProperty(name="Rooftop stair enclosure",default=False)
    floors: IntProperty(name="Floors", default=2, min=1, max=80)
    height: FloatProperty(name="Floor height (m)", default=2.9, min=2.0, max=15.0)
    bay_width: FloatProperty(name="Bay spacing (m)", default=2.7, min=0.8, max=20.0)
    window_width: FloatProperty(name="Window width (m)", default=1.25, min=0.35, max=8.0)
    window_setback: FloatProperty(name="Window setback (m)", default=0.15, min=0, max=1.5)
    cut_wall_thickness: FloatProperty(name="Solid-cut wall thickness (m)", default=0.18,
                                      min=0.025, max=1.5)
    style: EnumProperty(name="Roof", items=[
        ('FLAT', "Flat", ""), ('GABLE', "Gable", ""), ('SHED', "Shed", ""), ('HIP', "Hip", ""),
        ('IRIMOYA', "Irimoya (Hip-and-Gable)", ""),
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
    gutter_profile: EnumProperty(name="Gutter profile", items=GUTTER_PROFILES, default='HALF_ROUND')
    ventilation_parts: BoolProperty(name="Ventilation fittings", default=False,
                                     description="Place a wall hood, gable louvers and foundation grilles where they fit")
    soffit_mode: EnumProperty(name="Soffit", items=SOFFIT_MODES, default='OPEN')
    rafter_cut: EnumProperty(name="Rafter tail cut", items=RAFTER_CUTS, default='PLUMB')
    rake_trim: BoolProperty(name="Rake board and edge flashing", default=False)
    ridge_vent: BoolProperty(name="Ridge ventilation", default=False)
    snow_guards: BoolProperty(name="Snow guards", default=False)
    ceramic_details: BoolProperty(name="Ceramic ridge ends and verge tiles", default=False)
    rafter_spacing: FloatProperty(name="Rafter spacing (m)", default=0, min=0, max=2, precision=3,
                                 description="Maximum spacing across the roof slope. Zero disables rafters")
    purlin_spacing: FloatProperty(name="Purlin spacing (m)", default=1.8, min=0, max=5,
                                 description="Maximum horizontal spacing of the supports below rafters. Zero disables purlins")
    roof_bearings: BoolProperty(name="Ridge, hip, valley and eave members", default=True,
                                description="Place timbers at roof joints and on the walls that carry the rafters")
    flat_roof_drains: BoolProperty(name="Flat roof outlet", default=False,
                                  description="Install a scupper and downpipe on a clear facade")
    foundation: FloatProperty(name="Foundation (m)", default=0.22, min=0, max=4)
    foundation_projection: FloatProperty(name="Foundation projection (m)", default=0, min=-0.15, max=0.30,
                                         description="Distance from the exterior wall plane to the foundation face")
    foundation_offset: FloatProperty(name="Foundation top offset (m)", default=0, min=-0.50, max=0,
                                     description="Lower the foundation shoulder while connecting it to the wall base")
    foundation_joint: EnumProperty(name="Foundation joint", items=FOUNDATION_JOINTS, default='PLAIN')
    foundation_stepped: BoolProperty(name="Stepped / sloped foundation", default=False,
                                     description="Allow multi-height or sloping foundation boundary loops")
    terrain_object: StringProperty(name="Terrain mesh", default="",
                                   description="Optional terrain mesh to project foundations and supports onto")
    terrain_embed: FloatProperty(name="Terrain embed depth (m)", default=0.25, min=0.0, max=3.0)
    auto_overhang_supports: BoolProperty(name="Automatic overhang supports", default=False,
                                         description="Place posts and footings under overhanging upper volumes")
    use_evaluated_source: BoolProperty(name="Use evaluated mesh", default=False,
                                       description="Evaluate source modifiers (Mirror, Array, Bevel) before building")
    lower_post_spacing: FloatProperty(name="Lower roof post spacing (m)", default=0, min=0, max=12,
                                      soft_min=0.6, description="Target span between support posts. Zero keeps two posts")
    shell_support_width: FloatProperty(name="Support width (m)", default=0.11, min=0.01, max=4, precision=3)
    shell_support_depth: FloatProperty(name="Support depth (m)", default=0.11, min=0.01, max=4, precision=3)
    shell_support_spacing: FloatProperty(name="Support row spacing (m)", default=2, min=0.25, max=30)
    shell_support_footing: FloatProperty(name="Support footing height (m)", default=0, min=0, max=2)
    shell_support_imported_size: BoolProperty(name="Use imported support sizes", default=True)
    floor_slabs: BoolProperty(name="Floor slabs", default=True)
    parapet: FloatProperty(name="Flat roof parapet (m)", default=0.0, min=0, max=2)
    metal_coping: BoolProperty(name="Metal parapet coping", default=False,
                              description="Cap the top of a flat roof parapet with folded metal")
    outdoor_socket: BoolProperty(name="Outdoor double outlet", default=False,
                                description="Fit a weatherproof outlet to a clear ground-floor wall")
    equipment_electric: BoolProperty(name="Electrical equipment", default=False)
    equipment_ac: BoolProperty(name="Air conditioner line covers", default=False)
    equipment_water: BoolProperty(name="Hot water, gas and exterior plumbing", default=False)
    equipment_entry: BoolProperty(name="Entrance and exterior fittings", default=False)
    equipment_antenna: BoolProperty(name="TV antenna", default=False)
    equipment_ventilation: BoolProperty(name="Floor-by-floor ventilation fittings", default=False)
    band_mode: EnumProperty(name="Facade band", items=BAND_MODES, default='LEGACY')
    porch_depth: FloatProperty(name="Entry landing depth (m)", default=0, min=0, max=3,
                               description="Sized for a house entrance. Set 0 for the original doorstep")
    deck_depth: FloatProperty(name="Deck depth (m)", default=0, min=0, max=5,
                              description="Deck in front of the selected side. Set 0 to hide")
    deck_side: IntProperty(name="Deck footprint side", default=3, min=1, max=512)
    balcony_depth: FloatProperty(name="Second-floor balcony depth (m)", min=0,max=3,default=0)
    balcony_side: IntProperty(name="Balcony footprint side", min=1,max=512,default=1)
    balcony_style: EnumProperty(name="Balcony guard", items=BALCONY_STYLES, default='WALL_COPING')
    balcony_recess: BoolProperty(name="Recess balcony into facade", default=False)
    service_door_side: IntProperty(name="Service entrance side", min=0,max=512,default=0,
                                   description="Choose a side or rear edge. Zero disables the service door")
    window_style: EnumProperty(name="Window type", items=WINDOW_STYLES, default='SLIDING')
    entry_style: EnumProperty(name="Entry door", items=ENTRY_STYLES, default='SWING')
    trim: FloatProperty(name="Floor band height (m)", default=0.0, min=0, max=0.4)
    corner_posts: FloatProperty(name="Corner post width (m)", default=0.0, min=0, max=0.6)
    tile_spacing: FloatProperty(name="Roof tile spacing (m)", default=0.34, min=0.08, max=3)
    tile_row_spacing: FloatProperty(name="Roof tile course spacing (m)", default=0.30, min=0.08, max=3)
    tile_stagger: FloatProperty(name="Tile course stagger", default=0.0, min=0.0, max=1.0, subtype='FACTOR')
    tile_chaos_pos: FloatProperty(name="Tile position jitter (m)", default=0.0, min=0.0, max=0.10, precision=3)
    tile_chaos_rot: FloatProperty(name="Tile rotation jitter", subtype='ANGLE', default=0.0, min=0.0, max=0.35)
    tile_chaos_scale: FloatProperty(name="Tile scale jitter", default=0.0, min=0.0, max=0.30, subtype='FACTOR')
    authored_eave_extend: FloatProperty(name="Extend authored eaves (m)", default=0.0, min=0.0, max=2.0, precision=3)
    detail_spacing: FloatProperty(name="Roof and interior detail spacing (m)", default=3, min=0.5, max=30)
    seed: IntProperty(name="Detail seed", default=0, min=0)
    partition_spacing: FloatProperty(name="Interior partition spacing (m)", default=0, min=0, max=30,
                                     description="Zero disables partitions")
    partition_thickness: FloatProperty(name="Partition thickness (m)", default=0.10, min=0.01, max=1,
                                       precision=3)
    partition_door_width: FloatProperty(name="Interior doorway width (m)", default=0.90, min=0.15, max=5,
                                       precision=3)
    partition_door_height: FloatProperty(name="Interior doorway height (m)", default=2.10, min=0.30, max=6,
                                        precision=3)
    partition_imported_dimensions: BoolProperty(name="Use imported partition dimensions", default=True,
                                               description="Use measured heights and thicknesses on imported guides")
    auto_interior: BoolProperty(name="Extract interior floors", default=False,
                                description="Create interior floors from a closed shell at the configured storey heights")
    interior_slab_thickness: FloatProperty(name="Interior floor thickness (m)", default=0.12, min=0.02, max=0.40)
    interior_density_min: FloatProperty(name="Minimum furniture density", subtype='FACTOR', default=1, min=0, max=1)
    interior_density_max: FloatProperty(name="Maximum furniture density", subtype='FACTOR', default=1, min=0, max=1)
    interior_seed: IntProperty(name="Furniture seed", default=0, min=0)
    interior_detail_spacing: FloatProperty(name="Interior module spacing (m)", default=0, min=0, max=30,
                                          description="Zero uses the shared detail spacing")
    interior_pick_variants: BoolProperty(name="Pick one interior variant", default=False,
                                         description="Choose a single child from the collection for each interior placement")
    interior_wall_thickness: FloatProperty(name="Interior wall lining (m)", default=0.0, min=0.0, max=0.5, precision=3)
    partition_grid_2d: BoolProperty(name="2D room grid with doors", default=False,
                                    description="Generate crossing interior room partitions with auto doorways")
    interior_allow_open_shell: BoolProperty(name="Slice open / non-manifold shell", default=False,
                                            description="Extract interior floor contours from open shells")
    interior_random_rot: BoolProperty(name="Random furniture rotation", default=False)
    interior_jitter: FloatProperty(name="Furniture position jitter (m)", default=0.0, min=0.0, max=1.0)
    interior_stairs: BoolProperty(name="Interior stairwell & stairs", default=False,
                                  description="Add upper floor stairwell cutouts and flights of stairs")
    fit_windows: BoolProperty(name="Fit window modules", default=False,
                              description="Scale window width and height to the opening while preserving depth")
    custom_window_mode: EnumProperty(name="Custom wall parts", items=WINDOW_MODULE_MODES)
    conform_wall_parts: BoolProperty(name="Conform modules to warped walls", default=True,
                                     description="Bend parts across tagged non-planar wall quads")
    frontage: EnumProperty(name="Street frontage", items=[
        ('NONE', "Standard", ""), ('HOUSE', "Town house", ""), ('SHOP', "Shop house", ""),
        ('APARTMENT', "Low-rise apartment", ""),
    ])
    street_finish: EnumProperty(name="Facade finish", items=[
        ('DEFAULT', "Standard", ""), ('PLASTER', "Plaster", ""), ('TIMBER', "Timber boards", ""),
        ('METAL', "Metal siding", ""), ('TILE', "Ceramic tile", ""), ('NAMAKO_KABE', "Namako plaster", ""),
        *((key,label,"") for key,label,*_ in CONSTRUCTION_FINISHES),
    ])
    era_details: EnumProperty(name="Facade fittings", items=[
        ('NONE', "No fittings", ""), ('SHOWA', "Showa-inspired", ""), ('HEISEI', "Heisei-inspired", ""),
        ('REIWA', "Reiwa-inspired", ""),
    ])
    preset_overrides: StringProperty(options={'HIDDEN'})
    street_style: EnumProperty(name="Frontage style", items=TOWNSCAPES)
    multi_ridge_gable: BoolProperty(name="Multi-ridge intersecting gable", default=False,
                                      description="Build intersecting gable wings and valleys on L/T/U footprints")
    gable_end_first: BoolProperty(name="Gable end faces street", default=False)
    roof_cover: EnumProperty(name="Roof covering", items=ROOF_COVERS)
    slant_enabled: BoolProperty(name="Apply slant-line setbacks", default=False,
                                description="Clip upper stories/roof under Building Standards Act road & north slant lines")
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
    time_of_day: EnumProperty(name="Time of day", items=lighting.TIME_OF_DAY_ITEMS, default='DAY')
    interior_depth_mode: EnumProperty(name="Interior depth", items=lighting.INTERIOR_DEPTH_MODES, default='NONE')
    occupancy_rate: FloatProperty(name="Lit room occupancy", default=-1.0, min=-1.0, max=1.0,
                                  description="Negative uses the time-of-day preset occupancy")
    lighting_seed: IntProperty(name="Lighting seed", default=0, min=0)
    shutter_open_ratio: FloatProperty(name="Shutter open ratio", default=-1.0, min=-1.0, max=1.0,
                                      description="Negative follows the time-of-day preset")
    separate_shutters: BoolProperty(name="Separate shutter instances", default=False,
                                    description="Output shutters as separable Geometry Nodes instances")
    edge_bevel_normals: BoolProperty(name="Edge bevel & weighted normals", default=False,
                                     description="Add non-destructive edge bevel & weighted normal modifiers")
    solar_panels: BoolProperty(name="Rooftop solar panels", default=False)
    storefront_details: BoolProperty(name="Storefront signage & awning", default=False)
    apartment_details: BoolProperty(name="Apartment stair & corridor", default=False)
    traditional_details: BoolProperty(name="Traditional brackets & engawa", default=False)
    site_kit: BoolProperty(name="Site wall, fence & carport kit", default=False)
    reno_repaint: BoolProperty(name="Renovation: exterior repaint", default=False)
    reno_aluminum_sash: BoolProperty(name="Renovation: aluminum sashes", default=False)
    reno_metal_roof: BoolProperty(name="Renovation: metal reroof", default=False)

    section: EnumProperty(name="Settings", items=SECTIONS, options={'SKIP_SAVE'})
    setting_names = tuple(key for key in __annotations__ if key != "section")

    @classmethod
    def poll(cls, context):
        from .assembly_preview import active_for_object

        obj = context.object
        return (obj is not None and obj.type == 'MESH'
                and (context.mode == 'OBJECT' or active_for_object(obj) is not None))

    def load_settings(self, saved):
        for key in self.setting_names:
            if key in saved and not self.properties.is_property_set(key, ghost=False):
                setattr(self, key, saved[key])

    def build_context(self, context):
        from .assembly_preview import active_for_object

        preview = active_for_object(context.object)
        if preview is not None:
            return preview.source, preview.target, preview
        return (*building_source(context), None)

    def invoke(self, context, event):
        if bpy.app.background or context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)
        try:
            source, target, preview = self.build_context(context)
            if not is_shell(source) and len(source.data.polygons) != 1:
                raise ValueError("Select a single-face footprint or a shell with tagged faces")
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        saved = preview.settings if preview else target.get("builderpro_settings", {}) if target is not None else {}
        self.load_settings(saved)
        self._preview_session = preview
        self._initial_preview_settings = preview.settings.copy() if preview is not None else None
        self._profile_identity = self.construction_method, self.era
        self._profile_fields = profile_fields(self)
        self._profile_dialog = True
        verb = "Update" if target is not None else "Create"
        if preview is not None:
            return context.window_manager.invoke_props_dialog(self, width=600, title="BuilderPro · Configure Preview",
                                                              confirm_text="Keep preview settings")
        return context.window_manager.invoke_props_dialog(self, width=600, title=f"BuilderPro · {verb} Building",
                                                          confirm_text=f"{verb} building")

    def check(self, context):
        capture_profile_edits(self)
        preview = getattr(self, "_preview_session", None)
        if preview is not None and not preview.closed:
            preview.configure_building({key: getattr(self, key) for key in self.setting_names})
        return True

    def cancel(self, context):
        preview = getattr(self, "_preview_session", None)
        if preview is not None and not preview.closed:
            preview.configure_building(self._initial_preview_settings)

    def draw(self, context):
        try:
            source, target, _ = self.build_context(context)
        except ValueError as error:
            self.layout.label(text=str(error), icon='ERROR')
            return
        draw_building_settings(self, self.layout, source, target is not None)

    def execute(self, context):
        try:
            source, target, preview = self.build_context(context)
            requested = {key:getattr(self,key) for key in self.setting_names
                         if self.properties.is_property_set(key,ghost=False)}
            old = preview.settings if preview is not None else target.get("builderpro_settings", {}) if target is not None else {}
            self.load_settings(old)
            if getattr(self, '_profile_dialog', False):
                capture_profile_edits(self)
            else:
                keep_profile_overrides(self, requested)
            settings = {key: getattr(self, key) for key in self.setting_names}
            method, era = settings["construction_method"],settings["era"]
            changed = method!=old.get("construction_method","AUTO") or era!=old.get("era","HEISEI")
            if changed and not getattr(self,'_profile_dialog',False):
                apply_profile_defaults(self, old, requested)
                settings = {key:getattr(self,key) for key in self.setting_names}
            if preview is not None:
                preview.configure_building(settings)
                return {'FINISHED'}
            context.view_layer.update()
            prepared = build_mesh(context, source, settings, modules.collections(source, target),
                                  drain_overrides=(target or source).get("builderpro_drain_overrides"))
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        select(context, apply_build(context.collection, source, settings, prepared, target))
        report_build_warnings(self, prepared[1])
        return {'FINISHED'}


class BUILDERPRO_OT_generate_district(bpy.types.Operator):
    bl_idname = "builderpro.generate_district"
    bl_label = "BuilderPro: Generate District"
    bl_options = {'REGISTER', 'UNDO'}

    seed: IntProperty(name="District seed", default=0, min=0)
    townscape: EnumProperty(name="Townscape", items=TOWNSCAPES)
    era: EnumProperty(name="Era", items=DISTRICT_ERAS)
    construction_mix: EnumProperty(name="Construction mix",items=METHOD_MIXES,default='LEGACY')
    method_weights: IntVectorProperty(name="Construction weights",size=6,min=0,max=100,default=MIX_WEIGHTS)
    houses: IntProperty(name="House weight", default=6, min=0, max=100)
    shops: IntProperty(name="Shop house weight", default=2, min=0, max=100)
    apartments: IntProperty(name="Apartment weight", default=2, min=0, max=100)
    roofs_only: BoolProperty(name="Regenerate roofs only", default=False,
                             description="Change roof settings on existing district buildings")
    slant_enabled: BoolProperty(name="Apply slant-line setbacks", default=False,
                                description="Apply shared true-north and road slant setbacks across the district")
    north_angle: FloatProperty(name="True north direction", subtype='ANGLE', default=0.0)

    @classmethod
    def poll(cls, context):
        return (context.mode == 'OBJECT' and context.collection is not None and context.collection.is_editable
                and any(obj.type == 'MESH' for obj in context.selected_objects))

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self,width=480,confirm_text='Generate district')

    def draw(self, context):
        layout=self.layout
        layout.use_property_split=True
        for key in ('seed','era','townscape','houses','shops','apartments','roofs_only','slant_enabled'):
            layout.prop(self,key)
        if self.slant_enabled:
            layout.prop(self, 'north_angle')
        draw_method_mix(layout,self)

    def execute(self, context):
        weights = (self.houses, self.shops, self.apartments)
        method_weights = tuple(self.method_weights) if self.construction_mix=='MIXED' else None
        if method_weights is not None and not any(method_weights):
            self.report({'ERROR'}, "Set a positive weight for at least one construction method")
            return {'CANCELLED'}
        if not any(weights) and not self.roofs_only:
            self.report({'ERROR'}, "Set a positive weight for at least one building type")
            return {'CANCELLED'}
        district_overrides = ({"slant_enabled": True, "north_angle": self.north_angle}
                              if self.slant_enabled else None)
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
                                            townscape=self.townscape, method_weights=method_weights,
                                            district_overrides=district_overrides))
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
        footprint_sides = source and (not is_shell(source) or context.object.data.get('builderpro_footprint_drain_sides'))
        self.layout.prop(self, "side", text="Footprint side" if footprint_sides else "Roof edge index + 1")
        if footprint_sides:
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
        footprint_sides = not is_shell(source) or target.data.get('builderpro_footprint_drain_sides')
        side = (f"A{self.side}" if self.lower_roof else str(self.side)) if footprint_sides else f"E{self.side}"
        settings = generation_defaults() | dict(target["builderpro_settings"])
        current = target.get("builderpro_drain_overrides", {})
        overrides = dict(current)
        if self.automatic:
            overrides.pop(side, None)
        else:
            if footprint_sides and not self.lower_roof and settings["style"] == 'FLAT':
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

    bake_mode: EnumProperty(
        name="Bake mode",
        items=(('SINGLE_MESH', "Single Mesh", "Realize everything into one combined editable mesh"),
               ('INSTANCED_HIERARCHY', "Instanced Hierarchy", "Preserve shared linked mesh datablocks for game export")),
        default='SINGLE_MESH',
    )
    clean_for_export: BoolProperty(name="Pre-export cleanup", default=True,
                                   description="Strip unused materials and loose anchor vertices")

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (context.mode == 'OBJECT' and obj and obj.type == 'MESH'
                and obj.get("builderpro_version") == VERSION)

    def execute(self, context):
        source = context.object
        if self.bake_mode == 'INSTANCED_HIERARCHY':
            root = export_bake.bake_instanced_hierarchy(context, source, cleanup=self.clean_for_export)
            select(context, root)
            return {'FINISHED'}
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
        if self.clean_for_export:
            export_bake.strip_loose_vertices(obj.data)
        select(context, obj)
        return {'FINISHED'}


class BUILDERPRO_OT_export_cleanup(bpy.types.Operator):
    bl_idname = "builderpro.export_cleanup"
    bl_label = "BuilderPro: Pre-Export Mesh Cleanup"
    bl_description = "Clean unused materials, loose anchor vertices, missing UVs and negative scales for glTF/FBX"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and any(o.type == 'MESH' for o in context.selected_objects)

    def execute(self, context):
        units = context.scene.unit_settings
        scale = units.scale_length if units.system != 'NONE' else 1.0
        cleaned = 0
        for obj in list(context.selected_objects):
            if obj.type == 'MESH':
                export_bake.cleanup_mesh_for_export(obj, scale=scale)
                cleaned += 1
        self.report({'INFO'}, f"Cleaned {cleaned} mesh object(s) for export")
        return {'FINISHED'}


CLASSES = (BUILDERPRO_OT_make_footprint, modules.BUILDERPRO_OT_bind_module, modules.BUILDERPRO_OT_bind_equipment,
           starter_templates.BUILDERPRO_OT_add_starter,
           modules.BUILDERPRO_OT_tag_equipment, migration.BUILDERPRO_OT_migrate_auto_building,
           assembly_transfer.BUILDERPRO_OT_make_assembly_shell,
           migration.BUILDERPRO_OT_review_edges, wall_layout.BUILDERPRO_OT_wall_layout, edge_modules.BUILDERPRO_OT_tag_shell_edge,
           edge_modules.BUILDERPRO_OT_edge_layout, edge_modules.BUILDERPRO_OT_set_trim_channel,
           wall_roles.BUILDERPRO_OT_prepare_face_roles, wall_roles.BUILDERPRO_OT_assign_face_role,
           wall_roles.BUILDERPRO_OT_wall_collections,
           modules.BUILDERPRO_OT_tag_wall, modules.BUILDERPRO_OT_tag_roof, modules.BUILDERPRO_OT_tag_floor,
           modules.BUILDERPRO_OT_tag_foundation, modules.BUILDERPRO_OT_tag_floor_guides, modules.BUILDERPRO_OT_tag_support_edges,
           modules.BUILDERPRO_OT_tag_partition, modules.BUILDERPRO_OT_tag_facade_dressing,
           BUILDERPRO_OT_generate,
           BUILDERPRO_OT_generate_district,
           *inspector.OPERATOR_CLASSES, *auto_massing.CLASSES, BUILDERPRO_OT_lock_district_lots,
           BUILDERPRO_OT_move_drain, BUILDERPRO_OT_bake, BUILDERPRO_OT_export_cleanup)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.app.translations.register(__package__, translations.TRANSLATIONS)
    from . import ui

    ui.register()


def unregister():
    from . import ui

    ui.unregister()
    try:
        bpy.app.translations.unregister(__package__)
    except ValueError:
        pass
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
