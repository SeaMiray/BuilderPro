"""Create editable assembly shells from BuilderPro footprint designs."""

from collections import Counter
from dataclasses import asdict, dataclass
from json import dumps, loads
from math import atan2, ceil, hypot

import bpy
from bpy.props import BoolProperty
from mathutils import Vector

from . import facade_kits, modules
from .authored_roofs import ROOF_DECK
from .balconies import house_balcony
from .construction_facades import EQUIPMENT as METHOD_EQUIPMENT
from .construction_features import garage_opening
from .construction_methods import PROFILES, equipment_state
from .edge_modules import EDGE_MODULE
from .foundations import FOUNDATION_EDGE
from .geometry import (FLAT_ROOF_THICKNESS, HORIZONTAL_SLOT, LOWER_ROOF_THICKNESS, ROOF_THICKNESS, SUPPORT_BASE_SLOT,
                       SUPPORT_POST_SLOT, VERTICAL_SLOT, BuildingMesh, footprint, lower_roof, roof, segments)
from .interiors import FLOOR_GUIDE
from .kit_library import NAMED_ACCESSORY
from .shell import ACCESSORY_ROLE, DRESSING_ROLE, is_shell
from .supports import POST, SUPPORT_EDGE, SUPPORT_SIZE
from .wall_layout import WallLayout, layout_key
from .wall_roles import (WALL_ROLES, WALL_SLOTS, finish_key, material_index, material_role,
                         wall_axes_key, wall_center_key, wall_origin_key)


ASSEMBLY_FACADES = 'builderpro_assembly_facades'
ASSEMBLY_FACE = 'builderpro_assembly_face'
CONTROL_SETTINGS = ('floors', 'height', 'style', 'pitch', 'eave', 'parapet', 'gable_end_first',
                    'lower_roof_depth', 'lower_roof_side', 'lower_roof_pitch',
                    'built_in_garage', 'balcony_depth', 'balcony_recess', 'balcony_side')


@dataclass
class InheritedFacades:
    outline: list
    slots: dict
    replaced: set
    kept_faces: set
    default_slot: int | None


def face_points(data, polygon):
    points = [tuple(round(float(value), 5) for value in data.vertices[index].co) for index in polygon.vertices]
    first = min(range(len(points)), key=points.__getitem__)
    return points[first:] + points[:first]


def face_material(data, face):
    mat = data.materials[face.material_index] if face.material_index < len(data.materials) else None
    return material_role(mat) or (mat.get('builderpro_role') if mat else None)


def record_facades(source, raw, settings, scale, controls, original_slots, fallback):
    data = source.data
    data.attributes.new(ASSEMBLY_FACE, 'INT', 'FACE').data.foreach_set('value', range(1, len(data.polygons)+1))
    source[ASSEMBLY_FACADES] = dumps({
        'outline': raw, 'scale': scale, 'settings': {key: settings[key] for key in CONTROL_SETTINGS},
        'slots': [original_slots.get(frozenset(edge), 0) for edge in segments(raw)], 'fallback': fallback,
        'faces': [[controls.facade_faces.get(face.index), face_material(data, face), face_points(data, face)]
                  for face in data.polygons],
        'layouts': {str(slot): dict(source[layout_key(slot)]) for slot in WALL_SLOTS if layout_key(slot) in source},
    }, separators=(',', ':'))


