import bpy
import bmesh
from bpy_extras import view3d_utils
from mathutils import Vector
from collections import deque
from .utils import ATTR_CUT_EDGE, ATTR_SEGMENT_ID, ensure_mesh_attributes, tag_all_viewports_redraw

class BIOMASS_OT_pick_segment(bpy.types.Operator):
    bl_idname = "biomass.pick_segment"
    bl_label = "Pick Segment"
    bl_options = {'REGISTER', 'UNDO'}

    target_obj_name: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return context.active_object and context.active_object.type == 'MESH'

    def cleanup_ui(self, context):
        try:
            context.window.cursor_modal_restore()
        except Exception:
            pass
        try:
            context.area.header_text_set(None)
        except Exception:
            pass

    def modal(self, context, event):
        context.area.tag_redraw()

        if event.type in {'RIGHTMOUSE', 'ESC'}:
            self.cleanup_ui(context)
            self.report({'INFO'}, "Segment picker exited.")
            return {'FINISHED'}

        # Пропускаем навигацию (вращение, панорамирование и зум колесиком мыши)
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            try:
                coord = (event.mouse_region_x, event.mouse_region_y)
                region = context.region
                rv3d = context.region_data

                view_vector = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
                ray_origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)

                obj = bpy.data.objects.get(self.target_obj_name)
                if not obj:
                    self.cleanup_ui(context)
                    return {'CANCELLED'}

                matrix_inv = obj.matrix_world.inverted()
                ray_orig_loc = matrix_inv @ ray_origin
                ray_dir_loc = (matrix_inv.to_3x3() @ view_vector).normalized()

                hit, loc, norm, face_idx = obj.ray_cast(ray_orig_loc, ray_dir_loc, distance=10000.0)

                if hit and face_idx >= 0:
                    self.process_face_selection(context, obj, face_idx)
                    tag_all_viewports_redraw()
                    # Пипетка НЕ завершается, а продолжает работать для следующих кликов!
                else:
                    self.report({'WARNING'}, "Missed! Click directly on the mesh.")
            except Exception as e:
                self.report({'ERROR'}, f"Error: {e}")

        return {'RUNNING_MODAL'}

    def invoke(self, context, event):
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            self.report({'WARNING'}, "Select a mesh object!")
            return {'CANCELLED'}

        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        self.target_obj_name = obj.name
        ensure_mesh_attributes(obj.data)

        context.window.cursor_modal_set('EYEDROPPER')
        context.area.header_text_set("BioMass Pick: Left-Click to select segments | ESC or Right-Click to exit")
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def process_face_selection(self, context, obj, hit_face_idx):
        ensure_mesh_attributes(obj.data)
        seg_attr = obj.data.attributes.get(ATTR_SEGMENT_ID)
        settings = obj.biomass_settings

        # Проверка: если кликнули на область, которая уже принадлежит какому-то сегменту
        if seg_attr and hit_face_idx < len(seg_attr.data):
            current_val = seg_attr.data[hit_face_idx].value
            if current_val >= 0 and any(s.id == current_val for s in settings.segments):
                seg_name = next((s.name for s in settings.segments if s.id == current_val), "Segment")
                self.report({'WARNING'}, f"This segment is already selected ({seg_name})!")
                return

        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bm.faces.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.verts.ensure_lookup_table()

        cut_layer = bm.edges.layers.int.get(ATTR_CUT_EDGE)

        if hit_face_idx >= len(bm.faces):
            bm.free()
            return

        start_face = bm.faces[hit_face_idx]
        visited = set()
        queue = deque([start_face])
        visited.add(start_face)

        while queue:
            f = queue.popleft()
            for edge in f.edges:
                if cut_layer and edge[cut_layer] == 1:
                    continue

                for linked_face in edge.link_faces:
                    if linked_face not in visited:
                        visited.add(linked_face)
                        queue.append(linked_face)

        island_face_indices = [f.index for f in visited]

        new_id = 1
        if len(settings.segments) > 0:
            new_id = max(s.id for s in settings.segments) + 1

        for f_idx in island_face_indices:
            seg_attr.data[f_idx].value = new_id

        bm.free()
        obj.data.update()

        new_item = settings.segments.add()
        new_item.name = f"Segment {len(settings.segments)}"
        new_item.id = new_id
        new_item.face_count = len(island_face_indices)
        settings.active_segment_index = len(settings.segments) - 1

        self.report({'INFO'}, f"Created {new_item.name} ({len(island_face_indices)} faces)")

