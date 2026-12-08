"""Core mesh builder, polygon operations, foundations, bands, supports and interior partitions."""

from math import atan2, ceil, cos, hypot, sin
from random import Random

from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt, intersect_line_line_2d, tessellate_polygon

from .facade_bands import fit_bands, prepare_runs, section_faces, section_points
from .facade_kits import FOUNDATION_VENT_SLOT


HORIZONTAL_SLOT = 9
VERTICAL_SLOT = 10
TILE_SLOT = 11
ROOF_DETAIL_SLOT = 12
FACADE_DETAIL_SLOT = 13
INTERIOR_SLOT = 14
SUPPORT_POST_SLOT = 58
SUPPORT_BASE_SLOT = 59
FOUNDATION_FLASHING_SLOT = 60
INTERIOR_DOOR_SLOT = 61
FLAT_ROOF_THICKNESS = 0.16
ROOF_THICKNESS = 0.12
LOWER_ROOF_THICKNESS = 0.095
FOUNDATION_JOINTS = (('PLAIN', "Standard foundation", "Use a solid foundation top and optional grilles"),
                     ('VENTED', "Continuous vented joint", "Place a recessed gap and flashing below the wall"))
FOUNDATION_FLASHING_DEPTH = 0.025
FOUNDATION_FLASHING = {
    FOUNDATION_FLASHING_SLOT: ("Foundation Flashing", ((0.001, -0.002), (0.019, -0.009), (0.021, -0.019),
                                                        (0.025, -0.019), (0.023, -0.005), (0.004, 0.002),
                                                        (0.004, 0.019), (0.001, 0.019))),
}
MAX_ANCHORS = 30_000
WINDOW_MODULE_MODES = (
    ('WINDOWS', 'Fit into window bays', 'Keep entrances, storefronts and balcony access when placing custom windows'),
    ('FULL_WALL', 'Replace the wall layout', 'Repeat the custom opening across the entire tagged wall'),
)


class BuildingMesh:
    anchor_limit = MAX_ANCHORS

    def __init__(self, *, slots=(), gutter_fall=3.0, gutter_span=12, rafter_spacing=0, purlin_spacing=0,
                 roof_bearings=True, drain_supports=True, gutter_profile='HALF_ROUND', rafter_cut='PLUMB',
                 rake_trim=False, ridge_vent=False, snow_guards=False, ceramic_details=False,
                 traditional=False):
        self.vertices = []
        self.indices = {}
        self.point_indices = {}
        self.faces = []
        self.roles = []
        self.uvs = {}
        self.smooth = set()
        self.anchors = []
        self.anchor_scales = {}
        self.anchor_offsets = {}
        self.anchor_variants = {}
        self.fitted_parts = {}
        self.sash_sources = {}
        self.cuts = []
        self.drain_blockers = {}
        self.entry_intervals = {}
        self.foundation_step = None
        self.drain_report = {}
        self.drain_paths = []
        self.equipment = None
        self.module_envelopes = {}
        self.accessory_conflicts = 0
        self.unbound_edges = 0
        self.short_edges = 0
        self.slots = slots
        self.gutter_fall = gutter_fall / 1000
        self.gutter_span = gutter_span
        self.rafter_spacing = rafter_spacing
        self.purlin_spacing = purlin_spacing
        self.roof_bearings = roof_bearings and rafter_spacing > 0
        self.drain_supports = drain_supports
        self.gutter_profile, self.rafter_cut = gutter_profile, rafter_cut
        self.rake_trim, self.ridge_vent, self.snow_guards = rake_trim, ridge_vent, snow_guards
        self.ceramic_details, self.traditional = ceramic_details, traditional
        self.construction_method = 'AUTO'
        self.era = 'HEISEI'
        self.roof_dormer = False
        self.dormer_placed = False
        self.rooftop_penthouse = False
        self.window_openings = []
        self.entry_lamps = []
        self.entry_lamp_yaws = {}
        self.uv_channels = {}
        self.side_index = 0
        self.time_of_day = 'DAY'
        self.interior_depth_mode = 'NONE'
        self.shutter_open_ratio = -1.0
        self.separate_shutters = False
        self.opening_cut_volumes = []
        self.tile_stagger = 0.0
        self.tile_chaos_pos = 0.0
        self.tile_chaos_rot = 0.0
        self.tile_chaos_scale = 0.0

    def face(self, points, role, uv=None, smooth=False):
        face = []
        for point in points:
            point = tuple(point)
            index = self.point_indices.get(point)
            if index is None:
                x, y, z = point
                key = (round(x, 7), round(y, 7), round(z, 7))
                index = self.indices.get(key)
                if index is None:
                    index = self.indices[key] = len(self.vertices)
                    self.vertices.append(point)
                self.point_indices[point] = index
            face.append(index)
        if len(set(face)) == len(face):
            if uv is not None:
                self.uvs[len(self.faces)] = uv
            if smooth:
                self.smooth.add(len(self.faces))
            self.faces.append(face)
            self.roles.append(role)

    def slab(self, outline, low, high, role, sides=True, cap_top=True):
        triangles = tessellate_polygon([[Vector((x, y, 0)) for x, y in outline]])
        for triangle in triangles:
            a, b, c = (outline[index] for index in triangle)
            if (b[0] - a[0]) * (c[1] - a[1]) < (b[1] - a[1]) * (c[0] - a[0]):
                b, c = c, b
            if cap_top:
                self.face([(*v, high) for v in (a, b, c)], role)
            self.face([(*v, low) for v in (c, b, a)], role)
        if sides:
            for start, end in segments(outline):
                self.face([(*start, low), (*end, low), (*end, high), (*start, high)], role)


