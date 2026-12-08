"""Japanese Building Standards Act slant-line setback envelope cuts (Road & North slant)."""

from math import cos, hypot, sin, tan

from mathutils import Vector
from mathutils.geometry import tessellate_polygon

from .mesh_core import segments


SLANT_MODES = (
    ('AUTO', "Auto by Method", "Sloped cut (母屋下がり) for timber/light steel; stepped roof balcony for heavy steel/RC"),
    ('SLOPED_ROOF', "Sloped Roof Cut (母屋下がり)", "Clip upper walls and roof plane directly to the slant envelope"),
    ('STEPPED_SETBACK', "Stepped Roof Balcony (セットバック)", "Step back upper floors to form waterproofed roof balconies"),
)
ROAD_SLANT_SLOPES = (
    ('1.25', "1.25 (Residential)", "1 : 1.25 residential road slant ratio"),
    ('1.50', "1.50 (Commercial)", "1 : 1.50 commercial road slant ratio"),
)
NORTH_BASE_HEIGHTS = (
    ('5.0', "5 m (Low-Rise Zone)", "Category I/II Low-Rise Exclusive Residential Zone (5 m + 1.25d)"),
    ('10.0', "10 m (Mid/High Zone)", "Category I/II Mid/High-Rise Residential Zone (10 m + 1.25d)"),
)


class SlantEnvelope:
    """Linear half-space height envelope z(x, y) = min_k (grad_k · p + c_k)."""

    def __init__(self, outline, front_edge, settings):
        self.planes = []  # (grad_2d, intercept_c, label)
        pts = [Vector(p) for p in outline]
        if settings.get("road_slant_enabled", True):
            fa, fb = Vector(front_edge[0]), Vector(front_edge[1])
            along = (fb - fa).normalized()
            n_road = Vector((-along.y, along.x))
            slope = float(settings.get("road_slant_slope", "1.25"))
            rw = max(1.0, float(settings.get("road_width", 4.0)))
            sb = max(0.0, float(settings.get("road_setback", 0.5)))
            c_road = slope * (rw + 2.0 * sb - n_road.dot(fa))
            self.planes.append((n_road * slope, c_road, "ROAD"))
        if settings.get("north_slant_enabled", True):
            angle = float(settings.get("north_angle", 0.0))
            north_dir = Vector((sin(angle), cos(angle)))
            max_n = max(p.dot(north_dir) for p in pts)
            base_h = float(settings.get("north_base_height", "5.0"))
            slope = float(settings.get("north_slant_slope", 1.25))
            offset = max(0.0, float(settings.get("north_boundary_offset", 0.5)))
            c_north = base_h + slope * (offset + max_n)
            self.planes.append((-north_dir * slope, c_north, "NORTH"))

    @staticmethod
    def resolved_mode(construction_method, slant_mode):
        if slant_mode != 'AUTO':
            return slant_mode
        if construction_method in ('HEAVY_STEEL_ALC', 'RC'):
            return 'STEPPED_SETBACK'
        return 'SLOPED_ROOF'

    def max_height_at(self, x, y):
        if not self.planes:
            return 1e9
        pv = Vector((x, y))
        return min(g.dot(pv) + c for g, c, _ in self.planes)

    def clip_footprint_at_z(self, outline, target_z, min_area=2.5, min_span=1.4):
        from .polygon_roofs import clip, coordinate

        poly = [Vector(p) for p in outline]
        for grad, c, _ in self.planes:
            poly = clip(poly, lambda p, g=grad, k=c - target_z: g.dot(p) + k)
            if len(poly) < 3:
                return []
        result = [coordinate(p) for p in poly]
        # Remove consecutive near-duplicates
        dedup = []
        for pt in result:
            if not dedup or (Vector(pt) - Vector(dedup[-1])).length > 1e-4:
                dedup.append(pt)
        if len(dedup) >= 2 and (Vector(dedup[0]) - Vector(dedup[-1])).length <= 1e-4:
            dedup.pop()
        if len(dedup) < 3:
            return []
        area = 0.5 * abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in segments(dedup)))
        xs, ys = zip(*dedup)
        if area < min_area or min(max(xs) - min(xs), max(ys) - min(ys)) < min_span:
            return []
        return dedup

    def clip_wall_polygon(self, start, end, z_low, z_high):
        """Clip wall local rectangle [0..L] x [0..(z_high - z_low)] by active slant planes."""
        from .polygon_roofs import clip

        dx, dy = end[0] - start[0], end[1] - start[1]
        length = hypot(dx, dy)
        if length < 1e-4:
            return []
        tangent = Vector((dx / length, dy / length))
        start_v = Vector(start)
        h = z_high - z_low
        poly = [Vector((0.0, 0.0)), Vector((length, 0.0)), Vector((length, h)), Vector((0.0, h))]
        for grad, c, _ in self.planes:
            gx = grad.dot(tangent)
            g0 = grad.dot(start_v) + c - z_low
            poly = clip(poly, lambda p, a=gx, b=g0: a * p.x + b - p.y)
            if len(poly) < 3:
                return []
        # Deduplicate tiny segments
        out = []
        for pt in poly:
            cand = (round(pt.x, 6), round(pt.y, 6))
            if not out or hypot(cand[0] - out[-1][0], cand[1] - out[-1][1]) > 1e-4:
                out.append(cand)
        if len(out) >= 2 and hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= 1e-4:
            out.pop()
        if len(out) < 3:
            return []
        area = 0.5 * abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in segments(out)))
        return out if area > 0.05 else []


