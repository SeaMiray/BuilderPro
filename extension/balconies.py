"""House balcony slabs, guardrails and external fittings."""

from math import ceil, pi

from .entrances import platform_fits


BALCONY_STYLES = (
    ('WALL_COPING', 'Parapet and coping', 'Solid low wall, metal cap and raised handrail'),
    ('RAIL', 'Aluminum rail', 'Metal posts and closely spaced vertical bars'),
    ('GLASS', 'Glass guard', 'Glazed panels and a metal top rail'),
)


def house_balcony(mesh, project, left, right, depth, style, recessed, top, outline, edge, yaw):
    from .geometry import frontage_box

    front, back = (0, depth) if recessed else (-depth, 0)
    reach = back if recessed else front
    if right-left < 1.2 or not platform_fits(project, left, right, -reach, outline, edge):
        return False
    wall = mesh.equipment.walls if mesh.equipment else ()
    wall = next((item for item in wall if (item.a,item.b)==edge),None)
    lower, inner_top, outer_top = -.157, .018, .007 if recessed else -.008
    slabs = [
        [project(left,lower,front), project(right,lower,front), project(right,lower,back), project(left,lower,back)],
        [project(left,outer_top,front), project(right,outer_top,front),
         project(right,inner_top,back), project(left,inner_top,back)],
    ]
    base, surface = slabs
    mesh.face(base[::-1],'Balcony Slab')
    mesh.face(surface,'Balcony Waterproofing')
    for i in range(4):
        j=(i+1)%4
        mesh.face((base[i],base[j],surface[j],surface[i]),'Balcony Slab')

    def trim(x0,x1,z0,z1,y0,y1,role):
        frontage_box(mesh,project,x0,x1,z0,z1,y0,y1,role)

    def railing(a,b,depth_axis=False,station=front):
        def box(x0,x1,z0,z1,d0,d1,role):
            if depth_axis:
                trim(station+d0,station+d1,z0,z1,x0,x1,role)
            else:
                trim(x0,x1,z0,z1,station+d0,station+d1,role)

        if style == 'WALL_COPING':
            box(a,b,-.008,.865,.012,.127,'Balcony Parapet')
            box(a-.015,b+.015,.865,.895,-.007,.145,'Balcony Coping')
            for x in (a+.105,b-.105):
                box(x-.016,x+.016,.894,1.092,.049,.085,'Balcony Rail')
        else:
            box(a,b,-.008,.084,.005,.085,'Balcony Parapet')
            box(a,b,.084,.104,-.008,.098,'Balcony Coping')
            div = ceil((b-a)/(.116 if style=='RAIL' else .95))
            step = (b-a)/div
            for i in range(div+1):
                x = a+.017+(b-a-.034)*i/div
                box(x-.016,x+.016,.10,1.093,.040,.071,'Balcony Rail')
            if style == 'GLASS':
                for i in range(div):
                    box(a+step*i+.039,a+step*(i+1)-.039,.146,1.073,.049,.062,'Balcony Glass')
        box(a,b,1.075,1.122,.030,.102,'Balcony Rail')

    railing(left,right)
    if recessed:
        for x,reverse in ((left,False),(right,True)):
            cheek = [project(x,0,0),project(x,0,back),project(x,top,back),project(x,top,0)]
            mesh.face(cheek[::-1] if reverse else cheek,'Wall')
        mesh.face([project(left,top,0),project(left,top,back),project(right,top,back),
                   project(right,top,0)],'Soffit')
    else:
        railing(front+.145,back,True,left)
        railing(front+.145,back,True,right-.104)
    drain = left+.25
    trim(drain-.064,drain+.064,-.012,.010,front+.160,front+.274,'Balcony Drain')
    for i in range(6):
        station=drain-.052+i*.021
        trim(station,station+.005,.010,.012,front+.169,front+.266,'Balcony Rail')
    mesh.anchors.append((project(drain,-.088,front),(0,0,yaw),'equip.overflow'))
    # Keep the drying arms off the center path from the sliding doors.
    for x in (left+.11,right-.11):
        if recessed:
            mesh.anchors.append((project(x,1.70,back),(0,0,yaw),'equip.clothes_arm'))
        else:
            mesh.anchors.append((project(x,.80,front+.133),(0,0,yaw+pi),'equip.clothes_arm'))
    mesh.drain_blockers[edge].append((left-.085,right+.085))
    if wall is not None:
        z = project(0,0)[2]
        mesh.equipment.reserve(wall,left-.04,right+.04,z+lower,z+max(1.13,top if recessed else 1.13),
                               -back,-front+.18,'house_balcony')
    return True