def segments(points):
    return zip(points, points[1:] + points[:1])


def footprint(points, label="Footprint", minimum_edge=0.05, minimum_area=0.01):
    if not 3 <= len(points) <= 512:
        raise ValueError(f"{label} must have 3 to 512 boundary vertices")
    edges = list(segments(points))
    for i, (a, b) in enumerate(edges):
        if hypot(b[0] - a[0], b[1] - a[1]) < minimum_edge:
            raise ValueError(f"{label} contains an edge shorter than {minimum_edge:g} m")
        for j in range(i + 2, len(edges)):
            if i == 0 and j == len(edges) - 1:
                continue
            c, d = edges[j]
            if intersect_line_line_2d(Vector(a), Vector(b), Vector(c), Vector(d)) is not None:
                raise ValueError(f"{label} boundary must not cross itself")
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in edges)
    if abs(area) < minimum_area * 2:
        raise ValueError(f"{label} must enclose an area of at least {minimum_area:g} m²")
    return points if area > 0 else points[::-1]


def inside_loop(x, y, loop):
    return sum((ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay)
               for (ax, ay), (bx, by) in segments(loop)) % 2 == 1


def cut_panel(mesh, boundary, openings, project, role, reverse=False, interior=(), exact_vertices=False,
              uv_at=None, smooth=False):
    points, edges = [], []
    for loop in [boundary, *openings]:
        offset = len(points)
        points.extend(loop)
        edges.extend((offset + i, offset + (i + 1) % len(loop)) for i in range(len(loop)))
    points.extend(interior)
    vertices, _, faces, sources, *_ = delaunay_2d_cdt([Vector(p) for p in points], edges, [], 0, 1e-6, exact_vertices)
    if exact_vertices:
        vertices = [points[ids[0]] if ids else vertex for vertex, ids in zip(vertices, sources)]
    boxes = [(min(x for x, _ in loop), max(x for x, _ in loop),
              min(y for _, y in loop), max(y for _, y in loop), loop) for loop in openings]
    for face in faces:
        triangle = [vertices[index] for index in face]
        x = sum(p[0] for p in triangle) / len(triangle)
        y = sum(p[1] for p in triangle) / len(triangle)
        if inside_loop(x, y, boundary) and not any(
                a <= x <= b and c <= y <= d and inside_loop(x, y, loop) for a, b, c, d, loop in boxes):
            points = triangle[::-1] if reverse else triangle
            mesh.face([project(*p) for p in points], role, [uv_at(*p) for p in points] if uv_at else None, smooth)


