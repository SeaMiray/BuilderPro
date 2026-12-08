"""Check outdoor outlet placement and metal parapet coping through building generation."""

from collections import Counter
from math import isclose
from pathlib import Path
import sys

import bpy
from mathutils import Euler, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.facade_kits import OUTDOOR_SOCKET, SOCKET_HALF_WIDTH
from extension.geometry import generate, segments
from extension.modules import MODULE_SLOT, collection_key, placement_modifier
from extension.shell import ACCESSORY_ROLE


outline = [(0, 0), (9, 0), (9, 6), (0, 6)]
concave = [(0, 0), (9, 0), (9, 4), (5, 4), (5, 8), (0, 8)]
settings = dict(floors=2, height=2.8, bay_width=2.6, window_width=1.4, style='FLAT', pitch=0.5, eave=0.4,
                foundation=0.22, floor_slabs=True, parapet=0.48, flat_roof_drains=True, frontage='HOUSE',
                porch_depth=1.1, deck_depth=0.9, deck_side=3, era_details='HEISEI', ventilation_parts=True)

for loop in (outline, concave[::-1]):
    baseline = generate(loop, **settings)
    detailed = generate(loop, outdoor_socket=True, metal_coping=True, **settings)
    assert detailed.drain_report == baseline.drain_report
    assert any('fraction' in entry for entry in detailed.drain_report.values())
    [(position, angles)] = [(point, rotation) for point, rotation, slot in detailed.anchors if slot == OUTDOOR_SOCKET]
    assert isclose(position[2], 0.28, abs_tol=1e-6)
    axis = Euler(angles).to_matrix() @ Vector((1, 0, 0))
    wall = next((a, b) for a, b in detailed.drain_blockers
                if abs((Vector((*a, 0)) - Vector((*position[:2], 0))).cross(axis).z) < 1e-5
                and axis.dot(Vector((*b, 0)) - Vector((*a, 0))) > 0)
    x = axis.dot(Vector((*position[:2], 0)) - Vector((*wall[0], 0)))
    for left, right in detailed.drain_blockers[wall]:
        assert x + SOCKET_HALF_WIDTH < left or x - SOCKET_HALF_WIDTH > right
    for index, (a, b) in enumerate(segments(loop), 1):
        if frozenset((a, b)) == frozenset(wall):
            drain = detailed.drain_report.get(str(index), {})
            if 'fraction' in drain:
                station = (Vector(b) - Vector(a)).length * drain['fraction']
                assert abs(x - (station if a == wall[0] else (Vector(b) - Vector(a)).length - station)) > 0.17
    # The mitered coping is closed around outside and re-entrant corners.
    edges = Counter(tuple(sorted(pair)) for face, role in zip(detailed.faces, detailed.roles)
                    if role == 'Parapet Coping' for pair in segments(face))
    assert edges and set(edges.values()) == {2}

pitched = generate(outline, **(settings | {'style': 'GABLE', 'flat_roof_drains': False}), metal_coping=True)
assert 'Parapet Coping' not in pitched.roles

extension.register()
bpy.context.scene.unit_settings.system = 'METRIC'
bpy.context.scene.unit_settings.scale_length = 0.5
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
assert bpy.ops.builderpro.generate(style='FLAT', parapet=0.48, metal_coping=True, outdoor_socket=True) == {'FINISHED'}
building = bpy.context.object
kit = next(node.inputs['Collection'].default_value for node in placement_modifier(building).node_group.nodes
           if node.bl_idname == 'GeometryNodeCollectionInfo')
part = kit.objects[0]
assert part.data.uv_layers.active is not None
assert isclose(part.dimensions.x * 0.5, 2 * SOCKET_HALF_WIDTH, abs_tol=1e-6)
assert bpy.ops.builderpro.make_assembly_shell() == {'FINISHED'}
assembly = bpy.context.object
assert any(mat.get('builderpro_role') == 'Parapet Coping' for mat in assembly.data.materials)
shell = assembly['builderpro_source']
extension.select(bpy.context, shell)
assert bpy.ops.builderpro.bind_module(slot=2, vent_preset='OUTDOOR_SOCKET') == {'FINISHED'}
assert shell[collection_key(2)] == kit
face = next(face for face in shell.data.polygons if abs(face.normal.z) < 0.01 and face.area > 10)
shell.data.attributes.new(ACCESSORY_ROLE, 'INT', 'FACE').data[face.index].value = 2
assert bpy.ops.builderpro.wall_layout(slot=2, pattern='SINGLE', horizontal='LEFT', offset_z=-0.8) == {'FINISHED'}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert sum(item.value == 2 for item in bpy.context.object.data.attributes[MODULE_SLOT].data) == 1

extension.unregister()
print('BuilderPro residential detail checks passed')
