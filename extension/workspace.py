"""BuilderPro's sidebar for modeling and updating a single building."""

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty

from . import assembly_preview, edge_modules, modules, starter_templates, wall_layout, wall_roles
from .assembly_transfer import BUILDERPRO_OT_make_assembly_shell
from .migration import BUILDERPRO_OT_review_edges, auto_building_modifier
from .shell import is_shell


def action(layout, operator, text, **settings):
    controls = layout.operator(operator, text=text)
    for key, value in settings.items():
        setattr(controls, key, value)
    return controls


def read_wall_row(operator, context):
    if not getattr(operator, "_binding_open", False):
        return
    wall_roles.load_wall_role(operator, context)
    slot = wall_roles.WALL_ROLES.get(operator.role)
    if slot is None:
        return
    source = wall_layout.source_object(context)
    for field, key in (("profile_name", modules.profile_key(slot)), ("cutter_name", modules.cutter_key(slot)),
                       ("cutter_material_name", modules.cutter_material_key(slot))):
        binding = assembly_preview.draft_property(source, key)
        setattr(operator, field, binding.name if binding is not None else "")
    saved = assembly_preview.draft_property(source, wall_layout.layout_key(slot))
    operator.use_layout = saved is not None
    defaults = wall_layout.WallLayout(**dict(saved)) if saved is not None else wall_layout.WallLayout(pattern='SINGLE')
    for name in wall_layout.WallLayout.__dataclass_fields__:
        setattr(operator, name, getattr(defaults, name))


class BUILDERPRO_OT_wall_workspace(bpy.types.Operator):
    bl_idname = "builderpro.wall_workspace"
    bl_label = "BuilderPro: Configure Wall Role"
    bl_options = {'UNDO'}

    __annotations__ = {
        **wall_roles.BUILDERPRO_OT_wall_collections.__annotations__,
        **{name: modules.BUILDERPRO_OT_bind_module.__annotations__[name] for name in
           ("profile_name", "cutter_name", "cutter_material_name")},
        **{name: wall_layout.BUILDERPRO_OT_wall_layout.__annotations__[name]
           for name in wall_layout.WallLayout.__dataclass_fields__},
    }
    role: EnumProperty(name="Wall role", items=(*wall_roles.WALL_ITEMS, *wall_roles.BASE_ITEMS), update=read_wall_row)
    use_layout: BoolProperty(name="Override wall placement")

    @classmethod
    def poll(cls, context):
        return wall_roles.BUILDERPRO_OT_wall_collections.poll(context)

    def invoke(self, context, event):
        self._binding_open = True
        read_wall_row(self, context)
        return context.window_manager.invoke_props_dialog(self, width=540, confirm_text="Apply wall role")

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.prop(self, "role")
        if self.role in wall_roles.BASE_ROLES:
            layout.prop_search(self, "material_name", bpy.data, "materials")
            return
        layout.prop_search(self, "collection_name", bpy.data, "collections")
        layout.prop(self, "base")
        layout.prop(self, "axes")
        layout.prop(self, "origin")
        layout.prop(self, "center_origin")
        layout.prop_search(self, "profile_name", bpy.data, "objects")
        layout.prop_search(self, "cutter_name", bpy.data, "objects")
        layout.prop_search(self, "cutter_material_name", bpy.data, "materials")
        layout.prop(self, "use_layout")
        if self.use_layout:
            wall_layout.draw_wall_layout(layout, self, wall_roles.WALL_ROLES[self.role])

    def execute(self, context):
        from . import building_source

        try:
            preview = assembly_preview.active_for_object(context.object)
            source, target = (preview.source, preview.target) if preview else building_source(context)
            changes = wall_roles.wall_role_changes(self, source)
            if (slot := wall_roles.WALL_ROLES.get(self.role)) is not None:
                binding = modules.collection_key(slot)
                collection = changes.get(binding, assembly_preview.draft_property(source, binding))
                changes.update(modules.opening_binding_changes(self, source, slot, collection))
                if self.properties.is_property_set("use_layout", ghost=False):
                    changes[wall_layout.layout_key(slot)] = (
                        {name: getattr(self, name) for name in wall_layout.WallLayout.__dataclass_fields__}
                        if self.use_layout else None)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return wall_roles.apply_wall_changes(self, context, source, target, changes)


class WorkspacePanel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BuilderPro"
    bl_parent_id = 'BUILDERPRO_PT_launch'
    bl_options = {'DEFAULT_CLOSED'}


