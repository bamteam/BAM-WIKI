import bpy

from ..core.BAM_decal_names import unique_decal_name
from .BAM_operator_constants import (
    PROP_CARVE_CUTTER, PROP_HIGH_POLY_FALLBACK_TARGET, PROP_SOURCE, PROP_TARGET, PROP_TOPOLOGY_PATCH,
)


def remap_decal_object_names(objects, renamed):
    if not renamed:
        return
    for obj in objects:
        if not obj.is_editable:
            continue
        for key in (PROP_SOURCE, PROP_TARGET, PROP_CARVE_CUTTER, PROP_TOPOLOGY_PATCH, PROP_HIGH_POLY_FALLBACK_TARGET):
            value = obj.get(key)
            if isinstance(value, str) and value in renamed:
                obj[key] = renamed[value]


def rename_decal_object(obj, name):
    if not obj.is_editable:
        return obj.name
    old_name = obj.name
    name = unique_decal_name(bpy.data.objects, name, owner=obj)
    if name != old_name:
        obj.name = name
        remap_decal_object_names(bpy.data.objects, {old_name: obj.name})
    return obj.name

def _collection_name_matches(collection, name):
    collection_name = getattr(collection, "name", "")
    return collection_name == name or collection_name.startswith(f"{name}.")


def tag_realtime_projection_update(context, decal):
    if decal is None or decal.name not in bpy.data.objects:
        return
    from ..projection.BAM_projection_nodes import MODIFIER_NAME, sync_projection_move_sockets

    sync_projection_move_sockets(decal.modifiers.get(MODIFIER_NAME), decal)
    decal.update_tag(refresh={"OBJECT", "DATA"})
    if decal.data is not None:
        decal.data.update_tag()
    context.view_layer.update()
    if context.area:
        context.area.tag_redraw()



def ensure_scene_collection(scene, name, hidden=False):
    collection = bpy.data.collections.get(name)
    if collection is None:
        collection = bpy.data.collections.new(name)
    if scene.collection.children.get(collection.name) is None:
        scene.collection.children.link(collection)
    collection.hide_viewport = bool(hidden)
    collection.hide_render = bool(hidden)
    return collection


def ensure_child_collection(parent_collection, name, hidden=False):
    if _collection_name_matches(parent_collection, name):
        collection = parent_collection
    else:
        collection = parent_collection.children.get(name)
        if collection is None:
            collection = bpy.data.collections.new(name)
        if parent_collection.children.get(collection.name) is None:
            parent_collection.children.link(collection)
    collection.hide_viewport = bool(hidden)
    collection.hide_render = bool(hidden)
    return collection


def _link_object(context, obj, collection_name=None, hidden_collection=False, exclusive=False):
    if collection_name:
        if hidden_collection:
            collection = ensure_scene_collection(context.scene, collection_name, hidden=hidden_collection)
        else:
            parent_collection = context.collection or context.scene.collection
            collection = ensure_child_collection(parent_collection, collection_name, hidden=hidden_collection)
    else:
        collection = context.collection or context.scene.collection
    if collection.objects.get(obj.name) is None:
        collection.objects.link(obj)
    if exclusive:
        for other_collection in list(obj.users_collection):
            if other_collection != collection:
                other_collection.objects.unlink(obj)



def disable_decal_shadow_visibility(decal):
    if hasattr(decal, "visible_shadow"):
        decal.visible_shadow = False
