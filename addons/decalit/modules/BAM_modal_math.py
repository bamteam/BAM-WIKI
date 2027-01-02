import math

from mathutils import Matrix, Vector

from .BAM_modal_state import is_decal_move_mode_active
from .BAM_operator_constants import (
    AXIS_CAGE_DRAG_PIXELS_PER_UNIT,
    AXIS_SCALE_PIXELS_PER_FACTOR,
    AXIS_Z_ADJUST_CAGE,
    AXIS_Z_ADJUST_OFFSET,
    DRAG_MOVE,
    HANDLE_SIGNS,
    STICKY_ROTATION_STEP,
    STICKY_SCALE_STEP,
    VIEW_NAVIGATION_EVENT_TYPES,
    WHEEL_ADJUST_CAGE,
    WHEEL_ADJUST_ROTATE,
    WHEEL_ADJUST_SCALE,
)
from ..core.BAM_placement_math import surface_matrix, surface_matrix_preserving_tangent


def batch_card_layout(sizes):
    """Return centered rows in library order, with a gap between unequal footprints."""
    mean_width = sum(w for w, h in sizes) / len(sizes)
    gap = 0.08 * min(mean_width, sum(h for w, h in sizes) / len(sizes))
    columns = max(1, round(math.sqrt(sum(h for w, h in sizes) / mean_width)))
    rows = [sizes[i:i + columns] for i in range(0, len(sizes), columns)]
    heights = [max(h for w, h in row) for row in rows]
    widths = [sum(w for w, h in row) + gap * (len(row) - 1) for row in rows]
    height = sum(heights) + gap * (len(rows) - 1)
    y = height / 2
    centers = []
    for row, row_width, row_height in zip(rows, widths, heights):
        x = -row_width / 2
        for width, _ in row:
            centers.append((x + width / 2, y - row_height / 2))
            x += width + gap
        y -= row_height + gap
    return centers, max(widths), height


def initial_place_click_state(has_target):
    if has_target:
        return {"is_locked": True, "drag_mode": None, "sticky_move": False}
    return {"is_locked": False, "drag_mode": DRAG_MOVE, "sticky_move": True}


def move_activation_state(is_sticky):
    return {"is_locked": False, "drag_mode": DRAG_MOVE, "sticky_move": bool(is_sticky)}


def sticky_move_activation_state():
    return move_activation_state(is_sticky=True)


def sticky_wheel_delta(event_type):
    if event_type in {"WHEELUPMOUSE", "WHEELINMOUSE"}:
        return 1
    if event_type in {"WHEELDOWNMOUSE", "WHEELOUTMOUSE"}:
        return -1
    return 0


def wheel_scaled_dimensions(width, height, direction):
    if direction == 0:
        return max(float(width), 0.001), max(float(height), 0.001)
    factor = STICKY_SCALE_STEP ** int(direction)
    return max(float(width) * factor, 0.001), max(float(height) * factor, 0.001)


def wheel_adjusted_int(value, direction, minimum, maximum):
    return max(int(minimum), min(int(maximum), int(value) + int(direction)))


def wheel_adjusted_float(value, direction, step, minimum):
    return max(float(minimum), float(value) + float(direction) * float(step))


def wheel_adjusted_angle(value, direction):
    return float(value) + float(direction) * STICKY_ROTATION_STEP


def rotation_hud_text(angle):
    degrees = math.degrees(float(angle))
    if abs(degrees) < 0.05:
        degrees = 0.0
    return f"Rotate {degrees:.1f} deg"


def wheel_adjust_requires_topology_sync(mode):
    return mode in {WHEEL_ADJUST_SCALE, WHEEL_ADJUST_CAGE, WHEEL_ADJUST_ROTATE}


def wheel_adjust_keys_for_event(held_keys, event):
    keys = {str(key).upper() for key in (held_keys or set())}
    if bool(getattr(event, "ctrl", False)):
        keys.add("CTRL")
    return keys


def should_pass_through_view_navigation(event_type, event_value, is_locked, drag_mode, is_navigating_view):
    if not is_locked or drag_mode is not None:
        return False
    if event_type == "MOUSEMOVE" and is_navigating_view:
        return True
    return event_type in VIEW_NAVIGATION_EVENT_TYPES


def should_pass_through_non_view_region(mouse_x, mouse_y, region_x, region_y, region_width, region_height):
    return not (
        region_x <= mouse_x < region_x + region_width
        and region_y <= mouse_y < region_y + region_height
    )


def is_mouse_in_region(mouse_x, mouse_y, region):
    return bool(
        getattr(region, "x", 0) <= mouse_x < getattr(region, "x", 0) + getattr(region, "width", 0)
        and getattr(region, "y", 0) <= mouse_y < getattr(region, "y", 0) + getattr(region, "height", 0)
    )


