_needs_reload = "bpy" in locals()

import bpy

from .core import BAM_atlas_contour, BAM_atlas_cut, BAM_atlas_mesh, BAM_placement_math, BAM_surface_uv
from .projection import BAM_projection_nodes
from .projection import BAM_volume_projection_nodes
from .shaders import BAM_sdf_shader
from .overlay import BAM_atlas_overlay, BAM_depth_guides, BAM_overlay
from .core import BAM_properties
from .library import BAM_decal_library
from .modules import BAM_operator_constants
from .modules import BAM_object_utils
from .modules import BAM_surface
from .modules import BAM_modal_state
from .modules import BAM_status_bar
from .modules import BAM_topology
from .modules import BAM_drag_surface
from .modules import BAM_volume_topology
from .modules import BAM_volume_mode
from .modules import BAM_carve
from .modules import BAM_modal_math
from .modules import BAM_decal_objects
from .modules import BAM_normal_update
from .modules import BAM_placement_modal
from .modules import BAM_atlas_edits, BAM_atlas_source, BAM_atlas_maker
from .ui import BAM_atlas_ui, BAM_library_tooltip, BAM_ui
from .overlay import BAM_quick_edit

if _needs_reload:
    import importlib

    BAM_atlas_contour = importlib.reload(BAM_atlas_contour)
    BAM_atlas_mesh = importlib.reload(BAM_atlas_mesh)
    BAM_atlas_cut = importlib.reload(BAM_atlas_cut)
    BAM_placement_math = importlib.reload(BAM_placement_math)
    BAM_surface_uv = importlib.reload(BAM_surface_uv)
    BAM_volume_projection_nodes = importlib.reload(BAM_volume_projection_nodes)
    BAM_projection_nodes = importlib.reload(BAM_projection_nodes)
    BAM_sdf_shader = importlib.reload(BAM_sdf_shader)
    BAM_depth_guides = importlib.reload(BAM_depth_guides)
    BAM_overlay = importlib.reload(BAM_overlay)
    BAM_properties = importlib.reload(BAM_properties)
    BAM_decal_library = importlib.reload(BAM_decal_library)
    BAM_operator_constants = importlib.reload(BAM_operator_constants)
    BAM_object_utils = importlib.reload(BAM_object_utils)
    BAM_surface = importlib.reload(BAM_surface)
    BAM_modal_state = importlib.reload(BAM_modal_state)
    BAM_status_bar = importlib.reload(BAM_status_bar)
    BAM_topology = importlib.reload(BAM_topology)
    BAM_drag_surface = importlib.reload(BAM_drag_surface)
    BAM_volume_topology = importlib.reload(BAM_volume_topology)
    BAM_volume_mode = importlib.reload(BAM_volume_mode)
    BAM_carve = importlib.reload(BAM_carve)
    BAM_modal_math = importlib.reload(BAM_modal_math)
    BAM_decal_objects = importlib.reload(BAM_decal_objects)
    BAM_normal_update = importlib.reload(BAM_normal_update)
    BAM_placement_modal = importlib.reload(BAM_placement_modal)
    BAM_atlas_overlay = importlib.reload(BAM_atlas_overlay)
    BAM_atlas_edits = importlib.reload(BAM_atlas_edits)
    BAM_atlas_source = importlib.reload(BAM_atlas_source)
    BAM_atlas_maker = importlib.reload(BAM_atlas_maker)
    BAM_atlas_ui = importlib.reload(BAM_atlas_ui)
    BAM_library_tooltip = importlib.reload(BAM_library_tooltip)
    BAM_ui = importlib.reload(BAM_ui)
    BAM_quick_edit = importlib.reload(BAM_quick_edit)


def register():
    BAM_topology.register()
    BAM_properties.register()
    BAM_decal_library.register()
    BAM_placement_modal.register()
    BAM_atlas_maker.register()
    BAM_atlas_ui.register()
    BAM_ui.register()
    BAM_quick_edit.register()


def unregister():
    BAM_quick_edit.unregister()
    BAM_ui.unregister()
    BAM_atlas_ui.unregister()
    BAM_atlas_maker.unregister()
    BAM_placement_modal.unregister()
    BAM_decal_library.unregister()
    BAM_properties.unregister()
    BAM_topology.unregister()
    BAM_sdf_shader.reset_sdf_resources()
