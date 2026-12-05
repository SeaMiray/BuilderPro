"""Verify opening geometry, UV and part deformation on a twisted shell."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy
from mathutils import Vector
from mathutils.geometry import normal

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.shell import FACE_ROLE, openings_for_face
from extension.warping import QuadSurface


extension.register()
shell_shape = bpy.data.meshes.new("Twisted facade")
shell_shape.from_pydata([(-3, 0, 0), (3, 0, 0), (3, 1.5, 3), (-3, 0, 3),
                         (-3, 2, 3), (-3, 2, 0)], [], [(0, 1, 2, 3), (0, 3, 4, 5)])
shell = bpy.data.objects.new("Twisted facade", shell_shape)
bpy.context.collection.objects.link(shell)
shell.location.x = 8
shell.rotation_euler.z = 0.2
shell_shape.attributes.new(FACE_ROLE, 'INT', 'FACE').data[0].value = 1
wall = bpy.data.materials.new("Shell wall")
shell_shape.materials.append(wall)

kit = bpy.data.collections.new("Warpable module")
pane = bpy.data.meshes.new("Marked sample component")
pane.from_pydata([(-.52, 0, -.58), (.52, 0, -.58), (.52, 0, .58), (-.52, 0, .58)], [],
                 [(0, 1, 2, 3)])
uv = pane.uv_layers.new(name="Source map")
for i, coord in enumerate(((0, 0), (1, 0), (1, 1), (0, 1))):
    uv.uv[i].vector = coord
glass = bpy.data.materials.new("Distinct module material")
pane.materials.append(glass)
pane.polygons[0].use_smooth = True
panel = bpy.data.objects.new("Marked sample component", pane)
kit.objects.link(panel)

extension.select(bpy.context, shell)
assert bpy.ops.builderpro.bind_module(slot=1, collection_name=kit.name) == {'FINISHED'}
assert bpy.ops.builderpro.generate(conform_wall_parts=True) == {'FINISHED'}
building = bpy.context.object
assert len(shell.data.polygons) == 2
assert extension.modules.placement_modifier(building) is None
mesh = building.data
windows = [p for p in mesh.polygons if mesh.materials[p.material_index] == glass]
assert len(windows) >= 64 and all(p.use_smooth for p in windows)
assert len({tuple(round(v, 3) for v in p.normal) for p in windows}) > 20
used = {index for p in windows for index in p.loop_indices}
assert {tuple(mesh.uv_layers.active.uv[i].vector) for i in used} >= {(0, 0), (1, 0), (1, 1), (0, 1)}
reveals = [p for p in mesh.polygons if mesh.materials[p.material_index]
           and mesh.materials[p.material_index].get("builderpro_role") == "Reveal"]
assert len(reveals) > 16
untouched = next(p for p in mesh.polygons if len(p.vertices) == 4 and mesh.materials[p.material_index] == wall)
wall_triangles = [p for p in mesh.polygons if len(p.vertices) == 3 and mesh.materials[p.material_index] == wall]
assert set(untouched.edge_keys).intersection(edge for p in wall_triangles for edge in p.edge_keys)
assert len({edge for p in reveals for edge in p.edge_keys}.intersection(
    edge for p in wall_triangles for edge in p.edge_keys)) >= 16
assert any(face.normal.dot(Vector((0, -1, 0))) > 0.85 for face in wall_triangles)

assert bpy.ops.builderpro.generate(conform_wall_parts=False) == {'FINISHED'}
assert extension.modules.placement_modifier(building) is not None
depsgraph = bpy.context.evaluated_depsgraph_get()
assert sum(instance.is_instance and instance.object.original == panel
           for instance in depsgraph.object_instances) == 2
assert bpy.ops.builderpro.bake() == {'FINISHED'}
assert glass in tuple(bpy.context.object.data.materials)

cutter_mesh = bpy.data.meshes.new("Tapered curved-wall opening")
cutter_mesh.from_pydata([(-.60, -.4, -.64), (.60, -.4, -.64), (.60, -.4, .64), (-.60, -.4, .64),
                         (-.29, .2, -.30), (.29, .2, -.30), (.29, .2, .30), (-.29, .2, .30)],
                        [], [(0, 1, 2, 3), (7, 6, 5, 4), (1, 0, 4, 5), (2, 1, 5, 6),
                             (3, 2, 6, 7), (0, 3, 7, 4)])
cutter = bpy.data.objects.new("Tapered curved-wall opening", cutter_mesh)
extension.select(bpy.context, shell)
assert bpy.ops.builderpro.bind_module(slot=1, collection_name=kit.name, cutter_name=cutter.name) == {'FINISHED'}
extension.select(bpy.context, building)
assert bpy.ops.builderpro.generate(conform_wall_parts=True, window_setback=0.12,
                                  cut_wall_thickness=0.31) == {'FINISHED'}
mesh = building.data
reveal_vertices = {index for p in mesh.polygons if mesh.materials[p.material_index]
                   and mesh.materials[p.material_index].get("builderpro_role") == "Reveal" for index in p.vertices}
part_faces = [p for p in mesh.polygons if mesh.materials[p.material_index] == glass]
assert len(reveal_vertices) > 32 and part_faces
untouched = next(p for p in mesh.polygons if len(p.vertices) == 4 and mesh.materials[p.material_index] == wall)
wall_faces = [p for p in mesh.polygons if p != untouched and mesh.materials[p.material_index] == wall]
assert set(untouched.edge_keys).intersection(edge for p in wall_faces for edge in p.edge_keys)
corners = [shell.matrix_world.to_3x3() @ shell_shape.vertices[i].co for i in range(4)]
outward = normal(corners)
tangent = Vector((0, 0, 1)).cross(outward).normalized()
vertical = outward.cross(tangent)
plane = [tuple(Vector((tangent.dot(v - corners[0]), vertical.dot(v - corners[0])))) for v in corners]
surface = QuadSurface(plane, corners, "Test wall")
profile = [(-.60, -.64), (.60, -.64), (.60, .64), (-.60, .64)]
openings = list(openings_for_face(plane, profile, 2.7, 2.9))
assert len(openings) == 2
for depth, ratio in ((0.0, .28 / .6), (.31, .59 / .6)):
    half_width, half_height = .60 - ratio * .31, .64 - ratio * .34
    for (x, z), _ in openings:
        for sign in (-1, 1):
            expected = surface.project(x + sign * half_width, z + half_height, depth)
            assert min((mesh.vertices[i].co - expected).length for i in reveal_vertices) < 2e-5
assert not any(obj.name.startswith("BuilderPro Temporary") for obj in bpy.data.objects)

assert bpy.ops.builderpro.wall_layout(slot=1, mounting='SURFACE', pattern='SINGLE') == {'FINISHED'}
assert len(building.data.polygons) == len(shell.data.polygons)
assert extension.modules.placement_modifier(building) is not None
point_slot = building.data.attributes[extension.modules.MODULE_SLOT].data
assert sum(item.value == 1 for item in point_slot) == 1
assert bpy.ops.builderpro.wall_layout(slot=1, inherit=True) == {'FINISHED'}
assert extension.modules.placement_modifier(building) is None
assert len(building.data.polygons) > 100

with TemporaryDirectory() as directory:
    path = str(Path(directory) / "warped-shell.blend")
    building_name = building.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    building = bpy.data.objects[building_name]
    extension.select(bpy.context, building)
    assert bpy.ops.builderpro.generate(conform_wall_parts=True) == {'FINISHED'}
    assert extension.modules.placement_modifier(building) is None
    assert len(building.data.polygons) > 100
    assert abs(building["builderpro_settings"]["cut_wall_thickness"] - 0.31) < 1e-6
    assert building["builderpro_source"]["builderpro_cutter_1"].name == "Tapered curved-wall opening"

extension.unregister()
print("BuilderPro warped wall checks passed")
