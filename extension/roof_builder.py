"""Roof geometry, framing, roofing modules, lower roofs and rooftop structures."""

from collections import defaultdict
from dataclasses import dataclass
from math import atan2, ceil, cos, hypot, pi, tan
from random import Random

from mathutils import Euler, Matrix, Vector
from mathutils.geometry import normal, tessellate_polygon

from .construction_features import dormer, rooftop_structure
from .drainage import EaveRun, downpipe, gutters, outlet_position, sweep
from .equipment_placement import Wall
from .facade_kits import (GABLE_VENT_SLOT, HIP_TIMBER_SLOT, JOINT_TIMBER_DEPTH, JOINT_TIMBER_HALF_WIDTH,
                          PURLIN_SLOT, RAFTER_DEPTH, RAFTER_SLOT, RIDGE_BEAM_SLOT, WALL_PLATE_DEPTH,
                          WALL_PLATE_SLOT, sized_rafter)
from .mesh_core import (FLAT_ROOF_THICKNESS, LOWER_ROOF_THICKNESS, MAX_ANCHORS, ROOF_DETAIL_SLOT,
                        ROOF_THICKNESS, SUPPORT_BASE_SLOT, SUPPORT_POST_SLOT, TILE_SLOT,
                        edge_band, install_support, inside_loop, parapet_coping, polygon_grid,
                        rectangle_sides, segments, strip_spans, vent_recess, vent_rectangle)
from .roof_kits import CERAMIC_COVERS, EAVES, MODULAR_SLOTS, RIDGE, RIDGE_LENGTH, WORK_COURSE, WORK_WIDTH
from .soffit import extend_fascia, fit_soffit


def gable_wall(mesh, points, enabled):
    if not enabled:
        mesh.face(points, "Wall")
        return False
    start = Vector(points[0])
    up = Vector((0, 0, 1))
    tangent = up.cross(normal([Vector(p) for p in points])).normalized()
    plane = [((Vector(p) - start).dot(tangent), p[2] - start.z) for p in points]
    low, high = min(z for _, z in plane), max(z for _, z in plane)
    for z in (high - 0.26, (high + low) / 2):
        spans = strip_spans(plane, z, 0.17) if low + 0.17 < z < high - 0.17 else []
        span = max(spans, key=lambda pair: pair[1] - pair[0], default=None)
        if span is None or span[1] - span[0] < 0.45:
            continue
        x = sum(span) / 2

        def project(x, z, depth=0):
            return start + tangent * x + up * z + up.cross(tangent) * depth

        vent_recess(mesh, plane, vent_rectangle(x, z, 0.15, 0.115), project, "Wall", 0.085)
        mesh.anchors.append((tuple(project(x, z)), (0, 0, atan2(tangent.y, tangent.x)), GABLE_VENT_SLOT))
        return True
    mesh.face(points, "Wall")
    return False


def roof_layout(width, depth, style, slope, eave):
    low = -eave * slope
    a, b = (-eave, -eave, low), (width + eave, -eave, low)
    high = (depth + eave) * slope if style == "SHED" else low
    c, d = (width + eave, depth + eave, high), (-eave, depth + eave, high)
    if style == "SHED":
        return [[a, b, c, d]], [(a, b, 0)]
    peak = depth / 2 * slope
    if style == "HIP":
        west, east = (depth / 2, depth / 2, peak), (width - depth / 2, depth / 2, peak)
        return [[a, b, east, west], [b, c, east], [c, d, west, east], [d, a, west]], [
            (a, b, 0), (b, c, 1), (c, d, 2), (d, a, 3),
        ]
    west, east = (-eave, depth / 2, peak), (width + eave, depth / 2, peak)
    return [[a, b, east, west], [c, d, west, east]], [(a, b, 0), (c, d, 2)]


@dataclass(eq=False)
class TimberFootprint:
    center: Vector
    bounds: tuple


def clear_roof_spans(row, axis, spans, padding, timbers, across, below):
    spans = [(first + padding, last - padding) for first, last in spans if last - first >= 2 * padding + 0.08]
    if not spans or not timbers:
        return spans
    row, axis, across, below = (vector.to_2d() for vector in (row, axis, across, below))
    for timber in timbers:
        first, last = -float("inf"), float("inf")
        for direction, low, high in timber.bounds:
            reach = abs(across.dot(direction)) + 0.001
            depth = below.dot(direction)
            low -= reach + max(0, depth)
            high += reach - min(0, depth)
            offset = (row - timber.center).dot(direction)
            speed = axis.dot(direction)
            if abs(speed) < 1e-6:
                if not low <= offset <= high:
                    first = last
                    break
            else:
                a, b = sorted(((low - offset) / speed, (high - offset) / speed))
                first, last = max(first, a), min(last, b)
        if first < last:
            spans = [(a, b) for start, end in spans
                     for a, b in ((start, min(end, first)), (max(start, last), end)) if b - a >= 0.08]
    return spans


