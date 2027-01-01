import math
from array import array

import bpy
from bpy.app.handlers import persistent
from mathutils import Matrix, Vector
from mathutils.geometry import tessellate_polygon

from ..core.BAM_decal_names import decal_name, unique_decal_name
from ..core.BAM_surface_uv import develop_surface
from .BAM_object_utils import _link_object, disable_decal_shadow_visibility
from .BAM_operator_constants import (
    decal_data_collection_name,
    decal_backface_value,
    decal_footprint_center,
    PROP_ATLAS_PIVOT,
    PROP_HEIGHT,
    PROP_SURFACE_UV_VERSION,
    PROP_TOPOLOGY_PATCH,
    PROP_TOPOLOGY_PATCH_HELPER,
    PROP_WIDTH,
    TOPOLOGY_PATCH_MERGE_DISTANCE,
    SURFACE_UV_VERSION,
)
from ..projection.BAM_projection_nodes import (
    BAM_DECAL_FLIP_X_PROP,
    BAM_DECAL_FLIP_Y_PROP,
    CUT_REGION_ATTRIBUTE,
    OFFSET_VECTOR_ATTRIBUTE,
    effective_projection_offset,
)


def point_in_polygon_2d(point, polygon):
    point = Vector(point)
    if len(polygon) < 3:
        return False
    inside = False
    previous = Vector(polygon[-1])
    for current_raw in polygon:
        current = Vector(current_raw)
        crosses_y = (current.y > point.y) != (previous.y > point.y)
        if crosses_y:
            denominator = previous.y - current.y
            if abs(denominator) > 1e-9:
                x_intersection = (previous.x - current.x) * (point.y - current.y) / denominator + current.x
                if point.x < x_intersection:
                    inside = not inside
        previous = current
    return inside


def _clip_polygon_axis(points, axis_index, limit, keep_greater, epsilon=1e-7):
    if len(points) < 3:
        return []
    result = []

    def is_inside(point):
        value = point[axis_index]
        return value >= limit - epsilon if keep_greater else value <= limit + epsilon

    previous = Vector(points[-1])
    previous_inside = is_inside(previous)
    for current_raw in points:
        current = Vector(current_raw)
        current_inside = is_inside(current)
        if current_inside != previous_inside:
            denominator = current[axis_index] - previous[axis_index]
            if abs(denominator) > 1e-12:
                factor = (limit - previous[axis_index]) / denominator
                result.append(previous.lerp(current, max(0.0, min(1.0, factor))))
        if current_inside:
            result.append(current)
        previous = current
        previous_inside = current_inside
    return result


def _clean_3d_polygon(points):
    cleaned = []
    for point in points:
        vector = Vector(point)
        if not cleaned or (vector - cleaned[-1]).length > 1e-6:
            cleaned.append(vector)
    if len(cleaned) > 2 and (cleaned[0] - cleaned[-1]).length <= 1e-6:
        cleaned.pop()
    return cleaned


def _polygon_signed_area(points):
    if len(points) < 3:
        return 0.0
    area = 0.0
    previous = points[-1]
    for point in points:
        area += previous.x * point.y - point.x * previous.y
        previous = point
    return area * 0.5


def _mesh_bounds_xy(mesh):
    if not mesh.vertices:
        return -0.5, 0.5, -0.5, 0.5
    xs = [vertex.co.x for vertex in mesh.vertices]
    ys = [vertex.co.y for vertex in mesh.vertices]
    return min(xs), max(xs), min(ys), max(ys)


_TOPOLOGY_TARGET_CACHE = {}
_TOPOLOGY_CACHE_MAX_ITEMS = 16
_TOPOLOGY_BIG_FACE_CELL_LIMIT = 128


def clear_topology_target_cache(target=None):
    if target is None:
        removed = len(_TOPOLOGY_TARGET_CACHE)
        _TOPOLOGY_TARGET_CACHE.clear()
        return removed
    pointer = target.as_pointer() if hasattr(target, "as_pointer") else id(target)
    removed = 0
    for key in list(_TOPOLOGY_TARGET_CACHE):
        if key[0] == pointer:
            _TOPOLOGY_TARGET_CACHE.pop(key, None)
            removed += 1
    return removed


def _clear_topology_target_cache_for_datablock(datablock):
    pointer = datablock.as_pointer() if hasattr(datablock, "as_pointer") else id(datablock)
    removed = 0
    for key in list(_TOPOLOGY_TARGET_CACHE):
        if key[1] == pointer:
            _TOPOLOGY_TARGET_CACHE.pop(key, None)
            removed += 1
    return removed


@persistent
def invalidate_topology_target_cache_on_geometry_update(_scene, depsgraph):
    """Drop only cache entries affected by evaluated geometry changes."""
    for update in depsgraph.updates:
        if not getattr(update, "is_updated_geometry", False):
            continue
        updated_id = getattr(update, "id", None)
        if isinstance(updated_id, bpy.types.Object):
            clear_topology_target_cache(updated_id)
            data = getattr(updated_id, "data", None)
            if data is not None:
                _clear_topology_target_cache_for_datablock(data)
        elif isinstance(updated_id, bpy.types.Mesh):
            _clear_topology_target_cache_for_datablock(updated_id)


def _remove_geometry_update_handlers():
    handlers = bpy.app.handlers.depsgraph_update_post
    for handler in list(handlers):
        if (
            getattr(handler, "__module__", None) == __name__
            and getattr(handler, "__name__", None) == invalidate_topology_target_cache_on_geometry_update.__name__
        ):
            handlers.remove(handler)


def register():
    _remove_geometry_update_handlers()
    bpy.app.handlers.depsgraph_update_post.append(invalidate_topology_target_cache_on_geometry_update)
    clear_topology_target_cache()


