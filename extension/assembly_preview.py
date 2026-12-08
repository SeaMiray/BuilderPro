"""Update one authored shell while its control mesh stays in Edit Mode."""

from array import array
from hashlib import blake2b
from time import perf_counter

import bmesh
import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty

from . import BuildStage, apply_build, building_source, generation_defaults, replace_build_geometry, select
from .edge_modules import NATIVE_TRIMS
from .modules import TREE_KEY
from .shell import is_shell


ACTIVE = None
DEBOUNCE = 0.008
MAX_WAIT = 0.033
ATTRIBUTE_FIELDS = {'FLOAT': ('value', 'f', 1), 'INT': ('value', 'i', 1), 'FLOAT_VECTOR': ('vector', 'f', 3)}


def active_for(source):
    return ACTIVE if ACTIVE is not None and ACTIVE.source == source else None


def active_for_object(obj):
    return active_for(obj.get("builderpro_source", obj)) if obj is not None else None


def draft_property(source, key, default=None):
    preview = active_for(source)
    if preview is not None and key in preview.changes:
        value = preview.changes[key]
        return default if value is None else value
    return source.get(key, default)


def write_properties(obj, changes):
    for key, value in changes.items():
        if value is not None:
            obj[key] = value
        elif key in obj:
            del obj[key]


def signature(mesh, matrix, units, native_trims):
    digest = blake2b(digest_size=16)

    def field(data, name, kind, size=1):
        digest.update(len(data).to_bytes(8, 'little'))
        values = array(kind, [0]) * (len(data) * size)
        data.foreach_get(name, values)
        digest.update(values)

    digest.update(array('f', (value for row in matrix for value in row)))
    digest.update(units.system.encode())
    digest.update(array('f', [units.scale_length]))
    digest.update(bytes([bool(native_trims)]))
    field(mesh.vertices, "co", 'f', 3)
    field(mesh.edges, "vertices", 'i', 2)
    field(mesh.loops, "vertex_index", 'i')
    field(mesh.polygons, "loop_total", 'i')
    field(mesh.polygons, "material_index", 'i')
    field(mesh.polygons, "use_smooth", 'b')
    for material in mesh.materials:
        digest.update((material.as_pointer() if material is not None else 0).to_bytes(8, 'little'))
    uv = mesh.uv_layers.active
    if uv is not None:
        digest.update(uv.name.encode())
        field(uv.uv, "vector", 'f', 2)
    for attr in mesh.attributes:
        if attr.name == "crease_edge" or attr.name.startswith("builderpro_"):
            if attr.data_type in ATTRIBUTE_FIELDS:
                digest.update(attr.name.encode())
                digest.update(attr.domain.encode())
                field(attr.data, *ATTRIBUTE_FIELDS[attr.data_type])
            elif attr.data_type == 'STRING':
                digest.update(attr.name.encode())
                digest.update(attr.domain.encode())
                for value in attr.data:
                    data = value.value
                    digest.update(len(data).to_bytes(4, 'little'))
                    digest.update(data)
    return digest.digest()


def edit_snapshot(source):
    mesh = bpy.data.meshes.new("BuilderPro · Edit input")
    edit = bmesh.from_edit_mesh(source.data).copy()
    try:
        for material in source.data.materials:
            mesh.materials.append(material)
        edit.to_mesh(mesh)
        active_uv = source.data.uv_layers.active
        if active_uv is not None and active_uv.name in mesh.uv_layers:
            mesh.uv_layers.active = mesh.uv_layers[active_uv.name]
    except Exception:
        bpy.data.meshes.remove(mesh)
        raise
    finally:
        edit.free()
    return mesh


def dependency_ids(obj):
    tracked = set()

    def visit(value):
        if isinstance(value, bpy.types.ID):
            if value in tracked:
                return
            tracked.add(value)
            if isinstance(value, bpy.types.Collection):
                for member in value.all_objects:
                    visit(member)
            elif isinstance(value, bpy.types.Object):
                visit(value.data)
                visit(value.instance_collection)
        elif hasattr(value, "values"):
            for member in value.values():
                visit(member)

    for value in obj.values():
        visit(value)
    return tracked


def contains(items, item):
    try:
        return item is not None and items.get(item.name) == item
    except ReferenceError:
        return False


