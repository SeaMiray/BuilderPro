"""Original facade components shared across buildings."""

from functools import cache, partial
from math import cos, pi, sin

import bpy

from .drainage import BOX_BRACKET, BOX_HANGER, CHAIN_LINK, GUTTER_HANGER_SLOT, PIPE_BRACKET_SLOT
from .kit_library import KIT_TAG, generated_collection
from .soffit import SOFFIT_VENT_SLOT


SHUTTER_POCKET = 17
WINDOW_GRILLE = 18
OUTDOOR_UNIT = 19
ROLLER_SHUTTER = 20
SERVICE_METER = 21
WOOD_GRILLE = 22
TIMBER_SASH = 23
ALUMINUM_SASH = 24
FROSTED_SASH = 25
WALL_AC = 26
RAFTER_SLOT = 27
PURLIN_SLOT = 30
RIDGE_BEAM_SLOT = 31
WALL_PLATE_SLOT = 32
HIP_TIMBER_SLOT = 87
VALLEY_TIMBER_SLOT = 88
EXHAUST_VENT_SLOT = 35
GABLE_VENT_SLOT = 36
FOUNDATION_VENT_SLOT = 37
OUTDOOR_SOCKET = 89  # Internal instance ID, shared with the wall-mounted preset.
SOCKET_HALF_WIDTH = 0.049
SOCKET_DEPTH = 0.067
RAFTER_DEPTH = 0.105
WALL_PLATE_DEPTH = 0.15
JOINT_TIMBER_HALF_WIDTH = 0.06
JOINT_TIMBER_DEPTH = 0.18
WINDOW_STYLES = (
    ('SLIDING', 'Sliding sash', 'Two horizontal sliding leaves'),
    ('CASEMENT', 'Side-hung casement', 'A single side-hinged window with a latch'),
    ('FIX', 'Fixed glazing', 'A single fixed pane'),
    ('DOUBLE_HUNG', 'Double hung', 'Two vertically sliding leaves'),
    ('BAY', 'Bay window', 'A projecting window with angled glazed returns'),
    ('MIXED', 'By opening', 'Choose window types by opening size and facade position'),
)
ENTRY_STYLES = (('SWING', 'Hinged door', 'A framed hinged leaf with glazing and pull handle'),
                ('SLIDING', 'Sliding entry', 'A pair of sliding leaves with a sill track'))
RAFTER_CUTS = (('PLUMB', 'Plumb cut', 'Vertical cut at the tail'),
               ('LEVEL', 'Level cut', 'Horizontal cut on the underside of the tail'))

MATERIALS = {
    "Wood": ((0.23, 0.11, 0.055, 1), 0.68, 0.0),
    "Wood Rail": ((0.113, 0.067, 0.037, 1), 0.59, 0.0),
    "Bronze": ((0.225, 0.165, 0.119, 1), 0.38, 0.71),
    "Enamel": ((0.74, 0.71, 0.61, 1), 0.47, 0.04),
    "Dark Steel": ((0.093, 0.106, 0.105, 1), 0.48, 0.59),
    "Zinc": ((0.45, 0.46, 0.44, 1), 0.39, 0.75),
    "Meter Housing": ((0.32, 0.29, 0.23, 1), 0.55, 0.0),
    "Meter Face": ((0.54, 0.59, 0.53, 1), 0.25, 0.0),
    "Rubber": ((0.023, 0.025, 0.023, 1), 0.7, 0.0),
    "Anodized Aluminum": ((0.40, 0.43, 0.43, 1), 0.36, 0.73),
    "Window Glass": ((0.62, 0.73, 0.75, 1), 0.12, 0.0),
    "Frosted Glass": ((0.69, 0.75, 0.71, 1), 0.43, 0.0),
    "House Shutter": ((0.35, 0.38, 0.37, 1), 0.45, 0.65),
    "Emissive Entry": ((0.96, 0.78, 0.48, 1), 0.25, 0.0),
}


