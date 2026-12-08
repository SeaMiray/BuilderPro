"""Create original, editable examples in the current scene."""

from contextlib import contextmanager
from math import pi
from uuid import uuid4

import bpy
from bpy.props import EnumProperty
from mathutils import Matrix, Vector

from . import facade_kits, roof_kits, wall_roles
from .construction_methods import METHODS, defaults_for
from .kit_library import PrototypeBank, box_uv


OWNER = "builderpro_starter_id"
KIND = "builderpro_starter_kind"
CUTTER_MATERIAL = "builderpro_starter_cutter_material"

STARTERS = (
    ('SHELL', "Create starter shell", "Add an editable shell with BuilderPro face role materials"),
    ('METHODS', "Create six-method showcase", "Compare all six residential construction methods on identical lots"),
    ('ORIENTATION', "Create OrientationChecker", "Check +X, exterior −Y, +Z and the scene's meter scale"),
    ('PARTS', "Create part templates", "Add editable window, door, sweep profile, tile and trim examples"),
)


@contextmanager
def starter_collection(context, kind, title):
    collection = bpy.data.collections.new(f"BuilderPro · {title}")
    collection[OWNER] = uuid4().hex
    collection[KIND] = kind
    units = context.scene.unit_settings
    scale = units.scale_length if units.system != 'NONE' else 1.0
    try:
        context.scene.collection.children.link(collection)
        yield collection, context.scene.cursor.location.copy(), scale
    except Exception:
        for obj in list(collection.all_objects):
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if isinstance(data, bpy.types.Mesh) and not data.users:
                bpy.data.meshes.remove(data)
            elif isinstance(data, bpy.types.Curve) and not data.users:
                bpy.data.curves.remove(data)
        for child in reversed(tuple(collection.children_recursive)):
            bpy.data.collections.remove(child)
        bpy.data.collections.remove(collection)
        raise


def add_mesh(collection, name, vertices, faces, at, scale):
    data = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
    obj.location = at
    vertices = [tuple(v / scale for v in point) for point in vertices]
    data.from_pydata(vertices, [], faces)
    data.update()
    box_uv(data, 'UVMap', vertices, scale)
    return obj


def add_component(collection, name, part, at, scale, materials=None):
    obj = add_mesh(collection, name, part.vertices, part.faces, at, scale)
    materials = materials or {}
    indices = {}
    for role in dict.fromkeys(part.roles):
        indices[role] = len(obj.data.materials)
        obj.data.materials.append(materials.get(role) or facade_kits.material(role))
    obj.data.polygons.foreach_set('material_index', [indices[role] for role in part.roles])
    return obj


def add_label(collection, body, at, scale, size, material=None, upright=True):
    data = bpy.data.curves.new(body, 'FONT')
    data.body = body
    data.size = size / scale
    data.align_x = 'CENTER'
    if material is not None:
        data.materials.append(material)
    obj = bpy.data.objects.new(body, data)
    collection.objects.link(obj)
    obj.location = at
    obj.rotation_euler.x = pi / 2 if upright else 0
    return obj


def guide_material(label, color):
    name = f"BuilderPro · Starter · {label}"
    material = next((mat for mat in bpy.data.materials if mat.get(KIND) == name), None)
    if material is None:
        material = bpy.data.materials.new(name)
        material[KIND] = name
        material.diffuse_color = color
    return material


def create_starter_shell(context):
    with starter_collection(context, 'SHELL', "Starter shell") as (collection, origin, scale):
        part = facade_kits.Component()
        part.box(-3, 3, -2, 2, 0, 3, '')
        obj = add_mesh(collection, "Starter shell · 6 × 4 × 3 m", part.vertices, part.faces, origin, scale)
        obj.hide_render = True
        for role in wall_roles.ROLE_LABELS:
            wall_roles.material_index(obj.data, role)
        roles = ('WALL_A', 'BASE_C', 'BASE_D', 'BASE_B', 'ROOF_FLAT', 'BASE_A')
        for polygon, role in zip(obj.data.polygons, roles):
            polygon.material_index = wall_roles.material_index(obj.data, role)
        return collection


