"""Transient GPU guides for Decal Maker."""

from colorsys import hls_to_rgb

import blf
import bpy
import gpu
from bpy_extras.view3d_utils import location_3d_to_region_2d
from gpu_extras.batch import batch_for_shader
from gpu_extras.presets import draw_circle_2d

from . import BAM_overlay as style


_GROUP_ACTIONS = ("GROUP", "NEW_GROUP", "SEPARATE", "DELETE")
_GROUP_SWATCHES = {"GROUP", "NEW_GROUP"}
_DELETE_HOVER_COLOR = (.36, .065, .055, .74)
_SWATCH_SIZE = 8.0

# Stroke paths in a 16-unit icon grid. X/Y run right and up, as in the HUD.
_TOOL_GLYPHS = {
    "TOOLS": (
        ((2, 6), (2, 2), (6, 2)), ((10, 2), (14, 2), (14, 6)),
        ((14, 10), (14, 14), (10, 14)), ((6, 14), (2, 14), (2, 10)),
        ((5, 5), (9, 5), (9, 9), (5, 9), (5, 5)), ((7, 11), (11, 11), (11, 7)),
    ),
    "GROUP": (
        ((8, 5), (8, 3), (14, 3), (14, 13), (8, 13), (8, 11)),
        ((2, 8), (10, 8)), ((7, 11), (10, 8), (7, 5)),
    ),
    "NEW_GROUP": (
        ((2.5, 2.5), (13.5, 2.5), (13.5, 13.5), (2.5, 13.5), (2.5, 2.5)),
        ((5, 8), (11, 8)), ((8, 5), (8, 11)),
    ),
    "SEPARATE": (
        ((7, 8), (2, 8)), ((5, 11), (2, 8), (5, 5)),
        ((9, 8), (14, 8)), ((11, 5), (14, 8), (11, 11)),
    ),
    "DELETE": (
        ((3, 11.5), (13, 11.5)), ((6, 11.5), (6, 13.5), (10, 13.5), (10, 11.5)),
        ((4.3, 11.5), (5, 2.5), (11, 2.5), (11.7, 11.5)),
        ((7, 9), (7, 5)), ((9, 9), (9, 5)),
    ),
    "PIVOT": (
        ((8, 12), (10.8, 10.8), (12, 8), (10.8, 5.2), (8, 4),
         (5.2, 5.2), (4, 8), (5.2, 10.8), (8, 12)),
        ((8, 1.5), (8, 4)), ((8, 12), (8, 14.5)),
        ((1.5, 8), (4, 8)), ((12, 8), (14.5, 8)),
    ),
    "CUT": (
        ((5.4, 4), (4.7, 5.4), (3.2, 5.7), (2, 4.7), (2, 3.2), (3.2, 2.2), (4.7, 2.5), (5.4, 4)),
        ((5.4, 12), (4.7, 13.5), (3.2, 13.8), (2, 12.8), (2, 11.3), (3.2, 10.3), (4.7, 10.6), (5.4, 12)),
        ((4.9, 5.1), (14, 14)), ((4.9, 10.9), (14, 2)),
    ),
    "CREATE": (
        ((2.5, 5.5), (2.5, 2.5), (10.5, 2.5)),
        ((5, 5), (13.5, 5), (13.5, 13.5), (5, 13.5), (5, 5)),
        ((7, 9.2), (8.6, 7.6), (11.6, 10.9)),
    ),
    "CREATE_MENU": (((4.5, 9.5), (8, 6.5), (11.5, 9.5)),),
    "RESET_ATLAS": (
        ((3.5, 9.5), (5.1, 12), (8, 13), (11, 12), (13, 9), (13, 6), (11, 3.8), (8, 3), (5, 4)),
        ((3.5, 13), (3.5, 9.5), (7, 9.5)),
    ),
    "EXIT": (((3.5, 3.5), (12.5, 12.5)), ((3.5, 12.5), (12.5, 3.5))),
}


def _linear_channel(value):
    return value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4


def _line_batch(shader, points):
    return batch_for_shader(shader, 'LINES', {"pos": points}) if points else None


def _draw_lines(shader, batch, color, width, viewport):
    if batch is None:
        return
    shader.bind()
    shader.uniform_float("color", color)
    shader.uniform_float("lineWidth", width)
    shader.uniform_float("viewportSize", viewport)
    batch.draw(shader)


def _geometry_batches(state, shader):
    all_edges, all_outlines, per_group = [], [], {}
    for part in state.footprints:
        points = [state.overlay_point(uv) for uv in part.vertices]
        all_edges.extend(points[index] for edge in part.edges for index in edge)
        lines = [points[index] for edge in part.outline for index in edge]
        all_outlines.extend(lines)
        per_group[part.group] = _line_batch(shader, lines)
    return _line_batch(shader, all_edges), _line_batch(shader, all_outlines), per_group


