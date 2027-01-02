from contextlib import contextmanager

import bpy
from bpy.app.handlers import persistent
from mathutils import Vector

from .. import __package__ as ADDON_PACKAGE
from ..projection.BAM_projection_nodes import (
    AUTO_OFFSET_LAYER_PROP,
    AUTO_OFFSET_PROP,
    DATA_TRANSFER_MODIFIER_NAME,
    BAM_DECAL_TARGET_PROP,
    FAST_NODE_GROUP_NAME,
    MODIFIER_NAME,
    NORMAL_TRANSFER_BACKEND_DEFAULT,
    NORMAL_TRANSFER_BACKEND_ITEMS,
    NORMAL_TRANSFER_BACKEND_PROP,
    NORMAL_TRANSFER_BACKEND_VALUE_BY_IDENTIFIER,
    NORMAL_TRANSFER_MIX_MODE_DEFAULT,
    NORMAL_TRANSFER_MIX_MODE_ITEMS,
    NORMAL_TRANSFER_MIX_MODE_PROP,
    PROJECTION_MODE_FAST,
    PROJECTION_MODE_TARGET,
    PROJECTION_MODE_VOLUME,
    SOCKET_CAGE,
    SOCKET_OFFSET,
    SOCKET_SUBDIVIDE,
    SOCKET_TRIANGULATE,
    SOCKET_TRIM,
    VOLUME_NORMAL_TRANSFER_VERTEX_GROUP,
    backface_socket_identifier_for_mode,
    default_normal_transfer_backend_for_decal,
    effective_projection_offset,
    ensure_normal_transfer,
    ensure_projection_node_group,
    modifier_socket_exists,
    normal_transfer_backend_from_decal,
    normal_transfer_mix_mode_from_decal,
    normalize_normal_transfer_backend,
    projection_mode_from_decal,
    projection_mode_from_node_group,
    normalize_normal_transfer_mix_mode,
    set_modifier_socket_value,
)


BAM_DECAL_SOURCE_PROP = "bam_decalit_source"
APPLIED_CAGE_PROP = "_bam_decalit_applied_cage"
_ACTIVE_PREVIEW_UPDATE_SUSPEND_COUNT = 0

DEFAULT_GUIDES = True
DEFAULT_DECALS_TRIM = True
DEFAULT_TRIANGULATE = True
DEFAULT_BACKFACE = False
DEFAULT_INTERACTIVE_FAST_PREVIEW = True
DEFAULT_FAST_ALIGN_SCALE = True
DEFAULT_CAGE = 0.2
DEFAULT_OFFSET = 0.002
DEFAULT_SUBDIVIDE = 0
DEFAULT_SIMPLE_SUBDIVIDE = 3
DEFAULT_OVERLAY_DISTANCE = 0.02
DEFAULT_DECAL_COLLECTION_NAME = "BAM_Decals"
DEFAULT_DECAL_DATA_COLLECTION_NAME = "BAM_DecalsData"
DEFAULT_PREVIEW_RENDER_ENGINE = "EEVEE"
DEFAULT_PREVIEW_SIZE = 256
DEFAULT_PREVIEW_BACKGROUND = "DARK_GRAY"
DEFAULT_LIBRARY_THUMBNAIL_SCALE = 2.5
PREVIEW_BACKGROUND_ITEMS = (
    ("DARK_GRAY", "Dark Gray", "Use the original dark gray backdrop"),
    ("LIGHT_GRAY", "Light Gray", "Make dark decals and low-opacity details easier to see"),
    ("CHECKERBOARD", "Checkerboard", "See decal coverage over alternating gray tiles"),
    ("GRAY_GRADIENT", "Gray Gradient", "Compare decal contrast across a range of gray tones"),
)
PREVIEW_RENDER_ENGINE_ITEMS = (
    ("EEVEE", "Eevee", "Render decal previews with Eevee"),
    ("CYCLES", "Cycles", "Render decal previews with Cycles and retry with Eevee on failure"),
)


def addon_preferences():
    addon = bpy.context.preferences.addons.get(ADDON_PACKAGE)
    return getattr(addon, "preferences", None) if addon is not None else None


def preference_default(prop_name, fallback):
    prefs = addon_preferences()
    if prefs is None:
        return fallback
    return getattr(prefs, prop_name, fallback)


def _stored_value(owner, prop_name, pref_name, fallback):
    if prop_name in owner:
        return owner[prop_name]
    return preference_default(pref_name, fallback)


def _bool_get(prop_name, pref_name, fallback):
    return lambda owner: bool(_stored_value(owner, prop_name, pref_name, fallback))


def _bool_set(prop_name):
    def setter(owner, value):
        owner[prop_name] = bool(value)

    return setter


def _float_get(prop_name, pref_name, fallback):
    return lambda owner: float(_stored_value(owner, prop_name, pref_name, fallback))


def _float_set(prop_name):
    def setter(owner, value):
        owner[prop_name] = float(value)

    return setter


def _int_get(prop_name, pref_name, fallback):
    return lambda owner: int(_stored_value(owner, prop_name, pref_name, fallback))


def _int_set(prop_name):
    def setter(owner, value):
        owner[prop_name] = int(value)

    return setter


def _scene_backface_get(owner):
    return bool(owner.get("bam_decalit_backface", DEFAULT_BACKFACE))


