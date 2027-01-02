from bisect import bisect_right

import bpy
from mathutils import Matrix, Vector

from ..core.BAM_decal_names import decal_name, unique_decal_name

from .BAM_carve import _transform_carve_objects_xy, sync_projection_carve_objects
from .BAM_object_utils import _link_object, tag_realtime_projection_update
from .BAM_operator_constants import (
    decal_collection_name,
    decal_data_collection_name,
    PROP_ATLAS_PIVOT,
    PROP_BAKED,
    PROP_CARVE_CUTTER,
    PROP_CARVE_HELPER,
    PROP_BACKFACE,
    PROP_FORCE_FAST_FALLBACK,
    PROP_HEIGHT,
    PROP_HIGH_POLY_FALLBACK_ASKED,
    PROP_HIGH_POLY_FALLBACK_TARGET,
    PROP_PREVIEW,
    PROP_SOURCE,
    PROP_TARGET,
    PROP_TOPOLOGY_PATCH,
    PROP_TOPOLOGY_PATCH_HELPER,
    PROP_WIDTH,
    decal_backface_value,
    decal_footprint_center,
)
from .BAM_topology import _active_uv_layer
from ..projection.BAM_projection_nodes import (
    AUTO_OFFSET_MIN_PROP,
    AUTO_OFFSET_LAYER_PROP,
    AUTO_OFFSET_PROP,
    BAM_DECAL_FLIP_X_PROP,
    BAM_DECAL_FLIP_Y_PROP,
    DEFAULT_PROJECTION_MODE,
    MODIFIER_NAME,
    NORMAL_TRANSFER_BACKEND_DEFAULT,
    NORMAL_TRANSFER_BACKEND_PROP,
    NORMAL_TRANSFER_MIX_MODE_DEFAULT,
    NORMAL_TRANSFER_MIX_MODE_PROP,
    PROJECTION_MODE_FAST,
    PROJECTION_MODE_PROP,
    PROJECTION_MODE_TARGET,
    PROJECTION_MODE_VOLUME,
    SOCKET_DECAL_MATERIAL,
    SOCKET_FLIP_X,
    SOCKET_FLIP_Y,
    SOCKET_OFFSET,
    effective_projection_offset,
    ensure_projection_modifier,
    modifier_socket_exists,
    modifier_socket_value,
    normal_transfer_backend_from_decal,
    normal_transfer_mix_mode_from_decal,
    projection_mode_from_decal,
    normalize_normal_transfer_mix_mode,
    normalize_normal_transfer_backend,
    set_modifier_socket_value,
)
from ..core.BAM_properties import (
    APPLIED_CAGE_PROP,
    DEFAULT_CAGE,
    DEFAULT_OFFSET,
    scene_subdivide_for_mode,
    set_scene_subdivide_for_mode,
    suspend_active_preview_updates,
)


AUTO_OFFSET_GAP_METERS = 0.001


def _mesh_bounds_xy(mesh):
    if not mesh.vertices:
        return -0.5, 0.5, -0.5, 0.5
    xs = [vertex.co.x for vertex in mesh.vertices]
    ys = [vertex.co.y for vertex in mesh.vertices]
    return min(xs), max(xs), min(ys), max(ys)


def _mesh_descendants(parent):
    parts = []

    def add_children(obj):
        for child in sorted(obj.children, key=lambda child_obj: child_obj.name):
            if child.type == "MESH":
                parts.append(child)
            add_children(child)

    add_children(parent)
    return parts


def _mesh_source_parts(source):
    if source is None or source.type != "MESH":
        return []
    if source.parent is not None and source.parent.type != "MESH":
        parent_parts = _mesh_descendants(source.parent)
        if source in parent_parts:
            return parent_parts
    return [source] + _mesh_descendants(source)


def _material_index_for_combined_slot(material_slots, material):
    if material is None:
        return 0
    for index, existing in enumerate(material_slots):
        if existing == material:
            return index
    material_slots.append(material)
    return len(material_slots) - 1


