import math

import bpy
from mathutils import Vector

from .BAM_operator_constants import (
    PROP_HEIGHT,
    PROP_WIDTH,
    TOPOLOGY_PATCH_MERGE_DISTANCE,
    decal_backface_value,
    decal_footprint_center,
)
from .BAM_surface import raycast_object_world
from .BAM_topology import (
    _active_uv_layer,
    _bounded_corner_offset_vector,
    _candidate_topology_polygon_indices,
    _barycentric_2d,
    _clean_3d_polygon,
    _clear_mesh_materials,
    _decal_patch_uv_name,
    _decal_prism_target_bounds,
    _decal_source_surface_sampler,
    _neighbor_bucket_keys,
    _polygon_normal_3d,
    _polygon_signed_area,
    _setup_topology_patch_object,
    _target_topology_cache,
    _triangulate_polygon_indices,
    _uv_bounds,
    _write_topology_cut_region_attribute,
    _write_topology_offset_vector_attribute,
    clip_polygon_to_decal_prism,
    clip_polygon_to_source_footprint,
    ensure_decal_topology_patch_object,
    merge_vertices_by_distance,
    orient_faces_to_reference_normals,
    topology_cut_region_flag,
    topology_patch_offset_vectors,
)
from ..projection.BAM_projection_nodes import (
    BAM_DECAL_FLIP_X_PROP,
    BAM_DECAL_FLIP_Y_PROP,
    VOLUME_CONTACT_EPSILON,
    VOLUME_NORMAL_ATTRIBUTE,
    VOLUME_NORMAL_TRANSFER_VERTEX_GROUP,
    VOLUME_REGION_ATTRIBUTE,
)


def _normalized_vector(vector, fallback=(0.0, 0.0, 1.0)):
    vector = Vector(vector)
    if vector.length <= 1e-9:
        return Vector(fallback)
    vector.normalize()
    return vector


def _contact_footprint_polygons(decal, epsilon=VOLUME_CONTACT_EPSILON):
    mesh = getattr(decal, "data", None)
    if mesh is None:
        return []
    polygons = []
    for polygon in mesh.polygons:
        if not all(abs(float(mesh.vertices[index].co.z)) <= float(epsilon) for index in polygon.vertices):
            continue
        points = [Vector((mesh.vertices[index].co.x, mesh.vertices[index].co.y)) for index in polygon.vertices]
        if abs(_polygon_signed_area(points)) <= 1e-12:
            continue
        if _polygon_signed_area(points) < 0.0:
            points.reverse()
        polygons.append(tuple(points))
    return polygons


def _volume_source_polygons(mesh, epsilon=VOLUME_CONTACT_EPSILON):
    if mesh is None:
        return []
    return [
        polygon
        for polygon in mesh.polygons
        if any(float(mesh.vertices[index].co.z) > float(epsilon) for index in polygon.vertices)
    ]


def _build_contact_patch_arrays(target, decal, width, height, cage, depsgraph=None):
    if target is None or decal is None or getattr(target, "type", None) != "MESH":
        return [], [], [], []
    footprint_polygons = _contact_footprint_polygons(decal)
    if not footprint_polygons:
        return [], [], [], []

    cache = _target_topology_cache(target, depsgraph)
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
        for footprint_polygon in footprint_polygons:
            clipped_part = clip_polygon_to_source_footprint(clipped, footprint_polygon)
            if len(clipped_part) < 3:
                continue
            cut_flags.append(topology_cut_region_flag(local_polygon, clipped_part, width, height, cage, center))
            face_normals.append(local_normal.copy())
            base_index = len(vertices)
            vertices.extend(clipped_part)
            faces.append(tuple(range(base_index, base_index + len(clipped_part))))
    return vertices, faces, cut_flags, face_normals


def _volume_source_uv_flipper(decal, mesh):
    uv_layer = _active_uv_layer(mesh)
    min_u, max_u, min_v, max_v = _uv_bounds(uv_layer)
    flip_x = bool(decal.get(BAM_DECAL_FLIP_X_PROP, False)) if decal is not None else False
    flip_y = bool(decal.get(BAM_DECAL_FLIP_Y_PROP, False)) if decal is not None else False

    def apply(uv):
        u, v = uv
        if flip_x:
            u = min_u + max_u - u
        if flip_y:
            v = min_v + max_v - v
        return float(u), float(v)

    return apply


