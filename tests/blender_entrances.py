"""Check entrance placement, step count and custom finish collections."""

import sys
from collections import Counter
from pathlib import Path

import bpy
from mathutils import Euler, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.entrances import PORCH_LANDING_SLOT, PORCH_TREAD_SLOT, TREAD_DEPTH
from extension.facade_bands import BAND_SLOT
from extension.geometry import generate, segments


RECTANGLE = [(0, 0), (8, 0), (8, 6), (0, 6)]
SETTINGS = dict(floors=2, height=2.9, bay_width=2.7, window_width=1.25, style='GABLE', pitch=0.50,
                eave=0.35, floor_slabs=True, frontage='HOUSE', ventilation_parts=True, rain_gutters=True,
                porch_depth=1.05, band_mode='MAKU_ITA')


for foundation, expected in ((0.10, 1), (0.33, 2), (0.59, 4)):
    mesh = generate(RECTANGLE, **SETTINGS, foundation=foundation)
    tiles = [face for face, role in zip(mesh.faces, mesh.roles) if role == 'Porch Tile']
    assert len(tiles) == expected
    shell = [face for face, role in zip(mesh.faces, mesh.roles) if role in ('Porch Tile', 'Porch Concrete')]
    edges = Counter(edge for face in shell for edge in segments(face))
    assert all(value == 1 and edges[b, a] == 1 for (a, b), value in edges.items())
    points = [mesh.vertices[i] for face in shell for i in face]
    assert min(z for _, _, z in points) == -foundation
    assert max(z for _, _, z in points) < 0.06
    assert abs(min(y for _, y, _ in points) + SETTINGS['porch_depth'] + (expected - 1) * TREAD_DEPTH) < 1e-6
    assert any(abs(left - 3.21) < 1e-6 and abs(right - 4.79) < 1e-6
               for left, right in mesh.drain_blockers[((0, 0), (8, 0))])
    assert 'Facade Band' in mesh.roles

for frontage in ('SHOP', 'APARTMENT', 'NONE'):
    mesh = generate(RECTANGLE, **(SETTINGS | {'frontage': frontage}), foundation=0.30)
    assert 'Porch Concrete' not in mesh.roles
assert 'Porch Concrete' not in generate(RECTANGLE, **SETTINGS, foundation=0).roles

# The first edge here faces a small court with the opposite wall under a deep porch.
court = [(3, 3), (3, 0), (0, 0), (0, 7), (7, 7), (7, 0), (5, 0), (5, 3)]
assert 'Porch Concrete' not in generate(court, **(SETTINGS | {'porch_depth': 2.5}), foundation=0.35).roles
assert 'Porch Concrete' in generate(court, **SETTINGS, foundation=0.33).roles

slots = (PORCH_LANDING_SLOT, PORCH_TREAD_SLOT, BAND_SLOT)
mesh = generate(RECTANGLE, **SETTINGS, foundation=0.59, slots=slots)
anchors = [(i, co, angles, slot) for i, (co, angles, slot) in enumerate(mesh.anchors) if slot in slots[:2]]
assert [slot for _, _, _, slot in anchors] == [PORCH_TREAD_SLOT] * 3 + [PORCH_LANDING_SLOT]
for i, co, angles, slot in anchors:
    x_size, y_size, z_scale = mesh.anchor_scales[i]
    assert abs(co[0] - 4) < 1e-6 and abs(x_size - 1.46) < 1e-6 and z_scale == 1
    assert abs(y_size - (SETTINGS['porch_depth'] if slot == PORCH_LANDING_SLOT else TREAD_DEPTH)) < 0.0001
    assert (Euler(angles).to_matrix() @ Vector((0, -1, 0))).z < 0
assert 'Porch Tile' not in mesh.roles

extension.register()
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
source = bpy.context.object
collection = bpy.data.collections.new('User porch tread')
collection.objects.link(bpy.data.objects.new('Test tread', bpy.data.objects['Cube'].data))
assert bpy.ops.builderpro.bind_module(slot=PORCH_TREAD_SLOT, collection_name=collection.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(style='GABLE', frontage='HOUSE', foundation=0.45, porch_depth=1.15) == {'FINISHED'}
target = bpy.context.object
assert target['builderpro_source'] == source
tree = extension.modules.placement_modifier(target).node_group
assert any(node.bl_idname == 'GeometryNodeCollectionInfo' and node.inputs['Collection'].default_value == collection
           for node in tree.nodes)
assert bpy.ops.builderpro.generate(porch_depth=0) == {'FINISHED'}
assert extension.modules.placement_modifier(target) is None
extension.unregister()
print('BuilderPro entrance checks passed')
