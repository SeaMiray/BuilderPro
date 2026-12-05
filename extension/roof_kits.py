"""Original Blender meshes for the built-in ceramic roof modules."""

from math import cos, pi, sin

import bpy

from .kit_library import KIT_TAG, generated_collection


FIELD = 11
EAVES = 15
RIDGE = 16
WORK_WIDTH = 0.265
WORK_COURSE = 0.237
RIDGE_LENGTH = 0.32
CERAMIC_COVERS = ('KAWARA_IBUSHI', 'KAWARA_GLAZE')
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


def collection_for(slot, cover, scale):
    key = f"ceramic-v1:{cover}:{slot}:{scale:.9g}"
    name = f"BuilderPro · {NAMES[slot]} · {cover.removeprefix('KAWARA_').title()}"

    def create(data):
        vertices, faces, surface_count = shape(slot)
        data.from_pydata([(x / scale, y / scale, z / scale) for x, y, z in vertices], [], faces)
        for polygon in data.polygons[:surface_count]:
            polygon.use_smooth = True
        data.materials.append(ceramic(cover))

    return generated_collection(key, name, create)
