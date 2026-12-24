"""Read a planar Blender atlas and write the Decal Maker meshes."""

from dataclasses import dataclass

import bpy
import numpy as np
from mathutils import Matrix, Vector

from ..core.BAM_atlas_mesh import sample_opacity
from ..core.BAM_decal_names import decal_name, unique_decal_name
from ..library import BAM_decal_library as library
from .BAM_operator_constants import PROP_ATLAS_PIVOT


@dataclass
class AtlasPlane:
    origin: Vector
    u_axis: Vector
    v_axis: Vector
    normal: Vector
    uv_name: str
    material: bpy.types.Material

    def world(self, uv):
        return self.origin + self.u_axis * uv[0] + self.v_axis * uv[1]

    def uv(self, world):
        offset = world - self.origin
        uu, uv, vv = self.u_axis.length_squared, self.u_axis.dot(self.v_axis), self.v_axis.length_squared
        du, dv = offset.dot(self.u_axis), offset.dot(self.v_axis)
        determinant = uu * vv - uv * uv
        return (vv * du - uv * dv) / determinant, (uu * dv - uv * du) / determinant

    def orientation(self):
        x = self.u_axis.normalized()
        y = self.normal.cross(x).normalized()
        return Matrix((x, y, self.normal)).transposed().to_4x4()


def _linked_output(input_socket):
    while input_socket and input_socket.is_linked:
        result = input_socket.links[0].from_socket
        if result.node.type != 'REROUTE':
            return result
        input_socket = result.node.inputs[0]
    return None


def _material_opacity_node(material):
    tree = material.node_tree
    if tree is None:
        return None, None
    output = next((node for node in tree.nodes if node.type == 'OUTPUT_MATERIAL' and node.is_active_output), None)
    shader = _linked_output(output.inputs.get("Surface")) if output else None
    if shader and shader.node.type == 'BSDF_PRINCIPLED':
        mask = _linked_output(shader.node.inputs.get("Alpha"))
        if mask and mask.node.type == 'TEX_IMAGE' and mask.node.image:
            return mask.node, "ALPHA" if mask.name == "Alpha" else "LUMINANCE"
    return None, None


def _uv_layer(mesh, node):
    if node is not None:
        socket = _linked_output(node.inputs.get("Vector"))
        if socket:
            if socket.node.type == 'UVMAP' and socket.node.uv_map:
                return mesh.uv_layers.get(socket.node.uv_map)
            if socket.node.type != 'TEX_COORD' or socket.name != "UV":
                raise ValueError("Use a direct UV mapping for the opacity texture")
    return next((layer for layer in mesh.uv_layers if layer.active_render), mesh.uv_layers.active)


def read_source(source, image, channel):
    if source is None or source.type != 'MESH':
        raise ValueError("Pick a planar mesh atlas")
    mesh = source.data
    if not mesh.polygons or len(source.modifiers):
        raise ValueError("Use a planar mesh with applied modifiers")
    material_indices = {polygon.material_index for polygon in mesh.polygons}
    if len(material_indices) != 1:
        raise ValueError("Use one material across the atlas")
    index = next(iter(material_indices))
    material = source.material_slots[index].material if index < len(source.material_slots) else None
    if material is None:
        raise ValueError("Assign the atlas material to the plane")
    node, detected_channel = _material_opacity_node(material)
    if image is None:
        if node is None:
            raise ValueError("Pick an opacity image in Mask Source")
        image = node.image
    if channel == "AUTO":
        channel = detected_channel if node and node.image == image else (
            "ALPHA" if _has_alpha(image) else "LUMINANCE"
        )
    uv_layer = _uv_layer(mesh, node if node and node.image == image else None)
    if uv_layer is None:
        raise ValueError("The atlas needs a UV map")
    plane = _fit_plane(source, uv_layer, material)
    return plane, image, channel