def _group_rgb(group, lightness=.59):
    # A golden-ratio hue step gives groups stable, dispersed colors as the
    # preview is rebuilt, including negative IDs assigned by manual grouping.
    index = group * 2 if group >= 0 else -group * 2 - 1
    hue = (.31 + index * .61803398875) % 1.0
    return hls_to_rgb(hue, lightness, .77)


def _make_fill_shader():
    interface = gpu.types.GPUStageInterfaceInfo("bam_atlas_group_fill_interface")
    interface.smooth("VEC3", "v_group_color")
    info = gpu.types.GPUShaderCreateInfo()
    info.push_constant("MAT4", "ModelViewProjectionMatrix")
    info.push_constant("FLOAT", "u_opacity")
    info.vertex_in(0, "VEC3", "pos")
    info.vertex_in(1, "VEC3", "group_color")
    info.vertex_out(interface)
    info.fragment_out(0, "VEC4", "FragColor")
    info.vertex_source("""
        void main() {
            v_group_color = group_color;
            gl_Position = ModelViewProjectionMatrix * vec4(pos, 1.0);
        }
    """)
    info.fragment_source("""
        void main() {
            FragColor = vec4(v_group_color, u_opacity);
        }
    """)
    return gpu.shader.create_from_info(info)


def _make_fill_batch(state):
    positions, colors, triangles = [], [], []
    for part in state.footprints:
        base = len(positions)
        positions.extend(state.overlay_point(uv) for uv in part.vertices)
        rgb = tuple(_linear_channel(value) for value in _group_rgb(part.group))
        colors.extend([rgb] * len(part.vertices))
        triangles.extend(tuple(base + vertex for vertex in face) for face in part.faces)
    return batch_for_shader(state.fill_shader, 'TRIS', {"pos": positions, "group_color": colors}, indices=triangles)


def _draw_group_fill(state):
    if state.fill_shader is None:
        state.fill_shader = _make_fill_shader()
    if state.fill_batch is None:
        state.fill_batch = _make_fill_batch(state)
    shader = state.fill_shader
    shader.bind()
    shader.uniform_float("u_opacity", state.settings.group_fill_opacity / 100)
    state.fill_batch.draw(shader)


def _group_bounds_lines(state, selected):
    # Include detached specks hidden by the filter, so the full extent stays visible.
    boxes = [part.bounds() for part in state.unfiltered_footprints if part.group in selected]
    if not boxes:
        return []
    left, bottom, right, top = zip(*boxes)
    u0, v0, u1, v1 = min(left), min(bottom), max(right), max(top)
    padding = .008
    corners = tuple(state.overlay_point(uv) for uv in (
        (u0 - padding, v0 - padding), (u1 + padding, v0 - padding),
        (u1 + padding, v1 + padding), (u0 - padding, v1 + padding),
    ))
    return [point for edge in zip(corners, (*corners[1:], corners[0])) for point in edge]


def _draw_group_bounds(state, shader, selected, scale, viewport):
    if not selected:
        return
    if state.group_bounds_cache is None or state.group_bounds_cache[0] != selected:
        points = _group_bounds_lines(state, selected)
        state.group_bounds_cache = frozenset(selected), _line_batch(shader, points)
    bounds = state.group_bounds_cache[1]
    _draw_lines(shader, bounds, (.018, .023, .030, .46), 3.2 * scale, viewport)
    _draw_lines(shader, bounds, (1., .64, .17, .63), 1.5 * scale, viewport)


def _draw_group_selection(state, shader, groups, destination, scale, viewport):
    if destination is not None:
        outline = groups.get(destination)
        color = tuple(_linear_channel(channel) for channel in _group_rgb(destination, .82))
        _draw_lines(shader, outline, (*color, .17), 6 * scale, viewport)
        _draw_lines(shader, outline, (*color, .90), 1.7 * scale, viewport)

    hover = state.hover_island
    if hover is not None and hover not in state.selected:
        cached = state.hover_island_batch
        if cached is None or cached[0] != hover:
            cached = hover, _line_batch(shader, _islands_outline_points(state, (hover,)))
            state.hover_island_batch = cached
        _draw_lines(shader, cached[1], (.018, .035, .055, .82), 3.8 * scale, viewport)
        _draw_lines(shader, cached[1], (.76, .94, 1.0, 1.0), 1.8 * scale, viewport)

    if not state.selected:
        return
    if state.island_batch is None:
        state.island_batch = _line_batch(shader, _islands_outline_points(state, state.selected))
    selected = state.island_batch
    color_group = destination if destination is not None else state.next_group
    glow = tuple(_linear_channel(channel) for channel in _group_rgb(color_group, .80))
    highlight = tuple(_linear_channel(channel) for channel in _group_rgb(color_group, .94))
    # A wider low-opacity stroke keeps the selected contour visible between
    # background triangles. The dark inner stroke separates it on pale maps.
    for tint, width in (
        ((*glow, .17), 9.0),
        ((*glow, .29), 6.0),
        ((.012, .016, .021, .57), 3.8),
        ((*highlight, 1.0), 2.5),
    ):
        _draw_lines(shader, selected, tint, width * scale, viewport)


