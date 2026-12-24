"""Develop connected surface triangles into the decal's tangent plane."""

from collections import defaultdict, deque

import numpy as np
from mathutils import Vector
from mathutils.geometry import closest_point_on_tri


def _face_neighbours(faces):
    neighbours = [[] for _ in faces]
    shared = defaultdict(list)
    for index, (a, b, c) in enumerate(faces):
        for edge in ((a, b), (b, c), (c, a)):
            shared[tuple(sorted(edge))].append(index)
    for incident in shared.values():
        if len(incident) == 2:
            a, b = incident
            neighbours[a].append(b)
            neighbours[b].append(a)
    return neighbours


def _transport_frames(points, faces, normals, neighbours):
    origin = Vector((0., 0., 0.))
    rotation_axis = Vector((0., 0., 1.))
    axis_u, axis_v = Vector((1., 0., 0.)), Vector((0., 1., 0.))
    remaining = set(range(len(faces)))
    guides = [closest_point_on_tri(origin, *(points[index] for index in face)) for face in faces]
    order = sorted(remaining, key=lambda index: (normals[index].z < .35, guides[index].length_squared, index))
    for seed in order:
        if seed not in remaining:
            continue
        rotation = rotation_axis.rotation_difference(normals[seed])
        frames = {seed: (rotation @ axis_u, rotation @ axis_v)}
        remaining.remove(seed)
        queue = deque([seed])
        while queue:
            current = queue.popleft()
            u, v = frames[current]
            for candidate in neighbours[current]:
                if candidate not in remaining:
                    continue
                rotation = normals[current].rotation_difference(normals[candidate])
                frames[candidate] = rotation @ u, rotation @ v
                remaining.remove(candidate)
                queue.append(candidate)
        yield seed, guides[seed], frames


def _integrate_frames(points, faces, frames, anchor):
    indices = sorted({index for face in frames for index in faces[face]})
    remap = {index: local for local, index in enumerate(indices)}
    positions = np.asarray([points[index] for index in indices], dtype=np.float64)
    triangles = np.asarray([[remap[index] for index in faces[face]] for face in frames])
    starts = triangles.ravel()
    ends = np.roll(triangles, -1, axis=1).ravel()
    vectors = positions[ends] - positions[starts]
    basis = np.asarray(list(frames.values()), dtype=np.float64)
    desired = np.einsum("fij,fkj->fik", vectors.reshape(-1, 3, 3), basis).reshape(-1, 2)
    # Weight relative edge stretch rather than absolute coordinate error.
    weights = 1.0 / np.maximum(np.einsum("ij,ij->i", vectors, vectors), 1.e-12)
    count = len(indices)

    # Fit one coordinate per vertex to the transported lengths and directions.
    # Pin the anchor triangle to preserve the placement pivot and orientation.
    def accumulate(values):
        return np.column_stack([
            np.bincount(ends, values[:, axis], count) - np.bincount(starts, values[:, axis], count)
            for axis in range(2)
        ])

    fixed = triangles[0]
    coordinates = (positions - anchor) @ basis[0].T + np.asarray(anchor)[:2]
    diagonal = np.bincount(starts, weights, count) + np.bincount(ends, weights, count)

    def laplacian(values):
        return accumulate((values[ends] - values[starts]) * weights[:, None])

    residual = accumulate(desired * weights[:, None]) - laplacian(coordinates)
    residual[fixed] = 0.
    direction = residual / diagonal[:, None]
    error = float(np.sum(direction * residual))
    tolerance = max(1.e-16, error * 1.e-12)
    for _ in range(min(count, 160)):
        if error <= tolerance:
            break
        step = laplacian(direction)
        step[fixed] = 0.
        curvature = float(np.sum(direction * step))
        if curvature <= 0.:
            break
        rate = error / curvature
        coordinates += rate * direction
        residual -= rate * step
        correction = residual / diagonal[:, None]
        next_error = float(np.sum(correction * residual))
        direction = correction + (next_error / error) * direction
        error = next_error

    edges = coordinates[triangles[:, 1:]] - coordinates[triangles[:, :1]]
    area = edges[:, 0, 0] * edges[:, 1, 1] - edges[:, 0, 1] * edges[:, 1, 0]
    original = np.linalg.norm(np.cross(vectors[::3], -vectors[2::3]), axis=1)
    if not np.isfinite(coordinates).all():
        return None
    return {face: (coordinates[triangle], valid)
            for face, triangle, valid in zip(frames, triangles, area >= original * .03)}


def develop_surface(points, faces, normals):
    """Return decal-plane coordinates for each face, or None for planar/unsafe patches."""
    if not faces:
        return None
    coordinates = {}
    has_bend = False
    for seed, anchor, frames in _transport_frames(points, faces, normals, _face_neighbours(faces)):
        if all(normals[seed].dot(normals[face]) > .97 for face in frames):
            coordinates.update({face: ([tuple(points[index])[:2] for index in faces[face]], True)
                                for face in frames})
            continue
        chart = _integrate_frames(points, faces, frames, anchor)
        if chart is None:
            return None
        coordinates.update(chart)
        has_bend = True
    return coordinates if has_bend else None
