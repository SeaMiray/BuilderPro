"""Place edge collections and profiles on authored shells."""

from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import blake2b
from functools import cmp_to_key
from itertools import accumulate
from math import floor
from random import Random
from struct import pack, unpack

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from mathutils import Matrix, Vector
from mathutils.geometry import interpolate_bezier, normal

from .edge_bending import bend_module, bend_parts, compare_members, matching_seam_caps, path_frames
from .geometry import HORIZONTAL_SLOT, MAX_ANCHORS, VERTICAL_SLOT, footprint, segments
from .warping import MAX_PART_TRIANGLES, collection_bounds_points, object_bounds_points


EDGE_MODULE = "builderpro_shell_edge_slot"
EDGE_REVIEW = "builderpro_migration_edge_review"
CREASE_EDGE = "crease_edge"
NATIVE_TRIMS = "builderpro_native_trims"
TRIM_CHANNELS = "ABCDEFGHIJ"
HORIZONTAL_TRIMS = tuple(range(62, 72))
VERTICAL_TRIMS = tuple(range(72, 82))
TRIM_SLOTS = HORIZONTAL_TRIMS + VERTICAL_TRIMS
# Match Blender's stored float at the exact boundary between channels.
TRIM_CUTOFFS = tuple(unpack('f', pack('f', index / 10))[0] for index in range(1, 10))
ROOF_CREASE_SLOT = 84
EDGE_LABELS = {
    HORIZONTAL_SLOT: "Horizontal A",
    VERTICAL_SLOT: "Vertical A",
    49: "Horizontal B",
    50: "Vertical B",
    51: "Top edge",
    52: "Horizontal A profile",
    53: "Horizontal B profile",
    54: "Vertical A profile",
    55: "Vertical B profile",
    56: "Top edge profile",
    ROOF_CREASE_SLOT: "Roof crease",
    **{slot: f"Trim {letter} · Horizontal" for slot, letter in zip(HORIZONTAL_TRIMS, TRIM_CHANNELS)},
    **{slot: f"Trim {letter} · Vertical" for slot, letter in zip(VERTICAL_TRIMS, TRIM_CHANNELS)},
}
EDGE_SLOTS = tuple(EDGE_LABELS)
LEGACY_COLLECTION_SLOTS = (HORIZONTAL_SLOT, VERTICAL_SLOT, 49, 50, 51)
PROFILE_SLOTS = (52, 53, 54, 55, 56)
EDGE_CHOICES = tuple((str(slot), label, f"Collection slot {slot}", slot) for slot, label in EDGE_LABELS.items())
PLACEMENT_MODES = (
    ('REPEAT', "Repeat collection", "Fit whole copies along each tagged edge"),
    ('STRETCH', "Fit collection", "Stretch a single collection along the edge"),
    ('PROFILE', "Sweep profile", "Extrude a single-face YZ profile along tagged edges"),
)
PART_SELECTION = (
    ('COLLECTION', "Whole collection", "Place the entire collection at each point"),
    ('ORDERED', "Cycle by name", "Cycle through objects and child collections in name order"),
    ('RANDOM', "Seeded random", "Pick one object or child collection at each point using a saved seed"),
)
LAYOUT_DEFAULTS = {"spacing": 0.0, "clearance": 0.0, "offset_out": 0.0, "offset_up": 0.0,
                   "part_selection": 'COLLECTION', "seed": 0, "follow_path": False, "bend_mesh": False,
                   "use_wall_booleans": False, "miter_corners": False, "scale_x": 1.0, "scale_y": 1.0,
                   "scale_z": 1.0, "scale_random": 0.0, "offset_jitter": 0.0, "uv_scale": 1.0}
UP = Vector((0, 0, 1))


def layout_key(slot):
    return f"builderpro_shell_edge_layout_{slot}"


@dataclass
class EdgeSpan:
    slot: int
    first: int
    last: int
    start: Vector
    end: Vector
    tangent: Vector
    inward: Vector
    upright: Vector
    length: float


def _curve_profile_points(obj, scale, label):
    if not obj.data.splines:
        raise ValueError(f"{label} curve has no splines")
    spline = obj.data.splines[0]
    coords = []
    if spline.type == 'BEZIER':
        pts = spline.bezier_points
        count = len(pts)
        res = max(2, spline.resolution_u)
        segs = count if spline.use_cyclic_u else count - 1
        for i in range(segs):
            a = pts[i]
            b = pts[(i + 1) % count]
            sampled = interpolate_bezier(a.co, a.handle_right, b.handle_left, b.co, res + 1)
            coords.extend(sampled[:-1] if i < segs - 1 or spline.use_cyclic_u else sampled)
    else:
        coords = [Vector(p.co[:3]) for p in spline.points]
    return [c * scale for c in coords], bool(spline.use_cyclic_u)


