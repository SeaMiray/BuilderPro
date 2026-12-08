"""Shared lifecycle for BuilderPro's generated component collections."""

import bpy
import numpy as np


# Keep the original asset tag so saved roof collections stay reusable.
KIT_TAG = "builderpro_roof_kit"
NAMED_ACCESSORY = "builderpro_equipment"


def box_uv(mesh, name, vertices, scale=1, overrides=None):
    layer = mesh.uv_layers.new(name=name, do_init=False)
    if not mesh.polygons:
        return
    normals = np.empty((len(mesh.polygons), 3), dtype=np.float32)
    totals = np.empty(len(mesh.polygons), dtype=np.int32)
    indices = np.empty(len(mesh.loops), dtype=np.int32)
    mesh.polygons.foreach_get('normal', normals.ravel())
    mesh.polygons.foreach_get('loop_total', totals)
    mesh.loops.foreach_get('vertex_index', indices)
    axes = np.array(((1, 2), (0, 2), (0, 1)), dtype=np.int32)
    projections = axes[np.repeat(np.abs(normals).argmax(axis=1), totals)]
    values = (np.asarray(vertices)[indices[:, None], projections] * scale).astype(np.float32)
    if overrides:
        ends = totals.cumsum()
        for face, coords in overrides.items():
            values[ends[face] - totals[face]:ends[face]] = coords
    layer.uv.foreach_set('vector', values.ravel())


class PrototypeBank:
    """Append-only Geometry Nodes instance indices for one district build."""

    def __init__(self):
        self.collection = None
        self.indices = {}

    def add(self, key, name, create_mesh, scale):
        if key not in self.indices:
            if self.collection is None:
                self.collection = bpy.data.collections.new("BuilderPro · District prototypes")
                self.collection[KIT_TAG] = "district-v1"
            index = len(self.indices)
            data = bpy.data.meshes.new(name)
            obj = bpy.data.objects.new(f"{index:06d} · {name}", data)
            try:
                create_mesh(data)
                data.update()
                box_uv(data, "UVMap", [vertex.co for vertex in data.vertices], scale)
                obj[KIT_TAG] = key
                self.collection.objects.link(obj)
            except Exception:
                bpy.data.objects.remove(obj, do_unlink=True)
                bpy.data.meshes.remove(data)
                raise
            self.indices[key] = index
        return self.indices[key]


def generated_collection(key, name, create_mesh, scale=1, bank=None):
    if bank is not None:
        return bank.add(key, name, create_mesh, scale)

    def ensure_uv(data):
        if "UVMap" not in data.uv_layers:
            data.update()
            box_uv(data, "UVMap", [vertex.co for vertex in data.vertices], scale)

    existing = next((item for item in bpy.data.collections if item.get(KIT_TAG) == key), None)
    if existing is not None:
        for obj in existing.objects:
            if obj.type == 'MESH':
                ensure_uv(obj.data)
        return existing
    collection = bpy.data.collections.new(name)
    data = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, data)
    try:
        collection.objects.link(obj)
        create_mesh(data)
        ensure_uv(data)
        collection[KIT_TAG] = key
    except Exception:
        bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.meshes.remove(data)
        bpy.data.collections.remove(collection)
        raise
    return collection


def discard_unused(previous):
    for collection in set(bpy.data.collections) - previous:
        if collection.users != 0 or not collection.get(KIT_TAG):
            continue
        items = list(collection.objects)
        bpy.data.collections.remove(collection)
        for obj in items:
            if obj.users == 0:
                data = obj.data
                bpy.data.objects.remove(obj)
                if data.users == 0:
                    bpy.data.meshes.remove(data)
