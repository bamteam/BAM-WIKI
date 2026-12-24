import bpy


def _new_socket(node_group, name, in_out, socket_type):
    return node_group.interface.new_socket(
        name=name,
        in_out=in_out,
        socket_type=socket_type,
    )


def _set_default(socket, value):
    if hasattr(socket, "default_value"):
        socket.default_value = value


def _new_math_node(nodes, operation, location, second_value=None):
    node = nodes.new("ShaderNodeMath")
    node.operation = operation
    node.location = location
    if second_value is not None:
        node.inputs[1].default_value = second_value
    return node


def _set_mesh_normal_node(nodes, location):
    node = nodes.new("GeometryNodeSetMeshNormal")
    node.location = location
    node.mode = "TANGENT_SPACE"
    node.domain = "CORNER"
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


def build_volume_projection_node_group(
    node_group,
    *,
    projection_mode,
    node_group_version,
    offset_vector_attribute,
    volume_normal_attribute,
):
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

    nodes = node_group.nodes
    links = node_group.links

    group_input = nodes.new("NodeGroupInput")
    group_input.location = (-2020.0, 240.0)
    group_output = nodes.new("NodeGroupOutput")
    group_output.location = (2500.0, 240.0)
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
    offset_vector.inputs["Name"].default_value = offset_vector_attribute
    fallback_normal = nodes.new("GeometryNodeInputNormal")
    fallback_normal.location = (840.0, -300.0)
    offset_vector_switch = nodes.new("GeometryNodeSwitch")
    offset_vector_switch.location = (1060.0, -80.0)
    offset_vector_switch.input_type = "VECTOR"
    offset_scale = nodes.new("ShaderNodeVectorMath")
    offset_scale.operation = "SCALE"
    offset_scale.location = (1260.0, -80.0)
    set_position = nodes.new("GeometryNodeSetPosition")
    set_position.location = (1460.0, 220.0)

    custom_normal = nodes.new("GeometryNodeInputNamedAttribute")
    custom_normal.location = (1640.0, -80.0)
    custom_normal.data_type = "FLOAT_VECTOR"
    custom_normal.inputs["Name"].default_value = volume_normal_attribute
    custom_normal_switch = nodes.new("GeometryNodeSwitch")
    custom_normal_switch.location = (1840.0, -80.0)
    custom_normal_switch.input_type = "VECTOR"
    flip_faces = _flip_faces_against_reference(
        nodes,
        links,
        set_position.outputs["Geometry"],
        custom_normal_switch.outputs["Output"],
        (1960.0, 220.0),
    )
    set_normals = _set_mesh_normal_node(nodes, (2240.0, 220.0))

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
    for node in (offset_vector, fallback_normal, offset_vector_switch, offset_scale):
        node.parent = offset_frame
    for node in (set_position,):
        node.parent = apply_offset_frame
    for node in (custom_normal, custom_normal_switch, set_normals):
        node.parent = normal_frame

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
    links.new(fallback_normal.outputs["Normal"], offset_vector_switch.inputs["False"])
    links.new(offset_vector.outputs["Attribute"], offset_vector_switch.inputs["True"])
    links.new(offset_vector_switch.outputs["Output"], offset_scale.inputs["Vector"])
    links.new(group_input.outputs["Offset"], offset_scale.inputs["Scale"])
    links.new(store_uv.outputs["Geometry"], set_position.inputs["Geometry"])
    links.new(offset_scale.outputs["Vector"], set_position.inputs["Offset"])
    links.new(flip_faces.outputs["Mesh"], set_normals.inputs["Mesh"])
    links.new(custom_normal.outputs["Exists"], custom_normal_switch.inputs["Switch"])
    links.new(fallback_normal.outputs["Normal"], custom_normal_switch.inputs["False"])
    links.new(custom_normal.outputs["Attribute"], custom_normal_switch.inputs["True"])
    links.new(custom_normal_switch.outputs["Output"], set_normals.inputs["Custom Normal"])
    links.new(set_normals.outputs["Mesh"], group_output.inputs["Geometry"])

    node_group["bam_decalit_version"] = node_group_version
    node_group["bam_decalit_mode"] = projection_mode