def recess(mesh, opening, project, depth=0.15):
    if depth == 0:
        return
    for p, q in segments(opening):
        mesh.face([project(*p), project(*q), project(*q, depth), project(*p, depth)], "Reveal")


def vent_recess(mesh, boundary, opening, project, role, depth):
    cut_panel(mesh, boundary, [opening], project, role, exact_vertices=True)
    recess(mesh, opening, project, depth)
    mesh.face([project(x, z, depth) for x, z in opening], "Vent Recess")


def vent_rectangle(x, z, half_width, half_height):
    return [(x - half_width, z - half_height), (x + half_width, z - half_height),
            (x + half_width, z + half_height), (x - half_width, z + half_height)]


def filter_anchors(mesh, keep):
    """Filter mesh.anchors cleanly while remapping parallel anchor metadata dicts."""
    kept = []
    remap = {}
    for idx, entry in enumerate(mesh.anchors):
        pt, rot, slot = entry
        if keep(pt, rot, slot):
            remap[idx] = len(kept)
            kept.append(entry)
    if len(kept) == len(mesh.anchors):
        return
    mesh.anchors = kept
    mesh.anchor_scales = {remap[k]: v for k, v in mesh.anchor_scales.items() if k in remap}
    mesh.anchor_variants = {remap[k]: v for k, v in mesh.anchor_variants.items() if k in remap}
    mesh.anchor_offsets = {remap[k]: v for k, v in mesh.anchor_offsets.items() if k in remap}
    mesh.fitted_parts = {remap[k]: v for k, v in mesh.fitted_parts.items() if k in remap}


def rectangle_sides(outline):
    if len(outline) != 4:
        return False
    a, b, c, d = (Vector(point) for point in outline)
    side = b - a
    across = d - a
    return (side.length >= 0.05 and across.length >= 0.05
            and abs(side.normalized().dot(across)) * across.length < 0.001
            and (a + side + across - c).length < 0.001)


def offset_polygon(outline, width):
    points = [Vector(point) for point in outline]
    normals = []
    for a, b in segments(points):
        dx, dy = (b - a).normalized()
        normals.append(Vector((dy, -dx)))
    offset = []
    for i, point in enumerate(points):
        before, after = normals[i - 1], normals[i]
        denominator = 1 + before.dot(after)
        if denominator < 0.12:
            return None
        offset.append(tuple(point + (before + after) * (width / denominator)))
    try:
        return offset if footprint(offset, "Polygon offset", 0.001, 0.001) == offset else None
    except ValueError:
        return None


def foundation_outline(outline, width):
    if not width:
        return outline
    clockwise = sum(a[0] * b[1] - b[0] * a[1] for a, b in segments(outline)) < 0
    perimeter = offset_polygon(outline[::-1] if clockwise else outline, -width if clockwise else width)
    if perimeter is not None and clockwise:
        perimeter.reverse()
    if perimeter is None or any((Vector(b) - Vector(a)).dot(Vector(d) - Vector(c)) <= 0
                                for (a, b), (c, d) in zip(segments(outline), segments(perimeter))):
        raise ValueError("The foundation offset crosses a corner. Reduce its projection or setback.")
    return perimeter


