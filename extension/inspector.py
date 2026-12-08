"""Architectural and game-export quality inspector (linter & quick fix)."""

from collections import defaultdict, deque
from dataclasses import asdict, dataclass
import json

import bmesh
import bpy
from bpy.props import EnumProperty, IntProperty, StringProperty
from mathutils import Vector

from . import export_bake
from .kit_library import box_uv


REPORTS = {}
DEFAULT_MAX_TRIANGLES = 150_000
DEFAULT_MAX_INSTANCES = 20_000
DEFAULT_MAX_MATERIALS = 24
GROUND_EQUIP_PREFIXES = ("eco_tank", "eco_pump", "lp_cylinders", "standing_tap", "equip.eco_", "equip.lp_", "equip.standing_tap")


@dataclass(frozen=True)
class Issue:
    code: str
    severity: str
    category: str
    message: str
    location: tuple[float, float, float]
    object_name: str
    element_type: str = 'OBJECT'
    element_index: int = -1
    fixable: bool = False
    fix_id: str = ''


@dataclass(frozen=True)
class InspectionReport:
    object_name: str
    issues: tuple[Issue, ...]
    metrics: dict

    def to_summary_json(self):
        payload = {
            "object_name": self.object_name,
            "metrics": self.metrics,
            "issues": [asdict(issue) for issue in self.issues[:32]],
        }
        return json.dumps(payload, ensure_ascii=False)


def _scale_factor(context):
    units = context.scene.unit_settings
    return units.scale_length if units.system != 'NONE' else 1.0


