import bpy
import bmesh
from mathutils import Vector
from collections import defaultdict, deque
from .utils import ATTR_CUT_EDGE, ATTR_SEGMENT_ID, ensure_mesh_attributes, tag_all_viewports_redraw, get_all_cut_loops, sync_boundary_list

class BIOMASS_OT_add_boundary(bpy.types.Operator):
    bl_idname = "biomass.add_boundary"
    bl_label = "Add Virtual Boundary"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (context.active_object and
                context.active_object.type == 'MESH' and
                context.mode == 'EDIT_MESH')

    def execute(self, context):
        obj = context.active_object
        mesh = obj.data
        ensure_mesh_attributes(mesh)
        
        bm = bmesh.from_edit_mesh(mesh)
        selected_edges = [e for e in bm.edges if e.select]
        
        if not selected_edges:
            self.report({'WARNING'}, "Select edges first!")
            return {'CANCELLED'}

        vert_deg = defaultdict(int)
        for e in selected_edges:
            vert_deg[e.verts[0]] += 1
            vert_deg[e.verts[1]] += 1

        non_two = [v for v, deg in vert_deg.items() if deg != 2]
        if non_two:
            self.report({'ERROR'}, "Edge loop is not closed or has branching!")
            return {'CANCELLED'}

        cut_layer = bm.edges.layers.int.get(ATTR_CUT_EDGE)
        if not cut_layer:
            cut_layer = bm.edges.layers.int.new(ATTR_CUT_EDGE)

        for e in selected_edges:
            e[cut_layer] = 1

        bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        mesh.update()
        
        sync_boundary_list(obj)
        tag_all_viewports_redraw()
        self.report({'INFO'}, f"Virtual boundary created ({len(selected_edges)} edges).")
        return {'FINISHED'}

def detect_symmetry_axis(bm, source_verts, tolerance):
    x_matches = 0
    y_matches = 0
    for v in source_verts:
        target_x = Vector((-v.co.x, v.co.y, v.co.z))
        closest_x = min(bm.verts, key=lambda mv: (mv.co - target_x).length_squared)
        if (closest_x.co - target_x).length < tolerance:
            x_matches += 1
            
        target_y = Vector((v.co.x, -v.co.y, v.co.z))
        closest_y = min(bm.verts, key=lambda mv: (mv.co - target_y).length_squared)
        if (closest_y.co - target_y).length < tolerance:
            y_matches += 1
            
    threshold = len(source_verts) * 0.5
    if x_matches >= y_matches and x_matches >= threshold:
        return 'X', x_matches
    elif y_matches > x_matches and y_matches >= threshold:
        return 'Y', y_matches
    return None, 0

class BIOMASS_OT_symmetrize_boundary(bpy.types.Operator):
    bl_idname = "biomass.symmetrize_boundary"
    bl_label = "Symmetrize Boundary"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'MESH' and len(obj.biomass_settings.boundaries) > 0

    def execute(self, context):
        obj = context.active_object
        mesh = obj.data
        settings = obj.biomass_settings
        
        loops = get_all_cut_loops(obj)
        idx = settings.active_boundary_index
        if not loops or idx >= len(loops):
            self.report({'ERROR'}, "Active boundary not found!")
            return {'CANCELLED'}

        # Запоминаем имя исходной границы
        source_name = settings.boundaries[idx].name

        is_edit_mode = (context.mode == 'EDIT_MESH')
        if is_edit_mode:
            bm = bmesh.from_edit_mesh(mesh)
        else:
            bm = bmesh.new()
            bm.from_mesh(mesh)

        bm.edges.ensure_lookup_table()
        bm.verts.ensure_lookup_table()
        
        cut_layer = bm.edges.layers.int.get(ATTR_CUT_EDGE)
        if not cut_layer:
            cut_layer = bm.edges.layers.int.new(ATTR_CUT_EDGE)

        target_verts = loops[idx]["verts"]
        source_edges = []
        for e in bm.edges:
            v0, v1 = e.verts[0].index, e.verts[1].index
            if v0 in target_verts and v1 in target_verts:
                source_edges.append(e)

        source_verts = {e.verts[0] for e in source_edges}.union({e.verts[1] for e in source_edges})
        
        tolerance = 0.001
        axis, count = detect_symmetry_axis(bm, source_verts, tolerance)
        if not axis:
            if not is_edit_mode:
                bm.free()
            self.report({'ERROR'}, "Auto-detection failed: No symmetric counterpart found within 1mm!")
            return {'CANCELLED'}
            
        for edge in source_edges:
            v0, v1 = edge.verts[0], edge.verts[1]
            if axis == 'X':
                t0 = Vector((-v0.co.x, v0.co.y, v0.co.z))
                t1 = Vector((-v1.co.x, v1.co.y, v1.co.z))
            else:
                t0 = Vector((v0.co.x, -v0.co.y, v0.co.z))
                t1 = Vector((v1.co.x, -v1.co.y, v1.co.z))
                
            mv0 = min(bm.verts, key=lambda mv: (mv.co - t0).length_squared)
            mv1 = min(bm.verts, key=lambda mv: (mv.co - t1).length_squared)
            
            if (mv0.co - t0).length <= tolerance and (mv1.co - t1).length <= tolerance:
                shared_edges = set(mv0.link_edges).intersection(mv1.link_edges)
                if shared_edges:
                    m_edge = list(shared_edges)[0]
                    m_edge[cut_layer] = 1

        if is_edit_mode:
            bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        else:
            bm.to_mesh(mesh)
            bm.free()

        # Создаем симметричный элемент с именем [Имя (Sym)]
        new_b = settings.boundaries.add()
        new_b.name = f"{source_name} (Sym)"

        # Перемещаем новую границу сразу после исходной
        from_idx = len(settings.boundaries) - 1
        to_idx = idx + 1
        settings.boundaries.move(from_idx, to_idx)
        
        # Делаем новую границу активной
        settings.active_boundary_index = to_idx

        mesh.update()
        tag_all_viewports_redraw()
        self.report({'INFO'}, f"Symmetric boundary created: {new_b.name} (Axis: {axis}).")
        return {'FINISHED'}

