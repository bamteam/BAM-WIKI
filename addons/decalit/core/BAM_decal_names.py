import re
from itertools import count


BLENDER_NUMBER_SUFFIX = re.compile(r"(?:\.[0-9]{3,})+$")
BLENDER_ID_NAME_BYTES = 255


def decal_name(name):
    name = BLENDER_NUMBER_SUFFIX.sub("", str(name or "").strip())
    return name.replace(".", "_").strip() or "Decal"


def unique_decal_name(datablocks, name, *, owner=None, also=None):
    """Choose an available local ID name before Blender can add a dot suffix."""
    base = decal_name(name).encode("utf-8")
    for number in count(1):
        suffix = "" if number == 1 else f"_{number:02}"
        stem = base[:BLENDER_ID_NAME_BYTES - len(suffix)].decode("utf-8", errors="ignore")
        candidate = f"{stem}{suffix}"
        occupied = datablocks.get((candidate, None))
        if (occupied is None or occupied == owner) and (also is None or also.get((candidate, None)) is None):
            return candidate