def _object_backface_get(owner):
    if "bam_decalit_backface" in owner.keys():
        return bool(owner["bam_decalit_backface"])
    if is_bam_decal_object(owner):
        return True
    return DEFAULT_BACKFACE


def _object_normal_transfer_backend_get(owner, value, is_set):
    if is_set:
        return value
    return NORMAL_TRANSFER_BACKEND_VALUE_BY_IDENTIFIER[default_normal_transfer_backend_for_decal(owner)]


def _update_bundled_library_visibility(self, _context):
    from ..library import BAM_decal_library

    BAM_decal_library.update_bundled_library_visibility()


def _redraw_viewports(self, context):
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


class BAM_DECALIT_AddonPreferences(bpy.types.AddonPreferences):
    bl_idname = ADDON_PACKAGE

    bam_decalit_default_guides: bpy.props.BoolProperty(
        name="Guides",
        description="Default Guides checkbox value for new BAM Decalit scenes",
        default=DEFAULT_GUIDES,
    )
    bam_decalit_default_decals_trim: bpy.props.BoolProperty(
        name="Decals Trim",
        description="Default Decals Trim checkbox value for new BAM Decalit scenes",
        default=DEFAULT_DECALS_TRIM,
    )
    bam_decalit_default_triangulate: bpy.props.BoolProperty(
        name="Triangulation",
        description="Default Triangulation checkbox value for new BAM Decalit scenes",
        default=DEFAULT_TRIANGULATE,
    )
    bam_decalit_default_interactive_fast_preview: bpy.props.BoolProperty(
        name="Fast Preview",
        description="Default Interactive Fast Preview checkbox value for new BAM Decalit scenes",
        default=DEFAULT_INTERACTIVE_FAST_PREVIEW,
    )
    bam_decalit_surface_uv_projection: bpy.props.BoolProperty(
        name="Surface UV Projection",
        description="Follow surface distances in Target Topology. Turn off to use planar UVs on the next Decal IT confirmation",
        default=True,
    )
    bam_decalit_target_triangulation: bpy.props.BoolProperty(
        name="Match Target Triangulation",
        description="Clip Target Topology against Blender's evaluated triangles. Turn off to restore polygon-based clipping on the next rebuild",
        default=True,
    )
    bam_decalit_default_cage: bpy.props.FloatProperty(
        name="Depth",
        description="Default projection depth distance",
        default=DEFAULT_CAGE,
        min=0.0,
        soft_max=1.0,
        subtype="DISTANCE",
    )
    bam_decalit_default_offset: bpy.props.FloatProperty(
        name="Offset",
        description="Default projected surface offset",
        default=DEFAULT_OFFSET,
        min=0.0,
        soft_max=0.1,
        subtype="DISTANCE",
    )
    bam_decalit_default_subdivide: bpy.props.IntProperty(
        name="Subdivide",
        description="Default target-topology subdivision level",
        default=DEFAULT_SUBDIVIDE,
        min=0,
        max=8,
    )
    bam_decalit_default_simple_subdivide: bpy.props.IntProperty(
        name="Subdivide Simple",
        description="Default simple projection subdivision level",
        default=DEFAULT_SIMPLE_SUBDIVIDE,
        min=0,
        max=8,
    )
    bam_decalit_overlay_distance: bpy.props.FloatProperty(
        name="Overlay Distance",
        description="Base gap above the projected decal, up to 10% of the shorter side. Depth adds up to another 30%",
        default=DEFAULT_OVERLAY_DISTANCE,
        min=0.0,
        soft_max=0.2,
        subtype="DISTANCE",
    )
    bam_decalit_decal_collection_name: bpy.props.StringProperty(
        name="Decal Collection",
        description="Collection name used for placed BAM Decalit objects",
        default=DEFAULT_DECAL_COLLECTION_NAME,
    )
    bam_decalit_data_collection_name: bpy.props.StringProperty(
        name="Data Collection",
        description="Hidden collection name used for BAM Decalit helper objects",
        default=DEFAULT_DECAL_DATA_COLLECTION_NAME,
    )
    bam_decalit_preview_render_engine: bpy.props.EnumProperty(
        name="Preview Render Engine",
        description="Render engine used first when generating decal library previews",
        items=PREVIEW_RENDER_ENGINE_ITEMS,
        default=DEFAULT_PREVIEW_RENDER_ENGINE,
    )
    bam_decalit_default_preview_background: bpy.props.EnumProperty(
        name="Default Background",
        description="Preview background for newly added decals",
        items=PREVIEW_BACKGROUND_ITEMS,
        default=DEFAULT_PREVIEW_BACKGROUND,
    )
    bam_decalit_library_thumbnail_scale: bpy.props.FloatProperty(
        name="Thumbnail Size",
        description="Size of thumbnails and rows in the Decal Library",
        default=DEFAULT_LIBRARY_THUMBNAIL_SCALE,
        min=1.0,
        max=4.0,
        step=25,
        precision=2,
    )
    bam_decalit_show_quick_edit: bpy.props.BoolProperty(
        name="Show Quick Edit Button",
        description="Show an edit button beside the bounds of selected decals in the 3D Viewport",
        default=True,
        update=_redraw_viewports,
    )
    bam_decalit_show_bundled_library: bpy.props.BoolProperty(
        name="Show BAM Test Logos",
        description="Show the built-in BAM TEST Logos collection in the Decal Library picker",
        default=True,
        update=_update_bundled_library_visibility,
    )

    def draw(self, _context):
        layout = self.layout
        checkbox_col = layout.column(align=True)
        checkbox_col.label(text="Default Overlay Toggles")
        checkbox_row = checkbox_col.row(align=True)
        checkbox_left = checkbox_row.column(align=True)
        checkbox_left.prop(self, "bam_decalit_default_guides")
        checkbox_left.prop(self, "bam_decalit_default_decals_trim")
        checkbox_left.prop(self, "bam_decalit_show_quick_edit")
        checkbox_right = checkbox_row.column(align=True)
        checkbox_right.prop(self, "bam_decalit_default_triangulate")
        checkbox_right.prop(self, "bam_decalit_default_interactive_fast_preview")

        values_col = layout.column(align=True)
        values_col.label(text="Default Projection Values")
        values_col.prop(self, "bam_decalit_default_cage")
        values_col.prop(self, "bam_decalit_default_offset")
        values_col.prop(self, "bam_decalit_default_subdivide")
        values_col.prop(self, "bam_decalit_default_simple_subdivide")
        values_col.prop(self, "bam_decalit_surface_uv_projection")
        values_col.prop(self, "bam_decalit_target_triangulation")
        values_col.prop(self, "bam_decalit_overlay_distance")

        collections_col = layout.column(align=True)
        collections_col.label(text="Collection Names")
        collections_col.prop(self, "bam_decalit_decal_collection_name")
        collections_col.prop(self, "bam_decalit_data_collection_name")
        collections_col.prop(self, "bam_decalit_show_bundled_library")

        preview_col = layout.column(align=True)
        preview_col.label(text="Preview Rendering")
        preview_col.prop(self, "bam_decalit_preview_render_engine")
        preview_col.prop(self, "bam_decalit_default_preview_background")


