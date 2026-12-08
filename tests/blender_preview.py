"""Exercise preview staging without a graphical context."""

import importlib
import sys
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy


sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
addon = importlib.import_module("extension")
addon.register()
from extension.preview import DistrictPreview


lots = []
for i in range(3):
    bpy.context.scene.cursor.location = (i * 11, 0, 0)
    assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
    lots.append(bpy.context.object)
for lot in lots:
    lot.select_set(True)


def committed():
    return {obj["builderpro_source"]: obj for obj in bpy.context.scene.objects if obj.get("builderpro_batch")}


preview = DistrictPreview(bpy.context, 24, 'MIXED', (6, 2, 2))
assert len(preview.objects) == 3 and not committed()
chosen = preview.objects[0]
assert preview.pick(chosen)
assert preview.toggle_lock()
frozen = preview.drafts[0].data[1]
assert preview.refresh(bpy.context) == 2
assert preview.drafts[0].data[1] == frozen
preview.select(1)
previous = preview.drafts[1].settings.copy()
assert preview.refresh(bpy.context, roofs_only=True) == 1
assert all(previous[k] == v for k, v in preview.drafts[1].settings.items() if k not in addon.ROOF_KEYS)
preview.move_drain(bpy.context, (15.0, 2.70, 1.0))
assert abs(preview.drafts[1].drain_overrides["2"] - 0.95) < 1e-5
edits = {"kind": "APARTMENT", "period": "HEISEI", "floors": 4, "street_finish": "TILE",
         "style": "HIP", "lower_roof_depth": 1.1, "drainage": True,
         "foundation_projection": 0.125, "foundation_offset": -0.125, "lower_post_spacing": 2.0,
         "foundation_joint": "VENTED", "outdoor_socket": True, "metal_coping": False}
preview.edit_lot(bpy.context, 1, edits)
pinned = preview.drafts[1]
assert pinned.identity[:2] == ("APARTMENT", "HEISEI")
assert pinned.settings["floors"] == 4 and pinned.settings["style"] == "HIP"
assert pinned.settings["lower_roof_depth"] == 1.1
assert all(pinned.settings[key] == edits[key]
           for key in ("foundation_projection", "foundation_offset", "lower_post_spacing", "foundation_joint",
                       "outdoor_socket", "metal_coping"))
try:
    preview.edit_lot(bpy.context, 1, {"lower_roof_side": 99})
except ValueError as error:
    assert "side does not exist" in str(error)
else:
    raise AssertionError("An invalid lower roof side was applied")
assert preview.drafts[1] is pinned
assert preview.refresh(bpy.context) == 2
assert preview.drafts[1].lot_edits == edits
assert preview.drafts[1].settings["style"] == "HIP"
assert preview.drafts[1].settings["floors"] == 4
assert preview.refresh(bpy.context, roofs_only=True) == 1
assert preview.drafts[1].settings["style"] == "HIP"
assert abs(preview.drafts[1].drain_overrides["2"] - 0.95) < 1e-5
assert not committed()
assert preview.apply(bpy.context) == 3
assert len(committed()) == 3
assert committed()[lots[0]]["builderpro_batch_locked"]
assert abs(committed()[lots[1]]["builderpro_drain_overrides"]["2"] - 0.95) < 1e-5
assert dict(committed()[lots[1]]["builderpro_lot_edits"]) == edits
assert not any(collection.name.startswith("BuilderPro · Temporary preview") for collection in bpy.data.collections)

before = {source: target.data for source, target in committed().items()}
mesh_count = len(bpy.data.meshes)
preview = DistrictPreview(bpy.context, 51, 'HEISEI', (0, 0, 1), keep_existing=True)
assert not preview.objects
assert all(not obj.hide_get() for obj in committed().values())
preview.edit_lot(bpy.context, 1, {}, reset=True)
assert preview.drafts[1].lot_edits == {}
assert set(preview.objects) == {1}
assert committed()[lots[1]]["builderpro_lot_edits"]["floors"] == 4
assert preview.pick(committed()[lots[0]])
assert preview.toggle_lock()
assert preview.refresh(bpy.context) == 3
preview.close()
assert {source: target.data for source, target in committed().items()} == before
assert committed()[lots[0]]["builderpro_batch_locked"]
assert all(lot.select_get() for lot in lots)
assert all(not obj.hide_get() for obj in committed().values())
assert len(bpy.data.meshes) == mesh_count
assert not any(obj.name.startswith("Preview ·") for obj in bpy.data.objects)

assert bpy.ops.builderpro.generate_district(seed=99, houses=0, shops=1, apartments=0) == {'FINISHED'}
assert committed()[lots[1]]["builderpro_building_kind"] == "APARTMENT"
assert committed()[lots[1]]["builderpro_settings"]["floors"] == 4
assert committed()[lots[1]]["builderpro_settings"]["style"] == "HIP"