def foundation_sides(mesh, outline, perimeter, top, depth, vent_allowed, contains):
    for (wall_a, wall_b), (a, b) in zip(segments(outline), segments(perimeter)):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = hypot(dx, dy)
        dx, dy = dx / length, dy / length

        def project(x, z, inset=0):
            return a[0] + x * dx - inset * dy, a[1] + x * dy + inset * dx, z

        z, x = top - depth / 2, length / 2
        panel = [(0, top - depth), (length, top - depth), (length, top), (0, top)]
        blockers = mesh.drain_blockers.setdefault((wall_a, wall_b), [])
        start = (a[0] - wall_a[0]) * dx + (a[1] - wall_a[1]) * dy
        wall_length = hypot(wall_b[0] - wall_a[0], wall_b[1] - wall_a[1])
        if (a[0] - wall_a[0]) * dy - (a[1] - wall_a[1]) * dx > 1e-5:
            if start > 1e-5:
                blockers.append((0, start))
            if start + length < wall_length - 1e-5:
                blockers.append((start + length, wall_length))
        if (length < 2 or not vent_allowed(wall_a, wall_b)
                or not all(contains(*project(x + delta, z, 0.05)[:2]) for delta in (-0.2, 0.2))):
            mesh.face([project(*p) for p in panel], "Foundation")
            continue
        vent_recess(mesh, panel, vent_rectangle(x, z, 0.15, 0.047), project, "Foundation", 0.05)
        mesh.anchors.append((project(x, z), (0, 0, atan2(dy, dx)), FOUNDATION_VENT_SLOT))
        blockers.append((start + x - 0.2, start + x + 0.2))


def fit_foundation(mesh, loops, perimeters, datum, depth, offset, vent_allowed, *, cap_at_wall=True,
                   vented_joint=False, projection=0, terrain_fn=None, terrain_embed=0.25):
    low = datum + offset - depth
    wall_base = datum - 0.023 if vented_joint else datum
    top = min(datum + offset, wall_base)
    stem = top < wall_base
    cap_at_wall = cap_at_wall or vented_joint
    outer, *holes = perimeters
    if terrain_fn is not None and outer:
        low = min(low, *(terrain_fn(p[0], p[1], low) - terrain_embed for p in outer))

    def cap(z, reverse=False):
        cut_panel(mesh, outer, holes, lambda x, y: (x, y, z), "Foundation", reverse=reverse,
                  exact_vertices=True)

    if holes:
        cap(low, reverse=True)
        if not stem and cap_at_wall:
            cap(top)
    else:
        mesh.slab(outer, low, top, "Foundation", sides=False, cap_top=not stem and cap_at_wall)

    def contains(x, y):
        return inside_loop(x, y, outer) and not any(inside_loop(x, y, hole) for hole in holes)

    for outline, perimeter in zip(loops, perimeters):
        foundation_sides(mesh, outline, perimeter, top, top - low, vent_allowed, contains)
        for (a, b), (c, d) in zip(segments(perimeter), segments(outline)):
            if stem:
                mesh.face([(*c, top), (*d, top), (*d, wall_base), (*c, wall_base)], "Foundation")
            if a != c and b != d and (stem or not cap_at_wall):
                mesh.face([(*a, top), (*b, top), (*d, top), (*c, top)], "Foundation")
        if vented_joint:
            try:
                recess_w = -0.022 + (0 if stem else min(projection, 0))
                backing = foundation_outline(outline, recess_w)
            except ValueError:
                backing = outline
            for a, b in segments(backing):
                mesh.face([(*a, wall_base), (*b, wall_base), (*b, datum), (*a, datum)], "Foundation Joint")
    if stem and cap_at_wall:
        cut_panel(mesh, loops[0], loops[1:], lambda x, y: (x, y, wall_base), "Foundation", exact_vertices=True)


def fit_foundation_flashing(mesh, loops, datum):
    gaps = {wall: (interval,) for wall, interval in mesh.entry_intervals.items()}
    for outline in loops:
        try:
            edge = foundation_outline(outline, FOUNDATION_FLASHING_DEPTH)
        except ValueError:
            edge = None
        fit_bands(mesh, prepare_runs(outline, edge, FOUNDATION_FLASHING_DEPTH), datum, gaps, FOUNDATION_FLASHING)
    if len(mesh.anchors) > mesh.anchor_limit:
        raise ValueError("Split the foundation before placing flashing modules")


