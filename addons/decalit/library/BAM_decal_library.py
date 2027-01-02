import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from array import array
from functools import lru_cache
from pathlib import Path

import bpy
from bpy.app.handlers import persistent
from mathutils import Matrix

from ..core.BAM_decal_names import BLENDER_NUMBER_SUFFIX, decal_name, unique_decal_name
from ..core.BAM_properties import (
    DEFAULT_PREVIEW_BACKGROUND,
    DEFAULT_PREVIEW_RENDER_ENGINE,
    DEFAULT_PREVIEW_SIZE,
    PREVIEW_BACKGROUND_ITEMS,
    preference_default,
)
from ..modules.BAM_operator_constants import DECAL_DATA_COLLECTION_NAME, PROP_ATLAS_PIVOT, decal_data_collection_name
from ..modules.BAM_object_utils import remap_decal_object_names, rename_decal_object


CONFIG_ROOT = Path(bpy.utils.user_resource("CONFIG", path="BAM/DecalIT", create=False))
ADDON_ROOT = Path(__file__).resolve().parents[1]
TEMP_PREVIEW_DIR = CONFIG_ROOT / "temp"
COLLECTIONS_DIR = CONFIG_ROOT / "collections"
PREVIEW_SUBDIR = "previews"
PREVIEW_SIZE = DEFAULT_PREVIEW_SIZE
PREVIEW_BACKGROUND_COLOR = (13.0 / 255.0, 13.0 / 255.0, 13.0 / 255.0, 1.0)
PREVIEW_STATUS_MISSING = "Missing Preview"
PREVIEW_STATUS_QUEUED = "Queued Preview"
PREVIEW_STATUS_RENDERING = "Rendering"
PREVIEW_STATUS_READY = "Ready"
PREVIEW_STATUS_FAILED = "Preview Failed"
PREVIEW_RENDER_VERSION = 13
TRANSPARENT_PREVIEW_VERSION = 14
PREVIEW_JOB_TIMEOUT_SECONDS = 90.0
MANIFEST_VERSION = 2
LEGACY_MANIFEST_BACKUP_NAME = "manifest.v1.backup.json"
MANIFEST_TOP_LEVEL_FIELDS = {"collection", "version", "decals"}
MANIFEST_DECAL_FIELDS = {
    "decal_id",
    "name",
    "object_name",
    "saved_path",
    "preview_path",
    "preview",
    "preview_image_name",
    "preview_size",
    "preview_version",
    "preview_background",
    "rendered_preview_background",
}
TEXTURE_SUBDIR = "textures"
PREVIEW_SCENE_RELATIVE_PATH = Path("resources") / "preview" / "BAM_decalit_preview_scene.blend"
PRESET_BLEND_SCENE_NAME = "BAM_Decalit_Preset"
PRESET_BLEND_COLLECTION_NAME = "BAM_Decalit_Preset_Decals"
DISPLAY_IMAGE_PREFIX = "BAM_Decalit_Display_"
DISPLAY_IMAGE_RUNTIME_PROP = "bam_decalit_runtime_display_image"
DISPLAY_IMAGE_PREVIEW_PIXELS_KEY_PROP = "bam_decalit_runtime_preview_pixels_key"
DISPLAY_IMAGE_PREVIEW_PIXELS_VERSION = 3
BACKGROUND_IMAGE_NAME = "BAM_Decalit_Preview_Background"
SAVED_COLLECTION_SCENE = "__SCENE__"
SAVED_COLLECTION_NONE = SAVED_COLLECTION_SCENE
SCENE_COLLECTION_LABEL = "Scene"
BUNDLED_COLLECTION = ":bam-test-logos"
BUNDLED_COLLECTION_LABEL = "BAM TEST Logos"
BUNDLED_COLLECTION_FOLDER = "BAM_TEST_Logos"
# Keep the existing implicit indices for Scene and user presets.
BUNDLED_COLLECTION_ENUM_VALUE = 1 << 30
LOADED_PRESET_SOURCE_PROP = "bam_decalit_loaded_preset_source"
LOADED_PRESET_COLLECTION_PROP = "bam_decalit_loaded_preset_collection"
_PREVIEW_QUEUE = []
_PREVIEW_QUEUE_KEYS = set()
_PREVIEW_FORCE_KEYS = set()
_PREVIEW_TIMER_RUNNING = False
_PREVIEW_ACTIVE_JOB = None
_PREVIEW_WORKER = None
_PREVIEW_REQUEST_TOKENS = {}
_DISPLAY_ICON_CACHE = {}
_DISPLAY_ICON_QUEUE = []
_DISPLAY_ICON_QUEUE_KEYS = set()
_DISPLAY_ICON_TIMER_RUNNING = False
_DISPLAY_PREVIEW_COLLECTION = None
_SAVED_COLLECTION_ENUM_CACHE = []
_SAVED_COLLECTION_UPDATE_SUSPENDED = False
_DECAL_ITEM_NAME_UPDATE_SUSPENDED = False


def bundled_preview_scene_path():
    return ADDON_ROOT / PREVIEW_SCENE_RELATIVE_PATH


