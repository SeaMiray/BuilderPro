"""Fit editable partition guides to their floor regions and overhead surfaces."""

from dataclasses import dataclass
from math import atan2

from mathutils import Vector

from .geometry import INTERIOR_DOOR_SLOT, partition_volume, scan_spans
from .interior_sections import FLOOR_LEVEL_TOLERANCE, ceiling_query


PARTITION_GUIDE = "builderpro_partition_guide"
PARTITION_DIMENSIONS = "builderpro_partition_dimensions"
SOLID, PASSAGE = 1, 2
SHELL_PARTITION_SETTINGS = ("partition_door_width", "partition_door_height", "partition_imported_dimensions")


@dataclass
class PartitionGuide:
    start: Vector
    end: Vector
    thickness: float
    height: float
    doorway: bool = False


def partition_guides(data, vertices, scale, settings):
    tags = data.attributes.get(PARTITION_GUIDE)
    if tags is None:
        return []
    if tags.domain != 'EDGE' or tags.data_type != 'INT':
        raise ValueError("Partition guide assignments must be an integer edge attribute")
    imported = data.attributes.get(PARTITION_DIMENSIONS) if settings["partition_imported_dimensions"] else None
    if imported is not None and (imported.domain != 'EDGE' or imported.data_type != 'FLOAT_VECTOR'):
        raise ValueError("Imported partition dimensions must be an edge vector attribute")
    guides = []
    for edge, tag in zip(data.edges, tags.data):
        if not tag.value:
            continue
        a, b = (vertices[i] for i in edge.vertices)
        if abs(a.z - b.z) > FLOOR_LEVEL_TOLERANCE or (b.xy - a.xy).length < 0.001:
            raise ValueError(f"Partition guide edge {edge.index + 1} must be level and have length")
        dimensions = imported.data[edge.index].vector * scale if imported is not None else (0, 0, 0)
        guides.append(PartitionGuide(a, b, dimensions[0] or settings["partition_thickness"],
                                     dimensions[1] or settings["height"], tag.value == PASSAGE))
    return guides


def wide_spans(loops, length, half_width):
    """Intersect the available spans across the thickness of a horizontal strip."""
    spans = [(0, length)]
    lines = [-half_width + 1e-7, half_width - 1e-7]
    lines.extend(y + delta for loop in loops for _, y in loop if abs(y) < half_width for delta in (-1e-7, 1e-7)
                 if abs(y + delta) < half_width)
    for line in lines:
        hits = sorted(x for loop in loops for span in scan_spans(loop, line) for x in span)
        spans = [(max(a, left), min(b, right)) for a, b in spans for left, right in zip(hits[::2], hits[1::2])
                 if min(b, right) - max(a, left) > 1e-4]
        if not spans:
            break
    return spans


def fit_partitions(mesh, guides, floor_origin, floor_axis, floor_inward, boundaries, triangles, settings):
    obstacles = []
    for guide in guides:
        start, end = guide.start, guide.end
        if abs(start.z - floor_origin.z) > FLOOR_LEVEL_TOLERANCE:
            continue
        tangent = (end.xy - start.xy).normalized()
        across = Vector((-tangent.y, tangent.x))
        length = (end.xy - start.xy).length
        half = guide.thickness / 2

        def to_wall(point):
            d = point - start
            return Vector((tangent.dot(d.xy), across.dot(d.xy), point.z - floor_origin.z))

        def world(x, y, z):
            return (*(start.xy + tangent * x + across * y), floor_origin.z + z)

        loops = []
        for loop in boundaries:
            world_loop = [floor_origin.xy + floor_axis * x + floor_inward * y for x, y in loop]
            loops.append([tuple(to_wall(Vector((*p, floor_origin.z))).xy) for p in world_loop])
        spans = wide_spans(loops, length, half)
        if not spans:
            continue
        overhead = ceiling_query(triangles, to_wall) if triangles else None
        middle = length / 2
        for left, right in spans:
            top = min(guide.height, overhead(left, right, -half, half)) if overhead else guide.height
            if top <= 0.01:
                continue
            opening = None
            if guide.doorway and left < middle < right:
                width = min(settings["partition_door_width"], 2 * (min(middle - left, right - middle) - 0.06))
                if width > 0.10:
                    head = min(settings["partition_door_height"], top)
                    opening = middle - width / 2, middle + width / 2, head
                    if INTERIOR_DOOR_SLOT in mesh.slots:
                        if len(mesh.anchors) >= mesh.anchor_limit:
                            raise ValueError("Split the interior before placing more door modules")
                        mesh.anchor_scales[len(mesh.anchors)] = (width, guide.thickness, head)
                        mesh.anchors.append((world(middle, 0, 0), (0, 0, atan2(tangent.y, tangent.x)), INTERIOR_DOOR_SLOT))
            partition_volume(mesh, left, right, 0, 0, top, guide.thickness, world, opening)
            rectangle = []
            for x, y in ((left, -half), (right, -half), (right, half), (left, half)):
                d = Vector(world(x, y, 0)).xy - floor_origin.xy
                rectangle.append(Vector((floor_axis.dot(d), floor_inward.dot(d))))
            obstacles.append(rectangle)
    return obstacles