def inherited_facades(source, scale, settings, assignments, collections, layouts):
    stored = source.get(ASSEMBLY_FACADES)
    labels = source.data.attributes.get(ASSEMBLY_FACE)
    if not stored or labels is None:
        return None
    blueprint = loads(stored)
    if abs(blueprint['scale'] - scale) > 1e-7 or any(settings[key] != val for key, val in blueprint['settings'].items()):
        return None
    matrix = source.matrix_world.to_3x3()
    up = Vector((0, 0, 1))
    if (matrix @ up - up).length > 1e-6 or matrix.is_negative or any(abs(axis.length - 1) > 1e-6 for axis in matrix.col):
        return None
    data = source.data
    counts = Counter(item.value for item in labels.data)
    replaced, group_by_face = set(), {}
    saved_faces = blueprint['faces']
    for key, (group, _, _) in enumerate(saved_faces, 1):
        if counts[key] != 1:
            if group is None:
                return None
            replaced.add(tuple(group))
    tag_layers = [layer for name in (ACCESSORY_ROLE, DRESSING_ROLE, NAMED_ACCESSORY)
                  if (layer := data.attributes.get(name)) is not None]
    fallback = blueprint['fallback']
    for polygon, assignment, label in zip(data.polygons, assignments, labels.data):
        if not 0 < label.value <= len(saved_faces):
            if assignment.roof:
                return None
            continue
        group, role, points = saved_faces[label.value-1]
        current_role = face_material(data, polygon)
        shape_changed = face_points(data, polygon) != [tuple(p) for p in points]
        if group is None:
            if shape_changed or current_role != role:
                return None
            group_by_face[polygon.index] = None
            continue
        group = tuple(group)
        group_by_face[polygon.index] = group
        slot = assignment.slot
        changed_layout = slot in layouts and asdict(layouts[slot]) != blueprint['layouts'].get(str(slot))
        changed_finish = (assignment.material_role and not assignment.roof
                          and assignment.finish != source.get('builderpro_assembly_default_finish'))
        if (shape_changed or current_role != role or changed_layout or changed_finish
                or any(layer.data[polygon.index].value for layer in tag_layers)):
            replaced.add(group)

    outline = [tuple((matrix @ Vector((*point, 0)))[:2]) for point in blueprint['outline']]
    edge_slots = {}
    for edge, slot in zip(segments(outline), blueprint['slots']):
        if not slot and collections.get(fallback) != source.get('builderpro_assembly_default_window'):
            slot = fallback
        if slot in collections:
            edge_slots[frozenset(edge)] = slot
    return InheritedFacades(outline, edge_slots, replaced,
                            {index for index, group in group_by_face.items() if group not in replaced}, fallback)


def model_shell(outline, wall_sides, wall_roles, settings, slots, custom_edges=()):
    mesh = BuildingMesh(slots=(SUPPORT_POST_SLOT, SUPPORT_BASE_SLOT),
                        rafter_spacing=settings["rafter_spacing"], purlin_spacing=settings["purlin_spacing"],
                        roof_bearings=settings["roof_bearings"])
    mesh.construction_method = settings.get('construction_method','AUTO')
    mesh.facade_faces = {}
    mesh.rooftop_penthouse = settings.get('rooftop_penthouse',False)
    floors, height = settings["floors"], settings["height"]
    mesh.face([(*point, 0) for point in reversed(outline)], 'Wall')
    for level in range(floors):
        low, high = level * height, (level + 1) * height
        for a, b in segments(outline):
            first_face = len(mesh.faces)
            edge = frozenset((a,b))
            role = wall_roles.get(edge, 'BASE_A')
            side = int(wall_sides[edge][0])
            length = hypot(b[0]-a[0],b[1]-a[1])
            count = max(1,min(256,ceil(length/settings["bay_width"]-.5)))
            dx,dy = (b[0]-a[0])/length,(b[1]-a[1])/length

            def project(x,z,inset=0):
                return a[0]+dx*x-dy*inset,a[1]+dy*x+dx*inset,z+low

            def wall(x0,x1,z0,z1,tag=role,inset=0):
                if x1>x0+.001:
                    mesh.face([project(x0,z0,inset),project(x1,z0,inset),
                               project(x1,z1,inset),project(x0,z1,inset)],tag)

            def record_group():
                for index in range(first_face, len(mesh.faces)):
                    mesh.facade_faces[index] = (level, side)

            if not level and side==1 and settings.get('built_in_garage') and edge not in custom_edges and length>=2.63:
                count = min(count,max(1,int(length/2.63)))
                bay = length/count
                left,right,head = .16,bay-.16,min(height-.30,2.39)
                wall(0,left,0,height,'BASE_A')
                wall(right,bay,0,height,'BASE_A')
                wall(left,right,head,height,'BASE_A')
                wall(bay,length,0,height)
                exposure = settings["foundation"]-settings["foundation_offset"] if settings["foundation"] else 0
                garage_opening(mesh,project,left,right,head,exposure)
                record_group()
                continue
            if (level==1 and edge not in custom_edges and settings.get('balcony_depth',0)>0
                    and side==settings['balcony_side'] and (settings['frontage']=='HOUSE'
                         or mesh.construction_method=='LIGHT_STEEL_PREFAB')):
                bay=length/count
                left,right=count//2*bay+.11,(count//2+1)*bay-.11
                reach,recessed=settings['balcony_depth'],settings['balcony_recess']
                mesh.drain_blockers[(a,b)]=[]
                if house_balcony(mesh,project,left,right,reach,settings['balcony_style'],recessed,
                                 height,outline,(a,b),atan2(dy,dx)) and recessed:
                    wall(0,left,0,height)
                    wall(left,right,0,height,inset=reach)
                    wall(right,length,0,height)
                    record_group()
                    continue
            mesh.face([(*a, low), (*b, low), (*b, high), (*a, high)], role)
            record_group()

    roof(mesh, outline, floors * height, settings["style"], settings["pitch"], settings["eave"],
         settings["parapet"], (), settings["tile_spacing"], settings["tile_row_spacing"],
         settings["detail_spacing"], settings["seed"], False, 0, "DEFAULT",
         wall_sides, {}, False, settings["gable_end_first"], {}, False, 'OPEN',
         settings.get("metal_coping", False))
    if settings["lower_roof_depth"]:
        side = str(settings["lower_roof_side"])
        a, b = next((a, b) for a, b in segments(outline) if wall_sides[frozenset((a, b))][0] == side)
        foundation = settings["foundation"]
        exposure = foundation - settings["foundation_offset"] if foundation else 0
        lower_roof(mesh, a, b, side, True, height if floors > 1 else height - 0.34,
                   settings["lower_roof_depth"], settings["lower_roof_pitch"],
                   (SUPPORT_BASE_SLOT,) if SUPPORT_BASE_SLOT in slots else (),
                   settings["tile_spacing"], settings["tile_row_spacing"], settings["detail_spacing"],
                   settings["seed"], "DEFAULT", False, exposure, {}, 'OPEN',
                   settings["lower_post_spacing"])
    return mesh