def roof_framing(mesh, points, deck_drop, shared_timbers):
    spacing = mesh.rafter_spacing
    if spacing < 0.15:
        raise ValueError("Rafter spacing must be zero or at least 0.15 m")
    upward = normal(points)
    tangent = Vector((0, 0, 1)).cross(upward)
    if tangent.length < 0.015:
        return
    tangent.normalize()
    upslope = upward.cross(tangent)
    origin = points[0]
    plane = [((point - origin).dot(upslope), (point - origin).dot(tangent)) for point in points]
    lateral = [x for _, x in plane]
    low, high = min(lateral), max(lateral)
    count = max(1, ceil((high - low) / spacing))
    if count + len(mesh.anchors) > MAX_ANCHORS:
        raise ValueError("Increase the rafter spacing or split the roof")
    rotation = tuple(Matrix((tangent, upslope, upward)).transposed().to_euler())
    underside = origin - Vector((0, 0, deck_drop))
    for index in range(count):
        x = low + (index + 0.5) * (high - low) / count
        row = underside + x * tangent
        spans = clear_roof_spans(row, upslope, strip_spans(plane, x, 0.035), 0.05,
                                 shared_timbers, tangent * 0.035, -upward * RAFTER_DEPTH)
        for start, end in spans:
            pos = row + ((start + end) / 2) * upslope
            if RAFTER_SLOT not in mesh.slots:
                mesh.fitted_parts[len(mesh.anchors)] = sized_rafter(mesh.rafter_cut, end - start, upslope.z / upward.z)
            mesh.anchor_scales[len(mesh.anchors)] = (1.0, end - start, 1.0)
            mesh.anchors.append((tuple(pos), rotation, RAFTER_SLOT))
    if mesh.purlin_spacing:
        purlins(mesh, plane, underside, upslope, tangent, upward, shared_timbers)


def purlins(mesh, plane, underside, upslope, tangent, upward, shared_timbers):
    if mesh.purlin_spacing < 0.45:
        raise ValueError("Purlin spacing must be zero or at least 0.45 m")
    up = Vector((0, 0, 1))
    origin = underside - up * (RAFTER_DEPTH / upward.z)
    rotation = tuple(Matrix((tangent.cross(up), tangent, up)).transposed().to_euler())
    slope = [y for y, _ in plane]
    low, high = min(slope), max(slope)
    count = ceil((high - low) * upward.z / mesh.purlin_spacing)
    if count + len(mesh.anchors) > MAX_ANCHORS:
        raise ValueError("Increase the purlin spacing or split the roof")
    rotated = [(x, y) for y, x in plane]
    for i in range(1, count):
        y = low + i * (high - low) / count
        row = origin + y * upslope
        half_width = 0.0525 / upward.z
        spans = clear_roof_spans(row, tangent, strip_spans(rotated, y, half_width), 0.08,
                                 shared_timbers, upslope * half_width, -up * 0.15)
        for left, right in spans:
            point = row + ((left + right) / 2) * tangent
            mesh.anchor_scales[len(mesh.anchors)] = (1.0, right - left, 1.0)
            mesh.anchors.append((tuple(point), rotation, PURLIN_SLOT))


def roof_bearing(mesh, a, b, upward_z, deck_drop, slot):
    """Place a horizontal bearing below the vertical projection of a rafter."""
    start, end = Vector(a), Vector(b)
    a, b = start.to_2d(), end.to_2d()
    length = (b - a).length
    if length < 0.22 or abs(start.z - end.z) > 0.005:
        return
    axis = (b - a) / length
    center = (a + b) / 2
    z = (start.z + end.z) / 2 - deck_drop - RAFTER_DEPTH / upward_z
    mesh.anchor_scales[len(mesh.anchors)] = (1, length - 0.12, 1)
    mesh.anchors.append(((*center, z), (0, 0, atan2(axis.y, axis.x) - pi / 2), slot))


def place_joint_timber(mesh, start, end, planes, slot):
    run = end - start
    if run.to_2d().length < 0.22:
        return None
    if len(mesh.anchors) >= mesh.anchor_limit:
        raise ValueError("Split the roof before placing hip and valley timbers")
    if (start.z, start.x, start.y) > (end.z, end.x, end.y):
        run = -run
    axis = run.normalized()
    cross = axis.cross(Vector((0, 0, 1))).normalized()
    up = cross.cross(axis)
    drop = max(depth + JOINT_TIMBER_HALF_WIDTH * abs(n.dot(cross)) / n.z for n, depth in planes)
    center = (start + end) * 0.5 - Vector((0, 0, drop))
    mesh.anchor_scales[len(mesh.anchors)] = (1, run.length, 1)
    mesh.anchors.append((tuple(center), tuple(Matrix((cross, axis, up)).transposed().to_euler()), slot))
    length = run.to_2d().length / 2
    along = run.to_2d().normalized()
    toe = -up.to_2d().dot(along) * JOINT_TIMBER_DEPTH
    return TimberFootprint(center.to_2d(), ((cross.to_2d(), -JOINT_TIMBER_HALF_WIDTH, JOINT_TIMBER_HALF_WIDTH),
                                           (along, -length + min(0, toe), length + max(0, toe))))


def _apply_tile_chaos(mesh, pos, rotation, tangent, upslope, upward, rng, base_scale=(1.0, 1.0, 1.0)):
    p_jit = getattr(mesh, "tile_chaos_pos", 0.0)
    r_jit = getattr(mesh, "tile_chaos_rot", 0.0)
    s_jit = getattr(mesh, "tile_chaos_scale", 0.0)
    if p_jit > 0:
        pos = pos + tangent * rng.uniform(-p_jit, p_jit) + upslope * rng.uniform(-p_jit, p_jit)
    if r_jit > 0:
        rot_m = Euler(rotation).to_matrix() @ Euler((
            rng.uniform(-r_jit, r_jit),
            rng.uniform(-r_jit, r_jit),
            rng.uniform(-r_jit, r_jit),
        )).to_matrix()
        rotation = tuple(rot_m.to_euler())
    if s_jit > 0:
        ds = 1.0 + rng.uniform(-s_jit, s_jit)
        mesh.anchor_scales[len(mesh.anchors)] = (base_scale[0] * ds, base_scale[1] * ds, base_scale[2] * ds)
    elif base_scale != (1.0, 1.0, 1.0):
        mesh.anchor_scales[len(mesh.anchors)] = base_scale
    return tuple(pos), rotation


