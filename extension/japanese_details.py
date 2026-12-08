"""Japanese architectural detail kits: solar panels, storefront signage, apartment stairs, traditional trim, site kit & Irimoya roof."""

from math import cos, hypot, sin, tan

from mathutils import Vector

from .geometry import FLAT_ROOF_THICKNESS, ROOF_THICKNESS, inside_loop, offset_polygon, ridge_caps, segments


def _oriented_prism(mesh, origin, axis_u, axis_v, axis_w, su, sv, sw, role_side, role_top=None, uv_top=False):
    """Emit a closed 6-face outward-normal prism parameterized on orthonormal right-handed frame."""
    p000 = origin
    p100 = origin + axis_u * su
    p110 = origin + axis_u * su + axis_v * sv
    p010 = origin + axis_v * sv
    p001 = p000 + axis_w * sw
    p101 = p100 + axis_w * sw
    p111 = p110 + axis_w * sw
    p011 = p010 + axis_w * sw
    top_uvs = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)] if uv_top else None
    flip = axis_u.cross(axis_v).dot(axis_w) < 0
    def emit(pts, role, uvs=None):
        if flip:
            pts = pts[::-1]
            uvs = uvs[::-1] if uvs is not None else None
        mesh.face(pts, role, uvs)

    emit([tuple(p001), tuple(p101), tuple(p111), tuple(p011)], role_top or role_side, top_uvs)
    emit([tuple(p010), tuple(p110), tuple(p100), tuple(p000)], role_side)
    emit([tuple(p000), tuple(p100), tuple(p101), tuple(p001)], role_side)
    emit([tuple(p100), tuple(p110), tuple(p111), tuple(p101)], role_side)
    emit([tuple(p110), tuple(p010), tuple(p011), tuple(p111)], role_side)
    emit([tuple(p010), tuple(p000), tuple(p001), tuple(p011)], role_side)