def unregister():
    _remove_geometry_update_handlers()
    clear_topology_target_cache()


def _vector_min(a, b):
    return Vector((min(a.x, b.x), min(a.y, b.y), min(a.z, b.z)))


def _vector_max(a, b):
    return Vector((max(a.x, b.x), max(a.y, b.y), max(a.z, b.z)))


def _aabb_intersects(min_a, max_a, min_b, max_b, epsilon=1e-7):
    return bool(
        min_a.x <= max_b.x + epsilon
        and max_a.x >= min_b.x - epsilon
        and min_a.y <= max_b.y + epsilon
        and max_a.y >= min_b.y - epsilon
        and min_a.z <= max_b.z + epsilon
        and max_a.z >= min_b.z - epsilon
    )


def _topology_cache_key(target, mesh):
    data = getattr(target, "data", None)
    target_pointer = target.as_pointer() if hasattr(target, "as_pointer") else id(target)
    data_pointer = data.as_pointer() if data is not None and hasattr(data, "as_pointer") else id(data)
    return (
        target_pointer,
        data_pointer,
        len(getattr(mesh, "vertices", ())),
        len(getattr(mesh, "polygons", ())),
    )


def _cell_key(point, cell_size):
    return (
        math.floor(point.x / cell_size),
        math.floor(point.y / cell_size),
        math.floor(point.z / cell_size),
    )


def _bounds_cell_range(bounds_min, bounds_max, cell_size):
    min_key = _cell_key(bounds_min, cell_size)
    max_key = _cell_key(bounds_max, cell_size)
    return min_key, max_key


def _iter_cell_keys(min_key, max_key):
    for x in range(min_key[0], max_key[0] + 1):
        for y in range(min_key[1], max_key[1] + 1):
            for z in range(min_key[2], max_key[2] + 1):
                yield x, y, z


def _build_target_topology_cache_from_mesh(mesh, *, use_loop_triangles=False):
    vertices = [vertex.co.copy() for vertex in mesh.vertices]
    quad_ids = array("i")
    if use_loop_triangles:
        mesh.calc_loop_triangles()
    source_faces = mesh.loop_triangles if use_loop_triangles else mesh.polygons
    polygons = []
    bounds = []
    target_min = None
    target_max = None
    for polygon in source_faces:
        face = tuple(index for index in polygon.vertices if 0 <= index < len(vertices))
        if len(face) < 3:
            continue
        points = [vertices[index] for index in face]
        bounds_min = points[0].copy()
        bounds_max = points[0].copy()
        for point in points[1:]:
            bounds_min = _vector_min(bounds_min, point)
            bounds_max = _vector_max(bounds_max, point)
        target_min = bounds_min.copy() if target_min is None else _vector_min(target_min, bounds_min)
        target_max = bounds_max.copy() if target_max is None else _vector_max(target_max, bounds_max)
        polygons.append(face)
        if use_loop_triangles:
            parent = polygon.polygon_index
            quad_ids.append(parent if mesh.polygons[parent].loop_total == 4 else -1)
        bounds.append((bounds_min, bounds_max))
    if target_min is None:
        target_min = Vector((0.0, 0.0, 0.0))
        target_max = Vector((0.0, 0.0, 0.0))
    extent = max(target_max.x - target_min.x, target_max.y - target_min.y, target_max.z - target_min.z, 0.001)
    cell_size = max(extent / 64.0, 0.001)
    grid = {}
    big_faces = []
    for face_index, (bounds_min, bounds_max) in enumerate(bounds):
        min_key, max_key = _bounds_cell_range(bounds_min, bounds_max, cell_size)
        cell_count = (
            (max_key[0] - min_key[0] + 1)
            * (max_key[1] - min_key[1] + 1)
            * (max_key[2] - min_key[2] + 1)
        )
        if cell_count > _TOPOLOGY_BIG_FACE_CELL_LIMIT:
            big_faces.append(face_index)
            continue
        for cell_key in _iter_cell_keys(min_key, max_key):
            grid.setdefault(cell_key, set()).add(face_index)
    return {
        "vertices": vertices,
        "polygons": polygons,
        "quad_ids": quad_ids,
        "bounds": bounds,
        "cell_size": cell_size,
        "grid": grid,
        "big_faces": tuple(big_faces),
    }


def _target_topology_cache(target, depsgraph=None, *, use_loop_triangles=False):
    evaluated = target.evaluated_get(depsgraph) if depsgraph is not None else target
    mesh = evaluated.to_mesh()
    try:
        key = (*_topology_cache_key(target, mesh), use_loop_triangles)
        cached = _TOPOLOGY_TARGET_CACHE.get(key)
        if cached is not None:
            return cached
        cached = _build_target_topology_cache_from_mesh(mesh, use_loop_triangles=use_loop_triangles)
        if len(_TOPOLOGY_TARGET_CACHE) >= _TOPOLOGY_CACHE_MAX_ITEMS:
            _TOPOLOGY_TARGET_CACHE.pop(next(iter(_TOPOLOGY_TARGET_CACHE)), None)
        _TOPOLOGY_TARGET_CACHE[key] = cached
        return cached
    finally:
        evaluated.to_mesh_clear()


def _decal_prism_target_bounds(to_target_local, width, height, cage, center=(0.0, 0.0)):
    half_width = max(float(width), 0.001) * 0.5
    half_height = max(float(height), 0.001) * 0.5
    depth = max(float(cage) * 2.0, 0.001)
    local_corners = (
        Vector((x + center[0], y + center[1], z))
        for x in (-half_width, half_width)
        for y in (-half_height, half_height)
        for z in (-depth, 1e-5)
    )
    corners = [to_target_local @ corner for corner in local_corners]
    bounds_min = corners[0].copy()
    bounds_max = corners[0].copy()
    for corner in corners[1:]:
        bounds_min = _vector_min(bounds_min, corner)
        bounds_max = _vector_max(bounds_max, corner)
    return bounds_min, bounds_max