class BUILDERPRO_PT_setup(WorkspacePanel, bpy.types.Panel):
    bl_label = "Setup"
    bl_options = set()

    def draw(self, context):
        from . import BUILDERPRO_OT_generate, BUILDERPRO_OT_generate_district, BUILDERPRO_OT_lock_district_lots

        layout = self.layout
        if BUILDERPRO_OT_generate.poll(context):
            action(layout, "builderpro.generate", "Configure building")
        preview = assembly_preview.active_for_object(context.object)
        if preview is not None:
            row = layout.row(align=True)
            action(row, "builderpro.finish_assembly", "Apply preview", apply_preview=True)
            action(row, "builderpro.finish_assembly", "Cancel preview", apply_preview=False)
            if preview.error:
                layout.label(text=preview.error, icon='ERROR')
            return
        if assembly_preview.BUILDERPRO_OT_assembly_preview.poll(context):
            action(layout, "builderpro.assembly_preview", "Edit assembly preview")
        if BUILDERPRO_OT_make_assembly_shell.poll(context):
            action(layout, "builderpro.make_assembly_shell", "Create editable copy")
        if context.mode == 'OBJECT':
            action(layout, "builderpro.make_footprint", "Create footprint")
            if starter_templates.BUILDERPRO_OT_add_starter.poll(context):
                starters = layout.box()
                starters.label(text="Starter templates")
                for kind, label, _ in starter_templates.STARTERS:
                    action(starters, "builderpro.add_starter", label, kind=kind)
            action(layout, "builderpro.auto_massing", "Generate Auto-Massing")
            action(layout, "builderpro.open", "Preview district")
        if BUILDERPRO_OT_generate_district.poll(context):
            action(layout, "builderpro.generate_district", "Generate district")
        if BUILDERPRO_OT_lock_district_lots.poll(context):
            row = layout.row(align=True)
            action(row, "builderpro.lock_district_lots", "Lock lots", locked=True)
            action(row, "builderpro.lock_district_lots", "Unlock lots", locked=False)


class BUILDERPRO_PT_walls(WorkspacePanel, bpy.types.Panel):
    bl_label = "Walls"

    def draw(self, context):
        layout = self.layout
        source = wall_layout.source_object(context)
        if source is None or source.type != 'MESH':
            return
        authored = is_shell(source)
        can_assign = context.edit_object == source and context.tool_settings.mesh_select_mode[2 if authored else 1]
        can_configure = (BUILDERPRO_OT_wall_workspace.poll(context) if authored
                         else modules.BUILDERPRO_OT_bind_module.poll(context))
        if wall_roles.BUILDERPRO_OT_prepare_face_roles.poll(context) and authored:
            action(layout, "builderpro.prepare_face_roles", "Add role materials")
        roles = (*wall_roles.WALL_ROLES, *wall_roles.BASE_ROLES) if authored else wall_roles.WALL_ROLES
        for role in roles:
            slot = wall_roles.WALL_ROLES.get(role)
            key = modules.collection_key(slot) if slot is not None else wall_roles.finish_key(role)
            binding = assembly_preview.draft_property(source, key)
            row = layout.row(align=True)
            row.label(text=wall_roles.ROLE_LABELS[role])
            row.label(text=binding.name if binding is not None else ("Unbound" if slot is not None else "Default"))
            assign = row.row(align=True)
            assign.enabled = can_assign
            assign.operator_context = 'EXEC_DEFAULT'
            if authored:
                action(assign, "builderpro.assign_face_role", "Assign", role=role)
            else:
                action(assign, "builderpro.tag_wall", "Assign", slot=slot, domain='EDGE')
            config = row.row(align=True)
            config.enabled = can_configure
            config.operator_context = 'INVOKE_DEFAULT'
            if authored:
                action(config, "builderpro.wall_workspace", "Settings", role=role)
            else:
                action(config, "builderpro.bind_module", "Bind", slot=slot)


def selected_trim_state(source):
    data = bmesh.from_edit_mesh(source.data)
    crease = data.edges.layers.float.get(edge_modules.CREASE_EDGE)
    tagged = data.edges.layers.int.get(edge_modules.EDGE_MODULE)
    enabled = assembly_preview.draft_property(source, edge_modules.NATIVE_TRIMS, edge_modules.native_trims_enabled(source))
    transform = source.matrix_world.to_3x3()
    values, directions, slots = set(), set(), set()
    for edge in data.edges:
        if not edge.select or edge.hide:
            continue
        run = transform @ (edge.verts[1].co - edge.verts[0].co)
        values.add(round(edge[crease], 4) if crease is not None else 0.0)
        directions.add("Vertical" if abs(run.z) > run.to_2d().length else "Horizontal")
        slot = edge[tagged] if tagged is not None else 0
        if not slot and enabled and crease is not None:
            slot = edge_modules.trim_slot_for(run, edge[crease])
        slots.add(slot)
    return values, directions, slots


