"""Piecewise planar roofs generated from non-rectangular footprints."""

from collections import defaultdict, deque
from dataclasses import dataclass
from math import atan2, floor, tan

from mathutils import Vector
from mathutils.geometry import tessellate_polygon

from .authored_roofs import dress_authored_roof
from .drainage import EaveRun
from .geometry import ROOF_THICKNESS, gable_wall, offset_polygon, segments
from .soffit import extend_fascia, fit_soffit


EPSILON = 1e-6


def turn(a, b):
    return a.x * b.y - a.y * b.x


def is_convex(outline):
    points = [Vector(p) for p in outline]
    edges = [b - a for a, b in segments(points)]
    return all(turn(edges[i - 1], edge) >= -EPSILON for i, edge in enumerate(edges))


def clip(polygon, distance):
    """Clip a convex polygon to a half-plane defined by signed distance."""
    result = []
    for a, b in segments(polygon):
        da, db = distance(a), distance(b)
        da = 0 if abs(da) < EPSILON else da
        db = 0 if abs(db) < EPSILON else db
        if da >= 0:
            result.append(a)
        if (da < 0 < db) or (db < 0 < da):
            if tuple(a) <= tuple(b):
                result.append(a.lerp(b, da / (da - db)))
            else:
                result.append(b.lerp(a, db / (db - da)))
    return result


def coordinate(point):
    return tuple(round(v, 6) for v in point)


def merge_cells(cells):
    edges = set()
    for cell in cells:
        path = list(dict.fromkeys(coordinate(point) for point in cell))
        if len(path) < 3:
            continue
        if sum(a[0] * b[1] - a[1] * b[0] for a, b in segments(path)) < 1e-8:
            continue
        for a, b in segments(path):
            if (b, a) in edges:
                edges.remove((b, a))
            else:
                edges.add((a, b))
    outgoing = defaultdict(set)
    for a, b in edges:
        outgoing[a].add(b)
    result = []
    while edges:
        start, following = min(edges)
        path = [start]
        previous, current = start, following
        while True:
            edges.remove((previous, current))
            outgoing[previous].remove(current)
            if current == start:
                break
            path.append(current)
            next_steps = outgoing[current]
            if not next_steps:
                raise ValueError("The clipped roof has an open boundary")
            incoming = Vector(current) - Vector(previous)

            def bend(point):
                onward = Vector(point) - Vector(current)
                return atan2(turn(incoming, onward), incoming.dot(onward))

            previous, current = current, max(sorted(next_steps), key=bend)
        if len(path) >= 3:
            result.append(path)
    return result


def welded_paths(cells):
    """Share intersections calculated from independent roof planes."""
    tolerance = 1e-5
    buckets = defaultdict(list)
    for face in cells:
        path = []
        for x, y in face:
            i, j = floor(x / tolerance), floor(y / tolerance)
            existing = next((point for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                             for point in buckets[i + dx, j + dy]
                             if abs(x - point[0]) < tolerance and abs(y - point[1]) < tolerance), None)
            if existing is None:
                existing = (x, y)
                buckets[i, j].append(existing)
            path.append(existing)
        yield list(dict.fromkeys(path))


def split_t_junctions(facets):
    """Insert shared facet vertices onto any edge they lie strictly inside so the roof mesh is 2-manifold."""
    vertices = sorted({pt for face in facets for pt in face})
    updated = []
    for face in facets:
        new_face = []
        for a, b in segments(face):
            new_face.append(a)
            va, vb = Vector(a), Vector(b)
            ab = vb - va
            len_sq = ab.length_squared
            if len_sq < 1e-10:
                continue
            length = len_sq ** 0.5
            mids = []
            for p in vertices:
                if p == a or p == b:
                    continue
                ap = Vector(p) - va
                t = ap.dot(ab) / len_sq
                if 1e-5 < t < 1.0 - 1e-5:
                    perp = abs(turn(ab, ap)) / length
                    if perp < 1e-4:
                        mids.append((t, p))
            if mids:
                mids.sort(key=lambda item: item[0])
                new_face.extend(p for _, p in mids)
        updated.append(list(dict.fromkeys(new_face)))
    return updated


