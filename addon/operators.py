import bpy
import bmesh
import mathutils
from mathutils import Vector
from collections import defaultdict, deque
from .utils import ATTR_CUT_EDGE, ATTR_SEGMENT_ID, ensure_mesh_attributes, tag_all_viewports_redraw, get_free_boundary_name, recalculate_curves_length, format_mass, format_volume, format_length, enter_temp_rest_pose, _edit_rest_armatures, load_segment_presets, save_segment_presets, load_curve_presets, save_curve_presets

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

def _convex_hull_2d_indices(pts_2d):
    """Возвращает индексы точек выпуклой оболочки против часовой стрелки"""
    n = len(pts_2d)
    if n <= 2:
        return list(range(n))

    order = sorted(range(n), key=lambda i: (pts_2d[i][0], pts_2d[i][1]))

    def cross(o_idx, a_idx, b_idx):
        ox, oy = pts_2d[o_idx]
        ax, ay = pts_2d[a_idx]
        bx, by = pts_2d[b_idx]
        return (ax - ox) * (by - oy) - (ay - oy) * (bx - ox)

    lower = []
    for i in order:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], i) <= 1e-9:
            lower.pop()
        lower.append(i)

    upper = []
    for i in reversed(order):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], i) <= 1e-9:
            upper.pop()
        upper.append(i)

    return lower[:-1] + upper[:-1]

def _is_point_in_support(c_xy, pts_2d, hull_indices, tol_radius):
    if len(pts_2d) == 0:
        return False
    if len(pts_2d) == 1:
        dx = c_xy[0] - pts_2d[0][0]
        dy = c_xy[1] - pts_2d[0][1]
        return (dx * dx + dy * dy) ** 0.5 <= tol_radius
    if len(hull_indices) == 2:
        p0 = Vector((pts_2d[hull_indices[0]][0], pts_2d[hull_indices[0]][1]))
        p1 = Vector((pts_2d[hull_indices[1]][0], pts_2d[hull_indices[1]][1]))
        c = Vector((c_xy[0], c_xy[1]))
        d = p1 - p0
        if d.length_squared < 1e-12:
            return (c - p0).length <= tol_radius
        t = (c - p0).dot(d) / d.length_squared
        if t < -0.02 or t > 1.02:
            return False
        proj = p0 + d * max(0.0, min(1.0, t))
        return (c - proj).length <= tol_radius

    cx, cy = c_xy
    m = len(hull_indices)
    for k in range(m):
        ax, ay = pts_2d[hull_indices[k]]
        bx, by = pts_2d[hull_indices[(k + 1) % m]]
        edge_len = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
        cross_val = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        if cross_val < -1e-5 * max(edge_len, 1.0):
            return False
    return True

def _project_point_to_hull(c_xy, pts_2d, hull_indices):
    if len(hull_indices) == 1:
        return pts_2d[hull_indices[0]]
    cx, cy = c_xy
    best_pt = pts_2d[hull_indices[0]]
    best_dist2 = float('inf')
    m = len(hull_indices)
    for k in range(m):
        ax, ay = pts_2d[hull_indices[k]]
        bx, by = pts_2d[hull_indices[(k + 1) % m]]
        dx, dy = bx - ax, by - ay
        len2 = dx * dx + dy * dy
        if len2 < 1e-12:
            px, py = ax, ay
        else:
            t = max(0.0, min(1.0, ((cx - ax) * dx + (cy - ay) * dy) / len2))
            px, py = ax + t * dx, ay + t * dy
        d2 = (cx - px) ** 2 + (cy - py) ** 2
        if d2 < best_dist2:
            best_dist2 = d2
            best_pt = (px, py)
    return best_pt