def sanitize_collection_name(name):
    cleaned = re.sub(r"[^A-Za-z0-9_. -]+", "_", str(name or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._- ")
    cleaned = re.sub(r"_+", "_", cleaned).strip("._- ")
    return cleaned or "Decal_Collection"


def sanitize_file_stem(name):
    return sanitize_collection_name(name)


def normalize_decal_id(value):
    try:
        return uuid.UUID(str(value or "")).hex
    except (ValueError, AttributeError, TypeError):
        return ""


def new_decal_id():
    return uuid.uuid4().hex


def ensure_decal_id(item, used_ids=None):
    decal_id = normalize_decal_id(getattr(item, "decal_id", ""))
    if not decal_id or (used_ids is not None and decal_id in used_ids):
        decal_id = new_decal_id()
    if getattr(item, "decal_id", "") != decal_id:
        item.decal_id = decal_id
    if used_ids is not None:
        used_ids.add(decal_id)
    return decal_id


def preview_file_name(name, decal_id):
    return f"{sanitize_file_stem(name)}_{normalize_decal_id(decal_id) or new_decal_id()}.png"


def collection_paths(collection_name):
    if collection_name == BUNDLED_COLLECTION:
        name = BUNDLED_COLLECTION
        stem = BUNDLED_COLLECTION_FOLDER
        root = ADDON_ROOT / "resources" / "decals" / stem
    else:
        name = stem = sanitize_collection_name(collection_name)
        root = COLLECTIONS_DIR / stem
    return {
        "name": name,
        "root": root,
        "blend": root / f"{stem}.blend",
        "manifest": root / "manifest.json",
        "previews": root / PREVIEW_SUBDIR,
        "textures": root / TEXTURE_SUBDIR,
    }


def decal_collection_folder_path(collection_name):
    if not collection_name or collection_name == SAVED_COLLECTION_SCENE:
        return COLLECTIONS_DIR
    return collection_paths(collection_name)["root"]


def saved_decal_collections():
    if not COLLECTIONS_DIR.exists():
        return []
    collections = []
    for root in sorted((path for path in COLLECTIONS_DIR.iterdir() if path.is_dir()), key=lambda path: path.name.lower()):
        manifest_path = root / "manifest.json"
        blend_path = root / f"{root.name}.blend"
        if not manifest_path.exists() and not blend_path.exists():
            continue
        display_name = root.name
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                display_name = str(manifest.get("collection") or root.name)
            except (OSError, json.JSONDecodeError):
                display_name = root.name
        collections.append((root.name, display_name, root))
    return collections


def saved_collection_enum_items(_self=None, _context=None):
    global _SAVED_COLLECTION_ENUM_CACHE
    collections = saved_decal_collections()
    _SAVED_COLLECTION_ENUM_CACHE = [
        (SAVED_COLLECTION_SCENE, SCENE_COLLECTION_LABEL, "Decal list stored in the current Blender scene"),
    ]
    _SAVED_COLLECTION_ENUM_CACHE.extend(
        (identifier, display_name, str(root))
        for identifier, display_name, root in collections
    )
    paths = collection_paths(BUNDLED_COLLECTION)
    if preference_default("bam_decalit_show_bundled_library", True) and paths["blend"].is_file():
        _SAVED_COLLECTION_ENUM_CACHE.append((
            BUNDLED_COLLECTION, BUNDLED_COLLECTION_LABEL,
            "Sample decals included with BAM Decalit", BUNDLED_COLLECTION_ENUM_VALUE,
        ))
    return _SAVED_COLLECTION_ENUM_CACHE


def first_saved_collection_identifier():
    return SAVED_COLLECTION_SCENE


def delete_decal_collection(collection_name):
    if not collection_name or collection_name in {SAVED_COLLECTION_SCENE, BUNDLED_COLLECTION}:
        return False
    paths = collection_paths(collection_name)
    root = paths["root"]
    try:
        resolved_root = root.resolve()
        resolved_collections_dir = COLLECTIONS_DIR.resolve()
    except OSError:
        return False
    if resolved_root.parent != resolved_collections_dir:
        return False
    if not root.exists() or not root.is_dir():
        return False
    shutil.rmtree(root)
    return True


def preview_path_for_object(obj, directory=TEMP_PREVIEW_DIR):
    object_name = getattr(obj, "name", "Decal")
    return Path(directory) / f"{sanitize_file_stem(object_name)}.png"


def _preview_path_for_item(item, directory):
    stem = _preview_file_stem_for_item(item)
    return Path(directory) / f"{sanitize_file_stem(stem)}.png"


def _preset_preview_dir_for_item(item):
    if item is None:
        return None
    saved_collection = getattr(item, "saved_collection", "")
    if not saved_collection or saved_collection == SAVED_COLLECTION_SCENE:
        return None
    return collection_paths(saved_collection)["previews"]


def _preview_output_dir_for_item(item, output_dir=None):
    if output_dir is not None:
        return Path(output_dir)
    preset_preview_dir = _preset_preview_dir_for_item(item)
    if preset_preview_dir is not None:
        return preset_preview_dir
    return TEMP_PREVIEW_DIR


def _path_relative_to(path, root):
    path = Path(path)
    root = Path(root)
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return str(path)


def _safe_collection_relative_path(path_text, collection_root):
    if not path_text:
        return None
    path = Path(str(path_text))
    if path.is_absolute():
        return None
    try:
        root = Path(collection_root).resolve()
        candidate = (root / path).resolve()
        candidate.relative_to(root)
        return candidate
    except (OSError, ValueError):
        return None


def _strict_relative_path(path, root):
    path = Path(path).resolve()
    root = Path(root).resolve()
    return path.relative_to(root).as_posix()


def _first_existing_file(candidates):
    seen = set()
    for candidate in candidates:
        if candidate is None:
            continue
        candidate = Path(candidate)
        try:
            key = str(candidate.resolve())
        except OSError:
            key = str(candidate.absolute())
        if key in seen:
            continue
        seen.add(key)
        if candidate.exists() and candidate.is_file():
            return candidate
    return None


def _resolve_manifest_blend_path(entry, paths, allow_legacy_absolute=False):
    raw_text = str(entry.get("saved_path") or "")
    raw_path = Path(raw_text) if raw_text else None
    if raw_path is not None and not raw_path.is_absolute() and not allow_legacy_absolute:
        candidates = [_safe_collection_relative_path(raw_text, paths["root"]), paths["blend"]]
    else:
        candidates = [paths["blend"]]
    if raw_path is not None and raw_path.name:
        candidates.append(paths["root"] / raw_path.name)
    if raw_path is not None and not raw_path.is_absolute() and allow_legacy_absolute:
        candidates.append(_safe_collection_relative_path(raw_text, paths["root"]))
    if raw_path is not None and raw_path.is_absolute() and allow_legacy_absolute:
        candidates.append(raw_path)
    return _first_existing_file(candidates)


def _resolve_manifest_preview_path(entry, paths):
    raw_text = str(entry.get("preview_path") or entry.get("preview") or "")
    raw_path = Path(raw_text) if raw_text else None
    candidates = []
    if raw_path is not None and not raw_path.is_absolute():
        candidates.append(_safe_collection_relative_path(raw_text, paths["root"]))
    if raw_path is not None and raw_path.name:
        candidates.append(paths["previews"] / raw_path.name)
        candidates.append(paths["root"] / raw_path.name)
    if raw_path is not None and raw_path.is_absolute():
        candidates.append(raw_path)
    if raw_path is None:
        stem = str(entry.get("object_name") or entry.get("name") or "Decal")
        candidates.append(paths["previews"] / f"{sanitize_file_stem(stem)}.png")
    return _first_existing_file(candidates)


def _resolve_saved_preview_path(preview_path, collection_root=None, allow_legacy_absolute=False):
    if not preview_path:
        return None
    path = Path(str(preview_path))
    if path.is_absolute():
        return path if allow_legacy_absolute else None
    if collection_root is None:
        return path
    return _safe_collection_relative_path(path, collection_root)


def ensure_directory(path):
    Path(path).mkdir(parents=True, exist_ok=True)
    return Path(path)


def _manifest_version(manifest):
    try:
        return int(manifest.get("version", 1))
    except (TypeError, ValueError, AttributeError):
        return 1


def _validate_manifest_v2_data(data, collection_root):
    if not isinstance(data, dict) or _manifest_version(data) != MANIFEST_VERSION:
        return False
    entries = data.get("decals", [])
    if not isinstance(entries, list):
        return False
    used_ids = set()
    for entry in entries:
        if not isinstance(entry, dict):
            return False
        decal_id = normalize_decal_id(entry.get("decal_id"))
        if not decal_id or decal_id in used_ids:
            return False
        used_ids.add(decal_id)
        for field in ("saved_path", "preview_path"):
            if field not in entry:
                continue
            value = entry.get(field)
            if not isinstance(value, str) or not value or Path(value).is_absolute():
                return False
            if _safe_collection_relative_path(value, collection_root) is None:
                return False
    return True


def _atomic_write_manifest(path, data, backup_legacy=False):
    path = Path(path)
    ensure_directory(path.parent)
    temp_path = path.with_name(f"{path.name}.tmp")
    backup_path = path.with_name(LEGACY_MANIFEST_BACKUP_NAME)
    try:
        temp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        verified = json.loads(temp_path.read_text(encoding="utf-8"))
        if not _validate_manifest_v2_data(verified, path.parent):
            raise ValueError("Generated manifest failed validation")
        if backup_legacy and path.exists() and not backup_path.exists():
            shutil.copy2(path, backup_path)
        os.replace(temp_path, path)
        return True
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"BAM Decalit manifest update failed: {path}: {exc}")
        return False
    finally:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass


def _migrated_manifest_data(paths, manifest):
    migrated = dict(manifest)
    entries = manifest.get("decals", [])
    if not isinstance(entries, list):
        entries = []
    source_previews = []
    for entry in entries:
        source = _resolve_manifest_preview_path(entry, paths) if isinstance(entry, dict) else None
        try:
            source_previews.append(str(source.resolve()) if source is not None else "")
        except OSError:
            source_previews.append(str(source or ""))
    duplicate_sources = {
        path_text
        for path_text in source_previews
        if path_text and source_previews.count(path_text) > 1
    }

    used_ids = set()
    migrated_entries = []
    unresolved_blend = False
    for index, raw_entry in enumerate(entries):
        if not isinstance(raw_entry, dict):
            continue
        entry = dict(raw_entry)
        decal_id = normalize_decal_id(entry.get("decal_id"))
        if not decal_id or decal_id in used_ids:
            decal_id = new_decal_id()
        used_ids.add(decal_id)
        entry["decal_id"] = decal_id

        blend_path = _resolve_manifest_blend_path(entry, paths, allow_legacy_absolute=True)
        if blend_path is None and (entry.get("object_name") or entry.get("saved_path")):
            unresolved_blend = True
        if blend_path is not None:
            try:
                entry["saved_path"] = _strict_relative_path(blend_path, paths["root"])
            except ValueError:
                try:
                    ensure_directory(paths["blend"].parent)
                    if not paths["blend"].exists():
                        shutil.copy2(blend_path, paths["blend"])
                    entry["saved_path"] = _strict_relative_path(paths["blend"], paths["root"])
                except (OSError, ValueError) as exc:
                    print(f"BAM Decalit blend migration copy failed: {blend_path}: {exc}")
                    unresolved_blend = True

        stem = str(entry.get("object_name") or entry.get("name") or "Decal")
        target_preview = paths["previews"] / preview_file_name(stem, decal_id)
        source_preview = _resolve_manifest_preview_path(entry, paths)
        try:
            source_key = str(source_preview.resolve()) if source_preview is not None else ""
        except OSError:
            source_key = str(source_preview or "")
        source_valid = (
            source_preview is not None
            and source_key not in duplicate_sources
            and cleanup_preview_alpha_file(source_preview)
        )
        target_valid = target_preview.exists() and cleanup_preview_alpha_file(target_preview)
        if source_valid and not target_valid:
            try:
                ensure_directory(target_preview.parent)
                if source_preview.resolve() != target_preview.resolve():
                    shutil.copy2(source_preview, target_preview)
                target_valid = cleanup_preview_alpha_file(target_preview)
            except OSError as exc:
                print(f"BAM Decalit preview migration copy failed: {source_preview}: {exc}")
        entry["preview_path"] = _strict_relative_path(target_preview, paths["root"])
        entry.pop("preview", None)
        if not target_valid:
            entry.pop("preview_size", None)
        migrated_entries.append(entry)

    migrated["version"] = MANIFEST_VERSION
    migrated["decals"] = migrated_entries
    return migrated, unresolved_blend


def read_collection_manifest(paths, migrate=True):
    manifest = _read_manifest(paths["manifest"])
    version = _manifest_version(manifest)
    if not migrate or paths["name"] == BUNDLED_COLLECTION or version == MANIFEST_VERSION:
        return manifest
    if version > MANIFEST_VERSION:
        print(
            f"BAM Decalit manifest version {version} is newer than supported "
            f"version {MANIFEST_VERSION}: {paths['manifest']}"
        )
        return manifest
    migrated, unresolved_blend = _migrated_manifest_data(paths, manifest)
    if unresolved_blend:
        print(f"BAM Decalit manifest migration skipped; collection blend file was not found: {paths['manifest']}")
        return manifest
    if _atomic_write_manifest(paths["manifest"], migrated, backup_legacy=True):
        print(f"BAM Decalit manifest migrated to version {MANIFEST_VERSION}: {paths['manifest']}")
    return migrated


def cleanup_temp_previews_if_unsaved(scene=None):
    if bpy.data.filepath:
        return
    if scene is not None and hasattr(scene, "bam_decalit_decals") and len(scene.bam_decalit_decals) > 0:
        return
    if not TEMP_PREVIEW_DIR.exists():
        return
    for child in TEMP_PREVIEW_DIR.iterdir():
        if child.is_file():
            try:
                child.unlink()
            except OSError:
                pass


def active_decal_item(scene):
    if not hasattr(scene, "bam_decalit_decals"):
        return None
    decals = scene.bam_decalit_decals
    if not decals:
        return None
    index = max(0, min(int(scene.bam_decalit_decal_index), len(decals) - 1))
    return decals[index]


def active_decal_source(scene):
    item = active_decal_item(scene)
    if item is None:
        return None
    obj = item.object
    return obj if obj is not None and obj.type == "MESH" else None


def sync_scene_source_to_active_decal(scene):
    obj = active_decal_source(scene)
    if hasattr(scene, "bam_decalit_source"):
        scene.bam_decalit_source = obj
    return obj


def _on_decal_index_update(self, _context):
    self.bam_decalit_selection_anchor = -1
    sync_scene_source_to_active_decal(self)


def _on_decal_item_name_update(self, _context):
    if _DECAL_ITEM_NAME_UPDATE_SUSPENDED or self.saved_collection == BUNDLED_COLLECTION:
        return
    if rename_scene_decal_object_from_item(self):
        return
    self["name"] = decal_name(self.name)
    update_saved_decal_manifest_entry_name(self)


_NO_CARDS = -2  # -1 follows the active source. Nonnegative values anchor a range.


def clear_library_selection(scene):
    scene.bam_decalit_selection_anchor = _NO_CARDS


def _is_selected_decal_card(item):
    scene = item.id_data
    if scene.bam_decalit_selection_anchor == _NO_CARDS:
        return False
    if scene.bam_decalit_selection_anchor >= 0:
        return item.card_selected
    index = scene.bam_decalit_decal_index
    return 0 <= index < len(scene.bam_decalit_decals) and scene.bam_decalit_decals[index] == item


def _select_decal_card(item, pressed):
    if not pressed:
        return
    context = bpy.context
    if item.id_data == context.scene:
        for index, decal in enumerate(context.scene.bam_decalit_decals):
            if decal == item:
                bpy.ops.bam_decalit.select_decal(index=index)
                break


class BAMDecalitLibraryItem(bpy.types.PropertyGroup):
    card_selected: bpy.props.BoolProperty(options={"SKIP_SAVE", "HIDDEN"})
    decal_id: bpy.props.StringProperty(name="Decal ID")
    name: bpy.props.StringProperty(name="Name", update=_on_decal_item_name_update)
    object: bpy.props.PointerProperty(name="Object", type=bpy.types.Object)
    preview_path: bpy.props.StringProperty(name="Preview Path")
    preview_image_name: bpy.props.StringProperty(name="Preview Image")
    preview_size: bpy.props.IntProperty(name="Preview Size", default=0)
    preview_status: bpy.props.StringProperty(name="Preview Status", default="Missing Preview")
    preview_error: bpy.props.StringProperty(name="Preview Error", options={"SKIP_SAVE"})
    preview_version: bpy.props.IntProperty(name="Preview Version", default=0)
    preview_background: bpy.props.EnumProperty(
        name="Preview Background", items=PREVIEW_BACKGROUND_ITEMS, default=DEFAULT_PREVIEW_BACKGROUND,
    )
    rendered_preview_background: bpy.props.EnumProperty(
        items=PREVIEW_BACKGROUND_ITEMS, default=DEFAULT_PREVIEW_BACKGROUND, options={"HIDDEN"},
    )
    saved_collection: bpy.props.StringProperty(name="Saved Collection")
    saved_path: bpy.props.StringProperty(name="Saved Path")
    saved_object_name: bpy.props.StringProperty(name="Saved Object")
    bam_decalit_library_card_hit: bpy.props.BoolProperty(
        name="Select Decal", description="Ctrl-click to toggle, Shift-click for a range. "
        "Drag the selection onto a mesh. Right-click for item actions",
        get=_is_selected_decal_card, set=_select_decal_card, options={"SKIP_SAVE"},
    )


def _decal_item_for_object(scene, obj):
    for item in scene.bam_decalit_decals:
        if item.object == obj:
            return item
    return None


def _set_item_preview(item, obj, preview_dir=TEMP_PREVIEW_DIR):
    ensure_decal_id(item)
    item.preview_path = str(_preview_path_for_item(item, preview_dir))
    item.preview_status = PREVIEW_STATUS_READY if Path(item.preview_path).exists() else PREVIEW_STATUS_MISSING


def _preview_file_stem_for_item(item):
    saved_object_name = str(getattr(item, "saved_object_name", "") or "")
    if saved_object_name:
        stem = saved_object_name
    else:
        obj = getattr(item, "object", None)
        if obj is not None:
            stem = getattr(obj, "name", "") or getattr(item, "name", "Decal")
        else:
            stem = getattr(item, "name", "") or "Decal"
    decal_id = ensure_decal_id(item)
    return f"{stem}_{decal_id}"


def _preview_queue_key(item):
    scene = getattr(item, "id_data", None)
    try:
        scene_pointer = int(scene.as_pointer()) if scene is not None else 0
    except Exception:
        scene_pointer = 0
    return (scene_pointer, ensure_decal_id(item))


def _item_from_preview_queue_key(key):
    if not key or len(key) != 2:
        return None
    try:
        scene_pointer = int(key[0])
    except (TypeError, ValueError):
        return None
    decal_id = normalize_decal_id(key[1])
    if not decal_id:
        return None
    for scene in bpy.data.scenes:
        try:
            if int(scene.as_pointer()) != scene_pointer:
                continue
        except Exception:
            continue
        if not hasattr(scene, "bam_decalit_decals"):
            return None
        for item in scene.bam_decalit_decals:
            if ensure_decal_id(item) == decal_id:
                return item
        return None
    return None


def _preview_queue_key_matches_item(key, item):
    return key == _preview_queue_key(item)


def _new_preview_request(item):
    key = _preview_queue_key(item)
    token = new_decal_id()
    _PREVIEW_REQUEST_TOKENS[key] = token
    item.preview_error = ""
    return key, token


def _preview_request_is_current(job):
    key = job.get("key")
    token = str(job.get("request_token") or "")
    if not key:
        return False
    if not token:
        return _item_from_preview_queue_key(key) is not None
    return _PREVIEW_REQUEST_TOKENS.get(key) == token


def _terminate_preview_process(process):
    if process is None:
        return None
    try:
        returncode = process.poll()
    except Exception:
        returncode = None
    if returncode is not None:
        return returncode
    try:
        process.terminate()
    except Exception:
        pass
    try:
        return process.wait(timeout=2.0)
    except Exception:
        try:
            process.kill()
        except Exception:
            pass
    try:
        return process.wait(timeout=2.0)
    except Exception:
        return -1


def _stop_preview_worker():
    global _PREVIEW_WORKER
    if _PREVIEW_WORKER is None:
        return
    process, log_path = _PREVIEW_WORKER
    _PREVIEW_WORKER = None
    _terminate_preview_process(process)
    try:
        process.stdin.close()
        log_path.unlink(missing_ok=True)
    except OSError:
        pass


def _cleanup_preview_job(job, terminate=False):
    if not job:
        return
    if terminate and job.get("batch"):
        _stop_preview_worker()
    elif terminate:
        _terminate_preview_process(job.get("process"))
    job["process"] = None
    shutil.rmtree(job.get("tmp_dir", ""), ignore_errors=True)


def _cancel_active_preview_job_for_key(key):
    global _PREVIEW_ACTIVE_JOB
    if _PREVIEW_ACTIVE_JOB is None or _PREVIEW_ACTIVE_JOB.get("key") != key:
        return False
    _cleanup_preview_job(_PREVIEW_ACTIVE_JOB, terminate=True)
    _PREVIEW_ACTIVE_JOB = None
    return True


def clear_preview_queue_for_item(item):
    if item is None:
        return 0
    item_key = _preview_queue_key(item)
    removed = int(_cancel_active_preview_job_for_key(item_key))
    kept_queue = []
    for key in _PREVIEW_QUEUE:
        if _preview_queue_key_matches_item(key, item):
            _PREVIEW_QUEUE_KEYS.discard(key)
            _PREVIEW_FORCE_KEYS.discard(key)
            removed += 1
        else:
            kept_queue.append(key)
    _PREVIEW_QUEUE[:] = kept_queue
    for key in list(_PREVIEW_QUEUE_KEYS):
        if _preview_queue_key_matches_item(key, item):
            _PREVIEW_QUEUE_KEYS.discard(key)
            _PREVIEW_FORCE_KEYS.discard(key)
            removed += 1
    for key in list(_PREVIEW_FORCE_KEYS):
        if _preview_queue_key_matches_item(key, item):
            _PREVIEW_FORCE_KEYS.discard(key)
    _PREVIEW_REQUEST_TOKENS.pop(item_key, None)
    return removed


def preview_render_size(scene=None):
    size = getattr(scene or bpy.context.scene, "bam_decalit_preview_size", PREVIEW_SIZE)
    return max(PREVIEW_SIZE, min(1024, int(size)))


def preview_render_engine():
    engine = str(
        preference_default("bam_decalit_preview_render_engine", DEFAULT_PREVIEW_RENDER_ENGINE) or ""
    ).upper()
    return "CYCLES" if engine == "CYCLES" else "EEVEE"


def preview_render_attempts(engine=None):
    requested = str(engine or preview_render_engine()).upper()
    if requested == "CYCLES":
        return ("CYCLES", "EEVEE")
    return ("EEVEE",)


def item_preview_render_size(item):
    scene = getattr(item, "id_data", None)
    return preview_render_size(scene)


def _item_has_preview_source(item):
    if item is None:
        return False
    obj = getattr(item, "object", None)
    if obj is not None and obj.name in bpy.data.objects and obj.type == "MESH":
        return True
    return bool(getattr(item, "saved_path", "") and getattr(item, "saved_object_name", ""))


def _preview_output_path_for_item(item, output_dir=None):
    return _preview_path_for_item(item, _preview_output_dir_for_item(item, output_dir))


def ensure_preview_output_path(item, output_dir=None, copy_existing=True):
    if item.saved_collection == BUNDLED_COLLECTION and output_dir is None and item.preview_path:
        return Path(item.preview_path)
    target = _preview_output_path_for_item(item, output_dir)
    current_text = str(getattr(item, "preview_path", "") or "")
    current = Path(current_text) if current_text else None
    try:
        already_target = current is not None and current.resolve() == target.resolve()
    except OSError:
        already_target = current == target
    if already_target:
        return target
    if copy_existing and current is not None and current.exists() and not target.exists():
        try:
            ensure_directory(target.parent)
            shutil.copy2(current, target)
        except OSError:
            pass
    item.preview_path = str(target)
    return target


def preview_needs_regeneration(item):
    if not _item_has_preview_source(item) or item.saved_collection == BUNDLED_COLLECTION:
        return False
    if item.preview_version < TRANSPARENT_PREVIEW_VERSION and item.preview_background != item.rendered_preview_background:
        return True
    render_size = item_preview_render_size(item)
    saved_size = int(getattr(item, "preview_size", 0))
    preview_image_name = getattr(item, "preview_image_name", "")
    preview_image = bpy.data.images.get(preview_image_name) if preview_image_name else None
    if preview_image is not None:
        if saved_size <= 0:
            width, height = int(preview_image.size[0]), int(preview_image.size[1])
            if width != height or width < render_size:
                return True
            item.preview_size = width
        elif saved_size < render_size:
            return True
        if int(getattr(item, "preview_version", 0)) < PREVIEW_RENDER_VERSION:
            item.preview_version = PREVIEW_RENDER_VERSION
        return False
    if int(getattr(item, "preview_version", 0)) < PREVIEW_RENDER_VERSION:
        return True
    if 0 < saved_size < render_size:
        return True
    if not item.preview_path:
        item.preview_path = str(_preview_output_path_for_item(item))
        return True
    return not Path(item.preview_path).exists()


def missing_preview_items(scene):
    if scene is None or not hasattr(scene, "bam_decalit_decals"):
        return []
    return [item for item in scene.bam_decalit_decals if preview_needs_regeneration(item)]


def _ensure_preview_timer():
    global _PREVIEW_TIMER_RUNNING
    if _PREVIEW_TIMER_RUNNING and bpy.app.timers.is_registered(_render_preview_queue_step):
        return
    _PREVIEW_TIMER_RUNNING = True
    try:
        if not bpy.app.timers.is_registered(_render_preview_queue_step):
            bpy.app.timers.register(_render_preview_queue_step, first_interval=0.05)
    except Exception:
        _PREVIEW_TIMER_RUNNING = False


def _ensure_display_icon_timer():
    global _DISPLAY_ICON_TIMER_RUNNING
    timer_registered = False
    try:
        timer_registered = bpy.app.timers.is_registered(_build_display_icon_queue_step)
    except Exception:
        timer_registered = False
    if _DISPLAY_ICON_TIMER_RUNNING and timer_registered:
        return
    _DISPLAY_ICON_TIMER_RUNNING = True
    try:
        if not timer_registered:
            bpy.app.timers.register(_build_display_icon_queue_step, first_interval=0.05)
    except Exception:
        _DISPLAY_ICON_TIMER_RUNNING = False


def tag_decalit_ui_redraw():
    screens = []
    try:
        window_manager = bpy.context.window_manager
        for window in getattr(window_manager, "windows", []):
            screen = getattr(window, "screen", None)
            if screen is not None and screen not in screens:
                screens.append(screen)
    except Exception:
        pass
    try:
        screen = bpy.context.screen
        if screen is not None and screen not in screens:
            screens.append(screen)
    except Exception:
        pass
    for screen in screens:
        for area in getattr(screen, "areas", []):
            if getattr(area, "type", "") != "VIEW_3D":
                continue
            try:
                area.tag_redraw()
            except Exception:
                pass


def queue_missing_preview_regeneration(scene=None, start_timer=True):
    scene = scene or bpy.context.scene
    ensure_preview_identities_for_scene(scene)
    queued = 0
    for item in getattr(scene, "bam_decalit_decals", ()):
        key = _preview_queue_key(item)
        if key in _PREVIEW_QUEUE_KEYS or (_PREVIEW_ACTIVE_JOB is not None and _PREVIEW_ACTIVE_JOB["key"] == key):
            continue
        if not preview_needs_regeneration(item):
            if item.preview_status in {PREVIEW_STATUS_QUEUED, PREVIEW_STATUS_RENDERING}:
                has_preview = bool(item.preview_image_name and bpy.data.images.get(item.preview_image_name))
                has_preview = has_preview or (item.preview_path and Path(item.preview_path).is_file())
                item.preview_status = PREVIEW_STATUS_READY if has_preview else PREVIEW_STATUS_MISSING
            continue
        ensure_preview_output_path(item)
        item.preview_status = PREVIEW_STATUS_QUEUED
        _PREVIEW_FORCE_KEYS.discard(key)
        _new_preview_request(item)
        _PREVIEW_QUEUE.append(key)
        _PREVIEW_QUEUE_KEYS.add(key)
        queued += 1
    if queued and start_timer:
        _ensure_preview_timer()
    return queued


def queue_preview_regeneration_items(items, start_timer=True, *, keep_current=False):
    items = list(items or [])
    seen_scene_pointers = set()
    for item in items:
        scene = getattr(item, "id_data", None)
        try:
            scene_pointer = int(scene.as_pointer()) if scene is not None else 0
        except Exception:
            scene_pointer = 0
        if not scene_pointer or scene_pointer in seen_scene_pointers:
            continue
        seen_scene_pointers.add(scene_pointer)
        ensure_preview_identities_for_scene(scene)
    queued = 0
    for item in items:
        if not _item_has_preview_source(item) or item.saved_collection == BUNDLED_COLLECTION:
            continue
        if not keep_current:
            clear_display_icon_cache_for_item(item)
            discard_preview_display_image_for_item(item)
        if item.preview_version < TRANSPARENT_PREVIEW_VERSION:
            item.preview_version = 0
        clear_preview_queue_for_item(item)
        ensure_preview_output_path(item)
        item.preview_status = PREVIEW_STATUS_QUEUED
        key, _token = _new_preview_request(item)
        _PREVIEW_QUEUE.append(key)
        _PREVIEW_QUEUE_KEYS.add(key)
        _PREVIEW_FORCE_KEYS.add(key)
        queued += 1
    if queued and start_timer:
        _ensure_preview_timer()
    return queued


def queue_missing_previews_for_all_scenes(start_timer=True):
    scenes = getattr(bpy.data, "scenes", None)
    if scenes is None:
        return 0
    queued = 0
    for scene in scenes:
        queued += queue_missing_preview_regeneration(scene, start_timer=False)
    if queued and start_timer:
        _ensure_preview_timer()
    return queued


def ensure_preview_identities_for_scene(scene):
    if scene is None:
        return 0
    updated = 0
    for collection_name in ("bam_decalit_decals", "bam_decalit_scene_decals"):
        if not hasattr(scene, collection_name):
            continue
        used_ids = set()
        for item in getattr(scene, collection_name):
            old_id = str(getattr(item, "decal_id", "") or "")
            old_path = str(getattr(item, "preview_path", "") or "")
            ensure_decal_id(item, used_ids=used_ids)
            ensure_preview_output_path(item)
            if old_id != item.decal_id or old_path != item.preview_path:
                updated += 1
    return updated


def _deferred_queue_missing_previews():
    update_bundled_library_visibility()
    for scene in getattr(bpy.data, "scenes", ()):
        ensure_preview_identities_for_scene(scene)
    queue_missing_previews_for_all_scenes()
    queue_display_icons_for_all_scenes()
    return None


def display_icon_cache_key(item):
    return _display_icon_file_info(item)[0]


def _display_icon_file_info(item):
    path_text = str(getattr(item, "preview_path", "") or "") if item is not None else ""
    path = Path(path_text) if path_text else None
    if path is not None:
        try:
            stat = path.stat()
            key = ("path", str(path), stat.st_mtime_ns, ensure_decal_id(item))
            if item.preview_version >= TRANSPARENT_PREVIEW_VERSION:
                key += (item.preview_background,)
            return key, stat
        except OSError:
            pass
    image_name = getattr(item, "preview_image_name", "") if item is not None else ""
    if image_name and bpy.data.images.get(image_name) is not None:
        key = ("image", image_name, ensure_decal_id(item))
        if item.preview_version >= TRANSPARENT_PREVIEW_VERSION:
            key += (item.preview_background,)
        return key, None
    return ("missing", ensure_decal_id(item) if item is not None else ""), None


def _ensure_display_preview_collection():
    global _DISPLAY_PREVIEW_COLLECTION
    if _DISPLAY_PREVIEW_COLLECTION is not None:
        return _DISPLAY_PREVIEW_COLLECTION
    import bpy.utils.previews

    _DISPLAY_PREVIEW_COLLECTION = bpy.utils.previews.new()
    return _DISPLAY_PREVIEW_COLLECTION


def reset_display_preview_collection():
    global _DISPLAY_PREVIEW_COLLECTION
    if _DISPLAY_PREVIEW_COLLECTION is None:
        return
    import bpy.utils.previews

    try:
        bpy.utils.previews.remove(_DISPLAY_PREVIEW_COLLECTION)
    except Exception:
        try:
            _DISPLAY_PREVIEW_COLLECTION.clear()
            _DISPLAY_PREVIEW_COLLECTION.close()
        except Exception:
            pass
    _DISPLAY_PREVIEW_COLLECTION = None


@lru_cache(maxsize=512)
def _resolved_preview_key(path, modified, size, inode, background):
    # Paths may point through junctions. Resolve them once per file revision.
    return _preview_key_digest(f"{path.resolve()}:{modified}:{size}", background)


def display_preview_icon_key_for_path(path, background=None, *, file_stat=None):
    path = Path(path)
    try:
        stat = file_stat if file_stat is not None else path.stat()
        return _resolved_preview_key(path.absolute(), stat.st_mtime_ns, stat.st_size, stat.st_ino, background)
    except OSError:
        return _preview_key_digest(str(path.absolute()), background)


def _preview_key_digest(path_key, background):
    if background:
        path_key = f"{path_key}:{background}"
    digest = hashlib.sha1(path_key.encode("utf-8")).hexdigest()[:16]
    return f"preview_{digest}"


def display_preview_icon_id_for_path(path, background=None):
    path = Path(path)
    if not path.exists():
        return 0
    collection = _ensure_display_preview_collection()
    key = display_preview_icon_key_for_path(path, background)
    preview = collection.get(key)
    if preview is None:
        try:
            image = preview_display_image_for_path(path)
            width, height = int(image.size[0]), int(image.size[1])
            pixel_count = width * height * 4
            if width <= 0 or height <= 0 or len(image.pixels) != pixel_count:
                return 0
            if background:
                pixels = _composite_preview_pixels(image, background)
            else:
                pixels = array("f", [0.0]) * pixel_count
                image.pixels.foreach_get(pixels)
            preview = collection.new(key)
            preview.icon_size = (32, 32)
            preview.image_size = (width, height)
            preview.image_pixels_float.foreach_set(pixels)
            preview.is_image_custom = True
        except Exception:
            return 0
    return int(getattr(preview, "icon_id", 0) or 0)


def display_preview_icon_key_for_image(image, background=None):
    width, height = int(image.size[0]), int(image.size[1])
    key_text = f"{image.name_full}:{width}x{height}:{image.get(DISPLAY_IMAGE_PREVIEW_PIXELS_KEY_PROP, '')}"
    if background:
        key_text = f"{key_text}:{background}"
    digest = hashlib.sha1(key_text.encode("utf-8")).hexdigest()[:16]
    return f"image_{digest}"


def display_preview_icon_id_for_image(image, background=None):
    if image is None:
        return 0
    width, height = int(image.size[0]), int(image.size[1])
    pixel_count = width * height * 4
    if width <= 0 or height <= 0 or len(image.pixels) != pixel_count:
        return 0
    collection = _ensure_display_preview_collection()
    key = display_preview_icon_key_for_image(image, background)
    preview = collection.get(key)
    if preview is None:
        try:
            if background:
                pixels = _composite_preview_pixels(image, background)
            else:
                pixels = array("f", [0.0]) * pixel_count
                image.pixels.foreach_get(pixels)
                pixels = _preview_pixels_for_ui(image, pixels)
            preview = collection.new(key)
            preview.icon_size = (32, 32)
            preview.image_size = (width, height)
            preview.image_pixels_float.foreach_set(pixels)
            preview.is_image_custom = True
        except Exception:
            return 0
    return int(getattr(preview, "icon_id", 0) or 0)


def _display_icon_cache_entry_is_valid(key, icon_id, *, file_stat=None):
    if int(icon_id or 0) == 0:
        return True
    if _DISPLAY_PREVIEW_COLLECTION is None:
        return False
    if key[0] == "path":
        preview_key = display_preview_icon_key_for_path(key[1], *key[4:], file_stat=file_stat)
    elif key[0] == "image":
        image = bpy.data.images.get(key[1])
        if image is None:
            return False
        preview_key = display_preview_icon_key_for_image(image, *key[3:])
    else:
        return False
    preview = _DISPLAY_PREVIEW_COLLECTION.get(preview_key)
    return preview is not None and int(getattr(preview, "icon_id", 0) or 0) == int(icon_id)


def clear_display_icon_cache_for_item(item):
    image_name = getattr(item, "preview_image_name", "") if item is not None else ""
    if image_name:
        image_prefix = ("image", image_name)
        for key in list(_DISPLAY_ICON_CACHE):
            if key[:2] == image_prefix:
                _DISPLAY_ICON_CACHE.pop(key, None)
        for key in list(_DISPLAY_ICON_QUEUE_KEYS):
            if key[:2] == image_prefix:
                _DISPLAY_ICON_QUEUE_KEYS.discard(key)
        _DISPLAY_ICON_QUEUE[:] = [key for key in _DISPLAY_ICON_QUEUE if key[:2] != image_prefix]
    path_text = str(getattr(item, "preview_path", "") or "") if item is not None else ""
    path = Path(path_text) if path_text else None
    if path is not None and path.exists():
        prefix = ("path", str(path))
        for key in list(_DISPLAY_ICON_CACHE):
            if len(key) >= 2 and key[:2] == prefix:
                _DISPLAY_ICON_CACHE.pop(key, None)
        for key in list(_DISPLAY_ICON_QUEUE_KEYS):
            if len(key) >= 2 and key[:2] == prefix:
                _DISPLAY_ICON_QUEUE_KEYS.discard(key)
        _DISPLAY_ICON_QUEUE[:] = [
            key for key in _DISPLAY_ICON_QUEUE if not (len(key) >= 2 and key[:2] == prefix)
        ]


def reset_display_icon_runtime_cache():
    global _DISPLAY_ICON_TIMER_RUNNING
    _resolved_preview_key.cache_clear()
    _DISPLAY_ICON_CACHE.clear()
    _DISPLAY_ICON_QUEUE.clear()
    _DISPLAY_ICON_QUEUE_KEYS.clear()
    _DISPLAY_ICON_TIMER_RUNNING = False
    reset_display_preview_collection()


def discard_preview_display_image_for_item(item):
    image_name = getattr(item, "preview_image_name", "") if item is not None else ""
    image = bpy.data.images.get(image_name) if image_name else None
    if image is not None and (
        image.name.startswith(DISPLAY_IMAGE_PREFIX) or bool(image.get(DISPLAY_IMAGE_RUNTIME_PROP))
    ):
        try:
            bpy.data.images.remove(image)
        except Exception:
            pass
    if item is not None:
        item.preview_image_name = ""


def queue_display_icon_key(key, *, priority=False):
    if not key or key[0] == "missing":
        return False
    if key in _DISPLAY_ICON_CACHE:
        return False
    if key in _DISPLAY_ICON_QUEUE_KEYS:
        if priority:
            _DISPLAY_ICON_QUEUE.remove(key)
            _DISPLAY_ICON_QUEUE.insert(0, key)
        return False
    if priority:
        _DISPLAY_ICON_QUEUE.insert(0, key)
    else:
        _DISPLAY_ICON_QUEUE.append(key)
    _DISPLAY_ICON_QUEUE_KEYS.add(key)
    _ensure_display_icon_timer()
    return True


def _scene_decal_library_items(scene):
    if scene is None:
        return ()
    items = []
    for collection_name in ("bam_decalit_decals", "bam_decalit_scene_decals"):
        if not hasattr(scene, collection_name):
            continue
        items.extend(getattr(scene, collection_name))
    return tuple(items)


def queue_display_icons_for_scene(scene):
    queued = 0
    for item in _scene_decal_library_items(scene):
        if queue_display_icon_key(display_icon_cache_key(item)):
            queued += 1
    return queued


def queue_display_icons_for_all_scenes():
    scenes = getattr(bpy.data, "scenes", None)
    if scenes is None:
        return 0
    queued = 0
    for scene in scenes:
        queued += queue_display_icons_for_scene(scene)
    return queued


def _build_display_icon_queue_step():
    global _DISPLAY_ICON_TIMER_RUNNING
    while _DISPLAY_ICON_QUEUE:
        key = _DISPLAY_ICON_QUEUE.pop(0)
        _DISPLAY_ICON_QUEUE_KEYS.discard(key)
        if key in _DISPLAY_ICON_CACHE:
            continue
        icon_id = 0
        if key[0] == "path":
            icon_id = display_preview_icon_id_for_path(key[1], *key[4:])
            image = preview_display_image_for_path(key[1])
            decal_id = key[3] if len(key) > 3 else ""
            _assign_preview_image_to_matching_items(key[1], image, decal_id=decal_id)
        elif key[0] == "image":
            image = bpy.data.images.get(key[1])
            icon_id = display_preview_icon_id_for_image(image, *key[3:])
        else:
            image = None
        _DISPLAY_ICON_CACHE[key] = icon_id
        tag_decalit_ui_redraw()
        if _DISPLAY_ICON_QUEUE:
            return 0.05
        _DISPLAY_ICON_TIMER_RUNNING = False
        return None
    _DISPLAY_ICON_TIMER_RUNNING = False
    return None


def _render_preview_queue_step():
    global _PREVIEW_TIMER_RUNNING
    global _PREVIEW_ACTIVE_JOB
    if _PREVIEW_ACTIVE_JOB is not None:
        finished = finish_preview_job(_PREVIEW_ACTIVE_JOB)
        if finished is None:
            return 0.08
        _PREVIEW_ACTIVE_JOB = None
        if _PREVIEW_QUEUE:
            return 0.05

    while _PREVIEW_QUEUE:
        key = _PREVIEW_QUEUE.pop(0)
        _PREVIEW_QUEUE_KEYS.discard(key)
        force_render = key in _PREVIEW_FORCE_KEYS
        _PREVIEW_FORCE_KEYS.discard(key)
        item = _item_from_preview_queue_key(key)
        if item is None:
            _PREVIEW_REQUEST_TOKENS.pop(key, None)
            continue
        if not force_render and not preview_needs_regeneration(item):
            if getattr(item, "preview_status", "") == PREVIEW_STATUS_QUEUED:
                preview_path = str(getattr(item, "preview_path", "") or "")
                item.preview_status = PREVIEW_STATUS_READY if preview_path and Path(preview_path).exists() else PREVIEW_STATUS_MISSING
            _PREVIEW_REQUEST_TOKENS.pop(key, None)
            continue
        if _PREVIEW_QUEUE or _PREVIEW_WORKER is not None:
            _PREVIEW_ACTIVE_JOB = start_preview_job_for_item(item, batch=True)
        else:
            _PREVIEW_ACTIVE_JOB = start_preview_job_for_item(item)
        tag_decalit_ui_redraw()
        if _PREVIEW_ACTIVE_JOB is not None:
            return 0.2
        item.preview_status = PREVIEW_STATUS_FAILED
        _PREVIEW_REQUEST_TOKENS.pop(key, None)
    _stop_preview_worker()
    _PREVIEW_TIMER_RUNNING = False
    return None


def preview_image_path_for_decal(decal):
    if decal is None:
        return None
    source_name = decal.get("bam_decalit_source") if hasattr(decal, "get") else None
    object_names = {name for name in (source_name, getattr(decal, "name", "")) if name}
    for scene in bpy.data.scenes:
        if not hasattr(scene, "bam_decalit_decals"):
            continue
        for item in scene.bam_decalit_decals:
            obj = item.object
            if obj is None:
                continue
            if obj.name not in object_names:
                continue
            if item.preview_path and Path(item.preview_path).exists():
                return Path(item.preview_path)
            queue_missing_preview_regeneration(scene)
            return None
    return None


def add_object_decal(context, obj, render_preview=True):
    if obj is None or obj.type != "MESH":
        return None
    scene = context.scene
    if scene.bam_decalit_loaded_collection == BUNDLED_COLLECTION:
        return None
    existing = _decal_item_for_object(scene, obj)
    if existing is not None:
        ensure_decal_id(existing)
        return existing
    item = scene.bam_decalit_decals.add()
    item.decal_id = new_decal_id()
    if "." in obj.name:
        rename_decal_object(obj, obj.name)
    item["name"] = decal_name(obj.name)
    item.object = obj
    item.preview_background = preference_default("bam_decalit_default_preview_background", DEFAULT_PREVIEW_BACKGROUND)
    _set_item_preview(item, obj)
    if render_preview:
        render_preview_for_item(context, item)
    return item


def add_selected_decals(context, render_previews=True):
    selected = [obj for obj in context.selected_objects if obj.type == "MESH"]
    selected.sort(key=lambda obj: obj.name)
    first_new_index = None
    added = 0
    for obj in selected:
        before = len(context.scene.bam_decalit_decals)
        item = add_object_decal(context, obj, render_preview=render_previews)
        if item is not None and len(context.scene.bam_decalit_decals) > before:
            added += 1
            if first_new_index is None:
                first_new_index = before
    if first_new_index is not None:
        select_decal_index(context, first_new_index)
    elif context.scene.bam_decalit_decals:
        sync_scene_source_to_active_decal(context.scene)
    if added:
        autosave_active_decal_preset(context, render_previews=False)
    return added


def library_card_indices(decals, search):
    search = search.strip().casefold()
    if not search:
        return range(len(decals))
    return [index for index, item in enumerate(decals) if search in item.name.casefold()]


def selected_card_indices(context):
    decals = context.scene.bam_decalit_decals
    visible = library_card_indices(decals, context.window_manager.bam_decalit_library_search)
    return tuple(i for i in visible if decals[i].bam_decalit_library_card_hit)


def select_library_cards(context, index, *, ctrl, shift):
    scene = context.scene
    decals = scene.bam_decalit_decals
    active = scene.bam_decalit_decal_index
    anchor = scene.bam_decalit_selection_anchor
    if anchor == _NO_CARDS:
        anchor = index
    elif anchor < 0:
        anchor = active
    selected = set(selected_card_indices(context)) if ctrl else set()
    if shift:
        visible = library_card_indices(decals, context.window_manager.bam_decalit_library_search)
        if anchor not in visible:
            anchor = index
        start, end = sorted((visible.index(anchor), visible.index(index)))
        selected.update(visible[start:end + 1])
    else:
        selected.symmetric_difference_update({index})
        anchor = index
    if index in selected:
        active = index
    elif selected:
        if active not in selected:
            active = min(selected, key=lambda i: (abs(i - index), i))
        anchor = active
    select_decal_index(context, active)
    for i, item in enumerate(decals):
        if item.card_selected != (i in selected):
            item.card_selected = i in selected
    # The active source still drives single-item tools, even after Ctrl-deselecting the last card.
    scene.bam_decalit_selection_anchor = anchor if selected else _NO_CARDS


def select_decal_index(context, index):
    decals = context.scene.bam_decalit_decals
    if not decals:
        context.scene.bam_decalit_decal_index = 0
        if hasattr(context.scene, "bam_decalit_source"):
            context.scene.bam_decalit_source = None
        return None
    context.scene.bam_decalit_decal_index = max(0, min(int(index), len(decals) - 1))
    return sync_scene_source_to_active_decal(context.scene)


def _remove_preview_queue_key(key):
    _cancel_active_preview_job_for_key(key)
    _PREVIEW_QUEUE_KEYS.discard(key)
    _PREVIEW_FORCE_KEYS.discard(key)
    _PREVIEW_QUEUE[:] = [queued_key for queued_key in _PREVIEW_QUEUE if queued_key != key]
    _PREVIEW_REQUEST_TOKENS.pop(key, None)


def remove_decal_index(context, index):
    scene = context.scene
    decals = scene.bam_decalit_decals
    if not decals or index < 0 or index >= len(decals):
        return False

    active_index = int(scene.bam_decalit_decal_index)
    item = decals[index]
    if item.saved_collection == BUNDLED_COLLECTION:
        return False
    key = _preview_queue_key(item)
    clear_display_icon_cache_for_item(item)
    _remove_preview_queue_key(key)
    decals.remove(index)

    if not decals:
        scene.bam_decalit_decal_index = 0
        if hasattr(scene, "bam_decalit_source"):
            scene.bam_decalit_source = None
        autosave_active_decal_preset(context, render_previews=False)
        return True

    if active_index > index:
        new_index = active_index - 1
    elif active_index == index:
        new_index = min(index, len(decals) - 1)
    else:
        new_index = active_index
    select_decal_index(context, new_index)
    autosave_active_decal_preset(context, render_previews=False)
    return True


def select_next_decal(context):
    decals = context.scene.bam_decalit_decals
    if not decals:
        return None
    return select_decal_index(context, (int(context.scene.bam_decalit_decal_index) + 1) % len(decals))


def select_previous_decal(context):
    decals = context.scene.bam_decalit_decals
    if not decals:
        return None
    return select_decal_index(context, (int(context.scene.bam_decalit_decal_index) - 1) % len(decals))


def active_saved_decal_collection_name(scene):
    selected = getattr(scene, "bam_decalit_saved_collection", SAVED_COLLECTION_SCENE) or SAVED_COLLECTION_SCENE
    return selected if selected not in {SAVED_COLLECTION_SCENE, BUNDLED_COLLECTION} else ""


def ensure_decal_sources_loaded_for_save(context):
    scene = context.scene
    if not hasattr(scene, "bam_decalit_decals"):
        return
    active_index = int(getattr(scene, "bam_decalit_decal_index", 0))
    for item in list(scene.bam_decalit_decals):
        ensure_decal_item_source_loaded(context, item)
    if scene.bam_decalit_decals:
        select_decal_index(context, min(active_index, len(scene.bam_decalit_decals) - 1))


def autosave_active_decal_preset(context, render_previews=False):
    collection_name = active_saved_decal_collection_name(context.scene)
    if not collection_name:
        return None
    ensure_decal_sources_loaded_for_save(context)
    return save_decal_collection(context, collection_name, render_previews=render_previews)


def _write_preview_background_fields(entry, item):
    background = item.preview_background
    if background == DEFAULT_PREVIEW_BACKGROUND:
        entry.pop("preview_background", None)
    else:
        entry["preview_background"] = background
    # Keep the color baked into a legacy thumbnail separately while its replacement is pending.
    if item.preview_version < TRANSPARENT_PREVIEW_VERSION and item.rendered_preview_background != background:
        entry["rendered_preview_background"] = item.rendered_preview_background
    else:
        entry.pop("rendered_preview_background", None)


def manifest_data_for_scene(scene, collection_name):
    paths = collection_paths(collection_name)
    decals = []
    used_ids = set()
    for item in getattr(scene, "bam_decalit_decals", []):
        obj = item.object
        decal_id = ensure_decal_id(item, used_ids=used_ids)
        entry = {
            "decal_id": decal_id,
            "name": decal_name(item.name),
            "object_name": obj.name if obj is not None else "",
            "saved_path": paths["blend"].name,
        }
        _write_preview_background_fields(entry, item)
        preview_path_text = str(getattr(item, "preview_path", "") or "")
        preview_path = Path(preview_path_text) if preview_path_text else None
        if preview_path is not None and preview_path.exists():
            try:
                entry["preview_path"] = _strict_relative_path(preview_path, paths["root"])
            except (OSError, ValueError):
                pass
            else:
                entry["preview_size"] = int(getattr(item, "preview_size", 0))
                entry["preview_version"] = int(getattr(item, "preview_version", 0))
                decals.append(entry)
                continue
        preview_image_name = getattr(item, "preview_image_name", "")
        if preview_image_name and bpy.data.images.get(preview_image_name) is not None:
            entry["preview_image_name"] = preview_image_name
            entry["preview_size"] = int(getattr(item, "preview_size", 0))
            entry["preview_version"] = int(getattr(item, "preview_version", 0))
        decals.append(entry)
    return {
        "collection": str(collection_name),
        "version": MANIFEST_VERSION,
        "decals": decals,
    }


def merge_manifest_unknown_fields(existing, generated):
    if not isinstance(existing, dict) or not isinstance(generated, dict):
        return generated
    merged = {
        key: value
        for key, value in existing.items()
        if key not in MANIFEST_TOP_LEVEL_FIELDS
    }
    merged.update(generated)
    old_entries = [entry for entry in existing.get("decals", []) if isinstance(entry, dict)]
    old_by_id = {
        normalize_decal_id(entry.get("decal_id")): entry
        for entry in old_entries
        if normalize_decal_id(entry.get("decal_id"))
    }
    old_by_object = {
        str(entry.get("object_name") or ""): entry
        for entry in old_entries
        if str(entry.get("object_name") or "")
    }
    merged_entries = []
    for generated_entry in generated.get("decals", []):
        decal_id = normalize_decal_id(generated_entry.get("decal_id"))
        object_name = str(generated_entry.get("object_name") or "")
        old_entry = old_by_id.get(decal_id) or old_by_object.get(object_name) or {}
        entry = {
            key: value
            for key, value in old_entry.items()
            if key not in MANIFEST_DECAL_FIELDS
        }
        entry.update(generated_entry)
        merged_entries.append(entry)
    merged["decals"] = merged_entries
    return merged


def write_manifest(path, data):
    if _manifest_version(data) == MANIFEST_VERSION:
        return _atomic_write_manifest(path, data)
    ensure_directory(Path(path).parent)
    Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
    return True


def rename_scene_decal_object_from_item(item):
    scene = getattr(item, "id_data", None)
    if scene is None:
        return False
    selected = getattr(scene, "bam_decalit_saved_collection", SAVED_COLLECTION_SCENE) or SAVED_COLLECTION_SCENE
    loaded = getattr(scene, "bam_decalit_loaded_collection", SAVED_COLLECTION_SCENE) or SAVED_COLLECTION_SCENE
    if selected != SAVED_COLLECTION_SCENE or loaded != SAVED_COLLECTION_SCENE:
        return False
    obj = getattr(item, "object", None)
    if obj is None or obj.name not in bpy.data.objects or obj.type != "MESH":
        return False
    rename_decal_object(obj, item.name)
    if item.name != obj.name:
        global _DECAL_ITEM_NAME_UPDATE_SUSPENDED
        _DECAL_ITEM_NAME_UPDATE_SUSPENDED = True
        try:
            item.name = obj.name
        finally:
            _DECAL_ITEM_NAME_UPDATE_SUSPENDED = False
    return True


def update_saved_decal_manifest_entry_name(item):
    saved_collection = getattr(item, "saved_collection", "")
    saved_object_name = getattr(item, "saved_object_name", "")
    if not saved_collection or saved_collection in {SAVED_COLLECTION_SCENE, BUNDLED_COLLECTION} or not saved_object_name:
        return False
    paths = collection_paths(saved_collection)
    manifest_path = paths["manifest"]
    manifest = read_collection_manifest(paths, migrate=True)
    if _manifest_version(manifest) != MANIFEST_VERSION:
        return False
    decals = manifest.get("decals", [])
    if not isinstance(decals, list):
        return False
    for entry in decals:
        if not isinstance(entry, dict):
            continue
        entry_id = normalize_decal_id(entry.get("decal_id"))
        item_id = ensure_decal_id(item)
        if entry_id and entry_id != item_id:
            continue
        if not entry_id and str(entry.get("object_name") or "") != str(saved_object_name):
            continue
        entry["decal_id"] = item_id
        entry["name"] = str(getattr(item, "name", "") or saved_object_name or "Decal")
        return bool(write_manifest(manifest_path, manifest))
    return False


def update_saved_decal_manifest_entry_preview(item):
    saved_collection = getattr(item, "saved_collection", "")
    saved_object_name = getattr(item, "saved_object_name", "")
    if not saved_collection or saved_collection in {SAVED_COLLECTION_SCENE, BUNDLED_COLLECTION} or not saved_object_name:
        return False
    preview_path_text = str(getattr(item, "preview_path", "") or "")
    if not preview_path_text:
        return False
    preview_path = Path(preview_path_text)
    if not preview_path.exists():
        return False
    paths = collection_paths(saved_collection)
    manifest_path = paths["manifest"]
    manifest = read_collection_manifest(paths, migrate=True)
    if _manifest_version(manifest) != MANIFEST_VERSION:
        return False
    try:
        relative_preview_path = _strict_relative_path(preview_path, paths["root"])
    except (OSError, ValueError):
        return False
    decals = manifest.get("decals", [])
    if not isinstance(decals, list):
        return False
    for entry in decals:
        if not isinstance(entry, dict):
            continue
        entry_id = normalize_decal_id(entry.get("decal_id"))
        item_id = ensure_decal_id(item)
        if entry_id and entry_id != item_id:
            continue
        if not entry_id and str(entry.get("object_name") or "") != str(saved_object_name):
            continue
        entry["decal_id"] = item_id
        entry["preview_path"] = relative_preview_path
        entry["preview_size"] = int(getattr(item, "preview_size", 0))
        entry["preview_version"] = int(getattr(item, "preview_version", 0))
        _write_preview_background_fields(entry, item)
        entry.pop("preview_image_name", None)
        return bool(write_manifest(manifest_path, manifest))
    return False


def _save_preview_background_choices(items):
    collections = {}
    for item in items:
        if item.saved_collection and item.saved_collection not in {SAVED_COLLECTION_SCENE, BUNDLED_COLLECTION}:
            collections.setdefault(item.saved_collection, {})[ensure_decal_id(item)] = item
    for collection, by_id in collections.items():
        paths = collection_paths(collection)
        manifest = read_collection_manifest(paths, migrate=True)
        if _manifest_version(manifest) != MANIFEST_VERSION:
            continue
        updated = False
        for entry in manifest.get("decals", ()):
            item = by_id.get(normalize_decal_id(entry.get("decal_id"))) if isinstance(entry, dict) else None
            if item is not None:
                _write_preview_background_fields(entry, item)
                updated = True
        if updated:
            write_manifest(paths["manifest"], manifest)


def create_empty_decal_collection(collection_name):
    if collection_name == BUNDLED_COLLECTION:
        raise ValueError("BAM TEST Logos is read-only")
    paths = collection_paths(collection_name)
    ensure_directory(paths["root"])
    if not paths["manifest"].exists():
        write_manifest(
            paths["manifest"],
            {
                "collection": paths["name"],
                "version": MANIFEST_VERSION,
                "decals": [],
            },
        )
    return paths


def _copy_decal_item(source, target):
    target.decal_id = ensure_decal_id(source)
    target.name = source.name
    target.object = source.object
    target.preview_path = source.preview_path
    target.preview_image_name = source.preview_image_name
    target.preview_size = source.preview_size
    target.preview_status = source.preview_status
    target.preview_error = source.preview_error
    target.preview_version = source.preview_version
    target.preview_background = source.preview_background
    target.rendered_preview_background = source.rendered_preview_background
    target.saved_collection = source.saved_collection
    target.saved_path = source.saved_path
    target.saved_object_name = source.saved_object_name
def _snapshot_scene_decal_list(scene):
    if scene is None or not hasattr(scene, "bam_decalit_scene_decals"):
        return
    scene.bam_decalit_scene_decals.clear()
    for item in getattr(scene, "bam_decalit_decals", []):
        _copy_decal_item(item, scene.bam_decalit_scene_decals.add())
    if hasattr(scene, "bam_decalit_scene_decal_index"):
        scene.bam_decalit_scene_decal_index = int(getattr(scene, "bam_decalit_decal_index", 0))


def _clear_decal_list(scene, remove_loaded_preset_objects=False):
    if scene is None or not hasattr(scene, "bam_decalit_decals"):
        return
    objects_to_remove = []
    for item in list(scene.bam_decalit_decals):
        clear_display_icon_cache_for_item(item)
        _remove_preview_queue_key(_preview_queue_key(item))
        obj = item.object
        if (
            remove_loaded_preset_objects
            and obj is not None
            and obj.name in bpy.data.objects
            and bool(obj.get(LOADED_PRESET_SOURCE_PROP))
        ):
            objects_to_remove.append(obj)
    scene.bam_decalit_decals.clear()
    cleanup_orphan_preview_images_for_scene(scene)
    for obj in objects_to_remove:
        if obj.name in bpy.data.objects:
            bpy.data.objects.remove(obj, do_unlink=True)
    if hasattr(scene, "bam_decalit_decal_index"):
        scene.bam_decalit_decal_index = 0
    if hasattr(scene, "bam_decalit_source"):
        scene.bam_decalit_source = None


def _restore_scene_decal_list(scene):
    _clear_decal_list(scene, remove_loaded_preset_objects=True)
    if scene is None or not hasattr(scene, "bam_decalit_scene_decals"):
        return
    for item in scene.bam_decalit_scene_decals:
        _copy_decal_item(item, scene.bam_decalit_decals.add())
    queue_missing_preview_regeneration(scene)
    select_decal_index(
        type("_DecalContext", (), {"scene": scene})(),
        int(getattr(scene, "bam_decalit_scene_decal_index", 0)),
    )


def _read_manifest(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _ensure_hidden_scene_collection(scene, name):
    collection = bpy.data.collections.get(name)
    if collection is None:
        collection = bpy.data.collections.new(name)
    if scene.collection.children.get(collection.name) is None:
        scene.collection.children.link(collection)
    collection.hide_viewport = True
    collection.hide_render = True
    return collection


def _link_loaded_preset_source(scene, obj, collection_name):
    collection = _ensure_hidden_scene_collection(scene, decal_data_collection_name())
    if collection.objects.get(obj.name) is None:
        collection.objects.link(obj)
    for other_collection in list(obj.users_collection):
        if other_collection != collection:
            other_collection.objects.unlink(obj)
    obj.hide_viewport = True
    obj.hide_render = True
    obj[LOADED_PRESET_SOURCE_PROP] = True
    obj[LOADED_PRESET_COLLECTION_PROP] = collection_name


def _saved_collection_entries(paths):
    manifest = read_collection_manifest(paths, migrate=True)
    entries = manifest.get("decals", [])
    return manifest, [entry for entry in entries if isinstance(entry, dict)]


def _load_objects_from_saved_blend(blend_path, object_names):
    if not Path(blend_path).exists():
        return []
    existing_objects = set(bpy.data.objects)
    try:
        with bpy.data.libraries.load(str(blend_path)) as (data_from, data_to):
            loaded_names = [name for name in object_names if name in data_from.objects]
            if not object_names:
                loaded_names = list(data_from.objects)
            data_to.objects = list(loaded_names)
    except OSError:
        return []
    source_objects = [
        (name, obj)
        for name, obj in zip(loaded_names, data_to.objects)
        if obj is not None and obj.type == "MESH"
    ]
    original_names = {obj: name for name, obj in source_objects}
    appended_objects = [obj for obj in bpy.data.objects if obj not in existing_objects and obj.is_editable]
    renamed = {}
    for obj in appended_objects:
        original = original_names.get(obj, obj.name)
        name = unique_decal_name(bpy.data.objects, original, owner=obj)
        if name != obj.name:
            obj.name = name
        if obj.name != original:
            renamed[original] = obj.name
    remap_decal_object_names(appended_objects, renamed)
    return source_objects


def _load_images_from_saved_blend(blend_path, image_names):
    image_names = [str(name) for name in image_names if str(name)]
    if not image_names or not Path(blend_path).exists():
        return {}
    loaded = {name: bpy.data.images.get(name) for name in image_names if bpy.data.images.get(name) is not None}
    missing = [name for name in image_names if name not in loaded]
    if missing:
        try:
            with bpy.data.libraries.load(str(blend_path)) as (data_from, data_to):
                names = [name for name in missing if name in data_from.images]
                data_to.images = names
        except OSError:
            names = []
            data_to = type("_EmptyLoad", (), {"images": []})()
        for original_name, image in zip(names, data_to.images):
            if image is not None:
                loaded[original_name] = image
    return loaded


def _saved_entry_preview_path(entry, collection_root, allow_legacy_absolute=False):
    preview_path = str(entry.get("preview_path") or entry.get("preview") or "")
    if not preview_path:
        return None
    return _resolve_saved_preview_path(
        preview_path,
        collection_root,
        allow_legacy_absolute=allow_legacy_absolute,
    )


def _saved_entry_has_existing_preview_path(entry, collection_root, allow_legacy_absolute=False):
    preview_path = _saved_entry_preview_path(
        entry,
        collection_root,
        allow_legacy_absolute=allow_legacy_absolute,
    )
    return preview_path is not None and preview_path.exists()


def _set_item_preview_from_saved_entry(
    item,
    entry,
    preview_images=None,
    collection_root=None,
    allow_legacy_absolute=False,
):
    backgrounds = tuple(identifier for identifier, *_ in PREVIEW_BACKGROUND_ITEMS)
    background = entry.get("preview_background")
    item.preview_background = background if background in backgrounds else DEFAULT_PREVIEW_BACKGROUND
    rendered = entry.get("rendered_preview_background")
    item.rendered_preview_background = rendered if rendered in backgrounds else item.preview_background
    preview_images = preview_images or {}
    preview_image_name = str(entry.get("preview_image_name") or "")
    preview_image = preview_images.get(preview_image_name) or bpy.data.images.get(preview_image_name)
    preview_path = str(entry.get("preview_path") or entry.get("preview") or "")
    resolved_preview_path = (
        _resolve_saved_preview_path(
            preview_path,
            collection_root,
            allow_legacy_absolute=allow_legacy_absolute,
        )
        if preview_path
        else None
    )
    if resolved_preview_path is not None and resolved_preview_path.exists():
        item.preview_path = str(resolved_preview_path)
        item.preview_size = int(entry.get("preview_size") or 0)
        item.preview_version = int(entry.get("preview_version") or 0)
    elif preview_image is not None:
        item.preview_path = ""
    elif resolved_preview_path is not None:
        item.preview_path = str(resolved_preview_path)
        item.preview_size = int(entry.get("preview_size") or 0)
        item.preview_version = int(entry.get("preview_version") or 0)
    else:
        stem = _preview_file_stem_for_item(item)
        preview_dir = Path(collection_root) / PREVIEW_SUBDIR if collection_root is not None else TEMP_PREVIEW_DIR
        item.preview_path = str(preview_dir / f"{sanitize_file_stem(stem)}.png")
    if preview_image is not None:
        item.preview_image_name = preview_image.name
        item.preview_size = int(entry.get("preview_size") or preview_image.size[0] or 0)
        item.preview_version = int(entry.get("preview_version") or 0)
        item.preview_status = PREVIEW_STATUS_READY
    else:
        item.preview_status = PREVIEW_STATUS_READY if Path(item.preview_path).exists() else PREVIEW_STATUS_MISSING


def load_saved_decal_collection(scene, collection_name):
    _clear_decal_list(scene, remove_loaded_preset_objects=True)
    if not collection_name or collection_name == SAVED_COLLECTION_SCENE:
        _restore_scene_decal_list(scene)
        return 0
    paths = collection_paths(collection_name)
    manifest, entries = _saved_collection_entries(paths)
    allow_legacy_absolute = _manifest_version(manifest) < MANIFEST_VERSION
    preview_images = _load_images_from_saved_blend(
        paths["blend"],
        [
            entry.get("preview_image_name")
            for entry in entries
            if not _saved_entry_has_existing_preview_path(
                entry,
                paths["root"],
                allow_legacy_absolute=allow_legacy_absolute,
            )
        ],
    )
    used_ids = set()
    for entry in entries:
        saved_object_name = str(entry.get("object_name") or "")
        item = scene.bam_decalit_decals.add()
        item.decal_id = normalize_decal_id(entry.get("decal_id"))
        ensure_decal_id(item, used_ids=used_ids)
        item["name"] = decal_name(entry.get("name") or saved_object_name)
        item.object = None
        item.saved_collection = paths["name"]
        resolved_blend = _resolve_manifest_blend_path(
            entry,
            paths,
            allow_legacy_absolute=allow_legacy_absolute,
        )
        item.saved_path = str(resolved_blend or paths["blend"])
        item.saved_object_name = saved_object_name
        _set_item_preview_from_saved_entry(
            item,
            entry,
            preview_images,
            paths["root"],
            allow_legacy_absolute=allow_legacy_absolute,
        )
    select_decal_index(type("_DecalContext", (), {"scene": scene})(), 0)
    queue_missing_preview_regeneration(scene)
    return len(entries)


def refresh_item_paths_from_collection_manifest(item):
    collection_name = str(getattr(item, "saved_collection", "") or "")
    if not collection_name or collection_name == SAVED_COLLECTION_SCENE:
        return False
    paths = collection_paths(collection_name)
    manifest = read_collection_manifest(paths, migrate=True)
    allow_legacy_absolute = _manifest_version(manifest) < MANIFEST_VERSION
    entries = manifest.get("decals", []) if isinstance(manifest, dict) else []
    item_id = normalize_decal_id(getattr(item, "decal_id", ""))
    saved_object_name = str(getattr(item, "saved_object_name", "") or "")
    valid_entries = [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []
    matched = next(
        (entry for entry in valid_entries if item_id and normalize_decal_id(entry.get("decal_id")) == item_id),
        None,
    )
    if matched is None:
        matched = next(
            (entry for entry in valid_entries if str(entry.get("object_name") or "") == saved_object_name),
            None,
        )
    for entry in (matched,) if matched is not None else ():
        entry_id = normalize_decal_id(entry.get("decal_id"))
        if entry_id:
            item.decal_id = entry_id
        if entry.get("object_name"):
            item.saved_object_name = str(entry["object_name"])
        blend_path = _resolve_manifest_blend_path(
            entry,
            paths,
            allow_legacy_absolute=allow_legacy_absolute,
        )
        if blend_path is not None:
            item.saved_path = str(blend_path)
        preview_path = _saved_entry_preview_path(
            entry,
            paths["root"],
            allow_legacy_absolute=allow_legacy_absolute,
        )
        if preview_path is not None:
            item.preview_path = str(preview_path)
        return blend_path is not None
    return False


def ensure_decal_item_source_loaded(context, item=None):
    scene = context.scene
    item = item or active_decal_item(scene)
    if item is None:
        if hasattr(scene, "bam_decalit_source"):
            scene.bam_decalit_source = None
        return None
    obj = item.object
    if obj is not None and obj.name in bpy.data.objects and obj.type == "MESH":
        if hasattr(scene, "bam_decalit_source"):
            scene.bam_decalit_source = obj
        return obj
    refresh_item_paths_from_collection_manifest(item)
    object_names = [item.saved_object_name] if item.saved_object_name else []
    existing_materials = set(bpy.data.materials)
    existing_meshes = set(bpy.data.meshes)
    loaded_objects = _load_objects_from_saved_blend(item.saved_path, object_names)
    if not loaded_objects:
        if hasattr(scene, "bam_decalit_source"):
            scene.bam_decalit_source = None
        return None
    original_name, obj = loaded_objects[0]
    _link_loaded_preset_source(scene, obj, item.saved_collection)
    if item.saved_collection != BUNDLED_COLLECTION:
        relink_material_images_to_preset_textures([obj], item.saved_path)
    for datablocks, existing in ((bpy.data.materials, existing_materials), (bpy.data.meshes, existing_meshes)):
        for datablock in list(datablocks):
            if datablock not in existing and datablock.is_editable and "." in datablock.name:
                datablock.name = unique_decal_name(datablocks, datablock.name, owner=datablock)
    item.object = obj
    if not item.saved_object_name:
        item.saved_object_name = original_name
    if not item.preview_path:
        _set_item_preview(item, obj)
    if hasattr(scene, "bam_decalit_source"):
        scene.bam_decalit_source = obj
    return obj


def ensure_active_decal_source_loaded(context):
    return ensure_decal_item_source_loaded(context, active_decal_item(context.scene))


def _on_saved_collection_update(scene, _context):
    if _SAVED_COLLECTION_UPDATE_SUSPENDED:
        return
    selected = getattr(scene, "bam_decalit_saved_collection", SAVED_COLLECTION_SCENE) or SAVED_COLLECTION_SCENE
    previous = getattr(scene, "bam_decalit_loaded_collection", SAVED_COLLECTION_SCENE) or SAVED_COLLECTION_SCENE
    if selected == previous:
        return
    if previous == SAVED_COLLECTION_SCENE:
        _snapshot_scene_decal_list(scene)
    if selected == SAVED_COLLECTION_SCENE:
        _restore_scene_decal_list(scene)
    else:
        load_saved_decal_collection(scene, selected)
    if hasattr(scene, "bam_decalit_loaded_collection"):
        scene.bam_decalit_loaded_collection = selected


def update_bundled_library_visibility():
    if not preference_default("bam_decalit_show_bundled_library", True):
        for scene in bpy.data.scenes:
            if getattr(scene, "bam_decalit_loaded_collection", "") == BUNDLED_COLLECTION:
                scene.bam_decalit_saved_collection = SAVED_COLLECTION_SCENE
    tag_decalit_ui_redraw()


def _iter_material_nodes(material, visited=None):
    if material is None or material.node_tree is None:
        return
    if visited is None:
        visited = set()
    node_tree = material.node_tree
    if node_tree.name_full in visited:
        return
    visited.add(node_tree.name_full)
    for node in node_tree.nodes:
        yield node
        nested_tree = getattr(node, "node_tree", None)
        if nested_tree is not None:
            proxy = type("_NodeTreeMaterialProxy", (), {"node_tree": nested_tree})()
            yield from _iter_material_nodes(proxy, visited)


def _iter_material_images(material):
    for node in _iter_material_nodes(material) or []:
        image = getattr(node, "image", None)
        if image is not None:
            yield image


def _iter_material_image_nodes(material):
    for node in _iter_material_nodes(material) or []:
        image = getattr(node, "image", None)
        if image is not None:
            yield node, image


def _absolute_image_path(image):
    filepath = getattr(image, "filepath", "") or getattr(image, "filepath_raw", "")
    if not filepath:
        return ""
    try:
        path = bpy.path.abspath(filepath, library=getattr(image, "library", None))
    except TypeError:
        path = bpy.path.abspath(filepath)
    except Exception:
        path = filepath
    return str(Path(path))


def _path_inside_directory(path, directory):
    try:
        resolved_path = Path(path).resolve()
        resolved_directory = Path(directory).resolve()
    except Exception:
        return False
    return resolved_path == resolved_directory or resolved_directory in resolved_path.parents


def _remove_empty_child_dirs(directory):
    directory = Path(directory)
    if not directory.exists():
        return 0
    removed = 0
    for child in sorted((path for path in directory.rglob("*") if path.is_dir()), key=lambda path: len(path.parts), reverse=True):
        try:
            child.rmdir()
            removed += 1
        except OSError:
            pass
    return removed


def _remove_orphan_files(directory, keep_paths):
    directory = Path(directory)
    if not directory.exists():
        return 0
    keep = set()
    for path in keep_paths:
        try:
            keep.add(Path(path).resolve())
        except Exception:
            pass
    removed = 0
    for path in list(directory.rglob("*")):
        if not path.is_file():
            continue
        try:
            resolved = path.resolve()
        except Exception:
            resolved = path
        if resolved in keep:
            continue
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    _remove_empty_child_dirs(directory)
    return removed


def _manifest_preview_paths(manifest, collection_root):
    paths = set()
    for entry in manifest.get("decals", []) if isinstance(manifest, dict) else []:
        if not isinstance(entry, dict):
            continue
        preview_path = _saved_entry_preview_path(entry, collection_root)
        if preview_path is None:
            continue
        try:
            paths.add(Path(preview_path).resolve())
        except Exception:
            pass
    return paths


def _item_texture_paths_in_directory(items, texture_dir):
    paths = set()
    for item in items or []:
        obj = getattr(item, "object", None)
        if obj is None or obj.type != "MESH" or obj.data is None:
            continue
        for material in obj.data.materials:
            if material is None:
                continue
            for image in _iter_material_images(material):
                image_path = _absolute_image_path(image)
                if not image_path or not _path_inside_directory(image_path, texture_dir):
                    continue
                try:
                    paths.add(Path(image_path).resolve())
                except Exception:
                    pass
    return paths


def cleanup_saved_preset_orphan_files(paths, items, manifest):
    if not paths:
        return 0
    removed = 0
    removed += _remove_orphan_files(paths["previews"], _manifest_preview_paths(manifest, paths["root"]))
    removed += _remove_orphan_files(paths["textures"], _item_texture_paths_in_directory(items, paths["textures"]))
    return removed


def external_image_relink_map_for_objects(objects):
    relinks = {}
    for obj in objects:
        if obj is None or obj.type != "MESH" or obj.data is None:
            continue
        for material in obj.data.materials:
            if material is None:
                continue
            for image in _iter_material_images(material):
                path = _absolute_image_path(image)
                if not path or not Path(path).exists():
                    continue
                relinks[image.name_full] = path
                relinks[image.name] = path
    return relinks


def _image_texture_file_name(image):
    filepath = getattr(image, "filepath", "") or getattr(image, "filepath_raw", "")
    candidate = Path(filepath).name if filepath else ""
    if not candidate:
        candidate = getattr(image, "name", "Texture")
    suffix = Path(candidate).suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".bmp", ".tga"}:
        suffix = ".png"
    return f"{sanitize_file_stem(Path(candidate).stem)}{suffix}"


def _image_file_format_for_path(path):
    suffix = Path(path).suffix.lower()
    if suffix in {".jpg", ".jpeg"}:
        return "JPEG"
    if suffix in {".tif", ".tiff"}:
        return "TIFF"
    if suffix == ".exr":
        return "OPEN_EXR"
    if suffix == ".bmp":
        return "BMP"
    if suffix == ".tga":
        return "TARGA"
    return "PNG"


def _image_candidate_paths(image, blend_path):
    paths = []
    filepath = getattr(image, "filepath", "") or getattr(image, "filepath_raw", "")
    blend_dir = Path(blend_path).resolve().parent if blend_path else None
    if filepath:
        raw_path = Path(filepath)
        if raw_path.is_absolute():
            paths.append(raw_path)
        elif filepath.startswith("//") and blend_dir is not None:
            paths.append((blend_dir / filepath[2:]).resolve())
        elif blend_dir is not None:
            paths.append((blend_dir / filepath).resolve())
        absolute = _absolute_image_path(image)
        if absolute:
            paths.append(Path(absolute))
        if blend_dir is not None:
            try:
                found = next(blend_dir.rglob(Path(filepath).name), None)
            except Exception:
                found = None
            if found is not None:
                paths.append(found.resolve())
    unique = []
    seen = set()
    for path in paths:
        text = str(path)
        if text in seen:
            continue
        seen.add(text)
        unique.append(path)
    return unique


def _copy_or_save_image_file(image, output_path, blend_path=None):
    output_path = Path(output_path)
    ensure_directory(output_path.parent)
    for candidate in _image_candidate_paths(image, blend_path):
        if not candidate.exists():
            continue
        try:
            if candidate.resolve() != output_path.resolve():
                shutil.copy2(candidate, output_path)
            return output_path.exists()
        except OSError:
            pass
    old_filepath = getattr(image, "filepath_raw", "")
    old_file_format = getattr(image, "file_format", "")
    try:
        try:
            image.filepath_raw = str(output_path)
        except Exception:
            pass
        try:
            image.file_format = _image_file_format_for_path(output_path)
        except Exception:
            pass
        try:
            image.save()
        except Exception:
            image.save_render(str(output_path))
        return output_path.exists()
    except Exception:
        try:
            image.filepath_raw = old_filepath
        except Exception:
            pass
        try:
            image.file_format = old_file_format
        except Exception:
            pass
        return False


def _paths_match(left, right):
    try:
        return Path(left).resolve() == Path(right).resolve()
    except Exception:
        return Path(left) == Path(right)


def _existing_image_for_path(path, exclude=None):
    for image in bpy.data.images:
        if image == exclude:
            continue
        image_path = _absolute_image_path(image)
        if image_path and _paths_match(image_path, path):
            return image
    return None


def _remove_unused_image(image):
    if image is None or image.name not in bpy.data.images or image.users > 0:
        return
    try:
        bpy.data.images.remove(image)
    except Exception:
        pass


def _base_datablock_name(name):
    return BLENDER_NUMBER_SUFFIX.sub("", str(name or ""))


def _material_image_paths(material):
    paths = []
    for image in _iter_material_images(material):
        path = _absolute_image_path(image)
        if path:
            paths.append(str(Path(path)))
    return tuple(sorted(paths))


def _material_signature(material):
    diffuse = tuple(round(float(value), 6) for value in getattr(material, "diffuse_color", (0.0, 0.0, 0.0, 0.0)))
    return (
        bool(getattr(material, "use_nodes", False)),
        diffuse,
        _material_image_paths(material),
    )


def _existing_material_for_match(material):
    if material is None:
        return None
    base_name = _base_datablock_name(material.name)
    signature = _material_signature(material)
    for existing in bpy.data.materials:
        if existing == material:
            continue
        if _base_datablock_name(existing.name) != base_name:
            continue
        if _material_signature(existing) == signature:
            return existing
    return None


def _remove_unused_material(material):
    if material is None or material.name not in bpy.data.materials or material.users > 0:
        return
    try:
        bpy.data.materials.remove(material)
    except Exception:
        pass


def _deduplicate_object_materials(obj):
    if obj is None or obj.type != "MESH" or obj.data is None:
        return 0
    replaced = 0
    for index, material in enumerate(list(obj.data.materials)):
        existing = _existing_material_for_match(material)
        if existing is None:
            continue
        obj.data.materials[index] = existing
        _remove_unused_material(material)
        replaced += 1
    return replaced


def relink_material_images_to_preset_textures(objects, blend_path):
    blend_path = Path(blend_path)
    if not blend_path:
        return 0
    texture_dir = blend_path.parent / TEXTURE_SUBDIR
    relinked = 0
    for obj in objects:
        if obj is None or obj.type != "MESH" or obj.data is None:
            continue
        for material in obj.data.materials:
            if material is None:
                continue
            for node, image in _iter_material_image_nodes(material):
                output_path = texture_dir / _image_texture_file_name(image)
                if not output_path.exists() and not _copy_or_save_image_file(image, output_path, blend_path):
                    continue
                existing = _existing_image_for_path(output_path, exclude=image)
                if existing is not None:
                    node.image = existing
                    _remove_unused_image(image)
                    image = existing
                try:
                    image.filepath = str(output_path)
                    image.filepath_raw = str(output_path)
                except Exception:
                    pass
                try:
                    image.reload()
                except Exception:
                    pass
                try:
                    image.pack()
                except Exception:
                    pass
                relinked += 1
        _deduplicate_object_materials(obj)
    return relinked


def preview_background_pixels(size=PREVIEW_SIZE):
    return list(PREVIEW_BACKGROUND_COLOR) * (int(size) * int(size))


def black_preview_pixels(size=PREVIEW_SIZE):
    return preview_background_pixels(size)


def _image_preview_pixels_key(image, path=None):
    width, height = int(image.size[0]), int(image.size[1])
    if path:
        try:
            stat = Path(path).stat()
            return (
                f"v{DISPLAY_IMAGE_PREVIEW_PIXELS_VERSION}:"
                f"file:{Path(path).resolve()}:{stat.st_mtime_ns}:{stat.st_size}:{width}x{height}"
            )
        except OSError:
            pass
    return f"v{DISPLAY_IMAGE_PREVIEW_PIXELS_VERSION}:image:{image.name}:{width}x{height}"


def _linear_to_srgb_channel(value):
    value = max(0.0, min(1.0, float(value)))
    if value <= 0.0031308:
        return value * 12.92
    return 1.055 * (value ** (1.0 / 2.4)) - 0.055


def _preview_pixels_for_ui(image, pixels, path=None):
    colorspace = getattr(getattr(image, "colorspace_settings", None), "name", "")
    if not path or colorspace != "sRGB":
        return pixels
    ui_pixels = array("f", pixels)
    for index in range(0, len(ui_pixels), 4):
        ui_pixels[index] = _linear_to_srgb_channel(ui_pixels[index])
        ui_pixels[index + 1] = _linear_to_srgb_channel(ui_pixels[index + 1])
        ui_pixels[index + 2] = _linear_to_srgb_channel(ui_pixels[index + 2])
    return ui_pixels


def ensure_high_quality_image_preview(image, path=None, cache_key=None):
    if image is None:
        return False
    width, height = int(image.size[0]), int(image.size[1])
    if width <= 0 or height <= 0:
        return False
    cache_key = cache_key or _image_preview_pixels_key(image, path)
    try:
        image.preview_ensure()
        preview = image.preview
    except Exception:
        return False
    if (
        cache_key
        and image.get(DISPLAY_IMAGE_PREVIEW_PIXELS_KEY_PROP) == cache_key
        and getattr(preview, "is_icon_custom", False)
        and tuple(getattr(preview, "icon_size", (0, 0))) == (width, height)
    ):
        return True
    pixel_count = width * height * 4
    try:
        if len(image.pixels) != pixel_count:
            return False
        pixels = array("f", [0.0]) * pixel_count
        image.pixels.foreach_get(pixels)
        preview_pixels = _preview_pixels_for_ui(image, pixels, path=path)
        preview.icon_size = (width, height)
        preview.icon_pixels_float.foreach_set(preview_pixels)
        preview.is_icon_custom = True
        preview.image_size = (width, height)
        preview.image_pixels_float.foreach_set(preview_pixels)
        preview.is_image_custom = True
        if cache_key:
            image[DISPLAY_IMAGE_PREVIEW_PIXELS_KEY_PROP] = cache_key
        return True
    except Exception:
        return False


def validate_preview_image_file(path, expected_size=None):
    path = Path(path)
    try:
        if not path.exists() or not path.is_file() or path.stat().st_size <= 0:
            return False
    except OSError:
        return False
    image = None
    try:
        image = bpy.data.images.load(str(path), check_existing=False)
        width, height = int(image.size[0]), int(image.size[1])
        if width <= 0 or height <= 0 or int(image.channels) < 4:
            return False
        if expected_size is not None and (width != int(expected_size) or height != int(expected_size)):
            return False
        return True
    except Exception:
        return False
    finally:
        if image is not None and image.name in bpy.data.images:
            try:
                bpy.data.images.remove(image)
            except Exception:
                pass


def cleanup_preview_alpha_file(path):
    return validate_preview_image_file(path)


def _image_with_pixels(name, width, height, pixels):
    image = bpy.data.images.get(name)
    if image is None or tuple(image.size) != (int(width), int(height)):
        if image is not None:
            try:
                bpy.data.images.remove(image)
            except Exception:
                pass
        image = bpy.data.images.new(name, width=int(width), height=int(height), alpha=True)
    try:
        if name.startswith(DISPLAY_IMAGE_PREFIX) or name == BACKGROUND_IMAGE_NAME:
            image[DISPLAY_IMAGE_RUNTIME_PROP] = True
            image.use_fake_user = name.startswith(DISPLAY_IMAGE_PREFIX)
        image.alpha_mode = "STRAIGHT"
        image.pixels.foreach_set(pixels)
        image.update()
        ensure_high_quality_image_preview(
            image,
            cache_key=f"generated:{name}:{int(width)}x{int(height)}:{PREVIEW_BACKGROUND_COLOR}",
        )
    except AttributeError:
        return image if getattr(image, "preview", None) is not None else None
    return image


def preview_background_image():
    return None


def black_preview_image():
    return None


def remove_legacy_preview_background_image():
    image = bpy.data.images.get(BACKGROUND_IMAGE_NAME)
    if image is None or not bool(image.get(DISPLAY_IMAGE_RUNTIME_PROP)):
        return False
    try:
        bpy.data.images.remove(image)
        return True
    except Exception:
        return False


def display_image_name_for_path(path):
    path = Path(path)
    path_key = str(path.resolve() if path.exists() else path.absolute()).lower()
    digest = hashlib.sha1(path_key.encode("utf-8")).hexdigest()[:12]
    return f"{DISPLAY_IMAGE_PREFIX}{sanitize_file_stem(path.stem)}_{digest}"


def cleanup_display_images_for_path(path, keep_name=None):
    stem_prefix = f"{DISPLAY_IMAGE_PREFIX}{sanitize_file_stem(Path(path).stem)}_"
    removed = 0
    for image in list(bpy.data.images):
        if not image.name.startswith(stem_prefix):
            continue
        if keep_name is not None and image.name == keep_name:
            continue
        try:
            bpy.data.images.remove(image)
            removed += 1
        except Exception:
            pass
    return removed


def cleanup_runtime_preview_images():
    removed = 0
    for image in list(bpy.data.images):
        if not (
            image.name.startswith(DISPLAY_IMAGE_PREFIX)
            or bool(image.get(DISPLAY_IMAGE_RUNTIME_PROP))
        ):
            continue
        try:
            bpy.data.images.remove(image)
            removed += 1
        except Exception:
            pass
    reset_display_icon_runtime_cache()
    return removed


def scene_preview_image_names(scene):
    names = set()
    if scene is None or not hasattr(scene, "bam_decalit_decals"):
        return names

    def collect(items):
        for item in items:
            image_name = getattr(item, "preview_image_name", "")
            if image_name and bpy.data.images.get(image_name) is not None:
                names.add(image_name)

    collect(scene.bam_decalit_decals)
    selected = getattr(scene, "bam_decalit_saved_collection", SAVED_COLLECTION_SCENE) or SAVED_COLLECTION_SCENE
    loaded = getattr(scene, "bam_decalit_loaded_collection", SAVED_COLLECTION_SCENE) or SAVED_COLLECTION_SCENE
    if (
        hasattr(scene, "bam_decalit_scene_decals")
        and (selected != SAVED_COLLECTION_SCENE or loaded != SAVED_COLLECTION_SCENE)
    ):
        collect(scene.bam_decalit_scene_decals)
    return names


def cleanup_orphan_preview_images_for_scene(scene=None):
    scene = scene or bpy.context.scene
    keep_names = scene_preview_image_names(scene)
    removed = 0
    for image in list(bpy.data.images):
        if not image.name.startswith(DISPLAY_IMAGE_PREFIX):
            continue
        if image.name in keep_names:
            continue
        try:
            bpy.data.images.remove(image)
            removed += 1
        except Exception:
            pass
    if removed:
        reset_display_icon_runtime_cache()
    return removed


def _assign_preview_image_to_matching_items(path, image, decal_id=""):
    decal_id = normalize_decal_id(decal_id)
    if image is None or not decal_id:
        return 0
    path = str(Path(path))
    assigned = 0
    for scene in bpy.data.scenes:
        if not hasattr(scene, "bam_decalit_decals"):
            continue
        for item in scene.bam_decalit_decals:
            if ensure_decal_id(item) != decal_id:
                continue
            if str(getattr(item, "preview_path", "")) != path:
                continue
            item.preview_image_name = image.name
            assigned += 1
    return assigned


def preview_display_image_for_path(path, force_reload=False):
    path = Path(path)
    if not path.exists():
        return None
    image_name = display_image_name_for_path(path)
    cleanup_display_images_for_path(path, keep_name=image_name)
    image = bpy.data.images.get(image_name)
    try:
        resolved_path = path.resolve()
        if force_reload and image is not None:
            bpy.data.images.remove(image)
            image = None
        if image is not None:
            image_path = Path(bpy.path.abspath(image.filepath)).resolve() if image.filepath else None
            if getattr(image, "source", "") != "FILE" or image_path != resolved_path:
                bpy.data.images.remove(image)
                image = None
        if image is None:
            image = bpy.data.images.load(str(path), check_existing=False)
            image.name = image_name
            image.filepath = str(path)
            try:
                image.filepath_raw = str(path)
            except Exception:
                pass
        elif image.get(DISPLAY_IMAGE_PREVIEW_PIXELS_KEY_PROP) != _image_preview_pixels_key(image, path):
            try:
                image.reload()
            except Exception:
                pass
        try:
            if image.colorspace_settings.name != "Non-Color":
                image.colorspace_settings.name = "Non-Color"
        except Exception:
            pass
        if int(image.size[0]) <= 0 or int(image.size[1]) <= 0:
            if image.name in bpy.data.images:
                bpy.data.images.remove(image)
            return None
        image[DISPLAY_IMAGE_RUNTIME_PROP] = True
        image.use_fake_user = True
        ensure_high_quality_image_preview(image, path=path)
        return image
    except Exception:
        if image is not None and image.name in bpy.data.images and bool(image.get(DISPLAY_IMAGE_RUNTIME_PROP)):
            try:
                bpy.data.images.remove(image)
            except Exception:
                pass
        return None


def preview_display_icon_id(item):
    key, file_stat = _display_icon_file_info(item)
    if key[0] == "missing":
        return 0
    icon_id = _DISPLAY_ICON_CACHE.get(key)
    if icon_id is not None and _display_icon_cache_entry_is_valid(key, icon_id, file_stat=file_stat):
        return icon_id
    _DISPLAY_ICON_CACHE.pop(key, None)
    queue_display_icon_key(key)
    return 0


def _composite_preview_pixels(image, background):
    import numpy as np

    width, height = image.size
    pixels = np.empty((height, width, 4), dtype=np.float32)
    image.pixels.foreach_get(pixels.ravel())
    if background == "LIGHT_GRAY":
        gray = 183 / 255
    elif background == "CHECKERBOARD":
        rows = np.arange(height) * 8 // height
        columns = np.arange(width) * 8 // width
        gray = np.where((rows[:, None] + columns) % 2, 125 / 255, 158 / 255)
    elif background == "GRAY_GRADIENT":
        gray = np.interp(np.linspace(0, 1, height), (0, .25, .5, .75, 1), (59, 113, 148, 170, 183))[:, None] / 255
    else:
        gray = 29 / 255

    rgb = pixels[..., :3]
    alpha = pixels[..., 3:]
    # PNG colors are display encoded; blend the straight alpha in linear light.
    def to_linear(value):
        return np.where(value <= .04045, value / 12.92, ((value + .055) / 1.055) ** 2.4)

    linear = to_linear(rgb) * alpha + np.asarray(to_linear(gray))[..., None] * (1 - alpha)
    rgb[:] = np.where(linear <= .0031308, linear * 12.92, 1.055 * linear ** (1 / 2.4) - .055)
    pixels[..., 3] = 1
    return pixels.ravel()


def preview_display_image_for_item(item):
    if item is None:
        return None
    image_name = getattr(item, "preview_image_name", "")
    image = bpy.data.images.get(image_name) if image_name else None
    preview_path = str(getattr(item, "preview_path", "") or "")
    if item.preview_version >= TRANSPARENT_PREVIEW_VERSION:
        if preview_path and Path(preview_path).is_file():
            image = preview_display_image_for_path(preview_path)
        if image is not None:
            name = f"{DISPLAY_IMAGE_PREFIX}Composite_{ensure_decal_id(item)}"
            key = f"{_image_preview_pixels_key(image, preview_path)}:{item.preview_background}"
            display = bpy.data.images.get(name)
            if display is not None and tuple(display.size) != tuple(image.size):
                bpy.data.images.remove(display)
                display = None
            if display is None:
                display = bpy.data.images.new(name, width=image.size[0], height=image.size[1], alpha=True)
                display.colorspace_settings.name = "Non-Color"
                display[DISPLAY_IMAGE_RUNTIME_PROP] = True
                # The hover preview lives only in memory and has no saved users.
                display.use_fake_user = False
            if display.get(DISPLAY_IMAGE_PREVIEW_PIXELS_KEY_PROP) != key:
                display.pixels.foreach_set(_composite_preview_pixels(image, item.preview_background))
                display.update()
                display[DISPLAY_IMAGE_PREVIEW_PIXELS_KEY_PROP] = key
            return display
    if image is not None:
        return image
    if preview_path and Path(preview_path).exists():
        return preview_display_image_for_path(preview_path)
    queue_missing_preview_regeneration(getattr(item, "id_data", None))
    return None


def _copy_preview_file(source_path, output_path):
    source_path = Path(source_path)
    output_path = Path(output_path)
    if not source_path.exists():
        return False
    ensure_directory(output_path.parent)
    try:
        if source_path.resolve() != output_path.resolve():
            shutil.copy2(source_path, output_path)
        return output_path.exists()
    except OSError:
        return False


def _save_preview_image_to_path(image, output_path):
    if image is None:
        return False
    output_path = Path(output_path)
    ensure_directory(output_path.parent)
    old_filepath = getattr(image, "filepath_raw", "")
    old_file_format = getattr(image, "file_format", "")
    try:
        try:
            image.save_render(str(output_path))
        except Exception:
            try:
                image.filepath_raw = str(output_path)
            except Exception:
                pass
            try:
                image.file_format = "PNG"
            except Exception:
                pass
            image.save()
        return output_path.exists()
    except Exception:
        return False
    finally:
        try:
            image.filepath_raw = old_filepath
        except Exception:
            pass
        try:
            image.file_format = old_file_format
        except Exception:
            pass


def _mark_item_preview_file_ready(item, output_path):
    item.preview_path = str(output_path)
    if int(getattr(item, "preview_size", 0)) <= 0:
        item.preview_size = item_preview_render_size(item)
    if int(getattr(item, "preview_version", 0)) <= 0:
        item.preview_version = PREVIEW_RENDER_VERSION
    item.preview_status = PREVIEW_STATUS_READY


def ensure_saved_preview_for_item(context, item, preview_dir, render_preview=True):
    output_path = _preview_path_for_item(item, preview_dir)
    preview_path = Path(getattr(item, "preview_path", "")) if getattr(item, "preview_path", "") else None
    if preview_path is not None and preview_path.exists() and not preview_needs_regeneration(item):
        if _copy_preview_file(preview_path, output_path):
            _mark_item_preview_file_ready(item, output_path)
            return output_path

    image_name = getattr(item, "preview_image_name", "")
    image = bpy.data.images.get(image_name) if image_name else None
    if image is not None and not preview_needs_regeneration(item):
        if _save_preview_image_to_path(image, output_path):
            _mark_item_preview_file_ready(item, output_path)
            return output_path

    if render_preview and getattr(item, "object", None) is not None:
        if render_preview_for_item(context, item, output_dir=preview_dir):
            return Path(item.preview_path)

    if preview_path is not None and preview_path.exists():
        if _copy_preview_file(preview_path, output_path):
            _mark_item_preview_file_ready(item, output_path)
            return output_path
    if image is not None and _save_preview_image_to_path(image, output_path):
        _mark_item_preview_file_ready(item, output_path)
        return output_path
    return None


def saved_preview_images_for_items(items):
    images = set()
    for item in items:
        image_name = getattr(item, "preview_image_name", "")
        image = bpy.data.images.get(image_name) if image_name else None
        preview_path = getattr(item, "preview_path", "")
        if image is None and preview_path and Path(preview_path).exists():
            image = preview_display_image_for_path(preview_path)
            if image is not None:
                item.preview_image_name = image.name
                item.preview_size = int(image.size[0]) if image.size[0] == image.size[1] else 0
                item.preview_version = max(item.preview_version, PREVIEW_RENDER_VERSION)
        if image is None:
            continue
        image.use_fake_user = True
        if image.packed_file is None:
            try:
                image.pack()
            except Exception:
                pass
        images.add(image)
    return images


def decal_datablocks_for_write(objects, extra_datablocks=None):
    datablocks = set()
    for obj in objects:
        if obj is None or obj.type != "MESH":
            continue
        datablocks.add(obj)
        if obj.data is not None:
            datablocks.add(obj.data)
            for material in obj.data.materials:
                if material is None:
                    continue
                datablocks.add(material)
                for image in _iter_material_images(material):
                    datablocks.add(image)
    for datablock in extra_datablocks or []:
        if datablock is not None:
            datablocks.add(datablock)
    return datablocks


def pack_images_for_objects(objects):
    packed = 0
    for obj in objects:
        if obj is None or obj.type != "MESH" or obj.data is None:
            continue
        for material in obj.data.materials:
            if material is None:
                continue
            for image in _iter_material_images(material):
                if image.packed_file is not None:
                    continue
                path = _absolute_image_path(image)
                if path and Path(path).exists():
                    try:
                        image.filepath = path
                        image.filepath_raw = path
                        image.reload()
                    except Exception:
                        pass
                try:
                    image.pack()
                    packed += 1
                except Exception:
                    pass
    return packed


def _unique_mesh_objects(objects):
    result = []
    seen = set()
    for obj in objects:
        if obj is None or obj.type != "MESH" or obj.name not in bpy.data.objects:
            continue
        key = obj.name_full
        if key in seen:
            continue
        seen.add(key)
        result.append(obj)
    return result


def _create_preset_blend_scene(objects):
    scene = bpy.data.scenes.new(PRESET_BLEND_SCENE_NAME)
    collection = bpy.data.collections.new(PRESET_BLEND_COLLECTION_NAME)
    scene.collection.children.link(collection)
    for obj in objects:
        if collection.objects.get(obj.name) is None:
            collection.objects.link(obj)
    return scene, collection


def _set_objects_hidden_for_write(objects, hidden=False):
    states = []
    for obj in objects:
        states.append((obj, bool(obj.hide_viewport), bool(obj.hide_render)))
        obj.hide_viewport = hidden
        obj.hide_render = hidden
    return states


def _restore_object_hidden_states(states):
    for obj, hide_viewport, hide_render in states:
        if obj.name not in bpy.data.objects:
            continue
        obj.hide_viewport = hide_viewport
        obj.hide_render = hide_render


def _object_matrix_without_translation(obj):
    if obj.get(PROP_ATLAS_PIVOT) is not None:
        # Decal Maker stores planar source geometry in canonical local XY.
        return Matrix.Diagonal((*obj.matrix_world.to_scale(), 1.0))
    matrix = obj.matrix_world.copy()
    matrix.translation = (0.0, 0.0, 0.0)
    return matrix


def _prepare_preset_write_objects(objects):
    states = []
    for obj in objects:
        if obj is None or obj.type != "MESH" or obj.data is None:
            continue
        temp_mesh = obj.data.copy()
        temp_mesh.name = unique_decal_name(
            bpy.data.meshes, f"{decal_name(obj.data.name)}_BAM_PresetMesh", owner=temp_mesh,
        )
        transform = _object_matrix_without_translation(obj)
        temp_mesh.transform(transform)
        if transform.to_3x3().determinant() < 0.0:
            temp_mesh.flip_normals()
        temp_mesh.update()
        states.append(
            {
                "object": obj,
                "data": obj.data,
                "parent": obj.parent,
                "matrix_parent_inverse": obj.matrix_parent_inverse.copy(),
                "matrix_basis": obj.matrix_basis.copy(),
                "temp_mesh": temp_mesh,
            }
        )
        obj.data = temp_mesh
        obj.parent = None
        obj.matrix_parent_inverse = Matrix.Identity(4)
        obj.matrix_basis = Matrix.Identity(4)
    return states


def _restore_preset_write_objects(states):
    for state in reversed(states):
        obj = state["object"]
        temp_mesh = state["temp_mesh"]
        if obj.name in bpy.data.objects:
            obj.data = state["data"]
            obj.parent = state["parent"]
            obj.matrix_parent_inverse = state["matrix_parent_inverse"]
            obj.matrix_basis = state["matrix_basis"]
        if temp_mesh.name in bpy.data.meshes and temp_mesh.users == 0:
            bpy.data.meshes.remove(temp_mesh)


def write_portable_blend(path, objects, extra_datablocks=None):
    ensure_directory(Path(path).parent)
    objects = _unique_mesh_objects(objects)
    if not objects and not extra_datablocks:
        return False
    pack_images_for_objects(objects)
    scene = None
    collection = None
    hidden_states = []
    write_states = []
    material_names = {}
    try:
        write_states = _prepare_preset_write_objects(objects)
        scene, collection = _create_preset_blend_scene(objects)
        extra = set(extra_datablocks or [])
        extra.add(collection)
        # Blender 5.2 crashes inside libraries.write when a Scene is included.
        # The packing pass below recreates the same named scene and collection link.
        if bpy.app.version < (5, 2, 0):
            extra.add(scene)
        datablocks = decal_datablocks_for_write(objects, extra_datablocks=extra)
        if not datablocks:
            return False
        materials = {slot.material for obj in objects for slot in obj.material_slots if slot.material is not None}
        for material in sorted(materials, key=lambda material: material.name):
            if material.is_editable and "." in material.name:
                material_names[material] = material.name
                material.name = unique_decal_name(bpy.data.materials, material.name, owner=material)
        hidden_states = _set_objects_hidden_for_write(objects, hidden=False)
        bpy.data.libraries.write(str(path), datablocks, fake_user=True, compress=True)
    finally:
        for material, name in material_names.items():
            material.name = name
        _restore_object_hidden_states(hidden_states)
        if scene is not None and scene.name in bpy.data.scenes:
            bpy.data.scenes.remove(scene)
        if collection is not None and collection.name in bpy.data.collections:
            bpy.data.collections.remove(collection)
        _restore_preset_write_objects(write_states)
    return pack_blend_images(path)


def pack_blend_images(path):
    blender_path = bpy.app.binary_path
    if not blender_path:
        return False
    path = Path(path)
    if not path.exists():
        return False
    script = (
        "import bpy\n"
        f"scene = bpy.data.scenes.get({PRESET_BLEND_SCENE_NAME!r}) or bpy.context.scene\n"
        f"collection = bpy.data.collections.get({PRESET_BLEND_COLLECTION_NAME!r})\n"
        "if scene is not None and collection is not None and scene.collection.children.get(collection.name) is None:\n"
        "    scene.collection.children.link(collection)\n"
        f"if scene is not None: scene.name = {PRESET_BLEND_SCENE_NAME!r}\n"
        "bpy.ops.file.pack_all()\n"
        "bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath)\n"
    )
    try:
        result = subprocess.run(
            [blender_path, "--background", "--factory-startup", str(path), "--python-expr", script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except Exception:
        return False
    return result.returncode == 0


def _render_script_text(preview_size=PREVIEW_SIZE, render_engine="EEVEE"):
    preview_size = max(PREVIEW_SIZE, min(1024, int(preview_size)))
    render_engine = "CYCLES" if str(render_engine).upper() == "CYCLES" else "EEVEE"
    return r'''
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1:]
blend_path, object_name, output_path = args[:3]
image_relink_path = args[3] if len(args) > 3 else ""
requested_engine = "__RENDER_ENGINE__"
blend_dir = Path(blend_path).resolve().parent
with bpy.data.libraries.load(blend_path) as (data_from, data_to):
    data_to.objects = [object_name] if object_name in data_from.objects else []
if not data_to.objects:
    raise SystemExit(f"Object not found: {object_name}")
obj = data_to.objects[0]
bpy.context.collection.objects.link(obj)
obj.matrix_world.identity()
bpy.context.view_layer.objects.active = obj
obj.select_set(True)
image_relinks = {}
if image_relink_path and Path(image_relink_path).exists():
    image_relinks = json.loads(Path(image_relink_path).read_text(encoding="utf-8"))
for image in bpy.data.images:
    if image.packed_file or image.source != "FILE":
        continue
    relink_path = image_relinks.get(image.name_full) or image_relinks.get(image.name)
    filepath = getattr(image, "filepath", "") or getattr(image, "filepath_raw", "")
    candidate_paths = []
    if relink_path:
        candidate_paths.append(Path(relink_path))
    if not relink_path and filepath:
        try:
            candidate_paths.append(Path(bpy.path.abspath(filepath, library=getattr(image, "library", None))))
        except TypeError:
            candidate_paths.append(Path(bpy.path.abspath(filepath)))
        except Exception:
            candidate_paths.append(Path(filepath))
    if filepath.startswith("//"):
        candidate_paths.append((blend_dir / filepath[2:]).resolve())
    elif filepath and not Path(filepath).is_absolute():
        candidate_paths.append((blend_dir / filepath).resolve())
    relink_path = ""
    for candidate_path in candidate_paths:
        if candidate_path.is_file():
            relink_path = str(candidate_path)
            break
    if not relink_path and filepath and Path(filepath).name:
        for found_path in blend_dir.rglob(Path(filepath).name):
            if found_path.is_file():
                relink_path = str(found_path.resolve())
                break
    if not relink_path:
        continue
    image.filepath = relink_path
    try:
        image.filepath_raw = relink_path
    except Exception:
        pass
    try:
        image.reload()
    except Exception:
        pass
for material in obj.data.materials:
    if material is None:
        continue
    if hasattr(material, "blend_method"):
        material.blend_method = "BLEND"
    if hasattr(material, "surface_render_method"):
        material.surface_render_method = "BLENDED"
    if hasattr(material, "show_transparent_back"):
        material.show_transparent_back = True
def _set_attr_if_exists(owner, attr, value):
    if owner is None or not hasattr(owner, attr):
        return False
    try:
        setattr(owner, attr, value)
    except Exception:
        return False
    return True

def _clamp_int_attr(owner, attr, maximum):
    if owner is None or not hasattr(owner, attr):
        return False
    try:
        current = int(getattr(owner, attr) or maximum)
        setattr(owner, attr, max(1, min(current, int(maximum))))
    except Exception:
        return False
    return True

def _set_enum_if_available(owner, attr, values):
    if owner is None or not hasattr(owner, attr):
        return False
    try:
        enum_items = owner.bl_rna.properties[attr].enum_items
        available = {item.identifier for item in enum_items}
    except Exception:
        return False
    for value in values:
        if value not in available:
            continue
        try:
            setattr(owner, attr, value)
        except Exception:
            continue
        return True
    return False

def _cycles_gpu_device_available():
    try:
        addon = bpy.context.preferences.addons.get("cycles")
        if addon is None:
            return False
        preferences = addon.preferences
        refresh_devices = getattr(preferences, "refresh_devices", None)
        if callable(refresh_devices):
            try:
                refresh_devices()
            except Exception:
                pass
        devices = getattr(preferences, "devices", ())
        for device in devices:
            if getattr(device, "type", "CPU") != "CPU" and bool(getattr(device, "use", False)):
                return True
    except Exception:
        return False
    return False

def configure_preview_render_engine(scene, requested):
    if requested == "CYCLES":
        scene.render.engine = "CYCLES"
        return
    for engine_id in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        try:
            scene.render.engine = engine_id
            return
        except Exception:
            continue
    raise SystemExit("No supported Eevee render engine is available")

def configure_fast_preview_render_scene(scene):
    if scene.render.engine == "CYCLES":
        cycles = getattr(scene, "cycles", None)
        _clamp_int_attr(cycles, "samples", 16)
        _clamp_int_attr(cycles, "preview_samples", 16)
        _set_attr_if_exists(cycles, "use_denoising", True)
        _set_attr_if_exists(cycles, "use_preview_denoising", True)
        _set_attr_if_exists(cycles, "denoising_start_sample", 1)
        _set_attr_if_exists(cycles, "preview_denoising_start_sample", 1)
        _set_attr_if_exists(cycles, "use_adaptive_sampling", True)
        _set_attr_if_exists(cycles, "adaptive_threshold", 0.05)
        _set_attr_if_exists(cycles, "time_limit", 0.0)
        _set_enum_if_available(cycles, "denoising_prefilter", ("FAST", "ACCURATE", "NONE"))
        _set_enum_if_available(cycles, "preview_denoising_prefilter", ("FAST", "ACCURATE", "NONE"))
        _set_enum_if_available(cycles, "denoising_quality", ("BALANCED", "HIGH"))
        _set_enum_if_available(cycles, "preview_denoising_quality", ("BALANCED", "HIGH"))
        if getattr(cycles, "device", "") == "GPU" and not _cycles_gpu_device_available():
            cycles.device = "CPU"
    else:
        eevee = getattr(scene, "eevee", None)
        _clamp_int_attr(eevee, "taa_render_samples", 16)
        _clamp_int_attr(eevee, "taa_samples", 16)
        _set_attr_if_exists(eevee, "use_raytracing", False)
        _set_attr_if_exists(eevee, "use_taa_reprojection", False)
        _set_attr_if_exists(eevee, "use_volumetric_shadows", False)
        _clamp_int_attr(eevee, "volumetric_samples", 16)
        _clamp_int_attr(eevee, "volumetric_shadow_samples", 8)
        _clamp_int_attr(eevee, "shadow_ray_count", 1)
        _clamp_int_attr(eevee, "shadow_step_count", 4)


configure_preview_render_engine(bpy.context.scene, requested_engine)
configure_fast_preview_render_scene(bpy.context.scene)
bpy.context.scene.render.film_transparent = True
camera = bpy.context.scene.camera or bpy.data.objects.get("BAM_Decalit_Preview_Camera")
if camera is None or camera.type != "CAMERA":
    raise SystemExit("Preview scene camera not found: BAM_Decalit_Preview_Camera")
corners = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
center = sum(corners, Vector((0.0, 0.0, 0.0))) / max(len(corners), 1)
camera_rotation = camera.matrix_world.to_3x3()
camera_local = [camera_rotation.inverted() @ (corner - center) for corner in corners]
min_x = min((point.x for point in camera_local), default=-0.5)
max_x = max((point.x for point in camera_local), default=0.5)
min_y = min((point.y for point in camera_local), default=-0.5)
max_y = max((point.y for point in camera_local), default=0.5)
size = max(max_x - min_x, max_y - min_y, 0.001)
preview_height = max(size * 2.5, 3.0)
view_direction = camera.matrix_world.to_quaternion() @ Vector((0.0, 0.0, -1.0))
if view_direction.length <= 1e-8:
    view_direction = Vector((0.0, 0.0, -1.0))
view_direction.normalize()
camera.location = center - view_direction * preview_height
camera.data.type = "ORTHO"
camera.data.ortho_scale = size * 1.12
camera.data.clip_end = max(float(camera.data.clip_end), preview_height * 4.0, 100.0)
bpy.context.scene.camera = camera
bpy.context.scene.render.resolution_x = __PREVIEW_SIZE__
bpy.context.scene.render.resolution_y = __PREVIEW_SIZE__
bpy.context.scene.render.image_settings.file_format = "PNG"
bpy.context.scene.render.image_settings.color_mode = "RGBA"
bpy.context.scene.render.image_settings.color_depth = "16"
output_path = Path(output_path)
try:
    if output_path.exists():
        output_path.unlink()
except OSError:
    pass
bpy.context.scene.render.filepath = str(output_path)
try:
    bpy.context.scene.frame_set(1)
except Exception:
    pass
bpy.ops.render.render(write_still=True)
'''.replace("__PREVIEW_SIZE__", str(preview_size)).replace("__RENDER_ENGINE__", render_engine)


def _prepare_preview_job_files(obj, output_path, tmp_dir):
    ensure_directory(Path(output_path).parent)
    tmp_dir = Path(tmp_dir)
    blend_path = tmp_dir / "source.blend"
    script_path = tmp_dir / "render_preview.py"
    relink_path = tmp_dir / "image_relinks.json"
    bpy.data.libraries.write(str(blend_path), decal_datablocks_for_write([obj]), fake_user=True, compress=False)
    relink_path.write_text(json.dumps(external_image_relink_map_for_objects([obj])), encoding="utf-8")
    return blend_path, script_path, relink_path


def _preview_subprocess_args(blender, script_path, blend_path, obj_name, output_path, relink_path, preview_scene_path=None):
    preview_scene_path = bundled_preview_scene_path() if preview_scene_path is None else Path(preview_scene_path)
    return [
        blender,
        "--background",
        "--factory-startup",
        str(preview_scene_path),
        "--python-exit-code",
        "1",
        "--python",
        str(script_path),
        "--",
        str(blend_path),
        obj_name,
        str(output_path),
        str(relink_path),
    ]


def _preview_log_tail(path, max_chars=8000):
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-max_chars:].strip()


def _print_preview_attempt_failure(engine, returncode, log_path, reason=""):
    detail = reason or f"return code {returncode}"
    print(f"BAM Decalit preview render failed with {engine}: {detail}")
    tail = _preview_log_tail(log_path)
    if tail:
        print(tail)


def _commit_staged_preview(staging_path, output_path, expected_size, *, validated=False):
    staging_path = Path(staging_path)
    output_path = Path(output_path)
    if not validated and not validate_preview_image_file(staging_path, expected_size=expected_size):
        return False
    try:
        if staging_path.resolve() == output_path.resolve():
            return True
    except OSError:
        if staging_path == output_path:
            return True
    try:
        ensure_directory(output_path.parent)
        os.replace(staging_path, output_path)
        return True
    except OSError as exc:
        print(f"BAM Decalit could not install rendered preview: {output_path}: {exc}")
        return False


def render_preview_subprocess(
    obj, output_path, preview_size=PREVIEW_SIZE, render_engine=None, background=DEFAULT_PREVIEW_BACKGROUND,
):
    if obj is None or obj.type != "MESH":
        return False
    ensure_directory(TEMP_PREVIEW_DIR)
    blender = bpy.app.binary_path
    if not blender:
        return False
    output_path = Path(output_path)
    with tempfile.TemporaryDirectory(prefix="bam_decalit_preview_", dir=str(TEMP_PREVIEW_DIR)) as tmp_dir:
        tmp_dir = Path(tmp_dir)
        staging_path = tmp_dir / "rendered_preview.png"
        log_path = tmp_dir / "render_preview.log"
        attempts = preview_render_attempts(render_engine)
        blend_path, script_path, relink_path = _prepare_preview_job_files(obj, output_path, tmp_dir)
        for engine in attempts:
            script_path.write_text(_render_script_text(preview_size, engine), encoding="utf-8")
            try:
                staging_path.unlink(missing_ok=True)
            except OSError:
                pass
            returncode = -1
            reason = ""
            try:
                with log_path.open("a", encoding="utf-8") as log_file:
                    log_file.write(f"\n--- BAM Decalit preview attempt: {engine} ---\n")
                    log_file.flush()
                    result = subprocess.run(
                        _preview_subprocess_args(
                            blender,
                            script_path,
                            blend_path,
                            obj.name,
                            staging_path,
                            relink_path,
                        ),
                        stdout=log_file,
                        stderr=subprocess.STDOUT,
                        text=True,
                        timeout=60,
                        check=False,
                    )
                returncode = result.returncode
            except subprocess.TimeoutExpired:
                reason = "timed out"
            except Exception as exc:
                reason = str(exc)
            if returncode == 0:
                if _commit_staged_preview(staging_path, output_path, preview_size):
                    return True
                reason = "rendered PNG is invalid, not RGBA, or has an unexpected resolution"
            _print_preview_attempt_failure(engine, returncode, log_path, reason=reason)
    return False


def _make_preview_job_temp_dir():
    ensure_directory(TEMP_PREVIEW_DIR)
    for _index in range(32):
        path = TEMP_PREVIEW_DIR / f"bam_decalit_preview_{uuid.uuid4().hex}"
        try:
            path.mkdir(parents=True, exist_ok=False)
            return path
        except FileExistsError:
            pass
    return Path(tempfile.mkdtemp(prefix="bam_decalit_preview_"))


def _start_preview_job_attempt(job):
    global _PREVIEW_WORKER
    attempts = tuple(job.get("attempts") or ("EEVEE",))
    attempt_index = int(job.get("attempt_index", 0))
    engine = attempts[attempt_index]
    job["active_engine"] = engine
    script_path = Path(job["script_path"])
    staging_path = Path(job["staging_path"])
    log_path = Path(job["log_path"])
    script_path.write_text(_render_script_text(job["preview_size"], engine), encoding="utf-8")
    try:
        staging_path.unlink(missing_ok=True)
    except OSError:
        pass
    args = _preview_subprocess_args(
        job["blender"], script_path, job["blend_path"], job["object_name"],
        staging_path, job.get("relink_path", ""),
    )
    job["start_time"] = time.monotonic()
    if job.get("batch"):
        staging_path.with_suffix(".done").unlink(missing_ok=True)
        if _PREVIEW_WORKER is not None:
            process, worker_log = _PREVIEW_WORKER
            try:
                request = [str(script_path), args[args.index("--") + 1:], bool(_PREVIEW_QUEUE)]
                process.stdin.write(json.dumps(request) + "\n")
                process.stdin.flush()
            except (OSError, ValueError):
                _stop_preview_worker()
            else:
                job["process"] = process
                job["log_path"] = worker_log
                return process
        log_path = TEMP_PREVIEW_DIR / f"batch_{uuid.uuid4().hex}.log"
        job["log_path"] = log_path
        separator = args.index("--")
        args[separator:separator] = ["--python", str(Path(__file__).with_name("BAM_preview_worker.py"))]
    with log_path.open("a", encoding="utf-8") as log_file:
        log_file.write(f"\n--- BAM Decalit preview attempt: {engine} ---\n")
        log_file.flush()
        process = subprocess.Popen(
            args,
            stdin=subprocess.PIPE if job.get("batch") else None,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )
    job["process"] = process
    if job.get("batch"):
        _PREVIEW_WORKER = (process, log_path)
    return process


def start_preview_job_for_item(item, output_dir=None, *, batch=False):
    if not _item_has_preview_source(item) or item.saved_collection == BUNDLED_COLLECTION:
        return None
    ensure_directory(TEMP_PREVIEW_DIR)
    output_path = ensure_preview_output_path(item, output_dir)
    ensure_directory(output_path.parent)
    blender = bpy.app.binary_path
    if not blender:
        return None
    preview_size = item_preview_render_size(item)
    item.preview_status = PREVIEW_STATUS_RENDERING
    item.preview_error = ""
    tmp_dir = _make_preview_job_temp_dir()
    attempts = preview_render_attempts()
    try:
        if item.object is not None and item.object.name in bpy.data.objects and item.object.type == "MESH":
            blend_path, script_path, relink_path = _prepare_preview_job_files(item.object, output_path, tmp_dir)
            object_name = item.object.name
        else:
            blend_path = Path(item.saved_path)
            if not blend_path.exists():
                raise FileNotFoundError(str(blend_path))
            object_name = item.saved_object_name
            script_path = tmp_dir / "render_preview.py"
            relink_path = ""
        key = _preview_queue_key(item)
        request_token = _PREVIEW_REQUEST_TOKENS.get(key)
        if not request_token:
            key, request_token = _new_preview_request(item)
        job = {
            "key": key,
            "request_token": request_token,
            "output_path": Path(output_path),
            "staging_path": tmp_dir / "rendered_preview.png",
            "log_path": tmp_dir / "render_preview.log",
            "script_path": script_path,
            "blend_path": blend_path,
            "relink_path": relink_path,
            "object_name": object_name,
            "blender": blender,
            "process": None,
            "tmp_dir": tmp_dir,
            "preview_size": preview_size,
            "batch": batch,
            "attempts": attempts,
            "attempt_index": 0,
            "timeout": PREVIEW_JOB_TIMEOUT_SECONDS,
        }
        _start_preview_job_attempt(job)
    except Exception as exc:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        item.preview_status = PREVIEW_STATUS_FAILED
        item.preview_error = str(exc)
        print(f"BAM Decalit preview job could not start: {exc}")
        return None
    return job


def finish_preview_job(job):
    process = job.get("process")
    if process is None:
        return False
    returncode = process.poll()
    if job.get("batch") and Path(job["staging_path"]).with_suffix(".done").exists():
        returncode = 0
    timed_out = False
    if returncode is None:
        start_time = float(job.get("start_time", 0.0) or 0.0)
        timeout = float(job.get("timeout", PREVIEW_JOB_TIMEOUT_SECONDS) or PREVIEW_JOB_TIMEOUT_SECONDS)
        if not start_time or time.monotonic() - start_time < timeout:
            return None
        timed_out = True
        returncode = _terminate_preview_process(process)
    output_path = Path(job.get("output_path", ""))
    staging_path = Path(job.get("staging_path", output_path))
    preview_size = int(job.get("preview_size", PREVIEW_SIZE))
    active_engine = str(job.get("active_engine") or "EEVEE")
    reason = "timed out" if timed_out else ""
    staging_valid = returncode == 0 and validate_preview_image_file(
        staging_path,
        expected_size=preview_size,
    )
    ok = bool(staging_valid)
    if returncode == 0 and not staging_valid and not reason:
        reason = "rendered PNG is invalid, not RGBA, or has an unexpected resolution"
    attempts = tuple(job.get("attempts") or (active_engine,))
    attempt_index = int(job.get("attempt_index", 0))
    if not ok and job.get("batch"):
        _print_preview_attempt_failure(active_engine, returncode, job["log_path"], reason=reason)
        _stop_preview_worker()
        job["batch"] = False
        job["log_path"] = job["tmp_dir"] / "render_preview.log"
        # Retry a failed worker once in a clean process before switching engines.
        if not timed_out and _preview_request_is_current(job):
            try:
                _start_preview_job_attempt(job)
                return None
            except OSError as exc:
                reason = str(exc)
    if not ok and attempt_index + 1 < len(attempts) and _preview_request_is_current(job):
        _print_preview_attempt_failure(active_engine, returncode, job.get("log_path", ""), reason=reason)
        job["attempt_index"] = attempt_index + 1
        try:
            _start_preview_job_attempt(job)
            return None
        except Exception as exc:
            reason = str(exc)

    item = _item_from_preview_queue_key(job.get("key"))
    current_request = _preview_request_is_current(job)
    if ok and (item is None or not current_request):
        ok = False
        reason = "result is stale or its decal no longer exists"
    if ok:
        ok = _commit_staged_preview(staging_path, output_path, preview_size, validated=True)
        if not ok:
            reason = "rendered image could not replace the current preview"
    if item is not None and current_request:
        clear_display_icon_cache_for_item(item)
    image = None
    if ok:
        image = preview_display_image_for_path(output_path, force_reload=True)
    if item is not None and current_request:
        item.preview_status = PREVIEW_STATUS_READY if ok else PREVIEW_STATUS_FAILED
        if ok:
            item.preview_error = ""
            item.preview_version = TRANSPARENT_PREVIEW_VERSION
            item.preview_size = preview_size
            item.rendered_preview_background = item.preview_background
            if image is not None:
                item.preview_image_name = image.name
            update_saved_decal_manifest_entry_preview(item)
            queue_display_icon_key(display_icon_cache_key(item))
        else:
            item.preview_error = reason or f"{active_engine} returned {returncode}"
        tag_decalit_ui_redraw()
    if not ok:
        _print_preview_attempt_failure(active_engine, returncode, job.get("log_path", ""), reason=reason)
    token = str(job.get("request_token") or "")
    key = job.get("key")
    if token and _PREVIEW_REQUEST_TOKENS.get(key) == token:
        _PREVIEW_REQUEST_TOKENS.pop(key, None)
    _cleanup_preview_job(job)
    return ok


def force_refresh_preview_item(item, start_timer=True):
    if not _item_has_preview_source(item):
        return False
    return bool(queue_preview_regeneration_items([item], start_timer=start_timer))


def force_refresh_preview_items(items, start_timer=True):
    return queue_preview_regeneration_items(items, start_timer=start_timer, keep_current=True)


def render_preview_for_item(context, item, output_dir=TEMP_PREVIEW_DIR):
    if item is None or item.object is None or item.saved_collection == BUNDLED_COLLECTION:
        return False
    output_path = ensure_preview_output_path(item, output_dir)
    preview_size = preview_render_size(context.scene)
    item.preview_status = PREVIEW_STATUS_RENDERING
    item.preview_error = ""
    background = item.preview_background
    try:
        ok = render_preview_subprocess(item.object, output_path, preview_size, background=background)
    except Exception:
        ok = False
    item.preview_status = PREVIEW_STATUS_READY if ok else PREVIEW_STATUS_FAILED
    if ok:
        item.preview_version = TRANSPARENT_PREVIEW_VERSION
        item.preview_size = preview_size
        item.rendered_preview_background = background
        image = preview_display_image_for_path(output_path, force_reload=True)
        if image is not None:
            item.preview_image_name = image.name
        tag_decalit_ui_redraw()
    else:
        item.preview_error = "Preview render attempts failed; see Blender Console"
        tag_decalit_ui_redraw()
    return ok


def save_decal_collection(context, collection_name, render_previews=True):
    if collection_name == BUNDLED_COLLECTION:
        raise ValueError("BAM TEST Logos is read-only")
    paths = collection_paths(collection_name)
    existing_raw_manifest = _read_manifest(paths["manifest"])
    if paths["manifest"].exists() and _manifest_version(existing_raw_manifest) > MANIFEST_VERSION:
        print(
            f"BAM Decalit collection is read-only because its manifest version "
            f"{_manifest_version(existing_raw_manifest)} is newer than supported version "
            f"{MANIFEST_VERSION}: {paths['manifest']}"
        )
        return paths
    ensure_directory(paths["root"])
    ensure_directory(paths["previews"])
    objects = []
    for item in context.scene.bam_decalit_decals:
        obj = item.object
        if obj is None or obj.type != "MESH":
            continue
        if "." in obj.name:
            rename_decal_object(obj, obj.name)
        objects.append(obj)
        item.saved_collection = paths["name"]
        item.saved_path = str(paths["blend"])
        ensure_saved_preview_for_item(context, item, paths["previews"], render_preview=render_previews)
    blend_written = write_portable_blend(paths["blend"], objects)
    if (objects and not blend_written) or not paths["blend"].exists():
        print(f"BAM Decalit collection save stopped because the local blend was not created: {paths['blend']}")
        return paths
    for item in context.scene.bam_decalit_decals:
        if item.object is not None and item.object.type == "MESH":
            item.saved_object_name = item.object.name
    existing_manifest = (
        read_collection_manifest(paths, migrate=True)
        if paths["manifest"].exists()
        else {}
    )
    manifest = manifest_data_for_scene(context.scene, paths["name"])
    manifest = merge_manifest_unknown_fields(existing_manifest, manifest)
    write_manifest(paths["manifest"], manifest)
    cleanup_saved_preset_orphan_files(paths, context.scene.bam_decalit_decals, manifest)
    return paths


def preview_icon_id(item):
    return preview_display_icon_id(item)


class BAM_DECALIT_OT_add_decal(bpy.types.Operator):
    bl_idname = "bam_decalit.add_decal"
    bl_label = "Add Decal to Library"
    bl_description = "Add selected mesh objects to the BAM Decalit list"
    bl_options = {"REGISTER", "UNDO"}

    render_preview: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        if context.scene.bam_decalit_loaded_collection == BUNDLED_COLLECTION:
            cls.poll_message_set("Choose Scene or a user collection to add decals")
            return False
        return True

    def execute(self, context):
        added = add_selected_decals(context, render_previews=self.render_preview)
        if not self.render_preview:
            queue_missing_preview_regeneration(context.scene)
        self.report({"INFO"}, f"Added {added} decal(s)")
        return {"FINISHED"}


class BAM_DECALIT_OT_select_decal(bpy.types.Operator):
    bl_idname = "bam_decalit.select_decal"
    bl_label = "Select Decal"
    bl_description = (
        "Select this decal from the BAM Decalit library. "
        "Right-click to open item actions. Available options: Replace Decal, Rename Decal"
    )
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty(default=0, options={"SKIP_SAVE"})

    @classmethod
    def description(cls, context, properties):
        index = int(getattr(properties, "index", -1))
        decals = getattr(getattr(context, "scene", None), "bam_decalit_decals", None)
        if decals is not None and 0 <= index < len(decals):
            name = getattr(decals[index], "name", "") or "this decal"
            return f"Select {name}. Right-click to open item actions. Available options: Replace Decal, Rename Decal"
        return cls.bl_description

    def execute(self, context):
        select_decal_index(context, self.index)
        return {"FINISHED"}


class BAM_DECALIT_OT_rename_decal(bpy.types.Operator):
    bl_idname = "bam_decalit.rename_decal"
    bl_label = "Rename Decal"
    bl_description = "Rename this decal item in the BAM Decalit library"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty(default=-1, options={"SKIP_SAVE"})
    name: bpy.props.StringProperty(name="Name", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return hasattr(getattr(context, "scene", None), "bam_decalit_decals")

    def _item(self, context):
        decals = getattr(context.scene, "bam_decalit_decals", None)
        if decals is None or self.index < 0 or self.index >= len(decals):
            return None
        item = decals[self.index]
        return item if item.saved_collection != BUNDLED_COLLECTION else None

    def invoke(self, context, _event):
        item = self._item(context)
        if item is None:
            self.report({"WARNING"}, "No decal selected to rename")
            return {"CANCELLED"}
        self.name = item.name
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, _context):
        self.layout.prop(self, "name", text="Name")

    def execute(self, context):
        item = self._item(context)
        if item is None:
            self.report({"WARNING"}, "No decal selected to rename")
            return {"CANCELLED"}
        name = str(self.name or "").strip()
        if not name:
            self.report({"WARNING"}, "Decal name cannot be empty")
            return {"CANCELLED"}
        item.name = name
        return {"FINISHED"}


def editable_decal_for_replace(context):
    preview = getattr(context.scene, "bam_decalit_active_preview", None)
    if preview is not None and preview.name in bpy.data.objects and preview.type == "MESH":
        return preview
    obj = getattr(context, "object", None)
    if obj is not None and obj.type == "MESH":
        return obj
    return None


class BAM_DECALIT_OT_replace_decal(bpy.types.Operator):
    bl_idname = "bam_decalit.replace_decal"
    bl_label = "Replace Decal"
    bl_description = "Replace the current editable BAM Decalit decal with this library decal"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty(default=-1, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        decal = editable_decal_for_replace(context)
        if decal is None:
            return False
        from ..modules.BAM_decal_objects import can_edit_existing_decal

        return can_edit_existing_decal(decal)

    def execute(self, context):
        decals = context.scene.bam_decalit_decals
        if self.index < 0 or self.index >= len(decals):
            self.report({"WARNING"}, "No replacement decal selected")
            return {"CANCELLED"}
        source = ensure_decal_item_source_loaded(context, decals[self.index])
        if source is None:
            self.report({"ERROR"}, "Replacement decal source could not be loaded")
            return {"CANCELLED"}
        decal = editable_decal_for_replace(context)
        from ..modules.BAM_decal_objects import replace_decal_source

        try:
            replace_decal_source(context, decal, source)
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, f"Replaced decal with {source.name}")
        return {"FINISHED"}


class BAM_DECALIT_OT_remove_decal(bpy.types.Operator):
    bl_idname = "bam_decalit.remove_decal"
    bl_label = "Remove Decal"
    bl_description = "Remove this decal from the BAM Decalit list without deleting the mesh object"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty(default=0, options={"SKIP_SAVE"})

    def invoke(self, context, _event):
        decals = context.scene.bam_decalit_decals
        if not 0 <= self.index < len(decals):
            self.report({"WARNING"}, "No decal to remove")
            return {"CANCELLED"}
        item = decals[self.index]
        self._confirmed_item = (context.scene, item.decal_id or item.as_pointer())
        self._confirmed_name = item.name or "Decal"
        return context.window_manager.invoke_props_dialog(
            self, width=360, title="Remove Decal from Library", confirm_text="Remove", cancel_default=True,
        )

    def draw(self, _context):
        self.layout.label(text=getattr(self, "_confirmed_name", "Decal"), translate=False)

    def execute(self, context):
        confirmed = getattr(self, "_confirmed_item", None)
        if confirmed is not None:
            decals = context.scene.bam_decalit_decals
            item = decals[self.index] if 0 <= self.index < len(decals) else None
            if item is None or confirmed != (context.scene, item.decal_id or item.as_pointer()):
                self.report({"WARNING"}, "The decal list changed. Select the decal again.")
                return {"CANCELLED"}
        if not remove_decal_index(context, self.index):
            self.report({"WARNING"}, "No decal to remove")
            return {"CANCELLED"}
        self.report({"INFO"}, "Removed decal from list")
        return {"FINISHED"}


class BAM_DECALIT_OT_next_decal(bpy.types.Operator):
    bl_idname = "bam_decalit.next_decal"
    bl_label = "Next Decal"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        select_next_decal(context)
        return {"FINISHED"}


class BAM_DECALIT_OT_previous_decal(bpy.types.Operator):
    bl_idname = "bam_decalit.previous_decal"
    bl_label = "Previous Decal"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        select_previous_decal(context)
        return {"FINISHED"}


class BAM_DECALIT_OT_render_decal_preview(bpy.types.Operator):
    bl_idname = "bam_decalit.render_decal_preview"
    bl_label = "Render Decal Preview"
    bl_options = {"REGISTER"}

    index: bpy.props.IntProperty(default=-1, options={"SKIP_SAVE"})

    def execute(self, context):
        item = active_decal_item(context.scene)
        if self.index >= 0 and self.index < len(context.scene.bam_decalit_decals):
            item = context.scene.bam_decalit_decals[self.index]
        if item is None:
            self.report({"WARNING"}, "No decal selected")
            return {"CANCELLED"}
        ok = render_preview_for_item(context, item)
        return {"FINISHED"} if ok else {"CANCELLED"}


class BAM_DECALIT_OT_refresh_decal_preview(bpy.types.Operator):
    bl_idname = "bam_decalit.refresh_decal_preview"
    bl_label = "Update Preview"
    bl_description = (
        "Force update the selected decal preview. "
        "Hold Shift while clicking to rerender every decal in the active preset"
    )
    bl_options = {"REGISTER"}

    index: bpy.props.IntProperty(default=-1, options={"SKIP_SAVE"})
    refresh_all: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})

    def invoke(self, context, event):
        self.refresh_all = bool(getattr(event, "shift", False))
        return self.execute(context)

    def execute(self, context):
        decals = context.scene.bam_decalit_decals
        if not decals:
            self.report({"WARNING"}, "No decals to refresh")
            return {"CANCELLED"}
        if self.refresh_all:
            items = list(decals)
        else:
            index = int(self.index)
            if index < 0:
                index = int(getattr(context.scene, "bam_decalit_decal_index", 0))
            if index < 0 or index >= len(decals):
                self.report({"WARNING"}, "No selected decal to update")
                return {"CANCELLED"}
            items = [decals[index]]
        queued = force_refresh_preview_items(items)
        if not queued:
            self.report({"WARNING"}, "Preview update could not be queued")
            return {"CANCELLED"}
        self.report({"INFO"}, f"Preview update queued: {queued}")
        return {"FINISHED"}


class BAM_DECALIT_OT_set_preview_background(bpy.types.Operator):
    bl_idname = "bam_decalit.set_preview_background"
    bl_label = "Set Preview Background"
    bl_description = (
        "Change this decal's preview background. "
        "Hold Shift while choosing to apply it to every decal in the current collection"
    )

    index: bpy.props.IntProperty(default=-1, options={"SKIP_SAVE"})
    decal_id: bpy.props.StringProperty(options={"SKIP_SAVE"})
    apply_all: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})
    background: bpy.props.EnumProperty(
        items=PREVIEW_BACKGROUND_ITEMS, default=DEFAULT_PREVIEW_BACKGROUND, options={"SKIP_SAVE"},
    )

    def invoke(self, context, event):
        self.apply_all = event.shift
        return self.execute(context)

    def execute(self, context):
        decals = context.scene.bam_decalit_decals
        if not decals:
            return {"CANCELLED"}
        if self.apply_all:
            items = list(decals)
        else:
            if not 0 <= self.index < len(decals):
                return {"CANCELLED"}
            item = decals[self.index]
            if self.decal_id and item.decal_id != self.decal_id:
                return {"CANCELLED"}
            items = [item]

        changed = []
        rerender = []
        for item in items:
            if item.preview_background != self.background:
                changed.append(item)
            item.preview_background = self.background
            if item.preview_version >= TRANSPARENT_PREVIEW_VERSION:
                key = display_icon_cache_key(item)
                if key[0] != "missing":
                    item.rendered_preview_background = self.background
                    queue_display_icon_key(key, priority=not self.apply_all)
                    continue
            if item.preview_status in {PREVIEW_STATUS_QUEUED, PREVIEW_STATUS_RENDERING}:
                continue
            if item.preview_status == PREVIEW_STATUS_READY and item.rendered_preview_background == self.background:
                continue
            if _item_has_preview_source(item):
                rerender.append(item)
        _save_preview_background_choices(changed)
        if rerender:
            queue_preview_regeneration_items(rerender, keep_current=True)
        tag_decalit_ui_redraw()
        return {"FINISHED"}


