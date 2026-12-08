"""Check evaluated viewport detail, cached selection boxes and full-detail apply."""

from collections import Counter
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension import modules, ui
from extension.preview import DistrictPreview


def count_instances(context, objects):
    names = {obj.name for obj in objects}
    graph = context.evaluated_depsgraph_get()
    return Counter(entry.parent.original.name for entry in graph.object_instances
                   if entry.is_instance and entry.parent and entry.parent.original.name in names)


extension.register()
context = bpy.context
preview = DistrictPreview(context, 42, 'MIXED', (6, 2, 2), street=(50, 9, 7, 4, 11, True, True),
                           method_weights=(1,) * 6)
context.view_layer.update()
full = count_instances(context, preview.objects.values())
index = max(preview.objects, key=lambda i: full[preview.objects[i].name])
selected = preview.objects[index]
preview.select(index)
assert len(preview.bounds[index]) == 8

preview.set_viewport_lod(True)
context.view_layer.update()
low = count_instances(context, preview.objects.values())
assert low[selected.name] == full[selected.name]
assert 2*(sum(low.values()) - low[selected.name]) <= sum(full.values()) - full[selected.name]

other = next(i for i, obj in preview.objects.items() if i != index and low[obj.name] < full[obj.name])
preview.select(other)
context.view_layer.update()
other_object = preview.objects[other]
after = count_instances(context, preview.objects.values())
assert after[other_object.name] == full[other_object.name]
assert after[selected.name] < full[selected.name]
evaluated = other_object.evaluated_get(context.evaluated_depsgraph_get())
assert all((a - (evaluated.matrix_world @ type(a)(b))).length < 1e-5
           for a, b in zip(preview.bounds[other], evaluated.bound_box))

fake_overlay = SimpleNamespace(session=preview, region=None,
                               area=SimpleNamespace(spaces=SimpleNamespace(active=SimpleNamespace(region_3d=None))))
with patch.object(ui, 'bpy', SimpleNamespace(context=None)):
    with patch.object(ui, 'location_3d_to_region_2d', side_effect=lambda _r, _v, position: position.xy):
        with patch.object(ui, 'fill') as draw:
            for _ in range(120):
                ui.BUILDERPRO_OT_preview_district.draw_selection(fake_overlay, None, 1)
            assert draw.call_count == 120 * 8

preview.set_viewport_lod(False)
context.view_layer.update()
assert count_instances(context, preview.objects.values()) == full
preview.set_viewport_lod(True)
assert preview.apply(context) == 100
context.view_layer.update()
final = [obj for obj in context.scene.objects if obj.get('builderpro_batch')]
assert sum(count_instances(context, final).values()) == sum(full.values())
assert all(not getattr(modifier.properties.inputs, modifier.node_group[modules.LOD_INPUT]).value
           for obj in final if (modifier := modules.placement_modifier(obj)))
print(f'BuilderPro viewport LOD checks passed (full={sum(full.values())}, preview={sum(low.values())})')
extension.unregister()