def emit_solar_panels(mesh, outline, top, style, pitch, eave, north_angle=0.0):
    """Emit UV-mapped photovoltaic panel array on south-most pitched roof plane or flat roof racks + conditioner."""
    inset_poly = offset_polygon(outline, -0.55) or outline
    xs, ys = zip(*inset_poly)
    w, d = max(xs) - min(xs), max(ys) - min(ys)
    if w < 1.5 or d < 1.5:
        return
    south_dir = Vector((-sin(north_angle), -cos(north_angle)))
    front_a, front_b = Vector(outline[0]), Vector(outline[1])
    u_vec = (front_b - front_a).normalized()
    v_vec = Vector((-u_vec.y, u_vec.x))
    z_vec = Vector((0.0, 0.0, 1.0))

    if style == 'FLAT':
        surf_z = top + FLAT_ROOF_THICKNESS
        step_x, step_y = 1.65, 1.35
        cols = max(1, int(w // step_x))
        rows = max(1, int(d // step_y))
        tilt = 0.26  # ~15 deg rack
        flat_south = south_dir
        rack_v = Vector((-flat_south.y, flat_south.x, 0.0))  # perpendicular to south
        slope_axis = (-Vector((flat_south.x, flat_south.y, 0.0)) * cos(tilt) + z_vec * sin(tilt)).normalized()
        panel_u = rack_v
        panel_n = panel_u.cross(slope_axis).normalized()
        for r in range(rows):
            for c in range(cols):
                px = min(xs) + (c + 0.5) * (w / cols)
                py = min(ys) + (r + 0.5) * (d / rows)
                if not inside_loop(px, py, inset_poly):
                    continue
                center = Vector((px, py, surf_z + 0.04))
                # Support strut
                _oriented_prism(mesh, center - panel_u * 0.45 - Vector((flat_south.x, flat_south.y, 0.0)) * 0.25,
                                Vector((1, 0, 0)), Vector((0, 1, 0)), z_vec, 0.06, 0.06, 0.18, "Solar Frame")
                orig = center - panel_u * 0.68 - slope_axis * 0.42
                _oriented_prism(mesh, orig, panel_u, slope_axis, panel_n, 1.36, 0.88, 0.035,
                                "Solar Frame", "Solar Panel", uv_top=True)
    else:
        slope = tan(pitch)
        pts = [Vector(p) for p in outline]
        # Candidate plane along roof slope facing closest to south_dir
        best_dir = v_vec
        if style == 'GABLE' or style == 'HIP' or style == 'IRIMOYA':
            cands = (v_vec, -v_vec, u_vec, -u_vec) if style in ('HIP', 'IRIMOYA') else (v_vec, -v_vec)
            best_dir = min(cands, key=lambda c: c.dot(south_dir))
        along_slope_xy = best_dir
        tangent_xy = Vector((along_slope_xy.y, -along_slope_xy.x))  # along_slope_xy x z? Keep right-handed: tangent x up_slope = normal
        k_min = min(along_slope_xy.dot(p) for p in pts)
        k_max = max(along_slope_xy.dot(p) for p in pts)
        t_min = min(tangent_xy.dot(p) for p in pts) + 0.55
        t_max = max(tangent_xy.dot(p) for p in pts) - 0.55
        if style == 'SHED':
            s_lo, s_hi = k_min + 0.45, k_max - 0.45
        else:
            ridge_k = (k_min + k_max) * 0.5 if style == 'GABLE' else min(k_min + (k_max - k_min) * 0.5, k_min + d * 0.5)
            s_lo, s_hi = k_min + 0.45, ridge_k - 0.35
        if t_max - t_min < 1.2 or s_hi - s_lo < 1.0:
            return
        up_slope = (Vector((along_slope_xy.x, along_slope_xy.y, 0.0)) + Vector((0.0, 0.0, slope))).normalized()
        ax_t = Vector((tangent_xy.x, tangent_xy.y, 0.0)).normalized()
        # Ensure normal points upward (+Z)
        if ax_t.cross(up_slope).z < 0:
            ax_t = -ax_t
        normal_roof = ax_t.cross(up_slope).normalized()
        cols = max(1, int((t_max - t_min) // 1.45))
        rows = max(1, int((s_hi - s_lo) // 1.02))
        span_t = (t_max - t_min) / cols
        span_s = (s_hi - s_lo) / rows
        for r in range(rows):
            for c in range(cols):
                tc = t_min + (c + 0.5) * span_t
                sc = s_lo + (r + 0.5) * span_s
                xy = tangent_xy * tc + along_slope_xy * sc
                if not inside_loop(xy.x, xy.y, inset_poly):
                    continue
                pz = top + ROOF_THICKNESS + (sc - k_min) * slope + 0.06
                orig = Vector((xy.x, xy.y, pz)) - ax_t * 0.62 - up_slope * 0.40
                _oriented_prism(mesh, orig, ax_t, up_slope, normal_roof, 1.24, 0.80, 0.04,
                                "Solar Frame", "Solar Panel", uv_top=True)

    # Power conditioner box mounted on side wall
    a, b = outline[1], outline[2]
    axis = (Vector(b) - Vector(a)).normalized()
    outward = Vector((axis.y, -axis.x, 0.0))
    mid = (Vector(a) + Vector(b)) * 0.5
    box_orig = Vector((mid.x, mid.y, 1.25)) - Vector((axis.x, axis.y, 0.0)) * 0.20 + outward * 0.01
    _oriented_prism(mesh, box_orig, Vector((axis.x, axis.y, 0.0)), outward, z_vec, 0.40, 0.14, 0.48, "Trim")


def emit_storefront_details(mesh, outline, front_edge, height, floors, seed):
    """Add blade sign, fascia board, shop awning fabric, and commercial side duct."""
    fa, fb = next((s for s in segments(outline) if frozenset(s) == front_edge), outline[:2])
    a, b = Vector(fa), Vector(fb)
    run = b - a
    length = run.length
    if length < 2.0:
        return
    axis = Vector((run.x / length, run.y / length, 0.0))
    outward = Vector((axis.y, -axis.x, 0.0))
    z_vec = Vector((0.0, 0.0, 1.0))

    # Fascia signboard above 1F opening
    fascia_z = min(height - 0.10, 2.55)
    orig = Vector((a.x, a.y, fascia_z)) + axis * 0.25 + outward * 0.01
    _oriented_prism(mesh, orig, axis, outward, z_vec, length - 0.50, 0.08, 0.42, "Signage")

    # Sloped shop awning
    aw_u = axis
    tilt_w = (outward * 0.88 - z_vec * 0.34).normalized()
    aw_n = aw_u.cross(tilt_w).normalized()
    if aw_n.z < 0:
        aw_n = -aw_n
    aw_orig = Vector((a.x, a.y, fascia_z - 0.05)) + axis * 0.35 + outward * 0.02
    _oriented_prism(mesh, aw_orig, aw_u, tilt_w, aw_n, length - 0.70, 0.72, 0.04, "Awning Fabric")

    # Vertical projecting blade sign on right edge
    blade_z = height * 0.55 if floors == 1 else height * 0.90
    blade_h = min(2.4, floors * height - blade_z - 0.25)
    if blade_h >= 0.8:
        b_orig = Vector((a.x, a.y, blade_z)) + axis * (length - 0.32) + outward * 0.12
        _oriented_prism(mesh, b_orig, axis, outward, z_vec, 0.10, 0.45, blade_h, "Signage")

    # Commercial side stainless duct
    if len(outline) >= 3:
        sa, sb = Vector(outline[1]), Vector(outline[2])
        s_run = sb - sa
        if s_run.length > 1.2:
            s_ax = Vector((s_run.x, s_run.y, 0.0)).normalized()
            s_out = Vector((s_ax.y, -s_ax.x, 0.0))
            d_orig = Vector((sa.x, sa.y, 1.80)) + s_ax * (s_run.length * 0.5 - 0.12) + s_out * 0.02
            _oriented_prism(mesh, d_orig, s_ax, s_out, z_vec, 0.24, 0.22, max(0.8, floors * height - 1.95), "Gutter")


def emit_apartment_details(mesh, outline, front_edge, height, floors, seed):
    """Add exterior upper-floor steel corridors, outside stairwell, balcony partitions, and group mailbox."""
    fa, fb = next((s for s in segments(outline) if frozenset(s) == front_edge), outline[:2])
    front_run = Vector(fb) - Vector(fa)
    z_vec = Vector((0.0, 0.0, 1.0))

    # Group mailbox on ground front side
    if front_run.length >= 3.0:
        ax = Vector((front_run.x, front_run.y, 0.0)).normalized()
        out = Vector((ax.y, -ax.x, 0.0))
        mb_orig = Vector((fa[0], fa[1], 0.95)) + ax * 0.45 + out * 0.01
        _oriented_prism(mesh, mb_orig, ax, out, z_vec, 0.72, 0.22, 0.45, "Mailbox")

    if floors < 2 or len(outline) < 4:
        return

    # Open exterior corridor + guardrail along rear edge opposite front_edge
    rear = next(((s0, s1) for s0, s1 in segments(outline)
                 if frozenset((s0, s1)) != front_edge and abs((Vector(s1) - Vector(s0)).normalized().dot(front_run.normalized())) > 0.75),
                None)
    if rear is not None:
        ra, rb = Vector(rear[0]), Vector(rear[1])
        r_run = rb - ra
        r_len = r_run.length
        if r_len >= 3.0:
            r_ax = Vector((r_run.x / r_len, r_run.y / r_len, 0.0))
            r_out = Vector((r_ax.y, -r_ax.x, 0.0))
            corr_w = 1.05
            corr_len = r_len - 1.4
            for lvl in range(1, floors):
                cz = lvl * height
                c_orig = Vector((ra.x, ra.y, cz - 0.12)) + r_ax * 0.20
                _oriented_prism(mesh, c_orig, r_ax, r_out, z_vec, corr_len, corr_w, 0.12, "Balcony Slab")
                rail_orig = Vector((ra.x, ra.y, cz + 0.95)) + r_ax * 0.20 + r_out * (corr_w - 0.05)
                _oriented_prism(mesh, rail_orig, r_ax, r_out, z_vec, corr_len, 0.05, 0.05, "Steel Stairs")
                posts = max(2, int(corr_len // 1.2))
                for p in range(posts + 1):
                    px = corr_len * (p / posts)
                    p_orig = Vector((ra.x, ra.y, cz)) + r_ax * (0.20 + px - 0.02) + r_out * (corr_w - 0.05)
                    _oriented_prism(mesh, p_orig, r_ax, r_out, z_vec, 0.04, 0.04, 0.95, "Steel Stairs")
            # Exterior open steel stair flight along end of rear corridor
            st_x0 = r_len - 1.15
            for lvl in range(floors - 1):
                z0 = lvl * height
                steps = 10
                for si in range(steps):
                    sz = z0 + (si + 1) * (height / steps)
                    so = Vector((ra.x, ra.y, sz - 0.04)) + r_ax * (st_x0 + si * 0.095) + r_out * 0.15
                    _oriented_prism(mesh, so, r_ax, r_out, z_vec, 0.22, 0.85, 0.04, "Steel Stairs")


def emit_traditional_details(mesh, outline, front_edge, top, eave, floors, height):
    """Add wooden udeki eave brackets and ground-floor rear engawa veranda on traditional homes."""
    z_vec = Vector((0.0, 0.0, 1.0))
    for a, b in segments(outline):
        run = Vector(b) - Vector(a)
        length = run.length
        if length < 1.5:
            continue
        ax = Vector((run.x / length, run.y / length, 0.0))
        out = Vector((ax.y, -ax.x, 0.0))
        count = max(2, int(length // 1.35))
        proj = min(0.32, max(0.18, eave * 0.65))
        for i in range(1, count):
            t = i / count
            orig = Vector((a[0], a[1], top - 0.18)) + ax * (t * length - 0.03)
            _oriented_prism(mesh, orig, ax, out, z_vec, 0.06, proj, 0.10, "Support")

    if floors <= 2:
        fa, fb = next((s for s in segments(outline) if frozenset(s) == front_edge), outline[:2])
        front_n = (Vector(fb) - Vector(fa)).normalized()
        rear = next(((s0, s1) for s0, s1 in segments(outline)
                     if frozenset((s0, s1)) != front_edge and abs((Vector(s1) - Vector(s0)).normalized().dot(front_n)) > 0.75),
                    None)
        if rear is not None:
            ra, rb = Vector(rear[0]), Vector(rear[1])
            r_run = rb - ra
            r_len = r_run.length
            if r_len >= 3.0:
                ax = Vector((r_run.x / r_len, r_run.y / r_len, 0.0))
                out = Vector((ax.y, -ax.x, 0.0))
                ew = r_len - 1.2
                orig = Vector((ra.x, ra.y, 0.34)) + ax * 0.60
                _oriented_prism(mesh, orig, ax, out, z_vec, ew, 0.85, 0.05, "Deck Fascia", "Deck Board", uv_top=True)
                for px in (0.75, r_len * 0.5, r_len - 0.75):
                    po = Vector((ra.x, ra.y, 0.0)) + ax * (px - 0.05) + out * 0.72
                    _oriented_prism(mesh, po, ax, out, z_vec, 0.10, 0.10, 0.34, "Deck Footing")


def emit_site_kit(mesh, outline, front_edge, foundation, seed):
    """Add concrete inubashiri apron, perimeter block wall & fence, mailbox post, and compact carport."""
    z_vec = Vector((0.0, 0.0, 1.0))
    ground = -foundation
    # Inubashiri concrete apron along side/rear walls
    for a, b in segments(outline):
        if frozenset((a, b)) == front_edge:
            continue
        run = Vector(b) - Vector(a)
        length = run.length
        if length < 0.8:
            continue
        ax = Vector((run.x / length, run.y / length, 0.0))
        out = Vector((ax.y, -ax.x, 0.0))
        orig = Vector((a[0], a[1], ground))
        _oriented_prism(mesh, orig, ax, out, z_vec, length, 0.42, 0.05, "Porch Concrete")

    # Perimeter block wall + aluminum fence offset 0.85 m outward on non-front edges
    outer_lot = offset_polygon(outline, 0.85) or outline
    front_pts = next((s for s in segments(outline) if frozenset(s) == front_edge), outline[:2])
    fn = (Vector(front_pts[1]) - Vector(front_pts[0])).normalized()
    for a, b in segments(outer_lot):
        run = Vector(b) - Vector(a)
        length = run.length
        if length < 1.0:
            continue
        mid = (Vector(a) + Vector(b)) * 0.5
        # Leave front driveway/entry edge open
        if abs((run / length).dot(fn)) > 0.85 and (mid - Vector(front_pts[0])).length < length * 1.1 and (Vector(b) - Vector(a)).dot(Vector(front_pts[1]) - Vector(front_pts[0])) > 0:
            continue
        ax = Vector((run.x / length, run.y / length, 0.0))
        out = Vector((ax.y, -ax.x, 0.0))
        orig = Vector((a[0], a[1], ground))
        _oriented_prism(mesh, orig, ax, out, z_vec, length, 0.14, 0.85, "Concrete Block")
        _oriented_prism(mesh, orig + Vector((0, 0, 0.85)) + out * 0.04, ax, out, z_vec, length, 0.04, 0.45, "Fence")

    # Gatepost & delivery box at front-left corner
    fa, fb = Vector(front_pts[0]), Vector(front_pts[1])
    f_run = fb - fa
    if f_run.length >= 2.0:
        fax = Vector((f_run.x, f_run.y, 0.0)).normalized()
        fout = Vector((fax.y, -fax.x, 0.0))
        g_orig = Vector((fa.x, fa.y, ground)) + fax * 0.35 + fout * 0.65
        _oriented_prism(mesh, g_orig, fax, fout, z_vec, 0.38, 0.18, 1.35, "Trim")
        _oriented_prism(mesh, g_orig + Vector((0, 0, 0.45)) - fout * 0.03, fax, fout, z_vec, 0.34, 0.24, 0.52, "Mailbox")

    # Compact aluminum carport on right front side of wider lots
    if f_run.length >= 6.5:
        fax = Vector((f_run.x, f_run.y, 0.0)).normalized()
        fout = Vector((fax.y, -fax.x, 0.0))
        cp_orig = Vector((fa.x, fa.y, ground)) + fax * (f_run.length - 2.65) + fout * 0.45
        _oriented_prism(mesh, cp_orig + fout * 2.50, fax, fout, z_vec, 0.10, 0.10, 2.25, "Support")
        _oriented_prism(mesh, cp_orig + fax * 2.40 + fout * 2.50, fax, fout, z_vec, 0.10, 0.10, 2.25, "Support")
        _oriented_prism(mesh, cp_orig + Vector((0, 0, 2.25)), fax, fout, z_vec, 2.55, 2.65, 0.06, "Solar Frame", "Carport Roof", uv_top=True)


def emit_irimoya_roof(mesh, outline, top, pitch, eave, roof_cover, gable_end_first=False, rain_gutters=False):
    """Build Japanese Irimoya (hip-and-gable) roof for rectangular footprints, falling back cleanly for polygons."""
    from .geometry import rectangle_sides
    if not rectangle_sides(outline):
        return False
    a, b, c, d = outline
    width = hypot(b[0] - a[0], b[1] - a[1])
    depth = hypot(d[0] - a[0], d[1] - a[1])
    if width < depth:
        a, b, c, d = b, c, d, a
        width, depth = depth, width
    ux, uy = (b[0] - a[0]) / width, (b[1] - a[1]) / width
    vx, vy = -uy, ux

    def pt(x, y, z):
        return (a[0] + ux * x + vx * y, a[1] + uy * x + vy * y, top + z)

    slope = tan(pitch)
    hip_break = depth * 0.24
    mid_z = hip_break * slope
    low_z = -eave * slope
    t = ROOF_THICKNESS

    # Lower hipped skirt outer & inner rings
    outer = [(-eave, -eave, low_z), (width + eave, -eave, low_z),
             (width + eave, depth + eave, low_z), (-eave, depth + eave, low_z)]
    inner = [(hip_break, hip_break, mid_z), (width - hip_break, hip_break, mid_z),
             (width - hip_break, depth - hip_break, mid_z), (hip_break, depth - hip_break, mid_z)]
    for i in range(4):
        j = (i + 1) % 4
        lo = [pt(*outer[i]), pt(*outer[j]), pt(*inner[j]), pt(*inner[i])]
        up = [(p[0], p[1], p[2] + t) for p in lo]
        mesh.face(up, "Roof")
        mesh.face(lo[::-1], "Roof")
        mesh.face([lo[0], lo[1], up[1], up[0]], "Trim")

    # Upper gable roof with triangular gable end walls
    ridge_x0 = hip_break - 0.12
    ridge_x1 = width - hip_break + 0.12
    peak_z = (depth * 0.5) * slope
    eave_y0 = hip_break - 0.12
    eave_y1 = depth - hip_break + 0.12
    eave_up_z = (hip_break - 0.12) * slope
    # Triangular gable ends ("Wall") facing outward (-u on left, +u on right)
    mesh.face([pt(hip_break, depth - hip_break, mid_z), pt(hip_break, hip_break, mid_z),
               pt(hip_break, depth * 0.5, peak_z)], "Wall")
    mesh.face([pt(width - hip_break, hip_break, mid_z), pt(width - hip_break, depth - hip_break, mid_z),
               pt(width - hip_break, depth * 0.5, peak_z)], "Wall")
    # Two upper gable planes
    s1 = [pt(ridge_x0, eave_y0, eave_up_z), pt(ridge_x1, eave_y0, eave_up_z),
          pt(ridge_x1, depth * 0.5, peak_z), pt(ridge_x0, depth * 0.5, peak_z)]
    s2 = [pt(ridge_x1, eave_y1, eave_up_z), pt(ridge_x0, eave_y1, eave_up_z),
          pt(ridge_x0, depth * 0.5, peak_z), pt(ridge_x1, depth * 0.5, peak_z)]
    for lo in (s1, s2):
        up = [(p[0], p[1], p[2] + t) for p in lo]
        mesh.face(up, "Roof")
        mesh.face(lo[::-1], "Roof")
        for i in range(4):
            j = (i + 1) % 4
            if {i, j} != {2, 3}:
                mesh.face([lo[i], lo[j], up[j], up[i]], "Trim")
    ridge_pts = [(Vector(pt(ridge_x0, depth * 0.5, peak_z + t)), Vector(pt(ridge_x1, depth * 0.5, peak_z + t)))]
    ridge_caps(mesh, ridge_pts)
    return True