@contextmanager
def suspend_active_preview_updates():
    global _ACTIVE_PREVIEW_UPDATE_SUSPEND_COUNT
    _ACTIVE_PREVIEW_UPDATE_SUSPEND_COUNT += 1
    try:
        yield
    finally:
        _ACTIVE_PREVIEW_UPDATE_SUSPEND_COUNT = max(0, _ACTIVE_PREVIEW_UPDATE_SUSPEND_COUNT - 1)


def active_preview_updates_suspended():
    return _ACTIVE_PREVIEW_UPDATE_SUSPEND_COUNT > 0


def subdivide_default_for_mode(mode):
    if mode == PROJECTION_MODE_FAST:
        return int(preference_default("bam_decalit_default_simple_subdivide", DEFAULT_SIMPLE_SUBDIVIDE))
    return int(preference_default("bam_decalit_default_subdivide", DEFAULT_SUBDIVIDE))


def scene_subdivide_for_mode(scene, mode):
    if mode == PROJECTION_MODE_FAST:
        return int(getattr(scene, "bam_decalit_simple_subdivide_level", subdivide_default_for_mode(mode)))
    return int(getattr(scene, "bam_decalit_target_subdivide_level", subdivide_default_for_mode(mode)))


def set_scene_subdivide_for_mode(scene, mode, value):
    value = int(value)
    if mode == PROJECTION_MODE_FAST:
        scene.bam_decalit_simple_subdivide_level = value
    else:
        scene.bam_decalit_target_subdivide_level = value
    scene.bam_decalit_subdivide_level = value


def sync_active_scene_subdivide(scene):
    scene.bam_decalit_subdivide_level = scene_subdivide_for_mode(
        scene,
        getattr(scene, "bam_decalit_placement_mode", PROJECTION_MODE_TARGET),
    )


def update_target_subdivide(scene, _context):
    if getattr(scene, "bam_decalit_placement_mode", PROJECTION_MODE_TARGET) in {PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME}:
        scene.bam_decalit_subdivide_level = int(scene.bam_decalit_target_subdivide_level)
        update_active_preview_subdivide(scene, _context, int(scene.bam_decalit_target_subdivide_level))


def update_simple_subdivide(scene, _context):
    if getattr(scene, "bam_decalit_placement_mode", PROJECTION_MODE_TARGET) == PROJECTION_MODE_FAST:
        scene.bam_decalit_subdivide_level = int(scene.bam_decalit_simple_subdivide_level)
        update_active_preview_subdivide(scene, _context, int(scene.bam_decalit_simple_subdivide_level))


def active_scene_preview(scene):
    preview = getattr(scene, "bam_decalit_active_preview", None)
    if preview is None or preview.name not in bpy.data.objects:
        return None
    if not is_bam_decal_object(preview):
        return None
    if not preview.get("bam_decalit_is_preview", False):
        return None
    return preview


def _active_preview_target(preview):
    target_name = preview.get("bam_decalit_target")
    if not target_name:
        return None
    target = bpy.data.objects.get(target_name)
    if target is None or target.type != "MESH":
        return None
    return target


