"""Roof accessories inferred from tagged faces on a user-authored shell."""

from collections import defaultdict
from dataclasses import dataclass, replace

from mathutils import Vector
from mathutils.geometry import normal

from .drainage import EaveRun, gutters
from .construction_features import dormer, rooftop_structure
from .facade_kits import (HIP_TIMBER_SLOT, RAFTER_DEPTH, RIDGE_BEAM_SLOT, VALLEY_TIMBER_SLOT, WALL_PLATE_DEPTH,
                          WALL_PLATE_SLOT)
from .geometry import (MAX_ANCHORS, TILE_SLOT, edge_band, finish_ridges, flat_roof_outlet, parapet_coping,
                       place_joint_timber, rake_details, ridge_caps, roof_bearing, roof_modules, segments,
                       soffit_clearance)
from .roof_kits import CERAMIC_COVERS, RIDGE
from .soffit import fit_soffit


UP = Vector((0, 0, 1))
ROOF_DECK = "builderpro_roof_deck_thickness"


@dataclass
class RoofSide:
    face: int
    first_vertex: int
    start: Vector
    end: Vector
    inward: Vector
    falls_outward: float

    @property
    def normal(self):
        return (self.end - self.start).normalized().cross(self.inward)


def wall_support(side, walls):
    origin = side.start
    run = side.end - origin
    axis = Vector((run.x, run.y, 0)).normalized()
    outward = axis.cross(UP)
    length = run.dot(axis)
    upward = side.normal
    supports = []
    for points, openings in walls:
        offsets = [(p - origin).dot(outward) for p in points]
        mean = sum(offsets) / len(offsets)
        if not -2.5 <= mean <= 0.035 or max(offsets) - min(offsets) > 0.24:
            continue
        along = [(p - origin).dot(axis) for p in points]
        first, last = max(0, min(along)), min(length, max(along))
        if last - first < 0.38:
            continue
        low, high = min(p.z for p in points), max(p.z for p in points)
        if high - low < 0.3 or low >= max(side.start.z, side.end.z):
            continue
        supports.append((first, last, mean, low, high, openings))

    def height_difference(wall):
        first, last, offset, _, high, _ = wall
        eave_z = origin.z + run.z * (first + last) / (2 * length)
        roof_z = eave_z - upward.dot(outward) * offset / upward.z
        return roof_z - high

    candidates = [wall for wall in supports if -0.18 <= height_difference(wall) <= 1.15]
    if not candidates:
        return None
    first, last, depth, ground, top, _ = min(
        candidates, key=lambda wall: (abs(wall[2]) + 0.25 * (1 - (wall[1] - wall[0]) / length), -wall[4]))
    start, end = origin + axis * first + outward * depth, origin + axis * last + outward * depth
    obstacles = []
    for a, b, offset, low, _, openings in supports:
        if abs(offset - depth) > 0.12 or b <= first or a >= last:
            continue
        ground = min(ground, low)
        for loop in openings:
            values = [(p - start).dot(axis) for p in loop]
            obstacles.append((min(values), max(values)))
    return tuple(start), tuple(end), ground, tuple(obstacles), top


def wall_bearing(mesh, side, start, end, deck_drop, wall_top):
    upward = side.normal
    points = [Vector(point) for point in (start, end)]
    for point in points:
        point.z = side.start.z - (upward.x * (point.x - side.start.x)
                                  + upward.y * (point.y - side.start.y)) / upward.z
    bottom = min(point.z for point in points) - deck_drop - RAFTER_DEPTH / upward.z - WALL_PLATE_DEPTH
    if wall_top is not None and bottom > wall_top + 0.03:
        return
    roof_bearing(mesh, *points, upward.z, deck_drop, WALL_PLATE_SLOT)


def fascia_depth(side, walls):
    run = side.end - side.start
    axis = Vector((run.x, run.y, 0)).normalized()
    outward = axis.cross(UP)
    length = run.dot(axis)
    strips = []
    for points, _ in walls:
        offsets = [point - side.start for point in points]
        if any(abs(offset.dot(outward)) > 0.035 for offset in offsets):
            continue
        along = [offset.dot(axis) for offset in offsets]
        height = [offset.z - run.z * distance / length for offset, distance in zip(offsets, along)]
        if abs(max(height)) <= 0.025 and min(height) <= -0.045:
            strips.append((min(along), max(along), -min(height)))
    # Only fill the gutter with hangers if its supporting face covers this run.
    cursor, depth = 0.0, 0.14
    for left, right, size in sorted(strips):
        if right <= cursor:
            continue
        if left > cursor + 0.035:
            break
        cursor, depth = right, min(depth, size)
        if cursor >= length - 0.035:
            return depth
    return 0.0


def valley_flashing(mesh, side, other):
    run = side.end - side.start
    if run.length < 0.10:
        return
    # Inset the flashing from the ends and keep its two wings above the roof planes.
    start, end = side.start + run.normalized() * 0.018, side.end - run.normalized() * 0.018
    center_a, center_b = start + UP * 0.012, end + UP * 0.012
    for slope in (side, other):
        wing = slope.inward * min(0.19, run.length * 0.18)
        panel = [center_a, center_b, center_b + wing, center_a + wing]
        if normal(panel).z < 0:
            panel.reverse()
        mesh.face(panel, "Valley Flashing")


