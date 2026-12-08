"""Original Blender meshes for the built-in ceramic roof modules."""

from math import cos, pi, sin

import bpy

from .kit_library import KIT_TAG, generated_collection
from .facade_kits import Component, component_collection


FIELD = 11
EAVES = 15
RIDGE = 16
WORK_WIDTH = 0.265
WORK_COURSE = 0.237
RIDGE_LENGTH = 0.32
CERAMIC_COVERS = ('KAWARA_IBUSHI', 'KAWARA_GLAZE')
ROOF_COVERS = (
    ('DEFAULT', 'Plain roof', ''),
    ('KAWARA_IBUSHI', 'Silver-grey Japanese tile', ''),
    ('KAWARA_GLAZE', 'Glazed Japanese tile', ''),
    ('METAL', 'Standing seam metal', ''),
    ('SLATE', 'Stepped roofing slate', ''),
    ('MODULAR', 'Modular 4-piece roof', ''),
)
MODULAR_SLOTS = ('roof.mod_middle', 'roof.mod_side', 'roof.mod_corner_out', 'roof.mod_corner_in')
NAMES = {FIELD: "Field tile", EAVES: "Eaves tile", RIDGE: "Ridge cap"}


def closed_strip(rows, skin):
    columns = len(rows[0])
    vertices = [point for row in rows for point in row]
    count = len(vertices)
    vertices.extend((x, y, z - skin) for x, y, z in vertices[:])
    faces = []
    for j in range(len(rows) - 1):
        for i in range(columns - 1):
            index = j * columns + i
            top = (index, index + 1, index + columns + 1, index + columns)
            faces.append(top)
            faces.append(tuple(k + count for k in reversed(top)))
    boundary = (list(range(columns))
                + [i * columns - 1 for i in range(2, len(rows) + 1)]
                + list(range(count - 2, count - columns - 1, -1))
                + [i * columns for i in range(len(rows) - 2, 0, -1)])
    surface_count = len(faces)
    for a, b in zip(boundary, boundary[1:] + boundary[:1]):
        faces.append((b, a, a + count, b + count))
    return vertices, faces, surface_count


def shape(slot):
    if slot == RIDGE:
        sections = [(-0.163, 0.83), (-0.142, 1.0), (0.14, 1.0), (0.162, 0.86)]
        profile = [(cos(i * pi / 10) * -0.125, 0.023 + sin(i * pi / 10) * 0.082)
                   for i in range(11)]
        # Columns always progress along local X for outward normals.
        return closed_strip([[(x, y, z * scale) for x, scale in sections] for y, z in profile], 0.012)
    curve = [(-0.143, 0.015), (-0.119, 0.014), (-0.081, 0.013), (-0.047, 0.01),
             (0.002, 0.013), (0.037, 0.027), (0.067, 0.048), (0.098, 0.053), (0.137, 0.032)]
    ends = [(-0.153 if slot == EAVES else -0.136, 0.010), (-0.106, 0.006),
            (0.104, 0.0), (0.145, -0.004)]
    return closed_strip([[(x, y, z + shift) for x, z in curve] for y, shift in ends],
                        0.017 if slot == EAVES else 0.011)


def ceramic(cover):
    name = "BuilderPro · " + ("Glazed ceramic" if cover == 'KAWARA_GLAZE' else "Silver-grey ceramic")
    material = bpy.data.materials.get(name)
    if material is not None and material.get(KIT_TAG) == cover:
        return material
    material = bpy.data.materials.new(name)
    material[KIT_TAG] = cover
    material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    shader = nodes.get("Principled BSDF")
    is_glazed = cover == 'KAWARA_GLAZE'
    dark, bright = ((0.065, 0.084, 0.092, 1), (0.12, 0.15, 0.16, 1)) if is_glazed else (
        (0.115, 0.13, 0.138, 1), (0.20, 0.21, 0.22, 1))
    material.diffuse_color = bright
    shader.inputs["Roughness"].default_value = 0.28 if is_glazed else 0.48
    ramp = nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].color = dark
    ramp.color_ramp.elements[1].color = bright
    links.new(nodes.new('ShaderNodeObjectInfo').outputs["Random"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], shader.inputs["Base Color"])
    return material


def collection_for(slot, cover, scale, bank=None):
    key = f"ceramic-v1:{cover}:{slot}:{scale:.9g}"
    name = f"BuilderPro · {NAMES[slot]} · {cover.removeprefix('KAWARA_').title()}"

    def create(data):
        vertices, faces, surface_count = shape(slot)
        data.from_pydata([(x / scale, y / scale, z / scale) for x, y, z in vertices], [], faces)
        for polygon in data.polygons[:surface_count]:
            polygon.use_smooth = True
        data.materials.append(ceramic(cover))

    return generated_collection(key, name, create, scale, bank)


