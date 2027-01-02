import bpy
import blf
import gpu
import math
from functools import partial
from pathlib import Path
from time import monotonic
from gpu_extras.batch import batch_for_shader
from gpu_extras.presets import draw_texture_2d
from mathutils import Matrix, Vector
from mathutils.geometry import tessellate_polygon
from bpy_extras import view3d_utils

from ..core.BAM_properties import DEFAULT_OVERLAY_DISTANCE, preference_default
from ..modules.BAM_operator_constants import AXIS_Z_ADJUST_CAGE, PROP_TARGET, decal_footprint_center
from .BAM_depth_guides import display_matrix, plane_corners, projection_guide_segments
from ..shaders.BAM_sdf_shader import (
    SDF_LINE_FRAGMENT_SOURCE,
    SDF_ROUND_RECT_AA_PAD,
    draw_sdf_polyline as _draw_sdf_polyline,
    draw_sdf_round_rect as _draw_sdf_round_rect,
    draw_sdf_segment as _draw_sdf_segment,
    sdf_round_rect_draw_data,
    sdf_segment_quad,
)


HANDLE_SIZE = 7.0
HIT_RADIUS = 18.0
EPSILON = 1e-6
ROTATION_LINE_OFFSET = 58.0
ROTATION_HANDLE_RADIUS = 11.0
FLIP_LINE_OFFSET = 48.0
FLIP_HANDLE_RADIUS = ROTATION_HANDLE_RADIUS
SIDE_SCALE_HANDLE_RADIUS = 16.0
SIDE_SCALE_ARROW_LENGTH = 22.0
SIDE_SCALE_ARROW_HEAD_LENGTH = 9.0
SIDE_SCALE_ARROW_HEAD_HALF_WIDTH = 5.0
SIDE_SCALE_COLOR = (1.0, 0.85, 0.15, 0.96)
APPLY_BUTTON_WIDTH = 94.0
APPLY_BUTTON_COMPACT_WIDTH = 58.0
APPLY_BUTTON_HEIGHT = 28.0
APPLY_BUTTON_RADIUS = 8.0
APPLY_BUTTON_BOTTOM_MARGIN = 18.0
APPLY_BUTTON_TEXT = "Apply"
APPLY_BUTTON_COLOR = (0.08, 0.66, 0.22, 0.72)
APPLY_BUTTON_HOVER_COLOR = (0.10, 0.82, 0.28, 0.86)
BOTTOM_OPTIONS_RADIUS = 12.0
BOTTOM_OPTIONS_PADDING_X = 4.0
BOTTOM_HINT_GAP = 6.0
BOTTOM_HINT_HEIGHT = 22.0
BOTTOM_OPTION_ITEM_GAP = 3.0
BOTTOM_OPTION_CHECKBOX_SIZE = 13.0
BOTTOM_OPTION_ITEM_HEIGHT = APPLY_BUTTON_HEIGHT
BOTTOM_OPTION_PADDING_X = 8.0
BOTTOM_OPTION_TEXT_GAP = 6.0
BOTTOM_TOOL_BUTTON_PADDING_X = 9.0
BOTTOM_TOOL_BUTTON_ICON_SIZE = 13.0
BOTTOM_TOOL_BUTTON_ICON_GAP = 6.0
BOTTOM_FONT_SIZE = 11.0
BOTTOM_OPTION_LABELS = {
    "carve": "Carve",
    "guides": "Guides",
    "decals_trim": "Trim",
    "backface": "Backfaces",
    "interactive_fast_preview": "Fast Preview",
}
BOTTOM_OPTION_CHECKBOXES = ("guides", "decals_trim", "backface", "interactive_fast_preview")
BOTTOM_TOOL_BUTTON_ICONS = {"carve": "SELECT_SUBTRACT"}
BOTTOM_OPTIONS_COLOR = (0.025, 0.041, 0.031, 0.66)
BOTTOM_OPTIONS_BORDER_COLOR = (0.53, 0.62, 0.55, 0.16)
BOTTOM_OPTIONS_HOVER_COLOR = (0.10, 0.15, 0.11, 0.55)
BOTTOM_CARVE_ACTIVE_COLOR = (0.08, 0.28, 0.68, 0.62)
BOTTOM_OPTION_BOX_COLOR = (0.032, 0.049, 0.038, 0.78)
BOTTOM_OPTION_BOX_ACTIVE_COLOR = (0.10, 0.77, 0.27, 0.88)
BOTTOM_OPTION_TEXT_COLOR = (0.94, 0.98, 0.95, 1.0)
BOTTOM_HINT_TEXT_COLOR = (0.75, 0.83, 0.77, 1.0)
OVERLAY_TOOLTIP_DELAY = 0.42
OVERLAY_TOOLTIPS = {
    "carve": "Draw a polygon to mask part of the decal.",
    "guides": "Show the projection grid, surface normals, and movement guides.",
    "decals_trim": "Remove decal geometry where projection misses the surface.",
    "backface": "Allow projection onto faces whose normals point away from the decal.",
    "interactive_fast_preview": "Use fast projection while editing. Rebuild the final surface after the interaction.",
    "apply": "Confirm the decal and exit. Shortcut: Enter.",
    "corner": "Drag to resize the decal from this corner. Hold Shift to resize around the center.",
    "side_scale": "Drag to resize along this axis. Hold Shift to resize around the center.",
    "rotate": "Drag to rotate the decal around its normal.",
    "flip": "Flip the decal horizontally.",
    "flip_vertical": "Flip the decal vertically.",
}
CARVE_SELECTION_FILL_COLOR = (1.0, 0.05, 0.02, 0.26)
CARVE_SELECTION_LINE_COLOR = (1.0, 0.05, 0.02, 0.88)
CARVE_RESTORE_FILL_COLOR = (0.08, 0.36, 1.0, 0.24)
CARVE_RESTORE_LINE_COLOR = (0.12, 0.52, 1.0, 0.9)
CARVE_DECAL_PREVIEW_ALPHA = 1.0
CARVE_DECAL_PREVIEW_FALLBACK_COLOR = (1.0, 1.0, 1.0, CARVE_DECAL_PREVIEW_ALPHA)
CARVE_DECAL_PREVIEW_GRID_STEPS = 16
CARVE_MASK_DARKEN_COLOR = (0.0, 0.0, 0.0, 0.46)
FRAME_COLOR = (0.1, 0.75, 1.0, 0.95)
STICKY_FRAME_COLOR = (0.1, 0.9, 0.32, 0.95)
CENTER_FRAME_COLOR = (0.1, 0.75, 1.0, 0.34)
BBOX_GRID_COLOR = (0.88, 0.92, 0.94, 0.1925)
BBOX_GRID_LINE_WIDTH = 1.15
BBOX_GRID_DASH_LENGTH = 14.0
BBOX_GRID_GAP_LENGTH = 8.0
ALIGNMENT_LINE_COLOR = (1.0, 0.86, 0.18, 0.92)
ALIGNMENT_LINE_WIDTH = 2.0
ALIGNMENT_DASH_LENGTH = 12.0
ALIGNMENT_GAP_LENGTH = 7.0
BBOX_GRID_FRACTIONS = (1.0 / 3.0, 2.0 / 3.0)
PROJECTED_OVERLAY_MARGIN_FACTOR = 8.0
PROJECTED_OVERLAY_MIN_LIMIT = 4096.0
CENTER_FRAME_SIZE_FACTOR = 0.38
CENTER_FRAME_LINE_WIDTH = 1.35
FRAME_LINE_WIDTH = 2.0
FRAME_LINE_FEATHER = 2.0
NORMAL_ARROW_COLOR = (0.18, 0.46, 1.0, 0.92)
NORMAL_ARROW_LENGTH = 105.0
NORMAL_ARROW_WORLD_LENGTH_FACTOR = 2.5  # Kept for clients of the public overlay facade.
NORMAL_ARROW_LINE_WIDTH = 2.0
NORMAL_ARROW_HEAD_LENGTH = 9.0
NORMAL_ARROW_HEAD_HALF_WIDTH = 5.0
NORMAL_ARROW_DASH_LENGTH = 10.0
NORMAL_ARROW_GAP_LENGTH = 6.0
PROJECTION_MISS_COLOR = (1.0, 0.49, 0.08, 0.96)
HUD_OFFSET_X = 18.0
HUD_OFFSET_Y = 20.0
HUD_PADDING_X = 10.0
HUD_PADDING_Y = 6.0
HUD_LINE_GAP = 4.0
HUD_RADIUS = 7.0
ICON_RESOURCES_DIR = Path(__file__).resolve().parents[1] / "resources" / "icons"
CONTROL_ICON_NAMES = {
    "rotate": "rotate_invert",
    "flip": "flip-vertical_invert",
    "flip_vertical": "flip-horizontal_invert",
    "corner": "square-rotated_yellow",
}
CONTROL_ICON_BACKGROUND_COLOR = (1.0, 0.85, 0.15, 0.95)
CONTROL_ICON_HOVER_BACKGROUND_COLOR = (1.0, 0.93, 0.28, 0.98)
CORNER_HOVER_UNDERLAY_COLOR = (0.03, 0.035, 0.035, 0.56)
CORNER_HOVER_UNDERLAY_SIZE = 34.0
CORNER_ICON_SIZE = 27.0
ROTATION_ICON_SIZE = 26.0
FLIP_ICON_SIZE = ROTATION_ICON_SIZE
FLIP_CONTROL_GAP = 8.0
MOVE_GUIDES_TEXT = (
    "Wheel: Scale  C+Wheel: Depth  O+Wheel: Offset  S+Wheel: Subdivide  "
    "Ctrl+Wheel: Rotate  R: Rotate  Shift+R: Gizmo"
)
MOVE_GUIDES_OFFSET_Y = 18.0
AXIS_GIZMO_LENGTH = 96.0
AXIS_GIZMO_HANDLE_RADIUS = 7.0
AXIS_GIZMO_HIT_RADIUS = 15.0
AXIS_GIZMO_LINE_WIDTH = 3.0
AXIS_GIZMO_MIN_Z_SCREEN_LENGTH = 8.0
AXIS_GIZMO_MIN_PLANE_VISIBILITY = 0.22
AXIS_GIZMO_PLANE_OFFSET = 18.0
AXIS_GIZMO_PLANE_SIZE = 13.0
AXIS_GIZMO_CENTER_SIZE = 21.0
AXIS_GIZMO_MODE_TRANSLATE = "TRANSLATE"
AXIS_GIZMO_MODE_ROTATE = "ROTATE"
AXIS_GIZMO_ROTATION_HIT_PREFIX = "ROTATE_"
AXIS_GIZMO_ROTATION_RADIUS = 38.0
AXIS_GIZMO_ROTATION_RADIUS_STEP = 8.0
AXIS_GIZMO_ROTATION_SEGMENTS = 18
AXIS_GIZMO_ROTATION_HIT_RADIUS = 8.0
AXIS_GIZMO_Z_TOOLTIP = "Z drag: Depth | Shift+Drag: Offset"
AXIS_GIZMO_COLORS = {
    "X": (1.0, 0.18, 0.14, 0.96),
    "Y": (0.2, 0.88, 0.28, 0.96),
    "Z": (0.18, 0.46, 1.0, 0.96),
}

_icon_texture_cache = {}
_image_texture_cache = {}
_texture_shader = None
_texture_shader_failed = False

TEXTURE_VERTEX_SOURCE = """
void main()
{
    v_uv = uv;
    v_uv_over_w = uv_over_w;
    v_inv_w = inv_w;
    gl_Position = ModelViewProjectionMatrix * vec4(pos.xy, 0.0, 1.0);
}
"""

TEXTURE_FRAGMENT_SOURCE = """
void main()
{
    vec2 sample_uv = abs(v_inv_w) > 1e-8 ? v_uv_over_w / v_inv_w : v_uv;
    vec4 color = texture(u_texture, sample_uv) * u_tint;
    if (u_alpha_mode > 0.5) {
        vec4 alpha_sample = texture(u_alpha_texture, sample_uv);
        float alpha_mask = alpha_sample.a;
        if (u_alpha_mode > 1.5) {
            alpha_mask = dot(alpha_sample.rgb, vec3(0.2126, 0.7152, 0.0722));
        }
        color.a *= clamp(alpha_mask, 0.0, 1.0);
    }
    color.a *= u_alpha;
    if (color.a <= 0.001) {
        discard;
    }
    FragColor = color;
}
"""

TEXTURE_VERTEX_SHADER = """
uniform mat4 ModelViewProjectionMatrix;
in vec2 pos;
in vec2 uv;
in vec2 uv_over_w;
in float inv_w;
out vec2 v_uv;
out vec2 v_uv_over_w;
out float v_inv_w;

void main()
{
    v_uv = uv;
    v_uv_over_w = uv_over_w;
    v_inv_w = inv_w;
    gl_Position = ModelViewProjectionMatrix * vec4(pos.xy, 0.0, 1.0);
}
"""

TEXTURE_FRAGMENT_SHADER = """
in vec2 v_uv;
in vec2 v_uv_over_w;
in float v_inv_w;
out vec4 FragColor;
uniform sampler2D u_texture;
uniform sampler2D u_alpha_texture;
uniform float u_alpha;
uniform float u_alpha_mode;
uniform vec4 u_tint;

void main()
{
    vec2 sample_uv = abs(v_inv_w) > 1e-8 ? v_uv_over_w / v_inv_w : v_uv;
    vec4 color = texture(u_texture, sample_uv) * u_tint;
    if (u_alpha_mode > 0.5) {
        vec4 alpha_sample = texture(u_alpha_texture, sample_uv);
        float alpha_mask = alpha_sample.a;
        if (u_alpha_mode > 1.5) {
            alpha_mask = dot(alpha_sample.rgb, vec3(0.2126, 0.7152, 0.0722));
        }
        color.a *= clamp(alpha_mask, 0.0, 1.0);
    }
    color.a *= u_alpha;
    if (color.a <= 0.001) {
        discard;
    }
    FragColor = color;
}
"""


def _shader():
    return gpu.shader.from_builtin("UNIFORM_COLOR")


def icon_path_for(icon_name):
    return ICON_RESOURCES_DIR / f"{icon_name}.png"


def icon_rect(center, size):
    center = Vector(center)
    size = float(size)
    half = size * 0.5
    return (center.x - half, center.y - half, size, size)


def _icon_rect_dict(center, size):
    x_min, y_min, width, height = icon_rect(center, size)
    return {
        "x_min": x_min,
        "x_max": x_min + width,
        "y_min": y_min,
        "y_max": y_min + height,
        "width": width,
        "height": height,
    }


def carve_mode_hud_text(is_erase=False):
    if is_erase:
        return "Erase Mask Mode\nRelease Ctrl for Mask Mode"
    return "Mask Mode\nHold Ctrl for Erase Mode"


def placement_projection_hud_text():
    return "Ctrl+Click: Move / Switch Surface | Shift+Click: Fast Align"


def placement_alignment_hud_text(scale_enabled=False):
    action = "Align + Scale Width" if scale_enabled else "Align Top Edge"
    return f"{action}\nLMB: Confirm | RMB: Cancel"


def should_draw_placement_projection_hint(
    has_target,
    is_locked,
    is_sticky_move,
    drag_mode,
    is_carve_mode=False,
    has_axis_tooltip=False,
):
    return bool(
        has_target
        and is_locked
        and not is_sticky_move
        and drag_mode is None
        and not is_carve_mode
        and not has_axis_tooltip
    )


def should_draw_cursor_hud(
    is_sticky_move,
    drag_mode,
    hud_text,
    hud_mouse,
    is_carve_mode=False,
):
    return bool(
        hud_text
        and hud_mouse is not None
        and (
            is_carve_mode
            or is_sticky_move
            or drag_mode in {"MOVE", "ROTATE", "ALIGN", "AXIS_MOVE", "AXIS_PLANE", "AXIS_SCALE", "SIDE_SCALE"}
        )
    )