def transfer_equipment(source, target, settings):
    if target is None or settings.get('construction_method') not in PROFILES:
        return
    data = target.data
    slot_layer = data.attributes.get(modules.MODULE_SLOT)
    rows = []
    if slot_layer is not None:
        reverse = {value:key for key,value in data.get(modules.NAMED_CHANNELS,{}).items()}
        rotations = data.attributes[modules.MODULE_ROTATION].data
        scales = data.attributes[modules.MODULE_SCALE].data
        legacy = {facade_kits.OUTDOOR_SOCKET,facade_kits.OUTDOOR_UNIT,facade_kits.WALL_AC,
                  facade_kits.SERVICE_METER,facade_kits.EXHAUST_VENT_SLOT,
                  facade_kits.FOUNDATION_VENT_SLOT,facade_kits.GABLE_VENT_SLOT}
        for i,item in enumerate(slot_layer.data):
            key = reverse.get(item.value,item.value)
            if key in legacy or key in METHOD_EQUIPMENT or isinstance(key,str) and key.startswith('equip.'):
                rows.append((key,tuple(data.vertices[i].co),tuple(rotations[i].vector),tuple(scales[i].vector)))
    source["builderpro_method_equipment"] = dumps([equipment_state(settings),rows],separators=(',',':'))


def transfer_shell(context, original, settings, stage, target=None):
    from . import build_uv_map, footprint_module_slots, material, read_outline

    units = context.scene.unit_settings
    scale = units.scale_length if units.system != 'NONE' else 1.0
    origin, raw = read_outline(original, scale)
    outline = footprint(raw)
    sides = {frozenset((a, b)): (str(i + 1), a) for i, (a, b) in enumerate(segments(raw))}
    bound = modules.collections(original, None)
    wall_slots = footprint_module_slots(original, raw, bound)
    role_by_slot = {slot: role for role, slot in WALL_ROLES.items()}
    fallback = next((slot for slot in WALL_SLOTS if slot not in bound), None)
    if len(wall_slots) == len(outline):
        fallback = None
    if fallback is not None:
        timber = settings["era_details"]=="SHOWA" or settings.get('construction_method')=='TRADITIONAL_WOOD'
        sash = facade_kits.TIMBER_SASH if timber else facade_kits.ALUMINUM_SASH
        bound[fallback] = facade_kits.collection_for(sash, scale)
    wall_roles = {edge: role_by_slot[slot] for edge, slot in wall_slots.items()}
    if fallback is not None:
        for a, b in segments(outline):
            wall_roles.setdefault(frozenset((a, b)), role_by_slot[fallback])
    controls = model_shell(outline, sides, wall_roles, settings, bound, wall_slots)

    post_sizes, loose = {}, []
    footings = {point[:2]: point[2] for point, _, slot in controls.anchors if slot == SUPPORT_BASE_SLOT}

    def index(point):
        key = tuple(round(value, 7) for value in point)
        if key not in controls.indices:
            controls.indices[key] = len(controls.vertices)
            controls.vertices.append(point)
        return controls.indices[key]

    for i, (point, rotation, slot) in enumerate(controls.anchors):
        if slot == SUPPORT_POST_SLOT:
            x, y, z = point
            width, depth, height = controls.anchor_scales[i]
            a = index((x, y, footings.get((x, y), z)))
            b = index((x, y, z + height))
            loose.append((a, b))
            post_sizes[frozenset((a, b))] = (width / scale, depth / scale, rotation[2])

    data = bpy.data.meshes.new(f"{original.name} · Assembly shell")
    stage.meshes.add(data)
    data.from_pydata([tuple(value / scale for value in point) for point in controls.vertices], loose, controls.faces)
    data.update()
    source = bpy.data.objects.new(data.name, data)
    try:
        context.collection.objects.link(source)
        source.location = origin
        source.display_type = 'WIRE'
        source.hide_render = True
        source["builderpro_assembly_origin"] = original
        transfer_equipment(source,target,settings)
        finish = settings["street_finish"]
        source[finish_key('BASE_A')] = material("Wall", finish)
        source['builderpro_assembly_default_finish'] = source[finish_key('BASE_A')]
        if fallback is not None:
            source['builderpro_assembly_default_window'] = bound[fallback]
        for slot, collection in bound.items():
            source[modules.collection_key(slot)] = collection
            for key in (modules.profile_key(slot), modules.cutter_key(slot), modules.cutter_material_key(slot),
                        wall_axes_key(slot), wall_origin_key(slot), wall_center_key(slot)):
                if key in original:
                    source[key] = original[key]
            if slot in WALL_SLOTS:
                layout = WallLayout(offset_z=settings["height"] * 0.045, fit_size=slot == fallback)
                source[layout_key(slot)] = asdict(layout)

        ids, depths = [], []
        for face, role in zip(data.polygons, controls.roles):
            depth = 0
            if role in {'Roof', 'Lower Roof'} and face.normal.z > 0.1:
                if role == 'Lower Roof':
                    role, depth = 'ROOF_SLOPE', LOWER_ROOF_THICKNESS
                elif settings["style"] == 'FLAT':
                    role, depth = 'ROOF_FLAT', FLAT_ROOF_THICKNESS
                else:
                    role, depth = 'ROOF_SLOPE', ROOF_THICKNESS
            if role in WALL_ROLES or role in {'BASE_A', 'ROOF_FLAT', 'ROOF_SLOPE'}:
                ids.append(material_index(data, role))
            else:
                mat = material(role, finish)
                if mat.name not in data.materials:
                    data.materials.append(mat)
                ids.append(data.materials.find(mat.name))
            depths.append(depth / scale)
        data.polygons.foreach_set("material_index", ids)
        data.attributes.new(ROOF_DECK, 'FLOAT', 'FACE').data.foreach_set("value", depths)
        build_uv_map(data, controls, "UVMap")

        levels = settings["floors"]
        ring_keys = []
        for level in range(levels + 1):
            z = level * settings["height"]
            ring_keys.append({frozenset((controls.indices[tuple(round(v, 7) for v in (*a, z))],
                                         controls.indices[tuple(round(v, 7) for v in (*b, z))]))
                              for a, b in segments(outline)})
        edge_keys = [frozenset(edge.vertices) for edge in data.edges]
        data.attributes.new(FOUNDATION_EDGE, 'INT', 'EDGE').data.foreach_set(
            "value", [int(key in ring_keys[0]) for key in edge_keys])
        if settings["floor_slabs"]:
            floor_keys = set().union(*ring_keys[int(settings["foundation"] > 0):levels])
            data.attributes.new(FLOOR_GUIDE, 'INT', 'EDGE').data.foreach_set(
                "value", [int(key in floor_keys) for key in edge_keys])
            settings["auto_interior"] = True
        if post_sizes:
            data.attributes.new(SUPPORT_EDGE, 'INT', 'EDGE').data.foreach_set(
                "value", [POST if key in post_sizes else 0 for key in edge_keys])
            data.attributes.new(SUPPORT_SIZE, 'FLOAT_VECTOR', 'EDGE').data.foreach_set(
                "vector", [value for key in edge_keys for value in post_sizes.get(key, (0, 0, 0))])
            settings["shell_support_footing"] = 0.10 if footings else 0.0
            settings["shell_support_imported_size"] = True
        if HORIZONTAL_SLOT in bound or VERTICAL_SLOT in bound:
            horizontal = set().union(*ring_keys[1:]) if HORIZONTAL_SLOT in bound else set()
            values = []
            for a, b in edge_keys:
                first, second = controls.vertices[a], controls.vertices[b]
                vertical = VERTICAL_SLOT in bound and first[:2] == second[:2] and first[:2] in outline
                values.append(HORIZONTAL_SLOT if frozenset((a, b)) in horizontal else VERTICAL_SLOT if vertical else 0)
            data.attributes.new(EDGE_MODULE, 'INT', 'EDGE').data.foreach_set("value", values)
        record_facades(source, raw, settings, scale, controls, wall_slots, fallback)
        return source
    except Exception:
        bpy.data.objects.remove(source, do_unlink=True)
        raise


