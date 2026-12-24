"""Decal Maker session, viewport input, and Blender operators."""

from dataclasses import replace
from time import monotonic

import bpy
import numpy as np
from bpy.app.handlers import persistent
from bpy_extras.view3d_utils import location_3d_to_region_2d, region_2d_to_origin_3d, region_2d_to_vector_3d
from mathutils import Vector
from mathutils.geometry import intersect_point_tri_2d

from ..core import BAM_atlas_cut as knife
from ..core import BAM_atlas_mesh as geometry
from ..core.BAM_properties import active_scene_preview
from ..library import BAM_decal_library as library
from ..overlay import BAM_atlas_overlay as overlay
from . import BAM_atlas_edits as edits
from . import BAM_atlas_source as atlas
from .BAM_modal_math import is_mouse_in_region


PIVOT_ITEMS = (
    ("CENTER", "Center", "Center of the decal bounds"),
    ("TOP", "Top Center", "Center of the top edge in atlas UVs"),
    ("BOTTOM", "Bottom Center", "Center of the bottom edge in atlas UVs"),
    ("PICK", "Pick in Viewport", "Click the atlas to set the decal origin"),
)
_session = None
_loading_settings = False
_ATLAS_SETTINGS_KEY = "bam_decalit_atlas_settings"
_ATLAS_SETTINGS_FIELDS = (
    "image", "channel", "threshold", "merge_gap", "speck_filter", "detail", "preview", "group_fill", "group_fill_opacity",
    "live_update",
)
_SELECTION_SHAPES = {
    "builtin.select": "TWEAK",
    "builtin.select_box": "BOX",
    "builtin.select_lasso": "LASSO",
    "builtin.select_circle": "CIRCLE",
}


def _mesh_object(_settings, obj):
    return obj.type == 'MESH'


def _source_changed(settings, _context):
    settings.load_from_atlas()
    if _session is not None:
        _session.request_update()


def _update(settings, _context):
    if _session is not None and not _loading_settings:
        settings.save_to_atlas()
        _session.request_update()


def _update_preview(settings, _context):
    if _session is not None and not _loading_settings:
        settings.save_to_atlas()
        _session.request_update(interactive=True)


def _redraw(settings, _context):
    if _session is not None and not _loading_settings:
        settings.save_to_atlas()
        _session.redraw()


class BAM_DECALIT_PG_atlas_settings(bpy.types.PropertyGroup):
    expanded: bpy.props.BoolProperty(default=True)
    source: bpy.props.PointerProperty(name="Atlas", type=bpy.types.Object, poll=_mesh_object, update=_source_changed)
    image: bpy.props.PointerProperty(name="Opacity Image", type=bpy.types.Image, update=_update)
    channel: bpy.props.EnumProperty(name="Channel", items=(
        ("AUTO", "Auto", "Use the channel connected to the material's Alpha"),
        ("ALPHA", "Alpha", "Use the opacity image's alpha channel"),
        ("LUMINANCE", "Luminance", "Use a separate opacity map"),
        ("RED", "Red", "Use the red channel"),
        ("GREEN", "Green", "Use the green channel"),
        ("BLUE", "Blue", "Use the blue channel"),
    ), update=_update)
    threshold: bpy.props.FloatProperty(
        name="Alpha Threshold", description="Minimum opacity for automatic islands; manual groups keep their mask",
        default=.14, min=.01, max=1.0, subtype='FACTOR', update=_update,
    )
    merge_gap: bpy.props.FloatProperty(
        name="Merge Gap", description="Maximum gap between automatic islands, as a percentage of the atlas",
        default=1.6, min=0.0, max=8.0, subtype='PERCENTAGE', update=_update_preview,
    )
    speck_filter: bpy.props.FloatProperty(
        name="Speck Filter",
        description="Hide small automatic decals and detached specks inside automatic groups. "
                    "1.0 hides decals smaller than 5% of the largest group. Type a higher value for stronger filtering",
        default=0.0, min=0.0, max=4.0, soft_min=0.0, soft_max=1.0, precision=2, subtype='FACTOR', update=_update_preview,
    )
    detail: bpy.props.FloatProperty(
        name="Mesh Detail",
        description="Follow smaller changes in the silhouette with more geometry. "
                    "Low values simplify contours, fill small holes, and allow mesh overlap. "
                    "Type a value outside the slider range for more control",
        default=.35, soft_min=-5.0, soft_max=5.0, subtype='FACTOR', update=_update_preview,
    )
    live_update: bpy.props.BoolProperty(
        name="Live Update", default=True, update=_redraw,
        description="Update the preview while dragging Merge Gap, Speck Filter, or Mesh Detail. "
                    "Disable to update after a short pause",
    )
    preview: bpy.props.BoolProperty(name="Preview", description="Show the cut mesh and pivots in the viewport",
                                    default=True, update=_redraw)
    group_fill: bpy.props.BoolProperty(
        name="Group Fill", description="Show one color and number per decal group in the viewport",
        default=True, update=_redraw,
    )
    group_fill_opacity: bpy.props.FloatProperty(
        name="Opacity", description="Opacity of the group colors in the viewport",
        default=30.0, min=0.0, max=100.0, subtype='PERCENTAGE', update=_redraw,
    )

    def load_from_atlas(self, *, use_saved=True):
        global _loading_settings
        saved = self.source.get(_ATLAS_SETTINGS_KEY, {}) if self.source is not None and use_saved else {}
        _loading_settings = True
        try:
            for name in _ATLAS_SETTINGS_FIELDS:
                if name in saved:
                    setattr(self, name, saved[name])
                else:
                    # Assign RNA defaults here because this can run inside the source update callback.
                    default = None if name == "image" else self.bl_rna.properties[name].default
                    setattr(self, name, default)
        finally:
            _loading_settings = False

    def save_to_atlas(self):
        source = self.source
        if source is None or not source.is_editable:
            return
        values = {name: getattr(self, name) for name in _ATLAS_SETTINGS_FIELDS}
        if values["image"] is None:
            del values["image"]
        source[_ATLAS_SETTINGS_KEY] = values


def _remap_islands(before, after, islands):
    """Match edited islands to the new threshold by shared opacity coverage."""
    if not islands or before.shape != after.shape:
        return {}
    hits = (before != 0) & (after != 0) & np.isin(before, sorted(islands))
    pairs, counts = np.unique(
        np.column_stack((before[hits], after[hits])), axis=0, return_counts=True,
    )
    best = {}
    for (old, new), count in zip(pairs, counts):
        best.setdefault(int(old), []).append((int(count), int(new)))
    return {old: [new for _count, new in sorted(matches, reverse=True)] for old, matches in best.items()}


