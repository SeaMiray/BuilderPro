"""Check independent shell wall slots and their effect on drainage placement."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import bmesh
import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension.shell import ACCESSORY_ROLE, DRESSING_ROLE, DRESSING_SLOTS, FACE_ROLE, ROOF_ROLE


extension.register()
mesh = bpy.data.meshes.new('Facade and roof')
mesh.from_pydata([(0, 0, 0), (8, 0, 0), (8, 0, 3), (0, 0, 3),
                  (-0.4, -0.4, 3), (8.4, -0.4, 3), (8.4, 4, 4.7), (-0.4, 4, 4.7)],
                 [], [(0, 1, 2, 3), (4, 5, 6, 7)])
shell = bpy.data.objects.new('Facade and roof', mesh)
bpy.context.collection.objects.link(shell)
mesh.attributes.new(ROOF_ROLE, 'INT', 'FACE').data[1].value = 1
extension.select(bpy.context, shell)
bpy.ops.object.mode_set(mode='EDIT')
bm = bmesh.from_edit_mesh(mesh)
bm.faces.ensure_lookup_table()
for face in bm.faces:
    face.select_set(face.index == 0)
assert bpy.ops.builderpro.tag_wall(domain='FACE', slot=1) == {'FINISHED'}
assert bpy.ops.builderpro.tag_wall(domain='ACCESSORY', slot=2) == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
assert [tag.value for tag in mesh.attributes[FACE_ROLE].data] == [1, 0]
assert [tag.value for tag in mesh.attributes[ACCESSORY_ROLE].data] == [2, 0]

for name, slot, width, height in (('Window', 1, 1.4, 1.3), ('Accessory', 2, 0.3, 0.25)):
    kit = bpy.data.collections.new(name)
    data = bpy.data.meshes.new(name)
    x, z = width / 2, height / 2
    data.from_pydata([(-x,-0.04,-z),(x,-0.04,-z),(x,-0.04,z),(-x,-0.04,z)], [], [(0, 1, 2, 3)])
    kit.objects.link(bpy.data.objects.new(name, data))
    assert bpy.ops.builderpro.bind_module(slot=slot, collection_name=kit.name) == {'FINISHED'}
assert bpy.ops.builderpro.wall_layout(slot=1, pattern='SINGLE') == {'FINISHED'}
assert bpy.ops.builderpro.wall_layout(slot=2, pattern='SINGLE', horizontal='LEFT') == {'FINISHED'}
assert bpy.ops.builderpro.generate(rain_gutters=True, fit_windows=True) == {'FINISHED'}
building = bpy.context.object


def anchors(obj, slot):
    data = obj.data
    return [tuple(data.vertices[i].co) for i, item in enumerate(data.attributes[extension.modules.MODULE_SLOT].data)
            if item.value == slot]


window = anchors(building, 1)
accessory = anchors(building, 2)
assert len(window) == len(accessory) == 1
assert abs(window[0][0] - 4) < 1e-5 and abs(window[0][1] - 0.15) < 1e-5
assert abs(accessory[0][0] - 0.23) < 1e-5 and abs(accessory[0][1]) < 1e-5
assert any(material and material.get('builderpro_role') == 'Reveal' for material in building.data.materials)
with_accessory = next(iter(building.data['builderpro_drain_report'].values()))['fraction']
assert bpy.ops.builderpro.wall_layout(slot=2, pattern='SINGLE', horizontal='CENTER') == {'FINISHED'}
assert not anchors(building, 2) and anchors(building, 1) == window
assert building.data['builderpro_accessory_conflicts'] == 1
without_accessory = next(iter(building.data['builderpro_drain_report'].values()))['fraction']
assert with_accessory > 0.9 and without_accessory < 0.1
assert bpy.ops.builderpro.wall_layout(slot=2, pattern='SINGLE', horizontal='LEFT') == {'FINISHED'}
assert 'builderpro_accessory_conflicts' not in building.data

with TemporaryDirectory() as directory:
    path = str(Path(directory) / 'wall-accessory.blend')
    name = building.name
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    building = bpy.data.objects[name]
    extension.select(bpy.context, building)
    assert bpy.ops.builderpro.generate() == {'FINISHED'}
    assert anchors(building, 1) == window and anchors(building, 2) == accessory

shell = building["builderpro_source"]
mesh = shell.data
extension.select(bpy.context, shell)
bpy.ops.object.mode_set(mode='EDIT')
bm = bmesh.from_edit_mesh(mesh)
for face in bm.faces:
    face.select_set(face.index == 0)
assert bpy.ops.builderpro.tag_facade_dressing(layer='PRIMARY') == {'FINISHED'}
assert bpy.ops.builderpro.tag_facade_dressing(layer='SECONDARY') == {'FINISHED'}
bpy.ops.object.mode_set(mode='OBJECT')
assert [value.value for value in mesh.attributes[DRESSING_ROLE].data] == [3, 0]
for slot in DRESSING_SLOTS:
    assert bpy.ops.builderpro.bind_module(slot=slot, collection_name="Accessory") == {'FINISHED'}
    assert bpy.ops.builderpro.wall_layout(slot=slot, pattern='SINGLE', horizontal='RIGHT') == {'FINISHED'}
extension.select(bpy.context, building)
assert bpy.ops.builderpro.generate() == {'FINISHED'}
assert len(anchors(building, DRESSING_SLOTS[0])) == 1 and not anchors(building, DRESSING_SLOTS[1])
assert building.data["builderpro_accessory_conflicts"] == 1
assert bpy.ops.builderpro.wall_layout(slot=DRESSING_SLOTS[1], pattern='SINGLE', horizontal='RIGHT', offset_z=-0.4) == {'FINISHED'}
assert all(len(anchors(building, slot)) == 1 for slot in DRESSING_SLOTS)
assert "builderpro_accessory_conflicts" not in building.data
assert anchors(building, 1) == window and anchors(building, 2) == accessory

extension.unregister()
print('BuilderPro wall accessory checks passed')