def _source_uvs_for_polygon(mesh, polygon, decal=None):
    uv_layer = _active_uv_layer(mesh)
    if uv_layer is None:
        uvs = [(0.0, 0.0)] * len(polygon.loop_indices)
    else:
        uvs = [
            (
                float(uv_layer.data[loop_index].uv.x),
                float(uv_layer.data[loop_index].uv.y),
            )
            for loop_index in polygon.loop_indices
        ]
    if decal is None:
        return uvs
    apply_uv_flip = _volume_source_uv_flipper(decal, mesh)
    return [apply_uv_flip(uv) for uv in uvs]


def _source_face_xy_footprint(mesh, polygon):
    points = [Vector((mesh.vertices[index].co.x, mesh.vertices[index].co.y)) for index in polygon.vertices]
    if abs(_polygon_signed_area(points)) <= 1e-12:
        return []
    return points


def _source_face_height_uv_sampler(mesh, polygon, decal=None):
    local_points = [mesh.vertices[index].co.copy() for index in polygon.vertices]
    polygon_uvs = [Vector(uv) for uv in _source_uvs_for_polygon(mesh, polygon, decal=decal)]
    triangles = []
    for tri_indices in _triangulate_polygon_indices(local_points):
        tri_points = [Vector((local_points[index].x, local_points[index].y)) for index in tri_indices]
        if abs((tri_points[1] - tri_points[0]).cross(tri_points[2] - tri_points[0])) <= 1e-12:
            continue
        triangles.append(
            (
                tuple(tri_points),
                tuple(float(local_points[index].z) for index in tri_indices),
                tuple(polygon_uvs[index].copy() for index in tri_indices),
            )
        )

    def sample(point):
        point_2d = Vector((point.x, point.y))
        for tri_points, tri_zs, tri_uvs in triangles:
            weights = _barycentric_2d(point_2d, tri_points, epsilon=1e-5)
            if weights is None:
                continue
            u, v, w = weights
            height = max(tri_zs[0], 0.0) * u + max(tri_zs[1], 0.0) * v + max(tri_zs[2], 0.0) * w
            uv = tri_uvs[0] * u + tri_uvs[1] * v + tri_uvs[2] * w
            return float(height), (float(uv.x), float(uv.y))
        nearest_index = min(
            range(len(local_points)),
            key=lambda index: (Vector((local_points[index].x, local_points[index].y)) - point_2d).length_squared,
        )
        uv = polygon_uvs[nearest_index] if nearest_index < len(polygon_uvs) else Vector((0.0, 0.0))
        return max(float(local_points[nearest_index].z), 0.0), (float(uv.x), float(uv.y))

    return sample