def ceramic_courses(mesh, plane, origin, tangent, upslope, upward, rotation, upper, eaves, clear, eaves_only=False, seed=0):
    if upper / WORK_COURSE > MAX_ANCHORS:
        raise ValueError("Split this roof before placing ceramic tiles")
    courses = int(upper / WORK_COURSE)
    stagger = getattr(mesh, "tile_stagger", 0.0)
    use_chaos = bool(getattr(mesh, "tile_chaos_pos", 0.0) or getattr(mesh, "tile_chaos_rot", 0.0) or getattr(mesh, "tile_chaos_scale", 0.0))
    rng = Random(seed ^ 0x51A7E) if use_chaos else None
    for row in range(min(1, courses) if eaves_only else courses):
        y = (row + 0.5) * WORK_COURSE
        for left, right in strip_spans(plane, y, WORK_COURSE * 0.48):
            span = right - left
            if span < WORK_WIDTH * 0.45:
                continue
            count = max(1, round(span / WORK_WIDTH))
            if len(mesh.anchors) + count > MAX_ANCHORS:
                raise ValueError("Split this roof before placing ceramic tiles")
            step = span / count
            shift = ((row % 2) * stagger * step) if stagger > 0 else 0.0
            for column in range(count):
                x = left + (column + 0.5) * step + shift
                if x > right - step * 0.2:
                    continue
                if not clear(x, y, 0.11 + step * 0.45):
                    continue
                pos = origin + x * tangent + y * upslope
                slot = EAVES if eaves and row == 0 else TILE_SLOT
                if use_chaos:
                    p_out, r_out = _apply_tile_chaos(mesh, pos, rotation, tangent, upslope, upward, rng, (step / WORK_WIDTH, 1.0, 1.0))
                    mesh.anchors.append((p_out, r_out, slot))
                else:
                    mesh.anchor_scales[len(mesh.anchors)] = (step / WORK_WIDTH, 1.0, 1.0)
                    mesh.anchors.append((tuple(pos), rotation, slot))


def seam_metal(mesh, plane, origin, tangent, upslope, normal_vec, bounds):
    x_min, x_max, _, _ = bounds
    rotated = [(y, x) for x, y in plane]
    count = max(1, round((x_max - x_min) / 0.41))
    for index in range(1, count):
        x = x_min + index * (x_max - x_min) / count
        for y0, y1 in strip_spans(rotated, x, 0.018):
            if y1 - y0 < 0.1:
                continue
            profile = [(-0.018, 0.0), (0.018, 0.0), (0.008, 0.023), (-0.008, 0.023)]
            bottom, top = [[tuple(origin + (x + u) * tangent + y * upslope + z * normal_vec)
                            for u, z in profile] for y in (y0 + 0.02, y1 - 0.02)]
            mesh.face(bottom, "Roof Seam")
            mesh.face(top[::-1], "Roof Seam")
            for i in range(4):
                j = (i + 1) % 4
                mesh.face([bottom[j], bottom[i], top[i], top[j]], "Roof Seam")


def slate_courses(mesh, plane, origin, tangent, upslope, upward, bounds):
    from .polygon_roofs import clip

    width, course = .454, .182
    x_min, x_max, _, y_max = bounds
    if ceil(y_max / course) * ceil((x_max - x_min) / width) > MAX_ANCHORS:
        raise ValueError("Split this roof before laying slate")
    outline = list(map(Vector, plane))
    triangles = [[outline[i] for i in face] for face in tessellate_polygon([outline])]
    for row in range(ceil(y_max / course)):
        low = row * course
        for tri in triangles:
            band = clip(clip(tri, lambda p: p.y - low), lambda p: low + course - p.y)
            if len(band) < 3:
                continue
            x0 = x_min - width * (.5 if row % 2 else 0)
            first = max(0, int((min(p.x for p in band) - x0) / width))
            last = ceil((max(p.x for p in band) - x0) / width)
            for column in range(first, last):
                left = x0 + column * width
                cell = clip(clip(band, lambda p: p.x - left - .002), lambda p: left + width - .002 - p.x)
                if len(cell) < 3:
                    continue

                def point(p, z):
                    return origin + tangent * p.x + upslope * p.y + upward * z

                panel = [point(p, .015 - .009 * (p.y - low) / course) for p in cell]
                n = normal(panel)
                if n.length < .5:
                    continue
                if n.dot(upward) < 0:
                    panel.reverse()
                    cell.reverse()
                mesh.face(panel, 'Slate Course')
                for (a, b), (p, q) in zip(segments(cell), segments(panel)):
                    if abs(a.y - low) < 1e-5 and abs(b.y - low) < 1e-5:
                        mesh.face((q, p, point(a, .002), point(b, .002)), 'Slate Course')


def linear_kit(mesh, key, a, b, spacing, up=Vector((0, 0, 1)), height=0):
    run = Vector(b) - Vector(a)
    if run.length < .13:
        return
    x = run.normalized()
    y = up.cross(x).normalized()
    z = x.cross(y)
    rotation = tuple(Matrix((x, y, z)).transposed().to_euler())
    count = max(1, ceil(run.length / spacing))
    if len(mesh.anchors) + count > mesh.anchor_limit:
        raise ValueError('Split the roof before placing trim kits')
    start = Vector(a) + z * height
    for i in range(count):
        mesh.anchor_scales[len(mesh.anchors)] = (run.length / count, 1, 1)
        mesh.anchors.append((tuple(start + run * ((i + .5) / count)), rotation, key))