def _solve_support_loads(c_xy, pts_2d, hull_indices, is_stable):
    """Решает распределение долей нагрузки [w_0, ..., w_{n-1}] (сумма = 1.0, w_i >= 0)"""
    import numpy as np
    n = len(pts_2d)
    if n == 0:
        return []
    if n == 1:
        return [1.0]

    target = c_xy if is_stable else _project_point_to_hull(c_xy, pts_2d, hull_indices)

    active = list(range(n))
    for _ in range(n):
        k = len(active)
        if k == 1:
            weights = [0.0] * n
            weights[active[0]] = 1.0
            return weights
        if k == 2:
            i0, i1 = active[0], active[1]
            p0 = Vector((pts_2d[i0][0], pts_2d[i0][1]))
            p1 = Vector((pts_2d[i1][0], pts_2d[i1][1]))
            c = Vector((target[0], target[1]))
            d = p1 - p0
            t = 0.5 if d.length_squared < 1e-12 else max(0.0, min(1.0, (c - p0).dot(d) / d.length_squared))
            weights = [0.0] * n
            weights[i0] = 1.0 - t
            weights[i1] = t
            return weights

        # Для 3+ опор: минимальная норма (минимум нагрузки на суставы) с сохранением моментов
        M = np.array([
            [pts_2d[i][0] for i in active],
            [pts_2d[i][1] for i in active],
            [1.0 for _ in active]
        ], dtype=np.float64)
        rhs = np.array([target[0], target[1], 1.0], dtype=np.float64)

        try:
            gram = M @ M.T
            lam = np.linalg.pinv(gram) @ rhs
            w_act = M.T @ lam
        except Exception:
            w_act = np.ones(k, dtype=np.float64) / k

        min_pos = int(np.argmin(w_act))
        if w_act[min_pos] < -1e-6:
            active.pop(min_pos)
            continue

        w_act = np.maximum(w_act, 0.0)
        s = float(w_act.sum())
        if s > 1e-9:
            w_act /= s
        else:
            w_act = np.ones(k, dtype=np.float64) / k

        weights = [0.0] * n
        for idx_pos, orig_i in enumerate(active):
            weights[orig_i] = float(w_act[idx_pos])
        return weights

    return [1.0 / n] * n

