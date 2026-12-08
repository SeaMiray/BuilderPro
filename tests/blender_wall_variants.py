"""Check wall candidate order, stable random placement and visual/cutter agreement."""

from collections import Counter
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy
from mathutils import Euler, Vector
from mathutils.bvhtree import BVHTree

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.facade_kits import Component
from extension.modules import MODULE_ROTATION, MODULE_SCALE, MODULE_SLOT, MODULE_VARIANT
from extension.shell import FACE_ROLE


extension.register()
context = bpy.context
marker = bpy.data.materials.new('Variant cutter marker')
outlines = (
    [(-.48, -.45), (.42, -.45), (.42, .22), (.15, .48), (-.48, .48)],
    [(-.43, -.36), (.57, -.36), (.57, .34), (-.19, .54), (-.43, .15)],
)
finishes = tuple(bpy.data.materials.new('Variant finish '+letter) for letter in 'AB')


def mesh_object(name, vertices, faces, collection):
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, [], faces)
    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
    return obj


def candidate(index, collection):
    outline = outlines[index]
    part = Component()
    part.profile(outline, -.55, .55, 'Cutter')
    vertices = [(x, -.03, z) for x, z in outline]
    faces = [tuple(range(len(vertices)))]
    faces.extend(tuple(i + len(vertices) for i in face) for face in part.faces)
    obj = mesh_object(f'{index+1} · Window', vertices+part.vertices, faces, collection)
    obj.data.materials.append(finishes[index])
    obj.data.materials.append(marker)
    for face in obj.data.polygons[1:]:
        face.material_index = 1
    return obj


def wall_source(name, kit, count, slope=.50):
    vertices = [(4*index, slope*z, z) for index in range(count+1) for z in (0., 3.)]
    faces = [(2*i, 2*i+2, 2*i+3, 2*i+1) for i in range(count)]
    source = mesh_object(name, vertices, faces, context.collection)
    source.data.attributes.new(FACE_ROLE, 'INT', 'FACE').data.foreach_set('value', [1]*count)
    extension.select(context, source)
    assert bpy.ops.builderpro.bind_module(slot=1, collection_name=kit.name,
                                         cutter_material_name=marker.name) == {'FINISHED'}
    return source


def variant_records(obj):
    attrs = obj.data.attributes
    variants = attrs.get(MODULE_VARIANT)
    return [(variants.data[i].value if variants else None, vertex.co.copy(), attrs[MODULE_SCALE].data[i].vector.copy(),
             Euler(attrs[MODULE_ROTATION].data[i].vector).to_matrix())
            for i, vertex in enumerate(obj.data.vertices) if attrs[MODULE_SLOT].data[i].value == 1]


def signature(obj):
    return [(pick, tuple(position), tuple(scale), tuple(map(tuple, rotation)))
            for pick, position, scale, rotation in variant_records(obj)]


def bake(obj):
    extension.select(context, obj)
    assert bpy.ops.builderpro.bake() == {'FINISHED'}
    baked = context.object.data
    assert all(baked.materials[face.material_index] != marker for face in baked.polygons)
    return baked


def assert_cutters_match(building, expected_count):
    records = variant_records(building)
    assert len(records) == expected_count
    surface = building.data
    wall = BVHTree.FromPolygons([v.co for v in surface.vertices], [tuple(p.vertices) for p in surface.polygons])
    baked = bake(building)
    pieces = [(face, [baked.vertices[i].co.copy() for i in face.vertices]) for face in baked.polygons
              if baked.materials[face.material_index] in finishes]
    assert len(pieces) == expected_count
    for (pick, anchor, scale, orientation), (face, actual) in zip(records, sorted(pieces, key=lambda part: part[0].center.x)):
        assert baked.materials[face.material_index] == finishes[pick], (pick, baked.materials[face.material_index].name)
        expected = [anchor + orientation @ Vector((scale.x*x, -.03, scale.z*z)) for x, z in outlines[pick]]
        assert all(min((p-q).length for q in actual) < .001 for p in expected)
        center = sum(actual, Vector((0, 0, 0)))/len(actual)
        direction = orientation.col[1]
        for point in actual:
            inside = center.lerp(point, .85)
            assert wall.ray_cast(inside-.8*direction, direction, 1.6)[0] is None, (pick, inside)
        for a, b in zip(actual, actual[1:]+actual[:1]):
            outside = center.lerp((a+b)/2, 1.25)
            assert wall.ray_cast(outside-.8*direction, direction, 1.6)[0] is not None, (pick, outside)


kit = bpy.data.collections.new('Mixed wall options')
candidate(1, kit)
candidate(0, kit)  # Deliberately link in the opposite order.
source = wall_source('Four sloping wall bays', kit, 4)
assert bpy.ops.builderpro.wall_layout(slot=1, pattern='SINGLE', mounting='SURFACE') == {'FINISHED'}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
building = context.object
baked = bake(building)
assert Counter(baked.materials[p.material_index] for p in baked.polygons
               if baked.materials[p.material_index] in finishes) == {finishes[0]: 4, finishes[1]: 4}

extension.select(context, building)
assert bpy.ops.builderpro.wall_layout(slot=1, pattern='SINGLE', part_selection='ORDERED') == {'FINISHED'}
assert [item[0] for item in variant_records(building)] == [0, 1, 0, 1]
assert all(item[3].col[2].z < .95 for item in variant_records(building))
tree = extension.modules.placement_modifier(building).node_group
assert any(node.bl_idname == 'GeometryNodeInstanceOnPoints' and node.inputs['Pick Instance'].default_value
           for node in tree.nodes)