def _combined_source_mesh(source):
    parts = _mesh_source_parts(source)
    if len(parts) <= 1:
        return None

    vertices = []
    faces = []
    face_material_indices = []
    face_loop_uvs = []
    material_slots = []
    has_uvs = False
    to_source_local = source.matrix_world.inverted_safe()

    for part in parts:
        mesh = part.data
        if mesh is None:
            continue
        transform = to_source_local @ part.matrix_world
        vertex_offset = len(vertices)
        vertices.extend(tuple(transform @ vertex.co) for vertex in mesh.vertices)
        uv_layer = _active_uv_layer(mesh)
        has_uvs = has_uvs or uv_layer is not None

        slot_index_map = {
            index: _material_index_for_combined_slot(material_slots, material)
            for index, material in enumerate(mesh.materials)
        }
        for polygon in mesh.polygons:
            face = tuple(vertex_offset + index for index in polygon.vertices)
            if len(face) < 3:
                continue
            faces.append(face)
            face_material_indices.append(slot_index_map.get(int(polygon.material_index), 0))
            if uv_layer is None:
                face_loop_uvs.append([(0.0, 0.0)] * len(face))
                continue
            face_loop_uvs.append(
                [
                    (
                        float(uv_layer.data[loop_index].uv.x),
                        float(uv_layer.data[loop_index].uv.y),
                    )
                    for loop_index in polygon.loop_indices
                ]
            )

    if not vertices or not faces:
        return None

    name = unique_decal_name(bpy.data.meshes, f"{decal_name(source.name)}_BAM_Decalit_CombinedMesh")
    combined = bpy.data.meshes.new(name)
    combined.from_pydata(vertices, [], faces)
    combined.update()
    for material in material_slots:
        combined.materials.append(material)
    for polygon, material_index in zip(combined.polygons, face_material_indices):
        polygon.material_index = material_index
    if has_uvs:
        uv_layer = combined.uv_layers.new(name="UVMap")
        for polygon, polygon_uvs in zip(combined.polygons, face_loop_uvs):
            for loop_index, uv in zip(polygon.loop_indices, polygon_uvs):
                uv_layer.data[loop_index].uv = uv
    combined.update()
    return combined


def set_decal_dimensions(decal, width, height):
    width = max(float(width), 0.001)
    height = max(float(height), 0.001)
    mesh = decal.data
    min_x, max_x, min_y, max_y = _mesh_bounds_xy(mesh)
    current_width = max(max_x - min_x, 0.001)
    current_height = max(max_y - min_y, 0.001)
    center_x, center_y = (0.0, 0.0) if decal.get(PROP_ATLAS_PIVOT) is not None else (
        (min_x + max_x) * 0.5, (min_y + max_y) * 0.5,
    )
    scale_x = width / current_width
    scale_y = height / current_height
    for vertex in mesh.vertices:
        vertex.co.x = (vertex.co.x - center_x) * scale_x
        vertex.co.y = (vertex.co.y - center_y) * scale_y
    _transform_carve_objects_xy(
        decal,
        lambda x, y: (
            (x - center_x) * scale_x,
            (y - center_y) * scale_y,
        ),
    )
    mesh.update()
    decal.scale = (1.0, 1.0, 1.0)
    decal[PROP_WIDTH] = width
    decal[PROP_HEIGHT] = height


def source_decal_dimensions(source, fallback_width=2.0, fallback_height=2.0):
    fallback_width = max(float(fallback_width), 0.001)
    fallback_height = max(float(fallback_height), 0.001)
    if source is None or source.type != "MESH":
        return fallback_width, fallback_height
    mesh = _combined_source_mesh(source)
    remove_mesh = mesh is not None
    if mesh is None:
        mesh = source.data
    try:
        min_x, max_x, min_y, max_y = _mesh_bounds_xy(mesh)
        width = max(float(max_x - min_x), 0.001)
        height = max(float(max_y - min_y), 0.001)
        return width, height
    finally:
        if remove_mesh and mesh.name in bpy.data.meshes:
            bpy.data.meshes.remove(mesh)


def disable_decal_shadow_visibility(decal):
    if hasattr(decal, "visible_shadow"):
        decal.visible_shadow = False


def cleanup_orphan_decal_data_helpers(scene=None):
    removed = 0
    data_collection_name = decal_data_collection_name()
    for collection in list(bpy.data.collections):
        if collection.name != data_collection_name and not collection.name.startswith(f"{data_collection_name}."):
            continue
        for obj in list(collection.objects):
            if not (obj.get(PROP_TOPOLOGY_PATCH_HELPER) or obj.get(PROP_CARVE_HELPER)):
                continue
            parent = obj.parent
            if parent is not None and parent.name in bpy.data.objects:
                continue
            if obj.name in bpy.data.objects:
                bpy.data.objects.remove(obj, do_unlink=True)
                removed += 1
    return removed


def _set_decal_flip_socket(decal, socket_name, value):
    # Simple and transient ray groups use the same socket IDs for BackFace
    # and Preview Range. Their flips already live in the source mesh.
    if projection_mode_from_decal(decal) == PROJECTION_MODE_FAST:
        return
    modifier = decal.modifiers.get(MODIFIER_NAME) if decal is not None else None
    if modifier is not None and modifier_socket_exists(modifier, socket_name):
        set_modifier_socket_value(
            modifier,
            socket_name,
            False
            if projection_mode_from_decal(decal) in {PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME}
            else bool(value),
        )


def flip_mirror_mesh_for_projection_mode(_projection_mode):
    return True