def axis_gizmo_tooltip(hit_name, mode=AXIS_GIZMO_MODE_TRANSLATE, *, auto_offset=False):
    if mode == AXIS_GIZMO_MODE_ROTATE:
        if hit_name in {"ROTATE_X", "ROTATE_Y", "ROTATE_Z"}:
            return f"Rotate around {hit_name[-1]}"
        return None
    if hit_name == "Z" and auto_offset:
        return "Z drag: Depth | Shift+Drag: Layer"
    return {
        "Z": AXIS_GIZMO_Z_TOOLTIP,
        "XY": "Move in the XY plane",
        "XZ": "Move X + Depth",
        "YZ": "Move Y + Depth",
    }.get(hit_name)


def control_icon_uses_round_background(control_name):
    return str(control_name) in {"rotate", "flip", "flip_vertical"}


def control_icon_background_color(control_name, is_hovered):
    if control_icon_uses_round_background(control_name) and is_hovered:
        return CONTROL_ICON_HOVER_BACKGROUND_COLOR
    return CONTROL_ICON_BACKGROUND_COLOR


def control_icon_background_radius(icon_size):
    return float(icon_size) * 0.5


def corner_hover_underlay_color(is_hovered):
    if is_hovered:
        return CORNER_HOVER_UNDERLAY_COLOR
    return (0.0, 0.0, 0.0, 0.0)


def should_draw_move_guides(guides_enabled, is_move_mode):
    return bool(guides_enabled and is_move_mode)


def should_draw_bbox_grid(guides_enabled):
    return bool(guides_enabled)


def should_draw_normal_arrows(guides_enabled):
    return bool(guides_enabled)


def guide_text_position(corners):
    x_min = min(corner.x for corner in corners)
    y_min = min(corner.y for corner in corners)
    return Vector((x_min, y_min - MOVE_GUIDES_OFFSET_Y))


def center_square_from_corners(corners, size_factor=CENTER_FRAME_SIZE_FACTOR):
    if not corners or len(corners) != 4:
        return ()
    center = sum(corners, Vector((0.0, 0.0))) / 4.0
    x_axis = ((corners[1] + corners[2]) * 0.5) - ((corners[0] + corners[3]) * 0.5)
    y_axis = ((corners[2] + corners[3]) * 0.5) - ((corners[0] + corners[1]) * 0.5)
    if x_axis.length <= EPSILON or y_axis.length <= EPSILON:
        return ()
    side = min(x_axis.length, y_axis.length) * max(float(size_factor), 0.0)
    x_axis.normalize()
    y_axis.normalize()
    half_x = x_axis * side * 0.5
    half_y = y_axis * side * 0.5
    return (
        center - half_x - half_y,
        center + half_x - half_y,
        center + half_x + half_y,
        center - half_x + half_y,
    )


def bbox_subdivision_lines(corners, fractions=BBOX_GRID_FRACTIONS):
    if not corners or len(corners) != 4:
        return ()
    c0, c1, c2, c3 = (Vector(corner) for corner in corners)
    lines = []
    for fraction in fractions:
        t = max(0.0, min(1.0, float(fraction)))
        lines.append((c0.lerp(c1, t), c3.lerp(c2, t)))
    for fraction in fractions:
        t = max(0.0, min(1.0, float(fraction)))
        lines.append((c0.lerp(c3, t), c1.lerp(c2, t)))
    return tuple(lines)


def dashed_line_segments(start, end, dash_length=BBOX_GRID_DASH_LENGTH, gap_length=BBOX_GRID_GAP_LENGTH):
    start = Vector(start)
    end = Vector(end)
    direction = end - start
    length = direction.length
    if length <= EPSILON:
        return ()
    direction.normalize()
    dash_length = max(float(dash_length), 0.1)
    gap_length = max(float(gap_length), 0.0)
    step = dash_length + gap_length
    if step <= EPSILON:
        return ((start, end),)

    segments = []
    distance = 0.0
    while distance < length:
        dash_end = min(distance + dash_length, length)
        if dash_end > distance:
            segments.append((start + direction * distance, start + direction * dash_end))
        distance += step
    return tuple(segments)


def normal_arrow_geometry(
    start,
    projected_normal_point,
    length=None,
    head_length=NORMAL_ARROW_HEAD_LENGTH,
    head_half_width=NORMAL_ARROW_HEAD_HALF_WIDTH,
):
    start = Vector(start)
    direction = Vector(projected_normal_point) - start
    if direction.length <= EPSILON:
        return None
    direction.normalize()
    end = Vector(projected_normal_point) if length is None else start + direction * max(float(length), 0.0)
    rendered_length = (end - start).length
    perpendicular = Vector((-direction.y, direction.x))
    head_length = min(max(float(head_length), 0.0), rendered_length * 0.35)
    head_half_width = min(max(float(head_half_width), 0.0), rendered_length * 0.2)
    head_base = end - direction * head_length
    return {
        "start": start,
        "end": end,
        "head": (
            end,
            head_base + perpendicular * head_half_width,
            head_base - perpendicular * head_half_width,
        ),
    }


def perspective_foreshortened_length(world_direction, view_direction, full_length):
    world_direction = Vector(world_direction)
    view_direction = Vector(view_direction)
    full_length = max(float(full_length), 0.0)
    if world_direction.length <= EPSILON or view_direction.length <= EPSILON:
        return 0.0
    world_direction.normalize()
    view_direction.normalize()
    alignment = max(-1.0, min(1.0, world_direction.dot(view_direction)))
    return full_length * math.sqrt(max(0.0, 1.0 - alignment * alignment))


def overlay_distance_preference():
    try:
        return float(preference_default("bam_decalit_overlay_distance", DEFAULT_OVERLAY_DISTANCE))
    except (TypeError, ValueError):
        return DEFAULT_OVERLAY_DISTANCE


def overlay_display_matrix(decal, overlay_distance=None):
    if overlay_distance is None:
        overlay_distance = overlay_distance_preference()
    try:
        distance = float(overlay_distance)
    except (TypeError, ValueError):
        distance = DEFAULT_OVERLAY_DISTANCE
    return display_matrix(decal, distance, bpy.context.view_layer.depsgraph)


def center_square_world_corners(matrix, width, height, size_factor=CENTER_FRAME_SIZE_FACTOR):
    side = min(abs(float(width)), abs(float(height))) * max(float(size_factor), 0.0)
    if side <= EPSILON:
        return ()
    half = side * 0.5
    points = (
        (-half, -half, 0.0),
        (half, -half, 0.0),
        (half, half, 0.0),
        (-half, half, 0.0),
    )
    return tuple(matrix @ Vector(point) for point in points)


def center_square_screen_corners(context, decal, size_factor=CENTER_FRAME_SIZE_FACTOR):
    region = context.region
    rv3d = context.space_data.region_3d
    width = float(decal.get("bam_decalit_width", 1.0))
    height = float(decal.get("bam_decalit_height", 1.0))
    matrix = overlay_display_matrix(decal)
    corners = []
    for point in center_square_world_corners(matrix, width, height, size_factor):
        screen_point = view3d_utils.location_3d_to_region_2d(region, rv3d, point)
        if screen_point is None:
            return ()
        corners.append(screen_point)
    return tuple(corners)


def _normalized_2d(vector, fallback):
    result = Vector((float(vector.x), float(vector.y)))
    if result.length <= EPSILON:
        result = Vector(fallback)
    if result.length <= EPSILON:
        return Vector((1.0, 0.0))
    result.normalize()
    return result


def _fallback_z_screen_axis(x_axis, y_axis):
    candidate = _normalized_2d(Vector(x_axis) + Vector(y_axis), (1.0, 1.0))
    if abs(candidate.dot(x_axis)) > 0.96 or abs(candidate.dot(y_axis)) > 0.96:
        return _normalized_2d(Vector((-x_axis.y, x_axis.x)), (1.0, 1.0))
    return candidate


def axis_gizmo_from_screen_axes(
    center,
    x_axis,
    y_axis,
    z_axis=None,
    preserve_z_projection=False,
    display_lengths=None,
):
    center = Vector(center)
    projected_axes = {
        "X": Vector(x_axis),
        "Y": Vector(y_axis),
        "Z": Vector(z_axis) if z_axis is not None else Vector((0.0, 0.0)),
    }
    if preserve_z_projection:
        screen_axes = {
            axis_name: projected.normalized() if projected.length > EPSILON else Vector((0.0, 0.0))
            for axis_name, projected in projected_axes.items()
        }
    else:
        x_axis = _normalized_2d(projected_axes["X"], (1.0, 0.0))
        y_axis = _normalized_2d(projected_axes["Y"], (0.0, 1.0))
        screen_axes = {
            "X": x_axis,
            "Y": y_axis,
            "Z": _normalized_2d(projected_axes["Z"], _fallback_z_screen_axis(x_axis, y_axis)),
        }
    controls = {}
    for axis_name, screen_axis in screen_axes.items():
        length = AXIS_GIZMO_LENGTH
        if preserve_z_projection:
            if display_lengths is None:
                length = min(projected_axes[axis_name].length, AXIS_GIZMO_LENGTH)
            else:
                length = max(float(display_lengths.get(axis_name, 0.0)), 0.0)
        end = center + screen_axis * length
        controls[axis_name] = {
            "axis": axis_name,
            "start": center.copy(),
            "end": end,
            "handle_center": end.copy(),
            "screen_axis": screen_axis.copy(),
            "color": AXIS_GIZMO_COLORS[axis_name],
        }
    return controls


def axis_gizmo_from_corners(corners, z_axis=None):
    if not corners or len(corners) != 4:
        return None
    center = sum(corners, Vector((0.0, 0.0))) / 4.0
    x_axis = ((corners[1] + corners[2]) * 0.5) - ((corners[0] + corners[3]) * 0.5)
    y_axis = ((corners[2] + corners[3]) * 0.5) - ((corners[0] + corners[1]) * 0.5)
    if x_axis.length <= EPSILON or y_axis.length <= EPSILON:
        return None
    return axis_gizmo_from_screen_axes(center, x_axis, y_axis, z_axis)


def axis_gizmo_world_axis_points(matrix, width, height):
    width = max(abs(float(width)), 0.001)
    height = max(abs(float(height)), 0.001)
    z_length = max(width, height, 0.25)
    center = matrix @ Vector((0.0, 0.0, 0.0))
    return {
        "center": center,
        "X": matrix @ Vector((width, 0.0, 0.0)),
        "Y": matrix @ Vector((0.0, height, 0.0)),
        "Z": center + (matrix.to_3x3() @ Vector((0.0, 0.0, z_length))),
    }


def _projected_decal_axis_info(context, decal):
    region = context.region
    rv3d = context.space_data.region_3d
    width = float(decal.get("bam_decalit_width", 1.0))
    height = float(decal.get("bam_decalit_height", 1.0))
    matrix = overlay_display_matrix(decal)
    world_axes = axis_gizmo_world_axis_points(matrix, width, height)
    center = view3d_utils.location_3d_to_region_2d(region, rv3d, world_axes["center"])
    if center is None:
        return None
    projected = {}
    for axis_name in ("X", "Y", "Z"):
        point = view3d_utils.location_3d_to_region_2d(region, rv3d, world_axes[axis_name])
        if point is None:
            projected[axis_name] = Vector((0.0, 0.0))
            continue
        axis = point - center
        projected[axis_name] = axis if axis.length > EPSILON else Vector((0.0, 0.0))
    px_per_unit_x = projected["X"].length / max(abs(width), 0.001)
    px_per_unit_y = projected["Y"].length / max(abs(height), 0.001)
    z_axis = projected["Z"]
    view_direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, center)
    display_lengths = {}
    for axis_name, local_axis in (
        ("X", Vector((1.0, 0.0, 0.0))),
        ("Y", Vector((0.0, 1.0, 0.0))),
        ("Z", Vector((0.0, 0.0, 1.0))),
    ):
        world_direction = matrix.to_3x3() @ local_axis
        display_lengths[axis_name] = perspective_foreshortened_length(
            world_direction,
            view_direction,
            AXIS_GIZMO_LENGTH,
        )
    return center, projected["X"], projected["Y"], z_axis, px_per_unit_x, px_per_unit_y, display_lengths


def _distance_to_segment(point, start, end):
    segment = end - start
    length_sq = segment.length_squared
    if length_sq <= EPSILON:
        return (point - start).length, 0.0
    t = max(0.0, min(1.0, (point - start).dot(segment) / length_sq))
    closest = start + segment * t
    return (point - closest).length, t


def _axis_gizmo_plane_color(axis_a, axis_b, alpha=0.32):
    color_a = AXIS_GIZMO_COLORS[axis_a]
    color_b = AXIS_GIZMO_COLORS[axis_b]
    return (
        (color_a[0] + color_b[0]) * 0.5,
        (color_a[1] + color_b[1]) * 0.5,
        (color_a[2] + color_b[2]) * 0.5,
        float(alpha),
    )


def _axis_gizmo_plane_bases(gizmo):
    """Yield the projected local planes that have a usable screen footprint."""
    if not gizmo or not all(axis in gizmo for axis in ("X", "Y", "Z")):
        return
    projected = {
        axis: (gizmo[axis]["end"] - gizmo[axis]["start"]) / AXIS_GIZMO_LENGTH
        for axis in ("X", "Y", "Z")
    }
    signed_areas = {
        plane: projected[plane[0]].cross(projected[plane[1]])
        for plane in ("XY", "XZ", "YZ")
    }
    visible = [plane for plane, area in signed_areas.items() if abs(area) >= AXIS_GIZMO_MIN_PLANE_VISIBILITY]
    signs = dict.fromkeys(projected, 1)
    if len(visible) == 3:
        # Cross-product weights give three projected directions that surround
        # the pivot. Choose the equivalent octant with the fewest flipped axes.
        weights = (signed_areas["YZ"], -signed_areas["XZ"], signed_areas["XY"])
        octant = -1 if sum(weight > 0.0 for weight in weights) < 2 else 1
        signs = {axis: octant if weight > 0.0 else -octant for axis, weight in zip(projected, weights)}
    elif len(visible) == 2:
        shared = next(axis for axis in visible[0] if axis in visible[1])
        other_a, other_b = (next(axis for axis in plane if axis != shared) for plane in visible)
        side_a = projected[shared].cross(projected[other_a])
        side_b = projected[shared].cross(projected[other_b])
        if side_a * side_b > 0.0:
            # Keep the clearer plane aligned with the axis arrows.
            signs[other_a if abs(side_a) < abs(side_b) else other_b] = -1

    for plane in visible:
        axis_a, axis_b = plane
        normal = next(axis for axis in projected if axis not in plane)
        yield plane, normal, projected[axis_a] * signs[axis_a], projected[axis_b] * signs[axis_b], abs(signed_areas[plane])


def axis_gizmo_planes(gizmo):
    if not gizmo or "X" not in gizmo:
        return {}
    origin = gizmo["X"]["start"]
    planes = {}
    for plane_name, _normal, basis_a, basis_b, visibility in _axis_gizmo_plane_bases(gizmo):
        axis_a, axis_b = plane_name
        corner = origin + (basis_a + basis_b) * AXIS_GIZMO_PLANE_OFFSET
        edge_a = basis_a * AXIS_GIZMO_PLANE_SIZE
        edge_b = basis_b * AXIS_GIZMO_PLANE_SIZE
        corners = (
            corner,
            corner + edge_a,
            corner + edge_a + edge_b,
            corner + edge_b,
        )
        planes[plane_name] = {
            "plane": plane_name,
            "axes": (axis_a, axis_b),
            "corners": corners,
            "center": sum(corners, Vector((0.0, 0.0))) / 4.0,
            "screen_axes": (gizmo[axis_a]["screen_axis"].copy(), gizmo[axis_b]["screen_axis"].copy()),
            "color": _axis_gizmo_plane_color(axis_a, axis_b, alpha=0.22 + 0.10 * min(visibility / 0.5, 1.0)),
        }
    return planes


def axis_gizmo_center_handle(gizmo):
    if not gizmo or "X" not in gizmo:
        return None
    center = Vector(gizmo["X"]["start"])
    return {
        "name": "SCALE",
        "center": center,
        "rect": _icon_rect_dict(center, AXIS_GIZMO_CENTER_SIZE),
        "color": (1.0, 0.85, 0.15, 0.95),
    }


