"""Original metric models for Japanese residential exterior equipment."""

from functools import cache
from math import cos, pi, sin

from mathutils import Vector

from .facade_kits import Component, OUTDOOR_SOCKET, collection_for as facade_collection, component_collection, outdoor_socket


SOCKET = "equip.outdoor_socket"
DUCT_WIDTH = 0.075
DUCT_REACH = 0.065
CATEGORIES = {
    "equipment_electric": "Electrical equipment",
    "equipment_ac": "Air conditioner line covers",
    "equipment_water": "Hot water, gas and exterior plumbing",
    "equipment_entry": "Entrance and exterior fittings",
    "equipment_antenna": "TV antenna",
}


class Equipment(Component):
    def case(self, x, width, front, back, low, high, role="Enamel", bevel=0.012):
        a, b = x - width / 2, x + width / 2
        c = min(bevel, width / 4, (high - low) / 4)
        self.profile([(a + c, low), (b - c, low), (b, low + c), (b, high - c),
                      (b - c, high), (a + c, high), (a, high - c), (a, low + c)], front, back, role)

    def rings(self, rings, role, close=True, caps=True):
        offset = len(self.vertices)
        count = len(rings[0])
        self.vertices.extend(tuple(point) for ring in rings for point in ring)
        pairs = list(zip(range(len(rings) - 1), range(1, len(rings))))
        if close:
            pairs.append((len(rings) - 1, 0))
        faces = [(offset + a * count + i, offset + a * count + (i + 1) % count,
                  offset + b * count + (i + 1) % count, offset + b * count + i)
                 for a, b in pairs for i in range(count)]
        if not close and caps:
            faces += [tuple(range(offset + count - 1, offset - 1, -1)),
                      tuple(range(offset + count * (len(rings) - 1), offset + count * len(rings)))]
        self.faces.extend(faces)
        self.roles.extend([role] * len(faces))

    def round_section(self, start, end, profile, role="Zinc", hollow=False, sides=16):
        start, end = Vector(start), Vector(end)
        axis = (end - start).normalized()
        u = axis.orthogonal().normalized()
        v = axis.cross(u)
        angles = [cos(i * 2 * pi / sides) * u + sin(i * 2 * pi / sides) * v for i in range(sides)]
        self.rings([[start.lerp(end, t) + r * xy for xy in angles] for t, r in profile],
                   role, close=hollow)

    def rod(self, start, end, radius, role="Zinc", sides=12):
        self.round_section(start, end, ((0, radius), (1, radius)), role, sides=sides)


def ev_outlet(p):
    p.case(0, .137, -.018, .002, -.102, .102, "Rubber")
    p.case(0, .132, -.074, -.016, -.099, .099, "Dark Steel")
    p.case(0, .123, -.087, -.072, -.061, .074)
    p.box(-.045, .045, -.092, -.071, .073, .085, "Zinc")
    p.disk(.036, -.030, .010, -.092, -.084, "Zinc", 12)
    p.box(.034, .038, -.093, -.091, -.034, -.026, "Rubber")
    p.disk(-.020, -.075, .014, -.078, -.072, "Rubber", 12)
    for x in (-.025, -.015):
        p.box(x-.0015, x+.0015, -.079, -.077, -.079, -.072, "Enamel")


def slim_duct(p):
    p.box(-.0375, .0375, -.034, -.005, -.5, .5, "Dark Steel")
    p.case(0, .071, -.054, -.032, -.5, .5)
    for x in (-.033, .033):
        p.box(x-.002, x+.002, -.038, -.033, -.5, .5, "Zinc")


def duct_wall_corner(p):
    p.case(0, .108, -.020, .002, -.065, .054, "Rubber")
    p.case(0, .096, -.066, -.019, -.064, .070)
    p.case(0, .082, -.060, -.014, -.080, -.042, "Zinc")
    for x in (-.043, .043):
        p.disk(x, .030, .003, -.023, -.019, "Zinc", 8)