def _mirror_mesh_uvs(mesh, axis):
    if mesh is None or not getattr(mesh, "uv_layers", None):
        return
    axis = str(axis).upper()
    for uv_layer in mesh.uv_layers:
        if not uv_layer.data:
            continue
        us = [float(loop.uv.x) for loop in uv_layer.data]
        vs = [float(loop.uv.y) for loop in uv_layer.data]
        if axis == "X":
            min_u, max_u = min(us), max(us)
            for loop in uv_layer.data:
                loop.uv.x = min_u + max_u - loop.uv.x
        elif axis == "Y":
            min_v, max_v = min(vs), max(vs)
            for loop in uv_layer.data:
                loop.uv.y = min_v + max_v - loop.uv.y


def _should_mirror_mesh_uvs_for_projection_mode(projection_mode):
    return str(projection_mode) in {PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME}


def flip_decal_horizontally(decal, mirror_mesh=True, mirror_uv_projection_mode=None):
    mesh = decal.data
    if mesh is None or not mesh.vertices:
        return
    projection_mode = projection_mode_from_decal(decal)
    uv_projection_mode = mirror_uv_projection_mode or projection_mode
    mirror_uvs = bool(mirror_mesh and _should_mirror_mesh_uvs_for_projection_mode(uv_projection_mode))
    flip_value = not bool(decal.get(BAM_DECAL_FLIP_X_PROP, False))
    decal[BAM_DECAL_FLIP_X_PROP] = flip_value
    _set_decal_flip_socket(decal, SOCKET_FLIP_X, flip_value)
    if not mirror_mesh:
        return
    xs = [vertex.co.x for vertex in mesh.vertices]
    center_x = (min(xs) + max(xs)) * 0.5
    for vertex in mesh.vertices:
        vertex.co.x = center_x - (vertex.co.x - center_x)
    if mirror_uvs:
        _mirror_mesh_uvs(mesh, "X")
    _transform_carve_objects_xy(decal, lambda x, y: (center_x - (x - center_x), y))
    mesh.update()
    decal.scale = (1.0, 1.0, 1.0)


def flip_decal_vertically(decal, mirror_mesh=True, mirror_uv_projection_mode=None):
    mesh = decal.data
    if mesh is None or not mesh.vertices:
        return
    projection_mode = projection_mode_from_decal(decal)
    uv_projection_mode = mirror_uv_projection_mode or projection_mode
    mirror_uvs = bool(mirror_mesh and _should_mirror_mesh_uvs_for_projection_mode(uv_projection_mode))
    flip_value = not bool(decal.get(BAM_DECAL_FLIP_Y_PROP, False))
    decal[BAM_DECAL_FLIP_Y_PROP] = flip_value
    _set_decal_flip_socket(decal, SOCKET_FLIP_Y, flip_value)
    if not mirror_mesh:
        return
    ys = [vertex.co.y for vertex in mesh.vertices]
    center_y = (min(ys) + max(ys)) * 0.5
    for vertex in mesh.vertices:
        vertex.co.y = center_y - (vertex.co.y - center_y)
    if mirror_uvs:
        _mirror_mesh_uvs(mesh, "Y")
    _transform_carve_objects_xy(decal, lambda x, y: (x, center_y - (y - center_y)))
    mesh.update()
    decal.scale = (1.0, 1.0, 1.0)


def initialize_decal_settings(
    decal,
    cage,
    offset,
    subdivide_level,
    trim=True,
    triangulate=True,
    backface=False,
    normal_transfer_mix_mode=NORMAL_TRANSFER_MIX_MODE_DEFAULT,
    normal_transfer_backend=NORMAL_TRANSFER_BACKEND_DEFAULT,
):
    normal_transfer_mix_mode = normalize_normal_transfer_mix_mode(normal_transfer_mix_mode)
    normal_transfer_backend = normalize_normal_transfer_backend(normal_transfer_backend)
    decal[APPLIED_CAGE_PROP] = float(cage)
    decal[PROP_BACKFACE] = bool(backface)
    if hasattr(decal, "bam_decalit_cage"):
        decal.bam_decalit_cage = float(cage)
        decal.bam_decalit_offset = float(offset)
        decal.bam_decalit_subdivide_level = int(subdivide_level)
        decal.bam_decalit_decals_trim = bool(trim)
        decal.bam_decalit_triangulate = bool(triangulate)
        decal.bam_decalit_backface = bool(backface)
        setattr(decal, NORMAL_TRANSFER_MIX_MODE_PROP, normal_transfer_mix_mode)
        setattr(decal, NORMAL_TRANSFER_BACKEND_PROP, normal_transfer_backend)
    else:
        decal["bam_decalit_cage"] = float(cage)
        decal["bam_decalit_offset"] = float(offset)
        decal["bam_decalit_subdivide_level"] = int(subdivide_level)
        decal["bam_decalit_decals_trim"] = bool(trim)
        decal["bam_decalit_triangulate"] = bool(triangulate)
        decal[PROP_BACKFACE] = bool(backface)
        decal[NORMAL_TRANSFER_MIX_MODE_PROP] = normal_transfer_mix_mode
        decal[NORMAL_TRANSFER_BACKEND_PROP] = normal_transfer_backend