def should_pass_through_non_window_area_region(context, event):
    if not hasattr(event, "mouse_x") or not hasattr(event, "mouse_y"):
        return False
    area = getattr(context, "area", None)
    regions = getattr(area, "regions", None)
    if not regions:
        return False
    for region in regions:
        if getattr(region, "type", None) == "WINDOW":
            continue
        if is_mouse_in_region(event.mouse_x, event.mouse_y, region):
            return True
    return False


def should_pass_through_event_outside_view(context, event, drag_mode):
    if drag_mode is not None:
        return False
    if should_pass_through_non_window_area_region(context, event):
        return True
    region = getattr(context, "region", None)
    if region is None:
        return False
    if getattr(region, "type", None) != "WINDOW":
        return True
    if not hasattr(event, "mouse_x") or not hasattr(event, "mouse_y"):
        return False
    return should_pass_through_non_view_region(
        event.mouse_x,
        event.mouse_y,
        region.x,
        region.y,
        region.width,
        region.height,
    )


def should_reposition_on_surface_click(is_ctrl_pressed, is_locked, is_sticky_move, drag_mode):
    return bool(is_ctrl_pressed or is_decal_move_mode_active(is_locked, is_sticky_move, drag_mode))


def should_begin_alignment_on_surface_click(
    is_shift_pressed,
    has_target,
    is_locked,
    is_sticky_move,
    drag_mode,
    is_carve_mode=False,
):
    return bool(
        is_shift_pressed
        and has_target
        and is_locked
        and not is_sticky_move
        and drag_mode is None
        and not is_carve_mode
    )


def screen_angle(center, point):
    delta = Vector(point) - Vector(center)
    if delta.length <= 1e-6:
        return 0.0
    return math.atan2(delta.y, delta.x)


def rotated_matrix_around_local_axis(matrix, axis, angle):
    axis = str(axis).upper()
    if axis not in {"X", "Y", "Z"}:
        axis = "Z"
    return Matrix(matrix) @ Matrix.Rotation(angle, 4, axis)


def rotated_matrix_around_local_z(matrix, angle):
    return rotated_matrix_around_local_axis(matrix, "Z", angle)


def rotation_snap_step_from_tool_settings(tool_settings, fallback=STICKY_ROTATION_STEP):
    if tool_settings is not None:
        for attr_name in ("snap_angle_increment_3d", "snap_angle_increment_2d", "snap_angle_increment"):
            value = getattr(tool_settings, attr_name, None)
            if value is None:
                continue
            try:
                value = float(value)
            except (TypeError, ValueError):
                continue
            if value > 1e-9:
                return value
    return max(float(fallback), 1e-9)


def scene_rotation_snap_step(context):
    tool_settings = getattr(context, "tool_settings", None)
    if tool_settings is None:
        scene = getattr(context, "scene", None)
        tool_settings = getattr(scene, "tool_settings", None)
    return rotation_snap_step_from_tool_settings(tool_settings)


def snapped_angle_delta(angle_delta, step):
    step = max(float(step), 1e-9)
    scaled = float(angle_delta) / step
    if scaled >= 0.0:
        units = math.floor(scaled + 0.5)
    else:
        units = math.ceil(scaled - 0.5)
    return units * step


def opposite_handle(handle):
    return (handle + 2) % 4


def local_corner(width, height, handle):
    sign_x, sign_y = HANDLE_SIGNS[handle]
    return Vector((sign_x * width * 0.5, sign_y * height * 0.5, 0.0))


def anchored_resize_matrix(start_matrix, anchor_handle, anchor_world, width, height):
    matrix = Matrix(start_matrix)
    matrix.translation = Vector(anchor_world) - (matrix.to_3x3() @ local_corner(width, height, anchor_handle))
    return matrix


def move_local_offset_from_hit(matrix, hit_base):
    local_offset = Matrix(matrix).inverted() @ Vector(hit_base)
    local_offset.z = 0.0
    return local_offset


def move_matrix_from_hit(hit_base, normal, previous_matrix, local_offset, fallback_up_hint=None):
    matrix = surface_matrix_preserving_tangent(
        hit_base,
        normal,
        previous_matrix,
        fallback_up_hint=fallback_up_hint,
    )
    if local_offset is not None:
        matrix.translation = Vector(hit_base) - (matrix.to_3x3() @ Vector(local_offset))
    return matrix