@dataclass
class _SkelNode:
    pos: Vector
    left_orig: int
    right_orig: int
    left_n: Vector
    right_n: Vector
    vel: Vector


def _bisector_velocity(n1, n2):
    det = n1.x * n2.y - n1.y * n2.x
    if abs(det) < 1e-6:
        if n1.dot(n2) > 0:
            return n1.copy()
        return Vector((-n1.y, n1.x))
    return Vector((n2.y - n1.y, n1.x - n2.x)) / det


def _trace_facet_loop(edge_list, orig_edge_pt):
    tol = 1e-4
    buckets = defaultdict(list)

    def snap(pt):
        x, y = pt[0], pt[1]
        i, j = floor(x / tol), floor(y / tol)
        existing = next((q for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                         for q in buckets[i + dx, j + dy]
                         if abs(x - q[0]) < tol and abs(y - q[1]) < tol), None)
        if existing is None:
            existing = (round(x, 6), round(y, 6))
            buckets[i, j].append(existing)
        return existing

    # Collect net directed edges (canceling exact back-and-forth zero-area segments).
    undirected = set()
    for a_raw, b_raw in edge_list:
        sa, sb = snap(a_raw), snap(b_raw)
        if sa == sb:
            continue
        if (sb, sa) in undirected:
            undirected.remove((sb, sa))
        else:
            undirected.add((sa, sb))
    if len(undirected) < 3:
        return None
    adj = defaultdict(list)
    for a, b in undirected:
        adj[a].append(b)
    start_edge = snap(orig_edge_pt[0]), snap(orig_edge_pt[1])
    start = start_edge[0]
    nxt = start_edge[1] if start_edge[1] in adj[start] else (adj[start][0] if adj[start] else None)
    if nxt is None:
        start = min(undirected)[0]
        nxt = adj[start][0]
    loop = [start]
    prev, cur = start, nxt
    adj[prev].remove(cur)
    steps = 0
    while cur != start and steps <= len(undirected) + 4:
        steps += 1
        loop.append(cur)
        cands = adj.get(cur)
        if not cands:
            return None
        if len(cands) == 1:
            nx = cands.pop()
        else:
            inc = Vector(cur) - Vector(prev)
            nx = max(cands, key=lambda q: atan2(turn(inc, Vector(q) - Vector(cur)), inc.dot(Vector(q) - Vector(cur))))
            cands.remove(nx)
        prev, cur = cur, nx
    if len(loop) < 3:
        return None
    # Strip collinear/duplicate intermediate points along straight runs only inside trace? Keep exact vertices!
    return loop