def rake_details(mesh, a, b, points, deck_drop, cover):
    a, b = Vector(a), Vector(b)
    run = b - a
    if run.length < .20 or abs(run.z) < .025:
        return
    upward = normal(points)
    inward = upward.cross(run.normalized())
    downhill = upward * upward.z - Vector((0, 0, 1))
    if abs(downhill.dot(inward)) > .015:
        return
    outward = Vector((run.y, -run.x, 0)).normalized()
    if mesh.rake_trim:
        for role, profile in (
            ('Rake Board', ((.008, -deck_drop - .125), (.040, -deck_drop - .125), (.040, .014), (.008, .014))),
            ('Verge Flashing', ((-.105, .012), (.037, .024), (.044, .021), (.044, -.043),
                                (.039, -.043), (.039, .013), (-.105, .006))),
        ):
            ordered = profile if role == 'Rake Board' else profile[::-1]
            rings = [[p + u * outward + Vector((0, 0, z)) for u, z in ordered] for p in (b, a)]
            sweep(mesh, rings, role)
        if mesh.traditional:
            count = max(1, ceil(run.length / max(1.25, mesh.purlin_spacing)))
            yaw = atan2(outward.x, -outward.y)
            for i in range(count):
                p = a.lerp(b, (i + .60) / count) - Vector((0, 0, deck_drop + .055))
                mesh.anchors.append((tuple(p), (0, 0, yaw), 'roof.purlin_nose'))
    if mesh.ceramic_details and cover in CERAMIC_COVERS:
        linear_kit(mesh, 'roof.sleeve_tile', a, b, .28, upward, .018)


def finish_ridges(mesh, edges, cover, ends=()):
    ends = tuple(ends)
    for a, b in edges:
        level = abs(a.z - b.z) <= .005
        if level and mesh.ridge_vent:
            lift = .043 if cover in CERAMIC_COVERS else .016
            linear_kit(mesh, 'roof.ridge_vent', a, b, 1.08, height=lift)
        elif cover == 'SLATE':
            linear_kit(mesh, 'roof.slate_ridge', a, b, 1.12, height=.006)
        if mesh.ceramic_details and cover in CERAMIC_COVERS and level and (a - b).length > .35:
            for pos, other in ((a, b), (b, a)):
                if not any((pos - end).length < .008 for end in ends):
                    continue
                over = (pos - other).normalized()
                yaw = atan2(over.x, -over.y)
                mesh.anchors.append((tuple(pos - over * .024 + Vector((0, 0, .018))), (0, 0, yaw), 'roof.oni_tile'))