def _candidate_topology_polygon_indices(cache, query_min, query_max):
    cell_size = float(cache.get("cell_size", 0.0))
    bounds = cache.get("bounds", ())
    if cell_size <= 0.0 or not bounds:
        return range(len(cache.get("polygons", ())))
    min_key, max_key = _bounds_cell_range(query_min, query_max, cell_size)
    candidates = set(cache.get("big_faces", ()))
    grid = cache.get("grid", {})
    for cell_key in _iter_cell_keys(min_key, max_key):
        candidates.update(grid.get(cell_key, ()))
    return [
        index
        for index in sorted(candidates)
        if 0 <= index < len(bounds) and _aabb_intersects(bounds[index][0], bounds[index][1], query_min, query_max)
    ]


def _polygon_normal_3d(points):
    normal = Vector((0.0, 0.0, 0.0))
    if len(points) < 3:
        return normal
    previous = points[-1]
    for point in points:
        normal.x += (previous.y - point.y) * (previous.z + point.z)
        normal.y += (previous.z - point.z) * (previous.x + point.x)
        normal.z += (previous.x - point.x) * (previous.y + point.y)
        previous = point
    if normal.length > 1e-9:
        normal.normalize()
    return normal


def clip_polygon_to_decal_prism(local_polygon, width, height, cage, center=(0.0, 0.0)):
    half_width = max(float(width), 0.001) * 0.5
    half_height = max(float(height), 0.001) * 0.5
    depth = max(float(cage) * 2.0, 0.001)
    points = [Vector(point) for point in local_polygon]
    for axis_index, limit, keep_greater in (
        (0, center[0] - half_width, True),
        (0, center[0] + half_width, False),
        (1, center[1] - half_height, True),
        (1, center[1] + half_height, False),
        (2, -depth, True),
        (2, 1e-5, False),
    ):
        points = _clip_polygon_axis(points, axis_index, limit, keep_greater)
        if len(points) < 3:
            return []
    points = _clean_3d_polygon(points)
    if _polygon_normal_3d(points).z < 0.0:
        points.reverse()
    return points


def topology_cut_region_flag(local_polygon, clipped_polygon, width, height, cage, center=(0.0, 0.0)):
    return bool(
        len(clipped_polygon) > 4
        and not polygon_inside_decal_prism(local_polygon, width, height, cage, center=center)
    )


def polygon_inside_decal_prism(local_polygon, width, height, cage, epsilon=1e-7, *, center=(0.0, 0.0)):
    half_width = max(float(width), 0.001) * 0.5
    half_height = max(float(height), 0.001) * 0.5
    depth = max(float(cage) * 2.0, 0.001)
    for raw_point in local_polygon:
        point = Vector(raw_point)
        if abs(point.x - center[0]) > half_width + epsilon:
            return False
        if abs(point.y - center[1]) > half_height + epsilon:
            return False
        if point.z < -depth - epsilon or point.z > 1e-5 + epsilon:
            return False
    return True


def _topology_patch_object(decal):
    if decal is None:
        return None
    name = decal.get(PROP_TOPOLOGY_PATCH)
    if not name:
        return None
    obj = bpy.data.objects.get(name)
    if obj is None or obj.type != "MESH":
        return None
    return obj


def _setup_topology_patch_object(decal, obj):
    obj[PROP_TOPOLOGY_PATCH_HELPER] = True
    obj.hide_viewport = True
    obj.hide_render = True
    obj.hide_select = True
    disable_decal_shadow_visibility(obj)
    obj.parent = decal
    obj.matrix_parent_inverse = Matrix.Identity(4)
    obj.location = (0.0, 0.0, 0.0)
    obj.rotation_euler = (0.0, 0.0, 0.0)
    obj.scale = (1.0, 1.0, 1.0)


def ensure_decal_topology_patch_object(context, decal):
    existing = _topology_patch_object(decal)
    if existing is not None:
        _link_object(context, existing, decal_data_collection_name(), hidden_collection=True, exclusive=True)
        _setup_topology_patch_object(decal, existing)
        return existing
    name = f"{decal_name(decal.name)}_TopologyPatch"
    mesh = bpy.data.meshes.new(unique_decal_name(bpy.data.meshes, f"{name}_Mesh"))
    obj = bpy.data.objects.new(unique_decal_name(bpy.data.objects, name), mesh)
    _link_object(context, obj, decal_data_collection_name(), hidden_collection=True, exclusive=True)
    _setup_topology_patch_object(decal, obj)
    decal[PROP_TOPOLOGY_PATCH] = obj.name
    return obj


def remove_decal_topology_patch_object(decal, *, remove_unused_mesh=False):
    obj = _topology_patch_object(decal)
    if obj is not None and obj.name in bpy.data.objects:
        mesh = obj.data
        bpy.data.objects.remove(obj, do_unlink=True)
        if remove_unused_mesh and not mesh.users:
            bpy.data.meshes.remove(mesh)
    if decal is not None and PROP_TOPOLOGY_PATCH in decal:
        del decal[PROP_TOPOLOGY_PATCH]


def _neighbor_bucket_keys(bucket_key):
    bx, by, bz = bucket_key
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                yield bx + dx, by + dy, bz + dz


def _normalized_offset_vector(vector):
    vector = Vector(vector)
    if vector.length <= 1e-9:
        return Vector((0.0, 0.0, 1.0))
    vector.normalize()
    return vector