def sync_active_preview_topology(context, preview):
    if preview.modifiers.get(MODIFIER_NAME) is None:
        tag_decal_update(preview, context)
        return
    target = _active_preview_target(preview)
    if target is None:
        tag_decal_update(preview, context)
        return
    try:
        from ..modules.BAM_topology import sync_decal_topology_patch
        from ..modules.BAM_volume_mode import sync_volume_patch_for_context
        from ..projection.BAM_projection_nodes import projection_mode_from_decal

        mode = projection_mode_from_decal(preview)
        if mode == PROJECTION_MODE_TARGET:
            cage = float(getattr(preview, "bam_decalit_cage", preview.get("bam_decalit_cage", 0.2)))
            sync_decal_topology_patch(context, preview, target, cage)
        elif mode == PROJECTION_MODE_VOLUME:
            sync_volume_patch_for_context(context, preview, target)
    except Exception as exc:
        print(f"BAM Decalit active preview topology sync failed: {exc}")
    tag_decal_update(preview, context)


def update_active_preview_dimensions(scene, context):
    if active_preview_updates_suspended():
        return
    preview = active_scene_preview(scene)
    if preview is None:
        return
    try:
        from ..modules.BAM_decal_objects import set_decal_dimensions

        set_decal_dimensions(preview, scene.bam_decalit_width, scene.bam_decalit_height)
    except Exception as exc:
        print(f"BAM Decalit active preview dimensions update failed: {exc}")
        return
    sync_active_preview_topology(context, preview)


def update_active_preview_cage(scene, context):
    if active_preview_updates_suspended():
        return
    preview = active_scene_preview(scene)
    if preview is None:
        return
    value = float(scene.bam_decalit_cage)
    if hasattr(preview, "bam_decalit_cage"):
        preview.bam_decalit_cage = value
    else:
        preview["bam_decalit_cage"] = value
        preview[APPLIED_CAGE_PROP] = value
    sync_active_preview_topology(context, preview)


def update_active_preview_offset(scene, context):
    if active_preview_updates_suspended():
        return
    preview = active_scene_preview(scene)
    if preview is None:
        return
    value = float(scene.bam_decalit_offset)
    if hasattr(preview, "bam_decalit_offset"):
        preview.bam_decalit_offset = value
    else:
        preview["bam_decalit_offset"] = value
        update_decal_projection_settings(preview, context)


def update_active_preview_auto_offset(scene, _context):
    if active_preview_updates_suspended():
        return
    preview = active_scene_preview(scene)
    if preview is not None:
        preview.bam_decalit_auto_offset = scene.bam_decalit_auto_offset


def update_active_preview_subdivide(scene, context, value):
    if active_preview_updates_suspended():
        return
    preview = active_scene_preview(scene)
    if preview is None:
        return
    value = int(value)
    if hasattr(preview, "bam_decalit_subdivide_level"):
        preview.bam_decalit_subdivide_level = value
    else:
        preview["bam_decalit_subdivide_level"] = value
        update_decal_projection_settings(preview, context)


def update_active_preview_trim(scene, context):
    if active_preview_updates_suspended():
        return
    preview = active_scene_preview(scene)
    if preview is None:
        return
    value = bool(scene.bam_decalit_decals_trim)
    if hasattr(preview, "bam_decalit_decals_trim"):
        preview.bam_decalit_decals_trim = value
    else:
        preview["bam_decalit_decals_trim"] = value
        update_decal_projection_settings(preview, context)


def update_active_preview_triangulate(scene, context):
    if active_preview_updates_suspended():
        return
    preview = active_scene_preview(scene)
    if preview is None:
        return
    value = bool(scene.bam_decalit_triangulate)
    if hasattr(preview, "bam_decalit_triangulate"):
        preview.bam_decalit_triangulate = value
    else:
        preview["bam_decalit_triangulate"] = value
        update_decal_projection_settings(preview, context)


def selected_bam_decal_object(context):
    obj = getattr(context, "object", None)
    if not is_bam_decal_object(obj):
        return None
    try:
        if not obj.select_get():
            return None
    except (AttributeError, RuntimeError):
        pass
    return obj


def set_decal_normal_transfer_mix_mode(obj, value, context):
    value = normalize_normal_transfer_mix_mode(value)
    if hasattr(obj, NORMAL_TRANSFER_MIX_MODE_PROP):
        setattr(obj, NORMAL_TRANSFER_MIX_MODE_PROP, value)
    else:
        obj[NORMAL_TRANSFER_MIX_MODE_PROP] = value
        update_decal_normal_transfer_settings(obj, context)


def set_decal_normal_transfer_backend(obj, value, context):
    value = normalize_normal_transfer_backend(value)
    if hasattr(obj, NORMAL_TRANSFER_BACKEND_PROP):
        setattr(obj, NORMAL_TRANSFER_BACKEND_PROP, value)
    else:
        obj[NORMAL_TRANSFER_BACKEND_PROP] = value
        update_decal_normal_transfer_settings(obj, context)


def update_active_preview_normal_transfer_mix_mode(scene, context):
    if active_preview_updates_suspended():
        return
    preview = active_scene_preview(scene)
    value = normalize_normal_transfer_mix_mode(scene.bam_decalit_normal_transfer_mix_mode)
    if preview is not None:
        set_decal_normal_transfer_mix_mode(preview, value, context)
        return
    selected = selected_bam_decal_object(context)
    if selected is not None:
        set_decal_normal_transfer_mix_mode(selected, value, context)


