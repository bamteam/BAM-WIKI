print("[BAM] MaterialManager Module Loaded")

'''
Copyright (C) 2025

Created by AlexeyHRDesign

'''

# ##### BEGIN GPL LICENSE BLOCK #####
#
#  This program is free software; you can redistribute it and/or
#  modify it under the terms of the GNU General Public License
#  as published by the Free Software Foundation; either version 2
#  of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software Foundation,
#  Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.
#
# ##### END GPL LICENSE BLOCK #####

import os
import bpy
import bpy.utils.previews
import bmesh
import time
import math
import subprocess, tempfile, json
import shutil
from .register import register_class, unregister_class
from .BAM_Version_M import draw_bam_addon_version_header
from bpy.types import Operator, Panel, UIList
from bpy.props import StringProperty, EnumProperty, IntProperty, BoolProperty, FloatProperty
import bpy.app as app
from bpy.app.handlers import persistent
from mathutils.bvhtree import BVHTree
from .BAM_MatOverlay_M import bmoverlay
from .Modules import BAM_MMOverlay as BAM_MaterialManagerCustom_M
from bpy_extras.mesh_utils import mesh_linked_uv_islands
from bpy_extras.view3d_utils import region_2d_to_vector_3d, region_2d_to_origin_3d
from collections import defaultdict, deque



def check_material_assigned(obj, mat_name):
    # Checks if a material is assigned to any of the slots of the selected object
    return any(slot.material and slot.material.name == mat_name for slot in obj.material_slots)

# Initialize the cache when the addon is registered, and update it only under specific conditions
material_presence_cache = {}
uv_island_cache = {}
material_manager_preview_collections = {}
material_manager_display_sync_pending = False
material_manager_display_sync_signature = None
material_manager_preview_icon_pending = {}
material_manager_preview_icon_redraw_timer_registered = False
material_manager_preview_signature_cache = {}
material_manager_preview_signature_checked_at = {}
material_manager_preview_visible_until = {}
material_manager_preview_refresh_queue = {}
material_manager_preview_refresh_timer_registered = False
material_manager_preview_missing_icon_repair_enabled = False
material_manager_preview_missing_icon_repair_attempted = set()
material_manager_button_context_menu_registered = False
UV_ISLAND_CACHE_TTL = 2.0
MATERIAL_MANAGER_PREVIEW_ICON_REDRAW_SECONDS = 8.0
MATERIAL_MANAGER_PREVIEW_ICON_REDRAW_INTERVAL = 0.25
MATERIAL_MANAGER_PREVIEW_SIGNATURE_CHECK_INTERVAL = 0.5
MATERIAL_MANAGER_PREVIEW_REFRESH_DEBOUNCE_SECONDS = 0.75
MATERIAL_MANAGER_PREVIEW_REFRESH_INTERVAL = 0.5
MATERIAL_MANAGER_PREVIEW_VISIBLE_TTL = 2.0
MATERIAL_MANAGER_NATIVE_ICON_SIZE_LIMIT = 64
BAM_SHADER_EDITOR_TEMP_COLLECTION_NAME = "BAM_TempData"
BAM_SHADER_EDITOR_TEMP_OBJECT_NAME = "BAM_ShaderEditorPreview"
BAM_SHADER_EDITOR_TEMP_MESH_NAME = "BAM_ShaderEditorPreviewMesh"
MATERIAL_MANAGER_ICON_DIR = os.path.join(os.path.dirname(__file__), "resources", "icons")
MATERIAL_MANAGER_SELECTED_ONLY_ICON = "rosette-discount-check"
MATERIAL_MANAGER_CONTEXT_MENU_OPERATOR_IDNAMES = {
    "material.assign_to_selected",
    "material.pipette_apply_material",
    "material.toggle_fake_user",
    "material.select_by_material",
    "material.select_material",
    "material.replace_material",
    "material.switch_to_shader_editor",
}
MATERIAL_MANAGER_CONTEXT_MENU_OPERATOR_RNA_IDENTIFIERS = {
    "MATERIAL_OT_assign_to_selected",
    "MATERIAL_OT_pipette_apply_material",
    "MATERIAL_OT_toggle_fake_user",
    "MATERIAL_OT_select_by_material",
    "MATERIAL_OT_select_material",
    "MATERIAL_OT_replace_material",
    "MATERIAL_OT_switch_to_shader_editor",
}


def get_safe_runtime_context(context=None, require_scene=False):
    active_context = context if context is not None else bpy.context
    if active_context is None:
        return None

    try:
        scene = getattr(active_context, "scene", None)
    except Exception:
        scene = None

    if require_scene and scene is None:
        return None

    return active_context


def reveal_collection_in_view_layer(layer_collection, target_collection):
    if layer_collection is None or target_collection is None:
        return False

    def walk(current_layer_collection, path):
        next_path = path + [current_layer_collection]
        if current_layer_collection.collection == target_collection:
            for path_item in next_path:
                try:
                    path_item.exclude = False
                except Exception:
                    pass
                try:
                    path_item.hide_viewport = False
                except Exception:
                    pass
                try:
                    path_item.collection.hide_viewport = False
                except Exception:
                    pass
            return True

        for child in current_layer_collection.children:
            if walk(child, next_path):
                return True

        return False

    return walk(layer_collection, [])


def ensure_shader_editor_temp_collection(context):
    scene = getattr(context, "scene", None) or bpy.context.scene
    temp_collection = bpy.data.collections.get(BAM_SHADER_EDITOR_TEMP_COLLECTION_NAME)

    if temp_collection is None:
        temp_collection = bpy.data.collections.new(BAM_SHADER_EDITOR_TEMP_COLLECTION_NAME)

    temp_collection.hide_viewport = False
    temp_collection.hide_render = True

    root_collection = getattr(scene, "collection", None)
    if root_collection is not None:
        linked_names = {collection.name for collection in root_collection.children}
        if temp_collection.name not in linked_names:
            root_collection.children.link(temp_collection)

    view_layer = getattr(context, "view_layer", None)
    if view_layer is not None:
        reveal_collection_in_view_layer(context.view_layer.layer_collection, temp_collection)

    return temp_collection


def ensure_shader_editor_preview_mesh():
    mesh = bpy.data.meshes.get(BAM_SHADER_EDITOR_TEMP_MESH_NAME)
    if mesh is not None:
        return mesh

    mesh = bpy.data.meshes.new(BAM_SHADER_EDITOR_TEMP_MESH_NAME)
    mesh.from_pydata(
        [(-0.5, -0.5, 0.0), (0.5, -0.5, 0.0), (0.5, 0.5, 0.0), (-0.5, 0.5, 0.0)],
        [],
        [(0, 1, 2, 3)],
    )
    mesh.update()
    return mesh


def ensure_shader_editor_material_host(context, material):
    temp_collection = ensure_shader_editor_temp_collection(context)
    mesh = ensure_shader_editor_preview_mesh()
    obj = bpy.data.objects.get(BAM_SHADER_EDITOR_TEMP_OBJECT_NAME)

    if obj is None or getattr(obj, "type", None) != 'MESH':
        obj = bpy.data.objects.new(BAM_SHADER_EDITOR_TEMP_OBJECT_NAME, mesh)
    elif obj.data != mesh:
        obj.data = mesh

    linked_names = {collection.name for collection in obj.users_collection}
    if temp_collection.name not in linked_names:
        temp_collection.objects.link(obj)

    obj.hide_viewport = False
    obj.hide_render = True
    obj.hide_select = True
    obj.location = (0.0, 0.0, -100000.0)
    obj.scale = (0.001, 0.001, 0.001)
    if hasattr(obj, "display_type"):
        obj.display_type = 'WIRE'

    obj.data.materials.clear()
    obj.data.materials.append(material)
    obj.active_material_index = 0

    view_layer = getattr(context, "view_layer", None)
    if view_layer is not None:
        try:
            obj.hide_set(False, view_layer=view_layer)
        except TypeError:
            obj.hide_set(False)
        except Exception:
            pass

        try:
            view_layer.objects.active = obj
        except Exception:
            pass

        try:
            obj.select_set(True, view_layer=view_layer)
        except TypeError:
            obj.select_set(True)
        except Exception:
            pass

    return obj


def update_material_presence_cache(context):
    """Optimized cache update with current material assignments."""
    global material_presence_cache
    material_presence_cache.clear()
    for obj in context.view_layer.objects:
        if obj and obj.type == 'MESH':
            assigned_materials = {slot.material.name for slot in obj.material_slots if slot.material}
            material_presence_cache[obj.name] = assigned_materials


def prune_uv_island_cache(now=None):
    now = time.monotonic() if now is None else now
    expired_keys = [
        cache_key
        for cache_key, cache_entry in uv_island_cache.items()
        if cache_entry.get("expires_at", 0.0) <= now
    ]
    for cache_key in expired_keys:
        uv_island_cache.pop(cache_key, None)


def build_uv_island_face_map(mesh):
    linked_islands_fn = getattr(mesh, "mesh_linked_uv_islands", None)
    if callable(linked_islands_fn):
        islands = linked_islands_fn()
    else:
        islands = mesh_linked_uv_islands(mesh)

    face_to_island = {}
    for island in islands:
        island_faces = tuple(int(face) for face in island)
        for island_face in island_faces:
            face_to_island[island_face] = island_faces
    return face_to_island


def redraw_material_manager_areas(context, include_view3d=True, view3d_ui_only=False):
    screen = getattr(context, "screen", None) if context is not None else None
    if screen is None:
        return

    for area in getattr(screen, "areas", ()):
        if include_view3d and area.type == 'VIEW_3D':
            if view3d_ui_only:
                redrew_ui_region = False
                for region in getattr(area, "regions", ()):
                    if getattr(region, "type", None) == 'UI':
                        region.tag_redraw()
                        redrew_ui_region = True
                if not redrew_ui_region:
                    area.tag_redraw()
            else:
                area.tag_redraw()
        if area.type == 'PROPERTIES':
            area.tag_redraw()


def safe_del_scene_property(property_name):
    if hasattr(bpy.types.Scene, property_name):
        try:
            delattr(bpy.types.Scene, property_name)
        except Exception as exc:
            print(f"[BAM] Failed to delete Scene.{property_name}: {exc}")


def get_material_manager_icon_value(icon_name):
    if not icon_name:
        return 0

    try:
        preview_collection = material_manager_preview_collections.get("icons")
        if preview_collection is None:
            preview_collection = bpy.utils.previews.new()
            material_manager_preview_collections["icons"] = preview_collection

        if icon_name not in preview_collection:
            icon_path = os.path.join(MATERIAL_MANAGER_ICON_DIR, f"{icon_name}.png")
            if not os.path.exists(icon_path):
                return 0
            preview_collection.load(icon_name, icon_path, 'IMAGE')

        return preview_collection[icon_name].icon_id
    except Exception:
        return 0


def clear_material_manager_preview_icons():
    global material_manager_preview_icon_redraw_timer_registered
    global material_manager_preview_refresh_timer_registered
    global material_manager_preview_missing_icon_repair_enabled

    for preview_collection in tuple(material_manager_preview_collections.values()):
        try:
            bpy.utils.previews.remove(preview_collection)
        except Exception:
            pass
    material_manager_preview_collections.clear()
    material_manager_preview_icon_pending.clear()
    material_manager_preview_signature_cache.clear()
    material_manager_preview_signature_checked_at.clear()
    material_manager_preview_visible_until.clear()
    material_manager_preview_refresh_queue.clear()
    material_manager_preview_missing_icon_repair_attempted.clear()
    material_manager_preview_icon_redraw_timer_registered = False
    material_manager_preview_refresh_timer_registered = False
    material_manager_preview_missing_icon_repair_enabled = False


def get_material_manager_preview_icon_key(material):
    if material is None:
        return None
    try:
        return str(material.as_pointer())
    except Exception:
        return getattr(material, "name_full", getattr(material, "name", ""))


def normalize_material_manager_signature_value(value):
    if value is None:
        return None
    if isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        return round(value, 6)
    try:
        return tuple(round(float(item), 6) for item in value)
    except Exception:
        return str(value)


def get_material_manager_material_library_filepath(material, normalize=True):
    library = getattr(material, "library", None)
    filepath = getattr(library, "filepath", "") if library is not None else ""
    if not filepath:
        return ""

    try:
        filepath = bpy.path.abspath(filepath)
    except Exception:
        pass

    if not normalize:
        return str(filepath)

    try:
        return os.path.normcase(os.path.normpath(os.path.abspath(filepath)))
    except Exception:
        return str(filepath)


def find_material_manager_material(mat_name, library_filepath=""):
    if not mat_name:
        return None

    if library_filepath:
        try:
            normalized_library_filepath = os.path.normcase(
                os.path.normpath(os.path.abspath(bpy.path.abspath(library_filepath)))
            )
        except Exception:
            normalized_library_filepath = str(library_filepath)

        for material in bpy.data.materials:
            if material.name != mat_name:
                continue
            if get_material_manager_material_library_filepath(material) == normalized_library_filepath:
                return material
        return None

    return bpy.data.materials.get(mat_name)


def get_material_manager_image_signature(image):
    if image is None:
        return None

    filepath = getattr(image, "filepath", "")
    if filepath:
        try:
            filepath = bpy.path.abspath(filepath)
        except Exception:
            pass

    return (
        getattr(image, "name", ""),
        getattr(image, "source", ""),
        filepath,
    )


def get_material_manager_preview_signature(material):
    common_input_names = (
        "Base Color",
        "Metallic",
        "Roughness",
        "Alpha",
        "Emission Color",
        "Emission Strength",
    )
    signature = [
        ("diffuse_color", normalize_material_manager_signature_value(getattr(material, "diffuse_color", None))),
        ("use_nodes", bool(getattr(material, "use_nodes", False))),
    ]

    node_tree = getattr(material, "node_tree", None)
    nodes = getattr(node_tree, "nodes", None)
    if not nodes:
        return tuple(signature)

    principled_signatures = []
    image_signatures = []
    for node in nodes:
        node_type = getattr(node, "bl_idname", getattr(node, "type", ""))
        if node_type == "ShaderNodeTexImage":
            image_signatures.append((
                getattr(node, "name", ""),
                get_material_manager_image_signature(getattr(node, "image", None)),
            ))
            continue

        if node_type != "ShaderNodeBsdfPrincipled" and getattr(node, "type", "") != "BSDF_PRINCIPLED":
            continue

        inputs = getattr(node, "inputs", {})
        input_signatures = []
        for input_name in common_input_names:
            socket = inputs.get(input_name) if hasattr(inputs, "get") else None
            if socket is None:
                continue

            socket_signature = [
                input_name,
                normalize_material_manager_signature_value(getattr(socket, "default_value", None)),
                bool(getattr(socket, "is_linked", False)),
            ]

            for link in tuple(getattr(socket, "links", []))[:4]:
                from_node = getattr(link, "from_node", None)
                from_node_type = getattr(from_node, "bl_idname", getattr(from_node, "type", ""))
                link_signature = [
                    from_node_type,
                    getattr(from_node, "name", ""),
                    getattr(from_node, "label", ""),
                ]
                if from_node_type == "ShaderNodeTexImage":
                    link_signature.append(
                        get_material_manager_image_signature(getattr(from_node, "image", None))
                    )
                socket_signature.append(tuple(link_signature))

            input_signatures.append(tuple(socket_signature))

        principled_signatures.append((
            getattr(node, "name", ""),
            tuple(input_signatures),
        ))

    signature.append(("principled", tuple(sorted(principled_signatures))))
    signature.append(("images", tuple(sorted(image_signatures))))
    return tuple(signature)


def prune_material_manager_preview_tracking(now=None):
    now = time.monotonic() if now is None else now
    stale_visible_keys = [
        preview_key
        for preview_key, visible_until in material_manager_preview_visible_until.items()
        if visible_until <= now
    ]
    for preview_key in stale_visible_keys:
        material_manager_preview_visible_until.pop(preview_key, None)
        material_manager_preview_signature_checked_at.pop(preview_key, None)
        if preview_key not in material_manager_preview_refresh_queue:
            material_manager_preview_signature_cache.pop(preview_key, None)


def track_visible_material_manager_preview(context, material):
    preview_key = get_material_manager_preview_icon_key(material)
    if preview_key is None:
        return None

    now = time.monotonic()
    material_manager_preview_visible_until[preview_key] = now + MATERIAL_MANAGER_PREVIEW_VISIBLE_TTL
    prune_material_manager_preview_tracking(now)
    return preview_key


def is_material_manager_preview_visible(preview_key):
    if preview_key is None:
        return False
    return material_manager_preview_visible_until.get(preview_key, 0.0) > time.monotonic()


def ensure_material_manager_preview_refresh_timer():
    global material_manager_preview_refresh_timer_registered

    if material_manager_preview_refresh_timer_registered:
        return

    material_manager_preview_refresh_timer_registered = True
    try:
        bpy.app.timers.register(
            process_material_manager_preview_refresh_timer,
            first_interval=MATERIAL_MANAGER_PREVIEW_REFRESH_INTERVAL,
        )
    except Exception:
        material_manager_preview_refresh_timer_registered = False


def enqueue_material_manager_preview_refresh(context, material, force_native_refresh=False, debounce_seconds=None, visible_only=True):
    preview_key = get_material_manager_preview_icon_key(material)
    if preview_key is None:
        return False

    now = time.monotonic()
    delay = MATERIAL_MANAGER_PREVIEW_REFRESH_DEBOUNCE_SECONDS if debounce_seconds is None else debounce_seconds
    previous_item = material_manager_preview_refresh_queue.get(preview_key) or {}
    previous_visible_only = bool(previous_item.get("visible_only", True))
    material_manager_preview_refresh_queue[preview_key] = {
        "due_at": now + max(0.0, float(delay or 0.0)),
        "mat_name": getattr(material, "name", ""),
        "library_filepath": get_material_manager_material_library_filepath(material, normalize=False),
        "force_native_refresh": bool(force_native_refresh or previous_item.get("force_native_refresh")),
        "visible_only": bool(visible_only) and previous_visible_only,
    }
    ensure_material_manager_preview_refresh_timer()
    return True


def check_material_manager_preview_signature(context, material):
    preview_key = get_material_manager_preview_icon_key(material)
    if preview_key is None:
        return False

    now = time.monotonic()
    last_checked_at = material_manager_preview_signature_checked_at.get(preview_key, 0.0)
    if now - last_checked_at < MATERIAL_MANAGER_PREVIEW_SIGNATURE_CHECK_INTERVAL:
        return False

    material_manager_preview_signature_checked_at[preview_key] = now
    current_signature = get_material_manager_preview_signature(material)
    previous_signature = material_manager_preview_signature_cache.get(preview_key)
    material_manager_preview_signature_cache[preview_key] = current_signature

    if previous_signature is None or previous_signature == current_signature:
        return False

    return enqueue_material_manager_preview_refresh(context, material)


