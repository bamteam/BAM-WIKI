from pathlib import Path

import bpy
import bpy.utils.previews

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

from ..core.BAM_properties import (
    ADDON_PACKAGE, DEFAULT_LIBRARY_THUMBNAIL_SCALE, active_scene_preview, addon_preferences, preference_default,
)
from ..library.BAM_decal_library import (
    BUNDLED_COLLECTION,
    PREVIEW_BACKGROUND_ITEMS,
    PREVIEW_STATUS_FAILED,
    PREVIEW_STATUS_QUEUED,
    PREVIEW_STATUS_RENDERING,
    SAVED_COLLECTION_SCENE,
    active_decal_item,
    clear_library_selection,
    library_card_indices as _decal_library_indices,
    preview_display_icon_id,
    select_decal_index,
    select_library_cards,
)
from ..modules.BAM_decal_objects import decal_hides_backfaces
from ..modules.BAM_modal_math import is_mouse_in_region, should_pass_through_event_outside_view
from ..modules.BAM_placement_modal import (
    RAY_VISIBILITY_ITEMS, selected_bam_decals, selected_deletable_decals, selected_local_decals,
    sidebar_drag_session, sidebar_edit_session,
)
from ..projection.BAM_projection_nodes import (
    MODIFIER_NAME,
    PROJECTION_MODE_FAST,
    PROJECTION_MODE_TARGET,
    PROJECTION_MODE_VOLUME,
)
from . import BAM_atlas_ui, BAM_library_tooltip


PREVIEW_BACKGROUND_ICONS = {
    "DARK_GRAY": "preview-dark-gray",
    "LIGHT_GRAY": "preview-light-gray",
    "CHECKERBOARD": "preview-checkerboard",
    "GRAY_GRADIENT": "preview-gray-gradient",
}
DECAL_PREVIEW_MIN_UI_UNITS = 5.5
DECAL_PREVIEW_MAX_UI_UNITS = 12.0
DECAL_PREVIEW_WIDTH_PADDING_PX = 150.0
DECAL_PREVIEW_UI_UNIT_PX = 24.0
MANIFEST_FILE_NAME = "blender_manifest.toml"
ADDON_VERSION_FALLBACK = "0.0.0"
DECAL_LIBRARY_GRID_ID = "thumbnail_grid_viewport"
DECAL_LIBRARY_CARD_COLOR = (29.0 / 255.0,) * 3
DECAL_LIBRARY_CARD_CHROME_UNITS = 1.55
DECAL_LIBRARY_ROW_GAP_UNITS = 0.30
DECAL_LIBRARY_SCROLL_GUTTER_UNITS = 1.0
DECAL_LIBRARY_SCROLL_RAIL_UNITS = 0.30
DECAL_LIBRARY_THUMB_HIT_PADDING = 0.25
_LIBRARY_RESIZE_BUTTON = "bam_decalit_library_resize_hit"
_LIBRARY_THUMB_BUTTON = "bam_decalit_library_scroll_thumb_drag"
_LIBRARY_SCROLL_BUTTONS = {
    "bam_decalit_library_scroll_backdrop",
    "bam_decalit_library_scroll_page_up",
    "bam_decalit_library_scroll_page_down",
    "bam_decalit_library_scroll_thumb_drag",
}
SIDEBAR_ICON_DIR = Path(__file__).resolve().parents[1] / "resources" / "icons" / "sidebar"
PLACEMENT_ICONS = {
    PROJECTION_MODE_TARGET: ("place", "TRACKING"),
    PROJECTION_MODE_FAST: ("simple", "MOD_SUBSURF"),
    PROJECTION_MODE_VOLUME: ("volume", "OUTLINER_OB_MESH"),
}
_sidebar_previews = None
_library_scroll_positions = {}
_library_wheel_keymaps = []
_library_pointer_watchers = {}
_library_pointer_windows = {}


def _sidebar_icon(name, fallback):
    preview = _sidebar_previews.get(name) if _sidebar_previews is not None else None
    if preview is not None and preview.icon_id:
        return {"icon_value": preview.icon_id}
    return {"icon": fallback}


def _decal_source_icon(item):
    if item.saved_collection == BUNDLED_COLLECTION:
        return _sidebar_icon("library-bam", "ASSET_MANAGER")
    return _sidebar_icon("library-user", "USER")


def addon_preferences_module_name():
    return ADDON_PACKAGE


def addon_manifest_path():
    return Path(__file__).resolve().parents[1] / MANIFEST_FILE_NAME


def _manifest_version_from_text(text):
    if tomllib is not None:
        data = tomllib.loads(text)
        return str(data.get("version") or "")
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        if separator and key.strip() == "version":
            return value.strip().strip("\"'")
    return ""


def addon_manifest_version():
    try:
        version = _manifest_version_from_text(addon_manifest_path().read_text(encoding="utf-8"))
    except Exception:
        version = ""
    return version or ADDON_VERSION_FALLBACK


def addon_version_label():
    version = addon_manifest_version()
    parts = version.split(".")
    if len(parts) == 3 and parts[2] == "0":
        version = ".".join(parts[:2])
    return f"v{version}"


def decal_preview_block_units(context):
    region_width = float(getattr(getattr(context, "region", None), "width", 0.0) or 0.0)
    if region_width <= 0.0:
        return 8.0
    units = (region_width - DECAL_PREVIEW_WIDTH_PADDING_PX) / DECAL_PREVIEW_UI_UNIT_PX
    return max(DECAL_PREVIEW_MIN_UI_UNITS, min(DECAL_PREVIEW_MAX_UI_UNITS, units))


def decal_preview_icon_scale(block_units):
    return max(1.0, float(block_units) * 0.96)


def decal_preview_placeholder_text(item):
    if item is None:
        return "No Decal Selected"
    status = str(getattr(item, "preview_status", "") or "")
    if status in {"Rendering", "Queued Preview", "Preview Failed"}:
        return status
    return "No Preview"


def draw_decal_preview_placeholder(layout, item, height_units):
    placeholder_row = layout.row(align=True)
    placeholder_row.ui_units_y = float(height_units)
    placeholder_row.scale_y = float(height_units)
    placeholder_row.alignment = "CENTER"
    placeholder_row.label(text=decal_preview_placeholder_text(item))
    return placeholder_row


def active_bam_decal(context):
    obj = context.object
    if obj is None or obj.type != "MESH":
        return None
    try:
        if not obj.select_get():
            return None
    except (AttributeError, RuntimeError):
        return None
    if obj.get("bam_decalit_source") is None and obj.modifiers.get(MODIFIER_NAME) is None:
        return None
    return obj


def decal_it_button_label(mode):
    if mode == PROJECTION_MODE_FAST:
        return "Decal IT (Simple)"
    if mode == PROJECTION_MODE_VOLUME:
        return "Decal IT (Volume)"
    return "Decal IT"


def editable_bam_decal(context):
    preview = getattr(context.scene, "bam_decalit_active_preview", None)
    if preview is not None and preview.name in bpy.data.objects and preview.get("bam_decalit_is_preview"):
        return preview
    return active_bam_decal(context)


def normal_transfer_ui_owner(context):
    scene = context.scene
    preview = getattr(scene, "bam_decalit_active_preview", None)
    if preview is not None and preview.name in bpy.data.objects and preview.get("bam_decalit_is_preview"):
        return scene
    return active_bam_decal(context) or scene


def _button_operator_idname(button_operator):
    if button_operator is None:
        return ""
    idname = getattr(button_operator, "bl_idname", "")
    if idname:
        return idname
    bl_rna = getattr(button_operator, "bl_rna", None)
    return getattr(bl_rna, "identifier", "")


def is_decal_it_button_context(context):
    idname = _button_operator_idname(getattr(context, "button_operator", None))
    return idname in {
        "bam_decalit.start_placement",
        "BAM_DECALIT_OT_start_placement",
        "bam_decalit.decal_it_or_edit",
        "BAM_DECALIT_OT_decal_it_or_edit",
    }


def decal_it_button_context_draw(self, context):
    if not is_decal_it_button_context(context):
        return
    self.layout.separator()
    row = self.layout.row()
    row.operator_context = "INVOKE_REGION_WIN"
    op = row.operator("bam_decalit.start_placement", text="Fast Interactive Preview", icon="GEOMETRY_NODES")
    op.projection_mode = PROJECTION_MODE_FAST


