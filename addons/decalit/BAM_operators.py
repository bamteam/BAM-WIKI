"""Compatibility imports for placement operators and helper functions."""

from .modules.BAM_operator_constants import *
from .modules.BAM_object_utils import *
from .modules.BAM_surface import *
from .modules.BAM_modal_state import *
from .modules.BAM_topology import *
from .modules.BAM_volume_topology import *
from .modules.BAM_volume_mode import *
from .modules.BAM_carve import *
from .modules.BAM_modal_math import *
from .modules.BAM_decal_objects import *
from .modules.BAM_placement_modal import *
from .modules.BAM_topology import _write_topology_patch_mesh


def register():
    from .modules import BAM_placement_modal

    BAM_placement_modal.register()


def unregister():
    from .modules import BAM_placement_modal

    BAM_placement_modal.unregister()