def update_active_preview_normal_transfer_backend(scene, context):
    if active_preview_updates_suspended():
        return
    preview = active_scene_preview(scene)
    value = normalize_normal_transfer_backend(scene.bam_decalit_normal_transfer_backend)
    if preview is not None:
        set_decal_normal_transfer_backend(preview, value, context)
        return
    selected = selected_bam_decal_object(context)
    if selected is not None:
        set_decal_normal_transfer_backend(selected, value, context)


def update_active_preview_backface(scene, context):
    if active_preview_updates_suspended():
        return
    preview = active_scene_preview(scene)
    if preview is None:
        return
    preview["bam_decalit_backface"] = bool(scene.bam_decalit_backface)
    update_decal_projection_settings(preview, context)
    sync_active_preview_topology(context, preview)


def poll_mesh_object(_self, obj):
    return obj is not None and obj.type == "MESH"


def is_bam_decal_object(obj):
    return obj is not None and obj.type == "MESH" and obj.get(BAM_DECAL_SOURCE_PROP) is not None


def tag_decal_update(obj, context):
    obj.update_tag(refresh={"OBJECT", "DATA"})
    if obj.data is not None:
        obj.data.update_tag()
    if context and context.view_layer:
        context.view_layer.update()


def update_decal_projection_settings(obj, context):
    modifier = obj.modifiers.get(MODIFIER_NAME)
    if modifier is None or modifier.type != "NODES" or modifier.node_group is None:
        return
    mode = projection_mode_from_node_group(modifier.node_group)
    if mode == PROJECTION_MODE_FAST and modifier.node_group.name == FAST_NODE_GROUP_NAME:
        ensure_projection_node_group(PROJECTION_MODE_FAST)
    if modifier_socket_exists(modifier, SOCKET_OFFSET):
        set_modifier_socket_value(modifier, SOCKET_OFFSET, effective_projection_offset(obj, obj.bam_decalit_offset))
    if modifier_socket_exists(modifier, SOCKET_SUBDIVIDE):
        set_modifier_socket_value(modifier, SOCKET_SUBDIVIDE, int(obj.bam_decalit_subdivide_level))
    if modifier_socket_exists(modifier, SOCKET_TRIM):
        set_modifier_socket_value(modifier, SOCKET_TRIM, bool(obj.bam_decalit_decals_trim))
    if mode != PROJECTION_MODE_FAST and modifier_socket_exists(modifier, SOCKET_TRIANGULATE):
        set_modifier_socket_value(modifier, SOCKET_TRIANGULATE, bool(obj.bam_decalit_triangulate))
    backface_socket = backface_socket_identifier_for_mode(mode)
    if modifier_socket_exists(modifier, backface_socket):
        set_modifier_socket_value(modifier, backface_socket, bool(obj.get("bam_decalit_backface", True)))
    tag_decal_update(obj, context)


def update_decal_auto_offset(obj, context):
    if obj.bam_decalit_auto_offset and context is not None and context.view_layer is not None:
        from ..modules.BAM_decal_objects import refresh_decal_auto_offset

        refresh_decal_auto_offset(context, obj, _active_preview_target(obj))
    update_decal_projection_settings(obj, context)


def update_decal_manual_offset(obj, context):
    if AUTO_OFFSET_LAYER_PROP in obj:
        del obj[AUTO_OFFSET_LAYER_PROP]
    update_decal_projection_settings(obj, context)


def update_decal_normal_transfer_settings(obj, context):
    if not is_bam_decal_object(obj):
        return
    projection_modifier = obj.modifiers.get(MODIFIER_NAME)
    target_name = obj.get("bam_decalit_target")
    source = bpy.data.objects.get(target_name) if target_name else None
    if source is None:
        existing_modifier = obj.modifiers.get(DATA_TRANSFER_MODIFIER_NAME)
        source = getattr(existing_modifier, "object", None)
    if source is None or source.type != "MESH":
        return
    # Persist the resolved target so legacy decals remain switchable after the
    # Data Transfer modifier is replaced by the Geometry Nodes backend.
    if not obj.get(BAM_DECAL_TARGET_PROP):
        obj[BAM_DECAL_TARGET_PROP] = source.name
    vertex_group = VOLUME_NORMAL_TRANSFER_VERTEX_GROUP if projection_mode_from_decal(obj) == PROJECTION_MODE_VOLUME else ""
    ensure_normal_transfer(
        obj,
        source,
        after_modifier=projection_modifier,
        vertex_group=vertex_group,
        mix_mode=normal_transfer_mix_mode_from_decal(obj),
        backend=normal_transfer_backend_from_decal(obj),
    )
    tag_decal_update(obj, context)