def _rect_or_poly_roof_planes(outline, top, style, pitch, gable_end_first, front_edge, slant):
    """Return list of (grad_2d, intercept_c) planes representing user roof cap inside envelope."""
    from .geometry import FLAT_ROOF_THICKNESS

    slope = tan(pitch)
    pts = [Vector(p) for p in outline]
    if style == 'FLAT':
        return [(Vector((0.0, 0.0)), top + FLAT_ROOF_THICKNESS)]
    if style == 'SHED':
        fa, fb = Vector(front_edge[0]), Vector(front_edge[1])
        along = (fb - fa).normalized()
        across = Vector((-along.y, along.x))
        k_min = min(across.dot(p) for p in pts)
        return [(across * slope, top - k_min * slope)]
    if style == 'GABLE':
        fa, fb = Vector(front_edge[0]), Vector(front_edge[1])
        along = (fb - fa).normalized()
        across = along if gable_end_first else Vector((-along.y, along.x))
        k_min = min(across.dot(p) for p in pts)
        k_max = max(across.dot(p) for p in pts)
        return [(across * slope, top - k_min * slope), (-across * slope, top + k_max * slope)]
    # HIP: plane per edge
    planes = []
    for a, b in segments(pts):
        axis = (b - a).normalized()
        inward = Vector((-axis.y, axis.x))
        k = inward.dot(a)
        planes.append((inward * slope, top - k * slope))
    return planes