def _fit_plane(source, uv_layer, material):
    mesh = source.data
    count = len(mesh.loops)
    uv = np.empty(count * 2, dtype=np.float32)
    uv_layer.uv.foreach_get("vector", uv)
    uv = uv.reshape(-1, 2)
    if not np.all(np.isfinite(uv)) or float(uv.min()) < -1e-5 or float(uv.max()) > 1.00001:
        raise ValueError("Use a UV atlas within the 0–1 tile")
    mesh.calc_loop_triangles()
    triangle_loops = np.empty(len(mesh.loop_triangles) * 3, dtype=np.int32)
    mesh.loop_triangles.foreach_get("loops", triangle_loops)
    tris = uv[triangle_loops.reshape(-1, 3)].astype(np.float64)
    first, second = tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    signed_area = first[:, 0] * second[:, 1] - first[:, 1] * second[:, 0]
    if (abs(abs(signed_area.sum()) * .5 - 1.0) > 1e-4
            or np.any(signed_area * np.sign(signed_area.sum()) <= 1e-10)):
        raise ValueError("Use one consistent UV layout covering the full 0–1 tile")
    indices = np.empty(count, dtype=np.int32)
    mesh.loops.foreach_get("vertex_index", indices)
    coords = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", coords)
    xyz = coords.reshape(-1, 3)[indices]
    design = np.column_stack((np.ones(count), uv))
    coeffs = np.linalg.lstsq(design, xyz, rcond=None)[0]
    size = max(np.linalg.norm(coeffs[1]), np.linalg.norm(coeffs[2]))
    if size < 1e-9 or not np.allclose(design @ coeffs, xyz, rtol=0, atol=size * 1e-5):
        raise ValueError("Use a flat atlas with straight, affine UVs")
    transform = source.matrix_world
    basis = transform.to_3x3()
    origin = transform @ Vector(coeffs[0])
    u_axis, v_axis = (basis @ Vector(value) for value in coeffs[1:])
    normal = u_axis.cross(v_axis)
    if normal.length <= 1e-9:
        raise ValueError("The atlas plane has zero area")
    normal.normalize()
    normal *= float(np.sign(signed_area.sum()))
    return AtlasPlane(origin, u_axis, v_axis, normal, uv_layer.name, material)


def _has_alpha(image):
    return image.channels == 4 and image.depth in {32, 64, 128} and image.file_format != 'JPEG'