def _draw_box_highlights(state, shader, groups, editing, scale, viewport):
    hits = state.box_hits
    if not hits:
        return
    if state.box_remove:
        selected = state.selected if editing else set()
        hits = hits & (selected | {state.active_island})
        if not hits:
            return
    if editing:
        if state.box_outline_batch is None or state.box_outline_batch[0] != hits:
            state.box_outline_batch = hits.copy(), _line_batch(shader, _islands_outline_points(state, hits))
        outlines = (state.box_outline_batch[1],)
    else:
        hit_groups = {state.group_for_island(island) for island in hits}
        outlines = (groups.get(group) for group in hit_groups)
    color = (1., .40, .21) if state.box_remove else (.42, .88, 1.)
    for outline in outlines:
        _draw_lines(shader, outline, (*color, .28), 8.0 * scale, viewport)
        _draw_lines(shader, outline, (.018, .035, .055, .82), 4.2 * scale, viewport)
        _draw_lines(shader, outline, (*color, 1.), 2.5 * scale, viewport)


def draw_geometry(state):
    context = bpy.context
    settings = state.settings
    editing = state.tool == "GROUP"
    if not state.matches(context):
        return
    if not (state.footprints and (editing or settings.preview or settings.group_fill)
            or editing and state.can_select_islands):
        return
    if state.line_shader is None:
        state.line_shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    shader = state.line_shader
    destination = state.destination_group if editing else state.active_group
    selected_groups = state.delete_targets if editing else set()
    if destination is not None:
        selected_groups.add(destination)
    replacing = (state.box_hits is not None and not state.box_shift and not state.box_remove
                 and (editing or state.box_on_atlas or bool(state.box_hits)))
    if state.footprints and (settings.preview or destination is not None or state.hover_group is not None
                             or state.box_hits):
        if state.geometry_batches is None:
            state.geometry_batches = _geometry_batches(state, shader)
    viewport = gpu.state.viewport_get()[2:]
    scale = context.preferences.system.ui_scale
    old_blend = gpu.state.blend_get()
    old_depth = gpu.state.depth_test_get()
    old_depth_write = gpu.state.depth_mask_get()
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('LESS_EQUAL')
    gpu.state.depth_mask_set(False)
    try:
        if state.footprints and settings.group_fill and settings.group_fill_opacity > 0:
            _draw_group_fill(state)
        if not replacing:
            _draw_group_bounds(state, shader, selected_groups, scale, viewport)
        groups = {}
        if state.geometry_batches is not None:
            edges, outlines, groups = state.geometry_batches
            if settings.preview:
                if editing:
                    _draw_lines(shader, edges, (.34, .40, .46, .25), scale, viewport)
                    _draw_lines(shader, outlines, (.50, .58, .64, .46), 1.2 * scale, viewport)
                else:
                    green = style.BOTTOM_OPTION_BOX_ACTIVE_COLOR
                    _draw_lines(shader, outlines, (0.02, 0.07, 0.035, 0.65), 2.5 * scale, viewport)
                    _draw_lines(shader, edges, (green[0], green[1], green[2], 0.55), scale, viewport)
                    _draw_lines(shader, outlines, green, 1.3 * scale, viewport)
            if not editing and not replacing:
                _draw_lines(shader, groups.get(state.active_group), (0.70, 1.0, 0.66, .95), 2.2 * scale, viewport)
                if state.hover_group != state.active_group:
                    _draw_lines(shader, groups.get(state.hover_group), (0.78, 0.95, 1.0, .88), 2 * scale, viewport)
        if editing and not replacing:
            _draw_group_selection(state, shader, groups, destination, scale, viewport)
        _draw_box_highlights(state, shader, groups, editing, scale, viewport)
    finally:
        gpu.state.depth_mask_set(old_depth_write)
        gpu.state.depth_test_set(old_depth)
        gpu.state.blend_set(old_blend)


def _add_cross(points, position, radius):
    x, y = position
    points.extend(((x - radius, y), (x + radius, y), (x, y - radius), (x, y + radius)))


def _button_content_width(key, label, scale):
    label_width = blf.dimensions(0, label)[0] if label else 0
    icon = style.BOTTOM_TOOL_BUTTON_ICON_SIZE if key in _TOOL_GLYPHS else 0
    swatch = _SWATCH_SIZE if key in _GROUP_SWATCHES else 0
    gaps = max(0, sum(bool(value) for value in (icon, label, swatch)) - 1)
    return label_width + (icon + swatch + gaps * style.BOTTOM_TOOL_BUTTON_ICON_GAP) * scale