class AtlasSession:
    def __init__(self, context, settings):
        self.window = context.window
        self.area = context.area
        self.scene = context.scene
        self.settings = settings
        self.handles = ()
        self.source_key = None
        self.plane = None
        self.source_transform = None
        self.image = None
        self.image_key = None
        self.read_again = False
        self.channel = None
        self.opacity = None
        self.mask = None
        self.threshold = None
        self.geometry_settings = None
        self.groups = ()
        self.group_members = {}
        self.island_areas = ()
        self.overrides = {}
        self.pivot_overrides = {}
        self.deleted_groups = set()
        self.filtered_groups = set()
        self.trimmed_groups = set()
        self.pinned_footprints = {}
        self.bridge_limits = {}
        self.current_pivots = {}
        self.next_group = -1
        self.footprints = []
        self.unfiltered_footprints = []
        self.footprints_by_id = {}
        self.triangles = 0
        self.selected = set()
        self.active_group = None
        self.active_island = None
        self.explicit_target = False
        self.hover_group = None
        self.hover_island = None
        self.cursor_uv = None
        self.tool = "IDLE"
        self.box_armed = False
        self.box_region = None
        self.box = None
        self.box_dragging = False
        self.box_remove = False
        self.box_shift = False
        self.box_on_atlas = False
        self.box_island = None
        self.box_shape = "BOX"
        self.box_radius = 0
        self.box_path = []
        self.box_hits = None
        self.box_projection = None
        self.box_outline_batch = None
        self.cut_path = None
        self.cut_cursor = None
        self.group_numbers = {}
        self.history = []
        self.due = monotonic()
        self.message = ""
        self.notice = ""
        self.geometry_batches = None
        self.group_bounds_cache = None
        self.island_batch = None
        self.hover_island_batch = None
        self.fill_batch = None
        self.label_anchors = None
        self.line_shader = None
        self.fill_shader = None
        self.hud_shader = None
        self.hud_hover = None
        self.hud_pressed = None
        self.hud_action = None

    def matches(self, context):
        return self.window == context.window and self.area == context.area and self.scene == context.scene

    def alive(self):
        try:
            return self.area.type == 'VIEW_3D' and any(area == self.area for area in self.window.screen.areas) and self.scene == self.window.scene
        except ReferenceError:
            return False

    def redraw(self):
        try:
            self.area.tag_redraw()
        except ReferenceError:
            pass

    def request_update(self, *, interactive=False):
        delay = 0.0 if interactive and self.settings.live_update else .10
        self.due = monotonic() + delay
        self.redraw()

    def clear_user_edits(self):
        self.overrides.clear()
        self.pivot_overrides.clear()
        self.deleted_groups.clear()
        self.pinned_footprints.clear()
        self.bridge_limits.clear()
        self.history.clear()
        self.selected.clear()
        self.group_numbers.clear()
        self.next_group = -1
        self.notice = ""
        self.active_group = self.active_island = None
        self.explicit_target = False
        self.hover_group = self.hover_island = None
        self.cut_path = self.cut_cursor = None

    def refresh(self, *, edited=False):
        self.due = None
        self.message = ""
        self.footprints = []
        self.footprints_by_id = {}
        self.filtered_groups.clear()
        self.trimmed_groups.clear()
        self.triangles = 0
        self.current_pivots.clear()
        self.geometry_batches = self.island_batch = self.fill_batch = self.label_anchors = None
        self.group_bounds_cache = None
        self.hover_island_batch = None
        self.box_hits = self.box_projection = self.box_outline_batch = None
        settings = self.settings
        try:
            source = settings.source
            if source is not None and self.scene.objects.get(source.name) != source:
                raise ValueError("Pick an atlas mesh from this scene")
            key = source.as_pointer() if source is not None else None
            source_changed = key != self.source_key
            self.source_key = key
            if source_changed:
                self.image_key = None
            self.plane, self.image, self.channel = atlas.read_source(source, settings.image, settings.channel)
            self.source_transform = source.matrix_world.copy()
            image_key = (self.image.as_pointer(), self.channel, tuple(self.image.size))
            changed_image = image_key != self.image_key or self.opacity is None
            if changed_image or self.read_again:
                self.opacity = atlas.read_opacity(self.image, self.channel)
                self.image_key = image_key
                if changed_image:
                    self.mask = None
                    self.clear_user_edits()
                    saved = edits.load(source, self.image, self.channel, self.opacity)
                    if saved is not None:
                        edit, self.next_group, self.group_numbers = saved
                        self.restore_edit(edit)
            mask_changed = self.mask is None or self.threshold != settings.threshold or self.read_again
            if mask_changed:
                old_mask = self.mask
                self.mask = geometry.analyze(
                    self.opacity, settings.threshold, tuple(self.image.size),
                    previous=old_mask, protected=self.overrides,
                )
                self.island_areas = np.bincount(self.mask.labels.ravel())
                self.read_again = False
                self.threshold = settings.threshold
                if old_mask is not None:
                    self.remap_edits(old_mask.labels)
            self.deleted_groups.intersection_update(self.overrides.values())
            geometry_settings = (settings.threshold, settings.merge_gap, settings.detail)
            previous_settings = self.geometry_settings
            rebuild = edited or changed_image or mask_changed or previous_settings is None
            if rebuild or previous_settings[1] != settings.merge_gap:
                groups = geometry.group_ids(self.mask, settings.merge_gap / 100.0, self.overrides)
                if rebuild or not np.array_equal(groups, self.groups):
                    self.groups = groups
                    self.group_members.clear()
                    for island, group in enumerate(groups[1:], start=1):
                        self.group_members.setdefault(int(group), set()).add(island)
                    rebuild = True
            self.rebuild_footprints(settings.detail, settings.speck_filter,
                                    reuse_geometry=not rebuild and previous_settings[2] == settings.detail)
            self.footprints_by_id = {part.group: part for part in self.footprints}
            self.triangles = sum(len(item.faces) for item in self.footprints)
            self.active_group = self.group_for_island(self.active_island)
            self.hover_group = self.hover_island = None
            for part in self.footprints:
                self.group_numbers.setdefault(part.group, len(self.group_numbers) + 1)
            if not self.footprints and self.deleted_groups:
                self.message = "No decals to create. Regroup islands in Edit Groups"
            elif not self.footprints:
                self.message = "No decals at this Alpha Threshold"
            if any(not part.connected and part.group not in self.bridge_limits for part in self.footprints):
                self.notice = "Another group blocks a mesh connection"
            elif self.notice == "Another group blocks a mesh connection":
                self.notice = ""
            self.update_pivots()
            if edited or (
                not changed_image and (mask_changed or geometry_settings != previous_settings)
                and (self.overrides or self.pivot_overrides or self.mask.cuts is not None)
            ):
                self.save_edit()
            self.geometry_settings = geometry_settings
        except (ReferenceError, RuntimeError, ValueError) as error:
            self.plane = None
            self.geometry_settings = None
            self.message = str(error)
        self.redraw()

    def reset_atlas(self):
        source = self.settings.source
        if source is None:
            return
        if source.is_editable and _ATLAS_SETTINGS_KEY in source:
            del source[_ATLAS_SETTINGS_KEY]
        edits.clear(source)
        self.settings.load_from_atlas(use_saved=False)
        self.clear_user_edits()
        self.mask = None
        self.read_again = True
        self.cancel_box()
        if self.tool == "PIVOT":
            self.tool = "IDLE"
        self.refresh()

    def _build_unfiltered_footprints(self, detail, manual):
        self.bridge_limits = {group: cells for group, cells in self.bridge_limits.items() if group in manual}
        previous = self.pinned_footprints
        pinned = {group: part for group, (level, part) in previous.items() if level == detail or part.exact_cut}
        parts = geometry.build_footprints(
            self.mask, self.groups, detail, manual, excluded=self.deleted_groups, pinned=pinned,
            bridge_limits=self.bridge_limits,
        )
        self.pinned_footprints = {}
        for index, part in enumerate(parts):
            if part.group in manual:
                old = previous.get(part.group)
                if old is not None and old[1].connected and not part.connected:
                    parts[index] = part = old[1]
                self.pinned_footprints[part.group] = (detail, part)
        return parts

    def rebuild_footprints(self, detail, speck_filter=0.0, *, reuse_geometry=False):
        manual = set(self.overrides.values())
        if not reuse_geometry:
            self.unfiltered_footprints = self._build_unfiltered_footprints(detail, manual)
        parts = self.unfiltered_footprints
        self.filtered_groups.clear()
        self.trimmed_groups.clear()
        self.footprints = list(parts)
        if speck_filter > 0.0 and parts:
            areas = {part.group: sum(self.island_areas[i] for i in self.group_members[part.group]) for part in parts}
            fraction = speck_filter * (1.0 + 4.0 * speck_filter) / 100.0
            cutoff = max(areas.values()) * fraction
            protected = manual | {int(self.groups[i]) for i in self.pivot_overrides}
            self.filtered_groups = {
                group for group, area in areas.items()
                if area < cutoff and len(self.group_members[group]) == 1 and group not in protected
            }
            # Bound the cutoff in atlas space so a large main shell cannot
            # swallow a substantial detached island just because it is larger.
            maximum_fragment_area = 32 * speck_filter / geometry.ANALYSIS_SIZE ** 2
            self.footprints = []
            for part in parts:
                if part.group in self.filtered_groups:
                    continue
                if part.group not in protected:
                    filtered = geometry.filter_fragments(part, fraction * .02, maximum_fragment_area)
                    if filtered is not part:
                        self.trimmed_groups.add(part.group)
                        part = filtered
                self.footprints.append(part)

    def remap_edits(self, previous):
        islands = set(self.overrides) | set(self.pivot_overrides) | self.selected
        if self.active_island is not None:
            islands.add(self.active_island)
        mapping = _remap_islands(previous, self.mask.labels, islands)
        # Protected islands keep their original core cells and therefore have
        # exactly one new label, even if the new threshold would merge them.
        self.overrides = {mapping[island][0]: group for island, group in self.overrides.items()}
        self.pivot_overrides = {
            mapping[island][0]: pivot for island, pivot in self.pivot_overrides.items() if island in mapping
        }
        self.selected = {mapped for island in self.selected for mapped in mapping.get(island, ())}
        self.active_island = mapping.get(self.active_island, [None])[0]
        self.explicit_target &= self.active_island is not None

    def overlay_point(self, uv):
        bias = max(self.plane.u_axis.length, self.plane.v_axis.length) * .00012
        return self.plane.world(uv) + self.plane.normal * bias

    def group_for_island(self, island):
        group = int(self.groups[island]) if island else None
        return None if group in self.deleted_groups or group in self.filtered_groups else group

    @property
    def can_select_islands(self):
        return self.due is None and self.plane is not None and bool(self.footprints or self.deleted_groups)

    def island_at(self, uv):
        if self.mask is None or uv is None:
            return None
        x, y = self.mask.point_cell(uv)
        island = int(self.mask.coverage[y, x])
        if self.tool == "GROUP":
            return island or None
        group = self.group_for_island(island)
        if group is None:
            return None
        if group in self.trimmed_groups:
            part = self.footprints_by_id[group]
            point = Vector(uv)
            vertices = tuple(map(Vector, part.vertices))
            if not any(intersect_point_tri_2d(point, vertices[a], vertices[b], vertices[c]) for a, b, c in part.faces):
                return None
        return island

    def ray_uv(self, area, region, event, *, bounded=True):
        if self.plane is None:
            return None
        coords = event.mouse_x - region.x, event.mouse_y - region.y
        space = area.spaces.active
        region_3d = space.region_3d
        origin = region_2d_to_origin_3d(region, region_3d, coords, clamp=100000)
        direction = region_2d_to_vector_3d(region, region_3d, coords)
        normal = self.plane.normal
        dot = direction.dot(normal)
        if abs(dot) < 1e-9:
            return None
        distance = (self.plane.origin - origin).dot(normal) / dot
        if distance < 0:
            return None
        u, v = self.plane.uv(origin + direction * distance)
        if not bounded or (0.0 <= u <= 1.0 and 0.0 <= v <= 1.0):
            return u, v
        return None

    def aim(self, region, event):
        uv = self.ray_uv(self.area, region, event)
        island = self.island_at(uv)
        if self.hover_island != island or (self.tool == "PIVOT" and uv != self.cursor_uv):
            self.cursor_uv, self.hover_island, self.hover_group = uv, island, self.group_for_island(island)
            self.redraw()
        return uv, island

    def activate(self, island, *, destination=False):
        self.active_island = island
        self.active_group = self.group_for_island(island)
        self.explicit_target = destination
        self.redraw()

    def clear_selection(self):
        self.selected.clear()
        self.island_batch = None
        self.activate(None)

    def toggle_group_tool(self):
        self.tool = "IDLE" if self.tool == "GROUP" else "GROUP"
        self.explicit_target = False
        self.box_armed = False
        self.cut_path = self.cut_cursor = None
        if not self.settings.group_fill and self.tool == "GROUP":
            self.settings.preview = True
        self.redraw()

    def arm_box(self):
        if self.tool == "GROUP":
            self.box_armed = not self.box_armed
            self.redraw()

    @staticmethod
    def selection_tool(context):
        tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
        shape = _SELECTION_SHAPES.get(tool.idname if tool is not None else "", "BOX")
        radius = tool.operator_properties("view3d.select_circle").radius if shape == "CIRCLE" else 0
        return shape, radius

    def begin_box(self, context, region, event):
        uv = self.ray_uv(self.area, region, event)
        self.box_region = region
        direct = self.tool == "IDLE" or self.box_armed
        self.box_shape, self.box_radius = ("BOX", 0) if direct else self.selection_tool(context)
        self.box_remove = bool(event.ctrl)
        self.box_shift = bool(event.shift)
        self.box_on_atlas = uv is not None
        self.box_island = self.island_at(uv)
        self.box_dragging = False
        point = self.box_point(event)
        self.box = (point, point)
        self.box_path = [point]
        self.hover_island = self.hover_group = None
        self.redraw()
        # Track an outside press while allowing Blender to handle ordinary clicks there.
        return self.box_on_atlas or self.tool != "IDLE"

    def move_box(self, event, threshold):
        start, _ = self.box
        end = self.box_point(event)
        if self.box_shape != "TWEAK" and (
            self.box_dragging or max(abs(end[0] - start[0]), abs(end[1] - start[1])) >= threshold
        ):
            self.box_dragging = True
            self.box = (start, end)
            if self.box_shape in {"LASSO", "CIRCLE"} and end != self.box_path[-1]:
                self.box_path.append(end)
            if self.box_shape == "BOX":
                self.box_hits = self._box_islands()
            self.redraw()

    def box_point(self, event):
        region = self.box_region
        return (
            min(region.width, max(0, event.mouse_x - region.x)),
            min(region.height, max(0, event.mouse_y - region.y)),
        )

    def cancel_box(self):
        self.box = self.box_region = None
        self.box_path.clear()
        self.box_dragging = self.box_armed = False
        self.box_hits = self.box_projection = self.box_outline_batch = None
        self.redraw()

    def _select_on_atlas(self, islands):
        # In the normal preview a single active decal remains available for pivot editing.
        if self.box_remove:
            if self.active_island in islands:
                self.clear_selection()
            return
        if self.box_shift and self.active_group in self.footprints_by_id:
            islands.add(self.active_island)
        self.selected.clear()
        self.island_batch = None
        if len(islands) > 1:
            self.selected.update(islands)
            self.activate(self._selection_anchor())
            self.toggle_group_tool()
        else:
            self.activate(next(iter(islands), None))

    def _subtract_islands(self, islands):
        had_selection = bool(self.selected)
        self.selected.difference_update(islands)
        if self.active_island in islands or (had_selection and not self.selected):
            self.activate(self._selection_anchor())

    def finish_box(self):
        if self.tool == "IDLE" and not self.box_dragging:
            if self.box_on_atlas:
                self._select_on_atlas({self.box_island} if self.box_island else set())
            self.cancel_box()
            return
        if (not self.box_dragging and self.box_on_atlas and not self.box_island
                and not self.box_remove and not self.box_shift):
            self.clear_selection()
            self.cancel_box()
            return
        if not self.box_dragging and (self.box_shape != "CIRCLE" or self.box_shift):
            island = self.box_island
            if island and not self.box_armed:
                if self.box_remove:
                    self._subtract_islands({island})
                else:
                    if self.box_shift and self.group_for_island(island) is not None:
                        self.activate(island, destination=True)
                    else:
                        self.selected.add(island)
                        if self.active_island is None:
                            self.activate(island)
            self.island_batch = None
            self.cancel_box()
            return
        if self.plane is None or self.mask is None:
            self.cancel_box()
            return
        islands = self.box_hits if self.box_hits is not None else self._box_islands()
        if self.tool == "IDLE":
            if islands or self.box_on_atlas:
                self._select_on_atlas(islands)
            self.cancel_box()
            return
        if self.box_remove:
            self._subtract_islands(islands)
        elif self.box_shape == "BOX" and not self.box_shift:
            # Replace only on release, so cancelling a drag preserves the previous selection.
            self.selected = islands
            self.activate(self._selection_anchor())
        else:
            if self.box_shift and not self.selected and self.active_island is not None and not self.explicit_target:
                self.selected.add(self.active_island)
            self.selected.update(islands)
        self.island_batch = None
        self.cancel_box()

    def _box_islands(self):
        if self.plane is None or self.mask is None:
            return set()
        size = self.box_region.width, self.box_region.height
        matrix = self.area.spaces.active.region_3d.perspective_matrix
        cache = self.box_projection
        if cache is None or cache[:2] != (size, matrix):
            labels = self.mask.labels
            ys, xs = np.nonzero(labels)
            cell_u, cell_v = self.mask.cell_uv
            us = np.minimum((xs + .5) * cell_u, .999999)
            vs = np.minimum((ys + .5) * cell_v, .999999)
            projection = np.asarray(matrix)
            # Transform the atlas basis once, then project its mask samples.
            origin = projection[:, :3] @ np.asarray(self.plane.origin) + projection[:, 3]
            u_axis = projection[:, :3] @ np.asarray(self.plane.u_axis)
            v_axis = projection[:, :3] @ np.asarray(self.plane.v_axis)
            clip = origin + us[:, None] * u_axis + vs[:, None] * v_axis
            w = clip[:, 3]
            visible = (w > 0) & (np.abs(clip[:, 2]) <= w)
            points = (clip[visible, :2] / w[visible, None] + 1) * (.5 * size[0], .5 * size[1])
            self.box_projection = cache = (size, matrix.copy(), points, labels[ys[visible], xs[visible]],
                                           us[visible], vs[visible])
        _, _, points, labels, us, vs = cache
        selected = self._selection_hits(points)
        if self.tool == "GROUP":
            return set(np.unique(labels[selected]).tolist())
        # Normal preview uses the same visibility rules as clicking.
        indices = np.flatnonzero(selected)
        _, first = np.unique(labels[indices], return_index=True)
        islands = {self.island_at((us[i], vs[i])) for i in indices[first]}
        islands.discard(None)
        return islands

    def _selection_hits(self, points):
        if self.box_shape == "BOX":
            lo, hi = np.sort(self.box, axis=0)
            return np.all((points >= lo) & (points <= hi), axis=1)

        path = np.asarray(self.box_path)
        radius = self.box_radius
        lo, hi = path.min(axis=0) - radius, path.max(axis=0) + radius
        inside_bounds = np.all((points >= lo) & (points <= hi), axis=1)
        candidates = points[inside_bounds]
        hit = np.zeros(len(candidates), dtype=bool)
        if self.box_shape == "LASSO":
            x, y = candidates.T
            for (ax, ay), (bx, by) in zip(np.roll(path, 1, axis=0), path):
                if by != ay:
                    hit ^= ((ay > y) != (by > y)) & (x < ax + (y - ay) * (bx - ax) / (by - ay))
        else:
            for a, b in zip(path, np.vstack((path[1:], path[-1:]))):
                offset = candidates - a
                delta = b - a
                length_squared = delta @ delta
                if length_squared:
                    offset -= np.clip((offset @ delta) / length_squared, 0, 1)[:, None] * delta
                hit |= np.sum(offset * offset, axis=1) <= radius * radius
        inside_bounds[inside_bounds] = hit
        return inside_bounds

    def toggle_cut(self):
        if self.cut_path is not None:
            self.cut_path = self.cut_cursor = None
        elif self.tool == "GROUP" and self.footprints:
            self.cut_path = []
            self.cut_cursor = None
            self.box_armed = False
            self.hover_group = self.hover_island = None
        self.notice = ""
        self.redraw()

    @property
    def cut_closed(self):
        return bool(self.cut_path and len(self.cut_path) >= 4 and self.cut_path[0] == self.cut_path[-1])

    def move_cut(self, region, event, scale):
        uv = self.ray_uv(self.area, region, event, bounded=False)
        if uv is not None and len(self.cut_path) > 2:
            view = self.area.spaces.active.region_3d
            first = location_3d_to_region_2d(region, view, self.plane.world(self.cut_path[0]))
            if first is not None:
                dx = event.mouse_x - region.x - first.x
                dy = event.mouse_y - region.y - first.y
                if dx * dx + dy * dy <= (10 * scale) ** 2:
                    uv = self.cut_path[0]
        self.cut_cursor = uv
        self.redraw()

    def finish_cut(self):
        if len(self.cut_path) >= 3 and not self.cut_closed and self.cut_cursor == self.cut_path[0]:
            self.cut_path.append(self.cut_path[0])
        result = knife.split_groups(self.mask, self.groups, self.footprints_by_id, self.cut_path)
        if result is None:
            self.notice = ("Enclose part of a decal group" if self.cut_closed
                           else "Cross a decal or press C to close the path")
            self.redraw()
            return
        self.record_history()
        self.overrides = {mapped: group for island, group in self.overrides.items()
                          for mapped in result.islands[island]}
        self.pivot_overrides = {
            result.islands[island][0]: pivot for island, pivot in self.pivot_overrides.items() if result.islands[island]
        }
        active = self.active_island
        self.active_island = next(iter(result.islands.get(active, ())), None)
        for group, pieces in result.groups.items():
            for index, (islands, footprint) in enumerate(zip(pieces, result.footprints[group])):
                destination = group
                if index:
                    destination = self.next_group
                    self.next_group -= 1
                self.bridge_limits[destination] = footprint.bridge_cells
                self.pinned_footprints[destination] = (self.settings.detail, replace(footprint, group=destination))
                self.overrides.update(dict.fromkeys(islands, destination))
        self.mask = result.mask
        self.island_areas = np.bincount(self.mask.labels.ravel())
        self.selected.clear()
        self.explicit_target = False
        self.toggle_cut()
        self.refresh(edited=True)

    def edit_snapshot(self):
        return edits.AtlasEdit(
            self.mask, self.threshold, self.overrides.copy(), self.pivot_overrides.copy(),
            self.deleted_groups.copy(), self.pinned_footprints.copy(), self.bridge_limits.copy(), self.active_island,
        )

    def restore_edit(self, edit):
        self.mask, self.threshold = edit.mask, edit.threshold
        self.island_areas = np.bincount(self.mask.labels.ravel())
        self.overrides, self.pivot_overrides = edit.overrides, edit.pivots
        self.deleted_groups, self.pinned_footprints = edit.deleted, edit.footprints
        self.bridge_limits = edit.bridge_limits
        self.active_island = edit.active

    def save_edit(self):
        if self.plane is None:
            return
        try:
            edits.save(self.settings.source, self.image, self.channel, self.edit_snapshot(),
                       self.next_group, self.group_numbers)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.notice = f"Could not save atlas edits: {error}"

    def record_history(self):
        self.history.append(self.edit_snapshot())
        if len(self.history) > 32:
            self.history.pop(0)

    def _selection_anchor(self):
        if self.active_island in self.selected:
            return self.active_island
        return max(
            self.selected, key=lambda island: (self.island_areas[island], -island), default=None,
        )

    @property
    def destination_island(self):
        if self.explicit_target or not self.selected:
            return self.active_island
        return max(
            (island for island in self.selected if self.group_for_island(island) is not None),
            key=lambda island: (self.island_areas[island], island == self.active_island, -island),
            default=None,
        )

    @property
    def destination_group(self):
        return self.group_for_island(self.destination_island)

    @property
    def can_group(self):
        destination = self.destination_group
        return destination is not None and bool(self.selected - self.group_members[destination])

    @property
    def delete_targets(self):
        islands = self.selected or (self.active_island,)
        return {self.group_for_island(island) for island in islands} & self.footprints_by_id.keys()

    @property
    def ungroup_candidates(self):
        if self.selected:
            return [island for island in self.selected if self.group_for_island(island) is not None]
        return self.group_members.get(self.active_group, ())

    @property
    def can_ungroup(self):
        return any(len(self.group_members[self.groups[island]]) > 1 for island in self.ungroup_candidates)

    def _limit_remaining_bridges(self, group):
        self.pinned_footprints.pop(group, None)
        part = self.footprints_by_id.get(group)
        # Removing members can leave existing links between the remainder,
        # but only an explicit Group action should author a new route.
        self.bridge_limits[group] = part.bridge_cells if part is not None else ()

    def _group_selection(self, *, new=False):
        if new:
            target = self._selection_anchor()
            if target is None:
                return False
            destination = self.next_group
        else:
            target = self.destination_island
            destination = self.group_for_island(target)
            if destination is None or not self.selected - self.group_members[destination]:
                return False
        self.record_history()
        if new:
            self.next_group -= 1
        self.pinned_footprints.pop(destination, None)
        self.bridge_limits.pop(destination, None)
        for group in {int(self.groups[island]) for island in self.selected} - {destination}:
            self._limit_remaining_bridges(group)
            members = self.group_members[group]
            remaining = members - self.selected
            for island in members:
                self.overrides[island] = group
            if new and members == self.selected:
                continue
            for island in members & self.selected & self.pivot_overrides.keys():
                pivot = self.pivot_overrides.pop(island)
                if remaining:
                    self.pivot_overrides[min(remaining)] = pivot
        if destination in self.group_members:
            for island in self.group_members[destination]:
                self.overrides[island] = destination
        for island in self.selected:
            self.overrides[island] = destination
        self.active_island = target
        return True

    def _ungroup(self):
        islands = {island for island in self.ungroup_candidates if len(self.group_members[self.groups[island]]) > 1}
        if not islands:
            return False
        self.record_history()
        for group in {self.group_for_island(island) for island in islands}:
            self._limit_remaining_bridges(group)
            for island in self.group_members[group] - islands:
                self.overrides[island] = group
        for island in sorted(islands):
            self.overrides[island] = self.next_group
            self.next_group -= 1
        if self.active_island is None:
            self.active_island = min(islands)
        return True

    def _delete_groups(self):
        groups = self.delete_targets
        if not groups:
            return False
        self.record_history()
        for group in groups:
            self.overrides.update(dict.fromkeys(self.group_members[group], group))
        self.deleted_groups.update(groups)
        self.active_island = None
        return True

    def edit_group(self, action):
        if action == "UNDO":
            if not self.history:
                return
            self.restore_edit(self.history.pop())
            self.explicit_target = False
            self.selected.clear()
            self.refresh(edited=True)
            return
        if action in {"GROUP", "NEW_GROUP"}:
            if not self._group_selection(new=action == "NEW_GROUP"):
                return
        elif action == "SEPARATE":
            if not self._ungroup():
                return
        elif action == "DELETE":
            if not self._delete_groups():
                return
        elif action == "AUTO":
            islands = self.selected or ({self.active_island} if self.active_island else set())
            if not (islands & self.overrides.keys()):
                return
            self.record_history()
            self.threshold = None
            reset = islands & self.overrides.keys()
            for group in {self.overrides[island] for island in reset}:
                self._limit_remaining_bridges(group)
            for island in reset:
                del self.overrides[island]
        else:
            return
        self.selected.clear()
        self.explicit_target = False
        self.notice = ""
        self.refresh(edited=True)

    def set_pivot(self, setting):
        self.record_history()
        for island in tuple(self.pivot_overrides):
            if self.group_for_island(island) == self.active_group:
                del self.pivot_overrides[island]
        self.pivot_overrides[self.active_island] = setting
        self.update_pivots()
        self.save_edit()
        self.redraw()

    def update_pivots(self):
        self.current_pivots = {part.group: atlas.pivot_uv(part, "CENTER") for part in self.footprints}
        for island, setting in self.pivot_overrides.items():
            group = self.group_for_island(island)
            part = self.footprints_by_id.get(group)
            if part is not None:
                self.current_pivots[group] = atlas.pivot_uv(part, setting) if isinstance(setting, str) else setting