def request_material_manager_missing_icon_repair(context, material, preview_key, preview, icon_id):
    if not material_manager_preview_missing_icon_repair_enabled:
        return False

    if preview_key is None:
        return False

    if preview_key in material_manager_preview_missing_icon_repair_attempted:
        return False

    if preview_key in material_manager_preview_icon_pending:
        return False

    if (
        preview_key in material_manager_preview_refresh_queue
        and material_manager_preview_refresh_queue[preview_key].get("force_native_refresh")
    ):
        return False

    if icon_id and is_material_manager_native_icon_preview(preview):
        return False

    return enqueue_material_manager_preview_refresh(context, material, force_native_refresh=True, debounce_seconds=0.0)


def process_material_manager_preview_refresh_timer():
    global material_manager_preview_refresh_timer_registered

    now = time.monotonic()
    prune_material_manager_preview_tracking(now)

    if not material_manager_preview_refresh_queue:
        material_manager_preview_refresh_timer_registered = False
        return None

    ready_key = None
    next_due_at = None
    for preview_key, preview_item in tuple(material_manager_preview_refresh_queue.items()):
        due_at = float(preview_item.get("due_at", 0.0) or 0.0)
        if due_at > now:
            next_due_at = due_at if next_due_at is None else min(next_due_at, due_at)
            continue
        ready_key = preview_key
        break

    if ready_key is None:
        if next_due_at is None:
            return MATERIAL_MANAGER_PREVIEW_REFRESH_INTERVAL
        return max(0.05, min(MATERIAL_MANAGER_PREVIEW_REFRESH_INTERVAL, next_due_at - now))

    preview_key = ready_key
    preview_item = material_manager_preview_refresh_queue.pop(preview_key, None)
    if preview_item is not None and (
        not bool(preview_item.get("visible_only", True))
        or is_material_manager_preview_visible(preview_key)
    ):
        material = find_material_manager_material(preview_item.get("mat_name", ""), preview_item.get("library_filepath", ""))
        if material is not None:
            if preview_item.get("force_native_refresh"):
                refresh_material_manager_native_preview(material)
                material_manager_preview_missing_icon_repair_attempted.add(preview_key)
                material_manager_preview_signature_cache[preview_key] = get_material_manager_preview_signature(material)
            request_material_manager_preview_icon_redraw(bpy.context, material)
            redraw_material_manager_areas(bpy.context, include_view3d=True, view3d_ui_only=True)

    if material_manager_preview_refresh_queue:
        return MATERIAL_MANAGER_PREVIEW_REFRESH_INTERVAL

    material_manager_preview_refresh_timer_registered = False
    return None


def is_material_manager_native_icon_preview(preview):
    if preview is None:
        return False

    try:
        icon_size = getattr(preview, "icon_size", (0, 0))
        width = int(icon_size[0]) if icon_size else 0
        height = int(icon_size[1]) if icon_size else 0
    except Exception:
        return True

    if width <= 0 or height <= 0:
        return True

    if max(width, height) > MATERIAL_MANAGER_NATIVE_ICON_SIZE_LIMIT:
        return False

    return True


def clear_material_manager_large_custom_icon_preview(material):
    if material is None:
        return False

    try:
        preview = getattr(material, "preview", None)
    except Exception:
        preview = None

    if preview is None or is_material_manager_native_icon_preview(preview):
        return False

    cleared = False
    try:
        preview.icon_size = (0, 0)
        cleared = True
    except Exception:
        pass

    try:
        preview.icon_pixels_float = []
        cleared = True
    except Exception:
        pass

    return cleared


def refresh_material_manager_native_preview(material):
    if material is None:
        return False

    generated = False
    clear_material_manager_large_custom_icon_preview(material)

    asset_generate_preview = getattr(material, "asset_generate_preview", None)
    if callable(asset_generate_preview):
        try:
            asset_generate_preview()
            generated = True
        except Exception as exc:
            print(
                "[BAM] Failed to generate native material thumbnail for "
                f"'{getattr(material, 'name', '<unknown>')}': {exc}"
            )

    try:
        preview = material.preview_ensure()
        return bool(generated or preview is not None or getattr(material, "preview", None) is not None)
    except Exception as exc:
        if not generated:
            print(
                "[BAM] Failed to ensure native material thumbnail for "
                f"'{getattr(material, 'name', '<unknown>')}': {exc}"
            )
        return bool(generated)


def refresh_material_manager_material_preview(context, material):
    if material is None:
        return False

    preview_key = get_material_manager_preview_icon_key(material)
    if preview_key is not None:
        material_manager_preview_refresh_queue.pop(preview_key, None)
        material_manager_preview_signature_cache[preview_key] = get_material_manager_preview_signature(material)
        track_visible_material_manager_preview(context, material)

    queued = refresh_material_manager_native_preview(material)

    request_material_manager_preview_icon_redraw(context, material)
    redraw_material_manager_areas(context, include_view3d=True, view3d_ui_only=True)
    return bool(queued)


def redraw_material_manager_preview_icons_timer():
    global material_manager_preview_icon_redraw_timer_registered

    now = time.monotonic()
    stale_keys = [
        preview_key
        for preview_key, expires_at in material_manager_preview_icon_pending.items()
        if expires_at <= now
    ]
    for preview_key in stale_keys:
        material_manager_preview_icon_pending.pop(preview_key, None)

    if not material_manager_preview_icon_pending:
        material_manager_preview_icon_redraw_timer_registered = False
        return None

    redraw_material_manager_areas(bpy.context, include_view3d=True, view3d_ui_only=True)
    return MATERIAL_MANAGER_PREVIEW_ICON_REDRAW_INTERVAL


def request_material_manager_preview_icon_redraw(context, material):
    global material_manager_preview_icon_redraw_timer_registered

    preview_key = get_material_manager_preview_icon_key(material)
    if preview_key is None:
        return

    now = time.monotonic()
    if preview_key not in material_manager_preview_icon_pending:
        material_manager_preview_icon_pending[preview_key] = now + MATERIAL_MANAGER_PREVIEW_ICON_REDRAW_SECONDS

    if material_manager_preview_icon_redraw_timer_registered:
        return

    material_manager_preview_icon_redraw_timer_registered = True
    try:
        bpy.app.timers.register(
            redraw_material_manager_preview_icons_timer,
            first_interval=MATERIAL_MANAGER_PREVIEW_ICON_REDRAW_INTERVAL,
        )
    except Exception:
        material_manager_preview_icon_redraw_timer_registered = False


def get_material_manager_recent_materials(context):
    prefs = get_addon_preferences()
    if prefs is not None and not getattr(prefs, "bammm_overlay_recent_materials_enabled", True):
        return []

    all_materials = list(enumerate(bpy.data.materials))
    return BAM_MaterialManagerCustom_M.get_overlay_recent_materials(context, all_materials)


def get_material_manager_selected_materials(context):
    selected_material_names = set()
    for obj in getattr(context, "selected_objects", []):
        if getattr(obj, "type", None) != 'MESH':
            continue
        for slot in getattr(obj, "material_slots", []):
            if slot.material:
                selected_material_names.add(slot.material.name)

    if not selected_material_names:
        return []

    return [
        (material_index, material)
        for material_index, material in enumerate(bpy.data.materials)
        if material.name in selected_material_names
    ]


def get_material_manager_display_sync_signature(context):
    scene = getattr(context, "scene", None)
    selected_material_names = set()
    for obj in getattr(context, "selected_objects", []):
        if getattr(obj, "type", None) != 'MESH':
            continue
        for slot in getattr(obj, "material_slots", []):
            material = getattr(slot, "material", None)
            if material is not None:
                selected_material_names.add(getattr(material, "name_full", material.name))

    material_signature = tuple(
        (
            getattr(material, "name_full", material.name),
            bool(getattr(material, "library", None)),
        )
        for material in bpy.data.materials
    )
    recent_history = ""
    active_material_index = -1
    recent_collapsed = True
    selected_collapsed = True
    if scene is not None:
        recent_key = getattr(
            BAM_MaterialManagerCustom_M,
            "OVERLAY_RECENT_MATERIALS_SCENE_PROPERTY",
            "BAM_RecentMaterials",
        )
        try:
            recent_history = str(scene.get(recent_key, ""))
        except Exception:
            recent_history = ""
        active_material_index = getattr(scene, "materials_index", -1)
        recent_collapsed = bool(getattr(scene, "bammm_material_manager_recent_collapsed", True))
        selected_collapsed = bool(getattr(scene, "bammm_material_manager_selected_collapsed", True))

    return (
        material_signature,
        tuple(sorted(selected_material_names)),
        recent_history,
        active_material_index,
        recent_collapsed,
        selected_collapsed,
    )


def append_material_manager_display_item(collection, item_type, section="", material_index=-1, material=None):
    item = collection.add()
    item.item_type = item_type
    item.section = section
    item.material_index = material_index
    item.display_index = material_index + 1 if material_index >= 0 else 0
    item.mat_name = getattr(material, "name", "") if material is not None else ""
    return item


def sync_material_manager_display_items(context):
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "bammm_material_display_items"):
        return

    display_items = scene.bammm_material_display_items
    display_items.clear()

    for material_index, material in enumerate(bpy.data.materials):
        append_material_manager_display_item(
            display_items,
            "MATERIAL",
            section="MAIN",
            material_index=material_index,
            material=material,
        )

    active_material_index = getattr(scene, "materials_index", -1)
    for display_index, item in enumerate(display_items):
        if item.item_type == "MATERIAL" and item.material_index == active_material_index:
            scene.bammm_material_display_index = display_index
            break


def sync_material_manager_recent_display_items(context):
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "bammm_recent_material_display_items"):
        return

    try:
        recent_materials = get_material_manager_recent_materials(context)
    except Exception:
        recent_materials = []

    recent_items = scene.bammm_recent_material_display_items
    recent_items.clear()

    for material_index, material in recent_materials:
        append_material_manager_display_item(
            recent_items,
            "MATERIAL",
            section="RECENT",
            material_index=material_index,
            material=material,
        )

    active_material_index = getattr(scene, "materials_index", -1)
    for display_index, item in enumerate(recent_items):
        if item.material_index == active_material_index:
            scene.bammm_recent_material_display_index = display_index
            break


def sync_material_manager_selected_display_items(context):
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "bammm_selected_material_display_items"):
        return

    try:
        selected_materials = get_material_manager_selected_materials(context)
    except Exception:
        selected_materials = []

    selected_items = scene.bammm_selected_material_display_items
    selected_items.clear()

    for material_index, material in selected_materials:
        append_material_manager_display_item(
            selected_items,
            "MATERIAL",
            section="SELECTED",
            material_index=material_index,
            material=material,
        )

    active_material_index = getattr(scene, "materials_index", -1)
    for display_index, item in enumerate(selected_items):
        if item.material_index == active_material_index:
            scene.bammm_selected_material_display_index = display_index
            break


def sync_material_manager_display_items_timer():
    global material_manager_display_sync_pending
    global material_manager_display_sync_signature
    material_manager_display_sync_pending = False
    sync_material_manager_display_items(bpy.context)
    sync_material_manager_recent_display_items(bpy.context)
    sync_material_manager_selected_display_items(bpy.context)
    material_manager_display_sync_signature = get_material_manager_display_sync_signature(bpy.context)
    redraw_material_manager_areas(bpy.context, include_view3d=True, view3d_ui_only=True)
    return None


def is_material_manager_display_sync_current(context, sync_signature=None):
    if sync_signature is None:
        sync_signature = get_material_manager_display_sync_signature(context)
    return (
        material_manager_display_sync_signature == sync_signature
        and is_material_manager_display_ready(context)
    )


def request_material_manager_display_sync(context):
    global material_manager_display_sync_pending
    sync_signature = get_material_manager_display_sync_signature(context)
    if is_material_manager_display_sync_current(context, sync_signature):
        return
    if material_manager_display_sync_pending:
        try:
            if bpy.app.timers.is_registered(sync_material_manager_display_items_timer):
                return
        except Exception:
            pass
        material_manager_display_sync_pending = False

    material_manager_display_sync_pending = True
    try:
        bpy.app.timers.register(sync_material_manager_display_items_timer, first_interval=0.01)
    except Exception:
        material_manager_display_sync_pending = False


def is_material_manager_display_ready(context):
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "bammm_material_display_items"):
        return False
    return len(scene.bammm_material_display_items) > 0 or len(bpy.data.materials) == 0


def update_material_manager_preview_selection(self, context):
    redraw_material_manager_areas(context)


def set_material_manager_active_material_index(context, material_index):
    scene = getattr(context, "scene", None)
    if scene is None or not (0 <= material_index < len(bpy.data.materials)):
        return False

    scene.materials_index = material_index
    redraw_material_manager_areas(context)
    return True


def set_material_manager_active_material_by_name(context, material_name):
    if not material_name:
        return False

    for material_index, material in enumerate(bpy.data.materials):
        if material.name == material_name:
            return set_material_manager_active_material_index(context, material_index)

    return False


def update_material_display_selection(self, context):
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "bammm_material_display_items"):
        return

    display_index = getattr(scene, "bammm_material_display_index", -1)
    if not (0 <= display_index < len(scene.bammm_material_display_items)):
        return

    item = scene.bammm_material_display_items[display_index]
    if item.item_type != "MATERIAL":
        return

    if 0 <= item.material_index < len(bpy.data.materials):
        set_material_manager_active_material_index(context, item.material_index)


def update_recent_material_display_selection(self, context):
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "bammm_recent_material_display_items"):
        return

    display_index = getattr(scene, "bammm_recent_material_display_index", -1)
    if not (0 <= display_index < len(scene.bammm_recent_material_display_items)):
        return

    item = scene.bammm_recent_material_display_items[display_index]
    if 0 <= item.material_index < len(bpy.data.materials):
        set_material_manager_active_material_index(context, item.material_index)


def update_selected_material_display_selection(self, context):
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "bammm_selected_material_display_items"):
        return

    display_index = getattr(scene, "bammm_selected_material_display_index", -1)
    if not (0 <= display_index < len(scene.bammm_selected_material_display_items)):
        return

    item = scene.bammm_selected_material_display_items[display_index]
    if 0 <= item.material_index < len(bpy.data.materials):
        set_material_manager_active_material_index(context, item.material_index)


@persistent
def material_cache_update_handler(scene):
    """Handler to update the material presence cache."""
    update_material_presence_cache(bpy.context)


def reset_material_manager_preview_runtime_state():
    global material_manager_preview_missing_icon_repair_enabled

    material_manager_preview_icon_pending.clear()
    material_manager_preview_signature_cache.clear()
    material_manager_preview_signature_checked_at.clear()
    material_manager_preview_visible_until.clear()
    material_manager_preview_refresh_queue.clear()
    material_manager_preview_missing_icon_repair_attempted.clear()
    material_manager_preview_missing_icon_repair_enabled = True


@persistent
def material_manager_preview_load_post_handler(scene):
    reset_material_manager_preview_runtime_state()

    context = get_safe_runtime_context(bpy.context, require_scene=True)
    if context is None:
        return

    request_material_manager_display_sync(context)
    redraw_material_manager_areas(context, include_view3d=True, view3d_ui_only=True)


# Optimize registration and deletion of handlers
def register_handlers():
    if material_cache_update_handler not in bpy.app.handlers.depsgraph_update_pre:
        bpy.app.handlers.depsgraph_update_pre.append(material_cache_update_handler)
    if material_manager_preview_load_post_handler not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(material_manager_preview_load_post_handler)

def unregister_handlers():
    if material_cache_update_handler in bpy.app.handlers.depsgraph_update_pre:
        bpy.app.handlers.depsgraph_update_pre.remove(material_cache_update_handler)
    if material_manager_preview_load_post_handler in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(material_manager_preview_load_post_handler)



class BAMMM_OT_DuplicateMaterial(bpy.types.Operator):
    bl_idname = "material.duplicate_material"
    bl_label = "Duplicate Material"
    bl_description = "Duplicate the selected material with a '_d' suffix"

    mat_name: bpy.props.StringProperty()

    def execute(self, context):
        mat = bpy.data.materials.get(self.mat_name)
        if not mat:
            self.report({'WARNING'}, "No active material to duplicate")
            return {'CANCELLED'}

        # Начинаем с базового имени
        base_name = f"{mat.name}_d"
        new_name = base_name
        i = 1

        # Генерируем уникальное имя
        while new_name in bpy.data.materials:
            new_name = f"{base_name}{i}"
            i += 1

        # Создаем дубликат с уникальным именем
        dup_mat = mat.copy()
        dup_mat.name = new_name
        context.object.active_material = dup_mat

        self.report({'INFO'}, f"Material '{mat.name}' duplicated as '{dup_mat.name}'")
        return {'FINISHED'}



# Operator to show a preview of the material
def is_material_manager_previewable_material(material):
    return material is not None and getattr(material, "name", "") != "Dots Stroke"


def notify_material_manager_materials_changed(context, materials=(), force_preview_refresh=False):
    global material_manager_display_sync_signature

    active_context = context or bpy.context
    changed_materials = [material for material in (materials or ()) if material is not None]

    # Force a fresh list snapshot even if an older timer stored a matching signature.
    material_manager_display_sync_signature = None
    request_material_manager_display_sync(active_context)

    for material in changed_materials:
        preview_key = get_material_manager_preview_icon_key(material)
        if preview_key is not None:
            material_manager_preview_missing_icon_repair_attempted.discard(preview_key)
            material_manager_preview_signature_checked_at.pop(preview_key, None)

        if force_preview_refresh and is_material_manager_previewable_material(material):
            enqueue_material_manager_preview_refresh(
                active_context,
                material,
                force_native_refresh=True,
                debounce_seconds=0.0,
            )

    redraw_material_manager_areas(active_context, include_view3d=True, view3d_ui_only=True)
    return len(changed_materials)


def get_material_manager_preview_material_from_display_collection(scene, collection_name, index_name):
    if scene is None or not hasattr(scene, collection_name):
        return None

    display_items = getattr(scene, collection_name)
    display_index = getattr(scene, index_name, -1)
    if not (0 <= display_index < len(display_items)):
        return None

    item = display_items[display_index]
    material_index = getattr(item, "material_index", -1)
    if not (0 <= material_index < len(bpy.data.materials)):
        return None

    material = bpy.data.materials[material_index]
    if is_material_manager_previewable_material(material):
        return material

    return None


