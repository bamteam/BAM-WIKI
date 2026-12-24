import os
import re

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None


_cached_manifest_version = None


def get_bam_manifest_path():
    return os.path.join(os.path.dirname(__file__), "blender_manifest.toml")


def read_bam_manifest_version(manifest_path=None):
    manifest_path = manifest_path or get_bam_manifest_path()
    if not os.path.exists(manifest_path):
        return ""

    if tomllib is not None:
        try:
            with open(manifest_path, "rb") as manifest_file:
                return str(tomllib.load(manifest_file).get("version", "")).strip()
        except Exception:
            pass

    try:
        with open(manifest_path, "r", encoding="utf-8") as manifest_file:
            manifest_source = manifest_file.read()
    except Exception:
        return ""

    match = re.search(r'(?m)^\s*version\s*=\s*["\']([^"\']+)["\']', manifest_source)
    return match.group(1).strip() if match else ""


def get_bam_manifest_version():
    global _cached_manifest_version

    if _cached_manifest_version is None:
        _cached_manifest_version = read_bam_manifest_version()
    return _cached_manifest_version


def get_bam_addon_version_label():
    version = get_bam_manifest_version()
    return f"v{version}" if version else ""


def draw_bam_addon_version_header(layout):
    layout.operator("bam.open_addon_preferences", text="", icon='PREFERENCES', emboss=False)
    version_label = get_bam_addon_version_label()
    if version_label:
        layout.label(text=version_label)
    return version_label
