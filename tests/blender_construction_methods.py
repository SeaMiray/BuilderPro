"""Exercise all construction profiles in Blender and measure mixed district builds."""

from collections import Counter
from ctypes import POINTER, Structure, byref, c_size_t, c_ulong, c_void_p, sizeof
from hashlib import blake2b
from math import isclose
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

import bpy

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import extension
from extension import facade_kits, modules
from extension.construction_methods import METHOD_KEYS, PROFILES, defaults_for
from extension.construction_facades import EQUIPMENT, PARTS
from extension.equipment_kits import KITS
from extension.kit_library import KIT_TAG
from extension.preview import DistrictPreview
from extension.shell import ROOF_ROLE


def channel_points(obj):
    data=obj.data
    reverse={v:k for k,v in data.get(modules.NAMED_CHANNELS,{}).items()}
    slots=data.attributes.get(modules.FITTED_SLOT) or data.attributes.get(modules.MODULE_SLOT)
    return [(reverse.get(item.value,item.value),tuple(data.vertices[i].co))
            for i,item in enumerate(slots.data) if item.value] if slots else []


def roles(obj):
    return {mat.get('builderpro_role') for mat in obj.data.materials if mat}


def equipment(obj):
    legacy = {
        facade_kits.OUTDOOR_SOCKET:'equip.outdoor_socket',facade_kits.OUTDOOR_UNIT:'outdoor_ac',
        facade_kits.WALL_AC:'wall_ac',facade_kits.EXHAUST_VENT_SLOT:'wall_hood',
        facade_kits.GABLE_VENT_SLOT:'gable_louver',facade_kits.FOUNDATION_VENT_SLOT:'foundation_grille',
        facade_kits.SERVICE_METER:'service_meter',
    }
    names=[legacy.get(key,key) for key,_ in channel_points(obj)]
    return frozenset(key for key in names if isinstance(key,str)
                     and (key.startswith('equip.') or key in EQUIPMENT or key in legacy.values()))


def signature(obj):
    digest=blake2b(digest_size=12)
    for vertex in obj.data.vertices:
        digest.update(repr(tuple(round(x,5) for x in vertex.co)).encode())
    for face in obj.data.polygons:
        digest.update(repr(tuple(face.vertices)).encode())
    return (digest.hexdigest(),dict(obj['builderpro_settings']),
            Counter(key for key,_ in channel_points(obj)))


def kits(obj):
    return {node.inputs['Collection'].default_value
            for node in modules.placement_modifier(obj).node_group.nodes
            if node.bl_idname=='GeometryNodeCollectionInfo'}


def working_set():
    if sys.platform != 'win32':
        from resource import RUSAGE_SELF, getrusage
        peak=getrusage(RUSAGE_SELF).ru_maxrss/(1024 if sys.platform=='linux' else 2**20)
        return peak,peak
    from ctypes import windll
    class Counters(Structure):
        _fields_=[('cb',c_ulong),('faults',c_ulong),
                  *[(name,c_size_t) for name in ('peak','current','peak_paged','paged','peak_nonpaged',
                                                'nonpaged','pagefile','peak_pagefile')]]
    counters=Counters()
    process=windll.kernel32.GetCurrentProcess
    process.restype=c_void_p
    memory=windll.psapi.GetProcessMemoryInfo
    memory.argtypes=[c_void_p,POINTER(Counters),c_ulong]
    assert memory(process(),byref(counters),sizeof(counters))
    return counters.current/2**20,counters.peak/2**20