def get_material_manager_preview_material(context):
    scene = getattr(context, "scene", None)
    if scene is not None:
        for collection_name, index_name in (
            ("bammm_material_display_items", "bammm_material_display_index"),
            ("bammm_recent_material_display_items", "bammm_recent_material_display_index"),
            ("bammm_selected_material_display_items", "bammm_selected_material_display_index"),
        ):
            preview_material = get_material_manager_preview_material_from_display_collection(
                scene,
                collection_name,
                index_name,
            )
            if preview_material is not None:
                return preview_material

        material_index = getattr(scene, "materials_index", -1)
        if 0 <= material_index < len(bpy.data.materials):
            preview_material = bpy.data.materials[material_index]
            if is_material_manager_previewable_material(preview_material):
                return preview_material

    active_object = getattr(context, "active_object", None)
    active_material = getattr(active_object, "active_material", None)
    if is_material_manager_previewable_material(active_material):
        return active_material

    for material in bpy.data.materials:
        if is_material_manager_previewable_material(material):
            return material

    return None


def get_material_manager_row_preview_icon_id(context, material):
    if material is None:
        return 0

    preview_key = track_visible_material_manager_preview(context, material)

    preview = None
    try:
        preview = getattr(material, "preview", None)
        icon_id = int(getattr(preview, "icon_id", 0) or 0)
    except Exception:
        icon_id = 0

    if icon_id and is_material_manager_native_icon_preview(preview):
        material_manager_preview_icon_pending.pop(preview_key, None)
        check_material_manager_preview_signature(context, material)
        return icon_id

    check_material_manager_preview_signature(context, material)
    request_material_manager_missing_icon_repair(context, material, preview_key, preview, icon_id)
    return 0


def ensure_material_manager_preview(context, material):
    if material is None:
        return False

    preview = getattr(material, "preview", None)
    return preview is not None


def draw_material_manager_preview(layout, context, material):
    if material is None:
        layout.label(text="No preview available.")
        return

    if ensure_material_manager_preview(context, material) and getattr(material, "preview", None):
        layout.template_preview(material, show_buttons=False)
    else:
        layout.label(text="Preview is rendering.")


class BAMMM_OT_ShowPreview(bpy.types.Operator):
    bl_idname = "material.show_preview"
    bl_label = "Show Material Preview"
    bl_description = "Show a preview of the material"

    mat_name: bpy.props.StringProperty()

    def execute(self, context):
        return {'FINISHED'}

    def invoke(self, context, event):
        mat = bpy.data.materials.get(self.mat_name)
        if mat:
            ensure_material_manager_preview(context, mat)
            wm = context.window_manager
            return wm.invoke_popup(self, width=250)
        else:
            self.report({'WARNING'}, "Material not found.")
            return {'CANCELLED'}

    def draw(self, context):
        layout = self.layout
        mat = bpy.data.materials.get(self.mat_name)

        draw_material_manager_preview(layout, context, mat)

# Additional function to check if the material is assigned to selected elements in Edit Mode
def is_material_assigned_to_selected(obj, mat_name):
    if obj.type == 'MESH' and obj.mode == 'EDIT':
        bm = bmesh.from_edit_mesh(obj.data)
        mat_index = None
        # Find the material index
        for i, mat in enumerate(obj.material_slots):
            if mat.material and mat.material.name == mat_name:
                mat_index = i
                break
        if mat_index is None:
            return False
        
        # Depending on the selection mode, check faces, edges, or vertices
        if bpy.context.tool_settings.mesh_select_mode[2]:  # Face select mode
            return any(face.select for face in bm.faces if face.material_index == mat_index)
        elif bpy.context.tool_settings.mesh_select_mode[1]:  # Edge select mode
            return any(edge.select for edge in bm.edges if any(face.material_index == mat_index for face in edge.link_faces))
        elif bpy.context.tool_settings.mesh_select_mode[0]:  # Vertex select mode
            return any(vert.select for vert in bm.verts if any(face.material_index == mat_index for face in vert.link_faces))
    return False


def get_uv_island_faces(obj, face_index):
    """
    Возвращает множество индексов фейсов, принадлежащих тому же UV-острову,
    что и face_index, исходя из активного UV-канала объекта (obj).
    Если UV-канала нет или у объекта нет mesh-полигонов, вернёт пустое множество.
    """
    mesh = obj.data
    uv_layer = mesh.uv_layers.active
    if not uv_layer or not mesh.polygons:
        return set()

    def round_uv(uv, prec=6):
        return (round(uv[0], prec), round(uv[1], prec))

    # Собираем, какие UV-координаты принадлежат каждому фейсу, 
    # и строим "обратный" словарь uv список индексов фейсов
    polygon_uvs = []
    uv2faces = defaultdict(set)

    for i, poly in enumerate(mesh.polygons):
        face_uv_set = set()
        for loop_idx in poly.loop_indices:
            uv = round_uv(uv_layer.data[loop_idx].uv)
            face_uv_set.add(uv)

        polygon_uvs.append(face_uv_set)

        for uv in face_uv_set:
            uv2faces[uv].add(i)

    # BFS/DFS по связанным фейсам
    visited = set()
    to_visit = deque([face_index])

    while to_visit:
        f_i = to_visit.pop()
        if f_i in visited:
            continue
        visited.add(f_i)
        # Все UV текущего фейса
        for uv in polygon_uvs[f_i]:
            neighbor_faces = uv2faces[uv]
            for nf in neighbor_faces:
                if nf not in visited:
                    to_visit.append(nf)

    return visited


def get_uv_island_faces(obj, face_index):
    """
    Returns a set of polygon indices that belong to the same UV island as
    face_index on the object's active UV layer.
    """
    mesh = obj.data
    uv_layer = mesh.uv_layers.active
    if not uv_layer or not mesh.polygons:
        return set()

    now = time.monotonic()
    prune_uv_island_cache(now)

    cache_key = (
        mesh.as_pointer(),
        getattr(uv_layer, "name", ""),
        len(mesh.polygons),
        len(mesh.loops),
        len(uv_layer.data),
    )
    cache_entry = uv_island_cache.get(cache_key)
    if cache_entry is None:
        try:
            face_to_island = build_uv_island_face_map(mesh)
        except Exception:
            face_to_island = {}

        if len(uv_island_cache) > 12:
            uv_island_cache.clear()

        cache_entry = {
            "face_to_island": face_to_island,
            "expires_at": now + UV_ISLAND_CACHE_TTL,
        }
        uv_island_cache[cache_key] = cache_entry
    else:
        cache_entry["expires_at"] = now + UV_ISLAND_CACHE_TTL

    island_faces = cache_entry["face_to_island"].get(face_index)
    if island_faces:
        return set(island_faces)

    return {face_index}


def get_material_apply_mode(shift_pressed=False, ctrl_pressed=False, alt_pressed=False):
    if shift_pressed:
        return 'REPLACE_ALL'
    if ctrl_pressed:
        return 'UV_ISLAND'
    if alt_pressed:
        return 'SINGLE_FACE'
    return 'REPLACE_SLOT'


def raycast_original_mesh_target(context, coord):
    region = getattr(context, "region", None)
    space_data = getattr(context, "space_data", None)
    region_data = getattr(space_data, "region_3d", None)
    if region is None or region_data is None:
        return None, -1

    ray_direction_world = region_2d_to_vector_3d(region, region_data, coord)
    ray_origin_world = region_2d_to_origin_3d(region, region_data, coord)
    if ray_direction_world.length_squared == 0.0:
        return None, -1
    ray_direction_world.normalize()

    visible_objects = getattr(context, "visible_objects", None)
    if visible_objects is None:
        visible_objects = context.view_layer.objects

    closest_obj = None
    closest_face_index = -1
    closest_distance = float("inf")

    for obj in visible_objects:
        if obj is None or obj.type != 'MESH':
            continue

        try:
            if not obj.visible_get(view_layer=context.view_layer):
                continue
        except Exception:
            pass

        mesh = getattr(obj, "data", None)
        if mesh is None or len(mesh.vertices) == 0 or len(mesh.polygons) == 0:
            continue

        try:
            matrix_inverse = obj.matrix_world.inverted_safe()
            ray_origin_local = matrix_inverse @ ray_origin_world
            ray_direction_local = matrix_inverse.to_3x3() @ ray_direction_world
            if ray_direction_local.length_squared == 0.0:
                continue
            ray_direction_local.normalize()

            vertices = [vertex.co.copy() for vertex in mesh.vertices]
            polygons = [polygon.vertices[:] for polygon in mesh.polygons]
            bvh_tree = BVHTree.FromPolygons(vertices, polygons, all_triangles=False)
            if bvh_tree is None:
                continue

            hit_location_local, _hit_normal_local, face_index, _distance_local = bvh_tree.ray_cast(
                ray_origin_local,
                ray_direction_local,
                1.0e12,
            )
        except Exception:
            continue

        if hit_location_local is None or face_index is None or face_index < 0:
            continue

        hit_location_world = obj.matrix_world @ hit_location_local
        world_distance = (hit_location_world - ray_origin_world).length
        if world_distance < closest_distance:
            closest_distance = world_distance
            closest_obj = obj
            closest_face_index = int(face_index)

    return closest_obj, closest_face_index


def apply_material_to_mesh_target(context, obj, face_index, material, shift_pressed=False, ctrl_pressed=False, alt_pressed=False):
    if obj is None or obj.type != 'MESH':
        return False, "No valid mesh-object selected."

    if material is None:
        return False, "Material not found."

    apply_mode = get_material_apply_mode(
        shift_pressed=shift_pressed,
        ctrl_pressed=ctrl_pressed,
        alt_pressed=alt_pressed,
    )

    if apply_mode != 'REPLACE_ALL':
        if face_index < 0 or face_index >= len(obj.data.polygons):
            return False, "No valid face detected on the original mesh."

    if apply_mode == 'REPLACE_ALL':
        obj.data.materials.clear()
        obj.data.materials.append(material)
        obj.active_material_index = 0
        redraw_material_manager_areas(context)
        return True, f"[BAM] '{material.name}' replaced all slots on '{obj.name}'."

    if apply_mode == 'UV_ISLAND':
        uv_island_faces = get_uv_island_faces(obj, face_index)
        if not uv_island_faces:
            return False, "No UVs for apply material, try another mode."

        new_slot_index = len(obj.material_slots)
        obj.data.materials.append(material)
        for island_face_index in uv_island_faces:
            obj.data.polygons[island_face_index].material_index = new_slot_index

        redraw_material_manager_areas(context)
        return True, (
            f"[BAM] Material '{material.name}' applied to UV island "
            f"({len(uv_island_faces)} faces) on '{obj.name}'."
        )

    if apply_mode == 'SINGLE_FACE':
        new_slot_index = len(obj.material_slots)
        obj.data.materials.append(material)
        obj.data.polygons[face_index].material_index = new_slot_index
        redraw_material_manager_areas(context)
        return True, (
            f"[BAM] Material '{material.name}' applied only to face {face_index} "
            f"(new slot {new_slot_index}) on '{obj.name}'."
        )

    if not obj.material_slots:
        obj.data.materials.append(material)
        obj.active_material_index = 0
        redraw_material_manager_areas(context)
        return True, f"[BAM] Material '{material.name}' added as the first slot on '{obj.name}'."

    face = obj.data.polygons[face_index]
    material_slot_index = face.material_index
    if 0 <= material_slot_index < len(obj.material_slots):
        obj.material_slots[material_slot_index].material = material
        redraw_material_manager_areas(context)
        return True, f"[BAM] '{material.name}' replaced in slot {material_slot_index} on '{obj.name}'."

    obj.data.materials.append(material)
    new_slot_index = len(obj.material_slots) - 1
    face.material_index = new_slot_index
    redraw_material_manager_areas(context)
    return True, f"[BAM] '{material.name}' added as new slot {new_slot_index} on '{obj.name}'."


class BAMMM_OT_PipetteApplyMaterial(bpy.types.Operator):
    #Применить материал с использованием пипетки
    bl_idname = "material.pipette_apply_material"
    bl_label = "Apply Material via Pipette"
    bl_description = (
        "MODE:[Click] - replace the face/slot material.\n"
        "MODE:[Click+Shift] - replace all materials on the object.\n"
        "MODE:[Click+Ctrl] - apply the material to the entire UV island.\n"
        "MODE:[Click+Alt] - apply the material to only one face.\n"
        "Use it only in Object Mode!"
    )
    bl_options = {'REGISTER', 'UNDO'}

    mat_name: bpy.props.StringProperty()

    def invoke(self, context, event):
        # Запрет на использование в Edit Mode
        obj = context.active_object
        if obj and obj.mode == 'EDIT':
            self.report({'WARNING'}, "Pipette not supported in Edit Mode. Switch to Object Mode first.")
            return {'CANCELLED'}

        # Инициируем модальные переменные
        context.window_manager.modal_handler_add(self)
        self.shift_pressed = event.shift
        self.ctrl_pressed = event.ctrl
        self.alt_pressed = event.alt

        self.report(
            {'INFO'},
            f"[BAM] Pipette mode activated for '{self.mat_name}'. (Shift={self.shift_pressed}, "
            f"Ctrl={self.ctrl_pressed}, Alt={self.alt_pressed})"
        )
        bpy.context.window.cursor_set("EYEDROPPER")
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            region = context.region
            region_data = context.space_data.region_3d
            coord = (event.mouse_region_x, event.mouse_region_y)

            view_vector = region_2d_to_vector_3d(region, region_data, coord)
            view_origin = region_2d_to_origin_3d(region, region_data, coord)
            depsgraph = context.evaluated_depsgraph_get()

            # Raycast
            result, location, normal, face_index, obj, matrix = context.scene.ray_cast(
                depsgraph, view_origin, view_vector
            )

            # Проверки на объект/материал
            obj = obj if (obj and obj.type == 'MESH') else None

            mat = bpy.data.materials.get(self.mat_name)
            if not mat:
                self.report({'WARNING'}, f"Material '{self.mat_name}' not found.")
                return {'CANCELLED'}

            obj, face_index = raycast_original_mesh_target(context, coord)
            obj = obj if (obj and obj.type == 'MESH') else None

            success, message = apply_material_to_mesh_target(
                context,
                obj,
                face_index,
                mat,
                shift_pressed=self.shift_pressed,
                ctrl_pressed=self.ctrl_pressed,
                alt_pressed=self.alt_pressed,
            )
            if not success:
                self.report({'WARNING'}, message)
                return {'CANCELLED'}

            BAM_MaterialManagerCustom_M.remember_overlay_recent_material(context, mat)
            self.report({'INFO'}, message)
            return {'FINISHED'}

            # (MODES LOGIC)
            if self.shift_pressed:
                # 2) SHIFT: заменить все материалы у объекта
                obj.data.materials.clear()
                obj.data.materials.append(mat)
                obj.active_material_index = 0
                self.report(
                    {'INFO'},
                    f"[BAM] '{self.mat_name}' replaced all slots on '{obj.name}'."
                )

            elif self.ctrl_pressed:
                # 3) CTRL: заменить материал во всём UV-острове
                uv_island_faces = get_uv_island_faces(obj, face_index)
                if not uv_island_faces:
                    self.report({'WARNING'}, "No UVs for apply material, try another mode.")
                    return {'CANCELLED'}

                # Создаём новый слот под этот материал (чтобы не затирать старые слоты у других фейсов)
                new_slot_index = len(obj.material_slots)
                obj.data.materials.append(mat)

                # Назначаем всем фейсам острова этот новый индекс
                for f_idx in uv_island_faces:
                    face = obj.data.polygons[f_idx]
                    face.material_index = new_slot_index

                self.report(
                    {'INFO'},
                    f"[BAM] Material '{self.mat_name}' applied to UV island ({len(uv_island_faces)} faces) on '{obj.name}'."
                )

            elif self.alt_pressed:
                # 4) ALT: применить материал ТОЛЬКО к одному фейсу
                # Создаём новый слот
                new_slot_index = len(obj.material_slots)
                obj.data.materials.append(mat)

                # Назначаем этот слот только к кликнутому фейсу
                face = obj.data.polygons[face_index]
                face.material_index = new_slot_index

                self.report(
                    {'INFO'},
                    f"[BAM] Material '{self.mat_name}' applied only to face {face_index} "
                    f"(new slot {new_slot_index}) on '{obj.name}'."
                )

            else:
                # 1) Без Shift/Ctrl/Alt: заменить материал в слоте, соответствующем кликнутому фейсу
                if not obj.material_slots:
                    # Если слотов нет, создаём первый
                    obj.data.materials.append(mat)
                    obj.active_material_index = 0
                    self.report(
                        {'INFO'},
                        f"[BAM] Material '{self.mat_name}' added as the first slot on '{obj.name}'."
                    )
                else:
                    # Заменяем материал в уже существующем слоте
                    face = obj.data.polygons[face_index]
                    mat_index = face.material_index
                    if 0 <= mat_index < len(obj.material_slots):
                        obj.material_slots[mat_index].material = mat
                        self.report(
                            {'INFO'},
                            f"[BAM] '{self.mat_name}' replaced in slot {mat_index} on '{obj.name}'."
                        )
                    else:
                        # Если индекс фейса > кол-ва слотов, добавим новый
                        obj.data.materials.append(mat)
                        new_slot_index = len(obj.material_slots) - 1
                        face.material_index = new_slot_index
                        self.report(
                            {'INFO'},
                            f"[BAM] '{self.mat_name}' added as new slot {new_slot_index} on '{obj.name}'."
                        )

            return {'FINISHED'}

        elif event.type in {'RIGHTMOUSE', 'ESC'}:
            self.report({'INFO'}, "Pipette mode cancelled.")
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}



class BAMMM_MaterialDisplayItem(bpy.types.PropertyGroup):
    item_type: bpy.props.StringProperty(default="MATERIAL")
    section: bpy.props.StringProperty(default="MAIN")
    mat_name: bpy.props.StringProperty()
    material_index: bpy.props.IntProperty(default=-1)
    display_index: bpy.props.IntProperty(default=0)