def edge_band(mesh, outline, low, high, width, role, scupper=None):
    offset = offset_polygon(outline, width)
    if offset:
        outer, inner = (offset, outline) if width > 0 else (outline, offset)
        for (a, b), (c, d) in zip(segments(outer), segments(inner)):
            mesh.face([(*a, high), (*b, high), (*d, high), (*c, high)], role)
            mesh.face([(*c, low), (*d, low), (*b, low), (*a, low)], role)
            if scupper and scupper[:2] == (a, b):
                scupper_band(mesh, a, b, c, d, low, high, -width, role, scupper[2])
                continue
            mesh.face([(*a, low), (*b, low), (*b, high), (*a, high)], role)
            mesh.face([(*d, low), (*c, low), (*c, high), (*d, high)], role)
        return
    for (ax, ay), (bx, by) in segments(outline):
        length = hypot(bx - ax, by - ay)
        nx, ny = (by - ay) * width / length, (ax - bx) * width / length
        band = [(ax, ay), (ax + nx, ay + ny), (bx + nx, by + ny), (bx, by)]
        mesh.slab(band if width > 0 else band[::-1], low, high, role)


def scupper_band(mesh, a, b, c, d, low, high, thickness, role, outlet):
    origin, end = Vector(a), Vector(b)
    tangent = (end - origin).normalized()
    inward = Vector((-tangent.y, tangent.x))
    height = high - low
    left, right = outlet - 0.062, outlet + 0.062
    sill, head = 0.01, min(0.11, height - 0.026)
    opening = [(left, sill), (right, sill), (right, head), (left, head)]
    bounds = ((0, (end - origin).length),
              ((Vector(c) - origin).dot(tangent), (Vector(d) - origin).dot(tangent)))
    corners = {(0, 0): (*a, low), (0, height): (*a, high),
               (bounds[0][1], 0): (*b, low), (bounds[0][1], height): (*b, high)}
    inner_corners = {(bounds[1][0], 0): (*c, low), (bounds[1][0], height): (*c, high),
                     (bounds[1][1], 0): (*d, low), (bounds[1][1], height): (*d, high)}

    def position(x, z, inset=0):
        xy = origin + x * tangent + inset * inward
        return (*xy, low + z)

    for (x0, x1), inset, exact in zip(bounds, (0, thickness), (corners, inner_corners)):
        boundary = [(x0, 0), (x1, 0), (x1, height), (x0, height)]
        exact = {tuple(Vector(key)): value for key, value in exact.items()}
        cut_panel(mesh, boundary, [opening], lambda x, z: exact.get((x, z), position(x, z, inset)),
                  role, reverse=inset > 0)
    recess(mesh, opening, position, thickness)


def parapet_coping(mesh, outline, z, height):
    try:
        outer = foundation_outline(outline, 0.02)
        foundation_outline(outline, -0.17)
    except ValueError:
        return
    lip = min(0.018, height * 0.25)
    underside = -min(0.003, lip / 2)
    section = ((-0.17, -lip), (-0.165, -lip), (-0.165, underside), (0.015, underside + 0.004),
               (0.015, -lip), (0.020, -lip), (0.020, 0.010), (-0.17, 0.006))
    for _, run in prepare_runs(outline, outer, 0.02):
        start, end, _, _, begin_miter, end_miter, *_ = run
        head = section_points(start, begin_miter, z, section)
        tail = section_points(end, end_miter, z, section)
        for face in section_faces(head, tail, False, False):
            mesh.face(face, "Parapet Coping")


def placement_grid(bounds, spacing, jitter, seed, row_spacing=None):
    min_x, max_x, min_y, max_y = bounds
    row_spacing = row_spacing if row_spacing is not None else spacing
    nx = max(0, int((max_x - min_x) / spacing))
    ny = max(0, int((max_y - min_y) / row_spacing))
    if nx * ny > MAX_ANCHORS:
        raise ValueError("Increase the module spacing for this footprint")
    generator = Random(seed)
    for row in range(ny):
        for column in range(nx):
            x = min_x + (column + 0.5 + generator.uniform(-jitter, jitter)) * spacing
            y = min_y + (row + 0.5 + generator.uniform(-jitter, jitter)) * row_spacing
            yield x, y