class Component:
    def __init__(self):
        self.vertices, self.faces, self.roles = [], [], []

    def append(self, part, project):
        offset = len(self.vertices)
        self.vertices.extend(project(*p) for p in part.vertices)
        self.faces.extend(tuple(offset+i for i in face) for face in part.faces)
        self.roles.extend(part.roles)

    def profile(self, outline, front, back, role):
        offset = len(self.vertices)
        size = len(outline)
        self.vertices.extend((x, y, z) for y in (front, back) for x, z in outline)
        self.faces.extend((tuple(range(offset, offset + size)),
                           tuple(reversed(range(offset + size, offset + 2 * size)))))
        for i in range(size):
            j = (i + 1) % size
            self.faces.append(tuple(offset + k for k in (j, i, i + size, j + size)))
        self.roles.extend([role] * (size + 2))

    def box(self, left, right, front, back, low, high, role):
        self.profile([(left, low), (right, low), (right, high), (left, high)], front, back, role)

    def disk(self, center_x, center_z, radius, front, back, role, vertices=24):
        outline = [(center_x + radius * cos(i * 2 * pi / vertices),
                    center_z + radius * sin(i * 2 * pi / vertices)) for i in range(vertices)]
        self.profile(outline, front, back, role)


def shutter_pocket(part):
    part.box(-0.31, 0.31, -0.086, 0.005, -0.67, 0.67, "Wood Rail")
    for i in range(7):
        a = -0.29 + i * 0.083
        part.box(a, a + 0.077, -0.103, -0.084, -0.62, 0.62, "Wood")
    for z in (-0.62, 0.0, 0.56):
        part.box(-0.30, 0.30, -0.115, -0.102, z, z + 0.037, "Wood Rail")
    part.profile([(-0.345, 0.661), (0.345, 0.661), (0.325, 0.698), (-0.325, 0.698)],
                 -0.147, 0.008, "Zinc")
    part.box(-0.33, 0.33, -0.128, 0.01, -0.685, -0.65, "Wood Rail")


def grille(part, metal="Bronze"):
    for x in (-0.56, 0.538):
        part.box(x, x + 0.022, -0.087, -0.014, -0.62, 0.62, metal)
    for z in (-0.59, -0.17, 0.30, 0.57):
        part.box(-0.57, 0.57, -0.106, -0.072, z, z + 0.024, metal)
    for i in range(11):
        x = -0.51 + i * 0.102
        part.box(x, x + (0.028 if metal == "Wood Rail" else 0.018),
                 -0.112, -0.087, -0.59, 0.59, metal)
    for x in (-0.58, 0.54):
        for z in (-0.46, 0.43):
            part.box(x, x + 0.044, -0.05, 0.005, z, z + 0.044, "Dark Steel")


def wood_lattice(part):
    grille(part, "Wood Rail")
    part.vertices = [(x, y - 0.115, z) for x, y, z in part.vertices]
    for x in (-0.60, 0.558):
        part.box(x, x + 0.042, -0.23, 0.008, -0.63, 0.63, "Wood Rail")
    for low, high in ((-0.674, -0.633), (0.625, 0.668)):
        part.box(-0.62, 0.62, -0.26, 0.008, low, high, "Wood")


def outdoor_unit(part, wall=False):
    for x in (-0.32, 0.24):
        if wall:
            part.box(x, x + 0.053, -0.025, 0.005, -0.30, 0.005, "Zinc")
            part.box(x, x + 0.053, -0.41, -0.005, -0.025, 0.003, "Zinc")
        else:
            part.box(x, x + 0.055, -0.427, 0.002, -0.027, 0.004, "Zinc")
        part.box(x, x + 0.08, -0.41, -0.053, 0, 0.069, "Rubber")
    part.box(-0.38, 0.38, -0.392, -0.064, 0.061, 0.569, "Enamel")
    part.box(-0.39, 0.39, -0.405, -0.053, 0.553, 0.579, "Enamel")
    part.box(-0.365, 0.365, -0.411, -0.39, 0.075, 0.554, "Enamel")
    part.disk(-0.10, 0.321, 0.204, -0.425, -0.409, "Zinc")
    part.disk(-0.10, 0.321, 0.184, -0.429, -0.424, "Dark Steel")
    for i in range(-8, 9):
        z = i * 0.020
        width = (0.184 ** 2 - z * z) ** 0.5
        part.box(-0.10 - width, -0.10 + width, -0.437, -0.426,
                 0.314 + z, 0.322 + z, "Zinc")
    for x in (-0.181, -0.02):
        part.box(x, x + 0.009, -0.441, -0.426, 0.156, 0.487, "Zinc")
    for i in range(6):
        z = 0.14 + i * 0.031
        part.box(0.166, 0.32, -0.417, -0.410, z, z + 0.011, "Dark Steel")
    part.box(0.219, 0.329, -0.42, -0.410, 0.447, 0.482, "Zinc")
    part.box(0.35, 0.389, -0.174, -0.022, 0.085, 0.194, "Rubber")


