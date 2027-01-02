"""Quick entry to the existing decal editor from a viewport selection."""

from time import monotonic

import blf
import bpy
import gpu
from mathutils import Vector

from ..core.BAM_properties import preference_default
from ..modules import BAM_atlas_maker, BAM_placement_modal as placement
from . import BAM_overlay as hud


_redraw = set()
_ICON_SIZE = 16
_ICON_PADDING = 5
_LABEL_PADDING = hud.BOTTOM_OPTION_PADDING_X + 3
_FONT_SIZE = hud.BOTTOM_FONT_SIZE + 1


def _next_frame():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.as_pointer() in _redraw:
                area.tag_redraw()
    _redraw.clear()


def _measure(text, scale):
    blf.size(0, _FONT_SIZE * scale)
    return round(blf.dimensions(0, text)[0] + (hud.BOTTOM_TOOL_BUTTON_ICON_GAP + _LABEL_PADDING) * scale)


def _label(count):
    return 'Edit Decal' if count == 1 else f'Choose Decal ({count})'


def editable_selection(context):
    if (context.mode != 'OBJECT' or not context.space_data.overlay.show_overlays
            or not preference_default("bam_decalit_show_quick_edit", True)
            or context.window.as_pointer() in placement._placement_sessions
            or BAM_atlas_maker.session_for(context)):
        return []
    return [obj for obj in placement.selected_bam_decals(context)
            if obj.is_editable and not obj.library and not placement._is_baked_decal(obj)]


def selection_bounds(context, decals, bounds):
    """Project evaluated corners, ignoring boxes outside this viewport."""
    region = context.region
    view = context.region_data
    if not view:
        return None
    left, bottom, right, top = bounds
    graph = context.view_layer.depsgraph
    boxes = []
    for obj in decals:
        evaluated = obj.evaluated_get(graph)
        matrix = view.perspective_matrix @ evaluated.matrix_world
        points = [matrix @ Vector((*corner, 1.0)) for corner in evaluated.bound_box]
        if all(p.z < -p.w for p in points) or all(p.z > p.w for p in points):
            continue
        pixels = [((1 + p.x / p.w) * region.width / 2, (1 + p.y / p.w) * region.height / 2)
                  for p in points if p.w > 1e-6]
        if not pixels:
            continue
        xs, ys = zip(*pixels)
        if min(xs) <= right and max(xs) >= left and min(ys) <= top and max(ys) >= bottom:
            boxes.append((min(xs), min(ys), max(xs), max(ys)))
    if boxes:
        return tuple(fn(values) for fn, values in zip((min, min, max, max), zip(*boxes)))
    return None


def button_layout(bounds, bbox, scale, extra, *, navigation=False, label_width=None):
    left, bottom, right, top = bounds
    size = round(_ICON_SIZE * scale) + 2 * round(_ICON_PADDING * scale)
    pad = round(hud.BOTTOM_OPTIONS_PADDING_X * scale)
    gap = round(hud.BOTTOM_HINT_GAP * scale)
    if not bbox or min(right - left, top - bottom) < size + 2 * pad:
        return None
    y = min(max(round(bbox[3]) + gap, bottom + pad), top - pad - size)
    # Leave the view axis and Blender's camera/zoom/pan stack clickable.
    if navigation and y + size > top - 240 * scale:
        right -= round((90 if y + size > top - 95 * scale else 46) * scale)
        if right - left < size + 2 * pad:
            return None
    x = min(max(round(bbox[2]) + gap, left + pad), right - pad - size)
    needed = extra if label_width is None else label_width
    reverse = x + size + needed > right - pad
    if reverse and x - needed < left + pad:
        extra = 0
    rect = hud._overlay_rect(x - extra if reverse else x, y, size + extra, size)
    rect["icon_x"] = x
    rect["label_left"] = reverse
    return rect


class BAM_DECALIT_OT_quick_edit(bpy.types.Operator):
    bl_idname = "bam_decalit.quick_edit"
    bl_label = "Edit Decal"
    bl_description = "Open a selected decal in the viewport editor"
    bl_options = {'INTERNAL'}

    decal_name: bpy.props.StringProperty(options={'SKIP_SAVE'})

    def invoke(self, context, event):
        if not self.decal_name and event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.press = (event.mouse_x, event.mouse_y)
            context.window_manager.modal_handler_add(self)
            return {'RUNNING_MODAL'}
        return self.execute(context)

    def modal(self, context, event):
        if event.type in {'ESC', 'RIGHTMOUSE', 'WINDOW_DEACTIVATE'}:
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            if max(abs(event.mouse_x - self.press[0]), abs(event.mouse_y - self.press[1])) > 8 * context.preferences.system.ui_scale:
                return {'CANCELLED'}
            return self.execute(context)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        decals = editable_selection(context)
        if not self.decal_name and len(decals) > 1:
            bpy.ops.wm.call_menu(name=BAM_DECALIT_MT_edit_selected.bl_idname)
            return {'FINISHED'}
        obj = next((item for item in decals if not self.decal_name or item.name == self.decal_name), None)
        if obj is None:
            return {'CANCELLED'}
        previous = context.active_object
        selection = tuple(context.selected_objects)
        context.view_layer.objects.active = obj
        result = bpy.ops.bam_decalit.edit_placement('INVOKE_REGION_WIN')
        if 'RUNNING_MODAL' not in result:
            context.view_layer.objects.active = previous
            return {'CANCELLED'}
        session = placement._placement_sessions.get(context.window.as_pointer())
        if session:
            session._quick_selection = (obj, previous, selection)
        return {'FINISHED'}


