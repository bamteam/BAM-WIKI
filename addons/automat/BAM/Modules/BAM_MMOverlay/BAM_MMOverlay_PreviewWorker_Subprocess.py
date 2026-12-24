import json
import math
import os
import re
import sys
import threading
import time
import traceback

import bpy
from mathutils import Vector


BAM_ADDON_ROOT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
MATERIAL_PREVIEW_SPHERE_FBX_NAME = "MaterialThumbnailSphere.fbx"


def get_request_path():
    if "--" in sys.argv:
        args = sys.argv[sys.argv.index("--") + 1:]
    else:
        args = sys.argv[1:]
    return args[0] if args else ""


def safe_file_stem(name):
    clean = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name)).strip("._")
    return clean or "material"


def write_result_manifest(result_dir, index, result_manifest):
    os.makedirs(result_dir, exist_ok=True)
    result_name = f"{index:04d}_{safe_file_stem(result_manifest.get('material_name', 'material'))}.json"
    result_path = os.path.join(result_dir, result_name)
    temp_path = result_path + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as result_file:
        json.dump(result_manifest, result_file)
    os.replace(temp_path, result_path)


def is_parent_process_alive(parent_pid):
    try:
        parent_pid = int(parent_pid or 0)
    except Exception:
        parent_pid = 0
    if parent_pid <= 0:
        return True

    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            synchronize = 0x00100000
            wait_object_0 = 0x00000000
            wait_timeout = 0x00000102
            kernel32 = ctypes.windll.kernel32
            kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            kernel32.WaitForSingleObject.restype = wintypes.DWORD
            kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
            kernel32.CloseHandle.restype = wintypes.BOOL
            handle = kernel32.OpenProcess(synchronize, False, parent_pid)
            if not handle:
                return True
            try:
                result = kernel32.WaitForSingleObject(handle, 0)
                return result == wait_timeout or result != wait_object_0
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return True

    try:
        os.kill(parent_pid, 0)
        return True
    except OSError:
        return False


def start_parent_process_watchdog(parent_pid):
    try:
        parent_pid = int(parent_pid or 0)
    except Exception:
        parent_pid = 0
    if parent_pid <= 0:
        return

    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            synchronize = 0x00100000
            infinite = 0xFFFFFFFF
            wait_object_0 = 0x00000000
            kernel32 = ctypes.windll.kernel32
            kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            kernel32.WaitForSingleObject.restype = wintypes.DWORD
            kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
            kernel32.CloseHandle.restype = wintypes.BOOL
            handle = kernel32.OpenProcess(synchronize, False, parent_pid)
            if not handle:
                return

            def watch_parent_process():
                try:
                    result = kernel32.WaitForSingleObject(handle, infinite)
                    if result == wait_object_0:
                        os._exit(0)
                finally:
                    try:
                        kernel32.CloseHandle(handle)
                    except Exception:
                        pass

            threading.Thread(target=watch_parent_process, daemon=True).start()
        except Exception:
            return
        return

    def poll_parent_process():
        while True:
            if not is_parent_process_alive(parent_pid):
                os._exit(0)
            time.sleep(1.0)

    threading.Thread(target=poll_parent_process, daemon=True).start()


def set_scene_render_engine(scene, prefer_cycles=False):
    try:
        engine_items = {item.identifier for item in scene.render.bl_rna.properties["engine"].enum_items}
        if prefer_cycles and "CYCLES" in engine_items:
            scene.render.engine = "CYCLES"
        elif "BLENDER_EEVEE_NEXT" in engine_items:
            scene.render.engine = "BLENDER_EEVEE_NEXT"
        elif "BLENDER_EEVEE" in engine_items:
            scene.render.engine = "BLENDER_EEVEE"
        elif "BLENDER_WORKBENCH" in engine_items:
            scene.render.engine = "BLENDER_WORKBENCH"
    except Exception:
        pass