def wall_unit(part):
    outdoor_unit(part, wall=True)
    part.box(0.348, 0.39, -0.061, -0.01, 0.16, 0.46, "Enamel")


def frame_ring(part, left, right, low, high, front, back, stile, role):
    for x in (left, right-stile):
        part.box(x, x+stile, front, back, low, high, role)
    for z in (low, high-stile):
        part.box(left+stile, right-stile, front, back, z, z+stile, role)


def sash(part, frame, glass, stile, width=1.0, height=1.0, style='SLIDING'):
    w, h = width/2, height/2
    stile = min(stile, w*.20, h*.20)
    frame_ring(part, -w, w, -h, h, -.015, .060, stile, frame)
    left, right, low, high = -w+stile, w-stile, -h+stile, h-stile
    rail = stile*.58

    def leaf(x0, x1, z0, z1, y):
        frame_ring(part, x0, x1, z0, z1, y, y+.021, rail, frame)
        part.box(x0+rail, x1-rail, y+.012, y+.017, z0+rail, z1-rail, glass)

    if style == 'SLIDING':
        leaf(left, .012, low, high, .005)
        leaf(-.012, right, low, high, .031)
    elif style == 'DOUBLE_HUNG':
        leaf(left, right, low, .012, .005)
        leaf(left, right, -.012, high, .031)
    elif style == 'BAY':
        # A shallow trapezoid in plan with glazing on all three exposed faces.
        p = [(left, .012), (left*.70, -.205), (right*.70, -.205), (right, .012)]
        for z in (low, high-.027):
            prism_xy(part, p, z, z+.027, frame)
        for (ax, ay), (bx, by) in zip(p,p[1:]):
            run = ((bx-ax)**2 + (by-ay)**2)**.5
            ux, uy = (bx-ax)/run, (by-ay)/run
            strip = Component()
            frame_ring(strip, 0, run, low+.027, high-.027, -.009, .009, rail, frame)
            strip.box(rail, run-rail, -.004, .004, low+.027+rail, high-.027-rail, glass)
            part.append(strip, lambda x,y,z: (ax+ux*x-uy*y, ay+uy*x+ux*y, z))
    else:
        leaf(left, right, low, high, .008)
        if style == 'CASEMENT':
            part.box(right-.044, right-.014, -.015, .023, -.050, .048, "Dark Steel")
            for z in (-h*.61, h*.61):
                part.box(-w+.010, -w+stile+.012, -.022, .011, z-.027, z+.027, "Zinc")


def prism_xy(part, outline, low, high, role):
    size = len(outline)
    offset = len(part.vertices)
    part.vertices.extend((x,y,z) for z in (low,high) for x,y in outline)
    part.faces.extend((tuple(range(offset+size-1,offset-1,-1)), tuple(range(offset+size,offset+2*size))))
    for i in range(size):
        j = (i+1)%size
        part.faces.append(tuple(offset+k for k in (i,j,j+size,i+size)))
    part.roles.extend([role]*(2+size))