class BAM_DECALIT_OT_save_decals(bpy.types.Operator):
    bl_idname = "bam_decalit.save_decals"
    bl_label = "Save Decals"
    bl_description = "Save Decals data to file"
    bl_options = {"REGISTER"}

    collection_name: bpy.props.StringProperty(name="Collection Name", default="Decal Collection")

    def invoke(self, context, _event):
        selected = getattr(context.scene, "bam_decalit_saved_collection", SAVED_COLLECTION_SCENE)
        if selected and selected not in {SAVED_COLLECTION_SCENE, BUNDLED_COLLECTION}:
            self.collection_name = selected
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        if not context.scene.bam_decalit_decals:
            self.report({"WARNING"}, "No decals to save")
            return {"CANCELLED"}
        if self.collection_name == BUNDLED_COLLECTION:
            self.report({"WARNING"}, "Choose a name for the user collection")
            return {"CANCELLED"}
        ensure_decal_sources_loaded_for_save(context)
        paths = save_decal_collection(context, self.collection_name)
        if hasattr(context.scene, "bam_decalit_saved_collection"):
            context.scene.bam_decalit_saved_collection = paths["name"]
        self.report({"INFO"}, f"Saved decals: {self.collection_name}")
        return {"FINISHED"}


class BAM_DECALIT_OT_create_decal_collection(bpy.types.Operator):
    bl_idname = "bam_decalit.create_decal_collection"
    bl_label = "Create Decal Preset"
    bl_description = "Create an empty decal preset. Hold Shift while clicking to create it from the current decal list"
    bl_options = {"REGISTER"}

    collection_name: bpy.props.StringProperty(name="Collection Name", default="Decal Collection")
    include_current_decals: bpy.props.BoolProperty(
        name="Include Current Decals",
        default=False,
        options={"SKIP_SAVE"},
    )

    def invoke(self, context, event):
        self.include_current_decals = bool(getattr(event, "shift", False))
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        if self.collection_name == BUNDLED_COLLECTION:
            self.report({"WARNING"}, "Choose a name for the user collection")
            return {"CANCELLED"}
        if self.include_current_decals and context.scene.bam_decalit_decals:
            ensure_decal_sources_loaded_for_save(context)
            paths = save_decal_collection(context, self.collection_name, render_previews=True)
        else:
            paths = create_empty_decal_collection(self.collection_name)
        if hasattr(context.scene, "bam_decalit_saved_collection"):
            context.scene.bam_decalit_saved_collection = paths["name"]
        self.report({"INFO"}, f"Created decal preset: {paths['name']}")
        return {"FINISHED"}