def _ensure_outward_normals_by_volume(bm):
    """Гарантированно направляет нормали замкнутых оболочек наружу через знак объёма"""
    visited_f = set()
    faces_to_flip = []
    for f in bm.faces:
        if f in visited_f:
            continue
        shell = [f]
        visited_f.add(f)
        q = deque([f])
        while q:
            cf = q.popleft()
            for e in cf.edges:
                for nf in e.link_faces:
                    if nf not in visited_f:
                        visited_f.add(nf)
                        q.append(nf)
                        shell.append(nf)

        signed_vol = 0.0
        for sf in shell:
            v_list = sf.verts
            if len(v_list) >= 3:
                v0 = v_list[0].co
                for k in range(1, len(v_list) - 1):
                    signed_vol += v0.dot(v_list[k].co.cross(v_list[k + 1].co)) / 6.0

        if signed_vol < 0.0:
            faces_to_flip.extend(shell)

    if faces_to_flip:
        bmesh.ops.reverse_faces(bm, faces=faces_to_flip)
    bm.normal_update()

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
        bm.normal_update()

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
            settings.support_points.clear()
            settings.support_hull_indices = ""
            settings.support_face_indices = ""
            settings.support_hull_points.clear()
            settings.support_is_stable = True
            settings.uncut_volume = 0.0
            settings.volume_error_diff = 0.0
            settings.volume_error_pct = 0.0
            for seg in settings.segments:
                seg.volume = 0.0
                seg.mass = 0.0

            tag_all_viewports_redraw()
            self.report({'ERROR'}, "Calculation aborted: Model is non-manifold (has holes or errors)!")
            return {'CANCELLED'}

        _ensure_outward_normals_by_volume(bm)
        uncut_vol = abs(bm.calc_volume(signed=False))
        settings.uncut_volume = uncut_vol

        cut_layer = bm.edges.layers.int.get(ATTR_CUT_EDGE)
        seg_attr = eval_mesh.attributes.get(ATTR_SEGMENT_ID)

        # Поиск подошв лап и их центров давления по площади (с визуальным DEBUG)
        z_vals = [v.co.z for v in bm.verts]
        ground_z_pre = min(z_vals, default=0.0)
        max_z_pre = max(z_vals, default=0.0)
        model_height = max(max_z_pre - ground_z_pre, 1e-6)

        # Диапазон стопы: только реальная подошва у пола (не выше N% (число перед 0.03) от роста)
        foot_zone_z = ground_z_pre + max(model_height * 0.005, 0.03)
        touch_tol = max(model_height * 0.025, 0.015)
        merge_dist = max(model_height * 0.08, 0.05)
        seg_name_map = {seg.id: seg.name for seg in settings.segments}

        # 1. Ищем только полигоны ПОДОШВЫ (смотрят строго вниз к полу, угол не круче 45 градусов)
        sole_faces = []
        for f in bm.faces:
            if f.normal.z < -0.65:
                min_fz = min(v.co.z for v in f.verts)
                if min_fz <= foot_zone_z:
                    sole_faces.append(f)

        # 2. Группируем полигоны подошв по связности
        sole_set = set(sole_faces)
        visited_f = set()
        foot_clusters = []

        for f in sole_faces:
            if f in visited_f:
                continue
            cluster_f = [f]
            visited_f.add(f)
            q = deque([f])
            while q:
                cf = q.popleft()
                for e in cf.edges:
                    for nxt_f in e.link_faces:
                        if nxt_f in sole_set and nxt_f not in visited_f:
                            visited_f.add(nxt_f)
                            q.append(nxt_f)
                            cluster_f.append(nxt_f)

            min_cz = min(min(v.co.z for v in face.verts) for face in cluster_f)
            if min_cz <= ground_z_pre + touch_tol:
                w_xy = Vector((0.0, 0.0))
                a_sum = 0.0
                f_ids = []
                for face in cluster_f:
                    fa = face.calc_area()
                    if fa > 0.0:
                        fc = face.calc_center_median()
                        w_xy.x += fc.x * fa
                        w_xy.y += fc.y * fa
                        a_sum += fa
                    if seg_attr and face.index < len(seg_attr.data) and seg_attr.data[face.index].value >= 0:
                        f_ids.append(seg_attr.data[face.index].value)

                c_xy = (w_xy / a_sum) if a_sum > 1e-12 else Vector((0.0, 0.0))
                c_seg_id = max(set(f_ids), key=f_ids.count) if f_ids else -1
                foot_clusters.append({
                    "faces": cluster_f,
                    "xy": c_xy,
                    "seg_id": c_seg_id,
                    "area": a_sum,
                    "min_z": min_cz
                })

        # 3. Объединяем пальцы и подошву одной стопы через связность по сетке ниже щиколотки
        arch_z = ground_z_pre + max(model_height * 0.05, 1e-5)
        arch_verts = {v for v in bm.verts if v.co.z <= arch_z}
        vert_to_arch_id = {}
        arch_id_counter = 0

        for av in arch_verts:
            if av in vert_to_arch_id:
                continue
            vert_to_arch_id[av] = arch_id_counter
            q_a = deque([av])
            while q_a:
                cv = q_a.popleft()
                for e in cv.link_edges:
                    nv = e.other_vert(cv)
                    if nv in arch_verts and nv not in vert_to_arch_id:
                        vert_to_arch_id[nv] = arch_id_counter
                        q_a.append(nv)
            arch_id_counter += 1

        for fc in foot_clusters:
            a_ids = [vert_to_arch_id[v] for face in fc["faces"] for v in face.verts if v in vert_to_arch_id]
            fc["arch_id"] = max(set(a_ids), key=a_ids.count) if a_ids else -1

        merged_footprints = []
        used_fc = set()
        for i in range(len(foot_clusters)):
            if i in used_fc:
                continue
            grp = list(foot_clusters[i]["faces"])
            grp_seg = foot_clusters[i]["seg_id"]
            grp_arch = foot_clusters[i]["arch_id"]
            used_fc.add(i)

            for j in range(i + 1, len(foot_clusters)):
                if j in used_fc:
                    continue
                oth = foot_clusters[j]
                if grp_seg >= 0 and oth["seg_id"] >= 0 and grp_seg != oth["seg_id"]:
                    continue
                if grp_arch >= 0 and grp_arch == oth["arch_id"]:
                    grp.extend(oth["faces"])
                    if grp_seg < 0:
                        grp_seg = oth["seg_id"]
                    used_fc.add(j)

            fin_xy = Vector((0.0, 0.0))
            fin_a = 0.0
            for face in grp:
                v_pts = [v.co for v in face.verts]
                n_v = len(v_pts)
                if n_v < 3:
                    continue

                if n_v == 3:
                    tri_coords = [(v_pts[0], v_pts[1], v_pts[2])]
                elif n_v == 4:
                    tri_coords = [
                        (v_pts[0], v_pts[1], v_pts[2]),
                        (v_pts[0], v_pts[2], v_pts[3])
                    ]
                else:
                    # Вогнутые N-гоны (как полумесяц): честная триангуляция без выхода в пустоту
                    poly2d = [Vector((p.x, p.y)) for p in v_pts]
                    indices = mathutils.geometry.tessellate_polygon([poly2d])
                    tri_coords = [(v_pts[i0], v_pts[i1], v_pts[i2]) for i0, i1, i2 in indices]

                for p0, p1, p2 in tri_coords:
                    t_area = 0.5 * abs((p1.x - p0.x) * (p2.y - p0.y) - (p2.x - p0.x) * (p1.y - p0.y))
                    if t_area > 1e-12:
                        t_center = (p0 + p1 + p2) * (1.0 / 3.0)
                        fin_xy.x += t_center.x * t_area
                        fin_xy.y += t_center.y * t_area
                        fin_a += t_area

            final_center_xy = (fin_xy / fin_a) if fin_a > 1e-12 else Vector((0.0, 0.0))
            fin_z = min(min(v.co.z for v in face.verts) for face in grp)
            lbl = seg_name_map.get(grp_seg, f"Foot_{len(merged_footprints) + 1}")

            unique_gv = {v for face in grp for v in face.verts}
            merged_footprints.append({
                "pos_world": Vector((final_center_xy.x, final_center_xy.y, fin_z)),
                "label": lbl,
                "face_indices": [face.index for face in grp],
                "verts_2d": [(v.co.x, v.co.y) for v in unique_gv],
            })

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
            if len(merged_footprints) > 0:
                pts_2d = [(fp["pos_world"].x, fp["pos_world"].y) for fp in merged_footprints]
                center_hull_idx = _convex_hull_2d_indices(pts_2d)
                center_is_stab = _is_point_in_support((com_world.x, com_world.y), pts_2d, center_hull_idx, 1e-6)
                weights = _solve_support_loads((com_world.x, com_world.y), pts_2d, center_hull_idx, center_is_stab)

                # Внешняя выпуклая оболочка по крайним точкам всех подошв (от края до края)
                all_sole_2d = list({(x, y) for fp in merged_footprints for x, y in fp["verts_2d"]})
                outer_hull_idx = _convex_hull_2d_indices(all_sole_2d)
                stab_tol = max(model_height * 0.01, 1e-6)
                is_stab = _is_point_in_support((com_world.x, com_world.y), all_sole_2d, outer_hull_idx, stab_tol)

                settings.support_points.clear()
                for fp, w in zip(merged_footprints, weights):
                    sp = settings.support_points.add()
                    sp.co = m_inv @ fp["pos_world"]
                    sp.label = fp["label"]
                    sp.load_fraction = w
                    sp.load_mass = w * total_m

                settings.support_hull_points.clear()
                for idx_h in outer_hull_idx:
                    hx, hy = all_sole_2d[idx_h]
                    hp = settings.support_hull_points.add()
                    hp.co = m_inv @ Vector((hx, hy, ground_z_pre))

                all_sole_ids = []
                for fp in merged_footprints:
                    all_sole_ids.extend(fp["face_indices"])
                settings.support_face_indices = ",".join(str(f_id) for f_id in all_sole_ids)
                settings.support_hull_indices = ",".join(str(idx) for idx in center_hull_idx)
                settings.support_is_stable = is_stab
            else:
                settings.support_points.clear()
                settings.support_hull_points.clear()
                settings.support_hull_indices = ""
                settings.support_face_indices = ""
                settings.support_is_stable = True
        else:
            settings.has_center_of_mass = False
            settings.has_inertia = False
            settings.support_points.clear()
            settings.support_hull_points.clear()
            settings.support_hull_indices = ""
            settings.support_face_indices = ""
            settings.support_is_stable = True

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

