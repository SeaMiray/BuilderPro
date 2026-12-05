"""Map openings and modular mesh components onto convex, warped wall quads."""

from math import ceil

from mathutils import Matrix, Vector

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


def dense_loop(loop):
    points = []
    for a, b in segments(loop):
        a, b = Vector(a), Vector(b)
        count = max(1, ceil((b - a).length / WALL_STEP))
        points.extend(tuple(a.lerp(b, i / count)) for i in range(count))
    return points


def curved_wall(mesh, boundary, openings, surface, role, setback):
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
    cut_panel(mesh, boundary, loops, surface.project, role, interior=interior)
    for loop in loops:
        recess(mesh, loop, surface.project, setback)


def part_transform(obj, depsgraph):
    evaluated = obj.evaluated_get(depsgraph)
    if evaluated.is_evaluated:
        return evaluated.matrix_world
    if obj.parent is None:
        return obj.matrix_basis
    if obj.parent_type != 'OBJECT':
        raise ValueError("Link the window collection to evaluate its bone or vertex parenting")
    return part_transform(obj.parent, depsgraph) @ obj.matrix_parent_inverse @ obj.matrix_basis


def collection_parts(collection, scale, depsgraph, transform=None, lineage=()):
    if collection in lineage:
        raise ValueError("The module collection recursively instances itself")
    lineage = (*lineage, collection)
    origin = transform if transform is not None else Matrix.Identity(4)
    origin = origin @ Matrix.Translation(-collection.instance_offset)
    for obj in collection.all_objects:
        evaluated = obj.evaluated_get(depsgraph)
        matrix = origin @ part_transform(obj, depsgraph)
        if obj.instance_collection:
            yield from collection_parts(obj.instance_collection, scale, depsgraph, matrix, lineage)
        if obj.type != 'MESH':
            continue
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
