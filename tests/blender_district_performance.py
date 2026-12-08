"""Check full-detail district instancing and report a clean-process benchmark."""

from collections import Counter
from ctypes import POINTER, Structure, byref, c_size_t, c_ulong, c_void_p, sizeof
import json
from math import isclose
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension import facade_kits, kit_library, modules
from extension.preview import DistrictPreview


def peak_working_set():
    if sys.platform != 'win32':
        from resource import RUSAGE_SELF, getrusage
        return getrusage(RUSAGE_SELF).ru_maxrss / (1024 if sys.platform == 'linux' else 2**20)
    from ctypes import windll

    class Counters(Structure):
        _fields_ = [('size', c_ulong), ('faults', c_ulong), ('peak', c_size_t),
                    ('working_set', c_size_t), ('peak_paged', c_size_t), ('paged', c_size_t),
                    ('peak_nonpaged', c_size_t), ('nonpaged', c_size_t), ('pagefile', c_size_t),
                    ('peak_pagefile', c_size_t)]

    memory = windll.psapi.GetProcessMemoryInfo
    memory.argtypes = [c_void_p, POINTER(Counters), c_ulong]
    process = windll.kernel32.GetCurrentProcess
    process.restype = c_void_p
    counters = Counters()
    assert memory(process(), byref(counters), sizeof(counters))
    return counters.peak / 2**20


def expected_assets(obj, bank):
    return Counter(bank.objects[item.value - 1].name for item in obj.data.attributes[modules.BANK_INDEX].data
                   if item.value)


def actual_assets(context, names):
    graph = context.evaluated_depsgraph_get()
    return Counter((instance.parent.original.name, instance.object.original.name)
                   for instance in graph.object_instances if instance.is_instance
                   and instance.parent and instance.parent.original.name in names)


extension.register()
context = bpy.context
initial_collections = set(bpy.data.collections)
started = perf_counter()
preview = DistrictPreview(context, 42, 'MIXED', (6, 2, 2), street=(50, 9, 7, 4, 11, True, True),
                           method_weights=(1,) * 6)
context.view_layer.update()
elapsed = perf_counter() - started
bank = preview.stage.bank.collection
names = {obj.name for obj in preview.objects.values()}
collections = set(bpy.data.collections) - initial_collections
trees = {draft.data[2] for draft in preview.drafts.values()}
expected = Counter({(obj.name, asset): count for obj in preview.objects.values()
                    for asset, count in expected_assets(obj, bank).items()})
assert len(preview.drafts) == 100 and len(trees) == 1 and len(collections) == 2
assert not any(':metric:' in str(coll.get(kit_library.KIT_TAG, '')) for coll in collections)
assert len({obj[kit_library.KIT_TAG] for obj in bank.objects}) == len(bank.objects)
metrics = dict(seconds=elapsed, peak_mib=peak_working_set(), collections=len(collections),
               referenced_collections=1, prototype_meshes=len(bank.objects), node_trees=len(trees),
               instances=sum(expected.values()))
print('DISTRICT_PERFORMANCE', json.dumps(metrics, sort_keys=True), flush=True)
# The era-specific fitting and gutter presets changed the full-detail inventory.
assert metrics['instances'] == 76_803, metrics
assert actual_assets(context, names) == expected
assert len({draft.settings['construction_method'] for draft in preview.drafts.values()}) == 6
assert not any(modules.placement_modifier(obj.evaluated_get(context.evaluated_depsgraph_get())).node_warnings
               for obj in preview.objects.values())

# Confirm that the packed nodes and instance ordering survive a saved file.
lots = tuple(preview.lots)
assert preview.apply(context) == 100
buildings = {obj['builderpro_source']: obj for obj in context.scene.objects if obj.get('builderpro_batch')}
sample = buildings[lots[0].source]
sample_name = sample.name
sample_assets = expected_assets(sample, bank)
faces = len(sample.data.polygons) + sum(len(bank.objects[name].data.polygons) * count
                                       for name, count in sample_assets.items())
with TemporaryDirectory() as directory:
    path = str(Path(directory) / 'packed-district.blend')
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    sample = bpy.data.objects[sample_name]
    assert actual_assets(context, {sample_name}) == Counter({(sample_name, name): count
                                                            for name, count in sample_assets.items()})
    extension.select(context, sample)
    assert bpy.ops.builderpro.bake() == {'FINISHED'}
    assert len(context.object.data.polygons) == faces

# Compare all fitted variants to the exact legacy meshes, including material and UV order.
metric_bank = kit_library.PrototypeBank()
recipes = [facade_kits.sized_sash(facade_kits.ALUMINUM_SASH, style, 2.413, 1.184)
           for style in ('SLIDING', 'CASEMENT', 'FIX', 'DOUBLE_HUNG', 'BAY')]
recipes.extend(facade_kits.sized_rafter(cut, 1.913, .713) for cut in ('PLUMB', 'LEVEL'))
for recipe in recipes:
    index = facade_kits.fitted_collection(recipe, .5, metric_bank)
    assert facade_kits.fitted_collection(recipe, .5, metric_bank) == index
    packed = metric_bank.collection.objects[index].data
    unpacked = facade_kits.fitted_collection(recipe, .5).objects[0].data
    assert [tuple(v.co) for v in packed.vertices] == [tuple(v.co) for v in unpacked.vertices]
    assert [tuple(p.vertices) for p in packed.polygons] == [tuple(p.vertices) for p in unpacked.polygons]
    assert list(packed.materials) == list(unpacked.materials)
    assert all(isclose((a.vector - b.vector).length, 0, abs_tol=1e-6)
               for a, b in zip(packed.uv_layers['UVMap'].uv, unpacked.uv_layers['UVMap'].uv))

# User kits are composed with the bank rather than packed or changed in place.
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
source = context.object
custom_data = bpy.data.meshes.new('Custom district window')
custom_data.from_pydata([(-.4, 0, -.5), (.4, 0, -.5), (.4, 0, .5), (-.4, 0, .5)], [], [(0, 1, 2, 3)])
custom_obj = bpy.data.objects.new(custom_data.name, custom_data)
custom = bpy.data.collections.new(custom_data.name)
custom.objects.link(custom_obj)
assert bpy.ops.builderpro.bind_module(slot=1, collection_name=custom.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate_district(era='HEISEI', construction_mix='MIXED',
                                           method_weights=(0, 1, 0, 0, 0, 0),
                                           houses=1, shops=0, apartments=0) == {'FINISHED'}
custom_building = next(obj for obj in context.scene.objects if obj.get('builderpro_source') == source)
context.view_layer.update()
graph = context.evaluated_depsgraph_get()
assert any(instance.is_instance and instance.parent and instance.parent.original == custom_building
           and instance.object.original == custom_obj for instance in graph.object_instances)
assert list(custom.objects) == [custom_obj] and custom_obj.data == custom_data
assert custom_building.data.attributes.get(modules.BANK_INDEX) is not None

extension.unregister()
print('BuilderPro full-detail district performance checks passed')
