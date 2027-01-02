import bpy
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector
from mathutils.geometry import tessellate_polygon

from ..core.BAM_decal_names import decal_name, unique_decal_name
from ..overlay.BAM_overlay import overlay_display_matrix
from .BAM_object_utils import _link_object, disable_decal_shadow_visibility, tag_realtime_projection_update
from .BAM_operator_constants import decal_data_collection_name, PROP_CARVE_CUTTER, PROP_CARVE_HELPER
from ..projection.BAM_projection_nodes import set_projection_carve_objects


def _decal_carve_object(decal, prop_name):
    if decal is None:
        return None
    name = decal.get(prop_name)
    if not name:
        return None
    obj = bpy.data.objects.get(name)
    if obj is None or obj.type != "MESH":
        return None
    return obj


def _decal_carve_objects(decal):
    seen = set()
    obj = _decal_carve_object(decal, PROP_CARVE_CUTTER)
    if obj is not None:
        seen.add(obj.name)
        yield obj
    for obj in bpy.data.objects:
        if obj.name not in seen and obj.get(PROP_CARVE_HELPER) and obj.parent == decal:
            seen.add(obj.name)
            yield obj


def _setup_carve_helper_object(decal, obj):
    obj[PROP_CARVE_HELPER] = True
    obj.hide_viewport = True
    obj.hide_render = True
    obj.hide_select = True
    disable_decal_shadow_visibility(obj)
    obj.parent = decal
    obj.matrix_parent_inverse = Matrix.Identity(4)
    obj.location = (0.0, 0.0, 0.0)
    obj.rotation_euler = (0.0, 0.0, 0.0)
    obj.scale = (1.0, 1.0, 1.0)


def ensure_decal_carve_object(context, decal):
    existing = _decal_carve_object(decal, PROP_CARVE_CUTTER)
    if existing is not None:
        _link_object(context, existing, decal_data_collection_name(), hidden_collection=True, exclusive=True)
        _setup_carve_helper_object(decal, existing)
        return existing

    name = f"{decal_name(decal.name)}_CarveCutter"
    mesh = bpy.data.meshes.new(unique_decal_name(bpy.data.meshes, f"{name}_Mesh"))
    obj = bpy.data.objects.new(unique_decal_name(bpy.data.objects, name), mesh)
    _link_object(context, obj, decal_data_collection_name(), hidden_collection=True, exclusive=True)
    _setup_carve_helper_object(decal, obj)
    decal[PROP_CARVE_CUTTER] = obj.name
    sync_projection_carve_objects(decal)
    return obj


def sync_projection_carve_objects(decal):
    cutter = _decal_carve_object(decal, PROP_CARVE_CUTTER)
    if cutter is not None:
        _setup_carve_helper_object(decal, cutter)
    active_cutter = cutter if cutter is not None and cutter.data is not None and len(cutter.data.polygons) > 0 else None
    return set_projection_carve_objects(decal, active_cutter)


def remove_decal_carve_objects(decal):
    for obj in list(_decal_carve_objects(decal)):
        if obj.name in bpy.data.objects:
            bpy.data.objects.remove(obj, do_unlink=True)


def _clean_carve_polygon(local_polygon):
    points = [Vector((point.x, point.y)) if hasattr(point, "x") else Vector((point[0], point[1])) for point in local_polygon]
    cleaned = []
    for point in points:
        if not cleaned or (point - cleaned[-1]).length > 1e-6:
            cleaned.append(point)
    if len(cleaned) > 2 and (cleaned[0] - cleaned[-1]).length <= 1e-6:
        cleaned.pop()
    if _polygon_signed_area(cleaned) < 0.0:
        cleaned.reverse()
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


def _append_flat_carve_polygon(mesh, local_polygon):
    points = _clean_carve_polygon(local_polygon)
    if len(points) < 3:
        return 0

    old_vertices = [vertex.co.copy() for vertex in mesh.vertices]
    old_faces = [tuple(polygon.vertices) for polygon in mesh.polygons]
    base_index = len(old_vertices)
    vertices = old_vertices + [Vector((point.x, point.y, 0.0)) for point in points]

    triangles = tessellate_polygon([[Vector((point.x, point.y, 0.0)) for point in points]])
    faces = list(old_faces)
    for tri in triangles:
        faces.append(tuple(base_index + index for index in tri))

    mesh.clear_geometry()
    mesh.from_pydata([tuple(vertex) for vertex in vertices], [], faces)
    mesh.update()
    return 1


def _append_carve_prism(mesh, local_polygon, thickness=1.0):
    points = _clean_carve_polygon(local_polygon)
    if len(points) < 3:
        return 0
    flat_mesh = bpy.data.meshes.new("BAM_Decalit_TempFlatMask")
    try:
        _append_flat_carve_polygon(flat_mesh, points)
        return _write_prism_from_flat_mesh(mesh, flat_mesh, thickness)
    finally:
        bpy.data.meshes.remove(flat_mesh)


