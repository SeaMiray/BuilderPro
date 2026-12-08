"""Verify residential eaves, drainage, roof trim, openings and balcony geometry."""

from collections import Counter
from math import isclose, pi
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy
from mathutils import Euler, Vector
from mathutils.geometry import normal

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
from extension import facade_kits, modules, roof_kits
from extension.drainage import BOX_BRACKET, BOX_HANGER, CHAIN_LINK
from extension.geometry import generate, offset_polygon, segments
from extension.shell import ROOF_ROLE
from extension.soffit import SOFFIT_VENT_SLOT


outline = [(0, 0), (10, 0), (10, 7), (0, 7)]
concave = [(0, 0), (10, 0), (10, 4), (6, 4), (6, 7), (0, 7)]
settings = dict(floors=2, height=2.85, bay_width=2.7, window_width=1.72, eave=.45, pitch=.51,
                foundation=.31, floor_slabs=True, rain_gutters=True)
soffit_roles = {'Soffit', 'Rake Soffit', 'Soffit Vent Recess'}


def faces(mesh, role):
    return [[Vector(mesh.vertices[i]) for i in face] for face, kind in zip(mesh.faces, mesh.roles) if kind == role]


def anchors(mesh, key):
    return [(index, point, rotation) for index, (point, rotation, slot) in enumerate(mesh.anchors) if key == slot]


def area(points):
    return abs(sum(a[0]*b[1]-a[1]*b[0] for a,b in segments(points)))/2


def report(group, mesh):
    print(f'{group}: {len(mesh.vertices)} vertices, {len(mesh.faces)} faces, {len(mesh.anchors)} instances')


for loop, style in ((outline,'GABLE'),(outline,'HIP'),(outline,'SHED'),(concave,'GABLE')):
    for mode in ('HORIZONTAL','HORIZONTAL_VENTED'):
        mesh = generate(loop, **settings, style=style, soffit_mode=mode)
        panels = [face for role in soffit_roles for face in faces(mesh,role)]
        assert panels and all(normal(face).z < -.69 for face in panels)
        assert all(max(p.z for p in face)-min(p.z for p in face)<1e-5 for face in faces(mesh,'Soffit'))
        expected = area(offset_polygon(loop,settings['eave'])) - area(loop)
        assert isclose(sum(area(face) for face in panels),expected,abs_tol=.001)
        assert faces(mesh,'Soffit Fascia')
        assert bool(anchors(mesh,SOFFIT_VENT_SLOT)) == mode.endswith('VENTED')
        report(f'{style}/{mode}/{len(loop)} sides',mesh)
for mode in ('HORIZONTAL','HORIZONTAL_VENTED'):
    annex = generate(outline, **settings, style='FLAT', lower_roof_depth=1.14, soffit_mode=mode)
    assert faces(annex,'Soffit') and faces(annex,'Soffit Fascia')
    assert all(normal(face).z<-.999 and max(p.z for p in face)-min(p.z for p in face)<1e-5
               for face in faces(annex,'Soffit'))
    assert bool(anchors(annex,SOFFIT_VENT_SLOT)) == mode.endswith('VENTED')
report('Lower roof/HORIZONTAL_VENTED',annex)


round_roof = generate(outline, **settings, style='GABLE')
box = generate(outline, **settings, style='GABLE', gutter_profile='BOX')
chain = generate(outline, **settings, style='GABLE', gutter_profile='CHAIN')
assert faces(round_roof,'Gutter') != faces(box,'Gutter')
assert faces(round_roof,'Gutter') == faces(chain,'Gutter')
assert faces(box,'Downspout') and faces(box,'Gutter Fitting') and faces(box,'Downspout') != faces(round_roof,'Downspout')
assert anchors(box,BOX_HANGER) and anchors(box,BOX_BRACKET) and not faces(chain,'Downspout')
for mesh in (round_roof,box,chain):
    assert {entry['status'] for entry in mesh.drain_report.values()} == {'AUTO'}
    for role in ('Gutter','Downspout'):
        assert all(normal(face).length > .99 for face in faces(mesh,role))
    edges = Counter(tuple(sorted(pair)) for face,role in zip(mesh.faces,mesh.roles)
                    if role=='Gutter' for pair in segments(face))
    assert set(edges.values()) == {2}
    report(f'Gutters/{len(anchors(mesh,CHAIN_LINK))} chain links',mesh)
links = {}
for i,p,r in anchors(chain,CHAIN_LINK):
    links.setdefault(p[:2],[]).append((p[2],r[2],chain.anchor_scales[i][2]))
