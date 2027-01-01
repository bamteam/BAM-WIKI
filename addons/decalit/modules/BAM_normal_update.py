"""Explicit scene migration. Only rebind compatible generated node groups."""

from collections import Counter

import bpy

from ..projection import BAM_projection_nodes as nodes
from .BAM_operator_constants import (
    PROP_BAKED, PROP_CARVE_HELPER, PROP_PREVIEW, PROP_SOURCE, PROP_TOPOLOGY_PATCH_HELPER,
)


def _interface(group):
    return tuple(
        (s.identifier, s.in_out, s.socket_type, s.name)
        for s in group.interface.items_tree if s.item_type == "SOCKET"
    )


def _input_state(modifier):
    """Compare actual per-instance values, including attribute-driven sockets."""
    result = {}
    for key, direction, kind, _ in _interface(modifier.node_group):
        if direction != "INPUT" or kind == "NodeSocketGeometry":
            continue
        value = nodes.modifier_socket_value(modifier, key, None)
        typed = nodes._modifier_rna_input(modifier, key)
        if typed is not None:
            result[key] = value, getattr(typed, "type", None), getattr(typed, "attribute_name", None)
        else:
            result[key] = value, modifier.get(key + "_use_attribute"), modifier.get(key + "_attribute_name")
    return result


def _legacy_transfer(group, mix, mask):
    """Recognize the small v1/v2 graph, including its optional math and volume mask."""
    version = group.get("bam_decalit_version")
    if version not in (1, 2) or group.animation_data or group.library:
        return False
    suffix = "_VolumeMask" if mask else ""
    name = f"{nodes.NORMAL_TRANSFER_NODE_GROUP_PREFIX}_{mix.title()}{suffix}"
    if version == 2:
        name += "_v2"
    if group.name != name and not group.name.startswith(name + "."):
        return False
    expected = Counter(("GROUP_INPUT", "GROUP_OUTPUT", "OBJECT_INFO", "INPUT_NORMAL",
                        "SAMPLE_NEAREST_SURFACE", "GeometryNodeSetMeshNormal"))
    if mix not in ("REPLACE", "MIX"):
        expected.update(("INPUT_NORMAL", "VECT_MATH", "VECT_MATH"))
    if mask:
        expected.update(("INPUT_NORMAL", "INPUT_ATTRIBUTE", "MATH", "SWITCH"))
    if Counter(n.type for n in group.nodes) != expected or any(n.mute for n in group.nodes):
        return False
    by_type = {n.type: n for n in group.nodes}
    setter = by_type["GeometryNodeSetMeshNormal"]
    info = by_type["OBJECT_INFO"]
    sample = by_type["SAMPLE_NEAREST_SURFACE"]
    if (setter.mode != "FREE" or setter.domain != ("POINT" if version == 1 else "CORNER")
            or info.transform_space != "RELATIVE" or info.inputs["As Instance"].default_value
            or sample.data_type != "FLOAT_VECTOR"):
        return False
    # Every link must belong to the generated transfer path.
    paths = [
        ("GROUP_INPUT", "Socket_0", "GeometryNodeSetMeshNormal", "Mesh"),
        ("GROUP_INPUT", "Socket_1", "OBJECT_INFO", "Object"),
        ("OBJECT_INFO", "Geometry", "SAMPLE_NEAREST_SURFACE", "Mesh"),
        ("INPUT_NORMAL", "Normal", "SAMPLE_NEAREST_SURFACE", "Value"),
        ("GeometryNodeSetMeshNormal", "Mesh", "GROUP_OUTPUT", "Socket_2"),
    ]
    output = ("SAMPLE_NEAREST_SURFACE", "Value")
    if mix not in ("REPLACE", "MIX"):
        paths.extend([
            ("INPUT_NORMAL", "Normal", mix, "Vector"),
            (*output, mix, "Vector_001"),
            (mix, "Vector", "NORMALIZE", "Vector"),
        ])
        output = ("NORMALIZE", "Vector")
    if mask:
        attr = by_type["INPUT_ATTRIBUTE"]
        compare = by_type["MATH"]
        if (attr.inputs["Name"].default_value != mask or attr.data_type != "FLOAT"
                or compare.operation != "GREATER_THAN" or compare.inputs[1].default_value != 0.5
                or by_type["SWITCH"].input_type != "VECTOR"):
            return False
        paths.extend([
            ("INPUT_ATTRIBUTE", "Attribute", "MATH", "Value"),
            ("MATH", "Value", "SWITCH", "Switch"),
            ("INPUT_NORMAL", "Normal", "SWITCH", "False"),
            (*output, "SWITCH", "True"),
        ])
        output = ("SWITCH", "Output")
    paths.append((*output, "GeometryNodeSetMeshNormal", "Custom Normal"))

    def role(node):
        return node.operation if node.type == "VECT_MATH" else node.type

    return Counter(paths) == Counter(
        (role(link.from_node), link.from_socket.identifier, role(link.to_node), link.to_socket.identifier)
        for link in group.links if not link.is_muted
    )