def roof_modules(mesh, points, slots, tile_spacing, row_spacing, detail_spacing, seed, roof_cover,
                 tangent=None, eaves=True, valleys=(), deck_drop=0, shared_timbers=()):
    if mesh.rafter_spacing:
        roof_framing(mesh, points, deck_drop, shared_timbers)
    explicit_eaves = EAVES in slots and eaves
    if TILE_SLOT not in slots and ROOF_DETAIL_SLOT not in slots and not explicit_eaves and roof_cover == 'DEFAULT' and not mesh.snow_guards:
        return
    origin = points[0]
    if tangent is None:
        tangent = (points[1] - origin).normalized()
    upward = normal(points)
    upslope = upward.cross(tangent).normalized()
    plane = [((point - origin).dot(tangent), (point - origin).dot(upslope)) for point in points]
    minimum = min(y for _, y in plane)
    if minimum:
        origin = origin + minimum * upslope
        plane = [(x, y - minimum) for x, y in plane]
    xs, ys = zip(*plane)
    bounds = (min(xs), max(xs), min(ys), max(ys))
    valley_segments = []
    for start, end in valleys:
        a = Vector(((start - origin).dot(tangent), (start - origin).dot(upslope)))
        b = Vector(((end - origin).dot(tangent), (end - origin).dot(upslope)))
        valley_segments.append((a, b - a))

    def clear(x, y, distance):
        for start, run in valley_segments:
            point = Vector((x, y)) - start
            progress = min(1.0, max(0.0, point.dot(run) / run.length_squared))
            if (point - run * progress).length < distance:
                return False
        return True

    if roof_cover in CERAMIC_COVERS:
        rotation = tuple(Matrix((tangent, upslope, upward)).transposed().to_euler())
        ceramic_courses(mesh, plane, origin, tangent, upslope, upward, rotation, bounds[3], eaves, clear, seed=seed)
    elif TILE_SLOT in slots:
        rotation = tuple(Matrix((tangent, upslope, upward)).transposed().to_euler())
        stagger = getattr(mesh, "tile_stagger", 0.0)
        use_chaos = bool(getattr(mesh, "tile_chaos_pos", 0.0) or getattr(mesh, "tile_chaos_rot", 0.0) or getattr(mesh, "tile_chaos_scale", 0.0))
        rng = Random(seed ^ 0x71DE5) if use_chaos else None
        x_min, x_max, y_min, y_max = bounds
        y = y_min + row_spacing * 0.5
        row = 0
        while y < y_max - row_spacing * 0.15:
            shift = ((row % 2) * stagger * tile_spacing) if stagger > 0 else 0.0
            x = x_min + tile_spacing * 0.5 + shift
            while x < x_max - tile_spacing * 0.15:
                if not (explicit_eaves and upward.z < .999 and y < WORK_COURSE + row_spacing * .40):
                    if clear(x, y, 0.11 + max(tile_spacing, row_spacing) * 0.45) and all(
                           inside_loop(x + dx, y + dy, plane)
                           for dx in (-tile_spacing * 0.40, tile_spacing * 0.40)
                           for dy in (-row_spacing * 0.40, row_spacing * 0.40)):
                        pos = origin + x * tangent + y * upslope
                        if use_chaos:
                            p_out, r_out = _apply_tile_chaos(mesh, pos, rotation, tangent, upslope, upward, rng)
                            mesh.anchors.append((p_out, r_out, TILE_SLOT))
                        else:
                            mesh.anchors.append((tuple(pos), rotation, TILE_SLOT))
                x += tile_spacing
            y += row_spacing
            row += 1
    elif roof_cover == 'MODULAR' or any(k in slots for k in MODULAR_SLOTS):
        rotation = tuple(Matrix((tangent, upslope, upward)).transposed().to_euler())
        x_min, x_max, y_min, y_max = bounds
        use_chaos = bool(getattr(mesh, "tile_chaos_pos", 0.0) or getattr(mesh, "tile_chaos_rot", 0.0) or getattr(mesh, "tile_chaos_scale", 0.0))
        rng = Random(seed ^ 0xA0D4) if use_chaos else None
        sx = max(0.15, tile_spacing)
        sy = max(0.15, row_spacing)
        cols = max(1, int((x_max - x_min) / sx + 0.5))
        rows = max(1, int((y_max - y_min) / sy + 0.5))
        step_x = (x_max - x_min) / cols
        step_y = (y_max - y_min) / rows
        scale_vec = (step_x / 0.32, step_y / 0.30, 1.0)
        for r in range(rows):
            y = y_min + (r + 0.5) * step_y
            for c in range(cols):
                x = x_min + (c + 0.5) * step_x
                if not inside_loop(x, y, plane):
                    continue
                if len(mesh.anchors) >= mesh.anchor_limit:
                    raise ValueError("Increase tile spacing for modular roof")
                near_valley = bool(valley_segments) and not clear(x, y, max(step_x, step_y) * 0.95)
                if near_valley:
                    piece = 'roof.mod_corner_in'
                else:
                    out_h = not inside_loop(x - step_x, y, plane) or not inside_loop(x + step_x, y, plane)
                    out_v = not inside_loop(x, y - step_y, plane) or not inside_loop(x, y + step_y, plane)
                    if out_h and out_v:
                        piece = 'roof.mod_corner_out'
                    elif out_h or out_v:
                        piece = 'roof.mod_side'
                    else:
                        piece = 'roof.mod_middle'
                pos = origin + x * tangent + y * upslope
                if use_chaos:
                    p_out, r_out = _apply_tile_chaos(mesh, pos, rotation, tangent, upslope, upward, rng, scale_vec)
                    mesh.anchors.append((p_out, r_out, piece))
                else:
                    mesh.anchor_scales[len(mesh.anchors)] = scale_vec
                    mesh.anchors.append((tuple(pos), rotation, piece))
    elif roof_cover == 'METAL':
        seam_metal(mesh, plane, origin, tangent, upslope, upward, bounds)
    elif roof_cover == 'SLATE':
        slate_courses(mesh, plane, origin, tangent, upslope, upward, bounds)
    if explicit_eaves and roof_cover not in CERAMIC_COVERS and upward.z < .999:
        rotation = tuple(Matrix((tangent, upslope, upward)).transposed().to_euler())
        ceramic_courses(mesh, plane, origin, tangent, upslope, upward, rotation, bounds[3], True, clear, eaves_only=True, seed=seed)
    if mesh.snow_guards and upward.z < .997:
        y = min(.83, bounds[3] * .32)
        rotation = tuple(Matrix((tangent, upslope, upward)).transposed().to_euler())
        lift = .052 if roof_cover in CERAMIC_COVERS else .016
        for left, right in strip_spans(plane, y, .14):
            if right - left < .38:
                continue
            count = max(1, int((right - left) / .63))
            if len(mesh.anchors) + count > mesh.anchor_limit:
                raise ValueError('Split the roof before placing snow guards')
            for i in range(count):
                x = left + (i + .5) * (right - left) / count
                if clear(x, y, .22):
                    mesh.anchors.append((tuple(origin + x * tangent + y * upslope + lift * upward), rotation, 'roof.snow_guard'))
    if ROOF_DETAIL_SLOT in slots:
        yaw = atan2(tangent.y, tangent.x)
        for x, y in polygon_grid(plane, detail_spacing, 0.35, seed):
            if clear(x, y, 0.42):
                mesh.anchors.append((tuple(origin + x * tangent + y * upslope),
                                     (0, 0, yaw), ROOF_DETAIL_SLOT))


def ridge_caps(mesh, edges):
    for start, end in edges:
        if mesh.ridge_vent and abs(start.z - end.z) <= .005:
            continue
        direction = (end - start).normalized()
        lateral = Vector((0, 0, 1)).cross(direction).normalized()
        upward = direction.cross(lateral)
        rotation = tuple(Matrix((direction, lateral, upward)).transposed().to_euler())
        length = (end - start).length
        count = max(1, round(length / RIDGE_LENGTH))
        if len(mesh.anchors) + count > MAX_ANCHORS:
            raise ValueError("Split this roof before placing ridge tiles")
        scale = length / (count * RIDGE_LENGTH)
        for index in range(count):
            point_on_ridge = start.lerp(end, (index + 0.5) / count)
            mesh.anchor_scales[len(mesh.anchors)] = (scale, 1.0, 1.0)
            mesh.anchors.append((tuple(point_on_ridge), rotation, RIDGE))