def _rotation_arc_points(center, basis_a, basis_b, radius):
    points = []
    for index in range(AXIS_GIZMO_ROTATION_SEGMENTS + 1):
        angle = math.pi * 0.5 * index / AXIS_GIZMO_ROTATION_SEGMENTS
        points.append(center + (basis_a * math.cos(angle) + basis_b * math.sin(angle)) * radius)
    return tuple(points)


def axis_gizmo_rotation_arcs(gizmo):
    if not gizmo or "X" not in gizmo:
        return {}
    center = gizmo["X"]["start"]
    arcs = {}
    radius_offsets = {"X": -AXIS_GIZMO_ROTATION_RADIUS_STEP, "Y": 0.0, "Z": AXIS_GIZMO_ROTATION_RADIUS_STEP}
    for _plane_name, axis_name, basis_a, basis_b, visibility in _axis_gizmo_plane_bases(gizmo):
        radius = AXIS_GIZMO_ROTATION_RADIUS + radius_offsets[axis_name]
        color = AXIS_GIZMO_COLORS[axis_name]
        arcs[axis_name] = {
            "axis": axis_name,
            "name": AXIS_GIZMO_ROTATION_HIT_PREFIX + axis_name,
            "center": center.copy(),
            "radius": radius,
            "points": _rotation_arc_points(center, basis_a, basis_b, radius),
            "color": (*color[:3], color[3] * (0.65 + 0.35 * min(visibility / 0.5, 1.0))),
        }
    return arcs


def axis_gizmo_rotation_hit(gizmo, mouse_coord):
    mouse = Vector(mouse_coord)
    hits = []
    for axis_name, arc in axis_gizmo_rotation_arcs(gizmo).items():
        points = arc["points"]
        best_distance = None
        for index in range(len(points) - 1):
            distance, _t = _distance_to_segment(mouse, points[index], points[index + 1])
            if best_distance is None or distance < best_distance:
                best_distance = distance
        if best_distance is not None and best_distance <= AXIS_GIZMO_ROTATION_HIT_RADIUS:
            hits.append((best_distance, AXIS_GIZMO_ROTATION_HIT_PREFIX + axis_name))
    if hits:
        return min(hits, key=lambda hit: hit[0])[1]
    return None


def axis_gizmo_axis_handle_hit(gizmo, mouse_coord):
    if not gizmo:
        return None
    mouse = Vector(mouse_coord)
    handle_hits = []
    for axis_name, control in gizmo.items():
        length = (control["end"] - control["start"]).length
        if length <= EPSILON:
            continue
        distance = (mouse - control["handle_center"]).length
        if distance <= min(AXIS_GIZMO_HIT_RADIUS, length * 0.5):
            handle_hits.append((distance, axis_name))
    if handle_hits:
        return min(handle_hits, key=lambda hit: hit[0])[1]
    return None


def axis_gizmo_axis_segment_hit(gizmo, mouse_coord):
    if not gizmo:
        return None
    mouse = Vector(mouse_coord)
    segment_hits = []
    for axis_name, control in gizmo.items():
        distance, t = _distance_to_segment(mouse, control["start"], control["end"])
        if 0.2 <= t <= 1.0 and distance <= AXIS_GIZMO_HIT_RADIUS * 0.65:
            segment_hits.append((distance, axis_name))
    if segment_hits:
        return min(segment_hits, key=lambda hit: hit[0])[1]
    return None


def axis_gizmo_axis_hit(gizmo, mouse_coord):
    return axis_gizmo_axis_handle_hit(gizmo, mouse_coord) or axis_gizmo_axis_segment_hit(gizmo, mouse_coord)


def axis_gizmo_hit(gizmo, mouse_coord, mode=AXIS_GIZMO_MODE_TRANSLATE):
    if not gizmo:
        return None
    mouse = Vector(mouse_coord)
    if mode == AXIS_GIZMO_MODE_ROTATE:
        return (
            axis_gizmo_axis_handle_hit(gizmo, mouse)
            or axis_gizmo_rotation_hit(gizmo, mouse)
            or axis_gizmo_axis_segment_hit(gizmo, mouse)
        )

    z_control = gizmo.get("Z")
    if z_control is not None:
        z_length = (z_control["end"] - z_control["start"]).length
        if 2.0 < z_length < AXIS_GIZMO_MIN_Z_SCREEN_LENGTH:
            if (mouse - z_control["handle_center"]).length <= AXIS_GIZMO_HIT_RADIUS:
                return "Z"
    center_handle = axis_gizmo_center_handle(gizmo)
    if center_handle and _point_in_rect(mouse, center_handle["rect"]):
        return "SCALE"
    planes = axis_gizmo_planes(gizmo)
    plane_hit = min(
        (name for name, plane in planes.items() if point_in_quad_2d(mouse, plane["corners"])),
        key=lambda name: (mouse - planes[name]["center"]).length_squared,
        default=None,
    )
    if plane_hit:
        return plane_hit

    return axis_gizmo_axis_hit(gizmo, mouse)


def axis_gizmo_triangle_points(control, radius):
    tip = Vector(control["handle_center"])
    direction = _normalized_2d(Vector(control["screen_axis"]), (1.0, 0.0))
    normal = Vector((-direction.y, direction.x))
    base_center = tip - direction * float(radius) * 1.65
    half_width = float(radius) * 0.9
    return (
        tip,
        base_center + normal * half_width,
        base_center - normal * half_width,
    )


def _build_runtime_texture_from_pixels(width, height, pixels):
    try:
        pixel_buffer = gpu.types.Buffer("FLOAT", int(width) * int(height) * 4, pixels)
        return gpu.types.GPUTexture((int(width), int(height)), format="RGBA16F", data=pixel_buffer)
    except Exception:
        return None


def _sanitize_icon_pixels(pixels):
    if pixels is None:
        return None
    cleaned_pixels = list(pixels)
    for index in range(0, len(cleaned_pixels), 4):
        if cleaned_pixels[index + 3] <= 0.0001:
            cleaned_pixels[index] = 0.0
            cleaned_pixels[index + 1] = 0.0
            cleaned_pixels[index + 2] = 0.0
    return cleaned_pixels


def get_png_icon_texture(icon_name):
    icon_name = str(icon_name)
    if icon_name in _icon_texture_cache:
        cache_entry = _icon_texture_cache[icon_name]
        if cache_entry is None:
            return None, 0, 0
        return cache_entry["texture"], cache_entry["width"], cache_entry["height"]

    path = icon_path_for(icon_name)
    if not path.exists():
        _icon_texture_cache[icon_name] = None
        return None, 0, 0

    image = None
    try:
        image = bpy.data.images.load(str(path), check_existing=False)
        width = int(getattr(image, "size", [0, 0])[0])
        height = int(getattr(image, "size", [0, 0])[1])
        pixels = getattr(image, "pixels", None)
        if width <= 0 or height <= 0 or pixels is None:
            _icon_texture_cache[icon_name] = None
            return None, 0, 0

        texture = _build_runtime_texture_from_pixels(width, height, _sanitize_icon_pixels(pixels[:]))
        if texture is None:
            _icon_texture_cache[icon_name] = None
            return None, 0, 0

        _icon_texture_cache[icon_name] = {"texture": texture, "width": width, "height": height}
        return texture, width, height
    except Exception:
        _icon_texture_cache[icon_name] = None
        return None, 0, 0
    finally:
        if image is not None:
            try:
                bpy.data.images.remove(image)
            except Exception:
                pass


def _draw_png_icon(icon_name, center, size):
    texture, _width, _height = get_png_icon_texture(icon_name)
    if texture is None:
        return False
    rect = icon_rect(center, size)
    try:
        draw_texture_2d(texture, (rect[0], rect[1]), rect[2], rect[3])
        return True
    except Exception:
        return False


def _principled_node(material):
    if material is None or material.node_tree is None:
        return None
    for node in material.node_tree.nodes:
        if getattr(node, "bl_idname", "") == "ShaderNodeBsdfPrincipled":
            return node
    return None


def _socket_identifier(socket):
    return str(getattr(socket, "identifier", getattr(socket, "name", "")))


def _image_alpha_mode_from_socket(socket):
    identifier = _socket_identifier(socket).upper()
    return "ALPHA" if identifier == "ALPHA" else "LUMINANCE"


def _output_socket_image(socket, visited):
    if socket is None:
        return None
    node = getattr(socket, "node", None)
    key = (id(node), _socket_identifier(socket))
    if key in visited:
        return None
    visited.add(key)
    node_type = getattr(node, "bl_idname", "")
    if node_type == "ShaderNodeTexImage" and getattr(node, "image", None) is not None:
        return {"image": node.image, "mode": _image_alpha_mode_from_socket(socket)}
    for input_socket in getattr(node, "inputs", []):
        result = _linked_image_from_socket(input_socket, visited)
        if result is not None:
            return result
    return None


def _linked_image_from_socket(socket, visited=None):
    if socket is None or not getattr(socket, "is_linked", False):
        return None
    if visited is None:
        visited = set()
    for link in socket.links:
        result = _output_socket_image(link.from_socket, visited)
        if result is not None:
            return result
    return None


def material_preview_base_color_image(material):
    principled = _principled_node(material)
    if principled is None:
        return None
    result = _linked_image_from_socket(principled.inputs.get("Base Color"))
    return result["image"] if result is not None else None


def material_preview_alpha_image(material):
    principled = _principled_node(material)
    if principled is None:
        return None
    return _linked_image_from_socket(principled.inputs.get("Alpha"))


def _material_image(material):
    if material is None or material.node_tree is None:
        return None
    base_image = material_preview_base_color_image(material)
    if base_image is not None:
        return base_image
    alpha_info = material_preview_alpha_image(material)
    alpha_image = alpha_info["image"] if alpha_info is not None else None
    for node in material.node_tree.nodes:
        if getattr(node, "bl_idname", "") == "ShaderNodeTexImage" and getattr(node, "image", None) is not None and node.image != alpha_image:
            return node.image
    return None


def decal_preview_image(decal):
    if decal is None or getattr(decal, "data", None) is None:
        return None
    for material in decal.data.materials:
        image = _material_image(material)
        if image is not None:
            return image
    return None


def _material_base_color(material):
    if material is None:
        return None
    if material.node_tree is not None:
        node = _principled_node(material)
        if node is not None:
            socket = node.inputs.get("Base Color")
            if socket is not None and hasattr(socket, "default_value"):
                return tuple(socket.default_value)
    if hasattr(material, "diffuse_color"):
        return tuple(material.diffuse_color)
    return None


def _clamp_alpha(value):
    return max(0.0, min(float(value), 1.0))


def _alpha_from_value(value):
    try:
        if isinstance(value, (int, float)):
            return _clamp_alpha(value)
        values = tuple(value)
    except Exception:
        return None
    if not values:
        return None
    if len(values) > 3:
        return _clamp_alpha(values[3])
    if len(values) == 1:
        return _clamp_alpha(values[0])
    return _clamp_alpha(sum(float(component) for component in values[:3]) / min(len(values), 3))


def _socket_default_alpha(socket):
    if socket is not None and hasattr(socket, "default_value"):
        return _alpha_from_value(socket.default_value)
    return None


def _color_ramp_alpha(color_ramp, factor):
    if color_ramp is None or not color_ramp.elements:
        return None
    factor = _clamp_alpha(factor)
    elements = sorted(color_ramp.elements, key=lambda element: element.position)
    previous = elements[0]
    for current in elements[1:]:
        if factor <= current.position:
            span = max(current.position - previous.position, 1e-8)
            blend = _clamp_alpha((factor - previous.position) / span)
            previous_alpha = previous.color[3] if len(previous.color) > 3 else 1.0
            current_alpha = current.color[3] if len(current.color) > 3 else 1.0
            return _clamp_alpha(previous_alpha + (current_alpha - previous_alpha) * blend)
        previous = current
    return _clamp_alpha(elements[-1].color[3] if len(elements[-1].color) > 3 else 1.0)


def _linked_socket_alpha(socket, visited=None):
    if socket is None or not getattr(socket, "is_linked", False):
        return None
    if visited is None:
        visited = set()
    for link in socket.links:
        alpha = _output_socket_alpha(link.from_socket, visited)
        if alpha is not None:
            return alpha
    return None


def _input_socket_alpha(socket, visited):
    linked_alpha = _linked_socket_alpha(socket, visited)
    if linked_alpha is not None:
        return linked_alpha
    return _socket_default_alpha(socket)


def _math_alpha(node, visited):
    operation = getattr(node, "operation", "")
    a = _input_socket_alpha(node.inputs[0], visited) if len(node.inputs) > 0 else None
    b = _input_socket_alpha(node.inputs[1], visited) if len(node.inputs) > 1 else None
    if a is None:
        return None
    if operation == "MULTIPLY" and b is not None:
        return _clamp_alpha(a * b)
    if operation == "ADD" and b is not None:
        return _clamp_alpha(a + b)
    if operation == "SUBTRACT" and b is not None:
        return _clamp_alpha(a - b)
    if operation == "DIVIDE" and b not in (None, 0.0):
        return _clamp_alpha(a / b)
    if operation == "MINIMUM" and b is not None:
        return _clamp_alpha(min(a, b))
    if operation == "MAXIMUM" and b is not None:
        return _clamp_alpha(max(a, b))
    if operation == "LESS_THAN" and b is not None:
        return 1.0 if a < b else 0.0
    if operation == "GREATER_THAN" and b is not None:
        return 1.0 if a > b else 0.0
    if operation == "POWER" and b is not None:
        return _clamp_alpha(a**b)
    if operation == "SINE":
        return _clamp_alpha(math.sin(a))
    if operation == "COSINE":
        return _clamp_alpha(math.cos(a))
    return _clamp_alpha(a)


def _output_socket_alpha(socket, visited):
    if socket is None:
        return None
    node = getattr(socket, "node", None)
    key = (id(node), getattr(socket, "identifier", getattr(socket, "name", "")))
    if key in visited:
        return None
    visited.add(key)
    node_type = getattr(node, "bl_idname", "")
    if node_type == "ShaderNodeValue":
        return _socket_default_alpha(socket)
    if node_type == "ShaderNodeRGB":
        return _socket_default_alpha(socket)
    if node_type == "ShaderNodeValToRGB":
        factor = _input_socket_alpha(node.inputs.get("Fac"), visited)
        if factor is not None:
            return _color_ramp_alpha(getattr(node, "color_ramp", None), factor)
        return None
    if node_type == "ShaderNodeMath":
        return _math_alpha(node, visited)
    if node_type == "ShaderNodeTexImage":
        return None
    return _socket_default_alpha(socket)


def _material_alpha(material):
    if material is None:
        return None
    if material.node_tree is not None:
        for node in material.node_tree.nodes:
            if getattr(node, "bl_idname", "") == "ShaderNodeBsdfPrincipled":
                alpha_socket = node.inputs.get("Alpha")
                linked_alpha = _linked_socket_alpha(alpha_socket)
                if linked_alpha is not None:
                    return linked_alpha
                if alpha_socket is not None and hasattr(alpha_socket, "default_value"):
                    return float(alpha_socket.default_value)
                color_socket = node.inputs.get("Base Color")
                if color_socket is not None and hasattr(color_socket, "default_value") and len(color_socket.default_value) > 3:
                    return float(color_socket.default_value[3])
    if hasattr(material, "diffuse_color") and len(material.diffuse_color) > 3:
        return float(material.diffuse_color[3])
    return None


def decal_preview_fallback_color(decal):
    tint = decal_preview_tint_color(decal)
    return (tint[0], tint[1], tint[2], tint[3] * CARVE_DECAL_PREVIEW_ALPHA)


def material_preview_tint_color(material):
    color = _material_base_color(material)
    if color is None:
        return (1.0, 1.0, 1.0, 1.0)
    alpha = _material_alpha(material)
    if alpha is None:
        alpha = float(color[3]) if len(color) > 3 else 1.0
    return (float(color[0]), float(color[1]), float(color[2]), alpha)


def decal_preview_tint_color(decal):
    if decal is not None and getattr(decal, "data", None) is not None:
        for material in decal.data.materials:
            color = _material_base_color(material)
            if color is not None:
                return material_preview_tint_color(material)
    return (1.0, 1.0, 1.0, 1.0)


