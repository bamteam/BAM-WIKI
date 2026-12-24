import gpu
from gpu_extras.batch import batch_for_shader

from .BAM_MMOverlay_UI_M import (
    draw_rect as fallback_draw_rect,
    draw_rect_outline as fallback_draw_rect_outline,
    draw_partial_round_rect as fallback_draw_partial_round_rect,
    draw_partial_round_rect_outline as fallback_draw_partial_round_rect_outline,
    draw_round_rect as fallback_draw_round_rect,
    draw_round_rect_outline as fallback_draw_round_rect_outline,
)
from .BAM_MMOverlay_GPUState_M import begin_overlay_2d_gpu_state


_overlay_sdf_shader = None
_overlay_sdf_shader_failed = False
_overlay_fallback_shader = None
_overlay_sdf_logged_compile_success = False
_overlay_sdf_logged_draw_success = False
_overlay_sdf_logged_fallback = False


SDF_VERTEX_SOURCE = """
void main()
{
    v_uv = uv;
    gl_Position = ModelViewProjectionMatrix * vec4(pos.xy, 0.0, 1.0);
}
"""


SDF_FRAGMENT_SOURCE = """
float sdRoundedBox(vec2 p, vec2 half_size, vec4 corner_radii)
{
    float radius = corner_radii.w;
    if (p.x >= 0.0) {
        radius = (p.y >= 0.0) ? corner_radii.y : corner_radii.z;
    }
    else {
        radius = (p.y >= 0.0) ? corner_radii.x : corner_radii.w;
    }

    vec2 q = abs(p) - (half_size - vec2(radius));
    return min(max(q.x, q.y), 0.0) + length(max(q, 0.0)) - radius;
}

void main()
{
    vec2 size = max(u_geom.xy, vec2(1.0, 1.0));
    vec2 half_size = size * 0.5;
    vec2 p = (v_uv * size) - half_size;

    float dist = sdRoundedBox(p, half_size, u_corner_radii);
    float aa = max(0.55, fwidth(dist) * 0.90);
    float coverage_bias = aa * 0.42;

    float inside_alpha = 1.0 - smoothstep(-aa, aa, dist - coverage_bias);
    float border_width = max(u_geom.z, 0.0);
    float inner_alpha = 1.0 - smoothstep(-aa, aa, dist + border_width - coverage_bias);
    float border_alpha = clamp(inside_alpha - inner_alpha, 0.0, 1.0);

    vec4 fill = vec4(u_fill_color.rgb, u_fill_color.a * inside_alpha);
    vec4 border = vec4(u_border_color.rgb, u_border_color.a * border_alpha);
    vec3 composed_rgb_premul = (border.rgb * border.a) + (fill.rgb * fill.a * (1.0 - border.a));
    float composed_alpha = border.a + (fill.a * (1.0 - border.a));
    vec4 color = vec4(composed_rgb_premul, composed_alpha);

    if (color.a <= 0.001) {
        discard;
    }

    FragColor = color;
}
"""


SDF_VERTEX_SHADER = """
uniform mat4 ModelViewProjectionMatrix;
in vec2 pos;
in vec2 uv;
out vec2 v_uv;

void main()
{
    v_uv = uv;
    gl_Position = ModelViewProjectionMatrix * vec4(pos.xy, 0.0, 1.0);
}
"""


SDF_FRAGMENT_SHADER = """
in vec2 v_uv;
out vec4 FragColor;
uniform vec4 u_geom;
uniform vec4 u_fill_color;
uniform vec4 u_border_color;
uniform vec4 u_corner_radii;

float sdRoundedBox(vec2 p, vec2 half_size, vec4 corner_radii)
{
    float radius = corner_radii.w;
    if (p.x >= 0.0) {
        radius = (p.y >= 0.0) ? corner_radii.y : corner_radii.z;
    }
    else {
        radius = (p.y >= 0.0) ? corner_radii.x : corner_radii.w;
    }

    vec2 q = abs(p) - (half_size - vec2(radius));
    return min(max(q.x, q.y), 0.0) + length(max(q, 0.0)) - radius;
}

void main()
{
    vec2 size = max(u_geom.xy, vec2(1.0, 1.0));
    vec2 half_size = size * 0.5;
    vec2 p = (v_uv * size) - half_size;

    float dist = sdRoundedBox(p, half_size, u_corner_radii);
    float aa = max(0.55, fwidth(dist) * 0.90);
    float coverage_bias = aa * 0.42;

    float inside_alpha = 1.0 - smoothstep(-aa, aa, dist - coverage_bias);
    float border_width = max(u_geom.z, 0.0);
    float inner_alpha = 1.0 - smoothstep(-aa, aa, dist + border_width - coverage_bias);
    float border_alpha = clamp(inside_alpha - inner_alpha, 0.0, 1.0);

    vec4 fill = vec4(u_fill_color.rgb, u_fill_color.a * inside_alpha);
    vec4 border = vec4(u_border_color.rgb, u_border_color.a * border_alpha);
    vec3 composed_rgb_premul = (border.rgb * border.a) + (fill.rgb * fill.a * (1.0 - border.a));
    float composed_alpha = border.a + (fill.a * (1.0 - border.a));
    vec4 color = vec4(composed_rgb_premul, composed_alpha);

    if (color.a <= 0.001) {
        discard;
    }

    FragColor = color;
}
"""


