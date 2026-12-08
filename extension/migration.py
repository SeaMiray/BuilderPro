"""Map Auto-Building shell material IDs to BuilderPro face attributes."""

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field, replace
from math import isclose, isfinite

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty
from mathutils import Matrix, Vector
from mathutils.geometry import normal

from . import facade_kits, modules, wall_roles
from .cutters import WallDepth, marker_faces, validated_solid, wall_cutter
from .edge_modules import EDGE_MODULE, EDGE_REVIEW
from .foundations import FOUNDATION_BASIS, FOUNDATION_EDGE, plan_foundation
from .geometry import segments
from .interior_sections import shared_section
from .interiors import FLOOR_GUIDE
from .legacy_interiors import InteriorMigration, capture_interiors
from .legacy_supports import capture_supports
from .partitions import PARTITION_DIMENSIONS, PARTITION_GUIDE, SOLID
from .shell import FACE_ROLE, ROOF_ROLE
from .supports import POST, SUPPORT_EDGE, SUPPORT_SIZE
from .wall_layout import WallLayout, layout_key
from .warping import collection_parts, wall_collection_transform


WALL_IDS = {f"ID_Wall{letter}": index for index, letter in enumerate("ABCDEFGH", 1)}
ROOF_IDS = {"ID_RoofFlat", "ID_RoofSlope"}
PLAIN_IDS = {"ID_EmptyWallA", "ID_EmptyWallB"}
REVIEW_IDS = {"ID_Boolean", "ID_None"}
KNOWN_IDS = WALL_IDS.keys() | ROOF_IDS | PLAIN_IDS | REVIEW_IDS
LEGACY_LAYOUT_FIELDS = {"Density", "Seed", "Offset X", "Offset Y", "Offset", "Offset Random", "Deform",
                        "Center Origin", "Snapping (Center, Bottom, Top, Left, Right)", "Use Boolean ?"}
LEGACY_GROUND_FIELDS = {"Ground Extrusion", "Ground Width", "Ground Z_Offset"}
FINISH_INPUTS = {'Shader Empty Wall A': 'BASE_A', 'Shader Empty Wall B': 'BASE_B',
                 'Shader RoofFlat': 'ROOF_FLAT', 'Shader RoofSlope': 'ROOF_SLOPE'}
WALL_ROLES_BY_ID = {name: f'WALL_{name[-1]}' for name in WALL_IDS}
PLAIN_ROLES_BY_ID = {'ID_EmptyWallA': 'BASE_A', 'ID_EmptyWallB': 'BASE_B'}
ROOF_ROLES_BY_ID = {'ID_RoofFlat': 'ROOF_FLAT', 'ID_RoofSlope': 'ROOF_SLOPE'}
UP = Vector((0, 0, 1))
EDGE_MAPPING_INPUT = "Ledge/Pillar/Crease Mapping"
MAPPED_EDGE_WEIGHT = "builderpro_legacy_edge_weight"
LEGACY_EDGE_SLOTS = {"HORIZONTAL": (9, 49, 52, 53), "VERTICAL": (10, 50, 54, 55), "TOP": (51, 56)}


def auto_building_modifier(obj):
    if obj.type != 'MESH':
        return None
    for modifier in obj.modifiers:
        if modifier.type != 'NODES' or modifier.node_group is None:
            continue
        names = {socket.name for socket in modifier.node_group.interface.items_tree
                 if socket.item_type == 'SOCKET' and socket.in_out == 'INPUT'}
        if {"ID_WallA", *ROOF_IDS} <= names:
            return modifier
    return None


def read_inputs(modifier):
    materials = defaultdict(set)
    wall_inputs = defaultdict(dict)
    wall_collections = {}
    ground = {}
    finishes = {}
    bound = set()
    seed = 0
    for socket in modifier.node_group.interface.items_tree:
        if socket.item_type != 'SOCKET' or socket.in_out != 'INPUT':
            continue
        words = " ".join(socket.name.split()).split(" ", 2)
        slot = WALL_IDS.get(f"ID_Wall{words[1]}") if len(words) >= 2 and words[0] == "Wall" else None
        field = words[2] if slot is not None and len(words) == 3 else None
        wall_collection = slot is not None and field in (None, "Collection") and socket.socket_type == 'NodeSocketCollection'
        if (not wall_collection and field not in LEGACY_LAYOUT_FIELDS and socket.name not in KNOWN_IDS
                and socket.name not in LEGACY_GROUND_FIELDS and socket.name not in FINISH_INPUTS
                and socket.name != "Master Seed"):
            continue
        values = modifier.properties.inputs.get(socket.identifier)
        value = values.get("value", socket.default_value) if values is not None else socket.default_value
        if wall_collection and isinstance(value, bpy.types.Collection):
            wall_collections[slot] = value
        elif socket.name in LEGACY_GROUND_FIELDS:
            constant = values is None or values.get("type") != 2
            ground[socket.name] = float(value) if constant and isinstance(value, (int, float)) and isfinite(value) else None
        elif socket.name == "Master Seed" and isinstance(value, int):
            seed = max(0, min(value, 2**31 - 1))
        elif socket.name in FINISH_INPUTS:
            if isinstance(value, bpy.types.Material) and wall_roles.material_role(value) is None:
                finishes[FINISH_INPUTS[socket.name]] = value
        elif isinstance(value, bpy.types.Material):
            materials[value].add(socket.name)
            bound.add(socket.name)
        elif field in LEGACY_LAYOUT_FIELDS and isinstance(value, (bool, int, float)):
            wall_inputs[slot][field] = value
    return materials, bound, seed, wall_inputs, ground, wall_collections, finishes