def ridge_flashing(part):
    profile = [(-.146,.010), (-.146,.021), (-.023,.067), (.023,.067), (.146,.021),
               (.146,.010), (.022,.056), (-.022,.056)]
    strip = Component()
    strip.profile(profile[::-1], -.5,.5,'Dark Steel')
    part.append(strip, lambda x,y,z: (y,-x,z))


def ridge_vent(part):
    ridge_flashing(part)
    part.box(-.5,.5,-.086,.086,.046,.082,'Dark Steel')
    for side in (-1,1):
        for i in range(16):
            a = -.48 + i*.060
            part.box(a,a+.015,side*.061-.015,side*.061+.015,.081,.107,'Dark Steel')
    part.box(-.5,.5,-.085,.085,.107,.127,'Zinc')


def snow_guard(part):
    part.box(-.022,.022,-.112,.045,-.022,.002,'Zinc')
    part.profile([(-.070,.008),(.070,.008),(.061,.064),(.041,.076),(-.041,.076),(-.061,.064)],
                 -.045,-.031,'Dark Steel')
    for x in (-.047,.033):
        part.box(x,x+.014,-.041,.034,.007,.035,'Zinc')


def oni_tile(part):
    part.profile([(-.157,-.012),(.157,-.012),(.147,.135),(.123,.113),(.11,.188),(.067,.170),
                  (0,.224),(-.067,.170),(-.11,.188),(-.123,.113),(-.147,.135)],-.062,.029,'Dark Steel')
    part.disk(0,.095,.042,-.073,-.056,'Zinc',20)
    part.disk(0,.095,.026,-.080,-.070,'Dark Steel',16)
    for x in (-.085,.085):
        part.disk(x,.057,.021,-.071,-.056,'Zinc',12)


def sleeve_tile(part):
    strip = Component()
    strip.profile([(-.104,-.079),(-.070,-.079),(-.070,-.014),(.107,-.006),(.107,.012),
                   (-.081,.022),(-.104,.004)],-.5,.5,'Dark Steel')
    part.append(strip, lambda x,y,z: (-y,x,z))


def purlin_nose(part):
    part.box(-.0525,.0525,-.125,.090,-.139,0,'Wood')
    part.profile([(-.045,-.128),(.045,-.128),(.050,-.119),(.050,-.010),
                  (-.050,-.010),(-.050,-.119)],-.132,-.121,'Wood Rail')


def mod_middle(part):
    part.box(-.16, .16, -.15, .15, .0, .022, 'Dark Steel')
    part.box(-.14, .14, -.14, .14, .022, .036, 'Zinc')


def mod_side(part):
    part.box(-.16, .16, -.15, .15, .0, .022, 'Dark Steel')
    part.box(-.16, -.08, -.15, .15, .022, .052, 'Zinc')


def mod_corner_out(part):
    part.box(-.16, .16, -.15, .15, .0, .022, 'Dark Steel')
    part.box(-.16, -.08, -.15, .15, .022, .055, 'Zinc')
    part.box(-.16, .16, -.15, -.07, .022, .055, 'Zinc')


def mod_corner_in(part):
    part.box(-.16, .16, -.15, .15, .0, .022, 'Dark Steel')
    part.box(.08, .16, -.15, .15, .022, .055, 'Zinc')


DETAILS = {
    'roof.slate_ridge': ('Slate ridge flashing', ridge_flashing),
    'roof.ridge_vent': ('Ventilated ridge flashing', ridge_vent),
    'roof.snow_guard': ('Snow guard', snow_guard),
    'roof.oni_tile': ('Onigawara ridge end tile', oni_tile),
    'roof.sleeve_tile': ('Ceramic verge tile', sleeve_tile),
    'roof.purlin_nose': ('Exposed purlin end', purlin_nose),
    'roof.mod_middle': ('Modular roof middle piece', mod_middle),
    'roof.mod_side': ('Modular roof edge piece', mod_side),
    'roof.mod_corner_out': ('Modular roof outer corner piece', mod_corner_out),
    'roof.mod_corner_in': ('Modular roof inner corner piece', mod_corner_in),
}


def detail_collection(key, scale, bank=None):
    title, draw = DETAILS[key]
    part = Component()
    draw(part)
    return component_collection(key, title, part, scale, bank)
