import math


PROP_WIDTH = "bam_decalit_width"
PROP_HEIGHT = "bam_decalit_height"
PROP_ATLAS_PIVOT = "_bam_decalit_atlas_pivot"
PROP_SOURCE = "bam_decalit_source"
PROP_TARGET = "bam_decalit_target"
PROP_PREVIEW = "bam_decalit_is_preview"
PROP_BAKED = "_bam_decalit_baked"
PROP_BACKFACE = "bam_decalit_backface"
PROP_CARVE_CUTTER = "bam_decalit_carve_cutter"
PROP_CARVE_HELPER = "bam_decalit_carve_helper"
PROP_TOPOLOGY_PATCH = "bam_decalit_topology_patch"
PROP_TOPOLOGY_PATCH_HELPER = "bam_decalit_topology_patch_helper"
PROP_SURFACE_UV_VERSION = "bam_decalit_surface_uv_version"
SURFACE_UV_VERSION = 1
PROP_FORCE_FAST_FALLBACK = "bam_decalit_force_fast_fallback"
PROP_HIGH_POLY_FALLBACK_ASKED = "bam_decalit_high_poly_fallback_asked"
PROP_HIGH_POLY_FALLBACK_TARGET = "bam_decalit_high_poly_fallback_target"
DECAL_COLLECTION_NAME = "BAM_Decals"
DECAL_DATA_COLLECTION_NAME = "BAM_DecalsData"


def _collection_name_from_preferences(prop_name, fallback):
    try:
        from ..core.BAM_properties import preference_default

        value = preference_default(prop_name, fallback)
    except Exception:
        value = fallback
    value = str(value or "").strip()
    return value or fallback


def decal_collection_name():
    return _collection_name_from_preferences("bam_decalit_decal_collection_name", DECAL_COLLECTION_NAME)


def decal_data_collection_name():
    return _collection_name_from_preferences("bam_decalit_data_collection_name", DECAL_DATA_COLLECTION_NAME)


def decal_footprint_center(decal, width, height):
    offset = decal.get(PROP_ATLAS_PIVOT) if decal is not None else None
    return (float(offset[0]) * width, float(offset[1]) * height) if offset else (0.0, 0.0)


def decal_backface_value(owner, fallback=True):
    if owner is None or not hasattr(owner, "get"):
        return bool(fallback)
    return bool(owner.get(PROP_BACKFACE, fallback))


HIGH_POLY_FALLBACK_THRESHOLD = 1_000_000
TOPOLOGY_PATCH_MERGE_DISTANCE = 1e-5
DRAG_MOVE = "MOVE"
DRAG_RESIZE = "RESIZE"
DRAG_ROTATE = "ROTATE"
DRAG_ALIGN = "ALIGN"
DRAG_AXIS_MOVE = "AXIS_MOVE"
DRAG_AXIS_PLANE = "AXIS_PLANE"
DRAG_AXIS_SCALE = "AXIS_SCALE"
DRAG_SIDE_SCALE = "SIDE_SCALE"
BODY_PRESS_BEGIN_HOLD_DRAG = "BEGIN_HOLD_DRAG"
BODY_PRESS_END_STICKY = "END_STICKY"
WHEEL_ADJUST_SCALE = "SCALE"
WHEEL_ADJUST_CAGE = "CAGE"
WHEEL_ADJUST_OFFSET = "OFFSET"
WHEEL_ADJUST_SUBDIVIDE = "SUBDIVIDE"
WHEEL_ADJUST_ROTATE = "ROTATE"
WHEEL_ADJUST_KEY_TYPES = {"C", "O", "S", "LEFT_CTRL", "RIGHT_CTRL", "CTRL"}
STICKY_WHEEL_EVENT_TYPES = {
    "WHEELUPMOUSE",
    "WHEELDOWNMOUSE",
    "WHEELINMOUSE",
    "WHEELOUTMOUSE",
}
STICKY_SCALE_STEP = 1.05
STICKY_CAGE_STEP = 0.005
STICKY_OFFSET_STEP = 0.001
STICKY_ROTATION_STEP = math.radians(5.0)
STICKY_MOVE_CLICK_THRESHOLD = 12.0
HOLD_MOVE_DRAG_THRESHOLD = 3.0
SUBDIVIDE_MIN = 0
SUBDIVIDE_MAX = 8
AXIS_CAGE_DRAG_PIXELS_PER_UNIT = 100.0
AXIS_SCALE_PIXELS_PER_FACTOR = 100.0
AXIS_Z_ADJUST_CAGE = "CAGE"
AXIS_Z_ADJUST_OFFSET = "OFFSET"
MOVE_STATUS_TEXT = (
    "LMB: Lock/Toggle Move   Wheel: Scale   C+Wheel: Depth   "
    "O+Wheel: Offset   S+Wheel: Subdivide   Ctrl+Wheel: Rotate   "
    "Enter: Apply   Esc: Cancel"
)
EDIT_STATUS_TEXT = (
    "G: Move   S: Scale   R: Rotate   Shift+R: Gizmo   Shift+D: Duplicate   "
    "Shift+LMB: Align   Ctrl+LMB: Reposition   Enter: Apply   Esc: Cancel"
)
HOTKEY_MOVE_STATUS_TEXT = "MMB: Auto Axis   X/Y/Z: Axis   G: Move on Surface   LMB/Enter: Confirm   Esc/RMB: Cancel"
VIEW_NAVIGATION_EVENT_TYPES = {
    "MIDDLEMOUSE",
    "WHEELUPMOUSE",
    "WHEELDOWNMOUSE",
    "WHEELINMOUSE",
    "WHEELOUTMOUSE",
    "TRACKPADPAN",
    "TRACKPADZOOM",
    "MOUSEROTATE",
    "MOUSEPAN",
    "MOUSEZOOM",
    "NDOF_MOTION",
}
MOUSE_EVENT_TYPES = {
    "LEFTMOUSE",
    "MIDDLEMOUSE",
    "RIGHTMOUSE",
    "MOUSEMOVE",
    "INBETWEEN_MOUSEMOVE",
    "WHEELUPMOUSE",
    "WHEELDOWNMOUSE",
    "WHEELINMOUSE",
    "WHEELOUTMOUSE",
    "TRACKPADPAN",
    "TRACKPADZOOM",
    "MOUSEROTATE",
    "MOUSEPAN",
    "MOUSEZOOM",
}

HANDLE_SIGNS = {
    0: (-1.0, -1.0),
    1: (1.0, -1.0),
    2: (1.0, 1.0),
    3: (-1.0, 1.0),
}

