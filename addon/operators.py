import bpy
import bmesh
from mathutils import Vector
from collections import defaultdict, deque
from .utils import ATTR_CUT_EDGE, ATTR_SEGMENT_ID, ensure_mesh_attributes, tag_all_viewports_redraw, get_free_boundary_name, recalculate_curves_length, format_mass, format_volume, format_length, enter_temp_rest_pose, _edit_rest_armatures

class BIOMASS_OT_add_boundary(bpy.types.Operator):
    bl_idname = "biomass.add_boundary"
    bl_label = "Add Virtual Boundary"
    bl_description = "Convert selected closed edge loop in Edit Mode into a virtual boundary"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.active_object and context.active_object.type == 'MESH'

    def execute(self, context):
        if context.mode != 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='EDIT')
            enter_temp_rest_pose(context.active_object, _edit_rest_armatures)
            tag_all_viewports_redraw()
            return {'FINISHED'}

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

        bm.edges.ensure_lookup_table()
        
        # Получаем строго упорядоченный цикл вершин
        from .utils import get_ordered_vertices_from_edges
        ordered_verts = get_ordered_vertices_from_edges(selected_edges)

        settings = obj.biomass_settings
        b_item = settings.boundaries.add()
        b_item.name = f"Boundary {len(settings.boundaries)}"
        b_item.edge_indices = ",".join(str(v) for v in ordered_verts)
        
        settings.active_boundary_index = len(settings.boundaries) - 1

        bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        mesh.update()
        enter_temp_rest_pose(obj, _edit_rest_armatures)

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
    bl_description = "Create a mirrored virtual boundary across the model symmetry plane"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'MESH' and len(obj.biomass_settings.boundaries) > 0

    def execute(self, context):
        obj = context.active_object
        mesh = obj.data
        settings = obj.biomass_settings
        
        idx = settings.active_boundary_index
        if idx < 0 or idx >= len(settings.boundaries):
            self.report({'ERROR'}, "Select a boundary to symmetrize!")
            return {'CANCELLED'}

        active_b = settings.boundaries[idx]
        if not active_b.edge_indices:
            self.report({'ERROR'}, "Active boundary has no edges!")
            return {'CANCELLED'}

        # Берем уже упорядоченные вершины исходной границы
        target_vert_indices = [int(x) for x in active_b.edge_indices.split(",") if x]

        is_edit_mode = (context.mode == 'EDIT_MESH')
        bm = bmesh.from_edit_mesh(mesh) if is_edit_mode else bmesh.new()
        if not is_edit_mode:
            bm.from_mesh(mesh)

        bm.edges.ensure_lookup_table()
        bm.verts.ensure_lookup_table()
        
        cut_layer = bm.edges.layers.int.get(ATTR_CUT_EDGE)
        if not cut_layer:
            cut_layer = bm.edges.layers.int.new(ATTR_CUT_EDGE)

        # Определяем ось симметрии по исходным вершинам
        source_verts = [bm.verts[v_idx] for v_idx in target_vert_indices if v_idx < len(bm.verts)]
        tolerance = 0.001
        axis, count = detect_symmetry_axis(bm, source_verts, tolerance)
        if not axis:
            if not is_edit_mode:
                bm.free()
            self.report({'ERROR'}, "Auto-detection failed: No symmetric counterpart found within 1mm!")
            return {'CANCELLED'}
            
        mirrored_ordered_verts = []
        
        # Зеркалим вершины СТРОГО в том же последовательном порядке
        for v_idx in target_vert_indices:
            if v_idx >= len(bm.verts):
                continue
            v = bm.verts[v_idx]
            if axis == 'X':
                t = Vector((-v.co.x, v.co.y, v.co.z))
            else:
                t = Vector((v.co.x, -v.co.y, v.co.z))

            mv = min(bm.verts, key=lambda mv_cand: (mv_cand.co - t).length_squared)
            mirrored_ordered_verts.append(mv.index)

        # Убираем подряд идущие дубликаты вершин
        dedup_verts = []
        for v_idx in mirrored_ordered_verts:
            if not dedup_verts or dedup_verts[-1] != v_idx:
                dedup_verts.append(v_idx)
        if len(dedup_verts) > 1 and dedup_verts[0] == dedup_verts[-1]:
            dedup_verts.pop()

        def find_shortest_edge_path(v_start, v_end, max_depth=20):
            if v_start == v_end:
                return [], []
            shared = set(v_start.link_edges).intersection(v_end.link_edges)
            if shared:
                return [next(iter(shared))], []
            queue = deque([(v_start, [], [])])
            visited = {v_start}
            while queue:
                curr, edges_path, verts_path = queue.popleft()
                if len(edges_path) >= max_depth:
                    continue
                for e in curr.link_edges:
                    nxt = e.other_vert(curr)
                    if nxt == v_end:
                        return edges_path + [e], verts_path
                    if nxt not in visited:
                        visited.add(nxt)
                        queue.append((nxt, edges_path + [e], verts_path + [nxt.index]))
            return [], []

        # Маркируем рёбра (и автоматически достраиваем мостики по сетке при разрывах)
        final_ordered_verts = []
        for i in range(len(dedup_verts)):
            v0_idx = dedup_verts[i]
            v1_idx = dedup_verts[(i + 1) % len(dedup_verts)]
            final_ordered_verts.append(v0_idx)

            mv0 = bm.verts[v0_idx]
            mv1 = bm.verts[v1_idx]
            path_edges, mid_verts = find_shortest_edge_path(mv0, mv1)
            for m_edge in path_edges:
                m_edge[cut_layer] = 1
            final_ordered_verts.extend(mid_verts)

        if is_edit_mode:
            bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        else:
            bm.to_mesh(mesh)
            bm.free()

        new_b = settings.boundaries.add()
        new_b.name = f"{active_b.name} (Sym)"
        new_b.edge_indices = ",".join(str(v) for v in final_ordered_verts)

        from_idx = len(settings.boundaries) - 1
        to_idx = idx + 1
        settings.boundaries.move(from_idx, to_idx)
        settings.active_boundary_index = to_idx

        mesh.update()
        tag_all_viewports_redraw()
        self.report({'INFO'}, f"Symmetric boundary created: {new_b.name} (Axis: {axis}).")
        return {'FINISHED'}