assert len(links)==2
for line in links.values():
    for a,b in zip(line,line[1:]):
        assert .05<a[0]-b[0]<.074 and isclose(abs(a[1]-b[1]),pi/2,abs_tol=1e-6)
        assert isclose(a[0]-b[0],.073*a[2],abs_tol=1e-6)
    assert chain.vertices and abs(line[-1][0]+settings['foundation'])<.070


slate = generate(outline, **settings, style='HIP', roof_cover='SLATE', snow_guards=True)
assert len(faces(slate,'Slate Course'))>60 and anchors(slate,'roof.slate_ridge')
assert anchors(slate,'roof.snow_guard')
clay = generate(outline, **settings, style='GABLE', roof_cover='KAWARA_IBUSHI', era_details='SHOWA',
                rake_trim=True, ridge_vent=True, ceramic_details=True, snow_guards=True, rafter_spacing=.455,
                soffit_mode='HORIZONTAL')
for role in ('Rake Board','Verge Flashing'):
    assert faces(clay,role)
for key in ('roof.ridge_vent','roof.snow_guard','roof.oni_tile','roof.sleeve_tile','roof.purlin_nose'):
    assert anchors(clay,key),key
assert len(anchors(clay,'roof.oni_tile'))==2
level = generate(outline, **settings, style='GABLE', rafter_spacing=.455, rafter_cut='LEVEL')
assert all('/PLUMB/' in key for key in clay.fitted_parts.values() if key.startswith('facade.rafter/'))
assert all('/LEVEL/' in key for key in level.fitted_parts.values() if key.startswith('facade.rafter/'))
for mesh in (slate,clay,level):
    report('Roof trim',mesh)


for style in ('WALL_COPING','RAIL','GLASS'):
    for recessed in (False,True):
        balcony = generate(outline, **settings, style='GABLE', frontage='HOUSE', balcony_depth=1.15,
                           balcony_side=1, balcony_style=style, balcony_recess=recessed)
        front = (outline[0],outline[1])
        assert any(b-a>2.1 for a,b in balcony.drain_blockers[front])
        for role in ('Balcony Waterproofing','Balcony Coping','Balcony Rail','Balcony Drain'):
            assert faces(balcony,role)
        assert normal(faces(balcony,'Balcony Waterproofing')[0]).z>.98
        assert bool(faces(balcony,'Balcony Glass')) == (style=='GLASS')
        assert len(anchors(balcony,'equip.overflow'))==1 and len(anchors(balcony,'equip.clothes_arm'))==2
        projection = faces(balcony,'Balcony Waterproofing')[0]
        if recessed:
            assert min(p.y for p in projection)==0 and max(p.y for p in projection)>1.14
        else:
            assert min(p.y for p in projection)<-1.14 and max(p.y for p in projection)==0
        [(_,door,_)] = [item for item in anchors(balcony,facade_kits.ALUMINUM_SASH) if item[1][2]>3
                        and abs(item[1][0]-6.25)<.001 and item[1][1]<2]
        assert isclose(door[1],1.30 if recessed else .15,abs_tol=.001)
        report(f'House balcony/{style}/recessed={recessed}',balcony)


for style in ('SLIDING','CASEMENT','FIX','DOUBLE_HUNG','BAY'):
    house = generate(outline, **settings, style='GABLE', frontage='HOUSE', era_details='REIWA', service_door_side=3,
                     window_style=style, entry_style='SLIDING', deck_depth=.92,deck_side=4)
    for role in ('Entry Door','Service Door','Service Door Canopy','Window Sill Flashing','House Shutter'):
        assert faces(house,role), (style,role)
    assert {key.split('/')[2] for key in house.fitted_parts.values()} >= {style}
    key=next(key for key in house.fitted_parts.values() if key.split('/')[2]==style)
    [part]=facade_kits.fitted_collection(key,1).objects
    assert len(part.data.uv_layers['UVMap'].uv)==len(part.data.loops)>0
    assert all(face.area>0 for face in part.data.polygons)
    report(f'Openings/{style}',house)


extension.register()
roof_data=bpy.data.meshes.new('Authored shed frame')
roof_data.from_pydata([(-.40,-.50,3), (8.40,-.50,3), (8.40,4,4.8), (-.40,4,4.8),
                     (0,0,0),(8,0,0),(8,0,3.08),(0,0,3.08)],[],[(0,1,2,3),(4,5,6,7)])
