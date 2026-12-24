import bpy
import blf
import gpu
import math
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import deque
from urllib.parse import quote, unquote

from bpy.app.handlers import persistent
from gpu_extras.batch import batch_for_shader
from gpu_extras.presets import draw_texture_2d
from bpy_extras.view3d_utils import region_2d_to_origin_3d, region_2d_to_vector_3d
from .BAM_MMOverlay_UI_M import (
    draw_disc as ui_draw_disc,
    draw_line_segments as ui_draw_line_segments,
    draw_partial_round_rect as ui_draw_partial_round_rect,
    draw_partial_round_rect_outline as ui_draw_partial_round_rect_outline,
    draw_polyline as ui_draw_polyline,
    draw_rect as ui_draw_rect,
    draw_rect_outline as ui_draw_rect_outline,
    draw_round_rect as ui_draw_round_rect,
    draw_round_rect_outline as ui_draw_round_rect_outline,
    get_partial_rounded_rect_vertices as ui_get_partial_rounded_rect_vertices,
    get_rounded_rect_vertices as ui_get_rounded_rect_vertices,
)
from .BAM_MMOverlay_UISDF_M import (
    draw_sdf_partial_round_rect,
    draw_sdf_round_rect,
)
from .BAM_MMOverlay_GPUState_M import (
    begin_overlay_2d_gpu_state,
    end_overlay_2d_gpu_state,
)
from .BAM_MMOverlay_Constants_M import *
from .BAM_MMOverlay_State_M import *
from ...register import register_class, unregister_class


addon_keymaps = []
thumbnail_browser_region_width = 320
overlay_preview_cache = {}
overlay_preview_load_queue = deque()
overlay_preview_load_pending = set()
overlay_preview_loader_registered = False
overlay_preview_deferred_refresh_queue = {}
overlay_preview_deferred_refresh_timer_registered = False
overlay_previews_ensure_cooldown_until = 0.0
overlay_previews_ensure_timer_registered = False
overlay_preview_generation_request_state = {}
overlay_preview_generation_next_allowed_at = 0.0
overlay_preview_first_seen_at = {}
overlay_preview_generation_pause_until = 0.0
overlay_background_preview_startup_pause_until = 0.0
overlay_last_file_load_at = 0.0
overlay_restore_timer_registered = False
overlay_preview_worker_state = {
    "enabled": True,
    "active_worker": None,
    "pending_high": deque(),
    "pending_low": deque(),
    "queued": set(),
    "inflight": set(),
    "completed": set(),
    "failed": set(),
    "completed_material_keys": {},
    "failed_material_keys": {},
    "completed_count": 0,
    "failed_count": 0,
    "timer_registered": False,
}
matshaderball_icon_cache = None
overlay_svg_icon_cache = {}
overlay_png_icon_cache = {}
overlay_theme_live_signature = None
overlay_preview_render_preferences_signature = None
overlay_preview_render_preferences_dirty = False
 

def overlay_preview_debug_log(message):
    try:
        print(f"[BAM][OverlayPreview] {message}", flush=True)
    except Exception:
        pass


def get_overlay_preview_debug_state(material):
    if material is None:
        return "material=None"

    try:
        preview = getattr(material, "preview", None)
        if preview is None:
            return f"name={material.name_full} preview=None"

        image_size = getattr(preview, "image_size", (0, 0))
        image_pixels = getattr(preview, "image_pixels_float", None)
        icon_size = getattr(preview, "icon_size", (0, 0))
        icon_pixels = getattr(preview, "icon_pixels_float", None)
        image_pixels_len = len(image_pixels) if image_pixels is not None else 0
        icon_pixels_len = len(icon_pixels) if icon_pixels is not None else 0
        return (
            f"name={material.name_full} "
            f"image={tuple(image_size)} pixels={image_pixels_len} "
            f"icon={tuple(icon_size)} icon_pixels={icon_pixels_len}"
        )
    except Exception as exc:
        return f"name={getattr(material, 'name_full', '<unknown>')} preview_state_error={exc}"


def is_overlay_worker_sized_preview(width, height):
    try:
        width = int(width)
        height = int(height)
    except Exception:
        return False
    if width <= 0 or height <= 0:
        return False
    return min(width, height) >= OVERLAY_PREVIEW_WORKER_SIZE


def material_has_ready_render_preview(material):
    if material is None:
        return False

    try:
        preview = getattr(material, "preview", None)
        if preview is None:
            return False

        image_size = getattr(preview, "image_size", (0, 0))
        width = int(image_size[0]) if image_size else 0
        height = int(image_size[1]) if image_size else 0
        pixels = getattr(preview, "image_pixels_float", None)
        if width <= 0 or height <= 0 or pixels is None or len(pixels) == 0:
            return False

        if not is_overlay_worker_sized_preview(width, height):
            return False

        return overlay_preview_has_visible_content(pixels)
    except Exception:
        return False


def is_bam_automat_runtime_busy():
    try:
        from ... import BAM_BamAutomat_M
        return bool(getattr(BAM_BamAutomat_M, "is_bam_runtime_busy", lambda: False)())
    except Exception:
        return False


def is_overlay_preview_generation_active():
    overlay = globals().get("material_browser_overlay")
    return bool(
        overlay is not None
        and getattr(overlay, "active", False)
        and not getattr(overlay, "collapsed", False)
    )


def update_overlay_theme_preferences(self, context):
    if self is None or is_overlay_theme_update_suspended():
        return

    sync_overlay_theme_live_preview(self, context)


def sync_overlay_theme_live_preview(addon_prefs, context=None):
    global overlay_theme_live_signature

    if addon_prefs is None:
        return False

    theme_signature = tuple(
        tuple(
            normalize_overlay_theme_color(
                getattr(addon_prefs, property_name, default_value),
                default_value,
            )
        )
        for property_name, _label, default_value in OVERLAY_THEME_SPECS
    )

    if theme_signature == overlay_theme_live_signature:
        return False

    overlay_theme_live_signature = theme_signature
    refresh_runtime_overlay_theme_colors(context=context, addon_prefs=addon_prefs)
    clear_overlay_preview_cache()
    clear_matshaderball_icon_cache()
    clear_overlay_svg_icon_cache()
    clear_overlay_png_icon_cache()
    update_custom_browser_ui(addon_prefs, context)
    return True


def get_overlay_preview_render_preferences_signature(context=None):
    return (
        bool(get_overlay_preview_displacement_enabled(context)),
        bool(get_overlay_preview_displacement_scale_override(context)),
        round(float(get_overlay_preview_displacement_scale(context)), 6),
    )


def sync_overlay_preview_render_preferences_signature(context=None, mark_dirty=False):
    global overlay_preview_render_preferences_dirty
    global overlay_preview_render_preferences_signature

    new_signature = get_overlay_preview_render_preferences_signature(context)
    old_signature = overlay_preview_render_preferences_signature
    overlay_preview_render_preferences_signature = new_signature

    if old_signature is None:
        return False

    changed = old_signature != new_signature
    if changed and mark_dirty:
        overlay_preview_render_preferences_dirty = True
    return changed


def update_overlay_preview_render_preferences(self, context):
    if not sync_overlay_preview_render_preferences_signature(context=context, mark_dirty=True):
        return

    clear_overlay_preview_cache()
    clear_overlay_preview_jobs(cancel_worker=True)
    if material_browser_overlay.active:
        material_browser_overlay.tag_redraw()


def pause_overlay_background_previews_for_startup():
    global overlay_background_preview_startup_pause_until

    overlay_background_preview_startup_pause_until = max(
        overlay_background_preview_startup_pause_until,
        time.monotonic() + 10.0,
    )


def is_overlay_background_preview_startup_paused():
    return time.monotonic() < overlay_background_preview_startup_pause_until


def restore_overlay_session_if_needed():
    global overlay_restore_timer_registered

    if material_browser_overlay.active:
        overlay_restore_timer_registered = False
        return None

    wm = get_overlay_session_window_manager()
    if wm is None:
        return 0.25

    session_visible = is_overlay_session_visible()
    saved_visible = is_overlay_visible_saved()
    restore_from_saved_visibility = saved_visible and not session_visible

    if not session_visible and not saved_visible:
        overlay_restore_timer_registered = False
        return None

    window, area, region = find_overlay_session_target_region()
    if window is None or area is None or region is None:
        return 0.25

    try:
        with bpy.context.temp_override(window=window, area=area, region=region):
            result = bpy.ops.bam.toggle_material_browser_overlay('EXEC_DEFAULT', ensure_open=True)
    except Exception as exc:
        print(f"[BAM] Failed to restore MatDeck session state: {exc}")
        return 0.25

    if not material_browser_overlay.active:
        print(f"[BAM] Overlay restore retry, operator result: {result}")
        return 0.25

    if restore_from_saved_visibility:
        pause_overlay_background_previews_for_startup()

    overlay_restore_timer_registered = False
    return None


def request_overlay_previews_ensure():
    # NOTE:
    # Forcing wm.previews_ensure from overlay runtime caused startup crashes in
    # Blender's Vulkan draw path on some systems. Keep this hook as a stable
    # no-op for now so the rest of the preview pipeline can call it safely.
    return False


def invalidate_soft_overlay_previews():
    stale_keys = [
        cache_key
        for cache_key, cache_entry in overlay_preview_cache.items()
        if cache_entry.get("generated_fallback") or cache_entry.get("uses_icon_fallback")
    ]
    for cache_key in stale_keys:
        overlay_preview_cache.pop(cache_key, None)


def remember_overlay_preview_material(material, now=None):
    if material is None:
        return 0.0

    cache_key = get_overlay_preview_cache_key(material)
    if now is None:
        now = time.monotonic()

    first_seen_at = overlay_preview_first_seen_at.get(cache_key)
    if first_seen_at is None:
        overlay_preview_first_seen_at[cache_key] = now
        first_seen_at = now

    return float(first_seen_at)


def process_overlay_previews_ensure():
    global overlay_previews_ensure_timer_registered
    overlay_previews_ensure_timer_registered = False
    return None


def schedule_overlay_restore(first_interval=0.15):
    global overlay_restore_timer_registered

    try:
        timer_alive = bpy.app.timers.is_registered(restore_overlay_session_if_needed)
    except Exception:
        timer_alive = False

    if timer_alive:
        overlay_restore_timer_registered = True
        return

    if overlay_restore_timer_registered and not timer_alive:
        overlay_restore_timer_registered = False

    if overlay_restore_timer_registered:
        return

    if material_browser_overlay.active:
        return

    overlay_restore_timer_registered = True
    try:
        bpy.app.timers.register(restore_overlay_session_if_needed, first_interval=first_interval)
    except Exception:
        overlay_restore_timer_registered = False


@persistent
def cancel_overlay_worker_on_load_pre(_dummy):
    cancel_overlay_preview_worker(clear_pending=True)


@persistent
def restore_overlay_on_load_post(_dummy):
    global overlay_restore_timer_registered, overlay_last_file_load_at

    cancel_overlay_preview_worker(clear_pending=True)
    overlay_restore_timer_registered = False
    overlay_last_file_load_at = time.monotonic()
    if is_overlay_session_visible() or is_overlay_visible_saved():
        schedule_overlay_restore(first_interval=0.5)


def get_browser_window_pointer_id(window_manager):
    return getattr(window_manager, "bammm_browser_window_pointer", "")


def clear_browser_window_pointer(window_manager):
    if hasattr(window_manager, "bammm_browser_window_pointer"):
        window_manager.bammm_browser_window_pointer = ""


def get_browser_window(window_manager):
    target_id = get_browser_window_pointer_id(window_manager)
    if not target_id:
        return None

    for window in window_manager.windows:
        if str(window.as_pointer()) == target_id:
            return window

    clear_browser_window_pointer(window_manager)
    return None


def is_browser_window_context(context):
    if context is None or getattr(context, "window", None) is None:
        return False

    browser_window = get_browser_window(context.window_manager)
    if browser_window is None:
        return False

    return str(context.window.as_pointer()) == str(browser_window.as_pointer())


def configure_browser_window(window):
    if window is None or window.screen is None:
        return

    for area in window.screen.areas:
        area.type = 'PROPERTIES'

        space = area.spaces.active
        if hasattr(space, "context"):
            try:
                space.context = 'SCENE'
            except Exception:
                pass
        if hasattr(space, "search_filter"):
            space.search_filter = ""

        for region in area.regions:
            region.tag_redraw()
        area.tag_redraw()
        break


def redraw_material_manager_areas(context):
    wm = getattr(context, "window_manager", None) if context is not None else None
    if wm is None:
        wm = getattr(bpy.context, "window_manager", None)

    if wm is None:
        screen = getattr(context, "screen", None) if context is not None else None
        if screen is None:
            return
        screens = [screen]
    else:
        screens = []
        for window in wm.windows:
            screen = getattr(window, "screen", None)
            if screen is not None:
                screens.append(screen)

    for screen in screens:
        for area in screen.areas:
            if area.type in {'VIEW_3D', 'PROPERTIES', 'PREFERENCES'}:
                area.tag_redraw()

    overlay = globals().get("material_browser_overlay")
    if overlay is not None and getattr(overlay, "active", False):
        overlay.tag_redraw()


def safe_del_scene_property(property_name):
    if hasattr(bpy.types.Scene, property_name):
        try:
            delattr(bpy.types.Scene, property_name)
        except Exception as exc:
            print(f"[BAM] Failed to delete Scene.{property_name}: {exc}")


def safe_del_window_manager_property(property_name):
    if hasattr(bpy.types.WindowManager, property_name):
        try:
            delattr(bpy.types.WindowManager, property_name)
        except Exception as exc:
            print(f"[BAM] Failed to delete WindowManager.{property_name}: {exc}")


def update_custom_browser_ui(self, context):
    scene = getattr(context, "scene", None)
    overlay = globals().get("material_browser_overlay")
    is_slider_drag = overlay is not None and getattr(overlay, "drag_mode", None) == 'slider'
    if scene is not None and hasattr(scene, "bammm_thumbnail_size") and not is_slider_drag:
        save_thumbnail_size(scene.bammm_thumbnail_size, context)
    redraw_material_manager_areas(context)


def get_thumbnail_browser_region_width(context):
    global thumbnail_browser_region_width

    region = getattr(context, "region", None)
    if region is not None and getattr(region, "type", None) in {'UI', 'WINDOW'}:
        thumbnail_browser_region_width = max(220, getattr(region, "width", 320))

    return max(220, thumbnail_browser_region_width)


def get_thumbnail_browser_metrics(context, filtered_materials=None):
    scene = context.scene
    region_width = get_thumbnail_browser_region_width(context)
    thumbnail_size = scene.bammm_thumbnail_size
    preview_scale = max(2.5, min(12.0, thumbnail_size / 14.0))
    cell_units = max(5.0, min(16.0, thumbnail_size / 14.0 + 2.0))
    cell_pixel_width = max(96, int(thumbnail_size + 42))
    estimated_columns = max(1, int((region_width - 24) / cell_pixel_width))
    base_visible_rows = scene.bammm_thumbnail_browser_height
    visible_rows = base_visible_rows

    material_count = len(filtered_materials) if filtered_materials is not None else len(get_thumbnail_browser_materials(context))
    total_rows = max(1, math.ceil(material_count / estimated_columns)) if material_count else 0
    if getattr(scene, "bammm_thumbnail_selected_only", False) and total_rows > visible_rows:
        visible_rows = total_rows
    max_first_row = max(0, total_rows - visible_rows)

    return {
        "region_width": region_width,
        "thumbnail_size": thumbnail_size,
        "preview_scale": preview_scale,
        "cell_units": cell_units,
        "cell_pixel_width": cell_pixel_width,
        "estimated_columns": estimated_columns,
        "visible_rows": visible_rows,
        "total_rows": total_rows,
        "max_first_row": max_first_row,
    }


def is_event_over_view3d_ui_region(context, event):
    area = getattr(context, "area", None)
    if area is None or getattr(area, "type", None) != 'VIEW_3D':
        return False

    mouse_x = getattr(event, "mouse_x", None)
    mouse_y = getattr(event, "mouse_y", None)
    if mouse_x is None or mouse_y is None:
        return False

    for region in area.regions:
        if region.type != 'UI':
            continue

        if (
            region.x <= mouse_x < (region.x + region.width)
            and region.y <= mouse_y < (region.y + region.height)
        ):
            return True

    return False


def get_button_operator_property(context, name, default=None):
    button_operator = getattr(context, "button_operator", None)
    if button_operator is None:
        return default

    try:
        return getattr(button_operator, name)
    except Exception:
        return default


def get_overlay_search_event_text(event):
    for attribute_name in ("unicode", "ascii"):
        text = getattr(event, attribute_name, "")
        if text and text.isprintable():
            return text
    return ""


def set_thumbnail_browser_scroll(scene, value):
    scene.bammm_thumbnail_scroll = min(1.0, max(0.0, value))


def set_thumbnail_browser_scroll_x(scene, value):
    scene.bammm_thumbnail_scroll_x = min(1.0, max(0.0, value))


def set_overlay_recent_material_scroll(scene, value):
    scene.bammm_recent_material_scroll = min(1.0, max(0.0, value))


def set_thumbnail_browser_height(scene, value):
    scene.bammm_thumbnail_browser_height = min(10, max(1, value))


def set_modal_cursor(context, cursor_name):
    window = getattr(context, "window", None)
    if window is None:
        return

    try:
        window.cursor_modal_set(cursor_name)
    except Exception:
        pass


def get_overlay_card_metrics(thumbnail_size, list_mode=False):
    thumbnail_size = float(min(THUMBNAIL_SIZE_MAX, max(THUMBNAIL_SIZE_MIN, thumbnail_size)))
    if list_mode:
        list_thumb_size = 24.0
        list_text_gap = 8.0
        list_index_w = 24.0
        cell_padding_x = 12.0
        cell_padding_y = 8.0
        return {
            "label_h": 18.0,
            "cell_padding_x": cell_padding_x,
            "cell_padding_y": cell_padding_y,
            "thumb_frame_padding": 0.0,
            "thumb_top_gap": 0.0,
            "label_bottom_gap": 0.0,
            "list_thumb_size": list_thumb_size,
            "list_text_gap": list_text_gap,
            "list_index_w": list_index_w,
            "cell_w": 0.0,
            "cell_h": list_thumb_size + cell_padding_y,
        }

    label_h = 18.0
    cell_padding_x = max(10.0, min(18.0, thumbnail_size * 0.12))
    cell_padding_y = max(8.0, min(12.0, thumbnail_size * 0.10))
    thumb_frame_padding = 2.0 if thumbnail_size <= 72.0 else 4.0
    thumb_top_gap = 2.0 if thumbnail_size <= 72.0 else 4.0
    label_bottom_gap = 8.0 if thumbnail_size <= 72.0 else 10.0
    return {
        "label_h": label_h,
        "cell_padding_x": cell_padding_x,
        "cell_padding_y": cell_padding_y,
        "thumb_frame_padding": thumb_frame_padding,
        "thumb_top_gap": thumb_top_gap,
        "label_bottom_gap": label_bottom_gap,
        "list_thumb_size": 0.0,
        "list_text_gap": 0.0,
        "list_index_w": 0.0,
        "cell_w": thumbnail_size + cell_padding_x,
        "cell_h": thumbnail_size + label_h + cell_padding_y,
    }


def get_overlay_header_height(header_visibility=1.0):
    header_visibility = min(1.0, max(0.0, float(header_visibility)))
    return OVERLAY_HEADER_MIN_HEIGHT + ((OVERLAY_HEADER_FULL_HEIGHT - OVERLAY_HEADER_MIN_HEIGHT) * header_visibility)


def get_overlay_header_hide_button_size(header_visibility=1.0):
    header_visibility = min(1.0, max(0.0, float(header_visibility)))
    return OVERLAY_HEADER_HIDE_BUTTON_MIN_SIZE + (
        (OVERLAY_HEADER_HIDE_BUTTON_MAX_SIZE - OVERLAY_HEADER_HIDE_BUTTON_MIN_SIZE) * header_visibility
    )


def get_overlay_header_layout_metrics(font_id, overlay_width, total_material_count, header_visibility=1.0):
    header_visibility = min(1.0, max(0.0, float(header_visibility)))
    header_content_factor = max(0.0, min(1.0, (header_visibility - 0.40) / 0.60))
    overlay_width = max(120.0, float(overlay_width))

    outer_padding_x = 10.0
    button_gap = 8.0
    toggle_h = 28.0
    header_control_size = 28.0
    filter_button_w = header_control_size
    min_search_w = 96.0
    wrapped_extra_h = 36.0 if header_content_factor > 0.01 else 0.0

    count_text = f"[{total_material_count}]"
    count_text_w, _ = get_text_size(font_id, count_text, 12)
    count_w = max(20.0, count_text_w + 2.0)
    md_text_w, _ = get_text_size(font_id, "MD", 14)
    title_w_full = max(60.0, 34.0 + md_text_w + 6.0)
    title_w_compact = 34.0
    header_hide_button_size = (
        header_control_size
        if header_content_factor > 0.01
        else get_overlay_header_hide_button_size(header_visibility)
    )
    right_buttons_w = (header_control_size * 3.0) + (button_gap * 2.0)
    filter_group_w = (filter_button_w * 3.0) + (button_gap * 2.0)
    two_row_required_w = outer_padding_x + count_w + 6.0 + min_search_w + 8.0 + filter_group_w + outer_padding_x
    three_row_required_w = outer_padding_x + count_w + 8.0 + filter_group_w + outer_padding_x

    def fits_single_row(title_w):
        required_w = (
            outer_padding_x
            + title_w
            + 4.0
            + count_w
            + 6.0
            + min_search_w
            + 8.0
            + filter_group_w
            + button_gap
            + right_buttons_w
            + outer_padding_x
        )
        return overlay_width >= required_w

    wrap_header_controls = True
    title_show_text = False
    title_toggle_w = title_w_compact
    wrap_search_to_third_row = False

    if fits_single_row(title_w_full):
        wrap_header_controls = False
        title_show_text = True
        title_toggle_w = title_w_full
    elif fits_single_row(title_w_compact):
        wrap_header_controls = False
        title_show_text = False
        title_toggle_w = title_w_compact
    else:
        wrap_header_controls = True
        title_show_text = False
        title_toggle_w = title_w_compact
        wrap_search_to_third_row = overlay_width < two_row_required_w and overlay_width >= three_row_required_w

    extra_rows = 0
    if wrap_header_controls:
        extra_rows = 2 if wrap_search_to_third_row else 1

    return {
        "toggle_h": toggle_h,
        "header_control_size": header_control_size,
        "header_button_gap": button_gap,
        "filter_button_w": filter_button_w,
        "min_search_w": min_search_w,
        "count_w": count_w,
        "title_toggle_w": title_toggle_w,
        "title_show_text": title_show_text,
        "header_hide_button_size": header_hide_button_size,
        "wrap_header_controls": wrap_header_controls,
        "wrap_search_to_third_row": wrap_search_to_third_row,
        "extra_height": (wrapped_extra_h * extra_rows) if wrap_header_controls else 0.0,
    }


def get_overlay_min_width(thumbnail_size, list_mode=False, header_visibility=1.0, font_id=0, total_material_count=0):
    header_metrics = get_overlay_header_layout_metrics(
        font_id,
        240.0,
        total_material_count,
        header_visibility=header_visibility,
    )
    card_metrics = get_overlay_card_metrics(thumbnail_size, list_mode=list_mode)
    padding = 14.0
    scrollbar_w = 7.0
    content_gap = 10.0

    if list_mode:
        content_min_width = card_metrics["cell_w"] + (padding * 2.0) + scrollbar_w + content_gap
    else:
        content_min_width = card_metrics["cell_w"] + (padding * 2.0) + scrollbar_w + content_gap

    header_min_width = (
        10.0
        + header_metrics["title_toggle_w"]
        + header_metrics["header_button_gap"]
        + header_metrics["header_hide_button_size"]
        + header_metrics["header_button_gap"]
        + header_metrics["header_control_size"]
        + header_metrics["header_button_gap"]
        + header_metrics["header_control_size"]
        + 10.0
    )

    return max(header_min_width, content_min_width)


def get_overlay_footer_layout_metrics(font_id, overlay_width, thumbnail_size, list_mode=False, horizontal_mode=False):
    overlay_width = max(120.0, float(overlay_width))
    padding = 14.0
    row_h = 24.0
    row_gap = 6.0
    list_toggle_w = 24.0
    add_material_w = 24.0
    slider_w = 116.0
    hscroll_min_w = 80.0
    after_toggle_gap = 10.0
    between_footer_buttons_gap = 6.0
    between_slider_and_scroll_gap = 14.0

    size_value = str(int(round(thumbnail_size)))
    size_label_w, _ = get_text_size(font_id, "Size", 12)
    size_value_w, _ = get_text_size(font_id, size_value, 12)

    slider_show_label = True
    slider_lead_w = max(52.0, size_label_w + size_value_w + 14.0)
    compact_slider_lead_w = max(22.0, size_value_w + 10.0)
    wrap_slider = False

    if not list_mode:
        footer_buttons_w = list_toggle_w + between_footer_buttons_gap + add_material_w
        available_after_toggle = max(24.0, overlay_width - (padding * 2.0) - footer_buttons_w - after_toggle_gap)
        required_full = slider_lead_w + slider_w
        required_compact = compact_slider_lead_w + slider_w
        if horizontal_mode:
            required_full += between_slider_and_scroll_gap + hscroll_min_w
            required_compact += between_slider_and_scroll_gap + hscroll_min_w

        if available_after_toggle >= required_full:
            slider_show_label = True
        elif available_after_toggle >= required_compact:
            slider_show_label = False
            slider_lead_w = compact_slider_lead_w
        else:
            wrap_slider = True
            wrapped_available = max(24.0, overlay_width - (padding * 2.0))
            if wrapped_available >= required_full - (between_slider_and_scroll_gap + hscroll_min_w if horizontal_mode else 0.0):
                slider_show_label = True
            else:
                slider_show_label = False
                slider_lead_w = compact_slider_lead_w

    slider_label_offset = 52.0 if slider_show_label else 0.0
    slider_value_offset = 18.0 if slider_show_label else max(16.0, slider_lead_w - 6.0)
    footer_rows = 1 + (1 if (wrap_slider and not list_mode) else 0)
    footer_h = (row_h * footer_rows) + (row_gap * (footer_rows - 1))

    return {
        "footer_h": footer_h,
        "row_h": row_h,
        "row_gap": row_gap,
        "list_toggle_w": list_toggle_w,
        "add_material_w": add_material_w,
        "slider_w": slider_w,
        "slider_show_label": slider_show_label,
        "slider_lead_w": slider_lead_w,
        "slider_label_offset": slider_label_offset,
        "slider_value_offset": slider_value_offset,
        "wrap_slider": wrap_slider and not list_mode,
        "after_toggle_gap": after_toggle_gap,
        "between_footer_buttons_gap": between_footer_buttons_gap,
        "between_slider_and_scroll_gap": between_slider_and_scroll_gap,
    }


def get_overlay_min_height(thumbnail_size, list_mode=False, header_visibility=1.0, overlay_width=None, font_id=0, total_material_count=0):
    metrics = get_overlay_card_metrics(thumbnail_size, list_mode=list_mode)
    header_metrics = get_overlay_header_layout_metrics(
        font_id,
        overlay_width or DEFAULT_OVERLAY_RECT[2],
        total_material_count,
        header_visibility=header_visibility,
    )
    header_h = get_overlay_header_height(header_visibility) + header_metrics["extra_height"]
    footer_metrics = get_overlay_footer_layout_metrics(
        font_id,
        overlay_width or DEFAULT_OVERLAY_RECT[2],
        thumbnail_size,
        list_mode=list_mode,
        horizontal_mode=True,
    )
    padding = 14.0
    resize_h = 12.0
    footer_h = footer_metrics["footer_h"]
    content_gap = 4.0
    return header_h + padding + resize_h + footer_h + content_gap + metrics["cell_h"]


def restore_modal_cursor(context):
    window = getattr(context, "window", None)
    if window is None:
        return

    try:
        window.cursor_modal_restore()
    except Exception:
        pass


def clear_overlay_preview_cache():
    global overlay_preview_generation_next_allowed_at, overlay_preview_generation_pause_until
    overlay_preview_cache.clear()
    overlay_preview_generation_request_state.clear()
    overlay_preview_first_seen_at.clear()
    overlay_preview_generation_next_allowed_at = 0.0
    overlay_preview_generation_pause_until = 0.0


def clear_matshaderball_icon_cache():
    global matshaderball_icon_cache
    matshaderball_icon_cache = None


def clear_overlay_svg_icon_cache():
    overlay_svg_icon_cache.clear()


def clear_overlay_png_icon_cache():
    overlay_png_icon_cache.clear()


def build_runtime_texture_from_pixels(width, height, pixels):
    try:
        pixel_buffer = gpu.types.Buffer('FLOAT', width * height * 4, pixels)
        return gpu.types.GPUTexture((width, height), format='RGBA16F', data=pixel_buffer)
    except Exception:
        return None


def sanitize_overlay_icon_pixels(pixels):
    if pixels is None:
        return None

    cleaned_pixels = list(pixels)
    pixel_count = len(cleaned_pixels)
    for index in range(0, pixel_count, 4):
        alpha = cleaned_pixels[index + 3]
        if alpha <= 0.0001:
            cleaned_pixels[index] = 0.0
            cleaned_pixels[index + 1] = 0.0
            cleaned_pixels[index + 2] = 0.0

    return cleaned_pixels