class BIOMASS_OT_remove_boundary_item(bpy.types.Operator):
    bl_idname = "biomass.remove_boundary_item"
    bl_label = "Delete"
    bl_description = "Delete the selected virtual boundary"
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
        
        if 0 <= idx < len(settings.boundaries):
            b_item = settings.boundaries[idx]
            
            if b_item.edge_indices:
                target_verts = {int(x) for x in b_item.edge_indices.split(",") if x}
                
                is_edit_mode = (context.mode == 'EDIT_MESH')
                bm = bmesh.from_edit_mesh(mesh) if is_edit_mode else bmesh.new()
                if not is_edit_mode:
                    bm.from_mesh(mesh)
                    
                cut_layer = bm.edges.layers.int.get(ATTR_CUT_EDGE)
                if cut_layer:
                    for e in bm.edges:
                        v0, v1 = e.verts[0].index, e.verts[1].index
                        if v0 in target_verts and v1 in target_verts:
                            e[cut_layer] = 0
                            
                if is_edit_mode:
                    bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
                else:
                    bm.to_mesh(mesh)
                    bm.free()

            settings.boundaries.remove(idx)
            if idx >= len(settings.boundaries):
                settings.active_boundary_index = max(0, len(settings.boundaries) - 1)

        mesh.update()
        tag_all_viewports_redraw()
        self.report({'INFO'}, "Boundary deleted.")
        return {'FINISHED'}

class BIOMASS_OT_clear_all_boundaries(bpy.types.Operator):
    bl_idname = "biomass.clear_all_boundaries"
    bl_label = "Delete All"
    bl_description = "Delete all virtual boundaries from the mesh"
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

        obj.biomass_settings.boundaries.clear()
        mesh.update()
        tag_all_viewports_redraw()
        self.report({'INFO'}, "All boundaries cleared.")
        return {'FINISHED'}

