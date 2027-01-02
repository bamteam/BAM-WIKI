import bpy

from .BAM_volume_projection_nodes import build_volume_projection_node_group


NODE_GROUP_NAME = "BAM_Decalit_Project_To_Surface"
FAST_NODE_GROUP_NAME = NODE_GROUP_NAME
PREVIEW_GROUP_NAME = "BAM_Decalit_Drag_Preview"
PATCH_PREVIEW_GROUP_NAME = "BAM_Decalit_Patch_Preview"
DRAG_PREVIEW_VERSION = 2
TARGET_NODE_GROUP_NAME = "BAM_Decalit_Target_Topology_Project"
CONTACT_GROUP_NAME = TARGET_NODE_GROUP_NAME + "_Contact"
VOLUME_NODE_GROUP_NAME = "BAM_Decalit_Volume_Project"
NODE_GROUP_VERSION = 34
FAST_NODE_GROUP_VERSION = 35
MODIFIER_NAME = "BAM Decalit Projection"
DATA_TRANSFER_MODIFIER_NAME = "BAM Decalit Normal Transfer"
NORMAL_TRANSFER_NODE_MODIFIER_NAME = "BAM Decalit Normal Transfer (Geometry Nodes)"
NORMAL_TRANSFER_NODE_GROUP_PREFIX = "BAM_Decalit_Normal_Transfer"
NORMAL_TRANSFER_NODE_GROUP_VERSION = 3
CONTACT_POSITION_ATTRIBUTE = "bam_decalit_contact_position"
NORMAL_SAMPLE_INSET = 0.001
NORMAL_TRANSFER_BACKEND_PROP = "bam_decalit_normal_transfer_backend"
NORMAL_TRANSFER_BACKEND_MODIFIER = "MODIFIER"
NORMAL_TRANSFER_BACKEND_GEOMETRY_NODES = "GEOMETRY_NODES"
NORMAL_TRANSFER_BACKEND_DEFAULT = NORMAL_TRANSFER_BACKEND_GEOMETRY_NODES
NORMAL_TRANSFER_BACKEND_ITEMS = (
    (NORMAL_TRANSFER_BACKEND_MODIFIER, "Modifier", "Transfer normals with Blender's Data Transfer modifier", 0),
    (
        NORMAL_TRANSFER_BACKEND_GEOMETRY_NODES,
        "Geometry Nodes",
        "Sample the nearest target surface normal with Geometry Nodes",
        1,
    ),
)
NORMAL_TRANSFER_BACKEND_IDENTIFIERS = {item[0] for item in NORMAL_TRANSFER_BACKEND_ITEMS}
NORMAL_TRANSFER_BACKEND_VALUE_BY_IDENTIFIER = {item[0]: item[3] for item in NORMAL_TRANSFER_BACKEND_ITEMS}
NORMAL_TRANSFER_MIX_MODE_PROP = "bam_decalit_normal_transfer_mix_mode"
NORMAL_TRANSFER_MIX_MODE_DEFAULT = "REPLACE"
NORMAL_TRANSFER_MIX_MODE_ITEMS = (
    ("REPLACE", "Replace", "Replace transferred custom normals"),
    ("MIX", "Mix", "Mix transferred custom normals with existing normals"),
    ("ADD", "Add", "Add transferred custom normals to existing normals"),
    ("SUBTRACT", "Subtract", "Subtract transferred custom normals from existing normals"),
    ("MULTIPLY", "Multiply", "Multiply transferred custom normals with existing normals"),
)
NORMAL_TRANSFER_MIX_MODE_IDENTIFIERS = {item[0] for item in NORMAL_TRANSFER_MIX_MODE_ITEMS}
NORMAL_TRANSFER_MIX_MODE_ALIASES = {
    "SUB": "SUBTRACT",
    "MUL": "MULTIPLY",
}
NORMAL_TRANSFER_MODIFIER_MIX_MODE_BY_SETTING = {
    "SUBTRACT": "SUB",
    "MULTIPLY": "MUL",
}
PROJECTION_MODE_TARGET = "TARGET_TOPOLOGY"
PROJECTION_MODE_FAST = "FAST_INTERACTIVE"
PROJECTION_MODE_VOLUME = "VOLUME"
DEFAULT_PROJECTION_MODE = PROJECTION_MODE_TARGET
PROJECTION_MODE_PROP = "bam_decalit_projection_mode"
CUT_REGION_ATTRIBUTE = "bam_decalit_cut_region"
OFFSET_VECTOR_ATTRIBUTE = "bam_decalit_offset_vector"
VOLUME_REGION_ATTRIBUTE = "bam_decalit_volume_region"
VOLUME_NORMAL_ATTRIBUTE = "bam_decalit_volume_normal"
VOLUME_NORMAL_TRANSFER_VERTEX_GROUP = "BAM Decalit Flat Normal Transfer"
VOLUME_CONTACT_EPSILON = 1e-5

SOCKET_TARGET = "Socket_2"
SOCKET_SUBDIVIDE = "Socket_3"
SOCKET_OFFSET = "Socket_4"
SOCKET_TRIM = "Socket_5"
SOCKET_CARVE = "Socket_6"
SOCKET_CARVE_CUTTER = "Socket_7"
SOCKET_CARVE_MASK_OBJECT = SOCKET_CARVE_CUTTER
SOCKET_CAGE = "Socket_8"
SOCKET_DECAL_MATERIAL = "Socket_9"
SOCKET_TRIANGULATE = "Socket_10"
SOCKET_FLIP_X = "Socket_11"
SOCKET_FLIP_Y = "Socket_12"
SOCKET_MOVE_X = "Socket_13"
SOCKET_MOVE_Y = "Socket_14"
SOCKET_MOVE_Z = "Socket_15"
SOCKET_BACKFACE = "Socket_16"
SOCKET_FAST_MOVE_X = "Socket_8"
SOCKET_FAST_MOVE_Y = "Socket_9"
SOCKET_FAST_MOVE_Z = "Socket_10"
SOCKET_FAST_BACKFACE = "Socket_11"
SOCKET_PREVIEW_RANGE = "Socket_12"
BAM_DECAL_TARGET_PROP = "bam_decalit_target"
AUTO_OFFSET_PROP = "bam_decalit_auto_offset"
AUTO_OFFSET_MIN_PROP = "_bam_decalit_auto_offset_min"
AUTO_OFFSET_LAYER_PROP = "_bam_decalit_auto_offset_layer"
BAM_DECAL_FLIP_X_PROP = "bam_decalit_flip_x"
BAM_DECAL_FLIP_Y_PROP = "bam_decalit_flip_y"
BLENDER_52_GEOMETRY_NODES_API = bpy.app.version >= (5, 2, 0)
_MISSING = object()


def effective_projection_offset(decal, offset):
    if decal.get(AUTO_OFFSET_PROP, False):
        chosen_layer = decal.get(AUTO_OFFSET_LAYER_PROP)
        if chosen_layer is not None:
            return float(chosen_layer)
        return max(float(offset), float(decal.get(AUTO_OFFSET_MIN_PROP, 0.0)))
    return float(offset)


def _new_socket(node_group, name, in_out, socket_type):
    return node_group.interface.new_socket(
        name=name,
        in_out=in_out,
        socket_type=socket_type,
    )


def _set_default(socket, value):
    if hasattr(socket, "default_value"):
        socket.default_value = value


def normalize_projection_mode(projection_mode=None):
    if projection_mode == PROJECTION_MODE_FAST:
        return PROJECTION_MODE_FAST
    if projection_mode == PROJECTION_MODE_VOLUME:
        return PROJECTION_MODE_VOLUME
    return PROJECTION_MODE_TARGET


def normalize_normal_transfer_mix_mode(mix_mode=None):
    value = str(mix_mode or NORMAL_TRANSFER_MIX_MODE_DEFAULT).upper()
    value = NORMAL_TRANSFER_MIX_MODE_ALIASES.get(value, value)
    if value in NORMAL_TRANSFER_MIX_MODE_IDENTIFIERS:
        return value
    return NORMAL_TRANSFER_MIX_MODE_DEFAULT


def normalize_normal_transfer_backend(backend=None):
    value = str(backend or NORMAL_TRANSFER_BACKEND_DEFAULT).upper()
    if value in NORMAL_TRANSFER_BACKEND_IDENTIFIERS:
        return value
    return NORMAL_TRANSFER_BACKEND_DEFAULT


def data_transfer_modifier_mix_mode(mix_mode=None):
    value = normalize_normal_transfer_mix_mode(mix_mode)
    return NORMAL_TRANSFER_MODIFIER_MIX_MODE_BY_SETTING.get(value, value)


def normal_transfer_mix_mode_from_decal(decal):
    if decal is None:
        return NORMAL_TRANSFER_MIX_MODE_DEFAULT
    value = getattr(decal, NORMAL_TRANSFER_MIX_MODE_PROP, decal.get(NORMAL_TRANSFER_MIX_MODE_PROP, NORMAL_TRANSFER_MIX_MODE_DEFAULT))
    return normalize_normal_transfer_mix_mode(value)


def default_normal_transfer_backend_for_decal(decal):
    if decal is not None:
        # Published decals predate this setting. Their modifier records the original backend.
        modifier = decal.modifiers.get(DATA_TRANSFER_MODIFIER_NAME)
        if modifier is not None and modifier.type == "DATA_TRANSFER":
            return NORMAL_TRANSFER_BACKEND_MODIFIER
    return NORMAL_TRANSFER_BACKEND_DEFAULT


def normal_transfer_backend_from_decal(decal):
    if decal is None:
        return NORMAL_TRANSFER_BACKEND_DEFAULT
    value = getattr(decal, NORMAL_TRANSFER_BACKEND_PROP, decal.get(NORMAL_TRANSFER_BACKEND_PROP))
    if value in NORMAL_TRANSFER_BACKEND_IDENTIFIERS:
        return value
    return default_normal_transfer_backend_for_decal(decal)


def node_group_name_for_mode(projection_mode=None):
    mode = normalize_projection_mode(projection_mode)
    if mode == PROJECTION_MODE_FAST:
        return FAST_NODE_GROUP_NAME
    if mode == PROJECTION_MODE_VOLUME:
        return VOLUME_NODE_GROUP_NAME
    return TARGET_NODE_GROUP_NAME


def _node_group_version_for_mode(mode):
    return FAST_NODE_GROUP_VERSION if mode == PROJECTION_MODE_FAST else NODE_GROUP_VERSION


def projection_mode_from_node_group(node_group):
    if node_group is not None:
        mode = node_group.get("bam_decalit_mode")
        if mode in {PROJECTION_MODE_FAST, PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME}:
            return mode
        if node_group.name == FAST_NODE_GROUP_NAME:
            return PROJECTION_MODE_FAST
        if node_group.name == VOLUME_NODE_GROUP_NAME:
            return PROJECTION_MODE_VOLUME
    return PROJECTION_MODE_TARGET