def set_active_preview(scene, preview):
    if hasattr(scene, "bam_decalit_active_preview"):
        scene.bam_decalit_active_preview = preview


def set_scene_preview_value(scene, prop_name, value):
    if not hasattr(scene, prop_name):
        return
    with suspend_active_preview_updates():
        setattr(scene, prop_name, value)


def clear_active_preview(scene, preview=None):
    if not hasattr(scene, "bam_decalit_active_preview"):
        return
    if preview is None or scene.bam_decalit_active_preview == preview:
        scene.bam_decalit_active_preview = None


def decal_setting(decal, attr_name, fallback):
    if hasattr(decal, attr_name):
        return getattr(decal, attr_name)
    return decal.get(attr_name, fallback)


def decal_backface_setting(decal, fallback=True):
    return decal_backface_value(decal, fallback)


def has_projection_modifier(obj):
    return obj is not None and any(modifier.name == MODIFIER_NAME for modifier in obj.modifiers)


def can_edit_existing_decal(obj):
    return obj is not None and obj.type == "MESH" and (obj.get(PROP_SOURCE) is not None or has_projection_modifier(obj))


def existing_decal_target(decal):
    if decal is None:
        return None
    target_name = decal.get(PROP_TARGET)
    if not target_name:
        return None
    return bpy.data.objects.get(target_name)


def _decal_projection_chain(obj):
    chain = []
    seen = set()
    while obj is not None and obj.type == "MESH" and obj.name not in seen:
        chain.append(obj)
        seen.add(obj.name)
        target = existing_decal_target(obj) if has_projection_modifier(obj) else None
        if target is None or target.type != "MESH":
            return chain
        obj = target
    return []


def decal_projection_surface(obj):
    chain = _decal_projection_chain(obj)
    return chain[-1] if chain else obj


def _projection_offsets(decals):
    return sum(
        float(modifier_socket_value(obj.modifiers[MODIFIER_NAME], SOCKET_OFFSET, 0.0))
        for obj in decals
    )


def _decal_footprint_overlaps(decal, other):
    relative = decal.matrix_world.inverted_safe() @ other.matrix_world
    if relative[2][2] <= 0.0:
        return False
    cage = float(decal.get(APPLIED_CAGE_PROP, decal_setting(decal, "bam_decalit_cage", DEFAULT_CAGE)))
    other_cage = float(other.get(APPLIED_CAGE_PROP, decal_setting(other, "bam_decalit_cage", DEFAULT_CAGE)))
    other_width = float(other.get(PROP_WIDTH, 0.0))
    other_height = float(other.get(PROP_HEIGHT, 0.0))
    width = float(decal.get(PROP_WIDTH, 0.0))
    height = float(decal.get(PROP_HEIGHT, 0.0))
    other_x, other_y = decal_footprint_center(other, other_width, other_height)
    own_x, own_y = decal_footprint_center(decal, width, height)
    center = relative @ Vector((other_x, other_y, -other_cage))
    center -= Vector((own_x, own_y, -cage))
    half_width, half_height = other_width * .5, other_height * .5
    extent = [abs(row[0]) * half_width + abs(row[1]) * half_height for row in relative.to_3x3()]
    return (
        abs(center.x) < extent[0] + width * 0.5
        and abs(center.y) < extent[1] + height * 0.5
        and abs(center.z) <= extent[2] + max(1e-5, min(cage, other_cage))
    )


_HIDE_BACKS = "BAM Hide Backfaces"  # Shader input must survive Bake.
_PENDING_BACKS = "bam_decalit_pending_backfaces"
_BACK_SOURCE = "bam_decalit_backface_source"
_DEPTH_SOURCE = "bam_decalit_depth_source"


def _backface_shader(output):
    """Recognize the standard Geometry.Backfacing → Mix(original, transparent) wiring."""
    surface = output.inputs["Surface"]
    if not surface.is_linked:
        return None
    mix = surface.links[0].from_node
    if mix.type != "MIX_SHADER" or mix.mute or not all(s.is_linked for s in mix.inputs):
        return None
    if mix.inputs[2].links[0].from_node.type != "BSDF_TRANSPARENT":
        return None
    factor = mix.inputs[0].links[0].from_socket
    if factor.node.type == "NEW_GEOMETRY" and factor.name == "Backfacing":
        return mix
    if factor.node.get(_HIDE_BACKS):
        return mix
    return None


def _surface_outputs(material):
    tree = material.node_tree if material else None
    return [n for n in tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output
            and n.inputs["Surface"].is_linked] if tree else []


def decal_hides_backfaces(decal):
    outputs = [out for slot in decal.material_slots for out in _surface_outputs(slot.material)]
    if not outputs:
        return False
    for output in outputs:
        mix = _backface_shader(output)
        if not mix:
            return False
        if mix.inputs[0].links[0].from_node.get(_HIDE_BACKS) and not decal.get(_HIDE_BACKS):
            return False
    return True