def authored_soffit(mesh, side, run, points, depth, mode, walls):
    origin = side.start.to_2d()
    axis = (side.end.to_2d()-origin).normalized()
    wall = [Vector(point).to_2d() for point in (run.wall_start,run.wall_end)]
    eave = [origin+axis*(point-origin).dot(axis) for point in wall]
    if (wall[0]-eave[0]).length < .08:
        return 0
    fascia = fascia_depth(side,walls)
    thickness = depth or fascia or .12
    underside = [point-UP*thickness for point in points]
    drop = soffit_clearance(mesh,side.normal.angle(UP))
    fit_soffit(mesh,[wall],[eave],[underside],drop,mode,
               fascia_top=max(0,thickness-fascia),close_ends=True)
    return thickness+drop


def dress_authored_roof(mesh, roofs, walls, edge_ids, slots, settings, overrides,
                        eave_resolver=None, receivers=None, deck_drop=0, foundation=None, deck_depths=None):
    prepared, uses = {}, defaultdict(list)
    deck_depths = deck_depths or {}
    eave_extend = settings.get("authored_eave_extend", 0.0) if eave_resolver is None else 0.0
    if eave_extend > 0 and roofs:
        # Extend free draining eave vertices downhill along each sloped roof plane before dressing.
        edge_use_count = defaultdict(int)
        for _, indices, _ in roofs:
            for ia, ib in segments(indices):
                edge_use_count[frozenset((ia, ib))] += 1
        vert_shifts = defaultdict(list)
        for _, indices, points in roofs:
            upward = normal(points)
            if upward.z < 0:
                upward = -upward
            downhill = upward * upward.z - UP
            if downhill.length < 0.015:
                continue
            slope_down = downhill.normalized()
            for (a, b), (ia, ib) in zip(segments(points), segments(indices)):
                if edge_use_count[frozenset((ia, ib))] == 1:
                    inward = upward.cross((b - a).normalized())
                    if -downhill.dot(inward) > 0.015:
                        shift = slope_down * eave_extend
                        vert_shifts[ia].append(shift)
                        vert_shifts[ib].append(shift)
        if vert_shifts:
            avg_shift = {vid: sum(vecs, Vector((0, 0, 0))) / len(vecs) for vid, vecs in vert_shifts.items()}
            roofs = [(fi, idx, [p + avg_shift[v] if v in avg_shift else p for v, p in zip(idx, pts)])
                     for fi, idx, pts in roofs]
            for _, idx, pts in roofs:
                if any(v in avg_shift for v in idx):
                    mesh.face(pts, "Roof")

    for face_index, indices, points in roofs:
        upward = normal(points)
        if abs(upward.z) < 0.10:
            raise ValueError(f"Roof face {face_index + 1} must be horizontal or sloped")
        if upward.z < 0:
            indices, points, upward = indices[::-1], points[::-1], -upward
        if any(abs(upward.dot(point - points[0])) > 0.001 for point in points):
            raise ValueError(f"Roof face {face_index + 1} must be planar within 1 mm")
        axis = UP.cross(upward)
        sloped = axis.length > 0.015
        if not sloped:
            axis = max((b - a for a, b in segments(points)), key=lambda side: side.length_squared)
        cover = settings["roof_cover"] if sloped and TILE_SLOT not in slots else "DEFAULT"
        prepared[face_index] = (points, axis.normalized(), cover, indices)
        downhill = upward * upward.z - UP
        for (a, b), (ia, ib) in zip(segments(points), segments(indices)):
            if (b - a).length_squared < 1e-8:
                continue
            inward = upward.cross((b - a).normalized())
            key = frozenset((ia, ib))
            uses[key].append(RoofSide(face_index, ia, a, b, inward, -downhill.dot(inward)))

    eave_faces, ridges, crest_edges, runs = set(), [], [], []
    valley_edges, timbers_at_vertex = defaultdict(list), defaultdict(list)
    for edge, sides in uses.items():
        if len(sides) == 1:
            side = sides[0]
            draining = side.falls_outward > 0.015
            plate = mesh.roof_bearings and abs(side.falls_outward) > 0.015 and abs(side.start.z - side.end.z) <= 0.005
            points, _, cover, _ = prepared[side.face]
            depth = deck_depths.get(side.face,deck_drop)
            rake_details(mesh,side.start,side.end,points,depth or .12,cover)
            if draining and max(side.start.z, side.end.z) <= min(p.z for p in points) + 0.005:
                eave_faces.add(side.face)
            gutter = draining and settings["rain_gutters"]
            soffit = settings.get('soffit_mode','OPEN')
            close_eave = eave_resolver is None and soffit != 'OPEN'
            if not gutter and not plate and not close_eave:
                continue
            if eave_resolver is not None:
                run = eave_resolver(side, len(runs) if gutter else None)
                wall_top = None
            else:
                support = wall_support(side, walls)
                wall_start, wall_end, ground, obstacles, wall_top = support or (None, None, 0, (), None)
                contact = (foundation.on_wall(wall_start, wall_end, ground, mesh.drain_blockers)
                           if foundation is not None and support is not None and gutter else None)
                step = None
                if contact is not None:
                    ground, plinth_obstacles, step = contact
                    obstacles += plinth_obstacles
                index, first_vertex = edge_ids[edge] if gutter else (0, side.first_vertex)
                run = EaveRun(tuple(side.start), tuple(side.end), f"E{index + 1}", wall_start, wall_end,
                              forward=side.first_vertex == first_vertex, ground=ground, obstacles=obstacles,
                              fascia_depth=fascia_depth(side, walls) if gutter and mesh.drain_supports else 0,
                              wall_foundation=contact is not None, foundation_step=step)
            if plate and run.wall_start is not None:
                wall_bearing(mesh, side, run.wall_start, run.wall_end,depth,wall_top)
            if close_eave and run.wall_start is not None:
                generated_fascia = authored_soffit(mesh,side,run,points,depth,soffit,walls)
                if gutter and generated_fascia and not run.fascia_depth:
                    run = replace(run,fascia_depth=generated_fascia)
            if gutter:
                runs.append(run)
        elif len(sides) == 2:
            first, second = sides
            covers = (prepared[first.face][2], prepared[second.face][2])
            crest = all(side.falls_outward < -0.015 for side in sides)
            valley = all(side.falls_outward > 0.015 for side in sides)
            if crest and (RIDGE in slots or all(c in CERAMIC_COVERS for c in covers)):
                ridges.append((first.start, first.end))
            if crest:
                crest_edges.append((first.start,first.end))
            if mesh.roof_bearings and (crest or valley):
                planes = tuple((side.normal, deck_depths.get(side.face, deck_drop)) for side in sides)
                if crest and abs(first.start.z - first.end.z) <= 0.005:
                    roof_bearing(mesh, first.start, first.end, min(n.z for n, _ in planes),
                                 max(depth for _, depth in planes), RIDGE_BEAM_SLOT)
                else:
                    timber = place_joint_timber(mesh, first.start, first.end, planes,
                                                HIP_TIMBER_SLOT if crest else VALLEY_TIMBER_SLOT)
                    if timber is not None:
                        for vertex in edge:
                            timbers_at_vertex[vertex].append(timber)
            if valley and (
                    any(c != "DEFAULT" for c in covers) or TILE_SLOT in slots or settings["rain_gutters"]):
                valley_flashing(mesh, first, second)
                for side in sides:
                    valley_edges[side.face].append((side.start, side.end))

    for face_index, (points, axis, cover, indices) in prepared.items():
        timbers = dict.fromkeys(timber for vertex in indices for timber in timbers_at_vertex[vertex])
        roof_modules(mesh, points, slots, settings["tile_spacing"], settings["tile_row_spacing"],
                     settings["detail_spacing"], settings["seed"] + face_index, cover,
                     tangent=axis, eaves=face_index in eave_faces, valleys=valley_edges[face_index],
                     deck_drop=deck_depths.get(face_index, deck_drop), shared_timbers=timbers)
        if len(mesh.anchors) > MAX_ANCHORS:
            raise ValueError("Increase the roof module spacing or split the shell into separate buildings")
    if mesh.roof_dormer:
        for points,_,_,_ in prepared.values():
            dormer(mesh,points)
    if eave_resolver is None and not getattr(mesh,'transferred_rooftop',False):
        flat = [points for points,_,_,_ in prepared.values() if normal(points).z>.999]
        if flat:
            points = max(flat, key=lambda pts: sum(p.z for p in pts)/len(pts))
            outline = [tuple(p[:2]) for p in points]
            z = points[0].z
            height = settings.get('parapet', 0)
            scupper = None
            if settings.get('flat_roof_drains'):
                wall_sides = {frozenset((a, b)): (f"F{i}", a) for i, (a, b) in enumerate(segments(outline), 1)}
                ground_depth = abs(foundation.ground) if foundation is not None else 0.0
                scupper = flat_roof_outlet(mesh, outline, z, height, ground_depth, wall_sides, overrides, receivers or {})
            if height > 0:
                edge_band(mesh, outline, z, z + height, -.15, 'Trim', scupper)
                if settings.get('metal_coping'):
                    parapet_coping(mesh, outline, z + height, height)
            if mesh.rooftop_penthouse or mesh.construction_method in ('RC', 'HEAVY_STEEL_ALC'):
                rooftop_structure(mesh, outline, z, mesh.rooftop_penthouse or mesh.construction_method == 'HEAVY_STEEL_ALC')
    ridge_caps(mesh, ridges)
    cover = settings["roof_cover"] if TILE_SLOT not in slots else 'DEFAULT'
    finish_ridges(mesh,crest_edges,cover,(p for items in uses.values() if len(items)==1
                                        for p in (items[0].start,items[0].end)))
    gutters(mesh, runs, overrides, receivers)
