"""Map Auto-Building shell material IDs to BuilderPro face attributes."""

from collections import Counter, defaultdict
from dataclasses import asdict
from math import isclose

import bpy
from bpy.props import BoolProperty, EnumProperty

from . import facade_kits, modules
from .shell import FACE_ROLE, ROOF_ROLE
from .wall_layout import WallLayout, layout_key


WALL_IDS = {f"ID_Wall{letter}": index for index, letter in enumerate("ABCDEFGH", 1)}
ROOF_IDS = {"ID_RoofFlat", "ID_RoofSlope"}
PLAIN_IDS = {"ID_EmptyWallA", "ID_EmptyWallB"}
REVIEW_IDS = {"ID_Boolean", "ID_None"}
KNOWN_IDS = WALL_IDS.keys() | ROOF_IDS | PLAIN_IDS | REVIEW_IDS
LEGACY_LAYOUT_FIELDS = {"Density", "Seed", "Offset X", "Offset Y", "Offset", "Offset Random", "Deform",
                        "Center Origin", "Snapping (Center, Bottom, Top, Left, Right)"}


def auto_building_modifier(obj):
    if obj.type != 'MESH':
        return None
    for modifier in obj.modifiers:
        if modifier.type != 'NODES' or modifier.node_group is None:
            continue
        names = {socket.name for socket in modifier.node_group.interface.items_tree
                 if socket.item_type == 'SOCKET' and socket.in_out == 'INPUT'}
        if {"ID_WallA", *ROOF_IDS} <= names:
            return modifier
    return None


def read_inputs(modifier):
    materials = defaultdict(set)
    wall_inputs = defaultdict(dict)
    bound = set()
    seed = 0
    for socket in modifier.node_group.interface.items_tree:
        if socket.item_type != 'SOCKET' or socket.in_out != 'INPUT':
            continue
        words = " ".join(socket.name.split()).split(" ", 2)
        slot = WALL_IDS.get(f"ID_Wall{words[1]}") if len(words) == 3 and words[0] == "Wall" else None
        field = words[2] if slot is not None else None
        if field not in LEGACY_LAYOUT_FIELDS and socket.name not in KNOWN_IDS and socket.name != "Master Seed":
            continue
        values = modifier.properties.inputs.get(socket.identifier)
        value = values.get("value", socket.default_value) if values is not None else socket.default_value
        if socket.name == "Master Seed" and isinstance(value, int):
            seed = max(0, min(value, 2**31 - 1))
        elif isinstance(value, bpy.types.Material):
            materials[value].add(socket.name)
            bound.add(socket.name)
        elif field in LEGACY_LAYOUT_FIELDS and isinstance(value, (bool, int, float)):
            wall_inputs[slot][field] = value
    return materials, bound, seed, wall_inputs


def migrate_layouts(shell, matrix, scene_scale, slots, wall_inputs):
    axes = tuple(matrix.col)
    lengths = [axis.length for axis in axes]
    uniform = all(isclose(size, lengths[0], abs_tol=1e-6) for size in lengths) and all(
        abs(a.dot(b)) < 1e-6 for i, a in enumerate(axes) for b in axes[i + 1:])
    factor = scene_scale * (lengths[0] if uniform else 1)
    review = []
    for slot in slots:
        values = wall_inputs.get(slot, {})
        snap = values.get("Snapping (Center, Bottom, Top, Left, Right)", 0)
        coverage = values.get("Density", 1)
        x = values.get("Offset X", 0) * factor
        z = values.get("Offset Y", 0) * factor
        layout = WallLayout(pattern='SINGLE', vertical={1: 'BOTTOM', 2: 'TOP'}.get(snap, 'CENTER'),
                            horizontal={3: 'LEFT', 4: 'RIGHT'}.get(snap, 'CENTER'),
                            coverage=max(0, min(coverage, 1)), offset_x=x, offset_z=z,
                            seed=max(0, min(int(values.get("Seed", 0)), 2**31 - 1)))
        shell[layout_key(slot)] = asdict(layout)
        if (coverage != layout.coverage or snap not in (0, 1, 2, 3, 4) or values.get("Offset", 0)
                or values.get("Offset Random", 0) or values.get("Deform", False) or values.get("Center Origin", False)
                or ((x or z) and (not uniform or matrix.determinant() < 0))):
            review.append(slot)
    return review