assert_cutters_match(building, 4)

options = dict(slot=1, pattern='SINGLE', part_selection='RANDOM', seed=21, random_mirror=True,
               offset_y=.045, offset_random=.035, offset_seed=5, ignore_incline=True)
extension.select(context, building)
assert bpy.ops.builderpro.wall_layout(**options) == {'FINISHED'}
baseline = signature(building)
assert {item[0] for item in baseline} == {0, 1}
assert {scale[0] < 0 for _, _, scale, _ in variant_records(building)} == {True, False}
outward = Vector((0, -1, .5)).normalized()
insets = []
for _, position, _, rotation in variant_records(building):
    assert abs(rotation.col[2].z - 1) < 1e-5
    insets.append(position.dot(outward)+.15)
assert all(.01-1e-6 <= distance <= .08+1e-6 for distance in insets)
assert max(insets)-min(insets) > .01
assert_cutters_match(building, 4)

extension.select(context, building)
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert signature(building) == baseline
try:
    bpy.ops.builderpro.wall_layout(**(options | {'offset_y': 1.8}))
except RuntimeError as error:
    assert 'depth offset' in str(error), str(error)
else:
    raise AssertionError('A displaced cutter should report that it no longer reaches the wall')
assert signature(building) == baseline
assert bpy.ops.builderpro.wall_layout(**(options | {'offset_seed': 31})) == {'FINISHED'}
shifted = signature(building)
assert [item[0] for item in shifted] == [item[0] for item in baseline]
assert [item[1] for item in shifted] != [item[1] for item in baseline]
assert_cutters_match(building, 4)

extension.select(context, building)
assert bpy.ops.builderpro.wall_layout(**(options | {'mounting': 'SURFACE', 'opening_width': 5,
                                                    'opening_height': .05, 'fit_size': True})) == {'FINISHED'}
surface = signature(building)
assert bpy.ops.builderpro.wall_layout(**(options | {'mounting': 'SURFACE'})) == {'FINISHED'}
assert signature(building) == surface
assert len(building.data.polygons) == 4

extension.select(context, building)
assert bpy.ops.builderpro.wall_layout(**options) == {'FINISHED'}
with TemporaryDirectory() as directory:
    path = str(Path(directory) / 'wall-variants.blend')
    name = building.name
    materials = [material.name for material in finishes]
    marker_name = marker.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    building = bpy.data.objects[name]
    finishes = tuple(bpy.data.materials[name] for name in materials)
    marker = bpy.data.materials[marker_name]
    extension.select(context, building)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert signature(building) == baseline
    assert_cutters_match(building, 4)

bundle_kit = bpy.data.collections.new('Options with a shelf bundle')
bundle = bpy.data.collections.new('0 · Complete window on a shelf')
bundle_kit.children.link(bundle)
root = bpy.data.objects.new('Shelf root', None)
bundle.objects.link(root)
root.location = (0, -6.33, 1.2)
candidate(0, bundle).parent = root
handle = mesh_object('Included window handle', [(-.04, -.05, .09), (.04, -.05, .09), (.04, -.05, .17)],
                     [(0, 1, 2)], bundle)
handle.parent = root
handle.location.x = .1
handle_finish = bpy.data.materials.new('Bundle handle')
handle.data.materials.append(handle_finish)
candidate(1, bundle_kit)
wall_source('Grouped window settings', bundle_kit, 4, slope=0)
assert bpy.ops.builderpro.wall_layout(slot=1, pattern='SINGLE', part_selection='ORDERED') == {'FINISHED'}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
building = context.object
assert_cutters_match(building, 4)
assert sum(context.object.data.materials[p.material_index] == handle_finish
           for p in context.object.data.polygons) == 2
assert abs(root.location.y + 6.33) < 1e-5 and handle.parent == root

shared_kit = bpy.data.collections.new('Alternatives sharing a separate cutter')
for index in range(2):
    panel = mesh_object(f'Shared cutter part {index}', [(-.5, 0, -.5), (.5, 0, -.5), (.5, 0, .5), (-.5, 0, .5)],
                        [(0, 1, 2, 3)], shared_kit)
    panel.data.materials.append(finishes[index])
source = wall_source('Wall with shared template cutter', shared_kit, 2)
shared = Component()
shared.box(-.5, .5, -.55, .55, -.5, .5, 'Cutter')
tool = mesh_object('Shared cutter', shared.vertices, shared.faces, context.collection)
assert bpy.ops.builderpro.bind_module(slot=1, collection_name=shared_kit.name, cutter_material_name='',
                                     cutter_name=tool.name) == {'FINISHED'}
assert bpy.ops.builderpro.wall_layout(slot=1, pattern='SINGLE', part_selection='ORDERED',
                                     random_mirror=True, offset_y=.08, ignore_incline=True) == {'FINISHED'}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
building = context.object
records = variant_records(building)
assert [item[0] for item in records] == [0, 1]
assert any(item[2].x < 0 for item in records)
wall = BVHTree.FromPolygons([v.co for v in building.data.vertices],
                            [tuple(p.vertices) for p in building.data.polygons])
for _, anchor, _, orientation in records:
    direction = orientation.col[1]
    assert wall.ray_cast(anchor-.8*direction, direction, 1.6)[0] is None
    assert wall.ray_cast(anchor-.8*direction+Vector((.52, 0, 0)), direction, 1.6)[0] is not None

extension.unregister()
print('BuilderPro wall variant placement checks passed')