def overlay_preview_has_visible_content(pixels):
    if pixels is None:
        return False

    pixel_count = len(pixels) // 4
    if pixel_count <= 0:
        return False

    alpha_stride = max(1, pixel_count // 256) * 4
    for alpha_index in range(3, len(pixels), alpha_stride):
        if pixels[alpha_index] > 0.01:
            return True
    return False


def compose_pixels_over_backdrop(cleaned_pixels, backdrop_color):
    if cleaned_pixels is None or backdrop_color is None or len(backdrop_color) < 3:
        return cleaned_pixels

    background_r = float(backdrop_color[0])
    background_g = float(backdrop_color[1])
    background_b = float(backdrop_color[2])
    background_a = float(backdrop_color[3]) if len(backdrop_color) >= 4 else 1.0
    composed_pixels = list(cleaned_pixels)

    for index in range(0, len(composed_pixels), 4):
        src_r = cleaned_pixels[index]
        src_g = cleaned_pixels[index + 1]
        src_b = cleaned_pixels[index + 2]
        src_a = cleaned_pixels[index + 3]

        out_a = src_a + (background_a * (1.0 - src_a))
        if out_a <= 0.0001:
            composed_pixels[index] = 0.0
            composed_pixels[index + 1] = 0.0
            composed_pixels[index + 2] = 0.0
            composed_pixels[index + 3] = 0.0
            continue

        composed_pixels[index] = ((src_r * src_a) + (background_r * background_a * (1.0 - src_a))) / out_a
        composed_pixels[index + 1] = ((src_g * src_a) + (background_g * background_a * (1.0 - src_a))) / out_a
        composed_pixels[index + 2] = ((src_b * src_a) + (background_b * background_a * (1.0 - src_a))) / out_a
        composed_pixels[index + 3] = out_a

    return composed_pixels


def normalize_overlay_backdrop_color(backdrop_color):
    if backdrop_color is None or len(backdrop_color) < 3:
        return None

    clamped_channels = [
        min(255, max(0, int(round(float(channel) * 255.0))))
        for channel in backdrop_color[:4]
    ]
    if len(clamped_channels) < 4:
        clamped_channels.append(255)
    return tuple(clamped_channels)


def brighten_overlay_color(color, amount):
    if color is None:
        return None

    clamped = tuple(color)
    rgb = tuple(min(1.0, max(0.0, channel + amount)) for channel in clamped[:3])
    if len(clamped) >= 4:
        return rgb + (clamped[3],)
    return rgb


def build_overlay_icon_pixels(icon_name, pixels, backdrop_color=None):
    cleaned_pixels = sanitize_overlay_icon_pixels(pixels)
    if cleaned_pixels is None:
        return None

    if icon_name not in OVERLAY_ICON_BACKDROP_NAMES or backdrop_color is None:
        return cleaned_pixels

    return compose_pixels_over_backdrop(cleaned_pixels, backdrop_color)


def build_overlay_preview_pixels(pixels, backdrop_color=None):
    cleaned_pixels = sanitize_overlay_icon_pixels(pixels)
    if cleaned_pixels is None:
        return None
    if backdrop_color is None:
        backdrop_color = get_overlay_theme_color("bammm_theme_preview_backdrop")
    return compose_pixels_over_backdrop(cleaned_pixels, backdrop_color)


def get_material_preview_style(material):
    color = tuple(material.diffuse_color[:4]) if hasattr(material, "diffuse_color") else (0.8, 0.8, 0.8, 1.0)
    roughness = 0.45
    metallic = 0.0

    node_tree = getattr(material, "node_tree", None)
    if getattr(material, "use_nodes", False) and node_tree is not None:
        principled = next((node for node in node_tree.nodes if getattr(node, "type", "") == 'BSDF_PRINCIPLED'), None)
        if principled is not None:
            base_color_input = principled.inputs.get("Base Color")
            if base_color_input is not None and hasattr(base_color_input, "default_value"):
                value = tuple(base_color_input.default_value)
                if len(value) >= 4:
                    color = value[:4]

            roughness_input = principled.inputs.get("Roughness")
            if roughness_input is not None and hasattr(roughness_input, "default_value"):
                roughness = float(roughness_input.default_value)

            metallic_input = principled.inputs.get("Metallic")
            if metallic_input is not None and hasattr(metallic_input, "default_value"):
                metallic = float(metallic_input.default_value)

    roughness = min(1.0, max(0.0, roughness))
    metallic = min(1.0, max(0.0, metallic))
    return color, roughness, metallic


def build_generated_material_preview_pixels(material, size=None, with_backdrop=True):
    size = int(size or OVERLAY_GENERATED_PREVIEW_SIZE)
    size = max(32, size)

    color, roughness, metallic = get_material_preview_style(material)
    base_r = min(1.0, max(0.0, float(color[0])))
    base_g = min(1.0, max(0.0, float(color[1])))
    base_b = min(1.0, max(0.0, float(color[2])))

    backdrop = get_overlay_theme_color("bammm_theme_preview_backdrop") if with_backdrop else (0.0, 0.0, 0.0, 0.0)
    backdrop_r = float(backdrop[0])
    backdrop_g = float(backdrop[1])
    backdrop_b = float(backdrop[2])
    backdrop_a = float(backdrop[3]) if len(backdrop) >= 4 else (1.0 if with_backdrop else 0.0)

    light_x, light_y, light_z = (-0.42, 0.55, 0.72)
    light_len = math.sqrt((light_x * light_x) + (light_y * light_y) + (light_z * light_z))
    light_x /= light_len
    light_y /= light_len
    light_z /= light_len

    half_x, half_y, half_z = (light_x, light_y, light_z + 1.0)
    half_len = math.sqrt((half_x * half_x) + (half_y * half_y) + (half_z * half_z))
    half_x /= half_len
    half_y /= half_len
    half_z /= half_len

    pixels = [0.0] * (size * size * 4)
    radius = 0.92
    ambient = 0.28
    diffuse_strength = 0.78
    specular_strength = 0.16 + ((1.0 - roughness) * 0.22) + (metallic * 0.14)
    specular_power = 18.0 + ((1.0 - roughness) * 90.0)

    for y in range(size):
        ny = (((y + 0.5) / size) * 2.0 - 1.0) / radius
        for x in range(size):
            nx = (((x + 0.5) / size) * 2.0 - 1.0) / radius
            pixel_index = ((y * size) + x) * 4
            radius_sq = (nx * nx) + (ny * ny)

            if radius_sq > 1.0:
                pixels[pixel_index] = backdrop_r
                pixels[pixel_index + 1] = backdrop_g
                pixels[pixel_index + 2] = backdrop_b
                pixels[pixel_index + 3] = backdrop_a
                continue

            nz = math.sqrt(max(0.0, 1.0 - radius_sq))
            diffuse = max(0.0, (nx * light_x) + (ny * light_y) + (nz * light_z))
            specular = max(0.0, (nx * half_x) + (ny * half_y) + (nz * half_z)) ** specular_power
            rim = ((1.0 - nz) ** 2.0) * 0.10

            shade = ambient + (diffuse * diffuse_strength) + rim
            spec_tint = 1.0 - (metallic * 0.55)

            pixels[pixel_index] = min(1.0, max(0.0, (base_r * shade) + (specular * specular_strength * spec_tint)))
            pixels[pixel_index + 1] = min(1.0, max(0.0, (base_g * shade) + (specular * specular_strength * spec_tint)))
            pixels[pixel_index + 2] = min(1.0, max(0.0, (base_b * shade) + (specular * specular_strength * spec_tint)))
            pixels[pixel_index + 3] = 1.0

    return pixels, size, size


def build_generated_material_preview_cache(material, cache_key, icon_id=0):
    texture, width, height = get_overlay_placeholder_texture()
    raw_texture, raw_width, raw_height = get_overlay_placeholder_texture(use_backdrop=False)
    if texture is None:
        raw_pixels, width, height = build_generated_material_preview_pixels(material, with_backdrop=False)
        backdrop_pixels, _width, _height = build_generated_material_preview_pixels(material, size=width, with_backdrop=True)
        raw_texture = build_runtime_texture_from_pixels(width, height, raw_pixels)
        texture = build_runtime_texture_from_pixels(width, height, backdrop_pixels)
        if texture is None:
            return False
    else:
        width = int(width or raw_width or OVERLAY_GENERATED_PREVIEW_SIZE)
        height = int(height or raw_height or OVERLAY_GENERATED_PREVIEW_SIZE)

    overlay_preview_cache[cache_key] = {
        "texture": texture,
        "raw_texture": raw_texture,
        "size": (width, height),
        "pixel_count": int(width * height * 4),
        "icon_id": int(icon_id or 0),
        "uses_icon_fallback": False,
        "generated_fallback": True,
        "temporary_preview": True,
        "retry_after": 0.0,
        "source": "placeholder",
    }
    return True


def get_overlay_png_icon_texture(icon_name, backdrop_color=None):
    backdrop_key = normalize_overlay_backdrop_color(backdrop_color)
    cache_key = (str(icon_name), backdrop_key)
    if cache_key in overlay_png_icon_cache:
        cache_entry = overlay_png_icon_cache[cache_key]
        if cache_entry is None:
            return None, 0, 0
        return (
            cache_entry.get("texture"),
            cache_entry.get("width", 0),
            cache_entry.get("height", 0),
        )

    icon_path = os.path.join(ICON_RESOURCES_DIR, f"{icon_name}.png")
    if not os.path.exists(icon_path):
        overlay_png_icon_cache[cache_key] = None
        return None, 0, 0

    image = None
    try:
        image = bpy.data.images.load(icon_path, check_existing=False)
        width = int(getattr(image, "size", [0, 0])[0])
        height = int(getattr(image, "size", [0, 0])[1])
        pixels = getattr(image, "pixels", None)
        if width <= 0 or height <= 0 or pixels is None:
            overlay_png_icon_cache[cache_key] = None
            return None, 0, 0

        texture = build_runtime_texture_from_pixels(
            width,
            height,
            build_overlay_icon_pixels(
                icon_name,
                pixels[:],
                backdrop_color=tuple(channel / 255.0 for channel in backdrop_key) if backdrop_key is not None else None,
            ),
        )
        if texture is None:
            overlay_png_icon_cache[cache_key] = None
            return None, 0, 0

        overlay_png_icon_cache[cache_key] = {
            "texture": texture,
            "width": width,
            "height": height,
        }
        return texture, width, height
    except Exception as exc:
        print(f"[BAM] Failed to load overlay PNG icon '{icon_name}': {exc}")
        overlay_png_icon_cache[cache_key] = None
        return None, 0, 0
    finally:
        if image is not None:
            try:
                bpy.data.images.remove(image)
            except Exception:
                pass


def is_svg_command_token(token):
    return len(token) == 1 and token.isalpha()


def svg_distance(point_a, point_b):
    return math.hypot(point_b[0] - point_a[0], point_b[1] - point_a[1])


def svg_arc_to_points(start_point, rx, ry, x_axis_rotation, large_arc_flag, sweep_flag, end_point):
    x1, y1 = start_point
    x2, y2 = end_point
    rx = abs(float(rx))
    ry = abs(float(ry))
    if rx <= 0.0 or ry <= 0.0 or svg_distance(start_point, end_point) <= 1e-8:
        return [end_point]

    phi = math.radians(x_axis_rotation % 360.0)
    cos_phi = math.cos(phi)
    sin_phi = math.sin(phi)

    dx = (x1 - x2) * 0.5
    dy = (y1 - y2) * 0.5
    x1p = cos_phi * dx + sin_phi * dy
    y1p = -sin_phi * dx + cos_phi * dy

    radius_check = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if radius_check > 1.0:
        scale = math.sqrt(radius_check)
        rx *= scale
        ry *= scale

    numerator = (rx * rx * ry * ry) - (rx * rx * y1p * y1p) - (ry * ry * x1p * x1p)
    denominator = (rx * rx * y1p * y1p) + (ry * ry * x1p * x1p)
    if denominator == 0.0:
        return [end_point]

    factor = math.sqrt(max(0.0, numerator / denominator))
    if bool(large_arc_flag) == bool(sweep_flag):
        factor = -factor

    cxp = factor * ((rx * y1p) / ry)
    cyp = factor * (-(ry * x1p) / rx)

    cx = cos_phi * cxp - sin_phi * cyp + ((x1 + x2) * 0.5)
    cy = sin_phi * cxp + cos_phi * cyp + ((y1 + y2) * 0.5)

    theta_1 = math.atan2((y1p - cyp) / ry, (x1p - cxp) / rx)
    theta_delta = math.atan2((-y1p - cyp) / ry, (-x1p - cxp) / rx) - theta_1

    if not sweep_flag and theta_delta > 0.0:
        theta_delta -= math.tau
    elif sweep_flag and theta_delta < 0.0:
        theta_delta += math.tau

    segment_count = max(6, int(abs(theta_delta) / (math.pi / 18.0)))
    points = []
    for index in range(1, segment_count + 1):
        t = theta_1 + theta_delta * (index / segment_count)
        xp = rx * math.cos(t)
        yp = ry * math.sin(t)
        points.append((
            cos_phi * xp - sin_phi * yp + cx,
            sin_phi * xp + cos_phi * yp + cy,
        ))
    return points


def parse_svg_path_data(path_data):
    tokens = SVG_PATH_TOKEN_RE.findall(path_data or "")
    polylines = []
    dots = []
    current_point = (0.0, 0.0)
    subpath_start = None
    current_polyline = None
    command = None
    index = 0

    def begin_polyline():
        nonlocal current_polyline
        if current_polyline is None:
            current_polyline = [current_point]
            polylines.append(current_polyline)

    while index < len(tokens):
        if is_svg_command_token(tokens[index]):
            command = tokens[index]
            index += 1
            if command in {'Z', 'z'}:
                if current_polyline is not None and subpath_start is not None and svg_distance(current_point, subpath_start) > 1e-6:
                    current_polyline.append(subpath_start)
                current_point = subpath_start if subpath_start is not None else current_point
                current_polyline = None
                continue

        if command is None:
            break

        relative = command.islower()
        operation = command.upper()

        if operation == 'M':
            if index + 1 >= len(tokens):
                break
            x_value = float(tokens[index])
            y_value = float(tokens[index + 1])
            index += 2
            current_point = (
                current_point[0] + x_value if relative else x_value,
                current_point[1] + y_value if relative else y_value,
            )
            subpath_start = current_point
            current_polyline = [current_point]
            polylines.append(current_polyline)
            command = 'l' if relative else 'L'
            continue

        if operation == 'L':
            while index + 1 < len(tokens) and not is_svg_command_token(tokens[index]):
                x_value = float(tokens[index])
                y_value = float(tokens[index + 1])
                index += 2
                next_point = (
                    current_point[0] + x_value if relative else x_value,
                    current_point[1] + y_value if relative else y_value,
                )
                if svg_distance(current_point, next_point) <= 0.05:
                    dots.append(next_point)
                else:
                    begin_polyline()
                    current_polyline.append(next_point)
                current_point = next_point
            continue

        if operation == 'H':
            while index < len(tokens) and not is_svg_command_token(tokens[index]):
                x_value = float(tokens[index])
                index += 1
                next_point = (
                    current_point[0] + x_value if relative else x_value,
                    current_point[1],
                )
                if svg_distance(current_point, next_point) <= 0.05:
                    dots.append(next_point)
                else:
                    begin_polyline()
                    current_polyline.append(next_point)
                current_point = next_point
            continue

        if operation == 'V':
            while index < len(tokens) and not is_svg_command_token(tokens[index]):
                y_value = float(tokens[index])
                index += 1
                next_point = (
                    current_point[0],
                    current_point[1] + y_value if relative else y_value,
                )
                if svg_distance(current_point, next_point) <= 0.05:
                    dots.append(next_point)
                else:
                    begin_polyline()
                    current_polyline.append(next_point)
                current_point = next_point
            continue

        if operation == 'A':
            while index + 6 < len(tokens) and not is_svg_command_token(tokens[index]):
                rx = float(tokens[index])
                ry = float(tokens[index + 1])
                rotation = float(tokens[index + 2])
                large_arc_flag = int(float(tokens[index + 3]))
                sweep_flag = int(float(tokens[index + 4]))
                x_value = float(tokens[index + 5])
                y_value = float(tokens[index + 6])
                index += 7

                next_point = (
                    current_point[0] + x_value if relative else x_value,
                    current_point[1] + y_value if relative else y_value,
                )
                arc_points = svg_arc_to_points(
                    current_point,
                    rx,
                    ry,
                    rotation,
                    large_arc_flag,
                    sweep_flag,
                    next_point,
                )
                begin_polyline()
                current_polyline.extend(arc_points)
                current_point = next_point
            continue

        break

    return [polyline for polyline in polylines if len(polyline) >= 2], dots


def get_overlay_svg_icon_data(icon_name):
    cache_key = str(icon_name)
    if cache_key in overlay_svg_icon_cache:
        return overlay_svg_icon_cache[cache_key]

    icon_path = os.path.join(ICON_RESOURCES_DIR, f"{icon_name}.svg")
    if not os.path.exists(icon_path):
        overlay_svg_icon_cache[cache_key] = None
        return None

    try:
        root = ET.parse(icon_path).getroot()
        view_box = [float(part) for part in root.attrib.get("viewBox", "0 0 24 24").split()]
        if len(view_box) != 4:
            view_box = [0.0, 0.0, 24.0, 24.0]
        stroke_width = float(root.attrib.get("stroke-width", "2"))
        polylines = []
        dots = []
        for element in root.iter():
            if element.tag.split('}')[-1] != 'path':
                continue
            if element.attrib.get("stroke") == "none":
                continue
            path_polylines, path_dots = parse_svg_path_data(element.attrib.get("d", ""))
            polylines.extend(path_polylines)
            dots.extend(path_dots)

        icon_data = {
            "view_box": tuple(view_box),
            "stroke_width": stroke_width,
            "polylines": polylines,
            "dots": dots,
        }
        overlay_svg_icon_cache[cache_key] = icon_data
        return icon_data
    except Exception as exc:
        print(f"[BAM] Failed to parse overlay SVG icon '{icon_name}': {exc}")
        overlay_svg_icon_cache[cache_key] = None
        return None


def get_matshaderball_icon_texture():
    global matshaderball_icon_cache

    if matshaderball_icon_cache is not None:
        return (
            matshaderball_icon_cache.get("texture"),
            matshaderball_icon_cache.get("width", 0),
            matshaderball_icon_cache.get("height", 0),
        )

    temp_material = None
    try:
        temp_material = bpy.data.materials.new(name=".bam_mm_matshaderball_icon")
        temp_material.preview_ensure()
        preview = getattr(temp_material, "preview", None)
        if preview is None:
            return None, 0, 0

        image_size = getattr(preview, "image_size", (0, 0))
        width = int(image_size[0]) if image_size else 0
        height = int(image_size[1]) if image_size else 0
        pixels = getattr(preview, "image_pixels_float", None)

        if width <= 0 or height <= 0 or pixels is None or len(pixels) == 0:
            icon_size = getattr(preview, "icon_size", (0, 0))
            width = int(icon_size[0]) if icon_size else 0
            height = int(icon_size[1]) if icon_size else 0
            pixels = getattr(preview, "icon_pixels_float", None)

        if width <= 0 or height <= 0 or pixels is None or len(pixels) == 0:
            return None, 0, 0

        texture = build_runtime_texture_from_pixels(width, height, pixels)
        if texture is None:
            return None, 0, 0

        matshaderball_icon_cache = {
            "texture": texture,
            "width": width,
            "height": height,
        }
        return texture, width, height
    except Exception:
        return None, 0, 0
    finally:
        if temp_material is not None:
            try:
                bpy.data.materials.remove(temp_material)
            except Exception:
                pass


def get_overlay_preview_cache_key(material):
    return str(material.as_pointer())


def get_overlay_material_library_filepath(material, normalize=True):
    library = getattr(material, "library", None)
    filepath = getattr(library, "filepath", "") if library is not None else ""
    if not filepath:
        return ""

    try:
        filepath = bpy.path.abspath(filepath)
    except Exception:
        pass

    if normalize:
        return normalize_overlay_preview_worker_library_path(filepath)
    return str(filepath)


def get_overlay_preview_worker_request_id(material):
    material_name = getattr(material, "name", "")
    library_filepath = get_overlay_material_library_filepath(material)
    if library_filepath:
        return f"linked:{library_filepath}:{material_name}"
    return f"local:{material_name}"


def build_overlay_preview_worker_item(material, force=False):
    library_filepath = get_overlay_material_library_filepath(material, normalize=False)
    return {
        "request_id": get_overlay_preview_worker_request_id(material),
        "material_name": getattr(material, "name", ""),
        "material_name_full": getattr(material, "name_full", getattr(material, "name", "")),
        "library_filepath": library_filepath,
        "is_linked": bool(material.library),
        "force": bool(force),
    }


def find_overlay_preview_material_for_item(item):
    if item is None:
        return None

    material_name = item.get("material_name", "")
    library_filepath = item.get("library_filepath", "")
    if not material_name:
        return None

    if library_filepath:
        normalized_library_filepath = normalize_overlay_preview_worker_library_path(library_filepath)
        for material in bpy.data.materials:
            if material.name != material_name:
                continue
            if get_overlay_material_library_filepath(material) == normalized_library_filepath:
                return material
        return None

    return bpy.data.materials.get(material_name)


def normalize_overlay_preview_worker_library_path(filepath):
    if not filepath:
        return ""
    try:
        filepath = bpy.path.abspath(filepath)
    except Exception:
        pass
    try:
        return os.path.normcase(os.path.normpath(os.path.abspath(filepath)))
    except Exception:
        return str(filepath)


def get_overlay_preview_worker_script_path():
    return os.path.join(os.path.dirname(__file__), "BAM_MMOverlay_PreviewWorker_Subprocess.py")


def is_overlay_worker_material_pending(request_id):
    state = overlay_preview_worker_state
    return (
        request_id in state["queued"]
        or request_id in state["inflight"]
        or any(request_id == item.get("request_id") for item in state["pending_high"])
        or any(request_id == item.get("request_id") for item in state["pending_low"])
    )


def is_overlay_material_preview_loading(material):
    if material is None:
        return False

    if material_has_ready_render_preview(material) or is_overlay_preview_ready(material):
        return False

    return is_overlay_worker_material_pending(get_overlay_preview_worker_request_id(material))


def is_overlay_worker_terminal_state_current(state, request_id, material, completed=True):
    if material is None:
        return False

    key_name = "completed_material_keys" if completed else "failed_material_keys"
    material_keys = state.setdefault(key_name, {})
    return material_keys.get(request_id) == get_overlay_preview_cache_key(material)


def clear_overlay_worker_terminal_state(state, request_id):
    state["completed"].discard(request_id)
    state["failed"].discard(request_id)
    state.setdefault("completed_material_keys", {}).pop(request_id, None)
    state.setdefault("failed_material_keys", {}).pop(request_id, None)


def mark_overlay_worker_terminal_state(state, request_id, material, completed=True):
    material_key = get_overlay_preview_cache_key(material) if material is not None else ""
    if completed:
        state["completed"].add(request_id)
        state.setdefault("completed_material_keys", {})[request_id] = material_key
        state["failed"].discard(request_id)
        state.setdefault("failed_material_keys", {}).pop(request_id, None)
    else:
        state["failed"].add(request_id)
        state.setdefault("failed_material_keys", {})[request_id] = material_key
        state["completed"].discard(request_id)
        state.setdefault("completed_material_keys", {}).pop(request_id, None)


def force_overlay_preview_worker_queued_item(request_id, prioritize=False):
    state = overlay_preview_worker_state

    for queue_name in ("pending_high", "pending_low"):
        queue = state[queue_name]
        for worker_item in queue:
            if request_id != worker_item.get("request_id"):
                continue

            worker_item["force"] = True
            if prioritize and queue_name == "pending_low":
                try:
                    queue.remove(worker_item)
                    state["pending_high"].appendleft(worker_item)
                except ValueError:
                    pass
            return True

    return False


def ensure_deferred_overlay_material_preview_refresh_timer():
    global overlay_preview_deferred_refresh_timer_registered

    if overlay_preview_deferred_refresh_timer_registered:
        return

    overlay_preview_deferred_refresh_timer_registered = True
    try:
        bpy.app.timers.register(
            process_deferred_overlay_material_preview_refresh_queue,
            first_interval=OVERLAY_PREVIEW_DEFERRED_REFRESH_INTERVAL,
        )
    except Exception as exc:
        overlay_preview_deferred_refresh_timer_registered = False
        overlay_preview_debug_log(f"failed to register deferred refresh timer: {exc}")


def clear_deferred_overlay_material_preview_refresh_queue():
    global overlay_preview_deferred_refresh_timer_registered

    overlay_preview_deferred_refresh_queue.clear()
    try:
        if bpy.app.timers.is_registered(process_deferred_overlay_material_preview_refresh_queue):
            bpy.app.timers.unregister(process_deferred_overlay_material_preview_refresh_queue)
    except Exception:
        pass
    overlay_preview_deferred_refresh_timer_registered = False


def queue_deferred_overlay_material_preview_refresh(material, prioritize=True):
    if material is None:
        return False

    worker_item = build_overlay_preview_worker_item(material, force=True)
    request_id = worker_item.get("request_id", "")
    if not request_id:
        return False

    previous_item = overlay_preview_deferred_refresh_queue.get(request_id)
    worker_item["prioritize"] = bool(
        prioritize or (previous_item is not None and previous_item.get("prioritize"))
    )
    overlay_preview_deferred_refresh_queue[request_id] = worker_item
    ensure_deferred_overlay_material_preview_refresh_timer()
    overlay_preview_debug_log(
        f"deferred forced thumbnail refresh while AutoMat is busy: "
        f"name={worker_item['material_name_full']}"
    )
    return True


def process_deferred_overlay_material_preview_refresh_queue():
    global overlay_preview_deferred_refresh_timer_registered

    if not overlay_preview_deferred_refresh_queue:
        overlay_preview_deferred_refresh_timer_registered = False
        return None

    if is_bam_automat_runtime_busy():
        return OVERLAY_PREVIEW_DEFERRED_REFRESH_INTERVAL

    request_id, worker_item = next(iter(overlay_preview_deferred_refresh_queue.items()))
    overlay_preview_deferred_refresh_queue.pop(request_id, None)
    material = find_overlay_preview_material_for_item(worker_item)
    if material is not None:
        prioritize = bool(worker_item.get("prioritize", True))
        refresh_overlay_material_preview(material, prioritize=prioritize, allow_defer=False)
    else:
        overlay_preview_debug_log(
            f"dropped deferred thumbnail refresh for missing material: "
            f"name={worker_item.get('material_name_full', worker_item.get('material_name', ''))}"
        )

    if overlay_preview_deferred_refresh_queue:
        return OVERLAY_PREVIEW_DEFERRED_REFRESH_INTERVAL

    overlay_preview_deferred_refresh_timer_registered = False
    return None


def should_overlay_worker_refresh_ready_preview():
    return bool(overlay_preview_render_preferences_dirty)


def queue_overlay_worker_preview(material, prioritize=False, force=False):
    state = overlay_preview_worker_state
    if not is_overlay_preview_generation_active():
        return False
    if not state.get("enabled", True) or material is None:
        return False

    material_name = material.name
    if material_name == "Dots Stroke":
        return False
    if not force and material_has_ready_render_preview(material) and not should_overlay_worker_refresh_ready_preview():
        return False
    request_id = get_overlay_preview_worker_request_id(material)
    if force:
        clear_overlay_worker_terminal_state(state, request_id)
    elif request_id in state["completed"] or request_id in state["failed"]:
        if request_id in state["failed"] and is_overlay_worker_terminal_state_current(
            state,
            request_id,
            material,
            completed=False,
        ):
            return False
        clear_overlay_worker_terminal_state(state, request_id)

    if request_id in state["queued"]:
        if force and force_overlay_preview_worker_queued_item(request_id, prioritize=prioritize):
            ensure_overlay_preview_worker_timer()
            overlay_preview_debug_log(
                f"upgraded queued worker preview to force: name={getattr(material, 'name_full', material_name)}"
            )
            return True
        return False

    if request_id in state["inflight"]:
        return True

    worker_item = build_overlay_preview_worker_item(material, force=force)
    target_queue = state["pending_high"] if prioritize else state["pending_low"]
    target_queue.append(worker_item)
    state["queued"].add(request_id)
    ensure_overlay_preview_worker_timer()
    overlay_preview_debug_log(
        f"queued worker preview: name={worker_item['material_name_full']} "
        f"linked={worker_item['is_linked']} library={worker_item['library_filepath']} "
        f"force={worker_item['force']}"
    )
    return True


def refresh_overlay_material_preview(material, prioritize=True, allow_defer=True):
    if material is None:
        return False
    if not is_overlay_preview_generation_active():
        overlay_preview_debug_log(
            f"skip forced thumbnail refresh while MatDeck is hidden: "
            f"name={getattr(material, 'name_full', getattr(material, 'name', '<unknown>'))}"
        )
        return False

    if allow_defer and is_bam_automat_runtime_busy():
        return queue_deferred_overlay_material_preview_refresh(material, prioritize=prioritize)

    cache_key = get_overlay_preview_cache_key(material)
    request_id = get_overlay_preview_worker_request_id(material)
    state = overlay_preview_worker_state

    overlay_preview_cache.pop(cache_key, None)
    overlay_preview_generation_request_state.pop(cache_key, None)
    overlay_preview_first_seen_at[cache_key] = time.monotonic()
    clear_overlay_worker_terminal_state(state, request_id)

    queued = queue_overlay_worker_preview(material, prioritize=prioritize, force=True)
    queue_overlay_preview(material, prioritize=prioritize, ignore_ready=True)

    if material_browser_overlay.active:
        material_browser_overlay.tag_redraw()

    overlay_preview_debug_log(
        f"manual thumbnail refresh requested: {get_overlay_preview_debug_state(material)} "
        f"queued={queued or is_overlay_worker_material_pending(request_id)}"
    )
    return queued or is_overlay_worker_material_pending(request_id)


def ensure_overlay_material_preview(material, prioritize=True):
    if material is None:
        return False
    if not is_overlay_preview_generation_active():
        return False

    try:
        material.preview_ensure()
    except Exception:
        pass

    if material_has_ready_render_preview(material):
        return False

    request_id = get_overlay_preview_worker_request_id(material)
    queued = queue_overlay_worker_preview(material, prioritize=prioritize, force=False)
    preview_pending = queued or is_overlay_worker_material_pending(request_id)
    if preview_pending:
        redraw_material_manager_areas(bpy.context)
    return preview_pending


def refresh_overlay_all_material_previews(context=None, prioritize=True):
    materials = [
        material
        for material in bpy.data.materials
        if material is not None and material.name != "Dots Stroke"
    ]
    queued_count = 0

    for material in materials:
        if refresh_overlay_material_preview(material, prioritize=prioritize):
            queued_count += 1

    if material_browser_overlay.active:
        material_browser_overlay.tag_redraw()

    overlay_preview_debug_log(
        f"manual thumbnail refresh requested for all materials: "
        f"materials={len(materials)} queued={queued_count}"
    )
    return queued_count, len(materials)


def queue_overlay_worker_preview_batch(materials, prioritize=False):
    queued_any = False
    for material in materials:
        queued_any = queue_overlay_worker_preview(material, prioritize=prioritize) or queued_any
    return queued_any


def queue_overlay_background_worker_previews(context, visible_materials):
    visible_request_ids = {
        get_overlay_preview_worker_request_id(material)
        for material in visible_materials
        if material is not None
    }
    background_materials = [
        material
        for material in bpy.data.materials
        if (
            material is not None
            and get_overlay_preview_worker_request_id(material) not in visible_request_ids
            and material.name != "Dots Stroke"
        )
    ]
    return queue_overlay_worker_preview_batch(background_materials, prioritize=False)


def ensure_overlay_preview_worker_timer():
    state = overlay_preview_worker_state
    if state.get("timer_registered"):
        return

    try:
        bpy.app.timers.register(process_overlay_preview_worker, first_interval=OVERLAY_PREVIEW_WORKER_TIMER_INTERVAL)
        state["timer_registered"] = True
    except Exception as exc:
        state["enabled"] = False
        overlay_preview_debug_log(f"disabled worker timer after registration failure: {exc}")


def select_overlay_preview_worker_batch():
    state = overlay_preview_worker_state
    queue_name = "pending_high" if overlay_preview_worker_state["pending_high"] else "pending_low"
    queue = overlay_preview_worker_state["pending_high"] if queue_name == "pending_high" else overlay_preview_worker_state["pending_low"]
    limit = (
        OVERLAY_PREVIEW_WORKER_VISIBLE_BATCH_SIZE
        if queue_name == "pending_high"
        else OVERLAY_PREVIEW_WORKER_BACKGROUND_BATCH_SIZE
    )
    batch = []

    while queue and len(batch) < limit:
        worker_item = queue.popleft()
        request_id = worker_item.get("request_id", "")
        state["queued"].discard(request_id)
        material = find_overlay_preview_material_for_item(worker_item)
        force_preview = bool(worker_item.get("force"))
        if material is None or (not force_preview and material_has_ready_render_preview(material) and not should_overlay_worker_refresh_ready_preview()):
            continue
        request_id = get_overlay_preview_worker_request_id(material)
        if force_preview:
            clear_overlay_worker_terminal_state(state, request_id)
        elif request_id in state["completed"] or request_id in state["failed"]:
            if request_id in state["failed"] and is_overlay_worker_terminal_state_current(
                state,
                request_id,
                material,
                completed=False,
            ):
                continue
            clear_overlay_worker_terminal_state(state, request_id)
        state["inflight"].add(request_id)
        batch.append({
            "item": build_overlay_preview_worker_item(material, force=force_preview),
            "material": material,
        })

    return batch


def cleanup_overlay_preview_worker_temp_dir(temp_dir):
    if not temp_dir:
        return
    try:
        shutil.rmtree(temp_dir, ignore_errors=True)
    except Exception as exc:
        overlay_preview_debug_log(f"failed to clean worker temp dir '{temp_dir}': {exc}")


def terminate_overlay_preview_worker_process(process, timeout=2.0):
    if process is None:
        return

    try:
        if process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=timeout)
        except Exception:
            process.kill()
            try:
                process.wait(timeout=timeout)
            except Exception:
                pass
    except Exception:
        pass


def launch_overlay_preview_worker(batch):
    state = overlay_preview_worker_state
    if not batch:
        return False

    worker_items = [entry["item"] for entry in batch]
    request_ids = [item["request_id"] for item in worker_items]
    local_materials = [
        entry["material"]
        for entry in batch
        if not entry["item"].get("is_linked")
    ]
    temp_dir = tempfile.mkdtemp(prefix="bam_overlay_preview_")
    result_dir = os.path.join(temp_dir, "results")
    os.makedirs(result_dir, exist_ok=True)
    material_library_path = os.path.join(temp_dir, "materials.blend") if local_materials else ""
    request_path = os.path.join(temp_dir, "request.json")

    try:
        if local_materials:
            bpy.data.libraries.write(material_library_path, set(local_materials), path_remap='ABSOLUTE')
        override_displacement_scale = get_overlay_preview_displacement_scale_override()
        displacement_scale = get_overlay_preview_displacement_scale()
        request_payload = {
            "parent_pid": os.getpid(),
            "local_material_library": material_library_path,
            "items": worker_items,
            "result_dir": result_dir,
            "size": OVERLAY_PREVIEW_WORKER_SIZE,
            "enable_displacement": get_overlay_preview_displacement_enabled(),
            "override_displacement_scale": override_displacement_scale,
            "displacement_scale": displacement_scale,
        }
        with open(request_path, "w", encoding="utf-8") as request_file:
            json.dump(request_payload, request_file)

        command = [
            bpy.app.binary_path,
            "--background",
            "--factory-startup",
            "--python",
            get_overlay_preview_worker_script_path(),
            "--",
            request_path,
        ]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
    except Exception as exc:
        overlay_preview_debug_log(f"failed to launch preview worker: {exc}")
        for entry in batch:
            request_id = entry["item"].get("request_id", "")
            state["inflight"].discard(request_id)
            mark_overlay_worker_terminal_state(state, request_id, entry.get("material"), completed=False)
        state["failed_count"] += len(request_ids)
        cleanup_overlay_preview_worker_temp_dir(temp_dir)
        return False

    state["active_worker"] = {
        "process": process,
        "temp_dir": temp_dir,
        "result_dir": result_dir,
        "items": worker_items,
        "request_ids": request_ids,
        "imported_results": set(),
        "started_at": time.monotonic(),
    }
    linked_count = sum(1 for item in worker_items if item.get("is_linked"))
    overlay_preview_debug_log(
        f"started preview worker batch count={len(worker_items)} linked={linked_count} "
        f"displacement={get_overlay_preview_displacement_enabled()} "
        f"override_displacement_scale={override_displacement_scale} "
        f"displacement_scale={displacement_scale:.3f}"
    )
    return True