def _merge_volume_face_arrays(
    base_vertices,
    faces,
    cut_flags,
    face_normals,
    vertex_heights,
    face_loop_uvs,
    face_material_indices,
    distance=TOPOLOGY_PATCH_MERGE_DISTANCE,
):
    distance = max(float(distance), 1e-9)
    inverse = 1.0 / distance
    buckets = {}
    merged_base_vertices = []
    merged_heights = []
    remap = []
    for vertex_index, vertex in enumerate(base_vertices):
        point = Vector(vertex)
        height = float(vertex_heights[vertex_index]) if vertex_index < len(vertex_heights) else 0.0
        bucket_key = (
            math.floor(point.x * inverse),
            math.floor(point.y * inverse),
            math.floor(point.z * inverse),
        )
        merged_index = None
        for neighbor_key in _neighbor_bucket_keys(bucket_key):
            for candidate_index in buckets.get(neighbor_key, ()):
                if (point - merged_base_vertices[candidate_index]).length > distance:
                    continue
                if abs(height - merged_heights[candidate_index]) > distance:
                    continue
                merged_index = candidate_index
                merged_heights[candidate_index] = max(merged_heights[candidate_index], height)
                break
            if merged_index is not None:
                break
        if merged_index is None:
            merged_index = len(merged_base_vertices)
            merged_base_vertices.append(point)
            merged_heights.append(height)
            buckets.setdefault(bucket_key, []).append(merged_index)
        remap.append(merged_index)

    merged_faces = []
    merged_cut_flags = []
    merged_face_normals = []
    merged_face_loop_uvs = []
    merged_face_material_indices = []
    for face_index, face in enumerate(faces):
        source_uvs = face_loop_uvs[face_index] if face_index < len(face_loop_uvs) and face_loop_uvs[face_index] else ()
        mapped_face = []
        mapped_uvs = []
        for loop_index, vertex_index in enumerate(face):
            if vertex_index < 0 or vertex_index >= len(remap):
                continue
            mapped_index = remap[vertex_index]
            uv = source_uvs[loop_index] if loop_index < len(source_uvs) else (0.0, 0.0)
            if mapped_face and mapped_face[-1] == mapped_index:
                continue
            mapped_face.append(mapped_index)
            mapped_uvs.append(uv)
        if len(mapped_face) > 2 and mapped_face[0] == mapped_face[-1]:
            mapped_face.pop()
            mapped_uvs.pop()
        if len(set(mapped_face)) < 3:
            continue
        merged_faces.append(tuple(mapped_face))
        merged_cut_flags.append(bool(cut_flags[face_index]) if face_index < len(cut_flags) else False)
        merged_face_normals.append(Vector(face_normals[face_index]) if face_index < len(face_normals) else Vector((0.0, 0.0, 1.0)))
        merged_face_loop_uvs.append(mapped_uvs)
        merged_face_material_indices.append(
            int(face_material_indices[face_index]) if face_index < len(face_material_indices) else 0
        )

    offset_vectors = topology_patch_offset_vectors(merged_base_vertices, merged_faces, merged_face_normals)
    projected_vertices = [
        base_vertex + offset_vectors[index] * merged_heights[index]
        for index, base_vertex in enumerate(merged_base_vertices)
    ]
    normal_vectors = topology_patch_offset_vectors(projected_vertices, merged_faces)
    return (
        projected_vertices,
        merged_faces,
        merged_cut_flags,
        offset_vectors,
        normal_vectors,
        merged_face_loop_uvs,
        merged_face_material_indices,
    )


def _merged_normal(vectors):
    if not vectors:
        return Vector((0.0, 0.0, 1.0))
    average = Vector((0.0, 0.0, 0.0))
    fallback = Vector(vectors[0])
    for vector in vectors:
        average += _normalized_vector(vector)
    return _normalized_vector(average, fallback=fallback)


def _merge_volume_patch_arrays(
    vertices,
    faces,
    cut_flags,
    region_flags,
    offset_vectors,
    normal_vectors,
    face_loop_uvs,
    face_material_indices,
    distance=TOPOLOGY_PATCH_MERGE_DISTANCE,
):
    distance = max(float(distance), 1e-9)
    inverse = 1.0 / distance
    buckets = {}
    merged_vertices = []
    merged_offset_sources = []
    merged_normal_sources = []
    remap = []

    for vertex_index, vertex in enumerate(vertices):
        point = Vector(vertex)
        bucket_key = (
            math.floor(point.x * inverse),
            math.floor(point.y * inverse),
            math.floor(point.z * inverse),
        )
        merged_index = None
        for neighbor_key in _neighbor_bucket_keys(bucket_key):
            for candidate_index in buckets.get(neighbor_key, ()):
                if (point - merged_vertices[candidate_index]).length <= distance:
                    merged_index = candidate_index
                    break
            if merged_index is not None:
                break
        if merged_index is None:
            merged_index = len(merged_vertices)
            merged_vertices.append(point)
            merged_offset_sources.append([])
            merged_normal_sources.append([])
            buckets.setdefault(bucket_key, []).append(merged_index)
        if vertex_index < len(offset_vectors):
            merged_offset_sources[merged_index].append(Vector(offset_vectors[vertex_index]))
        if vertex_index < len(normal_vectors):
            merged_normal_sources[merged_index].append(Vector(normal_vectors[vertex_index]))
        remap.append(merged_index)

    merged_faces = []
    merged_cut_flags = []
    merged_region_flags = []
    merged_face_loop_uvs = []
    merged_face_material_indices = []
    for face_index, face in enumerate(faces):
        source_uvs = face_loop_uvs[face_index] if face_index < len(face_loop_uvs) else None
        has_uvs = source_uvs is not None
        mapped_face = []
        mapped_uvs = [] if has_uvs else None
        for loop_index, vertex_index in enumerate(face):
            if vertex_index < 0 or vertex_index >= len(remap):
                continue
            mapped_index = remap[vertex_index]
            if mapped_face and mapped_face[-1] == mapped_index:
                continue
            mapped_face.append(mapped_index)
            if has_uvs:
                mapped_uvs.append(source_uvs[loop_index] if loop_index < len(source_uvs) else (0.0, 0.0))
        if len(mapped_face) > 2 and mapped_face[0] == mapped_face[-1]:
            mapped_face.pop()
            if has_uvs:
                mapped_uvs.pop()
        if len(set(mapped_face)) < 3:
            continue
        merged_faces.append(tuple(mapped_face))
        merged_cut_flags.append(bool(cut_flags[face_index]) if face_index < len(cut_flags) else False)
        merged_region_flags.append(bool(region_flags[face_index]) if face_index < len(region_flags) else False)
        merged_face_loop_uvs.append(mapped_uvs)
        merged_face_material_indices.append(
            int(face_material_indices[face_index]) if face_index < len(face_material_indices) else 0
        )

    merged_offset_vectors = [
        _bounded_corner_offset_vector(vectors) if vectors else Vector((0.0, 0.0, 1.0))
        for vectors in merged_offset_sources
    ]
    merged_normal_vectors = [_merged_normal(vectors) for vectors in merged_normal_sources]
    return (
        merged_vertices,
        merged_faces,
        merged_cut_flags,
        merged_region_flags,
        merged_offset_vectors,
        merged_normal_vectors,
        merged_face_loop_uvs,
        merged_face_material_indices,
    )