def _library_preview_image(decal):
    if decal is None:
        return None
    try:
        from ..library.BAM_decal_library import preview_image_path_for_decal
    except Exception:
        return None
    path = preview_image_path_for_decal(decal)
    if not path:
        return None
    try:
        image = bpy.data.images.load(str(path), check_existing=True)
        return image
    except Exception:
        return None


def decal_preview_texture(decal):
    image = decal_preview_image(decal)
    if image is not None:
        return image, decal_preview_tint_color(decal)
    return None, decal_preview_tint_color(decal)


def carve_decal_preview_grid_uv_quads(steps=CARVE_DECAL_PREVIEW_GRID_STEPS):
    steps = max(1, int(steps))
    quads = []
    for y_index in range(steps):
        v0 = y_index / steps
        v1 = (y_index + 1) / steps
        for x_index in range(steps):
            u0 = x_index / steps
            u1 = (x_index + 1) / steps
            quads.append(((u0, v0), (u1, v0), (u1, v1), (u0, v1)))
    return quads


def get_image_texture(image):
    if image is None:
        return None
    width = int(getattr(image, "size", [0, 0])[0])
    height = int(getattr(image, "size", [0, 0])[1])
    if width <= 0 or height <= 0 or getattr(image, "pixels", None) is None:
        return None
    cache_key = (getattr(image, "name_full", image.name), width, height)
    if cache_key in _image_texture_cache:
        return _image_texture_cache[cache_key]
    try:
        texture = _build_runtime_texture_from_pixels(width, height, _sanitize_icon_pixels(image.pixels[:]))
    except Exception:
        texture = None
    _image_texture_cache[cache_key] = texture
    return texture


def _draw_control_round_background(shader, center, size, color):
    rect = _icon_rect_dict(center, size)
    _draw_round_rect(shader, rect, color, control_icon_background_radius(size))


def _draw_control_icon(shader, control_name, center, size, fallback_draw_fn=None, is_hovered=False):
    if control_icon_uses_round_background(control_name):
        _draw_control_round_background(
            shader,
            center,
            size,
            control_icon_background_color(control_name, is_hovered),
        )
    elif control_name == "corner" and is_hovered:
        _draw_control_round_background(
            shader,
            center,
            CORNER_HOVER_UNDERLAY_SIZE,
            corner_hover_underlay_color(True),
        )

    if _draw_png_icon(CONTROL_ICON_NAMES[control_name], center, size):
        return True

    if fallback_draw_fn is not None:
        shader.bind()
        fallback_draw_fn()
    return False


def _get_texture_shader():
    global _texture_shader
    global _texture_shader_failed

    if _texture_shader_failed:
        return None
    if _texture_shader is not None:
        return _texture_shader

    try:
        if hasattr(gpu.shader, "create_from_info") and hasattr(gpu.types, "GPUShaderCreateInfo") and hasattr(gpu.types, "GPUStageInterfaceInfo"):
            interface = gpu.types.GPUStageInterfaceInfo("bam_decalit_texture_iface")
            interface.smooth("VEC2", "v_uv")
            interface.smooth("VEC2", "v_uv_over_w")
            interface.smooth("FLOAT", "v_inv_w")
            shader_info = gpu.types.GPUShaderCreateInfo()
            shader_info.push_constant("MAT4", "ModelViewProjectionMatrix")
            shader_info.push_constant("FLOAT", "u_alpha")
            shader_info.push_constant("FLOAT", "u_alpha_mode")
            shader_info.push_constant("VEC4", "u_tint")
            shader_info.sampler(0, "FLOAT_2D", "u_texture")
            shader_info.sampler(1, "FLOAT_2D", "u_alpha_texture")
            shader_info.vertex_in(0, "VEC2", "pos")
            shader_info.vertex_in(1, "VEC2", "uv")
            shader_info.vertex_in(2, "VEC2", "uv_over_w")
            shader_info.vertex_in(3, "FLOAT", "inv_w")
            shader_info.vertex_out(interface)
            shader_info.fragment_out(0, "VEC4", "FragColor")
            shader_info.vertex_source(TEXTURE_VERTEX_SOURCE)
            shader_info.fragment_source(TEXTURE_FRAGMENT_SOURCE)
            _texture_shader = gpu.shader.create_from_info(shader_info)
        else:
            _texture_shader = gpu.types.GPUShader(TEXTURE_VERTEX_SHADER, TEXTURE_FRAGMENT_SHADER)
    except Exception:
        _texture_shader_failed = True
        _texture_shader = None
    return _texture_shader


def _draw_round_rect(shader, rect, color, radius, *, border_width=0.0, border_color=BOTTOM_OPTIONS_BORDER_COLOR):
    if _draw_sdf_round_rect(rect, color, radius, border_width=border_width, border_color=border_color):
        return
    shader.bind()
    batch = batch_for_shader(shader, "TRI_FAN", {"pos": rounded_rect_vertices(rect, radius)})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _overlay_rect(x, y, width, height):
    return {"x_min": x, "x_max": x + width, "y_min": y, "y_max": y + height, "width": width, "height": height}


def bottom_overlay_option_text_width(name, scale=1.0):
    blf.size(0, BOTTOM_FONT_SIZE * scale)
    return float(blf.dimensions(0, BOTTOM_OPTION_LABELS[name])[0])


def bottom_overlay_button_width(name, scale=1.0):
    icon_width = BOTTOM_TOOL_BUTTON_ICON_SIZE + BOTTOM_TOOL_BUTTON_ICON_GAP if name in BOTTOM_TOOL_BUTTON_ICONS else 0.0
    return (BOTTOM_TOOL_BUTTON_PADDING_X * 2.0 + icon_width) * scale + bottom_overlay_option_text_width(name, scale)


def bottom_overlay_option_width(name, scale=1.0):
    padding = BOTTOM_OPTION_PADDING_X * 2.0 + BOTTOM_OPTION_CHECKBOX_SIZE + BOTTOM_OPTION_TEXT_GAP
    return padding * scale + bottom_overlay_option_text_width(name, scale)


def bottom_overlay_layout(region_width, region_height, scale=1.0, bounds=None):
    left, bottom, right, top = bounds if bounds is not None else (0, 0, region_width, region_height)
    margin = 9.0 * scale
    pad = BOTTOM_OPTIONS_PADDING_X * scale
    gap = BOTTOM_OPTION_ITEM_GAP * scale
    height = APPLY_BUTTON_HEIGHT * scale
    available = right - left - (margin + pad) * 2.0
    widths = {"carve": bottom_overlay_button_width("carve", scale)}
    widths.update((name, bottom_overlay_option_width(name, scale)) for name in BOTTOM_OPTION_CHECKBOXES)
    widths["apply"] = APPLY_BUTTON_WIDTH * scale
    single_row_width = sum(widths.values()) + (len(widths) - 1) * gap
    compact_apply = single_row_width - (APPLY_BUTTON_WIDTH - APPLY_BUTTON_COMPACT_WIDTH) * scale <= available < single_row_width
    if compact_apply:
        widths["apply"] = APPLY_BUTTON_COMPACT_WIDTH * scale
    if available < max(widths.values()):
        return None

    rows = [[]]
    row_widths = [0.0]
    for name, width in widths.items():
        if row_widths[-1] + gap + width > available and rows[-1]:
            rows.append([])
            row_widths.append(0.0)
        row_widths[-1] += width + (gap if rows[-1] else 0.0)
        rows[-1].append(name)
    center = (left + right) * 0.5
    plate_y = bottom + APPLY_BUTTON_BOTTOM_MARGIN * scale
    plate_w = max(row_widths) + pad * 2.0
    plate_h = len(rows) * height + (len(rows) - 1) * gap + pad * 2.0
    if plate_y + plate_h + margin > top:
        return None

    plate = _overlay_rect(center - plate_w * 0.5, plate_y, plate_w, plate_h)
    rects = {}
    for row_index, (row, row_width) in enumerate(zip(rows, row_widths)):
        x = center - row_width * 0.5
        y = plate_y + plate_h - pad - height - row_index * (height + gap)
        for name in row:
            rects[name] = _overlay_rect(x, y, widths[name], height)
            x += widths[name] + gap

    checkbox_size = BOTTOM_OPTION_CHECKBOX_SIZE * scale
    checkboxes = {
        name: {
            "hit": rects[name],
            "box": _overlay_rect(
                rects[name]["x_min"] + BOTTOM_OPTION_PADDING_X * scale,
                rects[name]["y_min"] + (height - checkbox_size) * 0.5,
                checkbox_size, checkbox_size,
            ),
        }
        for name in BOTTOM_OPTION_CHECKBOXES
    }

    blf.size(0, BOTTOM_FONT_SIZE * scale)
    hint_lines = (placement_projection_hud_text(),)
    if blf.dimensions(0, hint_lines[0])[0] > available:
        hint_lines = tuple(hint_lines[0].split(" | "))
    hint_text_width = max(blf.dimensions(0, line)[0] for line in hint_lines)
    hint_h = (BOTTOM_HINT_HEIGHT + 15.0 * (len(hint_lines) - 1)) * scale
    hint_w = hint_text_width + 20.0 * scale
    hint_y = plate["y_max"] + BOTTOM_HINT_GAP * scale
    hint = None
    if hint_w <= right - left - margin * 2.0 and hint_y + hint_h + margin <= top:
        hint = _overlay_rect(center - hint_w * 0.5, hint_y, hint_w, hint_h)
    return {
        "plate": plate, "hint": hint, "hint_lines": hint_lines, "scale": scale,
        "apply": rects["apply"], "carve": rects["carve"], "checkboxes": checkboxes, "compact_apply": compact_apply,
    }


def _overlay_view_bounds(context, region=None):
    region = region or context.region
    left, bottom, right, top = 0, 0, region.width, region.height
    for other in getattr(context.area, "regions", ()):
        if other.width <= 1 or other.height <= 1:
            continue
        if other.type == "TOOLS":
            left = max(left, other.x + other.width - region.x)
        elif other.type == "UI":
            right = min(right, other.x - region.x)
        elif other.type in {"HEADER", "TOOL_HEADER", "ASSET_SHELF", "ASSET_SHELF_HEADER"}:
            y = other.y - region.y
            if y < region.height * 0.5:
                bottom = max(bottom, y + other.height)
            else:
                top = min(top, y)
    return left, bottom, right, top


def bottom_overlay_for_context(context):
    region = context.region
    system = getattr(getattr(context, "preferences", None), "system", None)
    return bottom_overlay_layout(region.width, region.height, getattr(system, "ui_scale", 1.0), _overlay_view_bounds(context))


def _point_in_rect(point, rect):
    return rect is not None and rect["x_min"] <= point[0] <= rect["x_max"] and rect["y_min"] <= point[1] <= rect["y_max"]


def bottom_overlay_hits(layout, point):
    if layout is None:
        return False, None, None
    apply_hovered = _point_in_rect(point, layout["apply"])
    checkbox = next((name for name, rects in layout["checkboxes"].items() if _point_in_rect(point, rects["hit"])), None)
    button = "carve" if _point_in_rect(point, layout["carve"]) else None
    return apply_hovered, checkbox, button


def bottom_overlay_contains(layout, point, *, show_hint=False):
    return layout is not None and (
        _point_in_rect(point, layout["plate"]) or (show_hint and _point_in_rect(point, layout["hint"]))
    )


def bottom_overlay_options_width():
    widths = sum(bottom_overlay_option_width(name) for name in BOTTOM_OPTION_CHECKBOXES)
    return widths + bottom_overlay_button_width("carve") + BOTTOM_OPTION_ITEM_GAP * len(BOTTOM_OPTION_CHECKBOXES)


def apply_button_rect(region_width, region_height):
    return bottom_overlay_layout(region_width, region_height)["apply"]


def bottom_overlay_options_rect(region_width, region_height):
    return bottom_overlay_layout(region_width, region_height)["plate"]


def bottom_overlay_hint_rect(region_width, region_height):
    return bottom_overlay_layout(region_width, region_height)["hint"]


def bottom_overlay_checkbox_rects(region_width, region_height):
    return bottom_overlay_layout(region_width, region_height)["checkboxes"]


def bottom_overlay_carve_button_rect(region_width, region_height):
    return bottom_overlay_layout(region_width, region_height)["carve"]


def bottom_overlay_checkbox_hit(region_width, region_height, mouse_coord):
    return bottom_overlay_hits(bottom_overlay_layout(region_width, region_height), mouse_coord)[1]


def bottom_overlay_button_hit(region_width, region_height, mouse_coord):
    return bottom_overlay_hits(bottom_overlay_layout(region_width, region_height), mouse_coord)[2]


def frame_color_for_state(is_sticky_move, is_placing=False):
    return STICKY_FRAME_COLOR if is_sticky_move or is_placing else FRAME_COLOR


def apply_button_color(is_hovered):
    return APPLY_BUTTON_HOVER_COLOR if is_hovered else APPLY_BUTTON_COLOR


def is_apply_button_hit(region_width, region_height, mouse_coord):
    rect = apply_button_rect(region_width, region_height)
    return _point_in_rect(mouse_coord, rect)


def cursor_hud_rect(mouse_coord, text_width, text_height):
    mouse = Vector(mouse_coord)
    width = text_width + HUD_PADDING_X * 2.0
    height = text_height + HUD_PADDING_Y * 2.0
    x_min = mouse.x + HUD_OFFSET_X
    y_min = mouse.y + HUD_OFFSET_Y
    return {
        "x_min": x_min,
        "x_max": x_min + width,
        "y_min": y_min,
        "y_max": y_min + height,
        "width": width,
        "height": height,
    }


def cursor_hud_text_dimensions(text):
    font_id = 0
    blf.size(font_id, 13)
    lines = tuple(str(text).splitlines()) or ("",)
    width = 0.0
    height = 0.0
    for index, line in enumerate(lines):
        line_width, line_height = blf.dimensions(font_id, line)
        width = max(width, float(line_width))
        height += float(line_height)
        if index > 0:
            height += HUD_LINE_GAP
    return width, height, lines


def rounded_rect_vertices(rect, radius, segments=8):
    x_min = rect["x_min"]
    x_max = rect["x_max"]
    y_min = rect["y_min"]
    y_max = rect["y_max"]
    radius = min(radius, rect["width"] * 0.5, rect["height"] * 0.5)
    corners = (
        (x_max - radius, y_max - radius, 0.0, math.pi * 0.5),
        (x_min + radius, y_max - radius, math.pi * 0.5, math.pi),
        (x_min + radius, y_min + radius, math.pi, math.pi * 1.5),
        (x_max - radius, y_min + radius, math.pi * 1.5, math.tau),
    )
    vertices = [((x_min + x_max) * 0.5, (y_min + y_max) * 0.5)]
    for center_x, center_y, start, end in corners:
        for index in range(segments + 1):
            angle = start + (end - start) * index / segments
            vertices.append((center_x + math.cos(angle) * radius, center_y + math.sin(angle) * radius))
    if len(vertices) > 1:
        vertices.append(vertices[1])
    return vertices


def add_draw_handler(operator):
    region = bpy.context.region
    operator._overlay_tooltip_region = region.as_pointer() if region is not None else None
    return bpy.types.SpaceView3D.draw_handler_add(
        _draw_callback,
        (operator,),
        "WINDOW",
        "POST_PIXEL",
    )


def remove_draw_handler(handle):
    if handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(handle, "WINDOW")


def world_corners(decal, overlay_distance=None):
    return plane_corners(decal, overlay_display_matrix(decal, overlay_distance))


def screen_corners(context, decal):
    region = context.region
    rv3d = context.space_data.region_3d
    corners = []
    for point in world_corners(decal):
        screen_point = view3d_utils.location_3d_to_region_2d(region, rv3d, point)
        if screen_point is None:
            return None
        corners.append(screen_point)
    return corners


