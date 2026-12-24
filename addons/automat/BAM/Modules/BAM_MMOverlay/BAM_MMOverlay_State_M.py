import bpy
import json
import os

from .BAM_MMOverlay_Constants_M import (
    DEFAULT_OVERLAY_FADE_ENABLED,
    DEFAULT_OVERLAY_HEADER_HIDDEN,
    DEFAULT_OVERLAY_LIST_MODE,
    DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_ENABLED,
    DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_SCALE,
    DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_SCALE_OVERRIDE,
    DEFAULT_OVERLAY_RECENT_MATERIALS_COUNT,
    DEFAULT_OVERLAY_RECENT_MATERIALS_ENABLED,
    DEFAULT_OVERLAY_RECT,
    DEFAULT_OVERLAY_THUMBNAIL_SIZE,
    DEFAULT_OVERLAY_VISIBLE,
    OVERLAY_PREVIEW_GENERATION_SETTLE_SECONDS,
    OVERLAY_STATE_FILENAME,
    OVERLAY_THEME_DEFAULTS,
    OVERLAY_THEME_FILENAME,
    OVERLAY_THEME_SPECS,
    OVERLAY_THEME_DIRNAME,
    THUMBNAIL_SIZE_MAX,
    THUMBNAIL_SIZE_MIN,
)


runtime_overlay_rect = list(DEFAULT_OVERLAY_RECT)
runtime_thumbnail_size = DEFAULT_OVERLAY_THUMBNAIL_SIZE
runtime_overlay_fade_enabled = DEFAULT_OVERLAY_FADE_ENABLED
runtime_overlay_list_mode = DEFAULT_OVERLAY_LIST_MODE
runtime_overlay_header_hidden = DEFAULT_OVERLAY_HEADER_HIDDEN
runtime_overlay_visible = DEFAULT_OVERLAY_VISIBLE
runtime_overlay_theme_colors = {
    property_name: tuple(default_value)
    for property_name, _label, default_value in OVERLAY_THEME_SPECS
}
overlay_theme_update_suspended = False


def is_default_overlay_rect(rect):
    return list(rect) == list(DEFAULT_OVERLAY_RECT)


def get_bam_user_config_dir():
    try:
        user_config_dir = bpy.utils.user_resource('CONFIG')
    except Exception:
        return None

    if not user_config_dir:
        return None

    bam_user_dir = os.path.join(user_config_dir, "BAM")
    try:
        os.makedirs(bam_user_dir, exist_ok=True)
    except Exception as exc:
        print(f"[BAM] Failed to prepare BAM config directory: {exc}")
        return None

    return bam_user_dir


def get_overlay_session_window_manager(context=None):
    context = context or bpy.context
    wm = getattr(context, "window_manager", None)
    if wm is not None:
        return wm

    try:
        window_managers = getattr(bpy.data, "window_managers", None)
        if window_managers:
            return window_managers[0]
    except Exception:
        pass

    return None


def save_overlay_session_state(
    context=None,
    visible=None,
    collapsed=None,
    window_pointer=None,
    area_pointer=None,
    region_pointer=None,
    visible_key="bammm_overlay_session_visible",
    collapsed_key="bammm_overlay_session_collapsed",
    window_key="bammm_overlay_session_window_pointer",
    area_key="bammm_overlay_session_area_pointer",
    region_key="bammm_overlay_session_region_pointer",
):
    wm = get_overlay_session_window_manager(context)
    if wm is None:
        return

    if visible is not None:
        wm[visible_key] = bool(visible)
        if not visible:
            wm[collapsed_key] = False

    if collapsed is not None:
        wm[collapsed_key] = bool(collapsed)

    if window_pointer is not None:
        wm[window_key] = str(window_pointer)
    if area_pointer is not None:
        wm[area_key] = str(area_pointer)
    if region_pointer is not None:
        wm[region_key] = str(region_pointer)


