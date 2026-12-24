import os
import re


BAM_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))

OVERLAY_PREVIEW_BATCH_SIZE = 1
OVERLAY_PREVIEW_RETRY_LIMIT = 60
OVERLAY_PREVIEW_TIMER_INTERVAL = 0.04
OVERLAY_PREVIEW_MIN_READY_SIZE = 64
OVERLAY_GENERATED_PREVIEW_SIZE = 96
OVERLAY_PREVIEW_GENERATION_INTERVAL = 1.5
OVERLAY_PREVIEW_GENERATION_SETTLE_SECONDS = 0.3
OVERLAY_PREVIEW_BACKDROP_COLOR = (0.093059, 0.093059, 0.093059)
OVERLAY_PREVIEW_WORKER_SIZE = 192
OVERLAY_PREVIEW_WORKER_VISIBLE_BATCH_SIZE = 1
OVERLAY_PREVIEW_WORKER_BACKGROUND_BATCH_SIZE = 2
OVERLAY_PREVIEW_WORKER_IMPORTS_PER_TICK = 2
OVERLAY_PREVIEW_WORKER_TIMER_INTERVAL = 0.25
OVERLAY_PREVIEW_WORKER_TIMEOUT_SECONDS = 900.0
OVERLAY_PREVIEW_DEFERRED_REFRESH_INTERVAL = 0.5
DEFAULT_OVERLAY_RECT = (80.0, 60.0, 760.0, 320.0)
DEFAULT_OVERLAY_THUMBNAIL_SIZE = 192
THUMBNAIL_SIZE_MIN = 48
THUMBNAIL_SIZE_MAX = 192
DEFAULT_OVERLAY_FADE_ENABLED = False
DEFAULT_OVERLAY_LIST_MODE = False
DEFAULT_OVERLAY_HEADER_HIDDEN = False
DEFAULT_OVERLAY_VISIBLE = False
DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_ENABLED = False
DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_SCALE_OVERRIDE = True
DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_SCALE = 0.1
DEFAULT_OVERLAY_RECENT_MATERIALS_ENABLED = True
DEFAULT_OVERLAY_RECENT_MATERIALS_COUNT = 10
OVERLAY_RECENT_MATERIALS_HISTORY_LIMIT = 50
OVERLAY_RECENT_MATERIALS_SCENE_PROPERTY = "BAM_RecentMaterials"
OVERLAY_FADE_DELAY_SECONDS = 5.0
OVERLAY_HEADER_FULL_HEIGHT = 46.0
OVERLAY_HEADER_MIN_HEIGHT = 18.0
OVERLAY_HEADER_HIDE_BUTTON_MAX_SIZE = 28.0
OVERLAY_HEADER_HIDE_BUTTON_MIN_SIZE = 18.0
ADDON_BASENAME = os.path.basename(BAM_ROOT_DIR)
ICON_RESOURCES_DIR = os.path.join(BAM_ROOT_DIR, "resources", "icons")
OVERLAY_STATE_FILENAME = "material_browser_overlay.json"
OVERLAY_THEME_DIRNAME = "Themes"
OVERLAY_THEME_FILENAME = "material_manager_overlay_theme.json"
OVERLAY_SESSION_VISIBLE_KEY = "bammm_overlay_session_visible"
OVERLAY_SESSION_COLLAPSED_KEY = "bammm_overlay_session_collapsed"
OVERLAY_SESSION_WINDOW_KEY = "bammm_overlay_session_window_pointer"
OVERLAY_SESSION_AREA_KEY = "bammm_overlay_session_area_pointer"
OVERLAY_SESSION_REGION_KEY = "bammm_overlay_session_region_pointer"
SVG_PATH_TOKEN_RE = re.compile(r"[AaCcHhLlMmQqSsTtVvZz]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?")
OVERLAY_ICON_BACKDROP_NAMES = {
    "BAM_placeholder",
    "mood-spark",
    "mood-wink",
    "ghost-2",
    "ghost-off",
    "square-rounded-x",
    "sort-ascending-letters",
    "arrows-up-down",
    "rosette-discount-check",
    "list",
}

