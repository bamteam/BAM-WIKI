"""Save a Decal Maker edit snapshot with its atlas object."""

from base64 import b64decode, b64encode
from dataclasses import asdict, dataclass
from hashlib import blake2b
from io import BytesIO
import json
from zipfile import BadZipFile

import numpy as np

from ..core.BAM_atlas_mesh import Footprint, Mask


_PROPERTY = "bam_decalit_atlas_edits"
_VERSION = 1


@dataclass
class AtlasEdit:
    mask: Mask
    threshold: float | None
    overrides: dict
    pivots: dict
    deleted: set
    footprints: dict
    bridge_limits: dict
    active: int | None


def clear(source):
    if source.is_editable and _PROPERTY in source:
        del source[_PROPERTY]


def _opacity_hash(opacity):
    return blake2b(np.ascontiguousarray(opacity), digest_size=16).hexdigest()


def save(source, image, channel, edit, next_group, group_numbers):
    if not source.is_editable:
        return
    mask = edit.mask
    if not (edit.overrides or edit.pivots or edit.deleted or mask.cuts is not None):
        clear(source)
        return
    metadata = {
        "threshold": edit.threshold,
        "opacity_hash": _opacity_hash(mask.opacity),
        "cell_uv": mask.cell_uv,
        "overrides": edit.overrides,
        "pivots": edit.pivots,
        "deleted": sorted(edit.deleted),
        "footprints": [(level, asdict(part)) for level, part in edit.footprints.values()],
        "bridge_limits": edit.bridge_limits,
        "active": edit.active,
        "next_group": next_group,
        "group_numbers": group_numbers,
    }
    buffer = BytesIO()
    np.savez_compressed(
        buffer, metadata=json.dumps(metadata, separators=(",", ":")),
        labels=mask.labels, coverage=mask.coverage,
        cuts=mask.cuts if mask.cuts is not None else np.empty(0, dtype=bool),
    )
    source[_PROPERTY] = {
        "version": _VERSION, "image": image, "channel": channel, "size": tuple(image.size),
        "data": b64encode(buffer.getbuffer()).decode("ascii"),
    }


def load(source, image, channel, opacity):
    record = source.get(_PROPERTY)
    if record is None:
        return None
    try:
        if (record["version"] != _VERSION or record["image"] != image or record["channel"] != channel
                or tuple(record["size"]) != tuple(image.size)):
            return None
        with np.load(BytesIO(b64decode(record["data"])), allow_pickle=False) as data:
            metadata = json.loads(data["metadata"].item())
            labels, coverage, cuts = data["labels"], data["coverage"], data["cuts"]
        if labels.shape != opacity.shape or coverage.shape != labels.shape or (cuts.size and cuts.shape != labels.shape):
            return None
        mask = Mask(opacity, labels, coverage, int(labels.max()), tuple(metadata["cell_uv"]), cuts if cuts.size else None)
        footprints = {}
        for detail, item in metadata["footprints"]:
            for field in ("vertices", "faces", "edges", "outline"):
                item[field] = tuple(map(tuple, item[field]))
            item["bridge_cells"] = tuple(item["bridge_cells"])
            part = Footprint(**item)
            footprints[part.group] = (detail, part)
        threshold = metadata["threshold"] if metadata["opacity_hash"] == _opacity_hash(opacity) else None
        edit = AtlasEdit(
            mask, threshold, {int(i): group for i, group in metadata["overrides"].items()},
            {int(i): value if isinstance(value, str) else tuple(value) for i, value in metadata["pivots"].items()},
            set(metadata["deleted"]), footprints,
            {int(group): tuple(cells) for group, cells in metadata["bridge_limits"].items()}, metadata["active"],
        )
        return edit, metadata["next_group"], {int(group): number for group, number in metadata["group_numbers"].items()}
    except (AttributeError, BadZipFile, EOFError, KeyError, OSError, TypeError, ValueError):
        return None