def polygon_grid(outline, spacing, margin, seed, row_spacing=None):
    xs, ys = zip(*outline)
    bounds = min(xs), max(xs), min(ys), max(ys)
    for x, y in placement_grid(bounds, spacing, 0.2, seed, row_spacing):
        if all(inside_loop(x + dx, y + dy, outline) for dx in (-margin, margin) for dy in (-margin, margin)):
            yield x, y


def populate_interior(candidates, minimum, maximum, seed):
    if maximum <= 0:
        return
    random = Random(seed)
    probability = random.uniform(minimum, maximum)
    for candidate in candidates:
        if random.random() < probability:
            yield candidate


def partition_layout(outline, spacing):
    """Clip parallel partition centerlines to a simple, potentially concave outline."""
    minimum = min(y for _, y in outline)
    maximum = max(y for _, y in outline)
    edges = list(segments(outline))
    count = max(0, ceil((maximum - minimum) / max(spacing, 0.5) - 0.5) - 1)
    if count * len(outline) > MAX_ANCHORS:
        raise ValueError("Increase the interior partition spacing")
    for index in range(count):
        y = minimum + (index + 1) * (maximum - minimum) / (count + 1)
        crossings = sorted(ax + (y - ay) * (bx - ax) / (by - ay)
                           for (ax, ay), (bx, by) in edges if (ay > y) != (by > y))
        for left, right in zip(crossings[::2], crossings[1::2]):
            if right - left >= 1.35:
                yield y, left, right


def partition_volume(mesh, left, right, y, base, top, thickness, project=None, doorway=None):
    profile = [(left, 0), (right, 0), (right, top), (left, top)]
    if doorway is not None:
        a, b, head = doorway
        if head < top - 1e-5:
            profile[1:1] = [(a, 0), (a, head), (b, head), (b, 0)]
        else:
            partition_volume(mesh, left, a, y, base, top, thickness, project)
            partition_volume(mesh, b, right, y, base, top, thickness, project)
            return
    front = [(x, y - thickness / 2, base + z) for x, z in profile]
    back = [(x, y + thickness / 2, base + z) for x, z in profile]
    if project is not None:
        front = [project(*point) for point in front]
        back = [project(*point) for point in back]
    mesh.face(front, "Partition")
    mesh.face(back[::-1], "Partition")
    for i in range(len(profile)):
        j = (i + 1) % len(profile)
        mesh.face([front[j], front[i], back[i], back[j]], "Partition")


def partitions(mesh, layout, base, height, project=None, thickness=0.10):
    for y, left, right in layout:
        middle = (left + right) / 2
        head = min(2.1, height - 0.15)
        partition_volume(mesh, left + 0.10, right - 0.10, y, base, height - 0.12, thickness, project,
                         (middle - 0.45, middle + 0.45, head))


def scan_spans(polygon, row):
    values = sorted(ax + (row - ay) * (bx - ax) / (by - ay)
                    for (ax, ay), (bx, by) in segments(polygon) if (ay > row) != (by > row))
    return list(zip(values[::2], values[1::2]))


def strip_spans(polygon, center, half_width):
    spans = scan_spans(polygon, center)
    for row in (center - half_width, center + half_width):
        spans = [(max(a, c), min(b, d)) for a, b in spans for c, d in scan_spans(polygon, row)
                 if min(b, d) > max(a, c)]
    return spans


def install_support(mesh, center, high, yaw, size, slot):
    x, y, low = center
    width, depth = size
    if slot in mesh.slots:
        mesh.anchor_scales[len(mesh.anchors)] = (width, depth, high - low)
        mesh.anchors.append((tuple(center), (0, 0, yaw), slot))
    else:
        dx, dy = width / 2, depth / 2
        c, s = cos(yaw), sin(yaw)
        outline = [(x + u * c - v * s, y + u * s + v * c) for u, v in
                   ((-dx, -dy), (dx, -dy), (dx, dy), (-dx, dy))]
        mesh.slab(outline, low, high, "Support Footing" if slot == SUPPORT_BASE_SLOT else "Support")
