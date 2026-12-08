"""Build open eaves gutters and downpipes from the roof's draining edges."""

from collections import defaultdict
from dataclasses import dataclass
from math import atan2, ceil, cos, pi, sin

from mathutils import Matrix, Vector


UP = Vector((0, 0, 1))
GUTTER_STOP_SLOT = 28
GUTTER_COLLECTOR_SLOT = 29
GUTTER_HANGER_SLOT = 33
PIPE_BRACKET_SLOT = 34
STRAIGHT_PIPE_SLOT = 84
OFFSET_PIPE_SLOT = 85
EAVE_ELBOW_SLOT = 86
PIPE_RADIUS = 0.035
ELBOW_REACH = 0.065
ELBOW_TURN = pi / 3
GUTTER_PROFILES = (
    ('HALF_ROUND', 'Half-round gutter', 'Half-round eaves gutter and round downpipes'),
    ('BOX', 'Box gutter', 'Rectangular eaves gutter and 45 × 60 mm downpipes'),
    ('CHAIN', 'Rain chain', 'Half-round eaves gutter with hanging interlocking links'),
)
CHAIN_LINK = 'drain.chain_link'
BOX_HANGER = 'drain.box_hanger'
BOX_BRACKET = 'drain.box_bracket'


@dataclass(frozen=True)
class EaveRun:
    start: tuple
    end: tuple
    key: str
    wall_start: tuple | None
    wall_end: tuple | None
    forward: bool = True
    ground: float = 0.0
    obstacles: tuple = ()
    span: tuple = (0.0, 1.0)
    fascia_depth: float = 0.0
    wall_foundation: bool = True
    foundation_step: tuple | None = None

    @property
    def axis(self):
        return Vector((self.end[0] - self.start[0], self.end[1] - self.start[1], 0)).normalized()


CHANNEL = [(0.085 * cos(a), 0.070 * sin(a))
           for a in (pi, 1.2 * pi, 1.4 * pi, 1.6 * pi, 1.8 * pi, 2 * pi)]
CHANNEL += [(0.079 * cos(a), 0.064 * sin(a))
            for a in (2 * pi, 1.8 * pi, 1.6 * pi, 1.4 * pi, 1.2 * pi, pi)]
BOX_CHANNEL = [(-.085, 0), (-.085, -.070), (-.026, -.070), (.026, -.070), (.085, -.070), (.085, 0),
               (.079, 0), (.079, -.064), (.026, -.064), (-.026, -.064), (-.079, -.064), (-.079, 0)]


def sweep(mesh, rings, role, cap_start=True, cap_end=True, openings=()):
    if cap_start:
        mesh.face(rings[0][::-1], role)
    if cap_end:
        mesh.face(rings[-1], role)
    cuts = {index for center in openings for index in (center - 1, center)}
    for index, (first, second) in enumerate(zip(rings, rings[1:])):
        for i in range(len(first)):
            if index in cuts and i in (2, 8):
                continue
            j = (i + 1) % len(first)
            mesh.face([first[i], first[j], second[j], second[i]], role)
    for center in openings:
        left, middle, right = rings[center - 1:center + 2]
        mesh.face([left[i] for i in (8, 9, 2, 3)], role)
        mesh.face([right[i] for i in (3, 2, 9, 8)], role)
        for first, second in ((left, middle), (middle, right)):
            mesh.face([first[3], second[3], second[8], first[8]], role)
            mesh.face([first[9], second[9], second[2], first[2]], role)


def pipe_rings(path, axis, radius, section=None):
    for index, point in enumerate(path):
        before = path[max(index - 1, 0)]
        after = path[min(index + 1, len(path) - 1)]
        direction = (after - before).normalized()
        cross = direction.cross(axis).normalized()
        yield ([point + x * axis + y * cross for x, y in section] if section
               else [point + radius * (cos(i * pi / 6) * axis + sin(i * pi / 6) * cross)
                     for i in range(12)])