def _raycast_volume_vertex(target, decal, local_point, cage, depsgraph=None, backface=True):
    local_point = Vector(local_point)
    height = max(float(local_point.z), 0.0)
    depth = max(float(cage), 0.001)
    local_origin = Vector((local_point.x, local_point.y, height + depth + 0.001))
    origin = decal.matrix_world @ local_origin
    direction = decal.matrix_world.to_3x3() @ Vector((0.0, 0.0, -1.0))
    if direction.length <= 1e-9:
        direction = Vector((0.0, 0.0, -1.0))
    direction.normalize()
    hit, hit_location, hit_normal, _face_index, _obj, _matrix = raycast_object_world(
        target,
        origin,
        direction,
        distance=max(depth * 4.0 + height + 0.01, 10000.0),
        depsgraph=depsgraph,
    )
    if not hit:
        return False, local_point.copy(), Vector((0.0, 0.0, 1.0))
    to_local = decal.matrix_world.inverted_safe()
    hit_local = to_local @ hit_location
    normal_local = to_local.to_3x3() @ hit_normal
    normal_local = _normalized_vector(normal_local)
    if not bool(backface) and normal_local.z < -1e-6:
        return False, local_point.copy(), Vector((0.0, 0.0, 1.0))
    return True, hit_local + normal_local * height, normal_local