def trim_binding(source, slot):
    saved = assembly_preview.draft_property(source, edge_modules.layout_key(slot), {})
    if saved.get("mode", 'PROFILE' if slot in edge_modules.PROFILE_SLOTS else 'REPEAT') == 'PROFILE':
        return saved.get("profile")
    return assembly_preview.draft_property(source, modules.collection_key(slot))


class BUILDERPRO_PT_trims(WorkspacePanel, bpy.types.Panel):
    bl_label = "Trims"

    def draw(self, context):
        layout = self.layout
        source = wall_layout.source_object(context)
        if source is None or source.type != 'MESH' or not is_shell(source):
            return
        preview = assembly_preview.active_for(source)
        if preview is not None and preview.prepared is not None:
            if unbound := preview.prepared[1].get("builderpro_unbound_edges"):
                layout.label(text=f"{unbound} edges need a collection or profile", icon='INFO')
        if context.edit_object == source:
            values, directions, slots = selected_trim_state(source)
            if values:
                crease = f"{next(iter(values)):.2f}" if len(values) == 1 else "Mixed"
                direction = next(iter(directions)) if len(directions) == 1 else "Mixed"
                layout.label(text=f"Crease {crease}  ·  {direction}")
            for slot in sorted(slots - {0}):
                binding = trim_binding(source, slot)
                label = edge_modules.EDGE_LABELS.get(slot, f"Edge slot {slot}")
                layout.label(text=f"{label} · {binding.name if binding is not None else 'Unbound'}",
                             icon='INFO' if binding is None else 'OUTLINER_COLLECTION')
            if not values:
                layout.label(text="Select edges to assign a trim.")
            elif slots == {0}:
                layout.label(text="No trim assigned")
            if values and not assembly_preview.draft_property(source, edge_modules.NATIVE_TRIMS,
                                                              edge_modules.native_trims_enabled(source)):
                layout.label(text="Legacy edge assignments are active", icon='INFO')
            for start in (0, 5):
                row = layout.row(align=True)
                row.enabled = bool(values)
                row.operator_context = 'EXEC_DEFAULT'
                for letter in edge_modules.TRIM_CHANNELS[start:start+5]:
                    action(row, "builderpro.set_trim_channel", letter, channel=letter)
            row = layout.row()
            row.enabled = bool(values)
            row.operator_context = 'EXEC_DEFAULT'
            action(row, "builderpro.set_trim_channel", "Clear selected trim", channel='CLEAR')

        settings = layout.column(align=True)
        settings.enabled = edge_modules.BUILDERPRO_OT_edge_layout.poll(context)
        settings.operator_context = 'INVOKE_DEFAULT'
        for letter, horizontal, vertical in zip(edge_modules.TRIM_CHANNELS, edge_modules.HORIZONTAL_TRIMS,
                                                  edge_modules.VERTICAL_TRIMS):
            row = settings.row(align=True)
            row.label(text=f"Trim {letter}")
            for label, slot in (("H", horizontal), ("V", vertical)):
                binding = trim_binding(source, slot)
                action(row, "builderpro.edge_layout", f"{label} · {binding.name if binding else 'Unbound'}",
                       slot=str(slot), lock_slot=True)


class BUILDERPRO_PT_roofs_drainage(WorkspacePanel, bpy.types.Panel):
    bl_label = "Roofs & Drainage"

    def draw(self, context):
        from . import BUILDERPRO_OT_generate, BUILDERPRO_OT_move_drain

        layout = self.layout
        if BUILDERPRO_OT_generate.poll(context):
            action(layout, "builderpro.generate", "Roof settings", section='ROOF')
            action(layout, "builderpro.generate", "Drainage settings", section='DRAINAGE')
        if wall_roles.BUILDERPRO_OT_assign_face_role.poll(context) and context.tool_settings.mesh_select_mode[2]:
            row = layout.row(align=True)
            row.operator_context = 'EXEC_DEFAULT'
            action(row, "builderpro.assign_face_role", "Flat roof", role='ROOF_FLAT')
            action(row, "builderpro.assign_face_role", "Sloped roof", role='ROOF_SLOPE')
        if BUILDERPRO_OT_move_drain.poll(context):
            action(layout, "builderpro.move_drain", "Move downpipe")
        if modules.BUILDERPRO_OT_bind_module.poll(context):
            action(layout, "builderpro.bind_module", "Bind roof tiles", slot=11)