def hollow_pipe(mesh, path, axis, radius, role, thickness=0.006, cap_start=True, cap_end=True, rectangle=None):
    outer = inner = None
    if rectangle:
        w, d = rectangle
        outer = [(a*w, b*d) for a, b in ((-1,-1), (1,-1), (1,1), (-1,1))]
        inner = [(a*(w-thickness), b*(d-thickness)) for a, b in ((-1,-1), (1,-1), (1,1), (-1,1))]
    outside = list(pipe_rings(path, axis, radius, outer))
    inside = list(pipe_rings(path, axis, radius - thickness, inner))
    sweep(mesh, outside, role, False, False)
    sweep(mesh, [ring[::-1] for ring in inside], role, False, False)
    ends = ((cap_start, outside[0][::-1], inside[0][::-1]), (cap_end, outside[-1], inside[-1]))
    for enabled, outer, inner in ends:
        if not enabled:
            continue
        for i in range(len(outer)):
            j = (i + 1) % len(outer)
            mesh.face([outer[i], outer[j], inner[j], inner[i]], role)


def outlet_position(length, obstacles, requested=None, clearance=0.06, setback=0.10, limits=None):
    low, high = setback, length - setback
    if limits is not None:
        low, high = max(low, limits[0]), min(high, limits[1])
    intervals = []
    cursor = low
    for left, right in sorted(obstacles):
        left, right = max(low, left - clearance), min(high, right + clearance)
        if right < cursor or left > high:
            continue
        if left - cursor > 1e-5:
            intervals.append((cursor, left))
        cursor = max(cursor, right)
    if high - cursor > 1e-5:
        intervals.append((cursor, high))
    if not intervals:
        return None, 'BLOCKED'
    if requested is not None:
        preferred = requested * length
        if any(a <= preferred <= b for a, b in intervals):
            return preferred, 'MANUAL'
    else:
        preferred = max(setback, min(0.14, length * 0.22))
        for candidate in (preferred, length - preferred):
            if any(a <= candidate <= b for a, b in intervals):
                return candidate, 'AUTO'
    options = [min(max(preferred, a), b) for a, b in intervals]
    return min(options, key=lambda x: abs(x - preferred)), 'FALLBACK' if requested is not None else 'AUTO'


@dataclass
class Outlet:
    status: str
    distance: float | None = None
    fraction: float | None = None
    elevation: float | None = None
    catchment_length: float = 0

    def report(self, on_lower_roof, span_limit):
        entry = {"status": self.status}
        if self.elevation is not None:
            entry.update(fraction=self.fraction, outlet_elevation_m=self.elevation - 0.069,
                         catchment_length_m=self.catchment_length)
            if 0 < span_limit < self.catchment_length - 1e-5:
                entry["long_span"] = True
            if on_lower_roof:
                entry["discharge"] = "LOWER_ROOF"
        return entry


def plan_outlets(edge, obstacles, requested, distance_to_wall, wall_length, run_length, span_limit):
    lower, upper = edge.span
    if requested is not None:
        requested = ((requested if edge.forward else 1 - requested) - lower) / (upper - lower)
    count = max(1, ceil(run_length / span_limit)) if span_limit > 0 else 1
    if count > 256:
        raise ValueError("Split the roof or increase the gutter length per outlet")
    zone = run_length / count
    primary = 0 if edge.forward else count - 1
    if requested is not None:
        primary = min(count - 1, max(0, int((distance_to_wall + requested * wall_length) / zone)))
    outlets = []
    for i in range(count):
        manual = i == primary and requested is not None
        desired = requested if manual else None
        limits = (0.025 - distance_to_wall, run_length - 0.025 - distance_to_wall)
        if count > 1:
            # Leave room for both fittings at a zone boundary.
            margin = 0 if manual else 0.11
            a = i * zone - distance_to_wall + (margin if i else 0.025)
            b = (i + 1) * zone - distance_to_wall - (margin if i < count - 1 else 0.025)
            limits = (a, b)
            if not manual:
                desired = ((a + b) / 2) / wall_length
        offset, status = outlet_position(wall_length, obstacles, desired, limits=limits)
        if offset is None:
            outlets.append(Outlet(status))
            continue
        fraction = lower + offset / wall_length * (upper - lower)
        outlets.append(Outlet(status if manual else 'AUTO', distance_to_wall + offset,
                              fraction if edge.forward else 1 - fraction))
    return outlets, primary