class AssemblyPreview:
    def __init__(self, context, source, target):
        self.source = source
        self.target = target
        self.scene = context.scene
        self.view_layer = context.view_layer
        self.destination = context.collection
        self.space = context.space_data if context.area and context.area.type == 'VIEW_3D' else None
        self.start_active = self.view_layer.objects.active
        self.start_selected = tuple(context.selected_objects)
        self.entered_edit = context.mode == 'OBJECT'
        self.source_state = (source.hide_get(view_layer=self.view_layer), source.display_type, source.show_in_front)
        self.source_local = source.local_view_get(self.space) if self.space is not None and self.space.local_view else None
        self.target_hidden = (target.hide_get(view_layer=self.view_layer)
                              if target is not None and target.name in self.view_layer.objects else None)
        self.settings = generation_defaults() | (dict(target["builderpro_settings"]) if target is not None else {})
        self.overrides = target.get("builderpro_drain_overrides") if target is not None else None
        self.cleanup = BuildStage()
        self.collection = None
        self.collection_name = None
        self.display = None
        self.prepared = None
        self.changes = {}
        self.dependencies = set()
        self.last_signature = None
        self.dirty = True
        self.force = True
        self.refreshing = False
        self.closed = False
        self.error = ""
        self.updates = 0
        self.undo_names = None
        self.cut_cache = {}
        self.window = None
        self.area = None
        self.first_update = None
        self.deadline = None
        self.scheduled_refresh = self.run_scheduled_refresh

    def create_collection(self):
        self.collection = bpy.data.collections.new("BuilderPro · Assembly Preview")
        self.collection_name = self.collection.name
        self.collection["builderpro_assembly_preview"] = True
        self.collection.hide_render = True
        self.scene.collection.children.link(self.collection)

    def begin(self, context):
        if self.source.name not in self.view_layer.objects or not self.source.data.is_editable:
            raise ValueError("Show the editable source mesh in this view layer")
        if self.target is not None and not self.target.is_editable:
            raise ValueError("The generated building is read-only")
        self.create_collection()
        self.source.hide_set(False, view_layer=self.view_layer)
        self.source.display_type = 'WIRE'
        self.source.show_in_front = True
        if self.space is not None and self.space.local_view:
            self.source.local_view_set(self.space, True)
        if self.entered_edit:
            select(context, self.source)
            bpy.ops.object.mode_set(mode='EDIT')
        self.refresh(context)

    def configure(self, changes):
        self.changes.update(changes)
        self.request_refresh(force=True)

    def configure_building(self, settings):
        if settings != self.settings:
            self.settings = settings.copy()
            self.request_refresh(force=True)

    def request_refresh(self, force=False):
        self.dirty = True
        self.force |= force
        if self.window is None or self.closed:
            return
        now = perf_counter()
        if self.first_update is None:
            self.first_update = now
        self.deadline = min(now + DEBOUNCE, self.first_update + MAX_WAIT)
        if not bpy.app.timers.is_registered(self.scheduled_refresh):
            bpy.app.timers.register(self.scheduled_refresh, first_interval=DEBOUNCE)

    def cancel_scheduled_refresh(self):
        if bpy.app.timers.is_registered(self.scheduled_refresh):
            bpy.app.timers.unregister(self.scheduled_refresh)
        self.first_update = self.deadline = None

    def run_scheduled_refresh(self):
        manager = bpy.context.window_manager
        if (self.closed or ACTIVE is not self or manager is None
                or not any(window == self.window for window in manager.windows)):
            self.first_update = self.deadline = None
            return None
        remaining = (self.deadline or 0) - perf_counter()
        if remaining > .0005:
            return remaining
        self.first_update = self.deadline = None
        area = next((area for area in self.window.screen.areas if area == self.area), None)
        with bpy.context.temp_override(window=self.window, area=area):
            context = bpy.context
            if not self.available(context):
                # This method is the registered timer. It unregisters itself on return.
                self.close(context, cancel_timer=False)
            elif self.dirty:
                self.refresh(context)
                if area is not None:
                    area.tag_redraw()
        return None

    def available(self, context):
        return (context.scene == self.scene and context.view_layer == self.view_layer
                and contains(context.scene.objects, self.source)
                and (self.target is None or contains(context.scene.objects, self.target)))

    def refresh(self, context, force=False):
        if self.closed or (not self.dirty and not force):
            return False
        forced = force or self.force
        self.dirty = self.force = False
        self.refreshing = True
        stage = None
        snapshot = proxy = None
        attempted = False
        try:
            editing = self.source.mode == 'EDIT'
            if editing:
                snapshot = edit_snapshot(self.source)
            data = snapshot if snapshot is not None else self.source.data
            state = signature(data, self.source.matrix_world, context.scene.unit_settings,
                              draft_property(self.source, NATIVE_TRIMS))
            if not forced and state == self.last_signature:
                return False
            self.last_signature = state
            stage = BuildStage()
            proxy = self.source.copy()
            proxy.data = data
            proxy.matrix_world = self.source.matrix_world
            write_properties(proxy, self.changes)
            self.dependencies = dependency_ids(proxy)
            attempted = True
            prepared = stage.prepare(context, proxy, self.target, self.settings, self.overrides, owner=self.source,
                                     cut_cache=self.cut_cache)
            if self.collection is None:
                self.create_collection()
            if self.display is None:
                self.display = bpy.data.objects.new(f"Preview · {self.source.name}", prepared[1])
                self.display.hide_render = True
                self.display.hide_select = True
                self.collection.objects.link(self.display)
                if self.space is not None and self.space.local_view:
                    self.display.local_view_set(self.space, True)
                if self.target_hidden is not None:
                    self.target.hide_set(True, view_layer=self.view_layer)
            replace_build_geometry(self.display, prepared)
            self.prepared = prepared
            self.error = ""
            self.updates += 1
            return True
        except ValueError as error:
            self.error = str(error)
            return False
        finally:
            if proxy is not None:
                bpy.data.objects.remove(proxy)
            if snapshot is not None:
                bpy.data.meshes.remove(snapshot)
            if stage is not None:
                stage.clean()
            if attempted:
                context.view_layer.update()
            self.refreshing = False

    def apply(self, context):
        if not self.available(context):
            raise ValueError("The source or the generated building changed during preview")
        if not self.destination.is_editable:
            raise ValueError("The output collection is read-only")
        self.refresh(context, force=True)
        if self.error or self.prepared is None:
            raise ValueError(self.error or "Generate a valid preview first")
        result = apply_build(self.destination, self.source, self.settings, self.prepared, self.target)
        write_properties(self.source, self.changes)
        self.close(context)
        self.source.hide_render = True
        if context.mode == 'OBJECT':
            result.hide_set(False, view_layer=self.view_layer)
            select(context, result)
        return result

    def release_display(self):
        collection = bpy.data.collections.get(self.collection_name) if self.collection_name else None
        if collection is not None and collection.get("builderpro_assembly_preview"):
            for display in tuple(collection.objects):
                mesh, tree = display.data, display.get(TREE_KEY)
                bpy.data.objects.remove(display, do_unlink=True)
                if mesh is not None and mesh.users == 0:
                    bpy.data.meshes.remove(mesh)
                if tree is not None and tree.users == 0:
                    bpy.data.node_groups.remove(tree)
            bpy.data.collections.remove(collection)
        self.collection = self.display = self.prepared = None

    def suspend_for_undo(self, context):
        if not self.available(context):
            return
        self.undo_names = (self.source.name, self.target.name if self.target is not None else None,
                           self.destination.name, self.start_active.name if contains(bpy.data.objects, self.start_active)
                           else None, tuple(obj.name for obj in self.start_selected if contains(bpy.data.objects, obj)))
        self.dependencies.clear()
        self.cancel_scheduled_refresh()
        self.cut_cache.clear()
        self.release_display()
        self.cleanup.clean()

    def recover_after_undo(self, context):
        if self.undo_names is None:
            return
        source, target, destination, active, selected = self.undo_names
        self.undo_names = None
        self.release_display()
        self.scene, self.view_layer = context.scene, context.view_layer
        self.source = context.scene.objects.get(source)
        self.target = context.scene.objects.get(target) if target else None
        self.destination = bpy.data.collections.get(destination) or context.scene.collection
        self.start_active = context.scene.objects.get(active) if active else None
        self.start_selected = tuple(obj for name in selected if (obj := context.scene.objects.get(name)) is not None)
        self.cleanup = BuildStage()
        self.request_refresh(force=True)

    def close(self, context, *, cancel_timer=True):
        if self.closed:
            return
        self.closed = True
        if cancel_timer:
            self.cancel_scheduled_refresh()
        self.cut_cache.clear()
        if self.entered_edit and self.source is not None and context.edit_object == self.source:
            bpy.ops.object.mode_set(mode='OBJECT')
        self.release_display()
        if contains(bpy.data.objects, self.source):
            hidden, self.source.display_type, self.source.show_in_front = self.source_state
            self.source.hide_set(hidden, view_layer=self.view_layer)
            if self.source_local is not None and self.space is not None and self.space.local_view:
                self.source.local_view_set(self.space, self.source_local)
        if self.target_hidden is not None and contains(bpy.data.objects, self.target):
            self.target.hide_set(self.target_hidden, view_layer=self.view_layer)
        if self.entered_edit and context.mode == 'OBJECT' and context.view_layer == self.view_layer:
            for obj in context.selected_objects:
                obj.select_set(False)
            for obj in self.start_selected:
                if contains(self.view_layer.objects, obj) and not obj.hide_get(view_layer=self.view_layer):
                    obj.select_set(True, view_layer=self.view_layer)
            if self.start_active is None or contains(self.view_layer.objects, self.start_active):
                self.view_layer.objects.active = self.start_active
        self.cleanup.clean()


