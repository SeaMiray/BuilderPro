"""Procedural 3D massing shell generator for stacked, stepped and winged buildings."""

from random import Random

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

from . import edge_modules, wall_roles
from .shell import ROOF_ROLE


MASSING_STYLES = (
    ('STEPPED_TOWER', "Stepped Tower", "Multi-tier setback volumes on a wide base podium"),
    ('L_WING', "L-Shaped Wing", "L-plan building shell with main bar and rear wing"),
    ('T_WING', "T-Shaped Wing", "T-plan building shell with projecting center wing"),
    ('U_COURT', "U-Shaped Courtyard", "U-plan building shell framing a front court"),
    ('OVERHANG_PILOTIS', "Overhang / Pilotis", "Cantilevered upper storeys over a recessed ground plinth"),
    ('STACKED_SETBACK', "Stacked Setback", "Asymmetric stepped urban massing"),
)


def _extrude_polygon_box(bm, outline_2d, z0, z1):
    verts_bot = [bm.verts.new((x, y, z0)) for x, y in outline_2d]
    verts_top = [bm.verts.new((x, y, z1)) for x, y in outline_2d]
    f_bot = bm.faces.new(verts_bot[::-1])
    f_top = bm.faces.new(verts_top)
    sides = []
    n = len(outline_2d)
    for i in range(n):
        j = (i + 1) % n
        sides.append(bm.faces.new((verts_bot[i], verts_bot[j], verts_top[j], verts_top[i])))
    return f_bot, f_top, sides


def _box_coords(cx, cy, w, d):
    hw, hd = w * 0.5, d * 0.5
    return [(cx - hw, cy - hd), (cx + hw, cy - hd), (cx + hw, cy + hd), (cx - hw, cy + hd)]