def _projection_signature(group):
    # Compare against the add-on's own builder once per shared tree, never per draw.
    settings = ("operation", "domain", "mode", "data_type", "input_type", "transform_space", "solver")
    def node_key(node):
        values = tuple(
            (s.identifier, str(getattr(s, "default_value", None)))
            for s in node.inputs if s.enabled and not s.is_linked
        )
        return node.bl_idname, node.mute, tuple(getattr(node, k, None) for k in settings), values
    keys = {node: node_key(node) for node in group.nodes}
    return _interface(group), Counter(keys.values()), Counter(
        (keys[l.from_node], l.from_socket.identifier, keys[l.to_node], l.to_socket.identifier, l.is_muted)
        for l in group.links
    )


def _stock_projection(group, cache):
    if group not in cache:
        contact = nodes._is_contact_projection(group)
        key = ("reference", contact)
        if key not in cache:
            reference = bpy.data.node_groups.new("Decalit projection check", "GeometryNodeTree")
            try:
                nodes._build_target_topology_node_group(reference, contact=contact, guard_folds=False)
                cache[key] = _projection_signature(reference)
            finally:
                bpy.data.node_groups.remove(reference)
        cache[group] = not group.animation_data and _projection_signature(group) == cache[key]
    return cache[group]


def _conversion_settings(decal, projection, mode):
    """Only replace a stock Data Transfer whose settings have an exact GN equivalent."""
    stack = decal.modifiers
    old = stack.get(nodes.DATA_TRANSFER_MODIFIER_NAME)
    target = getattr(old, "object", None)
    mix = nodes.normal_transfer_mix_mode_from_decal(decal)
    mask = nodes.VOLUME_NORMAL_TRANSFER_VERTEX_GROUP if mode == nodes.PROJECTION_MODE_VOLUME else ""
    if (not target or target.type != "MESH" or decal.animation_data
            or decal.get(nodes.BAM_DECAL_TARGET_PROP, target.name) != target.name
            or not nodes.normal_transfer_modifier_matches(decal, target, mask, mix)
            or not old.use_object_transform or old.invert_vertex_group or old.use_max_distance
            or old.use_vert_data or old.use_edge_data or old.use_poly_data or old.use_pin_to_last
            or list(stack).index(old) <= list(stack).index(projection)):
        raise ValueError("custom, animated or incomplete Data Transfer")
    return old, target, mix, mask


def _convert_modifier(decal, projection, old, target, mix, mask):
    stack = decal.modifiers
    index = list(stack).index(old)
    active = stack.active
    was_active = active == old
    # Prepare a replacement before letting the standard backend callback remove the original.
    try:
        new = nodes.ensure_normal_transfer_node_modifier(decal, target, projection, mix, mask)
        if not nodes.normal_transfer_node_modifier_matches(decal, target, mix, mask):
            raise ValueError("unable to prepare Geometry Nodes transfer")
        for prop in ("show_render", "show_viewport", "show_in_editmode", "show_on_cage", "show_expanded"):
            setattr(new, prop, getattr(old, prop))
        stack.move(list(stack).index(new), index)
        stack.active = new if was_active else active
        decal.bam_decalit_normal_transfer_backend = nodes.NORMAL_TRANSFER_BACKEND_GEOMETRY_NODES
    except (RuntimeError, TypeError, ValueError):
        if stack.get(nodes.DATA_TRANSFER_MODIFIER_NAME):
            nodes.remove_normal_transfer_node_modifier(decal)
            stack.active = active
        raise


