"""Construction-specific profiles instanced on the actual wall planes."""

from functools import cache
from math import ceil

from mathutils import Matrix, Vector

from .construction_methods import PROFILES
from .equipment_kits import Equipment, exhaust_cap
from .facade_kits import component_collection


def extrusion(part, section, role):
    # The unit-length X extrusion is scaled independently of its cross-section.
    if sum(a*d-c*b for (a,b),(c,d) in zip(section,section[1:]+section[:1]))<0:
        section = section[::-1]
    size = len(section)
    offset = len(part.vertices)
    part.vertices.extend((x,y,z) for x in (-.5,.5) for y,z in section)
    part.faces.extend(((tuple(offset+i for i in reversed(range(size)))),
                       (tuple(offset+size+i for i in range(size)))))
    for i in range(size):
        j = (i+1)%size
        part.faces.append(tuple(offset+k for k in (i,j,j+size,i+size)))
    part.roles.extend([role]*(size+2))


def sealed_joint(part, width, color):
    w = width/2
    extrusion(part,[(-.010,-w),(-.010,-w*.54),(-.002,-w*.24),
                    (.001,-w*.24),(.001,-w)],color)
    extrusion(part,[(-.002,w*.24),(-.010,w*.54),(-.010,w),(.001,w),(.001,w*.24)],color)
    part.box(-.5,.5,-.003,-.0008,-w*.24,w*.24,'Rubber')


def siding_seam(part):
    sealed_joint(part,.026,'Enamel')


def unit_gasket(part):
    sealed_joint(part,.036,'Enamel')
    part.box(-.50,.50,-.005,-.001,-.004,.004,'Dark Steel')


def alc_rebate(part):
    sealed_joint(part,.036,'Zinc')


def formwork_joint(part):
    sealed_joint(part,.017,'Zinc')


def half_lap(part):
    extrusion(part,[(-.016,-.086),(-.003,-.076),(.001,-.052),(.001,.084),(-.005,.084),(-.014,-.059)],
              'Enamel')


def traditional_board(part):
    extrusion(part,[(-.034,-.071),(.001,-.065),(.001,.065),(-.019,.065),(-.031,-.062)],'Wood Rail')


def timber_frame(part):
    extrusion(part,[(-.063,-.055),(-.069,-.048),(-.069,.048),(-.063,.055),(.001,.055),(.001,-.055)],
              'Wood')


def batten(part):
    part.box(-.50,.50,-.048,-.017,-.014,.014,'Wood')


def corner_board(part, timber=False):
    extrusion(part,[(-.026,-.040),(-.036,-.035),(-.034,.035),(-.020,.040),(.001,.040),(.001,-.04)],
              'Wood Rail' if timber else 'Enamel')


def clapboard_corner(part):
    corner_board(part)
    part.box(-.50,.50,-.024,-.002,-.054,.054,'Enamel')


def casing(part):
    extrusion(part,[(-.025,-.046),(-.034,-.039),(-.034,-.026),(-.045,-.022),
                    (-.045,.022),(-.031,.033),(-.024,.046),(.002,.046),(.002,-.046)],'Enamel')


def tie_hole(part):
    part.round_section((0,.001,0),(0,-.015,0),
                       ((0,.021),(1,.021),(1,.015),(.28,.009),(0,.009)),
                       'Zinc', hollow=True, sides=16)
    part.disk(0,0,.009,-.004,-.001,'Dark Steel',16)


def smart_meter(part):
    part.case(0,.182,-.020,.002,-.135,.147,'Rubber')
    part.case(0,.172,-.088,-.018,-.127,.145,'Enamel')
    part.case(0,.134,-.098,-.087,.018,.110,'Dark Steel')
    part.box(-.047,.045,-.103,-.096,.044,.079,'Meter Face')
    for x in (-.047,.047):
        part.rod((x,-.032,-.128),(x,-.032,-.288),.010,'Zinc')


def stainless_vent(part):
    exhaust_cap(part)
    for x in (-.087,.087):
        part.disk(x,0,.003,-.021,-.011,'Dark Steel',8)


PARTS = {
    'method.siding_seam': ('Fiber cement sealant joint', siding_seam),
    'method.unit_gasket': ('Prefab panel gasket', unit_gasket),
    'method.alc_joint': ('Beveled ALC panel joint', alc_rebate),
    'method.formwork_joint': ('Concrete formwork joint', formwork_joint),
    'method.tie_hole': ('Recessed concrete form tie', tie_hole),
    'method.lap': ('Overlapping clapboard', half_lap),
    'method.waist_board': ('Overlapping timber wainscot', traditional_board),
    'method.timber': ('Exposed timber upright or beam', timber_frame),
    'method.batten': ('Timber wainscot batten', batten),
    'method.siding_corner': ('Fiber cement corner piece', corner_board),
    'method.lap_corner': ('Painted corner board', clapboard_corner),
    'method.window_casing': ('Molded window casing', casing),
    'method.smart_meter': ('Electronic smart meter', smart_meter),
    'method.stainless_vent': ('Stainless round exhaust cap', stainless_vent),
}
EQUIPMENT = ('method.smart_meter','method.stainless_vent')


@cache
def model(key):
    part = Equipment()
    PARTS[key][1](part)
    return part


@cache
def bounds(key):
    return tuple((min(values),max(values)) for values in zip(*model(key).vertices))


def collection_for(key, scale, bank=None):
    return component_collection(key, PARTS[key][0], model(key), scale, bank)