def build_sloped_roof_envelope(mesh, outline, top, style, pitch, eave, slant, front_edge, gable_end_first,
                               rain_gutters=False):
    """Build watertight sloped roof facets clipped smoothly by active slant planes."""
    from .geometry import FLAT_ROOF_THICKNESS, ROOF_THICKNESS, offset_polygon
    from .polygon_roofs import clip, merge_cells, split_t_junctions, turn, welded_paths

    effective_eave = min(eave, 0.25) if eave > 0 else 0.0
    perimeter = offset_polygon(outline, effective_eave) if effective_eave > 0 else outline
    if not perimeter:
        perimeter = outline
    outside = [Vector(p) for p in perimeter]
    triangles = tessellate_polygon([[Vector((*p, 0)) for p in outside]])
    base_cells = []
    for tri in triangles:
        a, b, c = (outside[i] for i in tri)
        base_cells.append([a, b, c] if turn(b - a, c - a) > 0 else [a, c, b])
    if not base_cells:
        return

    user_planes = _rect_or_poly_roof_planes(outline, top, style, pitch, gable_end_first, front_edge, slant)
    slant_planes = [(g, c) for g, c, _ in slant.planes]
    all_planes = user_planes + slant_planes
    # Deduplicate near-identical planes
    unique_planes = []
    for g, c in all_planes:
        if not any((g - ug).length < 1e-5 and abs(c - uc) < 1e-5 for ug, uc in unique_planes):
            unique_planes.append((g, c))

    facets = []
    for idx, (g_i, c_i) in enumerate(unique_planes):
        cur = [list(cell) for cell in base_cells]
        for jdx, (g_j, c_j) in enumerate(unique_planes):
            if idx == jdx:
                continue
            dg = g_j - g_i
            dc = c_j - c_i
            next_cur = []
            for cell in cur:
                clipped = clip(cell, lambda p, d=dg, dk=dc: d.dot(p) + dk)
                if len(clipped) >= 3:
                    next_cur.append(clipped)
            cur = next_cur
            if not cur:
                break
        if cur:
            facets.extend(merge_cells(cur))

    if not facets:
        return
    facets = list(welded_paths(split_t_junctions(facets)))

    def roof_z(p):
        pv = Vector(p)
        return min(g.dot(pv) + c for g, c in unique_planes)

    # Cap gable/shed wall triangles above `top` wherever raw roof rises under slant envelope.
    if style != 'FLAT':
        for a, b in segments(outline):
            start_v = Vector(a)
            run = Vector(b) - start_v
            length = run.length
            if length < 1e-4:
                continue
            tangent = run / length
            poly = [Vector((0.0, top)), Vector((length, top)),
                    Vector((length, top + 100.0)), Vector((0.0, top + 100.0))]
            for g, c in unique_planes:
                gx = g.dot(tangent)
                g0 = g.dot(start_v) + c
                poly = clip(poly, lambda p, gx_=gx, g0_=g0: gx_ * p.x + g0_ - p.y)
                if len(poly) < 3:
                    break
            if len(poly) < 3:
                continue
            dedup_2d = []
            for pt in poly:
                if not dedup_2d or (pt - dedup_2d[-1]).length > 1e-4:
                    dedup_2d.append(pt)
            if len(dedup_2d) >= 2 and (dedup_2d[0] - dedup_2d[-1]).length <= 1e-4:
                dedup_2d.pop()
            if len(dedup_2d) >= 3:
                area = 0.5 * abs(sum(p0.x * p1.y - p1.x * p0.y for p0, p1 in segments(dedup_2d)))
                if area > 1e-3:
                    pts_3d = [(*(start_v + tangent * pt.x), pt.y) for pt in dedup_2d]
                    mesh.face(pts_3d, "Wall")

    # Emit closed solid roof shell (top, underside, perimeter Trim rim).
    thick = FLAT_ROOF_THICKNESS if style == 'FLAT' else ROOF_THICKNESS
    rims = {}
    node_ids = {}
    for path in facets:
        if len(path) < 3:
            continue
        lower = [(*p, roof_z(p)) for p in path]
        upper = [(x, y, z + thick) for x, y, z in lower]
        ids = [node_ids.setdefault(p, len(node_ids)) for p in path]
        mesh.face(upper, "Roof")
        mesh.face(lower[::-1], "Roof")
        for k, pair in enumerate(segments(ids)):
            m = (k + 1) % len(ids)
            key = frozenset(pair)
            if key in rims:
                del rims[key]
            else:
                rims[key] = [lower[k], lower[m], upper[m], upper[k]]
    for strip in rims.values():
        mesh.face(strip, "Trim")
        if rain_gutters:
            a, b = Vector(strip[0]), Vector(strip[1])
            if (b - a).to_2d().length > 0.6 and abs(a.z - b.z) < 0.05:
                # Emit subtle eave gutter trough along lowered horizontal eave cut
                dir_e = (b - a).normalized()
                out_e = Vector((dir_e.y, -dir_e.x, 0.0)).normalized()
                g_pts = [
                    a + out_e * 0.02 + Vector((0, 0, -0.04)),
                    b + out_e * 0.02 + Vector((0, 0, -0.04)),
                    b + out_e * 0.11 + Vector((0, 0, 0.02)),
                    a + out_e * 0.11 + Vector((0, 0, 0.02)),
                ]
                mesh.face(g_pts, "Gutter")


