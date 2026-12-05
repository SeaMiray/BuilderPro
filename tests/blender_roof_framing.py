"""Verify the roof frame and gutter routing independently of the visible kit."""

import sys
from collections import Counter
from math import cos, isclose, radians, sin, tan
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
from mathutils import Euler, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.drainage import (EaveRun, GUTTER_COLLECTOR_SLOT, GUTTER_HANGER_SLOT, GUTTER_STOP_SLOT, PIPE_BRACKET_SLOT,
                                gutters, pipe_route)
from extension.facade_kits import PURLIN_SLOT, RAFTER_DEPTH, RAFTER_SLOT, RIDGE_BEAM_SLOT, WALL_PLATE_DEPTH, WALL_PLATE_SLOT
from extension.geometry import BuildingMesh, generate


extension.register()
outline = [(-4, -3), (4, -3), (4, 3), (-4, 3)]
slots = (RAFTER_SLOT, GUTTER_STOP_SLOT, GUTTER_COLLECTOR_SLOT, PURLIN_SLOT, RIDGE_BEAM_SLOT, WALL_PLATE_SLOT,
         GUTTER_HANGER_SLOT, PIPE_BRACKET_SLOT)
settings = dict(floors=2, height=2.9, bay_width=2.7, window_width=1.25, eave=0.45,
                foundation=0.22, floor_slabs=False, rain_gutters=True, rafter_spacing=0.455)
pitch = radians(29)
gable = generate(outline, style='GABLE', pitch=pitch, slots=slots, **settings)
assert Counter(slot for _, _, slot in gable.anchors if slot not in (GUTTER_HANGER_SLOT, PIPE_BRACKET_SLOT)) == {
    RAFTER_SLOT: 40, GUTTER_STOP_SLOT: 4, GUTTER_COLLECTOR_SLOT: 2, PURLIN_SLOT: 2,
    RIDGE_BEAM_SLOT: 1, WALL_PLATE_SLOT: 2}
for index, (point, rotation, slot) in enumerate(gable.anchors):
    if slot not in (RAFTER_SLOT, PURLIN_SLOT):
        continue
    direction = Euler(rotation).to_matrix() @ Vector((0, 1, 0))
    assert isclose(direction.z, sin(pitch) if slot == RAFTER_SLOT else 0, abs_tol=1e-6)
    assert gable.anchor_scales[index][0::2] == (1, 1)
    half = direction * gable.anchor_scales[index][1] / 2
    assert all(abs(end.x) < 4.45 and abs(end.y) < 3.45 for end in (Vector(point) - half, Vector(point) + half))

def bearings(mesh, kind):
    return sorted(point for point, _, slot in mesh.anchors if slot == kind)


