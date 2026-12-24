"""Build planar decal footprints from a sampled opacity mask."""

from collections import deque
from dataclasses import dataclass, replace
from math import ceil

import numpy as np
from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt

from .BAM_atlas_contour import _inside_edges, _sample_edge_interiors, opacity_contours


ANALYSIS_SIZE = 512


@dataclass
class Mask:
    opacity: np.ndarray
    labels: np.ndarray
    coverage: np.ndarray
    island_count: int
    cell_uv: tuple[float, float]
    cuts: np.ndarray | None = None

    def point_uv(self, x, y):
        height, width = self.labels.shape
        return _sample_axis_uv(x, width, self.cell_uv[0]), _sample_axis_uv(y, height, self.cell_uv[1])

    def point_cell(self, uv):
        height, width = self.labels.shape
        return min(width - 1, int(uv[0] / self.cell_uv[0])), min(height - 1, int(uv[1] / self.cell_uv[1]))


def _sample_axis_uv(position, count, cell_size):
    last = count - 1
    if position > last and count * cell_size > 1.0:
        # The last cell can contain only part of the normal pixel stride.
        start = last * cell_size
        return start + (position - last) * (1.0 - start)
    return min(1.0, position * cell_size)


@dataclass
class Footprint:
    group: int
    vertices: tuple
    faces: tuple
    edges: tuple
    outline: tuple
    connected: bool = True
    bridge_cells: tuple[int, ...] = ()
    exact_cut: bool = False

    def bounds(self):
        u, v = zip(*self.vertices)
        return min(u), min(v), max(u), max(v)


class _Components:
    def __init__(self):
        self.parents = [0]

    def new(self):
        self.parents.append(len(self.parents))
        return len(self.parents) - 1

    def root(self, value):
        parent = self.parents[value]
        while parent != value:
            self.parents[value] = self.parents[parent]
            value, parent = parent, self.parents[parent]
        return parent

    def join(self, first, second):
        first, second = sorted((self.root(first), self.root(second)))
        self.parents[second] = first

    def dense_ids(self):
        return np.unique([self.root(i) for i in range(len(self.parents))], return_inverse=True)[1]


def _pool_cells(array, step, fill):
    height, width = array.shape
    padded = np.pad(
        array, ((0, -height % step), (0, -width % step)), constant_values=fill,
    )
    return padded.reshape(ceil(height / step), step, ceil(width / step), step)


def sample_opacity(opacity):
    """Max sampling keeps thin features that averaging could erase."""
    step = max(1, ceil(max(opacity.shape) / ANALYSIS_SIZE))
    if step == 1:
        return opacity
    cells = _pool_cells(opacity, step, 0)
    return cells.max(axis=(1, 3))


def _runs(row):
    changes = np.flatnonzero(np.diff(row, prepend=False, append=False))
    return zip(changes[::2].tolist(), changes[1::2].tolist())


def _label_islands(binary):
    components = _Components()
    labels = np.zeros(binary.shape, dtype=np.int32)
    previous = []
    for y, row in enumerate(binary):
        current = []
        cursor = 0
        for start, end in _runs(row):
            label = components.new()
            while cursor < len(previous) and previous[cursor][1] <= start:
                cursor += 1
            for i in range(cursor, len(previous)):
                old_start, _, old_label = previous[i]
                if old_start >= end:
                    break
                components.join(label, old_label)
            current.append((start, end, label))
            labels[y, start:end] = label
        previous = current
    dense = components.dense_ids().astype(np.int32)
    return dense[labels], int(dense.max())


def _grow(labels, steps, allowed=None):
    """Spread owners into four-neighbour cells and record first arrival."""
    owners = labels.copy()
    distance = np.full(labels.shape, -1, dtype=np.int16)
    distance[owners != 0] = 0
    for step in range(1, steps + 1):
        padded = np.pad(owners, 1)
        empty = owners == 0
        if allowed is not None:
            empty &= allowed
        before = empty.copy()
        for neighbours in (padded[1:-1, :-2], padded[1:-1, 2:], padded[:-2, 1:-1], padded[2:, 1:-1]):
            take = empty & (neighbours != 0)
            owners[take] = neighbours[take]
            empty[take] = False
        filled = before & ~empty
        if not np.any(filled):
            break
        distance[filled] = step
    return owners, distance


