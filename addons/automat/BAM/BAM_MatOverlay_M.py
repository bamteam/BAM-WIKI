import bpy
import blf
import gpu
import random
import math
import time
import colorsys
from gpu_extras.batch import batch_for_shader
from bpy_extras.view3d_utils import region_2d_to_origin_3d, region_2d_to_vector_3d
from .register import register_class, unregister_class

# Logger
import logging

logger = logging.getLogger("BAM.MatOverlay")
logger.setLevel(logging.INFO)  # or DEBUG if you really need it
logger.propagate = False

if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setLevel(logger.level)
    _h.setFormatter(logging.Formatter("[BAM] [%(levelname)s] MatOverlay: %(message)s"))
    logger.addHandler(_h)


# Словарь для случайного цвета оверлея
random_overlay_colors = {}


def initialize_background_gpu():
    """Initialize Blender 5.2+ GPU access before creating overlay shaders."""
    if bpy.app.background and bpy.app.version >= (5, 2, 0):
        gpu.init()

def get_random_legible_color(bg_color=(0.1, 0.1, 0.1, 1.0), threshold=0.25):
    while True:
        # hue, saturation, value
        h = random.random()
        s = random.uniform(0.5, 1.0)
        v = random.uniform(0.9, 1.0)

        # 2) back to RGB
        r, g, b = colorsys.hsv_to_rgb(h, s, v)

        # 3) Checking the distance to bg_color
        dist = math.sqrt(
            (r - bg_color[0])**2 +
            (g - bg_color[1])**2 +
            (b - bg_color[2])**2
        )
        if dist > threshold:
            return (r, g, b, 1.0)


class BAMMaterialOverlay:
    def __init__(self):
        self.handler = None
        self.text = ""
        self.font_id = 0  # font
        self.mouse_coords = (0, 0)
        self.overlay_active = False
        self.logging_enabled = True
        self.modal_running = False
        self.timer_active = False
        
        
        self.last_area = None
        self.last_update_time = 0.0
        self.update_interval = 1.0 / 30.0
        self.shader = gpu.shader.from_builtin('UNIFORM_COLOR')




    def draw_callback(self, context):
        if not self.overlay_active:
            return
        
        try:
            prefs = context.preferences.addons[__package__].preferences
        except Exception:
            return
        
        offset_x = prefs.overlay_offset_x
        offset_y = prefs.overlay_offset_y
        text_size = prefs.overlay_text_size
        text_color = prefs.overlay_text_color
        bg_color = prefs.overlay_bg_color
        border_color = prefs.overlay_border_color
        
            
        # Храним имя материала из под курсора в self.text
        material_name = self.text

        if prefs.overlay_text_color_random and material_name != "No Material":
            # Проверяем, есть ли уже цвет в кэше
            if material_name not in random_overlay_colors:
                random_overlay_colors[material_name] = get_random_legible_color(
                    bg_color, threshold=0.3
                )
            text_color = random_overlay_colors[material_name]
        else:
            # Иначе используем обычный цвет из настроек
            text_color = prefs.overlay_text_color
        
        
        gpu.state.blend_set('ALPHA')  # enable transparency


        # mouse and text coordinates
        mouse_x, mouse_y = self.mouse_coords
        text = self.text
        blf.size(self.font_id, text_size)

        # text width and height
        text_width, text_height = blf.dimensions(self.font_id, text)

        # box frame padding
        padding_x = 10
        padding_y = 10

        # box size
        box_x1 = mouse_x + offset_x - padding_x
        box_y1 = mouse_y + offset_y - padding_y - text_height
        box_x2 = mouse_x + offset_x + text_width + padding_x
        box_y2 = mouse_y + offset_y + padding_y

        # box color
        shader = self.shader
        shader.bind()


        # box color fill
        vertices = [
            (box_x1, box_y1),
            (box_x1, box_y2),
            (box_x2, box_y2),
            (box_x2, box_y1),
        ]
        batch = batch_for_shader(shader, 'TRI_FAN', {"pos": vertices})
        shader.uniform_float("color", bg_color)
        batch.draw(shader)

        # Outline
        line_vertices = vertices + [vertices[0]]
        batch = batch_for_shader(shader, 'LINE_STRIP', {"pos": line_vertices})
        shader.uniform_float("color", border_color)
        batch.draw(shader)

        # Draw text
        blf.position(self.font_id, mouse_x + offset_x, mouse_y + offset_y - text_height, 0)
        blf.color(self.font_id, *text_color) # White text
        blf.draw(self.font_id, text)

        gpu.state.blend_set('NONE')



    def add_draw_handler(self):
        if self.timer_active:
            try:
                bpy.app.timers.unregister(self.refresh)
            except Exception:
                pass
            self.timer_active = False

        if not self.handler:
            if self.logging_enabled:
                logger.debug("Adding a drawing handler.")
            self.handler = bpy.types.SpaceView3D.draw_handler_add(
                self.draw_callback, (bpy.context,), 'WINDOW', 'POST_PIXEL'
            )

        if not self.timer_active:
            bpy.app.timers.register(self.refresh, persistent=True)
            self.timer_active = True

        self.overlay_active = True
        self.modal_running = True

        logger.info("MatOverlay: ACTIVATED")


    def remove_draw_handler(self):
        # Always clean state (even if handler/timer already dead)
        if self.handler:
            try:
                if self.logging_enabled:
                    logger.debug("Deleting the drawing handler.")
                bpy.types.SpaceView3D.draw_handler_remove(self.handler, 'WINDOW')
            except Exception:
                # Handler may already be invalid (e.g. after reload scripts). That's OK.
                pass
            finally:
                self.handler = None

        if self.timer_active:
            try:
                bpy.app.timers.unregister(self.refresh)
            except Exception:
                # Timer may already be unregistered. That's OK.
                pass
            finally:
                self.timer_active = False

        # Reset flags
        self.overlay_active = False
        self.modal_running = False

        # Log OFF state once
        logger.info("MatOverlay: DEACTIVATED")


    def refresh(self):
        if not self.overlay_active:
            return None

        area = self.last_area
        if area and area.type == 'VIEW_3D':
            try:
                area.tag_redraw()
            except ReferenceError:
                self.last_area = None

        return 0.05  # 20 FPS is enough for text overlay




