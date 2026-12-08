"""Inter-storey facade bands and their separate cap flashings, in meters."""

from math import atan2

from mathutils import Vector


BAND_MODES = (('LEGACY', 'Simple floor band', 'Use the floor band height, with zero for no band'),
              ('MAKU_ITA', 'Maku-ita with flashing', 'Fit separate trim and flashing along the floor boundary'))
BAND_SLOT = 39
FLASHING_SLOT = 40
# Each section is counterclockwise in (distance out from the wall, height from the storey line).
SECTIONS = {
    BAND_SLOT: ("Facade Band", ((0.001, -0.158), (0.013, -0.158), (0.017, -0.154),
                                (0.017, -0.026), (0.001, -0.018))),
    FLASHING_SLOT: ("Band Flashing", ((0.002, -0.013), (0.017, -0.019), (0.019, -0.035),
                                      (0.022, -0.035), (0.021, -0.014), (0.005, -0.008),
                                      (0.005, 0.012), (0.002, 0.012))),
}
MAX_PROJECTION = max(depth for _, profile in SECTIONS.values() for depth, _ in profile)


def prepare_runs(outline, offset, projection=MAX_PROJECTION):
    """Prepare each edge once so multistorey buildings can reuse the same miters."""
    points = [Vector(point) for point in outline]
    outside = [Vector(point) for point in offset] if offset else None
    for i, start in enumerate(points):
        j = (i + 1) % len(points)
        end = points[j]
        axis = (end - start).normalized()
        normal = Vector((axis.y, -axis.x))
        begin_miter = (outside[i] - start) / projection if outside else normal
        end_miter = (outside[j] - end) / projection if outside else normal
        length = (end - start).length
        # A concave miter takes up some of the straight edge.
        left = max(0.06, begin_miter.dot(axis) * projection + 0.012)
        right = length - max(0.06, -end_miter.dot(axis) * projection + 0.012)
        yield (outline[i], outline[j]), (
            start, end, axis, normal, begin_miter, end_miter, length, left, right, outside is not None)


def section_points(origin, outward, z, profile):
    return [(*(origin + outward * depth), z + height) for depth, height in profile]


def section_faces(start, end, cap_start=True, cap_end=True):
    if cap_start:
        yield start
    if cap_end:
        yield end[::-1]
    for i in range(len(start)):
        j = (i + 1) % len(start)
        yield (start[i], end[i], end[j], start[j])


def clear_spans(length, gaps):
    start = 0.0
    for left, right in gaps:
        if start < left:
            yield start, left
        start = max(start, right)
    if start < length:
        yield start, length


def fit_bands(mesh, runs, z, gaps, sections=SECTIONS):
    for edge, run in runs:
        start, end, axis, normal, begin_miter, end_miter, length, left, right, mitered = run
        for a, b in clear_spans(length, gaps.get(edge, ())):
            head, head_normal = (start, begin_miter) if a == 0 else (start + axis * a, normal)
            tail, tail_normal = (end, end_miter) if b == length else (start + axis * b, normal)
            cap_start = a != 0 or not mitered
            cap_end = b != length or not mitered
            straight_start = max(left, a + 0.06)
            straight_end = min(right, b - 0.06)
            for slot, (role, profile) in sections.items():
                first = section_points(head, head_normal, z, profile)
                last = section_points(tail, tail_normal, z, profile)
                if slot not in mesh.slots or straight_end - straight_start < 0.06:
                    for face in section_faces(first, last, cap_start, cap_end):
                        mesh.face(face, role)
                    continue
                near = section_points(start + axis * straight_start, normal, z, profile)
                far = section_points(start + axis * straight_end, normal, z, profile)
                for face in section_faces(first, near, cap_start, True):
                    mesh.face(face, role)
                for face in section_faces(far, last, True, cap_end):
                    mesh.face(face, role)
                center = start + axis * ((straight_start + straight_end) / 2)
                mesh.anchor_scales[len(mesh.anchors)] = (straight_end - straight_start, 1, 1)
                mesh.anchors.append(((*center, z), (0, 0, atan2(axis.y, axis.x)), slot))