def legacy_opening(collection, marker, depsgraph, scale):
    if collection is None or marker is None:
        return None, False
    candidates, review = [], False
    _, transform = wall_collection_transform(collection, wall_roles.WALL_AXIS_TRANSFORM, depsgraph)
    for part in collection_parts(collection, scale, depsgraph, transform):
        vertices, faces = marker_faces((part,), marker)
        if not faces:
            continue
        try:
            validated_solid(vertices, faces, "Legacy opening marker")
        except ValueError:
            review = True
            continue
        bounds = [(min(p[axis] for p in vertices), max(p[axis] for p in vertices)) for axis in (0, 2)]
        width, height = (high - low for low, high in bounds)
        if min(width, height) < 0.01 or max(width, height) > 20:
            review = True
            continue
        candidates.append((width, height))
        review |= any(all(abs(p[axis] - end) > 0.001 for end in limit)
                      for p in vertices for axis, limit in zip((0, 2), bounds))
    if not candidates:
        return None, review
    size = max(candidates, key=lambda pair: pair[0] * pair[1])
    review |= any(not all(isclose(a, b, abs_tol=0.001) for a, b in zip(pair, size)) for pair in candidates)
    return size, review


def reuse_legacy_wall_kit(shell, slot, collection, marker, scale, depsgraph):
    from .wall_layout import source_layout

    _, transform = wall_collection_transform(collection, wall_roles.WALL_AXIS_TRANSFORM, depsgraph)
    parts = list(collection_parts(collection, scale, depsgraph, transform))
    visible = list(modules.visible_points(parts, marker))
    if not visible:
        raise ValueError('No display mesh outside the opening marker')
    modules.bounds_profile(visible, 1)
    layout = source_layout(shell, slot)
    vertices, faces = marker_faces(parts, marker) if marker is not None else ([], [])
    review = ''
    if layout.mounting == 'OPENING':
        try:
            if not faces:
                raise ValueError('No faces marked as an opening cutter')
            wall_cutter(vertices, faces, slot, WallDepth())
        except ValueError as error:
            review = f'{error}; imported for surface mounting'
            layout = replace(layout, mounting='SURFACE')
    shell[modules.collection_key(slot)] = collection
    shell[wall_roles.wall_axes_key(slot)] = 'AUTO_BUILDING'
    shell[wall_roles.wall_origin_key(slot)] = 'MODULE'
    if faces:
        shell[modules.cutter_material_key(slot)] = marker
    if layout.mounting == 'OPENING' and layout.opening_width:
        layout = replace(layout, fit_size=True)
    shell[layout_key(slot)] = asdict(layout)
    return review


def unconverted_collections(modifier, wall_collections):
    review = {}
    for socket in modifier.node_group.interface.items_tree:
        if socket.item_type != 'SOCKET' or socket.in_out != 'INPUT' or socket.socket_type != 'NodeSocketCollection':
            continue
        words = " ".join(socket.name.split()).split(" ", 2)
        wall = len(words) >= 2 and words[0] == 'Wall' and WALL_IDS.get(f'ID_Wall{words[1]}') in wall_collections
        if wall or socket.name in ('Support Pillars', 'Interior Dressing'):
            continue
        inputs = modifier.properties.inputs.get(socket.identifier)
        value = inputs.get('value', socket.default_value) if inputs is not None else socket.default_value
        if isinstance(value, bpy.types.Collection):
            review[socket.name] = f'{value.name}: assign this collection to a compatible BuilderPro slot after review'
    return review