def _append_unique_normal(normals, normal, dot_threshold=0.999):
    normal = Vector(normal)
    if normal.length <= 1e-9:
        return
    normal.normalize()
    for existing in normals:
        if normal.dot(existing) >= dot_threshold:
            return
    normals.append(normal)


def _bounded_corner_offset_vector(normals, max_length=2.0):
    unique_normals = []
    for normal in normals:
        _append_unique_normal(unique_normals, normal)
    if not unique_normals:
        return Vector((0.0, 0.0, 1.0))
    if len(unique_normals) == 1:
        return unique_normals[0].copy()

    average = Vector((0.0, 0.0, 0.0))
    for normal in unique_normals:
        average += normal
    if average.length <= 1e-9:
        return unique_normals[0].copy()
    average.normalize()

    min_alignment = min(max(average.dot(normal), 1e-6) for normal in unique_normals)
    vector = average * (1.0 / min_alignment)
    if vector.length > max_length:
        vector.normalize()
        vector *= max_length
    return vector


def merge_vertices_by_distance(
    vertices,
    faces,
    distance=TOPOLOGY_PATCH_MERGE_DISTANCE,
    face_flags=None,
    face_normals=None,
    merge_vectors=None,
    vector_dot_threshold=0.999,
    *,
    kept_face_indices=None,
):
    distance = max(float(distance), 1e-9)
    inverse = 1.0 / distance
    buckets = {}
    merged = []
    merged_vectors = [] if merge_vectors is not None else None
    remap = []
    for vertex_index, vertex in enumerate(vertices):
        point = Vector(vertex)
        vector = None
        if merge_vectors is not None and vertex_index < len(merge_vectors):
            vector = _normalized_offset_vector(merge_vectors[vertex_index])
        bucket_key = (
            math.floor(point.x * inverse),
            math.floor(point.y * inverse),
            math.floor(point.z * inverse),
        )
        merged_index = None
        for neighbor_key in _neighbor_bucket_keys(bucket_key):
            for candidate_index in buckets.get(neighbor_key, ()):
                if (point - merged[candidate_index]).length > distance:
                    continue
                if vector is not None and merged_vectors[candidate_index].dot(vector) < vector_dot_threshold:
                    continue
                merged_index = candidate_index
                break
            if merged_index is not None:
                break
        if merged_index is None:
            merged_index = len(merged)
            merged.append(point)
            if merged_vectors is not None:
                merged_vectors.append(vector or Vector((0.0, 0.0, 1.0)))
            buckets.setdefault(bucket_key, []).append(merged_index)
        remap.append(merged_index)

    merged_faces = []
    merged_face_flags = []
    merged_face_normals = []
    for face_index, face in enumerate(faces):
        mapped = []
        for index in face:
            if index < 0 or index >= len(remap):
                continue
            mapped_index = remap[index]
            if not mapped or mapped[-1] != mapped_index:
                mapped.append(mapped_index)
        if len(mapped) > 2 and mapped[0] == mapped[-1]:
            mapped.pop()
        if len(set(mapped)) >= 3:
            merged_faces.append(tuple(mapped))
            if kept_face_indices is not None:
                kept_face_indices.append(face_index)
            if face_flags is not None:
                merged_face_flags.append(bool(face_flags[face_index]))
            if face_normals is not None:
                if face_index < len(face_normals):
                    merged_face_normals.append(Vector(face_normals[face_index]))
                else:
                    merged_face_normals.append(Vector((0.0, 0.0, 0.0)))
    if face_flags is not None and face_normals is not None and merged_vectors is not None:
        return merged, merged_faces, merged_face_flags, merged_face_normals, merged_vectors
    if face_flags is not None and face_normals is not None:
        return merged, merged_faces, merged_face_flags, merged_face_normals
    if face_flags is not None and merged_vectors is not None:
        return merged, merged_faces, merged_face_flags, merged_vectors
    if face_flags is not None:
        return merged, merged_faces, merged_face_flags
    if face_normals is not None and merged_vectors is not None:
        return merged, merged_faces, merged_face_normals, merged_vectors
    if face_normals is not None:
        return merged, merged_faces, merged_face_normals
    if merged_vectors is not None:
        return merged, merged_faces, merged_vectors
    return merged, merged_faces


def topology_patch_offset_vectors(vertices, faces, face_normals=None):
    adjacent_normals = [[] for _vertex in vertices]
    for face_index, face in enumerate(faces):
        if len(face) < 3:
            continue
        if face_normals is not None and face_index < len(face_normals):
            normal = Vector(face_normals[face_index])
        else:
            normal = _polygon_normal_3d([vertices[index] for index in face if 0 <= index < len(vertices)])
        if normal.length <= 1e-9:
            continue
        normal.normalize()
        for index in face:
            if 0 <= index < len(adjacent_normals):
                _append_unique_normal(adjacent_normals[index], normal)
    return [_bounded_corner_offset_vector(normals) for normals in adjacent_normals]


def _write_topology_cut_region_attribute(mesh, cut_flags):
    existing = mesh.attributes.get(CUT_REGION_ATTRIBUTE)
    if existing is not None:
        mesh.attributes.remove(existing)
    if not mesh.polygons:
        return
    attribute = mesh.attributes.new(CUT_REGION_ATTRIBUTE, "BOOLEAN", "FACE")
    for index, value in enumerate(cut_flags[: len(attribute.data)]):
        attribute.data[index].value = bool(value)


