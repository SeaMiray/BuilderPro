"""Map openings and modular mesh components onto convex, warped wall quads."""

from math import ceil

from mathutils import Matrix, Vector
from mathutils.geometry import tessellate_polygon

from .geometry import cut_panel, inside_loop, placement_grid, recess, segments


WALL_STEP = 0.24
MAX_PART_TRIANGLES = 600_000


def det(a, b):
    return a.x * b.y - a.y * b.x


class QuadSurface:
    def __init__(self, plane, corners, label):
        xy = [Vector(point) for point in plane]
        vec = [b - a for a, b in segments(xy)]
        if any(det(vec[i - 1], vec[i]) <= 1e-6 for i in range(4)):
            raise ValueError(f"{label} needs a convex projected outline to conform modules")
        self.xy, self.u, self.v, self.uv = self.coefficients(xy)
        self.xyz, self.xu, self.xv, self.xuv = self.coefficients(corners)
        self.original = dict(zip(plane, corners))

    @staticmethod
    def coefficients(corners):
        a, b, c, d = corners
        return a, b - a, d - a, a - b + c - d

    def evaluate(self, x, z):
        p = Vector((x, z)) - self.xy
        linear = det(self.u, self.v)
        u, v = det(p, self.v) / linear, det(self.u, p) / linear
        for _ in range(12):
            residual = self.u * u + self.v * v + self.uv * (u * v) - p
            if residual.length_squared < 1e-12:
                break
            du, dv = self.u + self.uv * v, self.v + self.uv * u
            jacobian = det(du, dv)
            if abs(jacobian) < 1e-8:
                break
            u -= det(residual, dv) / jacobian
            v -= det(du, residual) / jacobian
        residual = self.u * u + self.v * v + self.uv * (u * v) - p
        if residual.length_squared > 1e-8 or not (-0.75 <= u <= 1.75 and -0.75 <= v <= 1.75):
            raise ValueError("A window part extends beyond its wall patch; adjust its dimensions")
        point = self.xyz + self.xu * u + self.xv * v + self.xuv * (u * v)
        du, dv = self.xu + self.xuv * v, self.xv + self.xuv * u
        return point, du.cross(dv).normalized()

    def project(self, x, z, inset=0):
        if not inset and (x, z) in self.original:
            return self.original[x, z]
        point, outward = self.evaluate(x, z)
        return point - outward * inset

    def eval_uv(self, u, v):
        point = self.xyz + self.xu * u + self.xv * v + self.xuv * (u * v)
        du, dv = self.xu + self.xuv * v, self.xv + self.xuv * u
        return point, du.cross(dv).normalized()


def dense_loop(loop):
    points = []
    for a, b in segments(loop):
        a, b = Vector(a), Vector(b)
        count = max(1, ceil((b - a).length / WALL_STEP))
        points.extend(tuple(a.lerp(b, i / count)) for i in range(count))
    return points


def wall_uv_projection(plane, uvs):
    coords = [Vector(p) for p in plane]
    triangles = []
    for ia, ib, ic in tessellate_polygon([coords]):
        a, b, c = coords[ia], coords[ib], coords[ic]
        ab, ac = b - a, c - a
        area = det(ab, ac)
        if abs(area) > 1e-10:
            uv_a, uv_b, uv_c = map(Vector, (uvs[ia], uvs[ib], uvs[ic]))
            triangles.append((a, ab, ac, area, uv_a, uv_b - uv_a, uv_c - uv_a))
    if not triangles:
        return None

    def uv_at(x, z):
        p = Vector((x, z))
        nearest, result = float('-inf'), None
        for a, ab, ac, area, uv_a, uv_ab, uv_ac in triangles:
            delta = p - a
            u, v = det(delta, ac) / area, det(ab, delta) / area
            interior = min(u, v, 1 - u - v)
            if interior > nearest:
                nearest, result = interior, uv_a + u * uv_ab + v * uv_ac
            if interior >= -1e-6:
                break
        return tuple(result)

    return uv_at


def curved_wall(mesh, boundary, openings, surface, role, setback, uv_at=None, smooth=False, depths=None):
    loops = [dense_loop(loop) for _, loop in openings]
    xs, zs = zip(*boundary)
    constraints = [(a[0], a[1], b[0], b[1]) for loop in [boundary, *loops] for a, b in segments(loop)]

    def on_edge(x, z):
        epsilon = 2e-6
        return any(min(ax, bx) - epsilon <= x <= max(ax, bx) + epsilon
                   and min(az, bz) - epsilon <= z <= max(az, bz) + epsilon
                   and abs((bx - ax) * (z - az) - (bz - az) * (x - ax))
                   <= epsilon * (abs(bx - ax) + abs(bz - az))
                   for ax, az, bx, bz in constraints)

    interior = (point for point in placement_grid((min(xs), max(xs), min(zs), max(zs)), WALL_STEP, 0, 0)
                if inside_loop(*point, boundary) and not any(inside_loop(*point, loop) for loop in loops)
                and not on_edge(*point))
    cut_panel(mesh, boundary, loops, surface.project, role, interior=interior, uv_at=uv_at, smooth=smooth)
    for index, loop in enumerate(loops):
        recess(mesh, loop, surface.project, setback if depths is None else depths[index])