def _managed_backfaces(material):
    outputs = _surface_outputs(material)
    return bool(outputs) and all(
        (mix := _backface_shader(out)) and mix.inputs[0].links[0].from_node.get(_HIDE_BACKS)
        for out in outputs
    )


def _one_sided_material(material, created, fallback=None):
    """Keep source graphs intact. A per-object attribute controls shared instances."""
    if _managed_backfaces(material):
        return material
    if material and material.node_tree and not _surface_outputs(material):
        return material
    # ID references survive renaming and reopening. Never match by texture or name.
    origin = material or fallback
    if origin:
        reusable = None
        for existing in bpy.data.materials:
            if (existing.library is None and existing.get(_BACK_SOURCE) == origin
                    and _managed_backfaces(existing)):
                if existing.get(_DEPTH_SOURCE) and existing.surface_render_method == "DITHERED":
                    return existing
                if reusable is None:
                    reusable = existing
        if reusable:
            return reusable
    result = material.copy() if material else bpy.data.materials.new("Decal")
    if _DEPTH_SOURCE in result:
        del result[_DEPTH_SOURCE]
    created.add(result)
    if origin:
        result[_BACK_SOURCE] = origin
    result.use_fake_user = False
    result.name = unique_decal_name(bpy.data.materials, f"{decal_name(result.name)}_Decal", owner=result)
    if not result.node_tree:
        result.use_nodes = True
    tree = result.node_tree
    for output in _surface_outputs(result):
        mix = _backface_shader(output)
        if mix and mix.inputs[0].links[0].from_node.get(_HIDE_BACKS):
            continue
        if mix:
            back = mix.inputs[0].links[0].from_socket
        else:
            source = output.inputs["Surface"].links[0].from_socket
            x, y = output.location_absolute
            output.location.x += 700
            mix = tree.nodes.new("ShaderNodeMixShader")
            mix.location = (x + 465, y)
            transparent = tree.nodes.new("ShaderNodeBsdfTransparent")
            transparent.location = (x + 225, y - 140)
            geo = tree.nodes.new("ShaderNodeNewGeometry")
            geo.location = (x, y + 420)
            back = geo.outputs["Backfacing"]
            tree.links.new(source, mix.inputs[1])
            tree.links.new(transparent.outputs[0], mix.inputs[2])
            tree.links.new(mix.outputs[0], output.inputs["Surface"])
        x, y = mix.location_absolute
        control = tree.nodes.new("ShaderNodeAttribute")
        control.attribute_type = "OBJECT"
        control.attribute_name = _HIDE_BACKS
        control.location = (x - 465, y + 165)
        gate = tree.nodes.new("ShaderNodeMath")
        gate.operation = "MULTIPLY"
        gate.label = "Hide Backfaces"
        gate[_HIDE_BACKS] = True
        gate.location = (x - 230, y + 300)
        tree.links.new(back, gate.inputs[0])
        tree.links.new(control.outputs["Fac"], gate.inputs[1])
        tree.links.new(gate.outputs[0], mix.inputs[0])
    return result


def set_decal_backfaces(decals, hide):
    replacements = {}
    created = set()

    def convert(material):
        if material not in replacements:
            replacements[material] = _one_sided_material(material, created)
        return replacements[material]

    for decal in decals:
        if not decal.data.materials:
            if decal.data.users > 1 or not decal.data.is_editable:
                decal.data = decal.data.copy()
            source = bpy.data.objects.get(decal.get(PROP_SOURCE, ""))
            decal.data.materials.append(_one_sided_material(None, created, source.data if source else None))
        decal[_HIDE_BACKS] = float(hide)
        decal.update_tag()
    _remap_decal_materials(decals, convert, include_empty=True)
    return created


def finish_decal_materials(scene, decals):
    """Prepare pending instances once, before the first projected mesh is built."""
    pending = [obj for obj in decals if obj.get(_PENDING_BACKS)]
    created = set()
    if pending and scene.bam_decalit_hide_new_backfaces:
        created = set_decal_backfaces(pending, True)
    for obj in pending:
        del obj[_PENDING_BACKS]
    return created



def _use_depth_sorted_decal_materials(decals):
    """Give overlapping decals depth-tested alpha without editing library materials."""
    replacements = {}

    def depth_sorted(material):
        if material is None or material.surface_render_method != "BLENDED":
            return material
        if material not in replacements:
            for existing in bpy.data.materials:
                if (existing.library is None and existing.get(_DEPTH_SOURCE) == material
                        and existing.surface_render_method == "DITHERED"):
                    replacements[material] = existing
                    return existing
            replacement = material.copy()
            replacement[_DEPTH_SOURCE] = material
            replacement.name = unique_decal_name(
                bpy.data.materials, f"{decal_name(material.name)}_DepthSorted", owner=replacement,
            )
            replacement.use_fake_user = False
            replacement.surface_render_method = "DITHERED"
            replacements[material] = replacement
        return replacements[material]

    _remap_decal_materials(decals, depth_sorted)