def concave_hip_panels(outline, perimeter, pitch, eave=0.0):
    """Build planar hip/valley facets for any simple (convex or concave) polygon via 2D straight skeleton."""
    outside = [Vector(p) for p in perimeter]
    slope = tan(pitch)
    m = len(outside)
    edges_n = []
    edges_p = []
    for i in range(m):
        a, b = outside[i], outside[(i + 1) % m]
        axis = (b - a).normalized()
        n = Vector((-axis.y, axis.x))
        edges_n.append(n)
        edges_p.append(a)

    # Match each perimeter edge intercept to outline (so height is -eave*slope at eave and 0 at wall outline).
    eave_intercepts = [n.dot(a) + eave for a, n in zip(edges_p, edges_n)]

    facet_edges = defaultdict(list)
    loop = []
    for i in range(m):
        prev_e = (i - 1) % m
        facet_edges[i].append((outside[i], outside[(i + 1) % m]))
        vel = _bisector_velocity(edges_n[prev_e], edges_n[i])
        loop.append(_SkelNode(outside[i].copy(), prev_e, i, edges_n[prev_e], edges_n[i], vel))

    loops = [loop]
    iter_limit = max(32, m * 20)
    while loops and iter_limit > 0:
        iter_limit -= 1
        best_dt = float('inf')
        best_event = None  # ('EDGE', li, ni, pt) | ('SPLIT', li_v, ni_v, li_e, ni_e, pt)

        # Normalize, merge coincident adjacent nodes, split non-adjacent pinches, and close 2-node ridges.
        cleaned_loops = []
        pending = deque(loops)
        while pending:
            lp = pending.popleft()
            pruned = []
            for node in lp:
                if pruned and (node.pos - pruned[-1].pos).length < 1e-5:
                    pruned[-1].right_orig = node.right_orig
                    pruned[-1].right_n = node.right_n
                    pruned[-1].vel = _bisector_velocity(pruned[-1].left_n, pruned[-1].right_n)
                    continue
                pruned.append(node)
            if len(pruned) >= 2 and (pruned[0].pos - pruned[-1].pos).length < 1e-5:
                last = pruned.pop()
                pruned[0].left_orig = last.left_orig
                pruned[0].left_n = last.left_n
                pruned[0].vel = _bisector_velocity(pruned[0].left_n, pruned[0].right_n)
            if len(pruned) < 2:
                continue
            if len(pruned) == 2:
                u, w = pruned
                facet_edges[u.left_orig].append((u.pos.copy(), w.pos.copy()))
                facet_edges[u.right_orig].append((w.pos.copy(), u.pos.copy()))
                continue
            # Split non-adjacent coincident vertices before running event search.
            pinch_split = False
            for i_p in range(len(pruned)):
                for j_p in range(i_p + 2, len(pruned)):
                    if i_p == 0 and j_p == len(pruned) - 1:
                        continue
                    if (pruned[i_p].pos - pruned[j_p].pos).length < 1e-5:
                        a, b = pruned[i_p], pruned[j_p]
                        n_sub_a = _SkelNode(a.pos.copy(), b.left_orig, a.right_orig, b.left_n, a.right_n,
                                            _bisector_velocity(b.left_n, a.right_n))
                        n_sub_b = _SkelNode(a.pos.copy(), a.left_orig, b.right_orig, a.left_n, b.right_n,
                                            _bisector_velocity(a.left_n, b.right_n))
                        pending.append([n_sub_a, *pruned[i_p + 1:j_p]])
                        pending.append([n_sub_b, *pruned[j_p + 1:], *pruned[:i_p]])
                        pinch_split = True
                        break
                if pinch_split:
                    break
            if not pinch_split:
                cleaned_loops.append(pruned)
        loops = cleaned_loops
        if not loops:
            break

        for li, lp in enumerate(loops):
            k = len(lp)
            for ni in range(k):
                u = lp[ni]
                w = lp[(ni + 1) % k]
                e_vec = w.pos - u.pos
                e_len = e_vec.length
                if e_len < 1e-7:
                    best_dt = 0.0
                    best_event = ('EDGE', li, ni, u.pos.copy())
                    break
                e_dir = e_vec / e_len
                dv = w.vel - u.vel
                shrink = -dv.dot(e_dir)
                if shrink > 1e-7:
                    dt = e_len / shrink
                    if 0.0 < dt < best_dt:
                        pu = u.pos + u.vel * dt
                        pw = w.pos + w.vel * dt
                        if (pu - pw).length < 1e-4:
                            best_dt = dt
                            best_event = ('EDGE', li, ni, (pu + pw) * 0.5)

                # Reflex split check: reflex vertex u collides with opposite active edge.
                is_reflex = turn(u.left_n, u.right_n) < -1e-5
                if is_reflex:
                    for lj, lp2 in enumerate(loops):
                        k2 = len(lp2)
                        for nj in range(k2):
                            if li == lj and nj in ((ni - 1) % k, ni):
                                continue
                            a_n, b_n = lp2[nj], lp2[(nj + 1) % k2]
                            opp_n = a_n.right_n
                            rate = u.vel.dot(opp_n) - 1.0
                            dist0 = (u.pos - a_n.pos).dot(opp_n)
                            if dist0 >= -1e-5 and rate < -1e-6:
                                dt = max(0.0, -dist0 / rate)
                                if dt <= best_dt + 1e-7:
                                    p_u = u.pos + u.vel * dt
                                    p_a = a_n.pos + a_n.vel * dt
                                    p_b = b_n.pos + b_n.vel * dt
                                    ab = p_b - p_a
                                    ab_sq = ab.length_squared
                                    if ab_sq > 1e-10:
                                        s = (p_u - p_a).dot(ab) / ab_sq
                                        if 1e-5 < s < 1.0 - 1e-5:
                                            if dt < best_dt - 1e-7 or (dt == 0.0 and best_dt > 0.0):
                                                best_dt = dt
                                                best_event = ('SPLIT', li, ni, lj, nj, p_u)
            if best_dt == 0.0:
                break

        if best_event is None:
            break

        # Advance all nodes by best_dt and record bisector edges.
        if best_dt > 0:
            for lp in loops:
                for node in lp:
                    new_pos = node.pos + node.vel * best_dt
                    if (new_pos - node.pos).length_squared > 1e-12:
                        facet_edges[node.left_orig].append((node.pos.copy(), new_pos.copy()))
                        facet_edges[node.right_orig].append((new_pos.copy(), node.pos.copy()))
                    node.pos = new_pos

        if best_event[0] == 'EDGE':
            _, li, ni, pt = best_event
            lp = loops[li]
            k = len(lp)
            nj = (ni + 1) % k
            u, w = lp[ni], lp[nj]
            merged = _SkelNode(pt, u.left_orig, w.right_orig, u.left_n, w.right_n,
                               _bisector_velocity(u.left_n, w.right_n))
            if nj > ni:
                loops[li] = lp[:ni] + [merged] + lp[nj + 1:]
            else:
                loops[li] = [merged] + lp[1:-1]
        elif best_event[0] == 'SPLIT':
            _, li, ni, lj, nj, pt = best_event
            lp = loops[li]
            if li == lj:
                u = lp[ni]
                e_node = lp[nj]
                left_split = _SkelNode(pt.copy(), u.left_orig, e_node.right_orig, u.left_n, e_node.right_n,
                                       _bisector_velocity(u.left_n, e_node.right_n))
                right_split = _SkelNode(pt.copy(), e_node.right_orig, u.right_orig, e_node.right_n, u.right_n,
                                        _bisector_velocity(e_node.right_n, u.right_n))
                k = len(lp)
                # Walk (ni+1 -> nj) + right_split, and left_split + (nj+1 -> ni-1)
                loop_a = []
                idx = (ni + 1) % k
                while True:
                    loop_a.append(lp[idx])
                    if idx == nj:
                        break
                    idx = (idx + 1) % k
                loop_a.append(right_split)
                loop_b = [left_split]
                idx = (nj + 1) % k
                while idx != ni:
                    loop_b.append(lp[idx])
                    idx = (idx + 1) % k
                loops[li] = loop_a
                loops.append(loop_b)

    facets_with_planes = []
    for i in range(m):
        poly = _trace_facet_loop(facet_edges[i], (edges_p[i], edges_p[(i + 1) % m]))
        if poly is not None:
            facets_with_planes.append((poly, (edges_n[i], eave_intercepts[i], slope)))
    if not facets_with_planes:
        raise ValueError("Unable to compute concave hip roof skeleton for this footprint")
    facets = list(welded_paths(split_t_junctions([p for p, _ in facets_with_planes])))
    facet_planes = [pl for _, pl in facets_with_planes]

    # Remap facet_planes 1:1 with facets after filtering None entries (same length).
    def height_fn(p):
        pv = Vector(p)
        vals = [(n.dot(pv) - k) * s for n, k, s in facet_planes]
        return max(min(vals), 0.0) if vals else 0.0

    height_fn.facet_planes = facet_planes
    return facets, height_fn, None