def get_preview_hdri_search_dirs():
    search_dirs = []
    for resource_type in ("LOCAL", "USER", "SYSTEM"):
        try:
            resource_root = bpy.utils.resource_path(resource_type)
        except Exception:
            resource_root = ""
        if not resource_root:
            continue

        candidates = (
            os.path.join(resource_root, "datafiles", "studiolights", "world"),
            os.path.join(resource_root, "studiolights", "world"),
        )
        for candidate in candidates:
            if candidate not in search_dirs:
                search_dirs.append(candidate)

    return search_dirs


def find_preview_hdri_path():
    addon_hdri_path = os.path.join(BAM_ADDON_ROOT_DIR, "resources", "hdri", "tomoco_studio.exr")
    if os.path.exists(addon_hdri_path):
        return addon_hdri_path

    search_dirs = get_preview_hdri_search_dirs()
    for search_dir in search_dirs:
        studio_path = os.path.join(search_dir, "studio.exr")
        if os.path.exists(studio_path):
            return studio_path

    for search_dir in search_dirs:
        if not os.path.isdir(search_dir):
            continue
        for file_name in sorted(os.listdir(search_dir)):
            if file_name.lower().endswith((".exr", ".hdr")):
                return os.path.join(search_dir, file_name)

    return ""


def configure_preview_world(scene):
    hdri_path = find_preview_hdri_path()
    world = scene.world
    if world is None:
        world = bpy.data.worlds.new("BAMPreviewWorld")
        scene.world = world

    if not hdri_path:
        try:
            world.color = (0.05, 0.05, 0.05)
        except Exception:
            pass
        return ""

    try:
        world.use_nodes = True
        nodes = world.node_tree.nodes
        links = world.node_tree.links
        nodes.clear()

        environment = nodes.new("ShaderNodeTexEnvironment")
        background = nodes.new("ShaderNodeBackground")
        output = nodes.new("ShaderNodeOutputWorld")
        environment.image = bpy.data.images.load(hdri_path, check_existing=True)
        background.inputs["Strength"].default_value = 0.8
        links.new(environment.outputs["Color"], background.inputs["Color"])
        links.new(background.outputs["Background"], output.inputs["Surface"])
        return hdri_path
    except Exception:
        try:
            world.use_nodes = False
            world.color = (0.05, 0.05, 0.05)
        except Exception:
            pass
        return ""


def configure_cycles_preview(scene, enable_displacement=False):
    cycles = getattr(scene, "cycles", None)
    if cycles is None:
        return

    try:
        cycles.samples = 32 if enable_displacement else 16
        cycles.preview_samples = 16 if enable_displacement else 8
    except Exception:
        pass

    try:
        cycles.use_denoising = True
    except Exception:
        pass

    for property_name, value in (
        ("max_bounces", 4),
        ("diffuse_bounces", 2),
        ("glossy_bounces", 2),
        ("transparent_max_bounces", 4),
    ):
        try:
            setattr(cycles, property_name, value)
        except Exception:
            pass

    if not enable_displacement:
        return

    try:
        feature_items = {item.identifier for item in cycles.bl_rna.properties["feature_set"].enum_items}
        if "EXPERIMENTAL" in feature_items:
            cycles.feature_set = "EXPERIMENTAL"
    except Exception:
            pass


def create_preview_key_light(scene, hdri_path):
    light_data = bpy.data.lights.new("BAMPreviewKey", type="AREA")
    light = bpy.data.objects.new("BAMPreviewKey", light_data)
    scene.collection.objects.link(light)
    light.location = (-2.0, -3.0, 3.0)
    light.rotation_euler = (math.radians(60.0), 0.0, math.radians(-35.0))
    light_data.energy = 0.0 if hdri_path else 75.0
    light_data.size = 4.0
    return light


def find_preview_mesh_asset_path():
    asset_path = os.path.join(BAM_ADDON_ROOT_DIR, "resources", "objects", MATERIAL_PREVIEW_SPHERE_FBX_NAME)
    return asset_path if os.path.exists(asset_path) else ""


def ensure_fbx_importer_enabled():
    try:
        bpy.ops.preferences.addon_enable(module="io_scene_fbx")
    except Exception:
        pass


