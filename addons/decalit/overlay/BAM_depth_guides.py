"""Read-only geometry for the editing plane and four projection probes."""

from mathutils import Vector

from ..core.BAM_properties import APPLIED_CAGE_PROP
from ..modules.BAM_operator_constants import PROP_TARGET, decal_footprint_center, decal_backface_value
from ..modules.BAM_surface import projection_mode_for_target
from ..projection.BAM_projection_nodes import PROJECTION_MODE_FAST, effective_projection_offset, projection_mode_from_decal


def _depth(decal):
    applied = decal.get(APPLIED_CAGE_PROP)
    if applied is None:
        applied = decal.get("bam_decalit_cage", getattr(decal, "bam_decalit_cage", 0.0))
    return max(0.0, float(applied))


def _surface_lift(decal, graph, depth, scale, gap, span):
    if graph is None or not decal.get(PROP_TARGET):
        return 0.0
    # Use the cached, evaluated mesh bounds, including curvature between the
    # four corner probes. Never force a depsgraph update from a draw callback.
    evaluated = decal.evaluated_get(graph)
    if evaluated is None or evaluated.type != 'MESH' or not evaluated.data.vertices:
        return 0.0
    peak = depth + max(point[2] for point in evaluated.bound_box) * scale
    offset = effective_projection_offset(decal, decal.get("bam_decalit_offset", 0.0))
    # Absorb small layer changes in the gap. Limit lift for extreme manual
    # offsets, stray fragments and projections across disconnected surfaces.
    reserve = min(max(offset, 0.0), gap * 0.5)
    return min(max(peak - reserve, 0.0), span * 0.30)


def depth_travel(depth, span):
    """Move at half speed near zero and ease toward 30% of the short side."""
    if span <= 0.0 or depth <= 0.0:
        return 0.0
    return 0.30 * span * (depth / (depth + 0.60 * span))


def display_matrix(decal, clearance, graph=None):
    # Placement lifts the physical projector by Depth in world units. Keep the
    # controls near its reference plane without changing any object transform.
    matrix = decal.matrix_world.copy()
    axis = matrix.col[2].xyz
    if APPLIED_CAGE_PROP not in decal and "bam_decalit_cage" not in decal and not hasattr(decal, "bam_decalit_cage"):
        matrix.translation += axis * clearance
        return matrix
    span = min(abs(decal.get(key, 1.0)) * matrix.col[i].xyz.length
               for i, key in enumerate(("bam_decalit_width", "bam_decalit_height")))
    depth = _depth(decal)
    gap = min(max(clearance, min(0.005, span * 0.04)), span * 0.1)
    lift = _surface_lift(decal, graph, depth, axis.length, gap, span)
    matrix.translation += axis.normalized() * (lift + gap + depth_travel(depth, span) - depth)
    return matrix


def plane_corners(decal, matrix):
    width = float(decal.get("bam_decalit_width", 1.0))
    height = float(decal.get("bam_decalit_height", 1.0))
    cx, cy = decal_footprint_center(decal, width, height)
    return [matrix @ Vector((cx + x * width, cy + y * height, 0.0))
            for x, y in ((-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5))]


def projection_guide_segments(decal, target, graph, mode=None):
    """Return (origin, first eligible contact or None, prism end or None) per corner.

    Target and Volume clip a prism, so these rays sample its boundaries, not
    the entire decal footprint. Fast casts up to 1000 local units instead.
    """
    if target is None or target.type != 'MESH' or target == decal:
        return ()
    obj = target.evaluated_get(graph)
    matrix = decal.matrix_world
    try:
        to_target = obj.matrix_world.inverted()
    except ValueError:
        return ()
    local = to_target @ matrix
    axis = -local.col[2].xyz
    units = axis.length
    if units < 1e-9:
        return ()
    direction = axis / units
    # Temporary Fast Preview must not change the range being adjusted.
    fast = projection_mode_for_target(decal, target, mode or projection_mode_from_decal(decal)) == PROJECTION_MODE_FAST
    depth = 1000.0 if fast else max(2.0 * _depth(decal), 0.001)
    backfaces = decal_backface_value(decal)
    winding = -1 if local.to_3x3().determinant() < 0 else 1
    result = []
    for start in plane_corners(decal, matrix):
        origin = to_target @ start
        limit = None if fast else start - matrix.col[2].xyz * depth
        hit = None
        # Match the small tolerance at the top of the clipping prism.
        t = 0.0 if fast else -1e-5 * units
        for _ in range(8):
            remaining = depth * units - t
            if remaining <= 0:
                break
            found, point, normal, _ = obj.ray_cast(origin + direction * t, direction, distance=remaining)
            if not found:
                break
            if backfaces or normal.dot(direction) * winding < 0:
                hit = obj.matrix_world @ point
                break
            # Fast filters the first hit. A clipped prism can contain other faces.
            if fast:
                break
            t = max(t, (point - origin).dot(direction)) + 1e-5 * units
        result.append((start, hit, limit))
    return result
