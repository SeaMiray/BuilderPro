"""Original facade components shared across buildings."""

from functools import partial
from math import cos, pi, sin

import bpy

from .drainage import GUTTER_HANGER_SLOT, PIPE_BRACKET_SLOT
from .kit_library import KIT_TAG, generated_collection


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
EXHAUST_VENT_SLOT = 35
GABLE_VENT_SLOT = 36
FOUNDATION_VENT_SLOT = 37
RAFTER_DEPTH = 0.105
WALL_PLATE_DEPTH = 0.15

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
}


class Component:
    def __init__(self):
        self.vertices, self.faces, self.roles = [], [], []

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


def sash(part, frame, glass, stile):
    # The outer border is one opening unit wide and high. Sash depths stay in meters.
    for x in (-0.5, 0.5 - stile):
        part.box(x, x + stile, -0.015, 0.060, -0.5, 0.5, frame)
    for z in (-0.5, 0.5 - stile):
        part.box(-0.5 + stile, 0.5 - stile, -0.015, 0.060, z, z + stile, frame)
    for left, right, front in ((-0.5 + stile, 0.012, 0.005), (-0.012, 0.5 - stile, 0.031)):
        low, high = -0.5 + stile, 0.5 - stile
        rail = stile * 0.58
        for z in (low, high - rail):
            part.box(left, right, front, front + 0.021, z, z + rail, frame)
        for x in (left, right - rail):
            part.box(x, x + rail, front, front + 0.021, low + rail, high - rail, frame)
        part.box(left + rail, right - rail, front + 0.012, front + 0.017, low + rail, high - rail, glass)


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
    RAFTER_SLOT: ("Roof rafter", lambda part: part.box(-0.035, 0.035, -0.5, 0.5, -RAFTER_DEPTH, 0, "Wood")),
    PURLIN_SLOT: ("Roof purlin", lambda part: part.box(-0.0525, 0.0525, -0.5, 0.5, -0.15, 0, "Wood")),
    RIDGE_BEAM_SLOT: ("Ridge beam", lambda part: part.box(-0.07, 0.07, -0.5, 0.5, -0.18, 0, "Wood")),
    WALL_PLATE_SLOT: ("Eave wall plate", lambda part: part.box(-0.0625, 0.0625, -0.5, 0.5, -WALL_PLATE_DEPTH, 0, "Wood")),
    GUTTER_HANGER_SLOT: ("Eaves gutter hanger", gutter_hanger),
    PIPE_BRACKET_SLOT: ("Downpipe wall bracket", pipe_bracket),
    EXHAUST_VENT_SLOT: ("Round wall vent hood", vent_hood),
    GABLE_VENT_SLOT: ("Gable louver", partial(louver, width=0.36, height=0.29, blades=6)),
    FOUNDATION_VENT_SLOT: ("Foundation grille", partial(louver, width=0.36, height=0.13, blades=4)),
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
    return data


def collection_for(slot, scale):
    name, draw = PARTS[slot]

    def create(data):
        part = Component()
        draw(part)
        data.from_pydata([tuple(v / scale for v in point) for point in part.vertices], [], part.faces)
        roles = {role: index for index, role in enumerate(dict.fromkeys(part.roles))}
        for role in roles:
            data.materials.append(material(role))
        data.polygons.foreach_set("material_index", [roles[role] for role in part.roles])

    return generated_collection(f"facade-v1:{slot}:{scale:.9g}", f"BuilderPro · {name}", create)