def material_id(data, by_material, bound):
    if data is None:
        return None
    matches = by_material.get(data, ())
    if len(matches) == 1:
        return next(iter(matches))
    if matches:
        return None
    name = data.name.partition('.')[0]
    return name if name in KNOWN_IDS and name not in bound else None


def copy_shell(original, modifier, collection, scene_scale, keep_layout):
    from . import material

    old = original.data
    if not old.polygons:
        raise ValueError(f"{original.name}: source mesh has no faces")
    matrix = original.matrix_world.to_3x3()
    mirrored = matrix.determinant() < 0
    by_material, bound, seed, wall_inputs = read_inputs(modifier)
    known = [material_id(slot.material, by_material, bound) for slot in original.material_slots]
    vertices = [matrix @ vertex.co for vertex in old.vertices]
    indices = [list(face.vertices)[::-1] if mirrored else list(face.vertices) for face in old.polygons]
    data = bpy.data.meshes.new(f"{original.name} · BuilderPro shell")
    shell = None
    try:
        data.from_pydata(vertices, [tuple(edge.vertices) for edge in old.edges], indices)
        data.update()
        walls, roofs, finishes = [], [], []
        review = []
        for original_face, face in zip(old.polygons, data.polygons):
            tag = known[original_face.material_index] if original_face.material_index < len(known) else None
            wall = WALL_IDS.get(tag, 0) if abs(face.normal.z) < 0.995 else 0
            roof = int(tag in ROOF_IDS and abs(face.normal.z) >= 0.10)
            if not wall and not roof and tag not in PLAIN_IDS:
                review.append(face.index + 1)
            walls.append(wall)
            roofs.append(roof)
            finishes.append("Roof" if roof else "Foundation" if face.normal.z < -0.85 else "Wall")
            face.use_smooth = original_face.use_smooth
        for name, values in ((FACE_ROLE, walls), (ROOF_ROLE, roofs)):
            data.attributes.new(name, 'INT', 'FACE').data.foreach_set("value", values)
        palette = {name: index for index, name in enumerate(dict.fromkeys(finishes))}
        for name in palette:
            data.materials.append(material(name))
        data.polygons.foreach_set("material_index", [palette[name] for name in finishes])
        loop_ids = [index for face in old.polygons for index in (
            reversed(face.loop_indices) if mirrored else face.loop_indices)]
        for layer in old.uv_layers:
            uv = data.uv_layers.new(name=layer.name, do_init=False)
            uv.uv.foreach_set("vector", [value for index in loop_ids for value in layer.uv[index].vector])
            if layer == old.uv_layers.active:
                data.uv_layers.active = uv
        shell = bpy.data.objects.new(data.name, data)
        collection.objects.link(shell)
        shell.location = original.matrix_world.translation
        shell.display_type = 'WIRE'
        shell.hide_render = True
        counts = Counter(wall for wall in walls if wall)
        shell["builderpro_migration"] = {"source_name": original.name, "wall_faces": sum(counts.values()),
                                          "roof_faces": sum(roofs), "review_faces": len(review)}
        if review:
            shell["builderpro_migration"]["review_face_numbers"] = review
        if keep_layout:
            layout_review = migrate_layouts(shell, matrix, scene_scale, counts, wall_inputs)
            if layout_review:
                shell["builderpro_migration"]["review_wall_slots"] = layout_review
        return shell, counts, seed
    except Exception:
        if shell is not None:
            bpy.data.objects.remove(shell, do_unlink=True)
        bpy.data.meshes.remove(data)
        raise