def is_overlay_session_visible(context=None, visible_key="bammm_overlay_session_visible"):
    wm = get_overlay_session_window_manager(context)
    if wm is None:
        return False
    return bool(wm.get(visible_key, False))


def is_overlay_session_collapsed(context=None, collapsed_key="bammm_overlay_session_collapsed"):
    wm = get_overlay_session_window_manager(context)
    if wm is None:
        return False
    return bool(wm.get(collapsed_key, False))


def find_overlay_session_target_region(
    context=None,
    window_key="bammm_overlay_session_window_pointer",
    area_key="bammm_overlay_session_area_pointer",
    region_key="bammm_overlay_session_region_pointer",
):
    wm = get_overlay_session_window_manager(context)
    if wm is None:
        return None, None, None

    window_pointer = str(wm.get(window_key, ""))
    area_pointer = str(wm.get(area_key, ""))
    region_pointer = str(wm.get(region_key, ""))

    if window_pointer and area_pointer and region_pointer:
        for window in wm.windows:
            if str(window.as_pointer()) != window_pointer:
                continue
            screen = getattr(window, "screen", None)
            if screen is None:
                continue
            for area in screen.areas:
                if area.type != 'VIEW_3D' or str(area.as_pointer()) != area_pointer:
                    continue
                for region in area.regions:
                    if region.type == 'WINDOW' and str(region.as_pointer()) == region_pointer:
                        return window, area, region

    for window in wm.windows:
        screen = getattr(window, "screen", None)
        if screen is None:
            continue
        for area in screen.areas:
            if area.type != 'VIEW_3D':
                continue
            for region in area.regions:
                if region.type == 'WINDOW':
                    return window, area, region

    return None, None, None


def get_overlay_state_file_path():
    bam_user_dir = get_bam_user_config_dir()
    if bam_user_dir is None:
        return None
    return os.path.join(bam_user_dir, OVERLAY_STATE_FILENAME)


def get_overlay_theme_dir_path():
    bam_user_dir = get_bam_user_config_dir()
    if bam_user_dir is None:
        return None

    theme_dir = os.path.join(bam_user_dir, OVERLAY_THEME_DIRNAME)
    try:
        os.makedirs(theme_dir, exist_ok=True)
    except Exception as exc:
        print(f"[BAM] Failed to prepare Material Browser themes directory: {exc}")
        return None

    return theme_dir


def get_overlay_theme_file_path():
    theme_dir = get_overlay_theme_dir_path()
    if theme_dir is None:
        return None
    return os.path.join(theme_dir, OVERLAY_THEME_FILENAME)


def normalize_overlay_theme_color(value, fallback):
    try:
        normalized = [float(component) for component in list(value)[:4]]
    except Exception:
        return tuple(fallback)

    if len(normalized) == 3:
        normalized.append(1.0)
    if len(normalized) != 4:
        return tuple(fallback)

    return tuple(min(1.0, max(0.0, component)) for component in normalized)


