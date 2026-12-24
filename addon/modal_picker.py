import bpy
import bmesh
from bpy_extras import view3d_utils
from mathutils import Vector, geometry
from collections import deque
from .utils import ATTR_CUT_EDGE, ATTR_SEGMENT_ID, ensure_mesh_attributes, tag_all_viewports_redraw, sync_curves_with_apply_transform, bind_curve_point, enter_temp_rest_pose, restore_temp_rest_pose, _edit_rest_armatures, load_segment_presets, load_curve_presets
from .draw_overlay import _axis_guide, _insert_preview

class BIOMASS_OT_pick_segment(bpy.types.Operator):
    bl_idname = "biomass.pick_segment"
    bl_label = "Pick Segment"
    bl_description = "Interactively select mesh islands bounded by virtual boundaries using eyedropper"
    bl_options = {'REGISTER', 'UNDO'}

    target_obj_name: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return context.active_object and context.active_object.type == 'MESH'

    def cleanup_ui(self, context):
        restore_temp_rest_pose(getattr(self, "_rest_armatures", []))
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

    def update_pick_header(self, context, obj):
        overlays = getattr(context.window_manager, "biomass_overlays", None)
        preset_name = overlays.active_segment_preset if overlays else ""
        names_list = load_segment_presets().get(preset_name, []) if preset_name else []
        idx = len(obj.biomass_settings.segments)

        if preset_name and idx < len(names_list):
            msg = f"BioMass Pick [{idx + 1}/{len(names_list)}]: Click '{names_list[idx]}' | Click outside or ESC to exit"
        else:
            msg = "BioMass Pick: Left-Click to select segments | Click outside, RMB or ESC to exit"

        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                try:
                    area.header_text_set(msg)
                except Exception:
                    pass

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
                            ui_right = r.x + r.width
                            top_edge = r.y + r.height
                            for reg in area.regions:
                                if reg.type == 'UI' and reg.width > 1 and reg.x > r.x + r.width * 0.5:
                                    ui_right = min(ui_right, reg.x)
                                elif reg.type in {'HEADER', 'TOOL_HEADER'} and reg.height > 1 and reg.y > r.y + r.height * 0.5:
                                    top_edge = min(top_edge, reg.y)

                            ui_scale = context.preferences.system.ui_scale
                            gizmo_w = 135 * ui_scale
                            gizmo_h = 250 * ui_scale
                            if (ui_right - gizmo_w <= mx <= ui_right) and (top_edge - gizmo_h <= my <= top_edge):
                                return None, None

                            return area, r
        return None, None

    def modal(self, context, event):
        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self.cleanup_ui(context)
            self.report({'INFO'}, "Segment picker exited.")
            return {'FINISHED'}

        # Пропускаем навигацию (вращение, панорамирование, зум и Numpad)
        if event.type in {
            'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE',
            'TRACKPADPAN', 'TRACKPADZOOM',
            'NUMPAD_1', 'NUMPAD_2', 'NUMPAD_3', 'NUMPAD_4', 'NUMPAD_5',
            'NUMPAD_6', 'NUMPAD_7', 'NUMPAD_8', 'NUMPAD_9', 'NUMPAD_0',
            'NUMPAD_PERIOD', 'NUMPAD_PLUS', 'NUMPAD_MINUS', 'ACCENT_GRAVE', 'HOME'
        }:
            return {'PASS_THROUGH'}

        area, region = self.get_view3d_window_at(context, event.mouse_x, event.mouse_y)
        if not area or not region:
            try:
                context.window.cursor_modal_restore()
            except Exception:
                pass
            return {'PASS_THROUGH'}

        try:
            context.window.cursor_modal_set('EYEDROPPER')
        except Exception:
            pass

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            try:
                coord = (event.mouse_x - region.x, event.mouse_y - region.y)
                rv3d = area.spaces.active.region_3d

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
                else:
                    # Кликнули мимо модели -> сбрасываем активный сегмент и выходим
                    obj.biomass_settings.active_segment_index = -1
                    self.cleanup_ui(context)
                    tag_all_viewports_redraw()
                    self.report({'INFO'}, "Segment picker exited.")
                    return {'FINISHED'}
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

        restore_temp_rest_pose(_edit_rest_armatures)
        self._rest_armatures = []
        enter_temp_rest_pose(obj, self._rest_armatures)

        self.target_obj_name = obj.name
        ensure_mesh_attributes(obj.data)

        context.window.cursor_modal_set('EYEDROPPER')
        self.update_pick_header(context, obj)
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

        overlays = getattr(context.window_manager, "biomass_overlays", None)
        preset_name = overlays.active_segment_preset if overlays else ""
        names_list = load_segment_presets().get(preset_name, []) if preset_name else []
        next_idx = len(settings.segments)

        new_item = settings.segments.add()
        if preset_name and next_idx < len(names_list):
            new_item.name = names_list[next_idx]
        else:
            new_item.name = f"Segment {len(settings.segments)}"
        new_item.id = new_id
        new_item.face_count = len(island_face_indices)
        settings.active_segment_index = len(settings.segments) - 1

        self.update_pick_header(context, obj)
        self.report({'INFO'}, f"Created {new_item.name} ({len(island_face_indices)} faces)")

