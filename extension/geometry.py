"""Generate building surfaces in meters in the footprint's coordinate frame."""

from math import atan2, ceil, cos, hypot, pi, tan
from random import Random

from mathutils import Matrix, Vector
from mathutils.geometry import delaunay_2d_cdt, intersect_line_line_2d, normal, tessellate_polygon

from .drainage import EaveRun, downpipe, gutters, outlet_position
from .cutters import WallCut, WallDepth
from .facade_kits import (ALUMINUM_SASH, FROSTED_SASH, OUTDOOR_UNIT, PURLIN_SLOT, RAFTER_DEPTH, RAFTER_SLOT,
                          RIDGE_BEAM_SLOT, ROLLER_SHUTTER, SERVICE_METER, SHUTTER_POCKET, TIMBER_SASH, WALL_AC,
                          WALL_PLATE_DEPTH, WALL_PLATE_SLOT, WINDOW_GRILLE, WOOD_GRILLE)
from .roof_kits import CERAMIC_COVERS, EAVES, RIDGE, RIDGE_LENGTH, WORK_COURSE, WORK_WIDTH


HORIZONTAL_SLOT = 9
VERTICAL_SLOT = 10
TILE_SLOT = 11
ROOF_DETAIL_SLOT = 12
FACADE_DETAIL_SLOT = 13
INTERIOR_SLOT = 14
MAX_ANCHORS = 30_000


class BuildingMesh:
    anchor_limit = MAX_ANCHORS

    def __init__(self, *, slots=(), gutter_fall=3.0, gutter_span=12, rafter_spacing=0, purlin_spacing=0,
                 roof_bearings=True, drain_supports=True):
        self.vertices = []
        self.indices = {}
        self.faces = []
        self.roles = []
        self.uvs = {}
        self.smooth = set()
        self.anchors = []
        self.anchor_scales = {}
        self.cuts = []
        self.drain_blockers = {}
        self.drain_report = {}
        self.accessory_conflicts = 0
        self.slots = slots
        self.gutter_fall = gutter_fall / 1000
        self.gutter_span = gutter_span
        self.rafter_spacing = rafter_spacing
        self.purlin_spacing = purlin_spacing
        self.roof_bearings = roof_bearings and rafter_spacing > 0
        self.drain_supports = drain_supports

    def face(self, points, role, uv=None, smooth=False):
        face = []
        for point in points:
            point = tuple(point)
            key = tuple(round(value, 7) for value in point)
            if key not in self.indices:
                self.indices[key] = len(self.vertices)
                self.vertices.append(point)
            face.append(self.indices[key])
        if len(set(face)) == len(face):
            if uv is not None:
                self.uvs[len(self.faces)] = uv
            if smooth:
                self.smooth.add(len(self.faces))
            self.faces.append(face)
            self.roles.append(role)

    def slab(self, outline, low, high, role, sides=True):
        triangles = tessellate_polygon([[Vector((x, y, 0)) for x, y in outline]])
        for triangle in triangles:
            a, b, c = (outline[index] for index in triangle)
            if (b[0] - a[0]) * (c[1] - a[1]) < (b[1] - a[1]) * (c[0] - a[0]):
                b, c = c, b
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


def cut_panel(mesh, boundary, openings, project, role, reverse=False, interior=()):
    points, edges = [], []
    for loop in [boundary, *openings]:
        offset = len(points)
        points.extend(Vector(p) for p in loop)
        edges.extend((offset + i, offset + (i + 1) % len(loop)) for i in range(len(loop)))
    points.extend(Vector(point) for point in interior)
    vertices, _, faces, *_ = delaunay_2d_cdt(points, edges, [], 0, 1e-6, False)
    boxes = [(min(x for x, _ in loop), max(x for x, _ in loop),
              min(y for _, y in loop), max(y for _, y in loop), loop) for loop in openings]
    for face in faces:
        triangle = [vertices[index] for index in face]
        x = sum(p.x for p in triangle) / len(triangle)
        y = sum(p.y for p in triangle) / len(triangle)
        if inside_loop(x, y, boundary) and not any(
                a <= x <= b and c <= y <= d and inside_loop(x, y, loop) for a, b, c, d, loop in boxes):
            mesh.face([project(*p) for p in (triangle[::-1] if reverse else triangle)], role)


def recess(mesh, opening, project, depth=0.15):
    if depth == 0:
        return
    for p, q in segments(opening):
        mesh.face([project(*p), project(*q), project(*q, depth), project(*p, depth)], "Reveal")


