"""Check gutter module ports, fallback routing, and regeneration with assigned collections."""

from collections import Counter
from math import cos, isclose, sin
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

import bpy
from mathutils import Euler, Vector

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import extension
from extension.drainage import (EAVE_ELBOW_SLOT, ELBOW_REACH, ELBOW_TURN, OFFSET_PIPE_SLOT, PIPE_BRACKET_SLOT,
                                PIPE_RADIUS, STRAIGHT_PIPE_SLOT, downpipe, hollow_pipe)
from extension.geometry import BuildingMesh
from extension.modules import MODULE_SLOT, placement_modifier


axis = Vector((1, 0, 0))
outward = Vector((0, -1, 0))
wall = Vector((0, 0, 0))
mount = (STRAIGHT_PIPE_SLOT, OFFSET_PIPE_SLOT, EAVE_ELBOW_SLOT)
port_a = Vector((0, 0, ELBOW_REACH))
port_b = Vector((0, ELBOW_REACH * sin(ELBOW_TURN), -ELBOW_REACH * cos(ELBOW_TURN)))


def sockets(point, rotation, local_a, local_b):
    center = Vector(point)
    orientation = Euler(rotation).to_matrix()
    return center + orientation @ local_a, center + orientation @ local_b


def assemble(offset, elevation=5, step=None, modules=mount):
    mesh = BuildingMesh(slots=modules)
    fit = downpipe(mesh, Vector((0, -offset, elevation)), wall, axis, outward, 0.16,
                   eaves=True, foundation_step=step)
    return mesh, fit


for eave in (.43, .86, 1.42):
    mesh, fit = assemble(eave, step=(.34, .23))
    assert fit
    bends = [sockets(point, rotation, port_a, port_b) for point, rotation, slot in mesh.anchors if slot == EAVE_ELBOW_SLOT]
    assert len(bends) == 2
    straight = [(i, point, rotation) for i, (point, rotation, slot) in enumerate(mesh.anchors) if slot == OFFSET_PIPE_SLOT]
    (index, point, rotation), = straight
    length = mesh.anchor_scales[index][2]
    a, b = sockets(point, rotation, Vector((0, 0, -length / 2)), Vector((0, 0, length / 2)))
    assert (a - bends[0][1]).length < 1e-6
    assert (b - bends[1][1]).length < 1e-6
    assert isclose(bends[0][0].y, -eave, abs_tol=1e-6) and isclose(bends[1][0].y, -.062, abs_tol=1e-6)
    assert bends[0][0].z > a.z > b.z > bends[1][0].z
    assert isclose(length, (eave - .062) / sin(ELBOW_TURN) - 2 * ELBOW_REACH, abs_tol=1e-6)
    brackets = [p for p, _, slot in mesh.anchors if slot == PIPE_BRACKET_SLOT]
    assert brackets and all(p[2] < bends[1][0].z and isclose(p[1], -.062, abs_tol=1e-6) for p in brackets)

short, fit = assemble(.13)
assert not fit and not any(slot == EAVE_ELBOW_SLOT for _, _, slot in short.anchors)
assert any(slot == OFFSET_PIPE_SLOT for _, _, slot in short.anchors) and "Downspout" in short.roles
flush, fit = assemble(.062)
assert not fit and not any(slot in (OFFSET_PIPE_SLOT, EAVE_ELBOW_SLOT) for _, _, slot in flush.anchors)
low, fit = assemble(1.1, elevation=.71)
assert not fit and "Downspout" in low.roles

# With procedural straight pieces, the pipe rings meet without gaps at each fitting.
mesh, _ = assemble(.65, modules=(OFFSET_PIPE_SLOT,))
offset = next(i for i, (_, _, slot) in enumerate(mesh.anchors) if slot == OFFSET_PIPE_SLOT)
length = mesh.anchor_scales[offset][2]
point, rotation, _ = mesh.anchors[offset]
ends = sockets(point, rotation, Vector((0, 0, -length / 2)), Vector((0, 0, length / 2)))
for port in ends:
    rings = [Vector(v) for v in mesh.vertices if abs((Vector(v) - port).length - PIPE_RADIUS) < 1e-6]
    assert len(rings) == 12


def collection(name, path):
    part = BuildingMesh()
    hollow_pipe(part, path, axis, PIPE_RADIUS, "Pipe", cap_start=False, cap_end=False)
    geometry = bpy.data.meshes.new(name)
    geometry.from_pydata(part.vertices, [], part.faces)
    kit = bpy.data.collections.new(name)
    kit.objects.link(bpy.data.objects.new(name, geometry))
    return kit


extension.register()
assert bpy.ops.builderpro.make_footprint() == {'FINISHED'}
bindings = {
    STRAIGHT_PIPE_SLOT: collection("Vertical tube", [Vector((0, 0, -.5)), Vector((0, 0, .5))]),
    OFFSET_PIPE_SLOT: collection("Offset tube", [Vector((0, 0, -.5)), Vector((0, 0, .5))]),
    EAVE_ELBOW_SLOT: collection("Eaves bend", [port_a, Vector((0, 0, 0)), port_b]),
}
for slot, kit in bindings.items():
    assert bpy.ops.builderpro.bind_module(slot=slot, collection_name=kit.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(style='GABLE', rain_gutters=True, eave=.58) == {'FINISHED'}
target = bpy.context.object
counts = Counter(item.value for item in target.data.attributes[MODULE_SLOT].data if item.value)
assert counts[EAVE_ELBOW_SLOT] == 4 and counts[OFFSET_PIPE_SLOT] == 2
assert {entry["eaves_elbows"] for entry in target.data["builderpro_drain_report"].values()} == {"COLLECTION"}
tree = placement_modifier(target).node_group
assert set(bindings.values()) <= {node.inputs["Collection"].default_value for node in tree.nodes
                                 if node.type == 'COLLECTION_INFO'}

assert bpy.ops.builderpro.generate(eave=.025) == {'FINISHED'}
assert {entry["eaves_elbows"] for entry in target.data["builderpro_drain_report"].values()} == {"PROCEDURAL"}
assert not any(item.value == EAVE_ELBOW_SLOT for item in target.data.attributes[MODULE_SLOT].data)
assert any(material.get("builderpro_role") == "Downspout" for material in target.data.materials if material)

assert bpy.ops.builderpro.generate(eave=.58) == {'FINISHED'}
assert bpy.ops.builderpro.make_assembly_shell(hide_original=False) == {'FINISHED'}
authored = bpy.context.object
assert authored != target
assert {entry["eaves_elbows"] for entry in authored.data["builderpro_drain_report"].values()} == {"COLLECTION"}
assert sum(item.value == OFFSET_PIPE_SLOT for item in authored.data.attributes[MODULE_SLOT].data) == 2
with TemporaryDirectory() as directory:
    path = str(Path(directory) / "pipe-assembly.blend")
    name = authored.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    authored = bpy.data.objects[name]
    extension.select(bpy.context, authored)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert sum(item.value == EAVE_ELBOW_SLOT for item in authored.data.attributes[MODULE_SLOT].data) == 4

extension.unregister()
print("BuilderPro rainwater pipe module checks passed")