def antenna_stations(mesh, outline):
    stations, interior = [], []
    raised = {'Rooftop Penthouse', 'Rooftop Vent Chase', 'Dormer Wall', 'Dormer Roof'}
    points_by_role = {role: [] for role in raised}
    for face, role in zip(mesh.faces, mesh.roles):
        if isinstance(role, str) and role in raised:
            points_by_role[role].extend(mesh.vertices[index][:2] for index in face)
    blockers = []
    for points in points_by_role.values():
        if points:
            x, y = zip(*points)
            blockers.append((min(x) - .9, max(x) + .9, min(y) - .9, max(y) + .9))

    def open_station(center):
        return (inside_loop(center.x, center.y, outline)
                and not any(a <= center.x <= b and c <= center.y <= d for a, b, c, d in blockers))

    for face, role in zip(mesh.faces, mesh.roles):
        if role != 'Roof':
            continue
        points = [Vector(mesh.vertices[index]) for index in face]
        if normal(points).z <= .10:
            continue
        for a, b in segments(points):
            center = (a + b) / 2
            if (a - b).length >= .48 and open_station(center):
                stations.append((center.z, a, b))
        if not stations:
            for indices in tessellate_polygon([points]):
                triangle = [points[i] for i in indices]
                center = sum(triangle, Vector((0, 0, 0))) / 3
                a, b = max(segments(triangle), key=lambda pair: (pair[1] - pair[0]).length_squared)
                axis = b - a
                if axis.to_2d().length >= .48 and open_station(center):
                    interior.append((center.z, center - axis / 2, center + axis / 2))
    return stations or interior


def flat_roof_outlet(mesh, outline, roof_z, parapet, foundation, sides, overrides, receivers):
    from .mesh_core import offset_polygon

    inner = offset_polygon(outline, -0.15) if parapet >= 0.06 else None
    edges = list(segments(outline))
    options = []
    for index, (a, b) in enumerate(edges):
        side, first = sides[frozenset((a, b))]
        direction = (Vector(b) - Vector(a)).normalized()
        length = (Vector(b) - Vector(a)).length
        options.append((a, b, side, first, index, direction, length))
    options.sort(key=lambda item: (item[2] not in overrides, -item[-1]))
    first_failure = None
    for a, b, side, first, index, direction, length in options:
        requested = overrides.get(side)
        if requested is not None and a != first:
            requested = 1 - requested
        blockers = list(mesh.drain_blockers.get((a, b), ()))
        if inner:
            start = (Vector(inner[index]) - Vector(a)).dot(direction)
            end = (Vector(inner[(index + 1) % len(inner)]) - Vector(a)).dot(direction)
            blockers.extend(((0, start + 0.08), (end - 0.08, length)))
        offset, status = outlet_position(length, blockers, requested, setback=0.23)
        if offset is None or (parapet >= 0.06 and inner is None):
            if first_failure is None:
                first_failure = side
            continue
        receiver = receivers.get(side)
        bottom = receiver + 0.04 if receiver is not None else 0.16 - foundation
        if roof_z - bottom < 0.25:
            if first_failure is None:
                first_failure = side
            continue
        fraction = offset / length
        mesh.drain_report[side] = {"status": status, "fraction": fraction if a == first else 1 - fraction}
        wall = Vector((*a, roof_z))
        axis = Vector((*direction, 0))
        wall += offset * axis
        outward = Vector((direction.y, -direction.x, 0))
        mouth = wall + outward * 0.075
        mouth.z -= 0.04
        downpipe(mesh, mouth, wall, axis, outward, bottom, collector_radius=0.080,
                 foundation_step=mesh.foundation_step, ground=-foundation if receiver is None else None)
        if inner and mesh.equipment:
            mesh.equipment.reserve(Wall(a, b), offset - .062, offset + .062, roof_z + .01,
                                   roof_z + min(.11, parapet - .026), -.15, .10, 'scupper')
        if receiver is not None:
            mesh.drain_report[side]["discharge"] = "LOWER_ROOF"
        return (a, b, offset) if inner else None
    if first_failure is not None:
        mesh.drain_report[first_failure] = {"status": "BLOCKED"}
    return None