def _corner_arrow(corner, destination, direction, *, full=False):
    """Keep the direction visible even if this probe missed or is very short."""
    if direction is None or direction.length <= EPSILON:
        return None
    length = (destination - corner).dot(direction.normalized()) if destination is not None else NORMAL_ARROW_LENGTH
    if full:
        # Keep the tip at the measured point for typical drags. Long probes
        # continue as a thin line to avoid drawing thousands of dashes.
        length = min(length, 3.0 * NORMAL_ARROW_LENGTH)
    elif length > NORMAL_ARROW_LENGTH:
        excess = length - NORMAL_ARROW_LENGTH
        length = NORMAL_ARROW_LENGTH + 48.0 * excess / (48.0 + excess)
    length = max(24.0, length)
    return normal_arrow_geometry(corner, corner + direction, length=length)


def normal_arrow_screen_geometry(context, decal, corners=None, *, target=None, full=False, mode=None):
    region = context.region
    rv3d = context.space_data.region_3d
    if target is None:
        target = bpy.data.objects.get(decal.get(PROP_TARGET, ""))
    if not target:
        return ()
    if corners is None:
        corners = screen_corners(context, decal)
    if not corners:
        return ()

    def project(point):
        if point is None:
            return None
        pixel = view3d_utils.location_3d_to_region_2d(region, rv3d, point)
        if pixel is not None and projected_overlay_points_drawable((pixel,), region.width, region.height):
            return pixel
        return None

    guides = []
    probes = projection_guide_segments(decal, target, context.view_layer.depsgraph, mode)
    # Perspective-divide derivative along local -Z at each visible corner.
    # Its direction is valid even if the projector origin is behind the eye.
    axis = -decal.matrix_world.col[2].xyz.normalized()
    clip = rv3d.perspective_matrix @ Vector((*axis, 0.0))
    for corner, (start, contact, limit) in zip(corners, probes):
        origin, hit = project(start), project(contact)
        end = project(limit)
        direction = Vector((
            (clip.x + clip.w) * region.width * 0.5 - corner.x * clip.w,
            (clip.y + clip.w) * region.height * 0.5 - corner.y * clip.w,
        ))
        arrow = _corner_arrow(corner, hit if hit is not None else end, direction, full=full)
        guides.append((arrow, origin, hit, end, corner, contact is not None))
    return guides


def projected_overlay_points_drawable(points, region_width, region_height):
    if not points:
        return False
    limit = max(
        PROJECTED_OVERLAY_MIN_LIMIT,
        max(abs(float(region_width)), abs(float(region_height)), 1.0) * PROJECTED_OVERLAY_MARGIN_FACTOR,
    )
    for point in points:
        try:
            x = float(point.x)
            y = float(point.y)
        except (AttributeError, TypeError, ValueError):
            return False
        if not math.isfinite(x) or not math.isfinite(y):
            return False
        if abs(x) > limit or abs(y) > limit:
            return False
    return True


def axis_gizmo(context, decal):
    axes = _projected_decal_axis_info(context, decal)
    if not axes:
        return None
    center, x_axis, y_axis, z_axis, _px_per_unit_x, _px_per_unit_y, display_lengths = axes
    return axis_gizmo_from_screen_axes(
        center,
        x_axis,
        y_axis,
        z_axis,
        preserve_z_projection=True,
        display_lengths=display_lengths,
    )


def find_handle_hit(operator, context, mouse_coord):
    if operator.preview is None:
        return None
    corners = screen_corners(context, operator.preview)
    if not corners:
        return None
    mouse = Vector(mouse_coord)
    for index, corner in enumerate(corners):
        if (mouse - corner).length <= HIT_RADIUS:
            return index
    return None


def side_scale_controls_from_corners(corners):
    if not corners or len(corners) != 4:
        return {}
    center = sum(corners, Vector((0.0, 0.0))) / 4.0
    controls = {}
    for name, start_index, end_index in (
        ("X_NEG", 3, 0),
        ("X_POS", 1, 2),
        ("Y_NEG", 0, 1),
        ("Y_POS", 2, 3),
    ):
        midpoint = (Vector(corners[start_index]) + Vector(corners[end_index])) * 0.5
        outward = midpoint - center
        if outward.length <= EPSILON:
            continue
        outward.normalize()
        perpendicular = Vector((-outward.y, outward.x))
        line_start = midpoint - outward * SIDE_SCALE_ARROW_LENGTH
        line_end = midpoint + outward * SIDE_SCALE_ARROW_LENGTH
        positive_tip = line_end
        positive_base = positive_tip - outward * SIDE_SCALE_ARROW_HEAD_LENGTH
        negative_tip = line_start
        negative_base = negative_tip + outward * SIDE_SCALE_ARROW_HEAD_LENGTH
        heads = (
            (
                positive_tip,
                positive_base + perpendicular * SIDE_SCALE_ARROW_HEAD_HALF_WIDTH,
                positive_base - perpendicular * SIDE_SCALE_ARROW_HEAD_HALF_WIDTH,
            ),
            (
                negative_tip,
                negative_base + perpendicular * SIDE_SCALE_ARROW_HEAD_HALF_WIDTH,
                negative_base - perpendicular * SIDE_SCALE_ARROW_HEAD_HALF_WIDTH,
            ),
        )
        controls[name] = {
            "name": name,
            "center": midpoint,
            "handle_centers": (
                midpoint - outward * (SIDE_SCALE_ARROW_LENGTH * 0.45),
                midpoint + outward * (SIDE_SCALE_ARROW_LENGTH * 0.45),
            ),
            "handle_center": midpoint + outward * (SIDE_SCALE_ARROW_LENGTH * 0.45),
            "line_start": line_start,
            "line_end": line_end,
            "heads": heads,
            # Keep the first head available to compatibility callers; drawing
            # uses both heads below.
            "head": heads[0],
        }
    return controls


def find_side_scale_handle_hit(operator, context, mouse_coord):
    if operator.preview is None:
        return None
    corners = screen_corners(context, operator.preview)
    if not corners:
        return None
    mouse = Vector(mouse_coord)
    for name, control in side_scale_controls_from_corners(corners).items():
        if any(
            (mouse - handle_center).length <= SIDE_SCALE_HANDLE_RADIUS
            for handle_center in control.get("handle_centers", (control["handle_center"],))
        ):
            return name
    return None


def point_in_quad_2d(point, quad):
    point = Vector(point)
    signs = []
    for index, current in enumerate(quad):
        next_point = quad[(index + 1) % len(quad)]
        edge = next_point - current
        to_point = point - current
        cross = edge.x * to_point.y - edge.y * to_point.x
        if abs(cross) > EPSILON:
            signs.append(cross > 0.0)
    return not signs or all(sign == signs[0] for sign in signs)


def find_body_hit(operator, context, mouse_coord):
    if operator.preview is None:
        return False
    corners = screen_corners(context, operator.preview)
    if not corners:
        return False
    return point_in_quad_2d(Vector(mouse_coord), corners)


def find_axis_gizmo_hit(operator, context, mouse_coord):
    if operator.preview is None:
        return None
    mode = getattr(operator, "_axis_gizmo_mode", AXIS_GIZMO_MODE_TRANSLATE)
    return axis_gizmo_hit(axis_gizmo(context, operator.preview), mouse_coord, mode=mode)


def _control_side(corners, side_pairs, choose):
    # Reprojecting a stationary frame during a depth drag introduces subpixel
    # noise. Break near-ties in the same order as exactly equal sides.
    lengths = [(corners[i] - corners[j]).length for i, j in side_pairs]
    best = choose(lengths)
    return next(pair for pair, length in zip(side_pairs, lengths) if abs(length - best) <= 0.25)


def rotation_control_from_corners(corners):
    center = sum(corners, Vector((0.0, 0.0))) / 4.0
    side_pairs = ((2, 3), (1, 2), (0, 1), (3, 0))
    side_start_index, side_end_index = _control_side(corners, side_pairs, max)
    side_start = corners[side_start_index]
    side_end = corners[side_end_index]
    side_mid = (side_start + side_end) * 0.5
    outward = side_mid - center
    if outward.length <= EPSILON:
        outward = Vector((0.0, 1.0))
    else:
        outward.normalize()
    line_start = side_mid
    line_end = side_mid + outward * ROTATION_LINE_OFFSET
    return {
        "center": center,
        "line_start": line_start,
        "line_end": line_end,
        "handle_center": line_end,
    }


def flip_control_from_corners(corners):
    center = sum(corners, Vector((0.0, 0.0))) / 4.0
    side_pairs = ((1, 2), (3, 0), (2, 3), (0, 1))
    side_start_index, side_end_index = _control_side(corners, side_pairs, min)
    side_start = corners[side_start_index]
    side_end = corners[side_end_index]
    side_mid = (side_start + side_end) * 0.5
    outward = side_mid - center
    if outward.length <= EPSILON:
        outward = Vector((1.0, 0.0))
    else:
        outward.normalize()
    line_start = side_mid
    line_end = side_mid + outward * FLIP_LINE_OFFSET
    return {
        "center": center,
        "line_start": line_start,
        "line_end": line_end,
        "handle_center": line_end,
    }


def flip_controls_from_corners(corners):
    horizontal = flip_control_from_corners(corners)
    outward = horizontal["line_end"] - horizontal["line_start"]
    if outward.length <= EPSILON:
        outward = Vector((1.0, 0.0))
    else:
        outward.normalize()
    vertical_center = horizontal["handle_center"] + outward * (FLIP_ICON_SIZE + FLIP_CONTROL_GAP)
    vertical = {
        "center": horizontal["center"],
        "line_start": horizontal["line_start"],
        "line_end": vertical_center,
        "handle_center": vertical_center,
    }
    return {"flip": horizontal, "flip_vertical": vertical}


def hovered_control_from_corners(corners, mouse_coord):
    mouse = Vector(mouse_coord)
    corner_radius = max(HIT_RADIUS, CORNER_ICON_SIZE * 0.5)
    for index, corner in enumerate(corners):
        if (mouse - corner).length <= corner_radius:
            return {"name": "corner", "index": index}

    for name, control in side_scale_controls_from_corners(corners).items():
        if any(
            (mouse - handle_center).length <= SIDE_SCALE_HANDLE_RADIUS
            for handle_center in control.get("handle_centers", (control["handle_center"],))
        ):
            return {"name": "side_scale", "index": name}

    rotation = rotation_control_from_corners(corners)
    if (mouse - rotation["handle_center"]).length <= ROTATION_ICON_SIZE * 0.5 + 4.0:
        return {"name": "rotate", "index": None}

    for name, control in flip_controls_from_corners(corners).items():
        if (mouse - control["handle_center"]).length <= FLIP_ICON_SIZE * 0.5 + 4.0:
            return {"name": name, "index": None}
    return None


def rotation_control(context, decal):
    corners = screen_corners(context, decal)
    if not corners:
        return None
    return rotation_control_from_corners(corners)


def flip_control(context, decal):
    corners = screen_corners(context, decal)
    if not corners:
        return None
    return flip_control_from_corners(corners)


def vertical_flip_control(context, decal):
    corners = screen_corners(context, decal)
    if not corners:
        return None
    return flip_controls_from_corners(corners)["flip_vertical"]


def find_rotation_handle_hit(operator, context, mouse_coord):
    if operator.preview is None:
        return False
    control = rotation_control(context, operator.preview)
    if not control:
        return False
    return (Vector(mouse_coord) - control["handle_center"]).length <= ROTATION_HANDLE_RADIUS + 3.0


def find_flip_handle_hit(operator, context, mouse_coord):
    if operator.preview is None:
        return False
    control = flip_control(context, operator.preview)
    if not control:
        return False
    return (Vector(mouse_coord) - control["handle_center"]).length <= FLIP_HANDLE_RADIUS + 3.0


def find_vertical_flip_handle_hit(operator, context, mouse_coord):
    if operator.preview is None:
        return False
    control = vertical_flip_control(context, operator.preview)
    if not control:
        return False
    return (Vector(mouse_coord) - control["handle_center"]).length <= FLIP_HANDLE_RADIUS + 3.0


def handle_axes(context, decal):
    axes = _projected_decal_axis_info(context, decal)
    if not axes:
        return None
    center, x_axis, y_axis, _z_axis, px_per_unit_x, px_per_unit_y, _display_lengths = axes
    if x_axis.length <= 0.0 or y_axis.length <= 0.0:
        return None
    x_axis.normalize()
    y_axis.normalize()
    return center, x_axis, y_axis, px_per_unit_x, px_per_unit_y


def _draw_polyline(shader, points, color):
    coords = [(point.x, point.y) for point in points]
    coords.append(coords[0])
    batch = batch_for_shader(shader, "LINE_STRIP", {"pos": coords})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_open_polyline(shader, points, color):
    coords = [(point.x, point.y) for point in points]
    batch = batch_for_shader(shader, "LINE_STRIP", {"pos": coords})
    shader.uniform_float("color", color)
    batch.draw(shader)


def move_constraint_line(projection, matrix, axis, width, height):
    if axis not in AXIS_GIZMO_COLORS:
        return None
    origin = projection @ matrix.translation.to_4d()
    direction = projection @ Vector((*matrix.col["XYZ".index(axis)].xyz, 0.0))
    if origin.w <= EPSILON:
        return None

    half_size = Vector((width * 0.5, height * 0.5))
    center = Vector(((1.0 + origin.x / origin.w) * half_size.x, (1.0 + origin.y / origin.w) * half_size.y))
    tangent = Vector((
        (direction.x * origin.w - origin.x * direction.w) * half_size.x,
        (direction.y * origin.w - origin.y * direction.w) * half_size.y,
    ))
    if tangent.length_squared <= EPSILON * EPSILON:
        return None
    tangent.normalize()

    first, last = -math.inf, math.inf
    for location, slope, size in zip(center, tangent, (width, height)):
        if abs(slope) <= EPSILON:
            if not 0.0 <= location <= size:
                return None
            continue
        near, far = sorted((-location / slope, (size - location) / slope))
        first, last = max(first, near), min(last, far)
    if last <= first:
        return None
    return center + tangent * first, center + tangent * last


def _draw_move_constraint(shader, context, move):
    region = context.region
    line = move_constraint_line(
        context.space_data.region_3d.perspective_matrix, move.display, move.axis, region.width, region.height,
    )
    if line is None:
        return
    coords = [tuple(point) for segment in dashed_line_segments(*line, dash_length=10, gap_length=7) for point in segment]
    batch = batch_for_shader(shader, "LINES", {"pos": coords})
    shader.uniform_float("color", (*AXIS_GIZMO_COLORS[move.axis][:3], 0.48))
    line_width = gpu.state.line_width_get()
    gpu.state.line_width_set(1.0)
    try:
        batch.draw(shader)
    finally:
        gpu.state.line_width_set(line_width)


def _draw_bbox_subdivision_guides(shader, corners):
    for start, end in bbox_subdivision_lines(corners):
        for dash_start, dash_end in dashed_line_segments(start, end):
            if not _draw_sdf_segment(shader, dash_start, dash_end, BBOX_GRID_COLOR, BBOX_GRID_LINE_WIDTH):
                shader.bind()
                _draw_open_polyline(shader, (dash_start, dash_end), BBOX_GRID_COLOR)
    shader.bind()


def _draw_normal_arrows(shader, guides, full):
    for arrow, origin, hit, end, corner, found in guides:
        color = NORMAL_ARROW_COLOR if found else PROJECTION_MISS_COLOR
        if full:
            shader.bind()
            finish = end if end is not None else hit
            if finish is not None:
                _draw_open_polyline(shader, (origin if origin is not None else corner, finish), (*color[:3], 0.55))
            if origin is not None:
                _draw_circle(shader, origin, 3.0, color)
            if end is not None and found:
                _draw_square(shader, end, 2.5, color)
        if hit is not None and (not arrow or (hit - arrow["end"]).length > 1.0):
            shader.bind()
            _draw_circle(shader, hit, 3.5, color)
        if not found and full and end is not None and (not arrow or (end - arrow["end"]).length > 1.0):
            shader.bind()
            for axis in (Vector((4, 4)), Vector((4, -4))):
                _draw_open_polyline(shader, (end - axis, end + axis), color)
        if not arrow:
            shader.bind()
            _draw_circle(shader, corner, 3.5, color)
            continue
        for a, b in dashed_line_segments(arrow["start"], arrow["end"], NORMAL_ARROW_DASH_LENGTH, NORMAL_ARROW_GAP_LENGTH):
            if not _draw_sdf_segment(shader, a, b, color, NORMAL_ARROW_LINE_WIDTH):
                shader.bind()
                _draw_open_polyline(shader, (a, b), color)
        shader.bind()
        _draw_triangle(shader, arrow["head"], color)
    shader.bind()