def load_overlay_theme_file():
    theme_file_path = get_overlay_theme_file_path()
    if theme_file_path is None or not os.path.exists(theme_file_path):
        return {}

    try:
        with open(theme_file_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception as exc:
        print(f"[BAM] Failed to load Material Browser theme file: {exc}")
        return {}

    theme_data = {}
    for property_name, _label, default_value in OVERLAY_THEME_SPECS:
        if property_name in data:
            theme_data[property_name] = normalize_overlay_theme_color(data[property_name], default_value)
    return theme_data


def load_overlay_state_file():
    state_file_path = get_overlay_state_file_path()
    if state_file_path is None or not os.path.exists(state_file_path):
        return {}

    try:
        with open(state_file_path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except Exception as exc:
        print(f"[BAM] Failed to load Material Browser overlay state file: {exc}")
        return {}


def get_overlay_rect_from_state(state):
    rect = state.get("overlay_rect")
    if not isinstance(rect, dict):
        return None

    try:
        x = float(rect.get("x", DEFAULT_OVERLAY_RECT[0]))
        y = float(rect.get("y", DEFAULT_OVERLAY_RECT[1]))
        w = float(rect.get("w", DEFAULT_OVERLAY_RECT[2]))
        h = float(rect.get("h", DEFAULT_OVERLAY_RECT[3]))
    except Exception:
        return None

    return [x, y, w, h]


def update_overlay_state_file(rect=None, thumbnail_size=None, fade_enabled=None, list_mode=None, header_hidden=None, visible=None):
    state = load_overlay_state_file()

    if rect is not None:
        state["overlay_rect"] = {
            "x": float(rect[0]),
            "y": float(rect[1]),
            "w": float(rect[2]),
            "h": float(rect[3]),
        }

    if thumbnail_size is not None:
        state["thumbnail_size"] = int(thumbnail_size)

    if fade_enabled is not None:
        state["fade_enabled"] = bool(fade_enabled)

    if list_mode is not None:
        state["list_mode"] = bool(list_mode)

    if header_hidden is not None:
        state["header_hidden"] = bool(header_hidden)

    if visible is not None:
        state["visible"] = bool(visible)

    state_file_path = get_overlay_state_file_path()
    if state_file_path is None:
        return

    try:
        with open(state_file_path, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2)
    except Exception as exc:
        print(f"[BAM] Failed to save Material Browser overlay state file: {exc}")


def get_addon_preferences(context=None):
    context = context or bpy.context
    preferences = getattr(context, "preferences", None)
    if preferences is None:
        try:
            preferences = getattr(bpy.context, "preferences", None)
        except Exception:
            preferences = None
    if preferences is None:
        return None

    addon_key_candidates = (
        __package__,
        __package__.split(".Modules", 1)[0] if ".Modules" in __package__ else None,
        os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))),
        "bl_ext.blender_org.BAM",
        "BAM",
    )

    addons = getattr(preferences, "addons", None)
    if addons is None:
        return None

    for addon_key in addon_key_candidates:
        if not addon_key:
            continue
        addon = None
        try:
            addon = addons[addon_key]
        except Exception:
            try:
                addon = addons.get(addon_key)
            except Exception:
                addon = None
        if addon is not None:
            return getattr(addon, "preferences", None)

    try:
        for addon in addons:
            addon_module = getattr(addon, "module", "")
            if not addon_module:
                continue
            if addon_module in addon_key_candidates or addon_module.endswith(".BAM") or addon_module.endswith(f".{ADDON_BASENAME}"):
                return getattr(addon, "preferences", None)
    except Exception:
        pass

    return None


def collect_overlay_theme_from_preferences(addon_prefs=None, context=None):
    addon_prefs = addon_prefs or get_addon_preferences(context)
    theme_colors = {}
    for property_name, _label, default_value in OVERLAY_THEME_SPECS:
        if addon_prefs is not None and hasattr(addon_prefs, property_name):
            value = getattr(addon_prefs, property_name)
        else:
            value = default_value
        theme_colors[property_name] = normalize_overlay_theme_color(value, default_value)
    return theme_colors


def refresh_runtime_overlay_theme_colors(context=None, addon_prefs=None):
    global runtime_overlay_theme_colors

    addon_prefs = addon_prefs or get_addon_preferences(context)
    if addon_prefs is not None:
        theme_colors = collect_overlay_theme_from_preferences(addon_prefs=addon_prefs, context=context)
    else:
        theme_colors = {}
        file_theme = load_overlay_theme_file()
        for property_name, _label, default_value in OVERLAY_THEME_SPECS:
            theme_colors[property_name] = normalize_overlay_theme_color(
                file_theme.get(property_name, default_value),
                default_value,
            )

    runtime_overlay_theme_colors = theme_colors
    return dict(runtime_overlay_theme_colors)