class BIOMASS_OT_calculate_mass(bpy.types.Operator):
    bl_idname = "biomass.calculate_mass"
    bl_label = "Calculate"
    bl_description = "Calculate volume, mass, and curve lengths for the segmented model"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.active_object and context.active_object.type == 'MESH'

    def execute(self, context):
        obj = context.active_object
        settings = obj.biomass_settings
        ensure_mesh_attributes(obj.data)
        recalculate_curves_length(obj)

        if "biomass_cut_indices" in obj:
            del obj["biomass_cut_indices"]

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
            settings.average_density = 0.0
            settings.has_center_of_mass = False
            settings.has_inertia = False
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

        ground_z = min((v.co.z for v in bm.verts), default=0.0)
        settings.com_ground_z = ground_z

        anchor = obj.matrix_world.translation.copy()
        seg_density_map = {seg.id: seg.density for seg in settings.segments}
        s_anchor_total = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]

        island_data = {}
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

            # Точный расчёт центра объёма и моментов инерции через тетраэдры
            weighted_center = Vector((0.0, 0.0, 0.0))
            signed_vol_sum = 0.0
            s_isl = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
            track_inertia = (seg_id in seg_density_map)

            for face in sub_bm.faces:
                v_list = face.verts
                if len(v_list) >= 3:
                    p0 = v_list[0].co - anchor
                    for k in range(1, len(v_list) - 1):
                        p1 = v_list[k].co - anchor
                        p2 = v_list[k + 1].co - anchor
                        det = p0.dot(p1.cross(p2))
                        tet_vol = det / 6.0
                        tet_centroid = (p0 + p1 + p2) * 0.25
                        weighted_center += tet_centroid * tet_vol
                        signed_vol_sum += tet_vol

                        if track_inertia:
                            c_diag = det / 60.0
                            c_off = det / 120.0
                            s_isl[0][0] += c_diag * (p0.x*p0.x + p1.x*p1.x + p2.x*p2.x + p0.x*p1.x + p0.x*p2.x + p1.x*p2.x)
                            s_isl[1][1] += c_diag * (p0.y*p0.y + p1.y*p1.y + p2.y*p2.y + p0.y*p1.y + p0.y*p2.y + p1.y*p2.y)
                            s_isl[2][2] += c_diag * (p0.z*p0.z + p1.z*p1.z + p2.z*p2.z + p0.z*p1.z + p0.z*p2.z + p1.z*p2.z)

                            s_isl[0][1] += c_off * (p0.x*(2*p0.y + p1.y + p2.y) + p1.x*(p0.y + 2*p1.y + p2.y) + p2.x*(p0.y + p1.y + 2*p2.y))
                            s_isl[0][2] += c_off * (p0.x*(2*p0.z + p1.z + p2.z) + p1.x*(p0.z + 2*p1.z + p2.z) + p2.x*(p0.z + p1.z + 2*p2.z))
                            s_isl[1][2] += c_off * (p0.y*(2*p0.z + p1.z + p2.z) + p1.y*(p0.z + 2*p1.z + p2.z) + p2.y*(p0.z + p1.z + 2*p2.z))

            if abs(signed_vol_sum) > 1e-12:
                center_island = anchor + (weighted_center / signed_vol_sum)
                if track_inertia:
                    factor = (vol / signed_vol_sum) * seg_density_map[seg_id]
                    s_isl[1][0] = s_isl[0][1]
                    s_isl[2][0] = s_isl[0][2]
                    s_isl[2][1] = s_isl[1][2]
                    for r in range(3):
                        for c in range(3):
                            s_anchor_total[r][c] += s_isl[r][c] * factor
            else:
                center_island = sum((v.co for v in sub_bm.verts), Vector((0.0, 0.0, 0.0))) / max(len(sub_bm.verts), 1)

            sub_bm.free()

            if seg_id not in island_data:
                island_data[seg_id] = {"vol": 0.0, "w_center": Vector((0.0, 0.0, 0.0))}
            island_data[seg_id]["vol"] += vol
            island_data[seg_id]["w_center"] += center_island * vol

        bm.free()
        eval_obj.to_mesh_clear()

        total_vol = 0.0
        total_m = 0.0
        weighted_com = Vector((0.0, 0.0, 0.0))

        for seg in settings.segments:
            s_info = island_data.get(seg.id, {"vol": 0.0, "w_center": Vector((0.0, 0.0, 0.0))})
            vol = s_info["vol"]
            seg.volume = vol
            seg.mass = vol * seg.density
            total_vol += seg.volume
            total_m += seg.mass

            if vol > 1e-9 and seg.mass > 0.0:
                seg_centroid = s_info["w_center"] / vol
                weighted_com += seg_centroid * seg.mass

        unassigned_vol = sum(d["vol"] for s_id, d in island_data.items() if s_id not in [s.id for s in settings.segments])
        calculated_sum_vol = total_vol + unassigned_vol

        if total_m > 1e-6:
            com_world = weighted_com / total_m
            m_inv = obj.matrix_world.inverted()
            settings.center_of_mass = m_inv @ com_world
            settings.has_center_of_mass = True

            try:
                import numpy as np
                r_rel = com_world - anchor
                s_mat = np.array(s_anchor_total, dtype=np.float64)
                s_com = s_mat - total_m * np.outer([r_rel.x, r_rel.y, r_rel.z], [r_rel.x, r_rel.y, r_rel.z])
                cov = s_com / total_m
                eigvals, eigvecs = np.linalg.eigh(cov)
                eigvals = np.maximum(eigvals, 1e-12)
                radii = np.sqrt(5.0 * eigvals)

                m_inv_3 = m_inv.to_3x3()
                settings.inertia_axis_1 = m_inv_3 @ (Vector(eigvecs[:, 0]) * float(radii[0]))
                settings.inertia_axis_2 = m_inv_3 @ (Vector(eigvecs[:, 1]) * float(radii[1]))
                settings.inertia_axis_3 = m_inv_3 @ (Vector(eigvecs[:, 2]) * float(radii[2]))
                settings.has_inertia = True
            except Exception as e:
                print(f"[BioMass Inertia Error]: {e}")
                settings.has_inertia = False
        else:
            settings.has_center_of_mass = False
            settings.has_inertia = False

        settings.total_volume = total_vol
        settings.total_mass = total_m
        settings.average_density = (total_m / total_vol) if total_vol > 1e-12 else 0.0

        diff = abs(calculated_sum_vol - uncut_vol)
        settings.volume_error_diff = diff
        settings.volume_error_pct = (diff / uncut_vol * 100.0) if uncut_vol > 1e-8 else 0.0

        tag_all_viewports_redraw()
        self.report({'INFO'}, f"Calculation finished. Spine: {format_length(settings.spine_length)} | Mass: {format_mass(total_m)} | Error: {format_volume(diff)}")
        return {'FINISHED'}