def alignment_line_points(operator):
    if getattr(operator, "_drag_mode", None) != "ALIGN":
        return None
    start = getattr(operator, "_align_start_mouse", None)
    end = getattr(operator, "_align_current_mouse", None)
    if start is None or end is None:
        return None
    start = Vector(start)
    end = Vector(end)
    if (end - start).length <= EPSILON:
        return None
    return start, end


def _draw_alignment_line(shader, start, end):
    for dash_start, dash_end in dashed_line_segments(
        start,
        end,
        dash_length=ALIGNMENT_DASH_LENGTH,
        gap_length=ALIGNMENT_GAP_LENGTH,
    ):
        if not _draw_sdf_segment(shader, dash_start, dash_end, ALIGNMENT_LINE_COLOR, ALIGNMENT_LINE_WIDTH):
            shader.bind()
            _draw_open_polyline(shader, (dash_start, dash_end), ALIGNMENT_LINE_COLOR)
    shader.bind()


def _draw_square(shader, center, size, color):
    x = center.x
    y = center.y
    s = size
    coords = (
        (x - s, y - s),
        (x + s, y - s),
        (x + s, y + s),
        (x - s, y - s),
        (x + s, y + s),
        (x - s, y + s),
    )
    batch = batch_for_shader(shader, "TRIS", {"pos": coords})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_circle(shader, center, radius, color, segments=28):
    coords = [(center.x, center.y)]
    for index in range(segments + 1):
        angle = math.tau * index / segments
        coords.append((center.x + math.cos(angle) * radius, center.y + math.sin(angle) * radius))
    batch = batch_for_shader(shader, "TRI_FAN", {"pos": coords})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_triangle(shader, points, color):
    batch = batch_for_shader(shader, "TRIS", {"pos": [(point.x, point.y) for point in points]})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_rotation_icon(shader, center, radius, color):
    arc = []
    for index in range(18):
        angle = math.radians(35.0 + index * 13.0)
        arc.append(Vector((center.x + math.cos(angle) * radius, center.y + math.sin(angle) * radius)))
    _draw_open_polyline(shader, arc, color)
    tip = arc[-1]
    direction = (arc[-1] - arc[-2]).normalized()
    normal = Vector((-direction.y, direction.x))
    arrow = (
        (tip.x, tip.y),
        (tip.x - direction.x * 5.0 + normal.x * 3.0, tip.y - direction.y * 5.0 + normal.y * 3.0),
        (tip.x - direction.x * 5.0 - normal.x * 3.0, tip.y - direction.y * 5.0 - normal.y * 3.0),
    )
    batch = batch_for_shader(shader, "TRIS", {"pos": arrow})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_flip_icon(shader, center, radius, color):
    vertical = (
        (center.x, center.y - radius * 0.58),
        (center.x, center.y + radius * 0.58),
    )
    _draw_open_polyline(shader, [Vector(point) for point in vertical], color)
    arrow_y = center.y
    left_arrow = (
        (center.x - radius * 0.62, arrow_y),
        (center.x - radius * 0.22, arrow_y + radius * 0.28),
        (center.x - radius * 0.22, arrow_y - radius * 0.28),
    )
    right_arrow = (
        (center.x + radius * 0.62, arrow_y),
        (center.x + radius * 0.22, arrow_y + radius * 0.28),
        (center.x + radius * 0.22, arrow_y - radius * 0.28),
    )
    batch = batch_for_shader(shader, "TRIS", {"pos": left_arrow + right_arrow})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_overlay_text(text, rect, scale, color=BOTTOM_OPTION_TEXT_COLOR, x=None, font_size=BOTTOM_FONT_SIZE):
    blf.size(0, font_size * scale)
    width, height = blf.dimensions(0, text)
    if x is None:
        x = rect["x_min"] + (rect["width"] - width) * 0.5
    # BLF positions the baseline. Use the font's typical descent so tall glyphs
    # such as the hint separator do not count their ascender height twice.
    cap_height = blf.dimensions(0, "H")[1]
    descent = min(max(0.0, height - cap_height), blf.dimensions(0, "Hg")[1] - cap_height)
    y = rect["y_min"] + (rect["height"] - height) * 0.5 + descent
    blf.position(0, x, y, 0)
    blf.color(0, *color)
    blf.draw(0, text)


def _draw_apply_button(shader, rect, scale, is_hovered, enabled, compact):
    color = apply_button_color(is_hovered) if enabled else BOTTOM_OPTION_BOX_COLOR
    _draw_round_rect(shader, rect, color, APPLY_BUTTON_RADIUS * scale, border_width=scale)
    text_color = BOTTOM_OPTION_TEXT_COLOR if enabled else BOTTOM_HINT_TEXT_COLOR
    if compact:
        _draw_overlay_text(APPLY_BUTTON_TEXT, rect, scale, text_color)
        return
    blf.size(0, BOTTOM_FONT_SIZE * scale)
    label_width = blf.dimensions(0, APPLY_BUTTON_TEXT)[0]
    blf.size(0, 10 * scale)
    key_width = blf.dimensions(0, "Enter")[0] + 10.0 * scale
    gap = 8.0 * scale
    label_x = rect["x_min"] + (rect["width"] - label_width - key_width - gap) * 0.5
    _draw_overlay_text(APPLY_BUTTON_TEXT, rect, scale, text_color, x=label_x)
    if enabled:
        key_height = 18.0 * scale
        key = _overlay_rect(
            label_x + label_width + gap, rect["y_min"] + (rect["height"] - key_height) * 0.5,
            key_width, key_height,
        )
        _draw_round_rect(shader, key, (0.0, 0.0, 0.0, 0.26), 5.0 * scale)
        _draw_overlay_text("Enter", key, scale, font_size=10)
    else:
        _draw_overlay_text("Enter", rect, scale, text_color, x=label_x + label_width + gap + 5.0 * scale, font_size=10)


def _draw_checkmark(shader, rect, scale):
    points = [
        Vector((rect["x_min"] + rect["width"] * 0.26, rect["y_min"] + rect["height"] * 0.51)),
        Vector((rect["x_min"] + rect["width"] * 0.43, rect["y_min"] + rect["height"] * 0.33)),
        Vector((rect["x_min"] + rect["width"] * 0.75, rect["y_min"] + rect["height"] * 0.69)),
    ]
    if not _draw_sdf_polyline(shader, points, BOTTOM_OPTION_TEXT_COLOR, 1.65 * scale, closed=False):
        _draw_open_polyline(shader, points, BOTTOM_OPTION_TEXT_COLOR)


def _draw_bottom_overlay_controls(shader, layout, values, hovered_name, carve_active, hovered_button):
    scale = layout["scale"]
    carve = layout["carve"]
    carve_color = BOTTOM_CARVE_ACTIVE_COLOR if carve_active else (
        BOTTOM_OPTIONS_HOVER_COLOR if hovered_button == "carve" else BOTTOM_OPTION_BOX_COLOR
    )
    _draw_round_rect(shader, carve, carve_color, 9.0 * scale, border_width=scale)
    size = BOTTOM_TOOL_BUTTON_ICON_SIZE * scale
    icon = _overlay_rect(
        carve["x_min"] + BOTTOM_TOOL_BUTTON_PADDING_X * scale,
        carve["y_min"] + (carve["height"] - size) * 0.5, size, size,
    )
    _draw_round_rect(shader, icon, (0.78, 0.84, 0.89, 0.20), 3.0 * scale)
    bar = _overlay_rect(icon["x_min"] + size * 0.23, icon["y_min"] + size * 0.43, size * 0.54, size * 0.14)
    _draw_round_rect(shader, bar, BOTTOM_OPTION_TEXT_COLOR, scale)
    _draw_overlay_text(BOTTOM_OPTION_LABELS["carve"], carve, scale, x=icon["x_max"] + BOTTOM_TOOL_BUTTON_ICON_GAP * scale)

    for name, item_rects in layout["checkboxes"].items():
        hit, box = item_rects["hit"], item_rects["box"]
        if hovered_name == name:
            _draw_round_rect(shader, hit, BOTTOM_OPTIONS_HOVER_COLOR, 8.0 * scale)
        box_color = BOTTOM_OPTION_BOX_ACTIVE_COLOR if values[name] else BOTTOM_OPTION_BOX_COLOR
        _draw_round_rect(shader, box, box_color, 3.5 * scale, border_width=scale)
        if values[name]:
            _draw_checkmark(shader, box, scale)
        _draw_overlay_text(BOTTOM_OPTION_LABELS[name], hit, scale, x=box["x_max"] + BOTTOM_OPTION_TEXT_GAP * scale)


def _draw_bottom_overlay_hint(shader, layout):
    rect, scale = layout["hint"], layout["scale"]
    if rect is None:
        return
    _draw_round_rect(shader, rect, BOTTOM_OPTIONS_COLOR, 10.0 * scale, border_width=scale)
    lines = layout["hint_lines"]
    height = 15.0 * scale
    y = rect["y_min"] + (rect["height"] + height * len(lines)) * 0.5
    for line in lines:
        y -= height
        _draw_overlay_text(line, _overlay_rect(rect["x_min"], y, rect["width"], height), scale, BOTTOM_HINT_TEXT_COLOR)


def overlay_tooltip_text(control, carve_active=False):
    if carve_active and control == "carve":
        return "Exit Carve. Press Enter to apply the current mask first."
    if carve_active and control == "apply":
        return "Finish Carve before applying the decal."
    return OVERLAY_TOOLTIPS.get(control)


def _tooltip_layout(text, mouse, bounds, scale, toolbar_top=None):
    left, bottom, right, top = bounds
    padding = 8.0 * scale
    gap = 7.0 * scale
    line_height = 15.0 * scale
    max_width = min(250.0 * scale, right - left - (gap + padding) * 2.0)
    if max_width <= 0.0:
        return None
    blf.size(0, BOTTOM_FONT_SIZE * scale)
    lines = [""]
    for word in text.split():
        candidate = f"{lines[-1]} {word}".strip()
        if lines[-1] and blf.dimensions(0, candidate)[0] > max_width:
            lines.append(word)
        else:
            lines[-1] = candidate
    width = max(blf.dimensions(0, line)[0] for line in lines) + padding * 2.0
    height = line_height * len(lines) + 12.0 * scale
    if width + gap * 2.0 > right - left:
        return None
    x = min(max(mouse[0] + gap, left + gap), right - width - gap)
    y = (mouse[1] if toolbar_top is None else toolbar_top) + gap
    if y + height > top - gap and toolbar_top is None:
        y = mouse[1] - gap - height
    if y < bottom + gap or y + height > top - gap:
        return None
    return _overlay_rect(x, y, width, height), lines


def _redraw_tooltip_area(area):
    try:
        area.tag_redraw()
    except ReferenceError:
        pass


def clear_overlay_tooltip(operator):
    timer = getattr(operator, "_overlay_tooltip_timer", None)
    if timer is not None and bpy.app.timers.is_registered(timer):
        bpy.app.timers.unregister(timer)
    operator._overlay_tooltip_timer = None
    operator._overlay_tooltip_key = None


def _draw_hover_tooltip(shader, operator, context, toolbar, hint_visible, hovered_handle=None):
    if context.region.as_pointer() != getattr(operator, "_overlay_tooltip_region", None):
        return
    mouse = getattr(operator, "_last_mouse_region", None)
    view = context.preferences.view
    if (
        mouse is None or not view.show_tooltips
        or getattr(operator, "_bottom_overlay_mouse_down", False)
        or getattr(operator, "_drag_mode", None) is not None
        or getattr(operator, "_is_navigating_view", False)
    ):
        clear_overlay_tooltip(operator)
        return

    bounds = _overlay_view_bounds(context)
    left, bottom, right, top = bounds
    if not (left <= mouse[0] <= right and bottom <= mouse[1] <= top):
        clear_overlay_tooltip(operator)
        return

    carve_active = getattr(operator, "_carve_mode", False)
    apply, checkbox, button = bottom_overlay_hits(toolbar, mouse)
    control = "apply" if apply else checkbox or button
    toolbar_top = None
    if control:
        rect = toolbar["hint"] if hint_visible else toolbar["plate"]
        toolbar_top = rect["y_max"]
    elif hovered_handle and not carve_active and not bottom_overlay_contains(toolbar, mouse, show_hint=hint_visible):
        control = hovered_handle
    text = overlay_tooltip_text(control, carve_active)
    if not text:
        clear_overlay_tooltip(operator)
        return

    key = (context.region.as_pointer(), control, text)
    if key != getattr(operator, "_overlay_tooltip_key", None):
        clear_overlay_tooltip(operator)
        operator._overlay_tooltip_key = key
        operator._overlay_tooltip_at = monotonic() + OVERLAY_TOOLTIP_DELAY
        timer = partial(_redraw_tooltip_area, context.area)
        operator._overlay_tooltip_timer = timer
        bpy.app.timers.register(timer, first_interval=OVERLAY_TOOLTIP_DELAY)
        return
    if monotonic() < operator._overlay_tooltip_at:
        return

    scale = context.preferences.system.ui_scale
    geometry = _tooltip_layout(text, mouse, bounds, scale, toolbar_top)
    if geometry is None:
        return
    rect, lines = geometry
    color = (*BOTTOM_OPTIONS_COLOR[:3], 0.96)
    _draw_round_rect(shader, rect, color, 7.0 * scale, border_width=scale)
    line_height = 15.0 * scale
    for index, line in enumerate(lines, 1):
        y = rect["y_max"] - (6.0 * scale + index * line_height)
        line_rect = _overlay_rect(rect["x_min"], y, rect["width"], line_height)
        _draw_overlay_text(line, line_rect, scale, x=rect["x_min"] + 8.0 * scale)


def _draw_filled_polygon(shader, points, color):
    if len(points) < 3:
        return
    batch = batch_for_shader(shader, "TRI_FAN", {"pos": [(point.x, point.y) for point in points]})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _carve_cutter_object(decal):
    if decal is None or not hasattr(decal, "get"):
        return None
    cutter_name = decal.get("bam_decalit_carve_cutter")
    if not cutter_name:
        return None
    cutter = bpy.data.objects.get(cutter_name)
    if cutter is None or cutter.type != "MESH" or cutter.data is None:
        return None
    return cutter


def carve_mask_local_polygons(decal):
    cutter = _carve_cutter_object(decal)
    if cutter is None or decal is None:
        return []
    try:
        to_decal_space = decal.matrix_world.inverted_safe() @ cutter.matrix_world
    except Exception:
        to_decal_space = None
    polygons = []
    for polygon in cutter.data.polygons:
        points = []
        for vertex_index in polygon.vertices:
            point = cutter.data.vertices[vertex_index].co.copy()
            if to_decal_space is not None:
                point = to_decal_space @ point
            points.append(Vector((point.x, point.y, 0.0)))
        if len(points) >= 3:
            polygons.append(points)
    return polygons


def carve_mask_screen_polygons(context, decal):
    if context is None or decal is None:
        return []
    region = getattr(context, "region", None)
    rv3d = getattr(getattr(context, "space_data", None), "region_3d", None)
    if region is None or rv3d is None:
        return []
    polygons = []
    matrix = overlay_display_matrix(decal)
    for local_polygon in carve_mask_local_polygons(decal):
        screen_polygon = []
        for local_point in local_polygon:
            world_point = matrix @ local_point
            screen_point = view3d_utils.location_3d_to_region_2d(region, rv3d, world_point)
            if screen_point is None:
                screen_polygon = []
                break
            screen_polygon.append(screen_point)
        if len(screen_polygon) >= 3:
            polygons.append(screen_polygon)
    return polygons


def _draw_carve_mask_darken(shader, context, decal):
    for polygon in carve_mask_screen_polygons(context, decal):
        _draw_filled_polygon(shader, polygon, CARVE_MASK_DARKEN_COLOR)