def decal_library_item_index(scene, item):
    if item is None or scene is None or not hasattr(scene, "bam_decalit_decals"):
        return -1
    try:
        item_pointer = item.as_pointer()
    except Exception:
        return -1
    for index, candidate in enumerate(scene.bam_decalit_decals):
        try:
            if candidate.as_pointer() == item_pointer:
                return index
        except Exception:
            continue
    return -1


def decal_library_context_index(context):
    scene = getattr(context, "scene", None)
    item = getattr(context, "bam_decalit_library_item", None)
    index = decal_library_item_index(scene, item)
    if index >= 0:
        return index
    item = _hovered_library_card(context)
    if item is not None:
        return decal_library_item_index(scene, item)
    button_pointer = getattr(context, "button_pointer", None)
    index = decal_library_item_index(scene, button_pointer)
    if index >= 0:
        return index
    button_operator = getattr(context, "button_operator", None)
    idname = _button_operator_idname(button_operator)
    if idname not in {
        "bam_decalit.select_decal",
        "BAM_DECALIT_OT_select_decal",
        "bam_decalit.select_library_name",
        "BAM_DECALIT_OT_select_library_name",
        "bam_decalit.remove_decal",
        "BAM_DECALIT_OT_remove_decal",
    }:
        return -1
    try:
        index = int(getattr(button_operator, "index"))
    except (TypeError, ValueError, AttributeError):
        return -1
    decals = getattr(scene, "bam_decalit_decals", None)
    if decals is None or index < 0 or index >= len(decals):
        return -1
    return index


def decal_library_item_context_draw(self, context):
    index = decal_library_context_index(context)
    if index < 0:
        return
    self.layout.separator()
    self.layout.label(text="BAM Decalit Actions")
    names_view = _decal_library_names_view(context)
    op = self.layout.operator("bam_decalit.replace_decal", text="Replace Decal", icon="FILE_REFRESH")
    op.index = index
    item = context.scene.bam_decalit_decals[index]
    editable = item.saved_collection != BUNDLED_COLLECTION
    if editable:
        rename_op = self.layout.operator("bam_decalit.rename_decal", text="Rename Decal", icon="GREASEPENCIL")
        rename_op.index = index
    background = self.layout.row()
    background.context_pointer_set("bam_decalit_library_item", context.scene.bam_decalit_decals[index])
    background.menu(BAM_DECALIT_MT_preview_background.bl_idname, icon="IMAGE_DATA")
    if names_view and editable:
        self.layout.operator("bam_decalit.remove_decal", text="Remove Decal", icon="X").index = index
    self.layout.separator()


def decal_library_thumbnail_scale():
    return preference_default("bam_decalit_library_thumbnail_scale", DEFAULT_LIBRARY_THUMBNAIL_SCALE)


def _decal_library_width_units(context):
    region = context.region
    if region is None or region.width <= 1:
        return 10.0

    view = region.view2d
    view_width = abs(view.region_to_view(region.width, 0)[0] - view.region_to_view(0, 0)[0])
    ui_unit = 20.0 * (context.preferences.system.ui_scale or 1.0)
    # Reserve space for the sidebar tab strip, boxes, and the list scrollbar.
    return max(0.0, view_width / ui_unit - 4.0)


def decal_library_grid_columns(context, thumbnail_scale):
    return max(2, int(_decal_library_width_units(context) / (thumbnail_scale + 2.0)))


def _decal_library_grid_dimensions(context):
    scale = decal_library_thumbnail_scale()
    columns = decal_library_grid_columns(context, scale)
    cell_width = _decal_library_width_units(context) / columns
    available_size = (cell_width - 0.65) * (0.76 + 0.06 * scale)
    preview_size = max(1.0, min(scale + 2.5, available_size))
    card_height = preview_size + DECAL_LIBRARY_CARD_CHROME_UNITS
    return columns, preview_size, card_height


def _decal_library_names_view(context):
    return getattr(getattr(context, "window_manager", None), "bam_decalit_library_names_view", False)


def _decal_library_view_dimensions(context):
    if _decal_library_names_view(context):
        columns = max(1, int(_decal_library_width_units(context) / 4.0))
        return columns, 0.0, 1.0
    return _decal_library_grid_dimensions(context)


def _decal_library_row_setting(context):
    if _decal_library_names_view(context):
        return "bam_decalit_library_name_rows", 7
    return "bam_decalit_library_rows", 3


def _decal_library_rows(context, columns, matches=None):
    wm = context.window_manager
    if matches is None:
        matches = _decal_library_indices(context.scene.bam_decalit_decals, wm.bam_decalit_library_search)
    row_count = (len(matches) + columns - 1) // columns
    row_setting, default_rows = _decal_library_row_setting(context)
    return min(getattr(wm, row_setting) or default_rows, row_count), row_count


class _LibraryScrollPosition:
    def __init__(self):
        self.first_row = 0
        self.collection_filter = None


def _library_scroll_position(context):
    region = getattr(context, "region", None)
    scene = getattr(context, "scene", None)
    if region is None or scene is None or not hasattr(region, "as_pointer"):
        return _LibraryScrollPosition()
    key = (region.as_pointer(), scene.as_pointer(), _decal_library_names_view(context))
    if key not in _library_scroll_positions:
        _library_scroll_positions[key] = _LibraryScrollPosition()
    return _library_scroll_positions[key]


def _library_view_position(context, columns, visible_rows, total_rows):
    position = _library_scroll_position(context)
    collection_filter = (
        getattr(context.scene, "bam_decalit_saved_collection", SAVED_COLLECTION_SCENE),
        context.window_manager.bam_decalit_library_search.strip().casefold(),
        columns,
    )
    if position.collection_filter != collection_filter:
        position.collection_filter = collection_filter
        position.first_row = 0
    position.first_row = _clamp_library_row(position.first_row, visible_rows, total_rows)
    return position


def _library_grid_active_index(_scene):
    # Retain the legacy UIList's session-only index property for existing callers.
    return -1


def _clamp_library_row(row, visible_rows, total_rows):
    return max(0, min(row, total_rows - visible_rows))


def _scroll_library_to(context, row, position, visible_rows, total_rows):
    position.first_row = _clamp_library_row(row, visible_rows, total_rows)
    if context.area is not None:
        context.area.tag_redraw()


def _library_row_pixels(context, card_height):
    view = context.region.view2d
    height = (card_height + DECAL_LIBRARY_ROW_GAP_UNITS) * 20.0 * (context.preferences.system.ui_scale or 1.0)
    start = view.view_to_region(0, 0, clip=False)[1]
    end = view.view_to_region(0, height, clip=False)[1]
    return max(1.0, abs(end - start))


def _library_selection_color(_wm):
    return bpy.context.preferences.themes[0].user_interface.wcol_regular.inner_sel[:3]


def _library_grip_color(wm):
    if wm.bam_decalit_library_resizing:
        return tuple(channel * 0.75 for channel in _library_selection_color(wm))
    return DECAL_LIBRARY_CARD_COLOR


def _library_scroll_gutter_color(_wm):
    return bpy.context.preferences.themes[0].user_interface.wcol_scroll.inner[:3]


def _library_scroll_track_color(wm):
    gutter = _library_scroll_gutter_color(wm)
    thumb = _library_scroll_thumb_color(wm)
    return tuple(base * 0.70 + accent * 0.30 for base, accent in zip(gutter, thumb))


def _library_scroll_thumb_color(_wm):
    return bpy.context.preferences.themes[0].user_interface.wcol_scroll.item[:3]


def _page_library(pressed, page):
    if pressed:
        bpy.ops.bam_decalit.scroll_library("INVOKE_DEFAULT", page=page)


def _hovered_library_card(context):
    hovered = getattr(context, "property", None)
    if hovered:
        owner, path, _index = hovered
        if owner == context.scene and path and path.startswith("bam_decalit_decals["):
            item_path, _separator, identifier = path.rpartition(".")
            if identifier == "bam_decalit_library_card_hit":
                return owner.path_resolve(item_path, False)
    return None


def _library_wheel_target(context):
    hovered = getattr(context, "property", None)
    if hovered:
        path = hovered[1] or ""
        if path in _LIBRARY_SCROLL_BUTTONS or path.endswith("bam_decalit_library_card_hit"):
            return True
    return decal_library_context_index(context) >= 0