def entry_door(part, width, height, style):
    w = width/2
    frame_ring(part, -w, w, 0, height, -.028, .060, .047, 'Dark Steel')
    if style == 'SLIDING':
        ranges = [(-w+.047, .009, .015), (-.009, w-.047, .052)]
        part.box(-w, w, -.039, .090, .044, .052, 'Zinc')
    else:
        ranges = [(-w+.047, w-.047, .013)]
    for left, right, y in ranges:
        x = left+(right-left)*.34
        low, high = height*.27, height*.88
        gap = min(.067, (right-left)*.20)
        strips = ((left, x, .048, height-.047), (x+gap, right, .048, height-.047),
                  (x, x+gap, .048, low), (x, x+gap, high, height-.047))
        for a,b,c,d in strips:
            part.box(a,b,y,y+.044,c,d,'Wood Rail')
        frame_ring(part,x,x+gap,low,high,y-.009,y+.012,min(.009,gap*.18),'Zinc')
        part.box(x+.009,x+gap-.009,y+.012,y+.017,low+.009,high-.009,'Frosted Glass')
        handle = right-.084
        part.box(handle-.013,handle+.013,y-.044,y-.025,.86,1.17,'Dark Steel')
        for z in (.88,1.13):
            part.box(handle-.010,handle+.010,y-.028,y+.002,z,z+.025,'Zinc')


def service_door(part, width, height):
    entry_door(part, width, height, 'SWING')
    x = -width/2+.047+(width-.094)*.34
    for i in range(1, 6):
        z = height*(.27+i*.10)
        part.box(x-.012,x+.080,-.016,.002,z,z+.013,'Dark Steel')


def house_shutter(part, width, height):
    w = width/2+.052
    part.profile([(-w,.017), (w,.017), (w,.186), (w-.023,.217), (-w+.023,.217), (-w,.186)],
                 -.142,.004,'Zinc')
    part.box(-w+.018,w-.018,-.150,-.140,.026,.043,'Dark Steel')
    for x in (-w,w-.029):
        part.box(x,x+.029,-.075,.003,-height,.045,'Dark Steel')
        part.box(x+.006,x+.023,-.081,-.074,-height+.021,.032,'Zinc')


def roller_shutter(part):
    part.profile([(-1.01, 0.014), (1.01, 0.014), (1.01, 0.154), (0.977, 0.178),
                  (-0.977, 0.178), (-1.01, 0.154)], -0.17, 0.003, "Zinc")
    for z in (0.016, 0.114):
        part.box(-0.997, 0.997, -0.182, -0.169, z, z + 0.012, "Dark Steel")
    for x in (-1.003, 0.958):
        part.box(x, x + 0.045, -0.09, 0.004, -1.0, 0.025, "Zinc")


def meter(part):
    part.box(-0.115, 0.116, -0.108, 0.007, -0.16, 0.154, "Meter Housing")
    part.box(-0.126, 0.129, -0.121, 0.016, 0.139, 0.168, "Dark Steel")
    part.disk(0, 0.024, 0.077, -0.142, -0.103, "Dark Steel")
    part.disk(0, 0.024, 0.065, -0.149, -0.14, "Meter Face")
    part.box(-0.032, 0.034, -0.153, -0.146, 0.018, 0.044, "Dark Steel")
    for x in (-0.055, 0.047):
        part.box(x, x + 0.013, -0.047, -0.013, -0.64, -0.153, "Zinc")
    part.box(0.048, 0.075, -0.049, -0.013, 0.153, 0.50, "Zinc")


def outdoor_socket(part):
    w = SOCKET_HALF_WIDTH
    plate = [(-w, -0.061), (w, -0.061), (w, 0.049), (0.038, 0.061), (-0.038, 0.061), (-w, 0.049)]
    part.profile(plate, -0.009, 0.001, "Rubber")
    part.profile([(x * 0.96, z * 0.96) for x, z in plate], -0.043, -0.008, "Enamel")
    part.profile([(-0.048, 0.01), (0.048, 0.01), (0.048, 0.042), (0.035, 0.056),
                  (-0.035, 0.056), (-0.048, 0.042)], -SOCKET_DEPTH, -0.042, "Enamel")
    for x in (-0.022, 0.022):
        part.disk(x, -0.016, 0.016, -0.052, -0.042, "Dark Steel", 16)
        part.disk(x, -0.016, 0.012, -0.054, -0.051, "Enamel", 16)
        for offset in (-0.0045, 0.0045):
            part.box(x + offset - 0.001, x + offset + 0.001, -0.0545, -0.0538,
                     -0.020, -0.012, "Rubber")