def _overlay_sdf_log(message):
    try:
        print(f"[BAM][OverlaySDF] {message}", flush=True)
    except Exception:
        pass


def _srgb_channel_to_linear(value):
    value = max(0.0, min(1.0, float(value)))
    if value <= 0.04045:
        return value / 12.92
    return ((value + 0.055) / 1.055) ** 2.4


def _to_linear_rgba(color):
    if color is None:
        return (0.0, 0.0, 0.0, 0.0)
    rgba = tuple(color)
    if len(rgba) < 4:
        rgba = tuple(rgba[:3]) + (1.0,)
    return (
        _srgb_channel_to_linear(rgba[0]),
        _srgb_channel_to_linear(rgba[1]),
        _srgb_channel_to_linear(rgba[2]),
        max(0.0, min(1.0, float(rgba[3]))),
    )


def _get_overlay_sdf_shader():
    global _overlay_sdf_shader
    global _overlay_sdf_shader_failed
    global _overlay_sdf_logged_compile_success

    if _overlay_sdf_shader_failed:
        return None

    if _overlay_sdf_shader is not None:
        return _overlay_sdf_shader

    try:
        if hasattr(gpu.shader, "create_from_info") and hasattr(gpu.types, "GPUShaderCreateInfo") and hasattr(gpu.types, "GPUStageInterfaceInfo"):
            interface = gpu.types.GPUStageInterfaceInfo("overlay_sdf_iface")
            interface.smooth('VEC2', "v_uv")

            shader_info = gpu.types.GPUShaderCreateInfo()
            shader_info.push_constant('MAT4', "ModelViewProjectionMatrix")
            shader_info.push_constant('VEC4', "u_geom")
            shader_info.push_constant('VEC4', "u_fill_color")
            shader_info.push_constant('VEC4', "u_border_color")
            shader_info.push_constant('VEC4', "u_corner_radii")
            shader_info.vertex_in(0, 'VEC2', "pos")
            shader_info.vertex_in(1, 'VEC2', "uv")
            shader_info.vertex_out(interface)
            shader_info.fragment_out(0, 'VEC4', "FragColor")
            shader_info.vertex_source(SDF_VERTEX_SOURCE)
            shader_info.fragment_source(SDF_FRAGMENT_SOURCE)
            _overlay_sdf_shader = gpu.shader.create_from_info(shader_info)
        else:
            _overlay_sdf_shader = gpu.types.GPUShader(SDF_VERTEX_SHADER, SDF_FRAGMENT_SHADER)
        if not _overlay_sdf_logged_compile_success:
            _overlay_sdf_log("SDF shader compiled successfully")
            _overlay_sdf_logged_compile_success = True
    except Exception as exc:
        _overlay_sdf_log(f"Failed to compile SDF shader, using fallback primitives: {exc}")
        _overlay_sdf_shader_failed = True
        _overlay_sdf_shader = None

    return _overlay_sdf_shader


def _get_overlay_fallback_shader():
    global _overlay_fallback_shader

    if _overlay_fallback_shader is not None:
        return _overlay_fallback_shader

    try:
        _overlay_fallback_shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    except Exception:
        _overlay_fallback_shader = None
    return _overlay_fallback_shader


def _clamp_corner_radii(rect, corner_radii):
    _x, _y, width, height = rect
    max_radius = max(0.0, min((width * 0.5) - 0.5, (height * 0.5) - 0.5))
    return tuple(max(0.0, min(float(radius), max_radius)) for radius in corner_radii)


def _build_corner_radii(radius, round_top_left, round_top_right, round_bottom_right, round_bottom_left):
    return (
        radius if round_top_left else 0.0,
        radius if round_top_right else 0.0,
        radius if round_bottom_right else 0.0,
        radius if round_bottom_left else 0.0,
    )