def check_profile(obj, scale, slot, axes='YZ'):
    label = f"Edge slot {slot} profile"
    if not isinstance(obj, bpy.types.Object) or obj.type not in ('MESH', 'CURVE'):
        raise ValueError(f"{label} must be a single-face mesh or curve")
    if obj.type == 'CURVE':
        coords, is_closed = _curve_profile_points(obj, scale, label)
        material = next((s.material for s in obj.material_slots if s.material), None)
    else:
        if len(obj.data.polygons) != 1:
            raise ValueError(f"{label} must be a single-face mesh or curve")
        face = obj.data.polygons[0]
        coords = [obj.data.vertices[index].co * scale for index in face.vertices]
        is_closed = True
        material = obj.material_slots[face.material_index].material if face.material_index < len(obj.material_slots) else None
    if axes == 'XY':
        if any(abs(point.z) > 0.001 for point in coords):
            raise ValueError(f"{label} must lie on the local XY plane")
        points = [(-point.x, point.y) for point in coords]
    else:
        if any(abs(point.x) > 0.001 for point in coords):
            raise ValueError(f"{label} must lie on the local YZ plane")
        points = [(point.y, point.z) for point in coords]
    if is_closed:
        section = footprint(points, label, 0.001, 0.000001)
    else:
        if len(points) < 2:
            raise ValueError(f"{label} open curve needs at least 2 points")
        section = list(dict.fromkeys(points))
    return section, material or "Edge Trim", is_closed


def collection_envelope(collection, scale, depsgraph, picking, slot):
    per_variant = ()
    if picking:
        # Collection Info resets the direct children to their own origins in pick mode.
        members = sorted([*collection.children, *collection.objects], key=cmp_to_key(compare_members))
        bounds = [(member.name, [p.x for p in (
            object_bounds_points(member, depsgraph, Matrix.Identity(4), (collection,))
            if isinstance(member, bpy.types.Object) else collection_bounds_points(member, depsgraph))])
                  for member in members]
        for name, xs in bounds:
            if not xs or (max(xs) - min(xs)) * scale < 0.001:
                raise ValueError(f"Edge slot {slot} alternative {name} needs measurable geometry along local X")
        per_variant = tuple((min(xs) * scale, max(xs) * scale) for _, xs in bounds)
        xs = [x for _, coordinates in bounds for x in coordinates]
    else:
        bounds = ()
        xs = [p.x for p in collection_bounds_points(collection, depsgraph)]
    if not xs or (max(xs) - min(xs)) * scale < 0.001:
        raise ValueError(f"Edge slot {slot} requires measurable mesh geometry along local X")
    return (min(xs) * scale, max(xs) * scale), len(bounds), per_variant


def edge_spans(data, vertices, mirrored, tagged):
    keys = {frozenset(edge.vertices) for edge, _ in tagged}
    adjacent = defaultdict(list)
    for face in data.polygons:
        indices = list(face.vertices)
        if mirrored:
            indices.reverse()
        boundary = [(a, b) for a, b in segments(indices) if frozenset((a, b)) in keys]
        if not boundary:
            continue
        facing = normal([vertices[index] for index in indices])
        for a, b in boundary:
            edge_axis = (vertices[b] - vertices[a]).normalized()
            # On a roof boundary use the side of the face instead of its nearly vertical normal.
            hint = facing if abs(facing.z) < 0.65 else edge_axis.cross(facing)
            hint.z = 0
            adjacent[frozenset((a, b))].append((hint.normalized(), abs(facing.z) < 0.65))
    for edge, slot in tagged:
        a, b = sorted(edge.vertices, key=lambda index: (*vertices[index], index))
        tangent = vertices[b] - vertices[a]
        length = tangent.length
        if length < 0.001:
            continue
        tangent.normalize()
        hints = adjacent[frozenset((a, b))]
        preferred = [hint for hint, is_wall in hints if is_wall] or [hint for hint, _ in hints]
        outward = sum(preferred, Vector((0, 0, 0)))
        if slot in VERTICAL_TRIMS or (slot not in HORIZONTAL_TRIMS and abs(tangent.z) > 0.985):
            if tangent.z < 0:
                a, b, tangent = b, a, -tangent
            if outward.length < 1e-6:
                outward = Vector((0, -1, 0))
            inward = (-outward + tangent * outward.dot(tangent)).normalized()
            upright = tangent.cross(inward)
        else:
            inward = UP.cross(tangent).normalized()
            if inward.dot(outward) > 1e-6:
                a, b, tangent, inward = b, a, -tangent, -inward
            upright = tangent.cross(inward)
        yield EdgeSpan(slot, a, b, vertices[a], vertices[b], tangent, inward, upright, length)