def grade_outlets(outlets, start, end, direction, run_length, fall, minimum_elevation):
    """Build a continuous channel profile with high points between adjacent outlets."""
    active = [outlet for outlet in outlets if outlet.distance is not None]
    while active:
        high_points = [0.0, *((a.distance + b.distance) / 2 for a, b in zip(active, active[1:])), run_length]
        heights = [start.z + (end.z - start.z) * distance / run_length for distance in high_points]
        rejected = []
        for i, outlet in enumerate(active):
            distance = outlet.distance
            elevation = min(heights[i] - fall * (distance - high_points[i]),
                            heights[i + 1] - fall * (high_points[i + 1] - distance))
            if elevation < minimum_elevation:
                outlet.elevation = None
                outlet.status = 'SHORT'
                rejected.append(i)
            else:
                outlet.elevation = elevation
                outlet.catchment_length = high_points[i + 1] - high_points[i]
        if not rejected:
            break
        for i in reversed(rejected):
            active.pop(i)
    points, openings = [], []
    for i, outlet in enumerate(active):
        distance = outlet.distance
        center = start + direction * distance
        center.z = outlet.elevation
        if i:
            high = start + direction * high_points[i]
            high.z = heights[i]
            points.append(high)
        half_opening = min(0.022, distance / 3, (run_length - distance) / 3)
        points.extend((center - direction * half_opening, center, center + direction * half_opening))
        openings.append(len(points) - 1)  # Center ring after the start ring is added.
    return points, openings


def hanger_stations(length, outlets, start_joined, end_joined):
    start, end = (0.18 if start_joined else 0.09), length - (0.18 if end_joined else 0.09)
    clearance = 0.16
    for left, right in zip((start, *(distance + clearance for distance in outlets)),
                           (*(distance - clearance for distance in outlets), end)):
        left, right = max(start, left), min(end, right)
        span = right - left
        if span < 0.035:
            continue
        if span < 0.18:
            yield (left + right) / 2
        else:
            steps = ceil(span / 0.60)
            for index in range(steps + 1):
                yield left + index * span / steps


def gutter_hangers(mesh, channel, direction, outward, outlets, start_joined, end_joined, fascia_depth):
    start, end = channel[0], channel[-1]
    length = (end - start).dot(direction)
    stations = hanger_stations(length, outlets, start_joined, end_joined)
    rotation = (0, 0, atan2(direction.y, direction.x))
    along = [(point - start).dot(direction) for point in channel]
    segment = 0
    for distance in stations:
        if len(mesh.anchors) >= mesh.anchor_limit:
            raise ValueError("Split the roof or disable gutter and pipe brackets")
        while along[segment + 1] < distance:
            segment += 1
        t = (distance - along[segment]) / (along[segment + 1] - along[segment])
        lip = channel[segment].lerp(channel[segment + 1], t) - UP * 0.018
        fascia_z = start.z + (end.z - start.z) * distance / length
        mesh.anchors.append((tuple(lip), rotation, BOX_HANGER if mesh.gutter_profile == 'BOX' else GUTTER_HANGER_SLOT))
        if fascia_z - fascia_depth > lip.z - 0.035:
            # Extend only the mounting leg when the gutter sits below the fascia.
            mount_top = Vector((lip.x, lip.y, fascia_z - fascia_depth / 2))
            mount_bottom = lip - UP * 0.045
            section = [(-0.016, 0.004), (0.016, 0.004), (0.016, -0.007), (-0.016, -0.007)]
            sweep(mesh, [[point + direction * x + outward * y for x, y in section]
                         for point in (mount_bottom, mount_top)], "Gutter Fitting")


