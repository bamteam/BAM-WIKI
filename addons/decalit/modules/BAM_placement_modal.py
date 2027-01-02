import time
from bisect import bisect_right
from dataclasses import dataclass

import bpy
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from ..overlay import BAM_overlay as overlay
from ..library.BAM_decal_library import (
    active_decal_item,
    ensure_active_decal_source_loaded,
    ensure_decal_item_source_loaded,
    select_decal_index,
    selected_card_indices,
)
from ..core.BAM_decal_names import decal_name, unique_decal_name
from ..core.BAM_placement_math import surface_matrix_preserving_tangent
from ..projection.BAM_projection_nodes import (
    AUTO_OFFSET_LAYER_PROP,
    AUTO_OFFSET_PROP,
    DEFAULT_PROJECTION_MODE,
    PROJECTION_MODE_FAST,
    PROJECTION_MODE_PROP,
    PROJECTION_MODE_TARGET,
    PROJECTION_MODE_VOLUME,
    NORMAL_TRANSFER_BACKEND_GEOMETRY_NODES,
    can_use_local_raycast,
    normal_transfer_backend_from_decal,
    uniform_target_metric,
    ensure_projection_modifier,
    effective_projection_offset,
    projection_mode_from_decal,
)
from ..core.BAM_properties import (
    APPLIED_CAGE_PROP,
    scene_subdivide_for_mode,
    set_scene_subdivide_for_mode,
    suspend_active_preview_updates,
    sync_active_scene_subdivide,
)
from .BAM_carve import apply_decal_carve_polygon_screen, remove_decal_carve_objects, sync_projection_carve_objects
from .BAM_decal_objects import (
    decal_hides_backfaces,
    finish_decal_materials,
    set_decal_backfaces,
    can_edit_existing_decal,
    cleanup_orphan_decal_data_helpers,
    clear_active_preview,
    create_decal_instance,
    decal_backface_setting,
    decal_projection_surface,
    decal_setting,
    existing_decal_target,
    flip_decal_horizontally,
    flip_decal_vertically,
    flip_mirror_mesh_for_projection_mode,
    overlapping_projection_offsets,
    prepare_existing_decal_for_edit,
    projection_layer_gap,
    projection_offset_for_layer,
    refresh_decal_auto_offset,
    set_active_preview,
    set_decal_dimensions,
    set_scene_preview_value,
    source_decal_dimensions,
    sync_decal_auto_offset,
    sync_decal_projection,
)
from .BAM_drag_surface import preview_surface
from .BAM_modal_math import (
    alignment_width_from_points,
    anchored_side_resize_matrix,
    anchored_resize_matrix,
    automatic_move_axis,
    depth_from_drag,
    axis_drag_units_from_mouse_delta,
    axis_move_matrix_from_delta,
    axis_offset_from_delta,
    axis_pixels_per_unit,
    axis_plane_drag_units_from_mouse_delta,
    axis_plane_move_matrix_from_delta,
    axis_scale_factor_from_mouse_delta,
    axis_z_adjust_mode_from_event,
    batch_card_layout,
    initial_place_click_state,
    local_corner,
    local_side_midpoint,
    move_activation_state,
    move_local_offset_from_hit,
    move_matrix_from_hit,
    opposite_handle,
    opposite_side,
    projected_move_axes,
    resize_dimensions_from_screen_delta,
    resize_dimensions_from_side_delta,
    rotated_matrix_around_local_axis,
    rotated_matrix_around_local_z,
    rotation_hud_text,
    scene_rotation_snap_step,
    screen_angle,
    should_begin_alignment_on_surface_click,
    should_pass_through_event_outside_view,
    should_pass_through_view_navigation,
    should_reposition_on_surface_click,
    snapped_angle_delta,
    sticky_move_activation_state,
    sticky_wheel_delta,
    top_edge_alignment_matrix,
    wheel_adjust_keys_for_event,
    wheel_adjust_requires_topology_sync,
    wheel_adjusted_angle,
    wheel_adjusted_float,
    wheel_adjusted_int,
    wheel_scaled_dimensions,
)
from .BAM_modal_state import (
    apply_button_visible,
    axis_gizmo_mode_after_key,
    body_press_action,
    cursor_for_bottom_overlay_hover,
    edit_mode_initial_motion_state,
    hold_move_distance_counts_as_drag,
    interactive_realtime_projection_mode,
    is_mouse_move_event,
    movement_status_text,
    right_mouse_exits_carve_only,
    should_apply_button_confirm,
    should_handle_move_wheel,
    should_process_surface_move_event,
    should_remember_hover_mouse,
    should_start_sticky_from_hold_release,
    should_toggle_bottom_overlay_button,
    should_toggle_bottom_overlay_checkbox,
    should_update_surface_on_mousemove,
    sticky_move_after_body_click,
    sticky_move_initial_hud_text,
    toggle_bottom_overlay_checkbox,
    topology_patch_sync_due,
    wheel_adjust_mode_from_keys,
)
from .BAM_object_utils import tag_realtime_projection_update
from .BAM_normal_update import update_scene_decal_normals
from .BAM_operator_constants import (
    AXIS_Z_ADJUST_CAGE,
    AXIS_Z_ADJUST_OFFSET,
    BODY_PRESS_END_STICKY,
    DRAG_ALIGN,
    DRAG_AXIS_MOVE,
    DRAG_AXIS_PLANE,
    DRAG_AXIS_SCALE,
    DRAG_MOVE,
    DRAG_RESIZE,
    DRAG_ROTATE,
    DRAG_SIDE_SCALE,
    EDIT_STATUS_TEXT,
    HOTKEY_MOVE_STATUS_TEXT,
    DECAL_COLLECTION_NAME,
    PROP_BAKED,
    PROP_CARVE_CUTTER,
    PROP_CARVE_HELPER,
    PROP_HEIGHT,
    PROP_PREVIEW,
    PROP_SOURCE,
    PROP_SURFACE_UV_VERSION,
    PROP_TARGET,
    PROP_TOPOLOGY_PATCH,
    PROP_TOPOLOGY_PATCH_HELPER,
    PROP_WIDTH,
    STICKY_CAGE_STEP,
    STICKY_MOVE_CLICK_THRESHOLD,
    STICKY_OFFSET_STEP,
    STICKY_SCALE_STEP,
    SUBDIVIDE_MAX,
    SUBDIVIDE_MIN,
    SURFACE_UV_VERSION,
    WHEEL_ADJUST_CAGE,
    WHEEL_ADJUST_KEY_TYPES,
    WHEEL_ADJUST_OFFSET,
    WHEEL_ADJUST_ROTATE,
    WHEEL_ADJUST_SUBDIVIDE,
    decal_collection_name,
    decal_footprint_center,
)
from .BAM_surface import (
    fit_batch_to_surface,
    high_poly_fallback_prompt_needed,
    mark_high_poly_fallback_prompted,
    mesh_polygon_count,
    projection_mode_for_target,
    raycast_object_world,
    should_try_target_raycast,
    validate_batch_projection,
)
from .BAM_status_bar import clear_status_hints, set_status_hints
from .BAM_topology import (
    clear_topology_target_cache,
    remove_decal_topology_patch_object,
    surface_uv_enabled,
    sync_decal_topology_patch,
)
from .BAM_volume_mode import (
    is_volume_projection_mode,
    sync_volume_patch_for_context,
    volume_modifier_target_and_mode,
)


EMPTY_DECAL_LIBRARY_MESSAGE = "Add a decal or choose a collection with decals"
_placement_sessions = {}


def sidebar_drag_session(context):
    session = _placement_sessions.get(context.window.as_pointer())
    if (session and session._placement_area == context.area.as_pointer()
            and session._sidebar_decal_index >= 0):
        return session
    return None


def sidebar_edit_session(context, preview):
    session = _placement_sessions.get(context.window.as_pointer())
    if (
        session is not None
        and session._placement_area == context.area.as_pointer()
        and session.preview == preview
        and session._is_edit_mode
        and session._is_locked
        and session._drag_mode is None
        and not session._carve_mode
        and not session._hotkey_scale_active
        and not session._hotkey_rotate_active
        and session.target is not None
    ):
        return session
    return None


def _track_placement(context, session):
    if not bpy.app.background:
        session._placement_window = context.window.as_pointer()
        session._placement_area = context.area.as_pointer() if context.area is not None else None
        _placement_sessions[session._placement_window] = session


@bpy.app.handlers.persistent
def _clear_placement_sessions(_dummy):
    for session in _placement_sessions.values():
        if session._draw_handle is not None:
            overlay.remove_draw_handler(session._draw_handle)
            session._draw_handle = None
    _placement_sessions.clear()


def _placement_source(context, sidebar_index, report):
    if sidebar_index >= 0:
        decals = context.scene.bam_decalit_decals
        if sidebar_index >= len(decals):
            return None
        selected_source = context.scene.bam_decalit_source
        try:
            source = ensure_decal_item_source_loaded(context, decals[sidebar_index])
        finally:
            context.scene.bam_decalit_source = selected_source
    else:
        source = ensure_active_decal_source_loaded(context)
    if source is None or source.type != "MESH":
        message = EMPTY_DECAL_LIBRARY_MESSAGE
        if active_decal_item(context.scene) is not None:
            message = "Decal source unavailable. Choose another decal or add one."
        report({"WARNING"}, message)
        return None
    return source


def selected_context_object(context):
    """Return the active object only when it is genuinely selected.

    Blender can keep ``context.object`` pointing at the last active object
    after selection is cleared. The combined Decal IT/Edit action must treat
    that state as "no decal selected" and start a new placement.
    """
    obj = getattr(context, "object", None)
    try:
        selected = obj is not None and obj.select_get()
    except AttributeError:
        # Lightweight test/compatibility contexts may not expose Blender's
        # selection API; their active object is the best available signal.
        selected = obj is not None
    except RuntimeError:
        selected = False
    if selected:
        return obj
    return None


def selected_bam_decals(context):
    """Return all selected, editable BAM Decalit mesh objects."""
    selected_objects = getattr(context, "selected_objects", None)
    if selected_objects is None:
        view_layer = getattr(context, "view_layer", None)
        selected_objects = getattr(view_layer, "objects", None)
    if selected_objects is None:
        active = selected_context_object(context)
        selected_objects = (active,) if active is not None else ()

    decals = []
    for obj in selected_objects or ():
        if obj is None:
            continue
        if getattr(context, "selected_objects", None) is None and getattr(context, "view_layer", None) is not None:
            try:
                if not obj.select_get():
                    continue
            except (AttributeError, RuntimeError):
                continue
        if can_edit_existing_decal(obj) and not obj.get(PROP_PREVIEW):
            decals.append(obj)

    active = getattr(context, "object", None)
    if active in decals:
        decals.remove(active)
        decals.insert(0, active)
    return decals


def _is_baked_decal(obj):
    if obj.type != "MESH":
        return False
    if obj.get(PROP_BAKED):
        return True
    # Older releases identified baked meshes by the generated mesh name and decal collection.
    original, marker, suffix = obj.data.name.rpartition("_BakedMesh")
    collection_names = {decal_collection_name(), DECAL_COLLECTION_NAME}
    return (
        bool(marker)
        and original.startswith("BAM_Decal_")
        and (not suffix or (suffix.startswith(".") and suffix[1:].isdigit()))
        and any(col.name.rsplit(".", 1)[0] in collection_names or col.name in collection_names for col in obj.users_collection)
    )


def selected_local_decals(context):
    selection = getattr(context, "selected_objects", None) or ()
    return [
        obj for obj in selection
        if obj.library is None and not obj.get(PROP_PREVIEW) and (can_edit_existing_decal(obj) or _is_baked_decal(obj))
    ]


def selected_deletable_decals(context):
    return selected_local_decals(context)


def _decal_delete_helpers(decals):
    helpers = {
        child for decal in decals for child in decal.children
        if child.library is None and (child.get(PROP_CARVE_HELPER) or child.get(PROP_TOPOLOGY_PATCH_HELPER))
    }
    if not helpers:
        return set()
    users = bpy.data.user_map(subset=list(helpers))
    return {
        helper for helper in helpers
        if all(
            isinstance(user, bpy.types.Collection) or user in decals or user in helper.parent.users_scene
            for user in users.get(helper, ())
        )
    }


@dataclass
class _HotkeyMove:
    matrix: Matrix
    display: Matrix
    mouse: Vector
    ray_offset: Vector
    screen_axes: dict[str, Vector]
    cage: float
    applied_cage: float | None
    axis: str | None = None
    choosing_axis: bool = False
    changed: bool = False


def _gentle_surface(decal, evaluated, depth):
    # A coarse grid already tracks a gently curved, continuous patch. Check
    # the four corners and center in target space without copying the mesh.
    local = evaluated.matrix_world.inverted_safe() @ decal.matrix_world
    direction = -local.col[2].xyz
    distance = depth * direction.length
    axis = direction.normalized()
    center = local @ (sum((v.co for v in decal.data.vertices), Vector()) / 4.0)
    found, _, normal, _ = evaluated.ray_cast(center, axis, distance=distance)
    if not found:
        return False
    for vertex in decal.data.vertices:
        found, _, corner, _ = evaluated.ray_cast(local @ vertex.co, axis, distance=distance)
        if not found or normal.dot(corner) < 0.95:
            return False
    return True


def _drag_subdivision(context, decal, target, level, depth):
    # Only spend the saved raycast work on plain, low-resolution decals.
    # Preserve user overrides, cutouts, batch density and the final modifier.
    if (level != 3 or target is None or decal.get(PROP_CARVE_CUTTER)
            or len(decal.data.polygons) != 1 or len(decal.data.loops) != 4 or len(decal.data.vertices) != 4):
        return level
    if not can_use_local_raycast(decal, target):
        return level
    evaluated = target.evaluated_get(context.view_layer.depsgraph)
    faces = len(evaluated.data.polygons)
    if faces >= 3000 and not _gentle_surface(decal, evaluated, depth):
        dense = faces >= 100000 or (faces >= 6000 and any(m.type == 'SUBSURF' and m.show_viewport for m in target.modifiers))
        if (dense and uniform_target_metric(evaluated.matrix_world)
                and normal_transfer_backend_from_decal(decal) == NORMAL_TRANSFER_BACKEND_GEOMETRY_NODES):
            return 6
        return 5
    if faces >= 512:
        return 4
    return level


def _drag_projection(context, decal, target, mode, cage, offset, level, trim, triangulate, backface):
    if mode == PROJECTION_MODE_TARGET and level == 3 and trim and not backface:
        active = preview_surface(context, decal, target, cage, offset)
        if active is not None:
            return active
    depth = max(2. * cage, .001) if trim else 1000.
    modifier = ensure_projection_modifier(
        decal, target, _drag_subdivision(context, decal, target, level, depth), offset, trim,
        projection_mode=PROJECTION_MODE_FAST, drag_preview=True, cage=cage,
        triangulate=triangulate, backface=backface,
    )
    sync_projection_carve_objects(decal)
    return modifier