def _orthogonal_wings(points, along, across):
    """Decompose an orthogonal non-convex footprint into axis-aligned rectangular wings if possible."""
    uv_pts = [Vector((along.dot(p), across.dot(p))) for p in points]
    for a, b in segments(uv_pts):
        d = b - a
        if min(abs(d.x), abs(d.y)) > 1e-3:
            return None
    xs = sorted({round(p.x, 4) for p in uv_pts})
    ys = sorted({round(p.y, 4) for p in uv_pts})
    if len(xs) < 2 or len(ys) < 2 or len(xs) * len(ys) > 64:
        return None
    # Collect inside grid cells and build maximal overlapping horizontal / vertical wings.
    from .geometry import inside_loop
    uv_tuples = [(p.x, p.y) for p in uv_pts]
    cells = []
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            cx, cy = (xs[i] + xs[i + 1]) * 0.5, (ys[j] + ys[j + 1]) * 0.5
            if inside_loop(cx, cy, uv_tuples):
                cells.append((xs[i], xs[i + 1], ys[j], ys[j + 1]))
    # Group horizontal runs per Y band and merge identical X intervals.
    y_bands = defaultdict(list)
    for x0, x1, y0, y1 in cells:
        y_bands[(y0, y1)].append((x0, x1))
    merged_h = []
    for (y0, y1), segs in sorted(y_bands.items()):
        segs.sort()
        cur_x0, cur_x1 = segs[0]
        for a, b in segs[1:]:
            if abs(a - cur_x1) < 1e-3:
                cur_x1 = b
            else:
                merged_h.append((cur_x0, cur_x1, y0, y1))
                cur_x0, cur_x1 = a, b
        merged_h.append((cur_x0, cur_x1, y0, y1))
    # Combine consecutive Y-bands with identical (x0, x1) bounds.
    wings = []
    for x0, x1, y0, y1 in merged_h:
        merged = False
        for wi, (wx0, wx1, wy0, wy1) in enumerate(wings):
            if abs(wx0 - x0) < 1e-3 and abs(wx1 - x1) < 1e-3 and abs(wy1 - y0) < 1e-3:
                wings[wi] = (wx0, wx1, wy0, y1)
                merged = True
                break
        if not merged:
            wings.append((x0, x1, y0, y1))
    return wings if len(wings) >= 2 else None