class BIOMASS_OT_draw_curve(bpy.types.Operator):
    bl_idname = "biomass.draw_curve"
    bl_label = "Draw Curve"
    bl_description = "Draw or edit virtual curves in 3D (RMB add point, G move, X delete, S snap mode)"
    bl_options = {'REGISTER', 'UNDO'}

    _is_running = False
    _request_stop = False
    target_obj_name: bpy.props.StringProperty()
    mode: bpy.props.EnumProperty(
        items=[('ADD', 'Add', 'Add new curve and draw'),
               ('EDIT', 'Edit', 'Edit current active curve')],
        default='EDIT'
    )

    @classmethod
    def poll(cls, context):
        return context.active_object and context.active_object.type == 'MESH'

    def cleanup_ui(self, context, obj=None):
        BIOMASS_OT_draw_curve._is_running = False
        _axis_guide["active"] = False
        _insert_preview["active"] = False
        restore_temp_rest_pose(getattr(self, "_rest_armatures", []))
        if obj and hasattr(obj, "biomass_settings"):
            self.restore_snap_after_axis(obj.biomass_settings)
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

    def get_snap_mode(self, settings):
        if settings.snap_center:
            return 'CENTER'
        if settings.snap_volume:
            return 'VOLUME'
        if settings.snap_surface:
            return 'SURFACE'
        return 'FREE'

    def get_next_curve_name(self, context, settings):
        overlays = getattr(context.window_manager, "biomass_overlays", None)
        preset_name = overlays.active_curve_preset if overlays else ""
        names_list = load_curve_presets().get(preset_name, []) if preset_name else []
        idx = len(settings.curves)
        if preset_name and idx < len(names_list):
            return names_list[idx]
        return f"Curve {idx + 1}"

    def set_snap_mode(self, settings, mode_name):
        settings.snap_center = False
        settings.snap_volume = False
        settings.snap_surface = False
        if mode_name == 'CENTER':
            settings.snap_center = True
        elif mode_name == 'VOLUME':
            settings.snap_volume = True
        elif mode_name == 'SURFACE':
            settings.snap_surface = True

    def suspend_snap_for_axis(self, settings):
        if getattr(self, "saved_snap_mode", None) is None:
            self.saved_snap_mode = self.get_snap_mode(settings)
            if self.saved_snap_mode != 'FREE':
                self.set_snap_mode(settings, 'FREE')

    def restore_snap_after_axis(self, settings):
        saved = getattr(self, "saved_snap_mode", None)
        if saved is not None:
            self.set_snap_mode(settings, saved)
            self.saved_snap_mode = None

    def update_header(self, context, settings):
        if self.is_grabbing:
            if self.axis_lock:
                space_lbl = "Local" if self.axis_space == 'LOCAL' else "Global"
                axis_info = f"[{space_lbl} {self.axis_lock}]"
            else:
                axis_info = f"[{self.get_snap_mode(settings).capitalize()}]"
            msg = f"Move Point {axis_info}: X/Y/Z axis | LMB/Enter confirm | RMB/ESC cancel"
        else:
            mode_label = self.get_snap_mode(settings).capitalize()
            c_idx = settings.active_curve_index
            c_name = settings.curves[c_idx].name if (0 <= c_idx < len(settings.curves)) else "Curve"
            msg = f"Draw '{c_name}' [{mode_label}]: RMB add | Shift+RMB insert | LMB select | G move | X del | Ctrl+Z undo | S snap | Tab/ESC"

        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                try:
                    area.header_text_set(msg)
                except Exception:
                    pass

    def take_snapshot(self, curve_idx, curve):
        return (curve_idx, [(tuple(pt.co), pt.bind_data) for pt in curve.points], curve.active_point_index)

    def restore_snapshot(self, settings, snapshot):
        c_idx, pts_data, active_pt_idx = snapshot
        if 0 <= c_idx < len(settings.curves):
            settings.active_curve_index = c_idx
            curve = settings.curves[c_idx]
            curve.points.clear()
            for co, b_data in pts_data:
                pt = curve.points.add()
                pt.co = co
                pt.bind_data = b_data
            curve.active_point_index = active_pt_idx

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
                            ui_right = r.x + r.width
                            top_edge = r.y + r.height
                            for reg in area.regions:
                                if reg.type == 'UI' and reg.width > 1 and reg.x > r.x + r.width * 0.5:
                                    ui_right = min(ui_right, reg.x)
                                elif reg.type in {'HEADER', 'TOOL_HEADER'} and reg.height > 1 and reg.y > r.y + r.height * 0.5:
                                    top_edge = min(top_edge, reg.y)

                            ui_scale = context.preferences.system.ui_scale
                            gizmo_w = 135 * ui_scale
                            gizmo_h = 250 * ui_scale
                            if (ui_right - gizmo_w <= mx <= ui_right) and (top_edge - gizmo_h <= my <= top_edge):
                                return None, None

                            return area, r
        return None, None

    def get_active_window_region(self, context, mx, my):
        area, region = self.get_view3d_window_at(context, mx, my)
        if area and region:
            return area, region
        for a in context.screen.areas:
            if a.type == 'VIEW_3D':
                r = next((reg for reg in a.regions if reg.type == 'WINDOW'), None)
                if r:
                    return a, r
        return None, None

    def get_axis_dir_world(self, obj, axis_char, axis_space):
        vec = Vector((1.0, 0.0, 0.0)) if axis_char == 'X' else (Vector((0.0, 1.0, 0.0)) if axis_char == 'Y' else Vector((0.0, 0.0, 1.0)))
        if axis_space == 'LOCAL':
            return (obj.matrix_world.to_3x3() @ vec).normalized()
        return vec

    def update_axis_guide(self, obj):
        if self.is_grabbing and self.axis_lock is not None and self.grab_orig_co is not None:
            orig_world = obj.matrix_world @ self.grab_orig_co
            axis_dir = self.get_axis_dir_world(obj, self.axis_lock, self.axis_space)
            extent = max(obj.dimensions.length * 50.0, 1000.0)
            _axis_guide["active"] = True
            _axis_guide["origin"] = orig_world
            _axis_guide["dir"] = axis_dir * extent
            _axis_guide["axis"] = self.axis_lock
        else:
            _axis_guide["active"] = False

    def pick_axis_from_2d_drag(self, obj, region, rv3d, orig_pt_co, drag_vec_2d, axis_space):
        if drag_vec_2d.length < 1e-4:
            return None
        drag_dir = drag_vec_2d.normalized()

        orig_world = obj.matrix_world @ orig_pt_co
        p0 = view3d_utils.location_3d_to_region_2d(region, rv3d, orig_world)
        if p0 is None:
            return None

        step = max(rv3d.view_distance * 0.05, 1e-4)
        best_axis = None
        best_score = -1.0

        for ax in ('X', 'Y', 'Z'):
            d3 = self.get_axis_dir_world(obj, ax, axis_space)
            p1 = view3d_utils.location_3d_to_region_2d(region, rv3d, orig_world + d3 * step)
            if p1 is None:
                continue
            v2 = p1 - p0
            if v2.length < 1e-5:
                continue
            score = abs(v2.normalized().dot(drag_dir))
            if score > best_score:
                best_score = score
                best_axis = ax

        return best_axis

    def calc_axis_constrained_loc(self, obj, region, rv3d, coord, orig_pt_co, axis_char, axis_space):
        orig_world = obj.matrix_world @ orig_pt_co
        axis_dir = self.get_axis_dir_world(obj, axis_char, axis_space)

        view_vector = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord).normalized()
        ray_origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)

        if abs(axis_dir.dot(view_vector)) > 0.999:
            return None

        res = geometry.intersect_line_line(
            orig_world, orig_world + axis_dir,
            ray_origin, ray_origin + view_vector
        )
        if res is not None:
            closest_on_axis = res[0]
            return obj.matrix_world.inverted() @ closest_on_axis
        return None

    def find_closest_curve_segment(self, obj, region, rv3d, coord, active_curve):
        if len(active_curve.points) < 2:
            return None
        matrix = obj.matrix_world
        cursor_2d = Vector(coord)
        pts_2d = [view3d_utils.location_3d_to_region_2d(region, rv3d, matrix @ Vector(pt.co)) for pt in active_curve.points]

        best_idx = None
        best_t = 0.5
        best_dist = float('inf')

        for i in range(len(pts_2d) - 1):
            p0, p1 = pts_2d[i], pts_2d[i + 1]
            if p0 is None or p1 is None:
                continue
            if (p1 - p0).length_squared < 1e-6:
                dist = (p0 - cursor_2d).length
                t_clamped = 0.5
            else:
                _, t = geometry.intersect_point_line(cursor_2d, p0, p1)
                t_clamped = max(0.0, min(1.0, t))
                closest_2d = p0.lerp(p1, t_clamped)
                dist = (closest_2d - cursor_2d).length

            if dist < best_dist:
                best_dist = dist
                best_idx = i
                best_t = t_clamped

        if best_idx is not None:
            return best_idx, best_t
        return None

    def update_insert_preview(self, context, obj, active_curve, event):
        if not self.is_grabbing and event.shift and len(active_curve.points) >= 2:
            area, region = self.get_view3d_window_at(context, event.mouse_x, event.mouse_y)
            if area and region:
                coord = (event.mouse_x - region.x, event.mouse_y - region.y)
                rv3d = area.spaces.active.region_3d
                res = self.find_closest_curve_segment(obj, region, rv3d, coord, active_curve)
                if res is not None:
                    seg_idx, _ = res
                    matrix = obj.matrix_world
                    _insert_preview["active"] = True
                    _insert_preview["p0"] = matrix @ Vector(active_curve.points[seg_idx].co)
                    _insert_preview["p1"] = matrix @ Vector(active_curve.points[seg_idx + 1].co)
                    return
        _insert_preview["active"] = False

    def calc_point_loc(self, obj, region, rv3d, coord, snap_mode, active_curve=None, orig_pt_co=None, depth_local_ref=None):
        if snap_mode == 'FREE':
            if orig_pt_co is not None:
                depth_world = obj.matrix_world @ orig_pt_co
            elif depth_local_ref is not None:
                depth_world = obj.matrix_world @ depth_local_ref
            elif active_curve is not None and len(active_curve.points) > 0:
                depth_world = obj.matrix_world @ Vector(active_curve.points[-1].co)
            else:
                depth_world = obj.matrix_world.translation

            world_pos = view3d_utils.region_2d_to_location_3d(region, rv3d, coord, depth_world)
            return obj.matrix_world.inverted() @ world_pos

        view_vector = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
        ray_origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)

        matrix_inv = obj.matrix_world.inverted()
        ray_orig_loc = matrix_inv @ ray_origin
        ray_dir_loc = (matrix_inv.to_3x3() @ view_vector).normalized()

        if snap_mode == 'CENTER':
            abs_x = abs(ray_dir_loc.x)
            abs_y = abs(ray_dir_loc.y)
            abs_z = abs(ray_dir_loc.z)

            if abs_x >= abs_y and abs_x >= abs_z:
                axis = 'X'
            elif abs_y >= abs_x and abs_y >= abs_z:
                axis = 'Y'
            else:
                axis = 'Z'

            dir_comp = getattr(ray_dir_loc, axis.lower())
            orig_comp = getattr(ray_orig_loc, axis.lower())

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
                setattr(hit_loc, axis.lower(), 0.0)
                return hit_loc
            return None

        elif snap_mode == 'VOLUME':
            hit1, loc1, norm1, f1 = obj.ray_cast(ray_orig_loc, ray_dir_loc, distance=10000.0)
            if hit1:
                bb = obj.bound_box
                diag = (Vector(bb[6]) - Vector(bb[0])).length
                for mult in (1e-7, 1e-6, 1e-5):
                    eps = max(diag * mult, 1e-8)
                    hit2, loc2, norm2, f2 = obj.ray_cast(loc1 + ray_dir_loc * eps, ray_dir_loc, distance=10000.0)
                    if hit2 and f2 != f1:
                        return (loc1 + loc2) * 0.5
            return None

        else:  # 'SURFACE'
            hit, loc, norm, f_idx = obj.ray_cast(ray_orig_loc, ray_dir_loc, distance=10000.0)
            if hit:
                return loc
            return None

    def modal(self, context, event):
        obj = bpy.data.objects.get(self.target_obj_name)
        if BIOMASS_OT_draw_curve._request_stop:
            BIOMASS_OT_draw_curve._request_stop = False
            self.cleanup_ui(context, obj)
            return {'FINISHED'}

        if not obj or context.active_object != obj:
            self.cleanup_ui(context, obj)
            return {'CANCELLED'}

        settings = obj.biomass_settings
        if len(settings.curves) == 0:
            self.cleanup_ui(context, obj)
            return {'FINISHED'}

        if settings.active_curve_index < 0 or settings.active_curve_index >= len(settings.curves):
            settings.active_curve_index = max(0, len(settings.curves) - 1)

        active_curve = settings.curves[settings.active_curve_index]

        # 1. ОБРАБОТКА РЕЖИМА ПЕРЕМЕЩЕНИЯ (G - Grab)
        if self.is_grabbing:
            pt_idx = active_curve.active_point_index
            if 0 <= pt_idx < len(active_curve.points):
                target_pt = active_curve.points[pt_idx]

                # Выбор оси по зажатию колёсика мыши (СКМ) как в Blender
                if event.type == 'MIDDLEMOUSE' and event.value == 'PRESS':
                    area, region = self.get_active_window_region(context, event.mouse_x, event.mouse_y)
                    if region:
                        self.is_mmb_selecting = True
                        self.mmb_moved = False
                        self.mmb_start_2d = Vector((event.mouse_x - region.x, event.mouse_y - region.y))
                    return {'RUNNING_MODAL'}

                if event.type == 'MIDDLEMOUSE' and event.value == 'RELEASE':
                    self.is_mmb_selecting = False
                    if not self.mmb_moved and self.axis_lock is not None:
                        self.axis_lock = None
                        self.restore_snap_after_axis(settings)
                        self.update_axis_guide(obj)
                        self.update_header(context, settings)
                        tag_all_viewports_redraw()
                    return {'RUNNING_MODAL'}

                # Ограничение по осям X / Y / Z (Global -> Local -> Снять ось)
                if event.type in {'X', 'Y', 'Z'} and event.value == 'PRESS':
                    if self.axis_lock != event.type:
                        self.axis_lock = event.type
                        self.axis_space = 'GLOBAL'
                        self.suspend_snap_for_axis(settings)
                    elif self.axis_space == 'GLOBAL':
                        self.axis_space = 'LOCAL'
                        self.suspend_snap_for_axis(settings)
                    else:
                        self.axis_lock = None
                        self.axis_space = 'GLOBAL'
                        self.restore_snap_after_axis(settings)

                    self.update_axis_guide(obj)
                    self.update_header(context, settings)

                    area, region = self.get_active_window_region(context, event.mouse_x, event.mouse_y)
                    if area and region:
                        coord = (event.mouse_x - region.x, event.mouse_y - region.y)
                        rv3d = area.spaces.active.region_3d
                        if self.axis_lock is not None:
                            hit_loc = self.calc_axis_constrained_loc(
                                obj, region, rv3d, coord, self.grab_orig_co, self.axis_lock, self.axis_space
                            )
                        else:
                            hit_loc = self.calc_point_loc(
                                obj, region, rv3d, coord, self.get_snap_mode(settings),
                                active_curve=active_curve, orig_pt_co=self.grab_orig_co
                            )
                        if hit_loc is not None:
                            target_pt.co = hit_loc
                            target_pt.bind_data = ""
                    tag_all_viewports_redraw()
                    return {'RUNNING_MODAL'}

                if event.type == 'MOUSEMOVE':
                    area, region = self.get_active_window_region(context, event.mouse_x, event.mouse_y)
                    if area and region:
                        coord = (event.mouse_x - region.x, event.mouse_y - region.y)
                        rv3d = area.spaces.active.region_3d

                        # Если держим колёсико — динамически подбираем ось по вектору сдвига
                        if self.is_mmb_selecting and self.mmb_start_2d is not None:
                            delta_2d = Vector(coord) - self.mmb_start_2d
                            if delta_2d.length >= 6.0:
                                self.mmb_moved = True
                                best_ax = self.pick_axis_from_2d_drag(
                                    obj, region, rv3d, self.grab_orig_co, delta_2d, self.axis_space
                                )
                                if best_ax and best_ax != self.axis_lock:
                                    self.axis_lock = best_ax
                                    self.suspend_snap_for_axis(settings)
                                    self.update_axis_guide(obj)
                                    self.update_header(context, settings)

                        if self.axis_lock is not None:
                            hit_loc = self.calc_axis_constrained_loc(
                                obj, region, rv3d, coord, self.grab_orig_co, self.axis_lock, self.axis_space
                            )
                        else:
                            hit_loc = self.calc_point_loc(
                                obj, region, rv3d, coord, self.get_snap_mode(settings),
                                active_curve=active_curve, orig_pt_co=self.grab_orig_co
                            )
                        if hit_loc is not None:
                            target_pt.co = hit_loc
                            target_pt.bind_data = ""
                        tag_all_viewports_redraw()
                    return {'RUNNING_MODAL'}

                if event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
                    if self.grab_orig_snapshot is not None:
                        self.undo_stack.append(self.grab_orig_snapshot)
                        if len(self.undo_stack) > 100:
                            self.undo_stack.pop(0)
                        self.redo_stack.clear()
                        self.grab_orig_snapshot = None
                    bind_curve_point(obj, target_pt)
                    self.is_grabbing = False
                    self.is_mmb_selecting = False
                    self.axis_lock = None
                    self.axis_space = 'GLOBAL'
                    self.restore_snap_after_axis(settings)
                    self.update_axis_guide(obj)
                    self.update_header(context, settings)
                    tag_all_viewports_redraw()
                    return {'RUNNING_MODAL'}

                if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
                    target_pt.co = self.grab_orig_co
                    target_pt.bind_data = getattr(self, "grab_orig_bind", "")
                    self.is_grabbing = False
                    self.is_mmb_selecting = False
                    self.axis_lock = None
                    self.axis_space = 'GLOBAL'
                    self.restore_snap_after_axis(settings)
                    self.update_axis_guide(obj)
                    self.update_header(context, settings)
                    tag_all_viewports_redraw()
                    return {'RUNNING_MODAL'}

            return {'RUNNING_MODAL'}

        # 2. ОБЫЧНЫЙ РЕЖИМ
        if event.type in {'ESC', 'TAB'} and event.value == 'PRESS':
            self.cleanup_ui(context, obj)
            self.report({'INFO'}, "Curve editing finished.")
            return {'FINISHED'}

        if event.type in {
            'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE',
            'TRACKPADPAN', 'TRACKPADZOOM',
            'NUMPAD_1', 'NUMPAD_2', 'NUMPAD_3', 'NUMPAD_4', 'NUMPAD_5',
            'NUMPAD_6', 'NUMPAD_7', 'NUMPAD_8', 'NUMPAD_9', 'NUMPAD_0',
            'NUMPAD_PERIOD', 'NUMPAD_PLUS', 'NUMPAD_MINUS', 'ACCENT_GRAVE', 'HOME'
        }:
            return {'PASS_THROUGH'}

        # Отмена (Ctrl+Z) и Повтор (Ctrl+Shift+Z)
        if event.type == 'Z' and event.ctrl and event.value == 'PRESS':
            if event.shift:
                if len(self.redo_stack) > 0:
                    curr = self.take_snapshot(settings.active_curve_index, active_curve)
                    self.undo_stack.append(curr)
                    snap = self.redo_stack.pop()
                    self.restore_snapshot(settings, snap)
                    tag_all_viewports_redraw()
            else:
                if len(self.undo_stack) > 0:
                    curr = self.take_snapshot(settings.active_curve_index, active_curve)
                    self.redo_stack.append(curr)
                    snap = self.undo_stack.pop()
                    self.restore_snapshot(settings, snap)
                    tag_all_viewports_redraw()
                else:
                    self.report({'INFO'}, "Nothing to undo.")
            return {'RUNNING_MODAL'}

        # Быстрое переключение режима привязки на клавишу S
        if event.type == 'S' and event.value == 'PRESS':
            curr = self.get_snap_mode(settings)
            order = ['CENTER', 'VOLUME', 'SURFACE', 'FREE']
            nxt = order[(order.index(curr) + 1) % len(order)]
            settings.snap_center = False
            settings.snap_volume = False
            settings.snap_surface = False
            if nxt == 'CENTER':
                settings.snap_center = True
            elif nxt == 'VOLUME':
                settings.snap_volume = True
            elif nxt == 'SURFACE':
                settings.snap_surface = True
            self.update_header(context, settings)
            tag_all_viewports_redraw()
            return {'RUNNING_MODAL'}

        # Запуск перемещения по клавише G
        if event.type == 'G' and event.value == 'PRESS':
            pt_idx = active_curve.active_point_index
            if 0 <= pt_idx < len(active_curve.points):
                self.is_grabbing = True
                _insert_preview["active"] = False
                self.is_mmb_selecting = False
                self.mmb_moved = False
                self.mmb_start_2d = None
                self.axis_lock = None
                self.axis_space = 'GLOBAL'
                self.saved_snap_mode = None
                self.grab_orig_co = Vector(active_curve.points[pt_idx].co)
                self.grab_orig_bind = active_curve.points[pt_idx].bind_data
                self.grab_orig_snapshot = self.take_snapshot(settings.active_curve_index, active_curve)
                self.update_axis_guide(obj)
                self.update_header(context, settings)
                return {'RUNNING_MODAL'}
            else:
                self.report({'INFO'}, "Select a point first with Left-Click!")
                return {'RUNNING_MODAL'}

        # Удаление выделенной точки по клавише X или Delete
        if event.type in {'X', 'DEL'} and event.value == 'PRESS':
            pt_idx = active_curve.active_point_index
            if 0 <= pt_idx < len(active_curve.points):
                self.undo_stack.append(self.take_snapshot(settings.active_curve_index, active_curve))
                if len(self.undo_stack) > 100:
                    self.undo_stack.pop(0)
                self.redo_stack.clear()

                active_curve.points.remove(pt_idx)
                if len(active_curve.points) == 0:
                    active_curve.active_point_index = -1
                else:
                    active_curve.active_point_index = min(pt_idx, len(active_curve.points) - 1)
                tag_all_viewports_redraw()
            return {'RUNNING_MODAL'}

        area, region = self.get_view3d_window_at(context, event.mouse_x, event.mouse_y)
        if not area or not region:
            if _insert_preview["active"]:
                _insert_preview["active"] = False
                tag_all_viewports_redraw()
            try:
                context.window.cursor_modal_restore()
            except Exception:
                pass
            return {'PASS_THROUGH'}

        try:
            context.window.cursor_modal_set('CROSS')
        except Exception:
            pass

        # Обновление предпросмотра вставки при зажатом Shift
        if event.shift or event.type in {'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self.update_insert_preview(context, obj, active_curve, event)
            tag_all_viewports_redraw()
        elif _insert_preview["active"]:
            _insert_preview["active"] = False
            tag_all_viewports_redraw()

        coord = (event.mouse_x - region.x, event.mouse_y - region.y)
        rv3d = area.spaces.active.region_3d

        # ПКМ: Добавить новую точку (или вставить между двумя узлами при Shift+ПКМ)
        if event.type == 'RIGHTMOUSE' and event.value == 'PRESS':
            if event.shift and len(active_curve.points) >= 2:
                res = self.find_closest_curve_segment(obj, region, rv3d, coord, active_curve)
                if res is not None:
                    seg_idx, seg_t = res
                    p0_co = Vector(active_curve.points[seg_idx].co)
                    p1_co = Vector(active_curve.points[seg_idx + 1].co)
                    depth_ref = p0_co.lerp(p1_co, seg_t)
                    hit_loc = self.calc_point_loc(
                        obj, region, rv3d, coord, self.get_snap_mode(settings),
                        active_curve=active_curve, depth_local_ref=depth_ref
                    )
                    if hit_loc is not None:
                        self.undo_stack.append(self.take_snapshot(settings.active_curve_index, active_curve))
                        if len(self.undo_stack) > 100:
                            self.undo_stack.pop(0)
                        self.redo_stack.clear()

                        insert_idx = seg_idx + 1
                        new_pt = active_curve.points.add()
                        new_pt.co = hit_loc
                        bind_curve_point(obj, new_pt)
                        last_idx = len(active_curve.points) - 1
                        if insert_idx < last_idx:
                            active_curve.points.move(last_idx, insert_idx)
                        active_curve.active_point_index = insert_idx
                        self.update_insert_preview(context, obj, active_curve, event)
                        tag_all_viewports_redraw()
                    else:
                        mode_name = self.get_snap_mode(settings).capitalize()
                        self.report({'WARNING'}, f"Click directly on the mesh ({mode_name} mode)!")
                    return {'RUNNING_MODAL'}

            hit_loc = self.calc_point_loc(
                obj, region, rv3d, coord, self.get_snap_mode(settings), active_curve=active_curve
            )
            if hit_loc is not None:
                self.undo_stack.append(self.take_snapshot(settings.active_curve_index, active_curve))
                if len(self.undo_stack) > 100:
                    self.undo_stack.pop(0)
                self.redo_stack.clear()

                new_pt = active_curve.points.add()
                new_pt.co = hit_loc
                bind_curve_point(obj, new_pt)
                active_curve.active_point_index = len(active_curve.points) - 1
                tag_all_viewports_redraw()
            else:
                mode_name = self.get_snap_mode(settings).capitalize()
                self.report({'WARNING'}, f"Click directly on the mesh ({mode_name} mode)!")
            return {'RUNNING_MODAL'}

        # ЛКМ: Выделить точку (без перетаскивания)
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            matrix = obj.matrix_world
            best_idx = -1
            best_dist = 15.0
            cursor_2d = Vector(coord)

            for i, pt in enumerate(active_curve.points):
                pt_2d = view3d_utils.location_3d_to_region_2d(region, rv3d, matrix @ Vector(pt.co))
                if pt_2d is not None:
                    dist = (pt_2d - cursor_2d).length
                    if dist < best_dist:
                        best_dist = dist
                        best_idx = i

            active_curve.active_point_index = best_idx
            tag_all_viewports_redraw()
            return {'RUNNING_MODAL'}

        return {'RUNNING_MODAL'}

    def invoke(self, context, event):
        obj = context.active_object
        if BIOMASS_OT_draw_curve._is_running:
            if self.mode == 'ADD' and obj and obj.type == 'MESH':
                settings = obj.biomass_settings
                next_name = self.get_next_curve_name(context, settings)
                new_item = settings.curves.add()
                new_item.name = next_name
                settings.active_curve_index = len(settings.curves) - 1
                self.update_header(context, settings)
                tag_all_viewports_redraw()
                return {'CANCELLED'}
            elif self.mode == 'EDIT':
                BIOMASS_OT_draw_curve._request_stop = True
                self.cleanup_ui(context, obj)
                return {'CANCELLED'}
            return {'CANCELLED'}

        BIOMASS_OT_draw_curve._request_stop = False
        if not obj or obj.type != 'MESH':
            self.report({'WARNING'}, "Select a mesh object!")
            return {'CANCELLED'}

        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        restore_temp_rest_pose(_edit_rest_armatures)
        self._rest_armatures = []
        enter_temp_rest_pose(obj, self._rest_armatures)

        self.target_obj_name = obj.name
        self.is_grabbing = False
        self.is_mmb_selecting = False
        self.mmb_moved = False
        self.mmb_start_2d = None
        self.axis_lock = None
        self.axis_space = 'GLOBAL'
        self.saved_snap_mode = None
        self.grab_orig_co = None
        self.grab_orig_bind = ""
        self.grab_orig_snapshot = None
        self.undo_stack = []
        self.redo_stack = []

        settings = obj.biomass_settings
        if self.mode == 'ADD' or len(settings.curves) == 0:
            next_name = self.get_next_curve_name(context, settings)
            new_item = settings.curves.add()
            new_item.name = next_name
            settings.active_curve_index = len(settings.curves) - 1

        if settings.active_curve_index >= len(settings.curves):
            settings.active_curve_index = max(0, len(settings.curves) - 1)

        sync_curves_with_apply_transform(obj)
        BIOMASS_OT_draw_curve._is_running = True
        context.window.cursor_modal_set('CROSS')
        self.update_header(context, settings)

        context.window_manager.modal_handler_add(self)
        tag_all_viewports_redraw()
        return {'RUNNING_MODAL'}

CLASSES = (
    BIOMASS_OT_pick_segment,
    BIOMASS_OT_draw_curve,
)