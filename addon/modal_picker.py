import bpy
import bmesh
from bpy_extras import view3d_utils
from collections import deque
from .utils import ATTR_CUT_EDGE, ATTR_SEGMENT_ID, ensure_mesh_attributes, tag_all_viewports_redraw

class BIOMASS_OT_pick_segment(bpy.types.Operator):
    bl_idname = "biomass.pick_segment"
    bl_label = "Pick Segment from Viewport"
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
            self.report({'INFO'}, "Selection cancelled.")
            return {'CANCELLED'}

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
                    self.cleanup_ui(context)
                    tag_all_viewports_redraw()
                    return {'FINISHED'}
                else:
                    self.report({'WARNING'}, "Missed! Click directly on the mesh.")
            except Exception as e:
                self.cleanup_ui(context)
                self.report({'ERROR'}, f"Error: {e}")
                return {'CANCELLED'}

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
        context.area.header_text_set("BioMass Pick: Left-Click segment | Right-Click or ESC to exit")
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def process_face_selection(self, context, obj, hit_face_idx):
        ensure_mesh_attributes(obj.data)

        cut_indices = set(obj.get("biomass_cut_indices", []))
        
        boundary_vertex_pairs = set()
        for idx in cut_indices:
            if idx < len(obj.data.edges):
                e = obj.data.edges[idx]
                v0, v1 = e.vertices[0], e.vertices[1]
                boundary_vertex_pairs.add(tuple(sorted((v0, v1))))

        bm = bmesh.new()
        bm.from_mesh(obj.data)
        bm.faces.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.verts.ensure_lookup_table()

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
                v0, v1 = edge.verts[0].index, edge.verts[1].index
                pair = tuple(sorted((v0, v1)))
                
                if pair in boundary_vertex_pairs:
                    continue

                for linked_face in edge.link_faces:
                    if linked_face not in visited:
                        visited.add(linked_face)
                        queue.append(linked_face)

        island_face_indices = [f.index for f in visited]
        print(f"[BioMass DEBUG] Island faces found: {len(island_face_indices)} of {len(bm.faces)}")

        seg_attr = obj.data.attributes.get(ATTR_SEGMENT_ID)
        settings = obj.biomass_settings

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
        # Плотность больше не перебивается вручную, берется default (1000.0) из properties.py
        settings.active_segment_index = len(settings.segments) - 1

        tag_all_viewports_redraw()
        self.report({'INFO'}, f"Created {new_item.name} ({len(island_face_indices)} faces)")

CLASSES = (
    BIOMASS_OT_pick_segment,
)