def connected_paths(spans, allow_right_angles=False):
    """Trace same-direction runs, optionally connecting 90-degree corners when miter_corners is set."""
    starts = {span.first: i for i, span in enumerate(spans)}
    degree = Counter(vertex for span in spans for vertex in (span.first, span.last))
    min_tangent_dot = -0.05 if allow_right_angles else 0.707107
    following = {}
    for index, span in enumerate(spans):
        next_index = starts.get(span.last)
        if next_index is None or degree[span.last] != 2:
            continue
        next_span = spans[next_index]
        if span.tangent.dot(next_span.tangent) >= min_tangent_dot and span.upright.dot(next_span.upright) >= 0.707107:
            following[index] = next_index
    incoming = set(following.values())
    visited = set()
    order = sorted(range(len(spans)), key=lambda i: (i in incoming, spans[i].first, spans[i].last))
    for start in order:
        if start in visited:
            continue
        path = []
        index = start
        while index is not None and index not in visited:
            visited.add(index)
            path.append(spans[index])
            index = following.get(index)
        yield tuple(path), index == start


def _clip_span_openings(span, cut_volumes):
    if not cut_volumes:
        return (span,)
    blocked = []
    for origin, tangent, upright, outward, x0, x1, z0, z1, thick in cut_volumes:
        # Check span midpoint / endpoints depth relative to opening plane.
        d_start = outward.dot(span.start - origin)
        d_end = outward.dot(span.end - origin)
        if max(d_start, d_end) < -thick - 0.1 or min(d_start, d_end) > 0.25:
            continue
        za, zb = upright.dot(span.start - origin), upright.dot(span.end - origin)
        if max(za, zb) < z0 or min(za, zb) > z1:
            continue
        pa, pb = tangent.dot(span.start - origin), tangent.dot(span.end - origin)
        dp = pb - pa
        if abs(dp) < 1e-6:
            if x0 <= pa <= x1:
                return ()
            continue
        t0, t1 = sorted(((x0 - pa) / dp, (x1 - pa) / dp))
        t0, t1 = max(0.0, t0), min(1.0, t1)
        if t1 - t0 > 1e-4:
            blocked.append((t0 * span.length, t1 * span.length))
    if not blocked:
        return (span,)
    blocked.sort()
    merged = []
    for a, b in blocked:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    intervals = []
    cur = 0.0
    for a, b in merged:
        if a - cur >= 0.01:
            intervals.append((cur, a))
        cur = max(cur, b)
    if span.length - cur >= 0.01:
        intervals.append((cur, span.length))
    out = []
    for seg_i, (a, b) in enumerate(intervals):
        first_v = span.first if a <= 1e-5 else -1 - seg_i * 2
        last_v = span.last if abs(b - span.length) <= 1e-5 else -2 - seg_i * 2
        out.append(EdgeSpan(span.slot, first_v, last_v, span.start + span.tangent * a,
                            span.start + span.tangent * b, span.tangent, span.inward, span.upright, b - a))
    return tuple(out)