def read_opacity(image, channel):
    if image.source not in {'FILE', 'GENERATED'}:
        raise ValueError("Use a single still image for opacity")
    width, height = image.size
    channels = image.channels
    if not width or not height or channels not in {1, 3, 4}:
        raise ValueError("The opacity image could not be read")
    if channel == "ALPHA" and not _has_alpha(image):
        raise ValueError("This image has no Alpha channel. Choose Luminance")
    pixels = np.empty(width * height * channels, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(height, width, channels)
    if channel == "LUMINANCE":
        opacity = pixels[:, :, 0] if channels == 1 else (
            pixels[:, :, 0] * .2126 + pixels[:, :, 1] * .7152 + pixels[:, :, 2] * .0722
        )
    else:
        component = 0 if channels == 1 else {"RED": 0, "GREEN": 1, "BLUE": 2, "ALPHA": 3}[channel]
        opacity = pixels[:, :, component]
    return sample_opacity(np.clip(opacity, 0.0, 1.0))


def pivot_uv(footprint, setting):
    u0, v0, u1, v1 = footprint.bounds()
    center_u = (u0 + u1) * .5
    if setting == "TOP":
        return (center_u, v1)
    if setting == "BOTTOM":
        return (center_u, v0)
    return (center_u, (v0 + v1) * .5)


def create_objects(context, source, plane, footprints, pivots):
    atlas_name = "_".join(decal_name(source.name).split())
    collection_name = unique_decal_name(bpy.data.collections, f"{atlas_name}_Decals")
    collection = bpy.data.collections.new(collection_name)
    context.scene.collection.children.link(collection)
    objects = []
    meshes = []
    offset = plane.v_axis * 1.1  # One atlas height plus space between the source and the decals.
    try:
        for index, footprint in enumerate(footprints, start=1):
            name = unique_decal_name(
                bpy.data.objects, f"{atlas_name}_Decal_{index:02}", also=bpy.data.meshes,
            )
            pivot = plane.world(pivots[footprint.group])
            matrix = plane.orientation()
            inverse = matrix.to_3x3().transposed()
            matrix.translation = pivot + offset
            vertices = [inverse @ (plane.world(uv) - pivot) for uv in footprint.vertices]
            flip = plane.u_axis.cross(plane.v_axis).dot(plane.normal) < 0
            faces = [tuple(reversed(face)) for face in footprint.faces] if flip else footprint.faces
            mesh = bpy.data.meshes.new(name)
            meshes.append(mesh)
            mesh.from_pydata(vertices, [], faces)
            mesh.materials.append(plane.material)
            uv_layer = mesh.uv_layers.new(name=plane.uv_name)
            loop_uvs = [coord for face in faces for vertex in face for coord in footprint.vertices[vertex]]
            uv_layer.uv.foreach_set("vector", loop_uvs)
            mesh.update()
            obj = bpy.data.objects.new(name, mesh)
            objects.append(obj)
            collection.objects.link(obj)
            obj.matrix_world = matrix
            xs, ys = [v.x for v in vertices], [v.y for v in vertices]
            width, height = max(xs) - min(xs), max(ys) - min(ys)
            obj[PROP_ATLAS_PIVOT] = (
                (min(xs) + max(xs)) * .5 / width,
                (min(ys) + max(ys)) * .5 / height,
            )
    except Exception:
        for obj in objects:
            bpy.data.objects.remove(obj, do_unlink=True)
        for mesh in meshes:
            bpy.data.meshes.remove(mesh)
        bpy.data.collections.remove(collection)
        raise

    for obj in context.selected_objects:
        obj.select_set(False)
    context.view_layer.update()
    for obj in objects:
        obj.select_set(True)
    context.view_layer.objects.active = objects[0]
    return objects


def library_destination(context, new_name):
    if not new_name:
        selected = context.scene.bam_decalit_saved_collection
        if not selected or selected == library.BUNDLED_COLLECTION:
            return library.SAVED_COLLECTION_SCENE
        return selected
    base = library.sanitize_collection_name(new_name)
    candidate, number = base, 2
    while library.collection_paths(candidate)["root"].exists():
        candidate = f"{base}_{number}"
        number += 1
    return candidate


def add_objects_to_library(context, objects, destination, create_new):
    scene = context.scene
    previous_collection = scene.bam_decalit_saved_collection
    if create_new:
        paths = library.collection_paths(destination)
        paths["root"].parent.mkdir(parents=True, exist_ok=True)
        paths["root"].mkdir()
        library.create_empty_decal_collection(destination)
    if previous_collection != destination:
        scene.bam_decalit_saved_collection = destination
    first_index = len(scene.bam_decalit_decals)
    original_index = scene.bam_decalit_decal_index
    try:
        added_ids = {
            library.add_object_decal(context, obj, render_preview=False).decal_id
            for obj in objects
        }
        if destination != library.SAVED_COLLECTION_SCENE:
            library.ensure_decal_sources_loaded_for_save(context)
            paths = library.save_decal_collection(context, destination, render_previews=False)
            saved = library.read_collection_manifest(paths, migrate=False)
            saved_ids = {entry["decal_id"] for entry in saved.get("decals", ())}
            if not added_ids.issubset(saved_ids):
                raise ValueError("Could not save the decal collection")
    except (OSError, RuntimeError, ValueError):
        for index in range(len(scene.bam_decalit_decals) - 1, first_index - 1, -1):
            scene.bam_decalit_decals.remove(index)
        library.select_decal_index(context, original_index)
        if previous_collection != destination:
            scene.bam_decalit_saved_collection = previous_collection or library.SAVED_COLLECTION_SCENE
        if create_new:
            if not paths["blend"].exists():
                try:
                    paths["manifest"].unlink(missing_ok=True)
                except OSError:
                    pass
        raise
    library.select_decal_index(context, first_index)
    library.queue_missing_preview_regeneration(scene)