def duct_elbow(p):
    # Ports are at (0, -reach) and (+reach, 0) in the local XZ plane.
    reach = DUCT_REACH
    for w, front, back, role in ((.038, -.034, -.005, "Dark Steel"), (.035, -.054, -.032, "Enamel")):
        p.profile([(-w, -reach), (w, -reach), (w, -w), (reach, -w),
                   (reach, w), (-w * .48, w), (-w, w * .48)], front, back, role)


def duct_terminal(p):
    p.case(0, .081, -.062, -.003, -.026, .040)
    p.rod((0, -.029, -.005), (0, -.102, -.005), .017, "Rubber")
    p.rod((.018, -.034, -.011), (.018, -.098, -.011), .007, "Zinc")


def gas_heater(p):
    p.case(0, .47, -.24, .001, 0, .60)
    p.case(0, .414, -.245, -.239, .023, .572, "Zinc")
    p.box(-.163, .163, -.255, -.244, .435, .546, "Dark Steel")
    for z in (.45, .473, .496, .519):
        p.box(-.15, .15, -.261, -.254, z, z+.007, "Zinc")
    p.case(0, .405, -.201, .001, -.45, .005, "Enamel")
    p.box(-.19, .19, -.207, -.200, -.400, -.382, "Dark Steel")
    for x in (-.12, -.035, .052, .13):
        p.rod((x, -.078, -.47), (x, -.078, -.37), .012, "Zinc")
    for x in (-.204, .204):
        p.box(x-.018, x+.018, -.028, .002, .59, .633, "Zinc")


def eco_tank(p):
    p.case(0, .63, -.721, 0, .045, 1.85, bevel=.033)
    p.case(0, .56, -.728, -.720, .14, 1.72, "Enamel", .017)
    p.box(-.26, .26, -.715, -.05, 0, .059, "Dark Steel")
    p.box(-.185, .185, -.730, -.726, .095, .31, "Zinc")
    p.box(.15, .228, -.730, -.727, 1.28, 1.34, "Dark Steel")
    for x in (-.18, .18):
        p.rod((x, -.06, .05), (x, -.06, .28), .014)


def eco_heat_pump(p):
    p.case(0, .80, -.280, 0, .05, .65)
    for x in (-.30, .30):
        p.box(x-.045, x+.045, -.29, -.02, 0, .065, "Rubber")
    p.disk(-.11, .35, .236, -.292, -.278, "Dark Steel", 24)
    p.disk(-.11, .35, .200, -.298, -.292, "Zinc", 24)
    for i in range(-5, 6):
        z = i * .028
        span = (.202 ** 2 - z ** 2) ** .5
        p.box(-.11-span, -.11+span, -.300, -.297, .348+z, .354+z, "Dark Steel")
    p.case(.228, .18, -.286, -.279, .24, .48, "Zinc")
    for z in (.19, .22):
        p.rod((.34, -.065, z), (.40, -.065, z), .015)


def gas_meter(p):
    p.case(0, .252, -.164, -.012, -.117, .118, "Zinc")
    p.case(.013, .182, -.188, -.160, -.068, .079, "Meter Housing")
    p.box(-.059, .073, -.193, -.186, -.007, .036, "Meter Face")
    for x, direction in ((-.081, -1), (.081, 1)):
        p.rod((x, -.060, .097), (x, -.060, .208), .021)
        p.rod((x, -.060, .206), (x+direction*.085, -.060, .206), .016, "Dark Steel")
        p.rod((x+direction*.085, -.060, .206), (x+direction*.085, -.060, -.34), .015, "Dark Steel")
        p.rod((x, -.060, .144), (x, -.060, .17), .030, "Zinc", 6)


