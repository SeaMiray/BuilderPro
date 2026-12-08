"""Check continuous foundation walls, shared grade, and replaceable lower roof posts."""

import sys
from collections import Counter
from math import isclose
from pathlib import Path

import bpy
from mathutils import Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.drainage import pipe_route_and_support
from extension.facade_kits import FOUNDATION_VENT_SLOT
from extension.geometry import FOUNDATION_FLASHING_SLOT, SUPPORT_BASE_SLOT, SUPPORT_POST_SLOT, generate, segments


extension.register()
outline = [(0, 0), (8, 0), (8, 6), (0, 6)]
settings = dict(floors=2, height=2.9, bay_width=2.7, window_width=1.25, style='GABLE', pitch=0.5,
                eave=0.4, foundation=0.36, floor_slabs=True, frontage='HOUSE', ventilation_parts=True,
                rain_gutters=True, porch_depth=1.1, lower_roof_depth=1.15, deck_depth=1.35)


def points(mesh, role):
    return {mesh.vertices[i] for face, material in zip(mesh.faces, mesh.roles) if material == role for i in face}


def near(value, expected):
    return isclose(value, expected, abs_tol=1e-5)


default = generate(outline, **settings)
assert len(points(default, 'Support')) == 16
assert not points(default, 'Support Footing')
assert near(min(p[2] for p in points(default, 'Foundation')), -0.36)

edited = dict(settings, foundation_projection=0.12, foundation_offset=-0.16, lower_post_spacing=2)
result = generate(outline, **edited)
plinth = points(result, 'Foundation')
assert near(min(p[0] for p in plinth), -0.12) and near(max(p[1] for p in plinth), 6.12)
assert near(min(p[2] for p in plinth), -0.52)
assert any(near(x, -0.12) and near(z, -0.16) for x, _, z in plinth)
foundation_faces = [face for face, role in zip(result.faces, result.roles)
                    if role == 'Foundation' or (role in ('Reveal', 'Vent Recess')
                                               and all(result.vertices[i][2] < 0 for i in face))]
assert set(Counter(tuple(sorted(edge)) for face in foundation_faces for edge in segments(face)).values()) == {2}
vents = [point for point, _, slot in result.anchors if slot == FOUNDATION_VENT_SLOT]
assert len(vents) == 3 and all(near(z, -0.34) for _, _, z in vents)
assert any(near(y, 6.12) for _, y, _ in vents)
assert near(min(p[2] for p in points(result, 'Support Footing')), -0.52)
assert near(min(p[2] for p in points(result, 'Support')), -0.42)
assert all(abs(x - 4) > 0.50 for x, _, _ in points(result, 'Support Footing'))
assert near(min(p[2] for p in points(result, 'Porch Concrete')), -0.52)
assert near(min(p[2] for p in points(result, 'Deck Footing')), -0.52)
assert min(p[1] for p in points(result, 'Deck Footing')) > 6.12
assert result.drain_report['A1']['status'] == 'AUTO'

custom = generate(outline, **edited, slots=(SUPPORT_POST_SLOT, SUPPORT_BASE_SLOT))
posts = {p[:2]: (p[2], custom.anchor_scales[i]) for i, (p, _, slot) in enumerate(custom.anchors)
         if slot == SUPPORT_POST_SLOT}
bases = {p[:2]: (p[2], custom.anchor_scales[i]) for i, (p, _, slot) in enumerate(custom.anchors)
         if slot == SUPPORT_BASE_SLOT}
assert 3 <= len(posts) == len(bases) <= 5 and posts.keys() == bases.keys()
for station, (z, scale) in bases.items():
    assert near(station[1], -1.055) and near(z, -0.52) and near(scale[2], 0.1)
    assert near(posts[station][0], z + scale[2]) and posts[station][1][2] > 1.5
assert not points(custom, 'Support') and not points(custom, 'Support Footing')

joint = generate(outline, **edited, foundation_joint='VENTED')
assert near(min(p[2] for p in points(joint, 'Foundation')), -0.52)
assert near(max(p[2] for p in points(joint, 'Foundation')), -0.023)
assert points(joint, 'Foundation Joint') and points(joint, 'Foundation Flashing')
assert not any(slot == FOUNDATION_VENT_SLOT for _, _, slot in joint.anchors)
door_left, door_right = joint.entry_intervals[(outline[0], outline[1])]
assert all(not door_left + 1e-5 < x < door_right - 1e-5
           for x, y, _ in points(joint, 'Foundation Flashing') if -0.026 < y < 0.04)
custom_joint = generate(outline, **edited, foundation_joint='VENTED', slots=(FOUNDATION_FLASHING_SLOT,))
assert sum(slot == FOUNDATION_FLASHING_SLOT for _, _, slot in custom_joint.anchors) == 6
assert all(custom_joint.anchor_scales[i][0] > 1 for i, (_, _, slot) in enumerate(custom_joint.anchors)
           if slot == FOUNDATION_FLASHING_SLOT)

path, lower, upper = pipe_route_and_support(Vector((2, -0.45, 2.5)), Vector((2, 0, 2.5)),
                                           Vector((0, -1, 0)), -0.52, (-0.16, 0.12))
assert all(a.z > b.z for a, b in zip(path, path[1:]))
assert all(p.y < -0.155 for p in path if p.z <= -0.16)
assert lower.z > -0.16 and upper.z > lower.z and near(lower.y, upper.y)

irregular = [(0, 0), (8, 0), (8, 3), (3, 3), (3, 6), (0, 6)]
inner_edge = generate(irregular, **edited).drain_blockers[((8, 3), (3, 3))]
assert any(near(start, 4.88) and near(end, 5) for start, end in inner_edge)
inset = generate(outline, **(edited | {'foundation_projection': -0.08}))
assert near(min(x for x, _, z in points(inset, 'Foundation') if near(z, -0.52)), 0.08)
try:
    generate([(0, 0), (8, 0), (8, 0.2), (0, 0.2)], **(edited | {'foundation_projection': -0.15,
                                                                 'lower_roof_depth': 0}))
except ValueError as exc:
    assert 'foundation offset' in str(exc)
else:
    raise AssertionError('An inset must preserve the edge directions of the foundation')

assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
for slot in (SUPPORT_POST_SLOT, SUPPORT_BASE_SLOT, FOUNDATION_FLASHING_SLOT):
    collection = bpy.data.collections.new(f'User foundation part {slot}')
    collection.objects.link(bpy.data.objects.new('Support component', bpy.data.objects['Cube'].data))
    assert bpy.ops.builderpro.bind_module(slot=slot, collection_name=collection.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(lower_roof_depth=1.15, lower_post_spacing=2,
                                 foundation_projection=0.12, foundation_offset=-0.16,
                                 foundation_joint='VENTED') == {'FINISHED'}
building = bpy.context.object
group = extension.modules.placement_modifier(building).node_group
used = {node.inputs['Collection'].default_value.name for node in group.nodes
        if node.bl_idname == 'GeometryNodeCollectionInfo'}
assert {f'User foundation part {slot}' for slot in (SUPPORT_POST_SLOT, SUPPORT_BASE_SLOT, FOUNDATION_FLASHING_SLOT)} <= used

extension.unregister()
print('BuilderPro foundation and lower roof support checks passed')