def place_collection(mesh, path, closed, layout, bounds, variants, per_variant, parts, budget):
    ends = tuple(accumulate(span.length for span in path))
    length = ends[-1]
    sx_user = max(0.05, layout.get("scale_x", 1.0))
    sy_user = max(0.05, layout.get("scale_y", 1.0))
    sz_user = max(0.05, layout.get("scale_z", 1.0))
    low, high = bounds[0] * sx_user, bounds[1] * sx_user
    size = high - low
    clearance = layout.get("clearance", 0.0)
    available = length - 2 * clearance
    if available < 0.001:
        return False, budget
    stretch = layout.get("mode") == 'STRETCH'
    spacing_cfg = layout.get("spacing", 0.0)
    use_per_variant = bool(per_variant and variants and not stretch and spacing_cfg <= 0.0)

    random = None
    if (variants and layout.get("part_selection") == 'RANDOM') or layout.get("scale_random", 0.0) > 0 or layout.get("offset_jitter", 0.0) > 0:
        first_v, last_v = sorted((path[0].first, path[-1].last))
        key = f"{layout.get('seed', 0)}:{path[0].slot}:{first_v}:{last_v}"
        random = Random(int.from_bytes(blake2b(key.encode("ascii"), digest_size=8).digest(), "big"))

    placements_plan = []
    if use_per_variant:
        # Advance sequentially using each picked variant's exact scaled bounds so wider items don't overlap.
        cursor = clearance
        idx = 0
        while True:
            pick = random.randrange(variants) if (random and layout.get("part_selection") == 'RANDOM') else idx % variants
            v_low, v_high = per_variant[pick][0] * sx_user, per_variant[pick][1] * sx_user
            v_size = max(0.001, v_high - v_low)
            if cursor + v_size > length - clearance + 1e-6:
                break
            station = cursor + v_size * 0.5
            ref = (v_low + v_high) * 0.5
            placements_plan.append((station, pick, ref, 1.0))
            cursor += v_size
            idx += 1
        count = len(placements_plan)
    else:
        step = max(size, spacing_cfg)
        if not stretch and closed and not clearance and available + 1e-6 >= size:
            count = max(1, floor((available + 1e-6) / step))
            step = available / count
        else:
            count = 1 if stretch else max(0, floor((available - size + 1e-6) / step) + 1)
        factor = available / size if stretch else 1.0
        reference = (low + high) / 2 * factor
        for index in range(count):
            station = length / 2 + (index - (count - 1) / 2) * step
            pick = (random.randrange(variants) if (random and layout.get("part_selection") == 'RANDOM') else index % variants) if variants else 0
            placements_plan.append((station, pick, reference, factor))

    if not parts and len(mesh.anchors) + count > MAX_ANCHORS:
        raise ValueError("Increase the edge module spacing or split the shell")
    offset_out = layout.get("offset_out", 0.0)
    offset_up = layout.get("offset_up", 0.0)
    scale_rand = layout.get("scale_random", 0.0)
    offset_jit = layout.get("offset_jitter", 0.0)
    frames = path_frames(path, closed) if parts else None
    rotations = ([tuple(Matrix((span.tangent, span.inward, span.upright)).transposed().to_euler()) for span in path]
                 if not parts else None)
    for station, pick, reference, factor in placements_plan:
        jitter_s = 1.0 + (random.uniform(-scale_rand, scale_rand) if random and scale_rand else 0.0)
        jitter_out = offset_out + (random.uniform(-offset_jit, offset_jit) if random and offset_jit else 0.0)
        jitter_up = offset_up + (random.uniform(-offset_jit, offset_jit) if random and offset_jit else 0.0)
        if parts:
            join_seam = stretch and closed and not clearance and matching_seam_caps(parts[pick], bounds)
            budget = bend_module(mesh, parts[pick], path, frames, ends, station, reference,
                                 factor * sx_user * jitter_s, jitter_out, jitter_up, budget, join_seam)
            continue
        segment = max(0, min(len(path) - 1, bisect_right(ends, station)))
        span = path[segment]
        distance = station - (ends[segment - 1] if segment else 0.0)
        position = span.start + span.tangent * (distance - reference) - span.inward * jitter_out + span.upright * jitter_up
        sx_final, sy_final, sz_final = factor * sx_user * jitter_s, sy_user * jitter_s, sz_user * jitter_s
        if abs(sx_final - 1.0) > 1e-6 or abs(sy_final - 1.0) > 1e-6 or abs(sz_final - 1.0) > 1e-6:
            mesh.anchor_scales[len(mesh.anchors)] = (sx_final, sy_final, sz_final)
        if variants:
            mesh.anchor_variants[len(mesh.anchors)] = pick
        mesh.anchors.append((tuple(position), rotations[segment], span.slot))
    return count > 0, budget


def profile_joins(spans, layouts, profiles):
    ends = defaultdict(list)
    for span in spans:
        if layouts[span.slot].get("mode") != 'PROFILE' or layouts[span.slot].get("clearance", 0) > 0:
            continue
        ends[span.slot, span.first].append((span, True))
        ends[span.slot, span.last].append((span, False))
    joins = {}
    for (slot, vertex), pair in ends.items():
        if len(pair) != 2:
            continue
        (a, first), (b, other_first) = pair
        if first == other_first or a.upright.dot(b.upright) < 0.999999:
            continue
        base = 1 + a.inward.dot(b.inward)
        if base < 0.12:
            continue
        miter = (a.inward + b.inward) / base
        width = max(abs(y - layouts[slot].get("offset_out", 0.0)) for y, _ in profiles[slot][0])
        if all(abs(miter.dot(span.tangent)) * width < span.length * 0.45 for span in (a, b)):
            joins[slot, vertex] = (miter, (a.upright + b.upright).normalized())
    return joins