def get_overlay_theme_colors(context=None):
    addon_prefs = get_addon_preferences(context)
    if addon_prefs is not None:
        return collect_overlay_theme_from_preferences(addon_prefs=addon_prefs, context=context)
    return dict(runtime_overlay_theme_colors)


def get_overlay_theme_color(property_name, context=None):
    default_value = OVERLAY_THEME_DEFAULTS.get(property_name, (1.0, 1.0, 1.0, 1.0))
    addon_prefs = get_addon_preferences(context)
    if addon_prefs is not None and hasattr(addon_prefs, property_name):
        return normalize_overlay_theme_color(getattr(addon_prefs, property_name), default_value)
    return tuple(runtime_overlay_theme_colors.get(property_name, default_value))


def save_overlay_theme_preferences(addon_prefs=None):
    addon_prefs = addon_prefs or get_addon_preferences()
    if addon_prefs is None:
        return

    theme_data = {}
    for property_name, color in collect_overlay_theme_from_preferences(addon_prefs=addon_prefs).items():
        theme_data[property_name] = list(color)

    theme_file_path = get_overlay_theme_file_path()
    if theme_file_path is None:
        return

    try:
        with open(theme_file_path, "w", encoding="utf-8") as handle:
            json.dump(theme_data, handle, ensure_ascii=False, indent=2)
    except Exception as exc:
        print(f"[BAM] Failed to save Material Browser theme file: {exc}")


def sync_overlay_theme_preferences_from_file(context=None):
    global overlay_theme_update_suspended

    addon_prefs = get_addon_preferences(context)
    if addon_prefs is None:
        return

    theme_data = load_overlay_theme_file()
    if not theme_data:
        return

    overlay_theme_update_suspended = True
    try:
        for property_name, _label, default_value in OVERLAY_THEME_SPECS:
            if property_name not in theme_data:
                continue
            setattr(
                addon_prefs,
                property_name,
                normalize_overlay_theme_color(theme_data[property_name], default_value),
            )
    finally:
        overlay_theme_update_suspended = False
    refresh_runtime_overlay_theme_colors(context=context, addon_prefs=addon_prefs)


def is_overlay_theme_update_suspended():
    return overlay_theme_update_suspended


def get_saved_overlay_rect(context=None):
    global runtime_overlay_rect

    state = load_overlay_state_file()
    state_rect = get_overlay_rect_from_state(state)
    if state_rect is not None:
        runtime_overlay_rect = list(state_rect)
        return list(runtime_overlay_rect)

    return list(runtime_overlay_rect)


def save_overlay_rect(rect, context=None):
    global runtime_overlay_rect
    runtime_overlay_rect = [float(value) for value in rect]
    update_overlay_state_file(rect=runtime_overlay_rect)


def has_saved_overlay_rect(context=None):
    state = load_overlay_state_file()
    state_rect = get_overlay_rect_from_state(state)
    return state_rect is not None and not is_default_overlay_rect(state_rect)


def get_saved_thumbnail_size(context=None):
    global runtime_thumbnail_size

    state = load_overlay_state_file()
    saved_value = state.get("thumbnail_size")
    if saved_value is not None:
        runtime_thumbnail_size = int(min(THUMBNAIL_SIZE_MAX, max(THUMBNAIL_SIZE_MIN, round(saved_value))))
        return runtime_thumbnail_size

    addon_prefs = get_addon_preferences(context)
    if addon_prefs is not None and hasattr(addon_prefs, "bammm_overlay_thumbnail_size"):
        try:
            runtime_thumbnail_size = int(
                min(
                    THUMBNAIL_SIZE_MAX,
                    max(THUMBNAIL_SIZE_MIN, round(getattr(addon_prefs, "bammm_overlay_thumbnail_size"))),
                )
            )
            return runtime_thumbnail_size
        except Exception:
            pass

    return int(runtime_thumbnail_size)


