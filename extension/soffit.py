"""Fit soffit panels and replaceable ventilation inserts beneath roof faces."""

from collections import defaultdict
from math import ceil

from mathutils import Matrix, Vector
from mathutils.geometry import normal, tessellate_polygon


SOFFIT_VENT_SLOT = 38
SOFFIT_MODES = (('OPEN', 'Exposed eaves', 'Leave the roof underside and rafters visible'),
                ('PANEL', 'Sloped soffit', 'Close the underside from the wall to the fascia'),
                ('VENTED', 'Vented sloped soffit', 'Include a replaceable ventilation strip next to the wall'),
                ('HORIZONTAL', 'Horizontal soffit', 'Box in the eaves with a level underside'),
                ('HORIZONTAL_VENTED', 'Vented horizontal soffit', 'Box in the eaves with a wall-side ventilation strip'))
HORIZONTAL_MODES = {'HORIZONTAL', 'HORIZONTAL_VENTED'}


def extend_fascia(mesh, start, end, drop, mode='PANEL'):
    if drop and mode not in HORIZONTAL_MODES:
        up = Vector((0, 0, drop))
        a, b = Vector(start), Vector(end)
        mesh.face((a - up, b - up, b, a), 'Trim')


def fit_soffit(mesh, wall_edges, eave_edges, roof_faces, drop, mode, *, fascia_top=None, close_ends=False):
    from .geometry import scan_spans, segments
    from .polygon_roofs import clip, turn

    faces = []
    horizontal = mode in HORIZONTAL_MODES
    seams = defaultdict(list)
    for face in roof_faces:
        upward = normal(face)
        origin = face[0]
        polygon = [p.to_2d() for p in face]
        triangles = [tuple(polygon[i] for i in tri) for tri in tessellate_polygon([polygon])]
        faces.append((origin, upward, polygon, triangles))
    for (a, b), (c, d) in zip(wall_edges, eave_edges):
        a, b, c, d = (Vector(p) for p in (a, b, c, d))
        axis = (b - a).normalized()
        inward = Vector((-axis.y, axis.x))
        width = (a - c).dot(inward)
        if width < 0.08:
            continue
        vent_width = 0.058 if mode in ('VENTED','HORIZONTAL_VENTED') and width >= 0.16 else 0.0
        split = vent_width / width
        p, q = a.lerp(c, split), b.lerp(d, split)
        bands = [(p, c, d, q, 'Soffit')]
        if vent_width:
            bands.append((a, p, q, b, 'Soffit Vent Recess'))
        for origin, upward, polygon, triangles in faces:
            def underside(point):
                return origin.z - (upward.x * (point.x - origin.x) + upward.y * (point.y - origin.y)) / upward.z

            level = horizontal and abs(upward.x*axis.x+upward.y*axis.y) < .003
            datum = min(underside(xy) for xy in (a,b,c,d)) - drop if level else None
            panel_normal = Vector((0,0,1)) if level else upward

            def height(point):
                # Rake boards follow the gable slope along their length.
                return datum if level else underside(point)-drop

            for u, v, w, t, role in bands:
                boundary = (u, v, w, t)
                z_offset = 0.009 if role == 'Soffit Vent Recess' else 0
                for triangle in triangles:
                    cell = list(triangle)
                    for s, e in segments(boundary):
                        cell = clip(cell, lambda xy: turn(e - s, xy - s))
                        if len(cell) < 3:
                            break
                    if len(cell) >= 3:
                        area = sum(turn(s, e) for s, e in segments(cell))
                        if abs(area) > 1e-7:
                            if area < 0:
                                cell.reverse()
                            surface_role = 'Rake Soffit' if horizontal and not level and role=='Soffit' else role
                            mesh.face([(*xy,height(xy)+z_offset) for xy in cell[::-1]],surface_role)
                            if horizontal or fascia_top is not None:
                                for s,t in segments(cell):
                                    edge = t-s
                                    if edge.length < .0001:
                                        continue
                                    for i,(u,v) in enumerate(((c,d),(a,c),(d,b))):
                                        direction=(v-u).normalized()
                                        if abs(turn(direction,s-u))>.0001 or abs(turn(direction,t-u))>.0001:
                                            continue
                                        low = [(*xy,height(xy)+z_offset) for xy in (s,t)]
                                        if i == 0 or close_ends:
                                            top = [(*xy,underside(xy)+(fascia_top or 0)) for xy in (t,s)]
                                            mesh.face(tuple(dict.fromkeys((*low,*top))),'Soffit Fascia')
                                        elif horizontal:
                                            key = tuple(sorted((tuple(round(k,5) for k in xy) for xy in (s,t))))
                                            seams[key].append(low)
                                        break
            if not vent_width:
                continue
            local = [((p - a).dot(axis), (a - p).dot(inward)) for p in polygon]
            span_origin = a.lerp(c, split / 2)
            inset = (span_origin - a).dot(axis)
            for left, right in scan_spans(local, vent_width / 2):
                left, right = max(left, inset), min(right, inset + (q - p).dot(axis))
                if right - left <= 0.16:
                    continue
                start = a + axis * left - inward * (vent_width / 2)
                end = a + axis * right - inward * (vent_width / 2)
                direction = Vector((*end, height(end))) - Vector((*start, height(start)))
                length = direction.length
                tangent = direction.normalized()
                across = panel_normal.cross(tangent).normalized()
                rotation = tuple(Matrix((tangent, across, panel_normal)).transposed().to_euler())
                count = ceil(length / 1.2)
                if len(mesh.anchors) + count > mesh.anchor_limit:
                    raise ValueError('Split the roof or disable soffit vent inserts')
                for i in range(count):
                    xy = start.lerp(end, (i + 0.5) / count)
                    mesh.anchor_scales[len(mesh.anchors)] = (length / count - 0.014, vent_width - 0.008, 1)
                    mesh.anchors.append(((*xy, height(xy)), rotation, SOFFIT_VENT_SLOT))
    for runs in seams.values():
        if len(runs) != 2:
            continue
        low, high = sorted(runs, key=lambda points: sum(p[2] for p in points))
        if abs(low[0][2]-high[-1][2])+abs(low[-1][2]-high[0][2]) > .0002:
            mesh.face(tuple(dict.fromkeys((*low,*high))),'Soffit Fascia')
