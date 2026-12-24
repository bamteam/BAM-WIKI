import bpy
from mathutils import Vector

from .BAM_operator_constants import (
    DRAG_MOVE,
    HIGH_POLY_FALLBACK_THRESHOLD,
    PROP_FORCE_FAST_FALLBACK,
    PROP_HIGH_POLY_FALLBACK_ASKED,
    PROP_HIGH_POLY_FALLBACK_TARGET,
)
from ..projection.BAM_projection_nodes import PROJECTION_MODE_FAST, PROJECTION_MODE_TARGET


def _valid_direct_raycast_target(target):
    return bool(
        target is not None
        and getattr(target, "type", None) == "MESH"
        and target.name in bpy.data.objects
        and not target.hide_viewport
    )


def should_use_locked_target_raycast(is_locked, target):
    return bool(is_locked and _valid_direct_raycast_target(target))


def should_try_target_raycast(is_locked, drag_mode, target, allow_target_switch=False):
    return bool(
        not allow_target_switch
        and _valid_direct_raycast_target(target)
        and (is_locked or drag_mode == DRAG_MOVE)
    )


def mesh_polygon_count(obj):
    mesh = getattr(obj, "data", None)
    if obj is None or getattr(obj, "type", None) != "MESH" or mesh is None:
        return 0
    return len(mesh.polygons)


def should_prompt_high_poly_fallback(
    poly_count,
    projection_mode,
    already_asked=False,
    force_enabled=False,
    threshold=HIGH_POLY_FALLBACK_THRESHOLD,
):
    return bool(
        projection_mode == PROJECTION_MODE_TARGET
        and int(poly_count) >= int(threshold)
        and not already_asked
        and not force_enabled
    )


def high_poly_fallback_target_matches(preview, target):
    return bool(
        preview is not None
        and target is not None
        and preview.get(PROP_HIGH_POLY_FALLBACK_TARGET) == target.name
    )


def high_poly_fallback_force_enabled(preview, target):
    return bool(
        high_poly_fallback_target_matches(preview, target)
        and preview.get(PROP_FORCE_FAST_FALLBACK)
    )


def high_poly_fallback_already_asked(preview, target):
    return bool(
        high_poly_fallback_target_matches(preview, target)
        and preview.get(PROP_HIGH_POLY_FALLBACK_ASKED)
    )


def high_poly_fallback_prompt_needed(preview, target, projection_mode):
    return should_prompt_high_poly_fallback(
        mesh_polygon_count(target),
        projection_mode,
        already_asked=high_poly_fallback_already_asked(preview, target),
        force_enabled=high_poly_fallback_force_enabled(preview, target),
    )


def mark_high_poly_fallback_prompted(preview, target, force_fast=False):
    if preview is None or target is None:
        return
    preview[PROP_HIGH_POLY_FALLBACK_ASKED] = True
    preview[PROP_HIGH_POLY_FALLBACK_TARGET] = target.name
    preview[PROP_FORCE_FAST_FALLBACK] = bool(force_fast)


def projection_mode_for_target(preview, target, requested_mode):
    if requested_mode == PROJECTION_MODE_TARGET and high_poly_fallback_force_enabled(preview, target):
        return PROJECTION_MODE_FAST
    return requested_mode


def raycast_object_world(obj, origin, direction, distance=10000.0, depsgraph=None):
    evaluated = obj.evaluated_get(depsgraph) if depsgraph is not None else obj
    matrix_world = evaluated.matrix_world.copy()
    inverse_world = matrix_world.inverted_safe()

    local_origin = inverse_world @ Vector(origin)
    local_direction = inverse_world.to_3x3() @ Vector(direction)
    if local_direction.length <= 1e-8:
        return False, Vector(), Vector(), -1, obj, matrix_world
    local_direction.normalize()

    hit, local_location, local_normal, face_index = evaluated.ray_cast(
        local_origin,
        local_direction,
        distance=distance,
    )
    if not hit:
        return False, Vector(), Vector(), face_index, obj, matrix_world

    world_location = matrix_world @ local_location
    normal_matrix = matrix_world.to_3x3().inverted_safe().transposed()
    world_normal = normal_matrix @ local_normal
    if world_normal.length <= 1e-8:
        world_normal = Vector(direction) * -1.0
    world_normal.normalize()
    return True, world_location, world_normal, face_index, obj, matrix_world


def fit_batch_to_surface(target, frame, cage, sizes, layout, depsgraph, *, requested_scale=1., bounds_frame=None):
    """Keep one projection axis so disjoint rectangles stay disjoint on curved surfaces."""
    centers, width, height = layout
    evaluated = target.evaluated_get(depsgraph)
    # Clamp against the original surface axes even when the group turns at an edge.
    if bounds_frame is None:
        bounds_frame = frame
    inverse = bounds_frame.inverted_safe()
    if bounds_frame is not frame:
        turn = inverse.to_3x3() @ frame.to_3x3()
        width, height = (abs(turn[0][0]) * width + abs(turn[0][1]) * height,
                         abs(turn[1][0]) * width + abs(turn[1][1]) * height)
    to_frame = inverse @ evaluated.matrix_world
    corners = [to_frame @ Vector(corner) for corner in evaluated.bound_box]
    left, right = min(p.x for p in corners), max(p.x for p in corners)
    bottom, top = min(p.y for p in corners), max(p.y for p in corners)
    scale = min(requested_scale, .98 * (right - left) / width, .98 * (top - bottom) / height)
    axes = frame.to_3x3()
    normal = axes.col[2]
    reach = max(cage, .001)
    minimum = min(min(size) for size in sizes)
    for _ in range(24):
        if minimum * scale < .001:
            break
        # Slide an edge drop inward before reducing the size of the whole batch.
        dx = max(left + width * scale * .51, min(0., right - width * scale * .51))
        dy = max(bottom + height * scale * .51, min(0., top - height * scale * .51))
        pivot = bounds_frame @ Vector((dx, dy, -cage))
        positions = []
        for (x, y), (w, h) in zip(centers, sizes):
            center = pivot + axes @ Vector((x * scale, y * scale, 0))
            for sx, sy in ((0, 0), (-1, -1), (-1, 1), (1, -1), (1, 1)):
                offset = axes @ Vector((sx * w * .5 * scale, sy * h * .5 * scale, 0))
                origin = center + offset + normal * reach
                hit, point, face_normal, *_ = raycast_object_world(target, origin, -normal, depsgraph=depsgraph)
                if not hit or face_normal.dot(normal) <= 0 or (origin - point).length > 2 * reach:
                    break
                if sx == 0:
                    position = point + normal * cage
            else:
                positions.append(position)
                continue
            break
        else:
            return scale, positions
        scale *= .82
    raise ValueError("No room for the selection here. Drop it on a wider surface")


def validate_batch_projection(decals, frame, depsgraph):
    """Check actual output, including source modifiers that can enlarge a decal."""
    inverse = frame.inverted_safe()
    boxes = []
    for decal in decals:
        obj = decal.evaluated_get(depsgraph)
        if not obj.data.polygons:
            raise ValueError("A decal missed the surface. Drop the selection on a wider area")
        transform = inverse @ obj.matrix_world
        points = [transform @ Vector(corner) for corner in obj.bound_box]
        x0, x1 = min(p.x for p in points), max(p.x for p in points)
        y0, y1 = min(p.y for p in points), max(p.y for p in points)
        for left, right, bottom, top in boxes:
            if x0 < right and x1 > left and y0 < top and y1 > bottom:
                raise ValueError("Projected decals overlap. Try a flatter area or a smaller selection")
        boxes.append((x0, x1, y0, y1))