def gutter_hanger(part):
    part.box(-0.016, 0.016, -0.134, 0.006, 0.001, 0.009, "Zinc")
    part.box(-0.016, 0.016, -0.135, -0.123, -0.018, 0.005, "Zinc")
    part.box(-0.019, 0.019, -0.008, 0.006, -0.055, 0.006, "Zinc")


def pipe_bracket(part):
    count = 12
    for height in (-0.012, 0.012):
        for radius in (0.043, 0.0348):
            part.vertices.extend((radius * cos(2 * pi * i / count), radius * sin(2 * pi * i / count), height)
                                 for i in range(count))
    for i in range(count):
        j = (i + 1) % count
        a, b, c, d = i + count, j + count, i + 2 * count, j + 2 * count
        e, f = i + 3 * count, j + 3 * count
        part.faces.extend(((i, j, d, c), (b, a, e, f), (j, i, a, b), (c, d, f, e)))
        part.roles.extend(["Zinc"] * 4)
    part.box(-0.009, 0.009, 0.04, 0.064, -0.012, 0.012, "Zinc")
    part.box(-0.025, 0.025, 0.059, 0.064, -0.025, 0.025, "Zinc")


def vent_hood(part):
    count = 16
    outline = [(0.106 * cos(2 * pi * i / count), 0.106 * sin(2 * pi * i / count)) for i in range(count)]
    shell = [(-0.102, -0.023), (0.102, -0.023)]
    shell.extend((0.102 * cos(pi * i / 8), 0.008 + 0.10 * sin(pi * i / 8)) for i in range(9))
    part.profile(outline, -0.012, 0.003, "Anodized Aluminum")
    part.profile(shell, -0.092, -0.012, "Anodized Aluminum")
    part.box(-0.083, 0.083, -0.083, -0.015, -0.033, -0.021, "Dark Steel")
    for x in (-0.061, -0.037, -0.013, 0.011, 0.035, 0.059):
        part.box(x, x + 0.008, -0.077, -0.019, -0.038, -0.033, "Zinc")


def louver(part, width, height, blades):
    x, z, border = width / 2, height / 2, 0.018
    for edge in (-x, x - border):
        part.box(edge, edge + border, -0.032, 0.006, -z, z, "Anodized Aluminum")
    for edge in (-z, z - border):
        part.box(-x + border, x - border, -0.032, 0.006, edge, edge + border, "Anodized Aluminum")
    step = (height - 2 * border) / blades
    for i in range(blades):
        low = -z + border + i * step
        part.box(-x + border, x - border, -0.027, 0.001, low, low + step * 0.55, "Zinc")


def soffit_vent(part):
    for side in (-0.5, 0.36):
        part.box(-0.5, 0.5, side, side + 0.14, -0.003, 0.003, "Anodized Aluminum")
    for i in range(13):
        x = -0.5 + i * 0.081
        part.box(x, x + 0.028, -0.36, 0.36, -0.002, 0.004, "Anodized Aluminum")


def joint_timber(part):
    part.box(-JOINT_TIMBER_HALF_WIDTH, JOINT_TIMBER_HALF_WIDTH, -0.5, 0.5, -JOINT_TIMBER_DEPTH, 0, "Wood")