def apply_worker_preview_result(result_manifest, image_path=None, expected_size=None):
    if isinstance(result_manifest, dict):
        worker_item = result_manifest
        material_name = worker_item.get("material_name", "")
        image_path = image_path or worker_item.get("image_path", "")
        expected_size = expected_size or worker_item.get("size")
    else:
        material_name = result_manifest
        worker_item = {
            "material_name": material_name,
            "library_filepath": "",
        }

    material = find_overlay_preview_material_for_item(worker_item)
    if material is None or not image_path or not os.path.exists(image_path):
        return False

    image = None
    try:
        image = bpy.data.images.load(image_path)
        material.preview_ensure()
        preview = getattr(material, "preview", None)
        if preview is None:
            return False

        pixels = list(image.pixels)
        if not overlay_preview_has_visible_content(pixels):
            overlay_preview_debug_log(
                f"rejected empty worker preview: name={getattr(material, 'name_full', material_name)}"
            )
            return False

        preview.image_size = tuple(image.size)
        preview.image_pixels_float = pixels

        overlay_preview_cache.pop(get_overlay_preview_cache_key(material), None)
        build_overlay_preview_cache(material)
        redraw_material_manager_areas(bpy.context)
        overlay_preview_debug_log(
            f"imported worker preview: name={getattr(material, 'name_full', material_name)} "
            f"linked={bool(getattr(material, 'library', None))}"
        )
        return True
    except Exception as exc:
        overlay_preview_debug_log(f"failed to import worker preview for '{material_name}': {exc}")
        return False
    finally:
        if image is not None:
            try:
                bpy.data.images.remove(image)
            except Exception:
                pass


def mark_overlay_preview_worker_failed_fallback(material):
    if material is None:
        return False

    try:
        texture, width, height = get_overlay_placeholder_texture(use_backdrop=True)
    except Exception:
        texture, width, height = None, 0, 0

    if texture is None:
        return False

    overlay_preview_cache[get_overlay_preview_cache_key(material)] = {
        "texture": texture,
        "raw_texture": texture,
        "size": (width, height),
        "pixel_count": 0,
        "icon_id": 0,
        "uses_icon_fallback": False,
        "generated_fallback": False,
        "temporary_preview": False,
        "retry_after": 0.0,
        "source": "worker_failed",
    }
    return True


def count_overlay_preview_worker_unimported_results(worker):
    result_dir = worker.get("result_dir")
    imported_results = worker.setdefault("imported_results", set())
    if not result_dir or not os.path.isdir(result_dir):
        return 0

    return sum(
        1
        for file_name in os.listdir(result_dir)
        if file_name.endswith(".json") and file_name not in imported_results
    )


def import_overlay_preview_worker_results(worker, max_results=OVERLAY_PREVIEW_WORKER_IMPORTS_PER_TICK):
    state = overlay_preview_worker_state
    result_dir = worker.get("result_dir")
    imported_results = worker.setdefault("imported_results", set())
    imported_any = False
    processed_results = 0

    if not result_dir or not os.path.isdir(result_dir):
        return False

    for file_name in sorted(os.listdir(result_dir)):
        if not file_name.endswith(".json") or file_name in imported_results:
            continue
        if max_results is not None and processed_results >= max_results:
            break

        result_path = os.path.join(result_dir, file_name)
        try:
            with open(result_path, "r", encoding="utf-8") as result_file:
                result_manifest = json.load(result_file)
        except Exception:
            continue

        request_id = result_manifest.get("request_id", "")
        material_name = result_manifest.get("material_name", "")
        if not request_id:
            request_id = f"local:{material_name}"
        status = result_manifest.get("status", "")
        image_path = result_manifest.get("image_path", "")
        material = find_overlay_preview_material_for_item(result_manifest)
        success = status == "ok" and apply_worker_preview_result(
            result_manifest,
            image_path,
            result_manifest.get("size"),
        )

        imported_results.add(file_name)
        state["inflight"].discard(request_id)
        if success:
            mark_overlay_worker_terminal_state(state, request_id, material, completed=True)
            state["completed_count"] += 1
            imported_any = True
        else:
            mark_overlay_worker_terminal_state(state, request_id, material, completed=False)
            mark_overlay_preview_worker_failed_fallback(material)
            state["failed_count"] += 1
            overlay_preview_debug_log(
                f"worker result failed: request_id={request_id} "
                f"name={material_name} error={result_manifest.get('error', '')}"
            )
        processed_results += 1

    if imported_any:
        material_browser_overlay.tag_redraw()

    return imported_any


def finish_overlay_preview_worker(worker):
    state = overlay_preview_worker_state
    items_by_request_id = {
        item.get("request_id", ""): item
        for item in worker.get("items", ())
    }
    for request_id in worker.get("request_ids", ()):
        if request_id in state["inflight"]:
            state["inflight"].discard(request_id)
            material = find_overlay_preview_material_for_item(items_by_request_id.get(request_id, {}))
            mark_overlay_worker_terminal_state(state, request_id, material, completed=False)
            state["failed_count"] += 1

    cleanup_overlay_preview_worker_temp_dir(worker.get("temp_dir"))
    state["active_worker"] = None


def cancel_overlay_preview_worker(clear_pending=False):
    state = overlay_preview_worker_state
    worker = state.get("active_worker")
    if worker is not None:
        terminate_overlay_preview_worker_process(worker.get("process"))
        cleanup_overlay_preview_worker_temp_dir(worker.get("temp_dir"))
        state["active_worker"] = None

    if clear_pending:
        state["pending_high"].clear()
        state["pending_low"].clear()
        state["queued"].clear()
        state["inflight"].clear()
        state["completed"].clear()
        state["failed"].clear()
        state.setdefault("completed_material_keys", {}).clear()
        state.setdefault("failed_material_keys", {}).clear()
        state["completed_count"] = 0
        state["failed_count"] = 0
        clear_deferred_overlay_material_preview_refresh_queue()

    try:
        if state.get("timer_registered") and bpy.app.timers.is_registered(process_overlay_preview_worker):
            bpy.app.timers.unregister(process_overlay_preview_worker)
    except Exception:
        pass
    state["timer_registered"] = False


def process_overlay_preview_worker():
    state = overlay_preview_worker_state

    if is_bam_automat_runtime_busy():
        return OVERLAY_PREVIEW_WORKER_TIMER_INTERVAL

    worker = state.get("active_worker")
    if worker is not None:
        import_overlay_preview_worker_results(worker)
        process = worker.get("process")
        timed_out = (time.monotonic() - float(worker.get("started_at", 0.0))) > OVERLAY_PREVIEW_WORKER_TIMEOUT_SECONDS
        if process is not None and process.poll() is None and not timed_out:
            return OVERLAY_PREVIEW_WORKER_TIMER_INTERVAL

        if timed_out and process is not None:
            terminate_overlay_preview_worker_process(process)

        import_overlay_preview_worker_results(worker, max_results=None if timed_out else OVERLAY_PREVIEW_WORKER_IMPORTS_PER_TICK)
        if not timed_out and count_overlay_preview_worker_unimported_results(worker) > 0:
            return OVERLAY_PREVIEW_WORKER_TIMER_INTERVAL

        finish_overlay_preview_worker(worker)

    batch = select_overlay_preview_worker_batch()
    if batch:
        launch_overlay_preview_worker(batch)
        return OVERLAY_PREVIEW_WORKER_TIMER_INTERVAL

    state["timer_registered"] = False
    return None


def get_overlay_target_preview_size():
    try:
        return max(OVERLAY_PREVIEW_MIN_READY_SIZE, int(getattr(bpy.app, "render_preview_size", OVERLAY_PREVIEW_MIN_READY_SIZE)))
    except Exception:
        return OVERLAY_PREVIEW_MIN_READY_SIZE


def request_overlay_material_preview_generation(material):
    if material is None:
        return False

    cache_key = get_overlay_preview_cache_key(material)
    now = time.monotonic()
    signature = str(material.name_full)
    worker_request_id = get_overlay_preview_worker_request_id(material)

    if material_has_ready_render_preview(material):
        overlay_preview_generation_request_state[cache_key] = {
            "signature": signature,
            "retry_after": now + 60.0,
        }
        overlay_preview_debug_log(
            f"skip generation because render preview already exists: {get_overlay_preview_debug_state(material)}"
        )
        return False

    if overlay_preview_worker_state.get("enabled", True):
        worker_queued = queue_overlay_worker_preview(material, prioritize=True)
        worker_failed = worker_request_id in overlay_preview_worker_state.get("failed", set())
        if (
            worker_queued
            or is_overlay_worker_material_pending(worker_request_id)
            or (get_overlay_material_library_filepath(material) and worker_failed)
        ):
            overlay_preview_generation_request_state[cache_key] = {
                "signature": signature,
                "retry_after": now + OVERLAY_PREVIEW_GENERATION_INTERVAL,
            }
            overlay_preview_debug_log(
                f"deferred generation to preview worker: {get_overlay_preview_debug_state(material)}"
            )
            return False

    overlay_preview_generation_request_state[cache_key] = {
        "signature": signature,
        "retry_after": now + OVERLAY_PREVIEW_GENERATION_INTERVAL,
    }
    overlay_preview_debug_log(
        f"skip in-process preview generation: {get_overlay_preview_debug_state(material)}"
    )
    return False


def is_overlay_preview_ready(material):
    cache_entry = overlay_preview_cache.get(get_overlay_preview_cache_key(material))
    if cache_entry is None:
        return False

    texture = cache_entry.get("texture")
    if texture is None:
        return False

    if cache_entry.get("generated_fallback") or cache_entry.get("temporary_preview"):
        return False

    if cache_entry.get("uses_icon_fallback"):
        width, height = cache_entry.get("size", (0, 0))
        return min(width, height) >= OVERLAY_PREVIEW_MIN_READY_SIZE

    return True


def build_overlay_preview_cache(material):
    cache_key = get_overlay_preview_cache_key(material)
    material.preview_ensure()
    preview = getattr(material, "preview", None)
    if preview is None:
        return build_generated_material_preview_cache(material, cache_key)

    uses_icon_fallback = False
    image_size = getattr(preview, "image_size", (0, 0))
    width = int(image_size[0]) if image_size else 0
    height = int(image_size[1]) if image_size else 0
    pixels = getattr(preview, "image_pixels_float", None)

    if width <= 0 or height <= 0 or pixels is None or len(pixels) == 0:
        uses_icon_fallback = True
        icon_size = getattr(preview, "icon_size", (0, 0))
        width = int(icon_size[0]) if icon_size else 0
        height = int(icon_size[1]) if icon_size else 0
        pixels = getattr(preview, "icon_pixels_float", None)

    if width <= 0 or height <= 0 or pixels is None or len(pixels) == 0:
        return build_generated_material_preview_cache(
            material,
            cache_key,
            icon_id=getattr(preview, "icon_id", 0),
        )

    if not overlay_preview_has_visible_content(pixels):
        return build_generated_material_preview_cache(
            material,
            cache_key,
            icon_id=getattr(preview, "icon_id", 0),
        )

    if uses_icon_fallback and min(width, height) < OVERLAY_PREVIEW_MIN_READY_SIZE:
        return build_generated_material_preview_cache(
            material,
            cache_key,
            icon_id=getattr(preview, "icon_id", 0),
        )

    cache_entry = overlay_preview_cache.get(cache_key)
    pixel_count = len(pixels)
    is_temporary_preview = not is_overlay_worker_sized_preview(width, height)
    if uses_icon_fallback:
        is_temporary_preview = True

    needs_refresh = (
        cache_entry is None
        or cache_entry.get("texture") is None
        or cache_entry.get("generated_fallback")
        or cache_entry.get("temporary_preview") != is_temporary_preview
        or cache_entry.get("uses_icon_fallback") != uses_icon_fallback
        or cache_entry.get("size") != (width, height)
        or cache_entry.get("pixel_count") != pixel_count
        or cache_entry.get("icon_id") != getattr(preview, "icon_id", 0)
    )

    if needs_refresh:
        try:
            raw_texture = build_runtime_texture_from_pixels(
                width,
                height,
                sanitize_overlay_icon_pixels(pixels),
            )
            texture = build_runtime_texture_from_pixels(
                width,
                height,
                build_overlay_preview_pixels(pixels),
            )
        except Exception:
            return False

        if texture is None:
            return False

        overlay_preview_cache[cache_key] = {
            "texture": texture,
            "raw_texture": raw_texture,
            "size": (width, height),
            "pixel_count": pixel_count,
            "icon_id": getattr(preview, "icon_id", 0),
            "uses_icon_fallback": uses_icon_fallback,
            "generated_fallback": False,
            "temporary_preview": is_temporary_preview,
            "retry_after": 0.0,
            "source": "blender_preview",
        }
        overlay_preview_debug_log(
            f"accepted large preview: {get_overlay_preview_debug_state(material)} "
            f"temporary={is_temporary_preview} icon_fallback={uses_icon_fallback}"
        )

    return True


def get_overlay_preview_texture(material):
    cache_entry = overlay_preview_cache.get(get_overlay_preview_cache_key(material))
    if cache_entry is None:
        return None, 0, 0

    width, height = cache_entry.get("size", (0, 0))
    texture = cache_entry.get("texture")
    if texture is None:
        return None, width, height

    return texture, width, height


def get_overlay_drag_preview_texture(material):
    cache_entry = overlay_preview_cache.get(get_overlay_preview_cache_key(material))
    if cache_entry is None:
        return None, 0, 0

    width, height = cache_entry.get("size", (0, 0))
    texture = cache_entry.get("raw_texture")
    if texture is None:
        return None, width, height

    return texture, width, height


def get_overlay_placeholder_texture(use_backdrop=True):
    backdrop_color = get_overlay_theme_color("bammm_theme_preview_backdrop") if use_backdrop else None
    return get_overlay_png_icon_texture(
        "BAM_placeholder",
        backdrop_color=backdrop_color,
    )


def overlay_preview_requires_retry(material):
    cache_entry = overlay_preview_cache.get(get_overlay_preview_cache_key(material))
    if cache_entry is None or cache_entry.get("texture") is None:
        return True, 0.0

    if cache_entry.get("generated_fallback"):
        return True, 0.0

    if cache_entry.get("temporary_preview"):
        return True, 0.0

    if cache_entry.get("uses_icon_fallback"):
        width, height = cache_entry.get("size", (0, 0))
        if min(width, height) < OVERLAY_PREVIEW_MIN_READY_SIZE:
            return True, 0.0

    return False, 0.0


def clear_overlay_preview_jobs(cancel_worker=False):
    global overlay_preview_loader_registered

    overlay_preview_load_queue.clear()
    overlay_preview_load_pending.clear()
    if cancel_worker:
        cancel_overlay_preview_worker(clear_pending=True)

    if overlay_preview_loader_registered:
        try:
            bpy.app.timers.unregister(process_overlay_preview_queue)
        except Exception:
            pass
        overlay_preview_loader_registered = False


def queue_overlay_preview(material, prioritize=False, retry_count=0, due_at=0.0, ignore_ready=False):
    global overlay_preview_loader_registered

    if material is None:
        return False
    if not is_overlay_preview_generation_active():
        return False

    remember_overlay_preview_material(material)

    if not ignore_ready and is_overlay_preview_ready(material):
        return False

    cache_key = get_overlay_preview_cache_key(material)
    if cache_key in overlay_preview_load_pending:
        return False

    task = {
        "material_name": material.name,
        "cache_key": cache_key,
        "worker_item": build_overlay_preview_worker_item(material),
        "retry_count": retry_count,
        "due_at": float(due_at or 0.0),
    }
    if prioritize:
        overlay_preview_load_queue.appendleft(task)
    else:
        overlay_preview_load_queue.append(task)
    overlay_preview_load_pending.add(cache_key)

    if not overlay_preview_loader_registered:
        bpy.app.timers.register(process_overlay_preview_queue, first_interval=OVERLAY_PREVIEW_TIMER_INTERVAL)
        overlay_preview_loader_registered = True

    if retry_count == 0:
        overlay_preview_debug_log(
            f"queued visible preview request: {get_overlay_preview_debug_state(material)} "
            f"prioritize={prioritize}"
        )

    return True


def queue_overlay_preview_batch(materials, prioritize=False):
    ordered_materials = list(materials)
    if prioritize:
        ordered_materials.reverse()

    for material in ordered_materials:
        queue_overlay_preview(material, prioritize=prioritize)


def process_overlay_preview_queue():
    global overlay_preview_loader_registered

    if not is_overlay_preview_generation_active():
        overlay_preview_load_queue.clear()
        overlay_preview_load_pending.clear()
        overlay_preview_loader_registered = False
        return None

    if is_bam_automat_runtime_busy():
        return OVERLAY_PREVIEW_TIMER_INTERVAL

    processed_any = False
    steps = 0
    deferred_interval = None
    now = time.monotonic()

    while overlay_preview_load_queue and steps < OVERLAY_PREVIEW_BATCH_SIZE:
        task = overlay_preview_load_queue.popleft()
        task_due_at = float(task.get("due_at", 0.0) or 0.0)
        if task_due_at > now:
            overlay_preview_load_queue.append(task)
            delay = max(OVERLAY_PREVIEW_TIMER_INTERVAL, task_due_at - now)
            deferred_interval = delay if deferred_interval is None else min(deferred_interval, delay)
            steps += 1
            continue

        overlay_preview_load_pending.discard(task["cache_key"])
        material = find_overlay_preview_material_for_item(
            task.get("worker_item", {"material_name": task["material_name"], "library_filepath": ""})
        )

        if material is not None:
            previous_entry = overlay_preview_cache.get(task["cache_key"])
            previous_signature = None if previous_entry is None else (
                previous_entry.get("texture"),
                previous_entry.get("size"),
                previous_entry.get("pixel_count"),
                previous_entry.get("icon_id"),
                previous_entry.get("generated_fallback"),
                previous_entry.get("uses_icon_fallback"),
            )
            try:
                is_ready = build_overlay_preview_cache(material)
            except Exception:
                is_ready = False

            current_entry = overlay_preview_cache.get(task["cache_key"])
            current_signature = None if current_entry is None else (
                current_entry.get("texture"),
                current_entry.get("size"),
                current_entry.get("pixel_count"),
                current_entry.get("icon_id"),
                current_entry.get("generated_fallback"),
                current_entry.get("uses_icon_fallback"),
            )
            needs_retry, retry_after = overlay_preview_requires_retry(material)

            if needs_retry and task["retry_count"] < OVERLAY_PREVIEW_RETRY_LIMIT:
                if task["retry_count"] in {0, 1, 2, 5, 10, 20, 40}:
                    overlay_preview_debug_log(
                        f"retry preview load #{task['retry_count'] + 1}: "
                        f"{get_overlay_preview_debug_state(material)} "
                        f"retry_after={max(0.0, retry_after - time.monotonic()):.2f}s"
                    )
                request_overlay_material_preview_generation(material)
                request_state = overlay_preview_generation_request_state.get(task["cache_key"]) or {}
                request_retry_after = float(request_state.get("retry_after", 0.0) or 0.0)
                queue_overlay_preview(
                    material,
                    prioritize=False,
                    retry_count=task["retry_count"] + 1,
                    due_at=max(time.monotonic() + OVERLAY_PREVIEW_TIMER_INTERVAL, retry_after, request_retry_after),
                    ignore_ready=True,
                )

            if current_signature != previous_signature or (is_ready and not needs_retry):
                processed_any = True

        steps += 1

    if processed_any:
        material_browser_overlay.tag_redraw()

    if overlay_preview_load_queue:
        if deferred_interval is not None:
            return deferred_interval
        return OVERLAY_PREVIEW_TIMER_INTERVAL

    overlay_preview_loader_registered = False
    return None


def point_in_rect(x, y, rect):
    if rect is None:
        return False
    try:
        if len(rect) < 4:
            return False
    except Exception:
        return False
    rx, ry, rw, rh = rect
    return rx <= x <= (rx + rw) and ry <= y <= (ry + rh)


def draw_rect(shader, rect, color):
    return ui_draw_rect(shader, rect, color)


def draw_rect_outline(shader, rect, color, line_width=1.0):
    return ui_draw_rect_outline(shader, rect, color, line_width=line_width)


def get_rounded_rect_vertices(rect, radius=8.0, segments=6, closed=False):
    return ui_get_rounded_rect_vertices(rect, radius=radius, segments=segments, closed=closed)


def get_partial_rounded_rect_vertices(
    rect,
    radius=8.0,
    segments=6,
    round_top_left=True,
    round_top_right=True,
    round_bottom_right=True,
    round_bottom_left=True,
    closed=False,
):
    return ui_get_partial_rounded_rect_vertices(
        rect,
        radius=radius,
        segments=segments,
        round_top_left=round_top_left,
        round_top_right=round_top_right,
        round_bottom_right=round_bottom_right,
        round_bottom_left=round_bottom_left,
        closed=closed,
    )


def draw_round_rect(shader, rect, color, radius=8.0, segments=6):
    return ui_draw_round_rect(shader, rect, color, radius=radius, segments=segments)


def draw_round_rect_outline(shader, rect, color, radius=8.0, line_width=1.0, segments=6):
    return ui_draw_round_rect_outline(shader, rect, color, radius=radius, line_width=line_width, segments=segments)


def draw_partial_round_rect(shader, rect, color, radius=8.0, segments=6, **corner_kwargs):
    return ui_draw_partial_round_rect(shader, rect, color, radius=radius, segments=segments, **corner_kwargs)


def draw_partial_round_rect_outline(shader, rect, color, radius=8.0, line_width=1.0, segments=6, **corner_kwargs):
    return ui_draw_partial_round_rect_outline(shader, rect, color, radius=radius, line_width=line_width, segments=segments, **corner_kwargs)


def draw_line_segments(shader, vertices, color, line_width=1.0):
    return ui_draw_line_segments(shader, vertices, color, line_width=line_width)


def draw_polyline(shader, vertices, color, line_width=1.0):
    return ui_draw_polyline(shader, vertices, color, line_width=line_width)


def draw_disc(shader, center, radius, color, segments=18):
    return ui_draw_disc(shader, center, radius, color, segments=segments)


def draw_text(font_id, x, y, text, size, color):
    blf.size(font_id, size)
    blf.position(font_id, x, y, 0)
    blf.color(font_id, *color)
    blf.draw(font_id, text)


def get_text_size(font_id, text, size):
    blf.size(font_id, size)
    return blf.dimensions(font_id, text)


def draw_overlay_tooltip(
    shader,
    font_id,
    mouse_x,
    mouse_y,
    text,
    color_fn,
    bg_color=None,
    border_color=None,
    text_color=None,
    secondary_text_color=None,
    text_size=OVERLAY_TOOLTIP_TEXT_SIZE,
):
    if not text:
        return

    bg_color = bg_color or (0.05, 0.05, 0.05, 0.95)
    border_color = border_color or (0.24, 0.24, 0.24, 1.0)
    text_color = text_color or (0.95, 0.95, 0.95, 1.0)
    secondary_text_color = secondary_text_color or text_color

    lines = str(text).splitlines() or [str(text)]
    text_size = max(1, int(text_size))
    line_height = float(text_size) + 3.0
    section_gap = line_height * 0.55
    baseline_top_offset = float(text_size) + 5.0
    content_height = 0.0
    for line_text in lines:
        if not line_text.strip():
            content_height += section_gap
        else:
            content_height += line_height
    tooltip_w = max(
        160.0,
        max(
            (get_text_size(font_id, line_text, text_size)[0] for line_text in lines if line_text.strip()),
            default=0.0,
        ) + 20.0,
    )
    tooltip_h = 16.0 + content_height
    tooltip_rect = (mouse_x + 16.0, mouse_y + 16.0, tooltip_w, tooltip_h)
    draw_sdf_round_rect(
        tooltip_rect,
        color_fn(bg_color),
        border_color=color_fn(border_color),
        border_width=1.0,
        radius=7.0,
    )
    section_headers = {"Drag & Drop", "Context Menu"}
    line_y = tooltip_rect[1] + tooltip_rect[3] - baseline_top_offset
    for line_index, line_text in enumerate(lines):
        if not line_text.strip():
            line_y -= section_gap
            continue

        line_color = text_color if line_index == 0 or line_text in section_headers else secondary_text_color
        draw_text(font_id, tooltip_rect[0] + 8.0, line_y, line_text, text_size, color_fn(line_color))
        line_y -= line_height


def get_centered_text_y(font_id, rect, text, size, offset=-1.0):
    _, text_h = get_text_size(font_id, text, size)
    return rect[1] + ((rect[3] - text_h) * 0.5) + offset


def get_icon_box(rect, max_size=20.0):
    icon_size = max(10.0, min(rect[3] - 8.0, max_size))
    if rect[2] <= rect[3] * 1.4:
        icon_x = rect[0] + ((rect[2] - icon_size) * 0.5)
    else:
        icon_x = rect[0] + 8.0
    icon_y = rect[1] + ((rect[3] - icon_size) * 0.5)
    return icon_x, icon_y, icon_size


def get_icon_plate_rect(rect, inset=4.0):
    return (
        rect[0] + inset,
        rect[1] + inset,
        max(8.0, rect[2] - (inset * 2.0)),
        max(8.0, rect[3] - (inset * 2.0)),
    )


def get_overlay_button_icon_rect(rect, max_size=24.0, inset=2.0):
    icon_size = max(8.0, min(max_size, rect[2] - (inset * 2.0), rect[3] - (inset * 2.0)))
    return (
        rect[0] + ((rect[2] - icon_size) * 0.5),
        rect[1] + ((rect[3] - icon_size) * 0.5),
        icon_size,
        icon_size,
    )


def draw_tinted_texture(shader, texture, rect, color):
    if texture is None:
        return

    vertices = (
        (rect[0], rect[1]),
        (rect[0] + rect[2], rect[1]),
        (rect[0] + rect[2], rect[1] + rect[3]),
        (rect[0], rect[1] + rect[3]),
    )
    tex_coords = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
    batch = batch_for_shader(shader, 'TRI_FAN', {"pos": vertices, "texCoord": tex_coords})
    shader.bind()
    shader.uniform_sampler("image", texture)
    shader.uniform_float("color", color)
    batch.draw(shader)


def draw_overlay_texture_2d(texture, position, width, height):
    begin_overlay_2d_gpu_state('ALPHA')
    try:
        draw_texture_2d(texture, position, width, height)
    finally:
        begin_overlay_2d_gpu_state('ALPHA')


def draw_svg_icon(shader, icon_name, rect, color):
    icon_data = get_overlay_svg_icon_data(icon_name)
    if icon_data is None:
        return False

    view_x, view_y, view_w, view_h = icon_data["view_box"]
    scale = min(rect[2] / max(1.0, view_w), rect[3] / max(1.0, view_h))
    fit_w = view_w * scale
    fit_h = view_h * scale
    fit_x = rect[0] + (rect[2] - fit_w) * 0.5
    fit_y = rect[1] + (rect[3] - fit_h) * 0.5

    def transform(point):
        return (
            fit_x + (point[0] - view_x) * scale,
            fit_y + fit_h - (point[1] - view_y) * scale,
        )

    line_width = max(1.2, min(3.0, icon_data["stroke_width"] * scale))
    dot_radius = max(1.15, line_width * 0.62)

    for polyline in icon_data["polylines"]:
        draw_polyline(shader, [transform(point) for point in polyline], color, line_width)

    for dot in icon_data["dots"]:
        draw_disc(shader, transform(dot), dot_radius, color)

    return True


def draw_overlay_icon(shader, icon_name, rect, color, backdrop_color=None):
    texture, _width, _height = get_overlay_png_icon_texture(icon_name, backdrop_color=backdrop_color)
    if texture is not None:
        draw_tinted_texture(gpu.shader.from_builtin('IMAGE_COLOR'), texture, rect, color)
        return True

    return draw_svg_icon(shader, icon_name, rect, color)


def draw_overlay_loading_spinner(shader, rect, color, now=None):
    now = time.monotonic() if now is None else float(now)
    cx = rect[0] + (rect[2] * 0.5)
    cy = rect[1] + (rect[3] * 0.5)
    radius = max(5.0, min(rect[2], rect[3]) * 0.18)
    inner_radius = radius * 0.58
    segment_count = 12
    active_index = int(now * 14.0) % segment_count

    base_r, base_g, base_b = color[:3]
    base_a = color[3] if len(color) > 3 else 1.0
    for index in range(segment_count):
        age = (index - active_index) % segment_count
        alpha = base_a * max(0.18, 1.0 - (age / float(segment_count)))
        angle = (math.tau * index / float(segment_count)) - (math.pi * 0.5)
        start = (
            cx + math.cos(angle) * inner_radius,
            cy + math.sin(angle) * inner_radius,
        )
        end = (
            cx + math.cos(angle) * radius,
            cy + math.sin(angle) * radius,
        )
        draw_line_segments(shader, (start, end), (base_r, base_g, base_b, alpha), line_width=2.2)


def draw_filter_icon(shader, rect, color):
    x, y, icon_size = get_icon_box(rect)
    scale = icon_size / 12.0
    draw_line_segments(
        shader,
        (
            (x, y + (10.0 * scale)), (x + (10.0 * scale), y + (10.0 * scale)),
            (x, y + (10.0 * scale)), (x + (4.5 * scale), y + (5.0 * scale)),
            (x + (10.0 * scale), y + (10.0 * scale)), (x + (5.5 * scale), y + (5.0 * scale)),
            (x + (5.0 * scale), y + (5.0 * scale)), (x + (5.0 * scale), y + (1.0 * scale)),
        ),
        color,
        max(1.4, scale * 1.4),
    )


def draw_check_icon(shader, rect, color):
    x, y, icon_size = get_icon_box(rect)
    scale = icon_size / 12.0
    draw_line_segments(
        shader,
        (
            (x, y + (4.0 * scale)), (x + (3.0 * scale), y + (1.0 * scale)),
            (x + (3.0 * scale), y + (1.0 * scale)), (x + (9.0 * scale), y + (9.0 * scale)),
        ),
        color,
        max(1.6, scale * 1.6),
    )


def draw_sort_icon(shader, rect, color):
    x, y, icon_size = get_icon_box(rect)
    scale = icon_size / 12.0
    draw_line_segments(
        shader,
        (
            (x, y + (8.0 * scale)), (x + (7.0 * scale), y + (8.0 * scale)),
            (x, y + (5.0 * scale)), (x + (5.0 * scale), y + (5.0 * scale)),
            (x, y + (2.0 * scale)), (x + (3.0 * scale), y + (2.0 * scale)),
            (x + (9.0 * scale), y + (1.0 * scale)), (x + (9.0 * scale), y + (9.0 * scale)),
            (x + (7.0 * scale), y + (7.0 * scale)), (x + (9.0 * scale), y + (9.0 * scale)),
            (x + (11.0 * scale), y + (7.0 * scale)), (x + (9.0 * scale), y + (9.0 * scale)),
        ),
        color,
        max(1.3, scale * 1.3),
    )


def draw_reverse_icon(shader, rect, color):
    x, y, icon_size = get_icon_box(rect)
    scale = icon_size / 12.0
    draw_line_segments(
        shader,
        (
            (x, y + (8.0 * scale)), (x + (10.0 * scale), y + (8.0 * scale)),
            (x + (8.0 * scale), y + (10.0 * scale)), (x + (10.0 * scale), y + (8.0 * scale)),
            (x + (8.0 * scale), y + (6.0 * scale)), (x + (10.0 * scale), y + (8.0 * scale)),
            (x + (10.0 * scale), y + (2.0 * scale)), (x, y + (2.0 * scale)),
            (x + (2.0 * scale), y + (4.0 * scale)), (x, y + (2.0 * scale)),
            (x + (2.0 * scale), y + (0.0 * scale)), (x, y + (2.0 * scale)),
        ),
        color,
        max(1.3, scale * 1.3),
    )


def draw_list_icon(shader, rect, color):
    x, y, icon_size = get_icon_box(rect)
    scale = icon_size / 12.0
    line_w = max(1.2, scale * 1.2)
    draw_line_segments(
        shader,
        (
            (x + (1.0 * scale), y + (9.0 * scale)), (x + (3.0 * scale), y + (9.0 * scale)),
            (x + (1.0 * scale), y + (6.0 * scale)), (x + (3.0 * scale), y + (6.0 * scale)),
            (x + (1.0 * scale), y + (3.0 * scale)), (x + (3.0 * scale), y + (3.0 * scale)),
            (x + (4.5 * scale), y + (9.0 * scale)), (x + (11.0 * scale), y + (9.0 * scale)),
            (x + (4.5 * scale), y + (6.0 * scale)), (x + (11.0 * scale), y + (6.0 * scale)),
            (x + (4.5 * scale), y + (3.0 * scale)), (x + (11.0 * scale), y + (3.0 * scale)),
        ),
        color,
        line_w,
    )


