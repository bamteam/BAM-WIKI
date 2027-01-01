from pathlib import Path
from textwrap import wrap

import blf
import bpy
import gpu
from bpy.app.handlers import persistent
from gpu_extras.presets import draw_texture_2d

from ..library.BAM_decal_library import preview_display_image_for_item
from ..shaders.BAM_sdf_shader import draw_sdf_round_rect


_watchers = {}
_draw_handle = None
_drag_handles = []


def drag_image(item):
    try:
        return preview_display_image_for_item(item)
    except (ReferenceError, RuntimeError, OSError, AttributeError):
        return None


def draw_drag_thumbnail(context, image, mouse):
    region = context.region
    x, y = mouse[0] - region.x, mouse[1] - region.y
    if not (0 <= x < region.width and 0 <= y < region.height):
        return
    scale = context.preferences.system.ui_scale or 1.0
    side = min(76 * scale, region.width - 8, region.height - 8)
    gap = 15 * scale
    if side < 24:
        return
    right = region.width
    if region.type == "WINDOW":
        for part in context.area.regions:
            if part.type == "UI" and part.width > 1:
                if part.x <= mouse[0] < part.x + part.width:
                    return
                if part.x > region.x:
                    right = min(right, part.x - region.x)
    x = x + gap if x + gap + side < right else x - gap - side
    y = y - gap - side if y > gap + side else y + gap
    x = max(2, min(x, right - side - 2))
    y = max(2, min(y, region.height - side - 2))
    previous = gpu.state.blend_get()
    try:
        w, h = image.size
        if not w or not h:
            return
        ratio = (side - 8 * scale) / max(w, h)
        w, h = w * ratio, h * ratio
        rect = dict(x_min=x, x_max=x+side, y_min=y, y_max=y+side, width=side, height=side)
        draw_sdf_round_rect(rect, (0.016, 0.016, 0.016, 0.88), 6 * scale,
                            border_width=scale, border_color=(0.22, 0.22, 0.22, 0.9))
        gpu.state.blend_set("ALPHA")
        draw_texture_2d(gpu.texture.from_image(image), (x+(side-w)/2, y+(side-h)/2), w, h,
                        is_scene_linear_with_rec709_srgb_target=not image.colorspace_settings.is_data)
    except (ReferenceError, RuntimeError):
        pass
    finally:
        gpu.state.blend_set(previous)


def request_preview(context, item):
    window = getattr(context, "window", None)
    region = getattr(context, "region", None)
    if window is None or region is None or region.type != "UI":
        return False
    watcher = _watchers.get(window.as_pointer())
    if watcher is None or watcher.mouse is None:
        return False
    x, y = watcher.mouse
    if not (region.x <= x < region.x + region.width and region.y <= y < region.y + region.height):
        return False
    view = next((part for part in context.area.regions if part.type == "WINDOW"), None)
    scale = context.preferences.system.ui_scale or 1.0
    if view is None or min(region.x - view.x, view.height) < 110.0 * scale:
        return False
    if not (item.preview_image_name and bpy.data.images.get(item.preview_image_name)):
        try:
            if not item.preview_path or not Path(item.preview_path).is_file():
                return False
        except OSError:
            return False
    watcher.request(context.area, region, item)
    return True


def request_name_hover(context, hovered_item):
    watcher = _watchers.get(context.window.as_pointer())
    if watcher is not None:
        watcher.clear()
        watcher.hover = (context.window, context.area, context.region, hovered_item)
        bpy.app.timers.register(watcher.timer, first_interval=0.45)