class BIOMASS_OT_select_segment_preset(bpy.types.Operator):
    bl_idname = "biomass.select_segment_preset"
    bl_label = "Select Segment Preset"
    bl_description = "Select a saved segment naming template"

    preset_name: bpy.props.StringProperty(default="")

    def execute(self, context):
        overlays = getattr(context.window_manager, "biomass_overlays", None)
        if overlays:
            overlays.active_segment_preset = self.preset_name
        tag_all_viewports_redraw()
        return {'FINISHED'}

class BIOMASS_OT_save_segment_preset(bpy.types.Operator):
    bl_idname = "biomass.save_segment_preset"
    bl_label = "Save Current as Preset"
    bl_description = "Save current segment names order as a reusable template"

    preset_name: bpy.props.StringProperty(name="Preset Name", default="")

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'MESH' and len(obj.biomass_settings.segments) > 0

    def invoke(self, context, event):
        self.preset_name = ""
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        obj = context.active_object
        name = self.preset_name.strip()
        if not name:
            self.report({'WARNING'}, "Preset name cannot be empty!")
            return {'CANCELLED'}

        names_list = [seg.name for seg in obj.biomass_settings.segments]
        presets = load_segment_presets()
        presets[name] = names_list
        save_segment_presets(presets)

        overlays = getattr(context.window_manager, "biomass_overlays", None)
        if overlays:
            overlays.active_segment_preset = name

        self.report({'INFO'}, f"Saved preset '{name}' ({len(names_list)} segments).")
        return {'FINISHED'}