OVERLAY_THEME_SPECS = (
    ("bammm_theme_window_bg", "Window Background", (0.057805001735687256, 0.057805001735687256, 0.057805001735687256, 0.9333329796791077)),
    ("bammm_theme_window_border", "Window Border", (0.3499999940395355, 0.3499999940395355, 0.3499999940395355, 1.0)),
    ("bammm_theme_header_bg", "Header", (0.1599999964237213, 0.1599999964237213, 0.1599999964237213, 0.6444439888000488)),
    ("bammm_theme_header_border", "Header Border", (0.2800000011920929, 0.2800000011920929, 0.2800000011920929, 1.0)),
    ("bammm_theme_content_bg", "Content Background", (0.03713393583893776, 0.03713393583893776, 0.03713393583893776, 0.3037037253379822)),
    ("bammm_theme_recent_content_bg", "Recent Content Background", (0.10980392156862745, 0.10980392156862745, 0.10980392156862745, 0.5686274509803921)),
    ("bammm_theme_content_border", "Content Border", (0.20000000298023224, 0.20000000298023224, 0.20000000298023224, 1.0)),
    ("bammm_theme_preview_backdrop", "Preview Backdrop", (0.0930590033531189, 0.0930590033531189, 0.0930590033531189, 0.0)),
    ("bammm_theme_primary_text", "Primary Text", (0.9599999785423279, 0.9599999785423279, 0.9599999785423279, 1.0)),
    ("bammm_theme_secondary_text", "Secondary Text", (0.7200000286102295, 0.7200000286102295, 0.7200000286102295, 1.0)),
    ("bammm_theme_material_label_text", "Material Label Text", (0.9200000166893005, 0.9200000166893005, 0.9200000166893005, 1.0)),
    ("bammm_theme_search_bg", "Search Background", (0.11999999731779099, 0.11999999731779099, 0.11999999731779099, 0.9037039875984192)),
    ("bammm_theme_search_bg_active", "Search Background Active", (0.17000000178813934, 0.17000000178813934, 0.20000000298023224, 1.0)),
    ("bammm_theme_search_border", "Search Border", (0.23999999463558197, 0.23999999463558197, 0.23999999463558197, 1.0)),
    ("bammm_theme_search_text", "Search Text", (0.9200000166893005, 0.9200000166893005, 0.9200000166893005, 1.0)),
    ("bammm_theme_search_placeholder", "Search Placeholder", (0.47999998927116394, 0.47999998927116394, 0.47999998927116394, 1.0)),
    ("bammm_theme_search_selection", "Search Selection", (0.2800000011920929, 0.47999998927116394, 0.800000011920929, 0.550000011920929)),
    ("bammm_theme_slider_rail", "Slider Rail", (0.32777801156044006, 0.32777801156044006, 0.32777801156044006, 1.0)),
    ("bammm_theme_slider_thumb", "Slider Thumb", (0.2800000011920929, 0.47999998927116394, 0.800000011920929, 1.0)),
    ("bammm_theme_button_bg", "Button Background", (0.14000000059604645, 0.14000000059604645, 0.14000000059604645, 0.949999988079071)),
    ("bammm_theme_button_bg_active", "Button Background Active", (0.23999999463558197, 0.3799999952316284, 0.6200000047683716, 0.949999988079071)),
    ("bammm_theme_button_border", "Button Border", (0.46000000834465027, 0.46000000834465027, 0.46000000834465027, 1.0)),
    ("bammm_theme_button_border_active", "Button Border Active", (0.4000000059604645, 0.5799999833106995, 0.8799999952316284, 1.0)),
    ("bammm_theme_fade_button_bg", "Fade Button Background", (0.18000000715255737, 0.18000000715255737, 0.18000000715255737, 0.9200000166893005)),
    ("bammm_theme_fade_button_bg_active", "Fade Button Background Active", (0.20000000298023224, 0.2800000011920929, 0.20000000298023224, 0.9200000166893005)),
    ("bammm_theme_fade_button_border", "Fade Button Border", (0.46000000834465027, 0.46000000834465027, 0.46000000834465027, 1.0)),
    ("bammm_theme_fade_button_border_active", "Fade Button Border Active", (0.41999998688697815, 0.6200000047683716, 0.41999998688697815, 1.0)),
    ("bammm_theme_close_button_bg", "Close Button Background", (0.30000001192092896, 0.18000000715255737, 0.18000000715255737, 1.0)),
    ("bammm_theme_close_button_border", "Close Button Border", (0.5400000214576721, 0.30000001192092896, 0.30000001192092896, 1.0)),
    ("bammm_theme_close_button_border_hover", "Close Button Border Hover", (0.8199999928474426, 0.46000000834465027, 0.46000000834465027, 1.0)),
    ("bammm_theme_scrollbar_bg", "Scrollbar Background", (0.10999999940395355, 0.10999999940395355, 0.10999999940395355, 0.949999988079071)),
    ("bammm_theme_scrollbar_rail", "Scrollbar Rail", (0.32777801156044006, 0.32777801156044006, 0.32777801156044006, 1.0)),
    ("bammm_theme_scrollbar_thumb", "Scrollbar Thumb", (0.28127458691596985, 0.3375639021396637, 0.37468886375427246, 1.0)),
    ("bammm_theme_index_badge_bg", "Index Badge Background", (0.03954600170254707, 0.03954600170254707, 0.03954600170254707, 0.8196079730987549)),
    ("bammm_theme_index_badge_border", "Index Badge Border", (0.2199999988079071, 0.2199999988079071, 0.2199999988079071, 0.949999988079071)),
    ("bammm_theme_active_border", "Active Material Border", (0.30000001192092896, 0.47999998927116394, 0.800000011920929, 1.0)),
    ("bammm_theme_hover_border", "Hover Material Border", (0.7799999713897705, 0.8399999737739563, 0.9599999785423279, 1.0)),
    ("bammm_theme_tooltip_bg", "Tooltip Background", (0.05000000074505806, 0.05000000074505806, 0.05000000074505806, 0.949999988079071)),
    ("bammm_theme_tooltip_border", "Tooltip Border", (0.23999999463558197, 0.23999999463558197, 0.23999999463558197, 1.0)),
    ("bammm_theme_tooltip_text", "Tooltip Text", (0.949999988079071, 0.949999988079071, 0.949999988079071, 1.0)),
)

