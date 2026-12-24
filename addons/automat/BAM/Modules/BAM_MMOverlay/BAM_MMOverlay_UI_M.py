import math

import gpu
from gpu_extras.batch import batch_for_shader


def _clamp_radius(rect, radius):
    _x, _y, w, h = rect
    return max(0.0, min(float(radius), (w * 0.5) - 0.5, (h * 0.5) - 0.5))


def _resolve_segments(radius, segments):
    return max(int(segments), min(18, max(6, int(math.ceil(radius * 0.85)))))


def _snap_line_vertex(point):
    return (math.floor(point[0]) + 0.5, math.floor(point[1]) + 0.5)


def draw_rect(shader, rect, color):
    x, y, w, h = rect
    vertices = (
        (x, y),
        (x + w, y),
        (x + w, y + h),
        (x, y + h),
    )
    batch = batch_for_shader(shader, 'TRI_FAN', {"pos": vertices})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)


def draw_rect_outline(shader, rect, color, line_width=1.0):
    x, y, w, h = rect
    vertices = (
        (x, y),
        (x + w, y),
        (x + w, y + h),
        (x, y + h),
        (x, y),
    )
    if line_width <= 1.25:
        vertices = tuple(_snap_line_vertex(vertex) for vertex in vertices)
    gpu.state.line_width_set(line_width)
    batch = batch_for_shader(shader, 'LINE_STRIP', {"pos": vertices})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)
    gpu.state.line_width_set(1.0)


def get_rounded_rect_vertices(rect, radius=8.0, segments=6, closed=False):
    x, y, w, h = rect
    radius = _clamp_radius(rect, radius)
    if radius <= 0.0:
        vertices = [
            (x, y),
            (x + w, y),
            (x + w, y + h),
            (x, y + h),
        ]
        if closed:
            vertices.append(vertices[0])
        return tuple(vertices)

    segments = _resolve_segments(radius, segments)
    corners = (
        ((x + w - radius, y + radius), -math.pi * 0.5, 0.0),
        ((x + w - radius, y + h - radius), 0.0, math.pi * 0.5),
        ((x + radius, y + h - radius), math.pi * 0.5, math.pi),
        ((x + radius, y + radius), math.pi, math.pi * 1.5),
    )

    vertices = []
    for corner_index, (center, start_angle, end_angle) in enumerate(corners):
        for step in range(segments + 1):
            if corner_index > 0 and step == 0:
                continue
            angle = start_angle + ((end_angle - start_angle) * (step / segments))
            vertices.append((
                center[0] + math.cos(angle) * radius,
                center[1] + math.sin(angle) * radius,
            ))

    if closed and vertices:
        vertices.append(vertices[0])

    return tuple(vertices)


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
    x, y, w, h = rect
    radius = _clamp_radius(rect, radius)
    if radius <= 0.0:
        vertices = [
            (x, y),
            (x + w, y),
            (x + w, y + h),
            (x, y + h),
        ]
        if closed:
            vertices.append(vertices[0])
        return tuple(vertices)

    segments = _resolve_segments(radius, segments)
    vertices = []

    def append_point(point):
        if not vertices:
            vertices.append(point)
            return
        if math.hypot(vertices[-1][0] - point[0], vertices[-1][1] - point[1]) > 1e-6:
            vertices.append(point)

    corners = (
        (
            round_bottom_right,
            (x + w - radius, y + radius),
            -math.pi * 0.5,
            0.0,
            (x + w, y),
        ),
        (
            round_top_right,
            (x + w - radius, y + h - radius),
            0.0,
            math.pi * 0.5,
            (x + w, y + h),
        ),
        (
            round_top_left,
            (x + radius, y + h - radius),
            math.pi * 0.5,
            math.pi,
            (x, y + h),
        ),
        (
            round_bottom_left,
            (x + radius, y + radius),
            math.pi,
            math.pi * 1.5,
            (x, y),
        ),
    )

    for is_rounded, center, start_angle, end_angle, corner_point in corners:
        if is_rounded:
            for step in range(segments + 1):
                angle = start_angle + ((end_angle - start_angle) * (step / segments))
                append_point((
                    center[0] + math.cos(angle) * radius,
                    center[1] + math.sin(angle) * radius,
                ))
        else:
            append_point(corner_point)

    if closed and vertices:
        vertices.append(vertices[0])

    return tuple(vertices)


