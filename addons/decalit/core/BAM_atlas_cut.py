"""Split atlas islands along an authored cut in UV space."""

from collections import Counter
from dataclasses import dataclass

import numpy as np
from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt

from .BAM_atlas_contour import _inside_edges, _sample_edge_interiors, _sweeps_samples
from .BAM_atlas_mesh import Footprint, Mask, _face_components, _faces_connected


@dataclass
class CutResult:
    mask: Mask
    islands: dict[int, tuple[int, ...]]
    groups: dict[int, tuple[tuple[int, ...], ...]]
    footprints: dict[int, tuple[Footprint, ...]]


_CORNER_SNAP_CELLS = 3.0


def _cut_cells(mask, path):
    height, width = mask.labels.shape
    cells = np.zeros((height, width), dtype=bool)
    points = np.asarray(path) / mask.cell_uv
    for a, b in zip(points, points[1:]):
        dx, dy = b - a
        length_squared = dx * dx + dy * dy
        if not length_squared:
            continue
        left, bottom = np.maximum(np.floor(np.minimum(a, b) - 1).astype(int), 0)
        right, top = np.minimum(np.ceil(np.maximum(a, b) + 1).astype(int), (width, height))
        if right <= left or top <= bottom:
            continue
        u = np.arange(left, right)[None, :] + .5 - a[0]
        v = np.arange(bottom, top)[:, None] + .5 - a[1]
        t = np.clip((u * dx + v * dy) / length_squared, 0, 1)
        cells[bottom:top, left:right] |= (u - t * dx) ** 2 + (v - t * dy) ** 2 <= .51
    return cells


def _inside_path(x, y, path):
    return _inside_edges(x, y, zip(path, path[1:]))


def _edges(faces):
    return Counter(tuple(sorted((a, b))) for face in faces for a, b in zip(face, (*face[1:], face[0])))


def _sample_faces(vertices, faces, shape):
    boundary = [edge for edge, count in _edges(faces).items() if count == 1]
    if not boundary:
        return np.zeros(shape, dtype=bool)
    edges = vertices[np.asarray(boundary)]
    return _sample_edge_interiors(edges[:, 0], edges[:, 1], shape)


def _open_parts(faces, seams, count_material):
    """Keep the largest material part as the original component."""
    separated = _face_components(faces, seams)
    pieces = {}
    for index, face in enumerate(faces):
        pieces.setdefault(separated.root(index), []).append(face)
    if len(pieces) < 2:
        return None
    ranked = sorted(((count_material(piece), index, piece) for index, piece in pieces.items()), reverse=True)
    with_material = [piece for count, _index, piece in ranked if count]
    return with_material if len(with_material) >= 2 else None