def analyze(opacity, threshold, image_size=None, *, previous=None, protected=()):
    core = opacity >= threshold
    falloff = opacity >= min(0.025, threshold)
    cuts = previous.cuts if previous is not None else None
    if cuts is not None:
        core &= ~cuts
        falloff &= ~cuts
    if protected:
        lookup = np.zeros(previous.island_count + 1, dtype=np.int32)
        lookup[sorted(protected)] = np.arange(1, len(protected) + 1)
        pinned = lookup[previous.coverage]
        free = pinned == 0
        core &= free
        falloff &= free
    labels, count = _label_islands(core)
    # Preserve near-edge falloff while keeping the core islands independently selectable.
    coverage, _ = _grow(labels, 3, falloff)
    if protected:
        pinned_core = lookup[previous.labels]
        labels[pinned_core != 0] = count + pinned_core[pinned_core != 0]
        coverage[~free] = count + pinned[~free]
        count += len(protected)
    width, height = image_size or (labels.shape[1], labels.shape[0])
    cell_size = max(1, ceil(max(width, height) / ANALYSIS_SIZE)) if image_size else 1
    return Mask(opacity, labels, coverage, count, (cell_size / width, cell_size / height), cuts)


def group_ids(mask, gap, overrides):
    """Compute automatic groups, then apply explicit island memberships."""
    components = _Components()
    components.parents = list(range(mask.island_count + 1))
    if gap > 0 and mask.island_count > 1:
        gap_cells = round(gap * max(mask.labels.shape))
        # A moved island can link other islands in the original automatic
        # group. Keep their shared identity when applying that move.
        owners, distances = _grow(mask.labels, ceil(gap_cells / 2), None if mask.cuts is None else ~mask.cuts)
        for axis in (0, 1):
            labels = owners if axis == 0 else owners.T
            distance = distances if axis == 0 else distances.T
            left, right = labels[:-1], labels[1:]
            collision = (
                (left != right) & (left != 0) & (right != 0)
                & (distance[:-1] + distance[1:] <= gap_cells)
            )
            pairs = np.column_stack((left[collision], right[collision]))
            for first, second in np.unique(np.sort(pairs, axis=1), axis=0):
                components.join(int(first), int(second))
    groups = np.array([components.root(i) for i in range(mask.island_count + 1)], dtype=np.int32)
    reserved = {group for group in overrides.values() if group > 0}
    if reserved:
        # The same automatic root may still own unedited islands after a
        # threshold or gap change. Do not attach them to an explicit group.
        collisions = np.isin(groups, sorted(reserved))
        groups[collisions] += max(mask.island_count, max(reserved))
    for island, group in overrides.items():
        groups[island] = group
    return groups


def _straight_bridge(first, last, blocked):
    """Rasterize a short diagonal connector with a four-connected path."""
    count = max(abs(first[0] - last[0]), abs(first[1] - last[1])) + 1
    chain = [tuple(point) for point in np.rint(np.linspace(first, last, count)).astype(int)]
    if any(blocked[y, x] for y, x in chain):
        return None
    path = [chain[0]]
    for (y0, x0), (y1, x1) in zip(chain, chain[1:]):
        if y0 != y1 and x0 != x1:
            if not blocked[y0, x1]:
                path.append((y0, x1))
            elif not blocked[y1, x0]:
                path.append((y1, x0))
            else:
                return None
        path.append((y1, x1))
    return path


