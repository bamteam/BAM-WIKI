"""Trace and simplify continuous boundaries on a decal opacity mask."""

import numpy as np


_LEVEL = .34
# Edges run bottom, right, top, left around each marching-squares cell.
_EDGE_PAIRS = {
    1: ((3, 0),), 2: ((0, 1),), 3: ((3, 1),), 4: ((1, 2),),
    6: ((0, 2),), 7: ((3, 2),), 8: ((2, 3),), 9: ((0, 2),),
    11: ((1, 2),), 12: ((3, 1),), 13: ((0, 1),), 14: ((3, 0),),
}


def _close_gaps(mask, radius):
    if radius == 0:
        return mask
    height, width = mask.shape
    offsets = [
        (radius + y, radius + x)
        for y in range(-radius, radius + 1) for x in range(-radius, radius + 1)
        if x * x + y * y <= radius * radius
    ]
    padded = np.pad(mask, radius)
    dilated = np.zeros_like(mask)
    for y, x in offsets:
        dilated |= padded[y:y + height, x:x + width]
    padded = np.pad(dilated, radius)
    closed = np.ones_like(mask)
    for y, x in offsets:
        closed &= padded[y:y + height, x:x + width]
    return closed | mask


def _smooth_field(mask, blocked, radius, extra_border):
    solid = _close_gaps(mask, radius) & ~blocked
    for _ in range(bool(radius) + extra_border):
        padded = np.pad(solid, 1)
        for neighbour in (padded[1:-1, :-2], padded[1:-1, 2:], padded[:-2, 1:-1], padded[2:, 1:-1]):
            solid |= neighbour
        solid &= ~blocked
    padded = np.pad(solid.astype(np.float32), 2)
    # A short separable blur rounds single-texel corners. Seed samples remain
    # above the contour even when the artist has a very thin stroke or speck.
    horizontal = (padded[:, :-4] + 4 * padded[:, 1:-3] + 6 * padded[:, 2:-2]
                  + 4 * padded[:, 3:-1] + padded[:, 4:]) / 16
    field = (horizontal[:-4] + 4 * horizontal[1:-3] + 6 * horizontal[2:-2]
             + 4 * horizontal[3:-1] + horizontal[4:]) / 16
    field[mask] = np.maximum(field[mask], .67)
    field[blocked] = 0
    return np.pad(field, 1)


def _trace(field):
    inside = (field >= _LEVEL).astype(np.uint8)
    codes = inside[:-1, :-1] + 2 * inside[:-1, 1:] + 4 * inside[1:, 1:] + 8 * inside[1:, :-1]
    ys, xs = np.nonzero((codes != 0) & (codes != 15))
    linked = {}
    for y, x in zip(ys.tolist(), xs.tolist()):
        code = int(codes[y, x])
        if code in (5, 10):
            center_in = float(field[y:y + 2, x:x + 2].sum()) >= 4 * _LEVEL
            pairs = ((0, 1), (2, 3)) if center_in == (code == 5) else ((3, 0), (1, 2))
        else:
            pairs = _EDGE_PAIRS[code]
        edges = ((x, y, 0), (x + 1, y, 1), (x, y + 1, 0), (x, y, 1))
        for first, second in pairs:
            a, b = edges[first], edges[second]
            linked.setdefault(a, []).append(b)
            linked.setdefault(b, []).append(a)

    height, width = field.shape[0] - 2, field.shape[1] - 2
    visited = set()
    loops = []
    for start in linked:
        if start in visited:
            continue
        loop = []
        current = start
        previous = None
        while current not in visited:
            visited.add(current)
            x, y, axis = current
            dx, dy = 1 - axis, axis
            low, high = float(field[y, x]), float(field[y + dy, x + dx])
            t = (_LEVEL - low) / (high - low)
            point = (
                min(width, max(0.0, x - .5 + dx * t)),
                min(height, max(0.0, y - .5 + dy * t)),
            )
            if not loop or loop[-1] != point:
                loop.append(point)
            first, second = linked[current]
            previous, current = current, second if first == previous else first
        if loop and loop[0] == loop[-1]:
            loop.pop()
        if len(loop) >= 3:
            loops.append(np.asarray(loop))
    return loops