def gutters(mesh, edges, overrides, receivers=None):
    """Each roof edge is paired with the corresponding facade edge in the same direction."""
    if not edges:
        return
    receivers = receivers or {}
    box = mesh.gutter_profile == 'BOX'
    chain = mesh.gutter_profile == 'CHAIN'
    section = BOX_CHANNEL if box else CHANNEL
    normals = [edge.axis.cross(UP) for edge in edges]
    starts, ends = defaultdict(list), defaultdict(list)
    for edge, outward in zip(edges, normals):
        starts[edge.start].append(outward)
        ends[edge.end].append(outward)

    def miter(point, outward, adjacent):
        if len(starts[point]) != 1 or len(ends[point]) != 1:
            return None
        other = adjacent[point][0]
        denominator = 1 + outward.dot(other)
        return (outward + other) / denominator if denominator >= 0.25 else None
    for edge, outward in zip(edges, normals):
        start, end = Vector(edge.start), Vector(edge.end)
        direction = edge.axis
        run_length = (end - start).dot(direction)
        if run_length < 0.4:
            mesh.drain_report[edge.key] = {"status": "SHORT"}
            continue
        outlets, primary, distance_to_wall = [Outlet('NO_WALL')], 0, 0.0
        if edge.wall_start is not None and edge.wall_end is not None:
            wall_start, wall_end = Vector(edge.wall_start), Vector(edge.wall_end)
            length = (wall_end - wall_start).dot(direction)
            if length > 0.20:
                distance_to_wall = (wall_start - start).dot(direction)
                blockers = (mesh.drain_blockers.get((edge.wall_start[:2], edge.wall_end[:2]), ())
                            if edge.wall_foundation else ())
                outlets, primary = plan_outlets(edge, (*blockers, *edge.obstacles), overrides.get(edge.key),
                                                distance_to_wall, length, run_length, mesh.gutter_span)
        receiver = receivers.get(edge.key.split(".", 1)[0])
        bottom, minimum_drop = (edge.ground + 0.16, 0.6) if receiver is None else (receiver + 0.04, 0.285)
        points, openings = grade_outlets(outlets, start, end, direction, run_length, mesh.gutter_fall,
                                          bottom + minimum_drop)
        entries = [outlet.report(receiver is not None, mesh.gutter_span) for outlet in outlets]
        start_miter, end_miter = miter(edge.start, outward, ends), miter(edge.end, outward, starts)
        profiles = [(start, start_miter if start_miter is not None else outward)]
        profiles.extend((point, outward) for point in points)
        profiles.append((end, end_miter if end_miter is not None else outward))
        rings = [[point + radial * (0.048 + x) + UP * (-0.018 + z) for x, z in reversed(section)]
                 for point, radial in profiles]
        sweep(mesh, rings, "Gutter", start_miter is None, end_miter is None, openings)
        if mesh.drain_supports and edge.fascia_depth:
            distances = [outlet.distance for outlet in outlets if outlet.elevation is not None]
            gutter_hangers(mesh, [start, *points, end], direction, outward, distances,
                           start_miter is not None, end_miter is not None, edge.fascia_depth)
        for center, joined, outward_axis in ((start, start_miter, -direction), (end, end_miter, direction)):
            if joined is not None:
                continue
            lip = center + outward * 0.048 - UP * 0.018
            if not box and GUTTER_STOP_SLOT in mesh.slots:
                mesh.anchors.append((tuple(lip), (0, 0, atan2(outward_axis.y, outward_axis.x)), GUTTER_STOP_SLOT))
            else:
                profile = section[:6]
                plate = [lip + outward * x + UP * z for x, z in profile]
                if outward_axis.dot(direction) > 0:
                    plate.reverse()
                sweep(mesh, [plate, [p + outward_axis * 0.009 for p in plate]], "Gutter Fitting")

        for outlet, entry in zip(outlets, entries):
            if outlet.elevation is None:
                continue
            mouth = start + direction * outlet.distance + outward * 0.048
            mouth.z = outlet.elevation - (0.088 if box else 0.069)
            if box:
                entry["outlet_elevation_m"] = mouth.z
            wall_point = wall_start + direction * (outlet.distance - distance_to_wall)
            step = edge.foundation_step or (mesh.foundation_step if edge.wall_foundation else None)
            if chain:
                chain_bottom = receiver + .023 if receiver is not None else edge.ground + .025
                rain_chain(mesh, mouth, direction, chain_bottom, edge.ground if receiver is None else None)
                continue
            elbows = downpipe(mesh, mouth, wall_point, direction, outward, bottom, eaves=True, foundation_step=step,
                              ground=edge.ground if receiver is None else None)
            if not box and EAVE_ELBOW_SLOT in mesh.slots:
                entry["eaves_elbows"] = "COLLECTION" if elbows else "PROCEDURAL"
        report = entries[primary].copy()
        if len(entries) > 1:
            report["outlets"] = {str(i + 1): entry for i, entry in enumerate(entries if edge.forward else entries[::-1])}
        mesh.drain_report[edge.key] = report