def opening_axis_scales(matrix, old, wall_slots):
    normal_matrix = matrix.inverted_safe().transposed()
    sizes = defaultdict(list)
    for face, slot in zip(old.polygons, wall_slots):
        if not slot:
            continue
        tangent = UP.cross(face.normal).normalized()
        vertical = face.normal.cross(tangent).normalized()
        normal = (normal_matrix @ face.normal).normalized()
        new_x = UP.cross(normal).normalized()
        new_z = normal.cross(new_x)
        a, b = matrix @ tangent, matrix @ vertical
        if min(a.length, b.length) < 1e-6 or abs(a.dot(new_z)) > 1e-5 or abs(b.dot(new_x)) > 1e-5:
            sizes[slot].append(None)
        else:
            sizes[slot].append((abs(a.dot(new_x)), abs(b.dot(new_z))))
    return {slot: first for slot, (first, *rest) in sizes.items() if first is not None
            and all(pair is not None and all(isclose(a, b, abs_tol=1e-5) for a, b in zip(pair, first))
                    for pair in rest)}


def migrate_layouts(shell, matrix, scene_scale, slots, wall_inputs, wall_collections, marker, depsgraph, keep_layout,
                    opening_scales):
    axes = tuple(matrix.col)
    lengths = [axis.length for axis in axes]
    uniform = all(isclose(size, lengths[0], abs_tol=1e-6) for size in lengths) and all(
        abs(a.dot(b)) < 1e-6 for i, a in enumerate(axes) for b in axes[i + 1:])
    factor = scene_scale * (lengths[0] if uniform else 1)
    review, converted, opening_review = [], [], []
    for slot in sorted(slots):
        values = wall_inputs.get(slot, {})
        snap = values.get("Snapping (Center, Bottom, Top, Left, Right)", 0)
        coverage = values.get("Density", 1)
        x = values.get("Offset X", 0) * factor
        z = values.get("Offset Y", 0) * factor
        layout = WallLayout(pattern='SINGLE', vertical={1: 'BOTTOM', 2: 'TOP'}.get(snap, 'CENTER'),
                            horizontal={3: 'LEFT', 4: 'RIGHT'}.get(snap, 'CENTER'),
                            coverage=max(0, min(coverage, 1)), offset_x=x, offset_z=z,
                            seed=max(0, min(int(values.get("Seed", 0)), 2**31 - 1)))
        try:
            size, needs_review = legacy_opening(wall_collections.get(slot), marker, depsgraph, scene_scale)
        except ValueError:
            size, needs_review = None, True
        if not keep_layout:
            layout = WallLayout()
        if "Use Boolean ?" in values and not values["Use Boolean ?"]:
            layout = replace(layout, mounting='SURFACE')
        if size is not None:
            sx, sz = opening_scales.get(slot, (1, 1))
            width, height = size[0] * sx, size[1] * sz
            if max(width, height) > 20:
                width, height = size
                needs_review = True
            layout = replace(layout, opening_width=width, opening_height=height)
            converted.append(slot)
        if needs_review or (size is not None and slot not in opening_scales):
            opening_review.append(slot)
        shell[layout_key(slot)] = asdict(layout)
        if keep_layout and (coverage != layout.coverage or snap not in (0, 1, 2, 3, 4) or values.get("Offset", 0)
                or values.get("Offset Random", 0) or values.get("Deform", False) or values.get("Center Origin", False)
                or ((x or z) and (not uniform or matrix.determinant() < 0))):
            review.append(slot)
    return review, converted, opening_review


def material_id(data, by_material, bound):
    if data is None:
        return None
    matches = by_material.get(data, ())
    if len(matches) == 1:
        return next(iter(matches))
    if matches:
        return None
    name = data.name.partition('.')[0]
    return name if name in KNOWN_IDS and name not in bound else None


def crease_mapping(modifier):
    for socket in modifier.node_group.interface.items_tree:
        if socket.item_type == 'SOCKET' and socket.in_out == 'INPUT' and socket.name == EDGE_MAPPING_INPUT:
            values = modifier.properties.inputs.get(socket.identifier)
            if values is not None and values.get("type") == 2:
                return values.get("attribute_name", "")
            break
    return ""


def edge_weights(mesh, name):
    layer = mesh.attributes.get(name)
    if layer is None or layer.domain != 'EDGE' or layer.data_type != 'FLOAT':
        return {}
    return {frozenset(edge.vertices): item.value for edge, item in zip(mesh.edges, layer.data) if item.value}


def crease_slot(family, value):
    if not 0 < value <= 1 or family is None:
        return 0
    if family == "TOP":
        return LEGACY_EDGE_SLOTS[family][value > 0.50]
    band = (0 if value < 0.25 else 1) if value <= 0.50 else (2 if value < 0.75 else 3)
    return LEGACY_EDGE_SLOTS[family][band]


