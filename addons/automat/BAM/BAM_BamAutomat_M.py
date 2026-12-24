print("[BAM] AutoMat Module Loaded")

'''
Copyright (C) 2025

Created by AlexeyHRDesign

'''

# ##### BEGIN GPL LICENSE BLOCK #####
#
#  This program is free software; you can redistribute it and/or
#  modify it under the terms of the GNU General Public License
#  as published by the Free Software Foundation; either version 2
#  of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software Foundation,
#  Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.
#
# ##### END GPL LICENSE BLOCK #####


import bpy
from .register import register_class, unregister_class
from .BAM_Version_M import draw_bam_addon_version_header
from .Modules import BAM_MMOverlay as BAM_MaterialManagerCustom_M
import os
import time
import json
import sys

    
# Get the path to the current file (addon script)
addon_dir = os.path.dirname(__file__)
# The path to the preset file
preset_file_path = os.path.join(addon_dir, "material_presets.json")

# Check if the file exists
if not os.path.exists(preset_file_path) or os.stat(preset_file_path).st_size == 0:
    # Если файл не существует или пуст, инициализируем его с пустым объектом
    with open(preset_file_path, 'w') as outfile:
        json.dump({}, outfile)

# Safely download the data from the fileа
with open(preset_file_path, 'r') as infile:
    presets = json.load(infile)


# --- Default presets (shipped with addon, read-only) ---
addon_presets_dir = os.path.join(addon_dir, "presets")

# --- User presets (persistent, never overwritten) ---
user_config_dir = bpy.utils.user_resource('CONFIG')
bam_user_dir = os.path.join(user_config_dir, "BAM")
user_presets_dir = os.path.join(bam_user_dir, "presets")

# Ensure folders exist
os.makedirs(addon_presets_dir, exist_ok=True)
os.makedirs(user_presets_dir, exist_ok=True)



def convert_old_presets():
    old_preset_path = os.path.join(addon_dir, "material_presets.json")
    if os.path.exists(old_preset_path):
        with open(old_preset_path, 'r') as infile:
            old_presets = json.load(infile)
        
        for preset_name, preset_data in old_presets.items():
            preset_file = os.path.join(presets_dir, f"{preset_name}_bpres.json")
            if not os.path.exists(preset_file):  # Создаем файл, если его нет
                with open(preset_file, 'w') as outfile:
                    json.dump(preset_data, outfile, indent=4)
        
        # Старый файл можно удалить после конвертации
        os.remove(old_preset_path)

convert_old_presets()



blender_version = bpy.app.version

# Option to check if the Base Color texture is present
check_basecolor_texture=True

textures_info = {
    "basecolor": {
        "color_space": "sRGB",
        "display_name": "Base Color"
    },
    "normal": {
        "color_space": "Non-Color",
        "display_name": "Normal"
    },
    "roughness": {
        "color_space": "Non-Color",
        "display_name": "Roughness"
    },
    "displacement": {
        "color_space": "Non-Color",
        "display_name": "Displacement"
    },
    "metallic": {
        "color_space": "Non-Color",
        "display_name": "Metallic"
    },
    "emission": {
        "color_space": "sRGB",
        "display_name": "Emission Color" if blender_version >= (3, 5, 0) else "Emission"
    },
    "ao": {
        "color_space": "Non-Color",
        "display_name": "AO"
    },
    "transmission": {
        "color_space": "Non-Color",
        "display_name": "Transmission Weight" if blender_version >= (4, 0, 0) else "Transmission"
    },
    "opacity": {
        "color_space": "Non-Color",
        "display_name": "Alpha"
    },
    "specular": {
        "color_space": "Non-Color",
        "display_name": "Specular IOR Level" if blender_version >= (4, 0, 0) else "Specular"
    },
    "specular_tint": {
        "color_space": "Non-Color",
        "display_name": "Specular Tint" if blender_version >= (3, 4, 0) else "SpecularTint"
    },
    "ior": {
        "color_space": "Non-Color",
        "display_name": "IOR"
    },
    "sheen": {
        "color_space": "Non-Color",
        "display_name": "Sheen Weight" if blender_version >= (4, 0, 0) else "Sheen"
    },
    "sheen_tint": {
        "color_space": "Non-Color",
        "display_name": "Sheen Tint" if blender_version >= (3, 4, 0) else "SheenTint"
    },
    "anisotropic": {
        "color_space": "Non-Color",
        # Principled BSDF uses "Anisotropic"; "Anisotropy" belongs to other shader contexts.
        "display_name": "Anisotropic"
    },

    "clearcoat": {
        "color_space": "Non-Color",
        "display_name": "Coat Weight" if blender_version >= (4, 0, 0) else "Clearcoat"
    },
    "clearcoat_roughness": {
        "color_space": "Non-Color",
        "display_name": "Coat Roughness" if blender_version >= (4, 0, 0) else "Clearcoat Roughness"
    },
    "subsurface": {
        "color_space": "Non-Color",
        "display_name": "Subsurface Weight" if blender_version >= (4, 0, 0) else "Subsurface"
    },
}




# Define available Colorspaces
if blender_version >= (5, 0, 0):
    colorspace_items = [
        ("ACES 1.3 sRGB", "ACES 1.3 sRGB", "ACES 1.3 sRGB"),
        ("ACES 2.0 sRGB", "ACES 2.0 sRGB", "ACES 2.0 sRGB"),
        ("ACES2065-1", "ACES2065-1", "ACES2065-1"),
        ("ACEScc", "ACEScc", "ACEScc"),
        ("ACEScct", "ACEScct", "ACEScct"),
        ("ACEScg", "ACEScg", "ACEScg"),
        ("AgX Base sRGB", "AgX Base sRGB", "AgX Base sRGB"),
        ("AgX Log", "AgX Log", "AgX Log"),
        ("Display P3", "Display P3", "Display P3"),
        ("Filmic Log", "Filmic Log", "Filmic Log"),
        ("Filmic sRGB", "Filmic sRGB", "Filmic sRGB"),
        ("Khronos PBR Neutral sRGB", "Khronos PBR Neutral sRGB", "Khronos PBR Neutral sRGB"),
        ("Linear CIE-XYZ D65", "Linear CIE-XYZ D65", "Linear CIE-XYZ D65"),
        ("Linear CIE-XYZ E", "Linear CIE-XYZ E", "Linear CIE-XYZ E"),
        ("Linear DCI-P3 D65", "Linear DCI-P3 D65", "Linear DCI-P3 D65"),
        ("Linear FilmLight E-Gamut", "Linear FilmLight E-Gamut", "Linear FilmLight E-Gamut"),
        ("Linear Rec.2020", "Linear Rec.2020", "Linear Rec.2020"),
        ("Linear Rec.709", "Linear Rec.709", "Linear Rec.709"),
        ("Non-Color", "Non-Color", "Non-Color"),
        ("Rec.1886", "Rec.1886", "Rec.1886"),
        ("Rec.2020", "Rec.2020", "Rec.2020"),
        ("Rec.2100-HLG", "Rec.2100-HLG", "Rec.2100-HLG"),
        ("Rec.2100-PQ", "Rec.2100-PQ", "Rec.2100-PQ"),
        ("sRGB", "sRGB", "sRGB"),
        ("scene_linear", "scene_linear", "scene_linear"),
    ]

elif blender_version[0] >= 4:
    colorspace_items = [
        ("ACES2065-1", "ACES2065-1", "ACES2065-1"),
        ("ACEScg", "ACEScg", "ACEScg"),
        ("AgX Base Display P3", "AgX Base Display P3", "AgX Base Display P3"),
        ("AgX Base Rec.1886", "AgX Base Rec.1886", "AgX Base Rec.1886"),
        ("AgX Base Rec.2020", "AgX Base Rec.2020", "AgX Base Rec.2020"),
        ("AgX Base sRGB", "AgX Base sRGB", "AgX Base sRGB"),
        ("AgX Log", "AgX Log", "AgX Log"),
        ("Display P3", "Display P3", "Display P3"),
        ("Filmic Log", "Filmic Log", "Filmic Log"),
        ("Filmic sRGB", "Filmic sRGB", "Filmic sRGB"),
        ("Khronos PBR Neutral sRGB", "Khronos PBR Neutral sRGB", "Khronos PBR Neutral sRGB"),
        ("Linear CIE-XYZ D65", "Linear CIE-XYZ D65", "Linear CIE-XYZ D65"),
        ("Linear CIE-XYZ E", "Linear CIE-XYZ E", "Linear CIE-XYZ E"),
        ("Linear DCI-P3 D65", "Linear DCI-P3 D65", "Linear DCI-P3 D65"),
        ("Linear FilmLight E-Gamut", "Linear FilmLight E-Gamut", "Linear FilmLight E-Gamut"),
        ("Linear Rec.2020", "Linear Rec.2020", "Linear Rec.2020"),
        ("Linear Rec.709", "Linear Rec.709", "Linear Rec.709"),
        ("Non-Color", "Non-Color", "Non-Color"),
        ("Rec.1886", "Rec.1886", "Rec.1886"),
        ("Rec.2020", "Rec.2020", "Rec.2020"),
        ("sRGB", "sRGB", "sRGB"),
    ]

elif (3, 6) <= blender_version < (4, 0):
    colorspace_items = [
        ("ACES2065-1", "ACES2065-1", "ACES2065-1"),
        ("ACEScg", "ACEScg", "ACEScg"),
        ("Display P3", "Display P3", "Display P3"),
        ("Filmic Log", "Filmic Log", "Filmic Log"),
        ("Filmic sRGB", "Filmic sRGB", "Filmic sRGB"),
        ("Khronos PBR Neutral sRGB", "Khronos PBR Neutral sRGB", "Khronos PBR Neutral sRGB"),
        ("Linear FilmLight E-Gamut", "Linear FilmLight E-Gamut", "Linear FilmLight E-Gamut"),
        ("Linear Rec.2020", "Linear Rec.2020", "Linear Rec.2020"),
        ("Linear Rec.709", "Linear Rec.709", "Linear Rec.709"),
        ("Non-Color", "Non-Color", "Non-Color"),
        ("sRGB", "sRGB", "sRGB"),
    ]

elif (3, 4) <= blender_version < (3, 6):
    colorspace_items = [
        ("ACEScg", "ACEScg", "ACEScg"),
        ("Filmic Log", "Filmic Log", "Filmic Log"),
        ("Filmic sRGB", "Filmic sRGB", "Filmic sRGB"),
        ("Linear Rec.709", "Linear Rec.709", "Linear Rec.709"),
        ("Linear Rec.2020", "Linear Rec.2020", "Linear Rec.2020"),
        ("Khronos PBR Neutral sRGB", "Khronos PBR Neutral sRGB", "Khronos PBR Neutral sRGB"),
        ("Non-Color", "Non-Color", "Non-Color"),
        ("sRGB", "sRGB", "sRGB"),
    ]

elif (3, 3) <= blender_version < (3, 4):
    colorspace_items = [
        ("ACEScg", "ACEScg", "ACEScg"),
        ("Filmic Log", "Filmic Log", "Filmic Log"),
        ("Filmic sRGB", "Filmic sRGB", "Filmic sRGB"),
        ("Linear Rec.709", "Linear Rec.709", "Linear Rec.709"),
        ("Linear Rec.2020", "Linear Rec.2020", "Linear Rec.2020"),
        ("Non-Color", "Non-Color", "Non-Color"),
        ("sRGB", "sRGB", "sRGB"),
    ]