class BUILDERPRO_OT_make_assembly_shell(bpy.types.Operator):
    bl_idname = "builderpro.make_assembly_shell"
    bl_label = "BuilderPro: Create Editable Assembly Copy"
    bl_description = "Turn the footprint and roof of this building into an editable assembly shell"
    bl_options = {'REGISTER', 'UNDO'}

    hide_original: BoolProperty(name="Hide original building", default=True)

    @classmethod
    def poll(cls, context):
        obj = context.object
        if context.mode != 'OBJECT' or obj is None or obj.type != 'MESH' or context.collection is None:
            return False
        source = obj.get("builderpro_source", obj)
        return isinstance(source, bpy.types.Object) and source.type == 'MESH' and not is_shell(source)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=400, confirm_text="Create editable copy")

    def draw(self, context):
        self.layout.prop(self, "hide_original")

    def execute(self, context):
        from . import BuildStage, apply_build, building_source, generation_defaults, report_build_warnings, select

        stage = BuildStage()
        source = None
        committed = False
        try:
            original, target = building_source(context, match_existing=True)
            context.view_layer.update()
            settings = generation_defaults() | (dict(target["builderpro_settings"]) if target is not None else {})
            source = transfer_shell(context, original, settings, stage, target)
            context.view_layer.update()
            overrides = dict(target.get('builderpro_drain_overrides', {})) if target is not None else {}
            data = stage.prepare(context, source, None, settings, overrides)
            result = apply_build(context.collection, source, settings, data)
            if overrides:
                result['builderpro_drain_overrides'] = overrides
            committed = True
            result.name = f"{target.name if target is not None else original.name} · Assembly"
            source.hide_set(True)
            if self.hide_original and target is not None:
                target.hide_render = True
                target.hide_set(True)
            select(context, result)
            report_build_warnings(self, data[1])
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        finally:
            if source is not None and not committed:
                bpy.data.objects.remove(source, do_unlink=True)
            stage.clean()
        return {'FINISHED'}