def session_for(context):
    return _session if _session is not None and _session.matches(context) else None


def _close():
    global _session
    state, _session = _session, None
    if state is not None:
        overlay.remove_handlers(state.handles)
        state.redraw()


def _update_timer():
    state = _session
    if state is None:
        return None
    if not state.alive():
        _close()
        return None
    source = state.settings.source
    if state.due is None and state.plane is not None and (
        source is None or state.scene.objects.get(source.name) != source or source.matrix_world != state.source_transform
    ):
        state.request_update()
    if state.due is not None and monotonic() >= state.due:
        state.refresh()
    if state.settings.live_update:
        return .04
    return .06 if state.due is not None else .20


@persistent
def _clear_on_load(_dummy):
    _close()


class BAM_DECALIT_OT_atlas_start(bpy.types.Operator):
    bl_idname = "bam_decalit.atlas_start"
    bl_label = "Decal Maker"
    bl_description = "Prepare individual decals from an atlas opacity map"

    @classmethod
    def poll(cls, context):
        return bool(context.area and context.area.type == 'VIEW_3D' and context.mode == 'OBJECT')

    def invoke(self, context, _event):
        global _session
        if session_for(context):
            _close()
            return {'FINISHED'}
        if active_scene_preview(context.scene):
            self.report({'INFO'}, "Finish the current decal placement first")
            return {'CANCELLED'}
        _close()
        settings = context.window_manager.bam_atlas_settings
        settings.source = context.active_object if context.active_object and context.active_object.type == 'MESH' else None
        settings.expanded = True
        _session = state = AtlasSession(context, settings)
        state.handles = overlay.add_handlers(state)
        self.state = state
        context.window_manager.modal_handler_add(self)
        if not bpy.app.timers.is_registered(_update_timer):
            bpy.app.timers.register(_update_timer, first_interval=.025)
        state.redraw()
        return {'RUNNING_MODAL'}

    def cancel(self, _context):
        if _session is self.state:
            _close()

    def _activate_hud(self, context, region, action):
        state = self.state
        if action == "PREVIEW":
            state.settings.preview = not state.settings.preview
        elif action == "GROUP_FILL":
            state.settings.group_fill = not state.settings.group_fill
        elif action == "TOOLS":
            state.toggle_group_tool()
        elif action == "BOX":
            state.arm_box()
        elif action == "CUT":
            state.toggle_cut()
        elif action in {"GROUP", "NEW_GROUP", "SEPARATE", "DELETE"}:
            state.edit_group(action)
        elif action == "PIVOT":
            with context.temp_override(area=state.area, region=region):
                bpy.ops.wm.call_panel('INVOKE_DEFAULT', name="BAM_DECALIT_PT_atlas_pivot", keep_open=False)
        elif action == "CREATE":
            with context.temp_override(area=state.area, region=region):
                bpy.ops.bam_decalit.atlas_create('EXEC_DEFAULT', True)
        elif action == "CREATE_MENU":
            with context.temp_override(area=state.area, region=region):
                bpy.ops.wm.call_menu('INVOKE_DEFAULT', name="BAM_DECALIT_MT_atlas_create")
        elif action == "RESET_ATLAS":
            state.reset_atlas()
        elif action == "EXIT":
            _close()

    def _hud_input(self, context, region, event):
        state = self.state
        if event.type not in {'LEFTMOUSE', 'RIGHTMOUSE', 'MOUSEMOVE'}:
            return False
        over, action = False, None
        if region is not None:
            layout = overlay.toolbar_layout(context, state, region)
            point = (event.mouse_x - region.x, event.mouse_y - region.y)
            over, action = overlay.toolbar_hit(layout, point)
        if event.type == 'MOUSEMOVE':
            if action != state.hud_hover:
                state.hud_hover = action
                state.redraw()
            if (over or region is None) and (state.cursor_uv is not None or state.hover_island is not None):
                state.cursor_uv = state.hover_group = state.hover_island = None
                state.redraw()
            if (over or region is None) and state.cut_cursor is not None:
                state.cut_cursor = None
                state.redraw()
            return over
        if event.type == 'RIGHTMOUSE' and action != "GROUP_FILL" and state.hud_pressed != 'RIGHTMOUSE':
            return False
        if event.value == 'PRESS' and over and not event.alt:
            state.hud_pressed, state.hud_action = event.type, action
            return True
        if event.value == 'RELEASE' and state.hud_pressed == event.type:
            clicked = action is not None and state.hud_action == action
            state.hud_pressed, state.hud_action = None, None
            if clicked and event.type == 'RIGHTMOUSE':
                with context.temp_override(area=state.area, region=region):
                    bpy.ops.wm.call_panel('INVOKE_DEFAULT', name="BAM_DECALIT_PT_atlas_fill", keep_open=True)
            elif clicked:
                self._activate_hud(context, region, action)
            return True
        return False

    def modal(self, context, event):
        state = self.state
        if _session is not state:
            return {'FINISHED'}
        if not state.alive() or context.mode != 'OBJECT' or active_scene_preview(state.scene):
            _close()
            return {'CANCELLED'}
        if state.box is not None:
            if event.type == 'WINDEACTIVATE' or (event.value == 'PRESS' and event.type in {'ESC', 'RIGHTMOUSE'}):
                state.cancel_box()
                return {'RUNNING_MODAL'}
            released = event.type == 'LEFTMOUSE' and event.value == 'RELEASE'
            dragged = event.type == 'LEFTMOUSE' and event.value == 'CLICK_DRAG'
            if event.type == 'MOUSEMOVE' or released or dragged:
                state.move_box(event, 4 * context.preferences.system.ui_scale)
                pass_click = state.tool == "IDLE" and not state.box_on_atlas and not state.box_dragging
                if released:
                    state.finish_box()
                if pass_click and not dragged:
                    return {'PASS_THROUGH'}
                return {'RUNNING_MODAL'}
        region = None
        if context.area == state.area:
            regions = [part for part in state.area.regions if is_mouse_in_region(event.mouse_x, event.mouse_y, part)]
            if all(part.type == 'WINDOW' for part in regions):
                region = next(iter(regions), None)
        if self._hud_input(context, region, event):
            if event.type == 'MOUSEMOVE' and not state.hud_pressed:
                return {'PASS_THROUGH'}
            return {'RUNNING_MODAL'} if _session is state else {'FINISHED'}
        if region is None:
            return {'PASS_THROUGH'}
        if state.cut_path is not None:
            if event.value == 'PRESS' and event.type in {'ESC', 'RIGHTMOUSE'}:
                state.toggle_cut()
                return {'RUNNING_MODAL'}
            if state.due is not None or state.plane is None:
                return {'PASS_THROUGH'}
            if event.type == 'MOUSEMOVE' or (event.type == 'LEFTMOUSE' and event.value == 'PRESS' and not event.alt):
                state.move_cut(region, event, context.preferences.system.ui_scale)
                if event.type == 'LEFTMOUSE' and state.cut_cursor is not None:
                    path = state.cut_path
                    if not path or (path[-1] != state.cut_cursor and not state.cut_closed):
                        path.append(state.cut_cursor)
                        state.notice = ""
                    return {'RUNNING_MODAL'}
                return {'PASS_THROUGH'}
            if event.type == 'C' and event.value == 'PRESS':
                if len(state.cut_path) >= 3 and not state.cut_closed:
                    state.cut_path.append(state.cut_path[0])
                    state.notice = ""
                    state.redraw()
                return {'RUNNING_MODAL'}
            if event.value == 'PRESS' and (event.type == 'BACK_SPACE' or (event.type == 'Z' and event.ctrl)):
                if state.cut_path:
                    state.cut_path.pop()
                    state.notice = ""
                    state.redraw()
                return {'RUNNING_MODAL'}
            if event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
                if len(state.cut_path) >= 2:
                    state.finish_cut()
                return {'RUNNING_MODAL'}
            return {'PASS_THROUGH'}
        if event.value == 'PRESS' and event.type == 'ESC':
            if state.box_armed:
                state.cancel_box()
                return {'RUNNING_MODAL'}
            if state.tool != "IDLE":
                state.tool = "IDLE"
                state.explicit_target = False
                state.selected.clear()
                state.island_batch = None
                state.redraw()
                return {'RUNNING_MODAL'}
            _close()
            return {'FINISHED'}
        if state.tool == "GROUP" and event.type == 'Z' and event.value == 'PRESS' and event.ctrl:
            state.edit_group("UNDO")
            return {'RUNNING_MODAL'}
        if state.tool == "GROUP":
            if not state.can_select_islands:
                return {'PASS_THROUGH'}
        elif (state.due is not None or not state.footprints
              or not (state.settings.preview or state.settings.group_fill)):
            return {'PASS_THROUGH'}
        if state.tool == "GROUP" and event.type == 'B' and event.value == 'PRESS':
            state.arm_box()
            return {'RUNNING_MODAL'}
        if event.type == 'MOUSEMOVE':
            state.aim(region, event)
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS' and not event.alt:
            if state.tool in {"IDLE", "GROUP"}:
                return {'RUNNING_MODAL'} if state.begin_box(context, region, event) else {'PASS_THROUGH'}
            uv, _island = state.aim(region, event)
            if uv is None:
                return {'PASS_THROUGH'}
            if state.tool == "PIVOT":
                state.set_pivot(uv)
                state.tool = "IDLE"
                return {'RUNNING_MODAL'}
        if state.tool == "GROUP" and event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            if event.shift and state.selected:
                state.edit_group("NEW_GROUP")
                return {'RUNNING_MODAL'}
            if not event.shift and state.can_group:
                state.edit_group("GROUP")
                return {'RUNNING_MODAL'}
        return {'PASS_THROUGH'}


