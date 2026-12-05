"""Dress selected faces of a user-authored building shell."""

from math import ceil
from random import Random

from mathutils import Matrix, Vector
from mathutils.geometry import intersect_line_line_2d, normal

from .authored_roofs import dress_authored_roof
from .cutters import WallCut, WallDepth
from .geometry import BuildingMesh, MAX_ANCHORS, add_opening, fit_profile, footprint, inside_loop, segments
from .wall_layout import WallLayout, source_layout
from .warping import MAX_PART_TRIANGLES, QuadSurface, collection_parts, conform_module, curved_wall


FACE_ROLE = "builderpro_face_slot"
ACCESSORY_ROLE = "builderpro_face_accessory_slot"
ROOF_ROLE = "builderpro_roof_face"
UP = Vector((0, 0, 1))


def is_shell(source):
    return any(tag in source.data.attributes for tag in (FACE_ROLE, ACCESSORY_ROLE, ROOF_ROLE))


def openings_for_face(boundary, profile, bay_width, floor_height, layout=WallLayout(), face_index=0):
    if layout.coverage == 0:
        return
    xs, zs = zip(*boundary)
    width, height = max(xs) - min(xs), max(zs) - min(zs)
    reserved_width = 2 * max(abs(x) for x, _ in profile) + 0.16
    reserved_height = 2 * max(abs(z) for _, z in profile) + 0.16
    columns, rows = 1, 1
    if layout.pattern == 'GRID':
        grid_width = max(layout.spacing_x or bay_width, reserved_width)
        grid_height = max(layout.spacing_z or floor_height, reserved_height)
        columns = max(1, min(ceil(width / grid_width - 0.5), int(width / reserved_width)))
        rows = max(1, min(ceil(height / grid_height - 0.5), int(height / reserved_height)))
    if columns * rows > 256:
        raise ValueError("Split a wall face or increase the spacing before placing over 256 wall modules")
    edges = [(Vector(a), Vector(b)) for a, b in segments(boundary)]
    shift_x = layout.offset_x
    shift_z = layout.offset_z
    cell_x = width / columns
    cell_z = height / rows
    if layout.horizontal == 'LEFT':
        shift_x += 0.08 - min(x for x, _ in profile) - cell_x / 2
    elif layout.horizontal == 'RIGHT':
        shift_x += cell_x / 2 - max(x for x, _ in profile) - 0.08
    if layout.vertical == 'BOTTOM':
        shift_z += 0.08 - min(z for _, z in profile) - cell_z / 2
    elif layout.vertical == 'TOP':
        shift_z += cell_z / 2 - max(z for _, z in profile) - 0.08
    random = Random(layout.seed + face_index * 1_000_003) if layout.coverage < 1 else None
    for row in range(rows):
        for column in range(columns):
            if random is not None and random.random() >= layout.coverage:
                continue
            center = (min(xs) + (column + 0.5) * cell_x + shift_x,
                      min(zs) + (row + 0.5) * cell_z + shift_z)
            loop = [(center[0] + x, center[1] + z) for x, z in profile]
            if not all(inside_loop(x, z, boundary) for x, z in loop):
                continue
            hole_edges = [(Vector(a), Vector(b)) for a, b in segments(loop)]
            if any(intersect_line_line_2d(a, b, c, d) is not None
                   for a, b in edges for c, d in hole_edges):
                continue
            yield center, loop


def rectangle_bounds(points):
    xs, zs = zip(*points)
    return min(xs), max(xs), min(zs), max(zs)


def accessory_positions(candidates, primary, primary_profile, factors):
    blocked = []
    for (x, z), opening in primary:
        shape = list(opening)
        if primary_profile:
            sx, _, sz = factors or (1, 1, 1)
            shape.extend((x + dx * sx, z + dz * sz) for dx, dz in primary_profile)
        blocked.append(rectangle_bounds(shape))
    safe = []
    gap = 0.04
    for center, outline in candidates:
        x0, x1, z0, z1 = rectangle_bounds(outline)
        if not any(x0 < b + gap and x1 > a - gap and z0 < d + gap and z1 > c - gap for a, b, c, d in blocked):
            safe.append((center, outline))
    return safe