def _append_target_topology_volume_face(
    *,
    target,
    decal,
    source_polygon,
    width,
    height,
    cage,
    depsgraph,
    vertices,
    faces,
    cut_flags,
    region_flags,
    offset_vectors,
    normal_vectors,
    face_loop_uvs,
    face_material_indices,
    backface=True,
):
    mesh = getattr(decal, "data", None)
    footprint = _source_face_xy_footprint(mesh, source_polygon)
    if len(footprint) < 3:
        return 0

    sample_source = _source_face_height_uv_sampler(mesh, source_polygon, decal=decal)
    cache = _target_topology_cache(target, depsgraph)
    target_matrix = target.matrix_world
    to_decal_local = decal.matrix_world.inverted_safe() @ target_matrix
    to_target_local = target_matrix.inverted_safe() @ decal.matrix_world
    center = decal_footprint_center(decal, width, height)
    query_min, query_max = _decal_prism_target_bounds(to_target_local, width, height, cage, center)
    cache_vertices = cache.get("vertices", ())
    cache_polygons = cache.get("polygons", ())
    allow_backface = bool(backface)
    base_vertices = []
    base_faces = []
    base_cut_flags = []
    base_face_normals = []
    vertex_heights = []
    volume_face_loop_uvs = []
    volume_face_material_indices = []

    for polygon_index in _candidate_topology_polygon_indices(cache, query_min, query_max):
        target_polygon = cache_polygons[polygon_index]
        local_polygon = [to_decal_local @ cache_vertices[index] for index in target_polygon]
        target_normal = _normalized_vector(_polygon_normal_3d(local_polygon))
        if not allow_backface and target_normal.z < -1e-6:
            continue
        clipped = clip_polygon_to_decal_prism(local_polygon, width, height, cage, center)
        if len(clipped) < 3:
            continue
        clipped_part = clip_polygon_to_source_footprint(clipped, footprint)
        if len(clipped_part) < 3:
            continue

        projected_uvs = []
        heights = []
        for point in clipped_part:
            source_height, source_uv = sample_source(point)
            heights.append(source_height)
            projected_uvs.append(source_uv)
        base_index = len(base_vertices)
        base_vertices.extend(clipped_part)
        vertex_heights.extend(heights)
        base_faces.append(tuple(range(base_index, base_index + len(clipped_part))))
        base_cut_flags.append(topology_cut_region_flag(local_polygon, clipped_part, width, height, cage, center))
        base_face_normals.append(target_normal.copy())
        volume_face_loop_uvs.append(projected_uvs)
        volume_face_material_indices.append(int(source_polygon.material_index))

    if not base_faces:
        return 0

    (
        projected_vertices,
        welded_faces,
        welded_cut_flags,
        welded_offset_vectors,
        welded_normal_vectors,
        welded_face_loop_uvs,
        welded_face_material_indices,
    ) = _merge_volume_face_arrays(
        base_vertices,
        base_faces,
        base_cut_flags,
        base_face_normals,
        vertex_heights,
        volume_face_loop_uvs,
        volume_face_material_indices,
    )
    if not welded_faces:
        return 0

    base_index = len(vertices)
    vertices.extend(projected_vertices)
    faces.extend(tuple(base_index + index for index in face) for face in welded_faces)
    cut_flags.extend(welded_cut_flags)
    region_flags.extend([True] * len(welded_faces))
    offset_vectors.extend(welded_offset_vectors)
    normal_vectors.extend(welded_normal_vectors)
    face_loop_uvs.extend(welded_face_loop_uvs)
    face_material_indices.extend(welded_face_material_indices)
    return len(welded_faces)


def _append_volume_faces(
    *,
    target,
    decal,
    cage,
    trim,
    depsgraph,
    width,
    height,
    vertices,
    faces,
    cut_flags,
    region_flags,
    offset_vectors,
    normal_vectors,
    face_loop_uvs,
    face_material_indices,
    backface=True,
):
    mesh = getattr(decal, "data", None)
    if mesh is None:
        return
    for polygon in _volume_source_polygons(mesh):
        if _append_target_topology_volume_face(
            target=target,
            decal=decal,
            source_polygon=polygon,
            width=width,
            height=height,
            cage=cage,
            depsgraph=depsgraph,
            vertices=vertices,
            faces=faces,
            cut_flags=cut_flags,
            region_flags=region_flags,
            offset_vectors=offset_vectors,
            normal_vectors=normal_vectors,
            face_loop_uvs=face_loop_uvs,
            face_material_indices=face_material_indices,
            backface=backface,
        ):
            continue
        projected_vertices = []
        projected_normals = []
        all_hit = True
        for vertex_index in polygon.vertices:
            hit, local_position, local_normal = _raycast_volume_vertex(
                target,
                decal,
                mesh.vertices[vertex_index].co,
                cage,
                depsgraph=depsgraph,
                backface=backface,
            )
            if not hit:
                all_hit = False
            projected_vertices.append(local_position)
            projected_normals.append(local_normal)
        if not all_hit and trim:
            continue
        projected_vertices = _clean_3d_polygon(projected_vertices)
        if len(projected_vertices) < 3:
            continue
        source_normal = _polygon_normal_3d([mesh.vertices[index].co for index in polygon.vertices])
        projected_normal = _polygon_normal_3d(projected_vertices)
        if projected_normal.length <= 1e-9:
            projected_normal = source_normal
        projected_normal = _normalized_vector(projected_normal)
        base_index = len(vertices)
        vertices.extend(projected_vertices)
        faces.append(tuple(range(base_index, base_index + len(projected_vertices))))
        cut_flags.append(False)
        region_flags.append(True)
        offset_vectors.extend(projected_normals[: len(projected_vertices)])
        normal_vectors.extend([projected_normal.copy() for _point in projected_vertices])
        face_loop_uvs.append(_source_uvs_for_polygon(mesh, polygon, decal=decal)[: len(projected_vertices)])
        face_material_indices.append(int(polygon.material_index))