def _write_topology_offset_vector_attribute(mesh, vectors):
    existing = mesh.attributes.get(OFFSET_VECTOR_ATTRIBUTE)
    if existing is not None:
        mesh.attributes.remove(existing)
    if not mesh.vertices:
        return
    attribute = mesh.attributes.new(OFFSET_VECTOR_ATTRIBUTE, "FLOAT_VECTOR", "POINT")
    for index, vector in enumerate(vectors[: len(attribute.data)]):
        attribute.data[index].vector = Vector(vector)


def _active_uv_layer(mesh):
    uv_layers = getattr(mesh, "uv_layers", None)
    if uv_layers is None or not len(uv_layers):
        return None
    return uv_layers.active or uv_layers[0]


def _uv_bounds(uv_layer):
    if uv_layer is None or not getattr(uv_layer, "data", None):
        return 0.0, 1.0, 0.0, 1.0
    us = [float(loop.uv.x) for loop in uv_layer.data]
    vs = [float(loop.uv.y) for loop in uv_layer.data]
    if not us or not vs:
        return 0.0, 1.0, 0.0, 1.0
    return min(us), max(us), min(vs), max(vs)


def _triangulate_polygon_indices(local_points):
    if len(local_points) < 3:
        return []
    if len(local_points) == 3:
        return [(0, 1, 2)]
    if len(local_points) == 4:
        return [(0, 1, 2), (0, 2, 3)]
    try:
        triangles = tessellate_polygon([[Vector((point.x, point.y, 0.0)) for point in local_points]])
    except Exception:
        triangles = []
    if triangles:
        return [tuple(triangle) for triangle in triangles if len(triangle) == 3]
    return [(0, index, index + 1) for index in range(1, len(local_points) - 1)]


def _decal_source_footprint_polygons(decal):
    mesh = getattr(decal, "data", None)
    if mesh is None:
        return []
    polygons = []
    for polygon in mesh.polygons:
        points = [Vector((mesh.vertices[index].co.x, mesh.vertices[index].co.y)) for index in polygon.vertices]
        if abs(_polygon_signed_area(points)) <= 1e-12:
            continue
        if _polygon_signed_area(points) < 0.0:
            points.reverse()
        polygons.append(tuple(points))
    return polygons


def _clip_polygon_to_xy_half_plane(points, edge_start, edge_end, epsilon=1e-7):
    if len(points) < 3:
        return []
    edge_start = Vector(edge_start)
    edge_end = Vector(edge_end)

    def signed_distance(point):
        return (edge_end.x - edge_start.x) * (point.y - edge_start.y) - (edge_end.y - edge_start.y) * (point.x - edge_start.x)

    result = []
    previous = Vector(points[-1])
    previous_distance = signed_distance(previous)
    previous_inside = previous_distance >= -epsilon
    for current_raw in points:
        current = Vector(current_raw)
        current_distance = signed_distance(current)
        current_inside = current_distance >= -epsilon
        if current_inside != previous_inside:
            denominator = previous_distance - current_distance
            if abs(denominator) > 1e-12:
                factor = previous_distance / denominator
                result.append(previous.lerp(current, max(0.0, min(1.0, factor))))
        if current_inside:
            result.append(current)
        previous = current
        previous_distance = current_distance
        previous_inside = current_inside
    return _clean_3d_polygon(result)


def clip_polygon_to_source_footprint(local_polygon, footprint_polygon):
    points = [Vector(point) for point in local_polygon]
    clip_points = list(footprint_polygon)
    if len(points) < 3 or len(clip_points) < 3:
        return []
    if _polygon_signed_area(clip_points) < 0.0:
        clip_points.reverse()
    for index, edge_start in enumerate(clip_points):
        edge_end = clip_points[(index + 1) % len(clip_points)]
        points = _clip_polygon_to_xy_half_plane(points, edge_start, edge_end)
        if len(points) < 3:
            return []
    return _clean_3d_polygon(points)


def _decal_source_uv_triangles(mesh, uv_layer):
    if mesh is None or uv_layer is None:
        return []
    triangles = []
    uv_data = uv_layer.data
    for polygon in mesh.polygons:
        local_points = [mesh.vertices[index].co.copy() for index in polygon.vertices]
        loop_indices = list(polygon.loop_indices)
        if len(local_points) != len(loop_indices):
            continue
        polygon_uvs = [Vector((uv_data[loop_index].uv.x, uv_data[loop_index].uv.y)) for loop_index in loop_indices]
        for tri_indices in _triangulate_polygon_indices(local_points):
            tri_points = [Vector((local_points[index].x, local_points[index].y)) for index in tri_indices]
            tri_uvs = [polygon_uvs[index].copy() for index in tri_indices]
            if abs((tri_points[1] - tri_points[0]).cross(tri_points[2] - tri_points[0])) <= 1e-12:
                continue
            triangles.append((tuple(tri_points), tuple(tri_uvs), int(polygon.material_index)))
    return triangles


def _barycentric_2d(point, triangle, epsilon=1e-6):
    a, b, c = triangle
    v0 = b - a
    v1 = c - a
    v2 = point - a
    d00 = v0.dot(v0)
    d01 = v0.dot(v1)
    d11 = v1.dot(v1)
    d20 = v2.dot(v0)
    d21 = v2.dot(v1)
    denominator = d00 * d11 - d01 * d01
    if abs(denominator) <= 1e-12:
        return None
    v = (d11 * d20 - d01 * d21) / denominator
    w = (d00 * d21 - d01 * d20) / denominator
    u = 1.0 - v - w
    if u < -epsilon or v < -epsilon or w < -epsilon:
        return None
    if u > 1.0 + epsilon or v > 1.0 + epsilon or w > 1.0 + epsilon:
        return None
    return max(0.0, u), max(0.0, v), max(0.0, w)