def _draw_sdf_rect(rect, fill_color, border_color, border_width, corner_radii):
    global _overlay_sdf_logged_draw_success

    shader = _get_overlay_sdf_shader()
    if shader is None:
        return False

    x, y, width, height = rect
    if width <= 0.0 or height <= 0.0:
        return True

    vertices = (
        (x, y),
        (x + width, y),
        (x + width, y + height),
        (x, y + height),
    )
    tex_coords = (
        (0.0, 0.0),
        (1.0, 0.0),
        (1.0, 1.0),
        (0.0, 1.0),
    )

    batch = batch_for_shader(shader, 'TRI_FAN', {"pos": vertices, "uv": tex_coords})
    shader.bind()
    shader.uniform_float("u_geom", (width, height, max(0.0, float(border_width)), 0.0))
    shader.uniform_float("u_fill_color", _to_linear_rgba(fill_color))
    shader.uniform_float("u_border_color", _to_linear_rgba(border_color))
    shader.uniform_float("u_corner_radii", _clamp_corner_radii(rect, corner_radii))
    begin_overlay_2d_gpu_state('ALPHA_PREMULT')
    try:
        batch.draw(shader)
    finally:
        begin_overlay_2d_gpu_state('ALPHA')
    if not _overlay_sdf_logged_draw_success:
        _overlay_sdf_log("SDF draw path is active")
        _overlay_sdf_logged_draw_success = True
    return True


def _draw_rect_fallback(shader, rect, fill_color, border_color, border_width):
    fallback_draw_rect(shader, rect, fill_color)
    if border_color[3] > 0.0 and border_width > 0.0:
        fallback_draw_rect_outline(shader, rect, border_color, line_width=border_width)


def draw_sdf_round_rect(
    rect,
    fill_color,
    border_color=(0.0, 0.0, 0.0, 0.0),
    border_width=0.0,
    radius=8.0,
    fallback_to_rect=False,
):
    global _overlay_sdf_logged_fallback

    corner_radii = (radius, radius, radius, radius)
    if _draw_sdf_rect(rect, fill_color, border_color, border_width, corner_radii):
        return
    fallback_shader = _get_overlay_fallback_shader()
    if fallback_shader is None:
        return
    if not _overlay_sdf_logged_fallback:
        _overlay_sdf_log("Using geometry fallback for rounded UI boxes")
        _overlay_sdf_logged_fallback = True
    if fallback_to_rect:
        _draw_rect_fallback(fallback_shader, rect, fill_color, border_color, border_width)
        return
    fallback_draw_round_rect(fallback_shader, rect, fill_color, radius=radius, segments=8)
    if border_color[3] > 0.0 and border_width > 0.0:
        fallback_draw_round_rect_outline(fallback_shader, rect, border_color, radius=radius, line_width=border_width, segments=8)


def draw_sdf_partial_round_rect(
    rect,
    fill_color,
    border_color=(0.0, 0.0, 0.0, 0.0),
    border_width=0.0,
    radius=8.0,
    round_top_left=True,
    round_top_right=True,
    round_bottom_right=True,
    round_bottom_left=True,
    fallback_to_rect=False,
):
    global _overlay_sdf_logged_fallback

    corner_radii = _build_corner_radii(
        radius,
        round_top_left,
        round_top_right,
        round_bottom_right,
        round_bottom_left,
    )
    if _draw_sdf_rect(rect, fill_color, border_color, border_width, corner_radii):
        return
    fallback_shader = _get_overlay_fallback_shader()
    if fallback_shader is None:
        return
    if not _overlay_sdf_logged_fallback:
        _overlay_sdf_log("Using geometry fallback for rounded UI boxes")
        _overlay_sdf_logged_fallback = True
    if fallback_to_rect:
        _draw_rect_fallback(fallback_shader, rect, fill_color, border_color, border_width)
        return
    fallback_draw_partial_round_rect(
        fallback_shader,
        rect,
        fill_color,
        radius=radius,
        segments=8,
        round_top_left=round_top_left,
        round_top_right=round_top_right,
        round_bottom_right=round_bottom_right,
        round_bottom_left=round_bottom_left,
    )
    if border_color[3] > 0.0 and border_width > 0.0:
        fallback_draw_partial_round_rect_outline(
            fallback_shader,
            rect,
            border_color,
            radius=radius,
            line_width=border_width,
            segments=8,
            round_top_left=round_top_left,
            round_top_right=round_top_right,
            round_bottom_right=round_bottom_right,
            round_bottom_left=round_bottom_left,
        )


__all__ = [
    "draw_sdf_round_rect",
    "draw_sdf_partial_round_rect",
]
