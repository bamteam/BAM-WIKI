from mathutils import Matrix, Vector


EPSILON = 1e-6


def _fallback_tangent(normal):
    axis = Vector((1.0, 0.0, 0.0))
    if abs(normal.dot(axis)) > 0.95:
        axis = Vector((0.0, 1.0, 0.0))
    tangent = axis - normal * axis.dot(normal)
    tangent.normalize()
    return tangent


def surface_matrix(location, normal, up_hint=None):
    z_axis = Vector(normal)
    if z_axis.length < EPSILON:
        z_axis = Vector((0.0, 0.0, 1.0))
    z_axis.normalize()

    if up_hint is None or Vector(up_hint).length < EPSILON:
        y_axis = _fallback_tangent(z_axis)
    else:
        hint = Vector(up_hint)
        hint.normalize()
        y_axis = hint - z_axis * hint.dot(z_axis)
        if y_axis.length < EPSILON:
            y_axis = _fallback_tangent(z_axis)
        else:
            y_axis.normalize()

    x_axis = y_axis.cross(z_axis)
    if x_axis.length < EPSILON:
        x_axis = _fallback_tangent(z_axis)
    else:
        x_axis.normalize()
    y_axis = z_axis.cross(x_axis)
    y_axis.normalize()

    loc = Vector(location)
    return Matrix(
        (
            (x_axis.x, y_axis.x, z_axis.x, loc.x),
            (x_axis.y, y_axis.y, z_axis.y, loc.y),
            (x_axis.z, y_axis.z, z_axis.z, loc.z),
            (0.0, 0.0, 0.0, 1.0),
        )
    )


def surface_matrix_preserving_tangent(location, normal, previous_matrix=None, fallback_up_hint=None):
    if previous_matrix is None:
        return surface_matrix(location, normal, fallback_up_hint)

    z_axis = Vector(normal)
    if z_axis.length < EPSILON:
        z_axis = Vector((0.0, 0.0, 1.0))
    z_axis.normalize()

    previous_y = previous_matrix.to_3x3() @ Vector((0.0, 1.0, 0.0))
    y_axis = previous_y - z_axis * previous_y.dot(z_axis)

    if y_axis.length < EPSILON:
        previous_x = previous_matrix.to_3x3() @ Vector((1.0, 0.0, 0.0))
        x_axis = previous_x - z_axis * previous_x.dot(z_axis)
        if x_axis.length < EPSILON:
            return surface_matrix(location, normal, fallback_up_hint)
        x_axis.normalize()
        y_axis = z_axis.cross(x_axis)
    else:
        y_axis.normalize()
        x_axis = y_axis.cross(z_axis)

    if x_axis.length < EPSILON:
        return surface_matrix(location, normal, fallback_up_hint)

    x_axis.normalize()
    y_axis = z_axis.cross(x_axis)
    y_axis.normalize()

    loc = Vector(location)
    return Matrix(
        (
            (x_axis.x, y_axis.x, z_axis.x, loc.x),
            (x_axis.y, y_axis.y, z_axis.y, loc.y),
            (x_axis.z, y_axis.z, z_axis.z, loc.z),
            (0.0, 0.0, 0.0, 1.0),
        )
    )