def draw_material_manager_material_row(context, layout, mat, index, display_index=None, inline_advanced=False):
    obj = context.active_object
    is_assigned_in_edit_mode = False
    display_index = index + 1 if display_index is None else display_index

    if obj and obj.mode == 'EDIT':
        is_assigned_in_edit_mode = is_material_assigned_to_selected(obj, mat.name)

    selected_objects = [obj for obj in context.selected_objects if obj.type == 'MESH']
    is_assigned = any(mat.name in material_presence_cache.get(obj.name, set())
                      for obj in selected_objects)

    row = layout.row(align=True)
    row.context_pointer_set("bam_material_manager_context_material", mat)

    if is_assigned_in_edit_mode:
        btn = row.operator("material.assign_to_selected",
                           text=str(display_index) + ".",
                           icon='KEYTYPE_MOVING_HOLD_VEC')
    elif is_assigned:
        btn = row.operator("material.assign_to_selected",
                           text=str(display_index) + ".",
                           icon='HANDLETYPE_FREE_VEC')
    else:
        btn = row.operator("material.assign_to_selected",
                           text=str(display_index) + ".")

    btn.mat_name = mat.name
    subnum = row.row()

    if context.scene.show_material_object_count:
        object_count = sum(mat.name in assigned_materials
                           for assigned_materials in material_presence_cache.values())

        btn = row.operator("material.assign_to_selected",
                           text=f"[{object_count}]")
        btn.mat_name = mat.name

        icon_id = get_material_manager_row_preview_icon_id(context, mat)

        if icon_id:
            btn = row.operator("material.assign_to_selected", text="", icon_value=icon_id)
        else:
            btn = row.operator("material.assign_to_selected", text="", icon='MATERIAL')
        btn.mat_name = mat.name

        pipette_btn = row.operator("material.pipette_apply_material",
                                   text="", icon='EYEDROPPER')
        pipette_btn.mat_name = mat.name

    else:
        icon_id = get_material_manager_row_preview_icon_id(context, mat)

        if icon_id:
            btn = row.operator("material.assign_to_selected", text="", icon_value=icon_id)
        else:
            btn = row.operator("material.assign_to_selected", text="", icon='MATERIAL')
        btn.mat_name = mat.name

        pipette_btn = row.operator("material.pipette_apply_material",
                                   text="", icon='EYEDROPPER')
        pipette_btn.mat_name = mat.name

    if mat.name == "Dots Stroke":
        row.enabled = False

    sub = row.row()
    sub.scale_x = 7
    sub.context_pointer_set("bam_material_manager_context_material", mat)
    sub.prop(mat, "name", text="", emboss=False)

    if context.scene.bammm_show_fake_user_toggle:
        icon = 'FAKE_USER_ON' if mat.use_fake_user else 'FAKE_USER_OFF'
        op = row.operator("material.toggle_fake_user", text="", icon=icon, emboss=True)
        op.mat_name = mat.name

    advanced_row = row if inline_advanced else layout.row(align=True)
    advanced_row.context_pointer_set("bam_material_manager_context_material", mat)
    if context.scene.show_advanced_buttons:
        sel_btn = advanced_row.operator("material.select_by_material", text="", icon='FACE_MAPS')
        sel_btn.mat_name = mat.name

        select_material_btn = advanced_row.operator("material.select_material", text="", icon='VIS_SEL_11')
        select_material_btn.mat_name = mat.name

        replace_mat_btn = advanced_row.operator("material.replace_material", text="", icon='OVERLAY')
        replace_mat_btn.mat_name = mat.name

        advanced_row.operator("material.switch_to_shader_editor", text="", icon='NODE_MATERIAL').mat_name = mat.name


# UL List NODE_MATERIAL
class BAMMM_UL_list(bpy.types.UIList):

    def filter_items(self, context, data, propname):
        update_material_presence_cache(context)  # вызываем тут кэш один раз для списка
        self._display_index_map = get_material_display_index_map()
        items = getattr(data, propname)
        flt_flags = [self.bitflag_filter_item] * len(items)

        filter_name = self.filter_name.lower()
        if filter_name:
            for i, item in enumerate(items):
                if not self.bitflag_filter_item & flt_flags[i]:
                    continue
                if filter_name not in item.name.lower():
                    flt_flags[i] &= ~self.bitflag_filter_item

        return flt_flags, []

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        mat = item
        display_index = getattr(self, "_display_index_map", {}).get(mat.name, index + 1)
        draw_material_manager_material_row(context, layout, mat, index, display_index)


def get_filtered_material_manager_recent_materials(context, filter_name=""):
    recent_materials = get_material_manager_recent_materials(context)
    filter_text = (filter_name or "").lower()
    if not filter_text:
        return recent_materials

    return [
        (material_index, material)
        for material_index, material in recent_materials
        if material is not None and filter_text in material.name.lower()
    ]


def get_filtered_material_manager_selected_materials(context, filter_name=""):
    selected_materials = get_material_manager_selected_materials(context)
    filter_text = (filter_name or "").lower()
    if not filter_text:
        return selected_materials

    return [
        (material_index, material)
        for material_index, material in selected_materials
        if material is not None and filter_text in material.name.lower()
    ]


def draw_material_manager_recent_block(context, layout, filter_name=""):
    scn = context.scene
    recent_materials = get_filtered_material_manager_recent_materials(context, filter_name)

    header_row = layout.row(align=True)
    header_row.prop(scn, "bammm_material_manager_recent_collapsed",
                    icon="TRIA_RIGHT" if scn.bammm_material_manager_recent_collapsed else "TRIA_DOWN",
                    icon_only=True,
                    emboss=False)
    header_row.label(text=f"Recent M [{len(recent_materials)}]")

    if scn.bammm_material_manager_recent_collapsed:
        return


def draw_material_manager_selected_block(context, layout, filter_name=""):
    scn = context.scene
    selected_materials = get_filtered_material_manager_selected_materials(context, filter_name)

    header_row = layout.row(align=True)
    header_row.prop(scn, "bammm_material_manager_selected_collapsed",
                    icon="TRIA_RIGHT" if scn.bammm_material_manager_selected_collapsed else "TRIA_DOWN",
                    icon_only=True,
                    emboss=False)
    header_row.label(text=f"Selected M [{len(selected_materials)}]")

    if scn.bammm_material_manager_selected_collapsed:
        return


class BAMMM_UL_material_display_list(bpy.types.UIList):
    bl_idname = "BAMMM_UL_material_display_list"

    def filter_items(self, context, data, propname):
        update_material_presence_cache(context)
        items = getattr(data, propname)
        flt_flags = [self.bitflag_filter_item] * len(items)

        filter_name = self.filter_name.lower()
        if filter_name:
            for i, item in enumerate(items):
                material = bpy.data.materials[item.material_index] if 0 <= item.material_index < len(bpy.data.materials) else None
                if material is None or filter_name not in material.name.lower():
                    flt_flags[i] &= ~self.bitflag_filter_item

        return flt_flags, []

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        material = bpy.data.materials[item.material_index] if 0 <= item.material_index < len(bpy.data.materials) else None
        if material is None:
            layout.label(text="Missing material", icon='ERROR')
            return

        draw_material_manager_material_row(context, layout, material, item.material_index, item.display_index)


def get_selected_material_count():
    selected_objects = bpy.context.selected_objects
    material_names = set()

    for obj in selected_objects:
        if obj.type == 'MESH':
            for mat_slot in obj.material_slots:
                if mat_slot.material:
                    material_names.add(mat_slot.material.name)

    return len(material_names)


def get_material_display_index_map():
    return {
        material.name: display_index
        for display_index, material in enumerate(
            bpy.data.materials,
            start=1,
        )
    }


def get_scene_material_count():
    return len(bpy.data.materials)

def get_selected_materials(context):
    selected_materials = set()
    for obj in context.selected_objects:
        if obj.type == 'MESH':
            for slot in obj.material_slots:
                if slot.material:
                    selected_materials.add(slot.material)
    return selected_materials

class BAMMM_OT_ToggleFakeUser(bpy.types.Operator):
    bl_idname = "material.toggle_fake_user"
    bl_label = "Toggle Fake User"
    bl_description = "Toggle fake user for this material"
    bl_options = {'REGISTER', 'UNDO'}

    mat_name: bpy.props.StringProperty()

    def execute(self, context):
        mat = bpy.data.materials.get(self.mat_name)
        if mat:
            mat.use_fake_user = not mat.use_fake_user
            return {'FINISHED'}
        else:
            self.report({'WARNING'}, "Material not found.")
            return {'CANCELLED'}





class BAMMM_UL_selected_list(bpy.types.UIList):

    def filter_items(self, context, data, propname):
        update_material_presence_cache(context)  # вызываем тут кэш один раз для списка
        self._display_index_map = get_material_display_index_map()
        items = getattr(data, propname)
        flt_flags = []

        selected_objects = context.selected_objects
        selected_materials = set()
        for obj in selected_objects:
            if obj.type == 'MESH':
                for slot in obj.material_slots:
                    if slot.material:
                        selected_materials.add(slot.material.name)

        for item in items:
            # Отображаем только материалы, которые присутствуют на выбранных объектах
            if item.name in selected_materials:
                flt_flags.append(self.bitflag_filter_item)
            else:
                flt_flags.append(0)

        return flt_flags, []

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):

        mat = item
        obj = context.active_object
        display_index = getattr(self, "_display_index_map", {}).get(mat.name, index + 1)

        # Проверяем, назначен ли материал в режиме редактирования
        is_assigned_in_edit_mode = False
        if obj and obj.mode == 'EDIT':
            is_assigned_in_edit_mode = is_material_assigned_to_selected(obj, mat.name)

        # Проверяем, назначен ли материал на какие-либо из выбранных объектов
        selected_objects = [obj for obj in context.selected_objects if obj.type == 'MESH']
        is_assigned = any(mat.name in material_presence_cache.get(obj.name, set())
                          for obj in selected_objects)

        row = layout.row(align=True)

        # Кнопка с номером в списке и "иконкой статуса" (зависит от того, назначен ли материал)
        if is_assigned_in_edit_mode:
            btn = row.operator("material.assign_to_selected",
                               text=str(display_index) + ".",
                               icon='KEYTYPE_MOVING_HOLD_VEC')
        elif is_assigned:
            btn = row.operator("material.assign_to_selected",
                               text=str(display_index) + ".",
                               icon='HANDLETYPE_FREE_VEC')
        else:
            btn = row.operator("material.assign_to_selected",
                               text=str(display_index) + ".")

        btn.mat_name = mat.name

        # Ещё одна проверка (из исходного кода):
        is_assigned = any(check_material_assigned(obj, mat.name)
                          for obj in context.selected_objects if obj.type == 'MESH')

        subnum = row.row()

        # Показать количество объектов, на которых назначен материал
        if context.scene.show_material_object_count:
            object_count = sum(mat.name in assigned_materials
                               for assigned_materials in material_presence_cache.values())

            # Кнопка с количеством
            btn = row.operator("material.assign_to_selected", text=f"[{object_count}]")
            btn.mat_name = mat.name

            # --- ВСТРОЕННОЕ ПРЕВЬЮ МАТЕРИАЛА ---
            
            # Безопасно получаем превью
            icon_id = get_material_manager_row_preview_icon_id(context, mat)

            if icon_id:
                btn = row.operator("material.assign_to_selected", text="", icon_value=icon_id)
            else:
                btn = row.operator("material.assign_to_selected", text="", icon='MATERIAL')
            btn.mat_name = mat.name


            # Кнопка пипетки
            pipette_btn = row.operator("material.pipette_apply_material", text="", icon='EYEDROPPER')
            pipette_btn.mat_name = mat.name

        else:

            # Безопасно получаем превью
            icon_id = get_material_manager_row_preview_icon_id(context, mat)

            if icon_id:
                btn = row.operator("material.assign_to_selected", text="", icon_value=icon_id)
            else:
                btn = row.operator("material.assign_to_selected", text="", icon='MATERIAL')
            btn.mat_name = mat.name


            # Кнопка пипетки
            pipette_btn = row.operator("material.pipette_apply_material", text="", icon='EYEDROPPER')
            pipette_btn.mat_name = mat.name

        # Отключаем строку, если это специальный материал
        if mat.name == "Dots Stroke":
            row.enabled = False

        # Поле для редактирования имени материала
        sub = row.row()
        sub.scale_x = 7
        sub.prop(mat, "name", text="", emboss=False)

        # Ещё одна строка под "расширенные" кнопки
        row = layout.row(align=True)

        if context.scene.show_advanced_buttons:
            sel_btn = row.operator("material.select_by_material", text="", icon='FACE_MAPS')
            sel_btn.mat_name = mat.name

            select_material_btn = row.operator("material.select_material", text="", icon='VIS_SEL_11')
            select_material_btn.mat_name = mat.name

            replace_mat_btn = row.operator("material.replace_material", text="", icon='OVERLAY')
            replace_mat_btn.mat_name = mat.name

        # Кнопка переключения на Shader Editor
        row.operator("material.switch_to_shader_editor", text="", icon='NODE_MATERIAL').mat_name = mat.name

class BAMMM_OT_SwitchToShaderEditor(bpy.types.Operator):
    bl_idname = "material.switch_to_shader_editor"
    bl_label = "Switch to Shader Editor"
    bl_description = "Switch to the Shader Editor and display the selected material"
    bl_options = {'REGISTER', 'UNDO'}

    mat_name: bpy.props.StringProperty()

    def execute(self, context):
        mat = bpy.data.materials.get(self.mat_name)
        if not mat:
            self.report({'ERROR'}, "Material not found.")
            return {'CANCELLED'}

        try:
            if not mat.use_nodes:
                mat.use_nodes = True
            ensure_shader_editor_material_host(context, mat)
        except Exception as exc:
            self.report({'ERROR'}, f"Failed to prepare shader editor material host: {exc}")
            return {'CANCELLED'}

        if mat.node_tree is None:
            self.report({'ERROR'}, "Material has no node tree.")
            return {'CANCELLED'}

        for area in context.screen.areas:
            if area.type == 'NODE_EDITOR':
                space = area.spaces.active
                space.tree_type = 'ShaderNodeTree'
                if hasattr(space, "shader_type"):
                    try:
                        space.shader_type = 'OBJECT'
                    except Exception:
                        pass
                space.node_tree = mat.node_tree
                area.tag_redraw()
                break
        else:
            self.report({'WARNING'}, "No Shader Editor found. Please open a Shader Editor window.")
            return {'CANCELLED'}

        return {'FINISHED'}


# Updating the cache when the context changes, e.g. selecting another object
class BAMMM_OT_UpdCache(bpy.types.Operator):
    """Updates the material presence cache based on scene changes"""
    bl_idname = "scene.update_material_presence_cache"
    bl_label = "Update Material Cache"

    @classmethod
    def poll(cls, context):
        return True

    def execute(self, context):
        update_material_presence_cache(context)
        # Trigger UI refresh if necessary
        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()
        return {'FINISHED'}
    
class BAMMM_OT_ReplaceMaterial(bpy.types.Operator):
    bl_idname = "material.replace_material"
    bl_label = "Replace Material"
    bl_description = (
        "Replace selected material with another one in all objects\n"
        "Hold Shift for replace only on selected objects"
    )
    bl_options = {'REGISTER', 'UNDO'}

    mat_name: bpy.props.StringProperty()
    target_mat_name: bpy.props.StringProperty()
    selected_only: bpy.props.BoolProperty(default=False)

    def invoke(self, context, event):
        self.selected_only = bool(getattr(event, "shift", False))
        return context.window_manager.invoke_props_dialog(self, width=300)

    def execute(self, context):
        source_mat = bpy.data.materials.get(self.mat_name)
        target_mat = bpy.data.materials.get(self.target_mat_name)

        if not source_mat or not target_mat:
            self.report({'ERROR'}, "Materials not found.")
            return {'CANCELLED'}

        replaced_any = False
        objects = context.selected_objects if self.selected_only else bpy.data.objects
        for obj in objects:
            if obj.type == 'MESH':
                for slot in obj.material_slots:
                    if slot.material == source_mat:
                        slot.material = target_mat
                        replaced_any = True

        if replaced_any:
            BAM_MaterialManagerCustom_M.remember_overlay_recent_material(context, target_mat)

        return {'FINISHED'}

    def draw(self, context):
        layout = self.layout

        scope_text = "Scope: Selected objects only" if self.selected_only else "Scope: Entire scene"
        layout.label(text=scope_text)
        layout.label(text="Replace with:")

        # A dropdown list to select the target material
        layout.prop_search(self, "target_mat_name", bpy.data, "materials", text="Target Mat")


class BAMMM_MT_ReplaceMenu(bpy.types.Menu):
    bl_label = "Replace Material"

    mat_name: bpy.props.StringProperty()

    def draw(self, context):
        layout = self.layout
        replace_op = layout.operator("material.replace_material")
        replace_op.mat_name = self.mat_name


def get_material_manager_context_menu_material(context):
    context_material = getattr(context, "bam_material_manager_context_material", None)
    if isinstance(context_material, bpy.types.Material):
        return context_material

    button_operator = getattr(context, "button_operator", None)
    if button_operator is not None:
        operator_bl_idname = getattr(button_operator, "bl_idname", "")
        operator_identifier = getattr(getattr(button_operator, "rna_type", None), "identifier", "")
        if (
            operator_bl_idname in MATERIAL_MANAGER_CONTEXT_MENU_OPERATOR_IDNAMES
            or operator_identifier in MATERIAL_MANAGER_CONTEXT_MENU_OPERATOR_RNA_IDENTIFIERS
        ):
            mat_name = getattr(button_operator, "mat_name", "")
            material = find_material_manager_material(mat_name)
            if material is not None:
                return material

    button_pointer = getattr(context, "button_pointer", None)
    if isinstance(button_pointer, bpy.types.Material):
        return button_pointer

    return None


def draw_material_manager_button_context_menu(self, context):
    material = get_material_manager_context_menu_material(context)
    if material is None:
        return

    layout = self.layout
    layout.separator()
    refresh_op = layout.operator(
        "material.refresh_material_preview",
        text="Refresh Thumbnail",
        icon='FILE_REFRESH',
    )
    refresh_op.mat_name = material.name
    refresh_op.library_filepath = get_material_manager_material_library_filepath(material, normalize=False)


def register_material_manager_button_context_menu():
    global material_manager_button_context_menu_registered

    if material_manager_button_context_menu_registered:
        return

    try:
        bpy.types.UI_MT_button_context_menu.append(draw_material_manager_button_context_menu)
        material_manager_button_context_menu_registered = True
    except Exception as exc:
        print(f"[BAM] Failed to register Material Manager context menu: {exc}")


def unregister_material_manager_button_context_menu():
    global material_manager_button_context_menu_registered

    if not material_manager_button_context_menu_registered:
        return

    try:
        bpy.types.UI_MT_button_context_menu.remove(draw_material_manager_button_context_menu)
    except Exception as exc:
        print(f"[BAM] Failed to unregister Material Manager context menu: {exc}")
    material_manager_button_context_menu_registered = False