else:
    colorspace_items = [
        ("Filmic Log", "Filmic Log", "Filmic Log"),
        ("Filmic sRGB", "Filmic sRGB", "Filmic sRGB"),
        ("Linear", "Linear", "Linear"),
        ("Linear ACEScg", "Linear ACEScg", "Linear ACEScg"),
        ("Non-Color", "Non-Color", "Non-Color"),
        ("Raw", "Raw", "Raw"),
        ("sRGB", "sRGB", "sRGB"),
        ("Rec.709", "Rec.709", "Rec.709"),
    ]


# ------------------------------------------------------------
# IOR presets based on material name
# ------------------------------------------------------------

IOR_DEFAULT = 1.45

IOR_NAME_PRESETS = {
    # Glass & transparent
    "glass": 1.5,
    "window": 1.5,

    # Liquids
    "water": 1.325,
    "liquid": 1.325,
    "ice": 1.309,

    # Asphalt / road
    "asphalt": 1.635,
    "road": 1.635,
    "tar": 1.635,

    # Plastics
    "plastic": 1.46,
    "rubber": 1.519,    
    
    # Solid Metalls, Real IOR
    #"iron": 2.95,
    #"copper": 1.100,   # MAX 2.43
    #"bronze": 1.180,
    #"gold": 0.470,
    
    # Solid Metalls fix for Blender
    #"iron": 1.0,
    #"copper": 1.0,
    #"bronze": 1.0,
    #"gold": 1.0,    
    #"metal": 1.0,  
}


def get_ior_from_material_name(material_name: str) -> float:
    """
    Returns IOR based on material name.
    If no keyword matched — returns default IOR.
    """
    name_lower = material_name.lower()

    for keyword, ior in IOR_NAME_PRESETS.items():
        if keyword in name_lower:
            return ior

    return IOR_DEFAULT


def normalize_image_format_key(format_name):
    return str(format_name or "").strip().lower().lstrip(".")


def get_blender_supported_image_extensions():
    extensions = getattr(bpy.path, "extensions_image", ())
    supported = {
        normalize_image_format_key(extension)
        for extension in extensions
        if normalize_image_format_key(extension)
    }

    if supported:
        return supported

    # Fallback for test stubs or older Blender builds that do not expose extensions_image.
    return {"png", "jpg", "jpeg", "tif", "tiff", "exr", "hdr", "bmp", "tga", "webp"}


def is_image_format_supported_on_this_os(format_name):
    format_key = normalize_image_format_key(format_name)
    if not format_key:
        return False
    return format_key in get_blender_supported_image_extensions()


def load_texture_image_safely(full_item_path):
    format_key = normalize_image_format_key(os.path.splitext(full_item_path)[1])
    if not is_image_format_supported_on_this_os(format_key):
        print(f"[BAM] Skipping image format unsupported by this Blender: {full_item_path}")
        return None

    try:
        return bpy.data.images.load(filepath=full_item_path)
    except Exception as exc:
        print(f"[BAM] Skipping texture unreadable by this Blender: {full_item_path} - {exc}")
        return None


def get_active_image_formats():
    # Получаем объект настроек аддона
    preferences = bpy.context.preferences.addons[__package__].preferences

    # Проверяем, что preferences существует
    if not preferences:
        print("[BAM] Preferences not found!")
        return {}

    # Формируем словарь только активных форматов
    active_formats = {
        item.name: item.display_name
        for item in preferences.image_formats
        if item.is_active and is_image_format_supported_on_this_os(item.name)
    }
    return active_formats
    
    


active_image_formats = get_active_image_formats()

# Используем активные форматы в логике
for format_name in active_image_formats.keys():
    print(f"[BAM] Using format: {format_name}")


# Definition of blend_modes
blend_modes = [
    ('OPAQUE', "Opaque", "Opaque Blend Mode"),
    ('CLIP', "Alpha Clip", "Alpha Clip Blend Mode"),
    ('HASHED', "Alpha Hashed", "Alpha Hashed Blend Mode"),
    ('BLEND', "Alpha Blend", "Alpha Blend Blend Mode")
]

bpy.types.Scene.my_blend_mode = bpy.props.EnumProperty(
    name="Blend Mode",
    description="Choose a Blend Mode for material with Opacity maps",
    items=blend_modes,
    default='HASHED'
)

# Vocabulary with Displacement
disp_modes=[
    ('BUMP',"Bump Only","Bump Only"),
    ('DISPLACEMENT',"Displacement Only","Displacement Only"),
    ('BOTH',"Displacement and Bump","Displacement and Bump")
]
bpy.types.Scene.my_disp_mode=bpy.props.EnumProperty(
    name="Displacement Mode",
    description="Choose a Surface Displacement Mode for materials with Displacement maps",
    items=disp_modes,
    default='BOTH'
)

# _channel for each texture map
texture_keys=["basecolor","normal","roughness","metallic","opacity",
              "subsurface","specular","specular_tint",
              "anisotropic","sheen","sheen_tint","clearcoat","clearcoat_roughness",
              "ior","transmission","displacement","emission","ao"]

for key in texture_keys:
    setattr(bpy.types.Scene,key+"_channel",bpy.props.EnumProperty(
        name=key.capitalize()+" ",
        description=f"Select the output color channel for {key} map",
        items=[
            ('RGB','Channel','RGB Channel'),
            ('R','->RED','Red Channel'),
            ('G','->GREEN','Green Channel'),
            ('B','->BLUE','Blue Channel'),
            ('A', '->ALPHA', 'Alpha Channel (from texture alpha output)')
        ],
        default='RGB',
    ))



def resolve_path(path):
    # Converting a Blender-specific relative path to an absolute path
    if path.startswith("//"):
        return bpy.path.abspath(path)
    return path


def update_material_list(self, context):
    if not context or not getattr(context, "scene", None):
        return None

    scene = context.scene
    material_list = scene.material_list

    # ✅ Always clear first, so UI never shows stale content
    material_list.clear()

    path = bpy.path.abspath(scene.texture_folder_path)


    if not path or not os.path.exists(path):
        print(f"[BAM] [update_material_list] Path not found: {path}")
        # Optional: force UI redraw safely
        if getattr(context, "area", None):
            context.area.tag_redraw()
        return None

    print(f"[BAM] [update_material_list] Scanning: {path}")

    materials = detect_materials_in_folder(scene)

    for material in materials:
        item = material_list.add()
        item.name = material
        item.bamam_checked = material not in bpy.data.materials

    # Optional: redraw safely
    if getattr(context, "area", None):
        context.area.tag_redraw()

    # update-callback fix. ValueError: the return value must be None
    #return materials
    return None


def update_material_list_on_load(dummy):
    update_material_list(None, bpy.context)
    return None


def safe_del_scene_property(name):
    if hasattr(bpy.types.Scene, name):
        try:
            delattr(bpy.types.Scene, name)
        except Exception as exc:
            print(f"[BAM] Failed to delete Scene.{name}: {exc}")


def with_temporary_cycles_renderer(func):
    def wrapper(*args, **kwargs):
        context = bpy.context
        if not context or not context.scene:
            print("[BAM] Context or scene is not available.")
            return None

        addon_prefs = None
        try:
            addon_prefs = context.preferences.addons[__package__].preferences
        except KeyError:
            print("[BAM] Addon preferences not found. Using default settings.")

        original_renderer = None
        if addon_prefs and getattr(addon_prefs, 'switch_to_cycles', False):
            original_renderer = context.window.scene.render.engine
            print(f"[BAM] Original renderer: {original_renderer}")
            context.window.scene.render.engine = 'CYCLES'
            print("[BAM] Switched to Cycles")

        try:
            result = func(*args, **kwargs)
        finally:
            if addon_prefs and getattr(addon_prefs, 'switch_to_cycles', False) and original_renderer:
                print(f"[BAM] Switching back to {original_renderer} is Disabled")
                #context.window.scene.render.engine = original_renderer

        return result

    return wrapper


def detect_materials_in_folder(scene):
    path = bpy.path.abspath(scene.texture_folder_path)

    if not os.path.exists(path):
        print(f"[BAM] [detect_materials_in_folder] Path not found: {path}")
        return []
    
    materials = set()
    include_subfolders = scene.include_subfolders

    def check_suffixes(file, suffixes, format):
        file_lower = file.lower()
        for suffix in suffixes:
            if file_lower.endswith(f"{suffix.strip().lower()}.{format.lower()}"):
                return True
        return False

    def get_material_name(file, suffixes):
        for suffix in suffixes:
            suffix_with_format = suffix.strip().lower()
            if file.lower().endswith(suffix_with_format):
                return file[: -len(suffix_with_format)]
        return file

    if include_subfolders:
        for root, dirs, files in os.walk(path):
            for file in files:
                for format in get_active_image_formats().keys():
                    suffixes = getattr(scene, 'basecolor_suffix').split(",")
                    if check_suffixes(file, suffixes, format):
                        material_name = get_material_name(file, [f"{suffix.strip().lower()}.{format.lower()}" for suffix in suffixes])
                        materials.add(material_name)
    else:
        for item in os.listdir(path):
            for format in get_active_image_formats().keys():
                suffixes = getattr(scene, 'basecolor_suffix').split(",")
                if check_suffixes(item, suffixes, format):
                    material_name = get_material_name(item, [f"{suffix.strip().lower()}.{format.lower()}" for suffix in suffixes])
                    materials.add(material_name)

    return list(materials)



def ensure_principled_bsdf_connection(node_tree, shader, output):
    # Get the Surface input from the Material Output node
    output_surface_input = output.inputs['Surface']
    # Check if the Principled BSDF node is connected to this input
    if not output_surface_input.is_linked or (output_surface_input.links[0].from_node != shader):
        # Remove all existing connections to this input
        while output_surface_input.is_linked:
            node_tree.links.remove(output_surface_input.links[0])
        # Create a new connection from Principled BSDF to Material Output
        node_tree.links.new(output_surface_input, shader.outputs['BSDF'])



def set_material_displacement_method(mat, mode):
    """
    Blender 3.x, 4.0  -> mat.cycles.displacement_method
    Blender 4.1+, 5.x -> mat.displacement_method
    """
    if hasattr(mat, "displacement_method"):
        mat.displacement_method = mode
    else:
        mat.cycles.displacement_method = mode


def get_material_displacement_method(mat):
    if hasattr(mat, "displacement_method"):
        return mat.displacement_method
    return mat.cycles.displacement_method