class BIOMASS_OT_delete_segment_preset(bpy.types.Operator):
    bl_idname = "biomass.delete_segment_preset"
    bl_label = "Delete Active Preset"
    bl_description = "Delete the currently selected segment template"

    @classmethod
    def poll(cls, context):
        overlays = getattr(context.window_manager, "biomass_overlays", None)
        return overlays and bool(overlays.active_segment_preset)

    def execute(self, context):
        overlays = getattr(context.window_manager, "biomass_overlays", None)
        name = overlays.active_segment_preset
        presets = load_segment_presets()
        if name in presets:
            del presets[name]
            save_segment_presets(presets)
        overlays.active_segment_preset = ""
        self.report({'INFO'}, f"Deleted preset '{name}'.")
        return {'FINISHED'}

class BIOMASS_OT_select_curve_preset(bpy.types.Operator):
    bl_idname = "biomass.select_curve_preset"
    bl_label = "Select Curve Preset"
    bl_description = "Select a saved curve naming template"

    preset_name: bpy.props.StringProperty(default="")

    def execute(self, context):
        overlays = getattr(context.window_manager, "biomass_overlays", None)
        if overlays:
            overlays.active_curve_preset = self.preset_name
        tag_all_viewports_redraw()
        return {'FINISHED'}

class BIOMASS_OT_save_curve_preset(bpy.types.Operator):
    bl_idname = "biomass.save_curve_preset"
    bl_label = "Save Current as Preset"
    bl_description = "Save current curve names order as a reusable template"

    preset_name: bpy.props.StringProperty(name="Preset Name", default="")

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'MESH' and len(obj.biomass_settings.curves) > 0

    def invoke(self, context, event):
        self.preset_name = ""
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        obj = context.active_object
        name = self.preset_name.strip()
        if not name:
            self.report({'WARNING'}, "Preset name cannot be empty!")
            return {'CANCELLED'}

        names_list = [c.name for c in obj.biomass_settings.curves]
        presets = load_curve_presets()
        presets[name] = names_list
        save_curve_presets(presets)

        overlays = getattr(context.window_manager, "biomass_overlays", None)
        if overlays:
            overlays.active_curve_preset = name

        self.report({'INFO'}, f"Saved curve preset '{name}' ({len(names_list)} curves).")
        return {'FINISHED'}

class BIOMASS_OT_delete_curve_preset(bpy.types.Operator):
    bl_idname = "biomass.delete_curve_preset"
    bl_label = "Delete Active Preset"
    bl_description = "Delete the currently selected curve template"

    @classmethod
    def poll(cls, context):
        overlays = getattr(context.window_manager, "biomass_overlays", None)
        return overlays and bool(overlays.active_curve_preset)

    def execute(self, context):
        overlays = getattr(context.window_manager, "biomass_overlays", None)
        name = overlays.active_curve_preset
        presets = load_curve_presets()
        if name in presets:
            del presets[name]
            save_curve_presets(presets)
        overlays.active_curve_preset = ""
        self.report({'INFO'}, f"Deleted curve preset '{name}'.")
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
    BIOMASS_OT_select_segment_preset,
    BIOMASS_OT_save_segment_preset,
    BIOMASS_OT_delete_segment_preset,
    BIOMASS_OT_select_curve_preset,
    BIOMASS_OT_save_curve_preset,
    BIOMASS_OT_delete_curve_preset,
)