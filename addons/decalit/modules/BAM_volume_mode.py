from .BAM_decal_objects import decal_backface_setting, decal_setting
from .BAM_volume_topology import sync_decal_volume_patch
from ..projection.BAM_projection_nodes import PROJECTION_MODE_VOLUME


def is_volume_projection_mode(projection_mode):
    return projection_mode == PROJECTION_MODE_VOLUME


def volume_patch_settings(context, preview, cage=None):
    if preview is None:
        return 0.0, 0.0, False, True
    if cage is None:
        cage = float(decal_setting(preview, "bam_decalit_cage", context.scene.bam_decalit_cage))
    offset = float(decal_setting(preview, "bam_decalit_offset", context.scene.bam_decalit_offset))
    trim = bool(
        decal_setting(
            preview,
            "bam_decalit_decals_trim",
            getattr(context.scene, "bam_decalit_decals_trim", True),
        )
    )
    backface = bool(decal_backface_setting(preview, True))
    return float(cage), offset, trim, backface


def sync_volume_patch_for_context(context, preview, target, cage=None):
    cage, offset, trim, backface = volume_patch_settings(context, preview, cage=cage)
    return sync_decal_volume_patch(context, preview, target, cage, offset=offset, trim=trim, backface=backface)


def volume_modifier_target_and_mode(context, preview, target, cage):
    return sync_volume_patch_for_context(context, preview, target, cage=cage), PROJECTION_MODE_VOLUME