def toolbar_layout(context, state, region):
    """Keep each tool in its own box, with matching draw and hit rectangles."""
    left, bottom, right, top = style._overlay_view_bounds(context, region)
    scale = context.preferences.system.ui_scale
    available = right - left - 18 * scale
    padding = style.BOTTOM_OPTIONS_PADDING_X * scale
    gap = style.BOTTOM_OPTION_ITEM_GAP * scale
    box_gap = style.BOTTOM_HINT_GAP * scale
    split_gap = 2 * scale
    height = style.BOTTOM_OPTION_ITEM_HEIGHT * scale
    box_height = height + 2 * padding
    bottom += style.APPLY_BUTTON_BOTTOM_MARGIN * scale
    exit_box = (("EXIT", "", "", True, False),)
    boxes = []
    if state.footprints or (state.plane is not None and state.deleted_groups):
        ready = state.due is None and bool(state.footprints)
        group_active = state.tool == "GROUP"
        cutting = state.cut_path is not None
        editing_ready = state.can_select_islands and not cutting
        groups = [("TOOLS", "Edit Groups", "Edit Groups", state.can_select_islands, group_active)]
        if group_active:
            groups.extend((
                ("GROUP", "Add to Group", "Add", editing_ready and state.can_group, False),
                ("NEW_GROUP", "New Group", "New Group", editing_ready and bool(state.selected), False),
                ("SEPARATE", "Ungroup", "Ungroup", editing_ready and state.can_ungroup, False),
                ("DELETE", "Delete", "Delete", editing_ready and bool(state.delete_targets), False),
            ))
        boxes.extend((
            (("PREVIEW", "", "", True, state.settings.preview),),
            (("GROUP_FILL", "", "", True, state.settings.group_fill),),
            groups,
        ))
        if group_active:
            boxes.append((("CUT", "Cut", "Cut", ready or cutting, cutting),))
        can_create = ready and not cutting
        boxes.extend((
            (("PIVOT", "Pivot", "Pivot", can_create, state.tool == "PIVOT"),),
            (("CREATE", "Create Decals", "Create", can_create, False),
             ("CREATE_MENU", "", "", can_create, False)),
        ))
    if state.settings.source is not None:
        boxes.append((("RESET_ATLAS", "Reset", "", True, False),))
    boxes.append(exit_box)

    blf.size(0, style.BOTTOM_FONT_SIZE * scale)

    def measure(box, compact, icon_only=()):
        text_pad = (6 if compact else style.BOTTOM_TOOL_BUTTON_PADDING_X) * scale
        measured = []
        for key, label, short_label, enabled, active in box:
            label = "" if key in icon_only else short_label if compact else label
            content = _button_content_width(key, label, scale)
            width = max(height, content + 2 * text_pad) if not label else content + 2 * text_pad
            if key in _GROUP_ACTIONS:
                width += 4 * scale
            measured.append((key, label, enabled, active, width))
        count = len(measured)
        width = sum(item[-1] for item in measured)
        if count > 1:
            if box[0][0] == "CREATE":
                width += split_gap
            else:
                width += 2 * padding
                if box[0][0] == "TOOLS":
                    width += gap
        return width, measured

    for visible, compact, wrap in ((boxes, False, False), (boxes, True, True), ((exit_box,), True, False)):
        measured = [measure(box, compact) for box in visible]
        if not wrap and sum(width for width, _ in measured) + box_gap * (len(measured) - 1) > available:
            continue
        rows = [[]]
        row_widths = [0.0]
        if wrap:
            for index, (box, (width, _)) in enumerate(zip(visible, measured)):
                if width > available and len(box) > 1 and box[0][0] == "TOOLS":
                    for icon_only in ((), ("SEPARATE", "DELETE"), _GROUP_ACTIONS):
                        strip = measure(box[1:], compact, icon_only)
                        if strip[0] <= available:
                            break
                    measured[index:index + 1] = [measure(box[:1], compact), strip]
                    break
        for width, controls in measured:
            if width > available:
                continue
            if wrap and rows[-1] and row_widths[-1] + box_gap + width > available:
                rows.append([])
                row_widths.append(0.0)
            row_widths[-1] += width + (box_gap if rows[-1] else 0.0)
            rows[-1].append((width, controls))
        if not rows[0]:
            continue
        y = bottom + (len(rows) - 1) * (box_height + box_gap)
        if y + box_height + 9 * scale > top:
            continue
        plates, buttons = {}, {}
        for row, row_width in zip(rows, row_widths):
            x = (left + right - row_width) / 2
            for width, controls in row:
                if len(controls) == 1:
                    key, label, enabled, active, _ = controls[0]
                    rect = style._overlay_rect(x, y + padding, width, height)
                    plates[key] = rect
                    buttons[key] = (rect, label, enabled, active)
                    x += width + box_gap
                    continue
                plate = style._overlay_rect(x, y, width, box_height)
                first_key = controls[0][0]
                plates[first_key] = plate
                cell_x = x if first_key == "CREATE" else x + padding
                for key, label, enabled, active, cell_width in controls:
                    rect = style._overlay_rect(cell_x, y + padding, cell_width, height)
                    buttons[key] = (rect, label, enabled, active)
                    cell_x += cell_width
                    if key == "TOOLS":
                        cell_x += gap
                    elif key == "CREATE":
                        cell_x += split_gap
                x += width + box_gap
            y -= box_height + box_gap
        return plates, buttons
    return None