def candidate_family(direction, adjacent):
    if len(adjacent) != 2 or direction.length < 1e-6:
        return None
    z = abs(direction.normalized().z)
    (first, first_normal), (second, second_normal) = adjacent
    wall_ids = WALL_IDS.keys() | PLAIN_IDS
    if (first in ROOF_IDS and second in wall_ids) or (second in ROOF_IDS and first in wall_ids):
        if z < 0.75:
            return "TOP"
    elif first in wall_ids and second in wall_ids:
        if z <= 0.10 and first != second:
            return "HORIZONTAL"
        if z >= 0.985 and first_normal.dot(second_normal) < 0.95:
            return "VERTICAL"
    return None


def copy_edge_assignments(old, data, modifier, face_ids, convert, matrix):
    native = edge_weights(old, "crease_edge")
    name = crease_mapping(modifier)
    mapped = native if name == "crease_edge" else edge_weights(old, name) if name else {}
    if not native and not mapped:
        return 0, []
    keys = [frozenset(edge.vertices) for edge in data.edges]
    for layer_name, weights in (("crease_edge", native), (MAPPED_EDGE_WEIGHT, mapped if name != "crease_edge" else {})):
        if weights:
            data.attributes.new(layer_name, 'FLOAT', 'EDGE').data.foreach_set(
                "value", [weights.get(key, 0.0) for key in keys])

    adjacent = defaultdict(list)
    if convert and mapped:
        normal_matrix = matrix.inverted_safe().transposed()
        for face, tag in zip(old.polygons, face_ids):
            face_normal = (normal_matrix @ face.normal).normalized()
            for pair in face.edge_keys:
                key = frozenset(pair)
                if key in mapped:
                    adjacent[key].append((tag, face_normal))
    slots, review = [], []
    for i, (edge, key) in enumerate(zip(data.edges, keys), 1):
        slot = 0
        if convert and key in mapped:
            a, b = edge.vertices
            direction = matrix @ (old.vertices[b].co - old.vertices[a].co)
            slot = crease_slot(candidate_family(direction, adjacent[key]), mapped[key])
        slots.append(slot)
        if not slot and (key in native or key in mapped):
            review.append(i)
    count = sum(slot != 0 for slot in slots)
    if count:
        data.attributes.new(EDGE_MODULE, 'INT', 'EDGE').data.foreach_set("value", slots)
    if review:
        needs_review = set(review)
        data.attributes.new(EDGE_REVIEW, 'INT', 'EDGE').data.foreach_set(
            "value", [int(index in needs_review) for index in range(1, len(keys) + 1)])
    return count, review


@dataclass
class GroundMigration:
    shift: Vector = field(default_factory=lambda: Vector((0, 0, 0)))
    review: list = field(default_factory=list)
    settings: dict = field(default_factory=dict)
    boundary: set = field(default_factory=set)
    basis: Matrix | None = None


def migrate_ground(vertices, faces, edges, matrix, scene_scale, ground):
    result = GroundMigration(matrix @ Vector((0, 0, ground.get("Ground Z_Offset") or 0)),
                             [f"Review nonconstant {key}" for key, value in ground.items() if value is None])
    depth = ground.get("Ground Extrusion")
    if depth is None:
        return result
    if depth <= 0:
        result.settings["foundation"] = 0
        return result
    axis_x, axis_y, axis_z = matrix.col
    if (abs(axis_x.normalized().z) > 1e-5 or abs(axis_y.normalized().z) > 1e-5
            or axis_z.normalized().z < 1 - 1e-7):
        result.review.append("Foundation needs level source axes")
        return result

    horizontal = min(axis_x.length, axis_y.length)
    width = (ground.get("Ground Width") or 0) * horizontal * scene_scale
    depth = depth * axis_z.length * scene_scale
    if width and (not isclose(axis_x.length, axis_y.length, rel_tol=1e-6)
                  or abs(axis_x.normalized().dot(axis_y.normalized())) > 1e-6):
        result.basis = matrix.to_2x2() * (1 / horizontal)
    limits = bpy.ops.builderpro.generate.get_rna_type().properties
    for key, value in (("foundation", depth), ("foundation_projection", width)):
        limit = limits[key]
        result.settings[key] = min(limit.hard_max, max(limit.hard_min, value))
        if result.settings[key] != value:
            result.review.append(f"{limit.name} limited to {result.settings[key]:g}")

    coords = [point * scene_scale for point in vertices]
    z = min(coords[i].z for face in faces for i in face)
    bases = [face for face in faces if all(abs(coords[i].z - z) <= 0.001 for i in face)
             and normal([coords[i] for i in face]).z < -0.99]
    if not bases:
        result.review.append("Select the closed foundation boundary at the wall base")
        return result
    usage = Counter(tuple(sorted(pair)) for face in bases for pair in segments(face))
    boundary = {pair for pair, count in usage.items() if count == 1}
    projection = result.settings["foundation_projection"]
    try:
        if not boundary or any(count > 2 for count in usage.values()):
            raise ValueError("The underside has overlapping faces")
        plan_foundation([(coords[a], coords[b]) for a, b in sorted(boundary)], projection, result.basis)
    except ValueError:
        try:
            loops = shared_section([[[tuple(coords[i].xy) for i in face]] for face in bases], z, union=True,
                                   label="Foundation")
            if not loops:
                raise ValueError("Select the closed foundation boundary at the wall base")
            plan_foundation([(Vector((*a, z)), Vector((*b, z))) for loop in loops for a, b in segments(loop)],
                            projection, result.basis)
        except ValueError as error:
            result.review.append(str(error))
            return result
        boundary = append_ground_edges(vertices, edges, coords, loops, z, scene_scale)
    result.boundary = boundary
    return result