def projection_mode_from_decal(decal):
    if decal is not None:
        mode = decal.get(PROJECTION_MODE_PROP)
        if mode in {PROJECTION_MODE_FAST, PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME}:
            return mode
        modifier = decal.modifiers.get(MODIFIER_NAME)
        if modifier is not None:
            return projection_mode_from_node_group(modifier.node_group)
    return DEFAULT_PROJECTION_MODE


def move_socket_identifiers_for_mode(projection_mode=None):
    if normalize_projection_mode(projection_mode) == PROJECTION_MODE_FAST:
        return SOCKET_FAST_MOVE_X, SOCKET_FAST_MOVE_Y, SOCKET_FAST_MOVE_Z
    return SOCKET_MOVE_X, SOCKET_MOVE_Y, SOCKET_MOVE_Z


def backface_socket_identifier_for_mode(projection_mode=None):
    if normalize_projection_mode(projection_mode) == PROJECTION_MODE_FAST:
        return SOCKET_FAST_BACKFACE
    return SOCKET_BACKFACE


def placement_move_values_from_decal(decal):
    if decal is None:
        return 0.0, 0.0, 0.0
    translation = decal.matrix_world.translation
    return float(translation.x), float(translation.y), float(translation.z)


def _modifier_rna_input(modifier, socket):
    if not BLENDER_52_GEOMETRY_NODES_API:
        return None
    properties = getattr(modifier, "properties", None)
    inputs = getattr(properties, "inputs", None)
    return getattr(inputs, socket, None)


def modifier_socket_exists(modifier, socket):
    rna_input = _modifier_rna_input(modifier, socket)
    if rna_input is not None:
        return True
    try:
        return socket in modifier.keys()
    except (AttributeError, TypeError):
        return False


def modifier_socket_value(modifier, socket, default=_MISSING):
    rna_input = _modifier_rna_input(modifier, socket)
    if rna_input is not None:
        return rna_input.value
    try:
        return modifier[socket]
    except (KeyError, TypeError):
        if default is _MISSING:
            raise KeyError(socket) from None
        return default


def set_modifier_socket_value(modifier, socket, value):
    rna_input = _modifier_rna_input(modifier, socket)
    if rna_input is not None:
        rna_input.value = value
        return
    try:
        modifier[socket] = value
        return
    except TypeError:
        pass
    if modifier_socket_exists(modifier, socket):
        del modifier[socket]
    modifier[socket] = value


def _modifier_socket_float_matches(modifier, socket, value):
    try:
        current = modifier_socket_value(modifier, socket)
    except KeyError:
        return False
    if isinstance(current, bool):
        return False
    try:
        return abs(float(current) - float(value)) <= 1e-9
    except (TypeError, ValueError):
        return False


def sync_projection_move_sockets(modifier, decal, projection_mode=None):
    if modifier is None:
        return None
    mode = projection_mode
    if mode is None:
        mode = projection_mode_from_node_group(getattr(modifier, "node_group", None))
    for socket, value in zip(move_socket_identifiers_for_mode(mode), placement_move_values_from_decal(decal)):
        if _modifier_socket_float_matches(modifier, socket, value):
            continue
        set_modifier_socket_value(modifier, socket, value)
    return modifier


def _new_math_node(nodes, operation, location, second_value=None):
    node = nodes.new("ShaderNodeMath")
    node.operation = operation
    node.location = location
    if second_value is not None:
        node.inputs[1].default_value = second_value
    return node


def _compare_input(node, operand):
    if bpy.app.version >= (5, 2, 0):
        return node.inputs[operand]
    first_input_by_type = {
        "FLOAT": 0,
        "INT": 2,
        "VECTOR": 4,
        "RGBA": 6,
        "STRING": 8,
    }
    return node.inputs[first_input_by_type.get(node.data_type, 0) + operand]


def _set_mesh_normal_node(nodes, location):
    node = nodes.new("GeometryNodeSetMeshNormal")
    node.location = location
    node.mode = "TANGENT_SPACE"
    node.domain = "CORNER"
    return node


def _flip_faces_against_reference(nodes, links, geometry_socket, reference_normal_socket, location):
    geometric_normal = nodes.new("GeometryNodeInputNormal")
    geometric_normal.location = (location[0] - 220.0, location[1] - 180.0)
    normal_dot = nodes.new("ShaderNodeVectorMath")
    normal_dot.operation = "DOT_PRODUCT"
    normal_dot.location = (location[0], location[1] - 180.0)
    opposite = nodes.new("FunctionNodeCompare")
    opposite.data_type = "FLOAT"
    opposite.operation = "LESS_THAN"
    opposite.location = (location[0] + 220.0, location[1] - 180.0)
    _compare_input(opposite, 1).default_value = 0.0
    flip_faces = nodes.new("GeometryNodeFlipFaces")
    flip_faces.location = (location[0] + 220.0, location[1])
    links.new(geometric_normal.outputs["Normal"], normal_dot.inputs[0])
    links.new(reference_normal_socket, normal_dot.inputs[1])
    links.new(normal_dot.outputs["Value"], _compare_input(opposite, 0))
    links.new(geometry_socket, flip_faces.inputs["Mesh"])
    links.new(opposite.outputs["Result"], flip_faces.inputs["Selection"])
    return flip_faces


def _new_frame(nodes, label, location):
    frame = nodes.new("NodeFrame")
    frame.label = label
    frame.location = location
    return frame


def _target_local_raycast(nodes, links, inputs, raycast, position, relative):
    """Keep the target mesh and its acceleration structure in object space."""
    def transform(kind, value, matrix, x, y):
        node = nodes.new(kind)
        node.location = (x, y)
        links.new(value, node.inputs[0])
        links.new(matrix, node.inputs["Transform"])
        return node.outputs[0]

    original = nodes.new("GeometryNodeObjectInfo")
    original.transform_space = "ORIGINAL"
    original.location = (-750, -620)
    links.new(inputs["Target"], original.inputs["Object"])
    links.new(original.outputs["Geometry"], raycast.inputs["Target Geometry"])
    inverse = nodes.new("FunctionNodeInvertMatrix")
    inverse.location = (-750, -1050)
    links.new(relative, inverse.inputs["Matrix"])
    to_target = inverse.outputs["Matrix"]
    point = transform("FunctionNodeTransformPoint", position, to_target, -460, -570)
    links.new(point, raycast.inputs["Source Position"])
    axis = nodes.new("FunctionNodeTransformDirection")
    axis.location = (-460, -780)
    axis.inputs["Direction"].default_value = (0, 0, -1)
    links.new(to_target, axis.inputs["Transform"])
    links.new(axis.outputs[0], raycast.inputs["Ray Direction"])
    length = nodes.new("ShaderNodeVectorMath")
    length.location = (-200, -790)
    length.operation = "LENGTH"
    links.new(axis.outputs[0], length.inputs[0])
    distance = _new_math_node(nodes, "MULTIPLY", (20, -810))
    links.new(length.outputs["Value"], distance.inputs[0])
    links.new(inputs["Preview Range"], distance.inputs[1])
    links.new(distance.outputs[0], raycast.inputs["Ray Length"])
    hit = transform("FunctionNodeTransformPoint", raycast.outputs["Hit Position"], relative, 320, -980)
    transpose = nodes.new("FunctionNodeTransposeMatrix")
    transpose.location = (-230, -1080)
    links.new(to_target, transpose.inputs["Matrix"])
    normal = transform("FunctionNodeTransformDirection", raycast.outputs["Hit Normal"], transpose.outputs[0], 310, -1200)
    unit = nodes.new("ShaderNodeVectorMath")
    unit.operation = "NORMALIZE"
    unit.location = (550, -1190)
    links.new(normal, unit.inputs[0])
    return hit, unit.outputs[0]


