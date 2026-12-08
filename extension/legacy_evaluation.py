"""Read legacy geometry through a disposable copy of its modifier."""

from contextlib import contextmanager

import bpy


def input_sockets(modifier):
    return {socket.name: socket for socket in modifier.node_group.interface.items_tree
            if socket.item_type == 'SOCKET' and socket.in_out == 'INPUT'}


def socket_value(modifier, socket):
    inputs = modifier.properties.inputs.get(socket.identifier)
    return inputs.get("value", socket.default_value) if inputs is not None else socket.default_value


@contextmanager
def evaluated_mesh(context, original, modifier, sockets, overrides):
    clone = original.copy()
    try:
        clone.animation_data_clear()
        clone.parent = None
        clone.constraints.clear()
        clone.matrix_world = original.matrix_world
        for item in list(clone.modifiers):
            if item.name != modifier.name:
                clone.modifiers.remove(item)
        temporary = clone.modifiers[modifier.name]
        temporary.show_viewport = True
        inputs = temporary.properties.inputs
        for name, value in overrides.items():
            if name in sockets:
                props = inputs[sockets[name].identifier]
                props["type"] = 1
                props["value"] = value
        context.collection.objects.link(clone)
        clone.hide_viewport = False
        clone.hide_set(False)
        context.view_layer.update()
        evaluated = clone.evaluated_get(context.evaluated_depsgraph_get())
        mesh = evaluated.to_mesh()
        try:
            yield mesh
        finally:
            evaluated.to_mesh_clear()
    finally:
        bpy.data.objects.remove(clone, do_unlink=True)