def normalize_preview_mesh_object(obj):
    if obj is None:
        return None

    obj.name = "BAMPreviewMaterialMesh"
    obj.hide_viewport = False
    obj.hide_render = False

    try:
        bpy.context.view_layer.update()
    except Exception:
        pass

    try:
        max_dimension = max(float(value) for value in obj.dimensions)
        if max_dimension > 0.0:
            scale_factor = 2.0 / max_dimension
            obj.scale = tuple(float(component) * scale_factor for component in obj.scale)
            bpy.context.view_layer.update()
    except Exception:
        pass

    try:
        world_corners = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
        center = sum(world_corners, Vector((0.0, 0.0, 0.0))) / len(world_corners)
        obj.location = obj.location - center
        bpy.context.view_layer.update()
    except Exception:
        try:
            obj.location = (0.0, 0.0, 0.0)
        except Exception:
            pass

    return obj


def load_preview_mesh_asset(scene):
    asset_path = find_preview_mesh_asset_path()
    if not asset_path:
        return None

    before_object_names = {obj.name for obj in bpy.data.objects}
    ensure_fbx_importer_enabled()

    try:
        bpy.ops.import_scene.fbx(filepath=asset_path)
    except Exception:
        return None

    imported_objects = [
        obj
        for obj in bpy.data.objects
        if obj.name not in before_object_names
    ]
    mesh_objects = [obj for obj in imported_objects if getattr(obj, "type", "") == "MESH"]
    if not mesh_objects:
        for obj in imported_objects:
            try:
                bpy.data.objects.remove(obj, do_unlink=True)
            except Exception:
                pass
        return None

    preview_mesh = mesh_objects[0]
    for obj in imported_objects:
        if obj == preview_mesh:
            continue
        try:
            bpy.data.objects.remove(obj, do_unlink=True)
        except Exception:
            pass

    try:
        scene.collection.objects.link(preview_mesh)
    except Exception:
        pass

    return normalize_preview_mesh_object(preview_mesh)


def create_fallback_preview_sphere(enable_displacement=False):
    bpy.ops.mesh.primitive_uv_sphere_add(
        segments=64 if enable_displacement else 48,
        ring_count=32 if enable_displacement else 24,
        radius=1.0,
        enter_editmode=False,
        align="WORLD",
        location=(0.0, 0.0, 0.0),
    )
    sphere = bpy.context.active_object
    try:
        bpy.ops.object.shade_smooth()
    except Exception:
        pass

    if enable_displacement:
        try:
            subdivision = sphere.modifiers.new("BAMPreviewSubdivision", type="SUBSURF")
            subdivision.levels = 1
            subdivision.render_levels = 2
        except Exception:
            pass

    return sphere