def _fallback_uv_from_bounds(point, mesh_bounds, uv_bounds):
    min_x, max_x, min_y, max_y = mesh_bounds
    min_u, max_u, min_v, max_v = uv_bounds
    width = max(max_x - min_x, 1e-9)
    height = max(max_y - min_y, 1e-9)
    local_u = max(0.0, min(1.0, (point.x - min_x) / width))
    local_v = max(0.0, min(1.0, (point.y - min_y) / height))
    return (
        min_u + (max_u - min_u) * local_u,
        min_v + (max_v - min_v) * local_v,
    )


def _decal_source_surface_sampler(decal, width, height):
    mesh = getattr(decal, "data", None)
    uv_layer = _active_uv_layer(mesh)
    if mesh is None:
        mesh_bounds = (-float(width) * 0.5, float(width) * 0.5, -float(height) * 0.5, float(height) * 0.5)
    else:
        mesh_bounds = _mesh_bounds_xy(mesh)
    uv_bounds = _uv_bounds(uv_layer)
    triangles = _decal_source_uv_triangles(mesh, uv_layer)
    min_u, max_u, min_v, max_v = uv_bounds
    flip_x = bool(decal.get(BAM_DECAL_FLIP_X_PROP, False)) if decal is not None else False
    flip_y = bool(decal.get(BAM_DECAL_FLIP_Y_PROP, False)) if decal is not None else False

    def apply_patch_uv_flip(uv):
        u, v = uv
        if flip_x:
            u = min_u + max_u - u
        if flip_y:
            v = min_v + max_v - v
        return u, v

    def sample(point, preferred_material_index=None):
        point_2d = Vector((point.x, point.y))
        preferred_material_index = None if preferred_material_index is None else int(preferred_material_index)
        triangle_passes = (preferred_material_index, None) if preferred_material_index is not None else (None,)
        for material_filter in triangle_passes:
            for tri_points, tri_uvs, material_index in triangles:
                if material_filter is not None and int(material_index) != material_filter:
                    continue
                weights = _barycentric_2d(point_2d, tri_points)
                if weights is None:
                    continue
                u, v, w = weights
                uv = tri_uvs[0] * u + tri_uvs[1] * v + tri_uvs[2] * w
                return apply_patch_uv_flip((float(uv.x), float(uv.y))), int(material_index)
        return apply_patch_uv_flip(_fallback_uv_from_bounds(point, mesh_bounds, uv_bounds)), 0

    return sample


def _decal_source_uv_sampler(decal, width, height):
    sample_surface = _decal_source_surface_sampler(decal, width, height)

    def sample(point):
        uv, _material_index = sample_surface(point)
        return uv

    return sample


def _clear_mesh_materials(mesh):
    if hasattr(mesh.materials, "clear"):
        mesh.materials.clear()
        return
    while len(mesh.materials):
        mesh.materials.pop(index=len(mesh.materials) - 1)


def orient_faces_to_reference_normals(vertices, faces, reference_normals, face_loop_uvs=None):
    oriented_faces = []
    oriented_uvs = list(face_loop_uvs) if face_loop_uvs is not None else None
    for face_index, face in enumerate(faces):
        oriented_face = tuple(face)
        reference = Vector(reference_normals[face_index]) if face_index < len(reference_normals) else Vector((0.0, 0.0, 0.0))
        points = [Vector(vertices[index]) for index in oriented_face if 0 <= index < len(vertices)]
        geometric = _polygon_normal_3d(points)
        if reference.length > 1e-9 and geometric.length > 1e-9 and geometric.dot(reference) < 0.0:
            oriented_face = tuple(reversed(oriented_face))
            if oriented_uvs is not None and face_index < len(oriented_uvs) and oriented_uvs[face_index] is not None:
                oriented_uvs[face_index] = list(reversed(oriented_uvs[face_index]))
        oriented_faces.append(oriented_face)
    if oriented_uvs is None:
        return oriented_faces
    return oriented_faces, oriented_uvs


def _intact_quad_id(cache, index, triangle, clipped):
    """A clipped triangle can still have three corners. Require the original three."""
    ids = cache["quad_ids"]
    if ids and ids[index] >= 0 and (clipped == triangle or clipped == triangle[::-1]):
        return ids[index]
    return None


def _quad_keeps_diagonal(a, b, c, d):
    ac = c - a
    return (b - a).cross(ac).dot(ac.cross(d - a)) > 0.


def _restore_intact_quads(vertices, faces, flags, kept, quad_halves, offset_vectors, offset):
    """Reconstruct only paired, uncut halves of the same evaluated quad and source face."""
    pending = {}
    removed = set()
    displaced = [p + n * offset for p, n in zip(vertices, offset_vectors)] if offset else None
    for index, original in enumerate(kept):
        key = quad_halves.get(original)
        if key is None:
            continue
        first = pending.pop(key, None)
        if first is None:
            pending[key] = index
            continue
        left, right = faces[first], faces[index]
        if len(left) != 3 or len(right) != 3 or len(set(left + right)) != 4:
            continue
        # Rotate the boundary so Blender's 0-2 split reproduces the evaluated
        # diagonal, even for concave quads whose original split was 1-3.
        i = next(i for i, v in enumerate(left) if v not in right)
        j = next(j for j, v in enumerate(right) if v not in left)
        a, b, c, d = left[i - 1], left[i], left[(i + 1) % 3], right[j]
        if right[j - 1] != c or right[(j + 1) % 3] != a:
            continue
        # Set Position can fold tiny facets even when the undisplaced quad is safe.
        if not _quad_keeps_diagonal(vertices[a], vertices[b], vertices[c], vertices[d]):
            continue
        if displaced and not _quad_keeps_diagonal(displaced[a], displaced[b], displaced[c], displaced[d]):
            continue
        faces[first] = (a, b, c, d)
        removed.add(index)
    return ([face for i, face in enumerate(faces) if i not in removed],
            [flag for i, flag in enumerate(flags) if i not in removed])