class BIOMASS_OT_draw_spine(bpy.types.Operator):
    bl_idname = "biomass.draw_spine"
    bl_label = "Draw Spine"
    bl_options = {'REGISTER', 'UNDO'}

    _is_running = False
    target_obj_name: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return context.active_object and context.active_object.type == 'MESH'

    def cleanup_ui(self, context, obj=None):
        BIOMASS_OT_draw_spine._is_running = False
        if obj and hasattr(obj, "biomass_settings"):
            obj.biomass_settings.active_spine_index = -1
        try:
            context.window.cursor_modal_restore()
        except Exception:
            pass
        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                try:
                    area.header_text_set(None)
                except Exception:
                    pass
        tag_all_viewports_redraw()

    def get_view3d_window_at(self, context, mx, my):
        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                for r in area.regions:
                    if r.type != 'WINDOW':
                        if r.x <= mx <= r.x + r.width and r.y <= my <= r.y + r.height:
                            return None, None
                for r in area.regions:
                    if r.type == 'WINDOW':
                        if r.x <= mx <= r.x + r.width and r.y <= my <= r.y + r.height:
                            return area, r
        return None, None

    def get_symmetry_axis(self, obj, settings, ray_dir_loc=None):
        # 1. Если точки уже есть — держим уже выбранную плоскость
        if len(settings.spine_points) > 0:
            sum_x = sum(abs(pt.co[0]) for pt in settings.spine_points)
            sum_y = sum(abs(pt.co[1]) for pt in settings.spine_points)
            if sum_x > sum_y + 1e-4:
                return 'Y'
            elif sum_y > sum_x + 1e-4:
                return 'X'

        # 2. При первой точке смотрим, с какого бока пользователь смотрит на модель
        if ray_dir_loc is not None:
            if abs(ray_dir_loc.x) > abs(ray_dir_loc.y):
                return 'X'  # Взгляд сбоку вдоль X -> плоскость X=0
            else:
                return 'Y'  # Взгляд сбоку вдоль Y -> плоскость Y=0

        dims = obj.dimensions
        return 'Y' if dims.x >= dims.y else 'X'

    def raycast_symmetry_plane(self, obj, region, rv3d, coord):
        settings = obj.biomass_settings

        view_vector = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
        ray_origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)

        matrix_inv = obj.matrix_world.inverted()
        ray_orig_loc = matrix_inv @ ray_origin
        ray_dir_loc = (matrix_inv.to_3x3() @ view_vector).normalized()

        axis = self.get_symmetry_axis(obj, settings, ray_dir_loc)

        dir_comp = ray_dir_loc.x if axis == 'X' else ray_dir_loc.y
        orig_comp = ray_orig_loc.x if axis == 'X' else ray_orig_loc.y

        hit_loc = None
        if abs(dir_comp) > 1e-4:
            t = -orig_comp / dir_comp
            if not (rv3d.is_perspective and t <= 0.0):
                hit_loc = ray_orig_loc + ray_dir_loc * t

        if hit_loc is None:
            hit, loc, norm, f_idx = obj.ray_cast(ray_orig_loc, ray_dir_loc, distance=10000.0)
            if hit:
                hit_loc = loc

        if hit_loc is not None:
            if axis == 'X':
                hit_loc.x = 0.0
            else:
                hit_loc.y = 0.0

        return hit_loc

    def modal(self, context, event):
        obj = bpy.data.objects.get(self.target_obj_name)
        if not obj or context.active_object != obj:
            self.cleanup_ui(context, obj)
            return {'CANCELLED'}

        settings = obj.biomass_settings

        if event.type == 'ESC' and event.value == 'PRESS':
            self.cleanup_ui(context, obj)
            self.report({'INFO'}, "Spine editing finished.")
            return {'FINISHED'}

        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}

        area, region = self.get_view3d_window_at(context, event.mouse_x, event.mouse_y)

        if self.is_dragging and event.type == 'MOUSEMOVE':
            drag_area = area
            drag_region = region
            if not drag_area or not drag_region:
                for a in context.screen.areas:
                    if a.type == 'VIEW_3D':
                        r = next((reg for reg in a.regions if reg.type == 'WINDOW'), None)
                        if r:
                            drag_area, drag_region = a, r
                            break
            if drag_area and drag_region:
                coord = (event.mouse_x - drag_region.x, event.mouse_y - drag_region.y)
                rv3d = drag_area.spaces.active.region_3d
                hit_loc = self.raycast_symmetry_plane(obj, drag_region, rv3d, coord)
                idx = settings.active_spine_point_index
                if hit_loc is not None and 0 <= idx < len(settings.spine_points):
                    settings.spine_points[idx].co = hit_loc
                    tag_all_viewports_redraw()
            return {'RUNNING_MODAL'}

        if self.is_dragging and event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.is_dragging = False
            tag_all_viewports_redraw()
            return {'RUNNING_MODAL'}

        if not area or not region:
            try:
                context.window.cursor_modal_restore()
            except Exception:
                pass
            return {'PASS_THROUGH'}

        try:
            context.window.cursor_modal_set('CROSS')
        except Exception:
            pass

        coord = (event.mouse_x - region.x, event.mouse_y - region.y)
        rv3d = area.spaces.active.region_3d

        if event.type == 'RIGHTMOUSE' and event.value == 'PRESS':
            hit_loc = self.raycast_symmetry_plane(obj, region, rv3d, coord)
            if hit_loc is not None:
                if len(settings.spine_items) == 0:
                    item = settings.spine_items.add()
                    item.name = "Spine"
                    settings.active_spine_index = 0
                new_pt = settings.spine_points.add()
                new_pt.co = hit_loc
                settings.active_spine_point_index = len(settings.spine_points) - 1
                tag_all_viewports_redraw()
            else:
                self.report({'WARNING'}, "View is parallel to symmetry plane (Y=0). Orbit slightly.")
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            matrix = obj.matrix_world
            best_idx = -1
            best_dist = 15.0
            cursor_2d = Vector(coord)

            for i, pt in enumerate(settings.spine_points):
                pt_2d = view3d_utils.location_3d_to_region_2d(region, rv3d, matrix @ Vector(pt.co))
                if pt_2d is not None:
                    dist = (pt_2d - cursor_2d).length
                    if dist < best_dist:
                        best_dist = dist
                        best_idx = i

            settings.active_spine_point_index = best_idx
            self.is_dragging = (best_idx >= 0)
            tag_all_viewports_redraw()
            return {'RUNNING_MODAL'}

        return {'RUNNING_MODAL'}

    def invoke(self, context, event):
        if BIOMASS_OT_draw_spine._is_running:
            return {'CANCELLED'}

        obj = context.active_object
        if not obj or obj.type != 'MESH':
            self.report({'WARNING'}, "Select a mesh object!")
            return {'CANCELLED'}

        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        self.target_obj_name = obj.name
        self.is_dragging = False

        settings = obj.biomass_settings
        if len(settings.spine_items) == 0:
            item = settings.spine_items.add()
            item.name = "Spine"

        BIOMASS_OT_draw_spine._is_running = True
        settings.active_spine_index = 0

        context.window.cursor_modal_set('CROSS')
        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                area.header_text_set("Draw Spine: Right-Click add point | Left-Click select/drag | ESC finish")

        context.window_manager.modal_handler_add(self)
        tag_all_viewports_redraw()
        return {'RUNNING_MODAL'}

CLASSES = (
    BIOMASS_OT_pick_segment,
    BIOMASS_OT_draw_spine,
)