class BIOMASS_OT_remove_segment_item(bpy.types.Operator):
    bl_idname = "biomass.remove_segment_item"
    bl_label = "Delete"
    bl_description = "Delete the selected segment and unassign its faces"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            return False
        s = obj.biomass_settings
        return 0 <= s.active_segment_index < len(s.segments)

    def execute(self, context):
        obj = context.active_object
        settings = obj.biomass_settings
        idx = settings.active_segment_index
        if not (0 <= idx < len(settings.segments)):
            return {'CANCELLED'}
        
        removed_seg = settings.segments[idx]
        removed_id = removed_seg.id
        seg_attr = obj.data.attributes.get(ATTR_SEGMENT_ID)
        if seg_attr:
            for item in seg_attr.data:
                if item.value == removed_id:
                    item.value = -1

        settings.segments.remove(idx)
        if len(settings.segments) == 0:
            settings.active_segment_index = -1
        elif idx >= len(settings.segments):
            settings.active_segment_index = len(settings.segments) - 1
        tag_all_viewports_redraw()
        self.report({'INFO'}, "Segment deleted.")
        return {'FINISHED'}

class BIOMASS_OT_clear_all_segments(bpy.types.Operator):
    bl_idname = "biomass.clear_all_segments"
    bl_label = "Delete All"
    bl_description = "Delete all segments and clear face assignments"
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
        settings.active_segment_index = -1
        seg_attr = mesh.attributes.get(ATTR_SEGMENT_ID)
        if seg_attr:
            for item in seg_attr.data:
                item.value = -1

        tag_all_viewports_redraw()
        self.report({'INFO'}, "All segments cleared.")
        return {'FINISHED'}

class BIOMASS_OT_remove_curve_item(bpy.types.Operator):
    bl_idname = "biomass.remove_curve_item"
    bl_label = "Delete"
    bl_description = "Delete the selected virtual curve"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'MESH' and len(obj.biomass_settings.curves) > 0

    def execute(self, context):
        obj = context.active_object
        settings = obj.biomass_settings
        idx = settings.active_curve_index

        if 0 <= idx < len(settings.curves):
            settings.curves.remove(idx)
            if idx >= len(settings.curves):
                settings.active_curve_index = max(0, len(settings.curves) - 1)

        tag_all_viewports_redraw()
        self.report({'INFO'}, "Curve deleted.")
        return {'FINISHED'}

class BIOMASS_OT_clear_all_curves(bpy.types.Operator):
    bl_idname = "biomass.clear_all_curves"
    bl_label = "Delete All"
    bl_description = "Delete all virtual curves"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'MESH' and len(obj.biomass_settings.curves) > 0

    def execute(self, context):
        obj = context.active_object
        settings = obj.biomass_settings
        settings.curves.clear()
        settings.active_curve_index = 0
        settings.spine_length = 0.0
        tag_all_viewports_redraw()
        self.report({'INFO'}, "All curves cleared.")
        return {'FINISHED'}

CLASSES = (
    BIOMASS_OT_add_boundary,
    BIOMASS_OT_symmetrize_boundary,
    BIOMASS_OT_remove_boundary_item,
    BIOMASS_OT_clear_all_boundaries,
    BIOMASS_OT_calculate_mass,
    BIOMASS_OT_remove_segment_item,
    BIOMASS_OT_clear_all_segments,
    BIOMASS_OT_remove_curve_item,
    BIOMASS_OT_clear_all_curves,
)