def _decal_local_point_from_uv(decal, uv):
    width = float(decal.get("bam_decalit_width", 1.0))
    height = float(decal.get("bam_decalit_height", 1.0))
    return Vector(((float(uv[0]) - 0.5) * width, (float(uv[1]) - 0.5) * height, 0.0))


def _polygon_triangles(local_points):
    if len(local_points) < 3:
        return []
    if len(local_points) == 3:
        return [(0, 1, 2)]
    if len(local_points) == 4:
        return [(0, 1, 2), (0, 2, 3)]
    try:
        triangles = tessellate_polygon([[Vector((point.x, point.y, point.z)) for point in local_points]])
    except Exception:
        triangles = []
    if triangles:
        return [tuple(triangle) for triangle in triangles if len(triangle) == 3]
    return [(0, index, index + 1) for index in range(1, len(local_points) - 1)]


def _polygon_material(mesh, polygon):
    materials = getattr(mesh, "materials", None)
    if not materials:
        return None
    material_index = max(0, min(int(getattr(polygon, "material_index", 0)), len(materials) - 1))
    return materials[material_index]


def carve_decal_preview_local_triangles(decal):
    if decal is None or getattr(decal, "data", None) is None:
        return []
    mesh = decal.data
    uv_layer = getattr(mesh.uv_layers, "active", None)
    if uv_layer is None:
        return []
    uv_data = getattr(uv_layer, "data", None)
    if uv_data is None:
        return []

    triangles = []
    flip_x = False
    flip_y = False
    try:
        from ..projection.BAM_projection_nodes import (
            BAM_DECAL_FLIP_X_PROP,
            BAM_DECAL_FLIP_Y_PROP,
            PROJECTION_MODE_TARGET,
            projection_mode_from_decal,
        )

        if projection_mode_from_decal(decal) == PROJECTION_MODE_TARGET:
            flip_x = bool(decal.get(BAM_DECAL_FLIP_X_PROP, False))
            flip_y = bool(decal.get(BAM_DECAL_FLIP_Y_PROP, False))
    except Exception:
        pass
    if flip_x or flip_y:
        all_uvs = [tuple(loop.uv) for loop in uv_data]
        min_u = min((uv[0] for uv in all_uvs), default=0.0)
        max_u = max((uv[0] for uv in all_uvs), default=1.0)
        min_v = min((uv[1] for uv in all_uvs), default=0.0)
        max_v = max((uv[1] for uv in all_uvs), default=1.0)
    for polygon in mesh.polygons:
        material = _polygon_material(mesh, polygon)
        image = _material_image(material)
        if image is None:
            continue
        alpha_info = material_preview_alpha_image(material)
        alpha_image = alpha_info["image"] if alpha_info is not None else None
        alpha_mode = alpha_info["mode"] if alpha_info is not None else "NONE"
        local_points = [mesh.vertices[index].co.copy() for index in polygon.vertices]
        loop_indices = list(polygon.loop_indices)
        if len(local_points) != len(loop_indices):
            continue
        polygon_uvs = [tuple(uv_data[loop_index].uv) for loop_index in loop_indices]
        if flip_x or flip_y:
            polygon_uvs = [
                (
                    min_u + max_u - uv[0] if flip_x else uv[0],
                    min_v + max_v - uv[1] if flip_y else uv[1],
                )
                for uv in polygon_uvs
            ]
        tint = material_preview_tint_color(material)
        for tri_indices in _polygon_triangles(local_points):
            triangles.append(
                {
                    "image": image,
                    "tint": tint,
                    "alpha_image": alpha_image,
                    "alpha_mode": alpha_mode,
                    "points": tuple(local_points[index].copy() for index in tri_indices),
                    "uvs": tuple(polygon_uvs[index] for index in tri_indices),
                }
            )
    return triangles


def carve_decal_preview_screen_quads(context, decal, steps=CARVE_DECAL_PREVIEW_GRID_STEPS):
    if context is None or decal is None:
        return []
    region = getattr(context, "region", None)
    rv3d = getattr(getattr(context, "space_data", None), "region_3d", None)
    if region is None or rv3d is None:
        return []
    quads = []
    matrix = overlay_display_matrix(decal)
    for uv_quad in carve_decal_preview_grid_uv_quads(steps):
        points = []
        for uv in uv_quad:
            world_point = matrix @ _decal_local_point_from_uv(decal, uv)
            screen_point = view3d_utils.location_3d_to_region_2d(region, rv3d, world_point)
            if screen_point is None:
                points = []
                break
            points.append(screen_point)
        if len(points) == 4:
            quads.append((points, uv_quad))
    return quads


def _quad_triangles(points, uvs):
    order = (0, 1, 2, 0, 2, 3)
    return [points[index] for index in order], [uvs[index] for index in order]


def _quad_triangle_values(values):
    order = (0, 1, 2, 0, 2, 3)
    return [values[index] for index in order]


def _clip_w_for_world_point(context, world_point):
    rv3d = getattr(getattr(context, "space_data", None), "region_3d", None)
    perspective_matrix = getattr(rv3d, "perspective_matrix", None)
    if perspective_matrix is None:
        return 1.0
    try:
        point = Vector(world_point)
        clip = perspective_matrix @ Vector((point.x, point.y, point.z, 1.0))
        clip_w = float(clip.w)
        if abs(clip_w) > 1e-8:
            return clip_w
    except Exception:
        pass
    return 1.0


def _texture_perspective_attributes(uvs, clip_ws=None):
    if clip_ws is None:
        clip_ws = (1.0,) * len(uvs)
    uv_over_ws = []
    inv_ws = []
    for uv, clip_w in zip(uvs, clip_ws):
        try:
            clip_w = float(clip_w)
        except (TypeError, ValueError):
            clip_w = 1.0
        inv_w = 1.0 / clip_w if abs(clip_w) > 1e-8 else 1.0
        inv_ws.append(inv_w)
        uv_over_ws.append((float(uv[0]) * inv_w, float(uv[1]) * inv_w))
    return uv_over_ws, inv_ws


def _alpha_mode_value(alpha_mode):
    if alpha_mode == "ALPHA":
        return 1.0
    if alpha_mode == "LUMINANCE":
        return 2.0
    return 0.0


def _empty_texture_batch(image, tint, alpha_image=None, alpha_mode="NONE"):
    return {
        "image": image,
        "tint": tint,
        "alpha_image": alpha_image,
        "alpha_mode": alpha_mode,
        "coords": [],
        "uvs": [],
        "uv_over_ws": [],
        "inv_ws": [],
    }


def _append_texture_batch(batches, batch_indices, image, tint, points, uvs, alpha_image=None, alpha_mode="NONE", clip_ws=None):
    key = (
        getattr(image, "name_full", getattr(image, "name", "")),
        getattr(alpha_image, "name_full", getattr(alpha_image, "name", "")) if alpha_image is not None else "",
        alpha_mode,
        tuple(round(float(value), 6) for value in tint),
    )
    batch = batch_indices.get(key)
    if batch is None:
        batch = _empty_texture_batch(image, tint, alpha_image, alpha_mode)
        batches.append(batch)
        batch_indices[key] = batch
    batch["coords"].extend((point.x, point.y) for point in points)
    batch["uvs"].extend(uvs)
    uv_over_ws, inv_ws = _texture_perspective_attributes(uvs, clip_ws)
    batch["uv_over_ws"].extend(uv_over_ws)
    batch["inv_ws"].extend(inv_ws)


def carve_decal_preview_mesh_screen_batches(context, decal):
    if context is None or decal is None:
        return []
    region = getattr(context, "region", None)
    rv3d = getattr(getattr(context, "space_data", None), "region_3d", None)
    if region is None or rv3d is None:
        return []
    batches = []
    batch_indices = {}
    matrix = overlay_display_matrix(decal)
    for triangle in carve_decal_preview_local_triangles(decal):
        points = []
        clip_ws = []
        for local_point in triangle["points"]:
            world_point = matrix @ local_point
            screen_point = view3d_utils.location_3d_to_region_2d(region, rv3d, world_point)
            if screen_point is None:
                points = []
                break
            points.append(screen_point)
            clip_ws.append(_clip_w_for_world_point(context, world_point))
        if len(points) == 3:
            _append_texture_batch(
                batches,
                batch_indices,
                triangle["image"],
                triangle["tint"],
                points,
                triangle["uvs"],
                triangle["alpha_image"],
                triangle["alpha_mode"],
                clip_ws=clip_ws,
            )
    return batches


def decal_preview_alpha_texture(decal):
    if decal is not None and getattr(decal, "data", None) is not None:
        for material in decal.data.materials:
            alpha_info = material_preview_alpha_image(material)
            if alpha_info is not None:
                return alpha_info
    return None


def carve_decal_preview_grid_screen_batches(context, decal, steps=CARVE_DECAL_PREVIEW_GRID_STEPS):
    image, tint = decal_preview_texture(decal)
    if image is None:
        return []
    alpha_info = decal_preview_alpha_texture(decal)
    alpha_image = alpha_info["image"] if alpha_info is not None else None
    alpha_mode = alpha_info["mode"] if alpha_info is not None else "NONE"
    preview_quads = carve_decal_preview_screen_quads(context, decal, steps=steps)
    if not preview_quads:
        return []
    batch = _empty_texture_batch(image, tint, alpha_image, alpha_mode)
    matrix = overlay_display_matrix(decal)
    for points, uv_quad in preview_quads:
        tri_points, tri_uvs = _quad_triangles(points, uv_quad)
        clip_ws = []
        for uv in uv_quad:
            world_point = matrix @ _decal_local_point_from_uv(decal, uv)
            clip_ws.append(_clip_w_for_world_point(context, world_point))
        tri_clip_ws = _quad_triangle_values(clip_ws)
        batch["coords"].extend((point.x, point.y) for point in tri_points)
        batch["uvs"].extend(tri_uvs)
        uv_over_ws, inv_ws = _texture_perspective_attributes(tri_uvs, tri_clip_ws)
        batch["uv_over_ws"].extend(uv_over_ws)
        batch["inv_ws"].extend(inv_ws)
    return [batch] if batch["coords"] else []


def _draw_textured_preview_batches(shader, preview_batches):
    texture_shader = _get_texture_shader()
    if texture_shader is None or not preview_batches:
        shader.bind()
        return False
    drew_any = False
    for preview_batch in preview_batches:
        texture = get_image_texture(preview_batch["image"])
        alpha_texture = get_image_texture(preview_batch.get("alpha_image")) if preview_batch.get("alpha_image") is not None else texture
        coords = preview_batch["coords"]
        uvs = preview_batch["uvs"]
        uv_over_ws = preview_batch.get("uv_over_ws") or _texture_perspective_attributes(uvs)[0]
        inv_ws = preview_batch.get("inv_ws") or _texture_perspective_attributes(uvs)[1]
        if texture is None or alpha_texture is None or not coords:
            continue
        batch = batch_for_shader(
            texture_shader,
            "TRIS",
            {
                "pos": coords,
                "uv": uvs,
                "uv_over_w": uv_over_ws,
                "inv_w": inv_ws,
            },
        )
        try:
            texture_shader.bind()
            texture_shader.uniform_sampler("u_texture", texture)
            texture_shader.uniform_sampler("u_alpha_texture", alpha_texture)
            texture_shader.uniform_float("u_alpha", CARVE_DECAL_PREVIEW_ALPHA)
            texture_shader.uniform_float("u_alpha_mode", _alpha_mode_value(preview_batch.get("alpha_mode", "NONE")))
            texture_shader.uniform_float("u_tint", preview_batch["tint"])
            batch.draw(texture_shader)
            drew_any = True
        except Exception:
            continue
    shader.bind()
    return drew_any


def _draw_textured_preview_grid(shader, preview_quads, image, tint):
    batch = _empty_texture_batch(image, tint)
    for points, uv_quad in preview_quads:
        tri_points, tri_uvs = _quad_triangles(points, uv_quad)
        batch["coords"].extend((point.x, point.y) for point in tri_points)
        batch["uvs"].extend(tri_uvs)
        uv_over_ws, inv_ws = _texture_perspective_attributes(tri_uvs)
        batch["uv_over_ws"].extend(uv_over_ws)
        batch["inv_ws"].extend(inv_ws)
    return _draw_textured_preview_batches(shader, [batch])


def _draw_carve_decal_preview(shader, context, decal, corners):
    if decal is None or len(corners) < 3:
        return
    drew_preview = False
    mesh_batches = carve_decal_preview_mesh_screen_batches(context, decal)
    if mesh_batches and _draw_textured_preview_batches(shader, mesh_batches):
        drew_preview = True
    if not drew_preview:
        grid_batches = carve_decal_preview_grid_screen_batches(context, decal)
        if grid_batches and _draw_textured_preview_batches(shader, grid_batches):
            drew_preview = True
    if not drew_preview:
        _draw_filled_polygon(shader, corners, decal_preview_fallback_color(decal))
    _draw_carve_mask_darken(shader, context, decal)


def carve_preview_points(points, mouse_point):
    preview = [Vector(point) for point in points]
    if mouse_point is not None and preview:
        mouse = Vector(mouse_point)
        if (mouse - preview[-1]).length > 1.0:
            preview.append(mouse)
    return preview


def carve_overlay_colors(is_restore):
    if is_restore:
        return CARVE_RESTORE_FILL_COLOR, CARVE_RESTORE_LINE_COLOR
    return CARVE_SELECTION_FILL_COLOR, CARVE_SELECTION_LINE_COLOR


def _draw_carve_overlay(shader, corners, carve_points, mouse_point, is_restore=False):
    preview_points = carve_preview_points(carve_points, mouse_point)
    fill_color, line_color = carve_overlay_colors(is_restore)
    if len(preview_points) >= 3:
        _draw_filled_polygon(shader, preview_points, fill_color)
    if len(preview_points) >= 2:
        if not _draw_sdf_polyline(shader, preview_points, line_color, 2.0, closed=False):
            _draw_open_polyline(shader, preview_points, line_color)


def _draw_cursor_hud(shader, mouse_coord, text):
    font_id = 0
    blf.size(font_id, 13)
    text_width, text_height, lines = cursor_hud_text_dimensions(text)
    rect = cursor_hud_rect(mouse_coord, text_width, text_height)
    _draw_round_rect(shader, rect, BOTTOM_OPTIONS_COLOR, HUD_RADIUS, border_width=1.0)

    blf.color(font_id, 1.0, 1.0, 1.0, 0.95)
    y = rect["y_max"] - HUD_PADDING_Y
    for line in lines:
        _line_width, line_height = blf.dimensions(font_id, line)
        y -= line_height
        blf.position(font_id, rect["x_min"] + HUD_PADDING_X, y, 0)
        blf.draw(font_id, line)
        y -= HUD_LINE_GAP


def _carve_restore_overlay_state(operator):
    held_keys = {str(key).upper() for key in (getattr(operator, "_wheel_adjust_keys", None) or set())}
    return bool(getattr(operator, "_carve_restore", False) or held_keys.intersection({"CTRL", "LEFT_CTRL", "RIGHT_CTRL"}))


def _draw_move_guides(corners):
    position = guide_text_position(corners)
    font_id = 0
    blf.size(font_id, 12)
    blf.position(font_id, position.x, position.y, 0)
    blf.color(font_id, 0.9, 0.96, 0.9, 0.78)
    blf.draw(font_id, MOVE_GUIDES_TEXT)


def _axis_gizmo_axis_highlighted(axis_name, hovered_axis=None, active_axis=None):
    rotate_name = AXIS_GIZMO_ROTATION_HIT_PREFIX + str(axis_name)
    return axis_name in {hovered_axis, active_axis} or rotate_name in {hovered_axis, active_axis}


def _draw_axis_gizmo_rotation_arcs(shader, gizmo, hovered_axis=None, active_axis=None):
    arcs = axis_gizmo_rotation_arcs(gizmo)
    for arc in sorted(arcs.values(), key=lambda arc: arc["name"] in {hovered_axis, active_axis}):
        color = arc["color"]
        line_width = AXIS_GIZMO_LINE_WIDTH
        if arc["name"] in {hovered_axis, active_axis}:
            color = (min(color[0] + 0.08, 1.0), min(color[1] + 0.08, 1.0), min(color[2] + 0.08, 1.0), 1.0)
            line_width += 1.25
        if not _draw_sdf_polyline(shader, arc["points"], color, line_width, closed=False):
            _draw_open_polyline(shader, arc["points"], color)
        shader.bind()