def multi_ridge_gable_panels(outline, perimeter, pitch, front, gable_end_first):
    """Build intersecting orthogonal multi-ridge gable + valley panels on L/T/U footprints."""
    points = [Vector(p) for p in outline]
    outside = [Vector(p) for p in perimeter]
    along = (Vector(front[1]) - Vector(front[0])).normalized()
    across = Vector((-along.y, along.x))
    if gable_end_first:
        along, across = across, -along
    wings = _orthogonal_wings(points, along, across)
    if not wings:
        return None
    slope = tan(pitch)
    # Main bar is widest wing; each wing has 2 gable slope planes whose upper envelope forms ridges & valleys.
    # For each wing (u0, u1, v0, v1), pick ridge orientation along its longer span:
    planes = []  # (normal_vec_2d, offset_k, wing_idx) defining signed distance = (n . p + k) * slope
    wing_heights = []
    for wi, (u0, u1, v0, v1) in enumerate(wings):
        du, dv = u1 - u0, v1 - v0
        if (du >= dv and wi > 0) or (wi == 0 and du >= dv):
            # Ridge runs along along-axis, slopes rise from v0 and v1.
            wing_heights.append(lambda p, n1=across, k1=-v0, n2=-across, k2=v1:
                                min(n1.dot(p) + k1, n2.dot(p) + k2) * slope)
            planes.append((across, -v0, lambda p, n1=across, k1=-v0, n2=-across, k2=v1: (n1.dot(p) + k1) - (n2.dot(p) + k2)))
            planes.append((-across, v1, lambda p, n1=across, k1=-v0, n2=-across, k2=v1: (n2.dot(p) + k2) - (n1.dot(p) + k1)))
        else:
            wing_heights.append(lambda p, n1=along, k1=-u0, n2=-along, k2=u1:
                                min(n1.dot(p) + k1, n2.dot(p) + k2) * slope)
            planes.append((along, -u0, lambda p, n1=along, k1=-u0, n2=-along, k2=u1: (n1.dot(p) + k1) - (n2.dot(p) + k2)))
            planes.append((-along, u1, lambda p, n1=along, k1=-u0, n2=-along, k2=u1: (n2.dot(p) + k2) - (n1.dot(p) + k1)))

    # Express every roof plane as a linear function z(p) = (n . p + k) * slope where valid on active envelope:
    # Each wing w has h_w(p) = min(L_w(p), R_w(p)); global envelope z(p) = max_w(h_w(p)).
    # For each wing w and side s in (L, R), its region is where s_w <= opp_w AND s_w >= max_{w'!=w} min(L_w', R_w').
    # Clip triangulated perimeter cells cleanly!
    triangles = tessellate_polygon([[Vector((*p, 0)) for p in outside]])
    base_cells = []
    for tri in triangles:
        a, b, c = (outside[i] for i in tri)
        base_cells.append((a, b, c) if turn(b - a, c - a) > 0 else (a, c, b))
    if not base_cells:
        return None

    wing_plane_pairs = []
    for wi, (u0, u1, v0, v1) in enumerate(wings):
        du, dv = u1 - u0, v1 - v0
        horiz = (du >= dv) if wi > 0 else (du >= dv)
        if horiz:
            wing_plane_pairs.append(((across, -v0), (-across, v1)))
        else:
            wing_plane_pairs.append(((along, -u0), (-along, u1)))

    facets = []
    facet_planes = []
    for wi, (pL, pR) in enumerate(wing_plane_pairs):
        for plane, opp in ((pL, pR), (pR, pL)):
            n_cur, k_cur = plane
            n_opp, k_opp = opp
            # Clip against own ridge line: (n_opp - n_cur) . p + (k_opp - k_cur) >= 0
            cur_cells = []
            for cell in base_cells:
                clipped = clip(list(cell), lambda p, d=n_opp - n_cur, dk=k_opp - k_cur: d.dot(p) + dk)
                if len(clipped) >= 3:
                    cur_cells.append(clipped)
            # Clip against EVERY other wing w' upper envelope (must stay above at least one slope <= min(L', R')).
            # Because max_w'(min(L', R')) <= z_cur holds iff FOR EVERY w', EITHER L' <= z_cur OR R' <= z_cur:
            # branch cells across (L' <= cur) union (R' <= cur) cleanly!
            for wj, (oL, oR) in enumerate(wing_plane_pairs):
                if wj == wi:
                    continue
                next_cells = []
                noL, koL = oL
                noR, koR = oR
                mid_n, mid_k = noR - noL, koR - koL
                for cell in cur_cells:
                    # Part where oL is lower side of wing wj (oL <= oR): check cur >= oL
                    c1 = clip(cell, lambda p, d=mid_n, dk=mid_k: d.dot(p) + dk)
                    if len(c1) >= 3:
                        c1 = clip(c1, lambda p, d=n_cur - noL, dk=k_cur - koL: d.dot(p) + dk)
                        if len(c1) >= 3:
                            next_cells.append(c1)
                    # Part where oR is lower side of wing wj (oR <= oL): check cur >= oR
                    c2 = clip(cell, lambda p, d=-mid_n, dk=-mid_k: d.dot(p) + dk)
                    if len(c2) >= 3:
                        c2 = clip(c2, lambda p, d=n_cur - noR, dk=k_cur - koR: d.dot(p) + dk)
                        if len(c2) >= 3:
                            next_cells.append(c2)
                cur_cells = next_cells
            if cur_cells:
                for poly in merge_cells(cur_cells):
                    facets.append(poly)
                    facet_planes.append((n_cur, -k_cur, slope))
    if not facets:
        return None
    facets = list(welded_paths(split_t_junctions(facets)))

    def height_fn(p):
        pv = Vector(p)
        return max(min(n1.dot(pv) + k1, n2.dot(pv) + k2) * slope for (n1, k1), (n2, k2) in wing_plane_pairs)

    return facets, height_fn, (lambda p: wing_plane_pairs)


