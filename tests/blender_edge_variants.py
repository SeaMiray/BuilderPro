"""Verify the actual evaluated edge instances, seeding and disk round trip."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.edge_modules import EDGE_MODULE
from extension.modules import MODULE_SLOT, MODULE_VARIANT


extension.register()
context = bpy.context
data = bpy.data.meshes.new("Variant shell")
data.from_pydata([(0, 0, 0), (12, 0, 0), (12, 0, 2), (0, 0, 2)], [], [(0, 1, 2, 3)])
data.attributes.new(EDGE_MODULE, 'INT', 'EDGE').data.foreach_set(
    "value", [9 if edge.key == (0, 1) else 49 if edge.key == (2, 3) else 0 for edge in data.edges])
source = bpy.data.objects.new("Variant shell", data)
context.collection.objects.link(source)


def component(name, width):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(-width / 2, -0.07, 0), (width / 2, -0.07, 0),
                      (width / 2, -0.07, 0.1), (-width / 2, -0.07, 0.1)], [], [(0, 1, 2, 3)])
    mesh.materials.append(bpy.data.materials.new(name))
    return bpy.data.objects.new(name, mesh)


bundle = bpy.data.collections.new("Alternatives")
third = component("03 Direct", 0.4)
third.location.x = -8
bundle.objects.link(third)
child = bpy.data.collections.new("02 Group")
group_part = component("Group mesh", 0.5)
child.objects.link(group_part)
bundle.children.link(child)
first = component("01 Direct", 0.35)
first.location.x = 10
bundle.objects.link(first)
whole = bpy.data.collections.new("One assembly")
whole.objects.link(component("Assembly left", 0.3))
whole.objects.link(component("Assembly right", 0.3))

extension.select(context, source)
assert bpy.ops.builderpro.bind_module(slot=9, collection_name=bundle.name) == {'FINISHED'}
assert bpy.ops.builderpro.bind_module(slot=49, collection_name=whole.name) == {'FINISHED'}
assert bpy.ops.builderpro.edge_layout(slot='9', part_selection='ORDERED', spacing=0.6) == {'FINISHED'}
assert bpy.ops.builderpro.edge_layout(slot='49', spacing=3) == {'FINISHED'}
assert bpy.ops.builderpro.generate() == {'FINISHED'}
target = context.object


def placement():
    mesh = target.data
    points = [i for i, attr in enumerate(mesh.attributes[MODULE_SLOT].data) if attr.value == 9]
    positions = [round(mesh.vertices[i].co.x, 5) for i in points]
    picks = [mesh.attributes[MODULE_VARIANT].data[i].value for i in points]
    return positions, picks


def instance_parts():
    context.view_layer.update()
    graph = context.evaluated_depsgraph_get()
    found = []
    for item in graph.object_instances:
        if item.is_instance and item.parent and item.parent.original == target:
            child = item.instance_object.original
            coordinate = item.matrix_world.translation
            found.append((round(coordinate.x, 5), round(coordinate.z, 5), child.name))
    return sorted(found)


names = [first.name, group_part.name, third.name]
positions, ordered = placement()
assert len(positions) == 20
assert ordered == [index % 3 for index in range(20)]
actual = instance_parts()
assert [(x, part) for x, z, part in actual if z == 0] == list(zip(positions, [names[i] for i in ordered]))
assert [name for _, z, name in actual if z == 2] == ["Assembly left", "Assembly right"] * 4

assert bpy.ops.builderpro.edge_layout(slot='9', part_selection='RANDOM', spacing=0.6, seed=25) == {'FINISHED'}
random_positions, random_picks = placement()
assert random_positions == positions and random_picks != ordered and set(random_picks) == {0, 1, 2}
assert [(x, part) for x, z, part in instance_parts() if z == 0] == list(
    zip(positions, [names[i] for i in random_picks]))
assert bpy.ops.builderpro.generate() == {'FINISHED'} and placement() == (positions, random_picks)
assert bpy.ops.builderpro.edge_layout(slot='9', part_selection='RANDOM', spacing=0.6, seed=26) == {'FINISHED'}
assert placement()[0] == positions and placement()[1] != random_picks
assert bpy.ops.builderpro.edge_layout(slot='9', part_selection='RANDOM', spacing=0.6, seed=25) == {'FINISHED'}

with TemporaryDirectory() as folder:
    path = str(Path(folder) / "variants.blend")
    name = target.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    target = bpy.data.objects[name]
    extension.select(context, target)
    assert bpy.ops.builderpro.generate() == {'FINISHED'} and placement() == (positions, random_picks)
    assert bpy.ops.builderpro.bake() == {'FINISHED'}
    baked = bpy.context.object
    assert all(name in baked.data.materials for name in names)

extension.unregister()
print("BuilderPro edge variant checks passed")