extension.register()
ctx=bpy.context
buildings={}
roof_signatures=set()
wall_finishes=set()
equipment_signatures=set()
geometries=set()
required={
    'TRADITIONAL_WOOD':{'method.timber','method.batten','method.waist_board','roof.oni_tile','roof.sleeve_tile'},
    'WOOD_FRAME':{'method.siding_seam','method.siding_corner','drain.box_hanger'},
    'TWO_BY_FOUR':{'method.lap','method.lap_corner','method.window_casing'},
    'LIGHT_STEEL_PREFAB':{'method.unit_gasket','method.smart_meter','equip.ev_outlet','equip.design_antenna'},
    'HEAVY_STEEL_ALC':{'method.alc_joint'},
    'RC':{'method.tie_hole','method.formwork_joint','method.stainless_vent'},
}
for index,method in enumerate(METHOD_KEYS):
    ctx.scene.cursor.location=(index*12,0,0)
    assert bpy.ops.builderpro.make_footprint()=={'FINISHED'}
    assert bpy.ops.builderpro.generate(construction_method=method,era='HEISEI',seed=7)=={'FINISHED'}
    building=buildings[method]=ctx.object
    settings=building['builderpro_settings']
    shape=(settings['style'],settings['roof_cover'],round(settings['pitch'],4),settings['eave'],settings['parapet'],
           settings['soffit_mode'],settings['gutter_profile'])
    assert settings['style'] in PROFILES[method].roofs and settings['era']=='HEISEI'
    roof_signatures.add(shape)
    wall_finishes.add(settings['street_finish'])
    inventory=equipment(building)
    assert inventory
    equipment_signatures.add(inventory)
    key_points=channel_points(building)
    keys={key for key,_ in key_points}
    assert required[method]<=keys, (method,required[method]-keys)
    for collection in kits(building):
        if any(collection.get(KIT_TAG,'').startswith(key+':') for key in PARTS):
            part=collection.objects[0].data
            assert len(part.uv_layers['UVMap'].uv)==len(part.loops)>0
    geometries.add(signature(building)[0])
    print(f'METHOD {method} faces={len(building.data.polygons)} instances={len(key_points)} '
          f'equipment={",".join(sorted(inventory))}')

assert len(roof_signatures)==len(wall_finishes)==len(equipment_signatures)==len(geometries)==6
traditional=buildings['TRADITIONAL_WOOD']
assert .65<=traditional['builderpro_settings']['eave']<=.85
assert facade_kits.WOOD_GRILLE in {key for key,_ in channel_points(traditional)}
assert {'Dormer Roof','Dormer Wall','Dormer Casing','Support'}<=roles(buildings['TWO_BY_FOUR'])
assert {'Facade Band','Soffit','Soffit Vent Recess'}<=roles(buildings['WOOD_FRAME'])
assert {'Balcony Glass','Balcony Waterproofing'}<=roles(buildings['LIGHT_STEEL_PREFAB'])
assert {'Garage Slab','Garage Guide','Garage Shutter','Rooftop Penthouse','Parapet Coping'}<=roles(buildings['HEAVY_STEEL_ALC'])
assert {'Concrete Canopy','Rooftop Vent Chase','Parapet Coping','Reveal'}<=roles(buildings['RC'])
alc=buildings['HEAVY_STEEL_ALC']
alc_stations=sorted({round(p[0],3) for key,p in channel_points(alc) if key=='method.alc_joint'
                     and abs(p[1]+3)<.002 and p[2]>alc['builderpro_settings']['height']+.04})
assert any(isclose(b-a,.6,abs_tol=1e-4) for a,b in zip(alc_stations,alc_stations[1:])),alc_stations
concrete=buildings['RC']
assert concrete['builderpro_settings']['window_setback']>=.20
assert any(face.material_index<len(concrete.data.materials)
           and concrete.data.materials[face.material_index].get('builderpro_role')=='Reveal'
           and any(isclose(concrete.data.vertices[i].co.y,-3,abs_tol=.002) for i in face.vertices)
           and any(isclose(concrete.data.vertices[i].co.y,-2.78,abs_tol=.003) for i in face.vertices)
           for face in concrete.data.polygons)
assert len([key for key,_ in channel_points(concrete) if key=='method.tie_hole'])>40
assert defaults_for('WOOD_FRAME','SHOWA')['roof_cover']!=defaults_for('WOOD_FRAME','REIWA')['roof_cover']
assert defaults_for('LIGHT_STEEL_PREFAB','SHOWA')['bay_width']==2.73

for method in ('TWO_BY_FOUR','LIGHT_STEEL_PREFAB','HEAVY_STEEL_ALC','RC'):
    original=buildings[method]
    extension.select(ctx,original)
    assert bpy.ops.builderpro.make_assembly_shell(hide_original=False)=={'FINISHED'}
    copy=ctx.object
    assert copy['builderpro_settings']['construction_method']==method
    assert equipment(original)<=equipment(copy)
    assert (required[method] & set(PARTS))<={key for key,_ in channel_points(copy)}
    if method=='LIGHT_STEEL_PREFAB':
        assert 'Balcony Waterproofing' in roles(copy)
    if method=='HEAVY_STEEL_ALC':
        assert {'Garage Shutter','Rooftop Penthouse'}<=roles(copy)