def _draw_axis_gizmo(shader, gizmo, hovered_axis=None, active_axis=None, mode=AXIS_GIZMO_MODE_TRANSLATE):
    if not gizmo:
        return
    if mode == AXIS_GIZMO_MODE_ROTATE:
        _draw_axis_gizmo_rotation_arcs(shader, gizmo, hovered_axis=hovered_axis, active_axis=active_axis)
    else:
        planes = axis_gizmo_planes(gizmo)
        for plane_name in sorted(planes, key=lambda name: name in {hovered_axis, active_axis}):
            plane = planes[plane_name]
            color = plane["color"]
            if plane_name == hovered_axis or plane_name == active_axis:
                color = (min(color[0] + 0.08, 1.0), min(color[1] + 0.08, 1.0), min(color[2] + 0.08, 1.0), 0.54)
            _draw_filled_polygon(shader, plane["corners"], color)
            if not _draw_sdf_polyline(shader, plane["corners"], (color[0], color[1], color[2], min(color[3] + 0.22, 0.82)), 1.25):
                _draw_polyline(shader, plane["corners"], (color[0], color[1], color[2], min(color[3] + 0.22, 0.82)))
    shader.bind()
    for axis_name, control in gizmo.items():
        if (control["end"] - control["start"]).length <= EPSILON:
            continue
        color = control["color"]
        if _axis_gizmo_axis_highlighted(axis_name, hovered_axis, active_axis):
            color = (min(color[0] + 0.08, 1.0), min(color[1] + 0.08, 1.0), min(color[2] + 0.08, 1.0), 1.0)
        line_width = AXIS_GIZMO_LINE_WIDTH + (1.0 if _axis_gizmo_axis_highlighted(axis_name, hovered_axis, active_axis) else 0.0)
        if not _draw_sdf_polyline(shader, [control["start"], control["end"]], color, line_width, closed=False):
            _draw_open_polyline(shader, [control["start"], control["end"]], color)
    shader.bind()
    for axis_name, control in gizmo.items():
        segment_length = (control["end"] - control["start"]).length
        if segment_length <= EPSILON:
            continue
        color = control["color"]
        radius = min(AXIS_GIZMO_HANDLE_RADIUS, segment_length * 0.35)
        if _axis_gizmo_axis_highlighted(axis_name, hovered_axis, active_axis):
            color = (min(color[0] + 0.08, 1.0), min(color[1] + 0.08, 1.0), min(color[2] + 0.08, 1.0), 1.0)
            radius += 2.0
        _draw_triangle(shader, axis_gizmo_triangle_points(control, radius), color)
        if segment_length < 14.0:
            continue
        label_pos = control["handle_center"] + control["screen_axis"] * (radius + 6.0)
        font_id = 0
        blf.size(font_id, 11)
        blf.position(font_id, label_pos.x - 3.0, label_pos.y - 4.0, 0)
        blf.color(font_id, color[0], color[1], color[2], color[3])
        blf.draw(font_id, axis_name)
    shader.bind()
    if mode == AXIS_GIZMO_MODE_ROTATE:
        return
    center_handle = axis_gizmo_center_handle(gizmo)
    if center_handle:
        color = center_handle["color"]
        if hovered_axis == "SCALE" or active_axis == "SCALE":
            color = (1.0, 0.93, 0.28, 1.0)
        _draw_round_rect(
            shader, center_handle["rect"], color, 3.0,
            border_width=1.0, border_color=(0.05, 0.06, 0.04, 0.85),
        )
        shader.bind()


def bottom_overlay_shows_hint(operator, axis_tooltip_visible=False):
    return should_draw_placement_projection_hint(
        has_target=getattr(operator, "target", None) is not None,
        is_locked=getattr(operator, "_is_locked", False),
        is_sticky_move=getattr(operator, "_sticky_move", False),
        drag_mode=getattr(operator, "_drag_mode", None),
        is_carve_mode=bool(getattr(operator, "_carve_mode", False)),
        has_axis_tooltip=axis_tooltip_visible,
    )


def _draw_bottom_overlay_for_operator(shader, operator, context, guides_enabled, axis_tooltip_visible=False):
    apply_button_visible_fn = getattr(operator, "_apply_button_visible", None)
    if apply_button_visible_fn:
        should_draw_apply = apply_button_visible_fn()
    else:
        should_draw_apply = getattr(operator, "_is_locked", False)
    if not should_draw_apply:
        return None, False
    layout = bottom_overlay_for_context(context)
    if layout is None:
        return None, False
    scale = layout["scale"]
    carve_active = bool(getattr(operator, "_carve_mode", False))
    _draw_round_rect(
        shader, layout["plate"], BOTTOM_OPTIONS_COLOR, BOTTOM_OPTIONS_RADIUS * scale, border_width=scale,
    )
    values = {
        "guides": guides_enabled,
        "decals_trim": getattr(operator.preview, "bam_decalit_decals_trim", operator.preview.get("bam_decalit_decals_trim", False)),
        "backface": bool(operator.preview.get("bam_decalit_backface", True)),
        "interactive_fast_preview": getattr(context.scene, "bam_decalit_interactive_fast_preview", False),
    }
    _draw_bottom_overlay_controls(
        shader, layout, values, getattr(operator, "_bottom_checkbox_hovered", None), carve_active,
        getattr(operator, "_bottom_button_hovered", None),
    )
    _draw_apply_button(
        shader, layout["apply"], scale, getattr(operator, "_apply_button_hovered", False),
        not carve_active, layout["compact_apply"],
    )
    hint_visible = layout["hint"] is not None and bottom_overlay_shows_hint(operator, axis_tooltip_visible)
    if hint_visible:
        _draw_bottom_overlay_hint(shader, layout)
    return layout, hint_visible


def _draw_callback(operator):
    context = bpy.context
    if operator.preview is None:
        return
    if context.area is None or context.area.type != "VIEW_3D":
        return
    blend = gpu.state.blend_get()
    line_width = gpu.state.line_width_get()
    try:
        gpu.state.blend_set("ALPHA")
        gpu.state.line_width_set(2.0)
        _draw_overlay(operator, context)
    finally:
        gpu.state.line_width_set(line_width)
        gpu.state.blend_set(blend)


def _draw_overlay(operator, context):
    corners = screen_corners(context, operator.preview)

    shader = _shader()
    shader.bind()
    hotkey_move = getattr(operator, "_hotkey_move", None)
    if hotkey_move is not None and hotkey_move.axis is not None:
        _draw_move_constraint(shader, context, hotkey_move)
    guides_enabled = getattr(context.scene, "bam_decalit_guides", True)
    if not projected_overlay_points_drawable(corners, context.region.width, context.region.height):
        toolbar, hint_visible = _draw_bottom_overlay_for_operator(shader, operator, context, guides_enabled)
        _draw_hover_tooltip(shader, operator, context, toolbar, hint_visible)
        return
    frame_color = frame_color_for_state(
        getattr(operator, "_sticky_move", False),
        is_placing=not getattr(operator, "_is_locked", False) or getattr(operator, "_drag_mode", None) == "MOVE",
    )
    mouse = getattr(operator, "_last_mouse_region", None)
    hovered_control = hovered_control_from_corners(corners, mouse) if mouse is not None else None
    hovered_name = hovered_control["name"] if hovered_control else None
    hovered_corner = hovered_control["index"] if hovered_control and hovered_name == "corner" else None
    if getattr(operator, "_carve_mode", False):
        _draw_carve_decal_preview(shader, context, operator.preview, corners)
        _draw_carve_overlay(
            shader,
            corners,
            getattr(operator, "_carve_points", []),
            mouse,
            _carve_restore_overlay_state(operator),
        )
    if should_draw_bbox_grid(guides_enabled):
        _draw_bbox_subdivision_guides(shader, corners)
    alignment_points = alignment_line_points(operator)
    if alignment_points:
        _draw_alignment_line(shader, alignment_points[0], alignment_points[1])
    if not _draw_sdf_polyline(shader, corners, frame_color, FRAME_LINE_WIDTH):
        _draw_polyline(shader, corners, frame_color)
    center_frame = center_square_screen_corners(context, operator.preview)
    if center_frame:
        if not _draw_sdf_polyline(shader, center_frame, CENTER_FRAME_COLOR, CENTER_FRAME_LINE_WIDTH):
            _draw_polyline(shader, center_frame, CENTER_FRAME_COLOR)
    for index, corner in enumerate(corners):
        if not _draw_control_icon(
            shader,
            "corner",
            corner,
            CORNER_ICON_SIZE,
            fallback_draw_fn=lambda corner=corner: _draw_square(
                shader,
                corner,
                HANDLE_SIZE * 1.5,
                CONTROL_ICON_BACKGROUND_COLOR,
            ),
            is_hovered=hovered_name == "corner" and hovered_corner == index,
        ):
            pass
    for name, control in side_scale_controls_from_corners(corners).items():
        color = SIDE_SCALE_COLOR
        if hovered_name == "side_scale" and hovered_control.get("index") == name:
            color = (1.0, 0.95, 0.35, 1.0)
        shader.bind()
        if not _draw_sdf_polyline(
            shader,
            [control["line_start"], control["line_end"]],
            color,
            FRAME_LINE_WIDTH,
            closed=False,
        ):
            _draw_open_polyline(shader, [control["line_start"], control["line_end"]], color)
        for head in control.get("heads", (control["head"],)):
            shader.bind()
            _draw_triangle(shader, head, color)
    depth_status = ""
    if should_draw_normal_arrows(guides_enabled) and not getattr(operator, "_carve_mode", False):
        adjusting = bool(
            (getattr(operator, "_axis_drag_axis", None) == "Z"
             and operator._axis_drag_z_adjust_mode == AXIS_Z_ADJUST_CAGE)
            or "Z" in (getattr(operator, "_axis_drag_plane", None) or "")
            or (hotkey_move and hotkey_move.axis == "Z")
            or "C" in (getattr(operator, "_wheel_adjust_keys", None) or ())
        )
        guides = normal_arrow_screen_geometry(
            context, operator.preview, corners, target=getattr(operator, "target", None), full=adjusting,
            mode=getattr(operator, "_projection_mode", None),
        )
        _draw_normal_arrows(shader, guides, adjusting)
        if adjusting and guides:
            depth_status = f"  |  Corner hits {sum(g[-1] for g in guides)}/{len(guides)}"
    shader.bind()
    control = rotation_control_from_corners(corners)
    if not _draw_sdf_polyline(shader, [control["line_start"], control["line_end"]], frame_color, FRAME_LINE_WIDTH, closed=False):
        _draw_open_polyline(shader, [control["line_start"], control["line_end"]], frame_color)
    _draw_control_icon(
        shader,
        "rotate",
        control["handle_center"],
        ROTATION_ICON_SIZE,
        fallback_draw_fn=lambda: _draw_rotation_icon(
            shader,
            control["handle_center"],
            ROTATION_HANDLE_RADIUS * 0.55,
            (0.05, 0.08, 0.1, 1.0),
        ),
        is_hovered=hovered_name == "rotate",
    )
    shader.bind()
    flip_controls = flip_controls_from_corners(corners)
    flip_line_start = flip_controls["flip"]["line_start"]
    flip_line_end = flip_controls["flip_vertical"]["line_end"]
    if not _draw_sdf_polyline(shader, [flip_line_start, flip_line_end], frame_color, FRAME_LINE_WIDTH, closed=False):
        _draw_open_polyline(shader, [flip_line_start, flip_line_end], frame_color)
    _draw_control_icon(
        shader,
        "flip",
        flip_controls["flip"]["handle_center"],
        FLIP_ICON_SIZE,
        fallback_draw_fn=lambda: _draw_flip_icon(
            shader,
            flip_controls["flip"]["handle_center"],
            FLIP_HANDLE_RADIUS * 0.72,
            (0.05, 0.08, 0.1, 1.0),
        ),
        is_hovered=hovered_name == "flip",
    )
    _draw_control_icon(
        shader,
        "flip_vertical",
        flip_controls["flip_vertical"]["handle_center"],
        FLIP_ICON_SIZE,
        fallback_draw_fn=lambda: _draw_flip_icon(
            shader,
            flip_controls["flip_vertical"]["handle_center"],
            FLIP_HANDLE_RADIUS * 0.72,
            (0.05, 0.08, 0.1, 1.0),
        ),
        is_hovered=hovered_name == "flip_vertical",
    )
    shader.bind()
    axis_controls = axis_gizmo(context, operator.preview) if getattr(operator, "_is_locked", False) and not getattr(operator, "_carve_mode", False) else None
    axis_gizmo_mode = getattr(operator, "_axis_gizmo_mode", AXIS_GIZMO_MODE_TRANSLATE)
    if axis_gizmo_mode not in {AXIS_GIZMO_MODE_TRANSLATE, AXIS_GIZMO_MODE_ROTATE}:
        axis_gizmo_mode = AXIS_GIZMO_MODE_TRANSLATE
    hovered_axis = axis_gizmo_hit(axis_controls, mouse, mode=axis_gizmo_mode) if mouse is not None else None
    active_axis = None
    if hotkey_move is not None:
        active_axis = hotkey_move.axis
        hovered_axis = None
    elif getattr(operator, "_drag_mode", None) == "AXIS_MOVE":
        active_axis = getattr(operator, "_axis_drag_axis", None)
    elif getattr(operator, "_drag_mode", None) == "AXIS_PLANE":
        active_axis = getattr(operator, "_axis_drag_plane", None)
    elif getattr(operator, "_drag_mode", None) == "AXIS_SCALE":
        active_axis = "SCALE"
    elif getattr(operator, "_drag_mode", None) == "ROTATE" and axis_gizmo_mode == AXIS_GIZMO_MODE_ROTATE:
        active_axis = AXIS_GIZMO_ROTATION_HIT_PREFIX + getattr(operator, "_drag_rotation_axis", "Z")
    axis_tooltip_visible = False
    if axis_controls:
        _draw_axis_gizmo(
            shader,
            axis_controls,
            hovered_axis=hovered_axis,
            active_axis=active_axis,
            mode=axis_gizmo_mode,
        )
        tooltip = axis_gizmo_tooltip(
            hovered_axis, mode=axis_gizmo_mode, auto_offset=operator.preview.get("bam_decalit_auto_offset", False),
        )
        axis_tooltip_visible = bool(tooltip and mouse is not None and getattr(operator, "_drag_mode", None) is None)
        if axis_tooltip_visible:
            _draw_cursor_hud(shader, mouse, tooltip)
        shader.bind()
    is_move_mode = (
        not getattr(operator, "_is_locked", False)
        or getattr(operator, "_sticky_move", False)
        or getattr(operator, "_drag_mode", None) == "MOVE"
    )
    if hotkey_move is None and should_draw_move_guides(guides_enabled, is_move_mode):
        _draw_move_guides(corners)
    toolbar, hint_visible = _draw_bottom_overlay_for_operator(
        shader, operator, context, guides_enabled, axis_tooltip_visible=axis_tooltip_visible,
    )
    is_carve_mode = bool(getattr(operator, "_carve_mode", False))
    if is_carve_mode:
        hud_text = carve_mode_hud_text(_carve_restore_overlay_state(operator))
    elif getattr(operator, "_hud_text", ""):
        hud_text = getattr(operator, "_hud_text", "")
    else:
        hud_text = ""
    hud_mouse = getattr(operator, "_hud_mouse", None)
    if should_draw_cursor_hud(
        getattr(operator, "_sticky_move", False),
        getattr(operator, "_drag_mode", None),
        hud_text,
        hud_mouse,
        is_carve_mode=is_carve_mode,
    ):
        _draw_cursor_hud(shader, hud_mouse, hud_text + depth_status)
    handle = hovered_name if getattr(operator, "_is_locked", False) and not axis_tooltip_visible else None
    _draw_hover_tooltip(shader, operator, context, toolbar, hint_visible, handle)
