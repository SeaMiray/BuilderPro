"""Check facade band miters, opening clearance, drainage and module overrides."""

import sys
from collections import Counter
from pathlib import Path

import bpy
from mathutils import Euler, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.facade_bands import BAND_SLOT, FLASHING_SLOT, MAX_PROJECTION
from extension.geometry import generate, segments


RECTANGLE = [(0, 0), (8, 0), (8, 6), (0, 6)]
CONCAVE = [(0, 0), (9, 0), (9, 4), (5, 4), (5, 8), (0, 8)]
SKEWED = [(0, 0), (8, 0), (9, 6), (1, 5)]
SETTINGS = dict(floors=2, height=2.9, bay_width=2.7, window_width=1.25, style='GABLE', pitch=0.5,
                eave=0.35, foundation=0.30, floor_slabs=True, rain_gutters=True, soffit_mode='VENTED')


def faces_with_role(mesh, role):
    return [face for face, surface in zip(mesh.faces, mesh.roles) if surface == role]


def check_closed(mesh, role):
    faces = faces_with_role(mesh, role)
    assert faces
    directed = Counter(edge for face in faces for edge in segments(face))
    assert all(value == 1 and directed[b, a] == 1 for (a, b), value in directed.items()), role


def has_legacy_band(mesh):
    return any(abs(mesh.vertices[i][2] - SETTINGS['height']) < 0.08
               for face in faces_with_role(mesh, 'Trim') for i in face)


for outline in (RECTANGLE, CONCAVE, SKEWED, CONCAVE[::-1]):
    legacy = generate(outline, **SETTINGS, trim=0.15)
    mesh = generate(outline, **SETTINGS, trim=0.15, band_mode='MAKU_ITA')
    assert has_legacy_band(legacy) and not has_legacy_band(mesh)
    assert mesh.drain_report and mesh.drain_report == legacy.drain_report
    for role in ('Facade Band', 'Band Flashing'):
        check_closed(mesh, role)
        zs = [mesh.vertices[i][2] for face in faces_with_role(mesh, role) for i in face]
        assert 2.74 < min(zs) < 2.889 and 2.87 < max(zs) <= 2.913
    assert MAX_PROJECTION < 0.062 - 0.035

mesh = generate(CONCAVE, **SETTINGS, band_mode='MAKU_ITA', slots=(BAND_SLOT, FLASHING_SLOT))
for slot in (BAND_SLOT, FLASHING_SLOT):
    anchors = [(i, co, angles) for i, (co, angles, value) in enumerate(mesh.anchors) if value == slot]
    assert len(anchors) == len(CONCAVE)
    for (i, co, angles), (a, b) in zip(anchors, segments(CONCAVE)):
        tangent = Vector(b) - Vector(a)
        assert (Euler(angles).to_matrix() @ Vector((1, 0, 0))).xy.dot(tangent.normalized()) > 0.99999
        assert abs(co[2] - SETTINGS['height']) < 1e-6
        width, depth, height = mesh.anchor_scales[i]
        assert abs(width - (tangent.length - 0.12)) < 1e-5 and depth == height == 1

one_storey = generate(RECTANGLE, **(SETTINGS | {"floors": 1}), band_mode='MAKU_ITA')
assert 'Facade Band' not in one_storey.roles and 'Band Flashing' not in one_storey.roles

# A tall custom window terminates each relevant course on both sides of its opening.
edge = frozenset(RECTANGLE[:2])
profile = [(-0.5, -0.7), (0.5, -0.7), (0.5, 1.22), (-0.5, 1.22)]
gapped = generate(RECTANGLE, **SETTINGS, band_mode='MAKU_ITA', modules={edge: 1}, profiles={1: profile})
for role in ('Facade Band', 'Band Flashing'):
    check_closed(gapped, role)
    for face in faces_with_role(gapped, role):
        points = [gapped.vertices[i] for i in face]
        if all(y < 0 for _, y, _ in points):
            left, right = min(x for x, _, _ in points), max(x for x, _, _ in points)
            for index in range(3):
                middle = (index + 0.5) * 8 / 3
                assert right <= middle - 0.5199 or left >= middle + 0.5199

extension.register()
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
source = bpy.context.object
collections = []
for slot in (BAND_SLOT, FLASHING_SLOT):
    collection = bpy.data.collections.new(f'User cladding part {slot}')
    collection.objects.link(bpy.data.objects.new(f'Test part {slot}', bpy.data.objects['Cube'].data))
    assert bpy.ops.builderpro.bind_module(slot=slot, collection_name=collection.name) == {'FINISHED'}
    collections.append(collection)
assert bpy.ops.builderpro.generate(style='GABLE', band_mode='MAKU_ITA') == {'FINISHED'}
target = bpy.context.object
tree = extension.modules.placement_modifier(target).node_group
assert target['builderpro_source'] == source
assert target['builderpro_settings']['band_mode'] == 'MAKU_ITA'
assert {node.inputs['Collection'].default_value for node in tree.nodes
        if node.bl_idname == 'GeometryNodeCollectionInfo'} == set(collections)
assert bpy.ops.builderpro.generate(floors=3) == {'FINISHED'}
assert target['builderpro_settings']['band_mode'] == 'MAKU_ITA'
assert bpy.ops.builderpro.generate(band_mode='LEGACY') == {'FINISHED'}
assert extension.modules.placement_modifier(target) is None
extension.unregister()
print('BuilderPro facade band checks passed')