class BAM_DECALIT_OT_atlas_edit(bpy.types.Operator):
    bl_idname = "bam_decalit.atlas_edit"
    bl_label = "Edit Decal Groups"

    action: bpy.props.EnumProperty(items=(
        ("TOOL", "Edit Groups", "Toggle island selection in the viewport"),
        ("BOX", "Box Select", "Drag to replace the selection. Hold Shift to add or Ctrl to remove"),
        ("GROUP", "Add to Group", "Add to the group of the largest selected grouped island. Shift-click to choose another group"),
        ("SEPARATE", "Ungroup", "Detach the selected islands or split the active group"),
        ("DELETE", "Delete Groups", "Remove the groups containing selected islands, or the active group"),
        ("AUTO", "Reset to Auto", "Return these opacity islands to automatic grouping"),
        ("UNDO", "Undo Edit", "Undo the last manual group or pivot edit"),
        ("REFRESH", "Refresh Mask", "Read the current opacity texture again"),
        ("NEW_GROUP", "New Group", "Create a separate group from only the selected islands"),
        ("CUT", "Cut", "Click to draw the cut. Press C to close the path and Enter to apply"),
    ), options={'SKIP_SAVE'})

    @classmethod
    def description(cls, _context, properties):
        return {
            "TOOL": "Edit decal groups. Drag a box on the atlas or Shift-click a second decal to enter automatically",
            "BOX": "Drag to replace the selection. Hold Shift to add or Ctrl to remove",
            "GROUP": "Add to the group of the largest selected grouped island. Shift-click to choose another group",
            "NEW_GROUP": "Create a separate group from only the selected islands",
            "CUT": "Click to draw the cut. Press C to close the path and Enter to apply",
            "SEPARATE": "Detach the selected islands or split the active group",
            "DELETE": "Remove the groups containing selected islands, or the active group",
            "AUTO": "Return these opacity islands to automatic grouping",
            "UNDO": "Undo the last manual group or pivot edit",
            "REFRESH": "Read the current opacity texture again",
        }.get(properties.action, "")

    def execute(self, context):
        state = session_for(context)
        if state is None:
            return {'CANCELLED'}
        if self.action == "REFRESH":
            state.read_again = True
            state.request_update()
        elif self.action == "TOOL":
            state.toggle_group_tool()
        elif self.action == "BOX":
            state.arm_box()
        elif self.action == "CUT":
            state.toggle_cut()
        else:
            state.edit_group(self.action)
        return {'FINISHED'}