class BUILDERPRO_OT_migrate_auto_building(bpy.types.Operator):
    bl_idname = "builderpro.migrate_auto_building"
    bl_label = "BuilderPro: Migrate Auto-Building"
    bl_description = "Copy selected Auto-Building base meshes and rebuild with BuilderPro components"
    bl_options = {'UNDO'}

    sash: EnumProperty(name="Window kit", items=[
        ('ALUMINUM', "Aluminum", "Use BuilderPro aluminum sashes for wall slots A–H"),
        ('TIMBER', "Timber", "Use BuilderPro timber sashes for wall slots A–H"),
    ])
    gutters: BoolProperty(name="Generate pitched-roof gutters", default=True)
    keep_layout: BoolProperty(name="Convert wall placement settings", default=True)
    hide_originals: BoolProperty(name="Hide original buildings in viewport and render", default=True)

    @classmethod
    def poll(cls, context):
        return (context.mode == 'OBJECT' and context.collection is not None and context.collection.is_editable
                and any(auto_building_modifier(obj) is not None for obj in context.selected_objects))

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=525, confirm_text="Create BuilderPro copies")

    def draw(self, context):
        self.layout.label(text="Copies base geometry, UVs and wall and roof assignments.", icon='MESH_DATA')
        self.layout.label(text="Uses BuilderPro materials and modules.")
        for key in ("sash", "keep_layout", "gutters", "hide_originals"):
            self.layout.prop(self, key)

    def execute(self, context):
        from . import BuildStage, apply_build, failed_outlets, generation_defaults

        matches = [(obj, auto_building_modifier(obj)) for obj in context.selected_objects]
        originals = [(obj, modifier) for obj, modifier in matches if modifier is not None]
        if self.hide_originals and any(not obj.is_editable for obj, _ in originals):
            self.report({'ERROR'}, "Turn off Hide original buildings to migrate linked source objects")
            return {'CANCELLED'}
        units = context.scene.unit_settings
        scale = units.scale_length if units.system != 'NONE' else 1
        sash = facade_kits.TIMBER_SASH if self.sash == 'TIMBER' else facade_kits.ALUMINUM_SASH
        stage = BuildStage()
        defaults = generation_defaults()
        staged, builds, results = [], [], []
        complete = False
        try:
            context.view_layer.update()
            for original, modifier in originals:
                shell, counts, seed = copy_shell(original, modifier, context.collection, scale, self.keep_layout)
                staged.append((original, shell))
                if counts:
                    kit = facade_kits.collection_for(sash, scale)
                    for slot in counts:
                        shell[modules.collection_key(slot)] = kit
                builds.append((shell, defaults | {"fit_windows": True, "seed": seed, "rain_gutters": self.gutters}))
            context.view_layer.update()
            prepared = [(shell, settings, stage.prepare(context, shell, None, settings)) for shell, settings in builds]
            for shell, settings, data in prepared:
                results.append(apply_build(context.collection, shell, settings, data))
                results[-1].name = f"{shell['builderpro_migration']['source_name']} · BuilderPro"
            complete = True
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        finally:
            if not complete:
                for obj in results:
                    bpy.data.objects.remove(obj, do_unlink=True)
                for _, shell in staged:
                    mesh = shell.data
                    bpy.data.objects.remove(shell, do_unlink=True)
                    bpy.data.meshes.remove(mesh)
            stage.clean()
        review = 0
        layout_review = 0
        for original, shell in staged:
            original.select_set(False)
            if self.hide_originals:
                original.hide_set(True)
                original.hide_render = True
            shell.hide_set(True)
            review += shell["builderpro_migration"]["review_faces"]
            layout_review += len(shell["builderpro_migration"].get("review_wall_slots", ()))
        for obj in results:
            obj.select_set(True)
        context.view_layer.objects.active = results[0]
        warnings = sum(failed_outlets(obj.data) for obj in results)
        self.report({'WARNING'} if review or layout_review or warnings else {'INFO'},
                    f"Migrated {len(results)} buildings · review {review} faces, {layout_review} wall slots, {warnings} drains")
        return {'FINISHED'}
