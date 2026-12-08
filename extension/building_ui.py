"""Controls for configuring one footprint or authored building shell."""

from . import modules
from .construction_methods import METHODS, PROFILES
from .equipment_kits import CATEGORIES
from .foundations import FOUNDATION_BASIS, FOUNDATION_EDGE
from .geometry import INTERIOR_SLOT
from .interiors import FLOOR_GUIDE, FLOOR_ROLE
from .partitions import PARTITION_DIMENSIONS, PARTITION_GUIDE, PASSAGE
from .shell import is_shell
from .supports import ROW, SUPPORT_EDGE, SUPPORT_SIZE


SECTIONS = (
    ('BUILDING', "Building", "Dimensions, foundation and floors"),
    ('ROOF', "Roof", "Roof shape, framing and soffits"),
    ('DRAINAGE', "Drainage", "Eaves gutters, downpipes and flat roof outlets"),
    ('FACADE', "Facade", "Finishes and exterior fittings"),
    ('EQUIPMENT', "Equipment", "Automatic exterior equipment and ventilation"),
    ('MODULES', "Modules", "Placement and bound collections"),
)


def fields(layout, operator, *names):
    column = layout.column(align=True)
    for name in names:
        column.prop(operator, name)


def draw_method_mix(layout, operator):
    layout.prop(operator,'construction_mix')
    if operator.construction_mix=='MIXED':
        column=layout.column(align=True)
        for index,(_,label,_) in enumerate(METHODS):
            column.prop(operator,'method_weights',index=index,text=label)


def roof_fields(layout, operator, authored, pitched, authored_flat=False):
    roof = layout.box()
    roof.label(text="Roof and eaves")
    if not authored:
        fields(roof, operator, "style")
        if pitched:
            fields(roof, operator, "pitch", "eave")
            if operator.style == 'GABLE':
                fields(roof, operator, "gable_end_first", "multi_ridge_gable")
        else:
            fields(roof, operator, "parapet")
            if operator.parapet:
                fields(roof, operator, "metal_coping")
            fields(roof,operator,'rooftop_penthouse')
        fields(roof, operator, "lower_roof_depth")
        if operator.lower_roof_depth:
            fields(roof, operator, "lower_roof_side", "lower_roof_pitch", "lower_post_spacing")
    else:
        roof.label(text="Roof shape comes from the tagged shell.", icon='INFO')
        if authored_flat:
            fields(roof, operator, "parapet")
            if operator.parapet:
                fields(roof, operator, "metal_coping")
            fields(roof, operator, "rooftop_penthouse")
        if pitched:
            fields(roof, operator, "authored_eave_extend")
    if pitched or operator.lower_roof_depth:
        fields(roof, operator, "roof_cover", "soffit_mode", "rake_trim", "ridge_vent", "snow_guards")
        fields(roof, operator, "tile_stagger", "tile_chaos_pos", "tile_chaos_rot", "tile_chaos_scale")
        if operator.roof_cover.startswith('KAWARA'):
            fields(roof,operator,"ceramic_details")
        fields(roof, operator, "solar_panels")
        if authored or operator.style=='GABLE':
            fields(roof,operator,'roof_dormer')
        fields(roof, operator, "rafter_spacing")
        if operator.rafter_spacing:
            fields(roof, operator, "purlin_spacing", "roof_bearings", "rafter_cut")


def drainage_fields(layout, operator, pitched, has_flat=False):
    pitched_eaves = pitched or operator.lower_roof_depth
    if pitched_eaves:
        fields(layout, operator, "rain_gutters")
        if operator.rain_gutters:
            fields(layout, operator, "gutter_profile", "gutter_fall", "gutter_span")
    if not pitched or has_flat:
        fields(layout, operator, "flat_roof_drains")
    if (pitched_eaves and operator.rain_gutters) or ((not pitched or has_flat) and operator.flat_roof_drains):
        fields(layout, operator, "drain_supports")