def roof_panels(outline, perimeter, style, pitch, front, gable_end_first, eave=0.0, multi_ridge=False):
    points = [Vector(p) for p in outline]
    outside = [Vector(p) for p in perimeter]
    slope = tan(pitch)
    if style == "HIP":
        if not is_convex(outline):
            return concave_hip_panels(outline, perimeter, pitch, eave)
        distances = []
        for a, b in segments(points):
            axis = (b - a).normalized()
            inward = Vector((-axis.y, axis.x))
            intercept = inward.dot(a)
            if not any((inward - n).length < EPSILON and abs(k - intercept) < EPSILON for n, k in distances):
                distances.append((inward, intercept))
        facets = []
        for n, k in distances:
            cell = outside
            for m, l in distances:
                if m != n or l != k:
                    cell = clip(cell, lambda p: (m - n).dot(p) + k - l)
                    if len(cell) < 3:
                        break
            if len(cell) >= 3:
                facets.append([coordinate(p) for p in cell])
        return facets, lambda p: min((n.dot(Vector(p)) - k) * slope for n, k in distances), None

    if style == "GABLE" and multi_ridge and not is_convex(outline):
        multi = multi_ridge_gable_panels(outline, perimeter, pitch, front, gable_end_first)
        if multi is not None:
            return multi

    along = (Vector(front[1]) - Vector(front[0])).normalized()
    across = along if gable_end_first and style == "GABLE" else Vector((-along.y, along.x))
    minimum = min(across.dot(p) for p in points)
    maximum = max(across.dot(p) for p in points)
    if style == "SHED":
        return [perimeter], lambda p: (across.dot(Vector(p)) - minimum) * slope, None
    middle = (minimum + maximum) / 2
    triangles = tessellate_polygon([[Vector((*p, 0)) for p in outside]])
    cells = []
    for triangle in triangles:
        a, b, c = (outside[i] for i in triangle)
        cells.append((a, b, c) if turn(b - a, c - a) > 0 else (a, c, b))
    if not cells:
        raise ValueError("The gable roof perimeter could not be triangulated")
    facets = []
    for sign in (-1, 1):
        facets.extend(merge_cells([clip(cell, lambda p: sign * (across.dot(p) - middle)) for cell in cells]))
    return (facets, lambda p: min(across.dot(Vector(p)) - minimum, maximum - across.dot(Vector(p))) * slope,
            lambda p: across.dot(Vector(p)) - middle)