def draw_plus_icon(shader, rect, color):
    x, y, icon_size = get_icon_box(rect)
    scale = icon_size / 12.0
    center_x = x + (6.0 * scale)
    center_y = y + (6.0 * scale)
    arm = 4.0 * scale
    draw_line_segments(
        shader,
        (
            (center_x - arm, center_y), (center_x + arm, center_y),
            (center_x, center_y - arm), (center_x, center_y + arm),
        ),
        color,
        max(1.5, scale * 1.5),
    )


def draw_ghost_icon(shader, rect, color, enabled=True):
    x, y, icon_size = get_icon_box(rect, max_size=22.0)
    scale = icon_size / 12.0
    ghost_lines = (
        (x + (2.0 * scale), y + (9.0 * scale)), (x + (2.0 * scale), y + (4.0 * scale)),
        (x + (2.0 * scale), y + (9.0 * scale)), (x + (4.0 * scale), y + (11.0 * scale)),
        (x + (4.0 * scale), y + (11.0 * scale)), (x + (8.0 * scale), y + (11.0 * scale)),
        (x + (8.0 * scale), y + (11.0 * scale)), (x + (10.0 * scale), y + (9.0 * scale)),
        (x + (10.0 * scale), y + (9.0 * scale)), (x + (10.0 * scale), y + (4.0 * scale)),
        (x + (2.0 * scale), y + (4.0 * scale)), (x + (4.0 * scale), y + (2.0 * scale)),
        (x + (4.0 * scale), y + (2.0 * scale)), (x + (6.0 * scale), y + (4.0 * scale)),
        (x + (6.0 * scale), y + (4.0 * scale)), (x + (8.0 * scale), y + (2.0 * scale)),
        (x + (8.0 * scale), y + (2.0 * scale)), (x + (10.0 * scale), y + (4.0 * scale)),
        (x + (4.0 * scale), y + (8.0 * scale)), (x + (4.5 * scale), y + (8.0 * scale)),
        (x + (7.5 * scale), y + (8.0 * scale)), (x + (8.0 * scale), y + (8.0 * scale)),
    )
    draw_line_segments(shader, ghost_lines, color, max(1.25, scale * 1.25))

    if not enabled:
        draw_line_segments(
            shader,
            (
                (rect[0] + 2.5, rect[1] + 2.5), (rect[0] + rect[2] - 2.5, rect[1] + rect[3] - 2.5),
            ),
            color,
            max(1.4, scale * 1.2),
        )


def draw_pin_icon(shader, x, y, color):
    draw_line_segments(
        shader,
        (
            (x + 4.0, y + 10.0), (x + 8.0, y + 10.0),
            (x + 3.0, y + 8.0), (x + 9.0, y + 8.0),
            (x + 6.0, y + 8.0), (x + 6.0, y + 3.0),
            (x + 4.0, y + 1.0), (x + 6.0, y + 3.0),
            (x + 8.0, y + 1.0), (x + 6.0, y + 3.0),
        ),
        color,
        1.2,
    )


def draw_search_icon(shader, rect, color):
    icon_size = max(8.0, min(rect[2], rect[3]))
    radius = icon_size * 0.27
    center_x = rect[0] + (rect[2] * 0.46)
    center_y = rect[1] + (rect[3] * 0.56)
    circle_points = [
        (
            center_x + (math.cos(math.tau * index / 16.0) * radius),
            center_y + (math.sin(math.tau * index / 16.0) * radius),
        )
        for index in range(16)
    ]
    circle_points.append(circle_points[0])
    line_width = max(1.2, icon_size * 0.10)
    draw_polyline(shader, circle_points, color, line_width)
    handle_start = (center_x + (radius * 0.70), center_y - (radius * 0.70))
    handle_end = (
        handle_start[0] + (icon_size * 0.24),
        handle_start[1] - (icon_size * 0.24),
    )
    draw_line_segments(shader, (handle_start, handle_end), color, line_width)


def draw_cancel_icon(shader, rect, color):
    x, y, icon_size = get_icon_box(rect, max_size=22.0)
    scale = icon_size / 10.0
    draw_line_segments(
        shader,
        (
            (x, y), (x + (8.0 * scale), y + (8.0 * scale)),
            (x + (8.0 * scale), y), (x, y + (8.0 * scale)),
        ),
        color,
        max(1.5, scale * 1.5),
    )


def draw_node_material_icon(shader, x, y, color):
    draw_line_segments(
        shader,
        (
            (x + 2.0, y + 10.0), (x + 8.0, y + 10.0),
            (x + 2.0, y + 10.0), (x + 2.0, y + 4.0),
            (x + 8.0, y + 10.0), (x + 8.0, y + 4.0),
            (x + 2.0, y + 4.0), (x + 8.0, y + 4.0),
            (x + 8.0, y + 7.0), (x + 12.0, y + 7.0),
            (x + 12.0, y + 7.0), (x + 14.0, y + 9.0),
            (x + 12.0, y + 7.0), (x + 14.0, y + 5.0),
            (x + 5.0, y + 10.0), (x + 5.0, y + 13.0),
            (x + 3.0, y + 13.0), (x + 7.0, y + 13.0),
            (x + 5.0, y + 4.0), (x + 5.0, y + 1.0),
            (x + 3.0, y + 1.0), (x + 7.0, y + 1.0),
        ),
        color,
        1.3,
    )


def get_material_drop_target(context, mouse_coord):
    try:
        from ... import BAM_MaterialManager_M
        return BAM_MaterialManager_M.raycast_original_mesh_target(context, mouse_coord)
    except Exception:
        return None, -1


def apply_material_drop_to_target(context, material, mouse_coord, shift_pressed=False, ctrl_pressed=False, alt_pressed=False):
    obj, face_index = get_material_drop_target(context, mouse_coord)
    if obj is None or material is None:
        return False

    try:
        from ... import BAM_MaterialManager_M

        if obj.mode == 'EDIT':
            if context.edit_object != obj:
                return False

            if material.name not in obj.data.materials:
                obj.data.materials.append(material)

            slot_index = obj.data.materials.find(material.name)
            if slot_index < 0:
                return False

            bm = bmesh.from_edit_mesh(obj.data)
            bm.faces.ensure_lookup_table()
            if not (0 <= face_index < len(bm.faces)):
                return False

            bm.faces[face_index].material_index = slot_index
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
            redraw_material_manager_areas(context)
            return True

        success, _message = BAM_MaterialManager_M.apply_material_to_mesh_target(
            context,
            obj,
            face_index,
            material,
            shift_pressed=shift_pressed,
            ctrl_pressed=ctrl_pressed,
            alt_pressed=alt_pressed,
        )
        return success
    except Exception as exc:
        print(f"[BAM] Material drop failed: {exc}")
        return False