def _collect_mesh_stats(obj, world, scale, is_live, issues):
    data = obj.data
    base_tris = 0
    for poly in data.polygons:
        n = len(poly.vertices)
        if n >= 3:
            base_tris += n - 2

    if len(data.polygons) > 0 and len(data.uv_layers) == 0:
        loc = tuple(world.translation)
        issues.append(Issue(
            code="MISSING_UV",
            severity='ERROR',
            category='EXPORT',
            message="Mesh has no UV map layer",
            location=loc,
            object_name=obj.name,
            fixable=True,
            fix_id='REBUILD_UV',
        ))

    used_mat_indices = set()
    bm = bmesh.new()
    ground_z = float('inf')
    try:
        bm.from_mesh(data)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()

        has_anchors = "builderpro_module_slot" in data.attributes
        for v in bm.verts:
            if v.link_faces:
                wz = (world @ v.co).z * scale
                if wz < ground_z:
                    ground_z = wz

        if not has_anchors:
            loose = [v for v in bm.verts if not v.link_faces and not v.link_edges]
            if loose:
                loc = tuple(world @ loose[0].co)
                issues.append(Issue(
                    code="LOOSE_VERTICES",
                    severity='WARNING',
                    category='MESH',
                    message=f"{len(loose)} loose anchor/unlinked vertices present",
                    location=loc,
                    object_name=obj.name,
                    element_type='VERT',
                    element_index=loose[0].index,
                    fixable=True,
                    fix_id='STRIP_LOOSE',
                ))

        degenerate = []
        sig_map = defaultdict(list)
        for face in bm.faces:
            used_mat_indices.add(face.material_index)
            area = face.calc_area() * (scale * scale)
            if area < 1e-6:
                degenerate.append(face)
                continue
            center = world @ face.calc_center_median()
            norm = (world.to_3x3() @ face.normal).normalized() if face.normal.length_squared > 0 else Vector((0, 0, 1))
            key = (
                round(center.x, 3),
                round(center.y, 3),
                round(center.z, 3),
                round(abs(norm.x), 2),
                round(abs(norm.y), 2),
                round(abs(norm.z), 2),
            )
            sig_map[key].append((face.index, center, norm, area))

        if degenerate:
            first = degenerate[0]
            issues.append(Issue(
                code="DEGENERATE_FACES",
                severity='WARNING' if is_live else 'ERROR',
                category='MESH',
                message=f"{len(degenerate)} degenerate zero-area face(s)",
                location=tuple(world @ first.calc_center_median()),
                object_name=obj.name,
                element_type='FACE',
                element_index=first.index,
                fixable=True,
                fix_id='CLEAN_DEGENERATE',
            ))

        zfight_pairs = []
        for group in sig_map.values():
            if len(group) < 2:
                continue
            for i in range(len(group)):
                _, c_a, n_a, area_a = group[i]
                for j in range(i + 1, len(group)):
                    idx_b, c_b, n_b, area_b = group[j]
                    if (c_a - c_b).length < 1e-3 and abs(n_a.dot(n_b)) > 0.999:
                        if abs(area_a - area_b) <= 0.05 * max(area_a, area_b, 1e-6):
                            zfight_pairs.append((idx_b, c_b))
        if zfight_pairs:
            idx, loc = zfight_pairs[0]
            issues.append(Issue(
                code="Z_FIGHTING",
                severity='WARNING',
                category='MESH',
                message=f"{len(zfight_pairs)} overlapping coplanar Z-fighting face pair(s)",
                location=tuple(loc),
                object_name=obj.name,
                element_type='FACE',
                element_index=idx,
                fixable=True,
                fix_id='CLEAN_DEGENERATE',
            ))

        non_manifold = [e for e in bm.edges if len(e.link_faces) > 2]
        if non_manifold:
            mid = world @ ((non_manifold[0].verts[0].co + non_manifold[0].verts[1].co) * 0.5)
            issues.append(Issue(
                code="NON_MANIFOLD_EDGES",
                severity='WARNING',
                category='MESH',
                message=f"{len(non_manifold)} non-manifold edge(s) (>2 adjacent faces)",
                location=tuple(mid),
                object_name=obj.name,
                element_type='EDGE',
                element_index=non_manifold[0].index,
                fixable=False,
            ))

        # Check signed volume of closed connected manifold components.
        visited = set()
        for start in bm.faces:
            if start.index in visited:
                continue
            comp = []
            queue = deque([start])
            visited.add(start.index)
            closed = True
            while queue:
                f = queue.popleft()
                comp.append(f)
                for e in f.edges:
                    if len(e.link_faces) != 2:
                        closed = False
                        continue
                    for other in e.link_faces:
                        if other.index not in visited:
                            visited.add(other.index)
                            queue.append(other)
            if closed and len(comp) >= 4:
                vol = 0.0
                for f in comp:
                    if len(f.verts) < 3:
                        continue
                    v0 = f.verts[0].co
                    for k in range(1, len(f.verts) - 1):
                        v1 = f.verts[k].co
                        v2 = f.verts[k + 1].co
                        vol += v0.dot(v1.cross(v2))
                if vol < -1e-6:
                    c = world @ comp[0].calc_center_median()
                    issues.append(Issue(
                        code="INVERTED_NORMALS",
                        severity='ERROR',
                        category='MESH',
                        message="Closed mesh shell has inverted (inward-facing) normals",
                        location=tuple(c),
                        object_name=obj.name,
                        element_type='FACE',
                        element_index=comp[0].index,
                        fixable=True,
                        fix_id='RECALC_NORMALS',
                    ))
                    break
    finally:
        bm.free()

    unused_slots = [i for i, _slot in enumerate(data.materials) if i not in used_mat_indices]
    if unused_slots:
        issues.append(Issue(
            code="UNUSED_MATERIALS",
            severity='INFO',
            category='EXPORT',
            message=f"{len(unused_slots)} unused material slot(s)",
            location=tuple(world.translation),
            object_name=obj.name,
            fixable=True,
            fix_id='CLEAN_MATERIALS',
        ))

    if ground_z == float('inf'):
        ground_z = world.translation.z * scale

    return base_tris, ground_z