class BAMMM_OT_RefreshMaterialPreview(bpy.types.Operator):
    bl_idname = "material.refresh_material_preview"
    bl_label = "Refresh Thumbnail"
    bl_description = "Force refresh this material thumbnail in the Material Manager"

    mat_name: bpy.props.StringProperty(name="Material Name", default="")
    library_filepath: bpy.props.StringProperty(name="Library Filepath", default="")

    def execute(self, context):
        material = find_material_manager_material(self.mat_name, self.library_filepath)
        if material is None:
            self.report({'WARNING'}, "Material not found.")
            return {'CANCELLED'}

        if refresh_material_manager_material_preview(context, material):
            self.report({'INFO'}, f"Queued thumbnail refresh for '{material.name}'.")
            return {'FINISHED'}

        self.report({'WARNING'}, "Unable to queue thumbnail refresh.")
        return {'CANCELLED'}


# Assign material to the selected object(s), faces
class BAMMM_OT_AssignToSelected(bpy.types.Operator):
    bl_idname = "material.assign_to_selected"
    bl_label = "Assign Material to Selection"
    bl_description = "[LMB] - Assign material to selected object/objects or faces. \n[SHIFT+LMB] - Replace Material. \n[CTRL+LMB] - Select Objects by Material (in scene or by selected).\n[ALT+LMB] - Select Faces by Material (in scene или by selected).\n[SHIFT+ALT+LMB] - Add to current material selection.\n[CTRL+ALT+LMB] - Material Preview (BETA)."
    bl_options = {'REGISTER', 'UNDO'}

    mat_name: bpy.props.StringProperty()

    def execute(self, context):
        mat = bpy.data.materials.get(self.mat_name)
        if mat:
            set_material_manager_active_material_by_name(context, self.mat_name)
            selected_objects = [obj for obj in bpy.context.selected_objects if obj.type == 'MESH']
            assigned_any = False

            for obj in selected_objects:
                bpy.context.view_layer.objects.active = obj

                # If in edit mode, apply material to the selected faces
                if obj.mode == 'EDIT':
                    if mat.name not in obj.material_slots:
                        obj.data.materials.append(mat)
                    obj.active_material_index = obj.data.materials.find(mat.name)
                    bpy.ops.object.material_slot_assign()
                    assigned_any = True
                else:
                    # Remove all material slots from the object
                    obj.data.materials.clear()
                    # Add a new slot and assign the selected material to it
                    obj.data.materials.append(mat)
                    obj.active_material_index = 0
                    assigned_any = True

            if assigned_any:
                BAM_MaterialManagerCustom_M.remember_overlay_recent_material(context, mat)
        
        # сразу обновим кэш, чтобы список был актуален           
        update_material_presence_cache(context)
        return {'FINISHED'}

    def invoke(self, context, event):
        set_material_manager_active_material_by_name(context, self.mat_name)
        if context.object and context.object.mode == 'EDIT':
            if event.alt and event.shift:
                bpy.ops.material.select_by_material('INVOKE_DEFAULT', mat_name=self.mat_name)
            elif event.alt and event.ctrl:
                bpy.ops.material.show_preview('INVOKE_DEFAULT', mat_name=self.mat_name)
            elif event.alt:
                bpy.ops.material.select_by_material('INVOKE_DEFAULT', mat_name=self.mat_name)
            elif event.ctrl or event.shift:
                # Show message if CTRL or SHIFT is pressed in edit mode
                self.report({'ERROR'}, "This operation cannot be performed in Edit Mode.")
                return {'CANCELLED'}
            else:
                # Directly call execute instead of returning an error
                return self.execute(context)
        else:
            if event.alt and event.shift:
                bpy.ops.material.select_by_material('INVOKE_DEFAULT', mat_name=self.mat_name)
            elif event.alt and event.ctrl:
                bpy.ops.material.show_preview('INVOKE_DEFAULT', mat_name=self.mat_name)
            elif event.shift:
                bpy.ops.material.replace_material('INVOKE_DEFAULT', mat_name=self.mat_name)
            elif event.ctrl:
                bpy.ops.material.select_material('INVOKE_DEFAULT', mat_name=self.mat_name)
            elif event.alt:
                bpy.ops.material.select_by_material('INVOKE_DEFAULT', mat_name=self.mat_name)
            else:
                return self.execute(context)
        return {'FINISHED'}




def show_temp_message(context, message):
    context.scene.temp_message = message
    context.scene.temp_message_start_time = time.time()

    if not bpy.app.timers.is_registered(clear_temp_message):
        bpy.app.timers.register(clear_temp_message, first_interval=1.3)

def clear_temp_message():
    if "temp_message_start_time" in bpy.context.scene:  # Убедимся, что ключ существует
        current_time = time.time()
        start_time = bpy.context.scene["temp_message_start_time"]
        if current_time - start_time >= 3:  # Убедимся, что прошло 3 секунды
            bpy.context.scene.temp_message = ""  # Очистка сообщения
            # Принудительное обновление интерфейса, если требуется
            bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=1)
            return None  # Остановка таймера
    return 0.1  # Запланировать следующую проверку


# Function to select material to view its properties if there is no object
class BAMMM_OT_SelectMaterial(bpy.types.Operator):
    bl_idname = "material.select_material"
    bl_label = "Select objects by Material"
    bl_description = "Select objects that have the specified material. Offers to create a new object if none exists."
    bl_options = {'REGISTER', 'UNDO'}

    mat_name: bpy.props.StringProperty()
    create_sphere: bpy.props.BoolProperty(name="Create UV Sphere", default=False)

    def execute(self, context):
        mat = bpy.data.materials.get(self.mat_name)
        if not mat:
            self.report({'ERROR'}, "Material not found.")
            return {'CANCELLED'}

        # If objects are selected, work only with them
        selected_objects = context.selected_objects
        if selected_objects:
            objects_with_material = [obj for obj in selected_objects if obj.type == 'MESH' and any(
                mat.name == slot.material.name for slot in obj.material_slots if slot.material)]
        else:
            # If objects are not selected, work with all objects in the scene
            objects_with_material = [obj for obj in bpy.data.objects if obj.type == 'MESH' and any(
                mat.name == slot.material.name for slot in obj.material_slots if slot.material)]

        visible_objects_with_material = [obj for obj in objects_with_material if obj.visible_get()]

        if visible_objects_with_material:
            bpy.ops.object.select_all(action='DESELECT')
            for obj in visible_objects_with_material:
                obj.select_set(True)
                context.view_layer.objects.active = obj
        elif self.create_sphere:
            self.create_material_sphere(context, mat)
        else:
            if objects_with_material:
                message = "Objects with the material exist but might be hidden."
                show_temp_message(context, message)
                self.report({'INFO'}, message)
        return {'FINISHED'}

    def invoke(self, context, event):
        if context.object and context.object.mode == 'EDIT':
            self.report({'ERROR'}, "This operation cannot be performed in Edit Mode.")
            return {'CANCELLED'}

        mat = bpy.data.materials.get(self.mat_name)
        objects_with_material = [obj for obj in bpy.data.objects if obj.type == 'MESH' and any(mat.name == slot.material.name for slot in obj.material_slots if slot.material)]

        if not objects_with_material:
            return context.window_manager.invoke_props_dialog(self)
        else:
            return self.execute(context)

    def draw(self, context):
        self.layout.label(text="No objects with the selected material were found.")
        self.layout.prop(self, "create_sphere", text="Create a new object with this material?")

    def create_material_sphere(self, context, mat):
        bpy.ops.mesh.primitive_uv_sphere_add(radius=1, location=(0, 0, 0))
        sphere = context.object
        sphere.data.materials.append(mat)
        bpy.ops.object.shade_smooth()






# Function for selecting objects/polygons by material ID
class BAMMM_OT_SelectByMaterial(bpy.types.Operator):
    bl_idname = "material.select_by_material"
    bl_label = "Select faces by Material"
    bl_description = "Select faces of selected objects in scene by Material ID, if no objects selected, select faces of all objects."
    bl_options = {'REGISTER', 'UNDO'}

    mat_name: bpy.props.StringProperty()
    keep_selection: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        mat = bpy.data.materials.get(self.mat_name)
        if not mat:
            self.report({'ERROR'}, "Material not found")
            return {'CANCELLED'}

        selected_objects = context.selected_objects
        if selected_objects:
            objects_to_process = [obj for obj in selected_objects if obj.type == 'MESH' and obj.visible_get() and mat.name in [slot.material.name for slot in obj.material_slots if slot.material]]
        else:
            objects_to_process = [obj for obj in bpy.data.objects if obj.type == 'MESH' and obj.visible_get() and mat.name in [slot.material.name for slot in obj.material_slots if slot.material]]

        if not objects_to_process:
            message = "No visible objects with the specified material found"
            self.report({'INFO'}, message)
            show_temp_message(context, message)
            return {'CANCELLED'}

        # Исключаем дочерние объекты и переходим в режим редактирования только для родительских объектов
        parent_objects = []
        for obj in objects_to_process:
            if obj.parent is None or obj.parent.instance_type == 'NONE':
                parent_objects.append(obj)

        if not parent_objects:
            message = "No valid parent objects to process"
            self.report({'INFO'}, message)
            show_temp_message(context, message)
            return {'CANCELLED'}

        initial_mode = context.object.mode if context.object else 'OBJECT'

        if initial_mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        if not self.keep_selection:
            bpy.ops.object.select_all(action='DESELECT')

        for obj in parent_objects:
            obj.select_set(True)
            context.view_layer.objects.active = obj
            bpy.ops.object.mode_set(mode='EDIT')
            if not self.keep_selection:
                bpy.ops.mesh.select_all(action='DESELECT')  # Сброс выделения всех лиц
            mat_index_list = [i for i, slot in enumerate(obj.material_slots) if slot.material and slot.material.name == mat.name]
            if mat_index_list:
                mat_index = mat_index_list[0]
                obj.active_material_index = mat_index
                bpy.ops.object.material_slot_select()
            bpy.ops.object.mode_set(mode='OBJECT')

        # Переключение режима редактирования для всех родительских объектов
        for obj in parent_objects:
            obj.select_set(True)

        if initial_mode == 'EDIT':
            bpy.ops.object.editmode_toggle()
        else:
            bpy.ops.object.mode_set(mode='EDIT')

        return {'FINISHED'}

    def invoke(self, context, event):
        self.keep_selection = event.alt and event.shift

        mat = bpy.data.materials.get(self.mat_name)
        if not mat:
            self.report({'ERROR'}, "Material not found.")
            return {'CANCELLED'}

        selected_objects = context.selected_objects
        if selected_objects:
            objects_to_process = [obj for obj in selected_objects if obj.type == 'MESH' and obj.visible_get() and mat.name in [slot.material.name for slot in obj.material_slots if slot.material]]
        else:
            objects_to_process = [obj for obj in bpy.data.objects if obj.type == 'MESH' and obj.visible_get() and mat.name in [slot.material.name for slot in obj.material_slots if slot.material]]

        if not objects_to_process:
            message = "No visible objects with the specified material found"
            self.report({'INFO'}, message)
            show_temp_message(context, message)
            return {'CANCELLED'}

        # Исключаем дочерние объекты и переходим в режим редактирования только для родительских объектов
        parent_objects = []
        for obj in objects_to_process:
            if obj.parent is None or obj.parent.instance_type == 'NONE':
                parent_objects.append(obj)

        if not parent_objects:
            message = "No valid parent objects to process"
            self.report({'INFO'}, message)
            show_temp_message(context, message)
            return {'CANCELLED'}

        initial_mode = context.object.mode if context.object else 'OBJECT'

        if initial_mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        if not self.keep_selection:
            bpy.ops.object.select_all(action='DESELECT')

        for obj in parent_objects:
            obj.select_set(True)

        if initial_mode == 'EDIT':
            bpy.ops.object.editmode_toggle()

        return self.execute(context)




# Button for creating material without freaking dots in the names
class BAMMM_OT_add(bpy.types.Operator):
    bl_idname = "material.add_custom"
    bl_label = "Add Material"
    bl_description = "Add new Empty Material to Blender Scene"
    bl_options = {'REGISTER', 'UNDO'}

    new_mat_name: bpy.props.StringProperty(
        name="Material Name",
        description="Name of the new material",
        default="New_Material"
    )
    
    action: bpy.props.EnumProperty(
        name="Action",
        description="What to do with the new material",
        items=[
            ('ASSIGN', "Assign to selected faces/objects", ""),
            ('ADD_SLOT', "Add as new slot", ""),
            ('ADD_SCENE', "Add to scene", "")
        ],
        default='ASSIGN'
    )

    base_color: bpy.props.FloatVectorProperty(
        name="Base Color",
        subtype='COLOR',
        size=4,
        min=0.0,
        max=1.0,
        default=(0.8, 0.8, 0.8, 1.0),
        description="Base color of the material"
    )

    roughness: bpy.props.FloatProperty(
        name="Roughness",
        description="Roughness of the material",
        min=0.0,
        max=1.0,
        default=0.5
    )

    metallic: bpy.props.FloatProperty(
        name="Metallic",
        description="Metallic property of the material",
        min=0.0,
        max=1.0,
        default=0.0
    )

    transmission: bpy.props.FloatProperty(
        name="Transmission",
        description="Transmission of the material",
        min=0.0,
        max=1.0,
        default=0.0
    )

    alpha: bpy.props.FloatProperty(
        name="Alpha",
        description="Alpha value of the material",
        min=0.0,
        max=1.0,
        default=1.0
    )
    use_fake_user: bpy.props.BoolProperty(
        name="Fake User",
        description="Save the material from being deleted",
        default=True
    )
    

    def execute(self, context):
        name = self.new_mat_name
        name_suffix = ""

        while bpy.data.materials.get(name + name_suffix):
            if name_suffix:
                name_suffix = "_" + str(int(name_suffix.split("_")[-1]) + 1)
            else:
                name_suffix = "_1"

        new_mat = bpy.data.materials.new(name + name_suffix)
        new_mat.use_fake_user = self.use_fake_user  # ✅ СРАЗУ
        new_mat.use_nodes = True

        # Set material properties
        bsdf = new_mat.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs['Base Color'].default_value = self.base_color
            bsdf.inputs['Roughness'].default_value = self.roughness
            bsdf.inputs['Metallic'].default_value = self.metallic
            if app.version >= (4, 0, 0):
                bsdf.inputs['Transmission Weight'].default_value = self.transmission
            else:
                bsdf.inputs['Transmission'].default_value = self.transmission
            bsdf.inputs['Alpha'].default_value = self.alpha

            if self.alpha < 1.0:
                new_mat.blend_method = 'HASHED'
                if hasattr(new_mat, "shadow_method"):
                    new_mat.shadow_method = 'HASHED'

        if self.transmission > 0:
            if app.version >= (4, 0, 0):
                new_mat.use_screen_refraction = True
                new_mat.refraction_depth = 0.004  # 4 mm
            else:
                new_mat.use_nodes = True
                new_mat.cycles.use_transparent_shadows = True
                new_mat.cycles.refract_depth = 4  # 4 mm

        if self.action == 'ASSIGN':
            self.assign_to_selected(context, new_mat)
        elif self.action == 'ADD_SLOT':
            self.add_as_new_slot(context, new_mat)
        elif self.action == 'ADD_SCENE':
            # Material is already added to the scene by default
            pass

        BAM_MaterialManagerCustom_M.remember_overlay_recent_material(context, new_mat)
        try:
            BAM_MaterialManagerCustom_M.refresh_overlay_material_preview(new_mat, prioritize=True)
        except Exception as exc:
            print(f"[BAM] Failed to queue overlay thumbnail refresh for '{new_mat.name}': {exc}")
        
        # обновление интерфейса
        for area in bpy.context.screen.areas:
            if area.type in {'VIEW_3D', 'PROPERTIES'}:
                area.tag_redraw()
        
        return {'FINISHED'}
    
    def assign_to_selected(self, context, new_mat):
        selected_objects = [obj for obj in bpy.context.selected_objects if obj.type == 'MESH']
        for obj in selected_objects:
            bpy.context.view_layer.objects.active = obj
            if obj.mode == 'EDIT':
                if new_mat.name not in obj.material_slots:
                    obj.data.materials.append(new_mat)
                obj.active_material_index = obj.data.materials.find(new_mat.name)
                bpy.ops.object.material_slot_assign()
            else:
                obj.data.materials.clear()
                obj.data.materials.append(new_mat)
                obj.active_material_index = 0

    def add_as_new_slot(self, context, new_mat):
        selected_objects = [obj for obj in bpy.context.selected_objects if obj.type == 'MESH']
        for obj in selected_objects:
            if new_mat.name not in obj.material_slots:
                obj.data.materials.append(new_mat)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout
        
        row = layout.row()
        icon = 'FAKE_USER_ON' if self.use_fake_user else 'FAKE_USER_OFF'
        row.prop(self, "use_fake_user", text="Keep Fake User", icon=icon)
                     
        layout.prop(self, "new_mat_name")
        layout.prop(self, "action")
        layout.prop(self, "base_color")
        layout.prop(self, "roughness")
        layout.prop(self, "metallic")
        layout.prop(self, "transmission")
        layout.prop(self, "alpha")
        
        
        
        
# Button to delete the selected material
class BAMMM_OT_remove(bpy.types.Operator):
    bl_idname = "material.remove_custom"
    bl_label = "Del Material"
    bl_description = "Delete selected material. \nShift+LMB for Delete Material + Textures Data"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if context.scene.materials_index < len(bpy.data.materials):
            mat = bpy.data.materials[context.scene.materials_index]
            mat_name = mat.name  # Сохраняем имя материала перед удалением

            # Удаление текстурных дата-блоков, если Shift нажат
            if self.shift_pressed:
                print(f"Deleting material '{mat_name}' and its texture data blocks...")
                if mat.use_nodes:
                    nodes = mat.node_tree.nodes
                    for node in nodes:
                        if node.type == 'TEX_IMAGE' and node.image:
                            print(f"Removing texture: {node.image.name}")
                            bpy.data.images.remove(node.image, do_unlink=True)

            # Удаление самого материала
            bpy.data.materials.remove(mat)
            print(f"Material '{mat_name}' removed successfully.")  # Используем сохраненное имя
        return {'FINISHED'}

    def invoke(self, context, event):
        self.shift_pressed = event.shift  # Флаг для проверки нажатия Shift
        return self.execute(context)