def rain_chain(mesh, mouth, direction, bottom, ground):
    top = mouth - UP * .021
    drop = top.z - bottom
    count = max(1, ceil(drop/.073))
    if len(mesh.anchors) + count > mesh.anchor_limit:
        raise ValueError("Split the roof before placing rain chain links")
    pitch = drop/count
    yaw = atan2(direction.y, direction.x)
    for i in range(count):
        center = top - UP*((i+.5)*pitch)
        pipe_anchor(mesh, center, (0, 0, yaw + (i % 2)*pi/2), CHAIN_LINK, (1, 1, pitch/.073))
    tail = Vector((top.x, top.y, bottom))
    hollow_pipe(mesh, [mouth+UP*.012, top], direction, .036, 'Gutter Fitting')
    if mesh.equipment:
        mesh.drain_paths.append(([top, tail], direction, ground, .030))


def pipe_route(mouth, wall_point, outward, bottom, foundation_step=None):
    return pipe_route_and_support(mouth, wall_point, outward, bottom, foundation_step)[0]


def pipe_attachment(mouth, wall_point, outward):
    return Vector((wall_point.x, wall_point.y, mouth.z)) + outward * 0.062


def pipe_route_and_support(mouth, wall_point, outward, bottom, foundation_step=None):
    """Return a downhill centerline, including the offset toward the wall and shoe."""
    attach = pipe_attachment(mouth, wall_point, outward)
    drop = mouth.z - bottom
    path = [mouth]
    if (attach - mouth).length > 0.01:
        path.extend((mouth - UP * min(0.115, drop * 0.15), attach - UP * min(0.30, drop * 0.48)))
    rise = min(0.12, drop * 0.30)
    shoe = Vector((attach.x, attach.y, bottom + rise))
    upper = path[-1]
    lower = shoe
    if foundation_step is not None:
        plinth_top, projection = foundation_step
        shift = max(0.0, projection + 0.047 - 0.062)
        if shift and bottom < plinth_top + 0.04:
            turn = max(plinth_top + 0.055, shoe.z + 0.035)
            kick = Vector((shoe.x, shoe.y, turn))
            lower = kick + UP * min(shift, max(0.04, upper.z - turn - 0.03))
            if upper.z > lower.z:
                path.extend((lower, kick + outward * shift))
                shoe += outward * shift
            else:
                lower = shoe
    path.extend((shoe, shoe + outward * rise - UP * (rise * 0.83)))
    return path, lower, upper


def fitted_elbow_pair(path, attachment, bracket_bottom):
    lateral = attachment - path[0]
    distance = lateral.length
    inclined_length = distance / sin(ELBOW_TURN)
    if inclined_length < 2 * ELBOW_REACH + 0.025:
        return None
    toward = lateral / distance
    first = path[0] - UP * (ELBOW_REACH + 0.04)
    second = first + lateral - UP * (inclined_length * cos(ELBOW_TURN))
    if second.z - ELBOW_REACH < max(path[3].z + 0.08, bracket_bottom.z + 0.14):
        return None
    return first, second, toward


def pipe_anchor(mesh, point, rotation, slot, scale=None):
    if len(mesh.anchors) >= mesh.anchor_limit:
        raise ValueError("Split the roof before placing rainwater fittings")
    if scale is not None:
        mesh.anchor_scales[len(mesh.anchors)] = scale
    mesh.anchors.append((tuple(point), tuple(rotation), slot))


def straight_pipe(mesh, start, end, axis, section_slot, cap_start=False, cap_end=False):
    travel = end - start
    length = travel.length
    if length < 1e-5:
        return
    slot = section_slot if section_slot in mesh.slots else STRAIGHT_PIPE_SLOT
    if slot in mesh.slots:
        z = travel / length
        x = (axis - z * axis.dot(z)).normalized()
        rotation = Matrix((x, z.cross(x), z)).transposed().to_euler()
        pipe_anchor(mesh, (start + end) / 2, rotation, slot, (1, 1, length))
    else:
        hollow_pipe(mesh, [start, end], axis, PIPE_RADIUS, "Downspout", cap_start=cap_start, cap_end=cap_end)