def _subtract_convex_polygon(outer_loop, inner_loop):
    """Return disjoint convex polygon pieces covering outer_loop \\ inner_loop (when inner is inside/subset)."""
    from .polygon_roofs import clip

    rem = [Vector(p) for p in outer_loop]
    pieces = []
    for ia, ib in segments([Vector(p) for p in inner_loop]):
        axis = (ib - ia).normalized()
        outward = Vector((axis.y, -axis.x))
        # Outside half-plane of inner edge (ia -> ib): outward · (p - ia) >= 0
        out_piece = clip(rem, lambda p, n=outward, o=ia: n.dot(p - o))
        if len(out_piece) >= 3:
            area = 0.5 * abs(sum(a.x * b.y - b.x * a.y for a, b in segments(out_piece)))
            if area > 0.02:
                pieces.append([tuple(p) for p in out_piece])
        rem = clip(rem, lambda p, n=outward, o=ia: -n.dot(p - o))
        if len(rem) < 3:
            break
    return pieces


def _point_on_segments(pt, loop, tol=1e-3):
    pv = Vector(pt)
    for a, b in segments(loop):
        av, bv = Vector(a), Vector(b)
        ab = bv - av
        l2 = ab.length_squared
        if l2 < 1e-12:
            continue
        t = (pv - av).dot(ab) / l2
        if -tol <= t <= 1.0 + tol:
            proj = av + ab * max(0.0, min(1.0, t))
            if (pv - proj).length <= tol:
                return True
    return False


def emit_roof_balcony_terrace(mesh, prev_outline, upper_outline, terrace_z):
    """Build waterproofed roof balcony deck, parapet, metal coping, rail and overflow pipe on setback terrace."""
    from .geometry import inside_loop

    pieces = _subtract_convex_polygon(prev_outline, upper_outline)
    if not pieces:
        return
    for piece in pieces:
        area2 = sum(a[0] * b[1] - b[0] * a[1] for a, b in segments(piece))
        if area2 < 0:
            piece = piece[::-1]
        mesh.slab(piece, terrace_z - 0.10, terrace_z + 0.02, "Balcony Waterproofing")
    # Build parapet + coping + rail along exposed outer edges directly from subtracted terrace pieces.
    parapet_h = 1.02
    parapet_thick = 0.14
    exposed = []
    for piece in pieces:
        for a, b in segments(piece):
            run = Vector(b) - Vector(a)
            if run.length < 0.15:
                continue
            mid = (Vector(a) + Vector(b)) * 0.5
            if _point_on_segments(mid, prev_outline) and not _point_on_segments(mid, upper_outline):
                exposed.append((Vector(a), Vector(b), run))
    for a, b, run in exposed:
        axis = run.normalized()
        inward = Vector((-axis.y, axis.x))
        # Clamp end at upper_outline if edge only partially projects
        pts_quad = [
            tuple(a), tuple(b),
            tuple(b + inward * parapet_thick), tuple(a + inward * parapet_thick),
        ]
        # Only build parapet segment where strip doesn't penetrate upper footprint
        mid_in = (Vector(pts_quad[2]) + Vector(pts_quad[3])) * 0.5
        if not inside_loop(mid_in.x, mid_in.y, upper_outline):
            mesh.slab(pts_quad, terrace_z, terrace_z + parapet_h, "Balcony Parapet")
            coping = [
                tuple(a - inward * 0.02), tuple(b - inward * 0.02),
                tuple(b + inward * (parapet_thick + 0.02)), tuple(a + inward * (parapet_thick + 0.02)),
            ]
            mesh.slab(coping, terrace_z + parapet_h, terrace_z + parapet_h + 0.04, "Parapet Coping")
            rail = [
                tuple(a + inward * (parapet_thick * 0.5 - 0.015)),
                tuple(b + inward * (parapet_thick * 0.5 - 0.015)),
                tuple(b + inward * (parapet_thick * 0.5 + 0.015)),
                tuple(a + inward * (parapet_thick * 0.5 + 0.015)),
            ]
            mesh.slab(rail, terrace_z + parapet_h + 0.04, terrace_z + parapet_h + 0.14, "Balcony Rail")
    if exposed:
        longest = max(exposed, key=lambda item: item[2].length)
        a, b, run = longest
        mid = (a + b) * 0.5
        axis = run.normalized()
        outward = Vector((axis.y, -axis.x))
        # Small exterior scupper overflow spout
        spout = [
            tuple(mid - axis * 0.03 + outward * 0.14),
            tuple(mid + axis * 0.03 + outward * 0.14),
            tuple(mid + axis * 0.03),
            tuple(mid - axis * 0.03),
        ]
        mesh.slab(spout, terrace_z + 0.04, terrace_z + 0.10, "Balcony Drain")