def _draw_preview():
    context = bpy.context
    if context.window is None or context.area is None:
        return
    watcher = _watchers.get(context.window.as_pointer())
    if watcher is None or watcher.image is None or context.area != watcher.area:
        return
    region = context.region
    scale = context.preferences.system.ui_scale or 1.0
    padding = 8.0 * scale
    line_height = 17.0 * scale
    available_width = watcher.sidebar_x - region.x - padding * 2.0
    if min(available_width, region.height) < 85.0 * scale:
        return

    try:
        image_width, image_height = watcher.image.size
    except ReferenceError:
        return
    if not image_width or not image_height:
        return
    blf.size(0, 13.0 * scale)
    title = " ".join(watcher.decal_name.split())
    widest_char = max((blf.dimensions(0, char)[0] for char in set(title)), default=1.0)
    line_width = min(285.0 * scale, available_width - padding * 2.0)
    lines = wrap(title, width=max(1, int(line_width / max(1.0, widest_char))))
    text_width = max((blf.dimensions(0, line)[0] for line in lines), default=0.0)
    hint = bpy.app.translations.pgettext_iface("Drag to place")
    hint_font = 11.0 * scale
    blf.size(0, hint_font)
    hint_width = blf.dimensions(0, hint)[0]
    text_height = line_height * (len(lines) + 1) + padding * 3.0
    mouse_y = watcher.mouse[1] - region.y
    # Blender's property tooltip opens below the row and can be clamped upward at the screen edge.
    native_tooltip_clearance = 130.0 * scale
    upper_start = max(mouse_y + padding * 2.0, native_tooltip_clearance)
    lower_end = mouse_y - native_tooltip_clearance
    top = min(region.height, watcher.sidebar_top - region.y)
    upper_space = top - padding - upper_start
    lower_space = lower_end - padding
    above = upper_space >= text_height + 56.0 * scale or upper_space >= lower_space
    vertical_space = upper_space if above else lower_space
    max_side = min(150.0 * scale, available_width - padding * 2.0)
    image_scale = min(max_side / max(image_width, image_height), (vertical_space - text_height) / image_height)
    if image_scale <= 0 or image_height * image_scale < 36.0 * scale:
        return
    image_width, image_height = image_width * image_scale, image_height * image_scale
    width = min(available_width, max(text_width, image_width, hint_width) + padding * 2.0)
    height = image_height + text_height
    x = watcher.sidebar_x - region.x - width - padding
    y = upper_start if above else lower_end - height
    rect = {"x_min": x, "x_max": x + width, "y_min": y, "y_max": y + height, "width": width, "height": height}

    previous_blend = gpu.state.blend_get()
    try:
        draw_sdf_round_rect(
            rect, (0.014, 0.014, 0.014, 0.97), 6.0 * scale,
            border_width=scale, border_color=(0.07, 0.07, 0.07, 1.0),
        )
        gpu.state.blend_set("ALPHA")
        texture = gpu.texture.from_image(watcher.image)
        draw_texture_2d(
            texture, (x + (width - image_width) * 0.5, y + padding + line_height), image_width, image_height,
            is_scene_linear_with_rec709_srgb_target=not watcher.image.colorspace_settings.is_data,
        )
        blf.clipping(0, x + padding, y, x + width - padding, y + height)
        blf.enable(0, blf.CLIPPING)
        blf.size(0, 13.0 * scale)
        blf.color(0, 0.94, 0.94, 0.94, 1.0)
        for index, line in enumerate(lines, 1):
            blf.position(0, x + padding, y + height - index * line_height, 0)
            blf.draw(0, line)
        blf.color(0, 0.68, 0.68, 0.68, 1.0)
        blf.size(0, hint_font)
        blf.position(0, x + padding, y + padding, 0)
        blf.draw(0, hint)
    except (ReferenceError, RuntimeError):
        # The library can replace its cached Image during a preview refresh.
        return
    finally:
        blf.disable(0, blf.CLIPPING)
        gpu.state.blend_set(previous_blend)