def _build_fast_projection_node_group(node_group, *, preview=False):
    node_group.interface.clear()
    node_group.nodes.clear()

    if hasattr(node_group, "is_modifier"):
        node_group.is_modifier = True

    _new_socket(node_group, "Geometry", "INPUT", "NodeSocketGeometry")
    _new_socket(node_group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    _new_socket(node_group, "Target", "INPUT", "NodeSocketObject")
    level_socket = _new_socket(node_group, "Subdivision Level", "INPUT", "NodeSocketInt")
    offset_socket = _new_socket(node_group, "Offset", "INPUT", "NodeSocketFloat")
    trim_socket = _new_socket(node_group, "Trim Misses", "INPUT", "NodeSocketBool")
    carve_socket = _new_socket(node_group, "Carve Mask", "INPUT", "NodeSocketBool")
    _new_socket(node_group, "Carve Mask Object", "INPUT", "NodeSocketObject")
    move_x_socket = _new_socket(node_group, "Move X", "INPUT", "NodeSocketFloat")
    move_y_socket = _new_socket(node_group, "Move Y", "INPUT", "NodeSocketFloat")
    move_z_socket = _new_socket(node_group, "Move Z", "INPUT", "NodeSocketFloat")
    backface_socket = _new_socket(node_group, "BackFace", "INPUT", "NodeSocketBool")
    if preview:
        _set_default(_new_socket(node_group, "Preview Range", "INPUT", "NodeSocketFloat"), 1000.0)
    _set_default(level_socket, 3)
    _set_default(offset_socket, 0.002)
    _set_default(trim_socket, False)
    _set_default(carve_socket, True)
    _set_default(move_x_socket, 0.0)
    _set_default(move_y_socket, 0.0)
    _set_default(move_z_socket, 0.0)
    _set_default(backface_socket, False)

    nodes = node_group.nodes
    links = node_group.links

    group_input = nodes.new("NodeGroupInput")
    group_input.location = (-1480.0, 0.0)
    group_output = nodes.new("NodeGroupOutput")
    group_output.location = (3000.0, 90.0)
    group_output.is_active_output = True

    object_info = nodes.new("GeometryNodeObjectInfo")
    object_info.location = (-1020.0, -360.0)
    object_info.transform_space = "RELATIVE"
    object_info.inputs["As Instance"].default_value = False

    carve_cutter_info = nodes.new("GeometryNodeObjectInfo")
    carve_cutter_info.location = (-1020.0, 260.0)
    carve_cutter_info.transform_space = "RELATIVE"
    carve_cutter_info.inputs["As Instance"].default_value = False

    mask_transform = nodes.new("GeometryNodeTransform")
    mask_transform.location = (-760.0, 260.0)
    mask_transform.inputs["Translation"].default_value = (0.0, 0.0, -0.5)
    mask_transform.inputs["Scale"].default_value = (1.0, 1.0, 1.0)

    mask_extrude = nodes.new("GeometryNodeExtrudeMesh")
    mask_extrude.location = (-600.0, 260.0)
    mask_extrude.mode = "FACES"
    mask_extrude.inputs["Offset"].default_value = (0.0, 0.0, 1.0)
    mask_extrude.inputs["Offset Scale"].default_value = 1.0
    mask_extrude.inputs["Individual"].default_value = False

    subdivide = nodes.new("GeometryNodeSubdivideMesh")
    subdivide.location = (-1220.0, 120.0)

    carve_boolean = nodes.new("GeometryNodeMeshBoolean")
    carve_boolean.location = (-440.0, 120.0)
    carve_boolean.operation = "DIFFERENCE"
    if "Self Intersection" in carve_boolean.inputs:
        carve_boolean.inputs["Self Intersection"].default_value = True
    if "Hole Tolerant" in carve_boolean.inputs:
        carve_boolean.inputs["Hole Tolerant"].default_value = True

    carve_switch = nodes.new("GeometryNodeSwitch")
    carve_switch.location = (-160.0, 120.0)
    carve_switch.input_type = "GEOMETRY"

    position = nodes.new("GeometryNodeInputPosition")
    position.location = (-160.0, -120.0)

    raycast = nodes.new("GeometryNodeRaycast")
    raycast.location = (80.0, -120.0)
    raycast.inputs["Ray Direction"].default_value = (0.0, 0.0, -1.0)
    raycast.inputs["Ray Length"].default_value = 1000.0

    front_face_dot = nodes.new("ShaderNodeVectorMath")
    front_face_dot.operation = "DOT_PRODUCT"
    front_face_dot.location = (300.0, -620.0)
    front_face_dot.inputs[1].default_value = (0.0, 0.0, -1.0)

    front_face = nodes.new("FunctionNodeCompare")
    front_face.location = (520.0, -620.0)
    front_face.data_type = "FLOAT"
    front_face.operation = "LESS_THAN"
    _compare_input(front_face, 1).default_value = 0.0

    backface_or_front = nodes.new("FunctionNodeBooleanMath")
    backface_or_front.operation = "OR"
    backface_or_front.location = (740.0, -620.0)

    valid_hit = nodes.new("FunctionNodeBooleanMath")
    valid_hit.operation = "AND"
    valid_hit.location = (960.0, -620.0)

    offset_scale = nodes.new("ShaderNodeVectorMath")
    offset_scale.operation = "SCALE"
    offset_scale.location = (360.0, -260.0)

    add_offset = nodes.new("ShaderNodeVectorMath")
    add_offset.operation = "ADD"
    add_offset.location = (560.0, -120.0)

    set_position = nodes.new("GeometryNodeSetPosition")
    set_position.location = (1480.0, 90.0)

    # Keep the raycast result on the source points. Fields evaluated after Set Position
    # would cast again from the projected surface, where a backside offset can miss.
    capture_hits = nodes.new("GeometryNodeCaptureAttribute")
    capture_hits.location = (1240.0, 90.0)
    capture_hits.domain = "POINT"
    capture_hits.capture_items.clear()
    capture_hits.capture_items.new("BOOLEAN", "Valid Hit")
    capture_hits.capture_items.new("VECTOR", "Projected Position")
    capture_hits.capture_items.new("VECTOR", "Hit Normal")

    source_normal = nodes.new("GeometryNodeInputNormal")
    source_normal.location = (1500.0, -350.0)
    projected_normal = nodes.new("GeometryNodeSwitch")
    projected_normal.location = (1740.0, -350.0)
    projected_normal.input_type = "VECTOR"
    links.new(capture_hits.outputs["Valid Hit"], projected_normal.inputs["Switch"])
    links.new(source_normal.outputs["Normal"], projected_normal.inputs["False"])
    links.new(capture_hits.outputs["Hit Normal"], projected_normal.inputs["True"])

    projected = set_position.outputs["Geometry"]
    if preview:
        # Split after the raycast but before trimming. At the silhouette one
        # triangle of a quad can still be valid when the fourth ray misses.
        split = nodes.new("GeometryNodeTriangulate")
        split.location = (1690, 90)
        split.inputs["Quad Method"].default_value = "Shortest Diagonal"
        links.new(projected, split.inputs["Mesh"])
        links.new(group_input.outputs["Trim Misses"], split.inputs["Selection"])
        projected = split.outputs["Mesh"]

    flip_faces = _flip_faces_against_reference(
        nodes,
        links,
        projected,
        projected_normal.outputs["Output"],
        (1980.0, 90.0),
    )
    set_normals = _set_mesh_normal_node(nodes, (2440.0, 90.0))

    not_hit = nodes.new("FunctionNodeBooleanMath")
    not_hit.operation = "NOT"
    not_hit.location = (1960.0, -620.0)

    trim_misses = nodes.new("FunctionNodeBooleanMath")
    trim_misses.operation = "AND"
    trim_misses.location = (2220.0, -620.0)

    delete_geometry = nodes.new("GeometryNodeDeleteGeometry")
    delete_geometry.location = (2700.0, 90.0)

    links.new(group_input.outputs["Geometry"], subdivide.inputs["Mesh"])
    links.new(group_input.outputs["Subdivision Level"], subdivide.inputs["Level"])
    links.new(group_input.outputs["Target"], object_info.inputs["Object"])
    links.new(group_input.outputs["Carve Mask Object"], carve_cutter_info.inputs["Object"])
    links.new(carve_cutter_info.outputs["Geometry"], mask_transform.inputs["Geometry"])
    links.new(mask_transform.outputs["Geometry"], mask_extrude.inputs["Mesh"])
    links.new(subdivide.outputs["Mesh"], carve_boolean.inputs["Mesh 1"])
    links.new(mask_extrude.outputs["Mesh"], carve_boolean.inputs["Mesh 2"])
    links.new(group_input.outputs["Carve Mask"], carve_switch.inputs["Switch"])
    links.new(subdivide.outputs["Mesh"], carve_switch.inputs["False"])
    links.new(carve_boolean.outputs["Mesh"], carve_switch.inputs["True"])
    if preview:
        hit_position, hit_normal = _target_local_raycast(
            nodes, links, group_input.outputs, raycast, position.outputs["Position"], object_info.outputs["Transform"]
        )
    else:
        links.new(object_info.outputs["Geometry"], raycast.inputs["Target Geometry"])
        links.new(position.outputs["Position"], raycast.inputs["Source Position"])
        hit_position, hit_normal = raycast.outputs["Hit Position"], raycast.outputs["Hit Normal"]
    links.new(hit_normal, front_face_dot.inputs[0])
    links.new(front_face_dot.outputs["Value"], _compare_input(front_face, 0))
    links.new(front_face.outputs["Result"], backface_or_front.inputs[0])
    links.new(group_input.outputs["BackFace"], backface_or_front.inputs[1])
    links.new(raycast.outputs["Is Hit"], valid_hit.inputs[0])
    links.new(backface_or_front.outputs[0], valid_hit.inputs[1])
    links.new(hit_normal, offset_scale.inputs["Vector"])
    links.new(group_input.outputs["Offset"], offset_scale.inputs["Scale"])
    links.new(hit_position, add_offset.inputs[0])
    links.new(offset_scale.outputs["Vector"], add_offset.inputs[1])
    links.new(carve_switch.outputs["Output"], capture_hits.inputs["Geometry"])
    links.new(valid_hit.outputs[0], capture_hits.inputs["Valid Hit"])
    links.new(add_offset.outputs["Vector"], capture_hits.inputs["Projected Position"])
    links.new(hit_normal, capture_hits.inputs["Hit Normal"])
    links.new(capture_hits.outputs["Geometry"], set_position.inputs["Geometry"])
    links.new(capture_hits.outputs["Valid Hit"], set_position.inputs["Selection"])
    links.new(capture_hits.outputs["Projected Position"], set_position.inputs["Position"])
    links.new(flip_faces.outputs["Mesh"], set_normals.inputs["Mesh"])
    links.new(projected_normal.outputs["Output"], set_normals.inputs["Custom Normal"])
    links.new(capture_hits.outputs["Valid Hit"], not_hit.inputs[0])
    links.new(group_input.outputs["Trim Misses"], trim_misses.inputs[0])
    links.new(not_hit.outputs[0], trim_misses.inputs[1])
    links.new(set_normals.outputs["Mesh"], delete_geometry.inputs["Geometry"])
    links.new(trim_misses.outputs[0], delete_geometry.inputs["Selection"])
    links.new(delete_geometry.outputs["Geometry"], group_output.inputs["Geometry"])
    node_group["bam_decalit_mode"] = PROJECTION_MODE_FAST
    node_group["bam_decalit_version"] = FAST_NODE_GROUP_VERSION


def _split_folded_faces(nodes, links, geometry):
    """Split crossed offset quads so Flip Faces can orient each facet independently."""
    frame = _new_frame(nodes, "Check winding after Offset", (1300, -1400))

    def make(kind, x, y):
        node = nodes.new(kind)
        node.parent = frame
        node.location = (x, y)
        return node

    def vector(op, a, b, x, y):
        node = make("ShaderNodeVectorMath", x, y)
        node.operation = op
        links.new(a, node.inputs[0])
        links.new(b, node.inputs[1])
        return node.outputs["Value" if op == "DOT_PRODUCT" else "Vector"]

    position = make("GeometryNodeInputPosition", 0, 180).outputs[0]

    def edge(step, y):
        corner = make("GeometryNodeOffsetCornerInFace", 0, y)
        corner.inputs["Offset"].default_value = step
        sample = make("GeometryNodeFieldAtIndex", 200, y)
        sample.domain = "CORNER"
        sample.data_type = "FLOAT_VECTOR"
        links.new(corner.outputs[0], sample.inputs["Index"])
        links.new(position, sample.inputs["Value"])
        return vector("SUBTRACT", sample.outputs[0], position, 400, y)

    cross = vector("CROSS_PRODUCT", edge(1, 0), edge(-1, -260), 600, 0)
    normal = make("GeometryNodeInputNormal", 400, 260)
    face = make("GeometryNodeFieldOnDomain", 600, 260)
    face.domain = "FACE"
    face.data_type = "FLOAT_VECTOR"
    links.new(normal.outputs[0], face.inputs[0])
    dot = vector("DOT_PRODUCT", cross, face.outputs[0], 800, 0)
    reversed_corner = make("ShaderNodeMath", 1000, 0)
    reversed_corner.operation = "LESS_THAN"
    reversed_corner.inputs[1].default_value = 0.0
    links.new(dot, reversed_corner.inputs[0])
    corners = make("GeometryNodeFieldOnDomain", 1200, 0)
    corners.domain = "CORNER"
    corners.data_type = "FLOAT"
    links.new(reversed_corner.outputs[0], corners.inputs[0])
    # Two reversed turns indicate a crossed quad. One is a valid concave quad.
    crossed = make("ShaderNodeMath", 1400, 0)
    crossed.operation = "GREATER_THAN"
    crossed.inputs[1].default_value = 0.375
    links.new(corners.outputs[0], crossed.inputs[0])
    # The corner flag is averaged on the face domain (1/4 vs 2/4).
    neighbors = make("GeometryNodeInputMeshFaceNeighbors", 1200, 300)
    quad = make("FunctionNodeCompare", 1400, 300)
    quad.data_type = "INT"
    quad.operation = "EQUAL"
    links.new(neighbors.outputs["Vertex Count"], _compare_input(quad, 0))
    _compare_input(quad, 1).default_value = 4
    selection = make("FunctionNodeBooleanMath", 1600, 0)
    selection.operation = "AND"
    links.new(quad.outputs[0], selection.inputs[0])
    links.new(crossed.outputs[0], selection.inputs[1])
    split = make("GeometryNodeTriangulate", 1800, 0)
    links.new(geometry, split.inputs["Mesh"])
    links.new(selection.outputs[0], split.inputs["Selection"])
    return split.outputs["Mesh"]



def _target_topology_interface(node_group):
    node_group.interface.clear()
    node_group.nodes.clear()

    if hasattr(node_group, "is_modifier"):
        node_group.is_modifier = True

    _new_socket(node_group, "Geometry", "INPUT", "NodeSocketGeometry")
    _new_socket(node_group, "Geometry", "OUTPUT", "NodeSocketGeometry")
    _new_socket(node_group, "Target", "INPUT", "NodeSocketObject")
    level_socket = _new_socket(node_group, "Subdivision Level", "INPUT", "NodeSocketInt")
    offset_socket = _new_socket(node_group, "Offset", "INPUT", "NodeSocketFloat")
    trim_socket = _new_socket(node_group, "Trim Misses", "INPUT", "NodeSocketBool")
    carve_socket = _new_socket(node_group, "Carve Mask", "INPUT", "NodeSocketBool")
    _new_socket(node_group, "Carve Mask Object", "INPUT", "NodeSocketObject")
    cage_socket = _new_socket(node_group, "Projection Depth", "INPUT", "NodeSocketFloat")
    _new_socket(node_group, "Decal Material", "INPUT", "NodeSocketMaterial")
    triangulate_socket = _new_socket(node_group, "Triangulate", "INPUT", "NodeSocketBool")
    flip_x_socket = _new_socket(node_group, "Flip X", "INPUT", "NodeSocketBool")
    flip_y_socket = _new_socket(node_group, "Flip Y", "INPUT", "NodeSocketBool")
    move_x_socket = _new_socket(node_group, "Move X", "INPUT", "NodeSocketFloat")
    move_y_socket = _new_socket(node_group, "Move Y", "INPUT", "NodeSocketFloat")
    move_z_socket = _new_socket(node_group, "Move Z", "INPUT", "NodeSocketFloat")
    backface_socket = _new_socket(node_group, "BackFace", "INPUT", "NodeSocketBool")
    _set_default(level_socket, 0)
    _set_default(offset_socket, 0.002)
    _set_default(trim_socket, False)
    _set_default(carve_socket, True)
    _set_default(cage_socket, 0.002)
    _set_default(triangulate_socket, True)
    _set_default(flip_x_socket, False)
    _set_default(flip_y_socket, False)
    _set_default(move_x_socket, 0.0)
    _set_default(move_y_socket, 0.0)
    _set_default(move_z_socket, 0.0)
    _set_default(backface_socket, False)


def is_patch_preview(group):
    return (group is not None and group.bl_idname == "GeometryNodeTree"
            and group.get("bam_decalit_patch_preview") == DRAG_PREVIEW_VERSION
            and group.get("bam_decalit_mode") == PROJECTION_MODE_TARGET
            and group.get("bam_decalit_version") == NODE_GROUP_VERSION)


def _patch_preview_group():
    # On first drop, delay building the full carve/UV/fold graph until release.
    # The preview already supplies clipped triangles, UVs and contact positions.
    group = bpy.data.node_groups.get(PATCH_PREVIEW_GROUP_NAME)
    if group is not None:
        if is_patch_preview(group):
            return group
        for candidate in bpy.data.node_groups:
            if is_patch_preview(candidate):
                return candidate
    group = bpy.data.node_groups.new(PATCH_PREVIEW_GROUP_NAME, "GeometryNodeTree")
    _target_topology_interface(group)
    nodes, links = group.nodes, group.links
    inputs = nodes.new("NodeGroupInput")
    inputs.location = (-650, 200)
    target = nodes.new("GeometryNodeObjectInfo")
    target.location = (-400, 200)
    target.transform_space = "RELATIVE"
    target.inputs["As Instance"].default_value = False
    links.new(inputs.outputs["Target"], target.inputs["Object"])
    vector = nodes.new("GeometryNodeInputNamedAttribute")
    vector.location = (-400, -120)
    vector.data_type = "FLOAT_VECTOR"
    vector.inputs["Name"].default_value = OFFSET_VECTOR_ATTRIBUTE
    scale = nodes.new("ShaderNodeVectorMath")
    scale.location = (-140, -120)
    scale.operation = "SCALE"
    links.new(vector.outputs["Attribute"], scale.inputs["Vector"])
    links.new(inputs.outputs["Offset"], scale.inputs["Scale"])
    position = nodes.new("GeometryNodeSetPosition")
    position.location = (80, 200)
    links.new(target.outputs["Geometry"], position.inputs["Geometry"])
    links.new(scale.outputs["Vector"], position.inputs["Offset"])
    output = nodes.new("NodeGroupOutput")
    output.location = (350, 200)
    links.new(position.outputs["Geometry"], output.inputs["Geometry"])
    group["bam_decalit_mode"] = PROJECTION_MODE_TARGET
    group["bam_decalit_version"] = NODE_GROUP_VERSION
    group["bam_decalit_patch_preview"] = DRAG_PREVIEW_VERSION
    return group


def bind_patch_preview(decal, patch):
    modifier = decal.modifiers.get(MODIFIER_NAME)
    if modifier is None:
        modifier = decal.modifiers.new(MODIFIER_NAME, "NODES")
    modifier.node_group = _patch_preview_group()
    set_modifier_socket_value(modifier, SOCKET_TARGET, patch)
    decal[PROJECTION_MODE_PROP] = PROJECTION_MODE_TARGET
    return modifier


def _build_target_topology_node_group(node_group, *, contact=False, guard_folds=True):
    _target_topology_interface(node_group)
    nodes = node_group.nodes
    links = node_group.links

    group_input = nodes.new("NodeGroupInput")
    group_input.location = (-2200.0, 240.0)
    group_output = nodes.new("NodeGroupOutput")
    group_output.location = (3000.0, 240.0)
    group_output.is_active_output = True

    carve_prep_frame = _new_frame(nodes, "Carve Mask Prep", (-1140.0, 720.0))
    carve_boolean_frame = _new_frame(nodes, "Carve Mask Boolean", (-520.0, 720.0))
    tri_frame = _new_frame(nodes, "Ngon Triangulation", (100.0, 720.0))
    uv_read_frame = _new_frame(nodes, "UV Read", (-1140.0, -160.0))
    uv_flip_frame = _new_frame(nodes, "UV Flip", (-520.0, -160.0))
    uv_store_frame = _new_frame(nodes, "UV Store", (100.0, -160.0))
    offset_frame = _new_frame(nodes, "Offset Vector", (720.0, -160.0))
    apply_offset_frame = _new_frame(nodes, "Apply Offset", (1340.0, -160.0))
    normal_frame = _new_frame(nodes, "Custom Normals", (1960.0, -160.0))
    output_frame = _new_frame(nodes, "Output", (2580.0, 720.0))

    target_info = nodes.new("GeometryNodeObjectInfo")
    target_info.location = (-1600.0, 240.0)
    target_info.transform_space = "RELATIVE"
    target_info.inputs["As Instance"].default_value = False

    carve_cutter_info = nodes.new("GeometryNodeObjectInfo")
    carve_cutter_info.location = (-1040.0, 420.0)
    carve_cutter_info.transform_space = "RELATIVE"
    carve_cutter_info.inputs["As Instance"].default_value = False

    mask_transform = nodes.new("GeometryNodeTransform")
    mask_transform.location = (-820.0, 420.0)
    mask_transform.inputs["Translation"].default_value = (0.0, 0.0, -0.5)

    mask_extrude = nodes.new("GeometryNodeExtrudeMesh")
    mask_extrude.location = (-600.0, 420.0)
    mask_extrude.mode = "FACES"
    mask_extrude.inputs["Offset"].default_value = (0.0, 0.0, 1.0)
    mask_extrude.inputs["Offset Scale"].default_value = 1.0
    mask_extrude.inputs["Individual"].default_value = False

    mask_depth = _new_math_node(nodes, "MULTIPLY", (-1040.0, 640.0), 2.0)
    mask_bottom_depth = _new_math_node(nodes, "ADD", (-820.0, 640.0), 0.002)
    mask_extrude_depth = _new_math_node(nodes, "ADD", (-820.0, 560.0), 0.004)
    mask_negative_depth = _new_math_node(nodes, "MULTIPLY", (-600.0, 640.0), -1.0)
    mask_translation = nodes.new("ShaderNodeCombineXYZ")
    mask_translation.location = (-420.0, 600.0)
    mask_translation.inputs["X"].default_value = 0.0
    mask_translation.inputs["Y"].default_value = 0.0

    carve_boolean = nodes.new("GeometryNodeMeshBoolean")
    carve_boolean.location = (-400.0, 260.0)
    carve_boolean.operation = "DIFFERENCE"
    if "Self Intersection" in carve_boolean.inputs:
        carve_boolean.inputs["Self Intersection"].default_value = True
    if "Hole Tolerant" in carve_boolean.inputs:
        carve_boolean.inputs["Hole Tolerant"].default_value = True

    carve_switch = nodes.new("GeometryNodeSwitch")
    carve_switch.location = (-180.0, 220.0)
    carve_switch.input_type = "GEOMETRY"

    triangulate = nodes.new("GeometryNodeTriangulate")
    triangulate.location = (240.0, 220.0)
    face_neighbors = nodes.new("GeometryNodeInputMeshFaceNeighbors")
    face_neighbors.location = (140.0, 20.0)
    ngon_compare = nodes.new("FunctionNodeCompare")
    ngon_compare.location = (320.0, 20.0)
    ngon_compare.data_type = "INT"
    ngon_compare.operation = "GREATER_THAN"
    _compare_input(ngon_compare, 1).default_value = 4
    triangulate_switch = nodes.new("GeometryNodeSwitch")
    triangulate_switch.location = (480.0, 220.0)
    triangulate_switch.input_type = "GEOMETRY"

    source_uv = nodes.new("GeometryNodeInputNamedAttribute")
    source_uv.location = (-1040.0, -220.0)
    source_uv.data_type = "FLOAT_VECTOR"
    source_uv.inputs["Name"].default_value = "UVMap"
    uv_separate = nodes.new("ShaderNodeSeparateXYZ")
    uv_separate.location = (-800.0, -220.0)
    uv_flip_x_value = _new_math_node(nodes, "SUBTRACT", (-460.0, -120.0), None)
    uv_flip_x_value.inputs[0].default_value = 1.0
    uv_flip_y_value = _new_math_node(nodes, "SUBTRACT", (-460.0, -320.0), None)
    uv_flip_y_value.inputs[0].default_value = 1.0
    uv_flip_x_switch = nodes.new("GeometryNodeSwitch")
    uv_flip_x_switch.location = (-240.0, -120.0)
    uv_flip_x_switch.input_type = "FLOAT"
    uv_flip_y_switch = nodes.new("GeometryNodeSwitch")
    uv_flip_y_switch.location = (-240.0, -320.0)
    uv_flip_y_switch.input_type = "FLOAT"
    uv_combine = nodes.new("ShaderNodeCombineXYZ")
    uv_combine.location = (180.0, -220.0)

    store_uv = nodes.new("GeometryNodeStoreNamedAttribute")
    store_uv.location = (420.0, -220.0)
    store_uv.data_type = "FLOAT2"
    store_uv.domain = "CORNER"
    store_uv.inputs["Name"].default_value = "UVMap"

    offset_vector = nodes.new("GeometryNodeInputNamedAttribute")
    offset_vector.location = (840.0, -80.0)
    offset_vector.data_type = "FLOAT_VECTOR"
    offset_vector.inputs["Name"].default_value = OFFSET_VECTOR_ATTRIBUTE
    normal = nodes.new("GeometryNodeInputNormal")
    normal.location = (840.0, -300.0)
    offset_vector_switch = nodes.new("GeometryNodeSwitch")
    offset_vector_switch.location = (1060.0, -80.0)
    offset_vector_switch.input_type = "VECTOR"
    offset_scale = nodes.new("ShaderNodeVectorMath")
    offset_scale.operation = "SCALE"
    offset_scale.location = (1260.0, -80.0)
    set_position = nodes.new("GeometryNodeSetPosition")
    set_position.location = (1460.0, 220.0)
    displaced = set_position.outputs["Geometry"]
    if contact and guard_folds:
        displaced = _split_folded_faces(nodes, links, displaced)
        node_group["bam_decalit_fold_guard"] = True
    flip_faces = _flip_faces_against_reference(
        nodes,
        links,
        displaced,
        offset_vector_switch.outputs["Output"],
        (1660.0, 220.0),
    )
    set_normals = _set_mesh_normal_node(nodes, (1940.0, 220.0))

    for node in (
        carve_cutter_info,
        mask_transform,
        mask_extrude,
        mask_depth,
        mask_bottom_depth,
        mask_extrude_depth,
        mask_negative_depth,
        mask_translation,
    ):
        node.parent = carve_prep_frame
    for node in (carve_boolean, carve_switch):
        node.parent = carve_boolean_frame
    for node in (face_neighbors, ngon_compare, triangulate, triangulate_switch):
        node.parent = tri_frame
    for node in (source_uv, uv_separate):
        node.parent = uv_read_frame
    for node in (uv_flip_x_value, uv_flip_y_value, uv_flip_x_switch, uv_flip_y_switch):
        node.parent = uv_flip_frame
    for node in (uv_combine, store_uv):
        node.parent = uv_store_frame
    for node in (offset_vector, normal, offset_vector_switch, offset_scale):
        node.parent = offset_frame
    for node in (set_position,):
        node.parent = apply_offset_frame
    for node in (set_normals,):
        node.parent = normal_frame
    group_output.parent = output_frame

    links.new(group_input.outputs["Target"], target_info.inputs["Object"])
    links.new(group_input.outputs["Carve Mask Object"], carve_cutter_info.inputs["Object"])
    links.new(group_input.outputs["Projection Depth"], mask_depth.inputs[0])
    links.new(mask_depth.outputs["Value"], mask_bottom_depth.inputs[0])
    links.new(mask_depth.outputs["Value"], mask_extrude_depth.inputs[0])
    links.new(mask_bottom_depth.outputs["Value"], mask_negative_depth.inputs[0])
    links.new(mask_negative_depth.outputs["Value"], mask_translation.inputs["Z"])
    links.new(mask_translation.outputs["Vector"], mask_transform.inputs["Translation"])
    links.new(mask_extrude_depth.outputs["Value"], mask_extrude.inputs["Offset Scale"])
    links.new(carve_cutter_info.outputs["Geometry"], mask_transform.inputs["Geometry"])
    links.new(mask_transform.outputs["Geometry"], mask_extrude.inputs["Mesh"])
    links.new(target_info.outputs["Geometry"], carve_boolean.inputs[0])
    links.new(mask_extrude.outputs["Mesh"], carve_boolean.inputs[1])
    links.new(group_input.outputs["Carve Mask"], carve_switch.inputs["Switch"])
    links.new(target_info.outputs["Geometry"], carve_switch.inputs["False"])
    links.new(carve_boolean.outputs["Mesh"], carve_switch.inputs["True"])
    links.new(carve_switch.outputs["Output"], triangulate.inputs["Mesh"])
    links.new(face_neighbors.outputs["Vertex Count"], _compare_input(ngon_compare, 0))
    links.new(ngon_compare.outputs["Result"], triangulate.inputs["Selection"])
    links.new(group_input.outputs["Triangulate"], triangulate_switch.inputs["Switch"])
    links.new(carve_switch.outputs["Output"], triangulate_switch.inputs["False"])
    links.new(triangulate.outputs["Mesh"], triangulate_switch.inputs["True"])
    links.new(triangulate_switch.outputs["Output"], store_uv.inputs["Geometry"])
    links.new(source_uv.outputs["Attribute"], uv_separate.inputs["Vector"])
    links.new(uv_separate.outputs["X"], uv_flip_x_value.inputs[1])
    links.new(uv_separate.outputs["Y"], uv_flip_y_value.inputs[1])
    links.new(group_input.outputs["Flip X"], uv_flip_x_switch.inputs["Switch"])
    links.new(uv_separate.outputs["X"], uv_flip_x_switch.inputs["False"])
    links.new(uv_flip_x_value.outputs["Value"], uv_flip_x_switch.inputs["True"])
    links.new(group_input.outputs["Flip Y"], uv_flip_y_switch.inputs["Switch"])
    links.new(uv_separate.outputs["Y"], uv_flip_y_switch.inputs["False"])
    links.new(uv_flip_y_value.outputs["Value"], uv_flip_y_switch.inputs["True"])
    links.new(uv_flip_x_switch.outputs["Output"], uv_combine.inputs["X"])
    links.new(uv_flip_y_switch.outputs["Output"], uv_combine.inputs["Y"])
    links.new(uv_separate.outputs["Z"], uv_combine.inputs["Z"])
    links.new(uv_combine.outputs["Vector"], store_uv.inputs["Value"])
    links.new(offset_vector.outputs["Exists"], offset_vector_switch.inputs["Switch"])
    links.new(normal.outputs["Normal"], offset_vector_switch.inputs["False"])
    links.new(offset_vector.outputs["Attribute"], offset_vector_switch.inputs["True"])
    links.new(offset_vector_switch.outputs["Output"], offset_scale.inputs["Vector"])
    links.new(group_input.outputs["Offset"], offset_scale.inputs["Scale"])
    projected = store_uv.outputs["Geometry"]
    if contact:
        # Capture after clipping and carve, while corners still lie on the target.
        point = nodes.new("GeometryNodeInputPosition")
        point.location = (200.0, -650.0)
        point.parent = uv_store_frame
        store = nodes.new("GeometryNodeStoreNamedAttribute")
        store.location = (420.0, -560.0)
        store.parent = uv_store_frame
        store.domain = "POINT"
        store.data_type = "FLOAT_VECTOR"
        store.inputs["Name"].default_value = CONTACT_POSITION_ATTRIBUTE
        links.new(projected, store.inputs["Geometry"])
        links.new(point.outputs["Position"], store.inputs["Value"])
        projected = store.outputs["Geometry"]
    links.new(projected, set_position.inputs["Geometry"])
    links.new(offset_scale.outputs["Vector"], set_position.inputs["Offset"])
    links.new(flip_faces.outputs["Mesh"], set_normals.inputs["Mesh"])
    links.new(normal.outputs["Normal"], set_normals.inputs["Custom Normal"])
    links.new(set_normals.outputs["Mesh"], group_output.inputs["Geometry"])
    node_group["bam_decalit_version"] = NODE_GROUP_VERSION
    node_group["bam_decalit_mode"] = PROJECTION_MODE_TARGET


def _is_contact_projection(group):
    return bool(
        group is not None
        and group.bl_idname == "GeometryNodeTree"
        and group.get("bam_decalit_contact_projection")
        and group.get("bam_decalit_mode") == PROJECTION_MODE_TARGET
        and group.get("bam_decalit_version") == NODE_GROUP_VERSION
        and (group.name == CONTACT_GROUP_NAME or group.name.startswith(CONTACT_GROUP_NAME + "."))
    )


def _matches_projection_group(group, mode):
    return group is not None and not is_patch_preview(group) and (
        group.name == node_group_name_for_mode(mode)
        or (mode == PROJECTION_MODE_FAST and _is_drag_preview(group))
        or (mode == PROJECTION_MODE_TARGET and _is_contact_projection(group))
    )


def _is_drag_preview(group):
    return bool(
        group is not None and group.bl_idname == "GeometryNodeTree"
        and group.get("bam_decalit_mode") == PROJECTION_MODE_FAST
        and group.get("bam_decalit_drag_preview") == DRAG_PREVIEW_VERSION
        and group.get("bam_decalit_version") == FAST_NODE_GROUP_VERSION
    )


def _drag_preview_group():
    group = bpy.data.node_groups.get(PREVIEW_GROUP_NAME)
    if group is not None:
        if _is_drag_preview(group):
            return group
        for candidate in bpy.data.node_groups:
            if _is_drag_preview(candidate):
                return candidate
    group = bpy.data.node_groups.new(PREVIEW_GROUP_NAME, "GeometryNodeTree")
    _build_fast_projection_node_group(group, preview=True)
    group["bam_decalit_drag_preview"] = DRAG_PREVIEW_VERSION
    return group


def _sync_preview_range(modifier, cage, trim):
    # Match the final clipping prism. Untrimmed misses stay on the source
    # plane, so retain Simple's full ray length when trimming is disabled.
    distance = max(float(cage) * 2.0, 0.001) if trim and cage is not None else 1000.0
    if not _modifier_socket_float_matches(modifier, SOCKET_PREVIEW_RANGE, distance):
        set_modifier_socket_value(modifier, SOCKET_PREVIEW_RANGE, distance)


def _current_contact_projection(group):
    return _is_contact_projection(group) and group.get("bam_decalit_fold_guard", False)


def _ensure_contact_projection():
    group = bpy.data.node_groups.get(CONTACT_GROUP_NAME)
    if _current_contact_projection(group):
        return group
    if group is not None:
        # Blender appends a number when the name belongs to an unrelated tree.
        for candidate in bpy.data.node_groups:
            if _current_contact_projection(candidate):
                return candidate
    group = bpy.data.node_groups.new(CONTACT_GROUP_NAME, "GeometryNodeTree")
    _build_target_topology_node_group(group, contact=True)
    group["bam_decalit_contact_projection"] = True
    return group


def _sync_contact_projection(modifier, enabled):
    """Switch only this modifier. Legacy scenes can share the same projection across backends."""
    group = getattr(modifier, "node_group", None)
    if not _matches_projection_group(group, PROJECTION_MODE_TARGET):
        return
    if group.get("bam_decalit_version") != NODE_GROUP_VERSION:
        return
    if enabled and not _current_contact_projection(group):
        modifier.node_group = _ensure_contact_projection()
    elif not enabled and _is_contact_projection(group):
        modifier.node_group = ensure_projection_node_group(PROJECTION_MODE_TARGET)


def ensure_projection_node_group(projection_mode=None):
    mode = normalize_projection_mode(projection_mode)
    name = node_group_name_for_mode(mode)
    existing = bpy.data.node_groups.get(name)
    if existing:
        if existing.get("bam_decalit_version") != _node_group_version_for_mode(mode) or existing.get("bam_decalit_mode") != mode:
            return _replace_projection_node_group(existing, mode)
        return existing

    node_group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    if mode == PROJECTION_MODE_FAST:
        _build_fast_projection_node_group(node_group)
    elif mode == PROJECTION_MODE_VOLUME:
        build_volume_projection_node_group(
            node_group,
            projection_mode=PROJECTION_MODE_VOLUME,
            node_group_version=NODE_GROUP_VERSION,
            offset_vector_attribute=OFFSET_VECTOR_ATTRIBUTE,
            volume_normal_attribute=VOLUME_NORMAL_ATTRIBUTE,
        )
    else:
        _build_target_topology_node_group(node_group)

    return node_group


def _replace_projection_node_group(existing, projection_mode):
    mode = normalize_projection_mode(projection_mode)
    name = node_group_name_for_mode(mode)
    existing.name = f"{name}_Legacy"
    node_group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    if mode == PROJECTION_MODE_FAST:
        _build_fast_projection_node_group(node_group)
    elif mode == PROJECTION_MODE_VOLUME:
        build_volume_projection_node_group(
            node_group,
            projection_mode=PROJECTION_MODE_VOLUME,
            node_group_version=NODE_GROUP_VERSION,
            offset_vector_attribute=OFFSET_VECTOR_ATTRIBUTE,
            volume_normal_attribute=VOLUME_NORMAL_ATTRIBUTE,
        )
    else:
        _build_target_topology_node_group(node_group)
    existing.user_remap(node_group)
    if existing.users == 0:
        bpy.data.node_groups.remove(existing)
    return node_group


def projection_modifier_matches(
    decal,
    target,
    subdivide_level=3,
    offset=0.002,
    trim=False,
    projection_mode=None,
    cage=None,
    triangulate=True,
    backface=False,
    *, drag_preview=False,
):
    modifier = decal.modifiers.get(MODIFIER_NAME) if decal is not None else None
    if modifier is None or modifier.type != "NODES":
        return False
    node_group = modifier.node_group
    mode = normalize_projection_mode(projection_mode)
    if not _matches_projection_group(node_group, mode) or _is_drag_preview(node_group) != drag_preview:
        return False
    if node_group.get("bam_decalit_version") != _node_group_version_for_mode(mode):
        return False
    if not modifier_socket_exists(modifier, SOCKET_TARGET) or modifier_socket_value(modifier, SOCKET_TARGET) != target:
        return False
    if not modifier_socket_exists(modifier, SOCKET_SUBDIVIDE) or int(
        modifier_socket_value(modifier, SOCKET_SUBDIVIDE)
    ) != int(subdivide_level):
        return False
    if not modifier_socket_exists(modifier, SOCKET_OFFSET):
        return False
    if abs(float(modifier_socket_value(modifier, SOCKET_OFFSET)) - float(offset)) > 1e-9:
        return False
    if not modifier_socket_exists(modifier, SOCKET_TRIM) or bool(modifier_socket_value(modifier, SOCKET_TRIM)) != bool(
        trim
    ):
        return False
    backface_socket = backface_socket_identifier_for_mode(mode)
    if modifier_socket_exists(modifier, backface_socket) and bool(modifier_socket_value(modifier, backface_socket)) != bool(
        backface
    ):
        return False
    if (
        mode in {PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME}
        and cage is not None
        and modifier_socket_exists(modifier, SOCKET_CAGE)
    ):
        if abs(float(modifier_socket_value(modifier, SOCKET_CAGE)) - float(cage)) > 1e-9:
            return False
    if mode in {PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME}:
        if modifier_socket_exists(modifier, SOCKET_TRIANGULATE) and bool(
            modifier_socket_value(modifier, SOCKET_TRIANGULATE)
        ) != bool(triangulate):
            return False
        if modifier_socket_exists(modifier, SOCKET_FLIP_X) and bool(modifier_socket_value(modifier, SOCKET_FLIP_X)):
            return False
        if modifier_socket_exists(modifier, SOCKET_FLIP_Y) and bool(modifier_socket_value(modifier, SOCKET_FLIP_Y)):
            return False
    return True


def _normal_transfer_source_for_target(decal, target):
    target_name = decal.get(BAM_DECAL_TARGET_PROP) if decal is not None else None
    if target_name:
        original_target = bpy.data.objects.get(target_name)
        if original_target is not None and original_target.type == "MESH":
            return original_target
    if target is not None and getattr(target, "type", None) == "MESH":
        return target
    return None


def _modifier_index(obj, modifier):
    try:
        return list(obj.modifiers).index(modifier)
    except ValueError:
        return -1


def _ensure_modifier_after(obj, modifier, previous_modifier):
    if modifier is None or previous_modifier is None or not hasattr(obj.modifiers, "move"):
        return
    modifier_index = _modifier_index(obj, modifier)
    previous_index = _modifier_index(obj, previous_modifier)
    if modifier_index < 0 or previous_index < 0 or modifier_index > previous_index:
        return
    obj.modifiers.move(modifier_index, previous_index)


def _ensure_vertex_group_name(obj, name):
    if obj is None or not name:
        return None
    group = obj.vertex_groups.get(name)
    if group is None:
        group = obj.vertex_groups.new(name=name)
    return group


def normal_transfer_modifier_matches(decal, source, vertex_group="", mix_mode=None):
    modifier = decal.modifiers.get(DATA_TRANSFER_MODIFIER_NAME) if decal is not None else None
    if modifier is None or modifier.type != "DATA_TRANSFER":
        return False
    mix_mode = normalize_normal_transfer_mix_mode(mix_mode)
    return bool(
        modifier.object == source
        and getattr(modifier, "vertex_group", "") == str(vertex_group or "")
        and modifier.use_loop_data
        and set(modifier.data_types_loops) == {"CUSTOM_NORMAL"}
        and modifier.loop_mapping == "NEAREST_POLYNOR"
        and normalize_normal_transfer_mix_mode(modifier.mix_mode) == mix_mode
        and abs(float(modifier.mix_factor) - 1.0) <= 1e-9
    )


def ensure_normal_transfer_modifier(decal, source, after_modifier=None, vertex_group="", mix_mode=None):
    if decal is None or source is None or getattr(source, "type", None) != "MESH":
        return None
    vertex_group = str(vertex_group or "")
    mix_mode = normalize_normal_transfer_mix_mode(mix_mode)
    if vertex_group:
        _ensure_vertex_group_name(decal, vertex_group)
    modifier = decal.modifiers.get(DATA_TRANSFER_MODIFIER_NAME)
    if modifier is None or modifier.type != "DATA_TRANSFER":
        if modifier is not None:
            decal.modifiers.remove(modifier)
        modifier = decal.modifiers.new(DATA_TRANSFER_MODIFIER_NAME, "DATA_TRANSFER")
    if (normal_transfer_modifier_matches(decal, source, vertex_group, mix_mode)
            and modifier.use_object_transform and not modifier.use_vert_data
            and not modifier.use_edge_data and not modifier.use_poly_data
            and not getattr(modifier, "invert_vertex_group", False)):
        _ensure_modifier_after(decal, modifier, after_modifier)
        return modifier
    modifier.object = source
    modifier.use_object_transform = True
    modifier.use_vert_data = False
    modifier.use_edge_data = False
    modifier.use_loop_data = True
    modifier.use_poly_data = False
    modifier.data_types_loops = {"CUSTOM_NORMAL"}
    modifier.loop_mapping = "NEAREST_POLYNOR"
    modifier.mix_mode = data_transfer_modifier_mix_mode(mix_mode)
    modifier.mix_factor = 1.0
    if hasattr(modifier, "vertex_group"):
        modifier.vertex_group = vertex_group
    if hasattr(modifier, "invert_vertex_group"):
        modifier.invert_vertex_group = False
    _ensure_modifier_after(decal, modifier, after_modifier)
    return modifier


def remove_normal_transfer_modifier(decal):
    modifier = decal.modifiers.get(DATA_TRANSFER_MODIFIER_NAME) if decal is not None else None
    if modifier is not None:
        decal.modifiers.remove(modifier)
        return True
    return False


def normal_transfer_node_group_name(mix_mode=None, vertex_group="", *, local_preview=False):
    suffix = "_VolumeMask" if str(vertex_group or "") else ""
    if local_preview:
        suffix += "_Drag"
    mode = normalize_normal_transfer_mix_mode(mix_mode).title()
    return f"{NORMAL_TRANSFER_NODE_GROUP_PREFIX}_{mode}{suffix}_v{NORMAL_TRANSFER_NODE_GROUP_VERSION}"


def _sample_target_corner_normal(nodes, links, target_socket, *, local_preview=False):
    """Return a decal-local normal and validity field evaluated at each decal corner."""
    def make(kind, x, y):
        node = nodes.new(kind)
        node.location = (x, y)
        node.width = 170
        return node

    def unit(vector, x, y):
        node = make("ShaderNodeVectorMath", x, y)
        node.operation = "NORMALIZE"
        links.new(vector, node.inputs[0])
        return node.outputs["Vector"]

    # Capture the evaluated split normals before transforming the mesh. A
    # relative Object Info alone can change custom normals under scale.
    target = make("GeometryNodeObjectInfo", -2360, 190)
    target.transform_space = "ORIGINAL"
    links.new(target_socket, target.inputs["Object"])
    position = make("GeometryNodeInputPosition", -2360, -310)
    original = make("GeometryNodeInputNormal", -2360, -180)
    if not local_preview:
        capture = make("GeometryNodeCaptureAttribute", -2100, 190)
        capture.domain = "CORNER"
        capture.capture_items.new("VECTOR", "Normal")
        links.new(target.outputs["Geometry"], capture.inputs["Geometry"])
        links.new(original.outputs["Normal"], capture.inputs["Normal"])

        # Preserve world-space distances for non-uniform scale and shear.
        move = make("FunctionNodeTransformPoint", -2100, -105)
        links.new(position.outputs["Position"], move.inputs[0])
        links.new(target.outputs["Transform"], move.inputs["Transform"])
        world = make("GeometryNodeSetPosition", -1780, 190)
        links.new(capture.outputs["Geometry"], world.inputs["Geometry"])
        links.new(move.outputs[0], world.inputs["Position"])

    inverse = make("FunctionNodeInvertMatrix", -2100, -345)
    transpose = make("FunctionNodeTransposeMatrix", -1860, -345)
    links.new(target.outputs["Transform"], inverse.inputs["Matrix"])
    links.new(inverse.outputs["Matrix"], transpose.inputs["Matrix"])
    normal = make("FunctionNodeTransformDirection", -1530, -110)
    links.new(transpose.outputs["Matrix"], normal.inputs["Transform"])
    world_normal = unit(normal.outputs["Direction"], -1300, -110)

    # Fast and Volume use their current position when there is no contact layer.
    self_object = make("GeometryNodeSelfObject", -2360, -1000)
    decal = make("GeometryNodeObjectInfo", -2080, -1000)
    decal.transform_space = "ORIGINAL"
    links.new(self_object.outputs[0], decal.inputs["Object"])
    contact = make("GeometryNodeInputNamedAttribute", -2350, -560)
    contact.data_type = "FLOAT_VECTOR"
    contact.inputs["Name"].default_value = CONTACT_POSITION_ATTRIBUTE
    point = make("GeometryNodeSwitch", -2080, -570)
    point.input_type = "VECTOR"
    links.new(contact.outputs["Exists"], point.inputs["Switch"])
    links.new(contact.outputs["Attribute"], point.inputs["True"])
    links.new(position.outputs["Position"], point.inputs["False"])

    # A tiny step toward this face disambiguates coincident sharp-edge corners.
    center = make("GeometryNodeFieldOnDomain", -1820, -730)
    center.domain = "FACE"
    center.data_type = "FLOAT_VECTOR"
    links.new(point.outputs[0], center.inputs["Value"])
    inset = make("ShaderNodeMix", -1525, -550)
    inset.data_type = "VECTOR"
    inset.inputs[0].default_value = NORMAL_SAMPLE_INSET
    links.new(point.outputs[0], inset.inputs[4])
    links.new(center.outputs["Value"], inset.inputs[5])
    query = make("FunctionNodeTransformPoint", -1225, -545)
    links.new(inset.outputs[1], query.inputs[0])
    links.new(decal.outputs["Transform"], query.inputs["Transform"])
    sample = make("GeometryNodeSampleNearestSurface", -920, 160)
    sample.data_type = "FLOAT_VECTOR"
    if local_preview:
        # A similarity transform preserves nearest faces. Transform only the
        # queries and sampled split normals, keeping the original mesh BVH.
        to_target = make("FunctionNodeTransformPoint", -1140, -330)
        links.new(query.outputs[0], to_target.inputs[0])
        links.new(inverse.outputs["Matrix"], to_target.inputs["Transform"])
        links.new(target.outputs["Geometry"], sample.inputs["Mesh"])
        links.new(original.outputs["Normal"], sample.inputs["Value"])
        links.new(to_target.outputs[0], sample.inputs["Sample Position"])
        links.new(sample.outputs["Value"], normal.inputs["Direction"])
        sampled = world_normal
    else:
        links.new(capture.outputs["Normal"], normal.inputs["Direction"])
        links.new(world.outputs["Geometry"], sample.inputs["Mesh"])
        links.new(world_normal, sample.inputs["Value"])
        links.new(query.outputs[0], sample.inputs["Sample Position"])
        sampled = sample.outputs["Value"]

    # World to decal normal space is the transpose of the decal matrix.
    local = make("FunctionNodeTransposeMatrix", -870, -600)
    links.new(decal.outputs["Transform"], local.inputs["Matrix"])
    back = make("FunctionNodeTransformDirection", -620, 70)
    links.new(sampled, back.inputs["Direction"])
    links.new(local.outputs["Matrix"], back.inputs["Transform"])
    result = unit(back.outputs["Direction"], -380, 80)
    valid = make("FunctionNodeBooleanMath", -580, -270)
    valid.operation = "AND"
    links.new(inverse.outputs["Invertible"], valid.inputs[0])
    links.new(sample.outputs["Is Valid"], valid.inputs[1])
    return result, valid.outputs[0]



def _normal_transfer_custom_normal_output(nodes, links, sampled_normal, mix_mode):
    mix_mode = normalize_normal_transfer_mix_mode(mix_mode)
    if mix_mode in {"REPLACE", "MIX"}:
        return sampled_normal
    current_normal = nodes.new("GeometryNodeInputNormal")
    current_normal.location = (40.0, -220.0)
    combine = nodes.new("ShaderNodeVectorMath")
    combine.location = (260.0, -80.0)
    combine.operation = {
        "ADD": "ADD",
        "SUBTRACT": "SUBTRACT",
        "MULTIPLY": "MULTIPLY",
    }[mix_mode]
    links.new(current_normal.outputs["Normal"], combine.inputs[0])
    links.new(sampled_normal, combine.inputs[1])
    normalize = nodes.new("ShaderNodeVectorMath")
    normalize.location = (460.0, -80.0)
    normalize.operation = "NORMALIZE"
    links.new(combine.outputs["Vector"], normalize.inputs[0])
    return normalize.outputs["Vector"]


def build_normal_transfer_node_group(mix_mode=None, vertex_group="", *, local_preview=False):
    mix_mode = normalize_normal_transfer_mix_mode(mix_mode)
    vertex_group = str(vertex_group or "")
    name = normal_transfer_node_group_name(mix_mode, vertex_group, local_preview=local_preview)
    node_group = bpy.data.node_groups.new(name, "GeometryNodeTree")
    geometry_input = _new_socket(node_group, "Geometry", "INPUT", "NodeSocketGeometry")
    target_input = _new_socket(node_group, "Target", "INPUT", "NodeSocketObject")
    geometry_output = _new_socket(node_group, "Geometry", "OUTPUT", "NodeSocketGeometry")

    nodes = node_group.nodes
    links = node_group.links
    group_input = nodes.new("NodeGroupInput")
    group_input.location = (-2640.0, 500.0)
    group_output = nodes.new("NodeGroupOutput")
    group_output.location = (1570.0, 500.0)
    sampled, valid = _sample_target_corner_normal(
        nodes, links, group_input.outputs[target_input.identifier], local_preview=local_preview,
    )
    custom_normal = _normal_transfer_custom_normal_output(nodes, links, sampled, mix_mode)
    if vertex_group:
        weight = nodes.new("GeometryNodeInputNamedAttribute")
        weight.location = (-100.0, -560.0)
        weight.data_type = "FLOAT"
        weight.inputs["Name"].default_value = vertex_group
        compare = nodes.new("ShaderNodeMath")
        compare.location = (140.0, -560.0)
        compare.operation = "GREATER_THAN"
        compare.inputs[1].default_value = 0.5
        links.new(weight.outputs["Attribute"], compare.inputs[0])
        masked = nodes.new("FunctionNodeBooleanMath")
        masked.location = (370.0, -470.0)
        masked.operation = "AND"
        links.new(valid, masked.inputs[0])
        links.new(compare.outputs["Value"], masked.inputs[1])
        valid = masked.outputs[0]

    current = nodes.new("GeometryNodeInputNormal")
    current.location = (600.0, -300.0)
    switch = nodes.new("GeometryNodeSwitch")
    switch.location = (800.0, 160.0)
    switch.input_type = "VECTOR"
    links.new(valid, switch.inputs["Switch"])
    links.new(current.outputs["Normal"], switch.inputs["False"])
    links.new(custom_normal, switch.inputs["True"])

    set_normal = nodes.new("GeometryNodeSetMeshNormal")
    set_normal.location = (1050.0, 500.0)
    set_normal.mode = "FREE"
    set_normal.domain = "CORNER"
    links.new(group_input.outputs[geometry_input.identifier], set_normal.inputs["Mesh"])
    links.new(switch.outputs[0], set_normal.inputs["Custom Normal"])
    remove = nodes.new("GeometryNodeRemoveAttribute")
    remove.location = (1310.0, 500.0)
    remove.inputs["Name"].default_value = CONTACT_POSITION_ATTRIBUTE
    links.new(set_normal.outputs["Mesh"], remove.inputs["Geometry"])
    links.new(remove.outputs["Geometry"], group_output.inputs[geometry_output.identifier])
    node_group["bam_decalit_normal_transfer_mix_mode"] = mix_mode
    node_group["bam_decalit_normal_transfer_vertex_group"] = vertex_group
    node_group["bam_decalit_version"] = NORMAL_TRANSFER_NODE_GROUP_VERSION
    return node_group


def _normal_transfer_group_matches(group, name, mix_mode, vertex_group):
    return (
        group is not None
        and (group.name == name or group.name.startswith(name + "."))
        and group.bl_idname == "GeometryNodeTree"
        and group.get("bam_decalit_version") == NORMAL_TRANSFER_NODE_GROUP_VERSION
        and group.get("bam_decalit_normal_transfer_mix_mode") == mix_mode
        and group.get("bam_decalit_normal_transfer_vertex_group", "") == vertex_group
    )


def ensure_normal_transfer_node_group(mix_mode=None, vertex_group="", *, local_preview=False):
    mix_mode = normalize_normal_transfer_mix_mode(mix_mode)
    vertex_group = str(vertex_group or "")
    name = normal_transfer_node_group_name(mix_mode, vertex_group, local_preview=local_preview)
    existing = bpy.data.node_groups.get(name)
    if _normal_transfer_group_matches(existing, name, mix_mode, vertex_group):
        return existing
    # Never unlink a shared group to free its name. Blender numbers collisions.
    if existing is not None:
        for group in bpy.data.node_groups:
            if _normal_transfer_group_matches(group, name, mix_mode, vertex_group):
                return group
    return build_normal_transfer_node_group(mix_mode, vertex_group, local_preview=local_preview)


def _node_group_input_identifier(node_group, name):
    for item in node_group.interface.items_tree:
        if getattr(item, "item_type", None) == "SOCKET" and item.in_out == "INPUT" and item.name == name:
            return item.identifier
    return None


def normal_transfer_node_modifier_matches(decal, source, mix_mode=None, vertex_group=""):
    modifier = decal.modifiers.get(NORMAL_TRANSFER_NODE_MODIFIER_NAME) if decal is not None else None
    if modifier is None or modifier.type != "NODES" or modifier.node_group is None:
        return False
    mix_mode = normalize_normal_transfer_mix_mode(mix_mode)
    target_socket = _node_group_input_identifier(modifier.node_group, "Target")
    return bool(
        _normal_transfer_group_matches(
            modifier.node_group, normal_transfer_node_group_name(mix_mode, vertex_group), mix_mode, str(vertex_group or "")
        )
        and target_socket
        and modifier_socket_value(modifier, target_socket, None) == source
    )


def can_use_local_raycast(decal, target):
    # Relative reflections reverse winding. Retain the standard raycaster for
    # those and for singular transforms.
    return (target is not None and target.type == 'MESH'
            and target.matrix_world.to_3x3().determinant() * decal.matrix_world.to_3x3().determinant() > 0)


def uniform_target_metric(matrix):
    axes = matrix.to_3x3().col
    scale_sq = axes[0].length_squared
    tolerance = scale_sq * 1e-6
    return (scale_sq > 1e-16 and all(abs(axis.length_squared - scale_sq) <= tolerance for axis in axes)
            and all(abs(axes[i].dot(axes[j])) <= tolerance for i, j in ((0, 1), (0, 2), (1, 2))))


def ensure_normal_transfer_node_modifier(decal, source, after_modifier=None, mix_mode=None, vertex_group="", *, local_preview=False):
    if decal is None or source is None or getattr(source, "type", None) != "MESH":
        return None
    mix_mode = normalize_normal_transfer_mix_mode(mix_mode)
    preview = local_preview or _is_drag_preview(getattr(after_modifier, "node_group", None))
    local_preview = preview and uniform_target_metric(source.matrix_world)
    node_group = ensure_normal_transfer_node_group(mix_mode, vertex_group, local_preview=local_preview)
    modifier = decal.modifiers.get(NORMAL_TRANSFER_NODE_MODIFIER_NAME)
    if modifier is None or modifier.type != "NODES":
        if modifier is not None:
            decal.modifiers.remove(modifier)
        modifier = decal.modifiers.new(NORMAL_TRANSFER_NODE_MODIFIER_NAME, "NODES")
    if modifier.node_group != node_group:
        modifier.node_group = node_group
    target_socket = _node_group_input_identifier(node_group, "Target")
    if target_socket and modifier_socket_value(modifier, target_socket, None) != source:
        set_modifier_socket_value(modifier, target_socket, source)
    _ensure_modifier_after(decal, modifier, after_modifier)
    return modifier


def remove_normal_transfer_node_modifier(decal):
    modifier = decal.modifiers.get(NORMAL_TRANSFER_NODE_MODIFIER_NAME) if decal is not None else None
    if modifier is not None:
        decal.modifiers.remove(modifier)
        return True
    return False


def ensure_normal_transfer(
    decal,
    source,
    after_modifier=None,
    vertex_group="",
    mix_mode=None,
    backend=None,
):
    backend = normalize_normal_transfer_backend(backend)
    if after_modifier is None and decal is not None:
        after_modifier = decal.modifiers.get(MODIFIER_NAME)
    use_contact = backend == NORMAL_TRANSFER_BACKEND_GEOMETRY_NODES and getattr(source, "type", None) == "MESH"
    _sync_contact_projection(after_modifier, use_contact)
    if backend == NORMAL_TRANSFER_BACKEND_GEOMETRY_NODES:
        remove_normal_transfer_modifier(decal)
        return ensure_normal_transfer_node_modifier(
            decal,
            source,
            after_modifier=after_modifier,
            mix_mode=mix_mode,
            vertex_group=vertex_group,
        )
    remove_normal_transfer_node_modifier(decal)
    return ensure_normal_transfer_modifier(
        decal,
        source,
        after_modifier=after_modifier,
        vertex_group=vertex_group,
        mix_mode=mix_mode,
    )


def add_projection_modifier(
    decal,
    target,
    subdivide_level=3,
    offset=0.002,
    trim=False,
    carve_cutter=None,
    projection_mode=None,
    cage=None,
    material=None,
    triangulate=True,
    backface=False,
    *, drag_preview=False,
):
    mode = normalize_projection_mode(projection_mode)
    if not decal.get(BAM_DECAL_TARGET_PROP) and target is not None and getattr(target, "type", None) == "MESH":
        decal[BAM_DECAL_TARGET_PROP] = target.name
    backend = normal_transfer_backend_from_decal(decal)
    if mode == PROJECTION_MODE_FAST and drag_preview:
        node_group = _drag_preview_group()
    elif mode == PROJECTION_MODE_TARGET and backend == NORMAL_TRANSFER_BACKEND_GEOMETRY_NODES:
        node_group = _ensure_contact_projection()
    else:
        node_group = ensure_projection_node_group(mode)
    modifier = decal.modifiers.get(MODIFIER_NAME)
    if modifier is None:
        modifier = decal.modifiers.new(MODIFIER_NAME, "NODES")
    if modifier.node_group != node_group:
        modifier.node_group = node_group
    set_modifier_socket_value(modifier, SOCKET_TARGET, target)
    set_modifier_socket_value(modifier, SOCKET_SUBDIVIDE, int(subdivide_level))
    set_modifier_socket_value(modifier, SOCKET_OFFSET, effective_projection_offset(decal, offset))
    set_modifier_socket_value(modifier, SOCKET_TRIM, bool(trim))
    if drag_preview:
        _sync_preview_range(modifier, cage, trim)
    backface_socket = backface_socket_identifier_for_mode(mode)
    if modifier_socket_exists(modifier, backface_socket):
        set_modifier_socket_value(modifier, backface_socket, bool(backface))
    if not modifier_socket_exists(modifier, SOCKET_CARVE):
        set_modifier_socket_value(modifier, SOCKET_CARVE, True)
    set_modifier_socket_value(modifier, SOCKET_CARVE_CUTTER, carve_cutter)
    if mode in {PROJECTION_MODE_TARGET, PROJECTION_MODE_VOLUME}:
        if cage is None:
            cage = getattr(decal, "bam_decalit_cage", decal.get("bam_decalit_cage", 0.002))
        if modifier_socket_exists(modifier, SOCKET_CAGE):
            set_modifier_socket_value(modifier, SOCKET_CAGE, float(cage))
        if material is None and decal.data is not None and decal.data.materials:
            material = decal.data.materials[0]
        if modifier_socket_exists(modifier, SOCKET_DECAL_MATERIAL):
            set_modifier_socket_value(modifier, SOCKET_DECAL_MATERIAL, material)
        if modifier_socket_exists(modifier, SOCKET_TRIANGULATE):
            set_modifier_socket_value(modifier, SOCKET_TRIANGULATE, bool(triangulate))
        if modifier_socket_exists(modifier, SOCKET_FLIP_X):
            set_modifier_socket_value(modifier, SOCKET_FLIP_X, False)
        if modifier_socket_exists(modifier, SOCKET_FLIP_Y):
            set_modifier_socket_value(modifier, SOCKET_FLIP_Y, False)
    sync_projection_move_sockets(modifier, decal, mode)
    decal[PROJECTION_MODE_PROP] = mode
    normal_transfer_group = VOLUME_NORMAL_TRANSFER_VERTEX_GROUP if mode == PROJECTION_MODE_VOLUME else ""
    ensure_normal_transfer(
        decal,
        _normal_transfer_source_for_target(decal, target),
        after_modifier=modifier,
        vertex_group=normal_transfer_group,
        mix_mode=normal_transfer_mix_mode_from_decal(decal),
        backend=backend,
    )
    return modifier


def set_projection_carve_objects(decal, carve_cutter=None):
    modifier = decal.modifiers.get(MODIFIER_NAME) if decal is not None else None
    if modifier is None or modifier.type != "NODES":
        return None
    mode = projection_mode_from_decal(decal)
    if not _matches_projection_group(modifier.node_group, mode):
        modifier.node_group = ensure_projection_node_group(mode)
    if modifier_socket_value(modifier, SOCKET_CARVE_CUTTER, None) != carve_cutter:
        set_modifier_socket_value(modifier, SOCKET_CARVE_CUTTER, carve_cutter)
    return modifier


def ensure_projection_modifier(
    decal,
    target,
    subdivide_level=3,
    offset=0.002,
    trim=False,
    projection_mode=None,
    cage=None,
    triangulate=True,
    backface=False,
    *, drag_preview=False,
):
    mode = normalize_projection_mode(projection_mode)
    if drag_preview:
        drag_preview = mode == PROJECTION_MODE_FAST and can_use_local_raycast(decal, target)
    actual_offset = effective_projection_offset(decal, offset)
    if projection_modifier_matches(decal, target, subdivide_level, actual_offset, trim, mode, cage, triangulate, backface,
                                   drag_preview=drag_preview):
        modifier = decal.modifiers.get(MODIFIER_NAME)
        if drag_preview:
            _sync_preview_range(modifier, cage, trim)
        sync_projection_move_sockets(modifier, decal, mode)
        normal_transfer_group = VOLUME_NORMAL_TRANSFER_VERTEX_GROUP if mode == PROJECTION_MODE_VOLUME else ""
        ensure_normal_transfer(
            decal,
            _normal_transfer_source_for_target(decal, target),
            after_modifier=modifier,
            vertex_group=normal_transfer_group,
            mix_mode=normal_transfer_mix_mode_from_decal(decal),
            backend=normal_transfer_backend_from_decal(decal),
        )
        return modifier
    return add_projection_modifier(
        decal,
        target,
        subdivide_level,
        offset,
        trim,
        projection_mode=mode,
        cage=cage,
        triangulate=triangulate,
        backface=backface,
        drag_preview=drag_preview,
    )