OVERLAY_THEME_SECTIONS = (
    ("Window", (
        "bammm_theme_window_bg",
        "bammm_theme_window_border",
        "bammm_theme_header_bg",
        "bammm_theme_header_border",
        "bammm_theme_content_bg",
        "bammm_theme_recent_content_bg",
        "bammm_theme_content_border",
    )),
    ("Text", (
        "bammm_theme_primary_text",
        "bammm_theme_secondary_text",
        "bammm_theme_material_label_text",
        "bammm_theme_tooltip_text",
    )),
    ("Search", (
        "bammm_theme_search_bg",
        "bammm_theme_search_bg_active",
        "bammm_theme_search_border",
        "bammm_theme_search_text",
        "bammm_theme_search_placeholder",
        "bammm_theme_search_selection",
    )),
    ("Buttons", (
        "bammm_theme_button_bg",
        "bammm_theme_button_bg_active",
        "bammm_theme_button_border",
        "bammm_theme_button_border_active",
        "bammm_theme_fade_button_bg",
        "bammm_theme_fade_button_bg_active",
        "bammm_theme_fade_button_border",
        "bammm_theme_fade_button_border_active",
        "bammm_theme_close_button_bg",
        "bammm_theme_close_button_border",
        "bammm_theme_close_button_border_hover",
    )),
    ("Controls", (
        "bammm_theme_slider_rail",
        "bammm_theme_slider_thumb",
        "bammm_theme_scrollbar_bg",
        "bammm_theme_scrollbar_rail",
        "bammm_theme_scrollbar_thumb",
        "bammm_theme_active_border",
        "bammm_theme_hover_border",
    )),
    ("Preview", (
        "bammm_theme_preview_backdrop",
        "bammm_theme_index_badge_bg",
        "bammm_theme_index_badge_border",
        "bammm_theme_tooltip_bg",
        "bammm_theme_tooltip_border",
    )),
)

OVERLAY_THEME_DEFAULTS = {
    property_name: default_value
    for property_name, _label, default_value in OVERLAY_THEME_SPECS
}

OVERLAY_THEME_LABELS = {
    property_name: label
    for property_name, label, _default_value in OVERLAY_THEME_SPECS
}

OVERLAY_TOOLTIP_TEXT_SIZE = 11
OVERLAY_MATERIAL_TOOLTIP_TEXT_SIZE = 17
OVERLAY_DRAG_DROP_TOOLTIP_TEXT = (
    "Drag & Drop\n"
    "- Drag - replace face/slot material\n"
    "- Shift + Drag - replace all materials on object\n"
    "- Ctrl + Drag - apply to UV island\n"
    "- Alt + Drag - apply to one face\n"
    "- Drop on mesh/object target"
)
OVERLAY_CONTEXT_MENU_TOOLTIP_TEXT = (
    "Context Menu\n"
    "- Right Click - open material context menu\n"
    "- Assign material to selected\n"
    "- ..."
)
OVERLAY_MATERIAL_TOOLTIP_TEXT = (
    f"{OVERLAY_DRAG_DROP_TOOLTIP_TEXT}\n\n"
    f"{OVERLAY_CONTEXT_MENU_TOOLTIP_TEXT}"
)
OVERLAY_MATERIAL_DRAG_CURSOR = 'COPY'
OVERLAY_RESIZE_CURSOR = 'SCROLL_XY'
OVERLAY_BUTTON_CURSOR = 'DEFAULT'
OVERLAY_SLIDER_X_CURSOR = 'SCROLL_X'
OVERLAY_SLIDER_Y_CURSOR = 'SCROLL_Y'

