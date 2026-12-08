"""Verify repeated modules on short connected chords and around a closed loop."""

import sys
from itertools import accumulate
from math import cos, floor, isclose, pi, sin
from pathlib import Path

import bpy
from mathutils import Euler, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.edge_modules import EDGE_MODULE, connected_paths, edge_spans
from extension.modules import MODULE_ROTATION, MODULE_SLOT


extension.register()
context = bpy.context
parts = bpy.data.collections.new("Path module")
part_mesh = bpy.data.meshes.new("Path block")
part_mesh.from_pydata([(-0.25, 0, 0), (0.25, 0, 0), (0.25, 0, 0.1), (-0.25, 0, 0.1)], [], [(0, 1, 2, 3)])
parts.objects.link(bpy.data.objects.new(part_mesh.name, part_mesh))


def create_shell(coords, segments):
    data = bpy.data.meshes.new("Path shell")
    data.from_pydata(coords, [], [tuple(range(len(coords)))])
    keys = {frozenset(edge) for edge in segments}
    tags = [9 if frozenset(edge.vertices) in keys else 0 for edge in data.edges]
    data.attributes.new(EDGE_MODULE, 'INT', 'EDGE').data.foreach_set("value", tags)
    source = bpy.data.objects.new(data.name, data)
    context.collection.objects.link(source)
    extension.select(context, source)
    assert bpy.ops.builderpro.bind_module(slot=9, collection_name=parts.name) == {'FINISHED'}
    return source


def check_path(source, closed, expected_count):
    data = source.data
    pairs = [(edge, attr.value) for edge, attr in zip(data.edges, data.attributes[EDGE_MODULE].data) if attr.value]
    frames = list(edge_spans(data, [v.co.copy() for v in data.vertices], False, pairs))
    path, = connected_paths(frames)
    edges, is_loop = path
    assert is_loop == closed and len(edges) == len(pairs)
    assert all(edge.length < 0.50 for edge in edges)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    target = context.object
    assert target.data["builderpro_short_edges"] == len(edges)
    assert bpy.ops.builderpro.edge_layout(slot='9', spacing=0.6, follow_path=True) == {'FINISHED'}
    mesh = target.data
    assert "builderpro_short_edges" not in mesh
    indices = [i for i, item in enumerate(mesh.attributes[MODULE_SLOT].data) if item.value == 9]
    assert len(indices) == expected_count
    ends = list(accumulate(edge.length for edge in edges))
    stations = []
    for index in indices:
        point = mesh.vertices[index].co
        axis = Euler(mesh.attributes[MODULE_ROTATION].data[index].vector).to_matrix() @ Vector((1, 0, 0))
        for j, edge in enumerate(edges):
            displacement = point - edge.start
            along = displacement.dot(edge.tangent)
            if -1e-5 <= along <= edge.length + 1e-5 and (displacement - along * edge.tangent).length < 1e-5:
                if axis.dot(edge.tangent) > 0.99999:
                    stations.append((ends[j - 1] if j else 0) + along)
                    break
        else:
            raise AssertionError("The module origin and orientation must match a segment on the path")
    step = ends[-1] / expected_count if closed else 0.6
    assert all(isclose(end - start, step, abs_tol=1e-5) for start, end in zip(stations, stations[1:]))
    assert isclose(stations[0], ends[-1] - stations[-1], abs_tol=1e-5)


arc = [(3 * sin(-0.55 + 1.1 * i / 18), 3 * (1 - cos(-0.55 + 1.1 * i / 18)), 1) for i in range(19)]
open_shell = create_shell(arc + [(arc[-1][0], 2, 1), (arc[0][0], 2, 1)], [(i, i + 1) for i in range(18)])
check_path(open_shell, False, 5)
ring = [(2 * cos(2 * pi * i / 36), 2 * sin(2 * pi * i / 36), 1) for i in range(36)]
closed_shell = create_shell(ring, [(i, (i + 1) % 36) for i in range(36)])
check_path(closed_shell, True, floor(2 * pi * 2 / 0.6))
square = [(0, 0, 1), (1, 0, 1), (2, 0, 1), (2, 1, 1),
          (2, 2, 1), (1, 2, 1), (0, 2, 1), (0, 1, 1)]
sharp = create_shell(square, [(i, (i + 1) % 8) for i in range(8)])
frames = list(edge_spans(sharp.data, [v.co.copy() for v in sharp.data.vertices], False,
                         [(edge, 9) for edge in sharp.data.edges]))
assert [(len(path), closed) for path, closed in connected_paths(frames)] == [(2, False)] * 4

extension.unregister()
print("BuilderPro edge path checks passed")