def rafter(part, length=1, grade=.5, cut='PLUMB'):
    bevel = .005
    w, d = .035, RAFTER_DEPTH
    profile = [(-w+bevel,-d), (w-bevel,-d), (w,-d+bevel), (w,-bevel),
               (w-bevel,0), (-w+bevel,0), (-w,-bevel), (-w,-d+bevel)]
    if cut == 'LEVEL':
        threshold = d-min(.041,grade*.10,length*.25*grade)
        # The additional break puts the sawn underside on a horizontal world plane.
        profile = [*profile[:3], (w,-threshold), *profile[3:7], (-w,-threshold), profile[7]]
    size = len(profile)
    part.vertices.extend((x,-length/2+(min(length*.40,(d+z)*grade) if cut == 'PLUMB'
                                    else max(0,(-z-threshold)/max(grade,.001))),z) for x,z in profile)
    part.vertices.extend((x,length/2,z) for x,z in profile)
    part.faces.extend((tuple(range(size)),tuple(range(2*size-1,size-1,-1))))
    for i in range(size):
        j = (i+1)%size
        part.faces.append((j,i,i+size,j+size))
    part.roles.extend(['Wood']*len(part.faces))


def chain_link(part):
    ring, wire = 20, 8
    for i in range(ring):
        a = 2*pi*i/ring
        for j in range(wire):
            b = 2*pi*j/wire
            thickness = .0045*cos(b)
            part.vertices.append(((.020+thickness)*cos(a),.0045*sin(b),(.042+thickness)*sin(a)))
    for i in range(ring):
        for j in range(wire):
            a,b = i*wire, ((i+1)%ring)*wire
            k = (j+1)%wire
            part.faces.append((a+j,a+k,b+k,b+j))
            part.roles.append('Bronze')


def box_hanger(part):
    gutter_hanger(part)
    part.box(-.015,.015,-.136,.021,-.094,-.087,'Zinc')
    part.box(-.015,.015,-.139,-.132,-.094,-.006,'Zinc')


def box_bracket(part):
    for x in (-.028,.023):
        part.box(x,x+.005,-.035,.058,-.013,.013,'Zinc')
    part.box(-.028,.028,-.035,-.030,-.013,.013,'Zinc')
    part.box(-.034,.034,.052,.065,-.026,.026,'Zinc')


SASH_SPECS = {
    TIMBER_SASH: dict(frame="Wood Rail", glass="Window Glass", stile=.060),
    ALUMINUM_SASH: dict(frame="Anodized Aluminum", glass="Window Glass", stile=.034),
    FROSTED_SASH: dict(frame="Bronze", glass="Frosted Glass", stile=.045),
}


def sized_sash(slot, style, width, height):
    return f"facade.sash/{slot}/{style}/{width:.5f}/{height:.5f}"


def legacy_sash_slot(collection):
    parts = str(collection.get(KIT_TAG,'')).split(':')
    return next((slot for slot in SASH_SPECS if len(parts)==3 and parts[:2]==['facade-v1',str(slot)]),None)


def sized_rafter(cut, length, grade):
    return f"facade.rafter/{cut}/{length:.5f}/{grade:.6f}"


def fitted_collection(key, scale, bank=None):
    family, *fields = key.split('/')
    part = Component()
    if family == 'facade.sash':
        raw_slot, style, width, height = fields
        slot = int(raw_slot)
        title = PARTS[slot][0] if style == 'SLIDING' else dict((k,t) for k,t,_ in WINDOW_STYLES)[style]
        sash(part, **SASH_SPECS[slot], width=float(width), height=float(height), style=style)
        tag = f"facade-v1:{slot}:metric:{style}:{width}:{height}"
    else:
        cut, length, grade = fields
        title = f"Roof rafter · {cut.title()}"
        rafter(part, float(length), float(grade), cut)
        tag = f"facade-v1:{RAFTER_SLOT}:metric:{cut}:{length}:{grade}"
    return component_collection(tag, title, part, scale, bank)