def fit_profile(profile, width, height):
    sx = width / (2 * max(abs(x) for x, _ in profile))
    sz = height / (2 * max(abs(z) for _, z in profile))
    return [(x * sx, z * sz) for x, z in profile], (sx, 1.0, sz)


def add_opening(mesh, boundary, openings, project, role, rotation, slot, scale, use_cutter,
                depth=WallDepth()):
    placements = [(tuple(project(*center, depth.setback)), rotation, scale) for center, _ in openings]
    if use_cutter:
        mesh.cuts.append(WallCut([tuple(project(*p)) for p in boundary],
                                 [tuple(project(*p, depth.thickness)) for p in boundary], role, slot, placements))
    else:
        cut_panel(mesh, boundary, [loop for _, loop in openings], project, role)
        for _, loop in openings:
            recess(mesh, loop, project, depth.setback)
    for position, angles, factors in placements:
        if factors is not None:
            mesh.anchor_scales[len(mesh.anchors)] = factors
        mesh.anchors.append((position, angles, slot))


def frontage_box(mesh, project, left, right, bottom, top, outer, inner, role):
    outline = [(left, bottom), (right, bottom), (right, top), (left, top)]
    front = [project(*p, outer) for p in outline]
    back = [project(*p, inner) for p in outline]
    mesh.face(front, role)
    mesh.face(back[::-1], role)
    for i in range(4):
        j = (i + 1) % 4
        mesh.face([front[j], front[i], back[i], back[j]], role)


def awning(mesh, project, length, z):
    outline = ((0.16, -0.79, z - 0.20), (length - 0.16, -0.79, z - 0.20),
               (length - 0.16, 0.015, z), (0.16, 0.015, z))
    top = [project(x, y, depth) for x, depth, y in outline]
    bottom = [project(x, y - 0.065, depth) for x, depth, y in outline]
    mesh.face(top, "Metal Awning")
    mesh.face(bottom[::-1], "Metal Awning")
    for i in range(4):
        j = (i + 1) % 4
        mesh.face([bottom[i], bottom[j], top[j], top[i]], "Metal Awning")