class BAM_DECALIT_OT_atlas_pivot(bpy.types.Operator):
    bl_idname = "bam_decalit.atlas_pivot"
    bl_label = "Set Decal Pivot"

    mode: bpy.props.EnumProperty(items=PIVOT_ITEMS, options={'SKIP_SAVE'})

    def execute(self, context):
        state = session_for(context)
        if state is None or state.cut_path is not None or state.active_group not in state.footprints_by_id:
            return {'CANCELLED'}
        if self.mode == "PICK":
            state.tool = "PIVOT"
            state.cursor_uv = None
            state.settings.preview = True
        else:
            state.set_pivot(self.mode)
        state.redraw()
        return {'FINISHED'}


class BAM_DECALIT_OT_atlas_create(bpy.types.Operator):
    bl_idname = "bam_decalit.atlas_create"
    bl_label = "Create Decals"
    bl_description = "Create individual decal meshes from the visible preview"
    bl_options = {'UNDO'}

    add_to_library: bpy.props.BoolProperty(default=False, options={'SKIP_SAVE'})
    new_collection: bpy.props.BoolProperty(name="New Collection", default=False, options={'SKIP_SAVE'})
    collection_name: bpy.props.StringProperty(name="Collection Name", options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        state = session_for(context)
        return bool(state and state.due is None and state.footprints and state.cut_path is None)

    @classmethod
    def description(cls, _context, properties):
        if properties.add_to_library and properties.new_collection:
            return "Create the decals and save them in a new library collection named after the atlas"
        if properties.add_to_library:
            return "Create the decals and add them to the selected library collection or the current scene list"
        return cls.bl_description

    def execute(self, context):
        state = session_for(context)
        try:
            if self.add_to_library:
                new_name = (self.collection_name.strip() or state.settings.source.name) if self.new_collection else ""
                destination = atlas.library_destination(context, new_name)
            objects = atlas.create_objects(
                context, state.settings.source, state.plane, state.footprints, state.current_pivots,
            )
        except (OSError, RuntimeError, ValueError) as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        _close()
        if self.add_to_library:
            try:
                atlas.add_objects_to_library(context, objects, destination, self.new_collection)
            except (OSError, RuntimeError, ValueError) as error:
                self.report({'WARNING'}, f"Created {len(objects)} decals. Library: {error}")
                return {'FINISHED'}
        if self.add_to_library:
            label = library.SCENE_COLLECTION_LABEL if destination == library.SAVED_COLLECTION_SCENE else destination
            self.report({'INFO'}, f"Created {len(objects)} decals and added them to {label}")
        else:
            self.report({'INFO'}, f"Created {len(objects)} decals")
        return {'FINISHED'}


_CLASSES = (
    BAM_DECALIT_PG_atlas_settings,
    BAM_DECALIT_OT_atlas_start,
    BAM_DECALIT_OT_atlas_edit,
    BAM_DECALIT_OT_atlas_pivot,
    BAM_DECALIT_OT_atlas_create,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.bam_atlas_settings = bpy.props.PointerProperty(type=BAM_DECALIT_PG_atlas_settings)
    bpy.app.handlers.load_pre.append(_clear_on_load)
    bpy.app.handlers.undo_pre.append(_clear_on_load)


def unregister():
    _close()
    if bpy.app.timers.is_registered(_update_timer):
        bpy.app.timers.unregister(_update_timer)
    bpy.app.handlers.undo_pre.remove(_clear_on_load)
    bpy.app.handlers.load_pre.remove(_clear_on_load)
    # Release transient image/object references while Blender can still trace
    # their RNA types. The editable settings on the source atlas stay intact.
    wm = bpy.context.window_manager
    if wm is not None:
        wm.property_unset("bam_atlas_settings")
    del bpy.types.WindowManager.bam_atlas_settings
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
