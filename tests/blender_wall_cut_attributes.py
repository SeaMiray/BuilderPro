"""Verify batched exact cutters and authored UV/normal continuity."""

from collections import Counter
from math import radians
from pathlib import Path
import sys
from unittest.mock import patch

import bpy
from mathutils.bvhtree import BVHTree

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension import cutters
from extension.facade_kits import Component
from extension.shell import FACE_ROLE


def uv(x, z):
    return (3 + .17*x + .2*z, 1 - .025*x + .8*z)


def mesh_object(name, vertices, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    return bpy.data.objects.new(name, mesh)


extension.register()
context = bpy.context
context.scene.unit_settings.system = 'METRIC'
context.scene.unit_settings.scale_length = .5
vertices = [(x*6, 0, z) for x in range(8) for z in (0, 6)]
faces = [(2*i, 2*i+2, 2*i+3, 2*i+1) for i in range(7)]
shell = mesh_object('Seven connected wall sections', vertices, faces)
context.collection.objects.link(shell)
shell.rotation_euler.z = radians(31)
shell.scale.x = -1
finish = bpy.data.materials.new('Custom plaster')
shell.data.materials.append(finish)
source_uv = shell.data.uv_layers.new(name='Authored UV')
slots = shell.data.attributes.new(FACE_ROLE, 'INT', 'FACE')
for polygon in shell.data.polygons:
    polygon.use_smooth = True
    slots.data[polygon.index].value = 1 if polygon.index < 6 else 0
    for index in polygon.loop_indices:
        x, _, z = vertices[shell.data.loops[index].vertex_index]
        source_uv.uv[index].vector = uv(x, z)

display = mesh_object('Window', [(-.7, 0, -.7), (.7, 0, -.7), (.7, 0, .7), (-.7, 0, .7)], [(0, 1, 2, 3)])
kit = bpy.data.collections.new('Window for wall cut tests')
kit.objects.link(display)
diamond = Component()
diamond.profile([(-.7, 0), (0, -.7), (.7, 0), (0, .7)], -.5, .5, 'Wood')
cutter = mesh_object('Diamond cutter', diamond.vertices, diamond.faces)
context.collection.objects.link(cutter)
extension.select(context, shell)
assert bpy.ops.builderpro.bind_module(slot=1, collection_name=kit.name, cutter_name=cutter.name) == {'FINISHED'}
assert bpy.ops.builderpro.wall_layout(slot=1, pattern='SINGLE') == {'FINISHED'}


def inspect(building, opening):
    local = shell.matrix_world.inverted() @ building.matrix_world
    positions = [local @ v.co for v in building.data.vertices]
    exterior = [p for p in building.data.polygons if building.data.materials[p.material_index] == finish]
    assert len(exterior) > len(faces)
    uv_data = building.data.uv_layers['Authored UV'].uv
    for polygon in exterior:
        assert polygon.use_smooth
        for index in polygon.loop_indices:
            point = positions[building.data.loops[index].vertex_index]
            measured = uv_data[index].vector
            assert abs(point.y) < .0002, (point, polygon.index)
            assert max(abs(a-b) for a, b in zip(measured, uv(point.x, point.z))) < .0001
    # Every original shared wall line survives in the same exterior plane.
    exterior_edges = Counter(tuple(sorted(edge)) for face in exterior for edge in face.edge_keys)
    for x in range(6, 37, 6):
        assert any(count == 2 and all(abs(positions[i].x-x) < .0002 for i in edge)
                   and abs(positions[edge[0]].z-positions[edge[1]].z) > 5.99
                   for edge, count in exterior_edges.items()), x
    graph = BVHTree.FromPolygons(positions, [tuple(p.vertices) for p in building.data.polygons])
    for x in range(3, 34, 6):
        assert graph.ray_cast((x, -1, 3), (0, 1, 0), 2)[0] is None, (opening, x)
        edge = .5 if opening == 'solid' else .85
        assert graph.ray_cast((x + edge, -1, 3 + edge), (0, 1, 0), 2)[0] is not None, (opening, x)


with patch.object(cutters, 'evaluate_difference', wraps=cutters.evaluate_difference) as evaluated:
    assert bpy.ops.builderpro.generate(window_setback=.15, cut_wall_thickness=.18) == {'FINISHED'}
    assert evaluated.call_count == 1
building = context.object
inspect(building, 'solid')
assert not any(obj.name.startswith('BuilderPro Temporary') for obj in bpy.data.objects)

extension.select(context, shell)
outline = bpy.data.objects.new('Window outline', display.data)
context.collection.objects.link(outline)
assert bpy.ops.builderpro.bind_module(slot=1, collection_name=kit.name, cutter_name='',
                                     profile_name=outline.name) == {'FINISHED'}
with patch.object(cutters, 'evaluate_difference', wraps=cutters.evaluate_difference) as evaluated:
    assert bpy.ops.builderpro.generate(window_setback=.15) == {'FINISHED'}
    assert not evaluated.called
inspect(context.object, 'profile')

extension.unregister()
print('BuilderPro batched wall cutting and authored attributes checks passed')