def save_thumbnail_size(value, context=None):
    global runtime_thumbnail_size
    runtime_thumbnail_size = int(min(THUMBNAIL_SIZE_MAX, max(THUMBNAIL_SIZE_MIN, round(value))))

    addon_prefs = get_addon_preferences(context)
    if addon_prefs is not None and hasattr(addon_prefs, "bammm_overlay_thumbnail_size"):
        try:
            addon_prefs.bammm_overlay_thumbnail_size = runtime_thumbnail_size
        except Exception:
            pass

    update_overlay_state_file(thumbnail_size=runtime_thumbnail_size)


def sync_thumbnail_size_from_preferences(context=None):
    context = context or bpy.context
    saved_value = get_saved_thumbnail_size(context)
    value = saved_value

    scene = getattr(context, "scene", None)
    if scene is not None and hasattr(scene, "bammm_thumbnail_size"):
        try:
            scene.bammm_thumbnail_size = value
        except Exception:
            pass

    return value


def is_overlay_fade_enabled(context=None):
    global runtime_overlay_fade_enabled

    state = load_overlay_state_file()
    if "fade_enabled" in state:
        runtime_overlay_fade_enabled = bool(state.get("fade_enabled", DEFAULT_OVERLAY_FADE_ENABLED))
        return runtime_overlay_fade_enabled

    return runtime_overlay_fade_enabled


def save_overlay_fade_enabled(enabled, context=None):
    global runtime_overlay_fade_enabled
    runtime_overlay_fade_enabled = bool(enabled)
    update_overlay_state_file(fade_enabled=runtime_overlay_fade_enabled)


def is_overlay_list_mode(context=None):
    global runtime_overlay_list_mode

    state = load_overlay_state_file()
    if "list_mode" in state:
        runtime_overlay_list_mode = bool(state.get("list_mode", DEFAULT_OVERLAY_LIST_MODE))
        return runtime_overlay_list_mode

    return runtime_overlay_list_mode


def save_overlay_list_mode(enabled):
    global runtime_overlay_list_mode
    runtime_overlay_list_mode = bool(enabled)
    update_overlay_state_file(list_mode=runtime_overlay_list_mode)


def is_overlay_header_hidden(context=None):
    global runtime_overlay_header_hidden

    state = load_overlay_state_file()
    if "header_hidden" in state:
        runtime_overlay_header_hidden = bool(state.get("header_hidden", DEFAULT_OVERLAY_HEADER_HIDDEN))
        return runtime_overlay_header_hidden

    return runtime_overlay_header_hidden


def save_overlay_header_hidden(hidden):
    global runtime_overlay_header_hidden
    runtime_overlay_header_hidden = bool(hidden)
    update_overlay_state_file(header_hidden=runtime_overlay_header_hidden)


def is_overlay_visible_saved(context=None):
    global runtime_overlay_visible

    state = load_overlay_state_file()
    if "visible" in state:
        runtime_overlay_visible = bool(state.get("visible", DEFAULT_OVERLAY_VISIBLE))
        return runtime_overlay_visible

    return runtime_overlay_visible


def save_overlay_visible(visible):
    global runtime_overlay_visible
    runtime_overlay_visible = bool(visible)
    update_overlay_state_file(visible=runtime_overlay_visible)


def get_overlay_preview_generation_settle_seconds(context=None):
    addon_prefs = get_addon_preferences(context)
    if addon_prefs is None:
        return max(0.3, float(OVERLAY_PREVIEW_GENERATION_SETTLE_SECONDS))

    try:
        return max(
            0.3,
            float(getattr(addon_prefs, "bammm_preview_generation_settle_seconds", OVERLAY_PREVIEW_GENERATION_SETTLE_SECONDS)),
        )
    except Exception:
        return max(0.3, float(OVERLAY_PREVIEW_GENERATION_SETTLE_SECONDS))


def get_overlay_preview_displacement_enabled(context=None):
    addon_prefs = get_addon_preferences(context)
    if addon_prefs is None:
        return bool(DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_ENABLED)

    try:
        return bool(
            getattr(
                addon_prefs,
                "bammm_overlay_preview_displacement_enabled",
                DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_ENABLED,
            )
        )
    except Exception:
        return bool(DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_ENABLED)


