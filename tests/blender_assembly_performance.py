"""Measure authored-wall edits and verify solid-cut reuse."""

from math import ceil, isclose
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import bmesh
import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension import assembly_preview, cutters
from extension.facade_kits import Component
from extension.shell import FACE_ROLE


extension.register()
context = bpy.context


def mesh_object(name, vertices, faces):
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, [], faces)
    return bpy.data.objects.new(name, data)


def shell(name, kit, cutter=None):
    vertices = [(i*4, 0, z) for i in range(7) for z in (0, 3)]
    faces = [(2*i, 2*i+2, 2*i+3, 2*i+1) for i in range(6)]
    source = mesh_object(name, vertices, faces)
    context.collection.objects.link(source)
    tag = source.data.attributes.new(FACE_ROLE, 'INT', 'FACE')
    tag.data.foreach_set('value', [1]*len(faces))
    extension.select(context, source)
    assert bpy.ops.builderpro.bind_module(slot=1, collection_name=kit.name,
                                         cutter_name=cutter.name if cutter else '') == {'FINISHED'}
    assert bpy.ops.builderpro.wall_layout(slot=1, pattern='SINGLE') == {'FINISHED'}
    return source


def measure(source, with_cutter):
    session = assembly_preview.AssemblyPreview(context, source, None)
    assembly_preview.ACTIVE = session
    session.begin(context)
    assert not session.error, session.error
    assert len(session.cut_cache) == (6 if with_cutter else 0)
    edit = bmesh.from_edit_mesh(source.data)
    edit.verts.ensure_lookup_table()
    vertex = edit.verts[0]

    def change(delta):
        vertex.co.x += delta
        bmesh.update_edit_mesh(source.data, loop_triangles=False, destructive=False)
        context.view_layer.update()

    if with_cutter:
        with patch.object(cutters, 'evaluate_wall_batch', wraps=cutters.evaluate_wall_batch) as batch:
            change(.01)
            assert session.refresh(context)
            assert batch.call_count == 1 and len(batch.call_args.args[1]) == 1
            change(-.01)
            assert session.refresh(context)
        cached = [vertex.co.copy() for vertex in session.display.data.vertices]
        cached_faces = [tuple(face.vertices) for face in session.display.data.polygons]
        session.cut_cache.clear()
        assert session.refresh(context, force=True)
        assert [tuple(face.vertices) for face in session.display.data.polygons] == cached_faces
        assert all((a - b.co).length < .0001 for a, b in zip(cached, session.display.data.vertices))
    durations = []
    for index in range(32):
        started = perf_counter()
        change(.01 if index % 2 == 0 else -.01)
        assert session.refresh(context)
        if index >= 2:
            durations.append(1_000 * (perf_counter() - started))
    p95 = sorted(durations)[ceil(len(durations)*.95)-1]
    print(f'ASSEMBLY_PERFORMANCE cutters={6 if with_cutter else 0} p95_ms={p95:.3f} samples={len(durations)}')
    assert p95 <= 50, p95
    assembly_preview.stop_assembly(context)


kit = bpy.data.collections.new('Assembly timing window')
kit.objects.link(mesh_object('Window', [(-.5, 0, -.5), (.5, 0, -.5), (.5, 0, .5), (-.5, 0, .5)], [(0, 1, 2, 3)]))
part = Component()
part.profile([(-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5)], -.3, .2, 'Wood')
cutter = mesh_object('Assembly timing cutter', part.vertices, part.faces)
context.collection.objects.link(cutter)
measure(shell('Six profile windows', kit), False)
measure(shell('Six solid windows', kit, cutter), True)

# Timer dispatch depends on Blender's UI loop. Test the one-shot deadlines
# with a controlled clock independently of the background rebuild timings.
session = assembly_preview.AssemblyPreview(context, context.object, None)
session.window = object()
registered = {}
timers = SimpleNamespace(is_registered=lambda f: f in registered,
                         register=lambda f, first_interval: registered.update({f: first_interval}),
                         unregister=lambda f: registered.pop(f))
with patch.object(assembly_preview, 'bpy', SimpleNamespace(app=SimpleNamespace(timers=timers))):
    with patch.object(assembly_preview, 'perf_counter', side_effect=(1., 1.006, 1.015, 1.030)):
        for _ in range(4):
            session.request_refresh()
    assert registered == {session.scheduled_refresh: assembly_preview.DEBOUNCE}
    assert isclose(session.deadline, 1 + assembly_preview.MAX_WAIT)
    session.cancel_scheduled_refresh()
    assert not registered and session.deadline is None

extension.unregister()
print('BuilderPro assembly update performance checks passed')