def top_edge_alignment_matrix(line_start, line_end, normal, width, height, fallback_matrix=None):
    z_axis = Vector(normal)
    if z_axis.length <= 1e-8:
        if fallback_matrix is not None:
            z_axis = Matrix(fallback_matrix).to_3x3() @ Vector((0.0, 0.0, 1.0))
        else:
            z_axis = Vector((0.0, 0.0, 1.0))
    z_axis.normalize()

    start = Vector(line_start)
    end = Vector(line_end)
    tangent = end - start
    tangent = tangent - z_axis * tangent.dot(z_axis)
    if tangent.length <= 1e-8:
        if fallback_matrix is not None:
            return Matrix(fallback_matrix)
        return surface_matrix(start, z_axis)
    tangent.normalize()

    y_axis = z_axis.cross(tangent)
    if y_axis.length <= 1e-8:
        if fallback_matrix is not None:
            return Matrix(fallback_matrix)
        return surface_matrix(start, z_axis)
    y_axis.normalize()
    x_axis = y_axis.cross(z_axis)
    if x_axis.length <= 1e-8:
        x_axis = tangent
    else:
        x_axis.normalize()
    y_axis = z_axis.cross(x_axis)
    y_axis.normalize()

    midpoint = (start + end) * 0.5
    loc = midpoint - y_axis * (max(float(height), 0.001) * 0.5)
    return Matrix(
        (
            (x_axis.x, y_axis.x, z_axis.x, loc.x),
            (x_axis.y, y_axis.y, z_axis.y, loc.y),
            (x_axis.z, y_axis.z, z_axis.z, loc.z),
            (0.0, 0.0, 0.0, 1.0),
        )
    )


def alignment_width_from_points(line_start, line_end, normal, minimum=0.001):
    normal = Vector(normal)
    if normal.length > 1e-8:
        normal.normalize()
    delta = Vector(line_end) - Vector(line_start)
    if normal.length > 1e-8:
        delta = delta - normal * delta.dot(normal)
    return max(float(minimum), delta.length)


def local_side_midpoint(width, height, side):
    side = str(side).upper()
    points = {
        "X_NEG": (-float(width) * 0.5, 0.0, 0.0),
        "X_POS": (float(width) * 0.5, 0.0, 0.0),
        "Y_NEG": (0.0, -float(height) * 0.5, 0.0),
        "Y_POS": (0.0, float(height) * 0.5, 0.0),
    }
    return Vector(points.get(side, (0.0, 0.0, 0.0)))


def opposite_side(side):
    return {
        "X_NEG": "X_POS",
        "X_POS": "X_NEG",
        "Y_NEG": "Y_POS",
        "Y_POS": "Y_NEG",
    }.get(str(side).upper())


def resize_dimensions_from_side_delta(
    start_width,
    start_height,
    side,
    delta,
    x_axis,
    y_axis,
    px_per_unit_x,
    px_per_unit_y,
    centered=False,
):
    side = str(side).upper()
    multiplier = 2.0 if centered else 1.0
    if side.startswith("X_"):
        sign = -1.0 if side.endswith("NEG") else 1.0
        width_delta = multiplier * sign * Vector(delta).dot(x_axis) / max(float(px_per_unit_x), 0.001)
        return max(0.001, float(start_width) + width_delta), max(0.001, float(start_height))
    sign = -1.0 if side.endswith("NEG") else 1.0
    height_delta = multiplier * sign * Vector(delta).dot(y_axis) / max(float(px_per_unit_y), 0.001)
    return max(0.001, float(start_width)), max(0.001, float(start_height) + height_delta)


def anchored_side_resize_matrix(start_matrix, anchor_side, anchor_world, width, height):
    matrix = Matrix(start_matrix)
    matrix.translation = Vector(anchor_world) - (matrix.to_3x3() @ local_side_midpoint(width, height, anchor_side))
    return matrix


def axis_drag_units_from_mouse_delta(start_mouse, current_mouse, screen_axis, pixels_per_unit):
    screen_axis = Vector(screen_axis)
    if screen_axis.length <= 1e-9 or float(pixels_per_unit) <= 1e-9:
        return 0.0
    screen_axis.normalize()
    return (Vector(current_mouse) - Vector(start_mouse)).dot(screen_axis) / float(pixels_per_unit)


def projected_move_axes(view_projection, matrix, region_size):
    pivot = view_projection @ Vector((*matrix.translation, 1.0))
    if pivot.w <= 1e-8:
        return {}
    width, height = region_size
    screen_axes = {}
    for index, axis in enumerate("XYZ"):
        direction = matrix.col[index].xyz.normalized()
        clip = view_projection @ Vector((*direction, 0.0))
        # Derivative of the perspective divide at the decal pivot, in pixels per world unit.
        screen_axes[axis] = Vector((
            (clip.x - pivot.x * clip.w / pivot.w) * width / (2.0 * pivot.w),
            (clip.y - pivot.y * clip.w / pivot.w) * height / (2.0 * pivot.w),
        ))
    return screen_axes


def automatic_move_axis(mouse_delta, screen_axes, min_drag=6.0):
    if mouse_delta.length < min_drag or not screen_axes:
        return None
    max_size = max(projected.length for projected in screen_axes.values())
    if max_size <= 1e-8:
        return None
    visible_axes = (axis for axis, projected in screen_axes.items() if projected.length >= max_size * 0.12)
    return max(visible_axes, key=lambda axis: abs(mouse_delta.dot(screen_axes[axis].normalized())), default=None)


