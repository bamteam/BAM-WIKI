import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector


SDF_ROUND_RECT_AA_PAD = 2.0
SDF_DEFAULT_LINE_WIDTH = 2.0
SDF_DEFAULT_LINE_FEATHER = 2.0
SDF_EPSILON = 1e-6

_QUAD = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
_sdf_resources = {}
_sdf_failed = set()

SDF_VERTEX_SOURCE = """
void main()
{
    vec2 size = u_rect.zw + vec2(2.0 * u_style.z);
    v_pos = (pos - 0.5) * size;
    vec2 center = u_rect.xy + u_rect.zw * 0.5;
    gl_Position = ModelViewProjectionMatrix * vec4(center + v_pos, 0.0, 1.0);
}
"""

SDF_FRAGMENT_SOURCE = """
void main()
{
    vec2 half_size = u_rect.zw * 0.5;
    float radius = clamp(u_style.x, 0.0, min(half_size.x, half_size.y));
    vec2 q = abs(v_pos) - half_size + vec2(radius);
    float dist = min(max(q.x, q.y), 0.0) + length(max(q, 0.0)) - radius;

    float aa = max(0.5, fwidth(dist) * 0.65);
    float coverage = 1.0 - smoothstep(-aa, aa, dist);
    float border = u_style.y > 0.0
        ? smoothstep(-u_style.y - aa, -u_style.y + aa, dist) * u_border_color.a
        : 0.0;
    float opacity = border + u_fill_color.a * (1.0 - border);
    vec3 rgb = (u_border_color.rgb * border + u_fill_color.rgb * u_fill_color.a * (1.0 - border))
        / max(opacity, 0.0001);
    float alpha = opacity * coverage;
    if (alpha <= 0.001) {
        discard;
    }
    FragColor = vec4(rgb, alpha);
}
"""

SDF_LINE_VERTEX_SOURCE = """
void main()
{
    vec2 segment = u_line.zw - u_line.xy;
    float segment_length = length(segment);
    vec2 tangent = segment_length > 0.000001 ? segment / segment_length : vec2(1.0, 0.0);
    vec2 normal = vec2(-tangent.y, tangent.x);
    float pad = max(u_width * 0.5 + u_feather, 0.5);
    v_pos = u_line.xy + tangent * mix(-pad, segment_length + pad, pos.x)
        + normal * mix(-pad, pad, pos.y);
    gl_Position = ModelViewProjectionMatrix * vec4(v_pos, 0.0, 1.0);
}
"""

SDF_LINE_FRAGMENT_SOURCE = """
void main()
{
    vec2 point_a = u_line.xy;
    vec2 point_b = u_line.zw;
    vec2 segment = point_b - point_a;
    float segment_len_sq = max(dot(segment, segment), 0.0001);
    float t = clamp(dot(v_pos - point_a, segment) / segment_len_sq, 0.0, 1.0);
    vec2 closest = point_a + (segment * t);
    float dist = length(v_pos - closest);
    float half_width = max(u_width * 0.5, 0.1);
    float aa = max(0.5, fwidth(dist) * 0.65);
    float alpha = 1.0 - smoothstep(half_width - aa, half_width + aa, dist);
    if (alpha * u_color.a <= 0.001) {
        discard;
    }
    FragColor = vec4(u_color.rgb, u_color.a * alpha);
}
"""

# Standalone GLSL sources retained for the public compatibility module.
SDF_VERTEX_SHADER = """
uniform mat4 ModelViewProjectionMatrix;
uniform vec4 u_rect;
uniform vec4 u_style;
in vec2 pos;
out vec2 v_pos;
""" + SDF_VERTEX_SOURCE
SDF_FRAGMENT_SHADER = """
uniform vec4 u_rect;
uniform vec4 u_style;
uniform vec4 u_fill_color;
uniform vec4 u_border_color;
in vec2 v_pos;
out vec4 FragColor;
""" + SDF_FRAGMENT_SOURCE
SDF_LINE_VERTEX_SHADER = """
uniform mat4 ModelViewProjectionMatrix;
uniform vec4 u_line;
uniform float u_width;
uniform float u_feather;
in vec2 pos;
out vec2 v_pos;
""" + SDF_LINE_VERTEX_SOURCE
SDF_LINE_FRAGMENT_SHADER = """
uniform vec4 u_line;
uniform vec4 u_color;
uniform float u_width;
in vec2 v_pos;
out vec4 FragColor;
""" + SDF_LINE_FRAGMENT_SOURCE


def _get_sdf_resources(name, uniforms, vertex_source, fragment_source):
    if name not in _sdf_resources and name not in _sdf_failed:
        try:
            interface = gpu.types.GPUStageInterfaceInfo(f"bam_decalit_{name}")
            interface.smooth("VEC2", "v_pos")
            info = gpu.types.GPUShaderCreateInfo()
            info.push_constant("MAT4", "ModelViewProjectionMatrix")
            for uniform_type, uniform_name in uniforms:
                info.push_constant(uniform_type, uniform_name)
            info.vertex_in(0, "VEC2", "pos")
            info.vertex_out(interface)
            info.fragment_out(0, "VEC4", "FragColor")
            info.vertex_source(vertex_source)
            info.fragment_source(fragment_source)
            shader = gpu.shader.create_from_info(info)
            _sdf_resources[name] = (shader, batch_for_shader(shader, "TRI_FAN", {"pos": _QUAD}))
        except (RuntimeError, ValueError):
            _sdf_failed.add(name)
    return _sdf_resources.get(name, (None, None))