def _write_prism_from_flat_mesh(target_mesh, flat_mesh, thickness=1.0):
    if flat_mesh is None or not flat_mesh.vertices or not flat_mesh.polygons:
        target_mesh.clear_geometry()
        target_mesh.update()
        return 0
    half_thickness = max(float(thickness), 0.001) * 0.5
    flat_vertices = [Vector((vertex.co.x, vertex.co.y, 0.0)) for vertex in flat_mesh.vertices]
    vertices = [Vector((vertex.x, vertex.y, -half_thickness)) for vertex in flat_vertices]
    vertices.extend(Vector((vertex.x, vertex.y, half_thickness)) for vertex in flat_vertices)
    vertex_count = len(flat_vertices)
    faces = []
    edge_counts = {}
    edge_orientations = {}
    for polygon in flat_mesh.polygons:
        poly_vertices = tuple(polygon.vertices)
        faces.append(tuple(vertex_count + index for index in poly_vertices))
        faces.append(tuple(reversed(poly_vertices)))
        for index, vertex_index in enumerate(poly_vertices):
            next_index = poly_vertices[(index + 1) % len(poly_vertices)]
            key = tuple(sorted((vertex_index, next_index)))
            edge_counts[key] = edge_counts.get(key, 0) + 1
            edge_orientations[key] = (vertex_index, next_index)
    for key, count in edge_counts.items():
        if count != 1:
            continue
        vertex_index, next_index = edge_orientations[key]
        faces.append(
            (
                vertex_index,
                next_index,
                vertex_count + next_index,
                vertex_count + vertex_index,
            )
        )
    target_mesh.clear_geometry()
    target_mesh.from_pydata([tuple(vertex) for vertex in vertices], [], faces)
    target_mesh.update()
    return 1


def _new_temporary_carve_prism(context, decal, local_polygon):
    mesh = bpy.data.meshes.new(f"{decal.name}_CarveRestoreTemp_Mesh")
    if not _append_carve_prism(mesh, local_polygon):
        bpy.data.meshes.remove(mesh)
        return None
    obj = bpy.data.objects.new(f"{decal.name}_CarveRestoreTemp", mesh)
    _link_object(context, obj, decal_data_collection_name(), hidden_collection=True, exclusive=True)
    _setup_carve_helper_object(decal, obj)
    return obj


def _new_temporary_prism_from_flat_mask(context, decal, mask_obj):
    mesh = bpy.data.meshes.new(f"{decal.name}_CarveMaskPrismTemp_Mesh")
    if not _write_prism_from_flat_mesh(mesh, mask_obj.data):
        bpy.data.meshes.remove(mesh)
        return None
    obj = bpy.data.objects.new(f"{decal.name}_CarveMaskPrismTemp", mesh)
    _link_object(context, obj, decal_data_collection_name(), hidden_collection=True, exclusive=True)
    _setup_carve_helper_object(decal, obj)
    return obj


def _write_flat_mask_from_prism_mesh(target_mesh, prism_mesh):
    if prism_mesh is None or not prism_mesh.vertices or not prism_mesh.polygons:
        target_mesh.clear_geometry()
        target_mesh.update()
        return 0
    max_z = max(vertex.co.z for vertex in prism_mesh.vertices)
    vertex_map = {}
    vertices = []
    faces = []
    for polygon in prism_mesh.polygons:
        if polygon.normal.z <= 0.5:
            continue
        if any(abs(prism_mesh.vertices[index].co.z - max_z) > 1e-4 for index in polygon.vertices):
            continue
        face = []
        for index in polygon.vertices:
            co = prism_mesh.vertices[index].co
            key = (round(co.x, 7), round(co.y, 7))
            if key not in vertex_map:
                vertex_map[key] = len(vertices)
                vertices.append((co.x, co.y, 0.0))
            face.append(vertex_map[key])
        if len(set(face)) >= 3:
            faces.append(tuple(face))
    target_mesh.clear_geometry()
    target_mesh.from_pydata(vertices, [], faces)
    target_mesh.update()
    return 1 if faces else 0


