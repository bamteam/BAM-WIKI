from bl_ui.space_statusbar import STATUSBAR_HT_header


_KEY_ICONS = {
    "G": "EVENT_G",
    "S": "EVENT_S",
    "R": "EVENT_R",
    "LMB": "MOUSE_LMB",
    "MMB": "MOUSE_MMB",
    "RMB": "MOUSE_RMB",
    "Enter": "EVENT_RETURN",
    "Esc": "EVENT_ESC",
}
_ACTION_ICONS = {
    "Move": "EMPTY_ARROWS",
    "Move on Surface": "SNAP_ON",
    "Lock/Toggle Move": "EMPTY_ARROWS",
    "Scale": "CON_SIZELIKE",
    "Rotate": "GESTURE_ROTATE",
    "Gizmo": "GIZMO",
    "Duplicate": "DUPLICATE",
    "Align": "ORIENTATION_NORMAL",
    "Reposition": "CURSOR",
    "Axis": "ORIENTATION_LOCAL",
    "Auto Axis": "ORIENTATION_LOCAL",
    "Snap": "SNAP_ON",
    "Depth": "MOD_SOLIDIFY",
    "Offset": "CON_TRANSLIKE",
    "Subdivide": "MOD_SUBSURF",
    "Add Point": "ADD",
    "Restore": "LOOP_BACK",
    "Apply Carve": "CHECKMARK",
    "Apply": "CHECKMARK",
    "Confirm": "CHECKMARK",
    "Cancel": "CANCEL",
}
_status_hints = {}


def _draw_status_bar(header, context):
    hints = _status_hints.get(_workspace_key(context.workspace)) if context.workspace else None
    if hints is None:
        STATUSBAR_HT_header._draw_orig(header, context)
        return

    layout = header.layout
    layout.label(text="Decal IT Add-on", icon="IMAGE_DATA")
    width = context.region.width / (context.preferences.system.ui_scale or 1.0)
    compact = width < 1120
    labeled_keys = {"G", "S", "R"} if width >= 880 else {"G"}
    groups = layout.row(align=True) if compact else layout
    for key, action in hints[1]:
        row = groups.row(align=True)
        icon = _ACTION_ICONS.get(action, "NONE")
        if compact:
            label = f"{key} {action}" if len(hints[1]) <= 6 or key in labeled_keys else key
            row.label(text=label, icon=icon)
            groups.separator(factor=0.45, type="SPACE")
            continue
        if key in _KEY_ICONS:
            row.label(text="", icon=_KEY_ICONS[key])
            row.separator(factor=0.8 if key == "Esc" else 0.45, type="SPACE")
        else:
            row.label(text=key)
        row.label(text=action, icon=icon)

    layout.separator_spacer()
    layout.template_reports_banner()
    layout.template_running_jobs()
    layout.separator_spacer()
    info = layout.row()
    info.alignment = "RIGHT"
    info.template_status_info()


def _workspace_key(workspace):
    return workspace.as_pointer() if hasattr(workspace, "as_pointer") else id(workspace)


def set_status_hints(workspace, text):
    workspace_id = _workspace_key(workspace)
    if text is None:
        previous = _status_hints.pop(workspace_id, None)
        if previous is not None:
            workspace.status_text_set(_draw_status_bar if _status_hints else None)
        return
    hints = tuple(tuple(part.split(": ", 1)) for part in text.split("   "))
    _status_hints[workspace_id] = (workspace, hints)
    workspace.status_text_set(_draw_status_bar)


def clear_status_hints():
    workspaces = tuple(workspace for workspace, _hints in _status_hints.values())
    _status_hints.clear()
    for workspace in workspaces:
        try:
            workspace.status_text_set(None)
        except ReferenceError:
            continue