class BAMMM_OT_DeleteDuplicateMaterials(bpy.types.Operator):
    bl_idname = "material.delete_duplicate_materials"
    bl_label = "Delete Duplicated Materials"
    bl_description = "Replace and delete duplicated materials. \nBased on (.001 ...) suffixes. \nWill consider the material to be original by the smallest suffix if there is no material without a suffix."
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        grouped_materials = {}

        for material in bpy.data.materials:
            
            parts = material.name.rsplit('.', 1)
            base_name = parts[0] if len(parts) == 2 and parts[1].isdigit() else material.name
            
            if base_name not in grouped_materials:
                grouped_materials[base_name] = []
            grouped_materials[base_name].append(material)

        for base_name, materials in grouped_materials.items():
            # Check if there is a material without a suffix
            original_material = next((m for m in materials if m.name == base_name), None)

            if not original_material:
                # If there is no material without a suffix, select the material with the smallest numeric suffix
                original_material = sorted(materials, key=lambda m: int(m.name.rsplit('.', 1)[1]) if m.name != base_name else 0)[0]

            # Replace all duplicates in the scene objects with the original material
            for duplicate_material in materials:
                if duplicate_material != original_material:
                    for obj in bpy.data.objects:
                        for slot in obj.material_slots:
                            if slot.material == duplicate_material:
                                slot.material = original_material

                    # Delete duplicate material if it is no longer used
                    if duplicate_material.users == 0:
                        bpy.data.materials.remove(duplicate_material)

        return {'FINISHED'}


# Button to delete unused material slots
class BAMMM_OT_DeleteUnusedSlots(bpy.types.Operator):
    bl_idname = "material.delete_unused_slots"
    bl_label = "Delete Unused Material Slots"
    bl_description = "Delete material slots not assigned to any face. If objects are selected, only their slots are cleared; otherwise, the whole scene."
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        # Получаем список выделенных объектов
        selected_objects = [obj for obj in context.selected_objects if obj.type == 'MESH']

        if selected_objects:
            # Очищаем слоты для выделенных объектов
            for obj in selected_objects:
                context.view_layer.objects.active = obj
                bpy.ops.object.material_slot_remove_unused()
        else:
            # Очищаем слоты для всех видимых объектов в сцене
            active_object = context.view_layer.objects.active

            bpy.ops.object.select_all(action='DESELECT')
            visible_objects = [obj for obj in context.view_layer.objects if obj.type == 'MESH' and obj.visible_get()]

            for obj in visible_objects:
                obj.select_set(True)

            if visible_objects:
                context.view_layer.objects.active = visible_objects[0]

            bpy.ops.object.material_slot_remove_unused()

            # Восстанавливаем предыдущее выделение
            bpy.ops.object.select_all(action='DESELECT')
            if active_object:
                active_object.select_set(True)
                context.view_layer.objects.active = active_object

        return {'FINISHED'}




# Button for deleting unused materials
class BAMMM_OT_DeleteUnusedMaterials(bpy.types.Operator):
    bl_idname = "material.delete_unused_materials"
    bl_label = "Delete Unused Materials"
    bl_description = "Delete materials not used by any object except Dots Stroke"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        # A list of all materials used in objects
        used_materials = set()
        for obj in bpy.data.objects:
            for slot in obj.material_slots:
                if slot.material:
                    used_materials.add(slot.material.name)

        # Remove materials that are not used and are not "Dots Stroke"
        for mat in bpy.data.materials:
            if mat.name not in used_materials and mat.name != "Dots Stroke":
                bpy.data.materials.remove(mat)

        return {'FINISHED'}


# Update all textures in the blender scene
class BAMMM_OT_update_textures(bpy.types.Operator):
    bl_idname = "material.update_textures"
    bl_label = "Reload Textures"
    bl_description = "Reload all textures in Blender Scene or just for selected objects if any are selected"

    def execute(self, context):
        selected_objects = bpy.context.selected_objects
        if selected_objects:
            # Reload textures for selected objects only
            self.reload_textures_for_selected_objects(selected_objects)
        else:
            # Reload all textures in the scene
            self.reload_all_textures()
            
            
        # Добавляем обновление интерфейса:
        for area in context.screen.areas:
            if area.type == 'PROPERTIES':
                area.tag_redraw()
            if area.type == 'VIEW_3D':
                area.tag_redraw()
            
            
        return {'FINISHED'}

    def reload_all_textures(self):
        for image in bpy.data.images:
            try:
                image.reload()
            except Exception as e:
                print(f"Error updating texture: {image.name} - {str(e)}")

    def reload_textures_for_selected_objects(self, selected_objects):
        materials_to_update = set()
        for obj in selected_objects:
            for mat_slot in obj.material_slots:
                if mat_slot.material and mat_slot.material.use_nodes:
                    for node in mat_slot.material.node_tree.nodes:
                        if node.type == 'TEX_IMAGE' and node.image:
                            materials_to_update.add(mat_slot.material)

        for mat in materials_to_update:
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image:
                    try:
                        node.image.reload()
                    except Exception as e:
                        print(f"Error updating texture: {node.image.name} - {str(e)}")


def clean_material_nodes(material):
    if material.use_nodes:
        nodes = material.node_tree.nodes
        links = material.node_tree.links
        
        # Find Principled BSDF and Material Output nodes
        principled_nodes = [node for node in nodes if node.type == 'BSDF_PRINCIPLED']
        output_nodes = [node for node in nodes if node.type == 'OUTPUT_MATERIAL']
        
        # Delete all nodes except Principled BSDF and Material Output
        for node in nodes:
            if node not in principled_nodes and node not in output_nodes:
                nodes.remove(node)
        
        # Clean up all links
        for link in links:
            links.remove(link)
        
        # Reconnect Principled BSDF to Material Output if they exist
        if principled_nodes and output_nodes:
            output_node = output_nodes[0]
            principled_node = principled_nodes[0]
            material.node_tree.links.new(principled_node.outputs['BSDF'], output_node.inputs['Surface'])

def clean_material_nodes_and_textures(material):
    if material.use_nodes:
        nodes = material.node_tree.nodes
        links = material.node_tree.links
        
        # Find Principled BSDF and Material Output nodes
        principled_nodes = [node for node in nodes if node.type == 'BSDF_PRINCIPLED']
        output_nodes = [node for node in nodes if node.type == 'OUTPUT_MATERIAL']
        
        # Track used textures
        used_textures = {node.image for node in nodes if node.type == 'TEX_IMAGE'}
        
        # Delete all nodes except Principled BSDF and Material Output
        for node in nodes:
            if node not in principled_nodes and node not in output_nodes:
                if node.type == 'TEX_IMAGE' and node.image:
                    used_textures.discard(node.image)
                nodes.remove(node)
        
        # Clean up all links
        for link in links:
            links.remove(link)
        
        # Reconnect Principled BSDF to Material Output if they exist
        if principled_nodes and output_nodes:
            output_node = output_nodes[0]
            principled_node = principled_nodes[0]
            material.node_tree.links.new(principled_node.outputs['BSDF'], output_node.inputs['Surface'])
        
        # Remove unused textures
        for image in bpy.data.images:
            if image not in used_textures and image.users == 0:
                bpy.data.images.remove(image)


def clean_all_materials():
    for material in bpy.data.materials:
        clean_material_nodes(material)

def clean_all_materials_and_textures():
    for material in bpy.data.materials:
        clean_material_nodes_and_textures(material)


def clean_selected_object_materials():
    selected_objects = bpy.context.selected_objects
    materials_to_clean = set()

    for obj in selected_objects:
        if obj.type == 'MESH':
            for slot in obj.material_slots:
                if slot.material:
                    materials_to_clean.add(slot.material)

    for material in materials_to_clean:
        clean_material_nodes(material)
        
def clean_selected_object_materials_and_textures():
    selected_objects = bpy.context.selected_objects
    materials_to_clean = set()

    for obj in selected_objects:
        if obj.type == 'MESH':
            for slot in obj.material_slots:
                if slot.material:
                    materials_to_clean.add(slot.material)

    for material in materials_to_clean:
        clean_material_nodes_and_textures(material)

# Создайте оператор для функции clean_all_materials
class BAMMM_OT_CleanAllMaterials(bpy.types.Operator):
    bl_idname = "material.clean_all_materials"
    bl_label = "Clean All Materials Nodes (scene or selected)"
    bl_description = "Clean all Materials by removing unnecessary nodes and links"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if bpy.context.selected_objects:
            clean_selected_object_materials()
        else:
            clean_all_materials()
        return {'FINISHED'}

class BAMMM_OT_CleanAllMaterialsAndTextures(bpy.types.Operator):
    bl_idname = "material.clean_all_materials_and_textures"
    bl_label = "Clean All Materials Nodes + Textures Data (scene or selected)"
    bl_description = "Clean all materials by removing unnecessary nodes, links, and associated texture data blocks"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if bpy.context.selected_objects:
            clean_selected_object_materials_and_textures()
        else:
            clean_all_materials_and_textures()
        return {'FINISHED'}


class BAMMM_OT_CreateMatSpheres(bpy.types.Operator):
    bl_idname = "material.create_spheres_for_materials"
    bl_label = "Create Spheres for Materials"
    bl_description = "Create labeled spheres for each material in the scene"
    bl_options = set()

    spacing: FloatProperty(name="Spacing", default=3.0, min=0.1)
    radius: FloatProperty(name="Sphere Radius", default=1.0, min=0.01)
    segments: IntProperty(name="Segments", default=64, min=3)
    rings: IntProperty(name="Rings", default=32, min=3)
    text_size: FloatProperty(name="Text Size", default=0.12, min=0.01)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "spacing")
        layout.prop(self, "radius")
        layout.prop(self, "segments")
        layout.prop(self, "rings")
        layout.prop(self, "text_size")

    def execute(self, context):
        materials = bpy.data.materials
        if not materials:
            self.report({'WARNING'}, "No materials in scene.")
            return {'CANCELLED'}

        standard_materials = {"Dots Stroke"}
        scene = context.scene
        root_coll = scene.collection

        mat_coll = bpy.data.collections.get("BAM_MatSpheres")
        if not mat_coll:
            mat_coll = bpy.data.collections.new("BAM_MatSpheres")
            root_coll.children.link(mat_coll)

        title_coll = bpy.data.collections.get("BAM_MatSpheres_Titles")
        if not title_coll:
            title_coll = bpy.data.collections.new("BAM_MatSpheres_Titles")
            root_coll.children.link(title_coll)

        for obj in list(root_coll.objects):
            if obj.name in mat_coll.objects or obj.name in title_coll.objects:
                if obj.name in root_coll.objects:
                    root_coll.objects.unlink(obj)

        existing_names = {obj.name for obj in mat_coll.objects}
        existing_materials = {obj.data.materials[0].name for obj in mat_coll.objects if obj.type == 'MESH' and obj.data.materials}

        existing_rows = [
            round(obj.location.z / self.spacing)
            for obj in mat_coll.objects if obj.type == 'MESH'
        ]
        starting_row = max(existing_rows, default=-1) + 1

        grid_cols = math.ceil(math.sqrt(len(materials)))

        new_materials = [
            m for m in materials
            if m.name not in existing_materials and m.name not in standard_materials
        ]

        if not new_materials:
            self.report({'INFO'}, "No new materials to process.")
            return {'CANCELLED'}

        for i, mat in enumerate(new_materials):
            index = i
            col = index % grid_cols
            row = index // grid_cols
            x = col * self.spacing
            y = 0
            z = (starting_row + row) * self.spacing

            sphere_name = f"{mat.name}__r{starting_row + row}_c{col}"

            bpy.ops.mesh.primitive_uv_sphere_add(
                segments=self.segments,
                ring_count=self.rings,
                radius=self.radius,
                location=(x, y, z)
            )
            sphere = context.object
            sphere.name = sphere_name
            sphere.data.materials.append(mat)
            bpy.ops.object.shade_smooth()

            if sphere.name not in mat_coll.objects:
                mat_coll.objects.link(sphere)
            if sphere.name in root_coll.objects:
                root_coll.objects.unlink(sphere)

            bpy.ops.object.text_add(location=(x, y, z + self.radius + self.text_size))
            text_obj = context.object
            text_obj.name = f"Text_{mat.name}__r{starting_row + row}_c{col}"
            text_obj.data.body = mat.name
            text_obj.scale = (self.text_size, self.text_size, self.text_size)
            text_obj.rotation_euler[0] = math.radians(90)
            text_obj.data.align_x = 'CENTER'
            text_obj.data.align_y = 'CENTER'

            if text_obj.name not in title_coll.objects:
                title_coll.objects.link(text_obj)
            if text_obj.name in root_coll.objects:
                root_coll.objects.unlink(text_obj)

        return {'FINISHED'}


class BAMMM_MT_OptionsMenu(bpy.types.Menu):
    bl_label = "Utilities"
    bl_idname = "BAMMM_MT_options_menu" 

    def draw(self, context):
        layout = self.layout

        layout.label(text="Material Cleanup")
        layout.operator("material.delete_unused_slots", text="Clear Unused Material Slots (scene or selected)", icon='CANCEL')
        layout.operator("material.delete_unused_materials", text="Clear Unused Materials", icon='CANCEL')
        layout.operator("material.delete_duplicate_materials", text="Clear Materials Duplicates", icon='CANCEL')
        layout.operator("material.clean_all_materials", text="Clean All Materials Nodes (scene or selected)", icon='BRUSH_DATA')
        layout.operator("material.clean_all_materials_and_textures", text="Clean All Materials Nodes + Textures Data (scene or selected)", icon='BRUSH_DATA')

        layout.separator()
        layout.label(text="Material Generation")
        layout.operator("material.create_spheres_for_materials", text="Create MatSpheres Grid", icon='OUTLINER_OB_POINTCLOUD')

        layout.separator()
        layout.label(text="Asset Library")
        layout.operator("bam.matsasset_manager", text="MatsAsset [BETA]", icon="ASSET_MANAGER")

        layout.separator()
        layout.label(text="Texture Tools")
        layout.prop(context.scene, "texture_sync_enabled", text="Texture Sync")

        layout.separator()
        layout.label(text="Other")
        layout.menu("BAMMM_MT_sub_menu", text="Future Sub Menu", icon='NODE_MATERIAL')  # Изменено: добавлен явный идентификатор подменю



class BAMMM_MT_SubMenu(bpy.types.Menu):
    bl_label = "Future Sub Menu"
    bl_idname = "BAMMM_MT_sub_menu"

    def draw(self, context):
        layout = self.layout

        layout.operator("material.add_custom", text="Add Material", icon='ADD')


# Global variable to track timer status + data table for file dates
timer_reference = None
textures_last_modified = {}




def get_addon_preferences():
    try:
        return bpy.context.preferences.addons[__package__].preferences
    except KeyError:
        print("Addon preferences not found. Please check if the addon is registered correctly.")
        return None
        
def update_texture_sync_enabled(self, context):
    global timer_reference
    if self.texture_sync_enabled:
        addon_prefs = get_addon_preferences()
        if addon_prefs:
            sync_interval = addon_prefs.texture_sync_interval
            if timer_reference is None:
                print("Starting texture sync...")
                scan_textures()
                timer_reference = bpy.app.timers.register(check_for_texture_updates, first_interval=sync_interval)
    else:
        if timer_reference is not None:
            print("Stopping texture sync...")
            bpy.app.timers.unregister(timer_reference)
            timer_reference = None

def update_texture_sync_interval(self, context):
    global timer_reference
    if self.texture_sync_enabled:
        addon_prefs = get_addon_preferences()
        if addon_prefs:
            sync_interval = addon_prefs.texture_sync_interval
            # Only if synchronization is already enabled, restart the timer with a new interval
            if timer_reference is not None:
                print("Updating timer interval...")
                bpy.app.timers.unregister(timer_reference)
                timer_reference = bpy.app.timers.register(check_for_texture_updates, first_interval=sync_interval)


# Synchronize texture updates
def scan_textures():
    global textures_last_modified
    textures_last_modified.clear()
    for image in bpy.data.images:
        if image.source == 'FILE' and image.filepath:
            file_path = bpy.path.abspath(image.filepath)
            try:
                last_modified = os.path.getmtime(file_path)
                textures_last_modified[file_path] = last_modified
            except:
                textures_last_modified[file_path] = 0

def try_reload_image(image, file_path, attempts=3, delay=0.5):
    while attempts > 0:
        try:
            image.reload()
            print(f"Texture updated: {image.name}")
            break
        except Exception as e:
            print(f"Error updating texture: {e}")
            time.sleep(delay)
            attempts -= 1



def check_for_texture_updates():
    addon_prefs = get_addon_preferences()
    if addon_prefs:
        sync_interval = addon_prefs.texture_sync_interval
        if not bpy.context.scene.texture_sync_enabled:
            print("Texture sync disabled, stopping timer...")
            return None  # Stop the timer by returning None

        global textures_last_modified
        print("Checking for texture updates...")
        for file_path, last_modified in list(textures_last_modified.items()):
            try:
                new_last_modified = os.path.getmtime(file_path)
                if new_last_modified > last_modified:
                    for image in bpy.data.images:
                        if bpy.path.abspath(image.filepath) == file_path:
                            try_reload_image(image, file_path)
                            textures_last_modified[file_path] = new_last_modified
                            print(f"Texture updated: {image.name}")
            except Exception as e:
                print(f"Error updating texture: {e}")

        return sync_interval


# Функция для обновления интерфейса
def update_material_list(self, context):
    redraw_material_manager_areas(context)


