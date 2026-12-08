"""Verify imported wall kit origins, real opening dimensions and shared cutter placement."""

from collections import Counter
from math import isclose
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy
from mathutils.bvhtree import BVHTree

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.facade_kits import Component
from extension.modules import MODULE_SCALE, MODULE_SLOT
from extension.shell import FACE_ROLE


extension.register()
context = bpy.context
frame_mat = bpy.data.materials.new('Shelf window frame')
trim_mat = bpy.data.materials.new('Window handle')
marker_mat = bpy.data.materials.new('Opening marker')
door_mat = bpy.data.materials.new('Bottom-origin door')


def mesh_object(name, vertices, faces, collection, scale=1):
    data = bpy.data.meshes.new(name)
    data.from_pydata([(x/scale, y/scale, z/scale) for x, y, z in vertices], [], faces)
    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
    return obj


def material_faces(obj, mat):
    return [poly for poly in obj.data.polygons if obj.data.materials[poly.material_index] == mat]


def face_extent(obj, faces, axis, scale):
    values = [obj.data.vertices[i].co[axis] * scale for poly in faces for i in poly.vertices]
    return min(values), max(values)


def near(a, b):
    return isclose(a, b, abs_tol=.001)


def bounds_equal(measured, expected):
    assert all(near(a, b) for a, b in zip(measured, expected)), (measured, expected)


def openings(building):
    return BVHTree.FromPolygons([v.co for v in building.data.vertices],
                                [tuple(p.vertices) for p in building.data.polygons])


for scale in (1, .5):
    context.scene.unit_settings.system = 'METRIC'
    context.scene.unit_settings.scale_length = scale
    kit = bpy.data.collections.new(f'Shelf windows {scale}')
    context.scene.collection.children.link(kit)
    root = bpy.data.objects.new('Window set root', None)
    kit.objects.link(root)
    root.location = (0, -6.33, 0)
    original_shelf = root.location.copy()
    geom = Component()
    geom.box(-.60, .60, -.026, .005, -.55, .55, 'Frame')
    geom.box(-.60, .60, -.45, .32, -.55, .55, 'Cutter')
    # Purchased wall axes use X horizontal, Y up and +Z outward.
    window = mesh_object('Window and embedded cutter', [(x, z, -y) for x, y, z in geom.vertices],
                         geom.faces, kit, scale)
    window.parent = root
    window.data.materials.append(frame_mat)
    window.data.materials.append(marker_mat)
    window.data.polygons.foreach_set('material_index', [int(role == 'Cutter') for role in geom.roles])
    handle = mesh_object('Separate handle', [(-.03, -.04, 0), (.03, -.04, 0), (.03, .04, 0), (-.03, .04, 0)],
                         [(0, 1, 2, 3)], kit, scale)
    handle.parent = root
    handle.location = (.27/scale, .18/scale, .055/scale)
    handle.data.materials.append(trim_mat)
    shell = mesh_object('Four walls', [(x, y, z) for z in (0, 3) for x,y in ((-2, -2), (2,-2),(2,2),(-2,2))],
                        [(0,1,5,4), (1,2,6,5), (2,3,7,6), (3,0,4,7)], context.collection, scale)
    shell.data.attributes.new(FACE_ROLE, 'INT', 'FACE').data.foreach_set('value', [1]*4)
    extension.select(context, shell)
    assert bpy.ops.builderpro.bind_module(slot=1, collection_name=kit.name, axes='AUTO_BUILDING',
                                         cutter_material_name=marker_mat.name) == {'FINISHED'}
    assert bpy.ops.builderpro.wall_layout(slot=1, pattern='SINGLE') == {'FINISHED'}
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    building = context.object
    assert Counter(slot.value for slot in building.data.attributes[MODULE_SLOT].data if slot.value) == {1: 4}
    graph = openings(building)
    assert graph.ray_cast((0, -3/scale, 1.5/scale), (0, 1, 0), 2/scale)[0] is None
    assert graph.ray_cast((.62/scale, -3/scale, 1.5/scale), (0, 1, 0), .99/scale)[0] is None
    assert graph.ray_cast((.62/scale, -3/scale, 1.5/scale), (0, 1, 0), 1.25/scale)[0] is not None
    assert bpy.ops.builderpro.bake() == {'FINISHED'}
    baked = context.object
    frame = [poly for poly in material_faces(baked, frame_mat)
             if all(baked.data.vertices[i].co.y * scale < -1.7 for i in poly.vertices)]
    bounds_equal(face_extent(baked, frame, 0, scale), (-.60, .60))
    bounds_equal(face_extent(baked, frame, 2, scale), (.95, 2.05))
    assert not material_faces(baked, marker_mat)
    handles = [poly for poly in material_faces(baked, trim_mat)
               if all(baked.data.vertices[i].co.y * scale < -1.7 for i in poly.vertices)]
    bounds_equal(face_extent(baked, handles, 0, scale), (.24, .30))
    bounds_equal(face_extent(baked, handles, 2, scale), (1.64, 1.72))
    assert root.location == original_shelf and window.parent == root and handle.parent == root
    assert list(kit.objects) == [root, window, handle]

    # The same shelf kit also follows the footprint entry point.
    assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
    assert bpy.ops.builderpro.bind_module(slot=1, collection_name=kit.name, axes='AUTO_BUILDING',
                                         cutter_material_name=marker_mat.name) == {'FINISHED'}
    assert bpy.ops.builderpro.generate(style='FLAT', floors=1, bay_width=8) == {'FINISHED'}
    assert sum(slot.value == 1 for slot in context.object.data.attributes[MODULE_SLOT].data) == 4

    door_kit = bpy.data.collections.new(f'Shelf door {scale}')
    context.scene.collection.children.link(door_kit)
    door = mesh_object('Door with bottom origin', [(-.46, 0, 0), (.46, 0, 0), (.46, 0, 2.10), (-.46, 0, 2.10)],
                       [(0, 1, 2, 3)], door_kit, scale)
    door.data.materials.append(door_mat)
    door.location = (5, -6.33, 2)
    # Explicit instance offsets have precedence and are already applied by Collection Info.
    door_kit.instance_offset = door.location
    cutter_part = Component()
    cutter_part.box(-.46, .46, -.45, .32, 0, 2.10, 'Cutter')
    cutter = mesh_object('Separate door cutter', cutter_part.vertices, cutter_part.faces, context.collection, scale)
    cutter.location = door.location
    source = mesh_object('Door wall', [(-2, 0, 0), (2, 0, 0), (2, 0, 3), (-2, 0, 3)],
                         [(0, 1, 2, 3)], context.collection, scale)
    source.data.attributes.new(FACE_ROLE, 'INT', 'FACE').data[0].value = 1
    extension.select(context, source)
    assert bpy.ops.builderpro.bind_module(slot=1, collection_name=door_kit.name, cutter_name=cutter.name) == {'FINISHED'}
    assert bpy.ops.builderpro.wall_layout(slot=1, pattern='SINGLE', vertical='BOTTOM', fit_size=True,
                                         opening_width=.92, opening_height=2.10) == {'FINISHED'}
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    door_building = context.object

    def check_door(obj, centered):
        [anchor] = [i for i, slot in enumerate(obj.data.attributes[MODULE_SLOT].data) if slot.value]
        assert near(obj.data.vertices[anchor].co.z * scale, 1.13 if centered else .08)
        assert near(obj.data.attributes[MODULE_SCALE].data[anchor].vector.z, 1)
        ray = openings(obj)
        assert ray.ray_cast((0, -1/scale, 2.17/scale), (0, 1, 0), 2/scale)[0] is None
        assert ray.ray_cast((0, -1/scale, 2.19/scale), (0, 1, 0), 2/scale)[0] is not None
        extension.select(context, obj)
        assert bpy.ops.builderpro.bake() == {'FINISHED'}
        door_faces = material_faces(context.object, door_mat)
        bounds_equal(face_extent(context.object, door_faces, 2, scale), (.08, 2.18))
        bounds_equal(face_extent(context.object, door_faces, 0, scale), (-.46, .46))

    check_door(door_building, False)
    extension.select(context, source)
    assert bpy.ops.builderpro.bind_module(slot=1, collection_name=door_kit.name, center_origin=True) == {'FINISHED'}
    extension.select(context, door_building)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    check_door(door_building, True)
    assert door.location == cutter.location == door_kit.instance_offset
    print(f'Phase 5 scale {scale}: four shelf windows, 0.920 m × 2.100 m bottom-origin door')

