"""Large exterior details that change the silhouette of construction profiles."""

from mathutils import Vector
from mathutils.geometry import intersect_line_line_2d, normal, tessellate_polygon


def roof_rectangle(outline, half_width, half_depth):
    from .geometry import inside_loop, segments

    polygon = [Vector(p) for p in outline]
    trials = [sum(polygon,Vector((0,0)))/len(polygon)]
    trials.extend(sum((polygon[i] for i in tri),Vector((0,0)))/3 for tri in tessellate_polygon([polygon]))
    for center in trials:
        box = [(center.x+x,center.y+y) for x,y in ((-half_width,-half_depth),(half_width,-half_depth),
                                                    (half_width,half_depth),(-half_width,half_depth))]
        if (all(inside_loop(*p,outline) for p in box)
                and not any(intersect_line_line_2d(a,b,c,d) is not None for a,b in segments(polygon)
                            for c,d in segments([Vector(p) for p in box]))):
            return box
    return None


def rooftop_structure(mesh, outline, z, stair):
    from .geometry import frontage_box, parapet_coping

    box = roof_rectangle(outline, .94 if stair else .66, .73 if stair else .43)
    if box is None:
        return
    high = z + (2.12 if stair else .51)
    wall = 'Rooftop Penthouse' if stair else 'Rooftop Vent Chase'
    mesh.slab(box,z,high,wall)
    a,b,c,d = box
    roof = [(a[0]-.048,a[1]-.048),(b[0]+.048,b[1]-.048),
            (c[0]+.048,c[1]+.048),(d[0]-.048,d[1]+.048)]
    mesh.slab(roof,high,high+.095,'Parapet Coping')
    if stair:
        center = (a[0]+b[0])/2

        def project(x,h,inset=0):
            return center+x,a[1]+inset,z+h

        frontage_box(mesh,project,-.44,.44,.043,1.98,-.051,.001,'Frame')
        frontage_box(mesh,project,-.39,.39,.088,1.94,-.057,-.050,'Rooftop Penthouse')
        frontage_box(mesh,project,.24,.273,.98,1.20,-.091,-.056,'Frame')
        parapet_coping(mesh,box,high+.104,.095)
    else:
        for y in (a[1]-.017,d[1]+.001):
            for i in range(4):
                x = a[0]+.22+i*.22
                mesh.slab([(x-.075,y-.013),(x+.075,y-.013),(x+.075,y+.013),(x-.075,y+.013)],
                          z+.29,z+.47,'Frame')


def dormer(mesh, roof):
    from .geometry import frontage_box, recess, segments

    up = Vector((0,0,1))
    upward = normal(roof)
    if upward.z>.968 or mesh.dormer_placed:
        return
    tangent = up.cross(upward).normalized()
    uphill = upward.cross(tangent)
    origin = roof[0]
    coordinates = [((p-origin).dot(tangent),(p-origin).dot(uphill)) for p in roof]
    box = roof_rectangle(coordinates,.71,.63)
    if box is None:
        return
    mesh.dormer_placed = True
    corners = [origin+x*tangent+y*uphill-up*.008 for x,y in box]
    a,b,c,d = corners
    base = (a+b)/2
    inward = up.cross(tangent)
    depth = (d-a).dot(inward)
    wall = 'Dormer Wall'
    center_height = max(1.26, d.z-a.z+.24)

    def point(x,z,inset=0):
        return tuple(base+tangent*x+inward*inset+up*z)

    l,r,h = -.71,.71,center_height
    sill, head = .29,.995
    for x0,x1,low,high in ((l,-.44,0,h),(.44,r,0,h),(-.44,.44,0,sill),(-.44,.44,head,h)):
        mesh.face([point(x0,low),point(x1,low),point(x1,high),point(x0,high)],wall)
    aperture = [(-.44,sill),(.44,sill),(.44,head),(-.44,head)]
    recess(mesh,aperture,point,.075)
    for x in (-.44,-.021,.40):
        frontage_box(mesh,point,x,x+.04,sill,head,.049,.093,'Dormer Casing')
    for z in (sill,head-.038):
        frontage_box(mesh,point,-.44,.44,z,z+.038,.049,.093,'Dormer Casing')
    frontage_box(mesh,point,-.398,.398,sill+.038,head-.038,.088,.105,'Glass')
    mesh.face([point(l,h),point(r,h),point(0,h+.34)],wall)
    backs = [Vector(point(x,h-.10,depth)) for x in (l,r)]
    mesh.face((a,Vector(point(l,h)),backs[0],d),wall)
    mesh.face((b,c,backs[1],Vector(point(r,h))),wall)
    mesh.face((d,backs[0],Vector(point(0,h+.20,depth)),backs[1],c),wall)
    for x in (l-.088,r+.088):
        panel = [point(x,h,-.105),point(0,h+.365,-.105),point(0,h+.22,depth+.095),point(x,h-.123,depth+.095)]
        if normal([Vector(p) for p in panel]).z<0:
            panel.reverse()
        under = [(px,py,pz-.043) for px,py,pz in panel]
        mesh.face(panel,'Dormer Roof')
        mesh.face(under[::-1],'Dormer Roof')
        for (u,v),(w,t) in zip(segments(under),segments(panel)):
            mesh.face((u,v,t,w),'Dormer Casing')


def concrete_canopy(mesh, point, left, right, z):
    from .geometry import frontage_box

    frontage_box(mesh,point,left,right,z-.12,z+.045,-.86,.008,'Concrete Canopy')
    frontage_box(mesh,point,left+.055,right-.055,z-.125,z-.117,-.825,-.810,'Frame')


def garage_opening(mesh, point, left, right, head, foundation):
    from .geometry import frontage_box, recess, segments

    opening = [(left,0),(right,0),(right,head),(left,head)]
    recess(mesh,opening,point,.24)
    slab = [point(left,-foundation,-1.05),point(right,-foundation,-1.05),
            point(right,.008,0),point(left,.008,0)]
    lower = [(x,y,z-.052) for x,y,z in slab]
    mesh.face(slab,'Garage Slab')
    mesh.face(lower[::-1],'Garage Slab')
    for (a,b),(c,d) in zip(segments(lower),segments(slab)):
        mesh.face([a,b,d,c],'Garage Slab')
    frontage_box(mesh,point,left,right,-.035,.01,0,2.05,'Garage Slab')
    frontage_box(mesh,point,left-.018,right+.018,head-.21,head+.05,.056,.287,'Garage Shutter')
    for x in (left,right-.043):
        frontage_box(mesh,point,x,x+.043,.015,head-.025,.071,.172,'Garage Guide')
    for i in range(7):
        top = head-.17-i*.063
        frontage_box(mesh,point,left+.036,right-.036,top-.059,top,.131,.153,'Garage Shutter')
    frontage_box(mesh,point,left+.045,right-.045,.013,head-.02,2.01,2.043,'Garage Interior')