def _bridge_group(mask, blocked):
    """Join explicit group islands through clear atlas pixels."""
    labels, count = _label_islands(mask)
    if count <= 1:
        return mask, True
    blocked = np.pad(blocked, 1, constant_values=True)
    stride = blocked.shape[1]
    owners = np.pad(labels, 1).ravel()
    wall = blocked.ravel()
    parent = np.full(len(owners), -1, dtype=np.int32)
    occupied = owners != 0
    seeds = np.zeros_like(occupied)
    steps = (-1, 1, -stride, stride)
    for offset in steps:
        seeds |= np.roll(~occupied & ~wall, offset)
    queue = deque(np.flatnonzero(seeds & occupied).tolist())
    parts = _Components()
    parts.parents = list(range(count + 1))
    connected = count
    route = np.zeros_like(blocked)
    while queue and connected > 1:
        a = queue.popleft()
        owner = int(owners[a])
        for step in steps:
            b = a + step
            if wall[b]:
                continue
            other = int(owners[b])
            if not other:
                owners[b], parent[b] = owner, a
                queue.append(b)
                continue
            if other == owner or parts.root(owner) == parts.root(other):
                continue
            parts.join(owner, other)
            connected -= 1
            paths = []
            for endpoint in (a, b):
                path = [endpoint]
                while parent[path[-1]] != -1:
                    path.append(int(parent[path[-1]]))
                paths.append(path)
            bridge = _straight_bridge(
                divmod(paths[0][-1], stride), divmod(paths[1][-1], stride), blocked,
            )
            if bridge is None:
                bridge = [divmod(index, stride) for path in paths for index in path]
            for y, x in bridge:
                route[y, x] = True
    # A one-cell shoulder keeps the connector intact after simplification.
    wider = route.copy()
    wider[1:] |= route[:-1]
    wider[:-1] |= route[1:]
    wider[:, 1:] |= route[:, :-1]
    wider[:, :-1] |= route[:, 1:]
    return mask | (wider & ~blocked)[1:-1, 1:-1], connected == 1


def _triangulate_contours(contours, *, hole_area=0.0, blocked=None):
    vertices, boundaries = [], []
    for contour in contours:
        start = len(vertices)
        area = np.sum(contour[:, 0] * np.roll(contour[:, 1], -1)
                      - contour[:, 1] * np.roll(contour[:, 0], -1))
        if area < 0:
            contour = contour[::-1]
        vertices.extend(Vector(point) for point in contour)
        boundaries.append(tuple(range(start, len(vertices))))
    points, _edges, faces, _vert_ids, _edge_ids, face_ids = delaunay_2d_cdt(
        vertices, [], boundaries, 0, 1e-6, True,
    )
    # The CDT reports all input contours covering each triangle. Even depth is
    # outside the decal or inside a hole.
    inside = [face for face, origins in zip(faces, face_ids) if len(origins) % 2]
    if hole_area:
        outside = [face for face, origins in zip(faces, face_ids) if len(origins) % 2 == 0]
        fill = list(_small_hole_faces(points, inside, outside, hole_area, blocked))
        if fill:
            return _triangulate_outline(points, inside + fill)
    return points, inside


def _edge_counts(faces):
    edges = {}
    for a, b, c in faces:
        for edge in ((a, b), (b, c), (c, a)):
            key = tuple(sorted(edge))
            edges[key] = edges.get(key, 0) + 1
    return edges


def _triangulate_outline(points, faces):
    # Drop both the boundary loops of filled holes and the vertices they used.
    outline = [edge for edge, count in _edge_counts(faces).items() if count == 1]
    used = sorted({vertex for edge in outline for vertex in edge})
    remap = {vertex: index for index, vertex in enumerate(used)}
    boundary = [points[index] for index in used]
    edges = [(remap[a], remap[b]) for a, b in outline]
    vertices, _, triangles, *_ = delaunay_2d_cdt(boundary, edges, [], 1, 1.e-6, False)
    if not triangles:
        return points, faces
    centers = np.asarray(vertices)[np.asarray(triangles)].mean(axis=1)
    inside = _inside_edges(centers[:, 0], centers[:, 1], np.asarray(boundary)[edges])
    return vertices, [face for face, keep in zip(triangles, inside) if keep]