def _cross(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def _on_straight_segment(a, point, b):
    direction, offset = b - a, point - a
    length_squared = direction @ direction
    return (0 < offset @ direction < length_squared
            and abs(_cross(direction, offset)) <= 1.e-4 * np.sqrt(length_squared))


def _straight_path(path, cell_uv):
    cells = np.asarray(path) / cell_uv
    indices = []
    for index, point in enumerate(cells):
        if indices and np.array_equal(cells[indices[-1]], point):
            continue
        while len(indices) >= 2 and _on_straight_segment(cells[indices[-2]], cells[indices[-1]], point):
            indices.pop()
        indices.append(index)
    return tuple(tuple(path[index]) for index in indices)


def _outline_edges(vertices, faces):
    links = {}
    for (a, b), count in _edges(faces).items():
        if count == 1:
            links.setdefault(a, set()).add(b)
            links.setdefault(b, set()).add(a)
    for vertex in sorted(links):
        neighbours = links[vertex]
        if len(neighbours) != 2:
            continue
        a, b = sorted(neighbours)
        if b in links[a]:
            continue
        if _on_straight_segment(vertices[a], vertices[vertex], vertices[b]):
            links[a].remove(vertex)
            links[b].remove(vertex)
            links[a].add(b)
            links[b].add(a)
            neighbours.clear()
    return [(a, b) for a in sorted(links) for b in sorted(links[a]) if a < b]


def _snap_cut_corners(vertices, edges, path, protected, origin):
    """Bring a nearby contour corner to the knife intersection, leaving the knife exact."""
    starts = vertices[edges[:, 0]]
    directions = vertices[edges[:, 1]] - starts
    shortest = np.full(len(vertices), np.inf)
    lengths = np.linalg.norm(directions, axis=1)
    np.minimum.at(shortest, edges.ravel(), np.repeat(lengths, 2))
    limit = np.minimum(_CORNER_SNAP_CELLS, shortest * .25)
    limit[np.bincount(edges.ravel(), minlength=len(vertices)) != 2] = 0

    snaps = {}
    ambiguous = set()
    for a, b in zip(path, path[1:]):
        direction = b - a
        det = _cross(directions, direction)
        offset = a - starts
        with np.errstate(divide="ignore", invalid="ignore"):
            along_edge = _cross(offset, direction) / det
            along_cut = _cross(offset, directions) / det
        crossings = np.flatnonzero((along_edge >= 0) & (along_edge <= 1) & (along_cut >= 0) & (along_cut <= 1))
        for index in crossings:
            t = along_edge[index]
            vertex = edges[index, int(t > .5)]
            distance = min(t, 1 - t) * lengths[index]
            if distance <= limit[vertex]:
                intersection = a + along_cut[index] * direction
                previous = snaps.setdefault(vertex, intersection)
                if np.linalg.norm(previous - intersection) > 1.e-4:
                    ambiguous.add(vertex)
    for vertex, intersection in snaps.items():
        corner = vertices[vertex]
        distance = np.linalg.norm(intersection - corner)
        if vertex in ambiguous or distance <= 1.e-4:
            continue
        incident = np.any(edges == vertex, axis=1)
        neighbours = edges[incident]
        neighbours = neighbours[neighbours != vertex]
        # Constrain motion near other boundary segments, including narrow holes.
        offsets = corner - vertices[edges[~incident, 0]]
        segments = vertices[edges[~incident, 1]] - vertices[edges[~incident, 0]]
        squared_lengths = np.einsum("ij,ij->i", segments, segments)
        factors = np.clip(np.einsum("ij,ij->i", offsets, segments) / np.maximum(squared_lengths, 1.e-12), 0, 1)
        clearance = np.linalg.norm(offsets - factors[:, None] * segments, axis=1)
        if np.any(clearance < 2 * distance):
            continue
        if any(_sweeps_samples(np.array([vertices[other], corner, intersection]) - origin, protected)
               for other in neighbours):
            continue
        vertices[vertex] = intersection


def _triangulate_cut(cells, faces, path, cell_uv, protected, origin):
    edges = _outline_edges(cells, faces)
    if not edges:
        return (), (), set()
    used = sorted({index for edge in edges for index in edge})
    remap = {index: local for local, index in enumerate(used)}
    edges = np.array([(remap[a], remap[b]) for a, b in edges])
    boundary = cells[used]
    _snap_cut_corners(boundary, edges, np.asarray(path) / cell_uv, protected, origin)
    outline = boundary * cell_uv
    start = len(outline)
    knife = [(start + i, start + i + 1) for i, (a, b) in enumerate(zip(path, path[1:])) if a != b]
    if not knife:
        return (), (), set()
    points, output_edges, faces, _, edge_ids, _ = delaunay_2d_cdt(
        [Vector(point) for point in (*outline, *path)], [*knife, *(tuple(edge) for edge in edges)],
        [], 0, 1.e-7, True,
    )
    uv = np.asarray(points)
    triangles = np.asarray(faces, dtype=np.int32)
    if not len(triangles):
        return (), (), set()
    means = uv[triangles].mean(axis=1)
    inside = _inside_edges(means[:, 0], means[:, 1], outline[edges])
    kept = [tuple(face) for face in triangles[inside]]
    seams = {tuple(sorted(edge)) for edge, ids in zip(output_edges, edge_ids) if any(i < len(knife) for i in ids)}
    return points, kept, seams


def _piece_footprint(group, points, faces, bridge_cells):
    used = sorted({index for face in faces for index in face})
    remap = {index: local for local, index in enumerate(used)}
    triangles = tuple(tuple(remap[index] for index in face) for face in faces)
    edges = _edges(triangles)
    outline = tuple(edge for edge, count in edges.items() if count == 1)
    return Footprint(group, tuple(tuple(points[index]) for index in used), triangles, tuple(edges), outline,
                     _faces_connected(triangles), bridge_cells, exact_cut=True)


def _split_footprint(mask, footprint, path, closed, cores, owners, cut):
    """Remesh the affected parts from their outlines and the authored seam."""
    vertices = np.asarray(footprint.vertices) / mask.cell_uv
    height, width = mask.labels.shape
    left, bottom = np.maximum(np.floor(vertices.min(axis=0)).astype(int), 0)
    right, top = np.minimum(np.ceil(vertices.max(axis=0)).astype(int), (width, height))
    region = np.s_[bottom:top, left:right]
    if not closed and not cut[region].any():
        return None

    local_cut = cut[region]
    core = (cores[region] == footprint.group) & ~local_cut
    protected = (cores[region] != 0) | ((owners[region] != 0) & (owners[region] != footprint.group))
    if mask.cuts is not None:
        protected |= mask.cuts[region]
    points = list(footprint.vertices)
    retained, added, enclosed = [], [], []
    originals = _face_components(footprint.faces)
    components = {}
    for index, face in enumerate(footprint.faces):
        components.setdefault(originals.root(index), []).append(face)

    path_min, path_max = np.min(path, axis=0), np.max(path, axis=0)
    uv = np.asarray(footprint.vertices)
    for faces in components.values():
        bounds = uv[np.asarray(faces).ravel()]
        if np.any(bounds.max(axis=0) < path_min) or np.any(bounds.min(axis=0) > path_max):
            retained.extend(faces)
            continue
        fresh, triangles, seams = _triangulate_cut(vertices, faces, path, mask.cell_uv, protected, (left, bottom))
        if not triangles:
            retained.extend(faces)
            continue
        uv_points = np.asarray(fresh)
        if closed:
            means = uv_points[np.asarray(triangles)].mean(axis=1)
            inside = _inside_path(means[:, 0], means[:, 1], path)
            if inside.all():
                enclosed.extend(faces)
                continue
            if not inside.any():
                retained.extend(faces)
                continue
            parts = ([face for face, flag in zip(triangles, inside) if not flag],
                     [face for face, flag in zip(triangles, inside) if flag])
        else:
            local_points = uv_points / mask.cell_uv - (left, bottom)

            def count_material(piece):
                return np.count_nonzero(core & _sample_faces(local_points, piece, core.shape))

            parts = _open_parts(triangles, seams, count_material) if seams else None
            if parts is None:
                retained.extend(faces)
                continue

        offset = len(points)
        points.extend(fresh)
        parts = [[tuple(index + offset for index in face) for face in part] for part in parts]
        retained.extend(parts[0])
        if closed:
            enclosed.extend(parts[1])
        else:
            added.extend(parts[1:])

    if closed:
        added = [enclosed] if enclosed else []
    if not retained or not added:
        return None
    pieces = (retained, *added)

    roles = np.full(core.shape, -1, dtype=np.int32)
    exact_pieces = []
    local_points = np.asarray(points) / mask.cell_uv - (left, bottom)
    for role, faces in enumerate(pieces):
        territory = _sample_faces(local_points, faces, core.shape) & ~local_cut
        if not np.any(core & territory):
            return None
        roles[territory] = role
        bridge_cells = tuple(
            cell for cell in footprint.bridge_cells
            if (bottom <= cell // width < top and left <= cell % width < right
                and territory[cell // width - bottom, cell % width - left])
        )
        exact_pieces.append(_piece_footprint(footprint.group, points, faces, bridge_cells))
    return region, roles, tuple(exact_pieces)


def split_groups(mask, groups, footprints, path):
    """Split crossed components, or extract the enclosed portion of a group."""
    path = _straight_path(path, mask.cell_uv) if len(path) >= 2 else ()
    if len(path) < 2:
        return None
    cut = _cut_cells(mask, path)
    owners = groups[mask.coverage]
    cores = groups[mask.labels]
    closed = len(path) >= 4 and path[0] == path[-1]
    if not closed:
        touched = footprints.keys()
    else:
        height, width = mask.labels.shape
        x = (np.arange(width)[None, :] + .5) * mask.cell_uv[0]
        y = (np.arange(height)[:, None] + .5) * mask.cell_uv[1]
        interior = _inside_path(x, y, path)
        material = (cores != 0) & ~cut
        touched = set(np.unique(cores[material & interior])) & set(np.unique(cores[material & ~interior]))
    if not touched:
        return None

    labels = mask.labels.copy()
    coverage = mask.coverage.copy()
    splits, moved, exact_footprints = {}, {}, {}
    next_island = mask.island_count + 1
    barriers = cut & (owners == 0)
    for group in sorted(touched & footprints.keys()):
        exact = _split_footprint(mask, footprints[group], path, closed, cores, owners, cut)
        if exact is None:
            continue
        region, roles, pieces = exact
        count = len(pieces)
        old_core = mask.labels[region]
        old_coverage = mask.coverage[region]
        local_owners = owners[region] == group
        core = cores[region] == group
        local_cut = cut[region]
        valid = core & (roles >= 0)
        keys = np.unique(old_core[valid] * count + roles[valid])
        lookup = np.zeros((mask.island_count + 1, count), dtype=np.int32)
        members = [[] for _ in range(count)]
        for old_island, role in zip(*np.divmod(keys, count)):
            fragments = moved.setdefault(int(old_island), [])
            island = int(old_island) if not fragments else next_island
            if fragments:
                next_island += 1
            fragments.append(island)
            lookup[old_island, role] = island
            members[role].append(island)

        labels[region][core] = 0
        labels[region][valid] = lookup[old_core[valid], roles[valid]]
        coverage[region][local_owners] = 0
        keep = local_owners & (roles >= 0)
        coverage[region][keep] = lookup[old_coverage[keep], roles[keep]]
        for old_island in np.unique(old_core[core]):
            moved.setdefault(int(old_island), [])
        barriers[region] |= local_cut & local_owners
        splits[int(group)] = members
        exact_footprints[int(group)] = pieces
    if not splits:
        return None

    if mask.cuts is not None:
        barriers |= mask.cuts
    present = np.unique(labels)
    present = present[present != 0]
    remap = np.zeros(next_island, dtype=np.int32)
    remap[present] = np.arange(1, len(present) + 1)
    return CutResult(
        Mask(mask.opacity, remap[labels], remap[coverage], len(present), mask.cell_uv, barriers),
        {old: tuple(int(remap[item]) for item in moved.get(old, (old,)))
         for old in range(1, mask.island_count + 1)},
        {group: tuple(tuple(int(remap[item]) for item in part) for part in members)
         for group, members in splits.items()},
        exact_footprints,
    )
