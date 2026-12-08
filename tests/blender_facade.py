"""Check the regional roof layouts and reusable facade modules in Blender."""

import sys
from collections import Counter
from pathlib import Path

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension import facade_kits, kit_library


extension.register()
cases = (
    ("HOUSE", "SHOWA", "MASUDA", True, facade_kits.SHUTTER_POCKET),
    ("SHOP", "SHOWA", "TATSUNO", False, facade_kits.WOOD_GRILLE),
    ("APARTMENT", "HEISEI", "STANDARD", False, facade_kits.OUTDOOR_UNIT),
)
parts = set()
for i, (frontage, era, style, gable_end, required) in enumerate(cases):
    bpy.context.scene.cursor.location = (i * 11, 0, 0)
    assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
    assert bpy.ops.builderpro.generate(floors=2, bay_width=2.7, window_width=1.25, frontage=frontage,
                                      style='GABLE', street_style=style, gable_end_first=gable_end,
                                      era_details=era, rain_gutters=True) == {'FINISHED'}
    building = bpy.context.object
    mesh = building.data
    positions = [item.value for item in mesh.attributes[extension.modules.MODULE_SLOT].data]
    assert required in positions
    sash = facade_kits.TIMBER_SASH if era == 'SHOWA' else facade_kits.ALUMINUM_SASH
    assert sash in positions and facade_kits.FROSTED_SASH in positions
    scales = mesh.attributes[extension.modules.MODULE_SCALE].data
    for index, slot in enumerate(positions):
        if slot in (sash, facade_kits.FROSTED_SASH):
            width, depth, height = scales[index].vector
            assert depth == 1 and height > 0
            if slot == facade_kits.FROSTED_SASH:
                assert abs(width - 0.85) < 1e-5 and height <= 0.70001
                x, y, _ = mesh.vertices[index].co
                assert abs(abs(x) - 3.85) < 1e-5 or abs(y - 2.85) < 1e-5
    if frontage == "HOUSE":
        assert facade_kits.SERVICE_METER in positions
    if frontage == "SHOP":
        assert facade_kits.ROLLER_SHUTTER in positions
    if frontage == "APARTMENT":
        assert facade_kits.WINDOW_GRILLE in positions
        assert facade_kits.WALL_AC in positions
    sides = set(mesh["builderpro_drain_report"].keys())
    assert sides == ({"2", "4"} if gable_end else {"1", "3"})
    roof = [p for p in mesh.polygons if mesh.materials[p.material_index].get("builderpro_role") == "Roof"]
    assert max(abs(p.normal.x if gable_end else p.normal.y) for p in roof) > 0.48
    assert max(abs(p.normal.y if gable_end else p.normal.x) for p in roof) < 0.01
    modifier = extension.modules.placement_modifier(building)
    used = {node.inputs["Collection"].default_value for node in modifier.node_group.nodes
            if node.bl_idname == 'GeometryNodeCollectionInfo'}
    assert any(f"facade-v1:{required}:" in coll.get(kit_library.KIT_TAG, "") for coll in used)
    parts.update(used)
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    assert sum(item.is_instance and item.parent and item.parent.original == building
               for item in graph.object_instances) == sum(slot != 0 for slot in positions)
    assert bpy.ops.builderpro.bake() == {'FINISHED'}
    assert any(mat.name.startswith("BuilderPro · Component") for mat in bpy.context.object.data.materials)

expected_slots = {
    facade_kits.SHUTTER_POCKET, facade_kits.WINDOW_GRILLE, facade_kits.OUTDOOR_UNIT,
    facade_kits.ROLLER_SHUTTER, facade_kits.SERVICE_METER, facade_kits.WOOD_GRILLE,
    facade_kits.TIMBER_SASH, facade_kits.ALUMINUM_SASH, facade_kits.FROSTED_SASH,
    facade_kits.WALL_AC, facade_kits.GUTTER_HANGER_SLOT, facade_kits.PIPE_BRACKET_SLOT,
}
assert {int(collection[kit_library.KIT_TAG].split(":")[1]) for collection in parts} == expected_slots
for collection in parts:
    obj = collection.objects[0]
    assert all(uses == 2 for uses in Counter(edge for p in obj.data.polygons for edge in p.edge_keys).values())
assert extension.facade_kits.collection_for(facade_kits.SHUTTER_POCKET, 1) in parts

bpy.context.scene.cursor.location = (50, 0, 0)
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
lot = bpy.context.object
assert bpy.ops.builderpro.generate_district(townscape='MASUDA', era='SHOWA', houses=1, shops=0,
                                           apartments=0) == {'FINISHED'}
townhouse = next(o for o in bpy.context.scene.objects if o.get("builderpro_batch") and o["builderpro_source"] == lot)
assert townhouse["builderpro_settings"]["gable_end_first"]
assert bpy.ops.builderpro.generate_district(townscape='TATSUNO', era='SHOWA', houses=1, shops=0,
                                           apartments=0) == {'FINISHED'}
assert townhouse["builderpro_settings"]["style"] == 'GABLE'
assert not townhouse["builderpro_settings"]["gable_end_first"]
assert townhouse["builderpro_settings"]["street_style"] == 'TATSUNO'

extension.unregister()
print("BuilderPro facade kit checks passed")