def sweep_profile(mesh, span, layout, section, role, joins, is_closed=True):
    clearance = layout.get("clearance", 0)
    if 2 * clearance + 0.001 > span.length:
        return False
    sy = layout.get("scale_y", 1.0)
    sz = layout.get("scale_z", 1.0)
    uv_s = layout.get("uv_scale", 1.0)
    sides, caps = [], []
    for origin, vertex, sign in ((span.start, span.first, 1), (span.end, span.last, -1)):
        joined = joins.get((span.slot, vertex))
        inward, upright = joined or (span.inward, span.upright)
        point = origin + span.tangent * (sign * clearance)
        sides.append([point + inward * (y * sy - layout.get("offset_out", 0.0))
                      + upright * (z * sz + layout.get("offset_up", 0.0)) for y, z in section])
        caps.append(joined is None)
    start, end = sides
    if is_closed:
        if caps[0]:
            mesh.face(start[::-1], role)
        if caps[1]:
            mesh.face(end, role)
    seg_len = span.length - 2 * clearance
    edge_count = len(start) if is_closed else len(start) - 1
    perim = 0.0
    for i in range(edge_count):
        j = (i + 1) % len(start)
        step_p = (start[j] - start[i]).length
        uv = ((0.0, perim * uv_s), (0.0, (perim + step_p) * uv_s),
              (seg_len * uv_s, (perim + step_p) * uv_s), (seg_len * uv_s, perim * uv_s))
        mesh.face((start[i], start[j], end[j], end[i]), role, uv)
        perim += step_p
    return True


def native_trims_enabled(source):
    # Old tagged/migrated trim setups keep their explicit assignments until opted in.
    return bool(source.get(NATIVE_TRIMS, EDGE_MODULE not in source.data.attributes
                           and "builderpro_migration" not in source))


def trim_slot_for(run, weight):
    if not 0 < weight <= 1:
        return 0
    channels = VERTICAL_TRIMS if abs(run.z) > run.to_2d().length else HORIZONTAL_TRIMS
    return channels[bisect_right(TRIM_CUTOFFS, weight)]


def edge_assignments(source, vertices, collections=()):
    data = source.data
    tags = data.attributes.get(EDGE_MODULE)
    if tags is not None and (tags.domain != 'EDGE' or tags.data_type != 'INT'):
        raise ValueError(f"{EDGE_MODULE} must be an integer edge attribute")
    creases = data.attributes.get(CREASE_EDGE) if native_trims_enabled(source) else None
    if creases is not None and (creases.domain != 'EDGE' or creases.data_type != 'FLOAT'):
        raise ValueError(f"{CREASE_EDGE} must be a float edge attribute")
    if tags is None and creases is None:
        return

    route_top = (layout_key(51) in source or 51 in collections)
    route_roof_crease = (layout_key(ROOF_CREASE_SLOT) in source or ROOF_CREASE_SLOT in collections)
    edge_poly_types = None
    if creases is not None and (route_top or route_roof_crease):
        from .wall_roles import face_assignments
        assignments = face_assignments(source)
        edge_poly_types = defaultdict(list)
        for poly, assn in zip(data.polygons, assignments):
            for key in poly.edge_keys:
                edge_poly_types[key].append((assn.roof, (vertices[poly.vertices[0]].z)))

    for edge in data.edges:
        slot = tags.data[edge.index].value if tags is not None else 0
        if slot:
            yield edge, slot
        elif creases is not None and 0 < (weight := creases.data[edge.index].value) <= 1:
            a, b = edge.vertices
            if edge_poly_types is not None and weight >= 0.99:
                adj = edge_poly_types.get(edge.key, ())
                roof_count = sum(1 for is_roof, _ in adj if is_roof)
                if route_roof_crease and (roof_count >= 2 or (roof_count == 1 and len(adj) >= 2)):
                    yield edge, ROOF_CREASE_SLOT
                    continue
                if route_top and roof_count == 0 and len(adj) == 1 and abs(vertices[b].z - vertices[a].z) < 0.05:
                    yield edge, 51
                    continue
            yield edge, trim_slot_for(vertices[b] - vertices[a], weight)