def _apply_boolean_to_flat_mask(context, mask_obj, boolean_obj, operation):
    if mask_obj is None or boolean_obj is None or mask_obj.data is None or len(mask_obj.data.polygons) == 0:
        return 0
    base_obj = _new_temporary_prism_from_flat_mask(context, mask_obj.parent, mask_obj)
    if base_obj is None:
        return 0
    boolean_was_hidden = boolean_obj.hide_viewport
    collection_hide_states = {}
    for obj in (base_obj, boolean_obj):
        for collection in obj.users_collection:
            collection_hide_states.setdefault(collection.name, collection.hide_viewport)
            collection.hide_viewport = False
    base_obj.hide_viewport = False
    boolean_obj.hide_viewport = False
    modifier = base_obj.modifiers.new(f"BAM Decalit {operation.title()}", "BOOLEAN")
    modifier.operation = operation
    modifier.object = boolean_obj
    if hasattr(modifier, "solver"):
        modifier.solver = "EXACT"
    context.view_layer.update()
    depsgraph = context.evaluated_depsgraph_get()
    evaluated = base_obj.evaluated_get(depsgraph)
    new_mesh = bpy.data.meshes.new_from_object(evaluated, depsgraph=depsgraph)
    base_obj.modifiers.remove(modifier)
    try:
        _write_flat_mask_from_prism_mesh(mask_obj.data, new_mesh)
    finally:
        for collection_name, was_hidden in collection_hide_states.items():
            collection = bpy.data.collections.get(collection_name)
            if collection is not None:
                collection.hide_viewport = was_hidden
        if boolean_obj.name in bpy.data.objects:
            boolean_obj.hide_viewport = boolean_was_hidden
        bpy.data.meshes.remove(new_mesh)
        if base_obj.name in bpy.data.objects:
            bpy.data.objects.remove(base_obj, do_unlink=True)
    return 1


def _transform_carve_objects_xy(decal, transform_point):
    for obj in _decal_carve_objects(decal):
        mesh = obj.data
        if mesh is None:
            continue
        for vertex in mesh.vertices:
            vertex.co.x, vertex.co.y = transform_point(vertex.co.x, vertex.co.y)
        _normalize_flat_carve_mesh_winding(mesh)
        mesh.update()


def _normalize_flat_carve_mesh_winding(mesh, epsilon=1e-6):
    if mesh is None or not mesh.polygons:
        return
    vertices = [vertex.co.copy() for vertex in mesh.vertices]
    if any(abs(vertex.z) > epsilon for vertex in vertices):
        return
    faces = []
    changed = False
    for polygon in mesh.polygons:
        face = tuple(polygon.vertices)
        points = [Vector((vertices[index].x, vertices[index].y)) for index in face]
        if _polygon_signed_area(points) < 0.0:
            face = tuple(reversed(face))
            changed = True
        faces.append(face)
    if not changed:
        return
    mesh.clear_geometry()
    mesh.from_pydata([tuple(vertex) for vertex in vertices], [], faces)
    mesh.update()


def screen_point_to_decal_local_xy(context, decal, screen_point):
    region = context.region
    rv3d = context.space_data.region_3d
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, screen_point)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, screen_point)
    inverse = overlay_display_matrix(decal).inverted_safe()
    local_origin = inverse @ origin
    local_direction = inverse.to_3x3() @ direction
    if abs(local_direction.z) <= 1e-8:
        return None
    hit = local_origin + local_direction * (-local_origin.z / local_direction.z)
    return Vector((hit.x, hit.y))


def screen_polygon_to_decal_local(context, decal, screen_polygon):
    points = []
    for point in screen_polygon:
        local = screen_point_to_decal_local_xy(context, decal, point)
        if local is not None:
            points.append(local)
    return _clean_carve_polygon(points)


def apply_decal_carve_polygon_local(context, decal, local_polygon, restore=False):
    if decal is None or decal.data is None:
        return 0
    points = _clean_carve_polygon(local_polygon)
    if len(points) < 3:
        return 0
    cutter = ensure_decal_carve_object(context, decal)
    if restore:
        restore_obj = _new_temporary_carve_prism(context, decal, points)
        added = _apply_boolean_to_flat_mask(context, cutter, restore_obj, "DIFFERENCE")
        if restore_obj is not None and restore_obj.name in bpy.data.objects:
            bpy.data.objects.remove(restore_obj, do_unlink=True)
    else:
        if len(cutter.data.polygons) == 0:
            added = _append_flat_carve_polygon(cutter.data, points)
        else:
            cut_obj = _new_temporary_carve_prism(context, decal, points)
            added = _apply_boolean_to_flat_mask(context, cutter, cut_obj, "UNION")
            if cut_obj is not None and cut_obj.name in bpy.data.objects:
                bpy.data.objects.remove(cut_obj, do_unlink=True)
    sync_projection_carve_objects(decal)
    tag_realtime_projection_update(context, decal)
    return added


def apply_decal_carve_polygon_screen(context, decal, screen_polygon, restore=False):
    if decal is None or decal.data is None or len(screen_polygon) < 3:
        return 0
    local_polygon = screen_polygon_to_decal_local(context, decal, screen_polygon)
    return apply_decal_carve_polygon_local(context, decal, local_polygon, restore=restore)