class TextureProcessor:
    def __init__(self, scene, material, nodes, node_tree):
        self.texture_node_cache = {}
        self.separate_node_cache = {}
        self.scene = scene
        self.material = material
        self.nodes = nodes
        self.node_tree = node_tree
        self.vertical_location = 300
        self.ao_texture_node = None


        self.x_offsets = {
            "texcoord": -1400,
            "mapping": -1200,
            "texture": -800,
            "utility": -400,
            "shader": 200,
            "output": 800
        }

        self.base_y = 0
        self.y_step = 280  # расстояние между текстурами
        self.node_positions = {}


    def create_texture_node(self, full_item_path, info_key):
        """Create or return an existing texture node."""
        if full_item_path in self.texture_node_cache:
            return self.texture_node_cache[full_item_path]

        image_name = os.path.basename(full_item_path)

        if image_name in bpy.data.images:
            image = bpy.data.images[image_name]
            if image.filepath_from_user() != full_item_path:
                image.filepath = full_item_path
        else:
            image = load_texture_image_safely(full_item_path)

        if image is None:
            print(f"[BAM] Texture node skipped for unreadable texture: {full_item_path}")
            return None

        texture_node = self.nodes.new(type="ShaderNodeTexImage")
            
        # --- Managing relative and absolute paths ---
        if self.scene.use_relative_paths:
            try:
                rel_path = bpy.path.relpath(full_item_path)
                image.filepath = rel_path
                print(f"[BAM] Using relative path for texture: {rel_path}")
            except ValueError:
                # If the path is on another disk, leave it absolute
                image.filepath = full_item_path
                print(f"[BAM] [Warning] Texture path on different drive, kept absolute: {full_item_path}")
        else:
            # If the checkbox is off, we always convert the path to an absolute path
            abs_path = bpy.path.abspath(full_item_path)
            image.filepath = abs_path
            print(f"[BAM] Using absolute path for texture: {abs_path}")



        color_space = getattr(self.scene, f"{info_key}_colorspace", "sRGB")
        image.colorspace_settings.name = color_space

        texture_node.image = image

        # --- smart positioning ---
        index = len([n for n in self.nodes if n.type == "TEX_IMAGE"])
        y = self.base_y - index * self.y_step
        texture_node.location = (self.x_offsets["texture"], y)
        self.node_positions[info_key] = texture_node.location

        # Подключаем Mapping к Texture
        mapping_node = next((n for n in self.nodes if n.type == 'MAPPING'), None)
        if mapping_node and not texture_node.inputs["Vector"].is_linked:
            self.node_tree.links.new(mapping_node.outputs["Vector"], texture_node.inputs["Vector"])

        self.texture_node_cache[full_item_path] = texture_node
        return texture_node


    def get_or_create_separate_node(self, texture_node):
        """
        Return a single Separate RGB / XYZ node per Texture Image node.
        """

        if texture_node in self.separate_node_cache:
            return self.separate_node_cache[texture_node]

        # Create node
        if blender_version >= (4, 5, 0):
            separate_node = self.nodes.new(type="ShaderNodeSeparateXYZ")
            input_socket_name = "Vector"
        else:
            separate_node = self.nodes.new(type="ShaderNodeSeparateRGB")
            input_socket_name = "Image"

        # Positioning: once, relative to texture
        separate_node.location = (
            texture_node.location.x + 300,
            texture_node.location.y
        )

        # Link texture → separate
        self.node_tree.links.new(
            separate_node.inputs[input_socket_name],
            texture_node.outputs["Color"]
        )

        # Cache it
        self.separate_node_cache[texture_node] = separate_node
        return separate_node



    def create_separate_rgb_node(self):
        raise RuntimeError(
            "[BAM] create_separate_rgb_node() is deprecated. "
            "Use get_or_create_separate_node()."
        )

    def get_separate_input_socket(self, separate_node):
        if "Image" in separate_node.inputs:
            return separate_node.inputs["Image"]
        if "Vector" in separate_node.inputs:
            return separate_node.inputs["Vector"]
        raise KeyError(f"[BAM] Separate node input socket not found: {separate_node.bl_idname}")


    def get_separate_output_socket(self, separate_node, channel):
        if channel not in {"R", "G", "B"}:
            raise ValueError(f"[BAM] Unsupported channel: {channel}")

        if channel in separate_node.outputs:
            return separate_node.outputs[channel]

        mapping = {"R": "X", "G": "Y", "B": "Z"}
        xyz = mapping[channel]
        if xyz in separate_node.outputs:
            return separate_node.outputs[xyz]

        raise KeyError(
            f"[BAM] Separate output not found for channel {channel}: {separate_node.bl_idname}"
        )



    def create_normal_map_node(self, texture_node, channel="RGB"):
        """Создаем узел Normal Map и располагаем его параллельно текстурному узлу."""
        normal_map_node = self.nodes.new(type="ShaderNodeNormalMap")
        normal_map_node.location = (texture_node.location.x + 600, texture_node.location.y)

        separate_node = None
        rgb_curves = None

        if channel in ["R", "G", "B"]:
            # Создаем Separate RGB узел для разбиения каналов
            separate_node = self.get_or_create_separate_node(texture_node)


        if self.scene.invert_normal_map_green_channel:
            # Создаем RGB Curves для инверсии зеленого канала
            rgb_curves = self.nodes.new(type="ShaderNodeRGBCurve")
            rgb_curves.location = (separate_node.location.x + 300 if separate_node else texture_node.location.x + 300,
                                   texture_node.location.y)

            # Настройка кривой для инверсии зеленого канала
            green_curve = rgb_curves.mapping.curves[1]
            green_curve.points[0].location = (0.0, 1.0)
            green_curve.points[1].location = (1.0, 0.0)

            # Подключение к RGB Curves
            if separate_node:
                self.node_tree.links.new(rgb_curves.inputs["Color"], self.get_separate_output_socket(separate_node, channel))
            else:
                self.node_tree.links.new(rgb_curves.inputs["Color"], texture_node.outputs["Color"])

            self.node_tree.links.new(normal_map_node.inputs["Color"], rgb_curves.outputs["Color"])
        else:
            # Подключаем напрямую к Normal Map
            if separate_node:
                self.node_tree.links.new(normal_map_node.inputs["Color"], self.get_separate_output_socket(separate_node, channel))
            else:
                self.node_tree.links.new(normal_map_node.inputs["Color"], texture_node.outputs["Color"])

        return rgb_curves, normal_map_node




    def get_output_node(self):
        """Возвращает или создаёт Material Output, сдвинутый вправо."""
        for node in self.nodes:
            if node.type == "OUTPUT_MATERIAL":
                node.location = (self.x_offsets["output"], 0)
                return node
        output_node = self.nodes.new(type="ShaderNodeOutputMaterial")
        output_node.location = (self.x_offsets["output"], 0)
        return output_node



    def link_texture_to_shader(self, texture_node, separate_node, shader, channel, info_key):
        """Подключаем текстуру к нужному входу шейдера с автоматическим позиционированием."""
        display_name = textures_info[info_key]["display_name"]
        x_base, y_base = self.node_positions.get(info_key, (-800, 0))

        if info_key == "normal":
            rgb_curves, normal_map_node = self.create_normal_map_node(texture_node, channel=channel)
            normal_map_node.location = (x_base + 600, y_base)
            self.node_tree.links.new(shader.inputs["Normal"], normal_map_node.outputs["Normal"])
            return

        if info_key == "roughness":
            if channel in ["R", "G", "B"]:
                separate_node = self.get_or_create_separate_node(texture_node)
                roughness_source = self.get_separate_output_socket(separate_node, channel)
            else:
                roughness_source = texture_node.outputs["Color"]

            if self.scene.invert_roughness:
                invert_node = self.nodes.new(type="ShaderNodeMath")
                invert_node.operation = 'SUBTRACT'
                invert_node.inputs[0].default_value = 1.0
                invert_node.location = (x_base + 300, y_base)

                self.node_tree.links.new(invert_node.inputs[1], roughness_source)
                self.node_tree.links.new(shader.inputs["Roughness"], invert_node.outputs[0])
            else:
                self.node_tree.links.new(shader.inputs["Roughness"], roughness_source)

            return


        if info_key == "displacement":
            shader = self.get_principled_bsdf()
            bsdf_x, bsdf_y = shader.location
            
            disp_x = bsdf_x
            disp_y = bsdf_y - 220
            
            displacement_node = self.nodes.new(type="ShaderNodeDisplacement")
            displacement_node.location = (disp_x, disp_y)

            # Scale
            scale_node = self.nodes.new(type="ShaderNodeValue")
            scale_node.label = "BAM_DispScale"
            scale_node.name = "BAM_DispScale"
            scale_node.outputs[0].default_value = self.scene.bam_disp_scale
            
            scale_node.location = (disp_x - 260, disp_y - 120)

            # Midlevel
            mid_node = self.nodes.new(type="ShaderNodeValue")
            mid_node.label = "BAM_DispMidlevel"
            mid_node.name = "BAM_DispMidlevel"
            mid_node.outputs[0].default_value = self.scene.bam_disp_midlevel
            
            mid_node.location   = (disp_x - 260, disp_y - 180)

            self.node_tree.links.new(
                displacement_node.inputs["Height"],
                texture_node.outputs["Color"]
            )

            self.node_tree.links.new(
                displacement_node.inputs["Scale"],
                scale_node.outputs["Value"]
            )

            self.node_tree.links.new(
                displacement_node.inputs["Midlevel"],
                mid_node.outputs["Value"]
            )

            

            output_node = self.get_output_node()
            if output_node:
                self.node_tree.links.new(output_node.inputs["Displacement"], displacement_node.outputs["Displacement"])
            return

        #
        if channel in ["R", "G", "B"]:
            if not separate_node:
                separate_node = self.get_or_create_separate_node(texture_node)

            self.node_tree.links.new(shader.inputs[display_name], self.get_separate_output_socket(separate_node, channel))

        elif channel == "A":
            # Прямое подключение из alpha выхода текстуры
            self.node_tree.links.new(shader.inputs[display_name], texture_node.outputs["Alpha"])

        else:
            if info_key != "ao":
                self.node_tree.links.new(shader.inputs[display_name], texture_node.outputs["Color"])


        output_node = self.get_output_node()
        ensure_principled_bsdf_connection(self.node_tree, shader, output_node)



    def get_or_create_basecolor_node(self, shader):
        """Возвращаем узел BaseColor или создаем его."""
        for node in self.nodes:
            if node.type == "TEX_IMAGE" and node.image and "basecolor" in node.image.name.lower():
                return node
        return None


    def apply_custom_values_to_all(self):
        """Применяет кастомные значения ко всем обработанным материалам с учетом фильтра."""
        scene = self.scene
        
        print("\n")
        for material in bpy.data.materials:
            # Пропускаем материалы, которые не используют узлы или не были обработаны
            if not material.use_nodes or not material.get("bamam_processed", False):
                continue

            # Проверяем, был ли материал отмечен в списке фильтра
            material_item = next((item for item in scene.material_list if item.name == material.name), None)
            if not material_item or not material_item.bamam_checked:
                print(f"[BAM] Skip material {material.name}, disabled in filter.")
                continue

            node_tree = material.node_tree
            shader = None

            # Ищем узел Principled BSDF
            for node in node_tree.nodes:
                if node.type == "BSDF_PRINCIPLED":
                    shader = node
                    break

            if not shader:
                continue  # Just keep going if we dont have Principled BSDF

            # We apply custom values to all inputs.
            for info_key, info_value in textures_info.items():
                if getattr(scene, f"{info_key}_use_value", False):
                    custom_value = getattr(scene, f"{info_key}_custom_value")
                    display_name = info_value["display_name"]


                    # --- Custom Displacement Height ---
                    if info_key == "displacement":

                        disp_node = next(
                            (n for n in node_tree.nodes if isinstance(n, bpy.types.ShaderNodeDisplacement)),
                            None
                        )


                        if not disp_node:
                            print(f"[BAM] No Displacement node found in {material.name}, skipping custom displacement.")
                            continue

                        height_input = disp_node.inputs["Height"]

                        # Remove existing links (texture → height)
                        while height_input.is_linked:
                            node_tree.links.remove(height_input.links[0])

                        # Create or reuse BAM value node
                        value_node = next(
                            (n for n in node_tree.nodes
                             if n.type == "VALUE" and n.name == "BAM_CustomDispValue"),
                            None
                        )

                        if not value_node:
                            value_node = node_tree.nodes.new(type="ShaderNodeValue")
                            value_node.name = "BAM_CustomDispValue"
                            value_node.label = "BAM Displacement Height"
                            value_node.location = (disp_node.location.x - 200, disp_node.location.y)

                        value_node.outputs[0].default_value = custom_value[0]

                        node_tree.links.new(
                            value_node.outputs[0],
                            height_input
                        )

                        print(f"[BAM] Custom Displacement Height applied to {material.name}: {custom_value[0]}")
                        continue


                    if display_name in shader.inputs:
                        input_socket = shader.inputs[display_name]

                        # Breaking all existing ties
                        while input_socket.is_linked:
                            node_tree.links.remove(input_socket.links[0])

                        # Setting a custom value

                        # Normal input expects VECTOR (XYZ)
                        if info_key == "normal":
                            # Fallback normal direction
                            input_socket.default_value = (0.0, 0.0, 1.0)
                            print(f"[BAM] Normal custom value ignored (vector required). Using default normal.")

                        # Color inputs (RGBA)
                        elif len(custom_value) == 4:
                            input_socket.default_value = custom_value

                        # Vector input (size 3)
                        elif input_socket.type == 'VECTOR':
                            v = custom_value[0]
                            input_socket.default_value = (v, v, v)

                        # Scalar input
                        else:
                            input_socket.default_value = custom_value[0]

                            
                        print(f"[BAM] Applied custom value: {custom_value} for {info_key} in material: {material.name}")



    def process_texture(self, full_item_path, info_key, channel):
        """Обработка текстуры по ключу info_key с учетом пользовательских значений."""
        shader = self.get_principled_bsdf()


        # Если текстуры нет, выводим лог и завершаем
        if not full_item_path:
            print(f"[BAM] The texture for {info_key} absent.")
            return

        # Создаем узел текстуры
        texture_node = self.create_texture_node(full_item_path, info_key)
        if texture_node is None:
            print(f"[BAM] The texture for {info_key} could not be loaded and was skipped.")
            return

        # Создаем или находим MixRGB узел
        mix_node = next(
            (node for node in self.nodes
             if node.type == 'MIX_RGB' and node.blend_type == 'MULTIPLY'),
            None
        )
        if not mix_node:
            mix_node = self.nodes.new(type="ShaderNodeMixRGB")
            mix_node.blend_type = 'MULTIPLY'
            mix_node.inputs["Fac"].default_value = 1.0
            mix_node.inputs["Color2"].default_value = (1.0, 1.0, 1.0, 1.0)  # <-- ВОТ ТУТ
            mix_node.location = (
                texture_node.location.x + 500,
                texture_node.location.y
            )

        # connect BaseColor
        if info_key == "basecolor":
            if channel in ["R", "G", "B"]:
                separate_node = self.get_or_create_separate_node(texture_node)

                self.node_tree.links.new(mix_node.inputs["Color1"], self.get_separate_output_socket(separate_node, channel))
                print(f"[BAM] BaseColor connected via a channel {channel} with Separate RGB.")
            else:
                self.node_tree.links.new(mix_node.inputs["Color1"], texture_node.outputs["Color"])
                print("[BAM] BaseColor connected directly to Mix node.")

            self.node_tree.links.new(shader.inputs["Base Color"], mix_node.outputs["Color"])
            self.node_tree.nodes.active = texture_node
            return

        # connect AO
        if info_key == "ao":
            self.ao_texture_node = texture_node
            print(f"[BAM] AO texture registered with channel: {channel}")

            if channel in ["R", "G", "B"]:
                separate_node = self.get_or_create_separate_node(texture_node)
                self.node_tree.links.new(
                    mix_node.inputs["Color2"],
                    self.get_separate_output_socket(separate_node, channel)
                )
            else:
                self.node_tree.links.new(
                    mix_node.inputs["Color2"],
                    texture_node.outputs["Color"]
                )

            return


        # connect other maps
        self.link_texture_to_shader(texture_node, None, shader, channel, info_key)




    def get_principled_bsdf(self):
        """Возвращаем ноду Principled BSDF"""
        for node in self.nodes:
            if node.type == "BSDF_PRINCIPLED":
                return node
        shader = self.nodes.new(type='ShaderNodeBsdfPrincipled')
        
        shader.location = (0, 0)


        # ------------------------------------------------------------
        # Default IOR setup (auto, name-based)
        # ------------------------------------------------------------

        # Apply only if user is NOT using custom IOR value
        if not getattr(scene, "ior_use_value", False):
            auto_ior = get_ior_from_material_name(material_name)

            if "IOR" in shader.inputs:
                shader.inputs["IOR"].default_value = auto_ior
                print(f"[BAM] Auto IOR set to {auto_ior} for material '{material_name}'")

        
        # specular tint black by default
        shader.inputs["Specular Tint"].default_value = (1.0, 1.0, 1.0, 1.0) if is_blender_4 else 0.5
        
        return shader