def _write_topology_patch_mesh(
    mesh, vertices, faces, cut_flags, width, height, decal=None, face_normals=None, surface_coordinates=None,
    *, quad_halves=None,
):
    coordinates_by_position = (dict(zip(map(tuple, vertices), surface_coordinates))
                               if surface_coordinates is not None else None)
    kept = [] if quad_halves else None
    if face_normals is not None:
        vertices, faces, cut_flags, face_normals = merge_vertices_by_distance(
            vertices,
            faces,
            face_flags=cut_flags,
            face_normals=face_normals,
            kept_face_indices=kept,
        )
    else:
        vertices, faces, cut_flags = merge_vertices_by_distance(
            vertices,
            faces,
            face_flags=cut_flags,
            kept_face_indices=kept,
        )
    if face_normals is not None:
        faces = orient_faces_to_reference_normals(vertices, faces, face_normals)
    offset_vectors = topology_patch_offset_vectors(vertices, faces, face_normals)
    # Keep both facet normals in the corner offsets of twisted terrain quads.
    if quad_halves:
        offset = effective_projection_offset(decal, getattr(decal, "bam_decalit_offset", 0.)) if decal else 0.
        faces, cut_flags = _restore_intact_quads(
            vertices, faces, cut_flags, kept, quad_halves, offset_vectors, offset,
        )
    mesh.clear_geometry()
    _clear_mesh_materials(mesh)
    mesh.from_pydata([tuple(vertex) for vertex in vertices], [], faces)
    mesh.validate(clean_customdata=False)
    mesh.update()
    _write_topology_cut_region_attribute(mesh, cut_flags)
    _write_topology_offset_vector_attribute(mesh, offset_vectors)
    if not faces:
        return
    source_materials = list(getattr(getattr(decal, "data", None), "materials", ()))
    for material in source_materials:
        mesh.materials.append(material)
    uv_layer = mesh.uv_layers.new(name=_decal_patch_uv_name(decal))
    sample_surface = _decal_source_surface_sampler(decal, width, height)
    samples = [vertex.co for vertex in mesh.vertices]
    if coordinates_by_position is not None:
        samples = [coordinates_by_position.get(tuple(point), point) for point in samples]
    for polygon in mesh.polygons:
        center = Vector((0.0, 0.0, 0.0))
        for vertex_index in polygon.vertices:
            center += samples[vertex_index]
        center /= max(len(polygon.vertices), 1)
        _center_uv, material_index = sample_surface(center)
        if source_materials:
            polygon.material_index = max(0, min(int(material_index), len(source_materials) - 1))
        for loop_index in polygon.loop_indices:
            point = samples[mesh.loops[loop_index].vertex_index]
            uv, _material_index = sample_surface(point, preferred_material_index=polygon.material_index)
            uv_layer.data[loop_index].uv = uv


def _decal_patch_uv_name(decal):
    if decal is not None and decal.get(PROP_ATLAS_PIVOT) is not None:
        layer = _active_uv_layer(decal.data)
        if layer is not None:
            return layer.name
    return "UVMap"


def build_topology_patch_arrays(target, decal, width, height, cage, depsgraph=None, *, quad_halves=None):
    if target is None or decal is None or getattr(target, "type", None) != "MESH":
        return [], [], [], []
    cache = _target_topology_cache(target, depsgraph, use_loop_triangles=target_triangulation_enabled())
    footprint_polygons = _decal_source_footprint_polygons(decal)
    vertices = []
    faces = []
    cut_flags = []
    face_normals = []
    target_matrix = target.matrix_world
    to_decal_local = decal.matrix_world.inverted_safe() @ target_matrix
    to_target_local = target_matrix.inverted_safe() @ decal.matrix_world
    center = decal_footprint_center(decal, width, height)
    query_min, query_max = _decal_prism_target_bounds(to_target_local, width, height, cage, center)
    cache_vertices = cache.get("vertices", ())
    cache_polygons = cache.get("polygons", ())
    allow_backface = decal_backface_value(decal, True)
    for polygon_index in _candidate_topology_polygon_indices(cache, query_min, query_max):
        polygon = cache_polygons[polygon_index]
        local_polygon = [to_decal_local @ cache_vertices[index] for index in polygon]
        local_normal = _polygon_normal_3d(local_polygon)
        if not allow_backface and local_normal.z < -1e-6:
            continue
        clipped = clip_polygon_to_decal_prism(local_polygon, width, height, cage, center)
        if len(clipped) < 3:
            continue
        quad = _intact_quad_id(cache, polygon_index, local_polygon, clipped)
        for source, outline in enumerate(footprint_polygons or (None,)):
            clipped_part = clip_polygon_to_source_footprint(clipped, outline) if outline else clipped
            if len(clipped_part) < 3:
                continue
            if quad_halves is not None and quad is not None and clipped_part == clipped:
                quad_halves[len(faces)] = (quad, source)
            cut_flags.append(topology_cut_region_flag(local_polygon, clipped_part, width, height, cage, center))
            face_normals.append(local_normal.copy())
            base_index = len(vertices)
            vertices.extend(clipped_part)
            faces.append(tuple(range(base_index, base_index + len(clipped_part))))
    return vertices, faces, cut_flags, face_normals