initialize_background_gpu()
bmoverlay = BAMMaterialOverlay()


class BAM_OT_toggle_bmat_overlay(bpy.types.Operator):
    bl_idname = "view3d.toggle_bmat_overlay"
    bl_label = "BAM Material Overlay Toggle"
    bl_description = "Toggle the viewport overlay that displays material names under the cursor"


    def get_material_name(self, context, event):
        region = context.region
        rv3d = context.region_data
        if region is None or rv3d is None:
            return "No Material"

        coord = (event.mouse_region_x, event.mouse_region_y)

        ray_origin = region_2d_to_origin_3d(region, rv3d, coord)
        ray_dir = region_2d_to_vector_3d(region, rv3d, coord).normalized()

        depsgraph = context.evaluated_depsgraph_get()

        result, location, normal, face_index, obj, _ = context.scene.ray_cast(
            depsgraph, ray_origin, ray_dir, distance=1000.0
        )

        if not (result and obj and obj.type == 'MESH'):
            return "No Material"
        if not obj.material_slots:
            return "No Material"

        # ---------------------------------------------
        # FAST PATH: as if modifiers don't exist
        # ---------------------------------------------
        try:
            hit_local = obj.matrix_world.inverted() @ location

            try:
                ok, closest_co, closest_no, poly_index = obj.closest_point_on_mesh(hit_local)
            except TypeError:
                ok, closest_co, closest_no, poly_index = obj.closest_point_on_mesh(hit_local, distance=1.0e18)

            if ok and 0 <= poly_index < len(obj.data.polygons):
                mat_index = obj.data.polygons[poly_index].material_index
                if 0 <= mat_index < len(obj.material_slots):
                    mat = obj.material_slots[mat_index].material
                    if mat:
                        return mat.name
                    return "No Material"
        except Exception:
            # If anything goes wrong, we fall back to evaluated.
            pass

        # ---------------------------------------------------
        # FALLBACK: Evaluated face_index from ray_cast.
        # to_mesh() is used ONLY here and cleared immediately.
        # ---------------------------------------------------
        try:
            if face_index is None or face_index < 0:
                return "No Material"

            obj_eval = obj.evaluated_get(depsgraph)
            mesh_eval = obj_eval.to_mesh(preserve_all_data_layers=False, depsgraph=depsgraph)

            try:
                if mesh_eval is None:
                    return "No Material"
                if face_index >= len(mesh_eval.polygons):
                    return "No Material"

                mat_index = mesh_eval.polygons[face_index].material_index
                if 0 <= mat_index < len(obj.material_slots):
                    mat = obj.material_slots[mat_index].material
                    return mat.name if mat else "No Material"

                return "No Material"
            finally:
                obj_eval.to_mesh_clear()
        except Exception:
            return "No Material"



    def modal(self, context, event):
        if not bmoverlay.overlay_active:
            logger.debug("The modal operator is forcibly terminated.")
            return {'CANCELLED'}

        if event.type == 'MOUSEMOVE':
            t = time.perf_counter()
            if (t - bmoverlay.last_update_time) >= bmoverlay.update_interval:
                bmoverlay.last_update_time = t
                bmoverlay.mouse_coords = (event.mouse_region_x, event.mouse_region_y)
                bmoverlay.text = self.get_material_name(context, event)

                area = context.area
                if area and area.type == 'VIEW_3D':
                    bmoverlay.last_area = area
                    area.tag_redraw()


        # Проверяем сочетание Shift + ESC
        elif event.type == 'ESC' and event.shift:
            logger.debug("Shift + ESC pressed, disabling overlay.")
            bmoverlay.remove_draw_handler()  # Отключаем оверлей
            if bmoverlay.modal_running:
                logger.debug("Forced termination of a modal operator.")
                bmoverlay.modal_running = False  #  false при полном отключении
            logger.debug("The overlay is disabled.")
            return {'CANCELLED'}

        return {'PASS_THROUGH'}


    def execute(self, context):
        if not bmoverlay.overlay_active:
            # overlay on
            bmoverlay.add_draw_handler()
            context.window_manager.modal_handler_add(self)
            bmoverlay.modal_running = True  # set True
            #logger.debug("The overlay is enabled.")
            return {'RUNNING_MODAL'}
        else:
            # overlay off
            bmoverlay.remove_draw_handler()
            if bmoverlay.modal_running:
                logger.debug("Forced termination of a modal operator.")
                bmoverlay.modal_running = False  # set false with complete shutdown
            #logger.debug("The overlay is disabled.")
            return {'FINISHED'}


def register():
    register_class(BAM_OT_toggle_bmat_overlay)
    #bpy.utils.register_class(BAM_PT_BmatOverlay_panel)


def unregister():
    try:
        if bmoverlay.overlay_active:
            bmoverlay.remove_draw_handler()
    except Exception:
        pass

    unregister_class(BAM_OT_toggle_bmat_overlay)
    #bpy.utils.unregister_class(BAM_PT_BmatOverlay_panel)


if __name__ == "__main__":
    register()