def _library_hover_cursor(context):
    hovered = getattr(context, "property", None)
    if not hovered:
        return None
    owner, path, _index = hovered
    parent_path, _separator, name = (path or "").rpartition(".")
    if name in {_LIBRARY_RESIZE_BUTTON, _LIBRARY_THUMB_BUTTON}:
        return "SCROLL_Y"
    if name == "bam_decalit_library_card_hit":
        return None if _decal_library_names_view(context) else "HAND"
    if name in {
        "bam_decalit_library_scroll_backdrop",
        "bam_decalit_library_selection_color",
        "bam_decalit_library_card_color",
        "bam_decalit_library_grip_color",
        "bam_decalit_library_scroll_track_color",
        "bam_decalit_library_scroll_thumb_color",
    }:
        return None
    if not name.startswith("bam_decalit_"):
        return None
    try:
        data = owner.path_resolve(parent_path, False) if parent_path else owner
        prop = data.bl_rna.properties.get(name)
    except (ReferenceError, ValueError):
        return None
    if prop is not None and prop.type == "STRING":
        return "TEXT"
    if prop is not None and prop.type in {"FLOAT", "INT"}:
        return "SCROLL_X"
    if prop is not None and prop.type == "BOOLEAN" and name not in {
        "bam_decalit_library_scroll_page_up",
        "bam_decalit_library_scroll_page_down",
    }:
        return None
    return "HAND_POINT"


def _start_library_pointer_watchers():
    windows = tuple(_library_pointer_windows.values())
    _library_pointer_windows.clear()
    for window in windows:
        try:
            with bpy.context.temp_override(window=window):
                bpy.ops.bam_decalit.watch_library_pointer("INVOKE_DEFAULT")
        except (ReferenceError, RuntimeError):
            continue


def _ensure_library_pointer_watcher(window):
    if bpy.app.background or window is None or window.as_pointer() in _library_pointer_watchers:
        return
    _library_pointer_windows[window.as_pointer()] = window
    if not bpy.app.timers.is_registered(_start_library_pointer_watchers):
        bpy.app.timers.register(_start_library_pointer_watchers)


@bpy.app.handlers.persistent
def _clear_library_pointer_watchers(_dummy):
    for watcher in _library_pointer_watchers.values():
        try:
            watcher._clear_card()
            watcher._set_hover_cursor(None)
        except ReferenceError:
            continue
    _library_pointer_watchers.clear()
    _library_pointer_windows.clear()
    if bpy.app.timers.is_registered(_start_library_pointer_watchers):
        bpy.app.timers.unregister(_start_library_pointer_watchers)


def _draw_drag_thumbnail():
    context = bpy.context
    if not context.area or not context.window:
        return
    watcher = _library_pointer_watchers.get(context.window.as_pointer())
    if watcher and watcher.dragging and watcher.card_area == context.area:
        owner = watcher
    else:
        owner = sidebar_drag_session(context)
        if not owner or owner.target is not None:
            return
    image = getattr(owner, "drag_image", None)
    if image is not None:
        BAM_library_tooltip.draw_drag_thumbnail(context, image, owner.drag_mouse)