def prepare_preview_scene(size, enable_displacement=False):
    scene = bpy.context.scene
    for obj in list(scene.objects):
        bpy.data.objects.remove(obj, do_unlink=True)

    set_scene_render_engine(scene, prefer_cycles=enable_displacement)
    configure_cycles_preview(scene, enable_displacement=enable_displacement)
    hdri_path = configure_preview_world(scene)
    scene.render.resolution_x = int(size)
    scene.render.resolution_y = int(size)
    scene.render.film_transparent = True
    try:
        scene.eevee.taa_render_samples = 16
    except Exception:
        pass
    try:
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.look = "Medium High Contrast"
        scene.view_settings.exposure = 0.0
        scene.view_settings.gamma = 1.0
    except Exception:
        pass

    sphere = load_preview_mesh_asset(scene)
    if sphere is None:
        sphere = create_fallback_preview_sphere(enable_displacement=enable_displacement)

    camera_data = bpy.data.cameras.new("BAMPreviewCamera")
    camera = bpy.data.objects.new("BAMPreviewCamera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = (0.0, -3.2, 0.0)
    camera.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = 2.35
    scene.camera = camera

    create_preview_key_light(scene, hdri_path)

    return scene, sphere


def set_displacement_scale_socket_value(socket, displacement_scale):
    if socket is None or not hasattr(socket, "default_value"):
        return False

    try:
        socket.default_value = displacement_scale
        return True
    except Exception:
        return False


def find_input_socket_links(node_tree, socket):
    if node_tree is None or socket is None:
        return []

    try:
        return [link for link in getattr(node_tree, "links", ()) if getattr(link, "to_socket", None) == socket]
    except Exception:
        return []


def set_linked_displacement_scale_socket_value(node_tree, socket, displacement_scale):
    configured = False
    for link in find_input_socket_links(node_tree, socket):
        from_node = getattr(link, "from_node", None)
        from_socket = getattr(link, "from_socket", None)
        if getattr(from_node, "type", "") == "VALUE" and from_socket is not None:
            try:
                from_socket.default_value = displacement_scale
                configured = True
            except Exception:
                configured = set_displacement_scale_socket_value(from_socket, displacement_scale) or configured
            continue
    return configured


def configure_displacement_scale_socket(node_tree, socket, displacement_scale):
    if socket is None:
        return False

    if getattr(socket, "is_linked", False):
        return set_linked_displacement_scale_socket_value(node_tree, socket, displacement_scale)
    return set_displacement_scale_socket_value(socket, displacement_scale)


def is_displacement_scale_socket(socket):
    socket_name = getattr(socket, "name", "")
    normalized_name = re.sub(r"[^a-z0-9]+", " ", str(socket_name).lower()).strip()
    return "displacement" in normalized_name and "scale" in normalized_name


def configure_node_tree_displacement_scale(node_tree, displacement_scale, visited_node_trees=None):
    if node_tree is None:
        return False

    if visited_node_trees is None:
        visited_node_trees = set()

    try:
        node_tree_key = node_tree.as_pointer()
    except Exception:
        node_tree_key = id(node_tree)

    if node_tree_key in visited_node_trees:
        return False
    visited_node_trees.add(node_tree_key)

    configured = False
    for node in getattr(node_tree, "nodes", ()):
        if getattr(node, "type", "") == "GROUP":
            for input_socket in getattr(node, "inputs", ()):
                if is_displacement_scale_socket(input_socket):
                    configured = configure_displacement_scale_socket(node_tree, input_socket, displacement_scale) or configured

            group_node_tree = getattr(node, "node_tree", None)
            configured = configure_node_tree_displacement_scale(group_node_tree, displacement_scale, visited_node_trees) or configured
        elif getattr(node, "type", "") == "DISPLACEMENT":
            scale_input = node.inputs.get("Scale") if hasattr(node, "inputs") else None
            if scale_input is not None:
                if getattr(scale_input, "is_linked", False):
                    configured = configure_displacement_scale_socket(node_tree, scale_input, displacement_scale) or configured
                else:
                    try:
                        scale_input.default_value = displacement_scale
                        configured = True
                    except Exception:
                        pass

    return configured


def configure_preview_displacement_scale(material, displacement_scale):
    node_tree = getattr(material, "node_tree", None)
    if node_tree is None:
        return False

    try:
        displacement_scale = max(0.0, float(displacement_scale))
    except Exception:
        displacement_scale = 0.1

    return configure_node_tree_displacement_scale(node_tree, displacement_scale)


def material_has_displacement_connection(material):
    node_tree = getattr(material, "node_tree", None)
    if node_tree is None:
        return False

    for node in getattr(node_tree, "nodes", ()):
        if getattr(node, "type", "") != "OUTPUT_MATERIAL":
            continue

        displacement_input = node.inputs.get("Displacement") if hasattr(node, "inputs") else None
        if displacement_input is not None and getattr(displacement_input, "is_linked", False):
            return True

    return False


def configure_preview_displacement_material(
    material,
    enable_displacement=False,
    displacement_scale=0.1,
    override_displacement_scale=True,
):
    if not enable_displacement or material is None:
        return False

    if not material_has_displacement_connection(material):
        return False

    configured = False
    if override_displacement_scale and configure_preview_displacement_scale(material, displacement_scale):
        configured = True

    if hasattr(material, "displacement_method"):
        try:
            material.displacement_method = "BOTH"
            configured = True
        except Exception:
            try:
                material.displacement_method = "DISPLACEMENT"
                configured = True
            except Exception:
                pass

    material_cycles = getattr(material, "cycles", None)
    if material_cycles is not None and hasattr(material_cycles, "displacement_method"):
        try:
            material_cycles.displacement_method = "BOTH"
            configured = True
        except Exception:
            try:
                material_cycles.displacement_method = "DISPLACEMENT"
                configured = True
            except Exception:
                pass

    return configured


def get_material_preview_style(material):
    color = tuple(material.diffuse_color[:4]) if hasattr(material, "diffuse_color") else (0.8, 0.8, 0.8, 1.0)
    roughness = 0.45
    metallic = 0.0

    node_tree = getattr(material, "node_tree", None)
    if getattr(material, "use_nodes", False) and node_tree is not None:
        principled = next((node for node in node_tree.nodes if getattr(node, "type", "") == "BSDF_PRINCIPLED"), None)
        if principled is not None:
            base_color_input = principled.inputs.get("Base Color")
            if base_color_input is not None and hasattr(base_color_input, "default_value"):
                value = tuple(base_color_input.default_value)
                if len(value) >= 4:
                    color = value[:4]
            roughness_input = principled.inputs.get("Roughness")
            if roughness_input is not None and hasattr(roughness_input, "default_value"):
                roughness = float(roughness_input.default_value)
            metallic_input = principled.inputs.get("Metallic")
            if metallic_input is not None and hasattr(metallic_input, "default_value"):
                metallic = float(metallic_input.default_value)

    return color, max(0.0, min(1.0, roughness)), max(0.0, min(1.0, metallic))


def build_generated_preview_pixels(material, size):
    color, roughness, metallic = get_material_preview_style(material)
    base_r = max(0.0, min(1.0, float(color[0])))
    base_g = max(0.0, min(1.0, float(color[1])))
    base_b = max(0.0, min(1.0, float(color[2])))
    pixels = []
    light = (-0.42, 0.55, 0.72)
    light_len = math.sqrt(sum(channel * channel for channel in light))
    light = tuple(channel / light_len for channel in light)

    for y in range(size):
        ny = ((y + 0.5) / size) * 2.0 - 1.0
        for x in range(size):
            nx = ((x + 0.5) / size) * 2.0 - 1.0
            radius_sq = (nx * nx) + (ny * ny)
            if radius_sq > 1.0:
                pixels.extend((0.0, 0.0, 0.0, 0.0))
                continue
            nz = math.sqrt(max(0.0, 1.0 - radius_sq))
            diffuse = max(0.0, (nx * light[0]) + (ny * light[1]) + (nz * light[2]))
            shade = 0.20 + (0.72 * diffuse)
            highlight = max(0.0, diffuse - (0.70 - (metallic * 0.15))) ** max(8.0, 28.0 * (1.0 - roughness))
            pixels.extend((
                min(1.0, (base_r * shade) + highlight),
                min(1.0, (base_g * shade) + highlight),
                min(1.0, (base_b * shade) + highlight),
                1.0,
            ))
    return pixels


def save_generated_preview(material, output_path, size):
    image = bpy.data.images.new("BAMGeneratedPreview", width=size, height=size, alpha=True, float_buffer=False)
    try:
        image.pixels.foreach_set(build_generated_preview_pixels(material, size))
        image.filepath_raw = output_path
        image.file_format = "PNG"
        image.save()
    finally:
        bpy.data.images.remove(image)


def render_material_preview(
    scene,
    sphere,
    material,
    output_path,
    size,
    enable_displacement=False,
    displacement_scale=0.1,
    override_displacement_scale=True,
):
    configure_preview_displacement_material(material, enable_displacement=enable_displacement, displacement_scale=displacement_scale, override_displacement_scale=override_displacement_scale)
    sphere.data.materials.clear()
    sphere.data.materials.append(material)
    scene.render.filepath = output_path
    try:
        view_layer = scene.view_layers[0]
        with bpy.context.temp_override(scene=scene, view_layer=view_layer):
            bpy.ops.render.render(write_still=True)
    except Exception:
        save_generated_preview(material, output_path, size)

    if not os.path.exists(output_path):
        save_generated_preview(material, output_path, size)
    return output_path


def load_items_from_library(material_library, items):
    if not material_library or not items:
        return {}

    material_names = []
    for item in items:
        material_name = item.get("material_name", "")
        if material_name and material_name not in material_names:
            material_names.append(material_name)

    with bpy.data.libraries.load(material_library, link=False) as (data_from, data_to):
        available = set(data_from.materials or [])
        requested_names = [name for name in material_names if name in available]
        requested_source_names = list(requested_names)
        data_to.materials = requested_names

    loaded_by_source_name = {
        source_name: material
        for source_name, material in zip(requested_source_names, data_to.materials or [])
        if material is not None
    }
    return {
        item.get("request_id", ""): loaded_by_source_name[item.get("material_name", "")]
        for item in items
        if item.get("request_id", "") and item.get("material_name", "") in loaded_by_source_name
    }


def load_linked_materials(items):
    items_by_library = {}
    for item in items:
        library_filepath = item.get("library_filepath", "")
        if item.get("is_linked") and library_filepath:
            items_by_library.setdefault(library_filepath, []).append(item)

    materials = {}
    for library_filepath, library_items in items_by_library.items():
        materials.update(load_items_from_library(library_filepath, library_items))
    return materials


def load_materials(local_material_library, items):
    local_items = [item for item in items if not item.get("is_linked")]
    materials = load_items_from_library(local_material_library, local_items)
    materials.update(load_linked_materials(items))
    return materials


def main():
    request_path = get_request_path()
    if not request_path:
        return 2

    with open(request_path, "r", encoding="utf-8") as request_file:
        request = json.load(request_file)

    parent_pid = int(request.get("parent_pid", 0) or 0)
    start_parent_process_watchdog(parent_pid)

    items = list(request.get("items", ()))
    if not items:
        items = [
            {
                "request_id": f"local:{material_name}",
                "material_name": material_name,
                "material_name_full": material_name,
                "library_filepath": "",
                "is_linked": False,
            }
            for material_name in request.get("materials", ())
        ]

    result_dir = request["result_dir"]
    size = max(32, int(request.get("size", 192)))
    enable_displacement = bool(request.get("enable_displacement", False))
    override_displacement_scale = bool(request.get("override_displacement_scale", True))
    try:
        displacement_scale = float(request.get("displacement_scale", 0.1))
    except Exception:
        displacement_scale = 0.1
    displacement_scale = max(0.0, displacement_scale)
    material_library = request.get("local_material_library", request.get("material_library", ""))
    os.makedirs(result_dir, exist_ok=True)

    materials = load_materials(material_library, items)
    scene, sphere = prepare_preview_scene(size, enable_displacement=enable_displacement)

    for index, item in enumerate(items):
        if not is_parent_process_alive(parent_pid):
            return 0

        material_name = item.get("material_name", "")
        result_manifest = {
            "request_id": item.get("request_id", ""),
            "material_name": material_name,
            "material_name_full": item.get("material_name_full", material_name),
            "library_filepath": item.get("library_filepath", ""),
            "status": "failed",
            "image_path": "",
            "size": [size, size],
        }
        stop_requested = False
        try:
            material = materials.get(item.get("request_id", ""))
            if material is None:
                raise KeyError(f"Material not found: {material_name}")
            image_path = os.path.join(result_dir, f"{index:04d}_{safe_file_stem(material_name)}.png")
            render_material_preview(
                scene,
                sphere,
                material,
                image_path,
                size,
                enable_displacement=enable_displacement,
                displacement_scale=displacement_scale,
                override_displacement_scale=override_displacement_scale,
            )
            result_manifest.update({
                "status": "ok",
                "image_path": image_path,
            })
        except Exception as exc:
            result_manifest["error"] = str(exc)
            traceback.print_exc()
        finally:
            if not is_parent_process_alive(parent_pid):
                stop_requested = True
            else:
                write_result_manifest(result_dir, index, result_manifest)

        if stop_requested:
            return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