names={method:obj.name for method,obj in buildings.items()}
saved={method:signature(obj) for method,obj in buildings.items()}
with TemporaryDirectory() as directory:
    file=str(Path(directory)/'construction-profiles.blend')
    bpy.ops.wm.save_as_mainfile(filepath=file)
    bpy.ops.wm.open_mainfile(filepath=file,load_ui=False)
    for method,name in names.items():
        obj=bpy.data.objects[name]
        extension.select(ctx,obj)
        assert bpy.ops.builderpro.generate()=={'FINISHED'}
        rebuilt=signature(obj)
        assert rebuilt==saved[method],(method,rebuilt[0],saved[method][0],
                                         {k:(v,saved[method][1][k]) for k,v in rebuilt[1].items()
                                          if v!=saved[method][1][k]})

# Exercise an independently authored shell with a flat roof and plain exterior walls.
raw=bpy.data.meshes.new('Hand modelled exterior')
raw.from_pydata([(x,y,z) for z in (0,5.6) for x,y in ((0,0),(8,0),(8,6),(0,6))],[],
                [(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7),(4,5,6,7)])
raw.attributes.new(ROOF_ROLE,'INT','FACE').data[4].value=1
shell=bpy.data.objects.new('Hand modelled exterior',raw)
ctx.collection.objects.link(shell)
extension.select(ctx,shell)
assert bpy.ops.builderpro.generate(construction_method='RC',era='REIWA')=={'FINISHED'}
assert {'Rooftop Vent Chase','Parapet Coping'}<=roles(ctx.object)
assert {'method.tie_hole','method.formwork_joint','method.stainless_vent'}<={k for k,_ in channel_points(ctx.object)}

bpy.ops.wm.read_factory_settings(use_empty=True)
ctx=bpy.context
ctx.scene.cursor.location=(0,0,0)


def measure(count):
    before,before_peak=working_set()
    start=perf_counter()
    preview=DistrictPreview(ctx,42,'MIXED',(6,2,2),street=(count//2,9,7,4,11,True,True),
                             method_weights=(1,1,1,1,1,1))
    ctx.view_layer.update()
    elapsed=perf_counter()-start
    current,peak=working_set()
    mix=Counter(d.settings['construction_method'] for d in preview.drafts.values())
    assert len(preview.drafts)==count and set(mix)==set(METHOD_KEYS),mix
    faces=sum(len(obj.data.polygons) for obj in preview.objects.values())
    instances=sum(len(channel_points(obj)) for obj in preview.objects.values())
    collections=set().union(*(kits(obj) for obj in preview.objects.values()))
    concrete_ties=[obj for kit in collections for obj in kit.objects
                   if obj.get(KIT_TAG,kit.get(KIT_TAG,'')).startswith('method.tie_hole:')]
    assert len(concrete_ties)==1
    assert len(collections)<=60
    assert len({draft.data[2] for draft in preview.drafts.values()})<=8
    shared=sum(sum(key in PARTS for key,_ in channel_points(obj)) for obj in preview.objects.values())
    assert 0<faces<300000 and shared>300 and instances>shared
    print(f'BENCH {count} seconds={elapsed:.3f} faces={faces} instances={instances} '
          f'profile_detail_instances={shared} collections={len(collections)} '
          f'working_set_start_mib={before:.1f} working_set_end_mib={current:.1f} '
          f'peak_working_set_mib={peak:.1f} prior_peak_mib={before_peak:.1f} mix={dict(mix)}')
    return preview


preview=measure(20)
snapshot=[(d.lot.key,d.settings,Counter(key for key,_ in channel_points(preview.objects[i])))
          for i,d in preview.drafts.items()]
preview.close()
preview=measure(20)
assert snapshot==[(d.lot.key,d.settings,Counter(key for key,_ in channel_points(preview.objects[i])))
                  for i,d in preview.drafts.items()]
preview.edit_lot(ctx,0,{'construction_method':'RC','period':'REIWA'})
assert preview.drafts[0].settings['construction_method']=='RC' and preview.drafts[0].settings['era']=='REIWA'
preview.select(0)
preview.refresh(ctx,roofs_only=True)
assert preview.drafts[0].settings['construction_method']=='RC'
assert preview.apply(ctx)==20
preview=measure(100)
assert preview.apply(ctx)==100

extension.unregister()
print('BuilderPro construction method checks passed')