class BAM_DECALIT_OT_watch_library_tooltip(bpy.types.Operator):
    bl_idname = "bam_decalit.watch_library_tooltip"
    bl_label = "Watch Decal Library Tooltip"
    bl_options = {"INTERNAL"}

    def invoke(self, context, event):
        self.window_id = context.window.as_pointer()
        if self.window_id in _watchers:
            return {"CANCELLED"}
        self.mouse = None
        self.area = None
        self.image = None
        self.pending = None
        self.hover = None
        self.timer = self.load_preview
        _watchers[self.window_id] = self
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def request(self, area, sidebar, item):
        self.clear()
        self.area = area
        self.sidebar_x = sidebar.x
        self.sidebar_top = sidebar.y + sidebar.height
        self.decal_name = item.name or "Decal"
        self.pending = item
        bpy.app.timers.register(self.timer, first_interval=0.0)

    def load_preview(self):
        item, self.pending = self.pending, None
        hover, self.hover = self.hover, None
        if hover is not None:
            window, area, region, hovered_item = hover
            try:
                with bpy.context.temp_override(window=window, area=area, region=region):
                    item = hovered_item(bpy.context)
                    if item is not None:
                        self.area = area
                        self.sidebar_x = region.x
                        self.sidebar_top = region.y + region.height
                        self.decal_name = item.name or "Decal"
            except (ReferenceError, RuntimeError):
                return None
        if item is not None:
            try:
                self.image = preview_display_image_for_item(item)
                self.area.tag_redraw()
            except ReferenceError:
                self.image = None
                self.area = None
        return None

    def clear(self):
        self.pending = None
        self.hover = None
        if bpy.app.timers.is_registered(self.timer):
            bpy.app.timers.unregister(self.timer)
        if self.image is not None and self.area is not None:
            try:
                self.area.tag_redraw()
            except ReferenceError:
                pass
        self.image = None
        self.area = None

    def modal(self, context, event):
        if _watchers.get(self.window_id) is not self:
            return {"CANCELLED", "PASS_THROUGH"}
        if not getattr(context.window_manager, "bam_decalit_library_names_view", False):
            self.cancel(context)
            return {"CANCELLED", "PASS_THROUGH"}
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            mouse = (event.mouse_x, event.mouse_y)
            if self.mouse != mouse:
                self.clear()
                self.mouse = mouse
        elif event.type == "WINDOW_DEACTIVATE" or (
            event.value == "PRESS" and (
                event.type in {"LEFTMOUSE", "MIDDLEMOUSE", "RIGHTMOUSE", "ESC"}
                or event.type.startswith("WHEEL")
            )
        ):
            self.clear()
        return {"PASS_THROUGH"}

    def cancel(self, _context):
        if _watchers.get(self.window_id) is self:
            _watchers.pop(self.window_id)
            self.clear()


@persistent
def clear_tooltips(_dummy):
    for watcher in _watchers.values():
        watcher.clear()
    _watchers.clear()


def update_names_view(wm, context):
    if not wm.bam_decalit_library_names_view:
        clear_tooltips(None)
    elif not bpy.app.background and context.window is not None:
        for window in wm.windows:
            with context.temp_override(window=window):
                bpy.ops.bam_decalit.watch_library_tooltip("INVOKE_DEFAULT")


def register():
    global _draw_handle
    bpy.utils.register_class(BAM_DECALIT_OT_watch_library_tooltip)
    if not bpy.app.background:
        from .BAM_ui import _draw_drag_thumbnail
        for region in ("WINDOW", "UI"):
            handle = bpy.types.SpaceView3D.draw_handler_add(_draw_drag_thumbnail, (), region, "POST_PIXEL")
            _drag_handles.append((handle, region))
        _draw_handle = bpy.types.SpaceView3D.draw_handler_add(_draw_preview, (), "WINDOW", "POST_PIXEL")
    bpy.app.handlers.load_pre.append(clear_tooltips)


def unregister():
    global _draw_handle
    for handle, region in _drag_handles:
        bpy.types.SpaceView3D.draw_handler_remove(handle, region)
    _drag_handles.clear()
    clear_tooltips(None)
    if clear_tooltips in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(clear_tooltips)
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, "WINDOW")
        _draw_handle = None
    bpy.utils.unregister_class(BAM_DECALIT_OT_watch_library_tooltip)