def _remap_decal_materials(decals, convert, *, include_empty=False):
    for decal in decals:
        if not decal.is_editable:
            continue
        mesh_objects = [decal]
        patch_name = decal.get(PROP_TOPOLOGY_PATCH)
        patch = bpy.data.objects.get(patch_name) if patch_name else None
        if patch is not None and patch.parent == decal and patch.get(PROP_TOPOLOGY_PATCH_HELPER):
            mesh_objects.append(patch)

        for obj in mesh_objects:
            mesh = obj.data
            if include_empty and obj != decal and not mesh.materials and decal.data.materials:
                if mesh.users > 1 or not mesh.is_editable:
                    obj.data = mesh = mesh.copy()
                mesh.materials.append(decal.data.materials[0])
            material_updates = {}
            for index, material in enumerate(mesh.materials):
                if material is not None or include_empty:
                    replacement = convert(material)
                    if replacement != material:
                        material_updates[index] = replacement
            if material_updates:
                if mesh.users > 1 or not mesh.is_editable:
                    old_name = mesh.name
                    obj.data = mesh = mesh.copy()
                    mesh.name = unique_decal_name(bpy.data.meshes, old_name, owner=mesh)
                for index, material in material_updates.items():
                    mesh.materials[index] = material
                mesh.update_tag()
            for slot in obj.material_slots:
                if slot.link == "OBJECT" and slot.material is not None:
                    material = convert(slot.material)
                    if material != slot.material:
                        slot.material = material

        modifier = decal.modifiers.get(MODIFIER_NAME)
        if modifier is not None and projection_mode_from_decal(decal) in {PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME}:
            material = modifier_socket_value(modifier, SOCKET_DECAL_MATERIAL, None)
            replacement = convert(material) if material else (decal.data.materials[0] if include_empty and decal.data.materials else None)
            if replacement != material:
                set_modifier_socket_value(modifier, SOCKET_DECAL_MATERIAL, replacement)
                decal.update_tag(refresh={"OBJECT", "DATA"})


def overlapping_projection_offsets(context, decal, target, *, update_materials=True):
    chain = _decal_projection_chain(target)
    if not chain or decal in chain:
        return []
    surface = chain[-1]
    target_offset = _projection_offsets(chain[:-1])
    offsets = [0.0] if len(chain) > 1 else []
    overlapping_decals = list(chain[:-1])
    for other in context.view_layer.objects:
        if other in {decal, target} or other.get(PROP_PREVIEW) or not has_projection_modifier(other):
            continue
        other_chain = _decal_projection_chain(other)
        if not other_chain or other_chain[-1] != surface or decal in other_chain:
            continue
        if not other.visible_get(view_layer=context.view_layer) or not _decal_footprint_overlaps(decal, other):
            continue
        offset = _projection_offsets(other_chain[:-1]) - target_offset
        if offset >= 0.0:
            offsets.append(offset)
            overlapping_decals.append(other)
    if update_materials and overlapping_decals:
        _use_depth_sorted_decal_materials((decal, *overlapping_decals))
    return sorted(set(offsets))


def projection_layer_gap(scene):
    return AUTO_OFFSET_GAP_METERS / scene.unit_settings.scale_length


def projection_offset_for_layer(offsets, rank, gap, preferred=None):
    lower = offsets[rank - 1] if rank else 0.0
    minimum = lower + gap if rank else 0.0
    if rank == len(offsets):
        return max(minimum, preferred) if preferred is not None else minimum

    upper = offsets[rank]
    maximum = upper - gap
    if maximum < minimum:
        # A layer between fixed neighbors can use at most half their separation.
        return (lower + upper) * 0.5
    if preferred is None:
        return minimum if rank else maximum
    return max(minimum, min(preferred, maximum))


def sync_decal_auto_offset(context, decal):
    modifier = decal.modifiers.get(MODIFIER_NAME)
    if modifier is not None and modifier_socket_exists(modifier, SOCKET_OFFSET):
        offset = effective_projection_offset(decal, decal_setting(decal, "bam_decalit_offset", DEFAULT_OFFSET))
        set_modifier_socket_value(modifier, SOCKET_OFFSET, offset)
        tag_realtime_projection_update(context, decal)


def refresh_decal_auto_offset(context, decal, target, *, preserve_layer=False, preview=False):
    if not decal.get(AUTO_OFFSET_PROP, False):
        return
    offsets = overlapping_projection_offsets(context, decal, target, update_materials=not preview)
    gap = projection_layer_gap(context.scene)
    if preserve_layer and offsets:
        actual = effective_projection_offset(decal, decal_setting(decal, "bam_decalit_offset", DEFAULT_OFFSET))
        rank = bisect_right(offsets, actual)
        offset = projection_offset_for_layer(offsets, rank, gap, preferred=actual)
        if offset != actual:
            # Keep automatic top layers automatic. A lower layer needs an explicit offset.
            prop = AUTO_OFFSET_LAYER_PROP if rank < len(offsets) or AUTO_OFFSET_LAYER_PROP in decal else AUTO_OFFSET_MIN_PROP
            decal[prop] = offset
            sync_decal_auto_offset(context, decal)
        return
    decal[AUTO_OFFSET_MIN_PROP] = projection_offset_for_layer(offsets, len(offsets), gap)
    if AUTO_OFFSET_LAYER_PROP in decal:
        del decal[AUTO_OFFSET_LAYER_PROP]
    if not preview:
        sync_decal_auto_offset(context, decal)


