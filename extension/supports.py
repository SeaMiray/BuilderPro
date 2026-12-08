"""Place independent posts and footings from editable shell edges."""

from math import atan2, ceil, cos, hypot, sin

from mathutils import Vector

from .geometry import SUPPORT_BASE_SLOT, SUPPORT_POST_SLOT, inside_loop, install_support


SUPPORT_EDGE = "builderpro_support_edge"
SUPPORT_SIZE = "builderpro_support_size"
SUPPORT_YAW = "builderpro_support_yaw"
POST, ROW = 1, 2
SHELL_SUPPORT_SETTINGS = ("shell_support_width", "shell_support_depth", "shell_support_spacing", "shell_support_footing",
                          "shell_support_imported_size", "auto_overhang_supports")


def fit_shell_supports(mesh, data, vertices, matrix, scale, settings, foundation, terrain_fn=None):
    tags = data.attributes.get(SUPPORT_EDGE)
    yaws = data.attributes.get(SUPPORT_YAW)
    sizes = data.attributes.get(SUPPORT_SIZE)
    if tags is not None and (tags.domain != 'EDGE' or tags.data_type != 'INT'):
        raise ValueError("Support assignments must be an integer edge attribute")
    if sizes is not None and (sizes.domain != 'EDGE' or sizes.data_type != 'FLOAT_VECTOR'):
        raise ValueError("Support sizes must be a vector edge attribute")
    if yaws is not None and (yaws.domain != 'EDGE' or yaws.data_type != 'FLOAT'):
        raise ValueError("Support yaw must be a float edge attribute")
    width, depth, spacing, footing, imported_size, auto_overhang = (
        settings.get(key, False if key == "auto_overhang_supports" else 0.11)
        for key in SHELL_SUPPORT_SETTINGS
    )
    grade = foundation.ground if foundation else min((vertices[i].z for f in data.polygons for i in f.vertices), default=0)
    embed = settings.get("terrain_embed", 0.25)
    seen = set()

    def place(center, top, yaw, size):
        key = tuple(round(v, 5) for v in (*center, top))
        if key in seen:
            return
        seen.add(key)
        if top - center.z < footing + 0.001:
            raise ValueError("The support footing must be lower than the support top")
        if len(seen) > mesh.anchor_limit or len(mesh.anchors) >= mesh.anchor_limit:
            raise ValueError("Increase post spacing or split the support guides")
        if footing:
            base = (size[0] + 0.09, size[1] + 0.09)
            install_support(mesh, center, center.z + footing, yaw, base, SUPPORT_BASE_SLOT)
            center = Vector((center.x, center.y, center.z + footing))
        install_support(mesh, center, top, yaw, size, SUPPORT_POST_SLOT)

    if tags is not None:
        for edge, tag in zip(data.edges, tags.data):
            if not tag.value:
                continue
            a, b = (vertices[i] for i in edge.vertices)
            if tag.value == POST:
                if (a.to_2d() - b.to_2d()).length > 0.001:
                    raise ValueError(f"Support edge {edge.index + 1} must be vertical within 1 mm")
                size = (width, depth)
                yaw = yaws.data[edge.index].value if yaws is not None else 0.0
                if sizes is not None:
                    sx, sy, angle = sizes.data[edge.index].vector
                    if sx > 0 and sy > 0:
                        x = matrix @ Vector((cos(angle), sin(angle), 0))
                        y = matrix @ Vector((-sin(angle), cos(angle), 0))
                        if imported_size:
                            size = (sx * x.to_2d().length * scale, sy * y.to_2d().length * scale)
                        yaw = atan2(x.y, x.x)
                base, top = sorted((a, b), key=lambda p: p.z)
                place(base, top.z, yaw, size)
            elif tag.value == ROW:
                tangent = (b - a).to_2d()
                if tangent.length < 0.05:
                    raise ValueError(f"Support row {edge.index + 1} needs a span of at least 5 cm")
                steps = ceil(tangent.length / spacing)
                if steps > mesh.anchor_limit:
                    raise ValueError("Increase post spacing or split the support row")
                yaw = atan2(tangent.y, tangent.x)
                for i in range(steps + 1):
                    upper = a.lerp(b, i / steps)
                    gz = min(grade, terrain_fn(upper.x, upper.y, grade) - embed) if terrain_fn else grade
                    place(Vector((upper.x, upper.y, gz)), upper.z, yaw, (width, depth))
            else:
                raise ValueError(f"Unsupported assignment on support edge {edge.index + 1}")

    if auto_overhang and data.polygons:
        min_z = min(vertices[i].z for p in data.polygons for i in p.vertices)
        ground_loops = [
            [(vertices[i].x, vertices[i].y) for i in p.vertices]
            for p in data.polygons
            if all(abs(vertices[i].z - min_z) < 0.15 for i in p.vertices) and len(p.vertices) >= 3
        ]
        # Overhang underside faces sit well above ground outside the ground floor footprint.
        for poly in data.polygons:
            pts = [vertices[i] for i in poly.vertices]
            if len(pts) < 3:
                continue
            avg_z = sum(p.z for p in pts) / len(pts)
            if avg_z <= min_z + 1.5:
                continue
            # Check downward normal in world space
            n = (pts[1] - pts[0]).cross(pts[2] - pts[0])
            if n.z >= -0.9 * n.length:
                continue
            for p in pts:
                on_ground = any(inside_loop(p.x, p.y, loop) for loop in ground_loops)
                near_ground = any(
                    min(hypot(p.x - gx, p.y - gy) for gx, gy in loop) < 0.12
                    for loop in ground_loops
                )
                if not on_ground and not near_ground:
                    gz = min(grade, terrain_fn(p.x, p.y, grade) - embed) if terrain_fn else grade
                    if p.z - gz > footing + 0.10:
                        place(Vector((p.x, p.y, gz)), p.z, 0.0, (width, depth))
