"""Check hip and valley timber placement and the cut ends of adjacent members."""

from collections import Counter
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

import bpy
from mathutils import Euler, Vector
from mathutils.geometry import normal

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import extension
from extension.authored_roofs import ROOF_DECK
from extension.facade_kits import HIP_TIMBER_SLOT, PURLIN_SLOT, RAFTER_SLOT, RIDGE_BEAM_SLOT, VALLEY_TIMBER_SLOT
from extension.geometry import generate
from extension.modules import MODULE_ROTATION, MODULE_SCALE, MODULE_SLOT, placement_modifier
from extension.shell import ROOF_ROLE


BOXES = {HIP_TIMBER_SLOT: (.12, .18), VALLEY_TIMBER_SLOT: (.12, .18), RAFTER_SLOT: (.07, .105), PURLIN_SLOT: (.105, .15)}


def member(point, rotation, length, slot):
    frame = Euler(rotation).to_matrix().col
    width, height = BOXES[slot]
    center = Vector(point) - frame[2] * (height / 2)
    return center, (frame[0].copy(), frame[1].copy(), frame[2].copy()), (width / 2, length / 2, height / 2)


def overlaps(a, b):
    center_a, frame_a, sizes_a = a
    center_b, frame_b, sizes_b = b
    axes = (*frame_a, *frame_b, *(x.cross(y) for x in frame_a for y in frame_b))
    for axis in axes:
        if axis.length < 1e-7:
            continue
        axis.normalize()
        widths = sum(size * abs(axis.dot(vector)) for frame, sizes in ((frame_a, sizes_a), (frame_b, sizes_b))
                     for size, vector in zip(sizes, frame))
        if abs((center_a - center_b).dot(axis)) >= widths - 2e-5:
            return False
    return True


def check_junctions(anchors, joint_slot, count):
    diagonal = [member(*item) for item in anchors if item[-1] == joint_slot]
    adjacent = [member(*item) for item in anchors if item[-1] in (RAFTER_SLOT, PURLIN_SLOT)]
    assert len(diagonal) == count and adjacent
    assert all(not overlaps(beam, bearer) for beam in diagonal for bearer in adjacent)


settings = dict(floors=1, height=3, bay_width=2.7, window_width=1.25, pitch=.5, eave=.4, foundation=.22,
                floor_slabs=False, rafter_spacing=.455, purlin_spacing=1.3, style='HIP')
for outline, ridge_count in (
        ([(0, 0), (8, 0), (8, 6), (0, 6)], 1),
        ([(0, 0), (6, 0), (6, 6), (0, 6)], 0),
        ([(0, 0), (8, 0), (6, 6), (1, 6)], 1)):
    roof = generate(outline, **settings)
    all_slots = Counter(slot for _, _, slot in roof.anchors)
    assert all_slots[RIDGE_BEAM_SLOT] == ridge_count
    check_junctions([(point, rotation, roof.anchor_scales[i][1], slot)
                     for i, (point, rotation, slot) in enumerate(roof.anchors)], HIP_TIMBER_SLOT, 4)

extension.register()
vertices = [(0, 0, 5.3), (8, 0, 6.2), (8, 3, 4), (0, 3, 3.1), (8, 6, 6.7), (0, 6, 5.8)]
faces = [(0, 1, 2, 3), (3, 2, 4, 5)]
data = bpy.data.meshes.new("Sloping valley")
data.from_pydata(vertices, [], faces)
data.attributes.new(ROOF_ROLE, 'INT', 'FACE').data.foreach_set("value", [1, 1])
data.attributes.new(ROOF_DECK, 'FLOAT', 'FACE').data.foreach_set("value", [.12, .095])
source = bpy.data.objects.new(data.name, data)
bpy.context.collection.objects.link(source)
extension.select(bpy.context, source)
custom = bpy.data.collections.new("Custom valley timber")
custom.objects.link(bpy.data.objects.new("Custom timber part", bpy.data.objects["Cube"].data))
assert bpy.ops.builderpro.bind_module(slot=VALLEY_TIMBER_SLOT, collection_name=custom.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(rafter_spacing=.455, purlin_spacing=1.2) == {'FINISHED'}
target = bpy.context.object


def result_anchors():
    data = target.data
    return [(v.co.copy(), tuple(data.attributes[MODULE_ROTATION].data[i].vector),
             data.attributes[MODULE_SCALE].data[i].vector.y, item.value)
            for i, (v, item) in enumerate(zip(data.vertices, data.attributes[MODULE_SLOT].data)) if item.value]


anchors = result_anchors()
check_junctions(anchors, VALLEY_TIMBER_SLOT, 1)
center, rotation, length, _ = next(item for item in anchors if item[-1] == VALLEY_TIMBER_SLOT)
seam = Vector(vertices[2]) - Vector(vertices[3])
frame = Euler(rotation).to_matrix()
assert frame.col[1].dot(seam.normalized()) > .99999 and isclose(length, seam.length, abs_tol=1e-5)
for face, depth in zip(faces, (.12, .095)):
    upward = normal([Vector(vertices[i]) for i in face])
    underside = Vector(vertices[2]) - Vector((0, 0, depth))
    assert max(upward.dot(center + frame.col[0] * x + frame.col[1] * y - underside)
               for x in (-.06, .06) for y in (-length / 2, length / 2)) < 1e-5
tree = placement_modifier(target).node_group
assert custom in {node.inputs["Collection"].default_value for node in tree.nodes if node.type == 'COLLECTION_INFO'}

assert bpy.ops.builderpro.generate(roof_bearings=False) == {'FINISHED'}
assert not any(item[-1] == VALLEY_TIMBER_SLOT for item in result_anchors())
assert any(item[-1] == RAFTER_SLOT for item in result_anchors())
assert bpy.ops.builderpro.generate(roof_bearings=True) == {'FINISHED'}
with TemporaryDirectory() as folder:
    path = str(Path(folder) / "valley.blend")
    name = target.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    target = bpy.data.objects[name]
    extension.select(bpy.context, target)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    check_junctions(result_anchors(), VALLEY_TIMBER_SLOT, 1)

extension.unregister()
print("BuilderPro hip and valley timber checks passed")
