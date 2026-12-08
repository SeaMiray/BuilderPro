"""Game-engine export baking (shared linked mesh hierarchy) and pre-export cleanup."""

from collections import deque

import bmesh
import bpy
from mathutils import Matrix

from .kit_library import box_uv


def strip_builderpro_metadata(mesh):
    """Remove BuilderPro-specific custom properties and attributes from a mesh datablock."""
    for key in list(mesh.keys()):
        if key.startswith("builderpro_"):
            del mesh[key]
    for attr in list(mesh.attributes):
        if attr.name.startswith("builderpro_"):
            mesh.attributes.remove(attr)


def strip_unused_materials(data):
    """Compact material slots on a mesh to those actually used by polygons; return removed count."""
    if not data.materials:
        return 0
    used = {p.material_index for p in data.polygons if 0 <= p.material_index < len(data.materials)}
    removed = len(data.materials) - len(used)
    if removed <= 0:
        return 0
    kept_slots = sorted(used)
    remap = {old: new for new, old in enumerate(kept_slots)}
    kept_mats = [data.materials[i] for i in kept_slots]
    if data.polygons:
        data.polygons.foreach_set("material_index", [remap.get(p.material_index, 0) for p in data.polygons])
    data.materials.clear()
    for mat in kept_mats:
        data.materials.append(mat)
    data.update()
    return removed


def _strip_loose_bm(bm):
    loose = [v for v in bm.verts if not v.link_faces and not v.link_edges]
    if not loose:
        return 0
    bmesh.ops.delete(bm, geom=loose, context='VERTS')
    return len(loose)


def _fix_inverted_closed_shells_bm(bm):
    bm.faces.ensure_lookup_table()
    visited = set()
    fixed = False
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
                    vol += v0.dot(f.verts[k].co.cross(f.verts[k + 1].co))
            if vol < -1e-6:
                bmesh.ops.recalc_face_normals(bm, faces=comp)
                fixed = True
    return fixed


def apply_object_scale(obj):
    """Bake object scale into mesh vertices (and recalc normals if reflected) and reset scale to (1,1,1)."""
    if obj is None or obj.type != 'MESH' or obj.data is None:
        return False
    sx, sy, sz = obj.scale
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        for v in bm.verts:
            v.co.x *= sx
            v.co.y *= sy
            v.co.z *= sz
        if sx * sy * sz < 0:
            bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        bm.to_mesh(obj.data)
    finally:
        bm.free()
    obj.scale = (1.0, 1.0, 1.0)
    obj.data.update()
    return True


def strip_loose_vertices(mesh):
    """Remove vertices that are not attached to any edge or face (e.g. GN anchor vertices)."""
    bm = bmesh.new()
    removed = 0
    try:
        bm.from_mesh(mesh)
        removed = _strip_loose_bm(bm)
        if removed:
            bm.to_mesh(mesh)
            mesh.update()
    finally:
        bm.free()
    return removed


def fix_inverted_closed_shells(mesh):
    """Recalculate normals for any closed manifold connected component whose signed volume is negative."""
    bm = bmesh.new()
    fixed = False
    try:
        bm.from_mesh(mesh)
        fixed = _fix_inverted_closed_shells_bm(bm)
        if fixed:
            bm.to_mesh(mesh)
            mesh.update()
    finally:
        bm.free()
    return fixed


_fix_inverted_closed_shells = fix_inverted_closed_shells


def cleanup_mesh_for_export(obj, *, strip_unused_materials=True, ensure_uvs=True,
                            strip_loose=True, fix_negative_scale=True, scale=1.0):
    """Clean one mesh object for glTF/FBX game-engine export."""
    if obj is None or obj.type != 'MESH' or obj.data is None:
        return {"loose_removed": 0, "materials_removed": 0, "uv_added": False, "scale_fixed": False}

    data = obj.data
    stats = {"loose_removed": 0, "materials_removed": 0, "uv_added": False, "scale_fixed": False}
    do_scale = fix_negative_scale and min(obj.scale) < 0

    bm = bmesh.new()
    dirty = False
    try:
        bm.from_mesh(data)
        if do_scale:
            sx, sy, sz = obj.scale
            for v in bm.verts:
                v.co.x *= sx
                v.co.y *= sy
                v.co.z *= sz
            if sx * sy * sz < 0:
                bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
            obj.scale = (1.0, 1.0, 1.0)
            stats["scale_fixed"] = True
            dirty = True
        if strip_loose:
            removed = _strip_loose_bm(bm)
            stats["loose_removed"] = removed
            if removed:
                dirty = True
        if _fix_inverted_closed_shells_bm(bm):
            dirty = True
        if dirty:
            bm.to_mesh(data)
            data.update()
    finally:
        bm.free()

    if strip_unused_materials:
        stats["materials_removed"] = globals()["strip_unused_materials"](data)

    if ensure_uvs and data.polygons and len(data.uv_layers) == 0:
        verts = [tuple(v.co * scale) for v in data.vertices]
        box_uv(data, "UVMap", verts, scale)
        stats["uv_added"] = True

    return stats