# Основная панель
class BAMMM_PT_MaterialManager(bpy.types.Panel):
    bl_label = "[BAM] MaterialManager"
    bl_idname = "BAMMM_PT_MaterialManager"
    bl_space_type = 'VIEW_3D'  # Значение по умолчанию
    bl_region_type = 'UI'      # Значение по умолчанию
    bl_category = '[BAM] AutoMat'  # Значение по умолчанию

    @classmethod
    def poll(cls, context):
        if BAM_MaterialManagerCustom_M.is_browser_window_context(context):
            return False

        prefs = get_addon_preferences()
        if prefs is not None:
            cls.bl_category = prefs.bl_category_bam
            cls.bl_region_type = prefs.bl_region_type_bam
            cls.bl_space_type = prefs.bl_space_type_bam
        return True

    def draw_header_preset(self, context):
        header_row = self.layout.row(align=True)
        draw_bam_addon_version_header(header_row)
        header_row.separator(factor=1.0, type='SPACE')
        
    def draw(self, context):
        layout = self.layout
        scn = context.scene


        row = layout.row(align=True)
        if hasattr(context.scene, "temp_message") and context.scene.temp_message:
            layout.label(text=context.scene.temp_message, icon='INFO')

        # Options Menu
        tools_row = layout.row(align=True)
        tools_row.operator("material.update_textures", text="RTextures", icon="FILE_REFRESH")
        tools_row.menu(
            "BAMMM_MT_options_menu",
            text="Utilities",
            icon='PREFERENCES',
        )

        # Main DarkBox
        main_box = layout.box()

        # Add a horizontal row inside the box
        row = main_box.row(align=True)
        row.label(text=f"Materials on selected: [{get_selected_material_count()}]")
        row.label(text=f"Materials in scene: [{get_scene_material_count()}]")

        # Material overlay quick controls
        overlay_controls_row = main_box.row(align=True)
        overlay_controls_split = overlay_controls_row.split(factor=0.5, align=True)
        overlay_controls_left = overlay_controls_split.row(align=True)
        overlay_controls_left.operator("bam.toggle_material_browser_overlay", text="MatDeck", icon='WINDOW')
        overlay_controls_right = overlay_controls_split.row(align=True)
        if bmoverlay.overlay_active:
            overlay_controls_right.operator("view3d.toggle_bmat_overlay", text="MatName Overlay", icon='PAUSE')
        else:
            overlay_controls_right.operator("view3d.toggle_bmat_overlay", text="MatName Overlay", icon='SEQ_STRIP_META')
        overlay_controls_right.prop(scn, "expand_material_preview", text="MPreview", icon='MATERIAL', toggle=True)

        if scn.expand_material_preview:
            selected_material = get_material_manager_preview_material(context)
            if selected_material:
                draw_material_manager_preview(main_box, context, selected_material)
            else:
                main_box.label(text="No preview available.")


        # Main UIList
        material_list_box = main_box.box()
        list_toolbar_outer = material_list_box.row(align=True)
        list_toolbar_outer.separator(factor=1.5)
        list_toolbar_row = list_toolbar_outer.row(align=True)
        list_toolbar_split = list_toolbar_row.split(factor=0.34, align=True)
        list_toolbar_left = list_toolbar_split.row(align=True)
        list_toolbar_left.alignment = 'LEFT'
        list_toolbar_left.operator("material.add_custom", icon='EVENT_NDOF_BUTTON_PLUS', text="") # ADD Material
        list_toolbar_left.operator("material.remove_custom", icon='EVENT_NDOF_BUTTON_MINUS', text="") #Remove material
        dup_op = list_toolbar_left.operator("material.duplicate_material", icon='DUPLICATE', text="") #Duplicate Material
        if bpy.data.materials and 0 <= scn.materials_index < len(bpy.data.materials):
            dup_op.mat_name = bpy.data.materials[scn.materials_index].name
        else:
            dup_op.mat_name = ""

        list_toolbar_remaining = list_toolbar_split.split(factor=0.5, align=True)
        list_toolbar_center = list_toolbar_remaining.row(align=True)
        list_toolbar_center.alignment = 'CENTER'

        list_toolbar_right = list_toolbar_remaining.row(align=True)
        list_toolbar_right.alignment = 'RIGHT'
        list_toolbar_right.prop(scn, "show_material_object_count", icon='OUTLINER_OB_MESH', text="", toggle=True) #ObjMat Count
        list_toolbar_right.prop(scn, "show_advanced_buttons", icon='EVENT_NDOF_BUTTON_BOTTOM', text="", toggle=True) #Advanced Buttons
        list_toolbar_right.prop(scn, "bammm_show_fake_user_toggle", icon='FAKE_USER_ON', text="", toggle=True) #Shield Buttons
        list_toolbar_outer.separator(factor=1.5)

        material_lists_column = material_list_box.column(align=True)
        pinned_recent_materials = get_filtered_material_manager_recent_materials(context)
        if pinned_recent_materials:
            pinned_recent_box = material_lists_column.box()
            draw_material_manager_recent_block(context, pinned_recent_box)
            if not scn.bammm_material_manager_recent_collapsed:
                pinned_recent_box.template_list("BAMMM_UL_material_display_list", "recent", scn, "bammm_recent_material_display_items", scn, "bammm_recent_material_display_index", rows=4, maxrows=10)

        request_material_manager_display_sync(context)
        list_row = material_lists_column.row(align=True)
        if is_material_manager_display_ready(context):
            list_row.template_list("BAMMM_UL_material_display_list", "", scn, "bammm_material_display_items", scn, "bammm_material_display_index")
        else:
            list_row.template_list("BAMMM_UL_list", "", bpy.data, "materials", scn, "materials_index")

        pinned_selected_materials = get_filtered_material_manager_selected_materials(context)
        if pinned_selected_materials:
            pinned_selected_box = material_lists_column.box()
            draw_material_manager_selected_block(context, pinned_selected_box)
            if not scn.bammm_material_manager_selected_collapsed:
                pinned_selected_box.template_list("BAMMM_UL_material_display_list", "selected", scn, "bammm_selected_material_display_items", scn, "bammm_selected_material_display_index", rows=4, maxrows=10)

        

# -----------------------------------------------------------------------------
# Materials Asset Library
# -----------------------------------------------------------------------------
# Material Asset Manager (standard UIList + live catalogs)  
# -----------------------------------------------------------------------------

