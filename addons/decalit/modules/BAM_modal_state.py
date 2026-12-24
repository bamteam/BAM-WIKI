import bpy

from .BAM_decal_objects import set_scene_preview_value
from .BAM_object_utils import tag_realtime_projection_update
from .BAM_operator_constants import (
    decal_backface_value,
    BODY_PRESS_BEGIN_HOLD_DRAG,
    BODY_PRESS_END_STICKY,
    DRAG_MOVE,
    HOLD_MOVE_DRAG_THRESHOLD,
    MOUSE_EVENT_TYPES,
    MOVE_STATUS_TEXT,
    STICKY_WHEEL_EVENT_TYPES,
    WHEEL_ADJUST_CAGE,
    WHEEL_ADJUST_OFFSET,
    WHEEL_ADJUST_ROTATE,
    WHEEL_ADJUST_SCALE,
    WHEEL_ADJUST_SUBDIVIDE,
)
from ..projection.BAM_projection_nodes import PROJECTION_MODE_FAST, PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME


def should_update_surface_on_mousemove(is_locked, drag_mode):
    return (not is_locked and drag_mode is None) or drag_mode == DRAG_MOVE


def should_process_surface_move_event(
    event_type,
    is_locked,
    is_sticky_move,
    drag_mode,
):
    return is_mouse_move_event(event_type)


def topology_patch_sync_due(last_sync_time, now, interval=0.05, force=False):
    if force or last_sync_time is None:
        return True
    return float(now) - float(last_sync_time) >= float(interval)


def interactive_realtime_projection_mode(requested_mode, interactive_fast_preview=False, final=False):
    if final:
        return requested_mode
    if requested_mode in {PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME} and bool(interactive_fast_preview):
        return PROJECTION_MODE_FAST
    return requested_mode


def is_decal_move_mode_active(is_locked, is_sticky_move, drag_mode):
    return (not is_locked) or bool(is_sticky_move) or drag_mode == DRAG_MOVE


def should_handle_move_wheel(event_type, is_locked, is_sticky_move, drag_mode):
    return event_type in STICKY_WHEEL_EVENT_TYPES and is_decal_move_mode_active(
        is_locked,
        is_sticky_move,
        drag_mode,
    )


def is_mouse_move_event(event_type):
    return event_type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}


def should_remember_hover_mouse(event_type):
    return event_type in MOUSE_EVENT_TYPES


def movement_status_text():
    return MOVE_STATUS_TEXT


def axis_gizmo_mode_after_key(event_type, event_value, is_locked, drag_mode, current_mode, shift=False):
    current_mode = str(current_mode or "TRANSLATE").upper()
    if current_mode not in {"TRANSLATE", "ROTATE"}:
        current_mode = "TRANSLATE"
    if event_type == "R" and event_value == "PRESS" and bool(shift) and is_locked and drag_mode is None:
        return "TRANSLATE" if current_mode == "ROTATE" else "ROTATE"
    return current_mode


def sticky_move_initial_hud_text():
    return ""


def edit_mode_initial_motion_state():
    return {
        "is_locked": True,
        "drag_mode": None,
        "sticky_move": False,
        "hud_text": "",
    }


def sticky_move_after_body_click(is_sticky_move):
    return not is_sticky_move


def body_press_action(is_sticky_move):
    return BODY_PRESS_END_STICKY if is_sticky_move else BODY_PRESS_BEGIN_HOLD_DRAG


def hold_move_distance_counts_as_drag(distance):
    return float(distance) > HOLD_MOVE_DRAG_THRESHOLD


def should_start_sticky_from_hold_release(is_click, did_drag):
    return bool(is_click and not did_drag)


def wheel_adjust_mode_from_keys(held_keys):
    held_keys = {str(key).upper() for key in held_keys}
    if held_keys.intersection({"CTRL", "LEFT_CTRL", "RIGHT_CTRL"}):
        return WHEEL_ADJUST_ROTATE
    if "S" in held_keys:
        return WHEEL_ADJUST_SUBDIVIDE
    if "O" in held_keys:
        return WHEEL_ADJUST_OFFSET
    if "C" in held_keys:
        return WHEEL_ADJUST_CAGE
    return WHEEL_ADJUST_SCALE


def carve_overlay_restore_state(is_restore, held_keys):
    held_keys = {str(key).upper() for key in (held_keys or set())}
    return bool(is_restore or held_keys.intersection({"CTRL", "LEFT_CTRL", "RIGHT_CTRL"}))


def right_mouse_exits_carve_only(is_carve_mode, event_type):
    return bool(is_carve_mode and event_type == "RIGHTMOUSE")


def cursor_for_apply_button_hover(is_hovered):
    return "HAND_POINT" if is_hovered else "CROSSHAIR"


def cursor_for_bottom_overlay_hover(is_hovered, *, checkbox_hovered=False):
    if checkbox_hovered:
        return "DEFAULT"
    return "HAND_POINT" if is_hovered else "CROSSHAIR"


def should_apply_button_confirm(is_locked, is_hovered, event_type, event_value):
    return bool(is_locked and is_hovered and event_type == "LEFTMOUSE" and event_value == "PRESS")


def apply_button_visible(has_target):
    return bool(has_target)


def should_toggle_bottom_overlay_checkbox(is_visible, hovered_name, event_type, event_value):
    return bool(is_visible and hovered_name and event_type == "LEFTMOUSE" and event_value == "PRESS")


def should_toggle_bottom_overlay_button(is_visible, hovered_name, event_type, event_value):
    return bool(is_visible and hovered_name and event_type == "LEFTMOUSE" and event_value == "PRESS")


def toggle_bottom_overlay_checkbox(context, preview, checkbox_name):
    if checkbox_name == "guides":
        context.scene.bam_decalit_guides = not bool(context.scene.bam_decalit_guides)
        if context.area:
            context.area.tag_redraw()
        return True
    if checkbox_name == "decals_trim":
        value = not bool(getattr(context.scene, "bam_decalit_decals_trim", True))
        set_scene_preview_value(context.scene, "bam_decalit_decals_trim", value)
        if preview is not None and preview.name in bpy.data.objects:
            if hasattr(preview, "bam_decalit_decals_trim"):
                preview.bam_decalit_decals_trim = value
            else:
                preview["bam_decalit_decals_trim"] = value
            tag_realtime_projection_update(context, preview)
        elif context.area:
            context.area.tag_redraw()
        return True
    if checkbox_name == "backface":
        has_preview = preview is not None and preview.name in bpy.data.objects
        current = decal_backface_value(preview) if has_preview else bool(getattr(context.scene, "bam_decalit_backface", False))
        value = not current
        set_scene_preview_value(context.scene, "bam_decalit_backface", value)
        if has_preview:
            if hasattr(preview, "bam_decalit_backface"):
                preview.bam_decalit_backface = value
            else:
                preview["bam_decalit_backface"] = value
            tag_realtime_projection_update(context, preview)
        elif context.area:
            context.area.tag_redraw()
        return True
    if checkbox_name == "interactive_fast_preview":
        context.scene.bam_decalit_interactive_fast_preview = not bool(
            getattr(context.scene, "bam_decalit_interactive_fast_preview", False)
        )
        if context.area:
            context.area.tag_redraw()
        return True
    return False