def generate_massing_mesh(mesh, style, width, depth, floors, floor_height, seed=0, add_creases=True):
    """Populate a Blender Mesh with a role-tagged 3D massing shell."""
    rng = Random(seed)
    bm = bmesh.new()
    try:
        roof_attr = bm.faces.layers.int.get(ROOF_ROLE) or bm.faces.layers.int.new(ROOF_ROLE)
        crease = (bm.edges.layers.float.get(edge_modules.CREASE_EDGE)
                  or bm.edges.layers.float.new(edge_modules.CREASE_EDGE)) if add_creases else None
        total_h = floors * floor_height
        boxes = []  # (outline_2d, z0, z1, wall_role)
        if style == 'STEPPED_TOWER':
            f1 = max(1, floors // 3)
            f2 = max(1, (floors * 2) // 3)
            boxes.append((_box_coords(0, 0, width, depth), 0.0, f1 * floor_height, 'WALL_A'))
            if floors > f1:
                boxes.append((_box_coords(0, 0, width * 0.80, depth * 0.80), f1 * floor_height, f2 * floor_height, 'WALL_B'))
            if floors > f2:
                boxes.append((_box_coords(0, 0, width * 0.62, depth * 0.62), f2 * floor_height, total_h, 'WALL_A'))
        elif style == 'OVERHANG_PILOTIS':
            h1 = floor_height
            boxes.append((_box_coords(0, depth * 0.12, width * 0.65, depth * 0.72), 0.0, h1, 'WALL_B'))
            if floors > 1:
                boxes.append((_box_coords(0, 0, width, depth), h1, total_h, 'WALL_A'))
        elif style == 'STACKED_SETBACK':
            cur_w, cur_d = width, depth
            cx, cy = 0.0, 0.0
            for lvl in range(floors):
                z0, z1 = lvl * floor_height, (lvl + 1) * floor_height
                if lvl > 0:
                    shrink = 0.82 if lvl == 1 else 0.85
                    dx = (cur_w * (1.0 - shrink)) * rng.choice((-0.45, 0.0, 0.45))
                    dy = (cur_d * (1.0 - shrink)) * 0.40
                    cur_w *= shrink
                    cur_d *= shrink
                    cx += dx
                    cy += dy
                boxes.append((_box_coords(cx, cy, cur_w, cur_d), z0, z1, 'WALL_A' if lvl % 2 == 0 else 'WALL_B'))
        elif style == 'L_WING':
            hw, hd = width * 0.5, depth * 0.5
            split_x = width * rng.uniform(-0.1, 0.1)
            split_y = depth * rng.uniform(-0.1, 0.1)
            poly = [(-hw, -hd), (hw, -hd), (hw, split_y), (split_x, split_y), (split_x, hd), (-hw, hd)]
            boxes.append((poly, 0.0, total_h, 'WALL_A'))
        elif style == 'T_WING':
            hw, hd = width * 0.5, depth * 0.5
            stem_hw = width * 0.22
            neck_y = -hd * 0.1
            poly = [(-hw, -hd), (hw, -hd), (hw, neck_y), (stem_hw, neck_y),
                    (stem_hw, hd), (-stem_hw, hd), (-stem_hw, neck_y), (-hw, neck_y)]
            boxes.append((poly, 0.0, total_h, 'WALL_A'))
        else:  # U_COURT
            hw, hd = width * 0.5, depth * 0.5
            arm = width * 0.28
            bar = -hd * 0.15
            poly = [(-hw, -hd), (hw, -hd), (hw, hd), (hw - arm, hd),
                    (hw - arm, bar), (-hw + arm, bar), (-hw + arm, hd), (-hw, hd)]
            boxes.append((poly, 0.0, total_h, 'WALL_A'))

        for poly, z0, z1, _ in boxes:
            f_bot, f_top, sides = _extrude_polygon_box(bm, poly, z0, z1)
            f_bot[roof_attr] = 0
            f_top[roof_attr] = 1
            for sf in sides:
                sf[roof_attr] = 0

        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
        if crease is not None:
            for edge in bm.edges:
                a, b = edge.verts
                if abs(a.co.z - b.co.z) < 0.01 and a.co.z > 0.5:
                    edge[crease] = 0.05
        bm.to_mesh(mesh)
    finally:
        bm.free()

    mesh.update()
    for role in wall_roles.ROLE_LABELS:
        wall_roles.material_index(mesh, role)
    for poly in mesh.polygons:
        n = poly.normal
        if n.z > 0.9:
            poly.material_index = wall_roles.material_index(mesh, 'ROOF_FLAT')
        elif n.z < -0.9:
            poly.material_index = wall_roles.material_index(mesh, 'BASE_A')
        else:
            r_name = 'WALL_B' if (len(boxes) > 1 and poly.center.z > floor_height + 0.05 and style in ('STEPPED_TOWER', 'OVERHANG_PILOTIS', 'STACKED_SETBACK')) else 'WALL_A'
            poly.material_index = wall_roles.material_index(mesh, r_name)


class BUILDERPRO_OT_auto_massing(bpy.types.Operator):
    bl_idname = "builderpro.auto_massing"
    bl_label = "BuilderPro: Generate Auto-Massing"
    bl_description = "Generate a multi-volume 3D shell with role materials and storey creases"
    bl_options = {'REGISTER', 'UNDO'}

    massing_style: EnumProperty(name="Massing style", items=MASSING_STYLES, default='STEPPED_TOWER')
    width: FloatProperty(name="Width (m)", default=9.0, min=2.5, max=40.0)
    depth: FloatProperty(name="Depth (m)", default=7.0, min=2.5, max=40.0)
    floors: IntProperty(name="Floors", default=3, min=1, max=20)
    floor_height: FloatProperty(name="Floor height (m)", default=2.9, min=2.0, max=6.0)
    seed: IntProperty(name="Seed", default=0, min=0)
    add_floor_creases: BoolProperty(name="Tag floor seam creases", default=True)
    auto_build: BoolProperty(name="Build immediately", default=False,
                             description="Run BuilderPro generation on the new massing shell")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene is not None and context.collection is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=420, confirm_text="Create Massing Shell")

    def execute(self, context):
        units = context.scene.unit_settings
        scale = units.scale_length if units.system != 'NONE' else 1.0
        mesh = bpy.data.meshes.new(f"BuilderPro · Massing · {self.massing_style.title()}")
        generate_massing_mesh(
            mesh, self.massing_style, self.width / scale, self.depth / scale,
            self.floors, self.floor_height / scale, self.seed, self.add_floor_creases
        )
        obj = bpy.data.objects.new(mesh.name, mesh)
        context.collection.objects.link(obj)
        obj.location = context.scene.cursor.location.copy()
        obj[edge_modules.NATIVE_TRIMS] = True
        from . import select
        select(context, obj)
        if self.auto_build:
            bpy.ops.builderpro.generate(
                floors=self.floors,
                height=self.floor_height,
                parapet=0.45,
                metal_coping=True,
                auto_overhang_supports=(self.massing_style == 'OVERHANG_PILOTIS'),
            )
        return {'FINISHED'}


CLASSES = (BUILDERPRO_OT_auto_massing,)