def fit_wall(mesh, method, era, project, polygon, openings, floor_height, phase=0, corners=(True,True)):
    """Trim repeating profiles to the wall polygon and to the extents of openings."""
    from .geometry import strip_spans

    detail = PROFILES[method].facade
    left,right = min(x for x,_ in polygon),max(x for x,_ in polygon)
    bottom,top = min(z for _,z in polygon),max(z for _,z in polygon)
    if right-left<.14 or top-bottom<.12:
        return
    holes = [(min(x for x,_ in loop),max(x for x,_ in loop),
              min(z for _,z in loop),max(z for _,z in loop)) for loop in openings]
    p = Vector(project(0,0))
    x = (Vector(project(1,0))-p).normalized()
    z = (Vector(project(0,1))-p).normalized()
    y = z.cross(x).normalized()
    horizontal = tuple(Matrix((x,y,z)).transposed().to_euler())
    vertical = tuple(Matrix((z,y,-x)).transposed().to_euler())
    swapped = [(z,x) for x,z in polygon]

    def place(key, station, lo, hi, upright, inset):
        if hi-lo<.055:
            return
        center = (lo+hi)/2
        point = project(station,center,inset) if upright else project(center,station,inset)
        i = len(mesh.anchors)
        if i>=mesh.anchor_limit:
            raise ValueError('Split the facade before adding construction details')
        mesh.anchor_scales[i] = (hi-lo,1,1)
        mesh.anchors.append((point,vertical if upright else horizontal,key))

    def run(key, station, upright=False, limits=None, inset=0, own=None):
        half = min(.095,max(abs(a) for a in bounds(key)[2]))
        spans = strip_spans(swapped if upright else polygon,station,half+.0001)
        for hi_lo in holes:
            if hi_lo==own:
                continue
            a,b,c,d = hi_lo if not upright else (hi_lo[2],hi_lo[3],hi_lo[0],hi_lo[1])
            if c-half-.022 < station < d+half+.022:
                spans = [(a0,b0) for lo,hi in spans
                         for a0,b0 in ((lo,min(hi,a-.014)),(max(lo,b+.014),hi)) if b0-a0>.055]
        for lo,hi in spans:
            if limits:
                lo,hi = max(lo,limits[0]),min(hi,limits[1])
            place(key,station,lo+.004,hi-.004,upright,inset)

    def grid(lo,hi,pitch,offset=0):
        for i in range(ceil((lo-offset)/pitch),ceil((hi-offset)/pitch)):
            value = i*pitch+offset
            if lo<=value<hi:
                yield value

    if detail=='SHIN_KABE':
        for station in grid(left+.07,right-.07,.91):
            run('method.timber',station,True)
        for station in (bottom+.95, top-.069):
            if bottom+.068<station<top-.065:
                run('method.timber',station)
        if phase<.15:
            waist = min(top-.11,bottom+.87)
            for level in grid(bottom+.076,waist,.145,bottom+.076):
                run('method.waist_board',level)
            for station in grid(left+.088,right-.088,.30,left+.135):
                run('method.batten',station,True,(bottom+.012,waist+.025))
    elif detail=='LAP' or detail=='SIDING' and era=='SHOWA':
        for station in grid(bottom+.087,top-.085,.174):
            run('method.lap' if detail=='LAP' else 'method.waist_board',station)
    else:
        key, width = {
            'SIDING': ('method.siding_seam',3.03 if era=='HEISEI' else 1.82),
            'UNIT_PANELS': ('method.unit_gasket',.91 if era=='SHOWA' else 1.0),
            'ALC': ('method.alc_joint',.6),
            'FORMWORK': ('method.formwork_joint',.9),
        }[detail]
        for station in grid(left+.13,right-.085,width,left):
            run(key,station,True)
        if detail=='UNIT_PANELS':
            for level in grid(bottom+.033,top-.033,width,-phase+bottom):
                run(key,level)
        elif detail=='ALC':
            if phase>=floor_height-.01:
                run(key,bottom+.021)
        elif detail=='FORMWORK':
            for level in grid(bottom+.027,top-.027,1.8,-phase+bottom):
                run(key,level)
            for level in grid(bottom+.035,top-.035,.9,-phase+bottom+.45):
                spans = strip_spans(polygon,level,.023)
                for station in grid(left+.085,right-.085,.9,left+.45):
                    if (not any(lo+.025<station<hi-.025 for lo,hi in spans)
                            or any(a-.05<station<b+.05 and c-.05<level<d+.05 for a,b,c,d in holes)):
                        continue
                    if len(mesh.anchors)>=mesh.anchor_limit:
                        raise ValueError('Split the facade before adding concrete tie holes')
                    mesh.anchors.append((project(station,level),horizontal,'method.tie_hole'))

    jacket = {'SIDING':'method.siding_corner','LAP':'method.lap_corner','SHIN_KABE':'method.timber'}.get(detail)
    if jacket:
        half = max(abs(a) for a in bounds(jacket)[2])
        for station,exposed in zip((left+half+.001,right-half-.001),corners):
            if exposed:
                run(jacket,station,True,inset=-.007)
    if detail=='LAP':
        for a,b,c,d in holes:
            if b-a<.25 or d-c<.4:
                continue
            for station in (a-.046,b+.046):
                run('method.window_casing',station,True,(c-.045,d+.045),-.012,(a,b,c,d))
            for level in (c-.051,d+.051):
                run('method.window_casing',level,limits=(a-.091,b+.091),inset=-.012,own=(a,b,c,d))