def fit_edges(mesh, source, vertices, mirrored, scale, collections, depsgraph):
    data = source.data
    tagged = list(edge_assignments(source, vertices, collections))
    layouts, bounds, profiles, bent = {}, {}, {}, {}
    counts = defaultdict(int)
    for _, slot in tagged:
        counts[slot] += 1
    for slot, count in counts.items():
        if slot not in EDGE_SLOTS:
            raise ValueError(f"Edge slot {slot} is unavailable on authored shells")
        layout = dict(source.get(layout_key(slot), {}))
        mode = layout.get("mode", 'PROFILE' if slot in PROFILE_SLOTS else 'REPEAT')
        if mode == 'PROFILE':
            if not layout:
                mesh.unbound_edges += count
                continue
            profiles[slot] = check_profile(layout.get("profile"), scale, slot, layout.get("profile_axes", 'YZ'))
        elif slot in collections:
            picking = layout.get("part_selection", 'COLLECTION') != 'COLLECTION'
            bounds[slot] = collection_envelope(collections[slot], scale, depsgraph, picking, slot)
            if layout.get("bend_mesh"):
                bent[slot] = bend_parts(collections[slot], scale, depsgraph, picking)
                if any(not any(triangles for _, triangles, _ in part) for part in bent[slot]):
                    raise ValueError(f"Edge slot {slot} needs mesh faces in each part to bend along the path")
        else:
            mesh.unbound_edges += count
            continue
        layouts[slot] = layout
    if not layouts:
        return
    active = [(edge, slot) for edge, slot in tagged if slot in layouts]
    spans = list(edge_spans(data, vertices, mirrored, active))
    mesh.short_edges += len(active) - len(spans)
    clipped_spans = []
    cut_volumes = getattr(mesh, "opening_cut_volumes", ())
    for span in spans:
        if layouts[span.slot].get("use_wall_booleans") and cut_volumes:
            clipped_spans.extend(_clip_span_openings(span, cut_volumes))
        else:
            clipped_spans.append(span)
    spans = clipped_spans
    joins = profile_joins(spans, layouts, profiles)
    by_slot = defaultdict(list)
    for span in spans:
        layout = layouts[span.slot]
        if span.slot in profiles:
            section, role, is_closed = profiles[span.slot]
            mesh.short_edges += not sweep_profile(mesh, span, layout, section, role, joins, is_closed)
        else:
            by_slot[span.slot].append(span)
    budget = MAX_PART_TRIANGLES
    for slot, candidates in by_slot.items():
        layout = layouts[slot]
        follow = slot in bent or (layout.get("follow_path") and layout.get("mode", 'REPEAT') == 'REPEAT')
        paths = connected_paths(candidates, bool(layout.get("miter_corners"))) if follow else (((span,), False) for span in candidates)
        for path, closed in paths:
            placed, budget = place_collection(mesh, path, closed, layout, *bounds[slot], bent.get(slot), budget)
            if not placed:
                mesh.short_edges += len(path)


class BUILDERPRO_OT_tag_shell_edge(bpy.types.Operator):
    bl_idname = "builderpro.tag_shell_edge"
    bl_label = "BuilderPro: Assign Shell Edge Slot"
    bl_options = {'REGISTER', 'UNDO'}

    slot: EnumProperty(name="Edge slot", items=(('0', "Clear assignment", "", 0), *EDGE_CHOICES), default=str(HORIZONTAL_SLOT))

    @classmethod
    def poll(cls, context):
        obj = context.edit_object
        return context.mode == 'EDIT_MESH' and obj is not None and obj.is_editable and not obj.get("builderpro_version")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=410, confirm_text="Assign edge slot")

    def execute(self, context):
        from .modules import mark_selected

        data = context.edit_object.data
        edges = bmesh.from_edit_mesh(data).edges
        review = edges.layers.int.get(EDGE_REVIEW)
        if self.slot == '0' and edges.layers.int.get(EDGE_MODULE) is None and review is None:
            return {'FINISHED'}
        if not mark_selected(edges, EDGE_MODULE, int(self.slot)):
            self.report({'ERROR'}, "Select at least one shell edge")
            return {'CANCELLED'}
        if review is not None:
            for edge in edges:
                if edge.select and not edge.hide:
                    edge[review] = 0
            if not any(edge[review] for edge in edges):
                edges.layers.int.remove(review)
        bmesh.update_edit_mesh(data, loop_triangles=False, destructive=False)
        return {'FINISHED'}