def lp_cylinders(p):
    for x in (-.19, .19):
        start, end = (x, -.224, 0), (x, -.224, 1.20)
        p.round_section(start, end, ((0, .144), (.043, .144), (.069, .161), (.83, .161),
                                     (.89, .149), (.933, .064), (.946, .025)), "Zinc")
        p.round_section((x, -.224, 1.10), (x, -.224, 1.27),
                        ((0, .095), (1, .095), (1, .086), (0, .086)), "Dark Steel", hollow=True)
        p.rod((x, -.224, 1.13), (x, -.224, 1.235), .021, "Bronze")
        p.rod((x, -.224, 1.22), (0, -.11, 1.33), .012, "Rubber")
    p.disk(0, 1.34, .061, -.143, -.075, "Zinc")
    p.case(0, .68, -.41, .001, 1.41, 1.49, "Dark Steel")
    for x in (-.324, .324):
        p.box(x-.014, x+.014, -.40, -.05, 1.19, 1.42, "Zinc")


def service_inlet(p):
    p.case(-.043, .120, -.093, .003, -.089, .090)
    p.case(-.043, .102, -.111, -.092, .023, .097, "Zinc")
    p.rod((.063, 0, .02), (.063, -.126, .02), .014)
    for y in (-.049, -.074, -.099):
        p.rod((.063, y, .02), (.063, y-.009, .02), .032, "Enamel")
    vertices = [(0.063+.021*cos(i*pi/8), -.129, .02+.021*sin(i*pi/8)) for i in range(17)]
    for a, b in zip(vertices, vertices[1:]):
        p.rod(a, b, .005, "Dark Steel", 6)


def telecom_box(p):
    p.case(0, .105, -.015, .002, -.101, .101, "Rubber")
    p.case(0, .10, -.056, -.014, -.088, .105)
    p.case(0, .081, -.061, -.055, -.058, .072, "Zinc")
    for x in (-.024, .024):
        p.rod((x, -.024, -.083), (x, -.024, -.145), .007, "Rubber")


def intake_hood(p):
    p.case(0, .166, -.020, .001, -.083, .083, "Zinc")
    p.case(0, .139, -.050, -.019, -.069, .064, "Dark Steel")
    for z in (-.049, -.025, -.001, .023, .047):
        p.box(-.066, .066, -.065, -.049, z, z+.009, "Zinc")
    p.case(0, .153, -.079, -.047, .052, .079)


def exhaust_cap(p):
    p.disk(0, 0, .105, -.013, .001, "Zinc")
    p.round_section((0, -.008, .006), (0, -.127, .006),
                    ((0, .087), (.62, .091), (1, .067), (1, .057), (.52, .079), (0, .079)),
                    "Zinc", hollow=True, sides=24)
    for z in (-.031, -.014, .003):
        p.box(-.049, .049, -.126, -.098, z, z+.005, "Dark Steel")


def wall_tap(p):
    p.disk(0, 0, .039, -.012, .002, "Zinc", 16)
    p.rod((0, -.008, 0), (0, -.102, 0), .019, "Bronze")
    p.rod((0, -.099, .008), (0, -.099, -.054), .017, "Bronze")
    p.rod((0, -.096, 0), (0, -.096, .042), .011)
    p.rod((-.034, -.096, .039), (.034, -.096, .039), .008)
    p.round_section((0, -.099, -.05), (0, -.099, -.073),
                    ((0, .014), (1, .014), (1, .009), (0, .009)), hollow=True)


def standing_tap(p):
    p.case(0, .115, -.172, -.057, 0, .86, "Zinc")
    p.case(0, .116, -.174, -.053, .834, .868)
    start = len(p.vertices)
    wall_tap(p)
    p.vertices[start:] = [(x, y-.171, z+.735) for x, y, z in p.vertices[start:]]
    p.box(-.247, .247, -.453, -.037, 0, .035, "Zinc")
    for x in (-.25, .227):
        p.box(x, x+.023, -.456, -.035, .031, .073, "Enamel")
    for y in (-.456, -.056):
        p.box(-.228, .228, y, y+.022, .031, .073, "Enamel")
    p.rod((.116, -.28, .034), (.116, -.28, .040), .023, "Dark Steel")


def intercom(p):
    p.case(0, .103, -.012, .001, -.066, .066, "Rubber")
    p.case(0, .097, -.039, -.011, -.061, .066, "Zinc")
    p.case(0, .079, -.044, -.038, .010, .054, "Dark Steel")
    p.disk(0, .031, .013, -.048, -.042, "Window Glass")
    p.disk(0, -.030, .012, -.046, -.038, "Enamel")
    for z in (-.008, -.015):
        p.box(-.024, .024, -.040, -.038, z, z+.003, "Rubber")


