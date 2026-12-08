"""Place a porch and steps relative to a generated entrance and the foundation."""

from math import atan, ceil, hypot

from mathutils import Vector
from mathutils.geometry import intersect_line_line_2d


PORCH_LANDING_SLOT = 41
PORCH_TREAD_SLOT = 42
TREAD_DEPTH = 0.30
SURFACE_FALL = 0.012


def platform_fits(project, left, right, reach, outline, wall):
    corners = [Vector(project(x, 0, -y)[:2])
               for x, y in ((left, 0), (left, reach), (right, reach), (right, 0))]
    for i, a in enumerate(outline):
        b = outline[(i + 1) % len(outline)]
        if (a, b) == wall:
            continue
        for j, start in enumerate(corners):
            if intersect_line_line_2d(Vector(a), Vector(b), start, corners[(j + 1) % 4]) is not None:
                return False
    return True


def fit_porch(mesh, project, left, right, floor_depth, sill, foundation, angle, outline, wall, plinth_top=None):
    ground = -foundation
    target = -0.005 if plinth_top is None else max(-0.005, plinth_top + 0.008)
    landing = min(target, sill - 0.025)
    rise = max(0, landing - ground)
    if rise < 0.04:
        return False

    count = ceil(rise / 0.17)
    reach = floor_depth + (count - 1) * TREAD_DEPTH
    if not platform_fits(project, left, right, reach, outline, wall):
        return False
    if mesh.equipment:
        mesh.equipment.platform(wall, left, right, landing, reach, 'porch')

    profile = [(0, ground), (reach, ground)]
    for index in reversed(range(count)):
        near = floor_depth + (index - 1) * TREAD_DEPTH if index else 0
        far = floor_depth + index * TREAD_DEPTH
        height = landing - index * rise / count
        front_height = height - (far - near) * SURFACE_FALL
        profile.extend(((far, front_height), (near, height)))

    ends = [[project(x, z, -y) for y, z in profile] for x in (left, right)]
    mesh.face(ends[0], "Porch Concrete")
    mesh.face(ends[1][::-1], "Porch Concrete")
    width = right - left
    for i, (y, z) in enumerate(profile):
        j = (i + 1) % len(profile)
        next_y, next_z = profile[j]
        face = (ends[0][i], ends[1][i], ends[1][j], ends[0][j])
        if next_y >= y:
            mesh.face(face, "Porch Concrete")
            continue
        size = y - next_y
        slot = PORCH_LANDING_SLOT if next_y == 0 else PORCH_TREAD_SLOT
        if slot in mesh.slots:
            mesh.face(face, "Porch Concrete")
            mesh.anchor_scales[len(mesh.anchors)] = (width, hypot(size, next_z - z), 1)
            mesh.anchors.append((project((left + right) / 2, next_z, -next_y),
                                 (atan(SURFACE_FALL), 0, angle), slot))
        else:
            mesh.face(face, "Porch Tile", uv=((0, y), (width, y), (width, next_y), (0, next_y)))
    mesh.drain_blockers[wall].append((left - 0.06, right + 0.06))
    return True


def service_entry(mesh, project, left, right, head, ground, outline, wall, angle):
    from .geometry import frontage_box

    if not fit_porch(mesh, project, left-.085, right+.085, .65, .060,
                     ground, angle, outline, wall):
        frontage_box(mesh, project, left-.07,right+.07,-min(ground,.15),.055,-.29,0,'Porch Concrete')
    if platform_fits(project,left-.12,right+.12,.45,outline,wall):
        a,b = left-.12,right+.12
        roof = [project(a,head+.117,-.45),project(b,head+.117,-.45),
                project(b,head+.182,0),project(a,head+.182,0)]
        lower = [(x,y,z-.032) for x,y,z in roof]
        mesh.face(roof,'Service Door Canopy')
        mesh.face(lower[::-1],'Soffit')
        for i in range(4):
            j=(i+1)%4
            mesh.face((lower[i],lower[j],roof[j],roof[i]),'Service Door Canopy')
        for x in (a+.09,b-.09):
            frontage_box(mesh,project,x-.022,x+.022,head+.045,head+.156,-.32,.002,'Frame')
    mesh.drain_blockers[wall].append((left-.15,right+.15))
