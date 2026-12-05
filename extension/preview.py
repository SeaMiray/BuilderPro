"""Stage district candidates while keeping the selected district editable."""

import bpy
from mathutils import Vector

from . import (DistrictStage, apply_district_draft, create_footprint, district_base,
               district_lots, failed_outlets, modules)
from .district import LOT_EDIT_KEYS, LOT_IDENTITY_KEYS, apply_lot_edits, street_row
from .geometry import segments


class DistrictPreview:
    def __init__(self, context, seed, era, weights, townscape="STANDARD", keep_existing=False, street=None):
        if not any(weights):
            raise ValueError("Set a positive weight for at least one building type")
        self.seed = seed
        self.era = era
        self.weights = weights
        self.townscape = townscape
        self.destination = context.collection
        self.view_layer = context.view_layer
        self.space = context.space_data if context.area and context.area.type == 'VIEW_3D' else None
        self.active_before = context.view_layer.objects.active
        self.selected_before = tuple(context.selected_objects)
        self.stage = DistrictStage()
        self.collection = bpy.data.collections.new("BuilderPro · Temporary preview")
        self.objects = {}
        self.drafts = {}
        self.hidden = {}
        self.outlet_warnings = {}
        self.temporary_sources = []
        self.closed = False
        try:
            context.scene.collection.children.link(self.collection)
            self.collection.hide_render = True
            if street is not None:
                self.create_street(context, *street)
            self.lots = list(district_lots(context, self.temporary_sources if street is not None else None))
            if not self.lots:
                raise ValueError("Select at least one footprint or district building")
            self.outlet_warnings = {i: failed_outlets(lot.target.data) for i, lot in enumerate(self.lots)
                                    if lot.target is not None}
            self.locks = {i for i, lot in enumerate(self.lots)
                          if lot.target is not None and lot.target.get("builderpro_batch_locked")}
            self.active = 0 if len(self.lots) == 1 else None
            self.refresh(context, initial=True, keep_existing=keep_existing)
        except Exception:
            self.close()
            raise

    def create_street(self, context, count, width, depth, gap, street_width, both_sides, varied=False):
        units = context.scene.unit_settings
        scale = units.scale_length if units.system != 'NONE' else 1
        cursor = context.scene.cursor.location
        for row, sign in enumerate((1, -1) if both_sides else (1,)):
            plots = street_row(count, width, depth, gap, 2 * self.seed + row, varied)
            for index, (x, lot_width, lot_depth, setback) in enumerate(plots, 1):
                y = sign * ((street_width + lot_depth) / 2 + setback)
                position = cursor + Vector((x / scale, y / scale, 0))
                key = f"{'North' if row == 0 else 'South'} lot {index:02}"
                source = create_footprint(self.collection, position, lot_width, lot_depth, scale,
                                          opposite=row == 1, name=key)
                self.temporary_sources.append(source)
                source.hide_set(True, view_layer=self.view_layer)
                source["builderpro_lot_key"] = key

    def refresh(self, context, *, roofs_only=False, initial=False, keep_existing=False):
        if roofs_only and self.active is not None:
            indices = (self.active,)
        else:
            indices = range(len(self.lots))
        seed = self.seed if initial else (self.seed + 1) % (2**31)
        work = {}
        try:
            for index in indices:
                if index in self.locks:
                    continue
                lot = self.lots[index]
                if keep_existing and lot.target is not None:
                    continue
                base = self.drafts.get(index)
                if roofs_only and base is None:
                    if lot.target is None:
                        continue
                    base = district_base(lot)
                current = self.drafts.get(index)
                work[index] = self.stage.build(context, lot, seed, self.era, self.weights,
                                               base if roofs_only else None,
                                               current.drain_overrides if current else None,
                                               self.townscape, current.lot_edits if current else None)
        except Exception:
            for draft in work.values():
                self.stage.discard(draft)
            raise
        for index, draft in work.items():
            self.replace(index, draft)
        if work:
            self.seed = seed
        self.select(self.active)
        return len(work)

    def replace(self, index, draft):
        position, mesh, tree = draft.data
        obj = self.objects.get(index)
        old = self.drafts.get(index)
        if obj is None:
            obj = bpy.data.objects.new(f"Preview · {draft.lot.source.name}", mesh)
            self.objects[index] = obj
            self.collection.objects.link(obj)
            obj.hide_render = True
            obj.hide_select = True
            if self.space is not None and self.space.local_view:
                obj.local_view_set(self.space, True)
            original = draft.lot.target
            if original is not None and original.name in self.view_layer.objects:
                self.hidden[original] = original.hide_get(view_layer=self.view_layer)
                original.hide_set(True, view_layer=self.view_layer)
        else:
            obj.data = mesh
        obj.location = position
        modifier = modules.placement_modifier(obj)
        if tree is not None:
            if modifier is None:
                modifier = obj.modifiers.new("BuilderPro Modules", 'NODES')
            modifier.node_group = tree
            obj[modules.TREE_KEY] = tree
        elif modifier is not None:
            obj.modifiers.remove(modifier)
            del obj[modules.TREE_KEY]
        self.drafts[index] = draft
        self.outlet_warnings[index] = failed_outlets(mesh)
        if old:
            self.stage.discard(old)

    def select(self, index):
        self.active = index

    def pick(self, obj):
        for index, lot in enumerate(self.lots):
            visible = self.objects.get(index) or lot.target
            if obj == visible:
                self.select(index)
                return True
        return False

    def toggle_lock(self):
        if self.active is None:
            return False
        if self.active in self.locks:
            self.locks.remove(self.active)
        else:
            self.locks.add(self.active)
        return True

    def lot_state(self, index):
        return self.drafts[index] if index in self.drafts else district_base(self.lots[index])

    def edit_lot(self, context, index, changes, reset=False):
        if index is None or index in self.locks:
            raise ValueError("Choose an unlocked building before editing.")
        base = self.lot_state(index)
        edits = {} if reset else base.lot_edits | {
            key: value for key, value in changes.items() if key in LOT_EDIT_KEYS}
        if not reset and not changes:
            return
        if reset or any(key in LOT_IDENTITY_KEYS for key in changes):
            draft = self.stage.build(context, base.lot, self.seed, self.era, self.weights,
                                     overrides=base.drain_overrides, townscape=self.townscape,
                                     lot_edits=edits)
        else:
            settings = apply_lot_edits(base.settings, edits)
            draft = self.stage.build_settings(context, base.lot, settings, base.identity,
                                              base.drain_overrides, edits)
        self.replace(index, draft)
        self.select(index)

    def move_drain(self, context, point):
        index = self.active
        if index is None or index in self.locks:
            raise ValueError("Choose an unlocked building first.")
        lot = self.lots[index]
        base = self.drafts.get(index)
        if base is None:
            base = district_base(lot)
        units = context.scene.unit_settings
        scale = units.scale_length if units.system != 'NONE' else 1
        hit = ((Vector(point) - lot.source.matrix_world.translation) * scale).to_2d()
        options = []
        for side, (start, end) in enumerate(segments(lot.outline), 1):
            a, b = Vector(start), Vector(end)
            axis = b - a
            t = min(1.0, max(0.0, (hit - a).dot(axis) / axis.length_squared))
            options.append(((hit - a - t * axis).length_squared, str(side), t))
        _, side, position = min(options)
        overrides = {key: value for key, value in base.drain_overrides.items()
                     if base.settings["style"] != 'FLAT' or key.startswith("A")}
        overrides[side] = position
        draft = self.stage.build_settings(context, lot, base.settings, base.identity, overrides, base.lot_edits)
        entry = draft.data[1].get("builderpro_drain_report", {}).get(side, {})
        if entry.get("status") != 'MANUAL':
            self.stage.discard(draft)
            raise ValueError("This position is blocked or the roof cannot drain to this side.")
        self.replace(index, draft)
        self.select(index)

    def warning_count(self):
        return sum(self.outlet_warnings.values())

    def apply(self, context):
        if not self.destination.is_editable:
            raise ValueError("The destination collection is unavailable")
        scene_objects = context.scene.objects
        for lot in self.lots:
            if lot.source.name not in scene_objects or (lot.target is not None and
                        (lot.target.name not in scene_objects or not lot.target.is_editable)):
                raise ValueError("A source or its existing building changed during preview")
        for source in self.temporary_sources:
            self.destination.objects.link(source)
            self.collection.objects.unlink(source)
            source.hide_set(False, view_layer=self.view_layer)
        self.temporary_sources.clear()
        for index, lot in enumerate(self.lots):
            draft = self.drafts.get(index)
            target = apply_district_draft(self.destination, draft) if draft else lot.target
            if target is not None:
                target["builderpro_batch_locked"] = index in self.locks
        count = len(self.drafts)
        self.close()
        return count

    def close(self):
        if self.closed:
            return
        self.closed = True
        for obj in self.objects.values():
            if obj.name in bpy.data.objects:
                bpy.data.objects.remove(obj, do_unlink=True)
        self.objects.clear()
        for source in self.temporary_sources:
            mesh = source.data
            bpy.data.objects.remove(source, do_unlink=True)
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        self.temporary_sources.clear()
        if self.collection.name in bpy.data.collections:
            bpy.data.collections.remove(self.collection)
        for obj, hidden in self.hidden.items():
            if obj.name in self.view_layer.objects:
                obj.hide_set(hidden, view_layer=self.view_layer)
        self.hidden.clear()
        for obj in self.selected_before:
            if obj.name in self.view_layer.objects and not obj.hide_get(view_layer=self.view_layer):
                obj.select_set(True, view_layer=self.view_layer)
        if self.active_before is not None and self.active_before.name in self.view_layer.objects:
            self.view_layer.objects.active = self.active_before
        self.stage.clean()