def optimize_material_creation(scene, material_name, textures):
    
    print("\n")
    print(f"[BAM] ------------ >>>> MATERIAL Processing: {material_name} <<<< ------------ ")


    
    material = bpy.data.materials.get(material_name) or bpy.data.materials.new(name=material_name)
    material.use_nodes = True
    material["bamam_processed"] = True
    node_tree = material.node_tree
    nodes = node_tree.nodes

    texture_processor = TextureProcessor(scene, material, nodes, node_tree)

    # Finding or creating a node Principled BSDF
    shader = None
    for node in nodes:
        if node.type == "BSDF_PRINCIPLED":
            shader = node
            break
    if not shader:
        shader = nodes.new(type='ShaderNodeBsdfPrincipled')
        shader.location = (200, 0)


    # ------------------------------------------------------------
    # Default IOR setup (auto, name-based)
    # ------------------------------------------------------------

    # Apply only if user is NOT using custom IOR value
    if not getattr(scene, "ior_use_value", False):
        auto_ior = get_ior_from_material_name(material_name)

        if "IOR" in shader.inputs:
            shader.inputs["IOR"].default_value = auto_ior
            print(f"[BAM] Auto IOR set to {auto_ior} for material '{material_name}'")



    # Create or reuse global UV → Mapping chain
    texcoord_node = None
    mapping_node = None
    for node in nodes:
        if node.type == "TEX_COORD":
            texcoord_node = node
        elif node.type == "MAPPING":
            mapping_node = node

    if not texcoord_node:
        texcoord_node = nodes.new(type="ShaderNodeTexCoord")
        texcoord_node.location = (-1400, 0)

    if not mapping_node:
        mapping_node = nodes.new(type="ShaderNodeMapping")
        mapping_node.location = (-1200, 0)

    # Ensure the chain UV → Mapping is connected
    if not mapping_node.inputs["Vector"].is_linked:
        node_tree.links.new(texcoord_node.outputs["UV"], mapping_node.inputs["Vector"])

    # Устанавливаем Specular Tint по умолчанию
    if blender_version[0] >= 4:
        shader.inputs["Specular Tint"].default_value = tuple(scene.default_specular_tint)
    else:
        shader.inputs["Specular Tint"].default_value = scene.default_specular_tint

    # Emission Strength == 1 if we have texture
    has_emission_texture = any(tex[0] == "emission" for tex in textures)
    if "Emission Strength" in shader.inputs:
        shader.inputs["Emission Strength"].default_value = 1.0 if has_emission_texture else 0.0
        print(f"[BAM] Emission Strength set to {shader.inputs['Emission Strength'].default_value} for {material_name}")



    for info_key, channel, full_item_path in textures:
        if os.path.exists(full_item_path):
            texture_processor.process_texture(full_item_path, info_key, channel)

    # Auto-align all nodes into structured columns (1–4 + 2.5)
    def auto_align_material_nodes(node_tree):
        nodes = node_tree.nodes

        # 1️ We divide them by types
        texcoord = next((n for n in nodes if n.type == 'TEX_COORD'), None)
        mapping = next((n for n in nodes if n.type == 'MAPPING'), None)
        bsdf = next((n for n in nodes if n.type == 'BSDF_PRINCIPLED'), None)
        output = next((n for n in nodes if n.type == 'OUTPUT_MATERIAL'), None)
        texture_nodes = [n for n in nodes if n.type == 'TEX_IMAGE']

        # Intermediate nodes (all those who are not textures, BSDFs, or Outputs)
        intermediate_nodes = [
            n for n in nodes
            if n not in texture_nodes
            and n not in (texcoord, mapping, bsdf, output)
            and not n.name.startswith("BAM_Disp")
            and n.type != "DISPLACEMENT"
        ]

        # 2️ Defining positions by X
        x_offsets = {
            "coord": -1400,
            "textures": -800,
            "intermediate": -400,
            "bsdf": 0,
            "output": 600,
        }
        y_step = 280

        # 3️ We lay out textures and intermediate nodes
        # texture
        texture_nodes.sort(key=lambda n: n.location.y, reverse=True)
        base_y = 0
        for i, node in enumerate(texture_nodes):
            node.location.x = x_offsets["textures"]
            node.location.y = base_y - i * y_step

        # Intermediate
        intermediate_nodes.sort(key=lambda n: n.location.y, reverse=True)
        for i, node in enumerate(intermediate_nodes):
            node.location.x = x_offsets["intermediate"]
            node.location.y = base_y - i * y_step

        # 4️ Mapping/Coord centering
        all_middle_nodes = texture_nodes + intermediate_nodes
        if all_middle_nodes:
            y_min = all_middle_nodes[-1].location.y
            y_max = all_middle_nodes[0].location.y
            mid_y = (y_max + y_min) / 2
            if texcoord:
                texcoord.location = (x_offsets["coord"], mid_y)
            if mapping:
                mapping.location = (x_offsets["coord"] + 200, mid_y)

        # 5️ Centering BSDF and Output
        if bsdf and all_middle_nodes:
            y_min = all_middle_nodes[-1].location.y
            y_max = all_middle_nodes[0].location.y
            bsdf.location = (x_offsets["bsdf"], (y_max + y_min) / 2)
        if output and bsdf:
            output.location = (x_offsets["output"], bsdf.location.y)

    def anchor_displacement_to_bsdf(node_tree):
        bsdf = next((n for n in node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if not bsdf:
            return

        disp = next((n for n in node_tree.nodes if n.type == "DISPLACEMENT"), None)
        if not disp:
            return

        disp.location.x = bsdf.location.x
        disp.location.y = bsdf.location.y - 420

        # Anchor BAM controls
        scale = next((n for n in node_tree.nodes if n.name == "BAM_DispScale"), None)
        mid   = next((n for n in node_tree.nodes if n.name == "BAM_DispMidlevel"), None)

        if scale:
            scale.location = (disp.location.x - 0, disp.location.y - 160)
        if mid:
            mid.location = (disp.location.x - 0, disp.location.y - 220)



    # call at the end before return
    if material and material.node_tree:
        auto_align_material_nodes(material.node_tree)
        anchor_displacement_to_bsdf(material.node_tree)
    return material




@with_temporary_cycles_renderer
def create_material_from_textures(path, scene):
    path = bpy.path.abspath(path)
    if not os.path.exists(path):
        print(f"[BAM] [create_material_from_textures(1)] Path not found: {path}")
        return []

    path = resolve_path(path)
    if not os.path.exists(path):
        print(f"[BAM] [create_material_from_textures(3)] Path not found: {path}")
        return []

    materials = []
    materials_textures = {}

    include_subfolders = scene.include_subfolders

    def process_texture_file(full_item_path, item_name, materials_textures):
        for info_key, info_value in textures_info.items():
            suffixes = getattr(scene, info_key + "_suffix").split(",")
            channel = getattr(scene, info_key + "_channel")
            for suffix in suffixes:
                suffix = suffix.strip().lower()
                for format in get_active_image_formats().keys():
                    texture_suffix_with_extension = suffix + "." + format.lower()
                    if item_name.lower().endswith(texture_suffix_with_extension):
                        material_name = item_name[: -len(texture_suffix_with_extension)]
                        if material_name not in materials_textures:
                            materials_textures[material_name] = []
                        materials_textures[material_name].append((info_key, channel, full_item_path))

    if include_subfolders:
        for root, dirs, files in os.walk(path):
            for item in files:
                full_item_path = os.path.join(root, item)
                process_texture_file(full_item_path, item, materials_textures)
    else:
        for item in os.listdir(path):
            full_item_path = os.path.join(path, item)
            process_texture_file(full_item_path, item, materials_textures)

    for material_name, textures in materials_textures.items():
        if not any(material.bamam_checked for material in scene.material_list if material.name == material_name):
            continue

        mat = bpy.data.materials.get(material_name)
        if mat is not None:
            mat.use_fake_user = scene.bam_create_fake_user

        
        if not mat:
            mat = bpy.data.materials.new(name=material_name)
            mat.use_fake_user = scene.bam_create_fake_user



        mat.use_nodes = True
        nodes = mat.node_tree.nodes
        node_tree = mat.node_tree

        shader = None
        output = None
        rgb_curves = None

        for node in nodes:
            if node.type == "BSDF_PRINCIPLED":
                shader = node
            elif node.type == "OUTPUT_MATERIAL":
                output = node
            elif node.type == "ShaderNodeRGBCurve":
                rgb_curves = node

        if not shader:
            shader = nodes.new(type='ShaderNodeBsdfPrincipled')
            shader.location = (0, 0)

        if not output:
            output = nodes.new(type='ShaderNodeOutputMaterial')
            output.location = (400, 0)

        output_surface_input = output.inputs["Surface"]
        if not output_surface_input.is_linked:
            mat.node_tree.links.new(output_surface_input, shader.outputs["BSDF"])

        for node in nodes:
            if node != shader and node != output and node != rgb_curves:
                nodes.remove(node)

        ensure_principled_bsdf_connection(node_tree, shader, output)

        shader.inputs["Base Color"].default_value = (1.0, 1.0, 1.0, 1.0)


        vertical_location = 300

        # Create a dictionary to track which textures have been replaced
        replaced_textures = {key: False for key in textures_info.keys()}


        material = optimize_material_creation(scene, material_name, textures)

        
        #Special event for shaders with alpha maps
        texture_found = False
        print("[BAM] Blend mode check for", material_name)
        #print("[BAM] Opacity suffixes:", getattr(scene, "opacity_suffix"))

        for format in get_active_image_formats().keys():
            suffixes = getattr(scene, "opacity_suffix").split(",")
            #print("Checking format:", format)
            for suffix in suffixes:
                texture_suffix_with_extension = suffix.strip() + "." + format.lower()
                if include_subfolders:
                    for root, _, files in os.walk(path):
                        for file in files:
                            texture_path = os.path.join(root, file)
                            if texture_path.endswith(texture_suffix_with_extension) and material_name in texture_path:
                                #print("Checking path:", texture_path)
                                if os.path.exists(texture_path):
                                    #print(f"Found texture at {texture_path}")
                                    #print(f"[BAM] Setting blend method for {material_name} using {texture_path}")
                                    mat.blend_method = scene.my_blend_mode
                                    texture_found = True
                                    break
                        if texture_found:
                            break
                else:
                    texture_path = os.path.join(path, material_name + texture_suffix_with_extension)
                    #print("Checking path:", texture_path)
                    if os.path.exists(texture_path):
                        #print(f"Found texture at {texture_path}")
                        #print(f"[BAM] Setting blend method for {material_name} using {texture_path}")
                        mat.blend_method = scene.my_blend_mode
                        texture_found = True
                        break
            if texture_found:
                break

        if not texture_found:
            print(f"[BAM] No Opacity texture found for {material_name} material")
        else:
            print(f"[BAM] Blend method set to {mat.blend_method} for material {material_name}")
            
            
            
        #Special even for shaders with displacement maps
        texture_found2 = False
        print("[BAM] Disp mode check for", material_name)
        #print("[BAM] Displcement suffixes:", getattr(scene, "displacement_suffix"))

        for format in get_active_image_formats().keys():
            suffixes = getattr(scene, "displacement_suffix").split(",")
            #print("Checking format:", format)
            for suffix in suffixes:
                texture_suffix_with_extension = suffix.strip() + "." + format.lower()
                if include_subfolders:
                    for root, _, files in os.walk(path):
                        for file in files:
                            texture_path = os.path.join(root, file)
                            if texture_path.endswith(texture_suffix_with_extension) and material_name in texture_path:
                                #print("Checking path:", texture_path)
                                if os.path.exists(texture_path):
                                    
                                    set_material_displacement_method(mat, scene.my_disp_mode)
                           
                                    texture_found2 = True
                                    
                                    break
                        if texture_found2:
                            break
                else:
                    texture_path = os.path.join(path, material_name + texture_suffix_with_extension)
                    #print("Checking path:", texture_path)
                    if os.path.exists(texture_path):

                        set_material_displacement_method(mat, scene.my_disp_mode)                      
                      
                        texture_found2 = True
                        break
            if texture_found2:
                break

        if not texture_found2:
            print(f"[BAM] No Disp texture found for {material_name} material")
        else:
            print(
                f"[BAM] Disp mode set to "
                f"{get_material_displacement_method(mat)} "
                f"for material {material_name}"
            )

        materials.append(material)

            
                    

    return materials

   
class MaterialItem(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty()
    bamam_checked: bpy.props.BoolProperty(default=True)
    temp_bamam_checked: bpy.props.BoolProperty(default=True)

    def is_material_exists(self):
        return self.name in bpy.data.materials

    '''
    @classmethod
    def register(cls):
        bpy.types.PropertyGroup.bamam_checked = bpy.props.BoolProperty(
            name="Checked",
            get=cls.get_bamam_checked,
            set=cls.set_bamam_checked
        )

    def get_bamam_checked(self):
        return self["bamam_checked"] if "bamam_checked" in self else True

    def set_bamam_checked(self, value):
        self["bamam_checked"] = value
        self.temp_bamam_checked = value
    '''

class BAMAM_OT_check_all(bpy.types.Operator):
    bl_idname = "material.check_all"
    bl_label = "Check All"
    bl_description = "Check all materials"

    def execute(self, context):
        for material in context.scene.material_list:
            material.bamam_checked = True
        return {'FINISHED'}

class BAMAM_OT_uncheck_all(bpy.types.Operator):
    bl_idname = "material.uncheck_all"
    bl_label = "Uncheck All"
    bl_description = "Uncheck all materials"

    def execute(self, context):
        for material in context.scene.material_list:
            material.bamam_checked = False
        return {'FINISHED'}

class BAMAM_OT_invert_selection(bpy.types.Operator):
    bl_idname = "material.invert_selection"
    bl_label = "Invert Selection"
    bl_description = "Invert the selection of materials"

    def execute(self, context):
        for material in context.scene.material_list:
            material.bamam_checked = not material.bamam_checked
        return {'FINISHED'}

class BAMAM_UL_material_list(bpy.types.UIList):
    
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            split = layout.split(factor=0.05)

            if item.bamam_checked:
                icon_check = 'CHECKBOX_HLT'
            else:
                icon_check = 'CHECKBOX_DEHLT'

            split.prop(item, "bamam_checked", text="", toggle=True, icon=icon_check)

            # Check if the material exists in the scene
            if item.name in bpy.data.materials:
                icon_text = 'SCENE_DATA'
            else:
                icon_text = 'NONE'

            col = split.column(align=True)
            sub = col.row(align=True)
            
            
            
            sub.label(text=f"{index + 1}. {item.name}")

            # If we have an icon to display, add it
            if icon_text != 'NONE':
                sub.operator("material.dummy_operator", text="", emboss=False, icon=icon_text)

        elif self.layout_type in {'GRID'}:
            layout.prop(item, "bamam_checked", text="", toggle=True)

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        for material in scene.material_list:
            material_row = layout.row(align=True)
            material_row.template_list("BAMAM_UL_material_list", "", scene, "material_list", scene,
                                       "material_list_index", rows=12)
                                       

     
# colorspace func
def match_textures_colorspace(scene):
    for image in bpy.data.images:
        print(f"[BAM] Processing Image: {image.name}, Colorspace: {image.colorspace_settings.name}")
        for info_key, _ in textures_info.items():
            suffix = getattr(scene, f"{info_key}_suffix")
            for format in get_active_image_formats().keys():
                texture_suffix_with_extension = f"{suffix}.{format.lower()}"
                if image.name.endswith(texture_suffix_with_extension):
                    colorspace = getattr(scene, f"{info_key}_colorspace")
                    image.colorspace_settings.name = colorspace
                    print(f"[BAM] Updated Colorspace for {image.name} to {colorspace}")
                    break
                    
    for area in bpy.context.screen.areas:
        if area.type == 'NODE_EDITOR':
            area.tag_redraw()



class BAMAM_OT_match_colorspaces(bpy.types.Operator):
    bl_idname="material.match_colorspaces"
    bl_label="Scene ColorSpace Match"
    bl_description="Apply Color Space rules to all textures in Project."

    def execute(self,context):
        match_textures_colorspace(context.scene)
        self.report({'INFO'},"Color spaces matched!")
        return {'FINISHED'}


        
# Main button for creating and updating materials
class BAMAM_OT_create_bsdf(bpy.types.Operator):
    bl_idname = "material.create_bsdf"
    bl_label = "Create and update Materials"
    bl_description = "Batch Materials Creator and Updater"

    def execute(self, context):
        path = resolve_path(context.scene.texture_folder_path)
        if not os.path.exists(path):
            self.report({'ERROR'}, f"[BAMAM_OT_create_bsdf] Path not found: {path}")
            return {'CANCELLED'}



        # Log of the start of the materials update process
        print("\n")
        print("=======================================================================================")
        print(f"------------------ [BAM] Start Processing Materials (New Operation) ------------------")
        print("=======================================================================================")


        set_bam_runtime_busy(True)
        try:
            materials = create_material_from_textures(path, context.scene)
            
            # Применяем кастомные значения после обработки всех материалов
            texture_processor = TextureProcessor(context.scene, None, None, None)
            texture_processor.apply_custom_values_to_all()

            for material in materials:
                try:
                    BAM_MaterialManagerCustom_M.refresh_overlay_material_preview(material, prioritize=True)
                except Exception as exc:
                    print(f"[BAM] Failed to queue overlay thumbnail refresh for '{material.name}': {exc}")

            try:
                from . import BAM_MaterialManager_M as BAM_MaterialManagerCore_M
                BAM_MaterialManagerCore_M.notify_material_manager_materials_changed(
                    context,
                    materials,
                )
            except Exception as exc:
                print(f"[BAM] Failed to notify Material Manager about AutoMat materials: {exc}")
        finally:
            set_bam_runtime_busy(False)
        
        return {'FINISHED'}




class BAMAM_OT_dummy_operator(bpy.types.Operator):
    bl_idname="material.dummy_operator"
    bl_label="Hi Stranger"
    bl_description="Material already exists in scene"

    def execute(self,context):
        return {'PASS_THROUGH'}


def init_props():
    bpy.types.Scene.invert_normal_map_green_channel = bpy.props.BoolProperty(
        name="Invert Normal Map Green Channel",
        description="Invert the green channel of the normal map",
        default=False
    )

    for key in texture_keys:
        if key == "specular_tint" and blender_version[0] < 4:
            setattr(bpy.types.Scene, f"{key}_use_value", bpy.props.BoolProperty(
                name="Value",
                description=f"[BAM] Use custom value for {key} map",
                default=False
            ))
            setattr(bpy.types.Scene, f"{key}_custom_value", bpy.props.FloatProperty(
                name=f"{key.capitalize()} Custom Value",
                description=f"[BAM] Custom value for {key} map",
                default=0.5,
                min=0.0,
                max=1.0
            ))
        else:
            setattr(bpy.types.Scene, f"{key}_use_value", bpy.props.BoolProperty(
                name="Value",
                description=f"[BAM] Use custom value for {key} map",
                default=False
            ))
            setattr(bpy.types.Scene, f"{key}_custom_value", bpy.props.FloatVectorProperty(
                name=f"{key.capitalize()} Custom Value",
                description=f"[BAM] Custom value for {key} map",
                subtype='COLOR_GAMMA' if key in ["basecolor", "emission", "specular_tint"] else 'NONE',
                size=4 if key in ["basecolor", "emission", "specular_tint"] else 1,
                default=(0.0, 0.0, 0.0, 0.0) if key in ["basecolor", "emission", "specular_tint"] else (1.0,),
                min=0.0,
                max=1.0
            ))

def clear_props():
    safe_del_scene_property("invert_normal_map_green_channel")
    
    for key in texture_keys:
        safe_del_scene_property(f"{key}_use_value")
        safe_del_scene_property(f"{key}_custom_value")
        
        
def update_materials_count(scene):
    path = resolve_path(scene.texture_folder_path)
    if not os.path.exists(path):
        print(f"[update_materials_count] Path not found: {path}")
        return 0

    materials_count = 0

    def check_suffixes(file, suffixes, format):
        file_lower = file.lower()
        for suffix in suffixes:
            if file_lower.endswith(f"{suffix.strip().lower()}.{format.lower()}"):
                return True
        return False

    if scene.include_subfolders:
        for root, dirs, files in os.walk(path):
            for file in files:
                for format in get_active_image_formats().keys():
                    suffixes = getattr(scene, 'basecolor_suffix').split(",")
                    if check_suffixes(file, suffixes, format):
                        materials_count += 1
                        break
    else:
        for item in os.listdir(path):
            for format in get_active_image_formats().keys():
                suffixes = getattr(scene, 'basecolor_suffix').split(",")
                if check_suffixes(item, suffixes, format):
                    materials_count += 1
                    break

    return materials_count

# blender 5.0 value check fix
def draw_custom_value(layout, scene, key):
    prop_name = f"{key}_custom_value"
    if hasattr(scene, prop_name):
        layout.prop(scene, prop_name, text="")


class BAMAM_PT_AutoMat(bpy.types.Panel):
    bl_label = "[BAM] AutoMat"
    bl_idname = "BAMAM_PT_AutoMat"
    bl_space_type = 'VIEW_3D'  # Значение по умолчанию
    bl_region_type = 'UI'      # Значение по умолчанию
    bl_category = '[BAM] AutoMat'  # Значение по умолчанию

    @classmethod
    def poll(cls, context):
        if BAM_MaterialManagerCustom_M.is_browser_window_context(context):
            return False

        try:
            prefs = context.preferences.addons[__package__].preferences
        except KeyError:
            return True

        cls.bl_category = prefs.bl_category_material
        cls.bl_region_type = prefs.bl_region_type_material
        cls.bl_space_type = prefs.bl_space_type_material
        return True

    def draw_header_preset(self, context):
        header_row = self.layout.row(align=True)
        draw_bam_addon_version_header(header_row)
        header_row.separator(factor=4.5, type='SPACE')

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        row = layout.row(align=True)
        split = row.split(factor=0.4)
        split.label(text="TextureFolder:")
        split.prop(scene, "texture_folder_path", text="")
        row.operator("material.force_refresh", text="", icon="FILE_REFRESH")
        row.prop(scene, "include_subfolders", text="Subfolders Scan")
        row.prop(scene, "use_relative_paths", text="Relative Paths")
        
        row = layout.row(align=True)


        box = layout.box()
        row = box.row()
        row.scale_y = 1
        row.alignment = 'CENTER'

        
        if context.scene.texture_folder_path and os.path.exists(bpy.path.abspath(context.scene.texture_folder_path)):
            # The collection is refreshed by callbacks/load/manual refresh; never scan from draw().
            materials_count = len(scene.material_list)
            row.label(text=f"[BAM] Detected Materials in Folder: ", icon="MATSHADERBALL")
            row.label(text=f"{materials_count}", icon="KEYTYPE_JITTER_VEC" if materials_count > 0 else "KEYTYPE_EXTREME_VEC")
            row = box.row(align=True)

            #Create and Update Button
            row.alert = True
            row.operator("material.create_bsdf", icon="FORCE_TEXTURE")

            icon = 'FAKE_USER_ON' if context.scene.bam_create_fake_user else 'FAKE_USER_OFF'
            row.prop(context.scene, "bam_create_fake_user", text="", icon=icon, emboss=True)

        #Set ColorSpace Button
        row = box.row(align=True)
        row.operator("material.match_colorspaces", icon="RESTRICT_COLOR_ON")

        box = layout.box()
        row = box.row()
        row.label(text=f"Definitions Presets", icon="PRESET")
        row = box.row(align=True)
        row.prop(scene, "preset_list", text="Presets")

        row.operator("material.save_preset_dialog", icon="FILE_TICK", text="")  #save preset
        row.operator("material.delete_preset", icon="TRASH", text="") #delete preset

        box = layout.box()
        row = box.row(align=True)
        split = row.split(factor=0.05)
        split.prop(scene, "show_texture_settings", icon='TRIA_DOWN' if scene.show_texture_settings else 'TRIA_RIGHT', emboss=False, text="")
        row = split.row(align=True)
        row.label(text="", icon='NODE_TEXTURE')
        row.label(text="TextureMap Definitions:")
        
        if scene.show_texture_settings:
            row = box.row(align=True)
            row.prop(scene, "invert_normal_map_green_channel")
            row.prop(scene, "invert_roughness")  # Добавляем чекбокс для инверсии Roughness

            row = box.row(align=True)
            split = row.split(factor=0.5)
            split.label(text="Blend Mode for Opacity")
            split.prop(scene, "my_blend_mode", text="")

            row = box.row(align=True)
            split = row.split(factor=0.5)
            split.label(text="Displacement Mode")
            split.prop(scene, "my_disp_mode", text="")
            sub = split.row(align=True)
            split.prop(scene, "bam_disp_scale", text="Scale")
            sub.prop(scene, "bam_disp_midlevel", text="Midlevel")


            main_suffixes = ["basecolor", "normal", "roughness", "metallic", "ao", "opacity", "displacement", "emission"]

            for suffix in main_suffixes:
                display_name = textures_info[suffix]["display_name"]

                row = box.row(align=True)
                split = row.split(factor=0.3)

                # LEFT: label or custom value
                if getattr(scene, f"{suffix}_use_value"):
                    split.label(text=display_name)
                    draw_custom_value(split, scene, suffix)
                else:
                    split.label(text=display_name)
                    split.prop(scene, f"{suffix}_suffix", text="")
                    split.prop(scene, f"{suffix}_channel", text="")

                # RIGHT
                row.prop(scene, f"{suffix}_colorspace", text="")
                row.prop(scene, f"{suffix}_use_value", text="Value")


            row = box.row()
            row.prop(scene, "show_advanced_texture_settings", icon='TRIA_DOWN' if scene.show_advanced_texture_settings else 'TRIA_RIGHT', emboss=True, text="Additional TextureMap Definitions:")

            if scene.show_advanced_texture_settings:

                row = box.row(align=True)
                row.prop(scene, "default_specular_tint", text="Default Specular Tint")

                
                advanced_suffixes = [
                    "subsurface", "specular", "specular_tint",
                    "anisotropic", "sheen", "sheen_tint",
                    "clearcoat", "clearcoat_roughness",
                    "ior", "transmission"
                ]

                for suffix in advanced_suffixes:
                    display_name = textures_info[suffix]["display_name"]

                    row = box.row(align=True)
                    split = row.split(factor=0.3)

                    if getattr(scene, f"{suffix}_use_value"):
                        split.label(text=display_name)
                        draw_custom_value(split, scene, suffix)
                    else:
                        split.label(text=display_name)
                        split.prop(scene, f"{suffix}_suffix", text="")
                        split.prop(scene, f"{suffix}_channel", text="")

                    row.prop(scene, f"{suffix}_colorspace", text="")
                    row.prop(scene, f"{suffix}_use_value", text="Value")


        if scene.texture_folder_path and os.path.exists(bpy.path.abspath(scene.texture_folder_path)):

            box = layout.box()
            row = box.row(align=True)
            split = row.split(factor=0.05)
            split.prop(scene, "show_filter", icon='TRIA_DOWN' if scene.show_filter else 'TRIA_RIGHT', emboss=False, text="")
            row = split.row(align=True)
            row.label(text="", icon='FILTER')
            row.label(text="Materials Create/Update filter")
            
            if scene.show_filter:
           
                #row.scale_y = 1
                #row.alignment = 'LEFT'
                #row.label(text="Materials Create/Update filter.", icon="FILTER")

                row = box.row(align=True)
                row.operator("material.check_all", icon='CHECKBOX_HLT')
                row.operator("material.uncheck_all", icon='CHECKBOX_DEHLT')
                row.operator("material.invert_selection", icon='ARROW_LEFTRIGHT')

                row = box.row(align=True)
                row.template_list("BAMAM_UL_material_list", "", scene, "material_list", scene, "material_list_index")

                if scene.material_list:
                    material = scene.material_list[scene.material_list_index]
        else:
            layout.label(text="Please select a texture folder", icon="ERROR")

# Operator for forced refresh
class BAMAM_OT_ForceRefresh(bpy.types.Operator):
    bl_idname = "material.force_refresh"
    bl_label = "Force Refresh"
    bl_description = "Refresh the texture list"
    
    def execute(self, context):
        combined_update(context.scene, context)
        return {'FINISHED'}

        
# Operator to save the preset
class BAMAM_OT_save_preset_dialog(bpy.types.Operator):
    bl_idname = "material.save_preset_dialog"
    bl_label = "Save Preset"
    bl_description = "Save Material Preset"

    preset_name: bpy.props.StringProperty(name="Preset Name")

    def invoke(self, context, event):
        wm = context.window_manager
        return wm.invoke_props_dialog(self)

    def execute(self, context):
        scene = context.scene
        preset_name = self.preset_name.strip()
        if not preset_name:
            self.report({'WARNING'}, "Preset name cannot be empty")
            return {'CANCELLED'}

        preset_file = os.path.join(user_presets_dir, f"{preset_name}_bpres.json")


        # Сохраняем все текущие настройки
        settings = {
            "suffixes": {key: getattr(scene, f"{key}_suffix").split(",") for key in texture_keys},
            "channels": {key: getattr(scene, f"{key}_channel") for key in texture_keys},
            "colorspaces": {key: getattr(scene, f"{key}_colorspace") for key in texture_keys},
            "additional_settings": {
                "invert_normal_map_green_channel": scene.invert_normal_map_green_channel,
                "blend_mode": scene.my_blend_mode,
                "displacement_mode": scene.my_disp_mode,
                # добавляем default specular tint
                "specular_tint_default": (
                    list(scene.default_specular_tint)
                    if blender_version[0] >= 4
                    else scene.default_specular_tint
                ),
                "disp_scale_default": scene.bam_disp_scale,
                "disp_midlevel_default": scene.bam_disp_midlevel,
            }
        }

        # Записываем в файл
        with open(preset_file, 'w') as outfile:
            json.dump(settings, outfile, indent=4)

        self.report({'INFO'}, f"Preset '{preset_name}' saved")
        return {'FINISHED'}




# Operator to delete a preset
class BAMAM_OT_delete_preset(bpy.types.Operator):
    bl_idname = "material.delete_preset"
    bl_label = "Delete Preset"
    bl_description = "Delete Material Preset"

    def execute(self, context):
        scene = context.scene
        preset_name = scene.preset_list
        preset_file = os.path.join(user_presets_dir, f"{preset_name}_bpres.json")

        if os.path.exists(preset_file):
            os.remove(preset_file)
            self.report({'INFO'}, f"Preset '{preset_name}' deleted")
        else:
            self.report({'WARNING'}, f"Preset file not found: {preset_file}")

        return {'FINISHED'}



def update_preset_items(scene, context):
    items = {}
    
    # 1) Default presets (addon)
    if os.path.exists(addon_presets_dir):
        for file in os.listdir(addon_presets_dir):
            if file.endswith("_bpres.json"):
                name = file.rsplit("_bpres.json", 1)[0]
                items[name] = "DEFAULT"

    # 2) User presets (config)
    if os.path.exists(user_presets_dir):
        for file in os.listdir(user_presets_dir):
            if file.endswith("_bpres.json"):
                name = file.rsplit("_bpres.json", 1)[0]
                items[name] = "USER"

    # Sort: Default first, then alphabetically
    sorted_items = sorted(
        items.items(),
        key=lambda x: (x[1] != "DEFAULT", x[0].lower())
    )

    return [(name, name, src) for name, src in sorted_items]




def apply_preset_settings(scene, preset_name):
    
    
    user_file = os.path.join(user_presets_dir, f"{preset_name}_bpres.json")
    addon_file = os.path.join(addon_presets_dir, f"{preset_name}_bpres.json")

    if os.path.exists(user_file):
        preset_file = user_file
    elif os.path.exists(addon_file):
        preset_file = addon_file
    else:
        print(f"[BAM] Preset not found: {preset_name}")
        return

    
    
    if not os.path.exists(preset_file):
        print(f"Preset file not found: {preset_file}")
        return

    with open(preset_file, 'r') as infile:
        preset_settings = json.load(infile)

    # Применяем суффиксы
    for key, value in preset_settings["suffixes"].items():
        setattr(scene, f"{key}_suffix", ",".join(value) if isinstance(value, list) else value)

    # Применяем каналы
    for key, value in preset_settings["channels"].items():
        setattr(scene, f"{key}_channel", value)

    # Применяем цветовые пространства
    for key, value in preset_settings["colorspaces"].items():
        setattr(scene, f"{key}_colorspace", value)

    # Дополнительные параметры
    additional_settings = preset_settings.get("additional_settings", {})

    scene.invert_normal_map_green_channel = additional_settings.get("invert_normal_map_green_channel", False)
    scene.my_blend_mode = additional_settings.get("blend_mode", "HASHED")
    scene.my_disp_mode = additional_settings.get("displacement_mode", "BOTH")
    scene.bam_disp_scale = additional_settings.get("disp_scale_default", 0.01)
    scene.bam_disp_midlevel = additional_settings.get("disp_midlevel_default", 0.5)



    # Загрузка default specular tint с учетом версии Blender
    if blender_version[0] >= 4:
        default_tint = additional_settings.get("specular_tint_default", (1.0, 1.0, 1.0, 1.0))
        if isinstance(default_tint, list):
            default_tint = tuple(default_tint)
        scene.default_specular_tint = default_tint
    else:
        scene.default_specular_tint = additional_settings.get("specular_tint_default", 0.5)

    print(f"[BAM] Preset '{preset_name}' applied successfully.")


def on_preset_change(self, context):
    scene = context.scene
    preset_name = scene.preset_list

    # save checkboxes state
    saved_filter = {item.name: item.bamam_checked for item in scene.material_list}

    set_bam_runtime_busy(True)
    try:
        # apply preset settings
        apply_preset_settings(scene, preset_name)

        # recover checkboxes
        for item in scene.material_list:
            if item.name in saved_filter:
                item.bamam_checked = saved_filter[item.name]

        # ui update
        for area in bpy.context.screen.areas:
            if area.type in ['PROPERTIES', 'VIEW_3D']:
                area.tag_redraw()
    finally:
        set_bam_runtime_busy(False)

    print(f"[BAM] Preset '{preset_name}' applied — material filter states preserved.")


# ------------------------------------------------------------------------
# Preset auto-apply on file load. FIX: Dropdown shows preset but values stay default 12/24/2025
# ------------------------------------------------------------------------

_bam_preset_apply_timer_armed = False
_bam_runtime_busy = False


def set_bam_runtime_busy(value):
    global _bam_runtime_busy
    _bam_runtime_busy = bool(value)


def is_bam_runtime_busy():
    return bool(_bam_runtime_busy)


def _bam_apply_selected_preset_on_load():
    global _bam_preset_apply_timer_armed
    _bam_preset_apply_timer_armed = False

    try:
        scene = bpy.context.scene
    except Exception:
        return None

    if scene is None or not hasattr(scene, "preset_list"):
        return None

    preset_name = scene.preset_list

    # do nothing if nothing selected
    if not preset_name:
        return None

    # Verify preset file exists (user or addon)
    user_file = os.path.join(user_presets_dir, f"{preset_name}_bpres.json")
    addon_file = os.path.join(addon_presets_dir, f"{preset_name}_bpres.json")
    if not (os.path.exists(user_file) or os.path.exists(addon_file)):
        # Preset might have been deleted; avoid spamming logs
        return None

    # Preserve material filter checkboxes
    saved_filter = {}
    if hasattr(scene, "material_list"):
        saved_filter = {item.name: item.bamam_checked for item in scene.material_list}

    set_bam_runtime_busy(True)
    try:
        # Apply preset settings
        apply_preset_settings(scene, preset_name)

        # Restore material filter checkboxes
        if hasattr(scene, "material_list"):
            for item in scene.material_list:
                if item.name in saved_filter:
                    item.bamam_checked = saved_filter[item.name]

        # UI redraw (safe across multiple windows)
        wm = bpy.context.window_manager
        for window in wm.windows:
            screen = window.screen
            for area in screen.areas:
                if area.type in {'PROPERTIES', 'VIEW_3D'}:
                    area.tag_redraw()
    finally:
        set_bam_runtime_busy(False)

    print(f"[BAM] Preset '{preset_name}' auto-applied on file load (defaults overwritten).")
    return None


def load_handler(dummy):
    #Called on file load.
    global _bam_preset_apply_timer_armed

    if _bam_preset_apply_timer_armed:
        return

    _bam_preset_apply_timer_armed = True

    # Defer by a tiny amount to avoid initialization order issues
    bpy.app.timers.register(_bam_apply_selected_preset_on_load, first_interval=0.1)


def update_path(scene, context):
    # Normalize path safely
    old_path = scene.texture_folder_path
    absolute_path = bpy.path.abspath(old_path).strip()

    if absolute_path and old_path != absolute_path:
        scene.texture_folder_path = absolute_path

    try:
        update_material_list(None, context)
    except TypeError:
        update_material_list(context)

    if context and getattr(context, "area", None):
        context.area.tag_redraw()


def combined_update(scene, context):
    update_material_list(scene, context)


if blender_version[0] >= 4:
    texture_properties = {
        "basecolor": ("_basecolor", "sRGB", (1.0, 1.0, 1.0, 1.0)),
        "normal": ("_normal", "Non-Color", (1.0, 1.0, 1.0)),
        "roughness": ("_roughness", "Non-Color", (1.0,)),
        "metallic": ("_metallic", "Non-Color", (1.0,)),
        "opacity": ("_opacity", "Non-Color", (1.0,)),
        "subsurface": ("_subsurface", "sRGB", (1.0,)),
        "ao": ("_ao", "sRGB", (1.0,)),
        "specular": ("_specular_ior", "Non-Color", (1.45,)),
        "specular_tint": ("_specular", "Non-Color", (1.0, 1.0, 1.0, 1.0)),
        "anisotropic": ("_anisotropic", "Non-Color", (1.0,)),
        "sheen": ("_sheen", "Non-Color", (1.0,)),
        "sheen_tint": ("_sheen_tint", "Non-Color", (1.0, 1.0, 1.0, 1.0)),
        "clearcoat": ("_clearcoat", "Non-Color", (1.0,)),
        "clearcoat_roughness": ("_clearcoat_roughness", "Non-Color", (1.0,)),
        "ior": ("_ior", "Non-Color", (1.45,)),
        "transmission": ("_transmission", "Non-Color", (1.0,)),
        "displacement": ("_height", "Non-Color", (1.0,)),
        "emission": ("_emissive", "sRGB", (1.0, 1.0, 1.0, 1.0))
    }
else:
    texture_properties = {
        "basecolor": ("_basecolor", "sRGB", (1.0, 1.0, 1.0, 1.0)),
        "normal": ("_normal", "Non-Color", (1.0, 1.0, 1.0)),
        "roughness": ("_roughness", "Non-Color", (1.0,)),
        "metallic": ("_metallic", "Non-Color", (1.0,)),
        "opacity": ("_opacity", "Non-Color", (1.0,)),
        "subsurface": ("_subsurface", "sRGB", (1.0,)),
        "ao": ("_ao", "sRGB", (1.0,)),
        "specular": ("_specular", "Non-Color", (1.0,)),
        "specular_tint": ("_specular_tint", "Non-Color", (0.5,)),
        "anisotropic": ("_anisotropic", "Non-Color", (1.0,)),
        "sheen": ("_sheen", "Non-Color", (1.0,)),
        "sheen_tint": ("_sheen_tint", "Non-Color", (1.0,)),
        "clearcoat": ("_clearcoat", "Non-Color", (1.0,)),
        "clearcoat_roughness": ("_clearcoat_roughness", "Non-Color", (1.0,)),
        "ior": ("_ior", "Non-Color", (1.45,)),
        "transmission": ("_transmission", "Non-Color", (1.0,)),
        "displacement": ("_height", "Non-Color", (1.0,)),
        "emission": ("_emissive", "sRGB", (1.0, 1.0, 1.0, 1.0))
    }


def register():

    register_class(MaterialItem)
    register_class(BAMAM_OT_check_all)
    register_class(BAMAM_OT_uncheck_all)
    register_class(BAMAM_OT_invert_selection)
    register_class(BAMAM_UL_material_list)   
    
    register_class(BAMAM_OT_dummy_operator)
    register_class(BAMAM_OT_save_preset_dialog)
    register_class(BAMAM_OT_delete_preset)
    register_class(BAMAM_OT_create_bsdf)
    register_class(BAMAM_OT_ForceRefresh)    
    register_class(BAMAM_OT_match_colorspaces)    
    
    bpy.types.Scene.bam_create_fake_user = bpy.props.BoolProperty(
        name="Create Fake User",
        description="Set Fake User on created materials, to save them from being deleted.",
        default=True
    )


    bpy.types.Scene.texture_folder_path = bpy.props.StringProperty(
        name="Texture Folder",
        subtype='DIR_PATH',
        default="",
        update=combined_update
    )



    bpy.types.Scene.material_list = bpy.props.CollectionProperty(type=MaterialItem)
    bpy.types.Scene.material_list_index = bpy.props.IntProperty()
    
    bpy.types.Scene.new_preset_name = bpy.props.StringProperty(name="New Preset Name")

    bpy.types.Scene.show_advanced_texture_settings = bpy.props.BoolProperty(
        name="Show Advanced Texture Settings",
        description="Toggle the visibility of advanced texture settings",
        default=False
    )

    bpy.types.Scene.show_texture_settings = bpy.props.BoolProperty(
        name="Show Texture Settings",
        description="Toggle the visibility of texture settings",
        default=True
    )
    
    bpy.types.Scene.show_filter = bpy.props.BoolProperty(
        name="Show Filter",
        description="Toggle the visibility of Filter",
        default=True
    )

    bpy.types.Scene.invert_normal_map_green_channel = bpy.props.BoolProperty(
        name="Flip Normal Green Channel",
        description="Invert the Green channel of the normal map using RGB curves",
        default=False
    )
    bpy.types.Scene.invert_roughness = bpy.props.BoolProperty(
        name="Invert Roughness",
        description="Invert the roughness using RGB curves",
        default=False
    )
    bpy.types.Scene.include_subfolders = bpy.props.BoolProperty(
        name="Include Subfolders",
        description="Search for textures in subfolders",
        default=False,
        update=update_material_list
    )
    
    bpy.types.Scene.use_relative_paths = bpy.props.BoolProperty(
        name="Relative Paths",
        description="Store texture file paths as relative to the current .blend file",
        default=False
    )

    bpy.types.Scene.preset_list = bpy.props.EnumProperty(
        items=update_preset_items,
        name="Presets",
        description="Select a preset to apply",
        update=on_preset_change
    )



    for key, (suffix_default, colorspace_default, custom_value_default) in texture_properties.items():
        setattr(bpy.types.Scene, f"{key}_suffix", bpy.props.StringProperty(
            name=f"{key.capitalize()} Suffix",
            default=suffix_default,
            update=update_material_list
        ))
        setattr(bpy.types.Scene, f"{key}_colorspace", bpy.props.EnumProperty(
            items=colorspace_items,
            name=f"{key.capitalize()}: ColorSpace",
            default=colorspace_default
        ))
        setattr(bpy.types.Scene, f"{key}_use_value", bpy.props.BoolProperty(
            name=f"Value",
            description=f"Use custom value for {key.capitalize()} or set a texture",
            default=False
        ))
        setattr(bpy.types.Scene, f"{key}_custom_value", bpy.props.FloatVectorProperty(
            name=f"{key.capitalize()} Custom Value",
            description=f"Custom value for {key.capitalize()} when texture is not used",
            default=custom_value_default,
            subtype='COLOR' if len(custom_value_default) == 4 else 'NONE',
            size=len(custom_value_default)
        ))

    
    bpy.types.Scene.basecolor_suffix=bpy.props.StringProperty(
        name="Base Color Suffix",
        default="_basecolor, _albedo",
        update=update_material_list
    )
    bpy.types.Scene.ao_suffix=bpy.props.StringProperty(
        name="AO Suffix",
        default="_ao, _ambientocclusion",
    )
    bpy.types.Scene.normal_suffix=bpy.props.StringProperty(
        name="Normal Suffix",
        default="_normal, _nrm",
    )
    bpy.types.Scene.roughness_suffix=bpy.props.StringProperty(
        name="Roughness Suffix",
        default="_roughness",
    )
    bpy.types.Scene.metallic_suffix=bpy.props.StringProperty(
        name="Metallic Suffix",
        default="_metallic, _metalness",
    )
    bpy.types.Scene.opacity_suffix=bpy.props.StringProperty(
        name="Opacity Suffix",
        default="_opacity",
    )
    bpy.types.Scene.subsurface_suffix=bpy.props.StringProperty(
        name="Subsurface Suffix",
        default="_subsurface",
    )

    bpy.types.Scene.specular_suffix=bpy.props.StringProperty(
        name="Specular Suffix",
        default="_specular_ior",
    )
    bpy.types.Scene.specular_tint_suffix=bpy.props.StringProperty(
        name="Specular Tint Suffix",
        default="_specular",
    )
    bpy.types.Scene.anisotropic_suffix=bpy.props.StringProperty(
        name="Anisotropic Suffix",
        default="_anisotropic",
    )
    bpy.types.Scene.sheen_suffix=bpy.props.StringProperty(
        name="Sheen Suffix",
        default="_sheen",
    )
    bpy.types.Scene.sheen_tint_suffix=bpy.props.StringProperty(
        name="Sheen Tint Suffix",
        default="_sheen_tint",
    )
    bpy.types.Scene.clearcoat_suffix=bpy.props.StringProperty(
        name="Clearcoat Suffix",
        default="_clearcoat",
    )
    bpy.types.Scene.clearcoat_roughness_suffix=bpy.props.StringProperty(
        name="Clearcoat Roughness Suffix",
        default="_clearcoat_roughness",
    )
    bpy.types.Scene.ior_suffix=bpy.props.StringProperty(
        name="IOR Suffix",
        default="_ior",
    )
    bpy.types.Scene.transmission_suffix=bpy.props.StringProperty(
        name="Transmission Suffix",
        default="_transmission",
    )
    bpy.types.Scene.displacement_suffix=bpy.props.StringProperty(
        name="Displacement Suffix",
        default="_displacement, _height",
    )
    bpy.types.Scene.emission_suffix=bpy.props.StringProperty(
        name="Emission Suffix",
        default="_emissive",
    )


    bpy.types.Scene.basecolor_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Base Color: ColorSpace",
        default="sRGB"
    )
    bpy.types.Scene.normal_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Normal: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.ao_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="AO: ColorSpace",
        default="sRGB"
    )
    bpy.types.Scene.roughness_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Roughness: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.metallic_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Metallic: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.opacity_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Opacity: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.subsurface_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Subsurface: ColorSpace",
        default="Non-Color"
    )

    bpy.types.Scene.specular_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Specular: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.specular_tint_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Specular Tint: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.anisotropic_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Anisotropic: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.sheen_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Sheen: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.sheen_tint_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Sheen Tint: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.clearcoat_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Clearcoat: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.clearcoat_roughness_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Clearcoat Roughness: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.ior_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="IOR: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.transmission_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Transmission: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.displacement_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Displacement: ColorSpace",
        default="Non-Color"
    )
    bpy.types.Scene.emission_colorspace=bpy.props.EnumProperty(
        items=colorspace_items,
        name="Emission: ColorSpace",
        default="sRGB"
    )

    # Default Specular Tint (registered once globally)
    if blender_version[0] >= 4:
        bpy.types.Scene.default_specular_tint = bpy.props.FloatVectorProperty(
            name="Default Specular Tint",
            subtype='COLOR',
            size=4,
            default=(1.0, 1.0, 1.0, 1.0),
            min=0.0, max=1.0,
            description=(
                "Controls the default color tint for specular reflections.\n\n"
                "• For non-metals: keep it white (1.0, 1.0, 1.0) — this gives neutral, physically-correct reflections.\n"
                "• For metals: this color multiplies the Base Color and can artistically shift highlight tone "
                "(useful for lacquered, painted, or anodized metals).\n"
                "• When Metallic = 1, Blender automatically uses Base Color for reflections; "
                "this tint only adds an optional artistic bias.\n\n"
                "In Blender 4+, Specular Tint is a color value.\n"
                "In Blender 3.x, it is a scalar (default 0.5) controlling blend between white and Base Color reflections."
            )
        )
    else:
        bpy.types.Scene.default_specular_tint = bpy.props.FloatProperty(
            name="Default Specular Tint",
            default=0.5,
            min=0.0, max=1.0,
            description=(
                "Defines how much specular reflections are tinted by Base Color.\n\n"
                "• 0.0 = pure white reflections (no tint)\n"
                "• 1.0 = fully tinted reflections by Base Color\n"
                "• 0.5 = balanced, physically-correct default for non-metals\n\n"
                "In Blender 3.x, Specular Tint is numeric. In Blender 4+, it is a color value for more artistic control."
            )
        )

    bpy.types.Scene.bam_disp_scale = bpy.props.FloatProperty(
        name="Displacement Scale",
        default=0.01,
        min=0.0,
        max=10.0,
        description=(
            "Default displacement intensity for new materials.\n\n"
            "This value controls the strength of height/displacement maps.\n"
            "It is used to initialize the BAM_DispScale node connected to the Displacement input."
        )
    )

    bpy.types.Scene.bam_disp_midlevel = bpy.props.FloatProperty(
        name="Midlevel",
        description="Displacement Midlevel",
        default=0.5,
        min=0.0,
        max=1.0
    )
    

    register_class(BAMAM_PT_AutoMat)

    bpy.app.handlers.load_post.append(load_handler)
    bpy.app.handlers.load_post.append(update_material_list_on_load)