def _upgrade(decal, cache, include_modifiers):
    convert = nodes.normal_transfer_backend_from_decal(decal) == nodes.NORMAL_TRANSFER_BACKEND_MODIFIER
    if convert and not include_modifiers:
        return "modifier"
    projection = decal.modifiers.get(nodes.MODIFIER_NAME)
    transfer = decal.modifiers.get(nodes.NORMAL_TRANSFER_NODE_MODIFIER_NAME)
    if (not decal.is_editable or decal.library or decal.override_library or len(decal.users_scene) != 1
            or not projection or projection.type != "NODES" or not projection.node_group
            or (convert and transfer)
            or (not convert and (decal.modifiers.get(nodes.DATA_TRANSFER_MODIFIER_NAME)
                                 or not transfer or transfer.type != "NODES" or not transfer.node_group))):
        raise ValueError("shared, read-only or incomplete decal")
    old, previous = getattr(transfer, "node_group", None), projection.node_group
    mode = nodes.projection_mode_from_decal(decal)
    contact = mode == nodes.PROJECTION_MODE_TARGET and not nodes._current_contact_projection(previous)
    legacy = not convert and old.get("bam_decalit_version") != nodes.NORMAL_TRANSFER_NODE_GROUP_VERSION
    if not convert and not legacy and not contact:
        return "current"
    if (not nodes._matches_projection_group(previous, mode)
            or previous.get("bam_decalit_mode") != mode):
        raise ValueError("unrecognized modifier settings")
    if not nodes.modifier_socket_value(projection, nodes.SOCKET_TARGET, None):
        raise ValueError("missing target")
    if convert:
        settings = _conversion_settings(decal, projection, mode)
    else:
        mix = old.get("bam_decalit_normal_transfer_mix_mode")
        mask = old.get("bam_decalit_normal_transfer_vertex_group", "")
        if (mix not in nodes.NORMAL_TRANSFER_MIX_MODE_IDENTIFIERS
                or mask != (nodes.VOLUME_NORMAL_TRANSFER_VERTEX_GROUP if mode == nodes.PROJECTION_MODE_VOLUME else "")):
            raise ValueError("unrecognized normal settings")
        target_key = nodes._node_group_input_identifier(old, "Target")
        target = nodes.modifier_socket_value(transfer, target_key, None) if target_key else None
        if getattr(target, "type", None) != "MESH":
            raise ValueError("missing normal target")
    if legacy:
        if old not in cache:
            cache[old] = _legacy_transfer(old, mix, mask)
        if not cache[old]:
            raise ValueError("custom or unsupported normal group")
    if contact and (previous.library or previous.get("bam_decalit_version") != nodes.NODE_GROUP_VERSION
                    or not _stock_projection(previous, cache)):
        raise ValueError("custom or unsupported projection group")

    changes = []
    if contact:
        changes.append((projection, previous, nodes._ensure_contact_projection()))
    if legacy:
        changes.append((transfer, old, nodes.ensure_normal_transfer_node_group(mix, mask)))
    if any(_interface(before) != _interface(after) for _, before, after in changes):
        raise ValueError("incompatible modifier inputs")
    # Do not invoke placement sync: it can change offsets, transforms and modifier order.
    original = [_input_state(mod) for mod, _, _ in changes]
    try:
        for mod, _, after in changes:
            mod.node_group = after
        if [_input_state(mod) for mod, _, _ in changes] != original:
            raise ValueError("modifier inputs changed")
        if convert:
            _convert_modifier(decal, projection, *settings)
    except (RuntimeError, ValueError, TypeError):
        for mod, before, _ in reversed(changes):
            mod.node_group = before
        raise
    decal.update_tag()
    return "updated"


def update_scene_decal_normals(scene, *, include_modifiers=False):
    counts = Counter()
    cache = {}
    for obj in scene.objects:
        if (obj.type != "MESH" or obj.get(PROP_SOURCE) is None
                or any(obj.get(key) for key in (PROP_PREVIEW, PROP_BAKED, PROP_TOPOLOGY_PATCH_HELPER, PROP_CARVE_HELPER))):
            continue
        try:
            counts[_upgrade(obj, cache, include_modifiers)] += 1
        except (KeyError, RuntimeError, TypeError, ValueError) as exc:
            counts["skipped"] += 1
            print(f"BAM Decalit skipped {obj.name}: {exc}")
    return counts