class BAMAM_MaterialItem(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty()
    selected: bpy.props.BoolProperty(default=False)


class BAMAM_OT_MatsAssetManager(bpy.types.Operator):
    bl_idname = "bam.matsasset_manager"
    bl_label = "BAM Material Asset Manager"
    bl_description = "Manage materials and export them as assets to a library file"
    bl_options = {'REGISTER', 'UNDO'}

    override_existing: bpy.props.BoolProperty(
        name="Override Existing Assets",
        description="Replace existing assets if duplicates found",
        default=True
    )
    copy_textures: bpy.props.BoolProperty(
        name="Copy Textures",
        description="Copy linked textures to the library folder",
        default=False
    )
    library_file: bpy.props.StringProperty(
        name="Library File",
        description="Name of the .blend file to store materials",
        default="BAMMatLib.blend"
    )

    selected_library: bpy.props.EnumProperty(
        name="Library",
        description="Choose Asset Library",
        items=lambda self, context: [
            (lib.path, os.path.basename(lib.path), "")
            for lib in bpy.context.preferences.filepaths.asset_libraries
        ] or [("None", "No Libraries Found", "")]
    )


    materials_index: bpy.props.IntProperty(name="Index", default=0)

    # -------------------------------------------------------------------------
    # Catalog parsing
    # -------------------------------------------------------------------------
    def get_catalogs(self, lib_path):
        catalogs = []
        if not lib_path or not os.path.exists(lib_path):
            return [("default", "Default", "")]
        cats_path = os.path.join(lib_path, ".blender_assets.cats.txt")
        if os.path.exists(cats_path):
            with open(cats_path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip() and not line.startswith("#"):
                        parts = line.strip().split(":", 1)
                        if len(parts) == 2:
                            cat_id, cat_name = parts
                            catalogs.append((cat_id.strip(), cat_name.strip(), ""))
        if not catalogs:
            catalogs = [("default", "Default", "")]
        return catalogs

    def update_catalogs(self, context=None):
        lib_path = getattr(self, "selected_library", None)
        items = self.get_catalogs(lib_path)
        self.__annotations__["selected_catalog"] = bpy.props.EnumProperty(
            name="Catalog", description="Catalog in Library", items=items
        )
        if items:
            self.selected_catalog = items[0][0]
        else:
            self.selected_catalog = "default"

    # -------------------------------------------------------------------------
    # Draw UI
    # -------------------------------------------------------------------------
    def draw(self, context):
        layout = self.layout
        scene = context.scene

        layout.label(text="BAM Material Asset Manager", icon="ASSET_MANAGER")
        layout.separator()

        # The path to the library
        box_lib = layout.box()
        box_lib.label(text="Asset Library Path:")
        box_lib.prop(self, "selected_library", text="")

        # Library file Name
        box_lib.prop(self, "library_file", text="Library File")

        # options
        row = box_lib.row(align=True)
        row.prop(self, "override_existing", text="Override Existing")
        row.prop(self, "copy_textures", text="Copy Textures")

        # Debug option
        #row = box_lib.row(align=True)
        #row.prop(scene, "bam_render_scene_debug", text="Debug Render Scenes")

        layout.separator()

        # List of materials
        box_list = layout.box()
        box_list.label(text="Select Materials to Export:", icon="MATERIAL")

        # UIList
        row = box_list.row()
        row.template_list("BAM_UL_Materials", "", bpy.data, "materials", scene, "bam_mat_index", rows=8)

        # List management buttons
        col = row.column(align=True)
        col.operator("bam.select_all_materials", text="", icon="CHECKBOX_HLT")
        col.operator("bam.deselect_all_materials", text="", icon="CHECKBOX_DEHLT")

        layout.separator()

        # Export button
        row = layout.row()
        row.scale_y = 1.5
        #row.operator("bam.add_mats_to_library", text="Add Selected to Library", icon="IMPORT")

        layout.separator()

        # Hint
        layout.label(text="✔ OK = Add to Library", icon="INFO")
        layout.label(text="Shift+ESC = Close Overlay (if active)", icon="EVENT_ESC")


    def invoke(self, context, event):
        # Initialize selection flags
        for mat in bpy.data.materials:
            if not mat.get("bam_asset_selected", None):
                mat["bam_asset_selected"] = False
        # Load catalogs once
        self.update_catalogs(context)
        
        # Centering the window
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == 'VIEW_3D':
                    width, height = window.width, window.height
                    bpy.context.window.cursor_warp(width // 2, height // 2)
        
        
        return context.window_manager.invoke_props_dialog(self, width=420)

    def execute(self, context):
        scene = context.scene
        scene.bam_selected_library = self.selected_library
        scene.bam_library_file = self.library_file
        scene.bam_override_existing = self.override_existing
        scene.bam_copy_textures = self.copy_textures

        # Вызываем сразу оператор добавления ассетов
        bpy.ops.bam.add_mats_to_library('INVOKE_DEFAULT')
        return {'FINISHED'}



# -----------------------------------------------------------------------------  
# Material Selection Toggles
# -----------------------------------------------------------------------------
class BAMAM_OT_ToggleMaterialSelection(bpy.types.Operator):
    bl_idname = "bam.toggle_material_selection"
    bl_label = "Toggle Material Selection"
    mat_name: bpy.props.StringProperty()

    def execute(self, context):
        mat = bpy.data.materials.get(self.mat_name)
        if mat:
            mat["bam_asset_selected"] = not mat.get("bam_asset_selected", False)
        return {'FINISHED'}


class BAMAM_OT_ToggleAllMaterials(bpy.types.Operator):
    bl_idname = "bam.matsasset_toggle_all"
    bl_label = "Select/Deselect All Materials"

    def execute(self, context):
        any_unchecked = any(not m.get("bam_asset_selected", False) for m in bpy.data.materials)
        for mat in bpy.data.materials:
            mat["bam_asset_selected"] = any_unchecked
        return {'FINISHED'}


# -----------------------------------------------------------------------------  
# Add Materials to Library File
# -----------------------------------------------------------------------------
class BAMAM_OT_AddMatsToLibrary(bpy.types.Operator):
    bl_idname = "bam.add_mats_to_library"
    bl_label = "Add Materials to Library (Subprocess)"
    bl_description = "Create or update BAMMatLib.blend, add selected materials and mark them as Assets with rendered previews"
    bl_options = {'REGISTER', 'UNDO'}

    def _get_selected_materials(self):
        """Collect materials selected in UI or use active material."""
        mats = [m for m in bpy.data.materials if m.get("bam_asset_selected", False)]
        if not mats and bpy.context.object and bpy.context.object.active_material:
            mats = [bpy.context.object.active_material]
        return mats

    def execute(self, context):
        import tempfile, subprocess, time, pathlib, shutil, textwrap

        scene = context.scene
        lib_path = getattr(scene, "bam_selected_library", "") or ""
        lib_file_name = getattr(scene, "bam_library_file", "") or "BAMMatLib.blend"

        if not lib_path or lib_path == "None":
            self.report({'ERROR'}, "No valid Asset Library path selected.")
            return {'CANCELLED'}

        os.makedirs(lib_path, exist_ok=True)
        blend_path = os.path.join(lib_path, lib_file_name)

        selected = self._get_selected_materials()
        if not selected:
            self.report({'WARNING'}, "No materials selected.")
            return {'CANCELLED'}

        selected_names = [m.name for m in selected]
        print(f"[BAM] ▶ Selected materials before process: {selected_names}")
        print(f"[BAM] ▶ Sending {len(selected_names)} materials to subprocess: {selected_names}")

        # Get current project directory
        current_dir = os.path.dirname(bpy.data.filepath) if bpy.data.filepath else tempfile.gettempdir()

        # Get template path
        addon_dir = os.path.dirname(__file__)
        template_path = os.path.join(addon_dir, "scenes_data", "BAM_MatRender.blend")

        # Write selected materials to a temporary blend file
        temp_blend = tempfile.NamedTemporaryFile(suffix='.blend', delete=False).name
        bpy.data.libraries.write(temp_blend, set(selected), path_remap='RELATIVE')
        print(f"[BAM] ✅ Wrote selected materials to temp file: {temp_blend}")

        # IPC setup
        ipc_dir = tempfile.mkdtemp(prefix="_bam_matjob_")
        ready_flag = os.path.join(ipc_dir, "READY.flag")
        done_flag  = os.path.join(ipc_dir, "DONE.flag")
        job_script = os.path.join(ipc_dir, "bam_worker_mark_assets.py")

        job_payload = {
            "lib_file": blend_path,
            "temp_file": temp_blend,
            "material_names": selected_names,
            "override_existing": scene.bam_override_existing,
            "copy_textures": scene.bam_copy_textures,
            "debug_render_scenes": scene.bam_render_scene_debug,
            "debug_dir": current_dir,
            "template_path": template_path,
            "ready_flag": ready_flag,
            "done_flag": done_flag,
        }
        payload_repr = repr(job_payload)

        # ========== BACKGROUND WORKER CODE ==========
        job_code = textwrap.dedent('''
            import bpy, os, time, sys, traceback, tempfile, math, shutil

            payload = {payload}

            lib_file       = payload["lib_file"]
            temp_file      = payload["temp_file"]
            material_names = payload["material_names"]
            override_existing = payload["override_existing"]
            copy_textures  = payload["copy_textures"]
            debug_render_scenes = payload.get("debug_render_scenes", False)
            debug_dir      = payload.get("debug_dir", tempfile.gettempdir())
            template_path  = payload.get("template_path", None)
            ready_flag     = payload["ready_flag"]
            done_flag      = payload["done_flag"]

            def log(msg): print(msg, flush=True)
            
            # Render materials preview scene generation           
            def render_material_preview(mat, name):
                """Render small sphere preview for material in background with Blender's default HDRI."""
                import math, os, traceback, bpy

                scene = None
                world = None
                sphere = None
                cam = None

                try:
                    global loaded_template, template_scene
                    if loaded_template:
                        scene = template_scene
                    else:
                        # Fallback: Create new scene from scratch
                        scene = bpy.data.scenes.new(f"Preview_{name}")
                        engine_items = {i.identifier for i in scene.render.bl_rna.properties['engine'].enum_items}
                        scene.render.engine = 'BLENDER_EEVEE_NEXT' if 'BLENDER_EEVEE_NEXT' in engine_items else 'CYCLES'
                        scene.eevee.taa_render_samples = 32
                        scene.render.resolution_x = 256
                        scene.render.resolution_y = 256
                        scene.render.film_transparent = True
                        

                        # Locate Blender's built-in HDRI
                        blender_root = bpy.utils.resource_path('LOCAL')
                        hdri_dir = os.path.join(blender_root, "datafiles", "studiolights", "world")
                        hdri_path = os.path.join(hdri_dir, "forest.exr")
                        if not os.path.exists(hdri_path):
                            # fallback: take first .exr found
                            exr_files = [f for f in os.listdir(hdri_dir) if f.lower().endswith(".exr")]
                            if exr_files:
                                hdri_path = os.path.join(hdri_dir, exr_files[0])
                            else:
                                raise FileNotFoundError("No HDRI found in Blender's studio lights")

                        # Create World and connect HDRI
                        world = bpy.data.worlds.new(f"World_{name}")
                        world.use_nodes = True
                        scene.world = world
                        nt = world.node_tree
                        nt.nodes.clear()

                        # World nodes with invisible HDRI background
                        env = nt.nodes.new("ShaderNodeTexEnvironment")
                        env.image = bpy.data.images.load(hdri_path)
                        bg = nt.nodes.new("ShaderNodeBackground")
                        bg.inputs[1].default_value = 1.2
                        out = nt.nodes.new("ShaderNodeOutputWorld")
                        nt.links.new(env.outputs["Color"], bg.inputs["Color"])
                        nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

                    # Geometry
                    bpy.ops.mesh.primitive_uv_sphere_add(
                        segments=84, ring_count=32, radius=1,
                        enter_editmode=False, align='WORLD', location=(0,0,0)
                    )
                    sphere = bpy.context.active_object
                    bpy.ops.object.shade_smooth()
                    sphere.data.materials.append(mat)
                    if sphere.name not in scene.collection.objects:
                        scene.collection.objects.link(sphere)

                    # Camera
                    cam_data = bpy.data.cameras.new(f"Cam_{name}")
                    cam = bpy.data.objects.new(f"Cam_{name}", cam_data)
                    scene.collection.objects.link(cam)
                    cam.location = (0, -3.2, 0)
                    cam.rotation_euler = (math.radians(90), 0, 0)
                    scene.camera = cam

                    # Save debug scene if enabled
                    if debug_render_scenes:
                        debug_path = os.path.join(debug_dir, f"Preview_{name}.blend")
                        bpy.ops.wm.save_as_mainfile(filepath=debug_path)
                        log(f"[BAM_SUBPROC] 🛠 Saved debug preview scene: {debug_path}")

                    # Render
                    preview_path = os.path.join(bpy.app.tempdir, f"{name}_preview.png")
                    scene.render.filepath = preview_path
                    vl = scene.view_layers[0]
                    with bpy.context.temp_override(scene=scene, view_layer=vl):
                        bpy.ops.render.render(write_still=True)

                    # Attach to material preview
                    if os.path.exists(preview_path):
                        img = bpy.data.images.load(preview_path)
                        mat.preview_ensure()
                        mat.preview.image_size = (img.size[0], img.size[1])
                        mat.preview.image_pixels_float = list(img.pixels)
                        bpy.data.images.remove(img)

                    log(f"[BAM_SUBPROC] 🖼 Rendered Blender HDRI preview for {name}")

                except Exception:
                    traceback.print_exc()
                    log(f"[BAM_SUBPROC] ⚠ Failed to render HDRI preview for {name}")
                finally:
                    # Cleanup
                    try:
                        if sphere and sphere in bpy.data.objects:
                            bpy.data.objects.remove(sphere, do_unlink=True)
                        if cam and cam in bpy.data.objects:
                            bpy.data.objects.remove(cam, do_unlink=True)
                        if not loaded_template:
                            if world and world in bpy.data.worlds:
                                bpy.data.worlds.remove(world, do_unlink=True)
                            if scene and scene in bpy.data.scenes:
                                bpy.data.scenes.remove(scene, do_unlink=True)
                    except:
                        pass

            def copy_material_textures(mat, lib_dir):
                if not mat.use_nodes:
                    return
                tex_dir = os.path.join(lib_dir, "textures")
                os.makedirs(tex_dir, exist_ok=True)
                for node in mat.node_tree.nodes:
                    if node.type == 'TEX_IMAGE' and node.image and node.image.source == 'FILE':
                        abs_path = bpy.path.abspath(node.image.filepath)
                        if os.path.exists(abs_path):
                            new_path = os.path.join(tex_dir, os.path.basename(abs_path))
                            shutil.copy(abs_path, new_path)
                            node.image.filepath = bpy.path.relpath(new_path, start=lib_file)


            try:
                log("[BAM_SUBPROC] ====== START ======")
                log(f"[BAM_SUBPROC] Target library: {lib_file}")

                os.makedirs(os.path.dirname(lib_file), exist_ok=True)

                temp_new = os.path.join(tempfile.gettempdir(), "_bam_temp_empty.blend")
                bpy.ops.wm.read_homefile(use_empty=True)
                bpy.ops.wm.save_as_mainfile(filepath=temp_new)
                log(f"[BAM_SUBPROC] Temp scene created: {temp_new}")

                open(ready_flag, "w").close()
                log("[BAM_SUBPROC] READY flag created")

                while not os.path.exists(done_flag):
                    time.sleep(0.1)

                log("[BAM_SUBPROC] DONE flag detected. Processing materials...")

                # Load existing library if it exists
                loaded_mats = []
                if os.path.exists(lib_file):
                    with bpy.data.libraries.load(lib_file, link=False) as (df, dt):
                        dt.materials = df.materials or []
                    loaded_mats = dt.materials or []
                    log(f"[BAM_SUBPROC] Loaded {len(loaded_mats)} existing materials from library.")

                by_name = {m.name: m for m in loaded_mats}

                # Load new materials from temp file
                with bpy.data.libraries.load(temp_file, link=False) as (df, dt):
                    dt.materials = df.materials or []
                new_mats = dt.materials or []
                log(f"[BAM_SUBPROC] Loaded {len(new_mats)} new materials from temp file.")

                # Handle overrides and name conflicts
                for mat in new_mats:
                    parts = mat.name.rsplit('.', 1)
                    if len(parts) == 2 and parts[1].isdigit():
                        base_name = parts[0]
                        renamed = True
                    else:
                        base_name = mat.name
                        renamed = False

                    if base_name in by_name:
                        if override_existing:
                            old = by_name[base_name]
                            bpy.data.materials.remove(old)
                            del by_name[base_name]
                            if renamed:
                                mat.name = base_name
                            by_name[base_name] = mat
                            log(f"[BAM_SUBPROC] Overrode existing material: {base_name}")
                        else:
                            bpy.data.materials.remove(mat)
                            log(f"[BAM_SUBPROC] Skipped existing material (no override): {base_name}")
                    else:
                        if renamed:
                            mat.name = base_name
                        by_name[base_name] = mat
                        log(f"[BAM_SUBPROC] Added new material: {base_name}")

                # Load template scene if available
                loaded_template = False
                template_scene = None
                if template_path and os.path.exists(template_path):
                    try:
                        with bpy.data.libraries.load(template_path, link=False) as (df, dt):
                            if df.scenes:
                                dt.scenes = [df.scenes[0]]  # Take the first scene
                        if dt.scenes:
                            template_scene = dt.scenes[0]
                            loaded_template = True
                            log(f"[BAM_SUBPROC] Loaded template scene: {template_scene.name}")
                    except Exception as e:
                        log(f"[BAM_SUBPROC] Failed to load template scene: {e}. Falling back to default creation.")

                # Mark and render previews
                marked, missing = [], []
                for name in material_names:
                    mat = by_name.get(name)
                    if not mat:
                        missing.append(name)
                        continue
                    try:
                        if not getattr(mat, "asset_data", None):
                            mat.asset_mark()
                        mat.use_fake_user = True
                        render_material_preview(mat, name)
                        marked.append(name)
                        log(f"[BAM_SUBPROC] ✅ Marked as asset + fake user: {name}")
                    except Exception:
                        traceback.print_exc()
                        missing.append(name)

                log(f"[BAM_SUBPROC] Summary: marked={len(marked)}, missing={len(missing)}")

                # Optionally copy textures
                if copy_textures:
                    lib_dir = os.path.dirname(lib_file)
                    all_mats = list(by_name.values())
                    for mat in all_mats:
                        copy_material_textures(mat, lib_dir)
                    log("[BAM_SUBPROC] Copied textures to library directory.")

                # Write back to library
                all_mats = list(by_name.values())
                bpy.data.libraries.write(lib_file, set(all_mats), path_remap='RELATIVE')
                log("[BAM_SUBPROC] ✅ Library saved (write-back).")
                log("[BAM_SUBPROC] ====== END ======")

            except Exception:
                traceback.print_exc()
                sys.exit(1)
        ''').replace('{payload}', payload_repr)
        # ========== END WORKER CODE ==========

        with open(job_script, "w", encoding="utf-8") as f:
            f.write(job_code)

        blender_exe = bpy.app.binary_path
        args = [blender_exe, "--background", "--factory-startup", "--python", job_script]
        print("[BAM] 🚀 Launching background Blender subprocess…")
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

        # Wait for READY
        t0 = time.time()
        READY_TIMEOUT = 90.0
        while not os.path.exists(ready_flag):
            if proc.poll() is not None:
                out, err = proc.communicate(timeout=3)
                print(out, err)
                self.report({'ERROR'}, "Subprocess died before READY.")
                shutil.rmtree(ipc_dir, ignore_errors=True)
                os.remove(temp_blend)
                return {'CANCELLED'}
            if time.time() - t0 > READY_TIMEOUT:
                proc.terminate()
                self.report({'ERROR'}, "Timeout waiting READY.")
                shutil.rmtree(ipc_dir, ignore_errors=True)
                os.remove(temp_blend)
                return {'CANCELLED'}
            time.sleep(0.05)

        # Signal done (no loading/writing in main)
        pathlib.Path(done_flag).touch()
        out, err = proc.communicate()
        if out: print(out)
        if err: print(err)
        shutil.rmtree(ipc_dir, ignore_errors=True)
        os.remove(temp_blend)

        if proc.returncode != 0:
            self.report({'ERROR'}, "Subprocess failed — see console.")
            return {'CANCELLED'}

        self.report({'INFO'}, f"✅ Exported {len(selected)} materials to {lib_file_name} and marked as assets with previews.")
        return {'FINISHED'}


# -------------------------------------------------------------------
# UIList for Materials in BAM Material Manager Modal
# -------------------------------------------------------------------
class BAM_UL_Materials(bpy.types.UIList):
    bl_idname = "BAM_UL_Materials"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        mat = item
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            icon_value = layout.icon(mat)
            split = layout.split(factor=0.8)
            split.prop(mat, "name", text="", emboss=False, icon_value=icon_value)
            # чекбокс выбора материала
            row = layout.row(align=True)
            row.prop(mat, '["bam_asset_selected"]', text="")
        elif self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text="", icon_value=layout.icon(mat))


# -------------------------------------------------------------------
# Operators for Select/Deselect All Materials
# -------------------------------------------------------------------
class BAM_OT_SelectAllMaterials(bpy.types.Operator):
    bl_idname = "bam.select_all_materials"
    bl_label = "Select All Materials"

    def execute(self, context):
        for mat in bpy.data.materials:
            mat["bam_asset_selected"] = True
        return {'FINISHED'}


class BAM_OT_DeselectAllMaterials(bpy.types.Operator):
    bl_idname = "bam.deselect_all_materials"
    bl_label = "Deselect All Materials"

    def execute(self, context):
        for mat in bpy.data.materials:
            mat["bam_asset_selected"] = False
        return {'FINISHED'}




def register():
    register_class(BAMMM_MaterialDisplayItem)
    # Register a new property to control the counting of material objects
    bpy.types.Scene.show_material_object_count = bpy.props.BoolProperty(
        name="Show Material Object Count",
        description="Show the count of objects using each material",
        default=False
    )

    bpy.types.Scene.show_selected_materials = bpy.props.BoolProperty(
        name="Show Selected Materials",
        description="Show only materials assigned to selected objects",
        default=False,
        update=update_material_list
    )

    bpy.types.Scene.selected_materials_index = IntProperty()
    bpy.types.Scene.bammm_material_display_items = bpy.props.CollectionProperty(type=BAMMM_MaterialDisplayItem)
    bpy.types.Scene.bammm_material_display_index = bpy.props.IntProperty(
        name="Material Display Index",
        default=0,
        update=update_material_display_selection
    )
    bpy.types.Scene.bammm_recent_material_display_items = bpy.props.CollectionProperty(type=BAMMM_MaterialDisplayItem)
    bpy.types.Scene.bammm_recent_material_display_index = bpy.props.IntProperty(
        name="Recent Material Display Index",
        default=0,
        update=update_recent_material_display_selection
    )
    bpy.types.Scene.bammm_selected_material_display_items = bpy.props.CollectionProperty(type=BAMMM_MaterialDisplayItem)
    bpy.types.Scene.bammm_selected_material_display_index = bpy.props.IntProperty(
        name="Selected Material Display Index",
        default=0,
        update=update_selected_material_display_selection
    )
    bpy.types.Scene.bammm_material_manager_recent_collapsed = bpy.props.BoolProperty(
        name="Collapse Recent Materials",
        description="Collapse or expand recent materials in the Material Manager",
        default=True,
        update=update_material_list
    )
    bpy.types.Scene.bammm_material_manager_selected_collapsed = bpy.props.BoolProperty(
        name="Collapse Selected Materials",
        description="Collapse or expand selected-object materials in the Material Manager",
        default=True,
        update=update_material_list
    )

    bpy.types.Scene.keep_selection = bpy.props.BoolProperty(
        name="Keep Selection",
        description="Keep the previous selection when selecting faces by material",
        default=False
    )

    register_handlers()
    BAM_MaterialManagerCustom_M.register()
    register_class(BAMMM_OT_PipetteApplyMaterial)
    register_class(BAMMM_OT_ShowPreview)
    register_class(BAMMM_OT_UpdCache)
    register_class(BAMMM_UL_list)
    register_class(BAMMM_UL_material_display_list)
    register_class(BAMMM_UL_selected_list) 
    register_class(BAMMM_OT_DuplicateMaterial)
    register_class(BAMMM_OT_add)
    register_class(BAMMM_OT_remove)
    register_class(BAMMM_OT_ReplaceMaterial)
    register_class(BAMMM_MT_ReplaceMenu)
    register_class(BAMMM_OT_RefreshMaterialPreview)
    register_material_manager_button_context_menu()
    register_class(BAMMM_OT_update_textures)
    register_class(BAMMM_OT_DeleteUnusedSlots)
    register_class(BAMMM_OT_DeleteUnusedMaterials)
    register_class(BAMMM_OT_CreateMatSpheres)
    register_class(BAMMM_OT_AssignToSelected)
    register_class(BAMMM_OT_DeleteDuplicateMaterials)
    register_class(BAMMM_OT_SwitchToShaderEditor)
    register_class(BAMMM_OT_CleanAllMaterials)
    register_class(BAMMM_OT_CleanAllMaterialsAndTextures)

    bpy.types.Scene.temp_message = bpy.props.StringProperty()
    bpy.types.Scene.temp_message_start_time = bpy.props.FloatProperty()

    register_class(BAMMM_OT_SelectByMaterial)
    register_class(BAMMM_OT_SelectMaterial)
    register_class(BAMMM_MT_OptionsMenu)
    register_class(BAMMM_MT_SubMenu)
    register_class(BAMMM_PT_MaterialManager)
    register_class(BAMMM_OT_ToggleFakeUser)

    bpy.types.Scene.materials_index = bpy.props.IntProperty(
        update=update_material_manager_preview_selection
    )
    
    register_class(BAMAM_OT_MatsAssetManager)
    register_class(BAMAM_OT_AddMatsToLibrary)
    register_class(BAMAM_OT_ToggleMaterialSelection)
    register_class(BAMAM_OT_ToggleAllMaterials)
    register_class(BAM_UL_Materials)
    register_class(BAM_OT_SelectAllMaterials)
    register_class(BAM_OT_DeselectAllMaterials)


    # Hide buttons 
    bpy.types.Scene.show_advanced_buttons = bpy.props.BoolProperty(
        name="Show Advanced Buttons",
        description="Show or hide advanced buttons in the Material Manager",
        default=True
    )
    
    
    # Adding EnumProperty for material thumbnail mode
    bpy.types.Scene.material_thumbnail_mode = bpy.props.EnumProperty(
        items=[
            ('OFF', 'Thumbnails OFF', ''),
            ('ON', 'Thumbnails ON', '')
        ],
        default='OFF'
    )

    bpy.types.Scene.materials_index = bpy.props.IntProperty(
        update=update_material_manager_preview_selection
    )

    #Texture synchronization checkbox
    bpy.types.Scene.texture_sync_enabled = bpy.props.BoolProperty(
        name="Texture Sync",
        description="Automatically sync textures when their files are updated.",
        default=False,
        update=update_texture_sync_enabled
    )
    
    
    bpy.types.Scene.expand_material_preview = bpy.props.BoolProperty(
        name="Expand Material Preview",
        description="Expand or collapse the Material Preview section",
        default=False
    )
    bpy.types.Scene.bammm_show_fake_user_toggle = bpy.props.BoolProperty(
        name="Enable Fake User Buttons",
        description="Show per-material fake user toggle buttons",
        default=False
    )


    bpy.types.Scene.bam_selected_library = bpy.props.StringProperty(
        name="Selected Library Path",
        description="Path to selected asset library"
    )
    bpy.types.Scene.bam_library_file = bpy.props.StringProperty(
        name="Library File",
        description="Blend file name for saving materials",
        default="BAMMatLib.blend"
    )
    bpy.types.Scene.bam_override_existing = bpy.props.BoolProperty(
        name="Override Existing",
        description="Replace existing materials in the asset library",
        default=True
    )
    bpy.types.Scene.bam_copy_textures = bpy.props.BoolProperty(
        name="Copy Textures",
        description="Copy textures into the asset library folder",
        default=False
    )
    bpy.types.Scene.bam_mat_index = bpy.props.IntProperty()
    
    bpy.types.Scene.bam_render_scene_debug = bpy.props.BoolProperty(
            name="Debug Render Scenes",
            description="Save preview render scenes to project directory if enabled",
            default=False
        )

    reset_material_manager_preview_runtime_state()

def unregister():
    clear_material_manager_preview_icons()
    safe_del_scene_property("show_material_object_count")
    safe_del_scene_property("show_selected_materials")
    safe_del_scene_property("selected_materials_index")
    safe_del_scene_property("bammm_material_display_items")
    safe_del_scene_property("bammm_material_display_index")
    safe_del_scene_property("bammm_recent_material_display_items")
    safe_del_scene_property("bammm_recent_material_display_index")
    safe_del_scene_property("bammm_selected_material_display_items")
    safe_del_scene_property("bammm_selected_material_display_index")
    safe_del_scene_property("bammm_material_manager_recent_collapsed")
    safe_del_scene_property("bammm_material_manager_selected_collapsed")

    unregister_handlers()
    unregister_material_manager_button_context_menu()
    unregister_class(BAMMM_OT_PipetteApplyMaterial)
    unregister_class(BAMMM_OT_ShowPreview)
    unregister_class(BAMMM_OT_UpdCache)
    unregister_class(BAMMM_UL_list)
    unregister_class(BAMMM_UL_material_display_list)
    unregister_class(BAMMM_UL_selected_list)
    unregister_class(BAMMM_OT_DuplicateMaterial)
    unregister_class(BAMMM_OT_add)
    unregister_class(BAMMM_OT_remove)
    unregister_class(BAMMM_OT_ReplaceMaterial)
    unregister_class(BAMMM_MT_ReplaceMenu)
    unregister_class(BAMMM_OT_RefreshMaterialPreview)
    unregister_class(BAMMM_OT_update_textures)
    unregister_class(BAMMM_OT_DeleteUnusedSlots)
    unregister_class(BAMMM_OT_DeleteUnusedMaterials)
    unregister_class(BAMMM_OT_DeleteDuplicateMaterials)
    unregister_class(BAMMM_OT_CreateMatSpheres)
    unregister_class(BAMMM_OT_SwitchToShaderEditor)
    unregister_class(BAMMM_OT_CleanAllMaterials)
    unregister_class(BAMMM_OT_CleanAllMaterialsAndTextures)
    unregister_class(BAMMM_OT_ToggleFakeUser)
   
    safe_del_scene_property("temp_message")
    safe_del_scene_property("temp_message_start_time")

    unregister_class(BAMMM_OT_AssignToSelected)
    unregister_class(BAMMM_OT_SelectByMaterial)
    unregister_class(BAMMM_OT_SelectMaterial)
    unregister_class(BAMMM_MT_OptionsMenu)
    unregister_class(BAMMM_MT_SubMenu)
    unregister_class(BAMMM_PT_MaterialManager)
    try:
        BAM_MaterialManagerCustom_M.unregister()
    except Exception as exc:
        print(f"[BAM] MatDeck unregister failed: {exc}")

    safe_del_scene_property("show_advanced_buttons")
    safe_del_scene_property("material_thumbnail_mode")

    safe_del_scene_property("materials_index")

    safe_del_scene_property("texture_sync_enabled")
    safe_del_scene_property("bammm_show_fake_user_toggle")
    
    safe_del_scene_property("bam_selected_library")
    safe_del_scene_property("bam_library_file")
    safe_del_scene_property("bam_override_existing")
    safe_del_scene_property("bam_copy_textures")

    unregister_class(BAMAM_OT_MatsAssetManager)
    unregister_class(BAMAM_OT_AddMatsToLibrary)
    unregister_class(BAMAM_OT_ToggleMaterialSelection)
    unregister_class(BAMAM_OT_ToggleAllMaterials)
    unregister_class(BAM_UL_Materials)
    unregister_class(BAM_OT_SelectAllMaterials)
    unregister_class(BAM_OT_DeselectAllMaterials)
    
    safe_del_scene_property("bam_mat_index")
    safe_del_scene_property("bam_render_scene_debug")
    unregister_class(BAMMM_MaterialDisplayItem)



if __name__ == "__main__":
    register()