def build_surface_uv_patch_arrays(target, decal, width, height, cage, depsgraph=None, *, quad_halves=None):
    """Clip the atlas shape in the developed surface coordinates, then lift it to 3D."""
    if target is None or decal is None or target.type != "MESH":
        return None
    cache = _target_topology_cache(target, depsgraph, use_loop_triangles=target_triangulation_enabled())
    center = decal_footprint_center(decal, width, height)
    target_matrix, decal_matrix = target.matrix_world, decal.matrix_world
    to_decal = decal_matrix.inverted_safe() @ target_matrix
    to_target = target_matrix.inverted_safe() @ decal_matrix
    capture_width, capture_height = width * 1.25, height * 1.25
    query = _decal_prism_target_bounds(to_target, capture_width, capture_height, cage, center)
    allow_backface = decal_backface_value(decal, True)
    points, triangles, normals = [], [], []
    captured_quads = {}
    for index in _candidate_topology_polygon_indices(cache, *query):
        polygon = [to_decal @ cache["vertices"][vertex] for vertex in cache["polygons"][index]]
        normal = _polygon_normal_3d(polygon)
        if normal.length_squared < .5 or (not allow_backface and normal.z < -1.e-6):
            continue
        clipped = clip_polygon_to_decal_prism(polygon, capture_width, capture_height, cage, center)
        if not clipped:
            continue
        quad = _intact_quad_id(cache, index, polygon, clipped)
        for indices in tessellate_polygon([clipped]):
            a, b, c = (clipped[i] for i in indices)
            direction = (b - a).cross(c - a)
            if direction.length <= 1.e-9:
                continue
            start = len(points)
            points.extend((a, b, c) if direction.dot(normal) > 0 else (a, c, b))
            if quad is not None:
                captured_quads[len(triangles)] = quad
            triangles.append((start, start + 1, start + 2))
            normals.append(normal)

    kept = []
    points, triangles, normals = merge_vertices_by_distance(
        points, triangles, face_normals=normals, kept_face_indices=kept,
    )
    charts = develop_surface(points, triangles, normals)
    if charts is None:
        return None

    source_polygons = _decal_source_footprint_polygons(decal)
    if not source_polygons:
        x, y = center
        u, v = width * .5, height * .5
        source_polygons = [((x - u, y - v), (x + u, y - v), (x + u, y + v), (x - u, y + v))]
    source_bounds = [tuple((min(axis), max(axis)) for axis in zip(*poly)) for poly in source_polygons]
    vertices, faces, flags, face_normals, surface_coordinates = [], [], [], [], []
    for index, triangle in enumerate(triangles):
        coordinates, valid = charts[index]
        chart = [Vector((*point, 0.)) for point in coordinates]
        a, b, c = chart
        ab, ac = (b - a).to_2d(), (c - a).to_2d()
        determinant = ab.cross(ac)
        bounds = tuple((min(axis), max(axis)) for axis in zip(*coordinates))
        p, q, r = (points[vertex] for vertex in triangle)
        quad = captured_quads.get(kept[index])
        for source, (outline, outline_bounds) in enumerate(zip(source_polygons, source_bounds)):
            if any(lo > other_hi + 1.e-7 or hi < other_lo - 1.e-7
                   for (lo, hi), (other_lo, other_hi) in zip(bounds, outline_bounds)):
                continue
            if abs(determinant) <= 1.e-12:
                return None
            clipped = clip_polygon_to_source_footprint(chart, outline)
            if len(clipped) < 3 or abs(_polygon_signed_area(clipped)) <= 1.e-12:
                continue
            if not valid:
                return None
            start = len(vertices)
            for point in clipped:
                relative = (point - a).to_2d()
                vertices.append(p + (q - p) * (relative.cross(ac) / determinant)
                                + (r - p) * (ab.cross(relative) / determinant))
            surface_coordinates.extend(clipped)
            if quad_halves is not None and quad is not None and clipped == chart:
                quad_halves[len(faces)] = (quad, source)
            faces.append(tuple(range(start, len(vertices))))
            flags.append(len(clipped) > 4)
            face_normals.append(normals[index])
    return (vertices, faces, flags, face_normals, surface_coordinates) if faces else None


def surface_uv_enabled():
    from ..core.BAM_properties import preference_default

    return preference_default("bam_decalit_surface_uv_projection", True)


def target_triangulation_enabled():
    from ..core.BAM_properties import preference_default

    return preference_default("bam_decalit_target_triangulation", True)


def sync_decal_topology_patch(context, decal, target, cage):
    patch = ensure_decal_topology_patch_object(context, decal)
    width = float(decal.get(PROP_WIDTH, getattr(context.scene, "bam_decalit_width", 1.0)))
    height = float(decal.get(PROP_HEIGHT, getattr(context.scene, "bam_decalit_height", 1.0)))
    depsgraph = context.evaluated_depsgraph_get()
    patch_arrays = None
    surface_coordinates = None
    quad_halves = {}
    if decal.get(PROP_SURFACE_UV_VERSION) == SURFACE_UV_VERSION and surface_uv_enabled():
        patch_arrays = build_surface_uv_patch_arrays(
            target, decal, width, height, cage, depsgraph, quad_halves=quad_halves,
        )
    if patch_arrays is None:
        quad_halves.clear()
        vertices, faces, cut_flags, face_normals = build_topology_patch_arrays(
            target, decal, width, height, cage, depsgraph, quad_halves=quad_halves,
        )
    else:
        vertices, faces, cut_flags, face_normals, surface_coordinates = patch_arrays
    _write_topology_patch_mesh(
        patch.data, vertices, faces, cut_flags, width, height, decal=decal, face_normals=face_normals,
        surface_coordinates=surface_coordinates, quad_halves=quad_halves,
    )
    _setup_topology_patch_object(decal, patch)
    return patch


