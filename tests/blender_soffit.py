"""Check soffit coverage, insert mounting and collection overrides."""

import sys
from math import isclose
from pathlib import Path

import bpy
from mathutils import Euler, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.geometry import generate, inside_loop, offset_polygon, segments
from extension.soffit import SOFFIT_VENT_SLOT


def area(points):
    return abs(sum(a[0] * b[1] - a[1] * b[0] for a, b in segments(points))) / 2


settings = dict(floors=2, height=2.9, bay_width=2.7, window_width=1.25, pitch=0.5, eave=0.35,
                foundation=0.22, floor_slabs=True, rain_gutters=True, ventilation_parts=True)
rectangle = [(0, 0), (8, 0), (8, 6), (0, 6)]
concave = [(0, 0), (9, 0), (9, 4), (5, 4), (5, 8), (0, 8)]
trapezoid = [(0, 0), (8, 0), (9, 6), (1, 5)]
roles = {'Soffit', 'Soffit Vent Recess'}

for outline, style in ((rectangle, 'GABLE'), (rectangle, 'HIP'), (rectangle, 'SHED'),
                       (concave, 'GABLE'), (trapezoid, 'HIP')):
    perimeter = offset_polygon(outline, settings['eave'])
    for mode in ('OPEN', 'PANEL', 'VENTED'):
        mesh = generate(outline, style=style, soffit_mode=mode, **settings)
        actual = sum(area([mesh.vertices[i] for i in face]) for face, role in zip(mesh.faces, mesh.roles) if role in roles)
        expected = area(perimeter) - area(outline) if mode != 'OPEN' else 0
        assert isclose(actual, expected, abs_tol=2e-4), (style, mode, actual, expected)
        inserts = [(i, point, rotation) for i, (point, rotation, slot) in enumerate(mesh.anchors) if slot == SOFFIT_VENT_SLOT]
        assert bool(inserts) == (mode == 'VENTED')
        for i, (x, y, _), rotation in inserts:
            assert inside_loop(x, y, perimeter) and not inside_loop(x, y, outline)
            assert 0 < mesh.anchor_scales[i][0] <= 1.2 and mesh.anchor_scales[i][1] == 0.05
            assert (Euler(rotation).to_matrix() @ Vector((0, 0, 1))).z > 0.8
    exposed = generate(outline, style=style, soffit_mode='OPEN', **settings)
    assert exposed.drain_report == mesh.drain_report

shallow = generate(rectangle, style='GABLE', soffit_mode='VENTED', **(settings | {'eave': 0.10}))
assert 'Soffit' in shallow.roles and 'Soffit Vent Recess' not in shallow.roles
bare_flat = generate(rectangle, style='FLAT', soffit_mode='VENTED', **settings)
annex = generate(rectangle, style='FLAT', soffit_mode='VENTED', lower_roof_depth=1.1, **settings)
assert 'Soffit' not in bare_flat.roles and 'Soffit' in annex.roles

extension.register()
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
source = bpy.context.object
collection = bpy.data.collections.new('User soffit insert')
collection.objects.link(bpy.data.objects.new('Test insert', bpy.data.objects['Cube'].data))
assert bpy.ops.builderpro.bind_module(slot=SOFFIT_VENT_SLOT, collection_name=collection.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(style='HIP', soffit_mode='VENTED') == {'FINISHED'}
target = bpy.context.object
tree = extension.modules.placement_modifier(target).node_group
assert target['builderpro_source'] == source
assert target['builderpro_settings']['soffit_mode'] == 'VENTED'
assert any(node.bl_idname == 'GeometryNodeCollectionInfo' and node.inputs['Collection'].default_value == collection
           for node in tree.nodes)
assert bpy.ops.builderpro.generate(soffit_mode='OPEN') == {'FINISHED'}
assert extension.modules.placement_modifier(target) is None

extension.unregister()
print('BuilderPro soffit checks passed')