def part_transform(obj, depsgraph):
    evaluated = obj.evaluated_get(depsgraph)
    if evaluated.is_evaluated:
        return evaluated.matrix_world
    if obj.parent is None:
        return obj.matrix_basis
    if obj.parent_type != 'OBJECT':
        raise ValueError("Link the window collection to evaluate its bone or vertex parenting")
    return part_transform(obj.parent, depsgraph) @ obj.matrix_parent_inverse @ obj.matrix_basis


def collection_module_origin(collection, depsgraph):
    """Use the explicit instance origin or the location of one stable top-level member."""
    origin = collection.instance_offset.copy()
    if origin.length_squared:
        return origin
    members = set(collection.all_objects)
    root = min((obj for obj in members if obj.parent not in members), key=lambda obj: obj.name, default=None)
    return part_transform(root, depsgraph).translation if root is not None else origin


def wall_collection_transform(collection, rotation, depsgraph, use_module_origin=True):
    origin = collection_module_origin(collection, depsgraph) if use_module_origin else None
    placement = rotation @ Matrix.Translation(collection.instance_offset - origin) if origin is not None else rotation
    return origin, placement


def wall_helper_transform(obj, axes, origin, center, depsgraph):
    transform = Matrix.Translation(-center) @ axes
    if origin is None:
        return transform
    pose = part_transform(obj, depsgraph)
    # An unpositioned helper is already authored in the module's coordinate system.
    if obj.parent is not None or pose.translation.length_squared:
        pose = Matrix.Translation(-origin) @ pose
    return transform @ pose


def collection_bounds_points(collection, depsgraph, transform=None, lineage=(), *, exact=False):
    if collection in lineage:
        raise ValueError("The module collection recursively instances itself")
    origin = (transform if transform is not None else Matrix.Identity(4)) @ Matrix.Translation(-collection.instance_offset)
    for obj in collection.all_objects:
        placement = origin @ part_transform(obj, depsgraph)
        yield from object_bounds_points(obj, depsgraph, placement, (*lineage, collection), exact=exact)


def object_bounds_points(obj, depsgraph, placement, lineage, *, exact=False):
    if obj.instance_type == 'COLLECTION' and obj.instance_collection:
        yield from collection_bounds_points(obj.instance_collection, depsgraph, placement, lineage, exact=exact)
    evaluated = obj.evaluated_get(depsgraph)
    if evaluated.type == 'MESH' and len(evaluated.data.vertices):
        points = (vertex.co for vertex in evaluated.data.vertices) if exact else map(Vector, evaluated.bound_box)
        yield from (placement @ point for point in points)


def collection_parts(collection, scale, depsgraph, transform=None, lineage=()):
    if collection in lineage:
        raise ValueError("The module collection recursively instances itself")
    lineage = (*lineage, collection)
    origin = transform if transform is not None else Matrix.Identity(4)
    origin = origin @ Matrix.Translation(-collection.instance_offset)
    for obj in collection.all_objects:
        matrix = origin @ part_transform(obj, depsgraph)
        yield from object_parts(obj, scale, depsgraph, matrix, lineage)


def object_parts(obj, scale, depsgraph, matrix, lineage=()):
    if obj.instance_collection:
        yield from collection_parts(obj.instance_collection, scale, depsgraph, matrix, lineage)
    if obj.type != 'MESH':
        return
    evaluated = obj.evaluated_get(depsgraph)
    data = evaluated.data
    vertices = [matrix @ vertex.co * scale for vertex in data.vertices]
    data.calc_loop_triangles()
    uv = data.uv_layers.active
    material_slots = list(evaluated.material_slots)
    triangles = []
    mirrored = matrix.to_3x3().determinant() < 0
    for triangle in data.loop_triangles:
        corner_indices = tuple(triangle.loops)
        if mirrored:
            corner_indices = corner_indices[::-1]
        face = data.polygons[triangle.polygon_index]
        role = material_slots[face.material_index].material if face.material_index < len(material_slots) else None
        if role is not None:
            role = role.original
        triangles.append((tuple(data.loops[i].vertex_index for i in corner_indices),
                          [uv.uv[i].vector.copy() for i in corner_indices] if uv else None,
                          role, face.use_smooth))
    widest_edge = max(((vertices[edge.vertices[0]] - vertices[edge.vertices[1]]).length
                       for edge in data.edges), default=0)
    yield vertices, triangles, min(8, max(1, ceil(widest_edge / WALL_STEP)))