deck = 5.8 - RAFTER_DEPTH / cos(pitch)
assert all(isclose(z, deck, abs_tol=1e-6) for _, _, z in bearings(gable, WALL_PLATE_SLOT))
assert [y for _, y, _ in bearings(gable, WALL_PLATE_SLOT)] == [-3, 3]
assert isclose(bearings(gable, RIDGE_BEAM_SLOT)[0][2], deck + 3 * tan(pitch), abs_tol=1e-6)
deeper_eaves = generate(outline, style='GABLE', pitch=pitch, **(settings | {'eave': 0.85}))
assert bearings(gable, WALL_PLATE_SLOT) == bearings(deeper_eaves, WALL_PLATE_SLOT)
steeper = generate(outline, style='GABLE', pitch=radians(38), **settings)
assert bearings(steeper, RIDGE_BEAM_SLOT)[0][2] > bearings(gable, RIDGE_BEAM_SLOT)[0][2]
gable_without = generate(outline, style='GABLE', pitch=pitch, roof_bearings=False, **settings)
assert not bearings(gable_without, WALL_PLATE_SLOT) and not bearings(gable_without, RIDGE_BEAM_SLOT)
assert bearings(gable_without, RAFTER_SLOT) == bearings(gable, RAFTER_SLOT)
assert gable_without.drain_report == gable.drain_report
hip = generate(outline, style='HIP', pitch=pitch, slots=slots, **settings)
assert any(slot == RAFTER_SLOT for _, _, slot in hip.anchors)
assert not any(slot == GUTTER_STOP_SLOT for _, _, slot in hip.anchors)
assert len(bearings(hip, RIDGE_BEAM_SLOT)) == 1 and len(bearings(hip, WALL_PLATE_SLOT)) == 4
shed = generate(outline, style='SHED', pitch=pitch, **settings)
assert not bearings(shed, RIDGE_BEAM_SLOT)
low_plate, high_plate = sorted(bearings(shed, WALL_PLATE_SLOT), key=lambda point: point[2])
assert isclose(high_plate[2] - low_plate[2], 6 * tan(pitch), abs_tol=1e-6)
flat = generate(outline, style='FLAT', pitch=pitch, slots=slots, **settings)
assert not flat.anchors
annex = generate(outline, style='FLAT', pitch=pitch, slots=slots, lower_roof_depth=1.5, **settings)
assert any(slot == RAFTER_SLOT for _, _, slot in annex.anchors)
assert annex.drain_report['A1']['status'] == 'AUTO'
outer_plate = min(bearings(annex, WALL_PLATE_SLOT), key=lambda point: point[1])
post_z = max(annex.vertices[index][2] for face, role in zip(annex.faces, annex.roles) if role == 'Support' for index in face)
assert isclose(post_z, outer_plate[2] - WALL_PLATE_DEPTH, abs_tol=1e-6)
assert bearings(annex, GUTTER_HANGER_SLOT) and bearings(annex, PIPE_BRACKET_SLOT)

low = generate(outline, style='GABLE', pitch=pitch, gutter_fall=1, **settings)
high = generate(outline, style='GABLE', pitch=pitch, gutter_fall=5, **settings)
for side, drain in high.drain_report.items():
    assert drain['outlet_elevation_m'] < low.drain_report[side]['outlet_elevation_m']
    assert drain['fraction'] == low.drain_report[side]['fraction']
for top in (0.22, 0.34, 3):
    path = pipe_route(Vector((0, -0.55, top)), Vector((0, 0, 0)), Vector((0, -1, 0)), 0)
    assert all(a.z > b.z for a, b in zip(path, path[1:]))
    assert isclose(path[-2].y, -0.062, abs_tol=1e-6)


def long_gutter(*, blocked=(), override=None, span=12, supports=True):
    mesh = BuildingMesh(slots=(GUTTER_COLLECTOR_SLOT,), gutter_span=span, drain_supports=supports)
    run = EaveRun((0, 0, 5), (30, 0, 5), "1", (0, 0.4, 5), (30, 0.4, 5), obstacles=blocked, fascia_depth=0.12)
    gutters(mesh, [run], {"1": override} if override is not None else {})
    return mesh


long = long_gutter()
entries = list(long.drain_report['1']['outlets'].values())
assert len(entries) == 3 and all(entry['status'] == 'AUTO' for entry in entries)
assert isclose(sum(entry['catchment_length_m'] for entry in entries), 30, abs_tol=1e-5)
edges = Counter(tuple(sorted((a, b))) for face, role in zip(long.faces, long.roles) if role == 'Gutter'
                for a, b in zip(face, face[1:] + face[:1]))
assert set(edges.values()) == {2}  # The three openings leave a single manifold channel.
collector_x = [point[0] for point, _, slot in long.anchors if slot == GUTTER_COLLECTOR_SLOT]
assert collector_x == sorted(collector_x) and len(collector_x) == 3
hanger_x = [point[0] for point in bearings(long, GUTTER_HANGER_SLOT)]
assert len(hanger_x) > 50
assert all(0.09 - 1e-5 <= x <= 29.91 + 1e-5 for x in hanger_x)
assert all(b - a <= 0.60001 for a, b in zip(hanger_x, hanger_x[1:]))
assert all(abs(x - collector) >= 0.16 - 1e-5 for x in hanger_x for collector in collector_x)
for collector in collector_x:
    pipe_z = [z for x, y, z in bearings(long, PIPE_BRACKET_SLOT)
              if isclose(x, collector, abs_tol=1e-5) and isclose(y, 0.4 - 0.062, abs_tol=1e-5)]
    assert len(pipe_z) >= 5 and min(pipe_z) >= 0.45 - 1e-5 and max(pipe_z) < 4.55
    assert all(b - a <= 0.90001 for a, b in zip(pipe_z, pipe_z[1:]))