def _write_volume_region_attribute(mesh, region_flags):
    existing = mesh.attributes.get(VOLUME_REGION_ATTRIBUTE)
    if existing is not None:
        mesh.attributes.remove(existing)
    if not mesh.polygons:
        return
    attribute = mesh.attributes.new(VOLUME_REGION_ATTRIBUTE, "BOOLEAN", "FACE")
    for index, value in enumerate(region_flags[: len(attribute.data)]):
        attribute.data[index].value = bool(value)


def _write_volume_normal_attribute(mesh, vectors):
    existing = mesh.attributes.get(VOLUME_NORMAL_ATTRIBUTE)
    if existing is not None:
        mesh.attributes.remove(existing)
    if not mesh.vertices:
        return
    attribute = mesh.attributes.new(VOLUME_NORMAL_ATTRIBUTE, "FLOAT_VECTOR", "POINT")
    for index, vector in enumerate(vectors[: len(attribute.data)]):
        attribute.data[index].vector = _normalized_vector(vector)


def _clear_vertex_group(obj, name):
    group = obj.vertex_groups.get(name) if obj is not None else None
    if group is not None:
        obj.vertex_groups.remove(group)


def _write_volume_normal_transfer_vertex_group(obj, region_flags):
    if obj is None or getattr(obj, "type", None) != "MESH":
        return
    mesh = obj.data
    _clear_vertex_group(obj, VOLUME_NORMAL_TRANSFER_VERTEX_GROUP)
    existing_attribute = mesh.attributes.get(VOLUME_NORMAL_TRANSFER_VERTEX_GROUP)
    if existing_attribute is not None:
        mesh.attributes.remove(existing_attribute)
    if not mesh.vertices or not mesh.polygons:
        return

    flat_vertices = set()
    volume_vertices = set()
    for face_index, polygon in enumerate(mesh.polygons):
        vertices = set(polygon.vertices)
        if bool(region_flags[face_index]) if face_index < len(region_flags) else False:
            volume_vertices.update(vertices)
        else:
            flat_vertices.update(vertices)
    masked_vertices = sorted(flat_vertices - volume_vertices)

    attribute = mesh.attributes.new(VOLUME_NORMAL_TRANSFER_VERTEX_GROUP, "FLOAT", "POINT")
    for index, item in enumerate(attribute.data):
        item.value = 1.0 if index in masked_vertices else 0.0
    if not masked_vertices:
        return
    group = obj.vertex_groups.new(name=VOLUME_NORMAL_TRANSFER_VERTEX_GROUP)
    group.add(masked_vertices, 1.0, "REPLACE")


def _clamped_material_index(index, material_count):
    if material_count <= 0:
        return 0
    return max(0, min(int(index), material_count - 1))