def mailbox(p):
    p.case(0, .345, -.139, .001, -.142, .140, "Dark Steel")
    p.case(0, .332, -.147, -.138, -.132, .065, "Zinc")
    p.case(0, .362, -.165, .003, .091, .149)
    p.box(-.144, .144, -.151, -.138, .069, .086, "Rubber")
    p.disk(.107, -.082, .010, -.153, -.145, "Dark Steel", 12)


def entry_light(p):
    p.case(0, .112, -.016, .001, -.14, .139, "Dark Steel")
    p.case(0, .137, -.125, -.015, -.112, .111, "Frosted Glass")
    for z in (-.117, .096):
        p.case(0, .148, -.132, -.014, z, z+.025, "Dark Steel")
    for x in (-.061, .061):
        p.box(x-.006, x+.006, -.129, -.115, -.10, .101, "Dark Steel")


def entry_lamp(p):
    p.case(0, .12, -.02, .001, -.13, .13, "Dark Steel")
    p.case(0, .13, -.11, -.02, -.10, .10, "Emissive Entry")
    for z in (-.105, .095):
        p.case(0, .145, -.12, -.018, z, z + .022, "Dark Steel")


def shutter_leaf(p):
    # Normalized 1 x 1 m shutter leaf centered at origin (scale by width x 1 x closed_height).
    p.box(-.50, .50, -.022, .004, -.50, .50, "House Shutter")
    for i in range(-4, 5):
        z = i * .10
        p.box(-.48, .48, -.032, -.020, z - .015, z + .015, "Dark Steel")


def service_light(p):
    p.case(0, .122, -.017, .001, -.066, .070, "Dark Steel")
    p.case(0, .111, -.118, -.016, -.026, .056, "Zinc")
    p.case(0, .089, -.105, -.029, -.045, -.024, "Frosted Glass")
    p.disk(0, -.050, .010, -.028, -.016, "Rubber", 12)


def clothes_arm(p):
    p.case(0, .067, -.015, .001, -.106, .103, "Zinc")
    p.rod((0, -.02, .036), (0, -.635, .10), .019, "Dark Steel")
    p.rod((0, -.017, -.063), (0, -.322, .062), .012)
    for y in (-.29, -.44, -.58):
        p.rod((0, y, .113), (0, y, .139), .018)
        p.rod((-.031, y, .137), (.031, y, .137), .010)


def overflow(p):
    p.disk(0, 0, .039, -.011, .002, "Zinc")
    p.round_section((0, .005, 0), (0, -.173, -.006),
                    ((0, .026), (.85, .026), (.85, .030), (1, .030),
                     (1, .022), (0, .022)), "Zinc", hollow=True)


def storm_basin(p):
    p.case(0, .302, -.151, .151, -.20, -.015, "Zinc")
    p.box(-.155, .155, -.155, .155, -.024, -.009, "Dark Steel")
    for i in range(-4, 5):
        x = i * .032
        p.box(x-.008, x+.008, -.146, .146, -.009, .001, "Zinc")
    for y in (-.14, -.004, .132):
        p.box(-.148, .148, y, y+.011, -.009, .001, "Zinc")


def uhf_antenna(p):
    p.rod((0, 0, -.033), (0, 0, 1.20), .019)
    p.rod((0, -.81, 1.12), (0, .55, 1.12), .014)
    for i in range(11):
        span = .237-i*.010
        y = .45-i*.12
        p.rod((-span, y, 1.12), (span, y, 1.12), .006)
    for z in (.95, 1.06, 1.21, 1.30):
        p.rod((-.27, .52, z), (.27, .52, z), .007)
    for x in (-.225, .225):
        p.rod((x, .52, .93), (x, .52, 1.32), .008, "Dark Steel")
    p.case(0, .075, -.068, .015, 1.048, 1.11, "Rubber")