def roof(mesh, outline, top, style, pitch, eave, parapet, slots, tile_spacing,
         tile_row_spacing, detail_spacing, seed, rain_gutters, foundation, roof_cover,
         wall_sides, drain_overrides, flat_roof_drains, gable_end_first, receivers, ventilation_parts, soffit_mode,
         metal_coping=False, multi_ridge_gable=False):
    if style == 'IRIMOYA':
        from . import japanese_details
        if japanese_details.emit_irimoya_roof(mesh, outline, top, pitch, eave, roof_cover, gable_end_first, rain_gutters):
            return
        style = 'HIP'
    if style == "FLAT":
        surface = top + FLAT_ROOF_THICKNESS
        mesh.slab(outline, top, surface, "Roof")
        scupper = (flat_roof_outlet(mesh, outline, surface, parapet, foundation,
                                   wall_sides, drain_overrides, receivers) if flat_roof_drains else None)
        if parapet:
            edge_band(mesh, outline, surface, surface + parapet, -0.15, "Trim", scupper)
            if metal_coping:
                parapet_coping(mesh, outline, surface + parapet, parapet)
        if mesh.rooftop_penthouse:
            rooftop_structure(mesh, outline, surface, True)
        elif mesh.construction_method == 'RC':
            rooftop_structure(mesh, outline, surface, False)
        if ROOF_DETAIL_SLOT in slots:
            for x, y in polygon_grid(outline, detail_spacing, 0.5, seed):
                mesh.anchors.append(((x, y, surface), (0, 0, 0), ROOF_DETAIL_SLOT))
        return

    soffit_drop = soffit_clearance(mesh, pitch) if soffit_mode != 'OPEN' and eave >= 0.08 else 0
    if not rectangle_sides(outline):
        from .polygon_roofs import render_polygon_roof

        settings = {"tile_spacing": tile_spacing, "tile_row_spacing": tile_row_spacing,
                    "detail_spacing": detail_spacing, "seed": seed, "roof_cover": roof_cover,
                    "rain_gutters": rain_gutters, "ventilation_parts": ventilation_parts,
                    "soffit_mode": soffit_mode, "soffit_drop": soffit_drop,
                    "multi_ridge_gable": multi_ridge_gable}
        render_polygon_roof(mesh, outline, top, style, pitch, eave, slots, wall_sides,
                            drain_overrides, foundation, gable_end_first, settings, receivers)
        return

    if style == "GABLE":
        front = next(i for i, (a, b) in enumerate(segments(outline))
                     if wall_sides[frozenset((a, b))][0] == "1")
        start = (front + int(gable_end_first)) % 4
        outline = outline[start:] + outline[:start]
    a, b, c, d = outline
    width = hypot(b[0] - a[0], b[1] - a[1])
    depth = hypot(d[0] - a[0], d[1] - a[1])
    if style == "HIP" and width < depth:
        a, b, c, d = b, c, d, a
        outline = [a, b, c, d]
        width, depth = depth, width
    ux, uy = (b[0] - a[0]) / width, (b[1] - a[1]) / width
    vx, vy = -uy, ux
    expected = [(b[0] + vx * depth, b[1] + vy * depth),
                (a[0] + vx * depth, a[1] + vy * depth)]
    if any(hypot(p[0] - q[0], p[1] - q[1]) > 0.001 for p, q in zip((c, d), expected)):
        raise ValueError("Pitched roofs require a rectangular footprint")

    def point(x, y, z):
        return (a[0] + ux * x + vx * y, a[1] + uy * x + vy * y, top + z)

    slope = tan(pitch)
    if style == "GABLE":
        rise = depth / 2 * slope
        gable_wall(mesh, [point(0, 0, 0), point(0, depth / 2, rise), point(0, depth, 0)], ventilation_parts)
        gable_wall(mesh, [point(width, 0, 0), point(width, depth, 0), point(width, depth / 2, rise)], ventilation_parts)
    elif style == "SHED":
        rise = depth * slope
        mesh.face([point(0, 0, 0), point(0, depth, rise), point(0, depth, 0)], "Wall")
        mesh.face([point(width, 0, 0), point(width, depth, 0), point(width, depth, rise)], "Wall")
        mesh.face([point(width, depth, 0), point(0, depth, 0),
                   point(0, depth, rise), point(width, depth, rise)], "Wall")

    roof_faces, draining = roof_layout(width, depth, style, slope, eave)
    thickness = ROOF_THICKNESS
    rims, timbers_at_vertex = {}, defaultdict(list)
    ridges, slopes = [], []
    soffit_faces = []
    for index, face in enumerate(roof_faces):
        face = list(dict.fromkeys(face))
        lower = [point(*p) for p in face]
        if soffit_drop:
            soffit_faces.append([Vector(p) for p in lower])
        upper = [Vector(point(x, y, z + thickness)) for x, y, z in face]
        slopes.append(upper)
        mesh.face(upper, "Roof")
        mesh.face(lower[::-1], "Roof")
        for i in range(len(face)):
            j = (i + 1) % len(face)
            key = frozenset((face[i], face[j]))
            if key in rims:
                previous, rim = rims.pop(key)
                start, end = upper[i], upper[j]
                ridges.append((start, end))
                if mesh.roof_bearings and abs(start.z - end.z) > 0.005:
                    planes = (normal(upper), thickness), (normal(slopes[previous]), thickness)
                    timber = place_joint_timber(mesh, start, end, planes, HIP_TIMBER_SLOT)
                    if timber is not None:
                        for point_key in key:
                            timbers_at_vertex[point_key].append(timber)
            else:
                rims[key] = index, [lower[i], lower[j], upper[j], upper[i]]
    for index, upper in enumerate(slopes):
        timbers = dict.fromkeys(timber for vertex in dict.fromkeys(roof_faces[index])
                                for timber in timbers_at_vertex[vertex])
        roof_modules(mesh, upper, slots, tile_spacing, tile_row_spacing, detail_spacing, seed + index, roof_cover,
                     deck_drop=thickness, shared_timbers=timbers)
    if mesh.roof_dormer:
        for upper in slopes:
            dormer(mesh, upper)
    for _, rim in rims.values():
        mesh.face(rim, "Trim")
        extend_fascia(mesh, *rim[:2], soffit_drop, soffit_mode)
    for index, rim in rims.values():
        rake_details(mesh, rim[3], rim[2], slopes[index], thickness, roof_cover)
    if soffit_drop:
        perimeter = [point(x, y, 0)[:2] for x, y in ((-eave, -eave), (width + eave, -eave),
                                                    (width + eave, depth + eave), (-eave, depth + eave))]
        fit_soffit(mesh, segments(outline), segments(perimeter), soffit_faces, soffit_drop, soffit_mode)
    if mesh.roof_bearings:
        for start, end in ridges:
            roof_bearing(mesh, start, end, cos(pitch), thickness, RIDGE_BEAM_SLOT)
        for index, (start, end) in enumerate(segments(outline)):
            if style == 'HIP' or index in (0, 2):
                rise = depth * slope if style == 'SHED' and index == 2 else 0
                z = top + thickness + rise
                roof_bearing(mesh, (*start, z), (*end, z), cos(pitch), thickness, WALL_PLATE_SLOT)
    if roof_cover in CERAMIC_COVERS or RIDGE in slots:
        ridge_caps(mesh, ridges)
    finish_ridges(mesh, ridges, roof_cover, (Vector(p) for _, rim in rims.values() for p in rim[2:]))
    if rain_gutters:
        edges = []
        for (x1, y1, z1), (x2, y2, z2), index in draining:
            wall_start, wall_end = outline[index], outline[(index + 1) % 4]
            side, first = wall_sides[frozenset((wall_start, wall_end))]
            edges.append(EaveRun(point(x1, y1, z1 + thickness), point(x2, y2, z2 + thickness),
                                 side, (*wall_start, top), (*wall_end, top), wall_start == first, -foundation,
                                 fascia_depth=thickness))
        gutters(mesh, edges, drain_overrides, receivers)


