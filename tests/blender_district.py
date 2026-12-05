"""Exercise district generation, replacement, locking and validation in Blender."""

import importlib
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import bpy


sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
addon = importlib.import_module("extension")
addon.register()

lots = []
for index in range(20):
    bpy.context.scene.cursor.location = ((index % 10) * 12, (index // 10) * 14, 0)
    assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
    lot = bpy.context.object
    lot.name = f"Lot {index:02d}"
    lots.append(lot)


def select(objects):
    addon.select(bpy.context, objects[0])
    for obj in objects[1:]:
        obj.select_set(True)


def district():
    return {obj["builderpro_source"]: obj for obj in bpy.context.scene.objects if obj.get("builderpro_batch")}


select(lots)
start = perf_counter()
assert bpy.ops.builderpro.generate_district(seed=24) == {'FINISHED'}
print(f"Initial 20-lot generation: {perf_counter() - start:.3f} s")
original = district()
assert len(original) == 20
assert {obj["builderpro_building_kind"] for obj in original.values()} == {"HOUSE", "SHOP", "APARTMENT"}
assert {obj["builderpro_era"] for obj in original.values()} == {"SHOWA", "HEISEI"}
for building in original.values():
    roles = {mat["builderpro_role"] for mat in building.data.materials}
    kind = building["builderpro_building_kind"]
    assert "Entry Door" in roles if kind != "SHOP" else "Canopy" in roles
    finish = next(mat for mat in building.data.materials if mat["builderpro_role"] == "Wall")
    assert any(node.type == 'BUMP' for node in finish.node_tree.nodes)
snapshot = {lot: (obj.as_pointer(), dict(obj["builderpro_settings"])) for lot, obj in original.items()}
lots[-1].name = "Lot renamed"
assert bpy.ops.builderpro.generate_district(seed=24) == {'FINISHED'}
assert snapshot == {lot: (obj.as_pointer(), dict(obj["builderpro_settings"])) for lot, obj in district().items()}

anchor = original[lots[0]]
addon.select(bpy.context, anchor)
assert bpy.ops.builderpro.lock_district_lots() == {'FINISHED'}
locked_mesh = anchor.data
select(lots)
assert bpy.ops.builderpro.generate_district(seed=55, era='HEISEI', houses=0, shops=100, apartments=0) == {'FINISHED'}
assert anchor.data == locked_mesh
assert all(obj["builderpro_building_kind"] == "SHOP" for obj in district().values() if obj != anchor)

before_roofs = {lot: dict(obj["builderpro_settings"]) for lot, obj in district().items()}
assert bpy.ops.builderpro.generate_district(seed=77, roofs_only=True, era='SHOWA',
                                           houses=0, shops=0, apartments=0) == {'FINISHED'}
assert anchor.data == locked_mesh
changed_roofs = 0
for lot, obj in district().items():
    previous = before_roofs[lot]
    current = dict(obj["builderpro_settings"])
    assert all(previous[key] == current[key] for key in current if key not in addon.ROOF_KEYS)
    changed_roofs += any(previous[key] != current[key] for key in addon.ROOF_KEYS)
    if obj != anchor:
        assert obj["builderpro_era"] == 'HEISEI'
assert changed_roofs > 0

mesh = bpy.data.meshes.new("Invalid footprint")
mesh.from_pydata([(0, 0, 0), (1, 0, 0), (1, 0, 1)], [], [(0, 1, 2)])
invalid = bpy.data.objects.new("ZZ Invalid Footprint", mesh)
bpy.context.collection.objects.link(invalid)
select([lots[1], invalid])
before = district()[lots[1]].data
mesh_count = len(bpy.data.meshes)
try:
    bpy.ops.builderpro.generate_district(seed=1, houses=100, shops=0, apartments=0)
except RuntimeError as error:
    assert "horizontal" in str(error)
else:
    raise AssertionError("A vertical face was accepted as a district footprint")
assert district()[lots[1]].data == before
assert len(bpy.data.meshes) == mesh_count

with TemporaryDirectory() as directory:
    path = str(Path(directory) / "district.blend")
    footprint_names = [lot.name for lot in lots]
    anchor_name = anchor.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    select([bpy.data.objects[name] for name in footprint_names])
    anchor = bpy.data.objects[anchor_name]
    locked_mesh = anchor.data
    assert bpy.ops.builderpro.generate_district(seed=99) == {'FINISHED'}
    assert anchor.data == locked_mesh
    assert len(district()) == 20

addon.unregister()
print("BuilderPro district checks passed")