def satellite_dish(p):
    p.rod((0, 0, -.032), (0, 0, .76), .020, "Dark Steel")
    origin = Vector((0, -.025, .77))
    tr = Vector((0, .45, .893))
    normal = Vector((0, -.893, .45))
    axis = Vector((1, 0, 0))
    rings = [(r, .28*r*r + y) for y, rs in ((0, (.004, .08, .17, .232)), (-.008, (.232, .17, .08, .004))) for r in rs]
    p.rings([[origin + normal * d + r * (axis*cos(i*pi/16) + tr*sin(i*pi/16)) for i in range(32)]
             for r, d in rings], "Enamel")
    p.rod((0, .006, .63), (0, -.30, .49), .016)
    p.rod((0, -.30, .49), (0, -.343, .655), .022, "Dark Steel")
    p.rod((0, -.343, .655), (0, -.276, .687), .031, "Enamel")


def design_antenna(p):
    p.case(0, .092, -.035, .003, -.173, .173, "Zinc")
    p.box(-.034, .034, -.071, -.033, -.137, .144, "Dark Steel")
    p.case(0, .236, -.124, -.070, -.299, .299)
    p.case(0, .21, -.133, -.122, -.271, .271)
    p.rod((0, -.09, -.29), (0, -.09, -.343), .009, "Rubber")


KITS = {
    SOCKET: ("Weatherproof double outlet", outdoor_socket),
    "equip.ev_outlet": ("Keyed EV charging outlet", ev_outlet),
    "equip.slim_duct": ("AC line cover segment", slim_duct),
    "equip.duct_wall": ("AC line wall cover", duct_wall_corner),
    "equip.duct_elbow": ("AC line 90-degree elbow", duct_elbow),
    "equip.duct_terminal": ("AC line terminal", duct_terminal),
    "equip.gas_heater": ("Gas water heater", gas_heater),
    "equip.eco_tank": ("EcoCute tank", eco_tank),
    "equip.eco_pump": ("EcoCute heat pump", eco_heat_pump),
    "equip.gas_meter": ("City gas meter", gas_meter),
    "equip.lp_cylinders": ("Pair of LP cylinders", lp_cylinders),
    "equip.service_inlet": ("Electrical service inlet", service_inlet),
    "equip.telecom_box": ("Telecom service box", telecom_box),
    "equip.intake_hood": ("Fresh-air inlet hood", intake_hood),
    "equip.exhaust_cap": ("Deep exhaust cap", exhaust_cap),
    "equip.wall_tap": ("Exterior tap", wall_tap),
    "equip.standing_tap": ("Standing tap and basin", standing_tap),
    "equip.intercom": ("Video intercom", intercom),
    "equip.mailbox": ("Wall mailbox", mailbox),
    "equip.entry_light": ("Entry light", entry_light),
    "equip.service_light": ("Service entrance light", service_light),
    "equip.clothes_arm": ("Wall clothes-drying arm", clothes_arm),
    "equip.overflow": ("Overflow spout", overflow),
    "equip.storm_basin": ("Rainwater basin and grate", storm_basin),
    "equip.uhf_antenna": ("UHF Yagi antenna", uhf_antenna),
    "equip.satellite_dish": ("BS/CS satellite dish", satellite_dish),
    "equip.design_antenna": ("Wall-mount TV antenna", design_antenna),
}

LIGHTING_KITS = {
    "equip.entry_lamp": ("Emissive entry lamp", entry_lamp),
    "equip.shutter_leaf": ("Separable shutter leaf", shutter_leaf),
}


@cache
def model(key):
    part = Equipment()
    (KITS | LIGHTING_KITS)[key][1](part)
    return part


@cache
def bounds(key):
    return tuple((min(values), max(values)) for values in zip(*model(key).vertices))


def collection_for(key, scale, bank=None):
    if key == SOCKET:
        return facade_collection(OUTDOOR_SOCKET, scale, bank)
    all_kits = KITS | LIGHTING_KITS
    return component_collection(key, all_kits[key][0], model(key), scale, bank)