class BIOMASS_OT_remove_boundary_item(bpy.types.Operator):
    bl_idname = "biomass.remove_boundary_item"
    bl_label = "Delete"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and len(obj.biomass_settings.boundaries) > 0

    def execute(self, context):
        obj = context.active_object
        mesh = obj.data
        settings = obj.biomass_settings
        idx = settings.active_boundary_index
        
        loops = get_all_cut_loops(obj)
        if 0 <= idx < len(loops):
            target_loop_verts = loops[idx]["verts"]
            
            is_edit_mode = (context.mode == 'EDIT_MESH')
            bm = bmesh.from_edit_mesh(mesh) if is_edit_mode else bmesh.new()
            if not is_edit_mode:
                bm.from_mesh(mesh)
                
            cut_layer = bm.edges.layers.int.get(ATTR_CUT_EDGE)
            if cut_layer:
                for e in bm.edges:
                    v0, v1 = e.verts[0].index, e.verts[1].index
                    if v0 in target_loop_verts and v1 in target_loop_verts:
                        e[cut_layer] = 0
                        
            if is_edit_mode:
                bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
            else:
                bm.to_mesh(mesh)
                bm.free()

        mesh.update()
        tag_all_viewports_redraw()
        self.report({'INFO'}, "Boundary deleted.")
        return {'FINISHED'}

class BIOMASS_OT_clear_all_boundaries(bpy.types.Operator):
    bl_idname = "biomass.clear_all_boundaries"
    bl_label = "Delete All"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.active_object and context.active_object.type == 'MESH' and len(context.active_object.biomass_settings.boundaries) > 0

    def execute(self, context):
        obj = context.active_object
        mesh = obj.data
        
        is_edit_mode = (context.mode == 'EDIT_MESH')
        bm = bmesh.from_edit_mesh(mesh) if is_edit_mode else bmesh.new()
        if not is_edit_mode:
            bm.from_mesh(mesh)
            
        cut_layer = bm.edges.layers.int.get(ATTR_CUT_EDGE)
        if cut_layer:
            for e in bm.edges:
                e[cut_layer] = 0
                
        if is_edit_mode:
            bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        else:
            bm.to_mesh(mesh)
            bm.free()

        # Мгновенно очищаем коллекцию и сбрасываем индекс
        obj.biomass_settings.boundaries.clear()
        obj.biomass_settings.active_boundary_index = -1

        mesh.update()
        tag_all_viewports_redraw()
        self.report({'INFO'}, "All boundaries cleared.")
        return {'FINISHED'}