class BAM_DECALIT_OT_watch_library_pointer(bpy.types.Operator):
    bl_idname = "bam_decalit.watch_library_pointer"
    bl_label = "Track Decal Library Pointer"
    bl_options = {"INTERNAL"}

    def invoke(self, context, _event):
        self.window = context.window
        self.window_id = self.window.as_pointer()
        if self.window_id in _library_pointer_watchers:
            return {"CANCELLED"}
        self.card = None
        self.card_edit_session = None
        self.dragging = False
        self.hover_cursor = None
        self.hover_region = None
        _library_pointer_watchers[self.window_id] = self
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if _library_pointer_watchers.get(self.window_id) is not self:
            return {"CANCELLED", "PASS_THROUGH"}
        if self.card is not None:
            return self._modal_card(context, event)
        if self.hover_cursor and (
            event.type == "WINDEACTIVATE"
            or not is_mouse_in_region(event.mouse_x, event.mouse_y, self.hover_region)
        ):
            self._set_hover_cursor(None)
        if event.type != "LEFTMOUSE" or event.value != "PRESS":
            return {"PASS_THROUGH"}
        for area in self.window.screen.areas:
            if area.type != "VIEW_3D" or not is_mouse_in_region(event.mouse_x, event.mouse_y, area):
                continue
            for region in area.regions:
                if region.type != "UI" or not is_mouse_in_region(event.mouse_x, event.mouse_y, region):
                    continue
                with context.temp_override(window=self.window, area=area, region=region):
                    return self._press_sidebar(context, event, area, region)
        return {"PASS_THROUGH"}

    def _press_sidebar(self, context, event, area, region):
        hovered = getattr(context, "property", None)
        path = hovered[1] if hovered else ""
        if path == _LIBRARY_THUMB_BUTTON:
            self._set_hover_cursor(None)
            result = bpy.ops.bam_decalit.scroll_library("INVOKE_DEFAULT")
        elif path == _LIBRARY_RESIZE_BUTTON:
            self._set_hover_cursor(None)
            result = bpy.ops.bam_decalit.resize_library("INVOKE_DEFAULT")
        else:
            item = _hovered_library_card(context)
            if item is None:
                return {"PASS_THROUGH"}
            preview = active_scene_preview(context.scene)
            edit_session = sidebar_edit_session(context, preview) if preview is not None else None
            if preview is not None and edit_session is None:
                return {"PASS_THROUGH"}
            self._set_hover_cursor(None)
            self.card = item
            self.card_ctrl = event.ctrl
            self.card_shift = event.shift
            self.card_edit_session = edit_session
            if edit_session is not None:
                edit_session._sidebar_card_held = True
            self.card_scene = context.scene
            self.card_area = area
            self.card_region = region
            self.start_mouse = (event.mouse_x, event.mouse_y)
            return {"RUNNING_MODAL"}
        return {"RUNNING_MODAL"} if "RUNNING_MODAL" in result else {"PASS_THROUGH"}

    def _modal_card(self, context, event):
        if event.type == "WINDEACTIVATE" or (event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS"):
            self._clear_card()
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            if not self.dragging and is_mouse_in_region(event.mouse_x, event.mouse_y, self.card_region):
                index = decal_library_item_index(self.card_scene, self.card)
                if index >= 0 and context.scene == self.card_scene:
                    if self.card_ctrl or self.card_shift:
                        select_library_cards(context, index, ctrl=self.card_ctrl, shift=self.card_shift)
                    elif self.card_edit_session is None:
                        bpy.ops.bam_decalit.select_decal(index=index)
                    else:
                        select_decal_index(context, index)
                    self.card_area.tag_redraw()
            self._clear_card()
            return {"RUNNING_MODAL"}
        if event.type not in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            return {"RUNNING_MODAL"}
        if not self.dragging:
            distance = max(abs(event.mouse_x - self.start_mouse[0]), abs(event.mouse_y - self.start_mouse[1]))
            if distance < context.preferences.inputs.drag_threshold_mouse:
                return {"RUNNING_MODAL"}
            self.dragging = True
            self.drag_image = BAM_library_tooltip.drag_image(self.card)
            self.window.cursor_modal_set("HAND_CLOSED")
        self.drag_mouse = (event.mouse_x, event.mouse_y)
        self.card_area.tag_redraw()
        region = next((part for part in self.card_area.regions if part.type == "WINDOW"), None)
        if region is not None:
            with context.temp_override(window=self.window, area=self.card_area, region=region):
                if not should_pass_through_event_outside_view(context, event, drag_mode=None):
                    index = decal_library_item_index(context.scene, self.card)
                    edit_session = self.card_edit_session
                    image = self.drag_image
                    self._clear_card()
                    if index >= 0:
                        if edit_session is None:
                            bpy.ops.bam_decalit.start_placement("INVOKE_DEFAULT", sidebar_decal_index=index)
                        else:
                            edit_session.start_sidebar_drag(context, event, index)
                        session = sidebar_drag_session(context)
                        if session is not None:
                            session.drag_image = image
                            session.drag_mouse = self.drag_mouse
        return {"RUNNING_MODAL"}

    def _set_hover_cursor(self, cursor, region=None):
        if cursor != self.hover_cursor:
            self.window.cursor_set(cursor or "DEFAULT")
            self.hover_cursor = cursor
        self.hover_region = region if cursor else None

    def _clear_card(self):
        if self.card_edit_session is not None:
            self.card_edit_session._sidebar_card_held = False
            self.card_edit_session = None
        if self.dragging:
            try:
                self.window.cursor_modal_restore()
                self.card_area.tag_redraw()
            except ReferenceError:
                pass
        self.drag_image = None
        self.dragging = False
        self.card = None


class BAM_DECALIT_OT_scroll_library(bpy.types.Operator):
    bl_idname = "bam_decalit.scroll_library"
    bl_label = "Scroll Decal Library"
    bl_description = "Drag the thumb to scroll the decal library. Escape cancels"
    bl_options = {"INTERNAL", "BLOCKING", "MODAL_PRIORITY"}

    page: bpy.props.IntProperty(default=0, min=-1, max=1, options={"SKIP_SAVE"})

    def invoke(self, context, event):
        if context.region is None or context.region.type != "UI":
            return {"CANCELLED"}
        columns, _preview_size, card_height = _decal_library_view_dimensions(context)
        self.visible_rows, self.total_rows = _decal_library_rows(context, columns)
        if self.visible_rows >= self.total_rows:
            return {"CANCELLED"}
        self.position = _library_view_position(context, columns, self.visible_rows, self.total_rows)
        self.first_row = self.position.first_row
        if self.page:
            self._scroll_to(context, self.first_row + self.page * self.visible_rows)
            return {"FINISHED"}
        self.confirm_value = "PRESS" if event.value == "RELEASE" else "RELEASE"
        self.initial_y = event.mouse_y
        self.pixels_per_row = _library_row_pixels(context, card_height) * self.visible_rows / self.total_rows
        context.window.cursor_modal_set("SCROLL_Y")
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _scroll_to(self, context, row):
        _scroll_library_to(context, row, self.position, self.visible_rows, self.total_rows)

    def modal(self, context, event):
        if (event.type == "LEFTMOUSE" and event.value == self.confirm_value) or event.type == "WINDOW_DEACTIVATE":
            context.window.cursor_modal_restore()
            return {"FINISHED"}
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            self._scroll_to(context, self.first_row)
            context.window.cursor_modal_restore()
            return {"CANCELLED"}
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            self._scroll_to(context, self.first_row + round((self.initial_y - event.mouse_y) / self.pixels_per_row))
        return {"RUNNING_MODAL"}


class BAM_DECALIT_OT_scroll_library_wheel(bpy.types.Operator):
    bl_idname = "bam_decalit.scroll_library_wheel"
    bl_label = "Scroll Decal Library"
    bl_options = {"INTERNAL"}

    direction: bpy.props.IntProperty(default=1, min=-1, max=1, options={"SKIP_SAVE"})

    def invoke(self, context, _event):
        if context.region is None or context.region.type != "UI" or not _library_wheel_target(context):
            return {"PASS_THROUGH"}
        columns, _preview_size, _card_height = _decal_library_view_dimensions(context)
        visible_rows, total_rows = _decal_library_rows(context, columns)
        if visible_rows >= total_rows:
            return {"PASS_THROUGH"}
        position = _library_view_position(context, columns, visible_rows, total_rows)
        _scroll_library_to(context, position.first_row + self.direction, position, visible_rows, total_rows)
        return {"FINISHED"}


class BAM_DECALIT_OT_hover_library_name(bpy.types.Operator):
    bl_idname = "bam_decalit.hover_library_name"
    bl_label = "Preview Decal Name"
    bl_options = {"INTERNAL"}

    def invoke(self, context, _event):
        if context.region is not None and context.region.type == "UI":
            watcher = _library_pointer_watchers.get(context.window.as_pointer())
            if watcher is not None and active_scene_preview(context.scene) is None:
                watcher._set_hover_cursor(_library_hover_cursor(context), context.region)
            if _decal_library_names_view(context):
                BAM_library_tooltip.request_name_hover(context, _hovered_library_card)
        return {"PASS_THROUGH"}


class BAM_DECALIT_OT_resize_library(bpy.types.Operator):
    bl_idname = "bam_decalit.resize_library"
    bl_label = "Resize Decal Library"
    bl_description = "Drag to resize the library. Click again to confirm if you released without moving"
    bl_options = {"INTERNAL", "BLOCKING", "MODAL_PRIORITY"}

    def invoke(self, context, event):
        region = context.region
        wm = context.window_manager
        if region is None or region.type != "UI" or wm.bam_decalit_library_resizing:
            return {"CANCELLED"}
        columns, _preview_size, card_height = _decal_library_view_dimensions(context)
        self.initial_rows, self.max_rows = _decal_library_rows(context, columns)
        if self.max_rows <= 1:
            return {"CANCELLED"}
        self.row_pixels = _library_row_pixels(context, card_height)
        self.row_setting, _default_rows = _decal_library_row_setting(context)
        self.initial_setting = getattr(wm, self.row_setting)
        self.current_rows = self.initial_rows
        self.initial_mouse_y = event.mouse_y
        self.holding_grip = event.value == "PRESS"
        self.grip_moved = False
        self.confirming = False
        context.window.cursor_modal_set("SCROLL_Y")
        self.owns_cursor = True
        wm.bam_decalit_library_resizing = True
        context.area.tag_redraw()
        wm.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if event.type == "WINDOW_DEACTIVATE":
            self._finish(context)
            return {"FINISHED"}
        if event.type == "LEFTMOUSE":
            if self.holding_grip and event.value == "RELEASE":
                self.holding_grip = False
                if self.grip_moved:
                    self._finish(context)
                    return {"FINISHED"}
            elif event.value in {"PRESS", "DOUBLE_CLICK"}:
                self.confirming = True
            elif self.confirming and event.value in {"RELEASE", "CLICK"}:
                self._finish(context)
                return {"FINISHED"}
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"} and not self.confirming:
            if abs(self.initial_mouse_y - event.mouse_y) >= context.preferences.inputs.drag_threshold_mouse:
                self.grip_moved = True
            delta = (self.initial_mouse_y - event.mouse_y) / self.row_pixels
            rows = max(1, min(self.max_rows, self.initial_rows + round(delta)))
            if rows != self.current_rows:
                self.current_rows = rows
                setattr(context.window_manager, self.row_setting, self.initial_setting if rows == self.initial_rows else rows)
                if context.area is not None:
                    context.area.tag_redraw()
        elif event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            self.cancel(context)
            return {"CANCELLED"}
        return {"RUNNING_MODAL"}

    def _finish(self, context):
        if self.owns_cursor:
            self.owns_cursor = False
            if context.window is not None:
                context.window.cursor_modal_restore()
        context.window_manager.bam_decalit_library_resizing = False
        if context.area is not None:
            context.area.tag_redraw()

    def cancel(self, context):
        setattr(context.window_manager, self.row_setting, self.initial_setting)
        self._finish(context)


class BAM_DECALIT_OT_select_library_name(bpy.types.Operator):
    bl_idname = "bam_decalit.select_library_name"
    bl_label = "Select Decal"
    bl_description = "Select this decal from the library"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty(default=-1, options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        decals = getattr(context.scene, "bam_decalit_decals", ())
        if not 0 <= properties.index < len(decals):
            return "Select a decal"
        item = decals[properties.index]
        if BAM_library_tooltip.request_preview(context, item):
            return "Click to select. Right-click for item actions."
        return item.name or "Select a decal"

    def execute(self, context):
        if not 0 <= self.index < len(context.scene.bam_decalit_decals):
            return {"CANCELLED"}
        select_decal_index(context, self.index)
        return {"FINISHED"}


class BAM_DECALIT_UL_decal_library(bpy.types.UIList):
    bl_idname = "BAM_DECALIT_UL_decal_library"
    _show_grid_filter = False

    def filter_items(self, context, data, propname):
        if self.list_id != DECAL_LIBRARY_GRID_ID:
            return [], []

        decals = getattr(data, propname)
        indices = _decal_library_indices(decals, context.window_manager.bam_decalit_library_search)

        columns, _preview_size, _card_height = _decal_library_view_dimensions(context)
        flags = [0] * len(decals)
        for anchor in indices[::columns]:
            flags[anchor] = self.bitflag_filter_item
        return flags, []

    def draw_filter(self, _context, layout):
        if self.list_id == DECAL_LIBRARY_GRID_ID:
            type(self)._show_grid_filter = True
        else:
            layout.prop(self, "filter_name", text="", icon="VIEWZOOM")

    def draw_item(self, context, layout, data, item, _icon, _active_data, _active_propname, index):
        if self.list_id == DECAL_LIBRARY_GRID_ID:
            self.draw_grid_row(context, layout, data, index)
            return

        icon = "TEXTURE" if item.object is not None or item.saved_path or item.saved_object_name else "ERROR"
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            layout.context_pointer_set("bam_decalit_library_item", item)
            row = layout.row(align=True)
            select_op = row.operator("bam_decalit.select_decal", text="", icon=icon, emboss=False)
            select_op.index = index
            row.label(text=item.name or "Decal", translate=False, **_decal_source_icon(item))
            if item.saved_collection != BUNDLED_COLLECTION:
                row.operator("bam_decalit.remove_decal", text="", icon="X", emboss=False).index = index
        elif self.layout_type == "GRID":
            layout.alignment = "CENTER"
            layout.label(text="", icon=icon)

    def draw_grid_row(self, context, layout, scene, anchor):
        columns, preview_size, tile_height = _decal_library_view_dimensions(context)
        indices = _decal_library_indices(scene.bam_decalit_decals, context.window_manager.bam_decalit_library_search)
        offset = (indices.index(anchor) // columns) * columns
        _draw_decal_library_row(context, layout, scene, indices[offset:offset + columns], columns, preview_size, tile_height)


def _draw_decal_library_row(context, layout, scene, indices, columns, preview_size, tile_height):
    grid = layout.grid_flow(columns=columns, row_major=True, even_columns=True, align=False)
    grid.emboss = "NORMAL"
    grid.ui_units_y = tile_height + DECAL_LIBRARY_ROW_GAP_UNITS
    wm = context.window_manager
    if _decal_library_names_view(context):
        for index in indices:
            item = scene.bam_decalit_decals[index]
            cell = grid.row(align=True)
            cell.context_pointer_set("bam_decalit_library_item", item)
            selected = item.bam_decalit_library_card_hit
            cell.prop(item, "bam_decalit_library_card_hit", text=item.name or "Decal", translate=False,
                      emboss=selected, toggle=True, **_decal_source_icon(item))
        for _ in range(columns - len(indices)):
            grid.label(text="")
        return

    for index in indices:
        item = scene.bam_decalit_decals[index]
        tile = grid.column(align=True)
        tile.ui_units_y = tile_height
        tile.context_pointer_set("bam_decalit_library_item", item)

        # Stack the swatch and hit target under the thumbnail without adding to row height.
        background = tile.column(align=True)
        background.ui_units_y = 0.001
        if item.bam_decalit_library_card_hit:
            border = background.column(align=True)
            border.ui_units_y = 0.001
            border.scale_y = tile_height
            border.prop(wm, "bam_decalit_library_selection_color", text="")
            background.separator(factor=0.26)
            fill = background.row(align=True)
            fill.scale_y = tile_height - 0.15
            fill.separator(factor=0.26)
            fill.prop(wm, "bam_decalit_library_card_color", text="")
            fill.separator(factor=0.26)
        else:
            background.scale_y = tile_height
            background.prop(wm, "bam_decalit_library_card_color", text="")
        button = tile.column(align=True)
        button.ui_units_y = 0.001
        button.scale_y = tile_height
        button.prop(item, "bam_decalit_library_card_hit", text="", toggle=True, emboss=False)

        content = tile.column(align=True)
        content.emboss = "NONE"
        card = content.box()
        icon_id = preview_display_icon_id(item)
        status_icon = {
            PREVIEW_STATUS_QUEUED: ("preview-queued", "TIME"),
            PREVIEW_STATUS_RENDERING: ("preview-rendering", "FILE_REFRESH"),
            PREVIEW_STATUS_FAILED: ("preview-failed", "ERROR"),
        }.get(item.preview_status)
        overlay = status_icon if icon_id else None
        preview = card.row(align=True)
        preview.alignment = "CENTER"
        if not icon_id:
            icon = status_icon[1] if status_icon else "IMAGE_DATA"
            icon_values = bpy.types.UILayout.bl_rna.functions["label"].parameters["icon"].enum_items
            icon_id = icon_values[icon].value
        preview.template_icon(icon_value=icon_id, scale=preview_size)

        actions = card.row(align=True)
        actions.label(text=item.name or "Decal", translate=False, **_decal_source_icon(item))
        if item.saved_collection != BUNDLED_COLLECTION:
            actions.operator("bam_decalit.remove_decal", text="", icon="X", emboss=False).index = index
        if overlay:
            # Keep the thumbnail, name and hit target in their usual positions.
            content.ui_units_y = 0.001
            badge = tile.column(align=True)
            badge.ui_units_y = tile_height
            badge.separator(factor=0.75)
            corner = badge.row(align=True)
            corner.alignment = "RIGHT"
            corner.label(text="", **_sidebar_icon(*overlay))
            corner.separator(factor=1.6)
            badge.separator(factor=max(0.01, (tile_height - 1.0) * 2.0))

    for _ in range(columns - len(indices)):
        grid.label(text="")


def _draw_decal_placement_controls(layout, context, compact):
    placement_mode = context.scene.bam_decalit_placement_mode or PROJECTION_MODE_TARGET
    label = decal_it_button_label(placement_mode)
    if compact:
        label = {PROJECTION_MODE_FAST: "Simple", PROJECTION_MODE_VOLUME: "Volume"}.get(placement_mode, label)
    place_row = layout.row(align=True)
    place_row.scale_y = 1.4
    place_op = place_row.operator(
        "bam_decalit.decal_it_or_edit",
        text=f"{label} / Edit",
        **_sidebar_icon(*PLACEMENT_ICONS[placement_mode]),
    )
    place_op.projection_mode = placement_mode
    actions = layout.row(align=True) if compact else place_row
    actions.menu(
        "BAM_DECALIT_MT_decal_it_mode", text="Mode" if compact else "", icon="NONE" if compact else "DOWNARROW_HLT",
    )
    bake_row = actions.row(align=True)
    bake_row.enabled = bool(selected_bam_decals(context))
    bake_row.operator("bam_decalit.bake_decal", text="Bake" if compact else "", **_sidebar_icon("bake", "CHECKMARK"))
    delete_row = actions.row(align=True)
    delete_row.enabled = bool(selected_deletable_decals(context))
    delete_row.operator("bam_decalit.delete_decals", text="", **_sidebar_icon("delete", "TRASH"))


def _draw_decal_library_footer(gallery, context, can_resize):
    wm = context.window_manager
    footer = gallery.row(align=True)
    footer.alignment = "CENTER"
    grip = footer.column(align=True)
    grip.ui_units_x = 2.6
    visual = grip.column(align=True)
    visual.ui_units_y = 0.001
    visual.separator(factor=0.2)
    pill_row = visual.row(align=True)
    pill_row.alignment = "CENTER"
    pill = pill_row.column(align=True)
    pill.ui_units_x = 1.8
    pill.scale_y = 0.5
    background = pill.column(align=True)
    background.ui_units_y = 0.001
    background.prop(wm, "bam_decalit_library_grip_color", text="")
    icon = pill.row(align=True)
    icon.alignment = "CENTER"
    icon.enabled = can_resize
    icon.label(text="", icon="GRIP")
    hit = grip.column(align=True)
    hit.scale_y = 0.9
    if can_resize:
        hit.prop(wm, _LIBRARY_RESIZE_BUTTON, text="", icon="BLANK1", toggle=True, emboss=False)
    else:
        hit.label(text="")


def _draw_decal_library_scrollbar(track, context, height, visible_rows, total_rows, first_row):
    wm = context.window_manager
    track.ui_units_x = DECAL_LIBRARY_SCROLL_GUTTER_UNITS
    rail_layer = track.column(align=True)
    rail_layer.ui_units_y = 0.001
    rail_row = rail_layer.row(align=True)
    rail_row.alignment = "CENTER"
    rail = rail_row.column()
    rail.ui_units_x = DECAL_LIBRARY_SCROLL_RAIL_UNITS
    rail_background = rail.column()
    rail_background.ui_units_y = 0.001
    rail_background.scale_y = height
    rail_background.prop(wm, "bam_decalit_library_scroll_track_color", text="")

    segment_height = height / total_rows
    if first_row:
        above_thumb = rail.column(align=True)
        above_thumb.ui_units_y = first_row * segment_height
        above_thumb.label(text="")
    thumb = rail.column()
    thumb.scale_y = visible_rows * segment_height
    thumb.prop(wm, "bam_decalit_library_scroll_thumb_color", text="")

    hit_start = max(0, first_row * segment_height - DECAL_LIBRARY_THUMB_HIT_PADDING)
    hit_end = min(height, (first_row + visible_rows) * segment_height + DECAL_LIBRARY_THUMB_HIT_PADDING)
    for name, size in (
        ("bam_decalit_library_scroll_page_up", hit_start),
        (_LIBRARY_THUMB_BUTTON, hit_end - hit_start),
        ("bam_decalit_library_scroll_page_down", height - hit_end),
    ):
        if size > 0:
            button = track.column(align=True)
            button.scale_y = size
            button.prop(wm, name, text="", icon="BLANK1", toggle=True, emboss=False)


def _draw_decal_library_grid(gallery, context):
    scene = context.scene
    wm = context.window_manager
    columns, preview_size, card_height = _decal_library_view_dimensions(context)
    indices = _decal_library_indices(scene.bam_decalit_decals, wm.bam_decalit_library_search)
    visible_rows, total_rows = _decal_library_rows(context, columns, indices)
    position = _library_view_position(context, columns, visible_rows, total_rows)
    if not visible_rows:
        gallery.label(text="No matching decals")
        return

    height = visible_rows * (card_height + DECAL_LIBRARY_ROW_GAP_UNITS)
    backdrop = gallery.column(align=True)
    backdrop.ui_units_y = 0.001
    backdrop.scale_y = height
    backdrop.prop(wm, "bam_decalit_library_scroll_backdrop", text="", toggle=True, emboss=False)
    overflow = visible_rows < total_rows
    # Reserve a fixed-width slot before the thumbnail rows are measured.
    width = _decal_library_width_units(context) + 2.0
    body = gallery
    if overflow:
        body = gallery.split(factor=1.0 - DECAL_LIBRARY_SCROLL_GUTTER_UNITS / width, align=True)
    cards = body.column(align=True)
    first = position.first_row
    for row in range(first, first + visible_rows):
        row_indices = indices[row * columns:(row + 1) * columns]
        _draw_decal_library_row(context, cards, scene, row_indices, columns, preview_size, card_height)
    if overflow:
        track_slot = body.row(align=True)
        track_slot.alignment = "LEFT"
        _draw_decal_library_scrollbar(track_slot.column(align=True), context, height, visible_rows, total_rows, first)
    _draw_decal_library_footer(gallery, context, total_rows > 1)


def _draw_decal_library_toolbar(gallery, context, item, compact):
    toolbar = gallery.row(align=True)
    wm = context.window_manager
    prefs = addon_preferences()
    if _decal_library_names_view(context):
        toolbar.prop(wm, "bam_decalit_library_search", text="", icon="VIEWZOOM", placeholder="Search Decals")
    elif prefs is not None:
        toolbar.prop(
            prefs, "bam_decalit_library_thumbnail_scale", text="Size" if compact else "Thumbnail Size", slider=True,
        )
    else:
        toolbar.separator_spacer()
    refresh = toolbar.row(align=True)
    refresh.enabled = item is not None and item.saved_collection != BUNDLED_COLLECTION
    refresh_op = refresh.operator(
        "bam_decalit.refresh_decal_preview", text="", **_sidebar_icon("refresh", "FILE_REFRESH"),
    )
    refresh_op.index = context.scene.bam_decalit_decal_index
    if not _decal_library_names_view(context):
        toolbar.prop(wm, "bam_decalit_library_show_search", text="", icon="VIEWZOOM", toggle=True)
    toolbar.prop(wm, "bam_decalit_library_names_view", text="", icon="LONGDISPLAY", toggle=True)
    settings = toolbar.row(align=True)
    settings.operator("wm.call_panel", text="", **_sidebar_icon("preview", "IMAGE_DATA")).name = (
        BAM_DECALIT_PT_preview_settings.bl_idname
    )


def _draw_empty_decal_library(gallery, compact):
    empty = gallery.box()
    empty.separator(factor=0.65)
    title = empty.row()
    title.alignment = "CENTER"
    title.label(text="No decals yet", icon="IMAGE_DATA")

    hint_lines = ("Add a decal", "or choose a collection") if compact else ("Add a decal or choose a collection",)
    hints = empty.column(align=True)
    hints.enabled = False
    for text in hint_lines:
        hint = hints.row()
        hint.alignment = "CENTER"
        hint.label(text=text)
    empty.separator(factor=0.65)


class BAM_DECALIT_MT_ray_visibility(bpy.types.Menu):
    bl_idname = "BAM_DECALIT_MT_ray_visibility"
    bl_label = "Ray Visibility"

    def draw(self, context):
        decals = selected_local_decals(context)
        if not decals:
            self.layout.label(text="Select a decal", icon="INFO")
            return
        for ray, label, _ in RAY_VISIBILITY_ITEMS:
            values = {getattr(obj, ray) for obj in decals}
            if len(values) > 1:
                icon = "REMOVE"
                label += " (Mixed)"
            else:
                icon = "CHECKBOX_HLT" if True in values else "CHECKBOX_DEHLT"
            self.layout.operator("bam_decalit.toggle_ray_visibility", text=label, icon=icon).ray = ray


class BAM_DECALIT_MT_decal_it_mode(bpy.types.Menu):
    bl_idname = "BAM_DECALIT_MT_decal_it_mode"
    bl_label = "Decal IT Mode"

    def draw(self, context):
        layout = self.layout
        current_mode = context.scene.bam_decalit_placement_mode or PROJECTION_MODE_TARGET
        for mode, icon in PLACEMENT_ICONS.items():
            label = decal_it_button_label(mode)
            if mode == PROJECTION_MODE_VOLUME:
                label += " — Beta"
            op = layout.operator(
                "bam_decalit.set_placement_mode", text=label, depress=mode == current_mode, **_sidebar_icon(*icon),
            )
            op.mode = mode


class BAM_DECALIT_MT_preview_background(bpy.types.Menu):
    bl_idname = "BAM_DECALIT_MT_preview_background"
    bl_label = "Preview Background"

    def draw(self, context):
        item = getattr(context, "bam_decalit_library_item", None)
        index = decal_library_item_index(context.scene, item)
        if index < 0:
            return
        self.layout.operator_context = "INVOKE_DEFAULT"
        for identifier, label, _description in PREVIEW_BACKGROUND_ITEMS:
            selected = item.preview_background == identifier
            op = self.layout.operator(
                "bam_decalit.set_preview_background",
                text=label,
                depress=selected,
                **_sidebar_icon(PREVIEW_BACKGROUND_ICONS[identifier], "RADIOBUT_ON" if selected else "RADIOBUT_OFF"),
            )
            op.index = index
            op.decal_id = item.decal_id
            op.background = identifier


class BAM_DECALIT_OT_spread_announcement(bpy.types.Operator):
    bl_idname = "bam_decalit.spread_announcement"
    bl_label = "Decal IT Spread"
    bl_description = "In future plans"

    @classmethod
    def poll(cls, _context: bpy.types.Context) -> bool:
        return False


class BAM_DECALIT_PT_preview_settings(bpy.types.Panel):
    bl_idname = "BAM_DECALIT_PT_preview_settings"
    bl_label = "Preview Settings"
    bl_space_type = "VIEW_3D"
    bl_region_type = "HEADER"
    bl_ui_units_x = 11

    def draw(self, context):
        prefs = addon_preferences()
        if prefs is not None:
            for label, prop_name in (
                ("Engine", "bam_decalit_preview_render_engine"),
                ("Default Background", "bam_decalit_default_preview_background"),
            ):
                row = self.layout.split(factor=0.52)
                row.label(text=label)
                row.prop(prefs, prop_name, text="")
        self.layout.prop(context.scene, "bam_decalit_preview_size", text="Preview Resolution")


def _indented_section_body(layout, compact, *, align=False):
    row = layout.row(align=True)
    row.separator(factor=2.0 if compact else 5.0, type="SPACE")
    return row.column(align=align)


class BAM_DECALIT_PT_panel(bpy.types.Panel):
    bl_label = "[BAM] Decalit"
    bl_idname = "BAM_DECALIT_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "[BAM] Decalit"

    def draw_header_preset(self, context):
        prefs_op = self.layout.operator(
            "preferences.addon_show",
            text="",
            icon="PREFERENCES",
            emboss=False,
        )
        prefs_op.module = addon_preferences_module_name()
        if _decal_library_width_units(context) >= 8.0:
            self.layout.label(text=addon_version_label())
            # Leave room for Blender's pin beside the panel drag handle.
            self.layout.separator(factor=1.5)

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        _ensure_library_pointer_watcher(getattr(context, "window", None))
        placement_mode = scene.bam_decalit_placement_mode or PROJECTION_MODE_TARGET
        compact = _decal_library_width_units(context) < 8.0

        col = layout.column(align=True)
        library_box = col.box()
        header = library_box.row(align=True)
        header.label(text="Decal Library")
        count = header.row(align=True)
        count.alignment = "RIGHT"
        count.label(text=str(len(scene.bam_decalit_decals)))

        item = active_decal_item(scene)
        preset_row = library_box.row(align=True)
        preset_row.prop(scene, "bam_decalit_saved_collection", text="")
        preset_row.operator("bam_decalit.create_decal_collection", text="", icon="ADD")
        delete_button = preset_row.row(align=True)
        collection = getattr(scene, "bam_decalit_saved_collection", SAVED_COLLECTION_SCENE)
        delete_button.enabled = collection not in {SAVED_COLLECTION_SCENE, BUNDLED_COLLECTION}
        delete_button.operator("bam_decalit.delete_decal_collection", text="", icon="TRASH")
        preset_row.operator("bam_decalit.open_decal_collection_folder", text="", icon="FILE_FOLDER")
        actions = library_box.row(align=True)
        width_units = _decal_library_width_units(context)
        maker_icon_only = width_units < 9.0
        add_label = "Add Decal to Library" if width_units >= 15.0 else "Add to Library"
        actions.operator("bam_decalit.add_decal", text=add_label, icon="ADD")
        actions.operator(
            "bam_decalit.atlas_start", text="" if maker_icon_only else "Decal Maker", icon="MOD_BOOLEAN",
        )

        gallery = library_box.column(align=True)
        _draw_decal_library_toolbar(gallery, context, item, compact)
        if item is None:
            _draw_empty_decal_library(gallery, compact)
        else:
            wm = context.window_manager
            if not _decal_library_names_view(context) and (
                wm.bam_decalit_library_show_search or wm.bam_decalit_library_search
            ):
                gallery.prop(wm, "bam_decalit_library_search", text="", icon="VIEWZOOM", placeholder="Search Decals")
            _draw_decal_library_grid(gallery, context)

        _draw_decal_placement_controls(library_box, context, compact)

        BAM_atlas_ui.draw_preparation(layout, context, compact, section_body=_indented_section_body)

        properties_header, properties = layout.panel("bam_decalit_properties", default_closed=True)
        properties_header.label(text="Decal Properties", **_sidebar_icon("properties", "DRIVER_DISTANCE"))
        if properties is not None:
            preview = active_scene_preview(scene)
            editing = preview is not None
            fields = _indented_section_body(properties, compact, align=True)
            dimension_row = fields.column(align=True) if compact else fields.row(align=True)
            dimension_row.enabled = editing
            dimension_row.prop(scene, "bam_decalit_width", text="Width")
            dimension_row.prop(scene, "bam_decalit_height", text="Height")
            projection_distance_row = fields.column(align=True) if compact else fields.row(align=True)
            distance_owner = scene if editing else active_bam_decal(context) or scene
            projection_distance_row.prop(distance_owner, "bam_decalit_cage", text="Depth")
            projection_distance_row.prop(distance_owner, "bam_decalit_offset", text="Offset")
            auto_offset_owner = preview or distance_owner
            show_layer_shortcut = not compact and auto_offset_owner.bam_decalit_auto_offset
            auto_offset_row = fields.row() if show_layer_shortcut else fields
            auto_offset_row.prop(auto_offset_owner, "bam_decalit_auto_offset")
            if show_layer_shortcut:
                shortcut = auto_offset_row.row()
                shortcut.alignment = "RIGHT"
                shortcut.label(text="Shift + Drag Z")

            fields.prop(scene, "bam_decalit_hide_new_backfaces")
            visibility = fields.column(align=True) if width_units < 13 else fields.row(align=True)
            decals = selected_local_decals(context)
            visibility.enabled = bool(decals)
            hidden = {decal_hides_backfaces(obj) for obj in decals}
            mixed = len(hidden) > 1
            visibility.operator(
                "bam_decalit.hide_backfaces", text="Hide Backfaces (Mixed)" if mixed else "Hide Backfaces",
                icon="REMOVE" if mixed else ("CHECKBOX_HLT" if True in hidden else "CHECKBOX_DEHLT"),
                depress=hidden == {True},
            )
            visibility.menu(BAM_DECALIT_MT_ray_visibility.bl_idname, text="Ray Visibility", icon="HIDE_OFF")

        surface_header, surface = layout.panel("bam_decalit_surface", default_closed=True)
        surface_header.label(text="Surface", **_sidebar_icon("surface", "MESH_GRID"))
        if surface is not None:
            surface = _indented_section_body(surface, compact)
            if placement_mode == PROJECTION_MODE_FAST:
                surface.prop(scene, "bam_decalit_simple_subdivide_level", text="Subdivide")
            else:
                surface.prop(scene, "bam_decalit_target_subdivide_level", text="Subdivide")
            geometry = surface.column(align=True)
            geometry.prop(scene, "bam_decalit_decals_trim", text="Trim Outside Surface")
            geometry.prop(scene, "bam_decalit_backface", text="Project onto Backfaces")
            geometry.prop(scene, "bam_decalit_triangulate", text="Triangulate")

            normals = surface.column(align=True)
            stack_labels = width_units < 13.0
            normals.use_property_split = not stack_labels
            normals.use_property_decorate = False
            normal_transfer_owner = normal_transfer_ui_owner(context)
            if stack_labels:
                normals.label(text="Normals")
            backend = normals.row(align=True)
            backend.prop(normal_transfer_owner, "bam_decalit_normal_transfer_backend", text="" if stack_labels else "Normals")
            backend.operator("bam_decalit.update_decal_normals", text="", icon="FILE_REFRESH")
            if stack_labels:
                normals.label(text="Mix Mode")
            normals.prop(
                normal_transfer_owner, "bam_decalit_normal_transfer_mix_mode", text="" if stack_labels else "Mix Mode",
            )

        viewport_header, viewport = layout.panel("bam_decalit_viewport", default_closed=True)
        viewport_header.label(text="Viewport", **_sidebar_icon("viewport", "VIEW3D"))
        if viewport is not None:
            controls = _indented_section_body(viewport, compact, align=True)
            controls.prop(scene, "bam_decalit_guides", text="Show Guides")
            controls.prop(scene, "bam_decalit_interactive_fast_preview", text="Fast Preview")
            controls.prop(scene, "bam_decalit_fast_align_scale", text="Scale with Fast Align")


classes = (
    BAM_DECALIT_UL_decal_library,
    BAM_DECALIT_OT_watch_library_pointer,
    BAM_DECALIT_OT_scroll_library,
    BAM_DECALIT_OT_scroll_library_wheel,
    BAM_DECALIT_OT_hover_library_name,
    BAM_DECALIT_OT_resize_library,
    BAM_DECALIT_OT_select_library_name,
    BAM_DECALIT_OT_spread_announcement,
    BAM_DECALIT_MT_ray_visibility,
    BAM_DECALIT_MT_decal_it_mode,
    BAM_DECALIT_MT_preview_background,
    BAM_DECALIT_PT_preview_settings,
    BAM_DECALIT_PT_panel,
)
_BUTTON_CONTEXT_DRAW_INSTALLED = False
_DECAL_LIBRARY_CONTEXT_DRAW_INSTALLED = False


def register():
    global _BUTTON_CONTEXT_DRAW_INSTALLED
    global _DECAL_LIBRARY_CONTEXT_DRAW_INSTALLED
    global _sidebar_previews
    BAM_library_tooltip.register()
    _sidebar_previews = bpy.utils.previews.new()
    for name in (
        "place", "simple", "volume", "refresh", "preview", "bake", "delete", "properties", "surface", "viewport",
        *PREVIEW_BACKGROUND_ICONS.values(),
        "preview-queued", "preview-rendering", "preview-failed",
        "library-bam", "library-user",
    ):
        path = SIDEBAR_ICON_DIR / f"{name}.png"
        if path.is_file():
            _sidebar_previews.load(name, str(path), "IMAGE")
    bpy.types.Scene.bam_decalit_library_grid_active_index = bpy.props.IntProperty(
        get=_library_grid_active_index,
        options={"SKIP_SAVE"},
    )
    bpy.types.WindowManager.bam_decalit_library_search = bpy.props.StringProperty(
        name="Search Decals", description="Filter the current decal collection by name",
        options={"SKIP_SAVE", "TEXTEDIT_UPDATE"},
    )
    bpy.types.WindowManager.bam_decalit_library_show_search = bpy.props.BoolProperty(
        name="Show Search", description="Show the decal library name filter", options={"SKIP_SAVE"},
    )
    bpy.types.WindowManager.bam_decalit_library_rows = bpy.props.IntProperty(min=0, options={"SKIP_SAVE"})
    bpy.types.WindowManager.bam_decalit_library_name_rows = bpy.props.IntProperty(min=0, options={"SKIP_SAVE"})
    bpy.types.WindowManager.bam_decalit_library_names_view = bpy.props.BoolProperty(
        name="List View",
        description="Show decal names in a compact list. Hover a name to see its thumbnail",
        update=BAM_library_tooltip.update_names_view,
        options={"SKIP_SAVE"},
    )
    bpy.types.WindowManager.bam_decalit_library_resizing = bpy.props.BoolProperty(
        description="Whether the library resize mode is active",
        options={"SKIP_SAVE"},
    )
    bpy.types.WindowManager.bam_decalit_library_card_color = bpy.props.FloatVectorProperty(
        size=3, subtype="COLOR_GAMMA", min=0.0, max=1.0,
        get=lambda _wm: DECAL_LIBRARY_CARD_COLOR,
        set=lambda _wm, _color: None,
        options={"SKIP_SAVE"},
    )
    bpy.types.WindowManager.bam_decalit_library_selection_color = bpy.props.FloatVectorProperty(
        size=3, subtype="COLOR_GAMMA", min=0.0, max=1.0,
        get=_library_selection_color,
        set=lambda _wm, _color: None,
        options={"SKIP_SAVE"},
    )
    bpy.types.WindowManager.bam_decalit_library_grip_color = bpy.props.FloatVectorProperty(
        size=3, subtype="COLOR_GAMMA", min=0.0, max=1.0,
        get=_library_grip_color,
        set=lambda _wm, _color: None,
        options={"SKIP_SAVE"},
    )
    for name, getter in (
        ("bam_decalit_library_scroll_gutter_color", _library_scroll_gutter_color),
        ("bam_decalit_library_scroll_track_color", _library_scroll_track_color),
        ("bam_decalit_library_scroll_thumb_color", _library_scroll_thumb_color),
    ):
        setattr(bpy.types.WindowManager, name, bpy.props.FloatVectorProperty(
            size=3, subtype="COLOR_GAMMA", min=0.0, max=1.0, get=getter, options={"SKIP_SAVE"},
            set=lambda _wm, _value: None,
        ))
    bpy.types.WindowManager.bam_decalit_library_scroll_thumb_drag = bpy.props.BoolProperty(
        description="Drag to scroll the decal library", get=lambda _wm: False, set=lambda _wm, _pressed: None,
        options={"SKIP_SAVE"},
    )
    bpy.types.WindowManager.bam_decalit_library_resize_hit = bpy.props.BoolProperty(
        description="Drag to resize the decal library", get=lambda _wm: False, set=lambda _wm, _pressed: None,
        options={"SKIP_SAVE"},
    )
    for name, description, setter in (
        ("bam_decalit_library_scroll_backdrop", "Click to deselect all. Scroll with the wheel",
         lambda _wm, pressed: clear_library_selection(bpy.context.scene) if pressed else None),
        ("bam_decalit_library_scroll_page_up", "Show earlier decals", lambda _wm, pressed: _page_library(pressed, -1)),
        ("bam_decalit_library_scroll_page_down", "Show later decals", lambda _wm, pressed: _page_library(pressed, 1)),
    ):
        setattr(bpy.types.WindowManager, name, bpy.props.BoolProperty(
            description=description, get=lambda _wm: False, set=setter, options={"SKIP_SAVE"},
        ))
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.app.handlers.load_pre.append(_clear_library_pointer_watchers)
    keyconfig = bpy.context.window_manager.keyconfigs.addon
    if keyconfig is not None:
        keymap = keyconfig.keymaps.new(name="View2D Buttons List", space_type="EMPTY")
        for event, direction in (("WHEELUPMOUSE", -1), ("WHEELDOWNMOUSE", 1)):
            item = keymap.keymap_items.new(BAM_DECALIT_OT_scroll_library_wheel.bl_idname, event, "PRESS")
            item.properties.direction = direction
            _library_wheel_keymaps.append((keymap, item))
        hover = keymap.keymap_items.new(BAM_DECALIT_OT_hover_library_name.bl_idname, "MOUSEMOVE", "ANY")
        _library_wheel_keymaps.append((keymap, hover))
    if not _DECAL_LIBRARY_CONTEXT_DRAW_INSTALLED:
        bpy.types.UI_MT_button_context_menu.prepend(decal_library_item_context_draw)
        _DECAL_LIBRARY_CONTEXT_DRAW_INSTALLED = True
    if not _BUTTON_CONTEXT_DRAW_INSTALLED:
        bpy.types.UI_MT_button_context_menu.append(decal_it_button_context_draw)
        _BUTTON_CONTEXT_DRAW_INSTALLED = True


def unregister():
    global _BUTTON_CONTEXT_DRAW_INSTALLED
    global _DECAL_LIBRARY_CONTEXT_DRAW_INSTALLED
    global _sidebar_previews
    BAM_library_tooltip.unregister()
    _clear_library_pointer_watchers(None)
    if _clear_library_pointer_watchers in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_clear_library_pointer_watchers)
    if _DECAL_LIBRARY_CONTEXT_DRAW_INSTALLED:
        try:
            bpy.types.UI_MT_button_context_menu.remove(decal_library_item_context_draw)
        except ValueError:
            pass
        _DECAL_LIBRARY_CONTEXT_DRAW_INSTALLED = False
    if _BUTTON_CONTEXT_DRAW_INSTALLED:
        try:
            bpy.types.UI_MT_button_context_menu.remove(decal_it_button_context_draw)
        except ValueError:
            pass
        _BUTTON_CONTEXT_DRAW_INSTALLED = False
    for keymap, item in _library_wheel_keymaps:
        try:
            keymap.keymap_items.remove(item)
        except (ReferenceError, RuntimeError):
            pass
    _library_wheel_keymaps.clear()
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
    if hasattr(bpy.types.Scene, "bam_decalit_library_grid_active_index"):
        del bpy.types.Scene.bam_decalit_library_grid_active_index
    for name in (
        *_LIBRARY_SCROLL_BUTTONS,
        _LIBRARY_RESIZE_BUTTON,
        "bam_decalit_library_show_search",
        "bam_decalit_library_scroll_gutter_color",
        "bam_decalit_library_scroll_track_color", "bam_decalit_library_scroll_thumb_color",
        "bam_decalit_library_grip_color",
        "bam_decalit_library_selection_color", "bam_decalit_library_card_color",
        "bam_decalit_library_resizing", "bam_decalit_library_rows", "bam_decalit_library_search",
        "bam_decalit_library_names_view", "bam_decalit_library_name_rows",
    ):
        if hasattr(bpy.types.WindowManager, name):
            delattr(bpy.types.WindowManager, name)
    if _sidebar_previews is not None:
        bpy.utils.previews.remove(_sidebar_previews)
        _sidebar_previews = None
    _library_scroll_positions.clear()