def append_ground_edges(vertices, edges, coords, loops, z, scene_scale):
    sections = {(round(p.x, 6), round(p.y, 6)): i for i, p in enumerate(coords) if abs(p.z - z) <= 1e-6}
    boundary = set()
    for loop in loops:
        indices = []
        for x, y in loop:
            index = sections.setdefault((round(x, 6), round(y, 6)), len(vertices))
            if index == len(vertices):
                vertices.append(Vector((x, y, z)) / scene_scale)
            indices.append(index)
        boundary.update(tuple(sorted(pair)) for pair in segments(indices))
    edges.extend(sorted(boundary - {tuple(sorted(pair)) for pair in edges}))
    return boundary


def copy_shell(original, modifier, collection, scene_scale, keep_layout, convert_edges, convert_foundation,
               support_guides, support_review, convert_openings, interior, depsgraph, reuse_wall_kits):
    from . import material

    old = original.data
    if not old.polygons:
        raise ValueError(f"{original.name}: source mesh has no faces")
    matrix = original.matrix_world.to_3x3()
    mirrored = matrix.determinant() < 0
    by_material, bound, seed, wall_inputs, ground, wall_collections, finish_inputs = read_inputs(modifier)
    known = [material_id(slot.material, by_material, bound) for slot in original.material_slots]
    vertices = [matrix @ vertex.co for vertex in old.vertices]
    faces = [list(face.vertices)[::-1] if mirrored else list(face.vertices) for face in old.polygons]
    edges = [tuple(edge.vertices) for edge in old.edges]
    data = bpy.data.meshes.new(f"{original.name} · BuilderPro shell")
    shell = None
    try:
        foundation = (migrate_ground(vertices, faces, edges, matrix, scene_scale, ground)
                      if convert_foundation and ground else GroundMigration())
        support_sizes = {}
        for bottom, top, size in support_guides:
            pair = (len(vertices), len(vertices) + 1)
            vertices.extend((Vector(bottom) - foundation.shift, Vector(top) - foundation.shift))
            edges.append(pair)
            support_sizes[pair] = size
        floor_edges = set()
        for height, outlines in interior.levels:
            for outline in outlines:
                start = len(vertices)
                vertices.extend(Vector((x, y, height)) / scene_scale - foundation.shift for x, y in outline)
                region_edges = [tuple(sorted(pair)) for pair in segments(list(range(start, len(vertices))))]
                edges.extend(region_edges)
                floor_edges.update(region_edges)
        partition_edges = {}
        for guide in interior.partitions:
            pair = (len(vertices), len(vertices) + 1)
            vertices.extend(point / scene_scale - foundation.shift for point in (guide.start, guide.end))
            edges.append(pair)
            partition_edges[pair] = (guide.thickness / scene_scale, guide.height / scene_scale, 0)
        data.from_pydata(vertices, edges, faces)
        data.update()
        walls, roofs, finishes, face_ids, roles = [], [], [], [], []
        review = []
        for original_face, face in zip(old.polygons, data.polygons):
            tag = known[original_face.material_index] if original_face.material_index < len(known) else None
            face_ids.append(tag)
            wall = WALL_IDS.get(tag, 0) if abs(face.normal.z) < 0.995 else 0
            roof = int(tag in ROOF_IDS and abs(face.normal.z) >= 0.10)
            if not wall and not roof and tag not in PLAIN_IDS:
                review.append(face.index + 1)
            walls.append(wall)
            roofs.append(roof)
            finishes.append("Roof" if roof else "Foundation" if face.normal.z < -0.85 else "Wall")
            roles.append(WALL_ROLES_BY_ID.get(tag) if wall else ROOF_ROLES_BY_ID.get(tag) if roof else PLAIN_ROLES_BY_ID.get(tag))
            face.use_smooth = original_face.use_smooth
        for name, values in ((FACE_ROLE, walls), (ROOF_ROLE, roofs)):
            data.attributes.new(name, 'INT', 'FACE').data.foreach_set("value", values)
        edge_count, edge_review = copy_edge_assignments(old, data, modifier, face_ids, convert_edges, matrix)
        if foundation.boundary:
            data.attributes.new(FOUNDATION_EDGE, 'INT', 'EDGE').data.foreach_set(
                "value", [int(edge.key in foundation.boundary) for edge in data.edges])
        if support_sizes:
            data.attributes.new(SUPPORT_EDGE, 'INT', 'EDGE').data.foreach_set(
                "value", [POST if edge.key in support_sizes else 0 for edge in data.edges])
            data.attributes.new(SUPPORT_SIZE, 'FLOAT_VECTOR', 'EDGE').data.foreach_set(
                "vector", [value for edge in data.edges for value in support_sizes.get(edge.key, (0, 0, 0))])
        if floor_edges:
            data.attributes.new(FLOOR_GUIDE, 'INT', 'EDGE').data.foreach_set(
                "value", [int(edge.key in floor_edges) for edge in data.edges])
        if partition_edges:
            data.attributes.new(PARTITION_GUIDE, 'INT', 'EDGE').data.foreach_set(
                "value", [SOLID if edge.key in partition_edges else 0 for edge in data.edges])
            data.attributes.new(PARTITION_DIMENSIONS, 'FLOAT_VECTOR', 'EDGE').data.foreach_set(
                "vector", [v for edge in data.edges for v in partition_edges.get(edge.key, (0, 0, 0))])
        palette = {name: index for index, name in enumerate(dict.fromkeys(finishes))}
        for name in palette:
            data.materials.append(material(name))
        data.polygons.foreach_set("material_index", [wall_roles.material_index(data, role) if role else palette[name]
                                                    for role, name in zip(roles, finishes)])
        loop_ids = [index for face in old.polygons for index in (
            reversed(face.loop_indices) if mirrored else face.loop_indices)]
        for layer in old.uv_layers:
            uv = data.uv_layers.new(name=layer.name, do_init=False)
            uv.uv.foreach_set("vector", [value for index in loop_ids for value in layer.uv[index].vector])
            if layer == old.uv_layers.active:
                data.uv_layers.active = uv
        shell = bpy.data.objects.new(data.name, data)
        collection.objects.link(shell)
        shell.location = original.matrix_world.translation + foundation.shift
        shell.display_type = 'WIRE'
        shell.hide_render = True
        for role, finish in finish_inputs.items():
            if material_id(finish, by_material, bound) is None:
                shell[wall_roles.finish_key(role)] = finish
        counts = Counter(wall for wall in walls if wall)
        shell["builderpro_migration"] = {"source_name": original.name, "wall_faces": sum(counts.values()),
                                          "roof_faces": sum(roofs), "review_faces": len(review)}
        if review:
            shell["builderpro_migration"]["review_face_numbers"] = review
        if edge_review:
            shell["builderpro_migration"]["review_edge_numbers"] = edge_review
        if edge_count:
            shell["builderpro_migration"]["classified_edges"] = edge_count
        if foundation.review:
            shell["builderpro_migration"]["foundation_review"] = foundation.review
        if foundation.basis is not None:
            shell[FOUNDATION_BASIS] = tuple(value for row in foundation.basis for value in row)
        if support_guides:
            shell["builderpro_migration"]["converted_supports"] = len(support_guides)
        if support_review:
            shell["builderpro_migration"]["support_review"] = support_review
        if interior.levels:
            shell["builderpro_migration"]["converted_floor_levels"] = len(interior.levels)
        if partition_edges:
            shell["builderpro_migration"]["converted_partitions"] = len(partition_edges)
        if interior.review:
            shell["builderpro_migration"]["interior_review"] = interior.review
        if interior.dressing:
            shell["builderpro_migration"]["interior_dressing"] = True
        marker = next((mat for mat, keys in by_material.items() if "ID_Boolean" in keys), None)
        openings = []
        if counts:
            layout_review, openings, opening_review = migrate_layouts(
                shell, matrix, scene_scale, counts, wall_inputs, wall_collections if convert_openings else {},
                marker, depsgraph, keep_layout, opening_axis_scales(matrix, old, walls))
            if layout_review:
                shell["builderpro_migration"]["review_wall_slots"] = layout_review
            if openings:
                shell["builderpro_migration"]["converted_opening_slots"] = openings
            if opening_review:
                shell["builderpro_migration"]["review_opening_slots"] = opening_review
        component_review = unconverted_collections(modifier, wall_collections)
        for slot, kit in sorted(wall_collections.items()):
            label = f'Wall {chr(ord("A") + slot - 1)}'
            if slot not in counts:
                component_review[label] = f'{kit.name}: no source wall uses this role'
                continue
            if reuse_wall_kits:
                try:
                    reason = reuse_legacy_wall_kit(shell, slot, kit, marker, scene_scale, depsgraph)
                except ValueError as error:
                    reason = f'{error}; using the selected BuilderPro window kit'
                if reason:
                    component_review[label] = f'{kit.name}: {reason}'
            elif convert_openings and slot not in openings and wall_inputs.get(slot, {}).get('Use Boolean ?', True):
                component_review[label] = f'{kit.name}: no measurable opening; using the selected BuilderPro window kit'
        if component_review:
            shell['builderpro_migration']['review_components'] = component_review
        return shell, counts, seed, foundation.settings
    except Exception:
        if shell is not None:
            bpy.data.objects.remove(shell, do_unlink=True)
        bpy.data.meshes.remove(data)
        raise