def _collect_instance_metrics(context, obj, scale, ground_z, issues):
    depsgraph = context.evaluated_depsgraph_get()
    # Extract primitive data immediately; never keep DepsgraphObjectInstance across iterations.
    inst_records = []
    mesh_tris = {}
    unique_meshes = set()
    for inst in depsgraph.object_instances:
        orig = inst.object.original
        owned = (
            inst.is_instance
            and inst.parent is not None
            and (inst.parent.original == obj or inst.parent.original.parent == obj)
        )
        if not owned:
            continue
        if inst.object.type != 'MESH' or inst.object.data is None:
            continue
        inst_mesh = inst.object.data
        ptr = inst_mesh.as_pointer()
        unique_meshes.add(ptr)
        if ptr not in mesh_tris:
            tris = sum(max(0, len(p.vertices) - 2) for p in inst_mesh.polygons)
            if inst_mesh.vertices:
                xs = [v.co.x for v in inst_mesh.vertices]
                ys = [v.co.y for v in inst_mesh.vertices]
                zs = [v.co.z for v in inst_mesh.vertices]
                local_center = Vector(((min(xs) + max(xs)) * 0.5, (min(ys) + max(ys)) * 0.5, (min(zs) + max(zs)) * 0.5)) * scale
                local_offset = local_center.length
            else:
                local_offset = 0.0
            mesh_tris[ptr] = (tris, local_offset)
        tris, local_offset = mesh_tris[ptr]
        mat = inst.matrix_world.copy()
        bbox = [mat @ Vector(corner) * scale for corner in inst.object.bound_box]
        min_z = min(p.z for p in bbox) if bbox else mat.translation.z * scale
        inst_records.append((orig.name, ptr, tris, local_offset, tuple(mat.translation), min_z))

    inst_count = len(inst_records)
    inst_tris = sum(rec[2] for rec in inst_records)
    reported_offsets = set()
    floating_count = 0
    buried_count = 0
    first_float = None
    first_buried = None
    for name, ptr, _tris, local_offset, loc, min_z in inst_records:
        if local_offset > 5.0 and ptr not in reported_offsets:
            reported_offsets.add(ptr)
            issues.append(Issue(
                code="LARGE_ORIGIN_OFFSET",
                severity='WARNING',
                category='EXPORT',
                message=f"Kit prototype '{name}' origin is {local_offset:.1f} m from geometry",
                location=loc,
                object_name=obj.name,
            ))
        low_name = name.lower()
        if any(p in low_name for p in GROUND_EQUIP_PREFIXES):
            delta = min_z - ground_z
            if delta > 0.08:
                floating_count += 1
                if first_float is None:
                    first_float = loc
            elif delta < -0.25:
                buried_count += 1
                if first_buried is None:
                    first_buried = loc
    if floating_count:
        issues.append(Issue(
            code="FLOATING_PART",
            severity='WARNING',
            category='GROUNDING',
            message=f"{floating_count} ground equipment part(s) floating > 8 cm above ground",
            location=first_float,
            object_name=obj.name,
        ))
    if buried_count:
        issues.append(Issue(
            code="BURIED_PART",
            severity='WARNING',
            category='GROUNDING',
            message=f"{buried_count} ground equipment part(s) embedded > 25 cm below ground",
            location=first_buried,
            object_name=obj.name,
        ))
    return inst_count, inst_tris, len(unique_meshes)