def axis_pixels_per_unit(axis, axes, fallback=AXIS_CAGE_DRAG_PIXELS_PER_UNIT):
    axis = str(axis).upper()
    if axes is not None:
        if axis == "X":
            return max(float(axes[3]), 1e-9)
        if axis == "Y":
            return max(float(axes[4]), 1e-9)
        if axis == "Z":
            values = [float(value) for value in (axes[3], axes[4]) if float(value) > 1e-9]
            if values:
                return sum(values) / len(values)
    return max(float(fallback), 1e-9)


def axis_z_adjust_mode_from_event(axis, event):
    if str(axis).upper() == "Z" and bool(getattr(event, "shift", False)):
        return AXIS_Z_ADJUST_OFFSET
    return AXIS_Z_ADJUST_CAGE


def axis_scale_factor_from_mouse_delta(start_mouse, current_mouse, _center=None, pixels_per_factor=AXIS_SCALE_PIXELS_PER_FACTOR):
    scale = max(float(pixels_per_factor), 1e-9)
    delta = Vector(current_mouse) - Vector(start_mouse)
    dominant_delta = delta.x if abs(delta.x) >= abs(delta.y) else delta.y
    return max(0.001, 1.0 + dominant_delta / scale)


def axis_plane_drag_units_from_mouse_delta(
    start_mouse,
    current_mouse,
    screen_axis_a,
    screen_axis_b,
    pixels_per_unit_a,
    pixels_per_unit_b,
):
    axis_a = Vector(screen_axis_a)
    axis_b = Vector(screen_axis_b)
    if axis_a.length <= 1e-9 or axis_b.length <= 1e-9:
        return 0.0, 0.0
    axis_a.normalize()
    axis_b.normalize()
    scale_a = max(float(pixels_per_unit_a), 1e-9)
    scale_b = max(float(pixels_per_unit_b), 1e-9)
    col_a = axis_a * scale_a
    col_b = axis_b * scale_b
    delta = Vector(current_mouse) - Vector(start_mouse)
    determinant = col_a.x * col_b.y - col_b.x * col_a.y
    if abs(determinant) <= 1e-9:
        return delta.dot(axis_a) / scale_a, delta.dot(axis_b) / scale_b
    units_a = (delta.x * col_b.y - col_b.x * delta.y) / determinant
    units_b = (col_a.x * delta.y - delta.x * col_a.y) / determinant
    return units_a, units_b


def axis_move_matrix_from_delta(start_matrix, axis, units):
    matrix = Matrix(start_matrix)
    local_axes = {
        "X": Vector((1.0, 0.0, 0.0)),
        "Y": Vector((0.0, 1.0, 0.0)),
        "Z": Vector((0.0, 0.0, 1.0)),
    }
    direction = matrix.to_3x3() @ local_axes.get(str(axis).upper(), Vector((0.0, 0.0, 0.0)))
    if direction.length <= 1e-9:
        return matrix
    direction.normalize()
    matrix.translation = matrix.translation + direction * float(units)
    return matrix


def axis_plane_move_matrix_from_delta(start_matrix, plane, units_a, units_b):
    plane = str(plane).upper()
    matrix = Matrix(start_matrix)
    if plane == "XY":
        matrix = axis_move_matrix_from_delta(matrix, "X", units_a)
        matrix = axis_move_matrix_from_delta(matrix, "Y", units_b)
    elif plane == "XZ":
        matrix = axis_move_matrix_from_delta(matrix, "X", units_a)
    elif plane == "YZ":
        matrix = axis_move_matrix_from_delta(matrix, "Y", units_a)
    return matrix


def axis_cage_from_delta(start_cage, delta):
    return max(0.0, float(start_cage) + float(delta))


def depth_from_drag(start_cage, units):
    # The display frame initially travels half as far as the physical cage.
    return axis_cage_from_delta(start_cage, 2.0 * units)


def axis_offset_from_delta(start_offset, delta):
    return max(0.0, float(start_offset) + float(delta))


def resize_dimensions_from_screen_delta(
    start_width,
    start_height,
    handle,
    delta,
    x_axis,
    y_axis,
    px_per_unit_x,
    px_per_unit_y,
    centered,
):
    sign_x, sign_y = HANDLE_SIGNS[handle]
    multiplier = 2.0 if centered else 1.0
    width_delta = multiplier * sign_x * delta.dot(x_axis) / max(px_per_unit_x, 0.001)
    height_delta = multiplier * sign_y * delta.dot(y_axis) / max(px_per_unit_y, 0.001)
    return max(0.001, start_width + width_delta), max(0.001, start_height + height_delta)