with TemporaryDirectory() as directory:
    path = str(Path(directory) / "edited-district.blend")
    name = lots[1].name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    assert bpy.ops.builderpro.generate_district(seed=108, houses=0, shops=1, apartments=0) == {'FINISHED'}
    building = committed()[bpy.data.objects[name]]
    assert dict(building["builderpro_lot_edits"]) == edits
    assert building["builderpro_settings"]["floors"] == 4

context = bpy.context
context.scene.cursor.location = (12, -7, 3)
context.scene.unit_settings.system = 'METRIC'
context.scene.unit_settings.scale_length = 0.5
existing = dict(committed())
before = set(bpy.data.objects)
counts = (len(bpy.data.meshes), len(bpy.data.node_groups))
street = (3, 8, 6, 3, 10, True)
preview = DistrictPreview(context, 24, 'MIXED', (6, 2, 2), street=street)
assert len(preview.lots) == 6 and len(preview.temporary_sources) == 6
assert committed() == existing
for lot in preview.lots:
    assert lot.source.location.z == 3
    front_y = lot.outline[0][1]
    assert lot.outline[1][1] == front_y
    y = lot.source.location.y
    assert (y, front_y) in {(9, -3), (-23, 3)}
    assert round(lot.source.location.x) in {-10, 12, 34}
designs = {draft.lot.key: draft.settings for draft in preview.drafts.values()}
preview.close()
assert set(bpy.data.objects) == before
assert (len(bpy.data.meshes), len(bpy.data.node_groups)) == counts

preview = DistrictPreview(context, 24, 'MIXED', (6, 2, 2), street=street)
assert {draft.lot.key: draft.settings for draft in preview.drafts.values()} == designs
destination = context.collection
assert preview.apply(context) == 6
buildings = {source: building for source, building in committed().items() if source not in existing}
assert len(buildings) == 6
assert all(source.name in destination.objects and not source.hide_get() for source in buildings)
assert all(building["builderpro_lot_key"] in designs for building in buildings.values())

def street_geometry(seed, both_sides=True):
    settings = (6, 8, 7, 2.5, 10, both_sides, True)
    preview = DistrictPreview(context, seed, 'MIXED', (6, 2, 2), street=settings)
    original = [(lot.key, lot.source.location.copy(), lot.outline) for lot in preview.lots]
    assert preview.refresh(context) == len(preview.lots)
    assert original == [(lot.key, lot.source.location, lot.outline) for lot in preview.lots]
    preview.close()
    return original


varied = street_geometry(24)
assert varied == street_geometry(24) and varied != street_geometry(25)
assert varied[:6] == street_geometry(24, both_sides=False)
cursor = context.scene.cursor.location
for i, sign in enumerate((1, -1)):
    row = varied[i * 6:(i + 1) * 6]
    spans = []
    setbacks = set()
    for _, position, outline in row:
        assert position.z == cursor.z
        x = (position.x - cursor.x) * 0.5
        left, right = min(p[0] for p in outline), max(p[0] for p in outline)
        assert 6 - 1e-5 <= right - left <= 10 + 1e-5
        assert outline[0][1] * sign < 0 and outline[0][1] == outline[1][1]
        front = ((position.y - cursor.y) * 0.5 + outline[0][1]) * sign
        assert 5 - 1e-5 <= front <= 6.4 + 1e-5
        spans.append((x + left, x + right))
        setbacks.add(round(front - 5, 3))
    assert len(setbacks) > 1
    assert isclose(spans[0][0], -spans[-1][1], abs_tol=1e-5)
    assert all(b[0] - a[1] >= 2.5 - 1e-5 for a, b in zip(spans, spans[1:]))

assert addon.district.LOT_SETTING_KEYS <= set(addon.ui.BUILDERPRO_OT_edit_preview_lot.__annotations__)
from types import SimpleNamespace


class _DummyLayout:
    def prop(self, *args, **kwargs):
        pass


addon.BUILDERPRO_OT_move_drain.draw(
    SimpleNamespace(layout=_DummyLayout(), side=1, lower_roof=False, automatic=True, position=0.5),
    SimpleNamespace(object=None),
)
addon.BUILDERPRO_OT_move_drain.draw(
    SimpleNamespace(layout=_DummyLayout(), side=1, lower_roof=False, automatic=True, position=0.5),
    SimpleNamespace(object=bpy.context.object),
)

tod_lot = addon.create_footprint(bpy.context.scene.collection, addon.Vector((40.0, 0.0, 0.0)), 8.0, 6.0, 1.0, name="TodLot")
addon.select(bpy.context, tod_lot)
tod_preview = DistrictPreview(bpy.context, 31, 'HEISEI', (1, 0, 0))
try:
    assert tod_preview.time_of_day == 'DAY'
    for expected in ('EVENING', 'NIGHT', 'LATE_NIGHT', 'DAY'):
        assert tod_preview.cycle_time_of_day(bpy.context) == expected
        assert "time_of_day" not in tod_preview.drafts[0].lot_edits
        assert tod_preview.drafts[0].settings["time_of_day"] == expected
finally:
    tod_preview.close()

addon.unregister()
print("BuilderPro preview staging checks passed")