def _simplify_arc(points, tolerance, protected):
    keep = np.zeros(len(points), dtype=bool)
    keep[0] = keep[-1] = True
    arcs = [(0, len(points) - 1)]
    while arcs:
        start, end = arcs.pop()
        if end <= start + 1:
            continue
        chord = points[end] - points[start]
        offsets = points[start + 1:end] - points[start]
        chord_length = float(chord @ chord)
        if chord_length > 1e-12:
            t = np.clip(offsets @ chord / chord_length, 0, 1)
            offsets = offsets - t[:, None] * chord
        distances = np.einsum("ij,ij->i", offsets, offsets)
        far = int(distances.argmax())
        if distances[far] > tolerance * tolerance or (
            protected is not None and _sweeps_samples(points[start:end + 1], protected)
        ):
            i = start + 1 + far
            keep[i] = True
            arcs.extend(((start, i), (i, end)))
    return points[keep]


def _simplify_loop(loop, tolerance, protected=None):
    if len(loop) <= 3:
        return loop
    offsets = loop - loop[0]
    opposite = int(np.einsum("ij,ij->i", offsets, offsets).argmax())
    first = _simplify_arc(loop[:opposite + 1], tolerance, protected)
    second = _simplify_arc(np.concatenate((loop[opposite:], loop[:1])), tolerance, protected)
    combined = np.concatenate((first[:-1], second[:-1]))
    if len(combined) >= 3:
        return combined
    # Keep a minimal closed contour when both arcs simplify to the same chord.
    # The caller still checks the simplified loops against the mask.
    u, v = offsets[opposite]
    distances = np.abs(u * offsets[:, 1] - v * offsets[:, 0])
    corners = [int(distances[:opposite + 1].argmax()), int(distances[opposite:].argmax()) + opposite]
    indices = sorted({0, opposite, *(corner for corner in corners if distances[corner] > 1e-8)})
    return loop[indices] if len(indices) >= 3 else loop


def _sample_polygon_interiors(loops, shape):
    """Even-odd scan conversion at pixel centers, including nested holes."""
    starts = np.concatenate(loops)
    ends = np.concatenate([np.roll(loop, -1, axis=0) for loop in loops])
    return _sample_edge_interiors(starts, ends, shape)


def _inside_edges(x, y, edges):
    inside = np.zeros(np.broadcast_shapes(x.shape, y.shape), dtype=bool)
    for (ax, ay), (bx, by) in edges:
        if ay != by:
            inside ^= ((ay > y) != (by > y)) & (x < ax + (y - ay) * (bx - ax) / (by - ay))
    return inside


def _sample_edge_interiors(starts, ends, shape):
    height, width = shape
    first = np.maximum(0, np.ceil(np.minimum(starts[:, 1], ends[:, 1]) - .5)).astype(int)
    end = np.minimum(height, np.ceil(np.maximum(starts[:, 1], ends[:, 1]) - .5)).astype(int)
    lengths = np.maximum(0, end - first)
    edge = np.repeat(np.arange(len(starts)), lengths)
    rows = first[edge] + np.arange(len(edge)) - np.repeat(np.cumsum(lengths) - lengths, lengths)
    a, b = starts[edge], ends[edge]
    x = a[:, 0] + (rows + .5 - a[:, 1]) * (b[:, 0] - a[:, 0]) / (b[:, 1] - a[:, 1])
    columns = np.clip(np.ceil(x - .5).astype(int), 0, width)
    crossings = np.zeros((height, width + 1), dtype=bool)
    np.logical_xor.at(crossings, (rows, columns), True)
    return np.logical_xor.accumulate(crossings, axis=1)[:, :width]


def _sweeps_samples(arc, protected):
    # Closing the original arc with its simplified chord gives the area whose
    # inclusion would change. Only constrain this local part of the contour.
    x0, y0 = np.maximum(0, np.floor(arc.min(axis=0)).astype(int))
    x1, y1 = np.ceil(arc.max(axis=0)).astype(int)
    local = protected[y0:y1, x0:x1]
    if not np.any(local):
        return False
    swept = _sample_polygon_interiors([arc - (x0, y0)], local.shape)
    return bool(np.any(local & swept))


def opacity_contours(mask, blocked, tolerance, radius=0, *, required=None, extra_border=0):
    """Return subcell contours without cutting mask samples or covering another group."""
    loops = _trace(_smooth_field(mask, blocked, radius, extra_border))
    if not loops:
        return []
    required = mask if required is None else required
    samples = None
    for attempt_tolerance in (tolerance, tolerance, min(tolerance, .75)):
        simplified = [_simplify_loop(loop, attempt_tolerance, samples) for loop in loops]
        interior = _sample_polygon_interiors(simplified, mask.shape)
        if not np.any(required & ~interior) and not np.any(blocked & interior):
            return simplified
        samples = required | blocked
    return loops
