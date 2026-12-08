"""Place exterior kits using measured mounting envelopes in meters."""

from dataclasses import dataclass
from functools import cached_property
from math import atan2, cos, hypot, sin

from mathutils import Matrix, Vector
from mathutils.geometry import intersect_line_line_2d

from . import equipment_kits as kits
from . import construction_facades as construction
from .construction_methods import equipment_choices
from .facade_kits import OUTDOOR_SOCKET, SERVICE_METER, WALL_AC, component_bounds


@dataclass(frozen=True)
class Wall:
    a: tuple
    b: tuple

    @cached_property
    def axis(self):
        dx, dy = self.b[0] - self.a[0], self.b[1] - self.a[1]
        length = self.length
        return Vector((dx / length, dy / length))

    @cached_property
    def length(self):
        return hypot(self.b[0] - self.a[0], self.b[1] - self.a[1])

    @cached_property
    def yaw(self):
        return atan2(self.b[1] - self.a[1], self.b[0] - self.a[0])

    def project(self, x, y, z):
        axis = self.axis
        return (self.a[0] + x * axis.x + y * axis.y, self.a[1] + x * axis.y - y * axis.x, z)

    def local(self, point):
        d = Vector(point[:2]) - Vector(self.a)
        axis = self.axis
        return (d.dot(axis), d.x * axis.y - d.y * axis.x, point[2])


@dataclass(frozen=True)
class Envelope:
    wall: Wall
    x0: float
    x1: float
    z0: float
    z1: float
    y0: float
    y1: float
    kind: str

    @cached_property
    def projected_corners(self):
        return tuple(Vector(self.wall.project(x, y, 0)[:2]) for x, y in
                     ((self.x0, self.y0), (self.x1, self.y0), (self.x1, self.y1), (self.x0, self.y1)))

    def corners(self):
        return self.projected_corners

    @cached_property
    def world_bounds(self):
        xs, ys = zip(*self.projected_corners)
        return min(xs), max(xs), min(ys), max(ys)

    def overlaps(self, other, gap=0.0):
        if self.z1 + gap <= other.z0 or other.z1 + gap <= self.z0:
            return False
        if self.wall == other.wall:
            return (self.x1 + gap > other.x0 and other.x1 + gap > self.x0
                    and self.y1 + gap > other.y0 and other.y1 + gap > self.y0)
        # Do not reject close rotated rectangles using a tighter gap than the SAT test.
        limit = gap * 2
        x0, x1, y0, y1 = self.world_bounds
        a0, a1, b0, b1 = other.world_bounds
        if x1 + limit <= a0 or a1 + limit <= x0 or y1 + limit <= b0 or b1 + limit <= y0:
            return False
        a, b = self.projected_corners, other.projected_corners
        for wall in (self.wall, other.wall):
            axis = wall.axis
            for direction in (axis, Vector((-axis.y, axis.x))):
                p, q = [v.dot(direction) for v in a], [v.dot(direction) for v in b]
                if max(p) + gap <= min(q) or max(q) + gap <= min(p):
                    return False
        return True


def mount_roof_antenna(mesh, key, stations):
    if len(mesh.anchors) >= mesh.anchor_limit:
        raise ValueError('Split the building before placing exterior equipment')
    _, a, b = max(stations, key=lambda row: row[0])
    center = (Vector(a) + Vector(b)) / 2
    mesh.anchors.append((tuple(center), (0, 0, atan2(b[1]-a[1], b[0]-a[0])), key))