def inspect_building(context, obj, *, max_triangles=DEFAULT_MAX_TRIANGLES,
                     max_instances=DEFAULT_MAX_INSTANCES, max_materials=DEFAULT_MAX_MATERIALS):
    """Run all architectural and game-export checks on one building or mesh object."""
    if obj is None or obj.type not in ('MESH', 'EMPTY'):
        raise ValueError("Select a valid building object to inspect")

    issues = []
    scale = _scale_factor(context)
    is_live = obj.get("builderpro_version") is not None

    # 1. Scale checks
    for check_obj, label in ((obj, obj.name), (obj.get("builderpro_source"), "Source")):
        if check_obj is None or not isinstance(check_obj, bpy.types.Object):
            continue
        sx, sy, sz = check_obj.scale
        if min(sx, sy, sz) < 0:
            issues.append(Issue(
                code="NEGATIVE_SCALE",
                severity='ERROR',
                category='EXPORT',
                message=f"{label} has negative object scale ({sx:.2f}, {sy:.2f}, {sz:.2f})",
                location=tuple(check_obj.location),
                object_name=check_obj.name,
                fixable=True,
                fix_id='APPLY_SCALE',
            ))
        elif max(abs(sx - 1.0), abs(sy - 1.0), abs(sz - 1.0)) > 1e-4:
            issues.append(Issue(
                code="UNAPPLIED_SCALE",
                severity='WARNING',
                category='EXPORT',
                message=f"{label} has unapplied scale ({sx:.2f}, {sy:.2f}, {sz:.2f})",
                location=tuple(check_obj.location),
                object_name=check_obj.name,
                fixable=True,
                fix_id='APPLY_SCALE',
            ))

    # 2. Metadata warnings
    if obj.type == 'MESH' and obj.data is not None:
        from . import failed_outlets
        outlets = failed_outlets(obj.data)
        if outlets:
            has_overrides = bool(obj.get("builderpro_drain_overrides"))
            issues.append(Issue(
                code="DRAIN_OUTLET_FAILED",
                severity='WARNING',
                category='DRAINAGE',
                message=f"{outlets} downpipe/scupper outlet(s) blocked or fallback",
                location=tuple(obj.matrix_world.translation),
                object_name=obj.name,
                fixable=has_overrides,
                fix_id='CLEAR_DRAIN_OVERRIDES' if has_overrides else '',
            ))
        if conflicts := obj.data.get("builderpro_accessory_conflicts", 0):
            issues.append(Issue(
                code="ACCESSORY_CONFLICTS",
                severity='WARNING',
                category='COLLISION',
                message=f"{conflicts} facade accessory placement(s) skipped due to overlap",
                location=tuple(obj.matrix_world.translation),
                object_name=obj.name,
            ))
        if unbound := obj.data.get("builderpro_unbound_edges", 0):
            issues.append(Issue(
                code="UNBOUND_EDGES",
                severity='WARNING',
                category='MESH',
                message=f"{unbound} tagged edge(s) have no bound trim collection/profile",
                location=tuple(obj.matrix_world.translation),
                object_name=obj.name,
            ))
        if unrouted := obj.data.get("builderpro_unrouted_ac", 0):
            issues.append(Issue(
                code="UNROUTED_AC",
                severity='WARNING',
                category='COLLISION',
                message=f"{unrouted} outdoor AC unit(s) could not find a clear wall route",
                location=tuple(obj.matrix_world.translation),
                object_name=obj.name,
            ))

    # 3. Mesh checks
    base_tris = 0
    ground_z = obj.matrix_world.translation.z * scale
    if obj.type == 'MESH' and obj.data is not None:
        base_tris, ground_z = _collect_mesh_stats(obj, obj.matrix_world, scale, is_live, issues)
        mat_count = len(obj.data.materials)
        uv_count = len(obj.data.uv_layers)
    else:
        children = [c for c in obj.children_recursive if c.type == 'MESH' and c.data is not None]
        mat_set = set()
        uv_count = min((len(c.data.uv_layers) for c in children), default=0)
        for c in children:
            t, gz = _collect_mesh_stats(c, c.matrix_world, scale, False, issues)
            base_tris += t
            ground_z = min(ground_z, gz)
            mat_set.update(m.name for m in c.data.materials if m is not None)
        mat_count = len(mat_set)

    # 4. Evaluated instance metrics
    inst_count, inst_tris, unique_meshes = _collect_instance_metrics(context, obj, scale, ground_z, issues)
    total_tris = base_tris + inst_tris

    if total_tris > max_triangles:
        issues.append(Issue(
            code="BUDGET_TRIANGLES",
            severity='WARNING',
            category='BUDGET',
            message=f"Total triangles {total_tris:,} exceed budget {max_triangles:,}",
            location=tuple(obj.matrix_world.translation),
            object_name=obj.name,
        ))
    if inst_count > max_instances:
        issues.append(Issue(
            code="BUDGET_INSTANCES",
            severity='WARNING',
            category='BUDGET',
            message=f"Instance count {inst_count:,} exceeds budget {max_instances:,}",
            location=tuple(obj.matrix_world.translation),
            object_name=obj.name,
        ))
    if mat_count > max_materials:
        issues.append(Issue(
            code="BUDGET_MATERIALS",
            severity='WARNING',
            category='BUDGET',
            message=f"Material count {mat_count} exceeds budget {max_materials}",
            location=tuple(obj.matrix_world.translation),
            object_name=obj.name,
        ))

    error_count = sum(1 for i in issues if i.severity == 'ERROR')
    warning_count = sum(1 for i in issues if i.severity == 'WARNING')
    info_count = sum(1 for i in issues if i.severity == 'INFO')
    metrics = {
        "triangles": total_tris,
        "base_triangles": base_tris,
        "instances": inst_count,
        "unique_meshes": unique_meshes,
        "materials": mat_count,
        "uv_layers": uv_count,
        "error_count": error_count,
        "warning_count": warning_count,
        "info_count": info_count,
    }
    report = InspectionReport(obj.name, tuple(issues), metrics)
    REPORTS[obj.name] = report
    obj["builderpro_last_inspection"] = report.to_summary_json()
    return report


