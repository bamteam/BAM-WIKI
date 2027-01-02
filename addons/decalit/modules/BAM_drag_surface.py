"""Bounded, temporary clipping for plain rectangular Target Topology decals."""

import numpy as np

from ..projection import BAM_projection_nodes as nodes
from . import BAM_topology as topology
from .BAM_operator_constants import (
    PROP_ATLAS_PIVOT, PROP_CARVE_CUTTER, PROP_HEIGHT, PROP_PREVIEW, PROP_TOPOLOGY_PATCH_HELPER, PROP_WIDTH,
)

# Larger jobs use the target-local GN raycaster. Check the evaluated mesh
# before requesting any triangle data, including on the first mouse event.
_MAX_FACES = 16_000
_MAX_CANDIDATES = 3_500


def _plain_rectangle(mesh, width, height):
    if (width < .001 or height < .001 or len(mesh.polygons) != 1 or len(mesh.vertices) != 4
            or len(mesh.loops) != 4 or len(mesh.materials) > 1 or mesh.shape_keys):
        return False
    layer = mesh.uv_layers.active
    if layer is None or layer.name != "UVMap" or mesh.polygons[0].normal.z < .99999:
        return False
    for loop in mesh.loops:
        x, y, z = mesh.vertices[loop.vertex_index].co
        u, v = layer.data[loop.index].uv
        if (abs(z) > 1e-6 or abs(abs(x / width) - .5) > 1e-6 or abs(abs(y / height) - .5) > 1e-6
                or abs(u - x / width - .5) > 1e-6 or abs(v - y / height - .5) > 1e-6):
            return False
    return True


def _intersect(a, b, axis, limit):
    fraction = (limit - a[:, axis]) / (b[:, axis] - a[:, axis])
    result = a + (b - a) * fraction[:, None]
    result[:, axis] = limit
    return result


def _clip_triangles(tri, width, height, cage):
    """Clip only straddling triangles, preserving their winding at each wall."""
    facing = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])[:, 2] > 0.
    tri = tri[facing]
    for axis, limit, sign in (
        (0, -width * .5, 1), (0, width * .5, -1),
        (1, -height * .5, 1), (1, height * .5, -1),
        (2, -max(cage * 2., .001), 1), (2, 1e-5, -1),
    ):
        inside = (tri[:, :, axis] - limit) * sign >= 0.
        count = inside.sum(axis=1)
        edge = (count > 0) & (count < 3)
        if not np.any(edge):
            tri = tri[count == 3]
            continue
        # A is the only vertex on one side. Keep AXY or the quad XBCY.
        keep_quad = count[edge] == 2
        first = (inside[edge] != keep_quad[:, None]).argmax(axis=1)
        row = np.arange(len(first))
        cut = tri[edge]
        a, b, c = cut[row, first], cut[row, (first + 1) % 3], cut[row, (first + 2) % 3]
        x, y = _intersect(a, b, axis, limit), _intersect(a, c, axis, limit)
        tri = np.concatenate((
            tri[count == 3],
            np.stack((a[~keep_quad], x[~keep_quad], y[~keep_quad]), axis=1),
            np.stack((x[keep_quad], b[keep_quad], c[keep_quad]), axis=1),
            np.stack((x[keep_quad], c[keep_quad], y[keep_quad]), axis=1),
        ))
    return tri


def _write_preview(mesh, tri, width, height):
    # Give coincident corners the same offset direction, even on a crease.
    flat = tri.reshape(-1, 3)
    if not len(flat) or not np.isfinite(flat).all():
        return False
    keys = np.rint(flat * 1e6).astype(np.int64).view('V24').ravel()
    _, indices, remap = np.unique(keys, return_index=True, return_inverse=True)
    coords = flat[indices]
    faces = remap.reshape(-1, 3)
    a, b, c = coords[faces.T]
    normals = np.cross(b - a, c - a)
    lengths = np.linalg.norm(normals, axis=1)
    good = (lengths > 1e-14) & (normals[:, 2] > 0.)
    if not good.any():
        return False
    if not good.all():
        used, compact = np.unique(faces[good], return_inverse=True)
        coords = coords[used]
        faces = compact.reshape(-1, 3)
        normals, lengths = normals[good], lengths[good]
    loops = faces.ravel().astype(np.int32)
    corners = np.repeat(normals / lengths[:, None], 3, axis=0)
    offset = np.column_stack([np.bincount(loops, corners[:, i], minlength=len(coords)) for i in range(3)])
    offset /= np.maximum(np.linalg.norm(offset, axis=1)[:, None], 1e-12)
    uv = coords[loops, :2] / np.array([width, height], dtype=np.float32) + .5

    # Only the owned, single-user patch is changed. Its material stays in
    # place. The full topology and Surface UV builder takes over on release.
    mesh.clear_geometry()
    mesh.vertices.add(len(coords))
    mesh.vertices.foreach_set("co", coords.ravel())
    mesh.loops.add(len(loops))
    mesh.loops.foreach_set("vertex_index", loops)
    mesh.polygons.add(len(faces))
    mesh.polygons.foreach_set("loop_start", np.arange(0, len(loops), 3, dtype=np.int32))
    mesh.update(calc_edges=True)
    layer = mesh.uv_layers.new(name="UVMap", do_init=False)
    layer.data.foreach_set("uv", uv.ravel())
    attr = mesh.attributes.new(nodes.OFFSET_VECTOR_ATTRIBUTE, "FLOAT_VECTOR", "POINT")
    attr.data.foreach_set("vector", offset.astype(np.float32).ravel())
    contact = mesh.attributes.new(nodes.CONTACT_POSITION_ATTRIBUTE, "FLOAT_VECTOR", "POINT")
    contact.data.foreach_set("vector", coords.ravel())
    mesh.update()
    return True