def update_decal_cage(obj, context):
    modifier = obj.modifiers.get(MODIFIER_NAME)
    if not is_bam_decal_object(obj) and modifier is None:
        return
    new_cage = float(obj.bam_decalit_cage)
    old_cage = float(obj.get(APPLIED_CAGE_PROP, new_cage))
    delta = new_cage - old_cage
    # The modal operator updates the view layer after syncing the projection.
    # Keep the transform available for move sockets before that single update.
    deferred = (active_preview_updates_suspended() and obj.get("bam_decalit_is_preview")
                and obj.parent is None and not obj.constraints)
    if abs(delta) > 1e-9:
        normal = obj.matrix_world.to_3x3() @ Vector((0.0, 0.0, 1.0))
        if normal.length > 1e-9:
            normal.normalize()
            if deferred:
                obj.matrix_world.translation += normal * delta
            else:
                obj.location = obj.location + normal * delta
    if (
        modifier is not None
        and modifier.type == "NODES"
        and projection_mode_from_node_group(modifier.node_group) != PROJECTION_MODE_FAST
        and modifier_socket_exists(modifier, SOCKET_CAGE)
    ):
        set_modifier_socket_value(modifier, SOCKET_CAGE, new_cage)
    obj[APPLIED_CAGE_PROP] = new_cage
    if deferred:
        return
    tag_decal_update(obj, context)
    if abs(delta) > 1e-9 and not obj.get("bam_decalit_is_preview") and obj.get("bam_decalit_topology_patch"):
        sync_active_preview_topology(context, obj)


@persistent
def _reset_unavailable_placement_modes(_dummy: object) -> None:
    # Blender reads an obsolete saved enum value as an empty identifier.
    for scene in getattr(bpy.data, "scenes", ()):
        if not scene.bam_decalit_placement_mode:
            scene.bam_decalit_placement_mode = PROJECTION_MODE_TARGET