def inspect_scene(context, objects=None):
    if objects is None:
        sources = {o.get("builderpro_source") for o in context.scene.objects if o.get("builderpro_source")}
        objects = [o for o in context.scene.objects
                   if (o.type == 'MESH' and o not in sources
                       and not (o.hide_render and o.display_type == 'WIRE')
                       and (o.get("builderpro_version") or o.get("builderpro_source") is None))
                   or (o.type == 'EMPTY' and o.children)]
    return [inspect_building(context, obj) for obj in objects]


def _clean_degenerate_and_zfight(context, obj):
    if obj is None or obj.type != 'MESH':
        return False
    scale = _scale_factor(context)
    world = obj.matrix_world
    bm = bmesh.new()
    changed = False
    try:
        bm.from_mesh(obj.data)
        bm.faces.ensure_lookup_table()
        to_remove = set()
        sig_seen = {}
        for face in bm.faces:
            area = face.calc_area() * (scale * scale)
            if area < 1e-6:
                to_remove.add(face)
                continue
            center = world @ face.calc_center_median()
            norm = (world.to_3x3() @ face.normal).normalized() if face.normal.length_squared > 0 else Vector((0, 0, 1))
            key = (
                round(center.x, 3),
                round(center.y, 3),
                round(center.z, 3),
                round(abs(norm.x), 2),
                round(abs(norm.y), 2),
                round(abs(norm.z), 2),
            )
            duplicate = False
            for c_prev, n_prev, area_prev in sig_seen.get(key, ()):
                if (center - c_prev).length < 1e-3 and abs(norm.dot(n_prev)) > 0.999:
                    if abs(area - area_prev) <= 0.05 * max(area, area_prev, 1e-6):
                        duplicate = True
                        break
            if duplicate:
                to_remove.add(face)
            else:
                sig_seen.setdefault(key, []).append((center, norm, area))
        if to_remove:
            bmesh.ops.delete(bm, geom=list(to_remove), context='FACES')
            bm.to_mesh(obj.data)
            obj.data.update()
            changed = True
    finally:
        bm.free()
    return changed


def apply_quick_fix(context, issue: Issue) -> bool:
    obj = bpy.data.objects.get(issue.object_name)
    if obj is None:
        return False
    fix_id = issue.fix_id
    if fix_id == 'APPLY_SCALE':
        return export_bake.apply_object_scale(obj)
    if fix_id == 'REBUILD_UV':
        scale = _scale_factor(context)
        verts = [tuple(v.co * scale) for v in obj.data.vertices]
        box_uv(obj.data, 'UVMap', verts, scale)
        return True
    if fix_id == 'CLEAN_DEGENERATE':
        return _clean_degenerate_and_zfight(context, obj)
    if fix_id == 'RECALC_NORMALS':
        return export_bake.fix_inverted_closed_shells(obj.data)
    if fix_id == 'CLEAN_MATERIALS':
        return export_bake.strip_unused_materials(obj.data) > 0
    if fix_id == 'STRIP_LOOSE':
        return export_bake.strip_loose_vertices(obj.data) > 0
    if fix_id == 'CLEAR_DRAIN_OVERRIDES':
        if "builderpro_drain_overrides" in obj:
            del obj["builderpro_drain_overrides"]
        source = obj.get("builderpro_source")
        settings = obj.get("builderpro_settings")
        if source is not None and settings is not None:
            from . import BuildStage, apply_build, generation_defaults
            stage = BuildStage()
            try:
                resolved = generation_defaults() | dict(settings)
                prepared = stage.prepare(context, source, obj, resolved)
                apply_build(obj.users_collection[0] if obj.users_collection else context.collection,
                            source, resolved, prepared, obj)
            finally:
                stage.clean()
        return True
    return False