def reset_sdf_resources():
    _sdf_resources.clear()
    _sdf_failed.clear()


_RECT_UNIFORMS = (
    ("VEC4", "u_rect"), ("VEC4", "u_style"), ("VEC4", "u_fill_color"), ("VEC4", "u_border_color"),
)
_LINE_UNIFORMS = (("VEC4", "u_line"), ("VEC4", "u_color"), ("FLOAT", "u_width"), ("FLOAT", "u_feather"))


def get_sdf_shader():
    return _get_sdf_resources("rect", _RECT_UNIFORMS, SDF_VERTEX_SOURCE, SDF_FRAGMENT_SOURCE)[0]


def get_sdf_line_shader():
    return _get_sdf_resources("line", _LINE_UNIFORMS, SDF_LINE_VERTEX_SOURCE, SDF_LINE_FRAGMENT_SOURCE)[0]


def sdf_segment_quad(start, end, line_width=SDF_DEFAULT_LINE_WIDTH, feather=SDF_DEFAULT_LINE_FEATHER):
    start = Vector(start)
    end = Vector(end)
    direction = end - start
    pad = max(float(line_width) * 0.5 + float(feather), 0.5)
    if direction.length <= SDF_EPSILON:
        return (
            Vector((start.x - pad, start.y + pad)),
            Vector((start.x + pad, start.y + pad)),
            Vector((start.x + pad, start.y - pad)),
            Vector((start.x - pad, start.y - pad)),
        )

    tangent = direction.normalized()
    normal = Vector((-tangent.y, tangent.x))
    return (
        start - tangent * pad + normal * pad,
        end + tangent * pad + normal * pad,
        end + tangent * pad - normal * pad,
        start - tangent * pad - normal * pad,
    )


def draw_sdf_segment(fallback_shader, start, end, color, line_width=SDF_DEFAULT_LINE_WIDTH, feather=SDF_DEFAULT_LINE_FEATHER):
    line_shader = get_sdf_line_shader()
    if line_shader is None:
        return False
    batch = _sdf_resources["line"][1]
    gpu.state.blend_set("ALPHA")
    line_shader.bind()
    line_shader.uniform_float("u_line", (start[0], start[1], end[0], end[1]))
    line_shader.uniform_float("u_color", color)
    line_shader.uniform_float("u_width", float(line_width))
    line_shader.uniform_float("u_feather", float(feather))
    try:
        batch.draw(line_shader)
        return True
    except RuntimeError:
        fallback_shader.bind()
        return False


def draw_sdf_polyline(
    fallback_shader,
    points,
    color,
    line_width=SDF_DEFAULT_LINE_WIDTH,
    closed=True,
    feather=SDF_DEFAULT_LINE_FEATHER,
):
    if len(points) < 2 or get_sdf_line_shader() is None:
        return False
    segment_count = len(points) if closed else len(points) - 1
    for index in range(segment_count):
        start = points[index]
        end = points[(index + 1) % len(points)]
        if not draw_sdf_segment(fallback_shader, start, end, color, line_width, feather):
            return False
    fallback_shader.bind()
    return True


def sdf_round_rect_draw_data(rect, radius, pad=SDF_ROUND_RECT_AA_PAD):
    pad = max(float(pad), 0.0)
    width = float(rect["width"]) + pad * 2.0
    height = float(rect["height"]) + pad * 2.0
    vertices = (
        (rect["x_min"] - pad, rect["y_min"] - pad),
        (rect["x_max"] + pad, rect["y_min"] - pad),
        (rect["x_max"] + pad, rect["y_max"] + pad),
        (rect["x_min"] - pad, rect["y_max"] + pad),
    )
    tex_coords = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
    return vertices, tex_coords, (width, height, float(radius), pad)


def draw_sdf_round_rect(rect, color, radius, *, border_width=0.0, border_color=(0.0, 0.0, 0.0, 0.0)):
    width, height = float(rect["width"]), float(rect["height"])
    if width <= 0.0 or height <= 0.0:
        return True
    shader = get_sdf_shader()
    if shader is None:
        return False
    batch = _sdf_resources["rect"][1]
    gpu.state.blend_set("ALPHA")
    shader.bind()
    shader.uniform_float("u_rect", (rect["x_min"], rect["y_min"], width, height))
    shader.uniform_float("u_style", (float(radius), float(border_width), SDF_ROUND_RECT_AA_PAD, 0.0))
    shader.uniform_float("u_fill_color", color)
    shader.uniform_float("u_border_color", border_color)
    try:
        batch.draw(shader)
        return True
    except RuntimeError:
        return False