def _face_components(faces, barriers=()):
    parts = _Components()
    parts.parents = list(range(len(faces)))
    edge_owners = {}
    for index, (a, b, c) in enumerate(faces):
        for edge in ((a, b), (b, c), (c, a)):
            edge = tuple(sorted(edge))
            if edge in barriers:
                continue
            previous = edge_owners.setdefault(edge, index)
            if previous != index:
                parts.join(previous, index)
    return parts


def _faces_connected(faces):
    parts = _face_components(faces)
    return len(faces) > 0 and all(parts.root(index) == 0 for index in range(len(faces)))


def _face_areas(points, faces):
    a, b, c = points[np.asarray(faces)].transpose(1, 0, 2)
    ab, ac = b - a, c - a
    return np.abs(ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0]) * .5


def _hole_covers_blocked_area(points, boundary, blocked):
    if blocked is None:
        return False
    edges = points[np.asarray(boundary)]
    low = np.maximum(0, np.floor(edges.min(axis=(0, 1))).astype(int))
    high = np.ceil(edges.max(axis=(0, 1))).astype(int)
    local = blocked[low[1]:high[1], low[0]:high[0]]
    if not local.any():
        return False
    covered = _sample_edge_interiors(edges[:, 0] - low, edges[:, 1] - low, local.shape)
    return bool(np.any(local & covered))


def _small_hole_faces(points, inside, outside, hole_area, blocked):
    if not outside:
        return
    points = np.asarray(points)
    solid_edges = _edge_counts(inside)
    components = _face_components(outside)
    areas = _face_areas(points, outside)
    islands = {}
    for index in range(len(outside)):
        islands.setdefault(components.root(index), []).append(index)
    for indices in islands.values():
        if float(areas[indices].sum()) >= hole_area:
            continue
        faces = [outside[index] for index in indices]
        boundary = [edge for edge, count in _edge_counts(faces).items() if count == 1]
        # An exterior gap has at least one edge on the convex hull of the CDT.
        if all(edge in solid_edges for edge in boundary) and not _hole_covers_blocked_area(points, boundary, blocked):
            yield from faces


def _compact_footprint(part, vertices, faces):
    used = sorted({vertex for face in faces for vertex in face})
    remap = {vertex: index for index, vertex in enumerate(used)}
    mapped_faces = tuple(tuple(remap[vertex] for vertex in face) for face in faces)
    edges = _edge_counts(mapped_faces)
    return replace(part, vertices=tuple(vertices[index] for index in used), faces=mapped_faces,
                   edges=tuple(edges), outline=tuple(edge for edge, count in edges.items() if count == 1))


def filter_fragments(part, relative_area, maximum_area):
    """Keep the main shell and detached shells above the area threshold."""
    components = _face_components(part.faces)
    roots = [components.root(index) for index in range(len(part.faces))]
    if len(set(roots)) <= 1:
        return part
    areas = np.bincount(roots, weights=_face_areas(np.asarray(part.vertices), part.faces))
    cutoff = min(areas.max() * relative_area, maximum_area)
    faces = [face for face, root in zip(part.faces, roots) if areas[root] >= cutoff]
    return part if len(faces) == len(part.faces) else _compact_footprint(part, part.vertices, faces)