def mount_surface(mesh, fitted, slot, tangent, upright, outward, project, surface):
    if surface is None:
        rotation = tuple(Matrix((tangent, -outward, upright)).transposed().to_euler())
        mesh.anchors.extend((tuple(project(*center)), rotation, slot) for center, _ in fitted)
        return
    for center, _ in fitted:
        point, normal = surface.evaluate(*center)
        axis = (tangent - tangent.dot(normal) * normal).normalized()
        angles = Matrix((axis, -normal, normal.cross(axis))).transposed().to_euler()
        mesh.anchors.append((tuple(point), tuple(angles), slot))


def generate_shell(source, scale, slots, profiles, settings, cutters, depsgraph, depth=WallDepth(),
                   drain_overrides=None, layouts=None, accessory_profiles=None):
    bay_width, window_width, height = (settings[key] for key in ("bay_width", "window_width", "height"))
    fit, conform = settings["fit_windows"], settings["conform_wall_parts"]
    data = source.data
    tags = data.attributes.get(FACE_ROLE)
    accessories = data.attributes.get(ACCESSORY_ROLE)
    roofs = data.attributes.get(ROOF_ROLE)
    for tag in (tags, accessories, roofs):
        if tag is not None and (tag.data_type != 'INT' or tag.domain != 'FACE'):
            raise ValueError(f"{tag.name} must be an integer face attribute")
    matrix = source.matrix_world.to_3x3()
    mirrored = matrix.determinant() < 0
    vertices = [matrix @ vertex.co * scale for vertex in data.vertices]
    material_slots = list(data.materials)
    uv_layer = data.uv_layers.active
    mesh = BuildingMesh(slots=slots, gutter_fall=settings["gutter_fall"], gutter_span=settings["gutter_span"],
                        rafter_spacing=settings["rafter_spacing"], purlin_spacing=settings["purlin_spacing"],
                        roof_bearings=settings["roof_bearings"], drain_supports=settings["drain_supports"])
    module_parts = {}
    layouts = layouts if layouts is not None else {slot: source_layout(source, slot) for slot in slots}
    accessory_profiles = accessory_profiles or {}
    budget = MAX_PART_TRIANGLES
    roof_faces, walls = [], []
    for face in data.polygons:
        indices = list(face.loop_indices)
        if mirrored:
            indices.reverse()
        vertex_ids = [data.loops[index].vertex_index for index in indices]
        points = [vertices[index] for index in vertex_ids]
        role = material_slots[face.material_index] if face.material_index < len(material_slots) else None
        source_uv = [tuple(uv_layer.uv[index].vector) for index in indices] if uv_layer else None
        if roofs is not None and roofs.data[face.index].value:
            mesh.face(points, role, source_uv, face.use_smooth)
            roof_faces.append((face.index, vertex_ids, points))
            continue
        windows = []
        supports_eave = (roofs is not None and (settings["rain_gutters"] or mesh.roof_bearings)
                         and abs(normal(points).z) < 0.35)
        if supports_eave:
            walls.append((points, windows))
        slot = tags.data[face.index].value if tags is not None else 0
        accessory_slot = accessories.data[face.index].value if accessories is not None else 0
        accessory_profile = accessory_profiles.get(accessory_slot)
        if slot not in slots and accessory_profile is None:
            mesh.face(points, role, source_uv, face.use_smooth)
            continue
        layout = layouts.get(slot, WallLayout())
        surface_mount = layout.mounting == 'SURFACE'
        outward = normal(points)
        tangent = UP.cross(outward)
        if tangent.length < 0.1:
            raise ValueError(f"Face {face.index + 1} must be a wall, not a horizontal surface")
        tangent.normalize()
        upright = outward.cross(tangent)
        origin = points[0]
        warped = any(abs(outward.dot(p - origin)) > 0.001 for p in points)
        if warped and len(points) != 4:
            raise ValueError(f"Non-planar wall face {face.index + 1} must have four corners")
        plane = [tuple(Vector((tangent.dot(p - origin), upright.dot(p - origin)))) for p in points]
        original_corners = dict(zip(plane, points))
        boundary = footprint(plane, f"Wall face {face.index + 1}", 0.001, 0.001)

        def project(x, z, inset=0):
            if inset == 0 and (x, z) in original_corners:
                return original_corners[x, z]
            return tuple(origin + x * tangent + z * upright - inset * outward)

        factors = None
        fitted = []
        if slot in slots:
            profile = profiles.get(slot)
            if not profile:
                x, z = window_width / 2, height * 0.245
                profile = [(-x, -z), (x, -z), (x, z), (-x, z)]
            if fit and not surface_mount:
                x0, x1, z0, z1 = rectangle_bounds(boundary)
                width = min(window_width, x1 - x0 - 0.16)
                aperture_height = min(height * 0.49, z1 - z0 - 0.16)
                if width >= 0.1 and aperture_height >= 0.1:
                    profile, factors = fit_profile(profile, width, aperture_height)
                else:
                    profile = None
            if profile:
                fitted = list(openings_for_face(boundary, profile, bay_width, height, layout, face.index))
        extras = []
        if accessory_profile is not None:
            candidates = list(openings_for_face(boundary, accessory_profile, bay_width, height,
                                               layouts.get(accessory_slot, WallLayout()), face.index))
            extras = accessory_positions(candidates, fitted, accessory_profiles.get(slot), factors)
            mesh.accessory_conflicts += len(candidates) - len(extras)
        if not fitted or surface_mount:
            mesh.face(points, role, source_uv, face.use_smooth)
        if not fitted and not extras:
            continue
        surface = QuadSurface(plane, points, f"Wall face {face.index + 1}") if warped else None
        if extras:
            mount_surface(mesh, extras, accessory_slot, tangent, upright, outward, project, surface)
        if surface_mount and fitted:
            mount_surface(mesh, fitted, slot, tangent, upright, outward, project, surface)
        if supports_eave and settings["rain_gutters"]:
            wall_point = surface.project if warped else project
            windows.extend([Vector(wall_point(*p)) for p in opening] for _, opening in (*fitted, *extras))
        if fitted and not surface_mount and warped:
            if slot in cutters:
                mesh.cuts.append(WallCut([(x, 0, z) for x, z in boundary],
                                         [(x, depth.thickness, z) for x, z in boundary], role, slot,
                                         [((x, depth.setback, z), (0, 0, 0), factors) for (x, z), _ in fitted],
                                         surface))
            else:
                curved_wall(mesh, boundary, fitted, surface, role, depth.setback)
            if conform:
                if slot not in module_parts:
                    module_parts[slot] = list(collection_parts(slots[slot], scale, depsgraph))
                    if not module_parts[slot]:
                        raise ValueError(f"Conforming window slot {slot} requires mesh components")
                for center, _ in fitted:
                    budget = conform_module(mesh, module_parts[slot], center, surface, factors, budget,
                                            depth.setback)
            else:
                for center, _ in fitted:
                    point, surface_normal = surface.evaluate(*center)
                    axis = (tangent - tangent.dot(surface_normal) * surface_normal).normalized()
                    vertical = surface_normal.cross(axis)
                    angles = Matrix((axis, -surface_normal, vertical)).transposed().to_euler()
                    if factors is not None:
                        mesh.anchor_scales[len(mesh.anchors)] = factors
                    mesh.anchors.append((tuple(point - depth.setback * surface_normal), tuple(angles), slot))
        elif fitted and not surface_mount:
            rotation = tuple(Matrix((tangent, -outward, upright)).transposed().to_euler())
            add_opening(mesh, boundary, fitted, project, role, rotation, slot, factors, slot in cutters, depth)
        if len(mesh.anchors) > MAX_ANCHORS:
            raise ValueError("Increase the wall spacing or split the shell into separate buildings")
    if roof_faces:
        edge_ids = ({frozenset(edge.vertices): (edge.index, edge.vertices[0]) for edge in data.edges}
                    if settings["rain_gutters"] else {})
        dress_authored_roof(mesh, roof_faces, walls, edge_ids, slots, settings, drain_overrides or {})
    return mesh