def assemble_pipe(mesh, path, axis, offset, elbow_pair):
    if elbow_pair is not None:
        first, second, toward = elbow_pair
        path = [path[0], first, second, *path[3:]]
        across = toward.cross(UP)
    start = path[0]
    for i in range(1, len(path) - 1):
        previous, corner, following = path[i - 1:i + 2]
        incoming, outgoing = corner - previous, following - corner
        custom = elbow_pair is not None and i in (1, 2)
        reach = ELBOW_REACH if custom else min(ELBOW_REACH, incoming.length * .35, outgoing.length * .35)
        before = corner - incoming.normalized() * reach
        after = corner + outgoing.normalized() * reach
        slot = OFFSET_PIPE_SLOT if offset and i == 2 else STRAIGHT_PIPE_SLOT
        straight_pipe(mesh, start, before, axis, slot, cap_start=i == 1)
        if custom:
            sign = 1 if i == 1 else -1
            rotation = Matrix((across, toward * sign, UP * sign)).transposed().to_euler()
            pipe_anchor(mesh, corner, rotation, EAVE_ELBOW_SLOT)
        else:
            hollow_pipe(mesh, [before, corner, after], axis, PIPE_RADIUS, "Downspout",
                        cap_start=False, cap_end=False)
        start = after
    straight_pipe(mesh, start, path[-1], axis, STRAIGHT_PIPE_SLOT, cap_end=True)


def downpipe(mesh, mouth, wall_point, direction, outward, bottom, collector_radius=0.048, eaves=False,
             foundation_step=None, ground=None):
    path, lower, upper = pipe_route_and_support(mouth, wall_point, outward, bottom, foundation_step)
    box = mesh.gutter_profile == 'BOX'
    attachment = pipe_attachment(mouth, wall_point, outward)
    offset = eaves and (attachment - mouth).length > 0.01
    elbows = fitted_elbow_pair(path, attachment, lower) if not box and offset and EAVE_ELBOW_SLOT in mesh.slots else None
    if mesh.equipment:
        centerline = [path[0], *elbows[:2], *path[3:]] if elbows else path
        mesh.drain_paths.append((centerline, direction, ground, max(collector_radius, .044)))
    if box:
        hollow_pipe(mesh, path, direction, PIPE_RADIUS, "Downspout", thickness=.0025, rectangle=(.0225,.030))
    elif elbows is not None or STRAIGHT_PIPE_SLOT in mesh.slots or (offset and OFFSET_PIPE_SLOT in mesh.slots):
        assemble_pipe(mesh, path, direction, offset, elbows)
        if elbows is not None:
            upper = elbows[1] - UP * ELBOW_REACH
    else:
        hollow_pipe(mesh, path, direction, PIPE_RADIUS, "Downspout")
    if box:
        hollow_pipe(mesh, [mouth+UP*.003, mouth-UP*.054], direction, .05,
                    "Gutter Fitting", thickness=.003, rectangle=(.037,.038))
    elif eaves and GUTTER_COLLECTOR_SLOT in mesh.slots:
        mesh.anchors.append((tuple(mouth), (0, 0, atan2(direction.y, direction.x)), GUTTER_COLLECTOR_SLOT))
    else:
        hollow_pipe(mesh, [mouth + UP * 0.015, mouth - UP * 0.085], direction, collector_radius,
                    "Gutter Fitting")
    if not mesh.drain_supports:
        return elbows is not None
    span = upper.z - lower.z
    if span < 0.12:
        return elbows is not None
    low = max(lower.z + 0.08, bottom + 0.29)
    high = upper.z - 0.15
    steps = ceil((high - low) / 0.9) if high - low >= 0.18 else 0
    rotation = (0, 0, atan2(direction.y, direction.x))
    for i in range(steps + 1):
        if len(mesh.anchors) >= mesh.anchor_limit:
            raise ValueError("Split the roof or disable gutter and pipe brackets")
        z = low + i * (high - low) / steps if steps else (lower.z + upper.z) / 2
        point = lower.lerp(upper, (z - lower.z) / span)
        mesh.anchors.append((tuple(point), rotation, BOX_BRACKET if box else PIPE_BRACKET_SLOT))
    return elbows is not None