__all__ = [
    "BAM_ROOT_DIR",
    "OVERLAY_PREVIEW_BATCH_SIZE",
    "OVERLAY_PREVIEW_RETRY_LIMIT",
    "OVERLAY_PREVIEW_TIMER_INTERVAL",
    "OVERLAY_PREVIEW_MIN_READY_SIZE",
    "OVERLAY_GENERATED_PREVIEW_SIZE",
    "OVERLAY_PREVIEW_GENERATION_INTERVAL",
    "OVERLAY_PREVIEW_GENERATION_SETTLE_SECONDS",
    "OVERLAY_PREVIEW_BACKDROP_COLOR",
    "OVERLAY_PREVIEW_WORKER_SIZE",
    "OVERLAY_PREVIEW_WORKER_VISIBLE_BATCH_SIZE",
    "OVERLAY_PREVIEW_WORKER_BACKGROUND_BATCH_SIZE",
    "OVERLAY_PREVIEW_WORKER_IMPORTS_PER_TICK",
    "OVERLAY_PREVIEW_WORKER_TIMER_INTERVAL",
    "OVERLAY_PREVIEW_WORKER_TIMEOUT_SECONDS",
    "OVERLAY_PREVIEW_DEFERRED_REFRESH_INTERVAL",
    "DEFAULT_OVERLAY_RECT",
    "DEFAULT_OVERLAY_THUMBNAIL_SIZE",
    "THUMBNAIL_SIZE_MIN",
    "THUMBNAIL_SIZE_MAX",
    "DEFAULT_OVERLAY_FADE_ENABLED",
    "DEFAULT_OVERLAY_LIST_MODE",
    "DEFAULT_OVERLAY_HEADER_HIDDEN",
    "DEFAULT_OVERLAY_VISIBLE",
    "DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_ENABLED",
    "DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_SCALE_OVERRIDE",
    "DEFAULT_OVERLAY_PREVIEW_DISPLACEMENT_SCALE",
    "DEFAULT_OVERLAY_RECENT_MATERIALS_ENABLED",
    "DEFAULT_OVERLAY_RECENT_MATERIALS_COUNT",
    "OVERLAY_RECENT_MATERIALS_HISTORY_LIMIT",
    "OVERLAY_RECENT_MATERIALS_SCENE_PROPERTY",
    "OVERLAY_FADE_DELAY_SECONDS",
    "OVERLAY_HEADER_FULL_HEIGHT",
    "OVERLAY_HEADER_MIN_HEIGHT",
    "OVERLAY_HEADER_HIDE_BUTTON_MAX_SIZE",
    "OVERLAY_HEADER_HIDE_BUTTON_MIN_SIZE",
    "ADDON_BASENAME",
    "ICON_RESOURCES_DIR",
    "OVERLAY_STATE_FILENAME",
    "OVERLAY_THEME_DIRNAME",
    "OVERLAY_THEME_FILENAME",
    "OVERLAY_SESSION_VISIBLE_KEY",
    "OVERLAY_SESSION_COLLAPSED_KEY",
    "OVERLAY_SESSION_WINDOW_KEY",
    "OVERLAY_SESSION_AREA_KEY",
    "OVERLAY_SESSION_REGION_KEY",
    "SVG_PATH_TOKEN_RE",
    "OVERLAY_ICON_BACKDROP_NAMES",
    "OVERLAY_THEME_SPECS",
    "OVERLAY_THEME_SECTIONS",
    "OVERLAY_THEME_DEFAULTS",
    "OVERLAY_THEME_LABELS",
    "OVERLAY_TOOLTIP_TEXT_SIZE",
    "OVERLAY_MATERIAL_TOOLTIP_TEXT_SIZE",
    "OVERLAY_DRAG_DROP_TOOLTIP_TEXT",
    "OVERLAY_CONTEXT_MENU_TOOLTIP_TEXT",
    "OVERLAY_MATERIAL_TOOLTIP_TEXT",
    "OVERLAY_MATERIAL_DRAG_CURSOR",
    "OVERLAY_RESIZE_CURSOR",
    "OVERLAY_BUTTON_CURSOR",
    "OVERLAY_SLIDER_X_CURSOR",
    "OVERLAY_SLIDER_Y_CURSOR",
]