class BUILDERPRO_OT_migrate_auto_building(bpy.types.Operator):
    bl_idname = "builderpro.migrate_auto_building"
    bl_label = "BuilderPro: Migrate Auto-Building"
    bl_description = "Copy selected Auto-Building base meshes and rebuild with BuilderPro components"
    bl_options = {'UNDO'}

    sash: EnumProperty(name="Window kit", items=[
        ('ALUMINUM', "Aluminum", "Use BuilderPro aluminum sashes for wall slots A–H"),
        ('TIMBER', "Timber", "Use BuilderPro timber sashes for wall slots A–H"),
    ])
    gutters: BoolProperty(name="Generate pitched-roof gutters", default=True)
    keep_layout: BoolProperty(name="Convert wall placement settings", default=True)
    convert_edges: BoolProperty(name="Classify edge assignments", default=True,
                                description="Map recognized crease values to editable BuilderPro edge slots")
    convert_foundation: BoolProperty(name="Transfer foundation and height offset", default=True,
                                     description="Use the legacy underside to place the foundation and retain its height offset")
    convert_supports: BoolProperty(name="Transfer support placements", default=True,
                                   description="Create editable support guides with interchangeable BuilderPro parts")
    convert_openings: BoolProperty(name="Transfer marked opening dimensions", default=True,
                                   description="Measure the window and door opening sizes from the original wall kits")
    reuse_wall_kits: BoolProperty(name="Reuse wall collections", default=False,
                                  description="Reference compatible source wall collections in their original coordinates")
    convert_interiors: BoolProperty(name="Transfer interior floors and partitions", default=True,
                                    description="Recover floor outlines, recognized straight partitions and furniture settings")
    hide_originals: BoolProperty(name="Hide original buildings in viewport and render", default=True)

    @classmethod
    def poll(cls, context):
        return (context.mode == 'OBJECT' and context.collection is not None and context.collection.is_editable
                and any(auto_building_modifier(obj) is not None for obj in context.selected_objects))

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=525, confirm_text="Create BuilderPro copies")

    def draw(self, context):
        self.layout.label(text="Copies geometry, UVs, edge creases and face assignments.", icon='MESH_DATA')
        for key in ("sash", "reuse_wall_kits", "keep_layout", "convert_openings", "convert_edges", "convert_foundation", "convert_supports",
                    "convert_interiors", "gutters", "hide_originals"):
            self.layout.prop(self, key)

    def execute(self, context):
        from . import BuildStage, apply_build, failed_outlets, generation_defaults

        matches = [(obj, auto_building_modifier(obj)) for obj in context.selected_objects]
        originals = [(obj, modifier) for obj, modifier in matches if modifier is not None]
        if self.hide_originals and any(not obj.is_editable for obj, _ in originals):
            self.report({'ERROR'}, "Turn off Hide original buildings to migrate linked source objects")
            return {'CANCELLED'}
        units = context.scene.unit_settings
        scale = units.scale_length if units.system != 'NONE' else 1
        sash = facade_kits.TIMBER_SASH if self.sash == 'TIMBER' else facade_kits.ALUMINUM_SASH
        stage = BuildStage()
        defaults = generation_defaults()
        staged, builds, results = [], [], []
        complete = False
        try:
            context.view_layer.update()
            for original, modifier in originals:
                guides, support_review = [], []
                if self.convert_supports:
                    guides, support_review = capture_supports(context, original, modifier, scale, self.convert_foundation)
                interior = (capture_interiors(context, original, modifier, scale, self.convert_foundation)
                            if self.convert_interiors else InteriorMigration())
                shell, counts, seed, foundation = copy_shell(original, modifier, context.collection, scale,
                                                             self.keep_layout, self.convert_edges, self.convert_foundation,
                                                             guides, support_review, self.convert_openings, interior,
                                                             context.evaluated_depsgraph_get(), self.reuse_wall_kits)
                staged.append((original, shell))
                if counts:
                    kit = facade_kits.collection_for(sash, scale)
                    for slot in counts:
                        if modules.collection_key(slot) not in shell:
                            shell[modules.collection_key(slot)] = kit
                settings = defaults | foundation | interior.settings
                settings.update(fit_windows=True, seed=seed, rain_gutters=self.gutters)
                builds.append((shell, settings))
            context.view_layer.update()
            prepared = [(shell, settings, stage.prepare(context, shell, None, settings)) for shell, settings in builds]
            for shell, settings, data in prepared:
                results.append(apply_build(context.collection, shell, settings, data))
                results[-1].name = f"{shell['builderpro_migration']['source_name']} · BuilderPro"
            complete = True
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        finally:
            if not complete:
                for obj in results:
                    bpy.data.objects.remove(obj, do_unlink=True)
                for _, shell in staged:
                    mesh = shell.data
                    bpy.data.objects.remove(shell, do_unlink=True)
                    bpy.data.meshes.remove(mesh)
            stage.clean()
        review = layout_review = edge_review = edge_count = foundation_review = 0
        supports = support_review = opening_review = 0
        floor_levels = partition_count = interior_review = component_review = 0
        for original, shell in staged:
            original.select_set(False)
            if self.hide_originals:
                original.hide_set(True)
                original.hide_render = True
            shell.hide_set(True)
            review += shell["builderpro_migration"]["review_faces"]
            layout_review += len(shell["builderpro_migration"].get("review_wall_slots", ()))
            edge_review += len(shell["builderpro_migration"].get("review_edge_numbers", ()))
            edge_count += shell["builderpro_migration"].get("classified_edges", 0)
            foundation_review += bool(shell["builderpro_migration"].get("foundation_review"))
            supports += shell["builderpro_migration"].get("converted_supports", 0)
            support_review += bool(shell["builderpro_migration"].get("support_review"))
            opening_review += len(shell["builderpro_migration"].get("review_opening_slots", ()))
            floor_levels += shell["builderpro_migration"].get("converted_floor_levels", 0)
            partition_count += shell["builderpro_migration"].get("converted_partitions", 0)
            interior_review += bool(shell["builderpro_migration"].get("interior_review"))
            component_review += len(shell['builderpro_migration'].get('review_components', {}))
        for obj in results:
            obj.select_set(True)
        context.view_layer.objects.active = results[0]
        warnings = sum(failed_outlets(obj.data) for obj in results)
        self.report({'WARNING'} if any((review, layout_review, edge_review, foundation_review, support_review,
                                        opening_review, interior_review, component_review, warnings)) else {'INFO'},
                    f"Migrated {len(results)} buildings · {edge_count} edges, {supports} supports, {floor_levels} floors, "
                    f"{partition_count} partitions · review {review} faces, "
                    f"{layout_review} wall slots, {edge_review} creased edges, {foundation_review} foundations, "
                    f"{support_review} support layouts, {opening_review} opening sizes, {interior_review} interiors, "
                    f"{component_review} collection assignments, {warnings} drains")
        return {'FINISHED'}


