"""Check furniture fit, floor and wall geometry on tagged interior faces."""

import sys
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.geometry import INTERIOR_SLOT, inside_loop
from extension.interiors import FLOOR_ROLE
from extension.modules import MODULE_SLOT


extension.register()
context = bpy.context
context.scene.unit_settings.system = 'METRIC'
context.scene.unit_settings.scale_length = 0.5
lower = [(0, 0), (8, 0), (8, 3), (3, 3), (3, 6), (0, 6)]
upper = [(0, 0), (2.4, 0), (2.4, 2.4), (0, 2.4)]
geometry = bpy.data.meshes.new("Authored interior floors")
geometry.from_pydata([(*p, 0) for p in lower] + [(*p, 6) for p in upper], [],
                     [tuple(range(6)), (6, 7, 8, 9)])
material = bpy.data.materials.new("Existing floor timber")
geometry.materials.append(material)
floor_uv = geometry.uv_layers.new(name="Floor UV")
for value in floor_uv.uv:
    value.vector = (0.125, 0.25)
source = bpy.data.objects.new(geometry.name, geometry)
context.collection.objects.link(source)
source.location = (3, -4, 1)
source.rotation_euler.z = 0.31
extension.select(context, source)
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='SELECT')
assert bpy.ops.builderpro.tag_floor() == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
assert [item.value for item in geometry.attributes[FLOOR_ROLE].data] == [1, 1]

props = bpy.data.collections.new("Interior kit")
props_mesh = bpy.data.meshes.new("Cabinet")
props_mesh.from_pydata([(-0.4, -0.3, -0.2), (0.4, -0.3, -0.2),
                        (0.4, 0.3, 0.9), (-0.4, 0.3, 0.9)], [], [(0, 1, 2, 3)])
props.objects.link(bpy.data.objects.new(props_mesh.name, props_mesh))
nested = bpy.data.collections.new("Interior kit wrapper")
inst = bpy.data.objects.new("Cabinet instance", None)
inst.instance_type = 'COLLECTION'
inst.instance_collection = props
inst.location.x = 0.4
nested.objects.link(inst)
assert bpy.ops.builderpro.bind_module(slot=INTERIOR_SLOT, collection_name=nested.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(detail_spacing=0.7) == {'FINISHED'}
target = bpy.context.object


def anchors():
    mesh = target.data
    indices = [i for i, item in enumerate(mesh.attributes[MODULE_SLOT].data) if item.value == INTERIOR_SLOT]
    matrix = source.matrix_world.inverted() @ target.matrix_world
    return [tuple(matrix @ mesh.vertices[i].co) for i in indices]


points = anchors()
assert len(points) > 5
context.view_layer.update()
instances = [source.matrix_world.inverted() @ item.matrix_world
             for item in context.evaluated_depsgraph_get().object_instances
             if item.is_instance and item.parent and item.parent.original == target and item.instance_object.original.data == props_mesh]
assert len(instances) == len(points)
corners = [matrix @ vertex.co for matrix in instances for vertex in props_mesh.vertices]
assert all(inside_loop(position.x, position.y, upper if position.z > 5 else lower)
           for position in corners)
assert all(isclose(z, 6.2 if z > 5 else 0.2, abs_tol=1e-5) for _, _, z in points)
assert sum(z > 5 for _, _, z in points) == 1
mesh = target.data
assert len(mesh.polygons) == 2 and material in mesh.materials[:]
assert all(tuple(item.vector) == (0.125, 0.25) for item in mesh.uv_layers["Floor UV"].uv)

assert bpy.ops.builderpro.generate(partition_spacing=0.9) == {'FINISHED'}
mesh = target.data
walls = [f for f in mesh.polygons if mesh.materials[f.material_index].get("builderpro_role") == "Partition"]
assert walls and len(anchors()) < len(points)
inverse = source.matrix_world.inverted() @ target.matrix_world
assert all(inside_loop(*((inverse @ mesh.vertices[i].co).xy), lower)
           for f in walls for i in f.vertices if (inverse @ mesh.vertices[i].co).z < 5)

previous = target.data
geometry.vertices[6].co.z += 0.25
geometry.update()
try:
    bpy.ops.builderpro.generate()
except RuntimeError as error:
    assert "horizontal within 1 mm" in str(error)
else:
    raise AssertionError("A sloped floor was accepted")
assert target.data == previous
geometry.vertices[6].co.z -= 0.25
geometry.update()

with TemporaryDirectory() as folder:
    name = target.name
    path = str(Path(folder) / "commercial-interior.blend")
    expect = anchors()
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    target = bpy.data.objects[name]
    source = target["builderpro_source"]
    extension.select(context, target)
    assert bpy.ops.builderpro.generate() == {'FINISHED'} and anchors() == expect
extension.unregister()
print("BuilderPro shell interior checks passed")