class BUILDERPRO_PT_equipment(WorkspacePanel, bpy.types.Panel):
    bl_label = "Equipment"

    def draw(self, context):
        from . import BUILDERPRO_OT_generate

        if BUILDERPRO_OT_generate.poll(context):
            action(self.layout, "builderpro.generate", "Equipment settings", section='EQUIPMENT')
        if modules.BUILDERPRO_OT_bind_equipment.poll(context):
            action(self.layout, "builderpro.bind_equipment", "Bind equipment collection")
        if modules.BUILDERPRO_OT_tag_equipment.poll(context) and context.tool_settings.mesh_select_mode[2]:
            action(self.layout, "builderpro.tag_equipment", "Assign wall equipment")


class BUILDERPRO_PT_extra(WorkspacePanel, bpy.types.Panel):
    bl_label = "Extra"

    def draw(self, context):
        from . import BUILDERPRO_OT_bake, BUILDERPRO_OT_generate

        layout = self.layout
        if BUILDERPRO_OT_generate.poll(context):
            action(layout, "builderpro.generate", "Facade settings", section='FACADE')
            action(layout, "builderpro.generate", "Module settings", section='MODULES')
        if BUILDERPRO_OT_bake.poll(context):
            action(layout, "builderpro.bake", "Create editable mesh copy", bake_mode='SINGLE_MESH')
            action(layout, "builderpro.bake", "Bake instanced hierarchy (Game)", bake_mode='INSTANCED_HIERARCHY')
        if context.mode == 'OBJECT' and any(o.type == 'MESH' for o in context.selected_objects):
            action(layout, "builderpro.export_cleanup", "Pre-export cleanup (glTF/FBX)")
        if context.tool_settings.mesh_select_mode[1]:
            for operator in (modules.BUILDERPRO_OT_tag_foundation, modules.BUILDERPRO_OT_tag_support_edges,
                             modules.BUILDERPRO_OT_tag_floor_guides, modules.BUILDERPRO_OT_tag_partition):
                if operator.poll(context):
                    action(layout, operator.bl_idname, operator.bl_label.removeprefix("BuilderPro: "))
        if modules.BUILDERPRO_OT_tag_floor.poll(context) and context.tool_settings.mesh_select_mode[2]:
            action(layout, "builderpro.tag_floor", "Assign interior floors")
            action(layout, "builderpro.tag_facade_dressing", "Assign facade dressing")


class BUILDERPRO_PT_legacy(WorkspacePanel, bpy.types.Panel):
    bl_label = "Legacy"

    def draw(self, context):
        layout = self.layout
        if context.object is not None and auto_building_modifier(context.object) is not None:
            action(layout, "builderpro.migrate_auto_building", "Migrate Auto-Building")
        if BUILDERPRO_OT_review_edges.poll(context):
            action(layout, "builderpro.review_migrated_edges", "Review migrated edges")
        if modules.BUILDERPRO_OT_bind_module.poll(context):
            action(layout, "builderpro.bind_module", "Bind numbered module")
        if modules.BUILDERPRO_OT_tag_wall.poll(context):
            action(layout, "builderpro.tag_wall", "Assign numbered wall slot")
            action(layout, "builderpro.tag_roof", "Assign roof tag")
            action(layout, "builderpro.tag_shell_edge", "Assign numbered edge slot")
        if edge_modules.BUILDERPRO_OT_edge_layout.poll(context):
            action(layout, "builderpro.edge_layout", "Numbered edge settings")
            source = wall_layout.source_object(context)
            bindings = layout.column(align=True)
            for slot in edge_modules.LEGACY_COLLECTION_SLOTS:
                binding = trim_binding(source, slot)
                label = edge_modules.EDGE_LABELS[slot]
                action(bindings, "builderpro.edge_layout", f"{slot} {label} · {binding.name if binding else 'Unbound'}",
                       slot=str(slot), lock_slot=True)
            crease_slot = edge_modules.ROOF_CREASE_SLOT
            c_binding = trim_binding(source, crease_slot)
            c_label = edge_modules.EDGE_LABELS[crease_slot]
            action(layout, "builderpro.edge_layout",
                   f"{crease_slot} {c_label} · {c_binding.name if c_binding else 'Unbound'}",
                   slot=str(crease_slot), lock_slot=True)
        source = wall_layout.source_object(context)
        migration = source.get('builderpro_migration', {}) if source is not None else {}
        if review := migration.get('review_components'):
            box = layout.box()
            box.label(text=f"Review {len(review)} collection assignments", icon='INFO')
            for label, reason in review.items():
                box.label(text=f"{label} · {reason}")


CLASSES = (BUILDERPRO_OT_wall_workspace, BUILDERPRO_PT_setup, BUILDERPRO_PT_walls, BUILDERPRO_PT_trims,
           BUILDERPRO_PT_roofs_drainage, BUILDERPRO_PT_equipment, BUILDERPRO_PT_extra, BUILDERPRO_PT_legacy)