class _BAMDecalitPlacementModalMixin:
    bl_idname = "bam_decalit.start_placement"
    bl_label = "Decal IT"
    bl_options = {"REGISTER", "UNDO"}

    preview = None
    source = None
    target = None
    _draw_handle = None
    _drag_handle = None
    _drag_mode = None
    _drag_start_mouse = None
    _drag_start_width = 0.0
    _drag_start_height = 0.0
    _drag_axes = None
    _resize_centered = False
    _resize_anchor_handle = None
    _resize_anchor_world = None
    _drag_rotation_center = None
    _drag_rotation_axis = "Z"
    _drag_start_angle = 0.0
    _drag_start_matrix = None
    _last_ray_direction = None
    _is_locked = False
    _is_navigating_view = False
    _sticky_move = False
    _sticky_toggle_candidate = False
    _body_press_mouse = None
    _last_mouse_region = None
    _hud_text = ""
    _hud_mouse = None
    _status_workspace = None
    _apply_button_hovered = False
    _bottom_overlay_mouse_down = False
    _bottom_checkbox_hovered = None
    _bottom_button_hovered = None
    _carve_mode = False
    _carve_points = None
    _carve_restore = False
    _delete_on_cancel = True
    _original_hide_select = None
    _wheel_adjust_keys = None
    _move_local_offset = None
    _projection_mode = DEFAULT_PROJECTION_MODE
    _hold_move_dragged = False
    _axis_drag_axis = None
    _axis_drag_plane = None
    _axis_drag_screen_axis = None
    _axis_drag_secondary_screen_axis = None
    _axis_drag_px_per_unit = 1.0
    _axis_drag_secondary_px_per_unit = 1.0
    _axis_drag_start_cage = 0.0
    _axis_drag_start_offset = 0.0
    _axis_offset_layers = None
    _initial_offset_placement = None
    _offset_order_placement = None
    _axis_drag_z_adjust_mode = AXIS_Z_ADJUST_CAGE
    _axis_scale_center = None
    _axis_scale_start_width = 1.0
    _axis_scale_start_height = 1.0
    _hotkey_move = None
    _hotkey_scale_active = False
    _hotkey_rotate_active = False
    _hotkey_rotate_origin_matrix = None
    _side_scale_side = None
    _side_scale_centered = False
    _side_scale_anchor_side = None
    _side_scale_anchor_world = None
    _align_start_base = None
    _align_start_normal = None
    _align_start_matrix = None
    _align_start_mouse = None
    _align_current_mouse = None
    _align_start_width = 1.0
    _align_start_height = 1.0
    _is_edit_mode = False
    _axis_gizmo_mode = overlay.AXIS_GIZMO_MODE_TRANSLATE
    _last_topology_patch_sync_time = None
    _topology_patch_pending = False
    _placement_window = None
    _sidebar_card_held = False
    _sidebar_batch = ()
    _batch_previews = None
    _preview_materials = None

    @classmethod
    def poll(cls, _context):
        return True

    def invoke(self, context, event):
        sidebar_index = getattr(self, "sidebar_decal_index", -1)
        source = _placement_source(context, sidebar_index, self.report)
        if source is None:
            return {"CANCELLED"}
        mode = getattr(self, "projection_mode", DEFAULT_PROJECTION_MODE)
        if mode == DEFAULT_PROJECTION_MODE:
            mode = getattr(context.scene, "bam_decalit_placement_mode", mode)
        self._start_placement(context, event, source, sidebar_index, mode)
        _track_placement(context, self)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _start_placement(self, context, event, source, sidebar_index, projection_mode):
        self.source = source
        self._sidebar_decal_index = sidebar_index
        selected = selected_card_indices(context) if sidebar_index >= 0 else ()
        self._sidebar_batch = selected if sidebar_index in selected and len(selected) > 1 else ()
        self._is_edit_mode = False
        self._initial_offset_placement = None
        self._offset_order_placement = None
        clear_topology_target_cache()
        self._projection_mode = projection_mode

        width, height = source_decal_dimensions(
            self.source,
            context.scene.bam_decalit_width,
            context.scene.bam_decalit_height,
        )
        self.preview = create_decal_instance(context, self.source, width, height)
        self._preview_materials = None
        self._batch_previews = {sidebar_index: self.preview} if self._sidebar_batch else None
        self._batch_sizes = None
        self._batch_scale = 1.0
        self._batch_fit_scale = None
        self._batch_angle = 0.0
        self._batch_base_frame = None
        self._batch_mouse = None
        self._batch_error = None
        set_scene_preview_value(context.scene, "bam_decalit_width", width)
        set_scene_preview_value(context.scene, "bam_decalit_height", height)
        self.preview[PROJECTION_MODE_PROP] = self._projection_mode
        self._set_decal_subdivide(context, scene_subdivide_for_mode(context.scene, self._projection_mode))
        self.preview.hide_select = True
        set_active_preview(context.scene, self.preview)
        self.target = None
        self._delete_on_cancel = True
        self._update_surface_uv_version()
        self._original_hide_select = None
        self._is_locked = False
        self._drag_mode = DRAG_MOVE
        self._is_navigating_view = False
        self._drag_rotation_center = None
        self._drag_rotation_axis = "Z"
        self._drag_start_matrix = None
        self._resize_centered = False
        self._resize_anchor_handle = None
        self._resize_anchor_world = None
        self._draw_handle = overlay.add_draw_handler(self) if self._sidebar_decal_index < 0 else None
        self._sticky_move = True
        self._sticky_toggle_candidate = False
        self._body_press_mouse = None
        self._last_mouse_region = None
        self._hud_text = ""
        self._hud_mouse = None
        self._apply_button_hovered = False
        self._bottom_checkbox_hovered = None
        self._bottom_button_hovered = None
        self._carve_mode = False
        self._carve_points = []
        self._carve_restore = False
        self._wheel_adjust_keys = set()
        self._move_local_offset = None
        self._hold_move_dragged = False
        self._axis_drag_axis = None
        self._axis_drag_plane = None
        self._axis_drag_screen_axis = None
        self._axis_drag_secondary_screen_axis = None
        self._axis_drag_px_per_unit = 1.0
        self._axis_drag_secondary_px_per_unit = 1.0
        self._axis_drag_start_cage = 0.0
        self._axis_drag_start_offset = 0.0
        self._axis_drag_z_adjust_mode = AXIS_Z_ADJUST_CAGE
        self._axis_scale_center = None
        self._axis_scale_start_width = 1.0
        self._axis_scale_start_height = 1.0
        self._hotkey_scale_active = False
        self._hotkey_rotate_active = False
        self._hotkey_rotate_origin_matrix = None
        self._side_scale_side = None
        self._side_scale_centered = False
        self._side_scale_anchor_side = None
        self._side_scale_anchor_world = None
        self._clear_alignment()
        self._axis_gizmo_mode = overlay.AXIS_GIZMO_MODE_TRANSLATE
        self._last_topology_patch_sync_time = None
        self._topology_patch_pending = False
        context.window.cursor_set("CROSSHAIR")
        if self._sidebar_decal_index >= 0:
            self._set_sidebar_drop_status(context)
            self._update_sidebar_drop(context, event)
        else:
            self._set_move_status_text(context)
            if not should_pass_through_event_outside_view(context, event, drag_mode=None):
                self._update_from_mouse(context, event)
        if context.area:
            context.area.tag_redraw()

    def start_sidebar_drag(self, context, event, index):
        source = _placement_source(context, index, self.report)
        if source is None:
            return
        mode = context.scene.bam_decalit_placement_mode
        self._confirm_placement(context)
        # The modal stays alive for the next decal. Record the completed
        # one before the next preview is added to the scene.
        bpy.ops.ed.undo_push(message="Apply Decal")
        self._start_placement(context, event, source, index, mode)
        _track_placement(context, self)

    def modal(self, context, event):
        if self._sidebar_card_held:
            return {"PASS_THROUGH"}
        if getattr(self, "_sidebar_decal_index", -1) >= 0:
            return self._modal_sidebar_drop(context, event)
        if event.type == "WINDEACTIVATE":
            self._last_mouse_region = None
            overlay.clear_overlay_tooltip(self)
        elif (
            event.type in {"LEFTMOUSE", "MIDDLEMOUSE", "RIGHTMOUSE"} and event.value == "PRESS"
        ):
            overlay.clear_overlay_tooltip(self)

        if self._hotkey_move is not None:
            return self._modal_hotkey_move(context, event)

        if event.type == "ESC" and event.value == "PRESS":
            if self._carve_mode:
                self._cancel_carve_mode(context)
                return {"RUNNING_MODAL"}
            if self._hotkey_rotate_active:
                self._cancel_hotkey_rotate(context)
                return {"RUNNING_MODAL"}
            self._finish(
                context,
                delete_preview=self._delete_on_cancel,
                restore_existing=not self._delete_on_cancel,
            )
            return {"CANCELLED"}

        if should_remember_hover_mouse(event.type):
            self._remember_mouse(event)
            over_bottom_overlay = self._update_bottom_overlay_hover(context, event)
            if context.area:
                context.area.tag_redraw()
        else:
            over_bottom_overlay = False

        if event.type == "LEFTMOUSE" and self._bottom_overlay_mouse_down and event.value == "RELEASE":
            self._bottom_overlay_mouse_down = False
            return {"RUNNING_MODAL"}

        if (
            self._is_edit_mode
            and not self._carve_mode
            and event.type == "D"
            and event.value == "PRESS"
            and bool(getattr(event, "shift", False))
            and self._is_locked
            and self._drag_mode is None
        ):
            self._duplicate_for_edit(context)
            return {"RUNNING_MODAL"}

        if (
            self._is_edit_mode
            and not self._carve_mode
            and event.type == "R"
            and event.value == "PRESS"
            and not bool(getattr(event, "shift", False))
            and self._is_locked
            and self._drag_mode is None
        ):
            self._begin_hotkey_rotate(context, event)
            return {"RUNNING_MODAL"}

        if self._hotkey_rotate_active and event.type in {"X", "Y", "Z"} and event.value == "PRESS":
            self._switch_hotkey_rotation_axis(context, event, event.type)
            return {"RUNNING_MODAL"}

        if (
            not self._carve_mode
            and event.type == "S"
            and event.value == "PRESS"
            and self._is_locked
            and self._drag_mode is None
        ):
            self._begin_hotkey_scale(context, event)
            return {"RUNNING_MODAL"}

        if event.type in WHEEL_ADJUST_KEY_TYPES:
            self._track_wheel_adjust_key(event)
            return {"RUNNING_MODAL"}

        if (
            self._drag_mode == DRAG_AXIS_MOVE
            and self._axis_drag_axis == "Z"
            and event.type in {"LEFT_SHIFT", "RIGHT_SHIFT"}
        ):
            self._axis_move_from_mouse(context, event)
            return {"RUNNING_MODAL"}

        passthrough_drag_mode = None if self._sticky_move and self._drag_mode == DRAG_MOVE else self._drag_mode
        if should_pass_through_event_outside_view(context, event, passthrough_drag_mode):
            self._set_bottom_overlay_hover(context, False, None)
            return {"PASS_THROUGH"}

        if (
            self._is_edit_mode and self._is_locked and not self._carve_mode and self._drag_mode is None
            and event.type == "G" and event.value == "PRESS"
            and not any(getattr(event, modifier, False) for modifier in ("shift", "ctrl", "alt", "oskey"))
        ):
            self._begin_hotkey_move(context, event)
            return {"RUNNING_MODAL"}

        if event.type == "RIGHTMOUSE" and event.value == "PRESS":
            if right_mouse_exits_carve_only(self._carve_mode, event.type):
                self._cancel_carve_mode(context)
                return {"RUNNING_MODAL"}
            if self._hotkey_scale_active:
                self._cancel_hotkey_scale(context, event)
                return {"RUNNING_MODAL"}
            if self._hotkey_rotate_active:
                self._cancel_hotkey_rotate(context)
                return {"RUNNING_MODAL"}
            if self._drag_mode == DRAG_ALIGN:
                self._cancel_alignment(context)
                return {"RUNNING_MODAL"}
            self._finish(
                context,
                delete_preview=self._delete_on_cancel,
                restore_existing=not self._delete_on_cancel,
            )
            return {"CANCELLED"}

        if event.type in {"RET", "NUMPAD_ENTER"} and event.value == "PRESS" and self._carve_mode:
            self._apply_carve_mode(context, event)
            return {"RUNNING_MODAL"}

        if event.type in {"RET", "NUMPAD_ENTER"} and event.value == "PRESS":
            return self._confirm_placement(context)

        if over_bottom_overlay and event.type == "LEFTMOUSE" and event.value == "PRESS":
            self._bottom_overlay_mouse_down = True

        if should_apply_button_confirm(
            self._apply_button_visible(),
            self._apply_button_hovered,
            event.type,
            event.value,
        ) and not self._carve_mode:
            return self._confirm_placement(context)

        if should_toggle_bottom_overlay_checkbox(
            self._bottom_overlay_visible(),
            self._bottom_checkbox_hovered,
            event.type,
            event.value,
        ):
            self._toggle_bottom_overlay_checkbox(context, self._bottom_checkbox_hovered)
            return {"RUNNING_MODAL"}

        if should_toggle_bottom_overlay_button(
            self._bottom_overlay_visible(),
            self._bottom_button_hovered,
            event.type,
            event.value,
        ):
            self._toggle_bottom_overlay_button(context, self._bottom_button_hovered)
            return {"RUNNING_MODAL"}

        if self._bottom_overlay_mouse_down and over_bottom_overlay and event.type == "LEFTMOUSE":
            return {"RUNNING_MODAL"}

        if not self._carve_mode:
            axis_gizmo_mode = axis_gizmo_mode_after_key(
                event.type,
                event.value,
                self._is_locked,
                self._drag_mode,
                self._axis_gizmo_mode,
                shift=bool(getattr(event, "shift", False)),
            )
            if axis_gizmo_mode != self._axis_gizmo_mode:
                self._axis_gizmo_mode = axis_gizmo_mode
                self._hud_text = ""
                self._clear_axis_drag()
                if context.area:
                    context.area.tag_redraw()
                return {"RUNNING_MODAL"}

        if should_handle_move_wheel(event.type, self._is_locked, self._sticky_move, self._drag_mode):
            if self._apply_sticky_wheel(context, event):
                return {"RUNNING_MODAL"}

        navigation_drag_mode = None if self._sticky_move and self._drag_mode == DRAG_MOVE else self._drag_mode
        if should_pass_through_view_navigation(
            event.type,
            event.value,
            self._is_locked,
            navigation_drag_mode,
            self._is_navigating_view,
        ):
            if event.type == "MIDDLEMOUSE":
                if event.value == "PRESS":
                    self._is_navigating_view = True
                elif event.value == "RELEASE":
                    self._is_navigating_view = False
            return {"PASS_THROUGH"}

        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            if self._drag_mode == DRAG_ALIGN:
                self._align_from_mouse(context, event)
                self._finish_alignment(context)
                return {"RUNNING_MODAL"}

            if self._hotkey_scale_active:
                self._apply_hotkey_scale(context)
                return {"RUNNING_MODAL"}

            if self._hotkey_rotate_active:
                self._end_hotkey_rotate(context)
                return {"RUNNING_MODAL"}

            if self._carve_mode:
                self._add_carve_point(context, event)
                return {"RUNNING_MODAL"}

            # Z is drawn above the yellow resize handles. Honour its visible tip
            # even when the larger hit radius of a side handle overlaps it.
            if self._is_locked and self._axis_gizmo_mode == overlay.AXIS_GIZMO_MODE_TRANSLATE:
                controls = overlay.axis_gizmo(context, self.preview)
                mouse = Vector((event.mouse_region_x, event.mouse_region_y))
                if controls and overlay.axis_gizmo_axis_handle_hit(controls, mouse) == "Z":
                    self._begin_axis_move(context, event, "Z")
                    return {"RUNNING_MODAL"}

            handle = overlay.find_handle_hit(self, context, (event.mouse_region_x, event.mouse_region_y))
            if handle is not None:
                self._is_locked = True
                self._begin_resize(context, event, handle)
                return {"RUNNING_MODAL"}

            side = overlay.find_side_scale_handle_hit(self, context, (event.mouse_region_x, event.mouse_region_y))
            if side is not None:
                self._is_locked = True
                self._begin_side_scale(context, event, side)
                return {"RUNNING_MODAL"}

            if self._is_locked:
                axis = overlay.find_axis_gizmo_hit(self, context, (event.mouse_region_x, event.mouse_region_y))
                if axis is not None:
                    if str(axis).startswith(overlay.AXIS_GIZMO_ROTATION_HIT_PREFIX):
                        self._begin_axis_rotate(context, event, str(axis)[len(overlay.AXIS_GIZMO_ROTATION_HIT_PREFIX) :])
                    elif axis == "SCALE":
                        self._begin_axis_scale(context, event)
                    elif len(axis) == 2:
                        self._begin_axis_plane_move(context, event, axis)
                    else:
                        self._begin_axis_move(context, event, axis)
                    return {"RUNNING_MODAL"}

            if self._is_locked and overlay.find_rotation_handle_hit(
                self,
                context,
                (event.mouse_region_x, event.mouse_region_y),
            ):
                self._begin_rotate(context, event)
                return {"RUNNING_MODAL"}

            if self._is_locked and overlay.find_flip_handle_hit(
                self,
                context,
                (event.mouse_region_x, event.mouse_region_y),
            ):
                self._apply_horizontal_flip(context)
                return {"RUNNING_MODAL"}

            if self._is_locked and overlay.find_vertical_flip_handle_hit(
                self,
                context,
                (event.mouse_region_x, event.mouse_region_y),
            ):
                self._apply_vertical_flip(context)
                return {"RUNNING_MODAL"}

            if should_begin_alignment_on_surface_click(
                bool(getattr(event, "shift", False)),
                self.target is not None,
                self._is_locked,
                self._sticky_move,
                self._drag_mode,
                self._carve_mode,
            ):
                self._begin_alignment(context, event)
                return {"RUNNING_MODAL"}

            if self._is_locked and overlay.find_body_hit(self, context, (event.mouse_region_x, event.mouse_region_y)):
                action = body_press_action(self._sticky_move)
                if action == BODY_PRESS_END_STICKY:
                    self._end_sticky_move(context)
                    return {"RUNNING_MODAL"}
                self._begin_move(context, event)
                return {"RUNNING_MODAL"}

            if not should_reposition_on_surface_click(
                bool(getattr(event, "ctrl", False)),
                self._is_locked,
                self._sticky_move,
                self._drag_mode,
            ):
                return {"RUNNING_MODAL"}
            self._update_from_mouse(context, event)
            if self._sticky_move and self._drag_mode == DRAG_MOVE:
                state = initial_place_click_state(self.target is not None)
                self._is_locked = state["is_locked"]
                self._drag_mode = state["drag_mode"]
                self._sticky_move = state["sticky_move"]
                if not self._sticky_move:
                    self._clear_status_text(context)
                    self._move_local_offset = None
            elif self.target is not None:
                self._is_locked = True
            return {"RUNNING_MODAL"}

        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            if self._drag_mode == DRAG_ALIGN:
                return {"RUNNING_MODAL"}
            if self._drag_mode == DRAG_MOVE and self._sticky_move:
                self._sticky_toggle_candidate = False
                self._body_press_mouse = None
                self._hold_move_dragged = False
                self._flush_pending_topology_patch(context)
                return {"RUNNING_MODAL"}
            if self._drag_mode == DRAG_MOVE and self._sticky_toggle_candidate:
                if should_start_sticky_from_hold_release(
                    self._is_sticky_click(event),
                    self._hold_move_dragged,
                ):
                    self._start_sticky_move(context, event)
                    return {"RUNNING_MODAL"}
            self._drag_handle = None
            self._drag_mode = None
            self._drag_axes = None
            self._drag_rotation_center = None
            self._drag_rotation_axis = "Z"
            self._drag_start_matrix = None
            self._resize_centered = False
            self._resize_anchor_handle = None
            self._resize_anchor_world = None
            self._move_local_offset = None
            self._sticky_toggle_candidate = False
            self._body_press_mouse = None
            self._hold_move_dragged = False
            self._flush_pending_topology_patch(context)
            self._clear_axis_drag()
            self._clear_side_scale()
            self._clear_alignment()
            self._is_locked = self.target is not None
            # Once the first surface placement is settled, keep the modal in
            # the same edit workflow as an existing decal. This enables R,
            # Shift+R, and Shift+D immediately after the initial move.
            if self._is_locked:
                self._is_edit_mode = True
            self._set_edit_status_text(context)
            return {"RUNNING_MODAL"}

        if is_mouse_move_event(event.type):
            if self._drag_mode == DRAG_MOVE and self._sticky_toggle_candidate and self._body_press_mouse is not None:
                mouse = Vector((event.mouse_region_x, event.mouse_region_y))
                if hold_move_distance_counts_as_drag((mouse - self._body_press_mouse).length):
                    self._hold_move_dragged = True
                    self._sticky_toggle_candidate = False
            if self._drag_mode == DRAG_RESIZE:
                self._resize_from_mouse(context, event)
            elif self._drag_mode == DRAG_ROTATE:
                self._rotate_from_mouse(context, event)
            elif self._drag_mode == DRAG_ALIGN:
                self._align_from_mouse(context, event)
            elif self._drag_mode == DRAG_AXIS_MOVE:
                self._axis_move_from_mouse(context, event)
            elif self._drag_mode == DRAG_AXIS_PLANE:
                self._axis_plane_move_from_mouse(context, event)
            elif self._drag_mode == DRAG_AXIS_SCALE:
                self._axis_scale_from_mouse(context, event)
            elif self._drag_mode == DRAG_SIDE_SCALE:
                self._side_scale_from_mouse(context, event)
            elif (
                should_update_surface_on_mousemove(self._is_locked, self._drag_mode)
                and should_process_surface_move_event(
                    event.type,
                    self._is_locked,
                    self._sticky_move,
                    self._drag_mode,
                )
            ):
                self._update_from_mouse(context, event)
            return {"RUNNING_MODAL"}

        return {"RUNNING_MODAL"}

    def _begin_resize(self, context, event, handle):
        self._sticky_move = False
        self._hud_text = ""
        self._clear_status_text(context)
        self._move_local_offset = None
        self._clear_axis_drag()
        self._drag_handle = handle
        self._drag_mode = DRAG_RESIZE
        self._drag_start_mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self._drag_start_width = float(self.preview.get(PROP_WIDTH, context.scene.bam_decalit_width))
        self._drag_start_height = float(self.preview.get(PROP_HEIGHT, context.scene.bam_decalit_height))
        self._drag_axes = overlay.handle_axes(context, self.preview)
        self._drag_start_matrix = self.preview.matrix_world.copy()
        self._resize_centered = bool(getattr(event, "shift", False))
        self._resize_anchor_handle = opposite_handle(handle)
        self._resize_anchor_world = self._drag_start_matrix @ local_corner(
            self._drag_start_width,
            self._drag_start_height,
            self._resize_anchor_handle,
        )

    def _begin_side_scale(self, context, event, side):
        self._sticky_move = False
        self._hud_text = ""
        self._clear_status_text(context)
        self._move_local_offset = None
        self._clear_axis_drag()
        self._drag_mode = DRAG_SIDE_SCALE
        self._drag_handle = None
        self._drag_start_mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self._drag_start_width = float(self.preview.get(PROP_WIDTH, context.scene.bam_decalit_width))
        self._drag_start_height = float(self.preview.get(PROP_HEIGHT, context.scene.bam_decalit_height))
        self._drag_axes = overlay.handle_axes(context, self.preview)
        self._drag_start_matrix = self.preview.matrix_world.copy()
        self._side_scale_side = str(side).upper()
        self._side_scale_centered = bool(getattr(event, "shift", False))
        self._side_scale_anchor_side = opposite_side(self._side_scale_side)
        self._side_scale_anchor_world = self._drag_start_matrix @ local_side_midpoint(
            self._drag_start_width,
            self._drag_start_height,
            self._side_scale_anchor_side,
        )

    def _begin_move(self, context, event):
        state = move_activation_state(is_sticky=False)
        self._is_locked = state["is_locked"]
        self._sticky_move = state["sticky_move"]
        self._sticky_toggle_candidate = True
        self._hold_move_dragged = False
        self._body_press_mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self._hud_text = ""
        self._set_move_status_text(context)
        self._drag_mode = state["drag_mode"]
        self._drag_handle = None
        self._drag_axes = None
        self._clear_axis_drag()
        self._set_move_anchor_from_mouse(context, event)

    def _begin_hotkey_move(self, context, event):
        if self.preview is None or not should_try_target_raycast(True, DRAG_MOVE, self.target):
            self.report({"WARNING"}, "Click a mesh surface before moving the decal")
            return
        region = context.region
        view = context.space_data.region_3d
        matrix = self.preview.matrix_world.copy()
        display = overlay.overlay_display_matrix(self.preview)
        pivot = view3d_utils.location_3d_to_region_2d(region, view, display.translation)
        if pivot is None:
            return
        mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self._hotkey_move = _HotkeyMove(
            matrix, display, mouse, mouse - pivot,
            projected_move_axes(view.perspective_matrix, display, (region.width, region.height)),
            float(decal_setting(self.preview, "bam_decalit_cage", context.scene.bam_decalit_cage)),
            self.preview.get(APPLIED_CAGE_PROP),
        )
        self._drag_mode = DRAG_MOVE
        self._set_move_anchor_from_mouse(context, event)
        self._set_workspace_status_text(context, HOTKEY_MOVE_STATUS_TEXT)
        self._set_hud_text(context, event, "Move on Surface")

    def _modal_hotkey_move(self, context, event):
        move = self._hotkey_move
        if event.type == "WINDEACTIVATE" or (event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS"):
            self._end_hotkey_move(context, cancel=True)
        elif event.type in {"LEFTMOUSE", "RET", "NUMPAD_ENTER"} and event.value == "PRESS":
            self._end_hotkey_move(context, cancel=False)
        elif event.type == "MIDDLEMOUSE" or is_mouse_move_event(event.type):
            if event.type == "MIDDLEMOUSE" and event.value in {"PRESS", "RELEASE"}:
                move.choosing_axis = event.value == "PRESS"
            mouse = Vector((event.mouse_region_x, event.mouse_region_y))
            if move.choosing_axis:
                axis = automatic_move_axis(mouse - move.mouse, move.screen_axes)
                if axis is not None:
                    move.axis = axis
            self._hotkey_move_from_mouse(context, event, mouse)
        elif event.type in {"X", "Y", "Z", "G"} and event.value == "PRESS":
            move.choosing_axis = False
            move.axis = None if event.type in {"G", move.axis} else event.type
            if move.axis is None:
                self._set_hotkey_move_transform(context, move.matrix, move.cage)
            mouse = Vector((event.mouse_region_x, event.mouse_region_y))
            self._hotkey_move_from_mouse(context, event, mouse)
        return {"RUNNING_MODAL"}

    def _hotkey_move_from_mouse(self, context, event, mouse):
        move = self._hotkey_move
        if move.axis is None:
            if self._move_local_offset is None:
                self._set_move_anchor_from_mouse(context, event)
            else:
                self._update_from_mouse(context, event)
            self._set_hud_text(context, event, "Move on Surface")
            return

        screen_axis = move.screen_axes.get(move.axis, Vector((0.0, 0.0)))
        pixels_per_unit = screen_axis.length
        max_scale = max((axis.length for axis in move.screen_axes.values()), default=0.0)
        if pixels_per_unit < max_scale * 0.12:
            screen_axis = Vector((0.0, 1.0))
            pixels_per_unit = max_scale
        units = axis_drag_units_from_mouse_delta(move.mouse, mouse, screen_axis, pixels_per_unit)
        cage = move.cage
        if move.axis == "Z":
            cage = depth_from_drag(move.cage, units)
            units = cage - move.cage
        matrix = axis_move_matrix_from_delta(move.matrix, move.axis, units)
        self._set_hotkey_move_transform(context, matrix, cage)
        text = f"Depth {cage:.4f}" if move.axis == "Z" else f"Move {move.axis}  {units:.3f}"
        self._set_hud_text(context, event, text)

    def _set_hotkey_move_transform(self, context, matrix, cage):
        current_cage = float(decal_setting(self.preview, "bam_decalit_cage", context.scene.bam_decalit_cage))
        if matrix == self.preview.matrix_world and abs(cage - current_cage) <= 1e-7:
            return
        self.preview.matrix_world = matrix
        if abs(cage - current_cage) > 1e-7:
            # The transform already includes the depth delta normally applied by the cage property.
            self.preview[APPLIED_CAGE_PROP] = cage
            self._set_decal_cage(context, cage)
        self._hotkey_move.changed = True
        self._sync_current_topology_patch(context)
        tag_realtime_projection_update(context, self.preview)

    def _end_hotkey_move(self, context, *, cancel):
        move = self._hotkey_move
        if cancel and move.changed:
            self._set_hotkey_move_transform(context, move.matrix, move.cage)
            if move.applied_cage is None:
                if APPLIED_CAGE_PROP in self.preview:
                    del self.preview[APPLIED_CAGE_PROP]
            else:
                self.preview[APPLIED_CAGE_PROP] = move.applied_cage
            self._ensure_final_topology_projection(context)
            tag_realtime_projection_update(context, self.preview)
        elif move.changed:
            self._flush_pending_topology_patch(context)
        self._hotkey_move = None
        self._drag_mode = None
        self._move_local_offset = None
        self._hud_text = ""
        self._hud_mouse = None
        self._set_edit_status_text(context)
        if context.area:
            context.area.tag_redraw()

    def _begin_rotate(self, context, event):
        control = overlay.rotation_control(context, self.preview)
        if not control:
            return
        self._sticky_move = False
        self._hud_text = ""
        self._clear_status_text(context)
        self._move_local_offset = None
        self._clear_axis_drag()
        self._hotkey_rotate_active = False
        self._hotkey_rotate_origin_matrix = None
        self._drag_mode = DRAG_ROTATE
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_axis = "Z"
        self._drag_rotation_center = control["center"]
        self._drag_start_angle = screen_angle(
            self._drag_rotation_center,
            Vector((event.mouse_region_x, event.mouse_region_y)),
        )
        self._drag_start_matrix = self.preview.matrix_world.copy()

    def _begin_hotkey_rotate(self, context, event):
        if self.preview is None:
            return
        self._begin_rotate(context, event)
        if self._drag_mode != DRAG_ROTATE:
            return
        self._hotkey_rotate_active = True
        self._hotkey_rotate_origin_matrix = self._drag_start_matrix.copy()
        self._axis_gizmo_mode = overlay.AXIS_GIZMO_MODE_ROTATE
        self._set_workspace_status_text(context, "X/Y/Z: Axis   Ctrl: Snap   LMB: Confirm   Esc: Cancel")
        self._set_hud_text(context, event, "Rotate Z | X/Y/Z: Axis | LMB: Confirm | RMB: Cancel")

    def _switch_hotkey_rotation_axis(self, context, event, axis):
        if not self._hotkey_rotate_active or self.preview is None or self._drag_rotation_center is None:
            return
        self._drag_start_matrix = self.preview.matrix_world.copy()
        self._drag_start_angle = screen_angle(
            self._drag_rotation_center,
            Vector((event.mouse_region_x, event.mouse_region_y)),
        )
        self._drag_rotation_axis = str(axis).upper()
        self._set_hud_text(
            context,
            event,
            f"Rotate {self._drag_rotation_axis} | X/Y/Z: Axis | LMB: Confirm | RMB: Cancel",
        )

    def _end_hotkey_rotate(self, context):
        self._ensure_final_topology_projection(context)
        if self.preview is not None:
            tag_realtime_projection_update(context, self.preview)
        self._drag_mode = None
        self._drag_rotation_center = None
        self._drag_rotation_axis = "Z"
        self._drag_start_matrix = None
        self._hotkey_rotate_active = False
        self._hotkey_rotate_origin_matrix = None
        self._hud_text = ""
        self._hud_mouse = None
        self._is_locked = self.target is not None
        self._set_edit_status_text(context)
        if context.area:
            context.area.tag_redraw()

    def _cancel_hotkey_rotate(self, context):
        if self.preview is not None and self._hotkey_rotate_origin_matrix is not None:
            self.preview.matrix_world = self._hotkey_rotate_origin_matrix.copy()
            self._sync_current_topology_patch(context, force=True)
            tag_realtime_projection_update(context, self.preview)
        self._end_hotkey_rotate(context)

    def _duplicate_for_edit(self, context):
        if self.preview is None or self.preview.name not in bpy.data.objects:
            return None
        original = self.preview
        finish_decal_materials(context.scene, [original])
        duplicate = original.copy()
        if original.data is not None:
            duplicate.data = original.data.copy()
            duplicate.data.name = unique_decal_name(
                bpy.data.meshes, f"{decal_name(original.data.name)}_Copy", owner=duplicate.data,
            )
        duplicate.animation_data_clear()
        duplicate.name = unique_decal_name(bpy.data.objects, f"{decal_name(original.name)}_Copy", owner=duplicate)
        linked = False
        for collection in original.users_collection:
            collection.objects.link(duplicate)
            linked = True
        if not linked:
            context.collection.objects.link(duplicate)
        for prop_name in (PROP_CARVE_CUTTER, PROP_TOPOLOGY_PATCH):
            if prop_name in duplicate:
                del duplicate[prop_name]
        original[PROP_PREVIEW] = False
        original.hide_select = bool(self._original_hide_select) if self._original_hide_select is not None else False
        duplicate[PROP_PREVIEW] = True
        duplicate.hide_select = True
        self.preview = duplicate
        self.source = bpy.data.objects.get(duplicate.get(PROP_SOURCE, ""))
        self.target = existing_decal_target(duplicate)
        self._delete_on_cancel = True
        self._original_hide_select = None
        self._projection_mode = projection_mode_from_decal(duplicate)
        self._update_surface_uv_version()
        self._topology_patch_pending = True
        set_active_preview(context.scene, duplicate)
        if duplicate.get(AUTO_OFFSET_PROP, False):
            refresh_decal_auto_offset(context, duplicate, self.target)
        self._ensure_final_topology_projection(context)
        sync_projection_carve_objects(duplicate)
        tag_realtime_projection_update(context, duplicate)
        self.report({"INFO"}, f"Created {duplicate.name}")
        if context.area:
            context.area.tag_redraw()
        return duplicate

    def _begin_axis_rotate(self, context, event, axis):
        if self.preview is None:
            return
        axis = str(axis).upper()
        controls = overlay.axis_gizmo(context, self.preview)
        arcs = overlay.axis_gizmo_rotation_arcs(controls)
        if axis not in arcs:
            return
        self._sticky_move = False
        self._sticky_toggle_candidate = False
        self._body_press_mouse = None
        self._hold_move_dragged = False
        self._hud_text = ""
        self._clear_status_text(context)
        self._move_local_offset = None
        self._clear_axis_drag()
        self._hotkey_rotate_active = False
        self._hotkey_rotate_origin_matrix = None
        self._axis_gizmo_mode = overlay.AXIS_GIZMO_MODE_ROTATE
        self._drag_mode = DRAG_ROTATE
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_axis = axis
        self._drag_rotation_center = arcs[axis]["center"].copy()
        self._drag_start_angle = screen_angle(
            self._drag_rotation_center,
            Vector((event.mouse_region_x, event.mouse_region_y)),
        )
        self._drag_start_matrix = self.preview.matrix_world.copy()

    def _begin_axis_move(self, context, event, axis):
        if self.preview is None:
            return
        controls = overlay.axis_gizmo(context, self.preview)
        if not controls or axis not in controls:
            return
        self._sticky_move = False
        self._sticky_toggle_candidate = False
        self._body_press_mouse = None
        self._hold_move_dragged = False
        self._hud_text = ""
        self._clear_status_text(context)
        self._move_local_offset = None
        self._drag_mode = DRAG_AXIS_MOVE
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_center = None
        self._drag_start_matrix = self.preview.matrix_world.copy()
        self._drag_start_mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self._axis_drag_axis = axis
        self._axis_drag_screen_axis = controls[axis]["screen_axis"].copy()
        self._axis_drag_start_cage = float(decal_setting(self.preview, "bam_decalit_cage", context.scene.bam_decalit_cage))
        self._axis_drag_start_offset = float(decal_setting(self.preview, "bam_decalit_offset", context.scene.bam_decalit_offset))
        self._axis_offset_layers = None
        self._axis_drag_z_adjust_mode = axis_z_adjust_mode_from_event(axis, event)
        axes = overlay.handle_axes(context, self.preview)
        self._axis_drag_px_per_unit = self._axis_pixels_per_unit(axis, axes)
        if self._axis_drag_z_adjust_mode == AXIS_Z_ADJUST_OFFSET:
            self._axis_move_from_mouse(context, event)

    def _axis_pixels_per_unit(self, axis, axes):
        return axis_pixels_per_unit(axis, axes)

    def _begin_axis_plane_move(self, context, event, plane):
        if self.preview is None:
            return
        controls = overlay.axis_gizmo(context, self.preview)
        planes = overlay.axis_gizmo_planes(controls)
        if not planes or plane not in planes:
            return
        self._sticky_move = False
        self._sticky_toggle_candidate = False
        self._body_press_mouse = None
        self._hold_move_dragged = False
        self._hud_text = ""
        self._clear_status_text(context)
        self._move_local_offset = None
        self._drag_mode = DRAG_AXIS_PLANE
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_center = None
        self._drag_start_matrix = self.preview.matrix_world.copy()
        self._drag_start_mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self._axis_drag_plane = plane
        self._axis_drag_axis = None
        axis_a, axis_b = planes[plane]["axes"]
        screen_a, screen_b = planes[plane]["screen_axes"]
        self._axis_drag_screen_axis = screen_a.copy()
        self._axis_drag_secondary_screen_axis = screen_b.copy()
        self._axis_drag_start_cage = float(decal_setting(self.preview, "bam_decalit_cage", context.scene.bam_decalit_cage))
        self._axis_drag_start_offset = float(decal_setting(self.preview, "bam_decalit_offset", context.scene.bam_decalit_offset))
        self._axis_drag_z_adjust_mode = AXIS_Z_ADJUST_CAGE
        axes = overlay.handle_axes(context, self.preview)
        self._axis_drag_px_per_unit = self._axis_pixels_per_unit(axis_a, axes)
        self._axis_drag_secondary_px_per_unit = self._axis_pixels_per_unit(axis_b, axes)

    def _begin_axis_scale(self, context, event):
        if self.preview is None:
            return
        controls = overlay.axis_gizmo(context, self.preview)
        center_handle = overlay.axis_gizmo_center_handle(controls)
        if not center_handle:
            return
        self._sticky_move = False
        self._sticky_toggle_candidate = False
        self._body_press_mouse = None
        self._hold_move_dragged = False
        self._hud_text = ""
        self._clear_status_text(context)
        self._move_local_offset = None
        self._drag_mode = DRAG_AXIS_SCALE
        self._hotkey_scale_active = False
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_center = None
        self._drag_start_matrix = self.preview.matrix_world.copy()
        self._drag_start_mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self._axis_drag_axis = None
        self._axis_drag_plane = None
        self._axis_scale_center = center_handle["center"].copy()
        self._axis_scale_start_width = float(self.preview.get(PROP_WIDTH, context.scene.bam_decalit_width))
        self._axis_scale_start_height = float(self.preview.get(PROP_HEIGHT, context.scene.bam_decalit_height))

    def _begin_hotkey_scale(self, context, event):
        if self.preview is None:
            return
        self._sticky_move = False
        self._sticky_toggle_candidate = False
        self._body_press_mouse = None
        self._hold_move_dragged = False
        self._move_local_offset = None
        self._clear_axis_drag()
        self._drag_mode = DRAG_AXIS_SCALE
        self._hotkey_scale_active = True
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_center = None
        self._drag_start_matrix = self.preview.matrix_world.copy()
        self._drag_start_mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self._axis_drag_axis = None
        self._axis_drag_plane = None
        self._axis_scale_center = Vector((event.mouse_region_x, event.mouse_region_y))
        self._axis_scale_start_width = float(self.preview.get(PROP_WIDTH, context.scene.bam_decalit_width))
        self._axis_scale_start_height = float(self.preview.get(PROP_HEIGHT, context.scene.bam_decalit_height))
        self._set_workspace_status_text(context, "LMB: Confirm   RMB: Cancel")
        self._set_hud_text(context, event, f"Scale {self._axis_scale_start_width:.2f} x {self._axis_scale_start_height:.2f}")

    def _end_hotkey_scale(self, context):
        self._drag_mode = None
        self._hotkey_scale_active = False
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_center = None
        self._drag_start_matrix = None
        self._drag_start_mouse = None
        self._axis_scale_center = None
        self._clear_axis_drag()
        self._is_locked = True
        self._hud_text = ""
        self._hud_mouse = None
        self._set_edit_status_text(context)
        if context.area:
            context.area.tag_redraw()

    def _apply_hotkey_scale(self, context):
        self._ensure_final_topology_projection(context)
        if self.preview is not None:
            tag_realtime_projection_update(context, self.preview)
        self._end_hotkey_scale(context)

    def _cancel_hotkey_scale(self, context, _event):
        if self.preview is not None:
            width = max(0.001, float(self._axis_scale_start_width))
            height = max(0.001, float(self._axis_scale_start_height))
            set_decal_dimensions(self.preview, width, height)
            set_scene_preview_value(context.scene, "bam_decalit_width", width)
            set_scene_preview_value(context.scene, "bam_decalit_height", height)
            self._ensure_final_topology_projection(context)
            tag_realtime_projection_update(context, self.preview)
        self._end_hotkey_scale(context)

    def _apply_horizontal_flip(self, context):
        if self.preview is None:
            return
        self._sticky_move = False
        self._sticky_toggle_candidate = False
        self._body_press_mouse = None
        self._hold_move_dragged = False
        self._drag_mode = None
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_center = None
        self._drag_rotation_axis = "Z"
        self._drag_start_matrix = None
        self._move_local_offset = None
        self._clear_axis_drag()
        self._hud_text = ""
        self._set_edit_status_text(context)
        mirror_uv_projection_mode = PROJECTION_MODE_VOLUME if self._projection_mode == PROJECTION_MODE_VOLUME else None
        flip_decal_horizontally(
            self.preview,
            mirror_mesh=flip_mirror_mesh_for_projection_mode(projection_mode_from_decal(self.preview)),
            mirror_uv_projection_mode=mirror_uv_projection_mode,
        )
        self._ensure_final_topology_projection(context)
        sync_projection_carve_objects(self.preview)
        tag_realtime_projection_update(context, self.preview)

    def _apply_vertical_flip(self, context):
        if self.preview is None:
            return
        self._sticky_move = False
        self._sticky_toggle_candidate = False
        self._body_press_mouse = None
        self._hold_move_dragged = False
        self._drag_mode = None
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_center = None
        self._drag_rotation_axis = "Z"
        self._drag_start_matrix = None
        self._move_local_offset = None
        self._clear_axis_drag()
        self._hud_text = ""
        self._set_edit_status_text(context)
        mirror_uv_projection_mode = PROJECTION_MODE_VOLUME if self._projection_mode == PROJECTION_MODE_VOLUME else None
        flip_decal_vertically(
            self.preview,
            mirror_mesh=flip_mirror_mesh_for_projection_mode(projection_mode_from_decal(self.preview)),
            mirror_uv_projection_mode=mirror_uv_projection_mode,
        )
        self._ensure_final_topology_projection(context)
        sync_projection_carve_objects(self.preview)
        tag_realtime_projection_update(context, self.preview)

    def _remember_mouse(self, event):
        if hasattr(event, "mouse_region_x") and hasattr(event, "mouse_region_y"):
            self._last_mouse_region = Vector((event.mouse_region_x, event.mouse_region_y))
            self._hud_mouse = self._last_mouse_region.copy()

    def _track_wheel_adjust_key(self, event):
        if self._wheel_adjust_keys is None:
            self._wheel_adjust_keys = set()
        key = event.type.upper()
        if event.value == "PRESS":
            self._wheel_adjust_keys.add(key)
        elif event.value == "RELEASE":
            self._wheel_adjust_keys.discard(key)
        if self._carve_mode:
            context = bpy.context
            if context.area:
                context.area.tag_redraw()

    def _set_workspace_status_text(self, context, text):
        workspace = getattr(context, "workspace", None)
        previous_workspace = getattr(self, "_status_workspace", None)
        if previous_workspace is not None and (text is None or previous_workspace != workspace):
            set_status_hints(previous_workspace, None)
            self._status_workspace = None
        if text is not None and workspace is not None and hasattr(workspace, "status_text_set"):
            set_status_hints(workspace, text)
            self._status_workspace = workspace

    def _set_move_status_text(self, context):
        self._set_workspace_status_text(context, movement_status_text())

    def _set_edit_status_text(self, context):
        if self._carve_mode:
            self._set_workspace_status_text(context, "LMB: Add Point   Ctrl+LMB: Restore   Enter: Apply Carve   Esc: Cancel")
        elif self._is_edit_mode and self._is_locked and self._drag_mode is None:
            self._set_workspace_status_text(context, EDIT_STATUS_TEXT)
        else:
            self._clear_status_text(context)

    def _clear_status_text(self, context):
        self._set_workspace_status_text(context, None)

    def _clear_axis_drag(self):
        self._axis_drag_axis = None
        self._axis_drag_plane = None
        self._axis_drag_screen_axis = None
        self._axis_drag_secondary_screen_axis = None
        self._axis_drag_px_per_unit = 1.0
        self._axis_drag_secondary_px_per_unit = 1.0
        self._axis_drag_start_cage = 0.0
        self._axis_drag_start_offset = 0.0
        self._axis_offset_layers = None
        self._axis_drag_z_adjust_mode = AXIS_Z_ADJUST_CAGE
        self._axis_scale_center = None

    def _clear_side_scale(self):
        self._side_scale_side = None
        self._side_scale_centered = False
        self._side_scale_anchor_side = None
        self._side_scale_anchor_world = None

    def _clear_alignment(self):
        self._align_start_base = None
        self._align_start_normal = None
        self._align_start_matrix = None
        self._align_start_mouse = None
        self._align_current_mouse = None
        self._align_start_width = 1.0
        self._align_start_height = 1.0

    def _set_bottom_overlay_hover(self, context, apply_hovered, checkbox_hovered, button_hovered=None):
        if (
            self._apply_button_hovered == apply_hovered
            and self._bottom_checkbox_hovered == checkbox_hovered
            and self._bottom_button_hovered == button_hovered
        ):
            return
        self._apply_button_hovered = apply_hovered
        self._bottom_checkbox_hovered = checkbox_hovered
        self._bottom_button_hovered = button_hovered
        if context.window:
            context.window.cursor_set(cursor_for_bottom_overlay_hover(
                apply_hovered or button_hovered is not None, checkbox_hovered=checkbox_hovered is not None,
            ))
        if context.area:
            context.area.tag_redraw()

    def _apply_button_visible(self):
        return apply_button_visible(self.target is not None)

    def _bottom_overlay_visible(self):
        return self._apply_button_visible()

    def _update_bottom_overlay_hover(self, context, event):
        region = getattr(context, "region", None)
        if not self._bottom_overlay_visible() or region is None or getattr(region, "type", None) != "WINDOW":
            self._set_bottom_overlay_hover(context, False, None, None)
            return False
        if not hasattr(event, "mouse_region_x") or not hasattr(event, "mouse_region_y"):
            self._set_bottom_overlay_hover(context, False, None, None)
            return False
        mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        layout = overlay.bottom_overlay_for_context(context)
        apply_hovered, checkbox_hovered, button_hovered = overlay.bottom_overlay_hits(layout, mouse)
        self._set_bottom_overlay_hover(context, apply_hovered and not self._carve_mode, checkbox_hovered, button_hovered)
        return overlay.bottom_overlay_contains(layout, mouse, show_hint=overlay.bottom_overlay_shows_hint(self))

    def _toggle_bottom_overlay_checkbox(self, context, checkbox_name):
        if toggle_bottom_overlay_checkbox(context, self.preview, checkbox_name):
            if (
                checkbox_name == "interactive_fast_preview"
                and not bool(getattr(context.scene, "bam_decalit_interactive_fast_preview", False))
            ):
                self._ensure_final_topology_projection(context)
            if checkbox_name == "decals_trim" and is_volume_projection_mode(projection_mode_from_decal(self.preview)):
                self._sync_current_topology_patch(context, force=True)
            if checkbox_name == "backface":
                self._sync_current_topology_patch(context, force=True)

    def _toggle_bottom_overlay_button(self, context, button_name):
        if button_name != "carve":
            return
        self._carve_mode = not self._carve_mode
        if self._carve_mode:
            self._is_locked = True
            self._sticky_move = False
            self._drag_mode = None
            self._hold_move_dragged = False
            self._axis_gizmo_mode = overlay.AXIS_GIZMO_MODE_TRANSLATE
            self._clear_axis_drag()
            self._clear_alignment()
            self._carve_points = []
            self._carve_restore = False
            if context.window:
                context.window.cursor_set("CROSSHAIR")
        else:
            self._carve_points = []
            self._carve_restore = False
        self._set_edit_status_text(context)
        if context.area:
            context.area.tag_redraw()

    def _add_carve_point(self, context, event):
        if self._carve_points is None:
            self._carve_points = []
        if not self._carve_points:
            self._carve_restore = bool(getattr(event, "ctrl", False))
        elif bool(getattr(event, "ctrl", False)):
            self._carve_restore = True
        self._carve_points.append(Vector((event.mouse_region_x, event.mouse_region_y)))
        if context.area:
            context.area.tag_redraw()

    def _cancel_carve_mode(self, context):
        self._carve_mode = False
        self._carve_points = []
        self._carve_restore = False
        self._set_edit_status_text(context)
        if context.window:
            context.window.cursor_set("CROSSHAIR")
        if context.area:
            context.area.tag_redraw()

    def _apply_carve_mode(self, context, event):
        if self.preview is None or not self._carve_points or len(self._carve_points) < 3:
            self.report({"WARNING"}, "Draw at least 3 carve points")
            return
        restore = self._carve_restore or bool(getattr(event, "ctrl", False))
        added = apply_decal_carve_polygon_screen(context, self.preview, self._carve_points, restore=restore)
        self._carve_mode = False
        self._carve_points = []
        self._carve_restore = False
        self._set_edit_status_text(context)
        action = "restored" if restore else "cut"
        self.report({"INFO"}, f"Decal Carve {action} {added} region(s)")
        if context.area:
            context.area.tag_redraw()

    def _is_sticky_click(self, event):
        if self._body_press_mouse is None:
            return False
        mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        return (mouse - self._body_press_mouse).length <= STICKY_MOVE_CLICK_THRESHOLD

    def _set_move_anchor_from_mouse(self, context, event):
        self._move_local_offset = None
        if self.preview is None:
            return
        hit, location, normal, _face_index, obj, _matrix = self._raycast(context, event)
        if not hit or obj is None or obj.type != "MESH":
            return
        cage = float(decal_setting(self.preview, "bam_decalit_cage", context.scene.bam_decalit_cage))
        hit_base = location + normal.normalized() * cage
        self._move_local_offset = move_local_offset_from_hit(self.preview.matrix_world, hit_base)

    def _surface_hit_data(self, context, event):
        hit, location, normal, _face_index, obj, _matrix = self._raycast(context, event)
        if not hit or obj is None or obj.type != "MESH":
            return None
        normal = Vector(normal)
        if normal.length <= 1e-8:
            return None
        normal.normalize()
        cage = float(decal_setting(self.preview, "bam_decalit_cage", context.scene.bam_decalit_cage))
        return obj, Vector(location) + normal * cage, normal, cage

    def _begin_alignment(self, context, event):
        if self.preview is None:
            return False
        hit_data = self._surface_hit_data(context, event)
        if hit_data is None:
            return False
        obj, hit_base, normal, cage = hit_data
        self._sticky_move = False
        self._sticky_toggle_candidate = False
        self._body_press_mouse = None
        self._hold_move_dragged = False
        self._move_local_offset = None
        self._clear_axis_drag()
        self._align_start_base = hit_base.copy()
        self._align_start_normal = normal.copy()
        self._align_start_matrix = self.preview.matrix_world.copy()
        self._align_start_mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self._align_current_mouse = self._align_start_mouse.copy()
        self._align_start_width = float(self.preview.get(PROP_WIDTH, context.scene.bam_decalit_width))
        self._align_start_height = float(self.preview.get(PROP_HEIGHT, context.scene.bam_decalit_height))
        self._drag_mode = DRAG_ALIGN
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_center = None
        self._drag_start_matrix = None
        self._is_locked = True
        self.target = obj
        self.preview.matrix_world = surface_matrix_preserving_tangent(
            hit_base,
            normal,
            self._align_start_matrix,
            fallback_up_hint=-self._last_ray_direction if self._last_ray_direction else None,
        )
        self._sync_projection_for_target(context, obj, cage)
        self._set_workspace_status_text(context, "LMB: Confirm   RMB: Cancel")
        self._set_hud_text(
            context,
            event,
            overlay.placement_alignment_hud_text(
                bool(getattr(context.scene, "bam_decalit_fast_align_scale", False))
            ),
        )
        return True

    def _alignment_normal(self, normal):
        normal = Vector(normal)
        start_normal = self._align_start_normal
        if start_normal is not None:
            combined = Vector(start_normal) + normal
            if combined.length > 1e-8:
                normal = combined
        if normal.length <= 1e-8:
            normal = Vector((0.0, 0.0, 1.0))
        normal.normalize()
        return normal

    def _align_from_mouse(self, context, event):
        if self.preview is None or self._align_start_base is None:
            return False
        if hasattr(event, "mouse_region_x") and hasattr(event, "mouse_region_y"):
            self._align_current_mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        hit_data = self._surface_hit_data(context, event)
        if hit_data is None:
            if context.area:
                context.area.tag_redraw()
            return False
        obj, hit_base, normal, cage = hit_data
        alignment_normal = self._alignment_normal(normal)
        width = float(self.preview.get(PROP_WIDTH, context.scene.bam_decalit_width))
        height = float(self.preview.get(PROP_HEIGHT, context.scene.bam_decalit_height))
        if bool(getattr(context.scene, "bam_decalit_fast_align_scale", False)):
            width = alignment_width_from_points(self._align_start_base, hit_base, alignment_normal)
            start_width = max(abs(float(self._align_start_width)), 1e-6)
            scale_factor = width / start_width
            height = max(0.001, float(self._align_start_height) * scale_factor)
            set_decal_dimensions(self.preview, width, height)
            set_scene_preview_value(context.scene, "bam_decalit_width", width)
            set_scene_preview_value(context.scene, "bam_decalit_height", height)
        self.preview.matrix_world = top_edge_alignment_matrix(
            self._align_start_base,
            hit_base,
            alignment_normal,
            width,
            height,
            fallback_matrix=self.preview.matrix_world,
        )
        self.target = obj
        self._sync_projection_for_target(context, obj, cage)
        self._set_hud_text(
            context,
            event,
            overlay.placement_alignment_hud_text(
                bool(getattr(context.scene, "bam_decalit_fast_align_scale", False))
            ),
        )
        return True

    def _finish_alignment(self, context):
        self._flush_pending_topology_patch(context)
        self._drag_mode = None
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_center = None
        self._drag_rotation_axis = "Z"
        self._drag_start_matrix = None
        self._move_local_offset = None
        self._clear_axis_drag()
        self._clear_alignment()
        self._is_locked = self.target is not None
        self._hud_text = ""
        self._hud_mouse = None
        self._set_edit_status_text(context)
        if context.area:
            context.area.tag_redraw()

    def _cancel_alignment(self, context):
        if self.preview is not None and self._align_start_matrix is not None:
            set_decal_dimensions(self.preview, self._align_start_width, self._align_start_height)
            set_scene_preview_value(context.scene, "bam_decalit_width", self._align_start_width)
            set_scene_preview_value(context.scene, "bam_decalit_height", self._align_start_height)
            self.preview.matrix_world = self._align_start_matrix.copy()
            self._sync_current_topology_patch(context, force=True)
            tag_realtime_projection_update(context, self.preview)
        self._finish_alignment(context)

    def _start_sticky_move(self, context, event):
        state = sticky_move_activation_state()
        self._is_locked = state["is_locked"]
        self._sticky_move = state["sticky_move"]
        self._sticky_toggle_candidate = False
        self._body_press_mouse = None
        self._hold_move_dragged = False
        self._drag_mode = state["drag_mode"]
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_center = None
        self._drag_start_matrix = None
        self._resize_centered = False
        self._resize_anchor_handle = None
        self._resize_anchor_world = None
        self._clear_axis_drag()
        if self._move_local_offset is None:
            self._set_move_anchor_from_mouse(context, event)
        self._remember_mouse(event)
        self._hud_text = sticky_move_initial_hud_text()
        self._set_move_status_text(context)
        if context.area:
            context.area.tag_redraw()

    def _end_sticky_move(self, context):
        self._flush_pending_topology_patch(context)
        self._sticky_move = sticky_move_after_body_click(True)
        self._sticky_toggle_candidate = False
        self._body_press_mouse = None
        self._hold_move_dragged = False
        self._drag_mode = None
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_center = None
        self._drag_start_matrix = None
        self._move_local_offset = None
        self._clear_axis_drag()
        if self.target is not None:
            self._is_edit_mode = True
        self._hud_text = ""
        self._hud_mouse = None
        self._set_edit_status_text(context)
        if context.area:
            context.area.tag_redraw()

    def _set_hud_text(self, context, event, text):
        self._remember_mouse(event)
        self._hud_text = text
        if context.area:
            context.area.tag_redraw()

    def _set_decal_subdivide(self, context, value):
        value = int(value)
        if hasattr(self.preview, "bam_decalit_subdivide_level"):
            self.preview.bam_decalit_subdivide_level = value
        else:
            self.preview["bam_decalit_subdivide_level"] = value
        with suspend_active_preview_updates():
            set_scene_subdivide_for_mode(context.scene, self._projection_mode, value)

    def _set_decal_cage(self, context, value):
        if hasattr(self.preview, "bam_decalit_cage"):
            with suspend_active_preview_updates():
                self.preview.bam_decalit_cage = value
        else:
            self.preview["bam_decalit_cage"] = value
            self.preview[APPLIED_CAGE_PROP] = value
        set_scene_preview_value(context.scene, "bam_decalit_cage", value)

    def _set_decal_offset(self, context, value):
        if hasattr(self.preview, "bam_decalit_offset"):
            self.preview.bam_decalit_offset = value
        else:
            self.preview["bam_decalit_offset"] = value
        set_scene_preview_value(context.scene, "bam_decalit_offset", value)

    def _apply_sticky_wheel(self, context, event):
        if self.preview is None:
            return False
        direction = sticky_wheel_delta(event.type)
        if direction == 0:
            return False

        mode = wheel_adjust_mode_from_keys(wheel_adjust_keys_for_event(self._wheel_adjust_keys, event))
        if mode == WHEEL_ADJUST_SUBDIVIDE:
            value = wheel_adjusted_int(
                decal_setting(self.preview, "bam_decalit_subdivide_level", context.scene.bam_decalit_subdivide_level),
                direction,
                SUBDIVIDE_MIN,
                SUBDIVIDE_MAX,
            )
            self._set_decal_subdivide(context, value)
            self._set_hud_text(context, event, f"Subdivide {value}")
        elif mode == WHEEL_ADJUST_CAGE:
            value = wheel_adjusted_float(
                decal_setting(self.preview, "bam_decalit_cage", context.scene.bam_decalit_cage),
                direction,
                STICKY_CAGE_STEP,
                0.0,
            )
            self._set_decal_cage(context, value)
            self._set_hud_text(context, event, f"Depth {value:.4f}")
        elif mode == WHEEL_ADJUST_OFFSET:
            value = wheel_adjusted_float(
                decal_setting(self.preview, "bam_decalit_offset", context.scene.bam_decalit_offset),
                direction,
                STICKY_OFFSET_STEP,
                0.0,
            )
            self._set_decal_offset(context, value)
            self._set_hud_text(context, event, f"Offset {value:.4f}")
        elif mode == WHEEL_ADJUST_ROTATE:
            angle = wheel_adjusted_angle(0.0, direction)
            self.preview.matrix_world = rotated_matrix_around_local_z(self.preview.matrix_world, angle)
            self._set_hud_text(context, event, rotation_hud_text(angle))
        else:
            width, height = wheel_scaled_dimensions(
                self.preview.get(PROP_WIDTH, context.scene.bam_decalit_width),
                self.preview.get(PROP_HEIGHT, context.scene.bam_decalit_height),
                direction,
            )
            set_decal_dimensions(self.preview, width, height)
            set_scene_preview_value(context.scene, "bam_decalit_width", width)
            set_scene_preview_value(context.scene, "bam_decalit_height", height)
            self._set_hud_text(context, event, f"Scale {width:.2f} x {height:.2f}")

        if wheel_adjust_requires_topology_sync(mode):
            self._sync_current_topology_patch(context)
        tag_realtime_projection_update(context, self.preview)
        return True

    def _rotate_from_mouse(self, context, event):
        if self.preview is None or self._drag_rotation_center is None or self._drag_start_matrix is None:
            return
        current_angle = screen_angle(
            self._drag_rotation_center,
            Vector((event.mouse_region_x, event.mouse_region_y)),
        )
        angle_delta = current_angle - self._drag_start_angle
        if bool(getattr(event, "ctrl", False)):
            angle_delta = snapped_angle_delta(angle_delta, scene_rotation_snap_step(context))
        self.preview.matrix_world = rotated_matrix_around_local_axis(
            self._drag_start_matrix,
            getattr(self, "_drag_rotation_axis", "Z"),
            angle_delta,
        )
        hud_text = rotation_hud_text(angle_delta)
        if self._hotkey_rotate_active:
            hud_text = f"{hud_text} ({self._drag_rotation_axis}) | X/Y/Z: Axis | LMB: Confirm | RMB: Cancel"
        self._set_hud_text(context, event, hud_text)
        self._sync_current_topology_patch(context)
        tag_realtime_projection_update(context, self.preview)

    def _drag_auto_offset_layer(self, context, event, units):
        if not self.preview.get(AUTO_OFFSET_PROP, False):
            return False
        if self._axis_offset_layers is None:
            offsets = overlapping_projection_offsets(context, self.preview, self.target)
            actual = effective_projection_offset(self.preview, self._axis_drag_start_offset)
            self._axis_offset_layers = (
                offsets, bisect_right(offsets, actual), actual, self.preview.get(AUTO_OFFSET_LAYER_PROP),
            )
        offsets, start, actual, previous_layer = self._axis_offset_layers
        if not offsets:
            self._set_hud_text(context, event, "Layer 1 / 1")
            return True
        gap = projection_layer_gap(context.scene)
        pixels_per_layer = 24.0 * (context.preferences.system.ui_scale or 1.0)
        delta = round(units * self._axis_drag_px_per_unit / pixels_per_layer)
        lowest = int(offsets[0] <= 1e-9)
        rank = start if delta == 0 else max(lowest, min(start + delta, len(offsets)))
        offset = projection_offset_for_layer(offsets, rank, gap, preferred=actual if rank == start else None)
        if rank == start and offset == actual:
            offset = previous_layer
        if offset != self.preview.get(AUTO_OFFSET_LAYER_PROP):
            if offset is None:
                del self.preview[AUTO_OFFSET_LAYER_PROP]
            else:
                self.preview[AUTO_OFFSET_LAYER_PROP] = offset
            sync_decal_auto_offset(context, self.preview)
        self._offset_order_placement = self._offset_placement()
        self._set_hud_text(context, event, f"Layer {rank + 1} / {len(offsets) + 1}")
        return True

    def _axis_move_from_mouse(self, context, event):
        if (
            self.preview is None
            or self._drag_start_matrix is None
            or self._axis_drag_axis is None
            or self._axis_drag_screen_axis is None
        ):
            return
        current_mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        if self._axis_drag_axis == "Z":
            z_adjust_mode = axis_z_adjust_mode_from_event(self._axis_drag_axis, event)
            if z_adjust_mode != self._axis_drag_z_adjust_mode:
                self._drag_start_mouse = current_mouse.copy()
                self._axis_drag_start_cage = float(decal_setting(self.preview, "bam_decalit_cage", context.scene.bam_decalit_cage))
                self._axis_drag_start_offset = float(decal_setting(self.preview, "bam_decalit_offset", context.scene.bam_decalit_offset))
                self._axis_offset_layers = None
                self._axis_drag_z_adjust_mode = z_adjust_mode
        units = axis_drag_units_from_mouse_delta(
            self._drag_start_mouse,
            current_mouse,
            self._axis_drag_screen_axis,
            self._axis_drag_px_per_unit,
        )
        requires_topology_sync = True
        if self._axis_drag_axis == "Z":
            if self._axis_drag_z_adjust_mode == AXIS_Z_ADJUST_OFFSET:
                if self._drag_auto_offset_layer(context, event, units):
                    return
                offset = axis_offset_from_delta(self._axis_drag_start_offset, units)
                self._set_decal_offset(context, offset)
                self._set_hud_text(context, event, f"Offset {offset:.4f}")
                requires_topology_sync = False
            else:
                cage = depth_from_drag(self._axis_drag_start_cage, units)
                self._set_decal_cage(context, cage)
                self._set_hud_text(context, event, f"Depth {cage:.4f}")
        else:
            self.preview.matrix_world = axis_move_matrix_from_delta(
                self._drag_start_matrix,
                self._axis_drag_axis,
                units,
            )
            self._set_hud_text(context, event, f"Move {self._axis_drag_axis} {units:.3f}")
        if requires_topology_sync:
            self._sync_current_topology_patch(context)
        tag_realtime_projection_update(context, self.preview)

    def _axis_plane_move_from_mouse(self, context, event):
        if (
            self.preview is None
            or self._drag_start_matrix is None
            or self._axis_drag_plane is None
            or self._axis_drag_screen_axis is None
            or self._axis_drag_secondary_screen_axis is None
        ):
            return
        units_a, units_b = axis_plane_drag_units_from_mouse_delta(
            self._drag_start_mouse,
            Vector((event.mouse_region_x, event.mouse_region_y)),
            self._axis_drag_screen_axis,
            self._axis_drag_secondary_screen_axis,
            self._axis_drag_px_per_unit,
            self._axis_drag_secondary_px_per_unit,
        )
        self.preview.matrix_world = axis_plane_move_matrix_from_delta(
            self._drag_start_matrix,
            self._axis_drag_plane,
            units_a,
            units_b,
        )
        if "Z" in self._axis_drag_plane:
            cage = depth_from_drag(self._axis_drag_start_cage, units_b)
            self.preview[APPLIED_CAGE_PROP] = self._axis_drag_start_cage
            self._set_decal_cage(context, cage)
            self._set_hud_text(context, event, f"Move {self._axis_drag_plane} {units_a:.3f}, Depth {cage:.4f}")
        else:
            self._set_hud_text(context, event, f"Move {self._axis_drag_plane} {units_a:.3f}, {units_b:.3f}")
        self._sync_current_topology_patch(context)
        tag_realtime_projection_update(context, self.preview)

    def _axis_scale_from_mouse(self, context, event):
        if self.preview is None or self._axis_scale_center is None:
            return
        factor = axis_scale_factor_from_mouse_delta(
            self._drag_start_mouse,
            Vector((event.mouse_region_x, event.mouse_region_y)),
            self._axis_scale_center,
        )
        width = max(0.001, self._axis_scale_start_width * factor)
        height = max(0.001, self._axis_scale_start_height * factor)
        set_decal_dimensions(self.preview, width, height)
        set_scene_preview_value(context.scene, "bam_decalit_width", width)
        set_scene_preview_value(context.scene, "bam_decalit_height", height)
        self._set_hud_text(context, event, f"Scale {width:.2f} x {height:.2f}")
        self._sync_current_topology_patch(context)
        tag_realtime_projection_update(context, self.preview)

    def _resize_from_mouse(self, context, event):
        if self.preview is None or self._drag_axes is None:
            return
        _center, x_axis, y_axis, px_per_unit_x, px_per_unit_y = self._drag_axes
        delta = Vector((event.mouse_region_x, event.mouse_region_y)) - self._drag_start_mouse
        width, height = resize_dimensions_from_screen_delta(
            self._drag_start_width,
            self._drag_start_height,
            self._drag_handle,
            delta,
            x_axis,
            y_axis,
            px_per_unit_x,
            px_per_unit_y,
            self._resize_centered,
        )
        set_decal_dimensions(self.preview, width, height)
        if (
            not self._resize_centered
            and self._drag_start_matrix is not None
            and self._resize_anchor_handle is not None
            and self._resize_anchor_world is not None
        ):
            self.preview.matrix_world = anchored_resize_matrix(
                self._drag_start_matrix,
                self._resize_anchor_handle,
                self._resize_anchor_world,
                width,
                height,
            )
        set_scene_preview_value(context.scene, "bam_decalit_width", width)
        set_scene_preview_value(context.scene, "bam_decalit_height", height)
        self._sync_current_topology_patch(context)
        tag_realtime_projection_update(context, self.preview)

    def _preview_objects(self):
        return self._batch_previews.values() if self._batch_previews else (self.preview,)

    def _raycast(self, context, event):
        region = context.region
        rv3d = context.space_data.region_3d
        if getattr(self, "_sidebar_decal_index", -1) >= 0:
            # The library watcher can start a drag under a viewport override.
            coord = (event.mouse_x - region.x, event.mouse_y - region.y)
        else:
            coord = (event.mouse_region_x, event.mouse_region_y)
        if self._hotkey_move is not None:
            coord = Vector(coord) - self._hotkey_move.ray_offset
        origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
        direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
        self._last_ray_direction = direction

        depsgraph = context.evaluated_depsgraph_get()
        allow_target_switch = bool(
            getattr(event, "ctrl", False)
            and getattr(event, "type", None) == "LEFTMOUSE"
            and getattr(event, "value", "PRESS") == "PRESS"
        )
        if should_try_target_raycast(
            self._is_locked,
            self._drag_mode,
            self.target,
            allow_target_switch=allow_target_switch,
        ):
            target_hit = raycast_object_world(
                self.target,
                origin,
                direction,
                distance=10000.0,
                depsgraph=depsgraph,
            )
            if target_hit[0] or self._is_locked:
                return target_hit

        hidden_states = []
        for obj in (*self._preview_objects(), self.source):
            if obj is not None and obj.name in bpy.data.objects:
                hidden_states.append((obj, obj.hide_viewport))
                obj.hide_viewport = True
        context.view_layer.update()
        try:
            hit = context.scene.ray_cast(
                depsgraph,
                origin,
                direction,
                distance=10000.0,
            )
            if hit[0] and self.preview is not None and self.preview.get(AUTO_OFFSET_PROP, False):
                surface = decal_projection_surface(hit[4])
                if surface != hit[4] and surface.visible_get(view_layer=context.view_layer):
                    base_hit = raycast_object_world(surface, origin, direction, depsgraph=depsgraph)
                    if base_hit[0]:
                        return base_hit
            return hit
        finally:
            for obj, state in hidden_states:
                if obj.name in bpy.data.objects:
                    obj.hide_viewport = state
            context.view_layer.update()

    def _maybe_prompt_high_poly_fallback(self, context, target):
        if self.preview is None or not high_poly_fallback_prompt_needed(self.preview, target, self._projection_mode):
            return
        mark_high_poly_fallback_prompted(self.preview, target, force_fast=False)
        try:
            bpy.ops.bam_decalit.confirm_high_poly_fallback(
                "INVOKE_DEFAULT",
                preview_name=self.preview.name,
                target_name=target.name,
                poly_count=mesh_polygon_count(target),
            )
        except Exception as exc:
            print(f"BAM Decalit high-poly fallback prompt failed: {exc}")

    def _interactive_fast_preview_enabled(self, context):
        return bool(getattr(context.scene, "bam_decalit_interactive_fast_preview", False))

    def _projection_settings_for_mode(self, context, projection_mode):
        cage = float(decal_setting(self.preview, "bam_decalit_cage", context.scene.bam_decalit_cage))
        offset = float(decal_setting(self.preview, "bam_decalit_offset", context.scene.bam_decalit_offset))
        if projection_mode == PROJECTION_MODE_FAST:
            subdivide_level = scene_subdivide_for_mode(context.scene, PROJECTION_MODE_FAST)
        else:
            subdivide_level = int(
                decal_setting(
                    self.preview,
                    "bam_decalit_subdivide_level",
                    scene_subdivide_for_mode(context.scene, PROJECTION_MODE_TARGET),
                )
            )
        trim = bool(
            decal_setting(
                self.preview,
                "bam_decalit_decals_trim",
                getattr(context.scene, "bam_decalit_decals_trim", True),
            )
        )
        triangulate = bool(
            decal_setting(
                self.preview,
                "bam_decalit_triangulate",
                getattr(context.scene, "bam_decalit_triangulate", False),
            )
        )
        backface = bool(decal_backface_setting(self.preview, True))
        return cage, offset, int(subdivide_level), trim, triangulate, backface

    def _modifier_target_and_mode_for_realtime(self, context, target, cage, requested_mode):
        projection_mode = interactive_realtime_projection_mode(
            requested_mode,
            self._interactive_fast_preview_enabled(context),
        )
        if projection_mode == PROJECTION_MODE_TARGET:
            return sync_decal_topology_patch(context, self.preview, target, cage), projection_mode
        if projection_mode == PROJECTION_MODE_VOLUME:
            return volume_modifier_target_and_mode(context, self.preview, target, cage)
        if requested_mode in {PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME}:
            self._topology_patch_pending = True
        return target, projection_mode

    def _ensure_fast_interactive_projection(self, context):
        if self.preview is None or self.target is None:
            return None
        requested_mode = projection_mode_for_target(self.preview, self.target, self._projection_mode)
        if requested_mode not in {PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME} or not self._interactive_fast_preview_enabled(context):
            return None
        settings = self._projection_settings_for_mode(context, PROJECTION_MODE_FAST)
        modifier = _drag_projection(context, self.preview, self.target, requested_mode, *settings)
        self._topology_patch_pending = True
        return modifier

    def _ensure_final_topology_projection(self, context):
        if self.preview is None or self.target is None:
            return None
        requested_mode = projection_mode_for_target(self.preview, self.target, self._projection_mode)
        if requested_mode not in {PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME}:
            return None
        cage, offset, subdivide_level, trim, triangulate, backface = self._projection_settings_for_mode(context, requested_mode)
        if requested_mode == PROJECTION_MODE_VOLUME:
            patch = sync_volume_patch_for_context(context, self.preview, self.target, cage=cage)
        else:
            patch = sync_decal_topology_patch(context, self.preview, self.target, cage)
        self._last_topology_patch_sync_time = time.perf_counter()
        self._topology_patch_pending = False
        ensure_projection_modifier(
            self.preview,
            patch,
            subdivide_level,
            offset,
            trim,
            projection_mode=requested_mode,
            cage=cage,
            triangulate=triangulate,
            backface=backface,
        )
        sync_projection_carve_objects(self.preview)
        return patch

    def _current_topology_patch_object(self):
        if self.preview is None:
            return None
        name = self.preview.get(PROP_TOPOLOGY_PATCH)
        obj = bpy.data.objects.get(name) if name else None
        return obj if obj is not None and obj.type == "MESH" else None

    def _sync_current_topology_patch(self, context, force=False):
        if self.preview is None or self.target is None:
            return None
        mode = projection_mode_for_target(self.preview, self.target, self._projection_mode)
        if mode not in {PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME}:
            return None
        if not force and self._interactive_fast_preview_enabled(context):
            self._ensure_fast_interactive_projection(context)
            return self._current_topology_patch_object()
        patch = self._current_topology_patch_object()
        force = bool(force or patch is None)
        now = time.perf_counter()
        if not topology_patch_sync_due(self._last_topology_patch_sync_time, now, force=force):
            self._topology_patch_pending = True
            return patch
        if self._topology_patch_pending:
            # Cancel rotation/alignment and forced toggles must restore the
            # actual modifier stack too, even when the helper already exists.
            return self._ensure_final_topology_projection(context)
        cage = float(decal_setting(self.preview, "bam_decalit_cage", context.scene.bam_decalit_cage))
        if mode == PROJECTION_MODE_VOLUME:
            patch = sync_volume_patch_for_context(context, self.preview, self.target, cage=cage)
        else:
            patch = sync_decal_topology_patch(context, self.preview, self.target, cage)
        self._last_topology_patch_sync_time = now
        self._topology_patch_pending = False
        return patch

    def _flush_pending_topology_patch(self, context):
        if not self._topology_patch_pending:
            return None
        patch = self._ensure_final_topology_projection(context)
        if self.preview is not None:
            tag_realtime_projection_update(context, self.preview)
        return patch

    def _sync_projection_for_target(self, context, obj, cage):
        if self.preview is None or obj is None:
            return
        if self._preview_materials is None and self._delete_on_cancel:
            self._preview_materials = finish_decal_materials(context.scene, [self.preview])
        if self.preview.get(APPLIED_CAGE_PROP) != cage:
            self.preview[APPLIED_CAGE_PROP] = cage
        if self.preview.get(PROP_TARGET) != obj.name:
            self.preview[PROP_TARGET] = obj.name
        if getattr(self, "_sidebar_decal_index", -1) < 0:
            self._maybe_prompt_high_poly_fallback(context, obj)
        effective_projection_mode = projection_mode_for_target(self.preview, obj, self._projection_mode)
        modifier_target, modifier_projection_mode = self._modifier_target_and_mode_for_realtime(
            context,
            obj,
            cage,
            effective_projection_mode,
        )
        _cage, offset, subdivide_level, trim, triangulate, backface = self._projection_settings_for_mode(
            context,
            modifier_projection_mode,
        )
        drag_preview = modifier_projection_mode == PROJECTION_MODE_FAST and effective_projection_mode != PROJECTION_MODE_FAST
        if drag_preview:
            _drag_projection(context, self.preview, obj, effective_projection_mode, cage, offset,
                             subdivide_level, trim, triangulate, backface)
        else:
            ensure_projection_modifier(
                self.preview, modifier_target, subdivide_level, offset, trim,
                projection_mode=modifier_projection_mode, cage=cage, triangulate=triangulate, backface=backface,
            )
            sync_projection_carve_objects(self.preview)
        tag_realtime_projection_update(context, self.preview)

    def _side_scale_from_mouse(self, context, event):
        if self.preview is None or self._drag_axes is None or self._side_scale_side is None:
            return
        _center, x_axis, y_axis, px_per_unit_x, px_per_unit_y = self._drag_axes
        delta = Vector((event.mouse_region_x, event.mouse_region_y)) - self._drag_start_mouse
        width, height = resize_dimensions_from_side_delta(
            self._drag_start_width,
            self._drag_start_height,
            self._side_scale_side,
            delta,
            x_axis,
            y_axis,
            px_per_unit_x,
            px_per_unit_y,
            centered=self._side_scale_centered,
        )
        set_decal_dimensions(self.preview, width, height)
        if (
            not self._side_scale_centered
            and self._drag_start_matrix is not None
            and self._side_scale_anchor_side is not None
            and self._side_scale_anchor_world is not None
        ):
            self.preview.matrix_world = anchored_side_resize_matrix(
                self._drag_start_matrix,
                self._side_scale_anchor_side,
                self._side_scale_anchor_world,
                width,
                height,
            )
        set_scene_preview_value(context.scene, "bam_decalit_width", width)
        set_scene_preview_value(context.scene, "bam_decalit_height", height)
        axis_name = "X" if self._side_scale_side.startswith("X") else "Y"
        self._set_hud_text(context, event, f"Scale {axis_name} {width:.2f} x {height:.2f}")
        self._sync_current_topology_patch(context)
        tag_realtime_projection_update(context, self.preview)

    def _update_from_mouse(self, context, event):
        if self.preview is None:
            return
        self._remember_mouse(event)
        hit, location, normal, _face_index, obj, _matrix = self._raycast(context, event)
        if not hit or obj is None or obj.type != "MESH":
            return
        if self._hotkey_move is not None and obj != self.target:
            return
        previous_matrix = None
        if self.target is not None:
            # Track the surface tangent independently of the user's rotation.
            previous_matrix = self._batch_base_frame if self._sidebar_batch else self.preview.matrix_world.copy()
        self.target = obj
        cage = float(decal_setting(self.preview, "bam_decalit_cage", context.scene.bam_decalit_cage))
        hit_base = location + normal.normalized() * cage
        fallback_up_hint = -self._last_ray_direction if self._last_ray_direction else None
        if self._drag_mode == DRAG_MOVE and self._move_local_offset is not None:
            self.preview.matrix_world = move_matrix_from_hit(
                hit_base,
                normal,
                previous_matrix,
                self._move_local_offset,
                fallback_up_hint=fallback_up_hint,
            )
        else:
            self.preview.matrix_world = surface_matrix_preserving_tangent(
                hit_base,
                normal,
                previous_matrix,
                fallback_up_hint=fallback_up_hint,
        )
        if self._hotkey_move is not None:
            self._hotkey_move.changed = True
            self._sync_current_topology_patch(context)
            tag_realtime_projection_update(context, self.preview)
        elif not self._sidebar_batch:
            self._sync_projection_for_target(context, obj, cage)
        return True

    def _set_sidebar_drop_status(self, context):
        action = "Apply"
        if self._sidebar_batch:
            scale = self._batch_fit_scale or self._batch_scale
            action = (f"Place {len(self._sidebar_batch)} decals   Wheel: Scale {scale:.1%}"
                      f"   Ctrl+Wheel: {rotation_hud_text(self._batch_angle)}")
        self._set_workspace_status_text(context, f"LMB: {action}   Esc: Cancel")

    def _update_sidebar_drop(self, context, event, *, wheel_step=0):
        self.drag_mouse = (event.mouse_x, event.mouse_y)
        over_view = not should_pass_through_event_outside_view(context, event, drag_mode=None)
        mouse = (event.mouse_x, event.mouse_y) if self._sidebar_batch else None
        same_hit = over_view and mouse is not None and mouse == self._batch_mouse
        if same_hit and not wheel_step:
            return True
        can_place = same_hit or bool(over_view and self._update_from_mouse(context, event))
        if self._sidebar_batch:
            self._batch_error = None
            if can_place:
                try:
                    if not same_hit:
                        self._preview_sidebar_batch(context, self.preview.matrix_world.copy())
                    if wheel_step:
                        # The dragged card has already moved away from the group's center.
                        self._preview_sidebar_batch(context, self._batch_base_frame, wheel_step,
                                                    rotate=getattr(event, "ctrl", False))
                except Exception as exc:
                    self._batch_error = str(exc)
                    can_place = False
            self._batch_mouse = mouse if can_place else None
        if not can_place:
            self.target = None
        for obj in self._preview_objects():
            if obj.hide_get() == can_place:
                obj.hide_set(not can_place)
        context.window.cursor_set("CROSSHAIR" if can_place else "STOP")
        if context.area is not None:
            context.area.tag_redraw()
        return can_place

    def _modal_sidebar_drop(self, context, event):
        if event.type == "WINDEACTIVATE" or (event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS"):
            self._finish(context, delete_preview=True)
            return {"CANCELLED"}
        if self._sidebar_batch and event.value == "PRESS" and (step := sticky_wheel_delta(event.type)):
            self._update_sidebar_drop(context, event, wheel_step=step)
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            if self._update_sidebar_drop(context, event):
                if self._sidebar_batch:
                    return self._place_sidebar_batch(context)
                select_decal_index(context, self._sidebar_decal_index)
                if self.preview.get(AUTO_OFFSET_PROP, False):
                    refresh_decal_auto_offset(context, self.preview, self.target)
                self._ensure_final_topology_projection(context)
                self.preview.hide_select = False
                self._select_preview(context)
                self._begin_edit_placement(context, self.preview)
                return {"RUNNING_MODAL"}
            if self._batch_error:
                self.report({"WARNING"}, f"Could not place decals: {self._batch_error}")
            self._finish(context, delete_preview=True)
            return {"CANCELLED"}
        if event.type == "MOUSEMOVE" or (event.type == "INBETWEEN_MOUSEMOVE" and not self._sidebar_batch):
            self._update_sidebar_drop(context, event)
        return {"RUNNING_MODAL"}

    def _preview_sidebar_batch(self, context, base_frame, wheel_step=0, *, rotate=False):
        # Cache the original sizes. A fit on a small surface must not shrink subsequent fits.
        previews = self._batch_previews
        if self._batch_sizes is None:
            for index in self._sidebar_batch:
                if index in previews:
                    continue
                source = _placement_source(context, index, self.report)
                if source is None:
                    raise ValueError("A selected decal could not be loaded")
                previews[index] = create_decal_instance(context, source, *source_decal_dimensions(source))
                previews[index].hide_select = True
            self._batch_sizes = [(previews[i][PROP_WIDTH], previews[i][PROP_HEIGHT]) for i in self._sidebar_batch]
            self._batch_layout = batch_card_layout(self._batch_sizes)

        cage = self.preview.bam_decalit_cage
        angle = wheel_adjusted_angle(self._batch_angle, wheel_step) if rotate else self._batch_angle
        frame = rotated_matrix_around_local_z(base_frame, angle) if angle else base_frame
        # Step from the visible size, even when a smaller target has limited the fit.
        scaling = wheel_step != 0 and not rotate
        requested = self._batch_fit_scale * STICKY_SCALE_STEP ** wheel_step if scaling else self._batch_scale
        try:
            scale, positions = fit_batch_to_surface(
                self.target, frame, cage, self._batch_sizes, self._batch_layout, context.evaluated_depsgraph_get(),
                requested_scale=requested, bounds_frame=base_frame,
            )
        except ValueError:
            if wheel_step:
                return  # Keep the last valid fit at the size limit.
            raise
        if scaling:
            if (scale - self._batch_fit_scale) * wheel_step <= 0:
                return
            self._batch_scale = scale
        if self._preview_materials is None:
            self._preview_materials = finish_decal_materials(context.scene, previews.values())
        mode = interactive_realtime_projection_mode(self._projection_mode, self._interactive_fast_preview_enabled(context))
        subdivide = scene_subdivide_for_mode(context.scene, mode) if mode == PROJECTION_MODE_FAST else None
        for index, position, (width, height) in zip(self._sidebar_batch, positions, self._batch_sizes):
            obj = previews[index]
            if obj.hide_get():
                obj.hide_set(False)
            if (obj[PROP_WIDTH], obj[PROP_HEIGHT]) != (width * scale, height * scale):
                set_decal_dimensions(obj, width * scale, height * scale)
            cx, cy = decal_footprint_center(obj, obj[PROP_WIDTH], obj[PROP_HEIGHT])
            matrix = frame.copy()
            matrix.translation = position - frame.to_3x3() @ Vector((cx, cy, 0))
            obj.matrix_world = matrix
            obj[PROP_TARGET] = self.target.name
            obj[APPLIED_CAGE_PROP] = cage
            obj[PROJECTION_MODE_PROP] = mode
            if self._projection_mode == PROJECTION_MODE_TARGET and surface_uv_enabled():
                obj[PROP_SURFACE_UV_VERSION] = SURFACE_UV_VERSION
            refresh_decal_auto_offset(context, obj, self.target, preview=True)
            sync_decal_projection(context, obj, subdivide_override=subdivide, defer_update=True,
                                  drag_preview=mode == PROJECTION_MODE_FAST and mode != self._projection_mode)
        context.view_layer.update()
        self._batch_base_frame = base_frame
        self._batch_frame = frame
        if self._batch_fit_scale != scale or self._batch_angle != angle:
            self._batch_angle = angle
            self._batch_fit_scale = scale
            self._set_sidebar_drop_status(context)

    def _place_sidebar_batch(self, context):
        # Commit the displayed transforms, upgrading Fast Preview only on release.
        decals = self._batch_previews.values()
        try:
            for obj in decals:
                if projection_mode_from_decal(obj) == self._projection_mode:
                    continue
                obj[PROJECTION_MODE_PROP] = self._projection_mode
                sync_decal_projection(context, obj, defer_update=True)
            validate_batch_projection(decals, self._batch_frame, context.evaluated_depsgraph_get())
            for obj in decals:
                refresh_decal_auto_offset(context, obj, self.target)
        except Exception as exc:
            self._finish(context, delete_preview=True)
            self.report({"WARNING"}, f"Could not place decals: {exc}")
            return {"CANCELLED"}

        select_decal_index(context, self._sidebar_decal_index)
        self._select_preview(context)
        finish_decal_materials(context.scene, decals)
        for obj in decals:
            obj[PROP_PREVIEW] = False
            obj.hide_select = False
            obj.select_set(True)
        self._finish(context, delete_preview=False)
        return {"FINISHED"}

    def _begin_edit_placement(self, context, decal):
        self._sidebar_decal_index = -1
        self._is_edit_mode = True
        self.preview = decal
        self.source = bpy.data.objects.get(decal.get(PROP_SOURCE, ""))
        self.target = existing_decal_target(decal)
        self._projection_mode = projection_mode_from_decal(decal)
        self._delete_on_cancel = False
        self._original_hide_select = decal.hide_select
        self.target = prepare_existing_decal_for_edit(context, decal)
        self._initial_offset_placement = self._offset_placement()
        self._offset_order_placement = None
        if self.target is not None:
            clear_topology_target_cache(self.target)
        motion_state = edit_mode_initial_motion_state()
        self._is_locked = motion_state["is_locked"]
        self._drag_mode = motion_state["drag_mode"]
        self._is_navigating_view = False
        self._drag_handle = None
        self._drag_axes = None
        self._drag_rotation_center = None
        self._drag_start_matrix = None
        self._resize_centered = False
        self._resize_anchor_handle = None
        self._resize_anchor_world = None
        self._draw_handle = overlay.add_draw_handler(self)
        self._sticky_move = motion_state["sticky_move"]
        self._sticky_toggle_candidate = False
        self._body_press_mouse = None
        self._last_mouse_region = None
        self._hud_text = motion_state["hud_text"]
        self._hud_mouse = None
        self._apply_button_hovered = False
        self._bottom_checkbox_hovered = None
        self._bottom_button_hovered = None
        self._carve_mode = False
        self._carve_points = []
        self._carve_restore = False
        self._wheel_adjust_keys = set()
        self._move_local_offset = None
        self._axis_drag_axis = None
        self._axis_drag_plane = None
        self._axis_drag_screen_axis = None
        self._axis_drag_secondary_screen_axis = None
        self._axis_drag_px_per_unit = 1.0
        self._axis_drag_secondary_px_per_unit = 1.0
        self._axis_drag_start_cage = 0.0
        self._axis_drag_start_offset = 0.0
        self._axis_drag_z_adjust_mode = AXIS_Z_ADJUST_CAGE
        self._axis_scale_center = None
        self._axis_scale_start_width = 1.0
        self._axis_scale_start_height = 1.0
        self._hotkey_scale_active = False
        self._hotkey_rotate_active = False
        self._hotkey_rotate_origin_matrix = None
        self._side_scale_side = None
        self._side_scale_centered = False
        self._side_scale_anchor_side = None
        self._side_scale_anchor_world = None
        self._clear_alignment()
        self._axis_gizmo_mode = overlay.AXIS_GIZMO_MODE_TRANSLATE
        self._last_topology_patch_sync_time = None
        self._topology_patch_pending = False
        context.window.cursor_set("CROSSHAIR")
        self._set_edit_status_text(context)
        if context.area:
            context.area.tag_redraw()

    def _offset_placement(self):
        decal = self.preview
        return decal.matrix_world.copy(), decal.get(PROP_WIDTH), decal.get(PROP_HEIGHT), decal.get(PROP_TARGET)

    def _update_surface_uv_version(self):
        if self._projection_mode != PROJECTION_MODE_TARGET or not surface_uv_enabled():
            return
        initial = self._initial_offset_placement
        if self._delete_on_cancel or (
            initial is not None and (
                (initial[0].translation - self.preview.matrix_world.translation).length_squared > 1.e-12
                or initial[3] != self.preview.get(PROP_TARGET)
            )
        ):
            self.preview[PROP_SURFACE_UV_VERSION] = SURFACE_UV_VERSION

    def _confirm_placement(self, context):
        if self.preview is None or self.target is None:
            self.report({"WARNING"}, "Click a mesh surface before confirming")
            return {"RUNNING_MODAL"}
        if self.preview.get(AUTO_OFFSET_PROP, False):
            placement = self._offset_placement()
            if placement != self._offset_order_placement:
                refresh_decal_auto_offset(
                    context, self.preview, self.target,
                    preserve_layer=placement == self._initial_offset_placement,
                )
        self._update_surface_uv_version()
        self._ensure_final_topology_projection(context)
        finish_decal_materials(context.scene, [self.preview])
        self.preview[PROP_PREVIEW] = False
        self.preview.hide_select = False
        self._select_preview(context)
        self._finish(context, delete_preview=False, restore_existing=False)
        return {"FINISHED"}

    def _select_preview(self, context):
        for obj in context.selected_objects:
            obj.select_set(False)
        self.preview.select_set(True)
        context.view_layer.objects.active = self.preview

    def _finish(self, context, delete_preview, restore_existing=False):
        if _placement_sessions.get(getattr(self, "_placement_window", None)) is self:
            del _placement_sessions[self._placement_window]
        self._sidebar_card_held = False
        overlay.clear_overlay_tooltip(self)
        if self._draw_handle is not None:
            overlay.remove_draw_handler(self._draw_handle)
            self._draw_handle = None
        if not delete_preview and self.preview is not None and self._topology_patch_pending:
            self._flush_pending_topology_patch(context)
        self._clear_status_text(context)
        context.window.cursor_set("DEFAULT")
        clear_active_preview(context.scene, self.preview)
        if delete_preview and self.preview is not None and self.preview.name in bpy.data.objects:
            for obj in self._preview_objects():
                remove_decal_carve_objects(obj)
                remove_decal_topology_patch_object(obj, remove_unused_mesh=True)
                mesh = obj.data
                bpy.data.objects.remove(obj, do_unlink=True)
                if not mesh.users:
                    bpy.data.meshes.remove(mesh)
        elif self.preview is not None and self.preview.name in bpy.data.objects:
            self.preview[PROP_PREVIEW] = False
            if restore_existing and self._original_hide_select is not None:
                self.preview.hide_select = self._original_hide_select
        cleanup_orphan_decal_data_helpers(context.scene)
        for material in getattr(self, "_preview_materials", None) or ():
            try:
                if material.users == 0:
                    bpy.data.materials.remove(material)
            except ReferenceError:
                pass
        self._preview_materials = None
        self._batch_previews = None
        quick = getattr(self, "_quick_selection", None)
        if quick and quick[0] == self.preview:
            _, previous, selection = quick
            objects = context.view_layer.objects
            for obj in selection:
                if objects.get(obj.name) == obj:
                    obj.select_set(True)
            if restore_existing and previous and objects.get(previous.name) == previous:
                objects.active = previous
        self._quick_selection = None
        self._sidebar_batch = ()
        self.preview = None
        self.source = None
        self.target = None
        self._drag_handle = None
        self._drag_mode = None
        self._drag_axes = None
        self._drag_rotation_center = None
        self._drag_rotation_axis = "Z"
        self._drag_start_matrix = None
        self._resize_centered = False
        self._resize_anchor_handle = None
        self._resize_anchor_world = None
        self._is_locked = False
        self._is_navigating_view = False
        self._sticky_move = False
        self._sticky_toggle_candidate = False
        self._body_press_mouse = None
        self._hold_move_dragged = False
        self._last_mouse_region = None
        self._hud_text = ""
        self._hud_mouse = None
        self._apply_button_hovered = False
        self._bottom_overlay_mouse_down = False
        self._bottom_checkbox_hovered = None
        self._bottom_button_hovered = None
        self._carve_mode = False
        self._carve_points = []
        self._carve_restore = False
        self._delete_on_cancel = True
        self._original_hide_select = None
        self._wheel_adjust_keys = None
        self._move_local_offset = None
        self._projection_mode = DEFAULT_PROJECTION_MODE
        self._hotkey_move = None
        self._hotkey_scale_active = False
        self._hotkey_rotate_active = False
        self._hotkey_rotate_origin_matrix = None
        self._is_edit_mode = False
        self._axis_gizmo_mode = overlay.AXIS_GIZMO_MODE_TRANSLATE
        self._last_topology_patch_sync_time = None
        self._topology_patch_pending = False
        self._clear_axis_drag()
        self._side_scale_side = None
        self._side_scale_centered = False
        self._side_scale_anchor_side = None
        self._side_scale_anchor_world = None
        self._clear_alignment()
        if context.area:
            context.area.tag_redraw()


class BAM_DECALIT_OT_start_placement(_BAMDecalitPlacementModalMixin, bpy.types.Operator):
    sidebar_decal_index: bpy.props.IntProperty(default=-1, min=-1, options={"SKIP_SAVE", "HIDDEN"})
    projection_mode: bpy.props.EnumProperty(
        name="Projection Mode",
        description="Geometry Nodes projection strategy for the placed decal",
        items=(
            (PROJECTION_MODE_TARGET, "Target Topology", "Build the decal from the target surface topology"),
            (PROJECTION_MODE_FAST, "Fast Interactive Preview", "Use the legacy subdivide and raycast projection"),
            (PROJECTION_MODE_VOLUME, "Volume (BETA)", "Project flat contact topology while preserving raised source volume"),
        ),
        default=PROJECTION_MODE_TARGET,
        options={"SKIP_SAVE"},
    )


class BAM_DECALIT_OT_edit_placement(_BAMDecalitPlacementModalMixin, bpy.types.Operator):
    bl_idname = "bam_decalit.edit_placement"
    bl_label = "Decal IT EditMode"
    bl_description = "Reopen the selected BAM Decalit object for viewport editing"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        obj = selected_context_object(context)
        return obj is not None and can_edit_existing_decal(obj) and not obj.get(PROP_PREVIEW)

    def invoke(self, context, event):
        decal = selected_context_object(context)
        if decal is None or not can_edit_existing_decal(decal):
            self.report({"ERROR"}, "Select a BAM Decalit mesh object first")
            return {"CANCELLED"}

        self._begin_edit_placement(context, decal)
        _track_placement(context, self)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}


_BAKED_DECALIT_PROP_PREFIXES = ("bam_decalit_", "_bam_decalit_")
_BAKED_DECALIT_RNA_PROPS = (
    "bam_decalit_cage",
    "bam_decalit_offset",
    "bam_decalit_subdivide_level",
    "bam_decalit_decals_trim",
    "bam_decalit_triangulate",
)


def _clear_baked_decalit_properties(decal):
    for prop_name in _BAKED_DECALIT_RNA_PROPS:
        if not hasattr(decal, prop_name):
            continue
        try:
            decal.property_unset(prop_name)
        except (AttributeError, TypeError, RuntimeError):
            pass
    for prop_name in list(decal.keys()):
        if str(prop_name).startswith(_BAKED_DECALIT_PROP_PREFIXES):
            del decal[prop_name]


def _evaluated_decal_mesh(context, decal):
    depsgraph = context.evaluated_depsgraph_get()
    evaluated = decal.evaluated_get(depsgraph)
    try:
        mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
    except TypeError:
        mesh = evaluated.to_mesh()
    try:
        return mesh.copy()
    finally:
        evaluated.to_mesh_clear()


def bake_decal_to_mesh(context, decal):
    if not can_edit_existing_decal(decal) or decal.get(PROP_PREVIEW):
        return False

    baked_mesh = _evaluated_decal_mesh(context, decal)
    baked_mesh.name = unique_decal_name(
        bpy.data.meshes, f"{decal_name(decal.name)}_BakedMesh", owner=baked_mesh,
    )
    old_mesh = decal.data

    remove_decal_carve_objects(decal)
    remove_decal_topology_patch_object(decal)
    for modifier in list(decal.modifiers):
        decal.modifiers.remove(modifier)
    decal.data = baked_mesh
    _clear_baked_decalit_properties(decal)
    decal[PROP_BAKED] = True
    decal.hide_select = False
    clear_active_preview(context.scene, decal)
    cleanup_orphan_decal_data_helpers(context.scene)

    if old_mesh is not None and old_mesh.users == 0 and old_mesh.name in bpy.data.meshes:
        bpy.data.meshes.remove(old_mesh)
    return True


class BAM_DECALIT_OT_hide_backfaces(bpy.types.Operator):
    bl_idname = "bam_decalit.hide_backfaces"
    bl_label = "Hide Backfaces"
    bl_description = "Make the back of selected decals transparent without disabling front reflections"
    bl_options = {"UNDO"}

    def execute(self, context):
        decals = [obj for obj in selected_local_decals(context) if obj.is_editable]
        if not decals:
            return {"CANCELLED"}
        set_decal_backfaces(decals, not all(decal_hides_backfaces(obj) for obj in decals))
        return {"FINISHED"}


RAY_VISIBILITY_ITEMS = tuple(
    (key, label, bpy.types.Object.bl_rna.properties[key].description)
    for key, label in (
        ("visible_camera", "Camera"),
        ("visible_diffuse", "Diffuse"),
        ("visible_glossy", "Glossy"),
        ("visible_transmission", "Transmission"),
        ("visible_volume_scatter", "Volume Scatter"),
        ("visible_shadow", "Shadow"),
        ("visible_raycast", "Raycast"),
    )
    if key in bpy.types.Object.bl_rna.properties
)


class BAM_DECALIT_OT_toggle_ray_visibility(bpy.types.Operator):
    bl_idname = "bam_decalit.toggle_ray_visibility"
    bl_label = "Toggle Decal Ray Visibility"
    bl_description = "Toggle this ray type for selected decals. Mixed values switch off together"
    bl_options = {"UNDO", "INTERNAL"}

    ray: bpy.props.EnumProperty(
        name="Ray Type",
        items=RAY_VISIBILITY_ITEMS,
        default="visible_shadow",
        options={"SKIP_SAVE"},
    )

    @classmethod
    def description(cls, context, properties):
        info = bpy.types.Object.bl_rna.properties[properties.ray].description
        return f"{info}. Mixed values switch off together"

    def execute(self, context):
        decals = [obj for obj in selected_local_decals(context)
                  if obj.is_editable and not obj.is_property_readonly(self.ray)]
        if not decals:
            self.report({"INFO"}, "Select an editable decal first")
            return {"CANCELLED"}
        value = not any(getattr(obj, self.ray) for obj in decals)
        for obj in decals:
            setattr(obj, self.ray, value)
        return {"FINISHED"}


class BAM_DECALIT_OT_update_decal_normals(bpy.types.Operator):
    bl_idname = "bam_decalit.update_decal_normals"
    bl_label = "Update All Decal Normals"
    bl_description = (
        "Update older Geometry Nodes normal transfer on all decals in this scene, including hidden decals. "
        "Keep each decal's settings. Shift-click to also switch standard Modifier transfers to Geometry Nodes"
    )
    bl_options = {"UNDO"}
    include_modifiers: bpy.props.BoolProperty(
        name="Convert Modifier to Geometry Nodes", default=False, options={"SKIP_SAVE"},
    )

    def invoke(self, context, event):
        self.include_modifiers = event.shift
        return self.execute(context)

    @classmethod
    def poll(cls, context):
        if _placement_sessions or getattr(context, "mode", None) != "OBJECT":
            cls.poll_message_set("Finish placement and return to Object Mode first")
            return False
        return context.scene is not None

    def execute(self, context):
        counts = update_scene_decal_normals(context.scene, include_modifiers=self.include_modifiers)
        text = f"Decals updated: {counts['updated']}, current: {counts['current']}, Modifier: {counts['modifier']}"
        if counts["skipped"]:
            text += f", skipped: {counts['skipped']} (see system console)"
        self.report({"WARNING"} if counts["skipped"] else {"INFO"}, text)
        return {"FINISHED"} if counts["updated"] else {"CANCELLED"}


class BAM_DECALIT_OT_bake_decal(bpy.types.Operator):
    bl_idname = "bam_decalit.bake_decal"
    bl_label = "Decal IT Bake"
    bl_description = (
        "Bake all selected decals into plain meshes; they cannot be edited with Decal IT Edit Mode "
        "afterwards and all modifiers will be applied"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return bool(selected_bam_decals(context))

    def draw(self, context):
        decals = selected_bam_decals(context)
        label = "decal" if len(decals) == 1 else "decals"
        col = self.layout.column(align=True)
        col.label(text=f"Bake {len(decals)} selected {label} into plain meshes?", icon="ERROR")
        col.label(text="It cannot be edited with Decal IT Edit Mode afterwards.")
        col.label(text="All modifiers will be applied.")

    def invoke(self, context, event):
        decals = selected_bam_decals(context)
        if not decals:
            self.report({"ERROR"}, "Select one or more BAM Decalit mesh objects first")
            return {"CANCELLED"}
        count = len(decals)
        label = "decal" if count == 1 else "decals"
        message = (
            f"Bake {count} selected {label} into plain meshes? "
            "They cannot be edited with Decal IT Edit Mode afterwards."
        )
        try:
            return context.window_manager.invoke_confirm(
                self,
                event,
                title="Decal IT Bake",
                message=message,
                confirm_text="Bake",
                icon="ERROR",
            )
        except TypeError:
            return context.window_manager.invoke_props_dialog(self, width=420)

    def execute(self, context):
        decals = selected_bam_decals(context)
        baked_count = sum(bake_decal_to_mesh(context, decal) for decal in decals)
        if baked_count == 0:
            self.report({"ERROR"}, "Select one or more BAM Decalit mesh objects first")
            return {"CANCELLED"}
        label = "decal" if baked_count == 1 else "decals"
        self.report({"INFO"}, f"Decal IT: {baked_count} {label} baked to plain meshes")
        return {"FINISHED"}


class BAM_DECALIT_OT_delete_decals(bpy.types.Operator):
    bl_idname = "bam_decalit.delete_decals"
    bl_label = "Delete Decals"
    bl_description = "Delete selected decals and their unused DecalsData, including baked decals"
    bl_options = {"REGISTER", "UNDO"}

    from_delete_key: bpy.props.BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return getattr(context, "mode", "OBJECT") == "OBJECT" and bool(selected_deletable_decals(context))

    def invoke(self, context, _event):
        decals = selected_deletable_decals(context)
        if self.from_delete_key and len(decals) != len(context.selected_objects):
            return {"PASS_THROUGH"}
        self._confirmed_selection = {obj.as_pointer() for obj in decals}
        return context.window_manager.invoke_props_dialog(
            self, width=390, title="Delete Decals", confirm_text="Delete", cancel_default=True,
        )

    def draw(self, context):
        decals = selected_deletable_decals(context)
        col = self.layout.column(align=True)
        label = "decal" if len(decals) == 1 else "decals"
        col.label(text=f"Delete {len(decals)} selected {label}?", icon="TRASH")
        if _decal_delete_helpers(decals):
            col.label(text="Unshared DecalsData helpers will also be deleted.")
        target_names = {obj.name for obj in decals}
        if any(obj not in decals and obj.get(PROP_TARGET) in target_names for obj in context.scene.objects):
            col.label(text="Other decals may lose a projection target.", icon="ERROR")

    def execute(self, context):
        decals = selected_deletable_decals(context)
        if not decals or getattr(self, "_confirmed_selection", {obj.as_pointer() for obj in decals}) != {
            obj.as_pointer() for obj in decals
        }:
            return {"CANCELLED"}
        helpers = _decal_delete_helpers(decals)
        meshes = {obj.data for obj in (*decals, *helpers) if obj.type == "MESH"}
        with context.temp_override(selected_objects=decals, selected_editable_objects=decals):
            result = bpy.ops.object.delete("EXEC_DEFAULT", use_global=False)
        if "FINISHED" not in result:
            return result
        for helper in helpers:
            # Blender keeps shared decals in other scenes, along with the data they still use.
            if helper.parent is None or not helper.parent.users_scene:
                bpy.data.objects.remove(helper, do_unlink=True)
        for mesh in meshes:
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        return {"FINISHED"}


class BAM_DECALIT_OT_decal_it_or_edit(bpy.types.Operator):
    bl_idname = "bam_decalit.decal_it_or_edit"
    bl_label = "Decal IT / Edit"
    bl_description = "Edit the selected BAM Decalit object, or place a new decal when none is selected"
    bl_options = {"REGISTER", "UNDO"}

    projection_mode: bpy.props.EnumProperty(
        name="Projection Mode",
        items=(
            (PROJECTION_MODE_TARGET, "Target Topology", "Build the decal from the target surface topology"),
            (PROJECTION_MODE_FAST, "Simple", "Use subdivided source geometry for projection"),
            (PROJECTION_MODE_VOLUME, "Volume", "Preserve raised source volume"),
        ),
        default=PROJECTION_MODE_TARGET,
        options={"SKIP_SAVE"},
    )

    @classmethod
    def poll(cls, context):
        if BAM_DECALIT_OT_edit_placement.poll(context) or active_decal_item(context.scene) is not None:
            return True
        cls.poll_message_set(EMPTY_DECAL_LIBRARY_MESSAGE)
        return False

    def invoke(self, context, _event):
        # Blender keeps the invoking region on the modal handler.
        if BAM_DECALIT_OT_edit_placement.poll(context):
            return bpy.ops.bam_decalit.edit_placement("INVOKE_REGION_WIN")
        return bpy.ops.bam_decalit.start_placement(
            "INVOKE_REGION_WIN",
            projection_mode=self.projection_mode,
        )


class BAM_DECALIT_OT_set_placement_mode(bpy.types.Operator):
    bl_idname = "bam_decalit.set_placement_mode"
    bl_label = "Set Decal IT Mode"
    bl_description = (
        "Choose Decal It Simple to create the decal from the decal mesh geometry with subdivision, "
        "Decal IT Volume (BETA) to preserve raised source geometry, or Decal It to use the target mesh topology"
    )
    bl_options = {"REGISTER", "UNDO"}

    mode: bpy.props.EnumProperty(
        name="Mode",
        items=(
            (PROJECTION_MODE_TARGET, "Decal It", "Use the target mesh topology as decal geometry"),
            (
                PROJECTION_MODE_FAST,
                "Decal It Simple",
                "The decal will be created from the decal mesh geometry and subdivision will be applied",
            ),
            (
                PROJECTION_MODE_VOLUME,
                "Decal IT Volume (BETA)",
                "Flat contact geometry follows the target topology while raised source geometry keeps its volume",
            ),
        ),
        default=PROJECTION_MODE_TARGET,
        options={"SKIP_SAVE"},
    )

    @classmethod
    def description(cls, _context, properties):
        mode = getattr(properties, "mode", PROJECTION_MODE_TARGET)
        if mode == PROJECTION_MODE_FAST:
            return "The decal will be created from the decal mesh geometry and subdivision will be applied"
        if mode == PROJECTION_MODE_VOLUME:
            return "Flat contact geometry follows the target topology while raised source geometry keeps its volume"
        return "Use the target mesh topology as decal geometry"

    def execute(self, context):
        context.scene.bam_decalit_placement_mode = self.mode
        sync_active_scene_subdivide(context.scene)
        return {"FINISHED"}


def apply_confirmed_high_poly_fallback(context, preview, target):
    if preview is None or target is None or preview.name not in bpy.data.objects or target.name not in bpy.data.objects:
        return False
    mark_high_poly_fallback_prompted(preview, target, force_fast=True)
    cage = float(decal_setting(preview, "bam_decalit_cage", getattr(context.scene, "bam_decalit_cage", 0.2)))
    offset = float(decal_setting(preview, "bam_decalit_offset", getattr(context.scene, "bam_decalit_offset", 0.002)))
    subdivide_level = int(
        decal_setting(
            preview,
            "bam_decalit_subdivide_level",
            getattr(context.scene, "bam_decalit_subdivide_level", 3),
        )
    )
    trim = bool(
        decal_setting(
            preview,
            "bam_decalit_decals_trim",
            getattr(context.scene, "bam_decalit_decals_trim", True),
        )
    )
    backface = bool(decal_backface_setting(preview, True))
    ensure_projection_modifier(
        preview,
        target,
        subdivide_level,
        offset,
        trim,
        projection_mode=PROJECTION_MODE_FAST,
        cage=cage,
        backface=backface,
    )
    sync_projection_carve_objects(preview)
    tag_realtime_projection_update(context, preview)
    return True


class BAM_DECALIT_OT_confirm_high_poly_fallback(bpy.types.Operator):
    bl_idname = "bam_decalit.confirm_high_poly_fallback"
    bl_label = "Use Fast Fallback?"
    bl_description = "Confirm Fast Interactive Preview fallback for very dense target meshes"
    bl_options = {"INTERNAL"}

    preview_name: bpy.props.StringProperty(options={"SKIP_SAVE"})
    target_name: bpy.props.StringProperty(options={"SKIP_SAVE"})
    poly_count: bpy.props.IntProperty(default=0, options={"SKIP_SAVE"})

    def _preview_and_target(self):
        preview = bpy.data.objects.get(self.preview_name)
        target = bpy.data.objects.get(self.target_name)
        return preview, target

    def invoke(self, context, event):
        preview, target = self._preview_and_target()
        if preview is None or target is None:
            return {"CANCELLED"}
        if not self.poly_count:
            self.poly_count = mesh_polygon_count(target)
        mark_high_poly_fallback_prompted(preview, target, force_fast=False)
        message = (
            f"Target '{target.name}' has {self.poly_count:,} polygons. "
            "Use Fast Interactive Preview fallback?"
        )
        try:
            return context.window_manager.invoke_confirm(
                self,
                event,
                title="BAM Decalit",
                message=message,
                confirm_text="Yes",
                icon="QUESTION",
            )
        except TypeError:
            return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        preview, target = self._preview_and_target()
        if not apply_confirmed_high_poly_fallback(context, preview, target):
            self.report({"ERROR"}, "High-poly fallback target is no longer available")
            return {"CANCELLED"}
        self.report({"INFO"}, "Fast Interactive Preview fallback enabled")
        return {"FINISHED"}

    def cancel(self, _context):
        preview, target = self._preview_and_target()
        mark_high_poly_fallback_prompted(preview, target, force_fast=False)
        return {"CANCELLED"}


class BAM_DECALIT_OT_cancel_placement(bpy.types.Operator):
    bl_idname = "bam_decalit.cancel_placement"
    bl_label = "Cancel Decal IT"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, _context):
        removed = 0
        for obj in list(bpy.data.objects):
            if obj.get(PROP_PREVIEW):
                remove_decal_carve_objects(obj)
                remove_decal_topology_patch_object(obj)
                bpy.data.objects.remove(obj, do_unlink=True)
                removed += 1
        cleanup_orphan_decal_data_helpers(_context.scene)
        clear_active_preview(_context.scene)
        self.report({"INFO"}, f"Removed {removed} BAM Decalit preview object(s)")
        return {"FINISHED"}


classes = (
    BAM_DECALIT_OT_start_placement,
    BAM_DECALIT_OT_decal_it_or_edit,
    BAM_DECALIT_OT_edit_placement,
    BAM_DECALIT_OT_toggle_ray_visibility,
    BAM_DECALIT_OT_hide_backfaces,
    BAM_DECALIT_OT_update_decal_normals,
    BAM_DECALIT_OT_bake_decal,
    BAM_DECALIT_OT_delete_decals,
    BAM_DECALIT_OT_set_placement_mode,
    BAM_DECALIT_OT_confirm_high_poly_fallback,
    BAM_DECALIT_OT_cancel_placement,
)

_delete_keymaps = []


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    if _clear_placement_sessions not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(_clear_placement_sessions)
    keyconfig = bpy.context.window_manager.keyconfigs.addon
    if keyconfig is not None:
        keymap = keyconfig.keymaps.new(name="Object Mode", space_type="EMPTY")
        key = keymap.keymap_items.new(BAM_DECALIT_OT_delete_decals.bl_idname, "DEL", "PRESS", head=True)
        key.properties.from_delete_key = True
        _delete_keymaps.append((keymap, key))


def unregister():
    _clear_placement_sessions(None)
    if _clear_placement_sessions in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_clear_placement_sessions)
    clear_status_hints()
    for keymap, key in _delete_keymaps:
        try:
            keymap.keymap_items.remove(key)
        except (ReferenceError, RuntimeError):
            pass
    _delete_keymaps.clear()
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