def draw_building_settings(operator, layout, source, updating):
    from .wall_roles import face_assignments
    import bpy
    authored = is_shell(source)
    authored_flat = False
    if authored:
        assignments = face_assignments(source)
        authored_flat = any(a.roof and abs(p.normal.z) > 0.999 for p, a in zip(source.data.polygons, assignments))
        authored_sloped = any(a.roof and abs(p.normal.z) <= 0.999 for p, a in zip(source.data.polygons, assignments))
        pitched = authored_sloped or not authored_flat
    else:
        pitched = operator.style != 'FLAT'
    layout.label(text=f"{'Shell' if authored else 'Footprint'}  ·  {source.name}", icon='OUTLINER_OB_MESH')
    fields(layout,operator,"construction_method","era")
    if operator.construction_method in PROFILES:
        layout.label(text="Profile defaults apply when construction or period changes.",icon='INFO')
    layout.prop(operator, "section", expand=True)
    layout.use_property_split = True
    layout.use_property_decorate = False
    if operator.section == 'BUILDING':
        if not authored:
            fields(layout, operator, "use_evaluated_source", "floors", "height", "foundation")
            if operator.foundation:
                fields(layout, operator, "foundation_projection", "foundation_offset", "foundation_joint")
                layout.prop_search(operator, "terrain_object", bpy.data, "objects")
                if operator.terrain_object:
                    fields(layout, operator, "terrain_embed")
            fields(layout, operator, "floor_slabs")
            if operator.floor_slabs:
                fields(layout, operator, "interior_wall_thickness", "interior_stairs", "partition_spacing")
                if operator.partition_spacing:
                    fields(layout, operator, "partition_thickness", "partition_grid_2d")
            slant_box = layout.box()
            slant_box.prop(operator, "slant_enabled")
            if operator.slant_enabled:
                fields(slant_box, operator, "slant_mode", "road_slant_enabled")
                if operator.road_slant_enabled:
                    fields(slant_box, operator, "road_width", "road_setback", "road_slant_slope")
                fields(slant_box, operator, "north_slant_enabled")
                if operator.north_slant_enabled:
                    fields(slant_box, operator, "north_angle", "north_base_height",
                           "north_slant_slope", "north_boundary_offset")
        else:
            fields(layout, operator, "use_evaluated_source")
            tagged = source.data.attributes.get(FLOOR_ROLE)
            manual = tagged is not None and tagged.domain == 'FACE' and any(item.value for item in tagged.data)
            guided = FLOOR_GUIDE in source.data.attributes
            if not manual:
                if guided:
                    layout.prop(operator, "auto_interior", text="Build floors from marked boundaries")
                else:
                    fields(layout, operator, "auto_interior")
            if operator.auto_interior and not manual:
                if guided:
                    fields(layout, operator, "interior_slab_thickness")
                    layout.prop(operator, "height", text="Vertical module spacing (m)")
                else:
                    fields(layout, operator, "floors", "height", "interior_slab_thickness", "interior_allow_open_shell")
            else:
                layout.prop(operator, "height", text="Vertical module spacing (m)")
            if manual or operator.auto_interior:
                fields(layout, operator, "interior_wall_thickness", "partition_spacing")
                partitions = source.data.attributes.get(PARTITION_GUIDE)
                if partitions is not None or operator.partition_spacing:
                    fields(layout, operator, "partition_thickness", "partition_grid_2d")
                if partitions is not None and partitions.data_type == 'INT':
                    if any(item.value == PASSAGE for item in partitions.data):
                        fields(layout, operator, "partition_door_width", "partition_door_height")
                    if PARTITION_DIMENSIONS in source.data.attributes:
                        fields(layout, operator, "partition_imported_dimensions")
            migration = source.get("builderpro_migration", {})
            for message in migration.get("interior_review", ()):
                layout.label(text=message, icon='INFO')
            ground_review = migration.get("foundation_review", ())
            if FOUNDATION_EDGE in source.data.attributes or ground_review:
                foundation = layout.box()
                fields(foundation, operator, "foundation", "foundation_stepped")
                if operator.foundation:
                    fields(foundation, operator, "foundation_projection", "foundation_offset", "foundation_joint")
                    foundation.prop_search(operator, "terrain_object", bpy.data, "objects")
                    if operator.terrain_object:
                        fields(foundation, operator, "terrain_embed")
                    if operator.foundation_joint == 'PLAIN':
                        foundation.prop(operator, "ventilation_parts", text="Foundation grilles")
                    if FOUNDATION_BASIS in source:
                        foundation.label(text="Projection follows the migrated source scale.", icon='INFO')
                for message in ground_review:
                    foundation.label(text=message, icon='INFO')
            support_guides = source.data.attributes.get(SUPPORT_EDGE)
            support_review = migration.get("support_review", ())
            if support_guides is not None or support_review:
                supports = layout.box()
                supports.label(text="Supports")
                fields(supports, operator, "auto_overhang_supports")
                if support_guides is not None:
                    fields(supports, operator, "shell_support_width", "shell_support_depth", "shell_support_footing")
                    if support_guides.data_type == 'INT' and any(tag.value == ROW for tag in support_guides.data):
                        fields(supports, operator, "shell_support_spacing")
                    if SUPPORT_SIZE in source.data.attributes:
                        fields(supports, operator, "shell_support_imported_size")
                for message in support_review:
                    supports.label(text=message, icon='INFO')
        fields(layout, operator, "bay_width", "window_width")
    elif operator.section == 'ROOF':
        roof_fields(layout, operator, authored, pitched, authored_flat)
    elif operator.section == 'DRAINAGE':
        drainage_fields(layout, operator, pitched, authored_flat)
    elif operator.section == 'FACADE':
        if authored:
            layout.label(text="Shell materials and face assignments come from the source mesh.", icon='INFO')
            return
        fields(layout, operator, "frontage", "street_style", "street_finish", "era_details", "ventilation_parts",
               "window_style","entry_style","service_door_side")
        if operator.construction_method=='HEAVY_STEEL_ALC':
            fields(layout,operator,'built_in_garage')
        if operator.floors > 1:
            fields(layout, operator, "band_mode")
            if operator.band_mode == 'LEGACY':
                fields(layout, operator, "trim")
        fields(layout, operator, "corner_posts")
        if operator.frontage == 'HOUSE':
            fields(layout, operator, "porch_depth")
            if operator.floors>1:
                fields(layout,operator,"balcony_depth")
                if operator.balcony_depth:
                    fields(layout,operator,"balcony_side","balcony_style","balcony_recess")
        if operator.frontage in {'HOUSE', 'NONE'}:
            fields(layout, operator, "deck_depth")
            if operator.deck_depth:
                fields(layout, operator, "deck_side")
        light = layout.box()
        light.label(text="Lighting & interior depth")
        fields(light, operator, "time_of_day", "interior_depth_mode", "occupancy_rate",
               "lighting_seed", "shutter_open_ratio", "separate_shutters")
        det = layout.box()
        det.label(text="Japanese detail kits & renovations")
        fields(det, operator, "edge_bevel_normals", "storefront_details", "apartment_details",
               "traditional_details", "site_kit", "reno_repaint", "reno_aluminum_sash", "reno_metal_roof")
    elif operator.section == 'EQUIPMENT':
        fields(layout, operator, "outdoor_socket", *CATEGORIES, "equipment_ventilation")
        if authored:
            layout.label(text="Automatic equipment follows the construction profile.", icon='INFO')
    else:
        fields(layout, operator, "window_setback", "cut_wall_thickness", "fit_windows")
        if not authored or source.get("builderpro_assembly_facades"):
            fields(layout, operator, "custom_window_mode")
        if authored:
            fields(layout, operator, "conform_wall_parts")
            review = source.get("builderpro_migration", {}).get("review_opening_slots", ())
            if review:
                names = ", ".join(str(slot) for slot in review)
                layout.label(text=f"Review imported opening sizes in wall slots {names}", icon='INFO')
        fields(layout, operator, "tile_spacing", "tile_row_spacing", "detail_spacing", "seed")
        if source.get(modules.collection_key(INTERIOR_SLOT)) is not None:
            fields(layout, operator, "interior_detail_spacing", "interior_density_min", "interior_density_max",
                   "interior_seed", "interior_random_rot", "interior_jitter")
            if authored:
                fields(layout, operator, "interior_pick_variants")
        elif source.get("builderpro_migration", {}).get("interior_dressing"):
            layout.label(text="Bind a collection in slot 14 to populate the imported floors.", icon='INFO')
        box = layout.box()
        box.label(text="Bound collections", icon='OUTLINER_COLLECTION')
        bound = [(slot, collection) for slot in modules.BINDABLE_SLOTS
                 if (collection := source.get(modules.collection_key(slot))) is not None]
        for slot, collection in bound[:6]:
            box.label(text=f"{slot}  ·  {collection.name}")
        if len(bound) > 6:
            box.label(text=f"{len(bound) - 6} more bindings on the source mesh")
        if not bound:
            box.label(text="Using built-in parts")
        if not updating:
            box.label(text="Use Bind Module Collection on this mesh to change a slot.", icon='INFO')