def toolbar_hit(layout, point):
    if layout is None:
        return False, None
    plates, buttons = layout
    if not any(style._point_in_rect(point, plate) for plate in plates.values()):
        return False, None
    if "GROUP" in buttons:
        left, right = buttons["GROUP"][0], buttons["DELETE"][0]
        x, y = point
        if left["x_min"] <= x <= right["x_max"] and left["y_min"] <= y <= left["y_max"]:
            key = next((action for action in _GROUP_ACTIONS[:-1]
                        if x <= _group_divider(buttons[action][0], y)), _GROUP_ACTIONS[-1])
            return True, key if buttons[key][2] else None
    return True, next((key for key, (rect, _label, enabled, _active) in buttons.items()
                       if enabled and style._point_in_rect(point, rect)), None)


def _draw_preview_icon(key, rect, shown, scale):
    center = ((rect["x_min"] + rect["x_max"]) / 2, (rect["y_min"] + rect["y_max"]) / 2)
    icon = "preview-mask-mesh" if key == "PREVIEW" else "preview-group-fill"
    if not style._draw_png_icon(icon if shown else icon + "-off", center, 21 * scale):
        text = style.BOTTOM_OPTION_TEXT_COLOR if shown else style.BOTTOM_HINT_TEXT_COLOR
        style._draw_overlay_text("Mesh" if key == "PREVIEW" else "Fill", rect, scale, text)


def _group_divider(left, y):
    return left["x_max"] + .32 * (y - left["y_min"] - left["height"] * .5)


def _clip_to_divider(outline, rect, side):
    points = []
    for a, b in zip((outline[-1], *outline[:-1]), outline):
        first = side * (a[0] - _group_divider(rect, a[1]))
        last = side * (b[0] - _group_divider(rect, b[1]))
        if (first >= 0) != (last >= 0):
            t = first / (first - last)
            points.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        if last >= 0:
            points.append(b)
    return points


def _draw_button_content(state, shader, key, rect, label, enabled, scale):
    blf.size(0, style.BOTTOM_FONT_SIZE * scale)
    x = rect["x_min"] + (rect["width"] - _button_content_width(key, label, scale)) / 2
    center_y = rect["y_min"] + rect["height"] / 2
    gap = style.BOTTOM_TOOL_BUTTON_ICON_GAP * scale
    color = style.BOTTOM_OPTION_TEXT_COLOR if enabled else style.BOTTOM_HINT_TEXT_COLOR
    glyph = _TOOL_GLYPHS.get(key)
    if glyph:
        if state.line_shader is None:
            state.line_shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
        size = style.BOTTOM_TOOL_BUTTON_ICON_SIZE * scale
        bottom = center_y - size / 2
        unit = size / 16
        points = [
            (x + u * unit, bottom + v * unit, 0)
            for path in glyph
            for segment in zip(path, path[1:])
            for u, v in segment
        ]
        line_color = (*(_linear_channel(channel) for channel in color[:3]), color[3])
        _draw_lines(state.line_shader, _line_batch(state.line_shader, points),
                    line_color, 1.35 * scale, gpu.state.viewport_get()[2:])
        x += size + gap
    if label:
        style._draw_overlay_text(label, rect, scale, color, x=x)
        x += blf.dimensions(0, label)[0] + gap
    if key in _GROUP_SWATCHES:
        size = _SWATCH_SIZE * scale
        swatch = style._overlay_rect(x, center_y - size / 2, size, size)
        target = state.destination_group if key == "GROUP" else state.next_group
        fill = style.BOTTOM_OPTION_BOX_COLOR if target is None else (
            *(_linear_channel(channel) for channel in _group_rgb(target)), 1.0,
        )
        style._draw_round_rect(shader, swatch, fill, size / 2, border_width=scale)