def conform_module(mesh, parts, center, surface, factors, budget, setback):
    sx, _, sz = factors if factors is not None else (1, 1, 1)
    for vertices, triangles, divisions in parts:
        count = len(triangles) * divisions * divisions
        if count > budget:
            raise ValueError("Split this shell or simplify the window module before conforming it")
        budget -= count
        for indices, uv, role, smooth in triangles:
            if sx*sz < 0:
                indices = indices[::-1]
                uv = uv[::-1] if uv else uv
            a, b, c = [vertices[index] for index in indices]
            mapped, texcoords = {}, {}
            for i in range(divisions + 1):
                for j in range(divisions + 1 - i):
                    u, v = i / divisions, j / divisions
                    point = a + u * (b - a) + v * (c - a)
                    mapped[i, j] = surface.project(center[0] + point.x * sx,
                                                   center[1] + point.z * sz, setback + point.y)
                    if uv:
                        texcoords[i, j] = tuple(uv[0] + u * (uv[1] - uv[0]) + v * (uv[2] - uv[0]))
            for i in range(divisions):
                for j in range(divisions - i):
                    cells = [((i, j), (i + 1, j), (i, j + 1))]
                    if i + j + 1 < divisions:
                        cells.append(((i + 1, j), (i + 1, j + 1), (i, j + 1)))
                    for cell in cells:
                        mesh.face([mapped[key] for key in cell], role,
                                  [texcoords[key] for key in cell] if uv else None, smooth)
    return budget


def tessellate_quad_module(mesh, parts, surface, inset_margin=0.0, subdivisions=0, smooth=False,
                           depth_mode='CONSTANT', setback=0.0, budget=MAX_PART_TRIANGLES, border_role="Wall"):
    """Deform and tessellate module geometry to fill any convex 4-sided wall quad (planar or warped)."""
    all_pts = [p for verts, tris, _ in parts if tris for p in verts]
    if not all_pts:
        return budget
    xs = [p.x for p in all_pts]
    zs = [p.z for p in all_pts]
    min_x, max_x = min(xs), max(xs)
    min_z, max_z = min(zs), max(zs)
    span_x = max(1e-4, max_x - min_x)
    span_z = max(1e-4, max_z - min_z)

    # Convert metric inset margin to bilinear UV inset fractions along quad edges.
    u_len = max(1e-3, (surface.xu.length + (surface.xu + surface.xuv).length) * 0.5)
    v_len = max(1e-3, (surface.xv.length + (surface.xv + surface.xuv).length) * 0.5)
    iu = min(0.42, max(0.0, inset_margin / u_len)) if inset_margin > 0 else 0.0
    iv = min(0.42, max(0.0, inset_margin / v_len)) if inset_margin > 0 else 0.0
    u_span = 1.0 - 2.0 * iu
    v_span = 1.0 - 2.0 * iv

    depth_scale = ((u_len + v_len) * 0.5 / max(span_x, span_z)) if depth_mode == 'RELATIVE' else 1.0

    # Emit border frame quads if inset_margin > 0 so the wall stays closed.
    if iu > 1e-6 or iv > 1e-6:
        outer = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
        inner = [(iu, iv), (1.0 - iu, iv), (1.0 - iu, 1.0 - iv), (iu, 1.0 - iv)]
        o_pts = [surface.eval_uv(u, v)[0] for u, v in outer]
        i_pts = [surface.eval_uv(u, v)[0] for u, v in inner]
        for k in range(4):
            n = (k + 1) % 4
            mesh.face([o_pts[k], o_pts[n], i_pts[n], i_pts[k]], border_role)

    sub_target = max(1, 1 << min(4, max(0, subdivisions)))
    for vertices, triangles, base_div in parts:
        divisions = min(16, max(base_div, sub_target))
        count = len(triangles) * divisions * divisions
        if count > budget:
            raise ValueError("Split this shell or lower subdivision before tessellating the quad module")
        budget -= count
        for indices, uv, role, face_smooth in triangles:
            a, b, c = [vertices[index] for index in indices]
            mapped, texcoords = {}, {}
            for i in range(divisions + 1):
                for j in range(divisions + 1 - i):
                    bary_u, bary_v = i / divisions, j / divisions
                    pt = a + bary_u * (b - a) + bary_v * (c - a)
                    qu = iu + ((pt.x - min_x) / span_x) * u_span
                    qv = iv + ((pt.z - min_z) / span_z) * v_span
                    surf_p, surf_out = surface.eval_uv(qu, qv)
                    mapped[i, j] = surf_p - surf_out * (setback + pt.y * depth_scale)
                    if uv:
                        texcoords[i, j] = tuple(uv[0] + bary_u * (uv[1] - uv[0]) + bary_v * (uv[2] - uv[0]))
            for i in range(divisions):
                for j in range(divisions - i):
                    cells = [((i, j), (i + 1, j), (i, j + 1))]
                    if i + j + 1 < divisions:
                        cells.append(((i + 1, j), (i + 1, j + 1), (i, j + 1)))
                    for cell in cells:
                        mesh.face([mapped[key] for key in cell], role,
                                  [texcoords[key] for key in cell] if uv else None, face_smooth or smooth)
    return budget