def prepare_existing_decal_for_edit(context, decal):
    if not can_edit_existing_decal(decal):
        raise ValueError("Select a BAM Decalit mesh object first")
    decal[PROP_PREVIEW] = True
    decal.hide_select = True
    set_active_preview(context.scene, decal)
    set_scene_preview_value(context.scene, "bam_decalit_width", float(decal.get(PROP_WIDTH, context.scene.bam_decalit_width)))
    set_scene_preview_value(context.scene, "bam_decalit_height", float(decal.get(PROP_HEIGHT, context.scene.bam_decalit_height)))
    set_scene_preview_value(
        context.scene,
        "bam_decalit_cage",
        float(decal_setting(decal, "bam_decalit_cage", context.scene.bam_decalit_cage)),
    )
    set_scene_preview_value(
        context.scene,
        "bam_decalit_offset",
        float(decal_setting(decal, "bam_decalit_offset", context.scene.bam_decalit_offset)),
    )
    set_scene_preview_value(
        context.scene,
        "bam_decalit_subdivide_level",
        int(decal_setting(decal, "bam_decalit_subdivide_level", context.scene.bam_decalit_subdivide_level)),
    )
    mode = projection_mode_from_decal(decal)
    if hasattr(context.scene, "bam_decalit_placement_mode"):
        context.scene.bam_decalit_placement_mode = mode
    with suspend_active_preview_updates():
        set_scene_subdivide_for_mode(context.scene, mode, context.scene.bam_decalit_subdivide_level)
    set_scene_preview_value(
        context.scene,
        "bam_decalit_decals_trim",
        bool(decal_setting(decal, "bam_decalit_decals_trim", context.scene.bam_decalit_decals_trim)),
    )
    set_scene_preview_value(
        context.scene,
        "bam_decalit_backface",
        bool(decal_backface_setting(decal, True)),
    )
    set_scene_preview_value(
        context.scene,
        "bam_decalit_triangulate",
        bool(decal_setting(decal, "bam_decalit_triangulate", getattr(context.scene, "bam_decalit_triangulate", False))),
    )
    set_scene_preview_value(
        context.scene,
        NORMAL_TRANSFER_MIX_MODE_PROP,
        normal_transfer_mix_mode_from_decal(decal),
    )
    set_scene_preview_value(
        context.scene,
        NORMAL_TRANSFER_BACKEND_PROP,
        normal_transfer_backend_from_decal(decal),
    )
    return existing_decal_target(decal)


def create_decal_instance(context, source, width, height):
    if source is None or source.type != "MESH":
        raise ValueError("BAM Decalit source must be a mesh object")

    combined_mesh = _combined_source_mesh(source)
    decal = source.copy()
    decal.data = combined_mesh if combined_mesh is not None else source.data.copy()
    decal.animation_data_clear()
    decal.name = unique_decal_name(bpy.data.objects, f"BAM_Decal_{decal_name(source.name)}", owner=decal)
    decal.data.name = unique_decal_name(bpy.data.meshes, f"{decal.name}_Mesh", owner=decal.data)
    decal.parent = None
    decal.matrix_parent_inverse = Matrix.Identity(4)
    decal.location = (0.0, 0.0, 0.0)
    decal.rotation_euler = (0.0, 0.0, 0.0)
    decal.scale = (1.0, 1.0, 1.0)
    decal.hide_viewport = False
    decal.hide_render = False
    disable_decal_shadow_visibility(decal)
    decal[PROP_SOURCE] = source.name
    decal[_PENDING_BACKS] = True
    decal[PROP_PREVIEW] = True
    decal[PROJECTION_MODE_PROP] = DEFAULT_PROJECTION_MODE
    decal[BAM_DECAL_FLIP_X_PROP] = False
    decal[BAM_DECAL_FLIP_Y_PROP] = False
    for prop_name in (
        PROP_CARVE_CUTTER,
        PROP_CARVE_HELPER,
        PROP_TOPOLOGY_PATCH,
        PROP_TOPOLOGY_PATCH_HELPER,
        PROP_FORCE_FAST_FALLBACK,
        PROP_HIGH_POLY_FALLBACK_ASKED,
        PROP_HIGH_POLY_FALLBACK_TARGET,
        AUTO_OFFSET_MIN_PROP,
        AUTO_OFFSET_LAYER_PROP,
        PROP_BAKED,
    ):
        if prop_name in decal:
            del decal[prop_name]
    decal[AUTO_OFFSET_PROP] = bool(getattr(context.scene, AUTO_OFFSET_PROP, True))
    set_decal_dimensions(decal, width, height)
    initialize_decal_settings(
        decal,
        getattr(context.scene, "bam_decalit_cage", 0.2),
        getattr(context.scene, "bam_decalit_offset", 0.002),
        scene_subdivide_for_mode(
            context.scene,
            getattr(context.scene, "bam_decalit_placement_mode", DEFAULT_PROJECTION_MODE),
        ),
        getattr(context.scene, "bam_decalit_decals_trim", True),
        getattr(context.scene, "bam_decalit_triangulate", False),
        getattr(context.scene, "bam_decalit_backface", False),
        getattr(context.scene, NORMAL_TRANSFER_MIX_MODE_PROP, NORMAL_TRANSFER_MIX_MODE_DEFAULT),
        getattr(context.scene, NORMAL_TRANSFER_BACKEND_PROP, NORMAL_TRANSFER_BACKEND_DEFAULT),
    )
    _link_object(context, decal, decal_collection_name(), exclusive=True)
    try:
        decal.hide_set(False)
    except Exception:
        pass
    return decal