def get_overlay_preview_displacement_scale(context=None):
    addon_prefs = get_addon_preferences(context)
    if addon_prefs is None:
        return max(0.0, float(DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_SCALE))

    try:
        return max(
            0.0,
            float(
                getattr(
                    addon_prefs,
                    "bammm_overlay_preview_displacement_scale",
                    DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_SCALE,
                )
            ),
        )
    except Exception:
        return max(0.0, float(DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_SCALE))


def get_overlay_preview_displacement_scale_override(context=None):
    addon_prefs = get_addon_preferences(context)
    if addon_prefs is None:
        return bool(DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_SCALE_OVERRIDE)

    try:
        return bool(
            getattr(
                addon_prefs,
                "bammm_overlay_preview_displacement_scale_override",
                DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_SCALE_OVERRIDE,
            )
        )
    except Exception:
        return bool(DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_SCALE_OVERRIDE)


def is_overlay_recent_materials_enabled(context=None):
    addon_prefs = get_addon_preferences(context)
    if addon_prefs is None:
        return bool(DEFAULT_OVERLAY_RECENT_MATERIALS_ENABLED)

    try:
        return bool(
            getattr(
                addon_prefs,
                "bammm_overlay_recent_materials_enabled",
                DEFAULT_OVERLAY_RECENT_MATERIALS_ENABLED,
            )
        )
    except Exception:
        return bool(DEFAULT_OVERLAY_RECENT_MATERIALS_ENABLED)


def get_overlay_recent_materials_count(context=None):
    addon_prefs = get_addon_preferences(context)
    if addon_prefs is None:
        return int(DEFAULT_OVERLAY_RECENT_MATERIALS_COUNT)

    try:
        return max(
            1,
            int(
                getattr(
                    addon_prefs,
                    "bammm_overlay_recent_materials_count",
                    DEFAULT_OVERLAY_RECENT_MATERIALS_COUNT,
                )
            ),
        )
    except Exception:
        return int(DEFAULT_OVERLAY_RECENT_MATERIALS_COUNT)


__all__ = [
    "is_default_overlay_rect",
    "get_bam_user_config_dir",
    "get_overlay_session_window_manager",
    "save_overlay_session_state",
    "is_overlay_session_visible",
    "is_overlay_session_collapsed",
    "find_overlay_session_target_region",
    "get_overlay_state_file_path",
    "get_overlay_theme_dir_path",
    "get_overlay_theme_file_path",
    "normalize_overlay_theme_color",
    "load_overlay_theme_file",
    "load_overlay_state_file",
    "get_overlay_rect_from_state",
    "update_overlay_state_file",
    "get_addon_preferences",
    "get_overlay_theme_colors",
    "get_overlay_theme_color",
    "save_overlay_theme_preferences",
    "refresh_runtime_overlay_theme_colors",
    "sync_overlay_theme_preferences_from_file",
    "is_overlay_theme_update_suspended",
    "get_saved_overlay_rect",
    "save_overlay_rect",
    "has_saved_overlay_rect",
    "get_saved_thumbnail_size",
    "save_thumbnail_size",
    "sync_thumbnail_size_from_preferences",
    "is_overlay_fade_enabled",
    "save_overlay_fade_enabled",
    "is_overlay_list_mode",
    "save_overlay_list_mode",
    "is_overlay_header_hidden",
    "save_overlay_header_hidden",
    "is_overlay_visible_saved",
    "save_overlay_visible",
    "get_overlay_preview_generation_settle_seconds",
    "get_overlay_preview_displacement_enabled",
    "get_overlay_preview_displacement_scale_override",
    "get_overlay_preview_displacement_scale",
    "is_overlay_recent_materials_enabled",
    "get_overlay_recent_materials_count",
]