def create_method_examples(context):
    from . import BuildStage, apply_build, create_footprint, generation_defaults

    stage = BuildStage()
    stage.bank = PrototypeBank()
    defaults = generation_defaults()
    try:
        with starter_collection(context, 'METHODS', "Six construction methods") as (collection, origin, scale):
            lots = []
            for index, (method, label, _) in enumerate(METHODS):
                at = origin + Vector((13 * (index % 3), 15 * (index // 3), 0)) / scale
                source = create_footprint(collection, at, 9, 7, scale, name=f"{label} · Footprint")
                settings = defaults | defaults_for(method, 'HEISEI') | {'construction_method': method, 'seed': 42}
                lots.append((source, settings, label, at))
            context.view_layer.update()
            for source, settings, label, at in lots:
                target = apply_build(collection, source, settings, stage.prepare(context, source, None, settings))
                target.name = label
                source.hide_set(True, view_layer=context.view_layer)
                add_label(collection, label, at + Vector((0, -5.2, .04)) / scale, scale, .33)
            if stage.bank.collection is not None:
                stage.bank.collection[OWNER] = collection[OWNER]
            return collection
    finally:
        stage.clean()


def create_orientation_checker(context):
    with starter_collection(context, 'ORIENTATION', "OrientationChecker") as (collection, origin, scale):
        pivot = bpy.data.objects.new("Part origin · X0 Y0 Z0", None)
        collection.objects.link(pivot)
        pivot.location = origin
        pivot.empty_display_type = 'SPHERE'
        pivot.empty_display_size = .05 / scale
        axes = (
            ('+X', 'wall right', 'Y', pi / 2, (1.0, .04, .06, 1), (1.02, -.08, .03)),
            ('−Y', 'outside', 'X', pi / 2, (.04, .65, .14, 1), (.03, -1.15, .01)),
            ('+Z', 'up', 'X', 0, (.04, .24, 1.0, 1), (0, -.04, 1.1)),
        )
        for axis, label, rotation_axis, angle, color, text_position in axes:
            # Rotate a metre-long arrow from +Z without changing its handedness.
            part = facade_kits.Component()
            for width, z in ((.017, 0), (.017, .865), (.062, .865)):
                part.vertices.extend((x, y, z) for x, y in
                                     ((-width, -width), (width, -width), (width, width), (-width, width)))
            part.vertices.append((0, 0, 1))
            part.faces.append((3, 2, 1, 0))
            for i in range(4):
                j = (i + 1) % 4
                part.faces.extend(((i, j, j+4, i+4), (i+4, j+4, j+8, i+8), (i+8, j+8, 12)))
            part.roles = [''] * len(part.faces)
            rotation = Matrix.Rotation(angle, 3, rotation_axis)
            part.vertices = [rotation @ Vector(point) for point in part.vertices]
            material = guide_material(axis, color)
            title = f"{axis} · {label} · 1 m"
            arrow = add_component(collection, title, part, origin, scale, {'': material})
            arrow[KIND] = axis
            add_label(collection, title, origin + Vector(text_position) / scale, scale, .10, material,
                      upright=axis != '−Y')
        return collection


def create_part_templates(context):
    with starter_collection(context, 'PARTS', "Part templates") as (collection, origin, scale):
        def shelf_part(kind, title, offset, part, materials=None):
            asset = bpy.data.collections.new(f"BuilderPro · Template · {title}")
            collection.children.link(asset)
            asset[OWNER], asset[KIND] = collection[OWNER], kind
            position = origin + Vector((offset, 0, 0)) / scale
            asset.instance_offset = position
            add_component(asset, title, part, position, scale, materials)
            add_label(collection, title, position + Vector((0, -.88, .04)) / scale, scale, .16)
            return asset

        window = facade_kits.Component()
        facade_kits.sash(window, 'Anodized Aluminum', 'Window Glass', .034, 1.20, .95)
        window.box(-.58, .58, -.24, .30, -.455, .455, 'Cutter')
        marker = guide_material("Embedded opening cutter", (.78, .09, .24, 1))
        asset = shelf_part('WINDOW', "Window · embedded cutter", 0, window, {'Cutter': marker})
        asset[CUTTER_MATERIAL] = marker

        door = facade_kits.Component()
        facade_kits.entry_door(door, .92, 2.10, 'SWING')
        shelf_part('DOOR', "Door · bottom origin", 2.7, door)

        tile = facade_kits.Component()
        tile.vertices, tile.faces, _ = roof_kits.shape(roof_kits.FIELD)
        tile.roles = ['Ceramic'] * len(tile.faces)
        shelf_part('TILE', "Roof field tile", 4.9, tile, {'Ceramic': roof_kits.ceramic('KAWARA_IBUSHI')})

        trim = facade_kits.Component()
        trim.profile([(-.5, -.062), (.5, -.062), (.5, .062), (-.5, .062)], -.061, .006, 'Wood Rail')
        trim.box(-.5, .5, -.095, -.061, -.035, .035, 'Wood')
        trim.box(-.5, .5, -.112, -.095, .015, .028, 'Zinc')
        shelf_part('TRIM', "Trim · runs along +X", 6.65, trim)

        profile = [(0, 0, 0), (.18, 0, 0), (.18, .027, 0), (.052, .027, 0), (.052, .095, 0), (0, .095, 0)]
        at = origin + Vector((8.2, 0, 0)) / scale
        data = bpy.data.curves.new("Sweep profile · XY curve", 'CURVE')
        data.dimensions = '2D'
        spline = data.splines.new('POLY')
        spline.points.add(len(profile) - 1)
        spline.use_cyclic_u = True
        for point, coordinates in zip(spline.points, profile):
            point.co = (*(value / scale for value in coordinates), 1)
        curve = bpy.data.objects.new(data.name, data)
        collection.objects.link(curve)
        curve.location = at
        curve[KIND] = 'PROFILE_CURVE'
        mesh = add_mesh(collection, "Sweep profile · XY mesh", profile, [tuple(range(len(profile)))],
                        at + Vector((.32, 0, 0)) / scale, scale)
        mesh[KIND] = 'PROFILE_MESH'
        mesh.data.materials.append(facade_kits.material('Wood Rail'))
        add_label(collection, "XY sweep profile · Curve / Mesh", at + Vector((.22, -.55, .04)) / scale, scale, .14)
        return collection


class BUILDERPRO_OT_add_starter(bpy.types.Operator):
    bl_idname = "builderpro.add_starter"
    bl_label = "BuilderPro: Add Starter Template"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Template", items=STARTERS)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None and context.scene.is_editable

    @classmethod
    def description(cls, context, properties):
        return next(description for key, _, description in STARTERS if key == properties.kind)

    def execute(self, context):
        create = {'SHELL': create_starter_shell, 'METHODS': create_method_examples,
                  'ORIENTATION': create_orientation_checker, 'PARTS': create_part_templates}[self.kind]
        try:
            collection = create(context)
        except (ValueError, RuntimeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        self.report({'INFO'}, f"Added {collection.name} at the 3D cursor")
        return {'FINISHED'}