def _write_volume_patch_mesh(
    mesh,
    vertices,
    faces,
    cut_flags,
    region_flags,
    offset_vectors,
    normal_vectors,
    face_loop_uvs,
    face_material_indices,
    width,
    height,
    decal=None,
):
    face_reference_normals = []
    for face in faces:
        reference = Vector((0.0, 0.0, 0.0))
        for vertex_index in face:
            if 0 <= vertex_index < len(offset_vectors):
                reference += _normalized_vector(offset_vectors[vertex_index])
        if reference.length <= 1e-9:
            for vertex_index in face:
                if 0 <= vertex_index < len(normal_vectors):
                    reference += _normalized_vector(normal_vectors[vertex_index])
        if reference.length > 1e-9:
            reference.normalize()
        face_reference_normals.append(reference)
    faces, face_loop_uvs = orient_faces_to_reference_normals(
        vertices,
        faces,
        face_reference_normals,
        face_loop_uvs=face_loop_uvs,
    )
    mesh.clear_geometry()
    _clear_mesh_materials(mesh)
    mesh.from_pydata([tuple(vertex) for vertex in vertices], [], faces)
    mesh.validate(clean_customdata=False)
    mesh.update()
    _write_topology_cut_region_attribute(mesh, cut_flags)
    _write_topology_offset_vector_attribute(mesh, offset_vectors)
    _write_volume_region_attribute(mesh, region_flags)
    _write_volume_normal_attribute(mesh, normal_vectors)
    if not faces:
        return

    source_materials = list(getattr(getattr(decal, "data", None), "materials", ()))
    for material in source_materials:
        mesh.materials.append(material)
    uv_layer = mesh.uv_layers.new(name=_decal_patch_uv_name(decal))
    sample_surface = _decal_source_surface_sampler(decal, width, height)
    material_count = len(source_materials)

    for face_index, polygon in enumerate(mesh.polygons):
        is_volume = bool(region_flags[face_index]) if face_index < len(region_flags) else False
        if is_volume:
            polygon.material_index = _clamped_material_index(face_material_indices[face_index], material_count)
            for loop_index, uv in zip(polygon.loop_indices, face_loop_uvs[face_index]):
                uv_layer.data[loop_index].uv = uv
            continue

        center = Vector((0.0, 0.0, 0.0))
        for vertex_index in polygon.vertices:
            center += mesh.vertices[vertex_index].co
        center /= max(len(polygon.vertices), 1)
        _center_uv, material_index = sample_surface(center)
        polygon.material_index = _clamped_material_index(material_index, material_count)
        for loop_index in polygon.loop_indices:
            vertex = mesh.vertices[mesh.loops[loop_index].vertex_index]
            uv, _material_index = sample_surface(vertex.co, preferred_material_index=polygon.material_index)
            uv_layer.data[loop_index].uv = uv


def build_volume_patch_arrays(target, decal, width, height, cage, offset=0.0, trim=False, depsgraph=None, backface=True):
    del offset
    flat_vertices, flat_faces, flat_cut_flags, flat_face_normals = _build_contact_patch_arrays(
        target,
        decal,
        width,
        height,
        cage,
        depsgraph=depsgraph,
    )
    if flat_face_normals:
        vertices, faces, cut_flags, flat_face_normals = merge_vertices_by_distance(
            flat_vertices,
            flat_faces,
            face_flags=flat_cut_flags,
            face_normals=flat_face_normals,
        )
    else:
        vertices, faces, cut_flags = merge_vertices_by_distance(
            flat_vertices,
            flat_faces,
            face_flags=flat_cut_flags,
        )
    offset_vectors = topology_patch_offset_vectors(vertices, faces, flat_face_normals)
    normal_vectors = [vector.copy() for vector in offset_vectors]
    region_flags = [False] * len(faces)
    face_loop_uvs = [None] * len(faces)
    face_material_indices = [0] * len(faces)

    _append_volume_faces(
        target=target,
        decal=decal,
        cage=cage,
        trim=trim,
        depsgraph=depsgraph,
        width=width,
        height=height,
        vertices=vertices,
        faces=faces,
        cut_flags=cut_flags,
        region_flags=region_flags,
        offset_vectors=offset_vectors,
        normal_vectors=normal_vectors,
        face_loop_uvs=face_loop_uvs,
        face_material_indices=face_material_indices,
        backface=backface,
    )
    return _merge_volume_patch_arrays(
        vertices,
        faces,
        cut_flags,
        region_flags,
        offset_vectors,
        normal_vectors,
        face_loop_uvs,
        face_material_indices,
    )


def sync_decal_volume_patch(context, decal, target, cage, offset=0.0, trim=False, backface=True):
    patch = ensure_decal_topology_patch_object(context, decal)
    width = float(decal.get(PROP_WIDTH, getattr(context.scene, "bam_decalit_width", 1.0)))
    height = float(decal.get(PROP_HEIGHT, getattr(context.scene, "bam_decalit_height", 1.0)))
    data = build_volume_patch_arrays(
        target,
        decal,
        width,
        height,
        cage,
        offset=offset,
        trim=trim,
        depsgraph=context.evaluated_depsgraph_get(),
        backface=backface,
    )
    _write_volume_patch_mesh(
        patch.data,
        *data,
        width,
        height,
        decal=decal,
    )
    _write_volume_normal_transfer_vertex_group(patch, data[3])
    _setup_topology_patch_object(decal, patch)
    return patch