def preview_surface(context, decal, target, cage, offset):
    """Return the active projection modifier, or None to keep using fast rays."""
    if (decal.get(PROP_ATLAS_PIVOT) is not None or decal.get(PROP_CARVE_CUTTER)
            or decal.get(nodes.BAM_DECAL_FLIP_X_PROP) or decal.get(nodes.BAM_DECAL_FLIP_Y_PROP)
            or len(decal.data.polygons) != 1 or not nodes.can_use_local_raycast(decal, target)
            or nodes.normal_transfer_backend_from_decal(decal) != nodes.NORMAL_TRANSFER_BACKEND_GEOMETRY_NODES):
        return None
    graph = context.view_layer.depsgraph
    surface = target.evaluated_get(graph)
    mesh = surface.data
    if (not 128 <= len(mesh.polygons) <= _MAX_FACES or len(mesh.loops) > 4 * _MAX_FACES
            or len(mesh.vertices) > 4 * _MAX_FACES or not nodes.uniform_target_metric(surface.matrix_world)):
        return None
    width, height = float(decal.get(PROP_WIDTH, 0)), float(decal.get(PROP_HEIGHT, 0))
    if not _plain_rectangle(decal.data, width, height):
        return None
    patch = topology._topology_patch_object(decal)
    if patch is not None and (
        not patch.get(PROP_TOPOLOGY_PATCH_HELPER) or patch.parent != decal or patch.data.users != 1
        or not patch.data.is_editable or patch.data.is_editmode or patch.data.shape_keys or patch.modifiers
        or tuple(patch.data.materials) != tuple(decal.data.materials)
    ):
        return None
    mod = decal.modifiers[0] if decal.modifiers else None
    if mod and len(decal.modifiers) == 1 and mod.name == nodes.NORMAL_TRANSFER_NODE_MODIFIER_NAME:
        # initialize_decal_settings can install the normal transfer first.
        mod = None
    if mod and (mod.name != nodes.MODIFIER_NAME or mod.type != "NODES"):
        return None
    init = mod is None or nodes._is_drag_preview(mod.node_group)
    if init:
        if not decal.get(PROP_PREVIEW):
            return None
    elif (patch is None or not (nodes.is_patch_preview(mod.node_group)
                                or nodes._matches_projection_group(mod.node_group, nodes.PROJECTION_MODE_TARGET))
          or mod.node_group.get("bam_decalit_mode") != nodes.PROJECTION_MODE_TARGET
          or mod.node_group.get("bam_decalit_version") != nodes.NODE_GROUP_VERSION
          or nodes.modifier_socket_value(mod, nodes.SOCKET_TARGET, None) != patch
          or any(nodes.modifier_socket_value(mod, socket, False) for socket in
                 (nodes.SOCKET_CARVE_CUTTER, nodes.SOCKET_FLIP_X, nodes.SOCKET_FLIP_Y))):
        return None

    cache = topology._target_topology_cache(target, graph, use_loop_triangles=True)
    bounds = topology._decal_prism_target_bounds(surface.matrix_world.inverted_safe() @ decal.matrix_world,
                                                width, height, cage)
    selected = topology._candidate_topology_polygon_indices(cache, *bounds)
    # A budget proportional to the surface avoids rebuilding most of a
    # small object for a very large decal.
    if not selected or len(selected) > min(_MAX_CANDIDATES, 300 + len(mesh.polygons) // 2):
        return None
    indices = cache["polygons"].indices.reshape(-1, 3)[selected]
    points = cache["vertices"].coords[indices]
    matrix = np.asarray(decal.matrix_world.inverted_safe() @ surface.matrix_world, dtype=np.float32)
    local = points @ matrix[:3, :3].T + matrix[:3, 3]
    triangles = _clip_triangles(local, width, height, cage)
    if not len(triangles):
        return None
    if patch is None:
        patch = topology.ensure_decal_topology_patch_object(context, decal)
        for material in decal.data.materials:
            patch.data.materials.append(material)
    if not _write_preview(patch.data, triangles, width, height):
        return None
    if init:
        mod = nodes.bind_patch_preview(decal, patch)
    for socket, value in ((nodes.SOCKET_CAGE, cage), (nodes.SOCKET_OFFSET, nodes.effective_projection_offset(decal, offset))):
        if not nodes._modifier_socket_float_matches(mod, socket, value):
            nodes.set_modifier_socket_value(mod, socket, value)
    nodes.sync_projection_move_sockets(mod, decal, nodes.PROJECTION_MODE_TARGET)
    nodes.ensure_normal_transfer_node_modifier(
        decal, target, mod, nodes.normal_transfer_mix_mode_from_decal(decal), local_preview=True,
    )
    return mod