def soffit_clearance(mesh, pitch):
    if not mesh.rafter_spacing:
        return 0.025
    bearing = WALL_PLATE_DEPTH if mesh.roof_bearings or mesh.purlin_spacing else 0
    return RAFTER_DEPTH / cos(pitch) + bearing + 0.025


def lower_roof(mesh, a, b, side, forward, height, projection, pitch, slots, tile_spacing,
               tile_row_spacing, detail_spacing, seed, roof_cover, rain_gutters, foundation, overrides, soffit_mode,
               support_spacing=0):
    start, end = (Vector((*point, 0)) for point in (a, b))
    axis = (end - start).normalized()
    outward = axis.cross(Vector((0, 0, 1)))
    width = (end - start).length
    back_z = height - 0.065
    slope = tan(pitch)
    front_z = back_z - projection * slope

    def edge(x, distance, z):
        return start + axis * x + outward * distance + Vector((0, 0, z))

    upper = [edge(-0.17, projection, front_z), edge(width + 0.17, projection, front_z),
             edge(width + 0.17, -0.012, back_z), edge(-0.17, -0.012, back_z)]
    thickness = LOWER_ROOF_THICKNESS
    bottom = [p - Vector((0, 0, thickness)) for p in upper]
    mesh.face(upper, "Lower Roof")
    mesh.face(bottom[::-1], "Lower Roof")
    soffit_drop = soffit_clearance(mesh, pitch) if soffit_mode != 'OPEN' else 0
    for index in range(4):
        next_index = (index + 1) % 4
        mesh.face([bottom[index], bottom[next_index], upper[next_index], upper[index]], "Trim")
        if index != 2:
            extend_fascia(mesh, bottom[index], bottom[next_index], soffit_drop, soffit_mode)
        if index in (1, 3):
            rake_details(mesh, upper[index], upper[next_index], upper, thickness, roof_cover)
    if soffit_drop:
        wall = (tuple(edge(-0.17, 0, 0).to_2d()), tuple(edge(width + 0.17, 0, 0).to_2d()))
        eaves = (tuple(upper[0].to_2d()), tuple(upper[1].to_2d()))
        fit_soffit(mesh, [wall], [eaves], [bottom], soffit_drop, soffit_mode, close_ends=True)
    roof_modules(mesh, upper, slots, tile_spacing, tile_row_spacing, detail_spacing, seed, roof_cover,
                 deck_drop=thickness)
    effective_slope = (back_z - front_z) / (projection + 0.012)
    outer_z = front_z + effective_slope * 0.095
    post_top = outer_z - thickness - soffit_drop
    if soffit_mode.startswith('HORIZONTAL'):
        post_top = front_z - thickness - soffit_drop
    if mesh.roof_bearings:
        normal_z = normal(upper).z
        for distance, z in ((0, front_z + effective_slope * projection), (projection - 0.095, outer_z)):
            roof_bearing(mesh, edge(0, distance, z), edge(width, distance, z), normal_z, thickness, WALL_PLATE_SLOT)
        post_top = outer_z - thickness - RAFTER_DEPTH / normal_z - WALL_PLATE_DEPTH
    stations = [0.17, width - 0.17]
    if support_spacing:
        bays = ceil((width - 0.34) / max(support_spacing, 0.65))
        if bays > MAX_ANCHORS:
            raise ValueError("Increase support spacing or split the lower roof")
        step = (width - 0.34) / max(1, bays)
        entrance = mesh.entry_intervals.get((a, b))
        for i in range(1, bays):
            center = 0.17 + i * step
            if entrance:
                center, _ = outlet_position(width, [entrance], center / width, clearance=0.13,
                                            limits=(center - step * 0.35, center + step * 0.35))
            if center is not None:
                stations.append(center)
    yaw = atan2(axis.y, axis.x)
    post_depth = projection - 0.095
    for x in stations:
        center = edge(x, post_depth, -foundation)
        if mesh.equipment:
            mesh.equipment.reserve(Wall(a, b), x - .10, x + .10, -foundation, post_top,
                                   post_depth - .10, post_depth + .10, 'lower_roof_post')
        if SUPPORT_BASE_SLOT in slots or support_spacing:
            install_support(mesh, center, center.z + 0.10, yaw, (0.20, 0.20), SUPPORT_BASE_SLOT)
            center.z += 0.10
        install_support(mesh, center, post_top, yaw, (0.11, 0.11), SUPPORT_POST_SLOT)
    if rain_gutters:
        fitted_posts = support_spacing or SUPPORT_POST_SLOT in slots or SUPPORT_BASE_SLOT in slots
        obstacles = tuple((x - 0.11, x + 0.11) for x in stations) if fitted_posts else ()
        gutters(mesh, [EaveRun(tuple(upper[0]), tuple(upper[1]), f"A{side}",
                              tuple(edge(0, projection - 0.12, front_z)),
                              tuple(edge(width, projection - 0.12, front_z)),
                              forward=forward, ground=-foundation, obstacles=obstacles, fascia_depth=thickness,
                              wall_foundation=False)], overrides)
    return back_z - 0.19 * slope
