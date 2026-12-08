"""Check vent placement, physical recesses, and shared/custom collections."""

import sys
from collections import Counter
from pathlib import Path

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.facade_kits import EXHAUST_VENT_SLOT, FOUNDATION_VENT_SLOT, GABLE_VENT_SLOT, VENT_KITS, collection_for
from extension.geometry import generate, segments


extension.register()
outline = [(0, 0), (8, 0), (8, 6), (0, 6)]
settings = dict(floors=2, height=2.9, bay_width=2.7, window_width=1.25, pitch=0.5, eave=0.35,
                foundation=0.22, floor_slabs=True, style='GABLE', rain_gutters=True, ventilation_parts=True)


def vents(mesh):
    return Counter(slot for _, _, slot in mesh.anchors if slot in VENT_KITS)


result = generate(outline, **settings)
assert vents(result) == {EXHAUST_VENT_SLOT: 1, GABLE_VENT_SLOT: 2, FOUNDATION_VENT_SLOT: 3}
for point, _, slot in result.anchors:
    x, y, z = point
    if slot == GABLE_VENT_SLOT:
        assert x in (0, 8) and 5.8 < z < 7.5
    if slot == FOUNDATION_VENT_SLOT:
        assert y > 0 and -0.22 < z < 0
    if slot == EXHAUST_VENT_SLOT:
        assert y > 0 and 2.3 < z < 2.9

# Test that cutting and backing the grille leaves a closed foundation solid.
foundation_faces = [face for face, role in zip(result.faces, result.roles)
                    if role == 'Foundation' or (role in ('Reveal', 'Vent Recess')
                                               and all(result.vertices[i][2] < 0 for i in face))]
assert set(Counter(tuple(sorted(edge)) for face in foundation_faces for edge in segments(face)).values()) == {2}
assert not vents(generate(outline, **(settings | {'ventilation_parts': False})))
assert GABLE_VENT_SLOT not in vents(generate(outline, **(settings | {'style': 'HIP'})))
assert FOUNDATION_VENT_SLOT not in vents(generate(outline, **(settings | {'foundation': 0.12})))
assert FOUNDATION_VENT_SLOT not in vents(generate(outline, **(settings | {'frontage': 'APARTMENT'})))
assert vents(generate(outline, lower_roof_side=2, lower_roof_depth=1.0, **settings))[FOUNDATION_VENT_SLOT] == 2
irregular = [(0, 0), (9, 0), (9, 3), (4, 3), (4, 7), (0, 7)]
assert vents(generate(irregular, **settings))[GABLE_VENT_SLOT] >= 1

assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
source = bpy.context.object
assert bpy.ops.builderpro.bind_module(slot=2, vent_preset='WALL_HOOD') == {'FINISHED'}
assert source[extension.modules.collection_key(2)] == collection_for(EXHAUST_VENT_SLOT, 1)
custom = bpy.data.collections.new('User foundation grille')
custom.objects.link(bpy.data.objects.new('Test component', bpy.data.objects['Cube'].data))
assert bpy.ops.builderpro.bind_module(slot=FOUNDATION_VENT_SLOT, collection_name=custom.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(style='GABLE', ventilation_parts=True) == {'FINISHED'}
building = bpy.context.object
assert any(material and material.get('builderpro_role') == 'Vent Recess' for material in building.data.materials)
group = extension.modules.placement_modifier(building).node_group
used = {node.inputs['Collection'].default_value for node in group.nodes if node.bl_idname == 'GeometryNodeCollectionInfo'}
assert used == {custom, collection_for(EXHAUST_VENT_SLOT, 1), collection_for(GABLE_VENT_SLOT, 1)}
assert bpy.ops.builderpro.generate(ventilation_parts=False) == {'FINISHED'}
assert extension.modules.placement_modifier(building) is None

extension.unregister()
print('BuilderPro ventilation tests passed')
