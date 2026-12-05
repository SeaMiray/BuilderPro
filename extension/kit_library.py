"""Shared lifecycle for BuilderPro's generated component collections."""

import bpy


# Keep the original asset tag so saved roof collections stay reusable.
KIT_TAG = "builderpro_roof_kit"


def generated_collection(key, name, create_mesh):
    existing = next((item for item in bpy.data.collections if item.get(KIT_TAG) == key), None)
    if existing is not None:
        return existing
    collection = bpy.data.collections.new(name)
    data = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, data)
    try:
        collection.objects.link(obj)
        create_mesh(data)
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