class BAMMaterialBrowserOverlay:
    def __init__(self):
        self.handler = None
        self.active = False
        self.window_pointer = ""
        self.area_pointer = ""
        self.region_pointer = ""
        self.rect = [80.0, 60.0, 760.0, 620.0]
        self.drag_mode = None
        self.drag_offset = (0.0, 0.0)
        self.drag_start_rect = None
        self.drag_start_mouse = (0.0, 0.0)
        self.drag_start_scroll = 0.0
        self.drag_start_thumb = 84
        self.drag_thumb_rect = (0.0, 0.0, 0.0, 0.0)
        self.drag_material = None
        self.drag_material_index = -1
        self.drag_material_label = ""
        self.drag_material_start_mouse = (0.0, 0.0)
        self.hover_material_name = ""
        self.hover_material_label = ""
        self.hover_ui_tooltip = ""
        self.hover_mouse = (0.0, 0.0)
        self.editing_search = False
        self.search_select_all = False
        self.collapsed = False
        self.header_hidden = False
        self.header_visibility_current = 1.0
        self.overlay_alpha_current = 1.0
        self.last_hover_time = time.monotonic()
        self.preview_signature = ()
        self.last_known_material_count = 0
        self.last_thumbnail_click_time = 0.0
        self.last_thumbnail_click_material_name = ""
        self.last_thumbnail_click_pos = (0.0, 0.0)
        self.last_seen_recent_material_key = ""
        self.shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        self.font_id = 0
        self.current_cursor = None

    def bind_target_region(self, window, area, region):
        if window is None or area is None or region is None:
            return False

        self.window_pointer = str(window.as_pointer())
        self.area_pointer = str(area.as_pointer())
        self.region_pointer = str(region.as_pointer())
        save_overlay_session_state(
            visible=self.active,
            window_pointer=self.window_pointer,
            area_pointer=self.area_pointer,
            region_pointer=self.region_pointer,
        )
        return True

    def get_target_window(self, window_manager=None):
        window_manager = window_manager or getattr(bpy.context, "window_manager", None)
        if window_manager is None:
            return None

        for window in window_manager.windows:
            if str(window.as_pointer()) == self.window_pointer:
                return window
        return None

    def set_overlay_cursor(self, context, cursor_name=None):
        if cursor_name == self.current_cursor:
            return

        if cursor_name:
            set_modal_cursor(context, cursor_name)
            self.current_cursor = cursor_name
        else:
            if self.current_cursor is not None:
                restore_modal_cursor(context)
            self.current_cursor = None

    def get_overlay_hover_cursor(self, layout, mouse_x, mouse_y):
        if layout is None:
            return None

        if (
            layout.get("slider_thumb_rect") is not None
            and point_in_rect(mouse_x, mouse_y, layout["slider_thumb_rect"])
        ):
            return OVERLAY_SLIDER_X_CURSOR

        if (
            layout.get("recent_thumb_rect") is not None
            and point_in_rect(mouse_x, mouse_y, layout["recent_thumb_rect"])
        ):
            return OVERLAY_SLIDER_Y_CURSOR

        if (
            layout.get("thumb_rect") is not None
            and point_in_rect(mouse_x, mouse_y, layout["thumb_rect"])
        ):
            if layout.get("scroll_axis") == 'horizontal':
                return OVERLAY_SLIDER_X_CURSOR
            return OVERLAY_SLIDER_Y_CURSOR

        button_rect_keys = (
            "header_hide_rect",
            "list_toggle_rect",
            "add_material_rect",
            "recent_toggle_rect",
        )
        if layout.get("header_controls_visible"):
            button_rect_keys = button_rect_keys + (
                "title_toggle_hit_rect",
                "fade_toggle_rect",
                "close_rect",
                "search_clear_rect",
                "selected_rect",
                "alpha_rect",
                "reverse_rect",
            )

        for rect_key in button_rect_keys:
            rect = layout.get(rect_key)
            if rect is not None and point_in_rect(mouse_x, mouse_y, rect):
                return OVERLAY_BUTTON_CURSOR

        return None

    def update_overlay_cursor(self, context, layout=None):
        desired_cursor = None

        if not self.active:
            self.set_overlay_cursor(context, None)
            return

        if self.drag_mode in {'material_drag_pending', 'material_drag'}:
            desired_cursor = OVERLAY_MATERIAL_DRAG_CURSOR
        elif self.drag_mode == 'resize':
            desired_cursor = OVERLAY_RESIZE_CURSOR
        elif self.drag_mode == 'collapsed_move':
            desired_cursor = OVERLAY_RESIZE_CURSOR
        elif self.drag_mode == 'slider':
            desired_cursor = OVERLAY_SLIDER_X_CURSOR
        elif self.drag_mode == 'scroll_x':
            desired_cursor = OVERLAY_SLIDER_X_CURSOR
        elif self.drag_mode in {'scroll', 'recent_scroll'}:
            desired_cursor = OVERLAY_SLIDER_Y_CURSOR
        elif self.collapsed:
            collapsed_grip_rect = self.get_collapsed_grip_rect()
            if point_in_rect(self.hover_mouse[0], self.hover_mouse[1], collapsed_grip_rect):
                desired_cursor = OVERLAY_RESIZE_CURSOR
        elif not self.collapsed:
            if layout is None:
                try:
                    layout = self.build_layout(context)
                except Exception:
                    layout = None

            if layout is not None:
                desired_cursor = self.get_overlay_hover_cursor(layout, self.hover_mouse[0], self.hover_mouse[1])
                if desired_cursor is None and point_in_rect(self.hover_mouse[0], self.hover_mouse[1], layout["resize_rect"]):
                    desired_cursor = OVERLAY_RESIZE_CURSOR

        self.set_overlay_cursor(context, desired_cursor)

    def find_fallback_view3d_region(self, context=None):
        window = None
        if context is not None:
            context_window = getattr(context, "window", None)
            context_area = getattr(context, "area", None)
            context_region = getattr(context, "region", None)
            if (
                context_window is not None
                and str(context_window.as_pointer()) == self.window_pointer
                and context_area is not None
                and getattr(context_area, "type", None) == 'VIEW_3D'
            ):
                if context_region is not None and getattr(context_region, "type", None) == 'WINDOW':
                    return context_window, context_area, context_region

                for area_region in context_area.regions:
                    if area_region.type == 'WINDOW':
                        return context_window, context_area, area_region

            window = context_window if context_window is not None and str(context_window.as_pointer()) == self.window_pointer else None

        if window is None:
            window = self.get_target_window()
        if window is None:
            return None, None, None

        screen = getattr(window, "screen", None)
        if screen is None:
            return None, None, None

        for area in screen.areas:
            if area.type != 'VIEW_3D':
                continue
            for region in area.regions:
                if region.type == 'WINDOW':
                    return window, area, region

        return None, None, None

    def is_context_match(self, context, allow_rebind=True):
        if not self.active:
            return False

        area = getattr(context, "area", None)
        region = getattr(context, "region", None)
        window = getattr(context, "window", None)
        if area is None or region is None or window is None:
            return False

        if (
            area.type == 'VIEW_3D'
            and region.type == 'WINDOW'
            and str(window.as_pointer()) == self.window_pointer
            and str(area.as_pointer()) == self.area_pointer
            and str(region.as_pointer()) == self.region_pointer
        ):
            return True

        if not allow_rebind or str(window.as_pointer()) != self.window_pointer:
            return False

        fallback_window, fallback_area, fallback_region = self.find_fallback_view3d_region(context)
        if fallback_window is None:
            return False

        self.bind_target_region(fallback_window, fallback_area, fallback_region)
        return (
            area.type == 'VIEW_3D'
            and region.type == 'WINDOW'
            and str(window.as_pointer()) == self.window_pointer
            and str(area.as_pointer()) == self.area_pointer
            and str(region.as_pointer()) == self.region_pointer
        )

    def start(self, context):
        target_region = getattr(context, "region", None)
        if target_region is None or target_region.type != 'WINDOW':
            target_region = None
            for region in context.area.regions:
                if region.type == 'WINDOW':
                    target_region = region
                    break

        if target_region is None:
            return

        self.bind_target_region(context.window, context.area, target_region)
        self.active = True
        self.drag_mode = None
        self.current_cursor = None
        self.editing_search = False
        self.search_select_all = False
        self.collapsed = is_overlay_session_collapsed(context)
        self.header_hidden = is_overlay_header_hidden(context)
        self.header_visibility_current = 0.0 if self.header_hidden else 1.0
        self.overlay_alpha_current = 1.0
        self.last_hover_time = time.monotonic()
        self.hover_material_name = ""
        self.hover_material_label = ""
        self.hover_ui_tooltip = ""
        self.hover_mouse = (0.0, 0.0)
        self.preview_signature = ()
        self.last_known_material_count = get_total_thumbnail_browser_material_count()
        self.last_thumbnail_click_time = 0.0
        self.last_thumbnail_click_material_name = ""
        self.last_thumbnail_click_pos = (0.0, 0.0)
        self.last_loading_spinner_redraw_at = 0.0
        self.last_seen_recent_material_key = ""
        context.scene.bammm_thumbnail_show_filters = False
        sync_thumbnail_size_from_preferences(context)
        self.drag_material = None
        self.drag_material_index = -1
        self.drag_material_label = ""
        save_overlay_session_state(
            context=context,
            visible=True,
            collapsed=self.collapsed,
            window_pointer=self.window_pointer,
            area_pointer=self.area_pointer,
            region_pointer=self.region_pointer,
        )

        self.rect = get_saved_overlay_rect(context)
        if not has_saved_overlay_rect(context):
            region = target_region
            self.rect = [
                max(24.0, (region.width - DEFAULT_OVERLAY_RECT[2]) * 0.5),
                max(24.0, (region.height - DEFAULT_OVERLAY_RECT[3]) * 0.5),
                float(DEFAULT_OVERLAY_RECT[2]),
                float(DEFAULT_OVERLAY_RECT[3]),
            ]

        if self.handler is None:
            self.handler = bpy.types.SpaceView3D.draw_handler_add(
                self.draw_callback, (), 'WINDOW', 'POST_PIXEL'
            )

        save_overlay_visible(True)
        request_overlay_previews_ensure()
        context.area.tag_redraw()

    def stop(self, context=None, preserve_session=False, preserve_visibility=False):
        effective_context = context or getattr(bpy, "context", None)
        if self.active:
            save_overlay_rect(self.rect, effective_context)
            if (
                effective_context is not None
                and getattr(effective_context, "scene", None) is not None
                and hasattr(effective_context.scene, "bammm_thumbnail_size")
            ):
                save_thumbnail_size(effective_context.scene.bammm_thumbnail_size, effective_context)
        if not preserve_visibility:
            save_overlay_visible(False)
        if not preserve_session:
            save_overlay_session_state(context=effective_context, visible=False, collapsed=False)
        self.set_overlay_cursor(effective_context, None)
        clear_overlay_preview_jobs(cancel_worker=True)

        if self.handler is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(self.handler, 'WINDOW')
            except Exception:
                pass
            self.handler = None

        self.active = False
        self.drag_mode = None
        self.editing_search = False
        self.search_select_all = False
        self.collapsed = False
        self.header_visibility_current = 0.0 if self.header_hidden else 1.0
        self.overlay_alpha_current = 1.0
        self.last_hover_time = time.monotonic()
        self.drag_material = None
        self.drag_material_index = -1
        self.drag_material_label = ""
        self.hover_material_name = ""
        self.hover_material_label = ""
        self.hover_ui_tooltip = ""
        self.preview_signature = ()
        self.last_thumbnail_click_time = 0.0
        self.last_thumbnail_click_material_name = ""
        self.last_thumbnail_click_pos = (0.0, 0.0)
        self.last_loading_spinner_redraw_at = 0.0
        self.last_seen_recent_material_key = ""
        self.current_cursor = None

        if context is not None and getattr(context, "area", None) is not None:
            context.area.tag_redraw()

    def tag_redraw(self):
        if not self.active:
            return

        _window, area, region = self.resolve_target_region(allow_rebind=True)
        if area is None:
            return

        area.tag_redraw()
        if region is not None:
            region.tag_redraw()

    def resolve_target_region(self, context=None, allow_rebind=False):
        target_window = self.get_target_window()
        if target_window is not None:
            screen = getattr(target_window, "screen", None)
            if screen is not None:
                for area in screen.areas:
                    if str(area.as_pointer()) != self.area_pointer:
                        continue

                    for region in area.regions:
                        if str(region.as_pointer()) == self.region_pointer:
                            return target_window, area, region

        if allow_rebind:
            fallback_window, fallback_area, fallback_region = self.find_fallback_view3d_region(context)
            if fallback_window is not None:
                self.bind_target_region(fallback_window, fallback_area, fallback_region)
                return fallback_window, fallback_area, fallback_region

        return None, None, None

    def sync_hover_from_event(self, event):
        mouse_x = getattr(event, "mouse_x", None)
        mouse_y = getattr(event, "mouse_y", None)
        if mouse_x is None or mouse_y is None:
            return False

        _window, _area, region = self.resolve_target_region(allow_rebind=True)
        if region is None:
            return False

        region_mouse_x = mouse_x - region.x
        region_mouse_y = mouse_y - region.y
        if 0 <= region_mouse_x < region.width and 0 <= region_mouse_y < region.height:
            self.hover_mouse = (region_mouse_x, region_mouse_y)
        else:
            self.hover_mouse = (-10000.0, -10000.0)

        return True

    def get_collapsed_rect(self):
        x, y, _width, height = self.rect
        try:
            md_text_w, _ = get_text_size(self.font_id, "MD", 14)
        except Exception:
            md_text_w = 18.0
        collapsed_w = max(68.0, 38.0 + md_text_w + 8.0)
        return (x + 10.0, y + height - 38.0, collapsed_w, 32.0)

    def get_collapsed_grip_rect(self, collapsed_rect=None):
        collapsed_rect = collapsed_rect or self.get_collapsed_rect()
        return (collapsed_rect[0] - 22.0, collapsed_rect[1], 18.0, collapsed_rect[3])

    def clamp_collapsed_position(self, region):
        if region is None:
            return

        collapsed_rect = self.get_collapsed_rect()
        collapsed_grip_rect = self.get_collapsed_grip_rect(collapsed_rect)
        visible_left = collapsed_grip_rect[0]
        visible_bottom = collapsed_rect[1]
        visible_width = (collapsed_rect[0] + collapsed_rect[2]) - visible_left
        visible_height = collapsed_rect[3]

        clamped_left = min(
            max(visible_left, 12.0),
            max(12.0, region.width - visible_width - 12.0),
        )
        clamped_bottom = min(
            max(visible_bottom, 12.0),
            max(12.0, region.height - visible_height - 12.0),
        )

        self.rect[0] += clamped_left - visible_left
        self.rect[1] += clamped_bottom - visible_bottom

    def get_header_target_visibility(self):
        return 0.0 if self.header_hidden else 1.0

    def update_header_animation(self):
        target_visibility = self.get_header_target_visibility()
        delta = target_visibility - self.header_visibility_current
        if abs(delta) < 0.01:
            self.header_visibility_current = target_visibility
            return False

        self.header_visibility_current += delta * 0.22
        if abs(target_visibility - self.header_visibility_current) < 0.01:
            self.header_visibility_current = target_visibility
        self.tag_redraw()
        return True

    def set_header_hidden(self, hidden):
        hidden = bool(hidden)
        if self.header_hidden == hidden:
            return

        self.header_hidden = hidden
        self.editing_search = False
        self.search_select_all = False
        self.hover_ui_tooltip = ""
        save_overlay_header_hidden(hidden)
        self.tag_redraw()

    def set_collapsed(self, collapsed):
        collapsed = bool(collapsed)
        if self.collapsed == collapsed:
            return

        self.collapsed = collapsed
        save_overlay_session_state(collapsed=collapsed)
        self.drag_mode = None
        self.editing_search = False
        self.search_select_all = False
        self.hover_material_name = ""
        self.hover_material_label = ""
        self.hover_ui_tooltip = ""

        if collapsed:
            clear_overlay_preview_jobs(cancel_worker=True)
            self.preview_signature = ()
            self.overlay_alpha_current = 1.0
            self.last_hover_time = time.monotonic()

    def sync_active_material_recent_history(self, context):
        scene = getattr(context, "scene", None) if context is not None else None
        if scene is None or not hasattr(scene, "materials_index"):
            return

        material_index = getattr(scene, "materials_index", -1)
        if not (0 <= material_index < len(bpy.data.materials)):
            return

        material = bpy.data.materials[material_index]
        material_key = get_overlay_material_recent_key(material)
        if material_key is None or material_key == self.last_seen_recent_material_key:
            return

        if remember_overlay_recent_material(context, material):
            self.last_seen_recent_material_key = material_key

    def sync_preview_requests(self, context, layout):
        scene = context.scene
        total_material_count = layout["total_material_count"]
        if total_material_count != self.last_known_material_count:
            if self.last_known_material_count >= 0 and total_material_count > self.last_known_material_count:
                globals()["overlay_preview_generation_pause_until"] = time.monotonic() + max(
                    1.5,
                    get_overlay_preview_generation_settle_seconds(context) * 5.0,
                )
            self.last_known_material_count = total_material_count

        visible_materials = [card["material"] for card in layout["cards"]]
        visible_signature = tuple(get_overlay_preview_cache_key(material) for material in visible_materials)
        preview_render_preferences_signature = get_overlay_preview_render_preferences_signature(context)
        background_preview_startup_paused = is_overlay_background_preview_startup_paused()
        request_signature = (
            total_material_count,
            preview_render_preferences_signature,
            scene.bammm_thumbnail_search,
            scene.bammm_thumbnail_selected_only,
            scene.bammm_thumbnail_sort_alpha,
            scene.bammm_thumbnail_sort_reverse,
            scene.bammm_thumbnail_size,
            layout["list_mode"],
            layout["scroll_axis"],
            layout["start_index"],
            layout["end_index"],
            visible_signature,
            background_preview_startup_paused,
        )

        if request_signature == self.preview_signature:
            return

        self.preview_signature = request_signature
        clear_overlay_preview_jobs()
        queue_overlay_preview_batch(visible_materials, prioritize=True)

    def clamp_rect(self, region, scene=None):
        thumbnail_size = getattr(scene, "bammm_thumbnail_size", get_saved_thumbnail_size())
        total_material_count = get_total_thumbnail_browser_material_count()
        min_width = get_overlay_min_width(
            thumbnail_size,
            list_mode=is_overlay_list_mode(),
            header_visibility=self.header_visibility_current,
            font_id=self.font_id,
            total_material_count=total_material_count,
        )
        min_height = get_overlay_min_height(
            thumbnail_size,
            list_mode=is_overlay_list_mode(),
            header_visibility=self.header_visibility_current,
            overlay_width=self.rect[2],
            font_id=self.font_id,
            total_material_count=total_material_count,
        )
        self.rect[2] = min(max(self.rect[2], min_width), max(min_width, region.width - 24.0))
        self.rect[3] = min(max(self.rect[3], min_height), max(min_height, region.height - 24.0))
        self.rect[0] = min(max(self.rect[0], 12.0), max(12.0, region.width - self.rect[2] - 12.0))
        self.rect[1] = min(max(self.rect[1], 12.0), max(12.0, region.height - self.rect[3] - 12.0))

    def maybe_expand_overlay_for_selected_material_rows(
        self,
        region,
        scene,
        main_materials,
        recent_materials,
        recent_collapsed,
        content_w,
        cell_w,
        cell_h,
        base_content_h,
    ):
        if (
            region is None
            or scene is None
            or not scene.bammm_thumbnail_selected_only
            or not main_materials
            or content_w <= 0.0
            or cell_w <= 0.0
            or cell_h <= 0.0
        ):
            return False

        selected_columns = max(1, int(content_w // cell_w))
        selected_material_rows = max(1, math.ceil(len(main_materials) / selected_columns))
        required_content_h = selected_material_rows * cell_h

        if recent_materials:
            recent_header_h = 24.0
            recent_separator_top_gap = 12.0
            recent_separator_bottom_gap = 12.0
            recent_separator_line_h = 1.0
            recent_separator_total_h = recent_separator_top_gap + recent_separator_line_h + recent_separator_bottom_gap
            required_content_h += recent_header_h + recent_separator_total_h
            if not recent_collapsed:
                required_content_h += cell_h

        extra_h = required_content_h - base_content_h
        if extra_h <= 1.0:
            return False

        top_edge = self.rect[1] + self.rect[3]
        expanded_bottom = max(12.0, self.rect[1] - extra_h)
        if expanded_bottom >= self.rect[1] - 0.5:
            return False

        self.rect[1] = expanded_bottom
        self.rect[3] = top_edge - expanded_bottom
        return True

    def build_layout(self, context):
        region = context.region
        scene = context.scene
        self.clamp_rect(region, scene)

        x, y, width, height = self.rect
        padding = 14.0
        header_visibility = min(1.0, max(0.0, self.header_visibility_current))
        header_content_factor = max(0.0, min(1.0, (header_visibility - 0.40) / 0.60))
        header_controls_visible = header_content_factor > 0.01
        header_h = get_overlay_header_height(header_visibility)
        controls_h = 0.0
        footer_h = 0.0
        resize_h = 12.0
        scrollbar_w = 7.0
        hscroll_h = 8.0
        slider_h = 10.0
        label_h = 18.0
        list_mode = is_overlay_list_mode()

        filtered_materials = get_thumbnail_browser_materials(context)
        recent_materials = get_overlay_recent_materials(context, filtered_materials)
        recent_collapsed = bool(getattr(scene, "bammm_recent_materials_collapsed", False))
        main_materials = filtered_materials
        total_material_count = get_total_thumbnail_browser_material_count()
        count_text = f"[{total_material_count}]"
        header_metrics = get_overlay_header_layout_metrics(
            self.font_id,
            width,
            total_material_count,
            header_visibility=header_visibility,
        )
        toggle_h = header_metrics["toggle_h"]
        header_control_size = header_metrics["header_control_size"]
        button_gap = header_metrics["header_button_gap"]
        filter_button_w = header_metrics["filter_button_w"]
        min_search_w = header_metrics["min_search_w"]
        title_toggle_w = header_metrics["title_toggle_w"]
        title_show_text = header_metrics["title_show_text"]
        header_hide_button_size = header_metrics["header_hide_button_size"]
        header_wrap_controls = header_metrics["wrap_header_controls"]
        wrap_search_to_third_row = header_metrics["wrap_search_to_third_row"]
        header_h = get_overlay_header_height(header_visibility) + header_metrics["extra_height"]
        header_rect = (x, y + height - header_h, width, header_h)
        top_row_y = header_rect[1] + header_metrics["extra_height"] + max(0.0, (get_overlay_header_height(header_visibility) - toggle_h) * 0.5)
        header_hide_y = header_rect[1] + header_metrics["extra_height"] + max(0.0, (get_overlay_header_height(header_visibility) - header_hide_button_size) * 0.5)
        second_row_y = top_row_y
        third_row_y = top_row_y
        if header_wrap_controls and header_metrics["extra_height"] > 0.0:
            if wrap_search_to_third_row:
                second_row_y = header_rect[1] + 36.0 + max(4.0, (36.0 - toggle_h) * 0.5)
                third_row_y = header_rect[1] + max(4.0, (36.0 - toggle_h) * 0.5)
            else:
                second_row_y = header_rect[1] + max(4.0, (header_metrics["extra_height"] - toggle_h) * 0.5)

        title_toggle_rect = (x + 10.0, top_row_y, title_toggle_w, toggle_h)
        title_toggle_hit_rect = (
            title_toggle_rect[0],
            title_toggle_rect[1],
            min(title_toggle_rect[2], 32.0),
            title_toggle_rect[3],
        )
        close_rect = (x + width - 10.0 - header_control_size, top_row_y, header_control_size, header_control_size)
        fade_toggle_rect = (close_rect[0] - button_gap - header_control_size, top_row_y, header_control_size, header_control_size)
        header_hide_rect = (
            fade_toggle_rect[0] - button_gap - header_hide_button_size,
            header_hide_y,
            header_hide_button_size,
            header_hide_button_size,
        )
        if header_wrap_controls:
            reverse_rect = (x + width - 10.0 - header_control_size, second_row_y, header_control_size, header_control_size)
            alpha_rect = (reverse_rect[0] - button_gap - header_control_size, second_row_y, header_control_size, header_control_size)
            selected_rect = (alpha_rect[0] - button_gap - header_control_size, second_row_y, header_control_size, header_control_size)
            count_rect = (x + 10.0, second_row_y, header_metrics["count_w"], toggle_h)
            if wrap_search_to_third_row:
                search_rect = (x + 10.0, third_row_y, max(min_search_w, width - 20.0), toggle_h)
            else:
                search_x = count_rect[0] + count_rect[2] + 6.0
                search_w = max(min_search_w, selected_rect[0] - search_x - 8.0)
                search_rect = (search_x, second_row_y, search_w, toggle_h)
        else:
            reverse_rect = (header_hide_rect[0] - button_gap - header_control_size, top_row_y, header_control_size, header_control_size)
            alpha_rect = (reverse_rect[0] - button_gap - header_control_size, top_row_y, header_control_size, header_control_size)
            selected_rect = (alpha_rect[0] - button_gap - header_control_size, top_row_y, header_control_size, header_control_size)
            count_rect = (title_toggle_rect[0] + title_toggle_rect[2] + 4.0, top_row_y, header_metrics["count_w"], toggle_h)
            search_x = count_rect[0] + count_rect[2] + 6.0
            available_search_w = max(min_search_w, selected_rect[0] - search_x - 8.0)
            search_w = max(min_search_w, min(width * 0.30, available_search_w))
            search_rect = (search_x, top_row_y, search_w, toggle_h)

        search_icon_size = max(10.0, min(16.0, search_rect[3] - 8.0))
        search_icon_rect = (
            search_rect[0] + 6.0,
            search_rect[1] + ((search_rect[3] - search_icon_size) * 0.5),
            search_icon_size,
            search_icon_size,
        )
        search_clear_rect = None
        if scene.bammm_thumbnail_search:
            clear_size = max(14.0, min(20.0, search_rect[3] - 6.0))
            search_clear_rect = (
                search_rect[0] + search_rect[2] - clear_size - 4.0,
                search_rect[1] + ((search_rect[3] - clear_size) * 0.5),
                clear_size,
                clear_size,
            )
        search_text_x = search_icon_rect[0] + search_icon_rect[2] + 5.0
        search_text_right = (
            search_clear_rect[0] - 4.0
            if search_clear_rect is not None
            else search_rect[0] + search_rect[2] - 6.0
        )
        search_text_rect = (
            search_text_x,
            search_rect[1],
            max(4.0, search_text_right - search_text_x),
            search_rect[3],
        )
        resize_rect = (x + width - 34.0, y, 34.0, 34.0)
        resize_icon_rect = (x + width - 22.0, y + 4.0, 14.0, 14.0)

        thumbnail_size = scene.bammm_thumbnail_size
        card_metrics = get_overlay_card_metrics(thumbnail_size, list_mode=list_mode)
        display_index_map = get_thumbnail_browser_display_index_map()
        thumb_frame_padding = card_metrics["thumb_frame_padding"]
        thumb_top_gap = card_metrics["thumb_top_gap"]
        label_bottom_gap = card_metrics["label_bottom_gap"]
        cell_h = card_metrics["cell_h"]
        base_content_x = x + padding
        base_content_w = width - (padding * 2.0)
        content_top = y + height - header_h - padding

        estimated_footer_h = 24.0
        base_content_y = y + resize_h + estimated_footer_h + 4.0
        base_content_h = max(cell_h, content_top - base_content_y)
        if list_mode:
            max_list_label_w = 96.0
            for _material_index, material in filtered_materials:
                label_w, _ = get_text_size(self.font_id, material.name, 12)
                if label_w > max_list_label_w:
                    max_list_label_w = label_w
            max_list_label_w = min(max_list_label_w, max(96.0, base_content_w - 48.0))
            cell_w = max(
                156.0,
                card_metrics["list_index_w"] + card_metrics["list_thumb_size"] + card_metrics["list_text_gap"] + max_list_label_w + card_metrics["cell_padding_x"],
            )
        else:
            cell_w = card_metrics["cell_w"]
        estimated_visible_rows = max(1, int(base_content_h // cell_h))
        estimated_horizontal_mode = estimated_visible_rows <= 1 and not recent_materials

        footer_metrics = get_overlay_footer_layout_metrics(
            self.font_id,
            width,
            thumbnail_size,
            list_mode=list_mode,
            horizontal_mode=estimated_horizontal_mode,
        )
        footer_h = footer_metrics["footer_h"]
        base_content_y = y + resize_h + footer_h + 4.0
        base_content_h = max(cell_h, content_top - base_content_y)
        horizontal_mode = max(1, int(base_content_h // cell_h)) <= 1 and not recent_materials
        if horizontal_mode != estimated_horizontal_mode:
            footer_metrics = get_overlay_footer_layout_metrics(
                self.font_id,
                width,
                thumbnail_size,
                list_mode=list_mode,
                horizontal_mode=horizontal_mode,
            )
            footer_h = footer_metrics["footer_h"]
            base_content_y = y + resize_h + footer_h + 4.0
            base_content_h = max(cell_h, content_top - base_content_y)

        if not horizontal_mode:
            selected_content_w = base_content_w - scrollbar_w - 10.0
            if self.maybe_expand_overlay_for_selected_material_rows(
                region,
                scene,
                main_materials,
                recent_materials,
                recent_collapsed,
                selected_content_w,
                cell_w,
                cell_h,
                base_content_h,
            ):
                x, y, width, height = self.rect
                content_top = y + height - header_h - padding
                base_content_y = y + resize_h + footer_h + 4.0
                base_content_h = max(cell_h, content_top - base_content_y)
                resize_rect = (x + width - 34.0, y, 34.0, 34.0)
                resize_icon_rect = (x + width - 22.0, y + 4.0, 14.0, 14.0)

        footer_rect = (x, y + resize_h, width, footer_h)
        footer_bottom_row_y = footer_rect[1]
        footer_top_row_y = footer_rect[1] + footer_h - footer_metrics["row_h"]
        list_toggle_rect = (x + padding, footer_bottom_row_y, footer_metrics["list_toggle_w"], footer_metrics["row_h"])
        add_material_rect = (
            list_toggle_rect[0] + list_toggle_rect[2] + footer_metrics["between_footer_buttons_gap"],
            footer_bottom_row_y,
            footer_metrics["add_material_w"],
            footer_metrics["row_h"],
        )
        if list_mode:
            slider_rect = None
        else:
            slider_row_y = footer_top_row_y if footer_metrics["wrap_slider"] else footer_bottom_row_y
            slider_x = (
                x + padding + footer_metrics["slider_lead_w"]
                if footer_metrics["wrap_slider"]
                else add_material_rect[0] + add_material_rect[2] + footer_metrics["after_toggle_gap"] + footer_metrics["slider_lead_w"]
            )
            slider_rect = (slider_x, slider_row_y + 8.0, footer_metrics["slider_w"], slider_h)

        slider_thumb_rect = None
        if slider_rect is not None:
            slider_track_rect = (slider_rect[0], slider_rect[1] + 4.0, slider_rect[2], 2.0)
            slider_knob_t = (thumbnail_size - THUMBNAIL_SIZE_MIN) / (THUMBNAIL_SIZE_MAX - THUMBNAIL_SIZE_MIN)
            slider_knob_x = slider_track_rect[0] + slider_knob_t * max(1.0, slider_track_rect[2] - 12.0)
            slider_thumb_rect = (slider_knob_x, slider_track_rect[1] - 4.0, 12.0, 10.0)

        scroll_axis = None
        scroll_rect = None
        thumb_rect = None
        content_backdrop_rect = None
        max_first_row = 0
        max_first_col = 0
        recent_section_header_rect = None
        recent_toggle_rect = None
        recent_separator_rect = None
        recent_content_rect = None
        recent_backdrop_rect = None
        recent_scroll_rect = None
        recent_thumb_rect = None
        recent_cards = []
        recent_visible_materials = []
        recent_cards_x = 0.0
        recent_cards_y = 0.0
        recent_cards_w = 0.0
        recent_cards_h = 0.0
        recent_columns = 1
        max_recent_first_row = 0

        if horizontal_mode:
            columns = max(1, int(base_content_w // cell_w))
            visible_rows = 1
            total_rows = 1 if main_materials else 0
            max_first_col = max(0, len(main_materials) - columns)
            show_hscroll = max_first_col > 0
            content_x = base_content_x
            content_y = y + resize_h + footer_h + 3.0
            content_w = base_content_w
            content_h = max(cell_h, content_top - content_y)
            content_rect = (content_x, content_y, content_w, content_h)
            content_backdrop_rect = content_rect

            first_col = int(round(scene.bammm_thumbnail_scroll_x * max_first_col)) if max_first_col else 0
            start_index = first_col
            end_index = start_index + columns
            visible_materials = main_materials[start_index:end_index]

            if show_hscroll:
                scroll_axis = 'horizontal'
                if list_mode or footer_metrics["wrap_slider"]:
                    scroll_x = add_material_rect[0] + add_material_rect[2] + 14.0
                else:
                    scroll_x = slider_rect[0] + slider_rect[2] + footer_metrics["between_slider_and_scroll_gap"]
                scroll_w = max(80.0, (x + width - padding) - scroll_x)
                scroll_rect = (
                    scroll_x,
                    footer_bottom_row_y + ((footer_metrics["row_h"] - hscroll_h) * 0.5),
                    scroll_w,
                    hscroll_h,
                )
                thumb_w = max(54.0, scroll_rect[2] * (columns / max(1, len(main_materials))))
                thumb_track_w = max(1.0, scroll_rect[2] - thumb_w)
                thumb_x = scroll_rect[0] + thumb_track_w * scene.bammm_thumbnail_scroll_x
                thumb_rect = (thumb_x, scroll_rect[1], thumb_w, scroll_rect[3])
        else:
            content_x = base_content_x
            content_y = base_content_y
            content_w = base_content_w - scrollbar_w - 10.0
            content_h = max(cell_h, content_top - content_y)
            content_rect = (content_x, content_y, content_w, content_h)
            content_backdrop_rect = content_rect
            full_scroll_rect = (content_x + content_w + 8.0, content_y, scrollbar_w, content_h)

            if recent_materials:
                recent_header_h = 24.0
                recent_separator_top_gap = 12.0
                recent_separator_bottom_gap = 12.0
                recent_separator_line_h = 1.0
                recent_separator_total_h = recent_separator_top_gap + recent_separator_line_h + recent_separator_bottom_gap
                recent_section_top = content_y + content_h
                recent_section_header_rect = (
                    content_x,
                    recent_section_top - recent_header_h,
                    content_w,
                    recent_header_h,
                )
                recent_toggle_rect = (
                    recent_section_header_rect[0] + 4.0,
                    recent_section_header_rect[1] + 3.0,
                    18.0,
                    18.0,
                )
                recent_section_bottom = recent_section_header_rect[1]

                if not recent_collapsed:
                    max_recent_rows = int(max(0.0, content_h - recent_header_h - recent_separator_total_h - cell_h) // cell_h)
                    if max_recent_rows <= 0 and content_h >= recent_header_h + recent_separator_total_h + (cell_h * 2.0):
                        max_recent_rows = 1

                    if max_recent_rows > 0:
                        recent_cards_x = content_x
                        recent_cards_w = content_w
                        recent_columns = max(1, int(recent_cards_w // cell_w))
                        recent_rows = max(1, math.ceil(len(recent_materials) / recent_columns))
                        if recent_rows > max_recent_rows:
                            recent_cards_w = content_w
                            recent_columns = max(1, int(recent_cards_w // cell_w))
                            recent_rows = max(1, math.ceil(len(recent_materials) / recent_columns))

                        recent_visible_rows = min(recent_rows, max_recent_rows)
                        max_recent_first_row = max(0, recent_rows - recent_visible_rows)
                        recent_first_row = int(round(scene.bammm_recent_material_scroll * max_recent_first_row)) if max_recent_first_row else 0
                        recent_start_index = recent_first_row * recent_columns
                        recent_end_index = recent_start_index + (recent_visible_rows * recent_columns)
                        recent_visible_materials = recent_materials[recent_start_index:recent_end_index]
                        recent_cards_h = recent_visible_rows * cell_h
                        recent_cards_y = recent_section_header_rect[1] - recent_cards_h
                        recent_content_rect = (content_x, recent_cards_y, content_w, recent_cards_h)
                        recent_section_bottom = recent_cards_y

                        if max_recent_first_row > 0 and recent_cards_h > 0.0:
                            recent_scroll_rect = (
                                full_scroll_rect[0],
                                recent_cards_y,
                                full_scroll_rect[2],
                                recent_cards_h,
                            )
                            recent_thumb_h = max(34.0, recent_scroll_rect[3] * (recent_visible_rows / recent_rows))
                            recent_thumb_track_h = max(1.0, recent_scroll_rect[3] - recent_thumb_h)
                            recent_thumb_y = recent_scroll_rect[1] + recent_thumb_track_h * (1.0 - scene.bammm_recent_material_scroll)
                            recent_thumb_rect = (recent_scroll_rect[0], recent_thumb_y, recent_scroll_rect[2], recent_thumb_h)

                recent_separator_rect = (
                    content_x + 6.0,
                    recent_section_bottom - recent_separator_top_gap,
                    max(1.0, content_w - 12.0),
                    recent_separator_line_h,
                )
                recent_backdrop_rect = (
                    content_x,
                    recent_section_bottom,
                    content_w,
                    max(0.0, recent_section_top - recent_section_bottom),
                )
                adjusted_main_top = recent_separator_rect[1] - recent_separator_bottom_gap
                content_h = max(0.0, adjusted_main_top - content_y)
                content_rect = (content_x, content_y, content_w, content_h)

            main_scroll_rect = (content_x + content_w + 8.0, content_y, scrollbar_w, content_h)
            scroll_rect = main_scroll_rect
            columns = max(1, int(content_w // cell_w))
            visible_rows = max(0, int(content_h // cell_h))
            total_rows = max(1, math.ceil(len(main_materials) / columns)) if main_materials else 0
            max_first_row = max(0, total_rows - max(1, visible_rows))
            first_row = int(round(scene.bammm_thumbnail_scroll * max_first_row)) if max_first_row else 0
            start_index = first_row * columns
            end_index = start_index + (visible_rows * columns)
            visible_materials = main_materials[start_index:end_index] if visible_rows > 0 else []

            if max_first_row > 0 and visible_rows > 0:
                scroll_axis = 'vertical'
                thumb_h = max(34.0, scroll_rect[3] * (visible_rows / total_rows))
                thumb_track_h = max(1.0, scroll_rect[3] - thumb_h)
                thumb_y = content_y + thumb_track_h * (1.0 - scene.bammm_thumbnail_scroll)
                thumb_rect = (scroll_rect[0], thumb_y, scroll_rect[2], thumb_h)

        def build_material_cards(material_items, area_x, area_y, area_w, area_h, column_count, horizontal_cards=False):
            cards = []
            if area_h <= 0.0 or not material_items:
                return cards

            for visible_index, (material_index, material) in enumerate(material_items):
                material_pointer = None
                try:
                    material_pointer = material.as_pointer()
                except Exception:
                    material_pointer = id(material)
                col = visible_index % max(1, column_count)
                row = 0 if horizontal_cards else (visible_index // max(1, column_count))
                card_x = area_x + (col * cell_w)
                card_y = area_y + area_h - ((row + 1) * cell_h)
                available_card_w = max(24.0, (area_x + area_w) - card_x)
                card_rect = (card_x, card_y, min(cell_w, available_card_w) - 1.0, cell_h - 1.0)
                if list_mode:
                    thumb_size = min(card_metrics["list_thumb_size"], max(16.0, card_rect[3] - 6.0))
                    card_thumb_rect = (
                        card_rect[0] + card_metrics["list_index_w"] + 2.0,
                        card_rect[1] + ((card_rect[3] - thumb_size) * 0.5),
                        thumb_size,
                        thumb_size,
                    )
                    text_rect = (
                        card_thumb_rect[0] + card_thumb_rect[2] + card_metrics["list_text_gap"],
                        card_rect[1],
                        max(24.0, card_rect[2] - (card_thumb_rect[2] + card_metrics["list_text_gap"] + 10.0)),
                        card_rect[3],
                    )
                    label_x = text_rect[0]
                    label_y = text_rect[1] + ((text_rect[3] - 12.0) * 0.5) - 1.0
                else:
                    thumb_size = max(24.0, min(
                        float(thumbnail_size),
                        card_rect[2] - (thumb_frame_padding * 2.0),
                        card_rect[3] - label_h - label_bottom_gap,
                    ))
                    card_thumb_rect = (
                        card_rect[0] + ((card_rect[2] - thumb_size) * 0.5),
                        card_rect[1] + card_rect[3] - thumb_size - thumb_top_gap,
                        thumb_size,
                        thumb_size,
                    )
                    text_rect = None
                    label_x = card_rect[0] + max(1.0, thumb_frame_padding - 1.0)
                    label_y = card_rect[1] + 3.0
                cards.append({
                    "rect": card_rect,
                    "thumb_rect": card_thumb_rect,
                    "label_x": label_x,
                    "label_y": label_y,
                    "text_rect": text_rect,
                    "display_index": display_index_map.get(material_pointer, material_index + 1),
                    "material_index": material_index,
                    "material": material,
                })
            return cards

        if recent_visible_materials:
            recent_cards = build_material_cards(
                recent_visible_materials,
                recent_cards_x,
                recent_cards_y,
                recent_cards_w,
                recent_cards_h,
                recent_columns,
                horizontal_cards=False,
            )

        main_cards = build_material_cards(
            visible_materials,
            content_x,
            content_y,
            content_w,
            content_h,
            columns,
            horizontal_cards=horizontal_mode,
        )
        cards = recent_cards + main_cards

        return {
            "padding": padding,
            "header_rect": header_rect,
            "header_visibility": header_visibility,
            "header_content_factor": header_content_factor,
            "header_controls_visible": header_controls_visible,
            "header_wrap_controls": header_wrap_controls,
            "wrap_search_to_third_row": wrap_search_to_third_row,
            "title_toggle_rect": title_toggle_rect,
            "title_toggle_hit_rect": title_toggle_hit_rect,
            "title_show_text": title_show_text,
            "header_hide_rect": header_hide_rect,
            "fade_toggle_rect": fade_toggle_rect,
            "close_rect": close_rect,
            "count_rect": count_rect,
            "search_rect": search_rect,
            "search_icon_rect": search_icon_rect,
            "search_text_rect": search_text_rect,
            "search_clear_rect": search_clear_rect,
            "recent_section_header_rect": recent_section_header_rect,
            "recent_toggle_rect": recent_toggle_rect,
            "recent_separator_rect": recent_separator_rect,
            "recent_content_rect": recent_content_rect,
            "recent_backdrop_rect": recent_backdrop_rect,
            "recent_scroll_rect": recent_scroll_rect,
            "recent_thumb_rect": recent_thumb_rect,
            "recent_materials": recent_materials,
            "recent_cards": recent_cards,
            "slider_rect": slider_rect,
            "slider_thumb_rect": slider_thumb_rect,
            "slider_show_label": footer_metrics["slider_show_label"],
            "slider_label_offset": footer_metrics["slider_label_offset"],
            "slider_value_offset": footer_metrics["slider_value_offset"],
            "list_toggle_rect": list_toggle_rect,
            "add_material_rect": add_material_rect,
            "selected_rect": selected_rect,
            "alpha_rect": alpha_rect,
            "reverse_rect": reverse_rect,
            "total_material_count": total_material_count,
            "content_backdrop_rect": content_backdrop_rect,
            "content_rect": content_rect,
            "scroll_rect": scroll_rect,
            "thumb_rect": thumb_rect,
            "footer_rect": footer_rect,
            "resize_rect": resize_rect,
            "resize_icon_rect": resize_icon_rect,
            "scroll_axis": scroll_axis,
            "horizontal_mode": horizontal_mode,
            "list_mode": list_mode,
            "filtered_materials": filtered_materials,
            "cards": cards,
            "thumbnail_size": thumbnail_size,
            "cell_h": cell_h,
            "columns": columns,
            "visible_rows": visible_rows,
            "total_rows": total_rows,
            "max_first_row": max_first_row,
            "max_first_col": max_first_col,
            "max_recent_first_row": max_recent_first_row,
            "start_index": start_index,
            "end_index": min(len(main_materials), end_index),
        }

    def draw_callback(self):
        context = bpy.context
        if not self.is_context_match(context):
            return

        theme = get_overlay_theme_colors()
        window_bg = theme["bammm_theme_window_bg"]
        window_border = theme["bammm_theme_window_border"]
        header_bg = theme["bammm_theme_header_bg"]
        header_border = theme["bammm_theme_header_border"]
        content_bg = theme["bammm_theme_content_bg"]
        recent_content_bg = theme["bammm_theme_recent_content_bg"]
        content_border = theme["bammm_theme_content_border"]
        primary_text = theme["bammm_theme_primary_text"]
        secondary_text = theme["bammm_theme_secondary_text"]
        material_label_text = theme["bammm_theme_material_label_text"]
        search_bg = theme["bammm_theme_search_bg"]
        search_bg_active = theme["bammm_theme_search_bg_active"]
        search_border = theme["bammm_theme_search_border"]
        search_text_color = theme["bammm_theme_search_text"]
        search_placeholder = theme["bammm_theme_search_placeholder"]
        search_selection = theme["bammm_theme_search_selection"]
        slider_rail = theme["bammm_theme_slider_rail"]
        button_bg = theme["bammm_theme_button_bg"]
        button_bg_active = theme["bammm_theme_button_bg_active"]
        button_border = theme["bammm_theme_button_border"]
        button_border_active = theme["bammm_theme_button_border_active"]
        fade_button_bg = theme["bammm_theme_fade_button_bg"]
        fade_button_bg_active = theme["bammm_theme_fade_button_bg_active"]
        fade_button_border = theme["bammm_theme_fade_button_border"]
        fade_button_border_active = theme["bammm_theme_fade_button_border_active"]
        close_button_bg = theme["bammm_theme_close_button_bg"]
        close_button_border = theme["bammm_theme_close_button_border"]
        close_button_border_hover = theme["bammm_theme_close_button_border_hover"]
        scrollbar_bg = theme["bammm_theme_scrollbar_bg"]
        scrollbar_rail = theme["bammm_theme_scrollbar_rail"]
        scrollbar_thumb = theme["bammm_theme_scrollbar_thumb"]
        slider_thumb = scrollbar_thumb
        preview_backdrop = theme["bammm_theme_preview_backdrop"]
        index_badge_bg = theme["bammm_theme_index_badge_bg"]
        index_badge_border = theme["bammm_theme_index_badge_border"]
        active_border = theme["bammm_theme_active_border"]
        hover_border = theme["bammm_theme_hover_border"]
        tooltip_bg = theme["bammm_theme_tooltip_bg"]
        tooltip_border = theme["bammm_theme_tooltip_border"]
        tooltip_text = theme["bammm_theme_tooltip_text"]

        if self.collapsed:
            self.clamp_collapsed_position(context.region)
            collapsed_rect = self.get_collapsed_rect()
            collapsed_grip_rect = self.get_collapsed_grip_rect(collapsed_rect)
            mouse_x, mouse_y = self.hover_mouse
            hovered = point_in_rect(mouse_x, mouse_y, collapsed_rect)
            grip_hovered = point_in_rect(mouse_x, mouse_y, collapsed_grip_rect)
            if grip_hovered:
                self.hover_ui_tooltip = "Drag MatDeck"
            elif hovered:
                self.hover_ui_tooltip = "Expand MatDeck"
            else:
                self.hover_ui_tooltip = ""

            begin_overlay_2d_gpu_state()
            collapsed_bg = header_bg if not hovered else brighten_overlay_color(header_bg, 0.03)
            collapsed_bg = (collapsed_bg[0], collapsed_bg[1], collapsed_bg[2], 0.96 if hovered else 0.90)
            grip_bg = header_bg if not grip_hovered else brighten_overlay_color(header_bg, 0.05)
            grip_bg = (grip_bg[0], grip_bg[1], grip_bg[2], 0.96 if grip_hovered else 0.90)
            draw_sdf_round_rect(collapsed_grip_rect, grip_bg, border_color=header_border, border_width=1.0, radius=9.0)
            draw_sdf_round_rect(collapsed_rect, collapsed_bg, border_color=header_border, border_width=1.0, radius=9.0)
            gx, gy, _gw, _gh = collapsed_grip_rect
            grip_color = primary_text if grip_hovered else brighten_overlay_color(primary_text, -0.12)
            draw_line_segments(
                self.shader,
                (
                    (gx + 11.0, gy + 5.0), (gx + 7.0, gy + 9.0),
                    (gx + 11.0, gy + 10.0), (gx + 7.0, gy + 14.0),
                    (gx + 11.0, gy + 15.0), (gx + 7.0, gy + 19.0),
                ),
                grip_color,
                1.4,
            )
            if not draw_overlay_icon(
                self.shader,
                "mood-wink",
                (collapsed_rect[0] + 8.0, collapsed_rect[1] + 4.0, 24.0, 24.0),
                primary_text,
                backdrop_color=collapsed_bg,
            ):
                draw_node_material_icon(self.shader, collapsed_rect[0] + 8.0, collapsed_rect[1] + 5.0, primary_text)
            draw_text(
                self.font_id,
                collapsed_rect[0] + 36.0,
                get_centered_text_y(self.font_id, collapsed_rect, "MD", 14),
                "MD",
                14,
                primary_text,
            )
            if self.hover_ui_tooltip:
                draw_overlay_tooltip(
                    self.shader,
                    self.font_id,
                    mouse_x,
                    mouse_y,
                    self.hover_ui_tooltip,
                    lambda color: color,
                    bg_color=tooltip_bg,
                    border_color=tooltip_border,
                    text_color=tooltip_text,
                )
            end_overlay_2d_gpu_state()
            return

        self.update_header_animation()
        layout = self.build_layout(context)
        self.sync_preview_requests(context, layout)
        scene = context.scene
        x, y, width, height = self.rect
        mouse_x, mouse_y = self.hover_mouse
        fade_enabled = is_overlay_fade_enabled(context)
        overlay_hovered = point_in_rect(mouse_x, mouse_y, self.rect)
        overlay_active = overlay_hovered or self.drag_mode is not None or self.editing_search
        now = time.monotonic()
        if overlay_active:
            self.last_hover_time = now
            self.overlay_alpha_current = 1.0
        else:
            overlay_alpha_target = 1.0
            if fade_enabled:
                idle_time = now - self.last_hover_time
                if idle_time >= OVERLAY_FADE_DELAY_SECONDS:
                    overlay_alpha_target = 0.05
                else:
                    self.tag_redraw()

            alpha_delta = overlay_alpha_target - self.overlay_alpha_current
            if abs(alpha_delta) < 0.01:
                self.overlay_alpha_current = overlay_alpha_target
            else:
                self.overlay_alpha_current += alpha_delta * 0.18
                self.tag_redraw()
        overlay_alpha = self.overlay_alpha_current

        def fade(color):
            return (color[0], color[1], color[2], color[3] * overlay_alpha)

        def fade_header_content(color):
            return (
                color[0],
                color[1],
                color[2],
                color[3] * overlay_alpha * layout["header_content_factor"],
            )

        self.hover_ui_tooltip = ""
        if layout["header_controls_visible"] and point_in_rect(mouse_x, mouse_y, layout["title_toggle_hit_rect"]):
            self.hover_ui_tooltip = "Collapse MatDeck"
        elif point_in_rect(mouse_x, mouse_y, layout["header_hide_rect"]):
            self.hover_ui_tooltip = "Show header" if self.header_hidden else "Hide header"
        elif layout["header_controls_visible"] and point_in_rect(mouse_x, mouse_y, layout["fade_toggle_rect"]):
            self.hover_ui_tooltip = "Disable overlay fade" if fade_enabled else "Enable overlay fade"
        elif layout["header_controls_visible"] and point_in_rect(mouse_x, mouse_y, layout["close_rect"]):
            self.hover_ui_tooltip = "Close MatDeck"
        elif point_in_rect(mouse_x, mouse_y, layout["list_toggle_rect"]):
            self.hover_ui_tooltip = "Switch to thumbnail grid" if layout["list_mode"] else "Switch to material list"
        elif point_in_rect(mouse_x, mouse_y, layout["add_material_rect"]):
            self.hover_ui_tooltip = "Add new material"
        elif layout["recent_toggle_rect"] is not None and point_in_rect(mouse_x, mouse_y, layout["recent_toggle_rect"]):
            self.hover_ui_tooltip = (
                "Show recent materials"
                if scene.bammm_recent_materials_collapsed
                else "Collapse recent materials"
            )
        elif layout["slider_rect"] is not None and point_in_rect(mouse_x, mouse_y, layout["slider_rect"]):
            self.hover_ui_tooltip = "Adjust thumbnail size"
        elif (
            layout["header_controls_visible"]
            and layout["search_clear_rect"] is not None
            and point_in_rect(mouse_x, mouse_y, layout["search_clear_rect"])
        ):
            self.hover_ui_tooltip = "Clear Search"
        elif layout["header_controls_visible"] and point_in_rect(mouse_x, mouse_y, layout["search_rect"]):
            self.hover_ui_tooltip = "Search Materials"
        elif layout["header_controls_visible"] and point_in_rect(mouse_x, mouse_y, layout["selected_rect"]):
            self.hover_ui_tooltip = "Show materials on selected objects only"
        elif layout["header_controls_visible"] and point_in_rect(mouse_x, mouse_y, layout["alpha_rect"]):
            self.hover_ui_tooltip = "Sort materials by name"
        elif layout["header_controls_visible"] and point_in_rect(mouse_x, mouse_y, layout["reverse_rect"]):
            self.hover_ui_tooltip = "Reverse current order"
        elif point_in_rect(mouse_x, mouse_y, layout["resize_rect"]):
            self.hover_ui_tooltip = "Resize MatDeck"

        begin_overlay_2d_gpu_state()

        draw_sdf_round_rect((x, y, width, height), fade(window_bg), border_color=fade(window_border), border_width=1.4, radius=9.0)
        draw_sdf_partial_round_rect(
            layout["header_rect"],
            fade(header_bg),
            border_color=fade(header_border),
            border_width=1.0,
            radius=8.0,
            round_top_left=True,
            round_top_right=True,
            round_bottom_right=False,
            round_bottom_left=False,
        )

        if layout["header_controls_visible"]:
            if not draw_overlay_icon(
                self.shader,
                "mood-spark",
                (layout["title_toggle_rect"][0] + 5.0, layout["title_toggle_rect"][1] + 2.0, 24.0, 24.0),
                fade_header_content(primary_text),
                backdrop_color=header_bg,
            ):
                draw_node_material_icon(
                    self.shader,
                    layout["title_toggle_rect"][0] + 4.0,
                    layout["title_toggle_rect"][1] + 4.0,
                    fade_header_content(primary_text),
                )
            if layout["title_show_text"]:
                draw_text(
                    self.font_id,
                    layout["title_toggle_rect"][0] + 34.0,
                    get_centered_text_y(self.font_id, layout["title_toggle_rect"], "MD", 14),
                    "MD",
                    14,
                    fade_header_content(primary_text),
                )
            draw_text(
                self.font_id,
                layout["count_rect"][0],
                get_centered_text_y(self.font_id, layout["count_rect"], f"[{layout['total_material_count']}]", 12),
                f"[{layout['total_material_count']}]",
                12,
                fade_header_content(secondary_text),
            )

        header_hide_bg = button_bg_active if self.header_hidden else button_bg
        header_hide_outline = button_border_active if self.header_hidden else button_border
        if point_in_rect(mouse_x, mouse_y, layout["header_hide_rect"]):
            header_hide_outline = brighten_overlay_color(header_hide_outline, 0.18)
        draw_sdf_round_rect(
            layout["header_hide_rect"],
            fade(header_hide_bg),
            border_color=fade(header_hide_outline),
            border_width=1.2,
            radius=6.0,
            fallback_to_rect=True,
        )
        header_hide_symbol = "▲" if self.header_hidden else "▼"
        header_hide_font_size = 12 if layout["header_hide_rect"][3] >= 24.0 else 10
        draw_text(
            self.font_id,
            layout["header_hide_rect"][0] + ((layout["header_hide_rect"][2] - get_text_size(self.font_id, header_hide_symbol, header_hide_font_size)[0]) * 0.5),
            get_centered_text_y(self.font_id, layout["header_hide_rect"], header_hide_symbol, header_hide_font_size),
            header_hide_symbol,
            header_hide_font_size,
            fade(primary_text),
        )
        list_button_bg = button_bg_active if layout["list_mode"] else button_bg
        list_button_hovered = point_in_rect(mouse_x, mouse_y, layout["list_toggle_rect"])
        list_button_outline = button_border_active if layout["list_mode"] else button_border
        if list_button_hovered:
            list_button_outline = brighten_overlay_color(list_button_outline, 0.18)
        draw_sdf_round_rect(
            layout["list_toggle_rect"],
            fade(list_button_bg),
            border_color=fade(list_button_outline),
            border_width=1.2,
            radius=6.0,
            fallback_to_rect=True,
        )
        list_icon_rect = get_overlay_button_icon_rect(layout["list_toggle_rect"], max_size=22.0, inset=2.0)
        if not draw_overlay_icon(
            self.shader,
            "list",
            list_icon_rect,
            fade(primary_text),
            backdrop_color=list_button_bg,
        ):
            draw_list_icon(self.shader, layout["list_toggle_rect"], fade(primary_text))
        add_material_button_bg = button_bg
        add_material_button_hovered = point_in_rect(mouse_x, mouse_y, layout["add_material_rect"])
        add_material_button_outline = button_border
        if add_material_button_hovered:
            add_material_button_outline = brighten_overlay_color(add_material_button_outline, 0.18)
        draw_sdf_round_rect(
            layout["add_material_rect"],
            fade(add_material_button_bg),
            border_color=fade(add_material_button_outline),
            border_width=1.2,
            radius=6.0,
            fallback_to_rect=True,
        )
        add_material_icon_rect = get_overlay_button_icon_rect(layout["add_material_rect"], max_size=22.0, inset=2.0)
        if not draw_overlay_icon(
            self.shader,
            "plus",
            add_material_icon_rect,
            fade(primary_text),
            backdrop_color=add_material_button_bg,
        ):
            draw_plus_icon(self.shader, layout["add_material_rect"], fade(primary_text))
        if layout["slider_rect"] is not None:
            size_value = str(scene.bammm_thumbnail_size)
            _, size_value_h = get_text_size(self.font_id, size_value, 12)
            slider_center_y = layout["slider_rect"][1] + (layout["slider_rect"][3] * 0.5)
            size_value_y = slider_center_y - (size_value_h * 0.5)
            if layout["slider_show_label"]:
                _, size_label_h = get_text_size(self.font_id, "Size", 12)
                size_label_y = slider_center_y - (size_label_h * 0.5)
                draw_text(
                    self.font_id,
                    layout["slider_rect"][0] - layout["slider_label_offset"],
                    size_label_y,
                    "Size",
                    12,
                    fade(secondary_text),
                )
            draw_text(
                self.font_id,
                layout["slider_rect"][0] - layout["slider_value_offset"],
                size_value_y,
                size_value,
                12,
                fade(primary_text),
            )
        if layout["header_controls_visible"]:
            fade_toggle_bg = fade_button_bg_active if fade_enabled else fade_button_bg
            fade_toggle_hovered = point_in_rect(mouse_x, mouse_y, layout["fade_toggle_rect"])
            fade_toggle_outline = fade_button_border_active if fade_enabled else fade_button_border
            if fade_toggle_hovered:
                fade_toggle_outline = brighten_overlay_color(fade_toggle_outline, 0.18)
            draw_sdf_round_rect(
                layout["fade_toggle_rect"],
                fade_header_content(fade_toggle_bg),
                border_color=fade_header_content(fade_toggle_outline),
                border_width=1.2,
                radius=6.0,
                fallback_to_rect=True,
            )
            fade_icon_rect = get_overlay_button_icon_rect(layout["fade_toggle_rect"], max_size=24.0, inset=2.0)
            if not draw_overlay_icon(
                self.shader,
                "ghost-2" if fade_enabled else "ghost-off",
                fade_icon_rect,
                fade_header_content(primary_text),
                backdrop_color=fade_toggle_bg,
            ):
                draw_ghost_icon(self.shader, layout["fade_toggle_rect"], fade_header_content(primary_text), enabled=fade_enabled)
            close_hovered = point_in_rect(mouse_x, mouse_y, layout["close_rect"])
            close_outline = close_button_border_hover if close_hovered else close_button_border
            close_bg = close_button_bg
            draw_sdf_round_rect(
                layout["close_rect"],
                fade_header_content(close_bg),
                border_color=fade_header_content(close_outline),
                border_width=1.2,
                radius=6.0,
                fallback_to_rect=True,
            )
            close_icon_rect = get_overlay_button_icon_rect(layout["close_rect"], max_size=24.0, inset=2.0)
            if not draw_overlay_icon(
                self.shader,
                "square-rounded-x",
                close_icon_rect,
                fade_header_content(primary_text),
                backdrop_color=close_bg,
            ):
                draw_cancel_icon(self.shader, layout["close_rect"], fade_header_content(primary_text))

            search_bg_color = search_bg_active if self.editing_search else search_bg
            draw_sdf_round_rect(
                layout["search_rect"],
                fade_header_content(search_bg_color),
                border_color=fade_header_content(search_border),
                border_width=1.0,
                radius=6.0,
                fallback_to_rect=True,
            )
            if not draw_overlay_icon(
                self.shader,
                "search",
                layout["search_icon_rect"],
                fade_header_content(search_placeholder),
                backdrop_color=search_bg_color,
            ):
                draw_search_icon(self.shader, layout["search_icon_rect"], fade_header_content(search_placeholder))

            search_text = scene.bammm_thumbnail_search or "Search..."
            search_color = search_text_color if scene.bammm_thumbnail_search else search_placeholder
            display_search_text = truncate_text_to_width(
                self.font_id,
                search_text,
                layout["search_text_rect"][2],
                12,
            )
            text_x = layout["search_text_rect"][0]
            text_y = get_centered_text_y(self.font_id, layout["search_rect"], search_text, 12)
            if self.editing_search and self.search_select_all and scene.bammm_thumbnail_search:
                text_w, _ = get_text_size(self.font_id, display_search_text, 12)
                selection_w = min(max(6.0, text_w + 4.0), layout["search_text_rect"][2])
                selection_rect = (
                    text_x - 2.0,
                    layout["search_rect"][1] + 3.0,
                    selection_w,
                    max(12.0, layout["search_rect"][3] - 6.0),
                )
                draw_sdf_round_rect(selection_rect, fade_header_content(search_selection), radius=4.0, fallback_to_rect=True)

            draw_text(self.font_id, text_x, text_y, display_search_text, 12, fade_header_content(search_color))

            if self.editing_search:
                if scene.bammm_thumbnail_search:
                    caret_x = text_x + min(
                        layout["search_text_rect"][2],
                        get_text_size(self.font_id, display_search_text, 12)[0],
                    ) + 2.0
                else:
                    caret_x = text_x

                caret_rect = (caret_x, layout["search_rect"][1] + 4.0, 1.5, max(12.0, layout["search_rect"][3] - 8.0))
                draw_rect(self.shader, caret_rect, fade_header_content(primary_text))

            if layout["search_clear_rect"] is not None:
                clear_hovered = point_in_rect(mouse_x, mouse_y, layout["search_clear_rect"])
                if clear_hovered:
                    draw_sdf_round_rect(
                        layout["search_clear_rect"],
                        fade_header_content(brighten_overlay_color(search_bg_color, 0.08)),
                        radius=4.0,
                        fallback_to_rect=True,
                    )
                clear_color = primary_text if clear_hovered else search_placeholder
                draw_cancel_icon(self.shader, layout["search_clear_rect"], fade_header_content(clear_color))

        if layout["slider_rect"] is not None:
            slider_rect = layout["slider_rect"]
            track_rect = (slider_rect[0], slider_rect[1] + 4.0, slider_rect[2], 2.0)
            draw_rect(self.shader, track_rect, fade(slider_rail))
            if layout["slider_thumb_rect"] is not None:
                draw_sdf_round_rect(layout["slider_thumb_rect"], fade(slider_thumb), radius=4.0)

        if layout["header_controls_visible"]:
            for rect_key, enabled, label, icon_kind in (
                ("selected_rect", scene.bammm_thumbnail_selected_only, "", "selected"),
                ("alpha_rect", scene.bammm_thumbnail_sort_alpha, "", "sort"),
                ("reverse_rect", scene.bammm_thumbnail_sort_reverse, "", "reverse"),
            ):
                rect = layout[rect_key]
                bg = button_bg_active if enabled else button_bg
                button_hovered = point_in_rect(mouse_x, mouse_y, rect)
                outline_color = button_border_active if enabled else button_border
                if button_hovered:
                    outline_color = brighten_overlay_color(outline_color, 0.18)
                draw_sdf_round_rect(
                    rect,
                    fade_header_content(bg),
                    border_color=fade_header_content(outline_color),
                    border_width=1.2,
                    radius=6.0,
                    fallback_to_rect=True,
                )
                icon_plate_rect = get_overlay_button_icon_rect(rect, max_size=24.0, inset=2.0)
                if icon_kind == "selected":
                    if not draw_overlay_icon(
                        self.shader,
                        "rosette-discount-check",
                        icon_plate_rect,
                        fade_header_content(primary_text),
                        backdrop_color=bg,
                    ):
                        draw_check_icon(self.shader, rect, fade_header_content(primary_text))
                elif icon_kind == "sort":
                    if not draw_overlay_icon(
                        self.shader,
                        "sort-ascending-letters",
                        icon_plate_rect,
                        fade_header_content(primary_text),
                        backdrop_color=bg,
                    ):
                        draw_sort_icon(self.shader, rect, fade_header_content(primary_text))
                else:
                    if not draw_overlay_icon(
                        self.shader,
                        "arrows-up-down",
                        icon_plate_rect,
                        fade_header_content(primary_text),
                        backdrop_color=bg,
                    ):
                        draw_reverse_icon(self.shader, rect, fade_header_content(primary_text))
                if label:
                    draw_text(
                        self.font_id,
                        rect[0] + 38.0,
                        get_centered_text_y(self.font_id, rect, label, 12),
                        label,
                        12,
                        fade_header_content(primary_text),
                    )

        draw_sdf_round_rect(
            layout["content_backdrop_rect"],
            fade(content_bg),
            border_color=fade(content_border),
            border_width=1.0,
            radius=7.0,
        )
        if layout["recent_backdrop_rect"] is not None:
            draw_sdf_round_rect(layout["recent_backdrop_rect"], fade(recent_content_bg), radius=7.0)
        if layout["recent_section_header_rect"] is not None:
            recent_arrow = "▶" if scene.bammm_recent_materials_collapsed else "▼"
            draw_text(
                self.font_id,
                layout["recent_toggle_rect"][0] + 4.0,
                get_centered_text_y(self.font_id, layout["recent_toggle_rect"], recent_arrow, 12),
                recent_arrow,
                12,
                fade(primary_text),
            )
            recent_label = f"Recent M [{len(layout['recent_materials'])}]"
            draw_text(self.font_id, layout["recent_section_header_rect"][0] + 22.0,
                get_centered_text_y(self.font_id, layout["recent_section_header_rect"], recent_label, 12),
                recent_label,
                12,
                fade(primary_text),
            )
            if layout["recent_separator_rect"] is not None:
                draw_rect(self.shader, layout["recent_separator_rect"], fade(content_border))
        if layout["recent_scroll_rect"] is not None:
            draw_sdf_round_rect(layout["recent_scroll_rect"], fade(scrollbar_bg), radius=3.0)
        if layout["recent_thumb_rect"] is not None:
            draw_sdf_round_rect(layout["recent_thumb_rect"], fade(scrollbar_thumb), radius=3.0)
        if layout["scroll_rect"] is not None:
            if layout["scroll_axis"] == 'horizontal':
                scroll_track_rect = (
                    layout["scroll_rect"][0],
                    layout["scroll_rect"][1] + max(0.0, (layout["scroll_rect"][3] - 2.0) * 0.5),
                    layout["scroll_rect"][2],
                    2.0,
                )
                draw_rect(self.shader, scroll_track_rect, fade(scrollbar_rail))
            else:
                draw_sdf_round_rect(layout["scroll_rect"], fade(scrollbar_bg), radius=3.0)
        if layout["thumb_rect"] is not None:
            draw_sdf_round_rect(layout["thumb_rect"], fade(scrollbar_thumb), radius=3.0)

        self.hover_material_name = ""
        self.hover_material_label = ""
        loading_preview_found = False

        for card in layout["cards"]:
            card_rect = card["rect"]
            thumb_rect = card["thumb_rect"]
            material = card["material"]
            material_index = card["material_index"]
            display_index = card["display_index"]
            is_active = material_index == scene.materials_index
            list_hide_thumb = False
            list_label_x = card["label_x"]
            list_label_y = card["label_y"]
            list_label_width = card["text_rect"][2] if layout["list_mode"] and card["text_rect"] is not None else 0.0
            label = ""
            if layout["list_mode"]:
                label = truncate_text_to_width(self.font_id, material.name, list_label_width, 12)
                visible_chars = len(label[:-3] if label.endswith("...") else label)
                if label != material.name and visible_chars <= 7:
                    list_hide_thumb = True
                    list_label_x = thumb_rect[0]
                    list_label_width = max(24.0, card_rect[2] - (list_label_x - card_rect[0]) - 6.0)
                    label = truncate_text_to_width(self.font_id, material.name, list_label_width, 12)
                    list_label_y = card_rect[1] + ((card_rect[3] - 12.0) * 0.5) - 1.0
            thumb_image_padding = 0.0 if layout["list_mode"] else (2.0 if thumb_rect[2] <= 72.0 else 4.0)
            thumb_image_rect = (
                thumb_rect[0] + thumb_image_padding,
                thumb_rect[1] + thumb_image_padding,
                max(8.0, thumb_rect[2] - (thumb_image_padding * 2.0)),
                max(8.0, thumb_rect[3] - (thumb_image_padding * 2.0)),
            )
            if not (layout["list_mode"] and list_hide_thumb):
                texture, preview_width, preview_height = get_overlay_preview_texture(material)
                if texture is None or preview_width <= 0 or preview_height <= 0:
                    queue_overlay_preview(material, prioritize=True)
                    texture, preview_width, preview_height = get_overlay_placeholder_texture()
                if texture is not None and preview_width > 0 and preview_height > 0:
                    fit_scale = min(
                        thumb_image_rect[2] / preview_width,
                        thumb_image_rect[3] / preview_height,
                    )
                    draw_width = preview_width * fit_scale
                    draw_height = preview_height * fit_scale
                    draw_x = thumb_image_rect[0] + ((thumb_image_rect[2] - draw_width) * 0.5)
                    draw_y = thumb_image_rect[1] + ((thumb_image_rect[3] - draw_height) * 0.5)
                    if overlay_alpha >= 0.99:
                        try:
                            draw_overlay_texture_2d(texture, (draw_x, draw_y), draw_width, draw_height)
                        except Exception:
                            pass
                if is_overlay_material_preview_loading(material):
                    loading_preview_found = True
                    draw_overlay_loading_spinner(
                        self.shader,
                        thumb_image_rect,
                        fade(primary_text),
                    )

            index_text = str(display_index)
            index_text_w, _ = get_text_size(self.font_id, index_text, 11)
            if layout["list_mode"]:
                index_badge_rect = (
                    card_rect[0] + 2.0,
                    card_rect[1] + ((card_rect[3] - 16.0) * 0.5),
                    min(max(16.0, index_text_w + 10.0), max(16.0, thumb_rect[0] - card_rect[0] - 4.0)),
                    16.0,
                )
            else:
                index_badge_rect = (
                    thumb_image_rect[0] + 4.0,
                    thumb_image_rect[1] + thumb_image_rect[3] - 20.0,
                    max(14.0, index_text_w + 10.0),
                    16.0,
                )
            draw_sdf_round_rect(
                index_badge_rect,
                fade(index_badge_bg),
                border_color=fade(index_badge_border),
                border_width=1.0,
                radius=4.0,
            )
            draw_text(
                self.font_id,
                index_badge_rect[0] + 5.0,
                index_badge_rect[1] + 3.0,
                index_text,
                11,
                fade(primary_text),
            )

            if layout["list_mode"]:
                draw_text(self.font_id, list_label_x, list_label_y, label, 12, fade(material_label_text))
            else:
                label = truncate_thumbnail_label(material.name, int(thumb_rect[2]))
                draw_text(self.font_id, card["label_x"], card["label_y"], label, 11, fade(material_label_text))

            if is_active:
                draw_sdf_round_rect(
                    card_rect if layout["list_mode"] else thumb_rect,
                    (0.0, 0.0, 0.0, 0.0),
                    border_color=fade(active_border),
                    border_width=2.0,
                    radius=6.0,
                    fallback_to_rect=True,
                )

            if point_in_rect(mouse_x, mouse_y, card_rect):
                self.hover_material_name = material.name
                self.hover_material_label = label
                draw_sdf_round_rect(
                    card_rect if layout["list_mode"] else thumb_rect,
                    (0.0, 0.0, 0.0, 0.0),
                    border_color=fade(hover_border),
                    border_width=2.0,
                    radius=6.0,
                    fallback_to_rect=True,
                )

        if loading_preview_found:
            now = time.monotonic()
            if now - getattr(self, "last_loading_spinner_redraw_at", 0.0) >= 0.05:
                self.last_loading_spinner_redraw_at = now
                self.tag_redraw()

        if self.hover_material_name:
            draw_overlay_tooltip(
                self.shader,
                self.font_id,
                mouse_x,
                mouse_y,
                f"{self.hover_material_name}\n{OVERLAY_MATERIAL_TOOLTIP_TEXT}",
                fade,
                bg_color=tooltip_bg,
                border_color=tooltip_border,
                text_color=tooltip_text,
                secondary_text_color=secondary_text,
                text_size=OVERLAY_MATERIAL_TOOLTIP_TEXT_SIZE,
            )
        elif self.hover_ui_tooltip:
            draw_overlay_tooltip(
                self.shader,
                self.font_id,
                mouse_x,
                mouse_y,
                self.hover_ui_tooltip,
                fade,
                bg_color=tooltip_bg,
                border_color=tooltip_border,
                text_color=tooltip_text,
            )

        if self.drag_mode == 'material_drag' and self.drag_material is not None:
            drag_label = self.drag_material_label or self.drag_material.name
            cursor_badge_rect = (mouse_x - 35.0, mouse_y - 10.0, 34.0, 34.0)
            texture, preview_width, preview_height = get_overlay_drag_preview_texture(self.drag_material)
            if texture is None or preview_width <= 0 or preview_height <= 0:
                queue_overlay_preview(self.drag_material, prioritize=True)
                texture, preview_width, preview_height = get_overlay_placeholder_texture(use_backdrop=False)
            if texture is not None and preview_width > 0 and preview_height > 0:
                fit_scale = min(
                    cursor_badge_rect[2] / preview_width,
                    cursor_badge_rect[3] / preview_height,
                )
                draw_width = preview_width * fit_scale
                draw_height = preview_height * fit_scale
                draw_x = cursor_badge_rect[0] + ((cursor_badge_rect[2] - draw_width) * 0.5)
                draw_y = cursor_badge_rect[1] + ((cursor_badge_rect[3] - draw_height) * 0.5)
                try:
                    draw_overlay_texture_2d(texture, (draw_x, draw_y), draw_width, draw_height)
                except Exception:
                    pass
            ghost_w = max(190.0, len(drag_label) * 7.0)
            ghost_rect = (mouse_x + 18.0, mouse_y - 42.0, ghost_w, 38.0)
            draw_sdf_round_rect(ghost_rect, fade(tooltip_bg), border_color=fade(tooltip_border), border_width=1.0, radius=7.0)
            draw_text(self.font_id, ghost_rect[0] + 8.0, ghost_rect[1] + 20.0, drag_label, 11, fade(tooltip_text))
            draw_text(self.font_id, ghost_rect[0] + 8.0, ghost_rect[1] + 6.0, "Drop on mesh object", 10, fade(secondary_text))

        resize_icon_color = brighten_overlay_color(primary_text, -0.12)
        if self.drag_mode == 'resize':
            resize_icon_color = primary_text
        rx, ry, rw, rh = layout["resize_icon_rect"]
        draw_line_segments(
            self.shader,
            (
                (rx + 3.0, ry + 3.0), (rx + 7.0, ry + 7.0),
                (rx + 6.0, ry + 3.0), (rx + 10.0, ry + 7.0),
                (rx + 9.0, ry + 3.0), (rx + 13.0, ry + 7.0),
            ),
            fade(resize_icon_color),
            1.4,
        )

        end_overlay_2d_gpu_state()

    def scroll_by_rows(self, context, row_delta):
        layout = self.build_layout(context)
        max_first_row = layout["max_first_row"]
        if max_first_row <= 0:
            set_thumbnail_browser_scroll(context.scene, 0.0)
            return

        current_row = int(round(context.scene.bammm_thumbnail_scroll * max_first_row))
        next_row = min(max_first_row, max(0, current_row + row_delta))
        set_thumbnail_browser_scroll(context.scene, next_row / max_first_row if max_first_row else 0.0)

    def scroll_recent_materials_by_rows(self, context, row_delta):
        layout = self.build_layout(context)
        max_recent_first_row = layout["max_recent_first_row"]
        if max_recent_first_row <= 0:
            set_overlay_recent_material_scroll(context.scene, 0.0)
            return

        current_row = int(round(context.scene.bammm_recent_material_scroll * max_recent_first_row))
        next_row = min(max_recent_first_row, max(0, current_row + row_delta))
        set_overlay_recent_material_scroll(context.scene, next_row / max_recent_first_row if max_recent_first_row else 0.0)

    def scroll_by_columns(self, context, column_delta):
        layout = self.build_layout(context)
        max_first_col = layout["max_first_col"]
        if max_first_col <= 0:
            set_thumbnail_browser_scroll_x(context.scene, 0.0)
            return

        current_col = int(round(context.scene.bammm_thumbnail_scroll_x * max_first_col))
        next_col = min(max_first_col, max(0, current_col + column_delta))
        set_thumbnail_browser_scroll_x(context.scene, next_col / max_first_col if max_first_col else 0.0)

    def handle_event(self, context, event):
        if not self.is_context_match(context):
            return 'PASS_THROUGH'

        if hasattr(event, "mouse_x") and hasattr(event, "mouse_y"):
            self.sync_hover_from_event(event)
            if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'} and getattr(context, "area", None) is not None:
                context.area.tag_redraw()

        if self.collapsed:
            mouse_x, mouse_y = self.hover_mouse
            collapsed_rect = self.get_collapsed_rect()
            collapsed_grip_rect = self.get_collapsed_grip_rect(collapsed_rect)

            if self.drag_mode == 'collapsed_move':
                if event.type == 'MOUSEMOVE':
                    self.rect[0] = mouse_x - self.drag_offset[0]
                    self.rect[1] = mouse_y - self.drag_offset[1]
                    self.clamp_collapsed_position(context.region)
                    context.area.tag_redraw()
                    return 'CONSUMED'
                if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                    self.drag_mode = None
                    self.update_overlay_cursor(context)
                    save_overlay_rect(self.rect, context)
                    return 'CONSUMED'
                if event.type in {'RIGHTMOUSE', 'ESC'}:
                    self.drag_mode = None
                    self.update_overlay_cursor(context)
                    context.area.tag_redraw()
                    return 'CONSUMED'

            if event.type == 'LEFTMOUSE' and event.value == 'PRESS' and point_in_rect(mouse_x, mouse_y, collapsed_grip_rect):
                self.drag_mode = 'collapsed_move'
                self.drag_offset = (mouse_x - self.rect[0], mouse_y - self.rect[1])
                self.update_overlay_cursor(context)
                context.area.tag_redraw()
                return 'CONSUMED'

            if event.type == 'LEFTMOUSE' and event.value == 'PRESS' and point_in_rect(mouse_x, mouse_y, collapsed_rect):
                self.set_collapsed(False)
                context.area.tag_redraw()
                return 'CONSUMED'

            if event.type == 'ESC' and event.value == 'PRESS':
                return 'CLOSE'

            return 'PASS_THROUGH'

        scene = context.scene
        self.update_header_animation()
        layout = self.build_layout(context)
        mouse_x, mouse_y = self.hover_mouse
        self.update_overlay_cursor(context, layout)
        header_controls_interactable = not self.header_hidden
        overlay_controls_hit = any(
            rect is not None and point_in_rect(mouse_x, mouse_y, rect)
            for rect in (
                layout["list_toggle_rect"],
                layout["add_material_rect"],
                layout["recent_toggle_rect"],
                layout["header_hide_rect"],
                layout["search_rect"] if header_controls_interactable else None,
                layout["selected_rect"] if header_controls_interactable else None,
                layout["alpha_rect"] if header_controls_interactable else None,
                layout["reverse_rect"] if header_controls_interactable else None,
            )
        )

        if self.editing_search:
            if event.type in {'BACK_SPACE', 'DEL'} and event.value == 'PRESS':
                if self.search_select_all and scene.bammm_thumbnail_search:
                    scene.bammm_thumbnail_search = ""
                    self.search_select_all = False
                else:
                    scene.bammm_thumbnail_search = scene.bammm_thumbnail_search[:-1]
                set_thumbnail_browser_scroll(scene, 0.0)
                set_thumbnail_browser_scroll_x(scene, 0.0)
                context.area.tag_redraw()
                return 'CONSUMED'
            if event.type in {'RET', 'NUMPAD_ENTER', 'ESC'} and event.value == 'PRESS':
                self.editing_search = False
                self.search_select_all = False
                context.area.tag_redraw()
                return 'CONSUMED'
            if event.type == 'A' and event.value == 'PRESS' and (getattr(event, "ctrl", False) or getattr(event, "oskey", False)):
                self.search_select_all = bool(scene.bammm_thumbnail_search)
                context.area.tag_redraw()
                return 'CONSUMED'
            if event.type in {'LEFT_ARROW', 'RIGHT_ARROW', 'HOME', 'END'} and event.value == 'PRESS':
                self.search_select_all = False
                context.area.tag_redraw()
                return 'CONSUMED'
            input_text = get_overlay_search_event_text(event) if event.value == 'PRESS' else ""
            if input_text:
                if self.search_select_all:
                    scene.bammm_thumbnail_search = input_text
                else:
                    scene.bammm_thumbnail_search += input_text
                self.search_select_all = False
                set_thumbnail_browser_scroll(scene, 0.0)
                set_thumbnail_browser_scroll_x(scene, 0.0)
                context.area.tag_redraw()
                return 'CONSUMED'

        if self.drag_mode == 'material_drag_pending':
            if event.type == 'MOUSEMOVE':
                start_x, start_y = self.drag_material_start_mouse
                if abs(mouse_x - start_x) >= 6.0 or abs(mouse_y - start_y) >= 6.0:
                    self.drag_mode = 'material_drag'
                    self.update_overlay_cursor(context, layout)
                    context.area.tag_redraw()
                return 'CONSUMED'

            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                if self.drag_material_index >= 0:
                    scene.materials_index = self.drag_material_index
                self.drag_mode = None
                self.drag_material = None
                self.drag_material_index = -1
                self.drag_material_label = ""
                self.update_overlay_cursor(context, layout)
                context.area.tag_redraw()
                return 'CONSUMED'

            if event.type in {'RIGHTMOUSE', 'ESC'}:
                self.drag_mode = None
                self.drag_material = None
                self.drag_material_index = -1
                self.drag_material_label = ""
                self.update_overlay_cursor(context, layout)
                context.area.tag_redraw()
                return 'CONSUMED'

        if self.drag_mode == 'material_drag':
            if event.type == 'MOUSEMOVE':
                context.area.tag_redraw()
                return 'CONSUMED'

            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                if self.drag_material is not None:
                    drop_success = apply_material_drop_to_target(
                        context,
                        self.drag_material,
                        (mouse_x, mouse_y),
                        shift_pressed=event.shift,
                        ctrl_pressed=event.ctrl,
                        alt_pressed=event.alt,
                    )
                    if drop_success:
                        remember_overlay_recent_material(context, self.drag_material)
                if self.drag_material_index >= 0:
                    scene.materials_index = self.drag_material_index
                self.drag_mode = None
                self.drag_material = None
                self.drag_material_index = -1
                self.drag_material_label = ""
                self.update_overlay_cursor(context, layout)
                context.area.tag_redraw()
                return 'CONSUMED'

            if event.type in {'RIGHTMOUSE', 'ESC'}:
                self.drag_mode = None
                self.drag_material = None
                self.drag_material_index = -1
                self.drag_material_label = ""
                self.update_overlay_cursor(context, layout)
                context.area.tag_redraw()
                return 'CONSUMED'

        if self.drag_mode == 'move':
            if event.type == 'MOUSEMOVE':
                self.rect[0] = mouse_x - self.drag_offset[0]
                self.rect[1] = mouse_y - self.drag_offset[1]
                context.area.tag_redraw()
                return 'CONSUMED'
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                self.drag_mode = None
                self.update_overlay_cursor(context, layout)
                save_overlay_rect(self.rect, context)
                return 'CONSUMED'

        if self.drag_mode == 'resize':
            if event.type == 'MOUSEMOVE':
                start_x, start_y = self.drag_start_mouse
                start_rect = self.drag_start_rect
                start_left, start_bottom, start_width, start_height = start_rect
                top_edge = start_bottom + start_height
                min_width = get_overlay_min_width(
                    context.scene.bammm_thumbnail_size,
                    list_mode=is_overlay_list_mode(),
                    header_visibility=self.header_visibility_current,
                    font_id=self.font_id,
                    total_material_count=get_total_thumbnail_browser_material_count(),
                )
                min_height = get_overlay_min_height(
                    context.scene.bammm_thumbnail_size,
                    list_mode=is_overlay_list_mode(),
                    header_visibility=self.header_visibility_current,
                    overlay_width=start_width + (mouse_x - start_x),
                    font_id=self.font_id,
                    total_material_count=get_total_thumbnail_browser_material_count(),
                )
                max_width = max(min_width, context.region.width - start_left - 12.0)
                max_bottom = max(12.0, top_edge - min_height)

                width_delta = mouse_x - start_x
                bottom_delta = mouse_y - start_y

                self.rect[2] = min(max(start_width + width_delta, min_width), max_width)
                self.rect[1] = min(max(start_bottom + bottom_delta, 12.0), max_bottom)
                self.rect[3] = top_edge - self.rect[1]
                context.area.tag_redraw()
                return 'CONSUMED'
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                self.drag_mode = None
                self.update_overlay_cursor(context, layout)
                save_overlay_rect(self.rect, context)
                return 'CONSUMED'

        if self.drag_mode == 'slider':
            if event.type == 'MOUSEMOVE':
                slider_rect = layout["slider_rect"]
                if slider_rect is None:
                    self.drag_mode = None
                    return 'CONSUMED'
                factor = min(1.0, max(0.0, (mouse_x - slider_rect[0]) / max(1.0, slider_rect[2] - 12.0)))
                scene.bammm_thumbnail_size = int(round(THUMBNAIL_SIZE_MIN + factor * (THUMBNAIL_SIZE_MAX - THUMBNAIL_SIZE_MIN)))
                context.area.tag_redraw()
                return 'CONSUMED'
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                save_thumbnail_size(scene.bammm_thumbnail_size, context)
                self.drag_mode = None
                self.update_overlay_cursor(context, layout)
                return 'CONSUMED'

        if self.drag_mode == 'scroll':
            if event.type == 'MOUSEMOVE':
                thumb_rect = self.drag_thumb_rect
                scroll_rect = layout["scroll_rect"]
                max_first_row = layout["max_first_row"]
                if max_first_row > 0 and thumb_rect is not None:
                    thumb_h = thumb_rect[3]
                    track_h = max(1.0, scroll_rect[3] - thumb_h)
                    factor = 1.0 - min(1.0, max(0.0, (mouse_y - scroll_rect[1] - (thumb_h * 0.5)) / track_h))
                    set_thumbnail_browser_scroll(scene, factor)
                context.area.tag_redraw()
                return 'CONSUMED'
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                self.drag_mode = None
                self.update_overlay_cursor(context, layout)
                return 'CONSUMED'

        if self.drag_mode == 'recent_scroll':
            if event.type == 'MOUSEMOVE':
                thumb_rect = self.drag_thumb_rect
                scroll_rect = layout["recent_scroll_rect"]
                max_recent_first_row = layout["max_recent_first_row"]
                if max_recent_first_row > 0 and thumb_rect is not None and scroll_rect is not None:
                    thumb_h = thumb_rect[3]
                    track_h = max(1.0, scroll_rect[3] - thumb_h)
                    factor = 1.0 - min(1.0, max(0.0, (mouse_y - scroll_rect[1] - (thumb_h * 0.5)) / track_h))
                    set_overlay_recent_material_scroll(scene, factor)
                context.area.tag_redraw()
                return 'CONSUMED'
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                self.drag_mode = None
                self.update_overlay_cursor(context, layout)
                return 'CONSUMED'

        if self.drag_mode == 'scroll_x':
            if event.type == 'MOUSEMOVE':
                thumb_rect = self.drag_thumb_rect
                scroll_rect = layout["scroll_rect"]
                max_first_col = layout["max_first_col"]
                if max_first_col > 0 and thumb_rect is not None and scroll_rect is not None:
                    thumb_w = thumb_rect[2]
                    track_w = max(1.0, scroll_rect[2] - thumb_w)
                    factor = min(1.0, max(0.0, (mouse_x - scroll_rect[0] - (thumb_w * 0.5)) / track_w))
                    set_thumbnail_browser_scroll_x(scene, factor)
                context.area.tag_redraw()
                return 'CONSUMED'
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                self.drag_mode = None
                self.update_overlay_cursor(context, layout)
                return 'CONSUMED'

        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and point_in_rect(mouse_x, mouse_y, self.rect):
            over_recent_content = layout["recent_content_rect"] is not None and point_in_rect(mouse_x, mouse_y, layout["recent_content_rect"])
            over_recent_scroll = layout["recent_scroll_rect"] is not None and point_in_rect(mouse_x, mouse_y, layout["recent_scroll_rect"])
            if over_recent_content or over_recent_scroll:
                self.scroll_recent_materials_by_rows(context, -1 if event.type == 'WHEELUPMOUSE' else 1)
                context.area.tag_redraw()
                return 'CONSUMED'

            if point_in_rect(mouse_x, mouse_y, layout["content_rect"]):
                if layout["scroll_axis"] == 'horizontal':
                    self.scroll_by_columns(context, -1 if event.type == 'WHEELUPMOUSE' else 1)
                else:
                    self.scroll_by_rows(context, -1 if event.type == 'WHEELUPMOUSE' else 1)
                context.area.tag_redraw()
                return 'CONSUMED'

        if event.type == 'RIGHTMOUSE' and event.value == 'PRESS':
            if point_in_rect(mouse_x, mouse_y, self.rect):
                for card in layout["cards"]:
                    if point_in_rect(mouse_x, mouse_y, card["rect"]):
                        scene.materials_index = card["material_index"]
                        self.drag_mode = None
                        self.drag_material = None
                        self.drag_material_index = -1
                        self.drag_material_label = ""
                        self.editing_search = False
                        self.search_select_all = False
                        show_overlay_material_context_menu(context, card["material"])
                        context.area.tag_redraw()
                        return 'CONSUMED'

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if not point_in_rect(mouse_x, mouse_y, self.rect) and not overlay_controls_hit:
                self.editing_search = False
                self.search_select_all = False
                return 'PASS_THROUGH'

            if header_controls_interactable and point_in_rect(mouse_x, mouse_y, layout["close_rect"]):
                return 'CLOSE'

            if point_in_rect(mouse_x, mouse_y, layout["header_hide_rect"]):
                self.set_header_hidden(not self.header_hidden)
                context.area.tag_redraw()
                return 'CONSUMED'

            if header_controls_interactable and point_in_rect(mouse_x, mouse_y, layout["title_toggle_hit_rect"]):
                self.set_collapsed(True)
                context.area.tag_redraw()
                return 'CONSUMED'

            if header_controls_interactable and point_in_rect(mouse_x, mouse_y, layout["fade_toggle_rect"]):
                fade_enabled = not is_overlay_fade_enabled(context)
                save_overlay_fade_enabled(fade_enabled, context)
                if not fade_enabled:
                    self.overlay_alpha_current = 1.0
                context.area.tag_redraw()
                return 'CONSUMED'

            if (
                header_controls_interactable
                and layout["search_clear_rect"] is not None
                and point_in_rect(mouse_x, mouse_y, layout["search_clear_rect"])
            ):
                scene.bammm_thumbnail_search = ""
                self.editing_search = True
                self.search_select_all = False
                set_thumbnail_browser_scroll(scene, 0.0)
                set_thumbnail_browser_scroll_x(scene, 0.0)
                context.area.tag_redraw()
                return 'CONSUMED'

            if header_controls_interactable and point_in_rect(mouse_x, mouse_y, layout["search_rect"]):
                self.editing_search = True
                self.search_select_all = bool(scene.bammm_thumbnail_search)
                context.area.tag_redraw()
                return 'CONSUMED'

            self.editing_search = False
            self.search_select_all = False

            if point_in_rect(mouse_x, mouse_y, layout["list_toggle_rect"]):
                save_overlay_list_mode(not layout["list_mode"])
                self.clamp_rect(context.region, scene)
                set_thumbnail_browser_scroll(scene, 0.0)
                set_thumbnail_browser_scroll_x(scene, 0.0)
                set_overlay_recent_material_scroll(scene, 0.0)
                self.preview_signature = ()
                context.area.tag_redraw()
                return 'CONSUMED'

            if point_in_rect(mouse_x, mouse_y, layout["add_material_rect"]):
                try:
                    bpy.ops.material.add_custom('INVOKE_DEFAULT')
                except Exception as exc:
                    print(f"[BAM] Failed to invoke add material operator from overlay: {exc}")
                context.area.tag_redraw()
                return 'CONSUMED'

            if layout["recent_toggle_rect"] is not None:
                if point_in_rect(mouse_x, mouse_y, layout["recent_toggle_rect"]):
                    scene.bammm_recent_materials_collapsed = not scene.bammm_recent_materials_collapsed
                    set_thumbnail_browser_scroll(scene, 0.0)
                    set_thumbnail_browser_scroll_x(scene, 0.0)
                    set_overlay_recent_material_scroll(scene, 0.0)
                    self.preview_signature = ()
                    context.area.tag_redraw()
                    return 'CONSUMED'

            if header_controls_interactable and point_in_rect(mouse_x, mouse_y, layout["selected_rect"]):
                scene.bammm_thumbnail_selected_only = not scene.bammm_thumbnail_selected_only
                set_thumbnail_browser_scroll(scene, 0.0)
                set_thumbnail_browser_scroll_x(scene, 0.0)
                set_overlay_recent_material_scroll(scene, 0.0)
                context.area.tag_redraw()
                return 'CONSUMED'

            if header_controls_interactable and point_in_rect(mouse_x, mouse_y, layout["alpha_rect"]):
                scene.bammm_thumbnail_sort_alpha = not scene.bammm_thumbnail_sort_alpha
                set_thumbnail_browser_scroll(scene, 0.0)
                set_thumbnail_browser_scroll_x(scene, 0.0)
                set_overlay_recent_material_scroll(scene, 0.0)
                context.area.tag_redraw()
                return 'CONSUMED'

            if header_controls_interactable and point_in_rect(mouse_x, mouse_y, layout["reverse_rect"]):
                scene.bammm_thumbnail_sort_reverse = not scene.bammm_thumbnail_sort_reverse
                set_thumbnail_browser_scroll(scene, 0.0)
                set_thumbnail_browser_scroll_x(scene, 0.0)
                set_overlay_recent_material_scroll(scene, 0.0)
                context.area.tag_redraw()
                return 'CONSUMED'

            if layout["slider_rect"] is not None and point_in_rect(mouse_x, mouse_y, layout["slider_rect"]):
                self.drag_mode = 'slider'
                context.area.tag_redraw()
                return 'CONSUMED'

            if layout["recent_thumb_rect"] is not None and point_in_rect(mouse_x, mouse_y, layout["recent_thumb_rect"]):
                self.drag_mode = 'recent_scroll'
                self.drag_thumb_rect = layout["recent_thumb_rect"]
                context.area.tag_redraw()
                return 'CONSUMED'

            if layout["thumb_rect"] is not None and point_in_rect(mouse_x, mouse_y, layout["thumb_rect"]):
                self.drag_mode = 'scroll_x' if layout["scroll_axis"] == 'horizontal' else 'scroll'
                self.drag_thumb_rect = layout["thumb_rect"]
                context.area.tag_redraw()
                return 'CONSUMED'

            if point_in_rect(mouse_x, mouse_y, layout["resize_rect"]):
                self.drag_mode = 'resize'
                self.drag_start_mouse = (mouse_x, mouse_y)
                self.drag_start_rect = tuple(self.rect)
                self.update_overlay_cursor(context, layout)
                context.area.tag_redraw()
                return 'CONSUMED'

            if point_in_rect(mouse_x, mouse_y, layout["header_rect"]):
                self.drag_mode = 'move'
                self.drag_offset = (mouse_x - self.rect[0], mouse_y - self.rect[1])
                context.area.tag_redraw()
                return 'CONSUMED'

            for card in layout["cards"]:
                if point_in_rect(mouse_x, mouse_y, card["rect"]):
                    thumb_hit = point_in_rect(mouse_x, mouse_y, card["thumb_rect"])
                    if thumb_hit:
                        now = time.monotonic()
                        last_x, last_y = self.last_thumbnail_click_pos
                        is_double_click = (
                            self.last_thumbnail_click_material_name == card["material"].name
                            and (now - self.last_thumbnail_click_time) <= 0.35
                            and abs(mouse_x - last_x) <= 10.0
                            and abs(mouse_y - last_y) <= 10.0
                        )
                        self.last_thumbnail_click_time = now
                        self.last_thumbnail_click_material_name = card["material"].name
                        self.last_thumbnail_click_pos = (mouse_x, mouse_y)

                        if is_double_click:
                            scene.materials_index = card["material_index"]
                            remember_overlay_recent_material(context, card["material"])
                            self.drag_mode = None
                            self.drag_material = None
                            self.drag_material_index = -1
                            self.drag_material_label = ""
                            self.editing_search = False
                            self.search_select_all = False
                            self.last_thumbnail_click_time = 0.0
                            self.last_thumbnail_click_material_name = ""

                            try:
                                bpy.ops.material.assign_to_selected('EXEC_DEFAULT', mat_name=card["material"].name)
                            except Exception as exc:
                                print(f"[BAM] Failed to assign material from overlay double click: {exc}")
                                return 'CONSUMED'

                            context.area.tag_redraw()
                            return 'CONSUMED'

                    self.drag_mode = 'material_drag_pending'
                    self.drag_material = card["material"]
                    self.drag_material_index = card["material_index"]
                    self.drag_material_label = truncate_thumbnail_label(card["material"].name, int(card["thumb_rect"][2]))
                    self.drag_material_start_mouse = (mouse_x, mouse_y)
                    self.update_overlay_cursor(context, layout)
                    context.area.tag_redraw()
                    return 'CONSUMED'

            return 'CONSUMED'

        if event.type == 'ESC' and event.value == 'PRESS':
            return 'CLOSE'

        return 'PASS_THROUGH'


material_browser_overlay = BAMMaterialBrowserOverlay()


def show_overlay_material_context_menu(context, material):
    if context is None or material is None:
        return

    material_name = material.name
    library_filepath = get_overlay_material_library_filepath(material, normalize=False)

    def draw_menu(self, _context):
        layout = self.layout
        assign_op = layout.operator(
            "bam.overlay_assign_material_to_selected",
            text="- Assign material to selected",
            icon='MATERIAL',
        )
        assign_op.mat_name = material_name

        replace_op = layout.operator(
            "bam.overlay_replace_material",
            text="- Replace Material",
            icon='OVERLAY',
        )
        replace_op.mat_name = material_name

        select_faces_op = layout.operator(
            "material.select_by_material",
            text="- Select Faces By Material",
            icon='FACE_MAPS',
        )
        select_faces_op.mat_name = material_name

        select_objects_op = layout.operator(
            "material.select_material",
            text="- Select Objects By Material",
            icon='VIS_SEL_11',
        )
        select_objects_op.mat_name = material_name

        layout.operator_context = 'INVOKE_DEFAULT'
        rename_op = layout.operator(
            "bam.overlay_rename_material",
            text="- Rename Material",
            icon='FONT_DATA',
        )
        rename_op.mat_name = material_name
        rename_op.library_filepath = library_filepath
        layout.operator_context = 'EXEC_DEFAULT'

        shader_op = layout.operator(
            "material.switch_to_shader_editor",
            text="- Switch to Shader Editor",
            icon='NODE_MATERIAL',
        )
        shader_op.mat_name = material_name

        layout.separator()

        refresh_op = layout.operator(
            "bam.overlay_refresh_material_preview",
            text="- Refresh Thumbnail",
            icon='FILE_REFRESH',
        )
        refresh_op.mat_name = material_name
        refresh_op.library_filepath = library_filepath

        layout.operator(
            "bam.overlay_refresh_all_material_previews",
            text="- Refresh thumbnails for all materials",
            icon='FILE_REFRESH',
        )

        layout.separator()

        layout.operator_context = 'INVOKE_DEFAULT'
        delete_op = layout.operator(
            "bam.overlay_delete_material",
            text="- Delete Material + Textures Data",
            icon='TRASH',
        )
        delete_op.mat_name = material_name
        delete_op.library_filepath = library_filepath

    try:
        context.window_manager.popup_menu(draw_menu, title=material_name, icon='MATERIAL')
    except Exception:
        pass


def invoke_legacy_grip_operator(context, grip_id, track_slots=5):
    try:
        if grip_id == 'scroll':
            bpy.ops.bam.thumbnail_scroll_drag('INVOKE_REGION_WIN', track_slots=max(1, int(track_slots)))
            return True
        if grip_id == 'resize':
            bpy.ops.bam.resize_thumbnail_browser('INVOKE_REGION_WIN')
            return True
    except Exception as exc:
        print(f"[BAM] Failed to invoke legacy grip operator '{grip_id}': {exc}")
    return False


def get_overlay_material_filter_key(material):
    if material is None:
        return None

    material_name = getattr(material, "name", "")
    if not material_name:
        return None

    return (material_name, get_overlay_material_library_filepath(material))


def get_overlay_material_recent_key(material):
    material_key = get_overlay_material_filter_key(material)
    if material_key is None:
        return None

    material_name, library_filepath = material_key
    return f"{library_filepath}\0{material_name}"


def get_overlay_material_recent_descriptor(material):
    material_key = get_overlay_material_filter_key(material)
    if material_key is None:
        return None

    material_name, library_filepath = material_key
    return {
        "name": material_name,
        "library_filepath": library_filepath,
    }


def normalize_overlay_recent_material_descriptor(value):
    if isinstance(value, dict):
        material_name = str(value.get("name") or value.get("material_name") or "")
        library_filepath = str(value.get("library_filepath") or "")
    elif isinstance(value, (list, tuple)) and value:
        material_name = str(value[0] or "")
        library_filepath = str(value[1] if len(value) > 1 else "")
    else:
        return None

    if not material_name:
        return None

    return {
        "name": material_name,
        "library_filepath": normalize_overlay_preview_worker_library_path(library_filepath) if library_filepath else "",
    }


def get_overlay_recent_material_key_from_descriptor(descriptor):
    descriptor = normalize_overlay_recent_material_descriptor(descriptor)
    if descriptor is None:
        return None
    return f"{descriptor['library_filepath']}\0{descriptor['name']}"


def encode_overlay_recent_material_component(value, safe_chars=" -_.(){}"):
    try:
        return quote(str(value or ""), safe=safe_chars)
    except Exception:
        return ""


def decode_overlay_recent_material_component(value):
    try:
        return unquote(str(value or ""))
    except Exception:
        return str(value or "")


def serialize_overlay_recent_material_descriptors(descriptors):
    serialized_items = []
    seen_keys = set()
    for item in descriptors:
        descriptor = normalize_overlay_recent_material_descriptor(item)
        descriptor_key = get_overlay_recent_material_key_from_descriptor(descriptor)
        if descriptor is None or descriptor_key in seen_keys:
            continue
        seen_keys.add(descriptor_key)

        material_name = encode_overlay_recent_material_component(descriptor["name"])
        library_filepath = descriptor.get("library_filepath", "")
        if library_filepath:
            library_token = encode_overlay_recent_material_component(
                library_filepath,
                safe_chars="/:\\ -_.(){}",
            )
            serialized_items.append(f"{material_name}|{library_token}")
        else:
            serialized_items.append(material_name)

        if len(serialized_items) >= OVERLAY_RECENT_MATERIALS_HISTORY_LIMIT:
            break

    return ",".join(serialized_items)


def parse_overlay_recent_materials_string(raw_value):
    raw_value = str(raw_value or "").strip()
    if not raw_value:
        return []

    if raw_value.startswith("["):
        try:
            parsed_json = json.loads(raw_value)
        except Exception:
            parsed_json = None

        if isinstance(parsed_json, list):
            return [
                descriptor
                for descriptor in (
                    normalize_overlay_recent_material_descriptor(item)
                    for item in parsed_json
                )
                if descriptor is not None
            ]

    descriptors = []
    for raw_token in raw_value.split(","):
        raw_token = raw_token.strip()
        if not raw_token:
            continue

        material_token, separator, library_token = raw_token.partition("|")
        descriptor = normalize_overlay_recent_material_descriptor({
            "name": decode_overlay_recent_material_component(material_token),
            "library_filepath": (
                decode_overlay_recent_material_component(library_token)
                if separator
                else ""
            ),
        })
        if descriptor is not None:
            descriptors.append(descriptor)

    return descriptors


def get_overlay_recent_material_descriptors(scene):
    if scene is None:
        return []

    try:
        raw_value = scene.get(OVERLAY_RECENT_MATERIALS_SCENE_PROPERTY, "")
    except Exception:
        raw_value = ""

    if not raw_value and hasattr(scene, "bammm_recent_material_keys"):
        try:
            raw_value = scene.bammm_recent_material_keys
        except Exception:
            raw_value = ""

    descriptors = []
    seen_keys = set()
    for item in parse_overlay_recent_materials_string(raw_value):
        descriptor = normalize_overlay_recent_material_descriptor(item)
        descriptor_key = get_overlay_recent_material_key_from_descriptor(descriptor)
        if descriptor is None or descriptor_key in seen_keys:
            continue
        seen_keys.add(descriptor_key)
        descriptors.append(descriptor)

    return descriptors


def save_overlay_recent_material_descriptors(scene, descriptors):
    if scene is None:
        return False

    normalized_descriptors = []
    seen_keys = set()
    for item in descriptors:
        descriptor = normalize_overlay_recent_material_descriptor(item)
        descriptor_key = get_overlay_recent_material_key_from_descriptor(descriptor)
        if descriptor is None or descriptor_key in seen_keys:
            continue
        seen_keys.add(descriptor_key)
        normalized_descriptors.append(descriptor)
        if len(normalized_descriptors) >= OVERLAY_RECENT_MATERIALS_HISTORY_LIMIT:
            break

    try:
        serialized_value = serialize_overlay_recent_material_descriptors(normalized_descriptors)
        if serialized_value:
            scene[OVERLAY_RECENT_MATERIALS_SCENE_PROPERTY] = serialized_value
            try:
                scene.id_properties_ui(OVERLAY_RECENT_MATERIALS_SCENE_PROPERTY).update(
                    description="BAM MatDeck recent material history",
                )
            except Exception:
                pass
        elif OVERLAY_RECENT_MATERIALS_SCENE_PROPERTY in scene:
            del scene[OVERLAY_RECENT_MATERIALS_SCENE_PROPERTY]
    except Exception:
        return False

    return True


def remember_overlay_recent_material(context, material):
    scene = getattr(context, "scene", None) if context is not None else None
    descriptor = get_overlay_material_recent_descriptor(material)
    descriptor_key = get_overlay_recent_material_key_from_descriptor(descriptor)
    if scene is None or descriptor is None or descriptor_key is None:
        return False

    if getattr(material, "name", "") == "Dots Stroke":
        return False

    descriptors = get_overlay_recent_material_descriptors(scene)
    next_descriptors = [descriptor]
    next_descriptors.extend(
        item
        for item in descriptors
        if get_overlay_recent_material_key_from_descriptor(item) != descriptor_key
    )
    return save_overlay_recent_material_descriptors(scene, next_descriptors)


def get_overlay_recent_materials(context, filtered_materials):
    scene = getattr(context, "scene", None) if context is not None else None
    if scene is None or not is_overlay_recent_materials_enabled(context):
        return []

    source_lookup = {}
    for material_index, material in filtered_materials:
        material_key = get_overlay_material_filter_key(material)
        if material_key is not None and material_key not in source_lookup:
            source_lookup[material_key] = (material_index, material)

    recent_materials = []
    for descriptor in get_overlay_recent_material_descriptors(scene):
        descriptor = normalize_overlay_recent_material_descriptor(descriptor)
        if descriptor is None:
            continue
        material_key = (descriptor["name"], descriptor["library_filepath"])
        material_item = source_lookup.get(material_key)
        if material_item is None:
            continue
        recent_materials.append(material_item)
        if len(recent_materials) >= get_overlay_recent_materials_count(context):
            break

    return recent_materials


def delete_overlay_material_texture_data(material):
    if material is None or not getattr(material, "use_nodes", False):
        return 0

    node_tree = getattr(material, "node_tree", None)
    nodes = getattr(node_tree, "nodes", ()) if node_tree is not None else ()
    images = []
    seen_images = set()
    for node in nodes:
        if getattr(node, "type", None) != 'TEX_IMAGE':
            continue

        image = getattr(node, "image", None)
        if image is None:
            continue

        try:
            image_key = image.as_pointer()
        except Exception:
            image_key = id(image)
        if image_key in seen_images:
            continue

        seen_images.add(image_key)
        images.append(image)

    removed_count = 0
    for image in images:
        try:
            bpy.data.images.remove(image, do_unlink=True)
            removed_count += 1
        except Exception as exc:
            print(f"[BAM] Failed to remove texture data from overlay delete: {exc}")

    return removed_count


def remove_overlay_material_from_recent_history(context, material_recent_key):
    scene = getattr(context, "scene", None) if context is not None else None
    if scene is None or material_recent_key is None:
        return

    descriptors = [
        descriptor
        for descriptor in get_overlay_recent_material_descriptors(scene)
        if get_overlay_recent_material_key_from_descriptor(descriptor) != material_recent_key
    ]
    save_overlay_recent_material_descriptors(scene, descriptors)


def delete_overlay_material(context, material, delete_textures=True):
    if material is None:
        return False, "Material not found."

    if getattr(material, "library", None) is not None:
        return False, "Linked materials cannot be deleted from the current file."

    scene = getattr(context, "scene", None) if context is not None else None
    material_name = getattr(material, "name", "")
    material_recent_key = get_overlay_material_recent_key(material)
    material_cache_key = get_overlay_preview_cache_key(material)

    removed_textures = 0
    if delete_textures:
        removed_textures = delete_overlay_material_texture_data(material)

    try:
        bpy.data.materials.remove(material)
    except Exception as exc:
        return False, str(exc)

    overlay_preview_cache.pop(material_cache_key, None)
    remove_overlay_material_from_recent_history(context, material_recent_key)
    if scene is not None and hasattr(scene, "materials_index"):
        scene.materials_index = min(max(0, scene.materials_index), max(0, len(bpy.data.materials) - 1))

    redraw_material_manager_areas(context)
    if delete_textures:
        return True, f"Deleted material '{material_name}' and {removed_textures} texture data-block(s)."
    return True, f"Deleted material '{material_name}'."


def iter_overlay_selected_material_source_objects(context):
    selected_objects = getattr(context, "selected_objects", ()) if context is not None else ()
    seen_objects = set()

    def get_object_key(obj):
        try:
            return obj.as_pointer()
        except Exception:
            return id(obj)

    def visit_object(obj):
        if obj is None:
            return

        object_key = get_object_key(obj)
        if object_key in seen_objects:
            return
        seen_objects.add(object_key)

        yield obj

        instance_collection = getattr(obj, "instance_collection", None)
        if instance_collection is not None:
            for instance_object in getattr(instance_collection, "objects", ()):
                yield from visit_object(instance_object)

        for child in getattr(obj, "children", ()):
            yield from visit_object(child)

    for selected_object in selected_objects or ():
        yield from visit_object(selected_object)


def get_selected_material_filter_keys(context):
    material_keys = set()

    for obj in iter_overlay_selected_material_source_objects(context):
        for slot in getattr(obj, "material_slots", ()):
            material_key = get_overlay_material_filter_key(getattr(slot, "material", None))
            if material_key is not None:
                material_keys.add(material_key)

    return material_keys


def get_selected_material_names(context):
    return {
        material_name
        for material_name, _library_filepath in get_selected_material_filter_keys(context)
    }


def get_material_preview_icon_id(material):
    # Reuse Blender's preview cache before introducing custom offscreen renders.
    icon_id = 0

    try:
        material.preview_ensure()
        if material.preview:
            icon_id = material.preview.icon_id
    except Exception:
        icon_id = 0

    if not icon_id:
        try:
            icon_id = bpy.types.UILayout.icon(material)
        except Exception:
            icon_id = 0

    return icon_id


def get_thumbnail_browser_materials(context):
    scene = context.scene
    indexed_materials = [
        (index, material)
        for index, material in enumerate(bpy.data.materials)
        if material.name != "Dots Stroke"
    ]
    search_term = scene.bammm_thumbnail_search.strip().lower()

    if scene.bammm_thumbnail_selected_only:
        selected_keys = get_selected_material_filter_keys(context)
        indexed_materials = [
            (index, material)
            for index, material in indexed_materials
            if get_overlay_material_filter_key(material) in selected_keys
        ]

    if search_term:
        indexed_materials = [
            (index, material)
            for index, material in indexed_materials
            if search_term in material.name.lower()
        ]

    if scene.bammm_thumbnail_sort_alpha:
        indexed_materials.sort(key=lambda item: item[1].name.lower())

    if scene.bammm_thumbnail_sort_reverse:
        indexed_materials.reverse()

    return indexed_materials


def get_total_thumbnail_browser_material_count():
    return sum(1 for material in bpy.data.materials if material.name != "Dots Stroke")


def get_thumbnail_browser_display_index_map():
    display_index_map = {}
    for display_index, material in enumerate(
        (material for material in bpy.data.materials if material.name != "Dots Stroke"),
        start=1,
    ):
        try:
            display_index_map[material.as_pointer()] = display_index
        except Exception:
            display_index_map[id(material)] = display_index
    return display_index_map


def get_thumbnail_browser_scroll_step(context):
    scene = context.scene
    if not scene.bammm_show_thumbnail_browser:
        return 0.0

    filtered_materials = get_thumbnail_browser_materials(context)
    if not filtered_materials:
        return 0.0

    metrics = get_thumbnail_browser_metrics(context, filtered_materials)
    max_first_row = metrics["max_first_row"]

    if max_first_row <= 0:
        return 0.0

    return 1.0 / max_first_row


def truncate_thumbnail_label(material_name, thumbnail_size):
    max_chars = max(6, int((thumbnail_size + 12) / 7))
    if len(material_name) <= max_chars:
        return material_name
    return material_name[:max_chars - 3] + "..."


def truncate_text_to_width(font_id, text, max_width, size):
    if max_width <= 8.0:
        return "..."

    if get_text_size(font_id, text, size)[0] <= max_width:
        return text

    ellipsis = "..."
    if get_text_size(font_id, ellipsis, size)[0] >= max_width:
        return ellipsis

    low = 0
    high = len(text)
    while low < high:
        mid = (low + high + 1) // 2
        candidate = text[:mid] + ellipsis
        if get_text_size(font_id, candidate, size)[0] <= max_width:
            low = mid
        else:
            high = mid - 1

    return text[:low] + ellipsis


def draw_material_thumbnail_browser(layout, context):
    global thumbnail_browser_region_width
    scene = context.scene
    thumbnail_browser_region_width = max(220, getattr(context.region, "width", thumbnail_browser_region_width))
    browser_box = layout.box()

    header = browser_box.row(align=True)
    header.prop(
        scene,
        "bammm_show_thumbnail_browser",
        icon="TRIA_DOWN" if scene.bammm_show_thumbnail_browser else "TRIA_RIGHT",
        icon_only=True,
        emboss=False,
    )
    header.label(text="MatDeck")
    header.label(text=f"[{len(bpy.data.materials)}]")

    if not scene.bammm_show_thumbnail_browser:
        return

    content = browser_box.column(align=True)

    size_row = content.row(align=True)
    size_row.prop(scene, "bammm_thumbnail_size", text="Thumbnail Size", slider=True)

    filtered_materials = get_thumbnail_browser_materials(context)
    visible_start = 0
    visible_end = 0

    if filtered_materials:
        metrics = get_thumbnail_browser_metrics(context, filtered_materials)
        thumbnail_size = metrics["thumbnail_size"]
        preview_scale = metrics["preview_scale"]
        cell_units = metrics["cell_units"]
        estimated_columns = metrics["estimated_columns"]
        visible_rows = metrics["visible_rows"]
        total_rows = metrics["total_rows"]
        max_first_row = metrics["max_first_row"]
        first_row = int(round(scene.bammm_thumbnail_scroll * max_first_row)) if max_first_row else 0
        start_index = first_row * estimated_columns
        end_index = start_index + (visible_rows * estimated_columns)
        visible_materials = filtered_materials[start_index:end_index]
        visible_start = start_index + 1
        visible_end = min(len(filtered_materials), end_index)

        browser_row = content.row(align=False)
        grid_col = browser_row.column(align=True)

        grid = grid_col.grid_flow(
            row_major=True,
            columns=estimated_columns,
            even_columns=True,
            even_rows=False,
            align=False,
        )

        for material_index, material in visible_materials:
            is_active = material_index == scene.materials_index
            card = grid.box()
            card.ui_units_x = cell_units

            preview_col = card.column(align=True)
            preview_col.alignment = 'CENTER'

            icon_id = get_material_preview_icon_id(material)
            if icon_id:
                preview_col.template_icon(icon_value=icon_id, scale=preview_scale)
            else:
                fallback = preview_col.row()
                fallback.alignment = 'CENTER'
                fallback.label(text="", icon='MATERIAL')

            label_row = card.row(align=True)
            label_row.ui_units_x = cell_units
            select_op = label_row.operator(
                "material.select_material_thumbnail",
                text=truncate_thumbnail_label(material.name, thumbnail_size),
                emboss=True,
                depress=is_active,
            )
            select_op.mat_name = material.name
            select_op.mat_index = material_index

        if max_first_row > 0:
            scroll_col = browser_row.column(align=True)
            scroll_col.scale_x = 0.75
            scroll_up = scroll_col.row(align=True)
            scroll_up.operator_context = 'EXEC_DEFAULT'
            scroll_up.operator("bam.thumbnail_scroll_step", text="", icon='TRIA_UP', emboss=True).direction = -1

            track_slots = max(5, min(12, total_rows))
            thumb_index = int(round(scene.bammm_thumbnail_scroll * (track_slots - 1))) if track_slots > 1 else 0
            scroll_track = scroll_col.column(align=True)
            scroll_track.scale_y = 1.0

            for slot_index in range(track_slots):
                slot_position = slot_index / (track_slots - 1) if track_slots > 1 else 0.0
                slot_row = scroll_track.row(align=True)
                if slot_index == thumb_index:
                    slot_row.operator_context = 'EXEC_DEFAULT'
                    slot_op = slot_row.operator(
                        "bam.thumbnail_browser_grip_marker",
                        text="",
                        icon='GRIP_V',
                        emboss=True,
                    )
                    slot_op.grip_id = 'scroll'
                    slot_op.track_slots = track_slots
                else:
                    slot_row.operator_context = 'EXEC_DEFAULT'
                    slot_op = slot_row.operator(
                        "bam.thumbnail_scroll_set",
                        text="",
                        icon='DOT',
                        emboss=False,
                    )
                    slot_op.position = slot_position

            scroll_down = scroll_col.row(align=True)
            scroll_down.operator_context = 'EXEC_DEFAULT'
            scroll_down.operator("bam.thumbnail_scroll_step", text="", icon='TRIA_DOWN', emboss=True).direction = 1
    else:
        content.label(text="No materials match the current filter.", icon='INFO')

    footer_row = content.row(align=True)
    if filtered_materials:
        footer_row.label(text=f"Visible: {visible_start}-{visible_end} / {len(filtered_materials)}")
    else:
        footer_row.label(text="Visible: 0 / 0")
    if scene.bammm_thumbnail_selected_only:
        footer_row.label(text="Selected Only")
    footer_row.prop(
        scene,
        "bammm_thumbnail_show_filters",
        text="",
        icon='FILTER',
        emboss=False,
        toggle=True,
    )

    if scene.bammm_thumbnail_show_filters:
        filter_row = content.row(align=True)
        filter_row.prop(scene, "bammm_thumbnail_search", text="", icon='VIEWZOOM')
        filter_row.prop(
            scene,
            "bammm_thumbnail_selected_only",
            text="",
            icon='RESTRICT_SELECT_OFF',
            toggle=True,
        )
        filter_row.prop(
            scene,
            "bammm_thumbnail_sort_alpha",
            text="",
            icon='SORTALPHA',
            toggle=True,
        )
        filter_row.prop(
            scene,
            "bammm_thumbnail_sort_reverse",
            text="",
            icon='SORT_DESC' if scene.bammm_thumbnail_sort_reverse else 'SORT_ASC',
            toggle=True,
        )

    grip_row = content.row()
    grip_row.operator_context = 'EXEC_DEFAULT'
    grip_row.alignment = 'CENTER'
    grip_op = grip_row.operator("bam.thumbnail_browser_grip_marker", text="", icon='GRIP', emboss=True)
    grip_op.grip_id = 'resize'


def draw_material_thumbnail_browser_window(layout, context):
    scene = context.scene
    filtered_materials = get_thumbnail_browser_materials(context)
    metrics = get_thumbnail_browser_metrics(context, filtered_materials)
    thumbnail_size = metrics["thumbnail_size"]
    preview_scale = metrics["preview_scale"]
    cell_units = metrics["cell_units"]
    estimated_columns = metrics["estimated_columns"]

    header_row = layout.row(align=True)
    header_row.label(text=f"MatDeck [{len(filtered_materials)} / {len(bpy.data.materials)}]", icon='MATERIAL')
    header_row.label(text="Locked Window", icon='PINNED')
    header_row.operator("bam.close_material_browser_window", text="", icon='PANEL_CLOSE', emboss=False)

    controls_row = layout.row(align=True)
    controls_row.prop(scene, "bammm_thumbnail_size", text="Thumbnail Size", slider=True)
    controls_row.prop(
        scene,
        "bammm_thumbnail_show_filters",
        text="",
        icon='FILTER',
        emboss=False,
        toggle=True,
    )

    if scene.bammm_thumbnail_show_filters:
        filter_row = layout.row(align=True)
        filter_row.prop(scene, "bammm_thumbnail_search", text="", icon='VIEWZOOM')
        filter_row.prop(
            scene,
            "bammm_thumbnail_selected_only",
            text="",
            icon='RESTRICT_SELECT_OFF',
            toggle=True,
        )
        filter_row.prop(
            scene,
            "bammm_thumbnail_sort_alpha",
            text="",
            icon='SORTALPHA',
            toggle=True,
        )
        filter_row.prop(
            scene,
            "bammm_thumbnail_sort_reverse",
            text="",
            icon='SORT_DESC' if scene.bammm_thumbnail_sort_reverse else 'SORT_ASC',
            toggle=True,
        )

    if not filtered_materials:
        layout.label(text="No materials match the current filter.", icon='INFO')
        return

    grid = layout.grid_flow(
        row_major=True,
        columns=estimated_columns,
        even_columns=True,
        even_rows=False,
        align=False,
    )

    for material_index, material in filtered_materials:
        is_active = material_index == scene.materials_index
        card = grid.box()
        card.ui_units_x = cell_units

        preview_col = card.column(align=True)
        preview_col.alignment = 'CENTER'

        icon_id = get_material_preview_icon_id(material)
        if icon_id:
            preview_col.template_icon(icon_value=icon_id, scale=preview_scale)
        else:
            fallback = preview_col.row()
            fallback.alignment = 'CENTER'
            fallback.label(text="", icon='MATERIAL')

        label_row = card.row(align=True)
        label_row.ui_units_x = cell_units
        select_op = label_row.operator(
            "material.select_material_thumbnail",
            text=truncate_thumbnail_label(material.name, thumbnail_size),
            emboss=True,
            depress=is_active,
        )
        select_op.mat_name = material.name
        select_op.mat_index = material_index


class BAMMM_OT_SelectMaterialThumbnail(bpy.types.Operator):
    bl_idname = "material.select_material_thumbnail"
    bl_label = "Select Material Thumbnail"
    bl_description = "Make this material active in the custom thumbnail browser"

    mat_name: bpy.props.StringProperty()
    mat_index: bpy.props.IntProperty()

    @classmethod
    def description(cls, context, properties):
        material_name = getattr(properties, "mat_name", "")
        if material_name:
            return f"Select material '{material_name}'"
        return cls.bl_description

    def execute(self, context):
        if 0 <= self.mat_index < len(bpy.data.materials):
            material = bpy.data.materials[self.mat_index]
            if material.name == self.mat_name:
                context.scene.materials_index = self.mat_index
                return {'FINISHED'}

        fallback_index = bpy.data.materials.find(self.mat_name)
        if fallback_index != -1:
            context.scene.materials_index = fallback_index
            return {'FINISHED'}

        self.report({'WARNING'}, "Material not found.")
        return {'CANCELLED'}


class BAMMM_OT_ToggleMaterialBrowserOverlay(bpy.types.Operator):
    bl_idname = "bam.toggle_material_browser_overlay"
    bl_label = "MatDeck"
    bl_description = "Open or close MatDeck as a floating viewport window"

    ensure_open: bpy.props.BoolProperty(
        default=False,
        options={'HIDDEN', 'SKIP_SAVE'},
    )

    @classmethod
    def poll(cls, context):
        return (
            context is not None
            and getattr(context, "area", None) is not None
            and getattr(context.area, "type", None) == 'VIEW_3D'
        )

    def _open_overlay(self, context):
        material_browser_overlay.start(context)
        if not material_browser_overlay.active:
            self.report({'WARNING'}, "Unable to attach MatDeck to this viewport.")
            return {'CANCELLED'}
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        if self.ensure_open:
            if material_browser_overlay.active:
                return {'FINISHED'}
            return self._open_overlay(context)

        if material_browser_overlay.active and material_browser_overlay.is_context_match(context):
            material_browser_overlay.stop(context)
            return {'FINISHED'}

        if material_browser_overlay.active:
            material_browser_overlay.stop(context)

        return self._open_overlay(context)

    def invoke(self, context, event):
        if self.ensure_open:
            return self.execute(context)

        if material_browser_overlay.active and material_browser_overlay.is_context_match(context):
            material_browser_overlay.stop(context)
            return {'FINISHED'}

        if material_browser_overlay.active:
            material_browser_overlay.stop(context)
        return self._open_overlay(context)

    def modal(self, context, event):
        if not material_browser_overlay.active:
            return {'FINISHED'}

        if hasattr(event, "mouse_x") and hasattr(event, "mouse_y"):
            if material_browser_overlay.sync_hover_from_event(event):
                if getattr(event, "type", None) in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE', 'LEFTMOUSE', 'RIGHTMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
                    material_browser_overlay.tag_redraw()

        target_window, target_area, target_region = material_browser_overlay.resolve_target_region(
            context=context,
            allow_rebind=True,
        )
        if target_area is None or target_region is None:
            return {'PASS_THROUGH'}

        event_context = context
        if not material_browser_overlay.is_context_match(context, allow_rebind=True):
            try:
                with context.temp_override(window=target_window, area=target_area, region=target_region):
                    event_context = bpy.context
                    result = material_browser_overlay.handle_event(event_context, event)
            except Exception:
                return {'PASS_THROUGH'}
        else:
            result = material_browser_overlay.handle_event(event_context, event)

        if result == 'CLOSE':
            material_browser_overlay.stop(event_context)
            return {'FINISHED'}
        if result == 'CONSUMED':
            return {'RUNNING_MODAL'}
        return {'PASS_THROUGH'}


class BAMMM_OT_OpenMaterialBrowserWindow(bpy.types.Operator):
    bl_idname = "bam.open_material_browser_window"
    bl_label = "Open MatDeck Window"
    bl_description = "Open MatDeck in a separate resizable Blender window"

    def execute(self, context):
        if context.area is None or context.area.type != 'VIEW_3D':
            self.report({'WARNING'}, "Open the browser window from a 3D View sidebar.")
            return {'CANCELLED'}

        wm = context.window_manager
        existing_window = get_browser_window(wm)
        if existing_window is not None:
            self.report({'INFO'}, "[BAM] MatDeck window is already open.")
            return {'FINISHED'}

        existing_ids = {str(window.as_pointer()) for window in wm.windows}

        try:
            bpy.ops.screen.area_dupli('INVOKE_DEFAULT')
        except Exception as exc:
            self.report({'ERROR'}, f"Failed to open browser window: {exc}")
            return {'CANCELLED'}

        attempts = {'count': 0}

        def capture_browser_window():
            current_wm = bpy.context.window_manager
            current_windows = {str(window.as_pointer()): window for window in current_wm.windows}
            new_ids = [window_id for window_id in current_windows if window_id not in existing_ids]

            if not new_ids:
                attempts['count'] += 1
                if attempts['count'] < 20:
                    return 0.1
                print("[BAM] Failed to capture the new MatDeck window.")
                return None

            browser_window_id = new_ids[-1]
            current_wm.bammm_browser_window_pointer = browser_window_id
            configure_browser_window(current_windows[browser_window_id])
            redraw_material_manager_areas(bpy.context)
            return None

        bpy.app.timers.register(capture_browser_window, first_interval=0.1)
        return {'FINISHED'}


class BAMMM_OT_CloseMaterialBrowserWindow(bpy.types.Operator):
    bl_idname = "bam.close_material_browser_window"
    bl_label = "Close MatDeck Window"
    bl_description = "Close the locked MatDeck window"

    @classmethod
    def poll(cls, context):
        return is_browser_window_context(context)

    def execute(self, context):
        clear_browser_window_pointer(context.window_manager)
        bpy.ops.wm.window_close()
        return {'FINISHED'}


class BAMMM_OT_OverlayAssignMaterialToSelected(bpy.types.Operator):
    bl_idname = "bam.overlay_assign_material_to_selected"
    bl_label = "Assign material to selected"
    bl_description = "Assign material to selected"
    bl_options = {'INTERNAL', 'UNDO'}

    mat_name: bpy.props.StringProperty(name="Material Name", default="")

    def execute(self, context):
        if not self.mat_name:
            return {'CANCELLED'}

        material = bpy.data.materials.get(self.mat_name)
        if material is not None:
            remember_overlay_recent_material(context, material)

        try:
            result = bpy.ops.material.assign_to_selected('EXEC_DEFAULT', mat_name=self.mat_name)
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}

        if isinstance(result, set):
            return result
        return {'FINISHED'}


class BAMMM_OT_OverlayReplaceMaterial(bpy.types.Operator):
    bl_idname = "bam.overlay_replace_material"
    bl_label = "Replace Material"
    bl_description = (
        "Replace this material with another material\n"
        "Hold Shift for replace only on selected objects"
    )
    bl_options = {'INTERNAL', 'UNDO'}

    mat_name: bpy.props.StringProperty(name="Material Name", default="")
    selected_only: bpy.props.BoolProperty(default=False)

    def _invoke_replace_material(self):
        if not self.mat_name:
            return {'CANCELLED'}

        material = bpy.data.materials.get(self.mat_name)
        if material is not None:
            remember_overlay_recent_material(bpy.context, material)

        try:
            result = bpy.ops.material.replace_material(
                'INVOKE_DEFAULT',
                mat_name=self.mat_name,
                selected_only=self.selected_only,
            )
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}

        if isinstance(result, set):
            return result
        return {'FINISHED'}

    def invoke(self, context, event):
        self.selected_only = bool(getattr(event, "shift", False))
        return self._invoke_replace_material()

    def execute(self, context):
        return self._invoke_replace_material()


class BAMMM_OT_OverlayRenameMaterial(bpy.types.Operator):
    bl_idname = "bam.overlay_rename_material"
    bl_label = "Rename Material"
    bl_description = "Rename this material"
    bl_options = {'INTERNAL', 'UNDO'}

    mat_name: bpy.props.StringProperty(name="Material Name", default="")
    library_filepath: bpy.props.StringProperty(name="Library Filepath", default="")
    new_name: bpy.props.StringProperty(name="New Name", default="")

    def _find_material(self):
        if not self.mat_name:
            return None
        return find_overlay_preview_material_for_item({
            "material_name": self.mat_name,
            "library_filepath": self.library_filepath,
        })

    def invoke(self, context, event):
        material = self._find_material()
        if material is None:
            self.report({'WARNING'}, "Material not found.")
            return {'CANCELLED'}

        if getattr(material, "library", None) is not None:
            self.report({'WARNING'}, "Linked materials cannot be renamed from the current file.")
            return {'CANCELLED'}

        self.new_name = material.name
        return context.window_manager.invoke_props_dialog(self, width=300)

    def execute(self, context):
        material = self._find_material()
        if material is None:
            self.report({'WARNING'}, "Material not found.")
            return {'CANCELLED'}

        if getattr(material, "library", None) is not None:
            self.report({'WARNING'}, "Linked materials cannot be renamed from the current file.")
            return {'CANCELLED'}

        new_name = self.new_name.strip()
        if not new_name:
            self.report({'WARNING'}, "Material name cannot be empty.")
            return {'CANCELLED'}

        if new_name == material.name:
            return {'FINISHED'}

        material.name = new_name
        clear_overlay_preview_cache()
        remember_overlay_recent_material(context, material)
        redraw_material_manager_areas(context)
        self.report({'INFO'}, f"Renamed material to '{material.name}'.")
        return {'FINISHED'}

    def draw(self, context):
        self.layout.prop(self, "new_name", text="Name")


class BAMMM_OT_OverlayDeleteMaterial(bpy.types.Operator):
    bl_idname = "bam.overlay_delete_material"
    bl_label = "Delete Material + Textures Data"
    bl_description = "Delete this material and its texture data. Shift+LMB deletes only the material."
    bl_options = {'INTERNAL', 'UNDO'}

    mat_name: bpy.props.StringProperty(name="Material Name", default="")
    library_filepath: bpy.props.StringProperty(name="Library Filepath", default="")
    delete_textures: bpy.props.BoolProperty(default=True)

    def _delete_material(self, context):
        if not self.mat_name:
            return {'CANCELLED'}

        material = find_overlay_preview_material_for_item({
            "material_name": self.mat_name,
            "library_filepath": self.library_filepath,
        })
        if material is None:
            self.report({'WARNING'}, "Material not found.")
            return {'CANCELLED'}

        success, message = delete_overlay_material(context, material, delete_textures=self.delete_textures)
        if not success:
            self.report({'WARNING'}, message)
            return {'CANCELLED'}

        self.report({'INFO'}, message)
        return {'FINISHED'}

    def invoke(self, context, event):
        self.delete_textures = not getattr(event, "shift", False)
        return self._delete_material(context)

    def execute(self, context):
        return self._delete_material(context)


class BAMMM_OT_OverlayRefreshMaterialPreview(bpy.types.Operator):
    bl_idname = "bam.overlay_refresh_material_preview"
    bl_label = "Refresh Thumbnail"
    bl_description = "Refresh this material thumbnail in MatDeck"
    bl_options = {'INTERNAL'}

    mat_name: bpy.props.StringProperty(name="Material Name", default="")
    library_filepath: bpy.props.StringProperty(name="Library Filepath", default="")

    def execute(self, context):
        if not self.mat_name:
            return {'CANCELLED'}

        material = find_overlay_preview_material_for_item({
            "material_name": self.mat_name,
            "library_filepath": self.library_filepath,
        })
        if material is None:
            self.report({'WARNING'}, "Material not found.")
            return {'CANCELLED'}

        if refresh_overlay_material_preview(material, prioritize=True):
            return {'FINISHED'}

        self.report({'WARNING'}, "Unable to queue thumbnail refresh.")
        return {'CANCELLED'}


class BAMMM_OT_OverlayRefreshAllMaterialPreviews(bpy.types.Operator):
    bl_idname = "bam.overlay_refresh_all_material_previews"
    bl_label = "Refresh thumbnails for all materials"
    bl_description = "Refresh thumbnails for all materials in MatDeck"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        queued_count, material_count = refresh_overlay_all_material_previews(context, prioritize=True)
        if material_count <= 0:
            self.report({'WARNING'}, "No materials found.")
            return {'CANCELLED'}

        self.report({'INFO'}, f"Queued thumbnail refresh for {queued_count} of {material_count} materials.")
        return {'FINISHED'}


class BAMMM_PT_MaterialBrowserWindow(bpy.types.Panel):
    bl_label = "MatDeck"
    bl_idname = "BAMMM_PT_MaterialBrowserWindow"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'scene'

    @classmethod
    def poll(cls, context):
        return is_browser_window_context(context)

    def draw(self, context):
        draw_material_thumbnail_browser_window(self.layout, context)


class BAMMM_OT_ThumbnailScrollStep(bpy.types.Operator):
    bl_idname = "bam.thumbnail_scroll_step"
    bl_label = "Scroll MatDeck"
    bl_description = "Scroll MatDeck up or down"

    direction: bpy.props.IntProperty(default=1)

    @classmethod
    def poll(cls, context):
        return (
            context is not None
            and context.scene is not None
            and getattr(context.scene, "bammm_show_thumbnail_browser", False)
        )

    def invoke(self, context, event):
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and not is_event_over_view3d_ui_region(context, event):
            return {'PASS_THROUGH'}
        if get_thumbnail_browser_scroll_step(context) <= 0.0:
            return {'PASS_THROUGH'}
        return self.execute(context)

    def execute(self, context):
        scene = context.scene
        step = get_thumbnail_browser_scroll_step(context)
        if step <= 0.0:
            return {'CANCELLED'}

        set_thumbnail_browser_scroll(scene, scene.bammm_thumbnail_scroll + (self.direction * step))
        redraw_material_manager_areas(context)
        return {'FINISHED'}


class BAMMM_OT_ThumbnailScrollSet(bpy.types.Operator):
    bl_idname = "bam.thumbnail_scroll_set"
    bl_label = "Set MatDeck Scroll"
    bl_description = "Set scroll position in MatDeck"

    position: bpy.props.FloatProperty(default=0.0, min=0.0, max=1.0)

    @classmethod
    def poll(cls, context):
        return (
            context is not None
            and context.scene is not None
            and getattr(context.scene, "bammm_show_thumbnail_browser", False)
        )

    def execute(self, context):
        set_thumbnail_browser_scroll(context.scene, self.position)
        redraw_material_manager_areas(context)
        return {'FINISHED'}


class BAMMM_OT_ThumbnailBrowserGripMarker(bpy.types.Operator):
    bl_idname = "bam.thumbnail_browser_grip_marker"
    bl_label = "MatDeck Grip"
    bl_description = "Grip marker for MatDeck"
    bl_options = {'INTERNAL', 'DEPENDS_ON_CURSOR'}
    bl_cursor_pending = 'MOVE_Y'

    grip_id: bpy.props.StringProperty(default="")
    track_slots: bpy.props.IntProperty(default=5, min=1, max=24)

    @classmethod
    def description(cls, context, properties):
        grip_id = getattr(properties, "grip_id", "")
        if grip_id == 'scroll':
            return "Drag the scrollbar thumb vertically"
        if grip_id == 'resize':
            return "Drag the bottom grip vertically to resize MatDeck"
        return cls.bl_description

    def execute(self, context):
        invoke_legacy_grip_operator(context, self.grip_id, self.track_slots)
        return {'FINISHED'}


class BAMMM_OT_ThumbnailGripClickDrag(bpy.types.Operator):
    bl_idname = "bam.thumbnail_grip_click_drag"
    bl_label = "Thumbnail Grip Click Drag"
    bl_description = "Start immediate drag for MatDeck grips"
    bl_options = {'BLOCKING', 'GRAB_CURSOR_Y', 'DEPENDS_ON_CURSOR', 'INTERNAL'}
    bl_cursor_pending = 'MOVE_Y'

    grip_id: bpy.props.StringProperty(default="")
    track_slots: bpy.props.IntProperty(default=5, min=1, max=24)

    _start_mouse_y = 0
    _start_scroll = 0.0
    _start_height = 0

    @classmethod
    def poll(cls, context):
        return (
            context is not None
            and context.scene is not None
            and getattr(context.scene, "bammm_show_thumbnail_browser", False)
        )

    def invoke(self, context, event):
        if not is_event_over_view3d_ui_region(context, event):
            return {'PASS_THROUGH'}

        grip_id = get_button_operator_property(context, "grip_id", "")
        if grip_id not in {'scroll', 'resize'}:
            return {'PASS_THROUGH'}

        self.grip_id = grip_id
        self.track_slots = max(1, int(get_button_operator_property(context, "track_slots", self.track_slots)))
        self._start_mouse_y = event.mouse_y
        self._start_scroll = context.scene.bammm_thumbnail_scroll
        self._start_height = context.scene.bammm_thumbnail_browser_height

        if self.grip_id == 'scroll' and get_thumbnail_browser_scroll_step(context) <= 0.0:
            return {'PASS_THROUGH'}

        self.options.use_cursor_region = True
        set_modal_cursor(context, 'MOVE_Y')
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        scene = context.scene

        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            delta = self._start_mouse_y - event.mouse_y

            if self.grip_id == 'scroll':
                drag_pixels = max(72.0, self.track_slots * 18.0)
                set_thumbnail_browser_scroll(scene, self._start_scroll + (delta / drag_pixels))
            elif self.grip_id == 'resize':
                row_delta = int(round(delta / 54.0))
                set_thumbnail_browser_height(scene, self._start_height + row_delta)

            redraw_material_manager_areas(context)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value in {'RELEASE', 'CLICK'}:
            restore_modal_cursor(context)
            redraw_material_manager_areas(context)
            return {'FINISHED'}

        if event.type in {'RIGHTMOUSE', 'ESC'}:
            restore_modal_cursor(context)
            set_thumbnail_browser_scroll(scene, self._start_scroll)
            set_thumbnail_browser_height(scene, self._start_height)
            redraw_material_manager_areas(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}


class BAMMM_OT_ThumbnailScrollDrag(bpy.types.Operator):
    bl_idname = "bam.thumbnail_scroll_drag"
    bl_label = "Drag Thumbnail Browser Scroll"
    bl_description = "Drag the scrollbar thumb vertically"
    bl_options = {'BLOCKING', 'GRAB_CURSOR_Y', 'DEPENDS_ON_CURSOR'}
    bl_cursor_pending = 'MOVE_Y'

    track_slots: bpy.props.IntProperty(default=5, min=1, max=24)

    _start_mouse_y = 0
    _start_scroll = 0.0
    _finish_on_release = False
    _awaiting_confirm_click = False
    _drag_started = False

    @classmethod
    def poll(cls, context):
        return (
            context is not None
            and context.scene is not None
            and getattr(context.scene, "bammm_show_thumbnail_browser", False)
        )

    def invoke(self, context, event):
        if get_thumbnail_browser_scroll_step(context) <= 0.0:
            return {'CANCELLED'}

        self._start_mouse_y = event.mouse_y
        self._start_scroll = context.scene.bammm_thumbnail_scroll
        self._finish_on_release = event.value in {'PRESS', 'CLICK_DRAG'}
        self._awaiting_confirm_click = not self._finish_on_release
        self._drag_started = False
        self.options.use_cursor_region = True
        set_modal_cursor(context, 'MOVE_Y')
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        scene = context.scene

        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            delta = self._start_mouse_y - event.mouse_y
            if abs(delta) > 1:
                self._drag_started = True

            drag_pixels = max(72.0, self.track_slots * 18.0)
            set_thumbnail_browser_scroll(scene, self._start_scroll + (delta / drag_pixels))
            redraw_material_manager_areas(context)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE':
            if self._finish_on_release:
                if event.value not in {'RELEASE', 'CLICK'}:
                    return {'RUNNING_MODAL'}
            else:
                if self._awaiting_confirm_click:
                    self._awaiting_confirm_click = False
                    return {'RUNNING_MODAL'}
                if not self._drag_started:
                    return {'RUNNING_MODAL'}
            restore_modal_cursor(context)
            redraw_material_manager_areas(context)
            return {'FINISHED'}

        if event.type in {'RIGHTMOUSE', 'ESC'}:
            restore_modal_cursor(context)
            set_thumbnail_browser_scroll(scene, self._start_scroll)
            redraw_material_manager_areas(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}


class BAMMM_OT_ResizeThumbnailBrowser(bpy.types.Operator):
    bl_idname = "bam.resize_thumbnail_browser"
    bl_label = "Resize MatDeck"
    bl_description = "Drag the bottom grip vertically to resize MatDeck"
    bl_options = {'BLOCKING', 'GRAB_CURSOR_Y', 'DEPENDS_ON_CURSOR'}
    bl_cursor_pending = 'MOVE_Y'

    _start_mouse_y = 0
    _start_height = 0
    _finish_on_release = False
    _awaiting_confirm_click = False
    _drag_started = False

    @classmethod
    def poll(cls, context):
        return (
            context is not None
            and context.scene is not None
            and getattr(context.scene, "bammm_show_thumbnail_browser", False)
        )

    def invoke(self, context, event):
        self._start_mouse_y = event.mouse_y
        self._start_height = context.scene.bammm_thumbnail_browser_height
        self._finish_on_release = event.value in {'PRESS', 'CLICK_DRAG'}
        self._awaiting_confirm_click = not self._finish_on_release
        self._drag_started = False
        self.options.use_cursor_region = True
        set_modal_cursor(context, 'MOVE_Y')
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        scene = context.scene

        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            delta = self._start_mouse_y - event.mouse_y
            if abs(delta) > 1:
                self._drag_started = True
            row_delta = int(round(delta / 54.0))
            set_thumbnail_browser_height(scene, self._start_height + row_delta)
            redraw_material_manager_areas(context)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE':
            if self._finish_on_release:
                if event.value not in {'RELEASE', 'CLICK'}:
                    return {'RUNNING_MODAL'}
            else:
                if self._awaiting_confirm_click:
                    self._awaiting_confirm_click = False
                    return {'RUNNING_MODAL'}
                if not self._drag_started:
                    return {'RUNNING_MODAL'}
            restore_modal_cursor(context)
            redraw_material_manager_areas(context)
            return {'FINISHED'}

        if event.type in {'RET', 'NUMPAD_ENTER', 'SPACE'} and event.value == 'RELEASE':
            restore_modal_cursor(context)
            redraw_material_manager_areas(context)
            return {'FINISHED'}

        if event.type in {'RIGHTMOUSE', 'ESC'}:
            restore_modal_cursor(context)
            set_thumbnail_browser_height(scene, self._start_height)
            redraw_material_manager_areas(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}


def register():
    bpy.types.WindowManager.bammm_browser_window_pointer = bpy.props.StringProperty(
        name="MatDeck Window Pointer",
        description="Internal pointer to the dedicated BAM MatDeck window",
        default=""
    )

    register_class(BAMMM_OT_SelectMaterialThumbnail)
    register_class(BAMMM_OT_ToggleMaterialBrowserOverlay)
    register_class(BAMMM_OT_OpenMaterialBrowserWindow)
    register_class(BAMMM_OT_CloseMaterialBrowserWindow)
    register_class(BAMMM_OT_OverlayAssignMaterialToSelected)
    register_class(BAMMM_OT_OverlayReplaceMaterial)
    register_class(BAMMM_OT_OverlayRenameMaterial)
    register_class(BAMMM_OT_OverlayDeleteMaterial)
    register_class(BAMMM_OT_OverlayRefreshMaterialPreview)
    register_class(BAMMM_OT_OverlayRefreshAllMaterialPreviews)
    register_class(BAMMM_PT_MaterialBrowserWindow)
    register_class(BAMMM_OT_ThumbnailScrollStep)
    register_class(BAMMM_OT_ThumbnailScrollSet)
    register_class(BAMMM_OT_ThumbnailBrowserGripMarker)
    register_class(BAMMM_OT_ThumbnailGripClickDrag)
    register_class(BAMMM_OT_ThumbnailScrollDrag)
    register_class(BAMMM_OT_ResizeThumbnailBrowser)

    bpy.types.Scene.bammm_show_thumbnail_browser = bpy.props.BoolProperty(
        name="Show MatDeck",
        description="Expand MatDeck under the main material list",
        default=False
    )
    bpy.types.Scene.bammm_thumbnail_size = bpy.props.IntProperty(
        name="Thumbnail Size",
        description="Scale of material thumbnails in the custom browser",
        default=DEFAULT_OVERLAY_THUMBNAIL_SIZE,
        min=THUMBNAIL_SIZE_MIN,
        max=THUMBNAIL_SIZE_MAX,
        update=update_custom_browser_ui
    )
    bpy.types.Scene.bammm_thumbnail_browser_height = bpy.props.IntProperty(
        name="Browser Height",
        description="How many rows are visible in MatDeck",
        default=3,
        min=1,
        max=10,
        update=update_custom_browser_ui
    )
    bpy.types.Scene.bammm_thumbnail_show_filters = bpy.props.BoolProperty(
        name="Show Browser Filters",
        description="Show or hide filter controls for MatDeck",
        default=False,
        update=update_custom_browser_ui
    )
    bpy.types.Scene.bammm_thumbnail_scroll = bpy.props.FloatProperty(
        name="Browser Scroll",
        description="Scroll position inside MatDeck",
        default=0.0,
        min=0.0,
        max=1.0,
        subtype='FACTOR',
        update=update_custom_browser_ui
    )
    bpy.types.Scene.bammm_thumbnail_scroll_x = bpy.props.FloatProperty(
        name="Browser Horizontal Scroll",
        description="Horizontal scroll position inside MatDeck",
        default=0.0,
        min=0.0,
        max=1.0,
        subtype='FACTOR',
        update=update_custom_browser_ui
    )
    bpy.types.Scene.bammm_thumbnail_search = bpy.props.StringProperty(
        name="Search Materials",
        description="Filter MatDeck by material name",
        default="",
        options={'TEXTEDIT_UPDATE'},
        update=update_custom_browser_ui
    )
    bpy.types.Scene.bammm_thumbnail_sort_alpha = bpy.props.BoolProperty(
        name="Sort Alphabetically",
        description="Sort MatDeck by material name",
        default=False,
        update=update_custom_browser_ui
    )
    bpy.types.Scene.bammm_thumbnail_sort_reverse = bpy.props.BoolProperty(
        name="Reverse Sort",
        description="Reverse MatDeck order",
        default=False,
        update=update_custom_browser_ui
    )
    bpy.types.Scene.bammm_thumbnail_selected_only = bpy.props.BoolProperty(
        name="Selected Materials Only",
        description="Show only materials assigned to selected mesh objects",
        default=False,
        update=update_custom_browser_ui
    )
    bpy.types.Scene.bammm_recent_materials_collapsed = bpy.props.BoolProperty(
        name="Recent Materials Collapsed",
        description="Collapse the recent-materials section in MatDeck",
        default=True,
        update=update_custom_browser_ui,
    )
    bpy.types.Scene.bammm_recent_material_scroll = bpy.props.FloatProperty(
        name="Recent Materials Scroll",
        description="Scroll position inside the MatDeck recent-materials section",
        default=0.0,
        min=0.0,
        max=1.0,
        subtype='FACTOR',
        update=update_custom_browser_ui,
    )

    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name='Window', space_type='EMPTY')

        kmi = km.keymap_items.new("bam.thumbnail_scroll_step", type='WHEELUPMOUSE', value='PRESS')
        kmi.properties.direction = -1
        addon_keymaps.append((km, kmi))

        kmi = km.keymap_items.new("bam.thumbnail_scroll_step", type='WHEELDOWNMOUSE', value='PRESS')
        kmi.properties.direction = 1
        addon_keymaps.append((km, kmi))

        kmi = km.keymap_items.new("bam.thumbnail_grip_click_drag", type='LEFTMOUSE', value='CLICK_DRAG')
        addon_keymaps.append((km, kmi))

        km_ui = kc.keymaps.new(name='User Interface', space_type='EMPTY')

        kmi = km_ui.keymap_items.new("bam.thumbnail_grip_click_drag", type='LEFTMOUSE', value='CLICK_DRAG')
        addon_keymaps.append((km_ui, kmi))

    sync_thumbnail_size_from_preferences(bpy.context)
    sync_overlay_preview_render_preferences_signature(mark_dirty=False)
    if is_overlay_session_visible() or is_overlay_visible_saved():
        schedule_overlay_restore(first_interval=0.15)

    if cancel_overlay_worker_on_load_pre not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(cancel_overlay_worker_on_load_pre)

    if restore_overlay_on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(restore_overlay_on_load_post)


def unregister():
    global overlay_restore_timer_registered
    global overlay_previews_ensure_timer_registered

    clear_deferred_overlay_material_preview_refresh_queue()

    for km, kmi in addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    addon_keymaps.clear()

    try:
        if bpy.app.timers.is_registered(restore_overlay_session_if_needed):
            bpy.app.timers.unregister(restore_overlay_session_if_needed)
    except Exception:
        pass
    overlay_restore_timer_registered = False

    try:
        if bpy.app.timers.is_registered(process_overlay_previews_ensure):
            bpy.app.timers.unregister(process_overlay_previews_ensure)
    except Exception:
        pass
    overlay_previews_ensure_timer_registered = False

    try:
        if cancel_overlay_worker_on_load_pre in bpy.app.handlers.load_pre:
            bpy.app.handlers.load_pre.remove(cancel_overlay_worker_on_load_pre)
    except Exception:
        pass

    try:
        if restore_overlay_on_load_post in bpy.app.handlers.load_post:
            bpy.app.handlers.load_post.remove(restore_overlay_on_load_post)
    except Exception:
        pass

    overlay_was_active = material_browser_overlay.active
    if overlay_was_active:
        save_overlay_visible(True)
        save_overlay_session_state(
            visible=True,
            collapsed=material_browser_overlay.collapsed,
            window_pointer=material_browser_overlay.window_pointer,
            area_pointer=material_browser_overlay.area_pointer,
            region_pointer=material_browser_overlay.region_pointer,
        )

    try:
        material_browser_overlay.stop(preserve_session=overlay_was_active, preserve_visibility=overlay_was_active)
    except Exception:
        pass

    unregister_class(BAMMM_OT_SelectMaterialThumbnail)
    unregister_class(BAMMM_OT_ToggleMaterialBrowserOverlay)
    unregister_class(BAMMM_OT_OpenMaterialBrowserWindow)
    unregister_class(BAMMM_OT_CloseMaterialBrowserWindow)
    unregister_class(BAMMM_OT_OverlayAssignMaterialToSelected)
    unregister_class(BAMMM_OT_OverlayReplaceMaterial)
    unregister_class(BAMMM_OT_OverlayRenameMaterial)
    unregister_class(BAMMM_OT_OverlayDeleteMaterial)
    unregister_class(BAMMM_OT_OverlayRefreshMaterialPreview)
    unregister_class(BAMMM_OT_OverlayRefreshAllMaterialPreviews)
    unregister_class(BAMMM_PT_MaterialBrowserWindow)
    unregister_class(BAMMM_OT_ThumbnailScrollStep)
    unregister_class(BAMMM_OT_ThumbnailScrollSet)
    unregister_class(BAMMM_OT_ThumbnailBrowserGripMarker)
    unregister_class(BAMMM_OT_ThumbnailGripClickDrag)
    unregister_class(BAMMM_OT_ThumbnailScrollDrag)
    unregister_class(BAMMM_OT_ResizeThumbnailBrowser)

    safe_del_window_manager_property("bammm_browser_window_pointer")

    safe_del_scene_property("bammm_show_thumbnail_browser")
    safe_del_scene_property("bammm_thumbnail_size")
    safe_del_scene_property("bammm_thumbnail_browser_height")
    safe_del_scene_property("bammm_thumbnail_show_filters")
    safe_del_scene_property("bammm_thumbnail_scroll")
    safe_del_scene_property("bammm_thumbnail_scroll_x")
    safe_del_scene_property("bammm_thumbnail_search")
    safe_del_scene_property("bammm_thumbnail_sort_alpha")
    safe_del_scene_property("bammm_thumbnail_sort_reverse")
    safe_del_scene_property("bammm_thumbnail_selected_only")
    safe_del_scene_property("bammm_recent_materials_collapsed")
    safe_del_scene_property("bammm_recent_material_scroll")
    clear_overlay_preview_cache()
    clear_matshaderball_icon_cache()
    clear_overlay_svg_icon_cache()
    clear_overlay_png_icon_cache()