def _draw_group_control(state, shader, scale, buttons):
    left = buttons["GROUP"][0]
    right = buttons["DELETE"][0]
    rect = style._overlay_rect(left["x_min"], left["y_min"], right["x_max"] - left["x_min"], left["height"])
    radius = style.APPLY_BUTTON_RADIUS * scale
    style._draw_round_rect(shader, rect, style.BOTTOM_OPTION_BOX_COLOR, radius, border_width=scale)
    hover = state.hud_hover
    if hover in _GROUP_ACTIONS and buttons[hover][2]:
        inset = style._overlay_rect(rect["x_min"] + scale, rect["y_min"] + scale,
                                    rect["width"] - 2 * scale, rect["height"] - 2 * scale)
        points = style.rounded_rect_vertices(inset, radius - scale)[1:-1]
        index = _GROUP_ACTIONS.index(hover)
        if index > 0:
            points = _clip_to_divider(points, buttons[_GROUP_ACTIONS[index - 1]][0], 1)
        if index < len(_GROUP_ACTIONS) - 1:
            points = _clip_to_divider(points, buttons[hover][0], -1)
        shader.bind()
        shader.uniform_float("color", _DELETE_HOVER_COLOR if hover == "DELETE" else style.BOTTOM_OPTIONS_HOVER_COLOR)
        batch_for_shader(shader, "TRI_FAN", {"pos": points}).draw(shader)

    lower, upper = rect["y_min"] + 4 * scale, rect["y_max"] - 4 * scale
    for key in _GROUP_ACTIONS[:-1]:
        bounds = buttons[key][0]
        style._draw_sdf_segment(shader, (_group_divider(bounds, lower), lower), (_group_divider(bounds, upper), upper),
                                style.BOTTOM_OPTIONS_BORDER_COLOR, 1.3 * scale)

    for key in _GROUP_ACTIONS:
        bounds, label, enabled, _ = buttons[key]
        _draw_button_content(state, shader, key, bounds, label, enabled, scale)


def _draw_toolbar(context, state, shader, scale, layout):
    if layout is None:
        return
    plates, buttons = layout
    group_plate = plates.get("GROUP", plates.get("TOOLS"))
    if "GROUP" in buttons:
        style._draw_round_rect(shader, group_plate, style.BOTTOM_OPTIONS_COLOR, style.BOTTOM_OPTIONS_RADIUS * scale,
                               border_width=scale)
    for key, (rect, label, enabled, active) in buttons.items():
        if key in _GROUP_ACTIONS:
            continue
        hovered = enabled and state.hud_hover == key
        if key == "CREATE" and enabled:
            fill = style.apply_button_color(hovered)
        elif active:
            fill = style.BOTTOM_CARVE_ACTIVE_COLOR
        elif hovered:
            fill = style.BOTTOM_OPTIONS_HOVER_COLOR
        else:
            fill = style.BOTTOM_OPTION_BOX_COLOR
        style._draw_round_rect(shader, rect, fill, style.APPLY_BUTTON_RADIUS * scale, border_width=scale)
        if key in {"PREVIEW", "GROUP_FILL"}:
            _draw_preview_icon(key, rect, active, scale)
        else:
            _draw_button_content(state, shader, key, rect, label, enabled, scale)
    if "GROUP" in buttons:
        _draw_group_control(state, shader, scale, buttons)

    hovered = state.hud_hover if state.hud_hover in buttons else None
    if hovered == "PREVIEW":
        hints = ("Hide Preview" if state.settings.preview else "Show Preview",)
        anchor = buttons["PREVIEW"][0]
    elif hovered == "GROUP_FILL":
        label = "Hide Group Fill" if state.settings.group_fill else "Show Group Fill"
        hints = (f"{label}   ·   RMB Opacity", "RMB Opacity")
        anchor = buttons["GROUP_FILL"][0]
    elif hovered == "EXIT":
        hints = ("Exit Decal Maker",)
        anchor = plates["EXIT"]
    elif hovered == "RESET_ATLAS":
        hints = ("Reset Atlas Settings and Manual Edits", "Reset Atlas")
        anchor = buttons["RESET_ATLAS"][0]
    elif hovered == "TOOLS" and state.tool == "IDLE":
        hints = ("Drag a Box   ·   Shift+Click to Add", "Drag a Box on the Atlas")
        anchor = plates["TOOLS"]
    elif state.cut_path is not None:
        if state.cut_closed:
            hints = ("Path Closed   ·   Enter Cut   ·   Backspace Edit   ·   Esc Cancel",
                     "Path Closed   ·   Enter Cut")
        else:
            hints = ("Click Points   ·   C Close Path   ·   Enter Cut   ·   Esc Cancel",
                     "C Close Path   ·   Enter Cut")
        anchor = plates.get("CUT", plates["EXIT"])
    elif hovered == "CREATE_MENU":
        hints = ("Create Decals Options",)
        anchor = buttons["CREATE_MENU"][0]
    elif hovered == "CUT":
        hints = ("Draw a Cut Across Groups",)
        anchor = plates["CUT"]
    elif hovered == "GROUP":
        number = state.group_numbers.get(state.destination_group)
        hints = (f"Add to Group {number:02}   ·   Enter",) if number is not None else (
            "Add to Group   ·   Enter",
        )
        anchor = group_plate
    elif hovered == "NEW_GROUP":
        hints = ("New Group from Selection   ·   Shift Enter", "New Group from Selection")
        anchor = group_plate
    elif hovered == "SEPARATE":
        hints = ("Detach Selected Islands" if state.selected else "Split Active Group",)
        anchor = group_plate
    elif hovered == "DELETE":
        targets = state.delete_targets
        if len(targets) > 1:
            label = f"Delete {len(targets)} Groups"
        else:
            number = state.group_numbers.get(next(iter(targets), None))
            label = f"Delete Group {number:02}" if number is not None else "Delete Group"
        hints = (f"{label}   ·   Ctrl Z to Undo", label)
        anchor = group_plate
    elif state.tool == "GROUP":
        shape = "BOX" if state.box_armed else state.selection_tool(context)[0]
        gesture = {"BOX": "Drag Box", "LASSO": "Drag Lasso", "CIRCLE": "Paint Circle", "TWEAK": "Click Add"}[shape]
        if shape == "BOX":
            hints = ("Drag to Replace   ·   Shift+Drag to Add   ·   Ctrl to Remove   ·   Shift+Click Target",
                     "Drag to Replace   ·   Shift to Add   ·   Ctrl to Remove", gesture)
        else:
            hints = (f"{gesture}   ·   Ctrl Remove   ·   Shift Click Target", gesture)
        anchor = plates.get("TOOLS", plates["EXIT"])
    elif state.tool == "PIVOT":
        hints = ("LMB Set Pivot   ·   Esc Cancel", "Click to Set Pivot")
        anchor = plates.get("PIVOT", plates["EXIT"])
    else:
        return
    left, _bottom, right, top = style._overlay_view_bounds(context)
    y = max(plate["y_max"] for plate in plates.values()) + style.BOTTOM_HINT_GAP * scale
    height = style.BOTTOM_HINT_HEIGHT * scale
    for hint in hints:
        blf.size(0, style.BOTTOM_FONT_SIZE * scale)
        width = blf.dimensions(0, hint)[0] + 24 * scale
        if width <= right - left - 12 * scale and y + height <= top:
            x = (anchor["x_min"] + anchor["x_max"] - width) / 2
            x = max(left + 6 * scale, min(x, right - width - 6 * scale))
            rect = style._overlay_rect(x, y, width, height)
            style._draw_bottom_overlay_hint(shader, {"hint": rect, "scale": scale, "hint_lines": (hint,)})
            break