def unregister():
    # Handlers delete
    if update_material_list_on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(update_material_list_on_load)
    if load_handler in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(load_handler)
    
    
    # Property delete
    for property_name in (
        "bam_create_fake_user",
        "material_list_index",
        "invert_normal_map_green_channel",
        "invert_roughness",
        "new_preset_name",
        "show_advanced_texture_settings",
        "show_texture_settings",
        "show_filter",
        "preset_list",
        "texture_folder_path",
        "include_subfolders",
        "use_relative_paths",
        "material_list",
        "default_specular_tint",
        "bam_disp_scale",
        "bam_disp_midlevel",
    ):
        safe_del_scene_property(property_name)

    # Classes unregister
    unregister_class(MaterialItem)
    unregister_class(BAMAM_OT_check_all)
    unregister_class(BAMAM_OT_uncheck_all)
    unregister_class(BAMAM_OT_invert_selection)
    unregister_class(BAMAM_UL_material_list)
    
    unregister_class(BAMAM_OT_dummy_operator)
    unregister_class(BAMAM_OT_save_preset_dialog)
    unregister_class(BAMAM_OT_delete_preset)
    unregister_class(BAMAM_OT_create_bsdf)
    unregister_class(BAMAM_PT_AutoMat)
    unregister_class(BAMAM_OT_ForceRefresh)
    unregister_class(BAMAM_OT_match_colorspaces)

    for key in texture_properties.keys():
        safe_del_scene_property(f"{key}_suffix")
        safe_del_scene_property(f"{key}_colorspace")
        safe_del_scene_property(f"{key}_use_value")
        safe_del_scene_property(f"{key}_custom_value")


if __name__=="__main__":
    register()