def sync_decal_projection(context, decal, *, subdivide_override=None, defer_update=False, drag_preview=False):
    target = existing_decal_target(decal)
    if target is None:
        tag_realtime_projection_update(context, decal)
        return None
    mode = projection_mode_from_decal(decal)
    cage = float(decal_setting(decal, "bam_decalit_cage", getattr(context.scene, "bam_decalit_cage", 0.2)))
    offset = float(decal_setting(decal, "bam_decalit_offset", getattr(context.scene, "bam_decalit_offset", 0.002)))
    subdivide_level = int(
        decal_setting(
            decal,
            "bam_decalit_subdivide_level",
            getattr(context.scene, "bam_decalit_subdivide_level", 0),
        )
    )
    trim = bool(
        decal_setting(
            decal,
            "bam_decalit_decals_trim",
            getattr(context.scene, "bam_decalit_decals_trim", True),
        )
    )
    triangulate = bool(
        decal_setting(
            decal,
            "bam_decalit_triangulate",
            getattr(context.scene, "bam_decalit_triangulate", True),
        )
    )
    backface = bool(decal_backface_setting(decal, True))
    if subdivide_override is not None:
        subdivide_level = subdivide_override
    modifier_target = target
    if mode == PROJECTION_MODE_TARGET:
        from .BAM_topology import sync_decal_topology_patch

        modifier_target = sync_decal_topology_patch(context, decal, target, cage)
    elif mode == PROJECTION_MODE_VOLUME:
        from .BAM_volume_mode import sync_volume_patch_for_context

        modifier_target = sync_volume_patch_for_context(context, decal, target, cage=cage)
    ensure_projection_modifier(
        decal,
        modifier_target,
        subdivide_level,
        offset,
        trim,
        projection_mode=mode,
        drag_preview=drag_preview,
        cage=cage,
        triangulate=triangulate,
        backface=backface,
    )
    sync_projection_carve_objects(decal)
    if not defer_update:
        tag_realtime_projection_update(context, decal)
    return modifier_target


def replace_decal_source(context, decal, source):
    if decal is None or decal.type != "MESH":
        raise ValueError("Select a BAM Decalit mesh object first")
    if source is None or source.type != "MESH":
        raise ValueError("Replacement decal source must be a mesh object")

    width = float(decal.get(PROP_WIDTH, getattr(context.scene, "bam_decalit_width", 2.0)))
    height = float(decal.get(PROP_HEIGHT, getattr(context.scene, "bam_decalit_height", 2.0)))
    replacement_mesh = _combined_source_mesh(source)
    if replacement_mesh is None:
        replacement_mesh = source.data.copy()
    replacement_mesh.name = unique_decal_name(
        bpy.data.meshes, f"{decal_name(decal.name)}_ReplacementMesh", owner=replacement_mesh,
    )
    old_mesh = decal.data

    decal.data = replacement_mesh
    pivot = source.get(PROP_ATLAS_PIVOT)
    if pivot is not None:
        decal[PROP_ATLAS_PIVOT] = tuple(pivot)
    elif PROP_ATLAS_PIVOT in decal:
        del decal[PROP_ATLAS_PIVOT]
    decal[PROP_SOURCE] = source.name
    decal[BAM_DECAL_FLIP_X_PROP] = False
    decal[BAM_DECAL_FLIP_Y_PROP] = False
    set_decal_dimensions(decal, width, height)
    if decal.get(_HIDE_BACKS):
        set_decal_backfaces([decal], True)
    sync_decal_projection(context, decal)

    if old_mesh is not None and old_mesh.users == 0 and old_mesh.name in bpy.data.meshes:
        bpy.data.meshes.remove(old_mesh)
    return decal