class BUILDERPRO_OT_set_trim_channel(bpy.types.Operator):
    bl_idname = "builderpro.set_trim_channel"
    bl_label = "BuilderPro: Set Trim Channel"
    bl_description = "Write Blender edge crease values on the selected edges"
    bl_options = {'REGISTER', 'UNDO'}

    channel: EnumProperty(name="Trim", items=(
        ('CLEAR', "Clear", "Set selected edge creases to zero", 0),
        *((letter, f"Trim {letter}", f"Crease {(index + 0.5) / 10:.2f}", index + 1)
          for index, letter in enumerate(TRIM_CHANNELS)),
    ), default='A')

    @classmethod
    def poll(cls, context):
        return BUILDERPRO_OT_tag_shell_edge.poll(context)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=340, confirm_text="Set edge crease")

    def draw(self, context):
        self.layout.prop(self, "channel")

    def execute(self, context):
        from .assembly_preview import active_for

        source = context.edit_object
        edges = bmesh.from_edit_mesh(source.data).edges
        if not any(edge.select and not edge.hide for edge in edges):
            self.report({'ERROR'}, "Select at least one edge")
            return {'CANCELLED'}
        clear = self.channel == 'CLEAR'
        crease = edges.layers.float.get(CREASE_EDGE)
        if crease is None and not clear:
            crease = edges.layers.float.new(CREASE_EDGE)
        assigned = edges.layers.int.get(EDGE_MODULE)
        value = 0.0 if clear else (TRIM_CHANNELS.index(self.channel) + 0.5) / 10
        # Creating the crease layer invalidates existing BMEdge references.
        for edge in edges:
            if edge.select and not edge.hide:
                if crease is not None:
                    edge[crease] = value
                if assigned is not None:
                    edge[assigned] = 0
        if not clear:
            if (preview := active_for(source)) is not None:
                preview.configure({NATIVE_TRIMS: True})
            else:
                source[NATIVE_TRIMS] = True
        bmesh.update_edit_mesh(source.data, loop_triangles=False, destructive=False)
        return {'FINISHED'}


def load_edge_layout(operator, context):
    from .assembly_preview import draft_property
    from .modules import collection_key
    from .wall_layout import source_object

    if not getattr(operator, "_layout_open", False):
        return
    source = source_object(context)
    slot = int(operator.slot)
    values = draft_property(source, layout_key(slot), {})
    profile = values.get("profile")
    collection = draft_property(source, collection_key(slot))
    operator.collection_name = collection.name if isinstance(collection, bpy.types.Collection) else ""
    operator.profile_name = profile.name if isinstance(profile, bpy.types.Object) else ""
    operator.profile_axes = values.get("profile_axes", 'XY' if slot in TRIM_SLOTS else 'YZ')
    operator.mode = values.get("mode", 'PROFILE' if slot in PROFILE_SLOTS else 'REPEAT')
    for key, default in LAYOUT_DEFAULTS.items():
        setattr(operator, key, values.get(key, default))