def register():
    bpy.utils.register_class(BAM_DECALIT_AddonPreferences)
    bpy.types.Scene.bam_decalit_source = bpy.props.PointerProperty(
        name="Decal Mesh",
        description="Flat mesh object used as the decal source",
        type=bpy.types.Object,
        poll=poll_mesh_object,
    )
    bpy.types.Scene.bam_decalit_active_preview = bpy.props.PointerProperty(
        name="Active BAM Decalit Preview",
        description="Current modal preview decal being edited before Enter",
        type=bpy.types.Object,
    )
    bpy.types.Scene.bam_decalit_width = bpy.props.FloatProperty(
        name="Width",
        description="Decal width in local X",
        default=2.0,
        min=0.001,
        soft_max=100.0,
        subtype="DISTANCE",
        update=update_active_preview_dimensions,
    )
    bpy.types.Scene.bam_decalit_height = bpy.props.FloatProperty(
        name="Height",
        description="Decal height in local Y",
        default=2.0,
        min=0.001,
        soft_max=100.0,
        subtype="DISTANCE",
        update=update_active_preview_dimensions,
    )
    bpy.types.Scene.bam_decalit_subdivide_level = bpy.props.IntProperty(
        name="Subdivide",
        description="Simple subdivision level before ray projection",
        default=DEFAULT_SUBDIVIDE,
        min=0,
        max=8,
        get=_int_get("bam_decalit_subdivide_level", "bam_decalit_default_subdivide", DEFAULT_SUBDIVIDE),
        set=_int_set("bam_decalit_subdivide_level"),
    )
    bpy.types.Scene.bam_decalit_target_subdivide_level = bpy.props.IntProperty(
        name="Subdivide",
        description="Subdivision level for target-topology Decal IT mode",
        default=DEFAULT_SUBDIVIDE,
        min=0,
        max=8,
        get=_int_get("bam_decalit_target_subdivide_level", "bam_decalit_default_subdivide", DEFAULT_SUBDIVIDE),
        set=_int_set("bam_decalit_target_subdivide_level"),
        update=update_target_subdivide,
    )
    bpy.types.Scene.bam_decalit_simple_subdivide_level = bpy.props.IntProperty(
        name="Subdivide",
        description="Subdivision level for Decal It Simple mode",
        default=DEFAULT_SIMPLE_SUBDIVIDE,
        min=0,
        max=8,
        get=_int_get("bam_decalit_simple_subdivide_level", "bam_decalit_default_simple_subdivide", DEFAULT_SIMPLE_SUBDIVIDE),
        set=_int_set("bam_decalit_simple_subdivide_level"),
        update=update_simple_subdivide,
    )
    bpy.types.Scene.bam_decalit_placement_mode = bpy.props.EnumProperty(
        name="Decal IT Mode",
        description="Projection strategy used by the main Decal IT button",
        items=(
            (PROJECTION_MODE_TARGET, "Decal It", "Use the target mesh topology as decal geometry"),
            (PROJECTION_MODE_FAST, "Decal It Simple", "Use the decal mesh geometry and apply subdivision before projection"),
            (PROJECTION_MODE_VOLUME, "Decal IT Volume (BETA)", "Project flat contact topology while preserving raised source volume"),
        ),
        default=PROJECTION_MODE_TARGET,
    )
    bpy.types.Scene.bam_decalit_cage = bpy.props.FloatProperty(
        name="Depth",
        description="Distance from the surface used as the projection depth",
        default=DEFAULT_CAGE,
        min=0.0,
        soft_max=1.0,
        subtype="DISTANCE",
        get=_float_get("bam_decalit_cage", "bam_decalit_default_cage", DEFAULT_CAGE),
        set=_float_set("bam_decalit_cage"),
        update=update_active_preview_cage,
    )
    bpy.types.Scene.bam_decalit_offset = bpy.props.FloatProperty(
        name="Offset",
        description="Small offset along the hit normal to prevent z-fighting",
        default=DEFAULT_OFFSET,
        min=0.0,
        soft_max=0.1,
        subtype="DISTANCE",
        get=_float_get("bam_decalit_offset", "bam_decalit_default_offset", DEFAULT_OFFSET),
        set=_float_set("bam_decalit_offset"),
        update=update_active_preview_offset,
    )
    bpy.types.Scene.bam_decalit_auto_offset = bpy.props.BoolProperty(
        name="Auto Offset",
        description="Separate overlapping decals on the same surface. In Edit Mode, hold Shift and drag the blue Z handle to change layer",
        default=True,
        get=lambda scene: bool(scene.get(AUTO_OFFSET_PROP, True)),
        set=_bool_set(AUTO_OFFSET_PROP),
        update=update_active_preview_auto_offset,
    )
    bpy.types.Scene.bam_decalit_guides = bpy.props.BoolProperty(
        name="Guides",
        description="Show BAM Decalit viewport guide hints while moving a decal",
        default=DEFAULT_GUIDES,
        get=_bool_get("bam_decalit_guides", "bam_decalit_default_guides", DEFAULT_GUIDES),
        set=_bool_set("bam_decalit_guides"),
    )
    bpy.types.Scene.bam_decalit_decals_trim = bpy.props.BoolProperty(
        name="Decals Trim",
        description="Trim decal geometry where projection raycast misses the target",
        default=DEFAULT_DECALS_TRIM,
        get=_bool_get("bam_decalit_decals_trim", "bam_decalit_default_decals_trim", DEFAULT_DECALS_TRIM),
        set=_bool_set("bam_decalit_decals_trim"),
        update=update_active_preview_trim,
    )
    bpy.types.Scene.bam_decalit_backface = bpy.props.BoolProperty(
        name="BackFace",
        description="Allow projection onto back-facing target polygons",
        default=DEFAULT_BACKFACE,
        get=_scene_backface_get,
        set=_bool_set("bam_decalit_backface"),
        update=update_active_preview_backface,
    )
    bpy.types.Scene.bam_decalit_triangulate = bpy.props.BoolProperty(
        name="Triangulation",
        description="Triangulate target-topology decal geometry in Geometry Nodes",
        default=DEFAULT_TRIANGULATE,
        get=_bool_get("bam_decalit_triangulate", "bam_decalit_default_triangulate", DEFAULT_TRIANGULATE),
        set=_bool_set("bam_decalit_triangulate"),
        update=update_active_preview_triangulate,
    )
    bpy.types.Scene.bam_decalit_normal_transfer_mix_mode = bpy.props.EnumProperty(
        name="Normal Transfer",
        description="Data Transfer mix mode used when transferring target normals to the decal",
        items=NORMAL_TRANSFER_MIX_MODE_ITEMS,
        default=NORMAL_TRANSFER_MIX_MODE_DEFAULT,
        update=update_active_preview_normal_transfer_mix_mode,
    )
    bpy.types.Scene.bam_decalit_normal_transfer_backend = bpy.props.EnumProperty(
        name="Normal Transfer Type",
        description="Choose the implementation used to transfer target normals",
        items=NORMAL_TRANSFER_BACKEND_ITEMS,
        default=NORMAL_TRANSFER_BACKEND_DEFAULT,
        update=update_active_preview_normal_transfer_backend,
    )
    bpy.types.Scene.bam_decalit_hide_new_backfaces = bpy.props.BoolProperty(
        name="Hide Backfaces on New Decals",
        description="Make the back of a new decal transparent as soon as its preview touches a surface. The library material stays unchanged",
        default=True,
    )
    bpy.types.Scene.bam_decalit_fast_align_scale = bpy.props.BoolProperty(
        name="FastAlign+Scale",
        description="Scale decal width to the distance between Fast Align points",
        default=DEFAULT_FAST_ALIGN_SCALE,
    )
    bpy.types.Scene.bam_decalit_interactive_fast_preview = bpy.props.BoolProperty(
        name="Interactive Fast Preview",
        description="Use fast projection while dragging Target Topology decals, then rebuild target topology on release/apply",
        default=DEFAULT_INTERACTIVE_FAST_PREVIEW,
        get=_bool_get(
            "bam_decalit_interactive_fast_preview",
            "bam_decalit_default_interactive_fast_preview",
            DEFAULT_INTERACTIVE_FAST_PREVIEW,
        ),
        set=_bool_set("bam_decalit_interactive_fast_preview"),
    )
    bpy.types.Scene.bam_decalit_preview_size = bpy.props.IntProperty(
        name="Preview",
        description="Resolution for new and refreshed previews. Larger cached previews are reused",
        default=DEFAULT_PREVIEW_SIZE,
        min=DEFAULT_PREVIEW_SIZE,
        max=1024,
        soft_min=DEFAULT_PREVIEW_SIZE,
        soft_max=1024,
    )
    bpy.types.Object.bam_decalit_cage = bpy.props.FloatProperty(
        name="Depth",
        description="Distance from the surface used as the projection depth",
        default=DEFAULT_CAGE,
        min=0.0,
        soft_max=1.0,
        subtype="DISTANCE",
        get=_float_get("bam_decalit_cage", "bam_decalit_default_cage", DEFAULT_CAGE),
        set=_float_set("bam_decalit_cage"),
        update=update_decal_cage,
    )
    bpy.types.Object.bam_decalit_offset = bpy.props.FloatProperty(
        name="Offset",
        description="Small projected surface offset to prevent z-fighting",
        default=DEFAULT_OFFSET,
        min=0.0,
        soft_max=0.1,
        subtype="DISTANCE",
        get=_float_get("bam_decalit_offset", "bam_decalit_default_offset", DEFAULT_OFFSET),
        set=_float_set("bam_decalit_offset"),
        update=update_decal_manual_offset,
    )
    bpy.types.Object.bam_decalit_auto_offset = bpy.props.BoolProperty(
        name="Auto Offset",
        description="Separate overlapping decals on the same surface. In Edit Mode, hold Shift and drag the blue Z handle to change layer",
        get=lambda obj: bool(obj.get(AUTO_OFFSET_PROP, False)),
        set=_bool_set(AUTO_OFFSET_PROP),
        update=update_decal_auto_offset,
    )
    bpy.types.Object.bam_decalit_subdivide_level = bpy.props.IntProperty(
        name="Subdivide",
        description="Simple subdivision level before ray projection",
        default=DEFAULT_SUBDIVIDE,
        min=0,
        max=8,
        get=_int_get("bam_decalit_subdivide_level", "bam_decalit_default_subdivide", DEFAULT_SUBDIVIDE),
        set=_int_set("bam_decalit_subdivide_level"),
        update=update_decal_projection_settings,
    )
    bpy.types.Object.bam_decalit_decals_trim = bpy.props.BoolProperty(
        name="Decals Trim",
        description="Trim decal geometry where projection raycast misses the target",
        default=DEFAULT_DECALS_TRIM,
        get=_bool_get("bam_decalit_decals_trim", "bam_decalit_default_decals_trim", DEFAULT_DECALS_TRIM),
        set=_bool_set("bam_decalit_decals_trim"),
        update=update_decal_projection_settings,
    )
    bpy.types.Object.bam_decalit_backface = bpy.props.BoolProperty(
        name="BackFace",
        description="Allow projection onto back-facing target polygons",
        default=DEFAULT_BACKFACE,
        get=_object_backface_get,
        set=_bool_set("bam_decalit_backface"),
        update=update_decal_projection_settings,
    )
    bpy.types.Object.bam_decalit_triangulate = bpy.props.BoolProperty(
        name="Triangulation",
        description="Triangulate target-topology decal geometry in Geometry Nodes",
        default=DEFAULT_TRIANGULATE,
        get=_bool_get("bam_decalit_triangulate", "bam_decalit_default_triangulate", DEFAULT_TRIANGULATE),
        set=_bool_set("bam_decalit_triangulate"),
        update=update_decal_projection_settings,
    )
    bpy.types.Object.bam_decalit_normal_transfer_mix_mode = bpy.props.EnumProperty(
        name="Normal Transfer",
        description="Data Transfer mix mode used when transferring target normals to this decal",
        items=NORMAL_TRANSFER_MIX_MODE_ITEMS,
        default=NORMAL_TRANSFER_MIX_MODE_DEFAULT,
        update=update_decal_normal_transfer_settings,
    )
    bpy.types.Object.bam_decalit_normal_transfer_backend = bpy.props.EnumProperty(
        name="Normal Transfer Type",
        description="Implementation used to transfer target normals to this decal",
        items=NORMAL_TRANSFER_BACKEND_ITEMS,
        default=NORMAL_TRANSFER_BACKEND_DEFAULT,
        get_transform=_object_normal_transfer_backend_get,
        update=update_decal_normal_transfer_settings,
    )
    _reset_unavailable_placement_modes(None)
    if _reset_unavailable_placement_modes not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_reset_unavailable_placement_modes)