def render_polygon_roof(mesh, outline, top, style, pitch, eave, slots, wall_sides, drain_overrides,
                        foundation, gable_end_first, settings, receivers):
    front = next((a, b) for a, b in segments(outline) if wall_sides[frozenset((a, b))][0] == "1")
    perimeter = offset_polygon(outline, eave) if eave > 0 else outline
    if not perimeter:
        raise ValueError("Reduce the eave overhang for this footprint")
    cells, height, ridge_plane = roof_panels(
        outline, perimeter, style, pitch, front, gable_end_first, eave=eave,
        multi_ridge=bool(settings.get("multi_ridge_gable", False))
    )
    if not cells:
        raise ValueError("No roof planes are available for this footprint")
    facet_planes = getattr(height, "facet_planes", None)
    node_ids, roofs, rims = {}, [], {}
    for face, path in enumerate(welded_paths(cells)):
        if len(path) < 3:
            continue
        if facet_planes is not None and face < len(facet_planes):
            fn, fk, fs = facet_planes[face]
            lower = [(*p, top + (fn.dot(Vector(p)) - fk) * fs) for p in path]
        else:
            lower = [(*p, top + height(p)) for p in path]
        upper = [Vector((x, y, z + ROOF_THICKNESS)) for x, y, z in lower]
        ids = [node_ids.setdefault(p, len(node_ids)) for p in path]
        roofs.append((face, ids, upper))
        mesh.face(upper, "Roof")
        mesh.face(lower[::-1], "Roof")
        for i, pair in enumerate(segments(ids)):
            j = (i + 1) % len(ids)
            key = frozenset(pair)
            if key in rims:
                del rims[key]
            else:
                rims[key] = [lower[i], lower[j], upper[j], upper[i]]
    for strip in rims.values():
        mesh.face(strip, "Trim")
        extend_fascia(mesh, *strip[:2], settings.get("soffit_drop", 0), settings.get("soffit_mode","OPEN"))
    if drop := settings.get("soffit_drop", 0):
        roof_faces = [[point - Vector((0, 0, ROOF_THICKNESS)) for point in points] for _, _, points in roofs]
        fit_soffit(mesh, segments(outline), segments(perimeter), roof_faces, drop, settings["soffit_mode"])

    for a, b in segments(outline):
        placed_vent = False
        parts = [a, b]
        if ridge_plane:
            probe = ridge_plane(a)
            if isinstance(probe, (int, float)):
                da, db = probe, ridge_plane(b)
                if da * db < 0:
                    parts.insert(1, tuple(Vector(a).lerp(Vector(b), da / (da - db))))
            else:
                # Multi-ridge gable wall splits at every wing ridge crossing along segment a->b
                ts = [0.0, 1.0]
                va, vb = Vector(a), Vector(b)
                for (n1, k1), (n2, k2) in probe:
                    d_a = (n1.dot(va) + k1) - (n2.dot(va) + k2)
                    d_b = (n1.dot(vb) + k1) - (n2.dot(vb) + k2)
                    if d_a * d_b < 0:
                        t = d_a / (d_a - d_b)
                        if 1e-5 < t < 1.0 - 1e-5:
                            ts.append(t)
                parts = [tuple(va.lerp(vb, t)) for t in sorted(set(round(t, 6) for t in ts))]
        for p, q in zip(parts, parts[1:]):
            heights = (max(0, height(p)), max(0, height(q)))
            if max(heights) > EPSILON:
                poly = [(*p, top), (*q, top), (*q, top + heights[1]), (*p, top + heights[0])]
                points = list(dict.fromkeys(poly))
                if style == 'GABLE' and settings.get("ventilation_parts") and not placed_vent:
                    placed_vent = gable_wall(mesh, points, True)
                else:
                    mesh.face(points, "Wall")

    used_sides = set()
    wall_edges = list(segments(outline))
    overhang_edges = [(Vector(a), Vector(b) - Vector(a)) for a, b in segments(perimeter)]

    def resolve(downhill, index):
        eave_a, eave_b = downhill.start.to_2d(), downhill.end.to_2d()
        direction = (eave_b - eave_a).normalized()
        for edge_index, (start, run) in enumerate(overhang_edges):
            if max(abs(turn(run, p - start)) for p in (eave_a, eave_b)) > 1e-4 * run.length:
                continue
            if not all(-1e-4 <= (p - start).dot(run) <= run.length_squared + 1e-4
                       for p in (eave_a, eave_b)):
                continue
            a, b = wall_edges[edge_index]
            side, first = wall_sides[frozenset((a, b))]
            key = f"{side}.{index + 1}" if index is not None and side in used_sides else side
            if index is not None:
                used_sides.add(side)
            av, bv = Vector(a), Vector(b)
            wall_length = (bv - av).dot(direction)
            low = max(0.0, (eave_a - av).dot(direction))
            high = min(wall_length, (eave_b - av).dot(direction))
            blockers = tuple((left - low, right - low) for left, right in mesh.drain_blockers.get((a, b), ()))
            head, end = av + direction * low, av + direction * high
            if high - low > 0.2:
                return EaveRun(tuple(downhill.start), tuple(downhill.end), key, (*head, top), (*end, top),
                               a == first, -foundation, blockers, (low / wall_length, high / wall_length), ROOF_THICKNESS)
            break
        return EaveRun(tuple(downhill.start), tuple(downhill.end), f"R{index + 1}" if index is not None else "",
                       None, None, fascia_depth=ROOF_THICKNESS)

    dress_authored_roof(mesh, roofs, [], {}, slots, settings, drain_overrides,
                        eave_resolver=resolve, receivers=receivers, deck_drop=ROOF_THICKNESS)