def _label_positions(state):
    anchors = []
    for part in state.footprints:
        # Label the largest triangle; a bounds center can fall between islands.
        def triangle_area(face):
            a, b, c = (part.vertices[index] for index in face)
            return abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))

        face = max(part.faces, key=triangle_area)
        uv = tuple(sum(part.vertices[index][axis] for index in face) / 3 for axis in (0, 1))
        anchors.append((part.group, state.overlay_point(uv), triangle_area(face)))
    return anchors


def _draw_group_labels(context, state, shader, scale, layout):
    if state.label_anchors is None:
        state.label_anchors = _label_positions(state)
    rects = []
    left, bottom, right, top = style._overlay_view_bounds(context)
    if layout:
        bottom = max(plate["y_max"] for plate in layout[0].values()) + (
            style.BOTTOM_HINT_GAP + style.BOTTOM_HINT_HEIGHT + 2
        ) * scale
    anchors = sorted(
        state.label_anchors, key=lambda item: (item[0] in {state.active_group, state.hover_group}, item[2]),
        reverse=True,
    )
    font_size = 10.0
    blf.size(0, font_size * scale)
    for group, world, _area in anchors:
        point = location_3d_to_region_2d(context.region, context.region_data, world)
        if point is None:
            continue
        label = f"{state.group_numbers.get(group, group):02}"
        width = blf.dimensions(0, label)[0] + 10 * scale
        height = 15 * scale
        x, y = point
        if x < left or x > right or y < bottom or y > top:
            continue
        for rx, ry in (
            (x + 4 * scale, y + 4 * scale),
            (x - width - 4 * scale, y + 4 * scale),
            (x + 4 * scale, y - height - 4 * scale),
            (x - width - 4 * scale, y - height - 4 * scale),
        ):
            xmax, ymax = rx + width, ry + height
            if not (left <= rx < xmax <= right and bottom <= ry < ymax <= top):
                continue
            if any(rx < bx1 and xmax > bx0 and ry < by1 and ymax > by0 for bx0, by0, bx1, by1 in rects):
                continue
            rects.append((rx, ry, xmax, ymax))
            rect = style._overlay_rect(rx, ry, width, height)
            style._draw_round_rect(shader, rect, (.026, .032, .030, .94), 4 * scale)
            style._draw_overlay_text(label, rect, scale, (*_group_rgb(group, .77), 1.0), font_size=font_size)
            break


def _draw_box(state, shader, scale):
    if state.box is None:
        return
    rgb = (.98, .41, .21) if state.box_remove else (.24, .62, .97)
    if state.box_shape == "CIRCLE":
        draw_circle_2d(state.box[1], (*rgb, .9), state.box_radius, segments=40)
        return
    if state.box_shape == "LASSO":
        points = state.box_path
        if len(points) > 1:
            shader.bind()
            shader.uniform_float("color", (*rgb, .95))
            batch_for_shader(shader, "LINE_STRIP", {"pos": [*points, points[0]]}).draw(shader)
        return
    if state.box_shape != "BOX":
        return
    (a, b), (c, d) = state.box
    rect = style._overlay_rect(min(a, c), min(b, d), abs(a - c), abs(b - d))
    if rect["width"] and rect["height"]:
        style._draw_round_rect(shader, rect, (*rgb, .12), 0, border_width=scale, border_color=(*rgb, .9))