without_supports = long_gutter(supports=False)
assert not bearings(without_supports, GUTTER_HANGER_SLOT) and not bearings(without_supports, PIPE_BRACKET_SLOT)
assert without_supports.drain_report == long.drain_report
rings = {}
for index in {index for edge in edges for index in edge}:
    x, _, z = long.vertices[index]
    rings[x] = max(z, rings.get(x, 0))
for a, b in zip(collector_x, collector_x[1:]):
    midpoint = (a + b) / 2
    high = min(rings, key=lambda x: abs(x - midpoint))
    assert isclose(high, midpoint, abs_tol=1e-5) and rings[high] > max(rings[a], rings[b])

manual = long_gutter(override=2 / 3).drain_report['1']
assert manual['status'] == 'MANUAL' and isclose(manual['fraction'], 2 / 3)
assert [item['status'] for item in manual['outlets'].values()].count('MANUAL') == 1
rerouted = long_gutter(blocked=((4, 6),)).drain_report['1']['outlets']['1']
assert rerouted['status'] == 'AUTO' and not 4 <= 30 * rerouted['fraction'] <= 6
blocked = long_gutter(blocked=((9.5, 20.5),)).drain_report['1']['outlets']
assert [item['status'] for item in blocked.values()] == ['AUTO', 'BLOCKED', 'AUTO']
assert blocked['1']['long_span'] and blocked['3']['long_span']
assert extension.failed_outlets({"builderpro_drain_report": {"1": {"status": 'AUTO', "outlets": blocked}}}) == 3
assert len(bearings(long_gutter(span=0), GUTTER_COLLECTOR_SLOT)) == 1

assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
source = bpy.context.object
custom = bpy.data.collections.new('Custom test component')
custom.objects.link(bpy.data.objects.new('Test module', bpy.data.objects['Cube'].data))
for slot in slots:
    assert bpy.ops.builderpro.bind_module(slot=slot, collection_name=custom.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(style='GABLE', rafter_spacing=0.455, rain_gutters=True) == {'FINISHED'}
building = bpy.context.object
tree = extension.modules.placement_modifier(building).node_group
assert {node.inputs['Collection'].default_value for node in tree.nodes
        if node.bl_idname == 'GeometryNodeCollectionInfo'} == {custom}
before = dict(building.data['builderpro_drain_report']['1'])
assert bpy.ops.builderpro.move_drain(side=1, position=0.95) == {'FINISHED'}
after = dict(building.data['builderpro_drain_report']['1'])
assert after['status'] == 'MANUAL' and isclose(after['fraction'], 0.95, abs_tol=1e-6)
assert before['fraction'] != after['fraction'] and building['builderpro_source'] == source
source.scale.x = 3.75
assert bpy.ops.builderpro.generate(gutter_span=12) == {'FINISHED'}
assert len(building.data['builderpro_drain_report']['1']['outlets']) == 3
assert bpy.ops.builderpro.move_drain(side=1, position=0.90) == {'FINISHED'}
assert building.data['builderpro_drain_report']['1']['status'] == 'MANUAL'
with TemporaryDirectory() as directory:
    path = str(Path(directory) / 'gutter-outlets.blend')
    name = building.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    building = bpy.data.objects[name]
    extension.select(bpy.context, building)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    report = building.data['builderpro_drain_report']['1']
    assert report['status'] == 'MANUAL' and len(report['outlets']) == 3

extension.unregister()
print('BuilderPro roof framing and drainage checks passed')