class BIOMASS_OT_calculate_mass(bpy.types.Operator):
    bl_idname = "biomass.calculate_mass"
    bl_label = "Calculate Mass"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.active_object and context.active_object.type == 'MESH'

    def execute(self, context):
        obj = context.active_object
        settings = obj.biomass_settings
        ensure_mesh_attributes(obj.data)

        depsgraph = context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(depsgraph)
        eval_mesh = eval_obj.to_mesh()

        bm = bmesh.new()
        bm.from_mesh(eval_mesh)
        bm.transform(obj.matrix_world)
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()

        is_watertight = all(len(e.link_faces) == 2 for e in bm.edges)
        settings.is_manifold = is_watertight

        if not is_watertight:
            bm.free()
            eval_obj.to_mesh_clear()
            
            settings.total_volume = 0.0
            settings.total_mass = 0.0
            settings.uncut_volume = 0.0
            settings.volume_error_diff = 0.0
            settings.volume_error_pct = 0.0
            for seg in settings.segments:
                seg.volume = 0.0
                seg.mass = 0.0

            tag_all_viewports_redraw()
            self.report({'ERROR'}, "Calculation aborted: Model is non-manifold (has holes or errors)!")
            return {'CANCELLED'}

        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        uncut_vol = abs(bm.calc_volume(signed=False))
        settings.uncut_volume = uncut_vol

        cut_layer = bm.edges.layers.int.get(ATTR_CUT_EDGE)
        seg_attr = eval_mesh.attributes.get(ATTR_SEGMENT_ID)

        cut_edges = [e for e in bm.edges if cut_layer and e[cut_layer] == 1]
        if cut_edges:
            bmesh.ops.split_edges(bm, edges=cut_edges)

        unvisited = set(bm.faces)
        islands = []
        while unvisited:
            seed = unvisited.pop()
            island_faces = [seed]
            queue = deque([seed])
            while queue:
                cf = queue.popleft()
                for e in cf.edges:
                    for nf in e.link_faces:
                        if nf in unvisited:
                            unvisited.remove(nf)
                            queue.append(nf)
                            island_faces.append(nf)
            islands.append(island_faces)

        island_volumes = {}
        for island in islands:
            seg_id = -1
            if seg_attr:
                ids = [seg_attr.data[f.index].value for f in island if f.index < len(seg_attr.data) and seg_attr.data[f.index].value >= 0]
                if ids:
                    seg_id = max(set(ids), key=ids.count)

            sub_bm = bmesh.new()
            v_map = {}
            for f in island:
                sub_verts = []
                for v in f.verts:
                    if v not in v_map:
                        v_map[v] = sub_bm.verts.new(v.co)
                    sub_verts.append(v_map[v])
                sub_bm.faces.new(sub_verts)

            sub_bm.verts.ensure_lookup_table()
            sub_bm.edges.ensure_lookup_table()
            sub_bm.faces.ensure_lookup_table()

            open_edges = [e for e in sub_bm.edges if e.is_boundary]
            if open_edges:
                bmesh.ops.holes_fill(sub_bm, edges=open_edges, sides=0)

            bmesh.ops.recalc_face_normals(sub_bm, faces=sub_bm.faces)
            vol = abs(sub_bm.calc_volume(signed=False))
            sub_bm.free()

            island_volumes[seg_id] = island_volumes.get(seg_id, 0.0) + vol

        bm.free()
        eval_obj.to_mesh_clear()

        total_vol = 0.0
        total_m = 0.0

        for seg in settings.segments:
            vol = island_volumes.get(seg.id, 0.0)
            seg.volume = vol
            seg.mass = vol * seg.density
            total_vol += seg.volume
            total_m += seg.mass

        unassigned_vol = sum(v for s_id, v in island_volumes.items() if s_id not in [s.id for s in settings.segments])
        calculated_sum_vol = total_vol + unassigned_vol

        settings.total_volume = total_vol
        settings.total_mass = total_m

        diff = abs(calculated_sum_vol - uncut_vol)
        settings.volume_error_diff = diff
        settings.volume_error_pct = (diff / uncut_vol * 100.0) if uncut_vol > 1e-8 else 0.0

        tag_all_viewports_redraw()
        self.report({'INFO'}, f"Calculation finished. Mass: {total_m:.1f} kg | Error: {diff:.5f} m³")
        return {'FINISHED'}

class BIOMASS_OT_remove_segment_item(bpy.types.Operator):
    bl_idname = "biomass.remove_segment_item"
    bl_label = "Delete"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and len(obj.biomass_settings.segments) > 0

    def execute(self, context):
        obj = context.active_object
        settings = obj.biomass_settings
        idx = settings.active_segment_index
        
        removed_seg = settings.segments[idx]
        removed_id = removed_seg.id
        seg_attr = obj.data.attributes.get(ATTR_SEGMENT_ID)
        if seg_attr:
            for item in seg_attr.data:
                if item.value == removed_id:
                    item.value = -1

        settings.segments.remove(idx)
        if idx >= len(settings.segments):
            settings.active_segment_index = max(0, len(settings.segments) - 1)
        tag_all_viewports_redraw()
        self.report({'INFO'}, "Segment deleted.")
        return {'FINISHED'}

class BIOMASS_OT_clear_all_segments(bpy.types.Operator):
    bl_idname = "biomass.clear_all_segments"
    bl_label = "Delete All"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and len(obj.biomass_settings.segments) > 0

    def execute(self, context):
        obj = context.active_object
        mesh = obj.data
        settings = obj.biomass_settings
        
        settings.segments.clear()
        seg_attr = mesh.attributes.get(ATTR_SEGMENT_ID)
        if seg_attr:
            for item in seg_attr.data:
                item.value = -1

        tag_all_viewports_redraw()
        self.report({'INFO'}, "All segments cleared.")
        return {'FINISHED'}

CLASSES = (
    BIOMASS_OT_add_boundary,
    BIOMASS_OT_symmetrize_boundary,
    BIOMASS_OT_remove_boundary_item,
    BIOMASS_OT_clear_all_boundaries,
    BIOMASS_OT_calculate_mass,
    BIOMASS_OT_remove_segment_item,
    BIOMASS_OT_clear_all_segments,
)