legacy = bpy.data.collections.new('Existing BuilderPro collection coordinates')
legacy_part = mesh_object('Intentionally offset facade part',
                          [(-.4, 0, -.5), (.4, 0, -.5), (.4, 0, .5), (-.4, 0, .5)], [(0, 1, 2, 3)],
                          legacy, scale)
legacy_part.location.y = -.25/scale
legacy_part.data.materials.append(frame_mat)
legacy_shell = mesh_object('Existing wall', [(-2, 0, 0), (2, 0, 0), (2, 0, 3), (-2, 0, 3)],
                           [(0, 1, 2, 3)], context.collection, scale)
legacy_shell.data.attributes.new(FACE_ROLE, 'INT', 'FACE').data[0].value = 1
# Simulate a saved binding with no new origin option.
legacy_shell[extension.modules.collection_key(1)] = legacy
extension.select(context, legacy_shell)
assert bpy.ops.builderpro.wall_layout(slot=1, mounting='SURFACE', pattern='SINGLE') == {'FINISHED'}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert bpy.ops.builderpro.bake() == {'FINISHED'}
legacy_faces = material_faces(context.object, frame_mat)
bounds_equal(face_extent(context.object, legacy_faces, 1, scale), (-.25, -.25))

with TemporaryDirectory() as directory:
    path = str(Path(directory) / 'wall-origins.blend')
    name = door_building.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    door_mat = bpy.data.materials['Bottom-origin door']
    door_building = bpy.data.objects[name]
    extension.select(context, door_building)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    check_door(door_building, True)

extension.unregister()
print('BuilderPro wall part origins and metric openings checks passed')
