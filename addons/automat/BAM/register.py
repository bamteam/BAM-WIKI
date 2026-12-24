import bpy

# Global dictionary for tracking class registrations
registered_classes = set()


def _get_registered_blender_class(cls):
    try:
        return getattr(bpy.types, cls.__name__, None)
    except Exception:
        return None


def _try_unregister_class(cls):
    try:
        bpy.utils.unregister_class(cls)
        return True
    except Exception:
        return False


def register_class(cls):
    registered_cls = _get_registered_blender_class(cls)
    if registered_cls is cls:
        registered_classes.add(cls.__name__)
        return
    if registered_cls is not None:
        _try_unregister_class(registered_cls)
    elif cls.__name__ in registered_classes:
        _try_unregister_class(cls)

    bpy.utils.register_class(cls)
    registered_classes.add(cls.__name__)


def unregister_class(cls):
    registered_cls = _get_registered_blender_class(cls)
    if registered_cls is not None:
        _try_unregister_class(registered_cls)
    elif cls.__name__ in registered_classes:
        _try_unregister_class(cls)
    registered_classes.discard(cls.__name__)
