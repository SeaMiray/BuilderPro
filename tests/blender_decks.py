"""Check deck supports, board gaps, the matching opening and collection replacement."""

import sys
from collections import defaultdict
from math import isclose
from pathlib import Path

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.decks import BEAM_SLOT, BOARD_GAP, BOARD_SLOT, DECK_SLOTS, FOOT_SLOT, POST_SLOT, STEP_SLOT
from extension.facade_kits import ALUMINUM_SASH
from extension.geometry import generate


RECTANGLE = [(0, 0), (8, 0), (8, 6), (0, 6)]
SETTINGS = dict(floors=2, height=2.9, bay_width=2.7, window_width=1.25, style='GABLE', pitch=0.5,
                eave=0.35, foundation=0.51, floor_slabs=True, frontage='HOUSE', era_details='HEISEI',
                ventilation_parts=True, rain_gutters=True, deck_depth=1.45, deck_side=3)


def parts(mesh):
    result = defaultdict(list)
    for index, (point, _, slot) in enumerate(mesh.anchors):
        if slot in DECK_SLOTS:
            result[slot].append((point, mesh.anchor_scales[index]))
    return result


for footprint in (RECTANGLE, RECTANGLE[:2][::-1] + RECTANGLE[2:][::-1]):
    mesh = generate(footprint, **SETTINGS, slots=DECK_SLOTS)
    found = parts(mesh)
    assert set(found) == set(DECK_SLOTS)
    assert len(found[STEP_SLOT]) == 2
    assert len(found[BEAM_SLOT]) == 4
    assert len(found[FOOT_SLOT]) == len(found[POST_SLOT]) == 12
    for ((x, y, z), (_, _, depth)), ((post_x, post_y, post_z), (_, _, post_depth)) in zip(
            found[FOOT_SLOT], found[POST_SLOT]):
        assert x == post_x and y == post_y
        assert isclose(z - depth / 2, -SETTINGS['foundation'])
        assert isclose(z + depth / 2, post_z - post_depth / 2)
        _, _, beam_z = min(found[BEAM_SLOT], key=lambda beam: abs(beam[0][1] - y))[0]
        assert isclose(post_z + post_depth / 2, beam_z - 0.036)
    boards = sorted(found[BOARD_SLOT])
    for (a, da), (b, db) in zip(boards, boards[1:]):
        assert isclose((b[0] - db[0] / 2) - (a[0] + da[0] / 2), BOARD_GAP)
    assert all(isclose(board[0][1] + board[1][1] / 2, 6 + 1.45 - 0.022) for board in boards)
    assert any(abs(x - 4) < 1e-6 and y > 5.8 and z < 1.2
               for (x, y, z), _, slot in mesh.anchors if slot == ALUMINUM_SASH)
    assert any(left < 3.1 and right > 4.9 for left, right in mesh.drain_blockers[((8, 6), (0, 6))])

stock = generate(RECTANGLE, **SETTINGS)
assert {'Deck Board', 'Deck Frame', 'Deck Fascia', 'Deck Footing'} <= set(stock.roles)
for edit in ({'deck_depth': 0}, {'foundation': 0.10}, {'deck_side': 1}):
    mesh = generate(RECTANGLE, **(SETTINGS | edit), slots=DECK_SLOTS)
    assert not parts(mesh)
    assert all(y <= 5.8 or z > 1.2 for (_, y, z), _, slot in mesh.anchors if slot == ALUMINUM_SASH)

extension.register()
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
source = bpy.context.object
collection = bpy.data.collections.new('User deck board')
collection.objects.link(bpy.data.objects.new('Test deck board', bpy.data.objects['Cube'].data))
assert bpy.ops.builderpro.bind_module(slot=BOARD_SLOT, collection_name=collection.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(style='GABLE', frontage='HOUSE', foundation=0.5, deck_depth=1.45) == {'FINISHED'}
target = bpy.context.object
tree = extension.modules.placement_modifier(target).node_group
assert any(node.bl_idname == 'GeometryNodeCollectionInfo' and node.inputs['Collection'].default_value == collection
           for node in tree.nodes)
assert bpy.ops.builderpro.generate(deck_depth=0) == {'FINISHED'}
assert extension.modules.placement_modifier(target) is None
extension.unregister()
print('BuilderPro deck checks passed')