def facade(mesh, start, end, base, height, bay_width, window_width, module, detail_slot, profile=None,
           fit=False, use_cutter=False, frontage="NONE", level=0, module_bounds=None,
           era_details="NONE", variation=0, street_style="STANDARD", depth=WallDepth(), covered=False):
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = hypot(dx, dy)
    dx, dy = dx / length, dy / length
    count = min(256, max(1, ceil(length / bay_width - 0.5)))
    if module and not fit:
        reserved = 2 * max(abs(x) for x, _ in profile) if profile else window_width
        count = max(1, min(count, int(length / (reserved + 0.4))))
    step = length / count
    width = window_width if module else min(window_width, step - 0.4)
    sill, head = height * 0.30, height * 0.79

    def point(x, z, inset=0):
        return (start[0] + dx * x - dy * inset, start[1] + dy * x + dx * inset, base + z)

    def panel(a, b, low, high, role="Wall", inset=0):
        mesh.face([point(a, low, inset), point(b, low, inset),
                   point(b, high, inset), point(a, high, inset)], role)

    blockers = mesh.drain_blockers.setdefault((start, end), [])
    angles = (0, 0, atan2(dy, dx))

    def install(slot, x, z, sx=1.0, sz=1.0, inset=0):
        if sx != 1.0 or sz != 1.0:
            mesh.anchor_scales[len(mesh.anchors)] = (sx, 1.0, sz)
        mesh.anchors.append((point(x, z, inset), angles, slot))

    def side_part(slot, a, b, left, right, z, nominal_width, scale_z, min_width=None):
        width = min(nominal_width, max(left - a, b - right) - 0.22)
        if width < (min_width if min_width is not None else nominal_width):
            return None
        x = right + 0.055 + width / 2 if b - right >= left - a else left - 0.055 - width / 2
        install(slot, x, z, width / nominal_width, scale_z)
        blockers.append((x - width / 2, x + width / 2))
        return x, width
    if not profile and (width < 0.35 or width > step - 0.39):
        panel(0, length, 0, height)
        return
    center_height = (sill + head) / 2
    factors = None
    if profile and fit and step > 0.50:
        profile, factors = fit_profile(profile, min(window_width, step - 0.4), head - sill)
    if profile and any(abs(x) > step / 2 - 0.19 or not 0.04 < z + center_height < height - 0.04
                       for x, z in profile):
        panel(0, length, 0, height)
        return

    if detail_slot:
        for index in range(1, count):
            mesh.anchors.append((point(index * step, height * 0.58, -0.02),
                                 (0, 0, atan2(dy, dx)), detail_slot))
            if module_bounds and detail_slot in module_bounds:
                low, high = module_bounds[detail_slot]
                blockers.append((index * step + low, index * step + high))

    if profile:
        openings = []
        for index in range(count):
            center = (index + 0.5) * step
            openings.append(((center, center_height), [(center + x, center_height + z) for x, z in profile]))
            xs = [x for x, _ in profile]
            if module_bounds and module in module_bounds:
                fit_x = factors[0] if factors else 1
                xs.extend(x * fit_x for x in module_bounds[module])
            blockers.append((center + min(xs), center + max(xs)))
        add_opening(mesh, [(0, 0), (length, 0), (length, height), (0, height)], openings, point,
                    "Wall", (0, 0, atan2(dy, dx)), module, factors, use_cutter, depth)
        return

    for index in range(count):
        a, b = index * step, (index + 1) * step
        is_shop = frontage == "SHOP" and level == 0 and not module
        is_entry = frontage != "NONE" and level == 0 and index == count // 2 and not module
        balcony = frontage == "APARTMENT" and level > 0 and not module and step >= 1.3
        opening_width = step - 0.44 if is_shop else min(width, 1.10) if is_entry else width
        opening_sill = 0.06 if is_entry or balcony else 0.17 if is_shop else sill
        opening_head = min(height - 0.22, max(head, 2.1)) if is_entry or is_shop else head
        service = (era_details != "NONE" and frontage == "NONE" and not module
                   and index == variation // 5 % count and (level == 0 or variation % 3 == 0))
        if service:
            opening_width = min(width, 0.85)
            opening_sill = max(sill, max(0.54 * height, head - 0.70))
        left, right = a + (step - opening_width) / 2, b - (step - opening_width) / 2
        if module_bounds and module in module_bounds:
            center = (a + b) / 2
            low, high = module_bounds[module]
            blockers.append((min(left, center + low), max(right, center + high)))
        else:
            blockers.append((left, right))
        xs, zs = (a, left, right, b), (0, opening_sill, opening_head, height)
        for column, (x1, x2) in enumerate(zip(xs, xs[1:])):
            for row, (z1, z2) in enumerate(zip(zs, zs[1:])):
                if (column, row) != (1, 1):
                    panel(x1, x2, z1, z2)
        opening = [(left, opening_sill), (right, opening_sill), (right, opening_head), (left, opening_head)]
        inset = depth.setback
        recess(mesh, opening, point, inset)
        if module:
            mesh.anchors.append((point((a + b) / 2, (sill + head) / 2, inset),
                                 (0, 0, atan2(dy, dx)), module))
            continue
        frame = 0.055
        if era_details != "NONE" and not is_entry and not is_shop:
            sash = FROSTED_SASH if service else TIMBER_SASH if era_details == "SHOWA" else ALUMINUM_SASH
            install(sash, (left + right) / 2, (opening_sill + opening_head) / 2,
                    opening_width, opening_head - opening_sill, inset)
        else:
            panel(left, right, opening_sill, opening_sill + frame, "Frame", inset)
            panel(left, right, opening_head - frame, opening_head, "Frame", inset)
            panel(left, left + frame, opening_sill + frame, opening_head - frame, "Frame", inset)
            panel(right - frame, right, opening_sill + frame, opening_head - frame, "Frame", inset)
            infill = "Entry Door" if is_entry and not is_shop else "Glass"
            panel(left + frame, right - frame, opening_sill + frame, opening_head - frame, infill, inset + 0.025)
        if is_entry:
            frontage_box(mesh, point, left - 0.06, right + 0.06, -0.08, 0.055, -0.38, 0.00, "Foundation")
        if is_shop:
            middle = (left + right) / 2
            panel(middle - 0.025, middle + 0.025, opening_sill + frame, opening_head - frame, "Frame", inset)
        if balcony:
            balcony_left, balcony_right = a + 0.24, b - 0.24
            blockers.append((balcony_left, balcony_right))
            frontage_box(mesh, point, balcony_left, balcony_right, -0.16, 0.025, -0.86, 0.02, "Foundation")
            frontage_box(mesh, point, balcony_left, balcony_right, 0.92, 0.97, -0.87, -0.81, "Frame")
            count_rails = max(2, ceil((balcony_right - balcony_left) / 0.14))
            for upright in range(count_rails + 1):
                x = balcony_left + (balcony_right - balcony_left) * upright / count_rails
                frontage_box(mesh, point, x - 0.012, x + 0.012, 0.025, 0.94, -0.859, -0.829, "Frame")
        if era_details == "NONE":
            continue
        if (street_style == "TATSUNO" and era_details == "SHOWA" and frontage != "NONE"
                and level == 0 and not is_entry and index % 2 == 0):
            install(WOOD_GRILLE, (left + right) / 2, (opening_sill + opening_head) / 2,
                    (opening_width + 0.06) / 1.16, (opening_head - opening_sill + 0.07) / 1.24)
        elif is_shop:
            z_scale = (opening_head - opening_sill) / 1.18
            install(ROLLER_SHUTTER, (left + right) / 2, opening_head - 0.178 * z_scale,
                    (opening_width + 0.06) / 2.02, z_scale)
        elif is_entry:
            side_part(SERVICE_METER, a, b, left, right, 1.30, 0.26, 1)
        elif era_details == "SHOWA" and frontage == "HOUSE" and not balcony:
            pocket = side_part(SHUTTER_POCKET, a, b, left, right, (opening_sill + opening_head) / 2,
                               0.69, (opening_head - opening_sill) / 1.32, 0.36)
            if pocket:
                x, span = pocket
                for z in (opening_sill, opening_head):
                    frontage_box(mesh, point, min(left - 0.03, x - span / 2),
                                 max(right + 0.03, x + span / 2), z - 0.017, z + 0.017,
                                 -0.084, 0.005, "Shutter Guide")
        elif not balcony and level == 0 and (index + variation) % 2 == 0:
            install(WINDOW_GRILLE, (left + right) / 2, (opening_sill + opening_head) / 2,
                    (opening_width + 0.06) / 1.16, (opening_head - opening_sill + 0.07) / 1.24)
        if era_details == "HEISEI" and not is_entry and not is_shop and step >= 1.75:
            if balcony and (index + variation) % 2 == 0:
                x = a + 0.68
                install(OUTDOOR_UNIT, x, 0.028)
                blockers.append((x - 0.39, x + 0.39))
            elif level == 0 and index == variation // 11 % count and opening_sill >= 0.71:
                x = (left + right) / 2
                if service and opening_sill >= 1.1:
                    install(WALL_AC, x, opening_sill - 0.72)
                else:
                    install(OUTDOOR_UNIT, x, 0.092)
                blockers.append((x - 0.39, x + 0.39))
    if not covered and level == 0 and not module and frontage in ("HOUSE", "SHOP") and street_style == "MASUDA":
        z = min(height - 0.035, max(head, 2.1) + 0.27)
        blockers.append((0.16, length - 0.16))
        awning(mesh, point, length, z)
    elif not covered and frontage == "SHOP" and level == 0 and not module:
        z = min(height - 0.12, max(head, 2.1) + 0.08)
        blockers.append((0.22, length - 0.22))
        frontage_box(mesh, point, 0.22, length - 0.22, z, z + 0.10, -0.83, 0.01, "Canopy")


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
        # CDT uses float coordinates, so restore exact shared corners after triangulation.
        exact = {tuple(Vector(key)): value for key, value in exact.items()}
        cut_panel(mesh, boundary, [opening], lambda x, z: exact.get((x, z), position(x, z, inset)),
                  role, reverse=inset > 0)
    recess(mesh, opening, position, thickness)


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


def polygon_grid(outline, spacing, margin, seed):
    xs, ys = zip(*outline)
    edges = list(segments(outline))
    for x, y in placement_grid((min(xs), max(xs), min(ys), max(ys)), spacing, 0.22, seed):
        inside = False
        clearance = float("inf")
        for (ax, ay), (bx, by) in edges:
            dx, dy = bx - ax, by - ay
            if (ay > y) != (by > y) and x < ax + (y - ay) * dx / dy:
                inside = not inside
            t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
            clearance = min(clearance, hypot(x - ax - dx * t, y - ay - dy * t))
        if inside and clearance >= margin:
            yield x, y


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


def partitions(mesh, layout, base, height):
    for y, left, right in layout:
        middle = (left + right) / 2
        head = min(2.1, height - 0.15)
        # A short setback keeps the solid partition from straddling the outer facade.
        a, b, c, d = left + 0.10, middle - 0.45, middle + 0.45, right - 0.10
        top = height - 0.12
        profile = [(a, 0), (b, 0), (b, head), (c, head), (c, 0), (d, 0), (d, top), (a, top)]
        front = [(x, y - 0.05, base + z) for x, z in profile]
        back = [(x, y + 0.05, base + z) for x, z in profile]
        mesh.face(front, "Partition")
        mesh.face(back[::-1], "Partition")
        for i in range(len(profile)):
            j = (i + 1) % len(profile)
            mesh.face([front[j], front[i], back[i], back[j]], "Partition")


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


def roof_framing(mesh, points, deck_drop):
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
        for start, end in strip_spans(plane, x, 0.035):
            if end - start < 0.18:
                continue
            pos = underside + x * tangent + ((start + end) / 2) * upslope
            mesh.anchor_scales[len(mesh.anchors)] = (1.0, end - start - 0.10, 1.0)
            mesh.anchors.append((tuple(pos), rotation, RAFTER_SLOT))
    if mesh.purlin_spacing:
        purlins(mesh, plane, underside, upslope, tangent, upward)


def purlins(mesh, plane, underside, upslope, tangent, upward):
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
        for left, right in strip_spans(rotated, y, 0.0525 / upward.z):
            if right - left < 0.24:
                continue
            point = origin + y * upslope + ((left + right) / 2) * tangent
            mesh.anchor_scales[len(mesh.anchors)] = (1.0, right - left - 0.16, 1.0)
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


def ceramic_courses(mesh, plane, origin, tangent, upslope, rotation, upper, eaves, clear):
    if upper / WORK_COURSE > MAX_ANCHORS:
        raise ValueError("Split this roof before placing ceramic tiles")
    for row in range(int(upper / WORK_COURSE)):
        y = (row + 0.5) * WORK_COURSE
        for left, right in strip_spans(plane, y, WORK_COURSE * 0.48):
            span = right - left
            if span < WORK_WIDTH * 0.45:
                continue
            count = max(1, round(span / WORK_WIDTH))
            if len(mesh.anchors) + count > MAX_ANCHORS:
                raise ValueError("Split this roof before placing ceramic tiles")
            step = span / count
            for column in range(count):
                x = left + (column + 0.5) * step
                if not clear(x, y, 0.11 + step * 0.45):
                    continue
                pos = origin + x * tangent + y * upslope
                mesh.anchor_scales[len(mesh.anchors)] = (step / WORK_WIDTH, 1.0, 1.0)
                mesh.anchors.append((tuple(pos), rotation, EAVES if eaves and row == 0 else TILE_SLOT))


def seam_metal(mesh, plane, origin, tangent, upslope, normal, bounds):
    x_min, x_max, _, _ = bounds
    rotated = [(y, x) for x, y in plane]
    count = max(1, round((x_max - x_min) / 0.41))
    for index in range(1, count):
        x = x_min + index * (x_max - x_min) / count
        for y0, y1 in strip_spans(rotated, x, 0.018):
            if y1 - y0 < 0.1:
                continue
            profile = [(-0.018, 0.0), (0.018, 0.0), (0.008, 0.023), (-0.008, 0.023)]
            bottom, top = [[tuple(origin + (x + u) * tangent + y * upslope + z * normal)
                            for u, z in profile] for y in (y0 + 0.02, y1 - 0.02)]
            mesh.face(bottom, "Roof Seam")
            mesh.face(top[::-1], "Roof Seam")
            for i in range(4):
                j = (i + 1) % 4
                mesh.face([bottom[j], bottom[i], top[i], top[j]], "Roof Seam")


def roof_modules(mesh, points, slots, tile_spacing, row_spacing, detail_spacing, seed, roof_cover,
                 tangent=None, eaves=True, valleys=(), deck_drop=0):
    if mesh.rafter_spacing:
        roof_framing(mesh, points, deck_drop)
    if TILE_SLOT not in slots and ROOF_DETAIL_SLOT not in slots and roof_cover == 'DEFAULT':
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
        ceramic_courses(mesh, plane, origin, tangent, upslope, rotation, bounds[3], eaves, clear)
    elif TILE_SLOT in slots:
        rotation = tuple(Matrix((tangent, upslope, upward)).transposed().to_euler())
        for x, y in placement_grid(bounds, tile_spacing, 0, seed, row_spacing):
            if clear(x, y, 0.11 + max(tile_spacing, row_spacing) * 0.45) and all(
                   inside_loop(x + dx, y + dy, plane)
                   for dx in (-tile_spacing * 0.40, tile_spacing * 0.40)
                   for dy in (-row_spacing * 0.40, row_spacing * 0.40)):
                mesh.anchors.append((tuple(origin + x * tangent + y * upslope), rotation, TILE_SLOT))
    elif roof_cover == 'METAL':
        seam_metal(mesh, plane, origin, tangent, upslope, upward, bounds)
    if ROOF_DETAIL_SLOT in slots:
        yaw = atan2(tangent.y, tangent.x)
        for x, y in polygon_grid(plane, detail_spacing, 0.35, seed):
            if clear(x, y, 0.42):
                mesh.anchors.append((tuple(origin + x * tangent + y * upslope),
                                     (0, 0, yaw), ROOF_DETAIL_SLOT))


def ridge_caps(mesh, edges):
    for start, end in edges:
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


def flat_roof_outlet(mesh, outline, roof_z, parapet, foundation, sides, overrides, receivers):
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
        downpipe(mesh, mouth, wall, axis, outward, bottom, collector_radius=0.080)
        if receiver is not None:
            mesh.drain_report[side]["discharge"] = "LOWER_ROOF"
        return (a, b, offset) if inner else None
    if first_failure is not None:
        mesh.drain_report[first_failure] = {"status": "BLOCKED"}
    return None


def roof(mesh, outline, top, style, pitch, eave, parapet, slots, tile_spacing,
         tile_row_spacing, detail_spacing, seed, rain_gutters, foundation, roof_cover,
         wall_sides, drain_overrides, flat_roof_drains, gable_end_first, receivers):
    if style == "FLAT":
        mesh.slab(outline, top, top + 0.16, "Roof")
        scupper = (flat_roof_outlet(mesh, outline, top + 0.16, parapet, foundation,
                                   wall_sides, drain_overrides, receivers) if flat_roof_drains else None)
        if parapet:
            edge_band(mesh, outline, top + 0.16, top + 0.16 + parapet, -0.15, "Trim", scupper)
        if ROOF_DETAIL_SLOT in slots:
            for x, y in polygon_grid(outline, detail_spacing, 0.5, seed):
                mesh.anchors.append(((x, y, top + 0.16), (0, 0, 0), ROOF_DETAIL_SLOT))
        return

    if not rectangle_sides(outline):
        from .polygon_roofs import render_polygon_roof

        settings = {"tile_spacing": tile_spacing, "tile_row_spacing": tile_row_spacing,
                    "detail_spacing": detail_spacing, "seed": seed, "roof_cover": roof_cover,
                    "rain_gutters": rain_gutters}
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
        mesh.face([point(0, 0, 0), point(0, depth / 2, rise), point(0, depth, 0)], "Wall")
        mesh.face([point(width, 0, 0), point(width, depth, 0), point(width, depth / 2, rise)], "Wall")
    elif style == "SHED":
        rise = depth * slope
        mesh.face([point(0, 0, 0), point(0, depth, rise), point(0, depth, 0)], "Wall")
        mesh.face([point(width, 0, 0), point(width, depth, 0), point(width, depth, rise)], "Wall")
        mesh.face([point(width, depth, 0), point(0, depth, 0),
                   point(0, depth, rise), point(width, depth, rise)], "Wall")

    roof_faces, draining = roof_layout(width, depth, style, slope, eave)
    thickness = 0.12
    rims = {}
    hips = []
    for index, face in enumerate(roof_faces):
        face = list(dict.fromkeys(face))
        lower = [point(*p) for p in face]
        upper = [point(x, y, z + thickness) for x, y, z in face]
        mesh.face(upper, "Roof")
        mesh.face(lower[::-1], "Roof")
        for i in range(len(face)):
            j = (i + 1) % len(face)
            key = frozenset((face[i], face[j]))
            if key in rims:
                del rims[key]
                hips.append((Vector(upper[i]), Vector(upper[j])))
            else:
                rims[key] = [lower[i], lower[j], upper[j], upper[i]]
        roof_modules(mesh, [Vector(p) for p in upper], slots, tile_spacing, tile_row_spacing,
                     detail_spacing, seed + index, roof_cover, deck_drop=thickness)
    for rim in rims.values():
        mesh.face(rim, "Trim")
    if mesh.roof_bearings:
        for start, end in hips:
            roof_bearing(mesh, start, end, cos(pitch), thickness, RIDGE_BEAM_SLOT)
        for index, (start, end) in enumerate(segments(outline)):
            if style == 'HIP' or index in (0, 2):
                rise = depth * slope if style == 'SHED' and index == 2 else 0
                z = top + thickness + rise
                roof_bearing(mesh, (*start, z), (*end, z), cos(pitch), thickness, WALL_PLATE_SLOT)
    if roof_cover in CERAMIC_COVERS:
        ridge_caps(mesh, hips)
    if rain_gutters:
        edges = []
        for (x1, y1, z1), (x2, y2, z2), index in draining:
            wall_start, wall_end = outline[index], outline[(index + 1) % 4]
            side, first = wall_sides[frozenset((wall_start, wall_end))]
            edges.append(EaveRun(point(x1, y1, z1 + thickness), point(x2, y2, z2 + thickness),
                                 side, (*wall_start, top), (*wall_end, top), wall_start == first, -foundation,
                                 fascia_depth=thickness))
        gutters(mesh, edges, drain_overrides, receivers)


def lower_roof(mesh, a, b, side, forward, height, projection, pitch, slots, tile_spacing,
               tile_row_spacing, detail_spacing, seed, roof_cover, rain_gutters, foundation, overrides):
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
    thickness = 0.095
    bottom = [p - Vector((0, 0, thickness)) for p in upper]
    mesh.face(upper, "Lower Roof")
    mesh.face(bottom[::-1], "Lower Roof")
    for index in range(4):
        next_index = (index + 1) % 4
        mesh.face([bottom[index], bottom[next_index], upper[next_index], upper[index]], "Trim")
    roof_modules(mesh, upper, slots, tile_spacing, tile_row_spacing, detail_spacing, seed, roof_cover,
                 deck_drop=thickness)
    post_top = front_z - 0.065
    if mesh.roof_bearings:
        normal_z = normal(upper).z
        effective_slope = (back_z - front_z) / (projection + 0.012)
        outer_z = front_z + effective_slope * 0.095
        for distance, z in ((0, front_z + effective_slope * projection), (projection - 0.095, outer_z)):
            roof_bearing(mesh, edge(0, distance, z), edge(width, distance, z), normal_z, thickness, WALL_PLATE_SLOT)
        # The outer plate bears on the two posts, whose centers are 95 mm in from the drip edge.
        post_top = outer_z - thickness - RAFTER_DEPTH / normal_z - WALL_PLATE_DEPTH
    for x in (0.17, width - 0.17):
        post = [edge(x + dx, projection + dy, 0).to_2d()
                for dx, dy in ((-0.055, -0.15), (-0.055, -0.04), (0.055, -0.04), (0.055, -0.15))]
        mesh.slab([tuple(p) for p in post], -foundation, post_top, "Support")
    if rain_gutters:
        gutters(mesh, [EaveRun(tuple(upper[0]), tuple(upper[1]), f"A{side}",
                              tuple(edge(0, projection - 0.12, front_z)),
                              tuple(edge(width, projection - 0.12, front_z)),
                              forward=forward, ground=-foundation, fascia_depth=thickness)], overrides)
    return back_z - 0.19 * slope


def generate(outline, floors, height, bay_width, window_width, style, pitch, eave,
             foundation, floor_slabs, parapet=0, trim=0, corner_posts=0, modules=None,
             slots=(), tile_spacing=0.34, tile_row_spacing=0.30, detail_spacing=3.0, seed=0,
             partition_spacing=0, profiles=None, fit_windows=False, cutter_slots=(), rain_gutters=False,
             frontage="NONE", roof_cover="DEFAULT", drain_overrides=None, module_bounds=None,
             flat_roof_drains=False, era_details="NONE", street_style="STANDARD", gable_end_first=False,
             depth=WallDepth(), lower_roof_depth=0, lower_roof_pitch=0.22, lower_roof_side=1,
             rafter_spacing=0, purlin_spacing=1.8, gutter_fall=3, gutter_span=12, roof_bearings=True,
             drain_supports=True):
    modules = modules or {}
    profiles = profiles or {}
    front_edge = frozenset(outline[:2])
    wall_sides = {frozenset((a, b)): (str(index), a) for index, (a, b) in enumerate(segments(outline), 1)}
    outline = footprint(outline)
    annex = None
    annex_height = height if floors > 1 else height - 0.34
    if lower_roof_depth > 0:
        if lower_roof_depth < 0.4:
            raise ValueError("The lower roof projection must be at least 40 cm")
        annex = next(((a, b, key, a == first) for a, b in segments(outline)
                      for key, first in (wall_sides[frozenset((a, b))],) if key == str(lower_roof_side)), None)
        if annex is None:
            raise ValueError("The lower roof side does not exist on this footprint")
        a, b, _, _ = annex
        if hypot(b[0] - a[0], b[1] - a[1]) < 0.8:
            raise ValueError("The lower roof needs a side at least 80 cm long")
        if annex_height - lower_roof_depth * tan(lower_roof_pitch) < 1.45:
            raise ValueError("Reduce lower roof pitch or projection to leave clearance underneath")
    if floors * len(outline) * max(1, ceil(max(
            hypot(b[0] - a[0], b[1] - a[1]) for a, b in segments(outline)
    ) / bay_width)) > 30_000:
        raise ValueError("Reduce the floor count or increase the bay spacing")

    mesh = BuildingMesh(slots=slots, gutter_fall=gutter_fall, gutter_span=gutter_span, rafter_spacing=rafter_spacing,
                        purlin_spacing=purlin_spacing, roof_bearings=roof_bearings, drain_supports=drain_supports)
    layout = list(partition_layout(outline, partition_spacing)) if floor_slabs and partition_spacing else []
    if len(layout) * floors > MAX_ANCHORS:
        raise ValueError("Increase the interior partition spacing or reduce the floor count")
    top = floors * height
    if foundation > 0:
        mesh.slab(outline, -foundation, 0, "Foundation")
    floor_outline = offset_polygon(outline, -0.025) if floor_slabs and floors > 1 else None
    for level in range(floors):
        z = level * height
        if floor_slabs and (level or not foundation):
            mesh.slab(floor_outline or outline, z - 0.12, z, "Floor",
                      sides=level == 0 or floor_outline is not None)
        if layout:
            partitions(mesh, layout, z, height)
        if level and trim:
            edge_band(mesh, outline, z - trim / 2, z + trim / 2, trim / 2, "Trim")
        if INTERIOR_SLOT in slots and floor_slabs:
            for x, y in polygon_grid(outline, detail_spacing, 0.45, seed + level):
                if all(not (left <= x <= right and abs(y - row) < 0.45) for row, left, right in layout):
                    mesh.anchors.append(((x, y, z), (0, 0, 0), INTERIOR_SLOT))
        for side, (start, end) in enumerate(segments(outline)):
            role = modules.get(frozenset((start, end)), 0)
            facade(mesh, start, end, z, height, bay_width, window_width, role,
                   FACADE_DETAIL_SLOT if FACADE_DETAIL_SLOT in slots else 0, profiles.get(role),
                   fit_windows, role in cutter_slots,
                   frontage if frozenset((start, end)) == front_edge else "NONE", level, module_bounds,
                   era_details, seed + side + level, street_style, depth,
                   covered=annex is not None and (start, end) == annex[:2])
            if HORIZONTAL_SLOT in slots:
                dx, dy = end[0] - start[0], end[1] - start[1]
                count = max(1, ceil(hypot(dx, dy) / bay_width - 0.5))
                for index in range(count):
                    t = (index + 0.5) / count
                    mesh.anchors.append(((start[0] + t * dx, start[1] + t * dy, z + height),
                                         (0, 0, atan2(dy, dx)), HORIZONTAL_SLOT))
            if VERTICAL_SLOT in slots:
                angle = atan2(end[1] - start[1], end[0] - start[0])
                mesh.anchors.append(((*start, z + height / 2), (0, 0, angle), VERTICAL_SLOT))
        if len(mesh.anchors) > MAX_ANCHORS:
            raise ValueError("Increase the module spacing or reduce the floor count")
    if corner_posts:
        radius = corner_posts / 2
        for x, y in outline:
            mesh.slab([(x - radius, y - radius), (x + radius, y - radius),
                       (x + radius, y + radius), (x - radius, y + radius)],
                      0, top, "Support")
        for a, b in segments(outline):
            length = hypot(b[0] - a[0], b[1] - a[1])
            mesh.drain_blockers[(a, b)].extend(((0, radius), (length - radius, length)))
    overrides = drain_overrides or {}
    cover = "DEFAULT" if TILE_SLOT in slots else roof_cover
    receivers = {}
    if annex is not None:
        a, b, side, forward = annex
        receiver = lower_roof(mesh, a, b, side, forward, annex_height, lower_roof_depth, lower_roof_pitch,
                              slots, tile_spacing, tile_row_spacing, detail_spacing, seed, cover,
                              rain_gutters, foundation, overrides)
        receivers[side] = receiver
    roof(mesh, outline, top, style, pitch, eave, parapet, slots, tile_spacing,
         tile_row_spacing, detail_spacing, seed, rain_gutters, foundation,
         cover, wall_sides, overrides, flat_roof_drains, gable_end_first, receivers)
    if len(mesh.anchors) > MAX_ANCHORS:
        raise ValueError("Increase the module spacing or split the building")
    return mesh