def build_footprints(mask, groups, detail, manual_groups=(), *, excluded=(), pinned=None, bridge_limits=None):
    """Triangulate the same contours used for preview and final geometry."""
    owners = groups[mask.coverage]
    cores = groups[mask.labels]
    height, width = owners.shape
    ys, xs = np.nonzero(owners)
    if not len(xs):
        return []
    values, indices = np.unique(owners[ys, xs], return_inverse=True)
    x_min, x_max = np.full(len(values), width), np.zeros(len(values), dtype=int)
    y_min, y_max = np.full(len(values), height), np.zeros(len(values), dtype=int)
    np.minimum.at(x_min, indices, xs)
    np.maximum.at(x_max, indices, xs)
    np.minimum.at(y_min, indices, ys)
    np.maximum.at(y_max, indices, ys)
    resolution = max(width, height) / ANALYSIS_SIZE
    simplification = 1.0 - min(1.0, max(0.0, detail))
    coarse = max(0.0, 1.0 - 4.0 * detail)
    extra_simplification = min(2.0, max(0.0, -1.0 - detail))
    tolerance = .27 / max(1.0, detail) ** 2 + (5.6 * simplification ** 1.55 + 12.0 * coarse) * resolution
    close_radius = round((5 * simplification + 2 * extra_simplification) * resolution)
    hole_area = (4 + 12 * simplification + 128 * max(0.0, -detail)) * resolution ** 2
    # A wider transparent border lets neighboring meshes overlap and gives
    # simplified edges room to clear their own opaque pixels.
    extra_border = round((2 * min(1.0, coarse) + 2 * extra_simplification) * resolution)
    margin = close_radius + extra_border + 3
    footprints = []
    bridge_limits = bridge_limits or {}
    for i, group in enumerate(values):
        if group in excluded:
            continue
        if pinned and group in pinned:
            footprints.append(pinned[group])
            continue
        limit = bridge_limits.get(group)
        bridge = (group < 0 or group in manual_groups) and (limit is None or bool(limit))
        padding = margin + 6 if bridge else margin
        xmin, ymin, xmax, ymax = x_min[i], y_min[i], x_max[i], y_max[i]
        if bridge and limit is not None:
            route_y, route_x = np.divmod(limit, width)
            xmin, ymin = min(xmin, route_x.min()), min(ymin, route_y.min())
            xmax, ymax = max(xmax, route_x.max()), max(ymax, route_y.max())
        x0, y0 = max(0, xmin - padding), max(0, ymin - padding)
        region = np.s_[y0:ymax + padding + 1, x0:xmax + padding + 1]
        local = owners[region]
        own = local == group
        blocked = (local != 0) & ~own
        if mask.cuts is not None:
            blocked |= mask.cuts[region]
        required = cores[region] == group
        connected = True
        bridge_cells = ()
        if bridge:
            route_blocked = blocked
            if limit is not None:
                allowed = np.zeros_like(own)
                allowed[route_y - y0, route_x - x0] = True
                route_blocked = blocked | (~allowed & ~own)
            joined, connected = _bridge_group(own, route_blocked)
            if limit is None and not connected and local.shape != owners.shape:
                # A nearby group may block the short route around this crop.
                blocked_full = (owners != 0) & (owners != group)
                if mask.cuts is not None:
                    blocked_full |= mask.cuts
                joined_full, connected = _bridge_group(owners == group, blocked_full)
                if connected:
                    x0, y0 = 0, 0
                    own = owners == group
                    blocked = blocked_full
                    required = cores == group
                    joined = joined_full
            added = joined & ~own
            required |= added
            ys, xs = np.nonzero(added)
            bridge_cells = tuple(((ys + y0) * width + xs + x0).tolist())
            own = joined
        contours = opacity_contours(own, blocked, tolerance, close_radius, required=required, extra_border=extra_border)
        if not contours:
            continue
        points, faces = _triangulate_contours(contours, hole_area=hole_area, blocked=blocked)
        if bridge and connected and not _faces_connected(faces):
            # A generous simplification can pinch a narrow bridge into
            # touching shells. Keep the traced boundary for that group.
            contours = opacity_contours(own, blocked, .15, close_radius, required=required, extra_border=extra_border)
            points, faces = _triangulate_contours(contours, hole_area=hole_area, blocked=blocked)
            connected = _faces_connected(faces)
        if not faces:
            continue
        vertices = [mask.point_uv(x0 + x, y0 + y) for x, y in points]
        part = Footprint(int(group), (), (), (), (), connected, bridge_cells)
        footprints.append(_compact_footprint(part, vertices, faces))
    return footprints