class BAM_DECALIT_MT_edit_selected(bpy.types.Menu):
    bl_idname = "BAM_DECALIT_MT_edit_selected"
    bl_label = "Edit Selected Decal"

    def draw(self, context):
        self.layout.operator_context = 'INVOKE_REGION_WIN'
        for obj in sorted(editable_selection(context), key=lambda o: (o != context.active_object, o.name)):
            self.layout.operator("bam_decalit.quick_edit", text=obj.name,
                                 icon='RADIOBUT_ON' if obj == context.active_object else 'MESH_PLANE').decal_name = obj.name


class BAM_GT_decal_edit(bpy.types.Gizmo):
    bl_idname = "BAM_GT_decal_edit"
    __slots__ = ('progress', 'last_draw', 'expanded')

    def setup(self):
        self.progress = 0.0
        self.last_draw = monotonic()
        self.expanded = False

    def layout(self, context):
        decals = editable_selection(context)
        if not decals:
            return None, ''
        scale = context.preferences.system.ui_scale
        text = _label(len(decals))
        label_width = _measure(text, scale) if self.progress else 0
        extra = round(label_width * (1 - (1 - self.progress) ** 3))
        bounds = hud._overlay_view_bounds(context)
        rect = button_layout(bounds, selection_bounds(context, decals, bounds), scale, extra,
                             navigation=context.space_data.show_gizmo_navigate, label_width=label_width)
        return rect, text if rect and rect['width'] > rect['height'] and self.progress >= 0.75 else ''

    def test_select(self, context, location):
        rect, _ = self.layout(context)
        return 0 if hud._point_in_rect(location, rect) else -1

    def draw(self, context):
        now = monotonic()
        if self.expanded != self.is_highlight:
            self.expanded = self.is_highlight
            self.last_draw = now
        step = (now - self.last_draw) / 0.15 if context.preferences.view.smooth_view else 1.0
        self.last_draw = now
        self.progress = min(1, self.progress + step) if self.expanded else max(0, self.progress - step)
        if self.progress != float(self.expanded):
            _redraw.add(context.area.as_pointer())
            if not bpy.app.timers.is_registered(_next_frame):
                bpy.app.timers.register(_next_frame, first_interval=0.012)
        rect, text = self.layout(context)
        if not rect:
            return
        scale = context.preferences.system.ui_scale
        size = rect['height']
        center = (rect['icon_x'] + size / 2, rect['y_min'] + size / 2)
        blend, depth = gpu.state.blend_get(), gpu.state.depth_test_get()
        try:
            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('NONE')
            fill = hud.BOTTOM_OPTIONS_HOVER_COLOR if self.is_highlight else hud.BOTTOM_OPTIONS_COLOR
            hud._draw_round_rect(hud._shader(), rect, fill, hud.BOTTOM_OPTIONS_RADIUS * scale, border_width=scale)
            if not hud._draw_png_icon('BAM-Fold', center, round(_ICON_SIZE * scale)):
                hud._draw_overlay_text('B', hud._overlay_rect(rect['icon_x'], rect['y_min'], size, size), scale)
            if text:
                offset = _LABEL_PADDING * scale if rect['label_left'] else size + hud.BOTTOM_TOOL_BUTTON_ICON_GAP * scale
                hud._draw_overlay_text(text, rect, scale, x=rect['x_min'] + offset, font_size=_FONT_SIZE)
        finally:
            gpu.state.depth_test_set(depth)
            gpu.state.blend_set(blend)


class BAM_GGT_decal_edit(bpy.types.GizmoGroup):
    bl_idname = "BAM_GGT_decal_edit"
    bl_label = "BAM Decalit Quick Edit"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'PERSISTENT'}

    @classmethod
    def poll(cls, context):
        return bool(editable_selection(context))

    def setup(self, context):
        button = self.gizmos.new(BAM_GT_decal_edit.bl_idname)
        button.use_draw_hover = False
        button.use_tooltip = False
        button.target_set_operator("bam_decalit.quick_edit")


_CLASSES = (BAM_DECALIT_OT_quick_edit, BAM_DECALIT_MT_edit_selected, BAM_GT_decal_edit, BAM_GGT_decal_edit)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    if bpy.app.timers.is_registered(_next_frame):
        bpy.app.timers.unregister(_next_frame)
    _redraw.clear()
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
    hud._icon_texture_cache.pop('BAM-Fold', None)