roof_data.attributes.new(ROOF_ROLE,'INT','FACE').data[0].value=1
shell=bpy.data.objects.new('Authored shed frame',roof_data)
bpy.context.collection.objects.link(shell)
extension.select(bpy.context,shell)
for mode in ('HORIZONTAL','HORIZONTAL_VENTED'):
    assert bpy.ops.builderpro.generate(soffit_mode=mode,roof_cover='SLATE',rake_trim=True,snow_guards=True)=={'FINISHED'}
    building=bpy.context.object
    roles = [p for p in building.data.polygons
             if building.data.materials[p.material_index] is not None
             and building.data.materials[p.material_index].get('builderpro_role') in soffit_roles]
    assert roles and all(face.normal.z<-.999 for face in roles)
    assert len(building.data.uv_layers.active.uv)==len(building.data.loops)
    assert 'Slate Course' in {mat.get('builderpro_role') for mat in building.data.materials if mat is not None}
    print('Authored roof',mode,len(building.data.vertices),len(building.data.polygons))

bpy.context.scene.unit_settings.system='METRIC'
bpy.context.scene.unit_settings.scale_length=.5
assert bpy.ops.builderpro.make_footprint()=={'FINISHED'}
assert bpy.ops.builderpro.generate(style='GABLE',frontage='HOUSE',era_details='HEISEI',
                                   window_width=2.4,bay_width=3.95,roof_cover='SLATE',
                                   soffit_mode='HORIZONTAL_VENTED',rafter_spacing=.455,rafter_cut='LEVEL',
                                   rain_gutters=True,gutter_profile='BOX',rake_trim=True,
                                   balcony_depth=1.15, balcony_style='GLASS')=={'FINISHED'}
building=bpy.context.object
kit_tree=modules.placement_modifier(building).node_group
kits={node.inputs['Collection'].default_value for node in kit_tree.nodes if node.bl_idname=='GeometryNodeCollectionInfo'}
for collection in kits:
    [obj]=list(collection.objects)
    data=obj.data
    uv=data.uv_layers['UVMap']
    assert len(uv.uv)==len(data.loops)>0
    assert any(item.vector.length_squared>0 for item in uv.uv)
    if collection.get(extension.kit_library.KIT_TAG,'').startswith('facade-v1:27:metric:LEVEL'):
        assert len(data.vertices)>=20
    print('KIT',collection[extension.kit_library.KIT_TAG],len(data.vertices),len(data.polygons))
sizes={}
for collection in kits:
    tag=collection[extension.kit_library.KIT_TAG]
    if tag.startswith('facade-v1:24:metric:SLIDING'):
        segments_tag=tag.split(':')
        sizes[float(segments_tag[4])/float(segments_tag[5])]=collection.objects[0].data
ratio=max(sizes)
assert ratio>1.65,ratio
sash=sizes[ratio]
coords=[v.co for v in sash.vertices]
vertical=(max(p.x for p in coords[:8])-min(p.x for p in coords[:8]))*.5
horizontal=(max(p.z for p in coords[16:24])-min(p.z for p in coords[16:24]))*.5
assert isclose(vertical,.034,abs_tol=1e-5) and max(vertical,horizontal)/min(vertical,horizontal)<=1.20
print('Sash',ratio,vertical,horizontal)
assert bpy.ops.builderpro.bake()=={'FINISHED'}
assert len(bpy.context.object.data.polygons)>len(building.data.polygons)

with TemporaryDirectory() as directory:
    file=str(Path(directory)/'architectural-details.blend')
    name=building.name
    bpy.ops.wm.save_as_mainfile(filepath=file)
    bpy.ops.wm.open_mainfile(filepath=file,load_ui=False)
    building=bpy.data.objects[name]
    extension.select(bpy.context,building)
    assert bpy.ops.builderpro.generate()=={'FINISHED'}
    assert building['builderpro_settings']['gutter_profile']=='BOX'
    assert building['builderpro_settings']['roof_cover']=='SLATE'
    assert building['builderpro_settings']['rafter_cut']=='LEVEL'

assert bpy.ops.builderpro.make_assembly_shell(hide_original=False)=={'FINISHED'}
copy=bpy.context.object
assert any(key.startswith('facade.sash/') for key in copy.data[modules.NAMED_CHANNELS])
assert any(mat is not None and mat.get('builderpro_role')=='Soffit' for mat in copy.data.materials)


def sash_positions(obj):
    data = obj.data
    sash_ids = {slot for key, slot in data[modules.NAMED_CHANNELS].items() if key.startswith('facade.sash/')}
    return [obj.matrix_world @ vertex.co for vertex, item in zip(data.vertices, data.attributes[modules.FITTED_SLOT].data)
            if item.value in sash_ids]


positions = sash_positions(building)
assert positions
assert all((a-b).length * .5 <= .001 for a, b in zip(positions, sash_positions(copy), strict=True))
bpy.context.view_layer.update()
assert not list(modules.placement_modifier(copy.evaluated_get(bpy.context.evaluated_depsgraph_get())).node_warnings)

extension.unregister()
print('BuilderPro architectural detail checks passed')