class BAM_DECALIT_OT_delete_decal_collection(bpy.types.Operator):
    bl_idname = "bam_decalit.delete_decal_collection"
    bl_label = "Delete Decal Preset"
    bl_description = "Delete the selected saved decal preset collection"
    bl_options = {"REGISTER"}

    collection_name: bpy.props.StringProperty(name="Collection Name", default="", options={"SKIP_SAVE"})

    def _collection_name(self, context):
        return self.collection_name or getattr(context.scene, "bam_decalit_saved_collection", SAVED_COLLECTION_SCENE)

    def invoke(self, context, event):
        if self._collection_name(context) in {SAVED_COLLECTION_SCENE, BUNDLED_COLLECTION}:
            return {"CANCELLED"}
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        collection_name = self._collection_name(context)
        if not delete_decal_collection(collection_name):
            self.report({"WARNING"}, "No saved decal preset selected")
            return {"CANCELLED"}
        if hasattr(context.scene, "bam_decalit_saved_collection"):
            context.scene.bam_decalit_saved_collection = first_saved_collection_identifier()
        self.report({"INFO"}, f"Deleted decal preset: {collection_name}")
        return {"FINISHED"}


class BAM_DECALIT_OT_open_decal_collection_folder(bpy.types.Operator):
    bl_idname = "bam_decalit.open_decal_collection_folder"
    bl_label = "Go To Preset Folder"
    bl_description = "Open the active decal preset folder in the file browser"
    bl_options = {"REGISTER"}

    def execute(self, context):
        collection_name = getattr(context.scene, "bam_decalit_saved_collection", SAVED_COLLECTION_SCENE)
        folder_path = decal_collection_folder_path(collection_name)
        if collection_name != BUNDLED_COLLECTION:
            ensure_directory(folder_path)
        try:
            bpy.ops.wm.path_open(filepath=str(folder_path))
        except Exception as exc:
            self.report({"WARNING"}, f"Could not open preset folder: {exc}")
            return {"CANCELLED"}
        return {"FINISHED"}