class BUILDERPRO_OT_inspect_building(bpy.types.Operator):
    bl_idname = "builderpro.inspect_building"
    bl_label = "BuilderPro: Inspect Building"
    bl_description = "Check mesh sanity, grounding, drainage and game-export budgets"

    scope: EnumProperty(
        name="Scope",
        items=(('ACTIVE', "Active object", "Inspect the active building object"),
               ('SCENE', "All scene buildings", "Inspect all BuilderPro buildings in the scene")),
        default='ACTIVE',
    )

    @classmethod
    def poll(cls, context):
        return context.scene is not None and (context.object is not None or len(context.scene.objects) > 0)

    def execute(self, context):
        try:
            if self.scope == 'SCENE':
                reports = inspect_scene(context)
                errors = sum(r.metrics["error_count"] for r in reports)
                warnings = sum(r.metrics["warning_count"] for r in reports)
                self.report({'WARNING' if errors else 'INFO'},
                            f"Inspected {len(reports)} object(s): {errors} error(s), {warnings} warning(s)")
            else:
                if context.object is None:
                    raise ValueError("Select an object to inspect")
                report = inspect_building(context, context.object)
                m = report.metrics
                self.report({'WARNING' if m["error_count"] else 'INFO'},
                            f"{report.object_name}: {m['triangles']:,} tris, {m['instances']:,} inst, "
                            f"{m['error_count']} error(s), {m['warning_count']} warning(s)")
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class BUILDERPRO_OT_focus_issue(bpy.types.Operator):
    bl_idname = "builderpro.focus_issue"
    bl_label = "BuilderPro: Focus Issue"
    bl_description = "Select the affected object/element and center the viewport on the issue"
    bl_options = {'INTERNAL'}

    object_name: StringProperty()
    issue_index: IntProperty(min=0, default=0)

    def execute(self, context):
        report = REPORTS.get(self.object_name)
        if report is None or self.issue_index >= len(report.issues):
            return {'CANCELLED'}
        issue = report.issues[self.issue_index]
        target = bpy.data.objects.get(issue.object_name)
        if target is not None and target.name in context.view_layer.objects:
            if context.mode == 'OBJECT':
                from . import select
                select(context, target)
            if target.type == 'MESH' and context.edit_object == target and issue.element_index >= 0:
                bm = bmesh.from_edit_mesh(target.data)
                if issue.element_type == 'FACE':
                    bm.faces.ensure_lookup_table()
                    for f in bm.faces:
                        f.select_set(f.index == issue.element_index)
                elif issue.element_type == 'EDGE':
                    bm.edges.ensure_lookup_table()
                    for e in bm.edges:
                        e.select_set(e.index == issue.element_index)
                elif issue.element_type == 'VERT':
                    bm.verts.ensure_lookup_table()
                    for v in bm.verts:
                        v.select_set(v.index == issue.element_index)
                bmesh.update_edit_mesh(target.data, loop_triangles=False, destructive=False)
        for area in context.screen.areas if context.screen else ():
            if area.type == 'VIEW_3D' and area.spaces.active and area.spaces.active.region_3d:
                r3d = area.spaces.active.region_3d
                r3d.view_location = Vector(issue.location)
                r3d.view_distance = min(r3d.view_distance, 4.5 / _scale_factor(context))
                area.tag_redraw()
        return {'FINISHED'}