class BUILDERPRO_OT_edge_layout(bpy.types.Operator):
    bl_idname = "builderpro.edge_layout"
    bl_label = "BuilderPro: Set Shell Edge Layout"
    bl_options = {'UNDO'}

    slot: EnumProperty(name="Edge slot", items=EDGE_CHOICES, update=load_edge_layout)
    lock_slot: BoolProperty(default=False, options={'SKIP_SAVE'})
    mode: EnumProperty(name="Placement", items=PLACEMENT_MODES)
    collection_name: StringProperty(name="Collection")
    profile_name: StringProperty(name="Profile mesh")
    profile_axes: EnumProperty(name="Profile plane", items=(
        ('YZ', "YZ · BuilderPro", "Y points inward and Z points up"),
        ('XY', "XY · X outward", "X points outward and Y points up"),
    ))
    spacing: FloatProperty(name="Spacing (m)", min=0, max=30, precision=3, description="Zero uses the part length")
    clearance: FloatProperty(name="End clearance (m)", min=0, max=6, precision=3)
    offset_out: FloatProperty(name="Outward offset (m)", min=-10, max=10, precision=3)
    offset_up: FloatProperty(name="Section Z offset (m)", min=-10, max=10, precision=3)
    part_selection: EnumProperty(name="Parts", items=PART_SELECTION)
    seed: IntProperty(name="Part seed", min=0)
    follow_path: BoolProperty(name="Follow connected edges",
                              description="Place a continuous run through small turns in tagged edges")
    bend_mesh: BoolProperty(name="Bend mesh along path",
                            description="Follow connected edges and deform mesh geometry while preserving materials and UVs")
    use_wall_booleans: BoolProperty(name="Cut at wall openings",
                                    description="Clip edge trims where they cross window or door openings")
    miter_corners: BoolProperty(name="Miter 90-degree corners",
                                description="Allow continuous path following and bending around 90-degree corners")
    scale_x: FloatProperty(name="Scale along edge", default=1.0, min=0.05, max=20.0)
    scale_y: FloatProperty(name="Scale depth", default=1.0, min=0.05, max=20.0)
    scale_z: FloatProperty(name="Scale height", default=1.0, min=0.05, max=20.0)
    scale_random: FloatProperty(name="Random scale jitter", default=0.0, min=0.0, max=0.9)
    offset_jitter: FloatProperty(name="Offset jitter (m)", default=0.0, min=0.0, max=2.0)
    uv_scale: FloatProperty(name="Profile UV scale", default=1.0, min=0.05, max=20.0)

    @classmethod
    def poll(cls, context):
        from .assembly_preview import active_for
        from .shell import is_shell
        from .wall_layout import source_object

        source = source_object(context)
        return ((context.mode == 'OBJECT' or active_for(source) is not None) and source is not None and context.object.is_editable
                and source.type == 'MESH' and source.is_editable and is_shell(source))

    def invoke(self, context, event):
        self._layout_open = True
        load_edge_layout(self, context)
        return context.window_manager.invoke_props_dialog(self, width=460, confirm_text="Apply edge layout")

    def draw(self, context):
        self.layout.use_property_split = True
        if self.lock_slot:
            self.layout.label(text=EDGE_LABELS[int(self.slot)])
        else:
            self.layout.prop(self, "slot")
        self.layout.prop(self, "mode")
        if self.mode == 'PROFILE':
            self.layout.prop_search(self, "profile_name", bpy.data, "objects")
            self.layout.prop(self, "profile_axes")
        else:
            self.layout.prop_search(self, "collection_name", bpy.data, "collections")
            self.layout.prop(self, "part_selection")
            if self.part_selection == 'RANDOM':
                self.layout.prop(self, "seed")
            self.layout.prop(self, "bend_mesh")
            if self.mode == 'REPEAT':
                self.layout.prop(self, "spacing")
                if not self.bend_mesh:
                    self.layout.prop(self, "follow_path")
        for key in ("clearance", "offset_out", "offset_up", "use_wall_booleans", "miter_corners",
                    "scale_x", "scale_y", "scale_z", "scale_random", "offset_jitter", "uv_scale"):
            self.layout.prop(self, key)

    def execute(self, context):
        from . import BuildStage, apply_build, generation_defaults, report_build_warnings
        from .assembly_preview import active_for
        from .modules import collection_key
        from .wall_layout import source_object

        source = source_object(context)
        target = context.object
        slot = int(self.slot)
        key = layout_key(slot)
        binding = collection_key(slot)
        change_binding = self.mode != 'PROFILE' and self.properties.is_property_set("collection_name", ghost=False)
        name = self.collection_name.strip()
        collection = bpy.data.collections.get(name) if change_binding and name else None
        if change_binding and name and collection is None:
            self.report({'ERROR'}, f"Collection not found: {name}")
            return {'CANCELLED'}
        settings = {"mode": self.mode, **{name: getattr(self, name) for name in LAYOUT_DEFAULTS}}
        if self.mode == 'PROFILE':
            units = context.scene.unit_settings
            scale = units.scale_length if units.system != 'NONE' else 1.0
            profile = bpy.data.objects.get(self.profile_name)
            try:
                if profile in (source, target):
                    raise ValueError("Use a separate mesh as the edge profile")
                check_profile(profile, scale, slot, self.profile_axes)
            except ValueError as error:
                self.report({'ERROR'}, str(error))
                return {'CANCELLED'}
            settings["profile"] = profile
            settings["profile_axes"] = self.profile_axes

        if (preview := active_for(source)) is not None:
            changes = {key: settings}
            if slot in TRIM_SLOTS:
                changes[NATIVE_TRIMS] = True
            if change_binding:
                changes[binding] = collection
            preview.configure(changes)
            return {'FINISHED'}

        previous = {prop: source.get(prop) for prop in (key, binding, NATIVE_TRIMS)}
        if previous[key] is not None:
            previous[key] = dict(previous[key])
        source[key] = settings
        if slot in TRIM_SLOTS:
            source[NATIVE_TRIMS] = True
        if change_binding:
            if collection is not None:
                source[binding] = collection
            elif binding in source:
                del source[binding]
        if source == target:
            return {'FINISHED'}
        stage = BuildStage()
        committed = False
        try:
            context.view_layer.update()
            building_settings = generation_defaults() | dict(target["builderpro_settings"])
            data = stage.prepare(context, source, target, building_settings,
                                 target.get("builderpro_drain_overrides"))
            apply_build(context.collection, source, building_settings, data, target)
            committed = True
            report_build_warnings(self, data[1])
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        finally:
            if not committed:
                for prop, value in previous.items():
                    if value is not None:
                        source[prop] = value
                    elif prop in source:
                        del source[prop]
            stage.clean()
        return {'FINISHED'}