def _reset_preview_jobs():
    global _PREVIEW_ACTIVE_JOB, _PREVIEW_TIMER_RUNNING
    if _PREVIEW_ACTIVE_JOB is not None:
        _cleanup_preview_job(_PREVIEW_ACTIVE_JOB, terminate=True)
        _PREVIEW_ACTIVE_JOB = None
    _stop_preview_worker()
    _PREVIEW_TIMER_RUNNING = False
    _PREVIEW_QUEUE.clear()
    _PREVIEW_QUEUE_KEYS.clear()
    _PREVIEW_FORCE_KEYS.clear()
    _PREVIEW_REQUEST_TOKENS.clear()


@persistent
def _load_post_queue_missing_previews(_dummy):
    _reset_preview_jobs()
    reset_display_icon_runtime_cache()
    remove_legacy_preview_background_image()
    update_bundled_library_visibility()
    for scene in getattr(bpy.data, "scenes", ()):
        ensure_preview_identities_for_scene(scene)
    queue_missing_previews_for_all_scenes()
    queue_display_icons_for_all_scenes()


classes = (
    BAMDecalitLibraryItem,
    BAM_DECALIT_OT_add_decal,
    BAM_DECALIT_OT_select_decal,
    BAM_DECALIT_OT_rename_decal,
    BAM_DECALIT_OT_replace_decal,
    BAM_DECALIT_OT_remove_decal,
    BAM_DECALIT_OT_next_decal,
    BAM_DECALIT_OT_previous_decal,
    BAM_DECALIT_OT_render_decal_preview,
    BAM_DECALIT_OT_refresh_decal_preview,
    BAM_DECALIT_OT_set_preview_background,
    BAM_DECALIT_OT_save_decals,
    BAM_DECALIT_OT_create_decal_collection,
    BAM_DECALIT_OT_delete_decal_collection,
    BAM_DECALIT_OT_open_decal_collection_folder,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.bam_decalit_decals = bpy.props.CollectionProperty(type=BAMDecalitLibraryItem)
    bpy.types.Scene.bam_decalit_selection_anchor = bpy.props.IntProperty(default=-1, options={"SKIP_SAVE", "HIDDEN"})
    bpy.types.Scene.bam_decalit_scene_decals = bpy.props.CollectionProperty(type=BAMDecalitLibraryItem)
    bpy.types.Scene.bam_decalit_decal_index = bpy.props.IntProperty(
        name="Decal",
        default=0,
        min=0,
        update=_on_decal_index_update,
    )
    bpy.types.Scene.bam_decalit_scene_decal_index = bpy.props.IntProperty(
        name="Scene Decal",
        default=0,
        min=0,
    )
    bpy.types.Scene.bam_decalit_loaded_collection = bpy.props.StringProperty(
        name="Loaded Decal Preset",
        default=SAVED_COLLECTION_SCENE,
    )
    bpy.types.Scene.bam_decalit_saved_collection = bpy.props.EnumProperty(
        name="Preset",
        description="Saved decal preset collection",
        items=saved_collection_enum_items,
        update=_on_saved_collection_update,
    )
    try:
        cleanup_temp_previews_if_unsaved(bpy.context.scene)
        remove_legacy_preview_background_image()
    except Exception:
        pass
    if _load_post_queue_missing_previews not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_load_post_queue_missing_previews)
    try:
        if not bpy.app.timers.is_registered(_deferred_queue_missing_previews):
            bpy.app.timers.register(_deferred_queue_missing_previews, first_interval=0.2)
    except Exception:
        pass