@persistent
def assembly_depsgraph_update(scene, depsgraph):
    preview = ACTIVE
    if (preview is None or preview.closed or preview.refreshing or preview.scene != scene
            or not contains(scene.objects, preview.source)):
        return
    for update in depsgraph.updates:
        item = update.id.original
        if item == preview.source or item == preview.source.data:
            preview.request_refresh()
        elif item in preview.dependencies:
            preview.request_refresh(force=True)


@persistent
def suspend_assembly_for_undo(_):
    if ACTIVE is not None:
        ACTIVE.suspend_for_undo(bpy.context)


@persistent
def invalidate_assembly(_):
    if ACTIVE is not None:
        ACTIVE.recover_after_undo(bpy.context)


def stop_assembly(context):
    global ACTIVE
    preview, ACTIVE = ACTIVE, None
    if preview is not None:
        preview.close(context)


class BUILDERPRO_OT_assembly_preview(bpy.types.Operator):
    bl_idname = "builderpro.assembly_preview"
    bl_label = "BuilderPro: Edit Assembly Preview"

    @classmethod
    def poll(cls, context):
        obj = context.object
        return (ACTIVE is None and context.mode in {'OBJECT', 'EDIT_MESH'} and obj is not None and obj.type == 'MESH'
                and (obj.get("builderpro_version") or is_shell(obj)) and context.collection is not None)

    def invoke(self, context, event):
        global ACTIVE
        try:
            from .ui import ACTIVE_PREVIEW

            if ACTIVE_PREVIEW is not None:
                raise ValueError("Close the district preview before editing a single shell")
            source, target = building_source(context, match_existing=True)
            if not is_shell(source):
                raise ValueError("Choose an authored shell to edit its faces and edges")
            ACTIVE = AssemblyPreview(context, source, target)
            ACTIVE.begin(context)
        except (ValueError, RuntimeError) as error:
            stop_assembly(context)
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.preview = ACTIVE
        self.preview.window, self.preview.area = context.window, context.area
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if ACTIVE != self.preview or self.preview.closed:
            if ACTIVE == self.preview:
                stop_assembly(context)
            return {'FINISHED'}
        if not self.preview.available(context):
            stop_assembly(context)
            return {'FINISHED'}
        return {'PASS_THROUGH'}

    def cancel(self, context):
        if ACTIVE == self.preview:
            stop_assembly(context)


class BUILDERPRO_OT_finish_assembly(bpy.types.Operator):
    bl_idname = "builderpro.finish_assembly"
    bl_label = "BuilderPro: Finish Assembly Preview"
    bl_options = {'UNDO'}

    apply_preview: BoolProperty(default=True)

    @classmethod
    def poll(cls, context):
        return ACTIVE is not None

    def execute(self, context):
        try:
            if self.apply_preview:
                ACTIVE.apply(context)
            stop_assembly(context)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}