def _clean_prototype_copy(orig_mesh, *, mirror=False, cleanup=True, scale=1.0):
    copy_mesh = orig_mesh.copy()
    copy_mesh.name = f"{orig_mesh.name}{' · Mirrored' if mirror else ' · Shared'}"
    strip_builderpro_metadata(copy_mesh)
    if mirror or cleanup:
        bm = bmesh.new()
        dirty = False
        try:
            bm.from_mesh(copy_mesh)
            if mirror:
                for v in bm.verts:
                    v.co.x = -v.co.x
                bmesh.ops.reverse_faces(bm, faces=list(bm.faces))
                dirty = True
            if cleanup and _fix_inverted_closed_shells_bm(bm):
                dirty = True
            if dirty:
                bm.to_mesh(copy_mesh)
                copy_mesh.update()
        finally:
            bm.free()
    if cleanup:
        strip_unused_materials(copy_mesh)
        if copy_mesh.polygons and len(copy_mesh.uv_layers) == 0:
            box_uv(copy_mesh, "UVMap", [tuple(v.co * scale) for v in copy_mesh.vertices], scale)
    return copy_mesh


def bake_instanced_hierarchy(context, source, *, cleanup=True):
    """Bake a BuilderPro building into an Empty hierarchy with shared linked instance meshes."""
    from . import modules

    units = context.scene.unit_settings
    scale = units.scale_length if units.system != 'NONE' else 1.0

    # Ensure Geometry Nodes is NOT realizing instances during evaluation.
    modifier = modules.placement_modifier(source)
    realize = (getattr(modifier.properties.inputs, modifier.node_group["builderpro_realize_input"])
               if modifier is not None and modifier.node_group is not None
               and "builderpro_realize_input" in modifier.node_group else None)
    prev_realize = realize.value if realize is not None else False
    depsgraph = context.evaluated_depsgraph_get()
    if realize is not None and prev_realize:
        realize.value = False
        source.update_tag()
        depsgraph.update()

    # Extract primitive instance records immediately (never store DepsgraphObjectInstance).
    records = []
    try:
        for inst in depsgraph.object_instances:
            if not inst.is_instance or inst.parent is None or inst.parent.original != source:
                continue
            if inst.object.type != 'MESH' or inst.object.data is None:
                continue
            orig_mesh = inst.object.original.data
            if orig_mesh is None or len(orig_mesh.polygons) == 0:
                continue
            records.append((orig_mesh, inst.matrix_world.copy(), inst.object.original.name))
    finally:
        if realize is not None and prev_realize:
            realize.value = True
            source.update_tag()

    root = bpy.data.objects.new(f"{source.name} · Export", None)
    root.empty_display_type = 'PLAIN_AXES'
    root.empty_display_size = 0.5 / scale
    target_col = context.collection or (source.users_collection[0] if source.users_collection else context.scene.collection)
    target_col.objects.link(root)
    root.matrix_world = source.matrix_world.copy()
    root_inv = root.matrix_world.inverted()

    # Create clean base shell mesh (without GN modifier or anchor vertices).
    base_mesh = source.data.copy()
    base_mesh.name = f"{source.name} · Base"
    strip_builderpro_metadata(base_mesh)
    base_obj = bpy.data.objects.new(base_mesh.name, base_mesh)
    target_col.objects.link(base_obj)
    base_obj.parent = root
    base_obj.matrix_parent_inverse = Matrix.Identity(4)
    if cleanup:
        cleanup_mesh_for_export(base_obj, scale=scale)
    else:
        strip_loose_vertices(base_mesh)

    # Create instanced child objects sharing deduplicated bpy.types.Mesh datablocks.
    mesh_cache = {}
    mirror_fix = Matrix.Diagonal((-1.0, 1.0, 1.0, 1.0))
    for index, (orig_mesh, world_mat, orig_name) in enumerate(records):
        local_mat = root_inv @ world_mat
        mirrored = local_mat.determinant() < 0
        key = (orig_mesh.as_pointer(), mirrored)
        shared_mesh = mesh_cache.get(key)
        if shared_mesh is None:
            shared_mesh = _clean_prototype_copy(orig_mesh, mirror=mirrored, cleanup=cleanup, scale=scale)
            mesh_cache[key] = shared_mesh
        if mirrored:
            # Move reflection into the already-flipped shared mesh so object scale stays positive.
            local_mat = local_mat @ mirror_fix
        inst_obj = bpy.data.objects.new(f"{orig_name}.{index:04d}", shared_mesh)
        target_col.objects.link(inst_obj)
        inst_obj.parent = root
        inst_obj.matrix_parent_inverse = Matrix.Identity(4)
        inst_obj.matrix_basis = local_mat

    return root