def unregister():
    global _DISPLAY_ICON_TIMER_RUNNING
    if _load_post_queue_missing_previews in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_load_post_queue_missing_previews)
    try:
        if bpy.app.timers.is_registered(_render_preview_queue_step):
            bpy.app.timers.unregister(_render_preview_queue_step)
        if bpy.app.timers.is_registered(_deferred_queue_missing_previews):
            bpy.app.timers.unregister(_deferred_queue_missing_previews)
        if bpy.app.timers.is_registered(_build_display_icon_queue_step):
            bpy.app.timers.unregister(_build_display_icon_queue_step)
    except Exception:
        pass
    _reset_preview_jobs()
    _DISPLAY_ICON_TIMER_RUNNING = False
    _DISPLAY_ICON_CACHE.clear()
    _DISPLAY_ICON_QUEUE.clear()
    _DISPLAY_ICON_QUEUE_KEYS.clear()
    reset_display_preview_collection()
    remove_legacy_preview_background_image()
    for prop_name in (
        "bam_decalit_saved_collection",
        "bam_decalit_loaded_collection",
        "bam_decalit_scene_decal_index",
        "bam_decalit_decal_index",
        "bam_decalit_selection_anchor",
        "bam_decalit_scene_decals",
        "bam_decalit_decals",
    ):
        if hasattr(bpy.types.Scene, prop_name):
            delattr(bpy.types.Scene, prop_name)
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