PARTS = {
    SHUTTER_POCKET: ("Wood storm-shutter pocket", shutter_pocket),
    WINDOW_GRILLE: ("Window grille", grille),
    OUTDOOR_UNIT: ("Outdoor AC unit", outdoor_unit),
    ROLLER_SHUTTER: ("Storefront roller shutter", roller_shutter),
    SERVICE_METER: ("Electric service meter", meter),
    WOOD_GRILLE: ("Timber lattice", wood_lattice),
    TIMBER_SASH: ("Timber sliding sash", partial(sash, frame="Wood Rail", glass="Window Glass", stile=0.060)),
    ALUMINUM_SASH: ("Aluminum sliding sash", partial(sash, frame="Anodized Aluminum", glass="Window Glass", stile=0.034)),
    FROSTED_SASH: ("Frosted service sash", partial(sash, frame="Bronze", glass="Frosted Glass", stile=0.045)),
    WALL_AC: ("Wall-mounted outdoor AC unit", wall_unit),
    RAFTER_SLOT: ("Roof rafter", rafter),
    PURLIN_SLOT: ("Roof purlin", lambda part: part.box(-0.0525, 0.0525, -0.5, 0.5, -0.15, 0, "Wood")),
    RIDGE_BEAM_SLOT: ("Ridge beam", lambda part: part.box(-0.07, 0.07, -0.5, 0.5, -0.18, 0, "Wood")),
    WALL_PLATE_SLOT: ("Eave wall plate", lambda part: part.box(-0.0625, 0.0625, -0.5, 0.5, -WALL_PLATE_DEPTH, 0, "Wood")),
    HIP_TIMBER_SLOT: ("Hip timber", joint_timber),
    VALLEY_TIMBER_SLOT: ("Valley timber", joint_timber),
    GUTTER_HANGER_SLOT: ("Eaves gutter hanger", gutter_hanger),
    PIPE_BRACKET_SLOT: ("Downpipe wall bracket", pipe_bracket),
    EXHAUST_VENT_SLOT: ("Round wall vent hood", vent_hood),
    GABLE_VENT_SLOT: ("Gable louver", partial(louver, width=0.36, height=0.29, blades=6)),
    FOUNDATION_VENT_SLOT: ("Foundation grille", partial(louver, width=0.36, height=0.13, blades=4)),
    SOFFIT_VENT_SLOT: ("Soffit ventilation insert", soffit_vent),
    OUTDOOR_SOCKET: ("Weatherproof double outlet", outdoor_socket),
    CHAIN_LINK: ("Bronze rain chain link", chain_link),
    BOX_HANGER: ("Box gutter hanger", box_hanger),
    BOX_BRACKET: ("Square downpipe bracket", box_bracket),
}

VENT_KITS = (EXHAUST_VENT_SLOT, GABLE_VENT_SLOT, FOUNDATION_VENT_SLOT)


def material(role):
    name = f"BuilderPro · Component · {role}"
    existing = bpy.data.materials.get(name)
    if existing is not None and existing.get(KIT_TAG) == role:
        return existing
    data = bpy.data.materials.new(name)
    data[KIT_TAG] = role
    color, roughness, metallic = MATERIALS[role]
    data.diffuse_color = color
    data.use_nodes = True
    shader = data.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = color
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    if role in ("Window Glass", "Frosted Glass"):
        shader.inputs["Transmission Weight"].default_value = 0.92 if role == "Window Glass" else 0.72
    if role == "Emissive Entry":
        shader.inputs["Emission Color"].default_value = (1.0, 0.74, 0.36, 1)
        shader.inputs["Emission Strength"].default_value = 3.8
    return data


def collection_for(slot, scale, bank=None):
    name, _ = PARTS[slot]
    key = "equipment:weatherproof-double-outlet" if slot == OUTDOOR_SOCKET else f"facade-v1:{slot}"
    return component_collection(key, name, component(slot), scale, bank)


@cache
def component(slot):
    part = Component()
    PARTS[slot][1](part)
    return part


@cache
def component_bounds(slot):
    return tuple((min(values), max(values)) for values in zip(*component(slot).vertices))


def component_collection(key, name, part, scale, bank=None):
    def create(data):
        data.from_pydata([tuple(v / scale for v in point) for point in part.vertices], [], part.faces)
        roles = {role: index for index, role in enumerate(dict.fromkeys(part.roles))}
        for role in roles:
            data.materials.append(material(role))
        data.polygons.foreach_set("material_index", [roles[role] for role in part.roles])

    return generated_collection(f"{key}:{scale:.9g}", f"BuilderPro · {name}", create, scale, bank)
