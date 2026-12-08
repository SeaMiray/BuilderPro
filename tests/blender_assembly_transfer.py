"""Exercise district and footprint conversion through the editable assembly entry point."""

from collections import Counter
from math import isclose, radians
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import extension
from extension.authored_roofs import ROOF_DECK
from extension.edge_modules import HORIZONTAL_TRIMS
from extension.foundations import FOUNDATION_EDGE
from extension.interiors import FLOOR_GUIDE
from extension.modules import EDGE_ROLE, MODULE_SLOT, collection_key
from extension.shell import is_shell
from extension.supports import SUPPORT_EDGE
from extension.wall_roles import face_assignments


extension.register()
context = bpy.context
context.scene.unit_settings.system = 'METRIC'
context.scene.unit_settings.scale_length = .5


def face_roles(obj):
    data = obj.data
    return {material.get("builderpro_role") for material in data.materials if material}


def roof_points(obj):
    data = obj.data
    return {tuple(round(value, 4) for value in obj.matrix_world @ data.vertices[i].co)
            for face in data.polygons if data.materials[face.material_index] is not None
            and data.materials[face.material_index].get("builderpro_role") in ('Roof', 'Lower Roof')
            and face.normal.z > .1 for i in face.vertices}


assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
plot = context.object
plot.location = (15, -6, 4)
plot.rotation_euler.z = radians(19)
plot.scale.x = -1
custom = bpy.data.collections.new("Custom gable storefront")
part = bpy.data.meshes.new("Custom storefront mesh")
part.from_pydata([(-1.1, -.1, -1), (1.1, -.1, -1), (1.1, -.1, 1), (-1.1, -.1, 1)], [], [(0, 1, 2, 3)])
custom.objects.link(bpy.data.objects.new(part.name, part))
assert bpy.ops.builderpro.bind_module(slot=2, collection_name=custom.name) == {'FINISHED'}
edge = frozenset(plot.data.polygons[0].vertices[:2])
layer = plot.data.attributes.new(EDGE_ROLE, 'INT', 'EDGE')
layer.data.foreach_set("value", [2 if frozenset(e.vertices) == edge else 0 for e in plot.data.edges])
assert bpy.ops.builderpro.generate_district(seed=16) == {'FINISHED'}
extension.select(context, next(o for o in context.scene.objects if o.get("builderpro_source") == plot))
assert bpy.ops.builderpro.generate(floors=2, height=2.8, style='GABLE', gable_end_first=True, eave=.52,
                                   lower_roof_side=1, lower_roof_depth=1.1, lower_post_spacing=2.25,
                                   roof_cover='METAL', rain_gutters=True, foundation=.335, foundation_offset=-.04,
                                   floor_slabs=True, ventilation_parts=False, rafter_spacing=.455,
                                   soffit_mode='OPEN') == {'FINISHED'}
original = context.object
assert original.get("builderpro_batch")
source_mesh = original.data
original_roof = roof_points(original)

assert bpy.ops.builderpro.make_assembly_shell() == {'FINISHED'}
assembly = context.object
source = assembly["builderpro_source"]
assert source["builderpro_assembly_origin"] == plot
assert source != plot and is_shell(source) and not assembly.get("builderpro_batch")
assert original.hide_get() and original.hide_render and original.data == source_mesh
assert original["builderpro_source"] == plot and not is_shell(plot)
assert source[collection_key(2)] == custom
explicit = Counter(face.slot for face in face_assignments(source) if face.slot)
assert explicit[2] == 2 and sum(explicit.values()) == 8
deck = source.data.attributes[ROOF_DECK].data
assert Counter(round(d.value * .5, 3) for d in deck if d.value) == {.12: 2, .095: 1}
assert sum(item.value for item in source.data.attributes[FOUNDATION_EDGE].data) == 4
assert sum(item.value for item in source.data.attributes[FLOOR_GUIDE].data) == 4
assert sum(item.value for item in source.data.attributes[SUPPORT_EDGE].data) >= 3
assert roof_points(assembly) == original_roof
assert {"Floor", "Foundation", "Support", "Downspout"} <= face_roles(assembly)
slots = Counter(item.value for item in assembly.data.attributes[MODULE_SLOT].data if item.value)
assert slots[2] > 0 and slots[1] > 0
assert any(entry["status"] == "AUTO" for entry in assembly.data["builderpro_drain_report"].values())
assert isclose(min(v.co.z for v in assembly.data.vertices), min(v.co.z for v in original.data.vertices), abs_tol=1e-5)

# A regenerated copy has its own source and its original district result remains untouched.
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert context.object == assembly and original.data == source_mesh
assert bpy.ops.builderpro.edge_layout(slot=str(HORIZONTAL_TRIMS[0]), collection_name=custom.name) == {'FINISHED'}
assert context.object == assembly
extension.select(context, source)
source.hide_set(False)
assert bpy.ops.builderpro.generate() == {'FINISHED'} and context.object == assembly

# Compare a nonrectangular roof and check that the optional original remains visible.
outline = [(0, 0), (10, 0), (10, 3), (4, 3), (4, 8), (0, 8)]
data = bpy.data.meshes.new("L footprint")
data.from_pydata([(x, y, 0) for x, y in outline[::-1]], [], [tuple(range(len(outline)))])
lot = bpy.data.objects.new(data.name, data)
context.collection.objects.link(lot)
lot.location = (-30, 0, 1)
extension.select(context, lot)
assert bpy.ops.builderpro.generate(floors=1, style='SHED', eave=.40, pitch=radians(24)) == {'FINISHED'}
other = context.object
roof_l = roof_points(other)
assert bpy.ops.builderpro.make_assembly_shell(hide_original=False) == {'FINISHED'}
assert not other.hide_get() and not other.hide_render and roof_points(context.object) == roof_l
assert bpy.ops.builderpro.make_assembly_shell.poll() is False

with TemporaryDirectory() as directory:
    path = str(Path(directory) / "assembly-copy.blend")
    name = assembly.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    assembly = bpy.data.objects[name]
    extension.select(context, assembly)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert roof_points(assembly) == original_roof

extension.unregister()
print("BuilderPro editable assembly copy checks passed")