class BUILDERPRO_OT_quick_fix_issue(bpy.types.Operator):
    bl_idname = "builderpro.quick_fix_issue"
    bl_label = "BuilderPro: Quick Fix Issue"
    bl_description = "Apply an automated fix for the selected issue and re-inspect"
    bl_options = {'REGISTER', 'UNDO'}

    object_name: StringProperty()
    issue_index: IntProperty(min=0, default=0)

    def execute(self, context):
        report = REPORTS.get(self.object_name)
        if report is None or self.issue_index >= len(report.issues):
            return {'CANCELLED'}
        issue = report.issues[self.issue_index]
        if not issue.fixable:
            return {'CANCELLED'}
        apply_quick_fix(context, issue)
        root = bpy.data.objects.get(self.object_name)
        if root is not None:
            inspect_building(context, root)
        return {'FINISHED'}


class BUILDERPRO_OT_quick_fix_all(bpy.types.Operator):
    bl_idname = "builderpro.quick_fix_all"
    bl_label = "BuilderPro: Quick Fix All"
    bl_description = "Apply all safe automated fixes for the inspected object"
    bl_options = {'REGISTER', 'UNDO'}

    object_name: StringProperty()

    def execute(self, context):
        name = self.object_name or (context.object.name if context.object else "")
        report = REPORTS.get(name)
        if report is None:
            target = bpy.data.objects.get(name)
            if target is None:
                return {'CANCELLED'}
            report = inspect_building(context, target)
        fixed = 0
        for issue in report.issues:
            if issue.fixable and apply_quick_fix(context, issue):
                fixed += 1
        target = bpy.data.objects.get(name)
        if target is not None:
            inspect_building(context, target)
        self.report({'INFO'}, f"Applied {fixed} quick fix(es)")
        return {'FINISHED'}


class BUILDERPRO_PT_inspector(bpy.types.Panel):
    bl_label = "Inspector"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BuilderPro"
    bl_parent_id = 'BUILDERPRO_PT_launch'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        row = layout.row(align=True)
        op = row.operator("builderpro.inspect_building", text="Inspect building", icon='VIEWZOOM')
        op.scope = 'ACTIVE'
        op_all = row.operator("builderpro.inspect_building", text="All", icon='SCENE_DATA')
        op_all.scope = 'SCENE'
        obj = context.object
        report = REPORTS.get(obj.name) if obj is not None else None
        if report is None:
            layout.label(text="Run Inspect building to validate mesh & export budget.")
            return
        m = report.metrics
        box = layout.box()
        box.label(text=f"Tris: {m['triangles']:,}  ·  Inst: {m['instances']:,}  ·  Meshes: {m['unique_meshes']}")
        box.label(text=f"Mats: {m['materials']}  ·  UVs: {m['uv_layers']}  ·  "
                       f"Err: {m['error_count']}  Warn: {m['warning_count']}")
        if any(issue.fixable for issue in report.issues):
            fix_all = layout.operator("builderpro.quick_fix_all", text="Quick fix all", icon='MODIFIER_ON')
            fix_all.object_name = report.object_name
        if not report.issues:
            layout.label(text="No issues detected", icon='CHECKMARK')
            return
        for idx, issue in enumerate(report.issues[:15]):
            line = layout.row(align=True)
            icon = 'ERROR' if issue.severity == 'ERROR' else ('INFO' if issue.severity == 'INFO' else 'LIBRARY_DATA_BROKEN')
            line.label(text=issue.message, icon=icon)
            focus = line.operator("builderpro.focus_issue", text="", icon='RESTRICT_SELECT_OFF')
            focus.object_name = report.object_name
            focus.issue_index = idx
            if issue.fixable:
                fix = line.operator("builderpro.quick_fix_issue", text="", icon='TOOL_SETTINGS')
                fix.object_name = report.object_name
                fix.issue_index = idx
        if len(report.issues) > 15:
            layout.label(text=f"... and {len(report.issues) - 15} more issue(s)")


OPERATOR_CLASSES = (
    BUILDERPRO_OT_inspect_building,
    BUILDERPRO_OT_focus_issue,
    BUILDERPRO_OT_quick_fix_issue,
    BUILDERPRO_OT_quick_fix_all,
)
PANEL_CLASSES = (BUILDERPRO_PT_inspector,)
CLASSES = (*OPERATOR_CLASSES, *PANEL_CLASSES)