class EquipmentLayout:
    def __init__(self, mesh, walls, ground, height, floors, settings, overrides=None):
        self.mesh, self.walls = mesh, tuple(walls)
        self.ground, self.height, self.floors = ground, height, floors
        self.settings = settings
        self.bounds = overrides or {}
        self.obstacles = []
        self.placements = []
        self.units = []
        self.balconies = []
        self.entries = []
        self.routes = []
        self.unrouted = 0
        self.by_wall = {wall: [] for wall in self.walls}

    def platform(self, edge, left, right, top, depth, kind):
        self.reserve(Wall(*edge), left, right, self.ground, top, 0, depth, kind)

    def reserve(self, wall, x0, x1, z0, z1, y0, y1, kind):
        box = Envelope(wall, x0, x1, z0, z1, y0, y1, kind)
        self.obstacles.append(box)
        self.by_wall.setdefault(wall, []).append(box)
        return box

    def envelope(self, key, wall, x, z, reach=0):
        (left, right), (back, front), (low, high) = self.part_bounds(key)
        return Envelope(wall, x+left, x+right, z+low, z+high, reach-front, reach-back, key)

    def part_bounds(self,key):
        if isinstance(key, int):
            return self.bounds.get(key) or component_bounds(key)
        return self.bounds.get(key) or (construction.bounds(key) if key in construction.EQUIPMENT else kits.bounds(key))

    def clear(self, box, ignore=(), margin=.018, ends=True):
        if ends and (box.x0 < .075 or box.x1 > box.wall.length-.075):
            return False
        if any(box.overlaps(other, margin) for other in self.obstacles if other not in ignore):
            return False
        if box.y1 <= 0:
            return True
        corners = box.corners()
        for wall in self.walls:
            if wall == box.wall:
                continue
            if any(intersect_line_line_2d(a, b, Vector(wall.a), Vector(wall.b)) is not None
                   for a, b in zip(corners, corners[1:]+corners[:1])):
                return False
        return True

    def anchor(self, key, wall, x, z, reach=0, rotation=None, scale=None):
        if len(self.mesh.anchors) >= self.mesh.anchor_limit:
            raise ValueError('Split the building before placing exterior equipment')
        if scale is not None:
            self.mesh.anchor_scales[len(self.mesh.anchors)] = scale
        self.mesh.anchors.append((wall.project(x, reach, z), rotation or (0, 0, wall.yaw), key))

    def accept(self, key, box, x, z, reach=0, legacy=False):
        self.obstacles.append(box)
        self.by_wall[box.wall].append(box)
        self.placements.append(box)
        self.anchor(OUTDOOR_SOCKET if legacy else key, box.wall, x, z, reach)

    def candidate(self, key, wall, z, preferred, reach=0, limits=None, ignore=(), margin=.018):
        shape = self.envelope(key, wall, 0, z, reach)
        low, high = .08-shape.x0, wall.length-.08-shape.x1
        if limits is not None:
            low, high = max(low, limits[0]), min(high, limits[1])
        if high < low:
            return None
        blockers = self.mesh.drain_blockers.get((wall.a, wall.b), ()) if key in (kits.SOCKET, 'equip.ev_outlet') else ()
        choices = [min(high, max(low, preferred)), low, high]
        for left, right in blockers:
            choices.extend((left-shape.x1-.061, right-shape.x0+.061))
        for obstacle in self.obstacles:
            if shape.z0-.03 < obstacle.z1 and shape.z1+.03 > obstacle.z0:
                if obstacle.wall == wall:
                    lo, hi = obstacle.x0, obstacle.x1
                else:
                    stations = [wall.local((*corner, 0))[0] for corner in obstacle.corners()]
                    lo, hi = min(stations), max(stations)
                choices.extend((lo-shape.x1-margin-.008, hi-shape.x0+margin+.008))
        for x in sorted({x for x in choices if low <= x <= high}, key=lambda x: (abs(x-preferred), x)):
            box = self.envelope(key, wall, x, z, reach)
            if (not any(box.x1+.060 > a and b+.060 > box.x0 for a, b in blockers)
                    and self.clear(box, ignore, margin)):
                return x, box
        return None

    def place(self, key, walls, z, preferred=None, reach=0, limits=None, legacy=False, ignore=(), margin=.018):
        if z + self.part_bounds(key)[2][0] < self.ground-.008:
            return None
        for wall in walls:
            found = self.candidate(key, wall, z, wall.length*.30 if preferred is None else preferred,
                                   reach, limits, ignore, margin)
            if found is not None:
                x, box = found
                self.accept(key, box, x, z, reach, legacy)
                return wall, x
        return None

    def service_units(self, wall, x, z, floor, slot):
        bottom = z - (.30 if slot == WALL_AC else .027)
        box = self.reserve(wall, x-.39, x+.39, bottom, z+.579, .021, .441, 'ac_unit')
        self.units.append((wall, x, z, floor, box))

    def pipe_obstacles(self):
        for path, axis, ground, radius in self.mesh.drain_paths:
            # A local frame through the pipe makes conservative swept bounds even on a lower roof.
            origin = path[-1]
            frame = Wall(tuple(origin[:2]), tuple((origin+axis)[:2]))
            self.by_wall.setdefault(frame, [])
            for a, b in zip(path, path[1:]):
                x0, y0, z0 = frame.local(a)
                x1, y1, z1 = frame.local(b)
                self.reserve(frame, min(x0, x1)-radius, max(x0, x1)+radius,
                             min(z0, z1)-radius, max(z0, z1)+radius,
                             min(y0, y1)-radius, max(y0, y1)+radius, 'downpipe')
            if self.settings.get('equipment_water') and ground is not None:
                box = self.envelope('equip.storm_basin', frame, 0, ground)
                if self.clear(box, margin=.012, ends=False):
                    self.accept('equip.storm_basin', box, 0, ground)

    def duct_route(self, wall, x, z, floor, unit):
        for height in (.545, .50, .46):
            if self.try_duct(wall, x, z+height, floor, unit):
                return True
        return False

    def try_duct(self, wall, x, start_z, floor, unit):
        end_z = floor * self.height + min(2.2, self.height-.14)
        if start_z >= end_z-.16:
            return False
        h = kits.DUCT_WIDTH / 2 + .008
        upper = self.bounds.get('equip.duct_wall') or kits.bounds('equip.duct_wall')
        for sign in (1, -1):
            port = x + sign*.365
            terminal = self.envelope('equip.duct_terminal', wall, port, start_z)
            if not self.clear(terminal, (unit,)):
                continue
            probes = {port, x-.46, x+.46, .18, wall.length-.18}
            for o in self.by_wall[wall]:
                if start_z < o.z1 and o.z0 < end_z:
                    probes.update((o.x0-h-.028, o.x1+h+.028))
            for tx in sorted(probes, key=lambda target: (abs(target-port), target)):
                turn = abs(tx-port) > .001
                if turn and abs(tx-port) < 2 * kits.DUCT_REACH + .02:
                    continue
                head = self.envelope('equip.duct_wall', wall, tx, end_z)
                lower_z = start_z+.040 + (kits.DUCT_REACH if turn else 0)
                jog = Envelope(wall, min(port, tx)-h, max(port, tx)+h,
                               lower_z-h, lower_z+h, 0, .064, 'duct')
                upright = Envelope(wall, tx-h, tx+h, start_z+.020, end_z+upper[2][0],
                                   0, .064, 'duct')
                if not all(self.clear(box, (unit,)) for box in (head, jog, upright)):
                    continue
                terminal_z = start_z+.040
                self.accept('equip.duct_terminal', terminal, port, start_z)
                self.accept('equip.duct_wall', head, tx, end_z)
                self.obstacles.extend((jog, upright))
                self.by_wall[wall].extend((jog, upright))
                begin = terminal_z
                if turn:
                    direction = 1 if tx > port else -1
                    self.duct_elbows(wall, port, tx, terminal_z, direction)
                    begin += 2 * kits.DUCT_REACH
                top = end_z-.079
                self.duct_segment(wall, tx, begin, tx, top)
                self.routes.append((wall, port, start_z, tx, end_z))
                return True
        return False

    def duct_segment(self, wall, a, low, b, high):
        span = hypot(b-a, high-low)
        if span <= .003:
            return
        tilt = atan2(b-a, high-low)
        x = Vector((*wall.axis, 0))
        y = Vector((-x.y, x.x, 0))
        z = Vector((0, 0, 1))
        tangent = x*sin(tilt) + z*cos(tilt)
        rotation = Matrix((y.cross(tangent), y, tangent)).transposed().to_euler()
        self.anchor('equip.slim_duct', wall, (a+b)/2, (low+high)/2, rotation=rotation, scale=(1, 1, span+.004))

    def duct_elbows(self, wall, port, target, z, direction):
        reach = kits.DUCT_REACH
        # The lower elbow's down port meets the terminal. The upper fitting turns the horizontal segment up.
        first_x, second_x = port, target
        lower_z = z + reach
        angles = (0, 0, wall.yaw)
        mirrored = (-1, 1, 1)
        self.anchor('equip.duct_elbow', wall, first_x, lower_z, rotation=angles,
                    scale=(direction, 1, 1))
        self.duct_segment(wall, first_x+direction*reach, lower_z, second_x-direction*reach, lower_z)
        self.anchor('equip.duct_elbow', wall, second_x, lower_z, rotation=angles,
                    scale=(-direction, 1, -1))

    def place_all(self, era, seed, parapet, roof_z, roof_points):
        self.pipe_obstacles()
        if self.settings.get('equipment_ac'):
            for unit in self.units:
                if not self.duct_route(*unit):
                    self.unrouted += 1
        walls = self.walls
        sides = walls[1:] or walls
        front, center = self.entries[0] if self.entries else (walls[0], walls[0].length/2)
        entrance = self.mesh.entry_intervals.get((front.a, front.b)) if self.entries else None
        start = entrance[0]-.30 if entrance else center-.65
        end = entrance[1]+.30 if entrance else center+.65
        ground, top = self.ground, self.height*self.floors
        method = self.settings.get('construction_method','AUTO')
        choices = equipment_choices(method, era, seed)
        if self.settings.get('equipment_entry') and self.entries:
            for key, z, preferred in (('equip.mailbox', 1.15, start), ('equip.intercom', 1.35, end),
                                      ('equip.entry_light', 2.05, end)):
                self.place(key, (front,), ground+z, preferred,
                           limits=(max(.12, start-.60), min(front.length-.12, end+.60)))
            if sides != walls:
                self.place('equip.service_light', sides[::-1], ground+2.05)
            self.place('equip.clothes_arm', sides[::-1], self.height+.75 if self.floors > 1 else ground+1.90)
        if self.settings.get('outdoor_socket'):
            if ground+.55 >= .105:
                self.place(kits.SOCKET, walls, max(.105, ground+.50), max(.25, end), legacy=True, margin=.085)
        if self.settings.get('equipment_electric'):
            self.place('equip.service_inlet', walls, top-.29)
            self.place('equip.telecom_box', walls, top-.64)
            if choices.ev_outlet:
                self.place('equip.ev_outlet', walls, ground+.50, max(.25, start))
            if choices.meter:
                meter = 'method.smart_meter' if choices.meter == 'SMART' else SERVICE_METER
                self.place(meter, walls, ground+1.46, end)
        if self.settings.get('equipment_water'):
            projection = self.settings.get('foundation_projection', 0)
            stand_off = max(0, projection)+.045
            if choices.hot_water == 'ECO':
                self.place_ecocute(sides, stand_off)
            else:
                self.place('equip.gas_heater', sides, max(.65, ground+.89))
                if choices.hot_water == 'LP':
                    self.place('equip.lp_cylinders', sides, ground, reach=stand_off)
                else:
                    self.place('equip.gas_meter', sides, max(.54, ground+.93))
            if choices.tap == 'equip.standing_tap':
                self.place(choices.tap, sides[::-1], ground, reach=stand_off)
            else:
                self.place(choices.tap, sides[::-1], max(.30, ground+.58))
            if parapet >= .20:
                self.place('equip.overflow', walls[::-1], roof_z+min(.16, parapet-.06))
            for wall, left, right, z, slab in self.balconies:
                self.place('equip.overflow', (wall,), z-.076, left+.11, reach=.861,
                           limits=(left+.065, right-.065), ignore=(slab,))
        if self.settings.get('equipment_ventilation'):
            for floor in range(self.floors):
                low = floor*self.height
                self.place('equip.intake_hood', sides, low+min(1.90, self.height-.22))
                exhaust = 'method.stainless_vent' if method=='RC' else 'equip.exhaust_cap'
                self.place(exhaust, sides[::-1], low+min(2.18, self.height-.15))
        if self.settings.get('equipment_antenna'):
            self.place_antenna(choices.antenna, roof_points, walls, top)

    def place_ecocute(self, walls, offset):
        for wall in walls:
            station = self.candidate('equip.eco_tank', wall, self.ground, wall.length*.28, offset)
            if station is None:
                continue
            x, tank = station
            for pump_x in (x+.90, x-.90):
                pump = self.envelope('equip.eco_pump', wall, pump_x, self.ground, offset)
                if self.clear(pump) and not tank.overlaps(pump, .05):
                    self.accept('equip.eco_tank', tank, x, self.ground, offset)
                    self.accept('equip.eco_pump', pump, pump_x, self.ground, offset)
                    return

    def place_antenna(self, key, roof_points, walls, top):
        if key == 'equip.design_antenna' or not roof_points:
            self.place('equip.design_antenna', walls, top-.40)
            return
        mount_roof_antenna(self.mesh, key, roof_points)