class BUILDERPRO_OT_review_edges(bpy.types.Operator):
    bl_idname = "builderpro.review_migrated_edges"
    bl_label = "BuilderPro: Select Migrated Edges to Review"
    bl_description = "Open the source shell and select unresolved edge assignments"
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        from .wall_layout import source_object

        source = source_object(context)
        return (context.mode == 'OBJECT' and isinstance(source, bpy.types.Object) and source.type == 'MESH'
                and source.is_editable and source.name in context.view_layer.objects
                and EDGE_REVIEW in source.data.attributes)

    def execute(self, context):
        from . import select
        from .wall_layout import source_object

        source = source_object(context)
        review = source.data.attributes[EDGE_REVIEW]
        if review.domain != 'EDGE' or review.data_type != 'INT':
            self.report({'ERROR'}, "The migration review attribute must be an integer edge attribute")
            return {'CANCELLED'}
        if not any(item.value for item in review.data):
            self.report({'INFO'}, "All edge assignments have been reviewed")
            return {'CANCELLED'}
        was_hidden = source.hide_get()
        source.hide_set(False)
        if not source.visible_get():
            source.hide_set(was_hidden)
            self.report({'ERROR'}, "Show the source collection in this view layer to review its edges")
            return {'CANCELLED'}
        select(context, source)
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_mode(type='EDGE')
        bpy.ops.mesh.select_all(action='DESELECT')
        mesh = bmesh.from_edit_mesh(source.data)
        layer = mesh.edges.layers.int[EDGE_REVIEW]
        selected = 0
        for edge in mesh.edges:
            if edge[layer] and not edge.hide:
                edge.select_set(True)
                selected += 1
        mesh.select_flush_mode()
        bmesh.update_edit_mesh(source.data, loop_triangles=False, destructive=False)
        if selected:
            self.report({'INFO'}, f"Selected {selected} migrated edges for review")
        else:
            self.report({'INFO'}, "The edges to review are hidden in the source mesh")
        return {'FINISHED'}