def _draw_cut(state, shader, region, view, scale):
    path = state.cut_path
    if not path or state.plane is None:
        return
    points = [location_3d_to_region_2d(region, view, state.plane.world(uv)) for uv in path]
    for a, b in zip(points, points[1:]):
        if a is not None and b is not None:
            style._draw_sdf_segment(shader, a, b, (.04, .027, .012, .9), 4 * scale)
            style._draw_sdf_segment(shader, a, b, (1.0, .61, .20, 1.0), 2 * scale)
    if state.cut_cursor is not None and points[-1] is not None and not state.cut_closed:
        cursor = location_3d_to_region_2d(region, view, state.plane.world(state.cut_cursor))
        if cursor is not None:
            style._draw_sdf_segment(shader, points[-1], cursor, (1.0, .81, .48, .82), 1.5 * scale)
    markers = points[:-1] if state.cut_closed else points
    for index, point in enumerate(markers):
        if point is not None:
            closing = index == 0 and len(path) >= 3
            snap = closing and (state.cut_closed or state.cut_cursor == path[0])
            radius = (5.0 if snap else 3.8 if closing else 3.3) * scale
            marker = style._overlay_rect(point.x - radius, point.y - radius, 2 * radius, 2 * radius)
            color = (1.0, .91, .66, 1.0) if snap else (1.0, .72, .37, 1.0)
            style._draw_round_rect(shader, marker, color, radius, border_width=scale,
                                   border_color=(.12, .065, .02, 1.0))


def draw_hud(state):
    context = bpy.context
    if not state.matches(context):
        return
    region, region_3d = context.region, context.region_data
    if region is None or region_3d is None:
        return
    if state.hud_shader is None:
        state.hud_shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    shader = state.hud_shader
    scale = context.preferences.system.ui_scale
    layout = toolbar_layout(context, state, region)
    old_blend = gpu.state.blend_get()
    gpu.state.blend_set('ALPHA')
    try:
        _draw_box(state, shader, scale)
        _draw_cut(state, shader, region, region_3d, scale)
        if state.footprints and state.settings.group_fill:
            _draw_group_labels(context, state, shader, scale, layout)
        if state.footprints and state.settings.preview:
            crosses, active = [], []
            editing = state.tool == "GROUP"
            destination = state.destination_group if editing else state.active_group
            for group, uv in state.current_pivots.items():
                position = location_3d_to_region_2d(region, region_3d, state.overlay_point(uv))
                if position is not None:
                    _add_cross(active if group == destination else crosses, position, 5 * scale)
            if state.tool == "PIVOT" and state.cursor_uv is not None and state.active_group is not None:
                position = location_3d_to_region_2d(region, region_3d, state.overlay_point(state.cursor_uv))
                if position is not None:
                    _add_cross(active, position, 9 * scale)
            reference_color = (.65, .70, .75, .38) if editing else (.80, .91, .81, .80)
            active_color = (*_group_rgb(destination, .78), 1.0) if editing and destination is not None else (
                .75, 1.0, .72, 1.0,
            )
            for points, color in ((crosses, reference_color), (active, active_color)):
                batch = _line_batch(shader, points)
                if batch:
                    shader.bind()
                    shader.uniform_float("color", color)
                    batch.draw(shader)
        _draw_toolbar(context, state, shader, scale, layout)
    finally:
        gpu.state.blend_set(old_blend)


def _islands_outline_points(state, islands):
    from ..core.BAM_atlas_contour import opacity_contours
    import numpy as np

    labels = state.mask.labels
    selected = np.isin(labels, sorted(islands))
    ys, xs = np.nonzero(selected)
    if not len(xs):
        return None
    x0, y0 = max(0, xs.min() - 3), max(0, ys.min() - 3)
    region = np.s_[y0:ys.max() + 4, x0:xs.max() + 4]
    local = selected[region]
    contours = opacity_contours(local, (labels[region] != 0) & ~local, .8)
    return [
        state.overlay_point(state.mask.point_uv(x0 + point[0], y0 + point[1]))
        for loop in contours
        for i in range(len(loop))
        for point in (loop[i - 1], loop[i])
    ]


def add_handlers(state):
    first = bpy.types.SpaceView3D.draw_handler_add(draw_geometry, (state,), 'WINDOW', 'POST_VIEW')
    second = bpy.types.SpaceView3D.draw_handler_add(draw_hud, (state,), 'WINDOW', 'POST_PIXEL')
    return first, second


def remove_handlers(handles):
    for handle in handles:
        bpy.types.SpaceView3D.draw_handler_remove(handle, 'WINDOW')
