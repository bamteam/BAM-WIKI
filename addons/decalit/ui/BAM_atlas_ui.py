"""Native sidebar controls for the Decal Maker session."""

import bpy

from ..library.BAM_decal_library import BUNDLED_COLLECTION
from ..modules import BAM_atlas_maker as maker


class BAM_DECALIT_PT_atlas_mask(bpy.types.Panel):
    bl_idname = "BAM_DECALIT_PT_atlas_mask"
    bl_label = "Mask Source"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'
    bl_ui_units_x = 13

    def draw(self, context):
        state = maker.session_for(context)
        if state is None:
            return
        layout = self.layout
        if state.image is not None and state.settings.image is None:
            layout.label(text=state.image.name, icon='IMAGE_DATA')
        layout.template_ID(state.settings, "image", open="image.open")
        layout.prop(state.settings, "channel")
        layout.operator("bam_decalit.atlas_edit", text="Refresh Mask", icon='FILE_REFRESH').action = "REFRESH"


class BAM_DECALIT_PT_atlas_pivot(bpy.types.Panel):
    bl_idname = "BAM_DECALIT_PT_atlas_pivot"
    bl_label = "Pivot"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'

    def draw(self, context):
        state = maker.session_for(context)
        if state is None or state.active_group not in state.footprints_by_id:
            self.layout.label(text="Pick a decal in the viewport")
            return
        col = self.layout.column(align=True)
        for mode, label, _description in maker.PIVOT_ITEMS:
            icon = 'PIVOT_CURSOR' if mode == "PICK" else 'DOT'
            col.operator("bam_decalit.atlas_pivot", text=label, icon=icon).mode = mode


class BAM_DECALIT_PT_atlas_fill(bpy.types.Panel):
    bl_idname = "BAM_DECALIT_PT_atlas_fill"
    bl_label = "Group Fill"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'HEADER'
    bl_ui_units_x = 10

    def draw(self, context):
        state = maker.session_for(context)
        if state is not None:
            self.layout.prop(state.settings, "group_fill")
            self.layout.prop(state.settings, "group_fill_opacity", slider=True)


class BAM_DECALIT_MT_atlas_create(bpy.types.Menu):
    bl_idname = "BAM_DECALIT_MT_atlas_create"
    bl_label = "Create Decals"

    def draw(self, context):
        self.layout.operator("bam_decalit.atlas_create", text="Create Decals in Scene", icon='CHECKMARK').add_to_library = False
        self.layout.separator()
        new = self.layout.operator("bam_decalit.atlas_create", text="Create & Add to New Library", icon='COLLECTION_NEW')
        new.add_to_library = True
        new.new_collection = True
        to_scene = context.scene.bam_decalit_saved_collection == BUNDLED_COLLECTION
        label = "Create & Add to Scene Library" if to_scene else "Create & Add to Selected Library"
        selected = self.layout.operator("bam_decalit.atlas_create", text=label, icon='ADD')
        selected.add_to_library = True
        selected.new_collection = False


def draw_preparation(layout, context, compact, *, section_body):
    state = maker.session_for(context)
    if state is None:
        return
    settings = state.settings
    header, body = layout.panel_prop(settings, "expanded")
    header.label(text="Decal Preparation", icon='MOD_BOOLEAN')
    if body is None:
        return
    col = section_body(body, compact, align=True)
    source = col.row(align=True)
    source.prop(settings, "source", text="")
    source.popover(BAM_DECALIT_PT_atlas_mask.bl_idname, text="" if compact else "Mask Source", icon='IMAGE_DATA')
    if settings.source is None:
        col.label(text="Pick an atlas mesh", icon='EYEDROPPER')
        return
    col.separator(factor=.5)
    col.prop(settings, "threshold", slider=True)
    cleanup = col.row(align=True)
    cleanup.prop(settings, "merge_gap", slider=True)
    cleanup.prop(settings, "speck_filter", slider=True)
    col.prop(settings, "detail", slider=True)
    col.prop(settings, "live_update")

    tools = col.row(align=True)
    tools.enabled = state.can_select_islands
    tools.operator("bam_decalit.atlas_edit", text="Edit Groups", icon='GROUP',
                   depress=state.tool == "GROUP").action = "TOOL"
    pivot = tools.row(align=True)
    pivot.enabled = state.cut_path is None
    pivot.popover(BAM_DECALIT_PT_atlas_pivot.bl_idname, text="Pivot", icon='PIVOT_CURSOR')
    tools.prop(settings, "preview", text="", icon='HIDE_OFF' if settings.preview else 'HIDE_ON')
    tools.popover(BAM_DECALIT_PT_atlas_fill.bl_idname, text="", icon='COLOR')
    if state.tool == "GROUP":
        controls = col.row(align=True)
        edits = controls.row(align=True)
        edits.enabled = state.can_select_islands and state.cut_path is None
        group = edits.row(align=True)
        group.enabled = state.can_group
        group.operator("bam_decalit.atlas_edit", text="Add" if compact else "Add to Group").action = "GROUP"
        new_group = edits.row(align=True)
        new_group.enabled = bool(state.selected)
        new_group.operator("bam_decalit.atlas_edit", text="New Group").action = "NEW_GROUP"
        ungroup = edits.row(align=True)
        ungroup.enabled = state.can_ungroup
        ungroup.operator("bam_decalit.atlas_edit", text="Ungroup").action = "SEPARATE"
        delete = edits.row(align=True)
        delete.enabled = bool(state.delete_targets)
        delete.operator("bam_decalit.atlas_edit", text="", icon='TRASH').action = "DELETE"
        reset = edits.row(align=True)
        reset.enabled = bool(state.selected or state.active_island)
        reset.operator("bam_decalit.atlas_edit", text="", icon='AUTO').action = "AUTO"
        undo = edits.row(align=True)
        undo.enabled = bool(state.history)
        undo.operator("bam_decalit.atlas_edit", text="", icon='RECOVER_LAST').action = "UNDO"
        cut = controls.row(align=True)
        cut.enabled = state.due is None and bool(state.footprints)
        cut.operator("bam_decalit.atlas_edit", text="Cut", depress=state.cut_path is not None).action = "CUT"

    info = col.row()
    if state.due is not None:
        info.label(text="Updating Preview…", icon='TIME')
    elif state.message:
        info.alert = True
        info.label(text=state.message, icon='INFO')
    else:
        info.label(text=f"{len(state.footprints)} decals  ·  {state.triangles:,} tris")
        if state.tool == "GROUP" and state.selected:
            info.label(text=f"{len(state.selected)} selected")
    if state.notice and not state.message:
        col.label(text=state.notice, icon='INFO')

    row = col.row(align=True)
    row.enabled = bool(state.footprints and state.due is None and state.cut_path is None)
    row.operator("bam_decalit.atlas_create", text="Create Decals", icon='CHECKMARK').add_to_library = False
    row.menu(BAM_DECALIT_MT_atlas_create.bl_idname, text="", icon='DOWNARROW_HLT')


_CLASSES = (BAM_DECALIT_PT_atlas_mask, BAM_DECALIT_PT_atlas_pivot, BAM_DECALIT_PT_atlas_fill, BAM_DECALIT_MT_atlas_create)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