def _build_fan_vertices(boundary_vertices, rect):
    if not boundary_vertices:
        return ()
    x, y, w, h = rect
    center = (x + (w * 0.5), y + (h * 0.5))
    return (center, *boundary_vertices, boundary_vertices[0])


def draw_round_rect(shader, rect, color, radius=8.0, segments=6):
    boundary_vertices = get_rounded_rect_vertices(rect, radius=radius, segments=segments, closed=False)
    vertices = _build_fan_vertices(boundary_vertices, rect)
    if not vertices:
        return
    batch = batch_for_shader(shader, 'TRI_FAN', {"pos": vertices})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)


def draw_round_rect_outline(shader, rect, color, radius=8.0, line_width=1.0, segments=6):
    vertices = get_rounded_rect_vertices(rect, radius=radius, segments=segments, closed=True)
    if line_width <= 1.25:
        vertices = tuple(_snap_line_vertex(vertex) for vertex in vertices)
    gpu.state.line_width_set(line_width)
    batch = batch_for_shader(shader, 'LINE_STRIP', {"pos": vertices})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)
    gpu.state.line_width_set(1.0)


def draw_partial_round_rect(shader, rect, color, radius=8.0, segments=6, **corner_kwargs):
    boundary_vertices = get_partial_rounded_rect_vertices(rect, radius=radius, segments=segments, closed=False, **corner_kwargs)
    vertices = _build_fan_vertices(boundary_vertices, rect)
    if not vertices:
        return
    batch = batch_for_shader(shader, 'TRI_FAN', {"pos": vertices})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)


def draw_partial_round_rect_outline(shader, rect, color, radius=8.0, line_width=1.0, segments=6, **corner_kwargs):
    vertices = get_partial_rounded_rect_vertices(rect, radius=radius, segments=segments, closed=True, **corner_kwargs)
    if line_width <= 1.25:
        vertices = tuple(_snap_line_vertex(vertex) for vertex in vertices)
    gpu.state.line_width_set(line_width)
    batch = batch_for_shader(shader, 'LINE_STRIP', {"pos": vertices})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)
    gpu.state.line_width_set(1.0)


def draw_line_segments(shader, vertices, color, line_width=1.0):
    if len(vertices) < 2:
        return

    gpu.state.line_width_set(line_width)
    batch = batch_for_shader(shader, 'LINES', {"pos": vertices})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)
    gpu.state.line_width_set(1.0)


def draw_polyline(shader, vertices, color, line_width=1.0):
    if len(vertices) < 2:
        return

    if line_width <= 1.25:
        vertices = tuple(_snap_line_vertex(vertex) for vertex in vertices)
    else:
        vertices = tuple(vertices)
    gpu.state.line_width_set(line_width)
    batch = batch_for_shader(shader, 'LINE_STRIP', {"pos": vertices})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)
    gpu.state.line_width_set(1.0)


def draw_disc(shader, center, radius, color, segments=18):
    vertices = [center]
    for step in range(segments + 1):
        angle = math.tau * (step / segments)
        vertices.append((
            center[0] + math.cos(angle) * radius,
            center[1] + math.sin(angle) * radius,
        ))

    batch = batch_for_shader(shader, 'TRI_FAN', {"pos": tuple(vertices)})
    shader.bind()
    shader.uniform_float("color", color)
    batch.draw(shader)


__all__ = [
    "draw_rect",
    "draw_rect_outline",
    "get_rounded_rect_vertices",
    "get_partial_rounded_rect_vertices",
    "draw_round_rect",
    "draw_round_rect_outline",
    "draw_partial_round_rect",
    "draw_partial_round_rect_outline",
    "draw_line_segments",
    "draw_polyline",
    "draw_disc",
]