def unregister():
    if _reset_unavailable_placement_modes in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_reset_unavailable_placement_modes)
    for prop_name in (
        "bam_decalit_source",
        "bam_decalit_active_preview",
        "bam_decalit_width",
        "bam_decalit_height",
        "bam_decalit_subdivide_level",
        "bam_decalit_target_subdivide_level",
        "bam_decalit_simple_subdivide_level",
        "bam_decalit_placement_mode",
        "bam_decalit_cage",
        "bam_decalit_offset",
        AUTO_OFFSET_PROP,
        "bam_decalit_guides",
        "bam_decalit_decals_trim",
        "bam_decalit_backface",
        "bam_decalit_triangulate",
        "bam_decalit_normal_transfer_mix_mode",
        "bam_decalit_normal_transfer_backend",
        "bam_decalit_fast_align_scale",
        "bam_decalit_hide_new_backfaces",
        "bam_decalit_interactive_fast_preview",
        "bam_decalit_preview_size",
    ):
        if hasattr(bpy.types.Scene, prop_name):
            delattr(bpy.types.Scene, prop_name)
    for prop_name in (
        "bam_decalit_cage",
        "bam_decalit_offset",
        AUTO_OFFSET_PROP,
        "bam_decalit_subdivide_level",
        "bam_decalit_decals_trim",
        "bam_decalit_backface",
        "bam_decalit_triangulate",
        "bam_decalit_normal_transfer_mix_mode",
        "bam_decalit_normal_transfer_backend",
    ):
        if hasattr(bpy.types.Object, prop_name):
            delattr(bpy.types.Object, prop_name)
    try:
        bpy.utils.unregister_class(BAM_DECALIT_AddonPreferences)
    except RuntimeError:
        pass
