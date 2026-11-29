import bpy
import bmesh
from mathutils import Vector
from collections import defaultdict, deque
from .utils import ATTR_CUT_EDGE, ATTR_SEGMENT_ID, ensure_mesh_attributes, tag_all_viewports_redraw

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

        selected_indices = {e.index for e in selected_edges}

        b_item = obj.biomass_settings.boundaries.add()
        b_item.name = f"Boundary {len(obj.biomass_settings.boundaries)}"
        b_item.edge_indices = ",".join(str(i) for i in selected_indices)

        all_indices = set()
        for b in obj.biomass_settings.boundaries:
            if b.edge_indices:
                all_indices.update(int(x) for x in b.edge_indices.split(","))
        obj["biomass_cut_indices"] = list(all_indices)

        cut_attr = mesh.attributes.get(ATTR_CUT_EDGE)
        if cut_attr:
            for i, item in enumerate(cut_attr.data):
                item.value = 1 if i in obj["biomass_cut_indices"] else 0

        bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        mesh.update()
        
        tag_all_viewports_redraw()
        self.report({'INFO'}, f"Virtual boundary created ({len(selected_edges)} edges).")
        return {'FINISHED'}

def detect_symmetry_axis(bm, source_verts, tolerance=0.001):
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
            
    threshold = len(source_verts) * 0.5 # Достаточно 50% совпадений для определения оси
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
        
        active_b = settings.boundaries[settings.active_boundary_index]
        if not active_b.edge_indices:
            self.report({'ERROR'}, "Active boundary has no edges!")
            return {'CANCELLED'}
            
        source_edge_indices = [int(x) for x in active_b.edge_indices.split(",")]
        
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bm.edges.ensure_lookup_table()
        bm.verts.ensure_lookup_table()
        
        source_edges = [bm.edges[i] for i in source_edge_indices if i < len(bm.edges)]
        source_verts = set()
        for e in source_edges:
            source_verts.add(e.verts[0])
            source_verts.add(e.verts[1])
            
        # Жесткая погрешность 1 мм (0.001 метра)
        tolerance = 0.001
        
        axis, count = detect_symmetry_axis(bm, source_verts, tolerance)
        if not axis:
            bm.free()
            self.report({'ERROR'}, "Auto-detection failed: No symmetric counterpart found within 1mm tolerance!")
            return {'CANCELLED'}
            
        mirrored_edge_indices = set()
        vert_map = {}
        for v in source_verts:
            if axis == 'X':
                target_co = Vector((-v.co.x, v.co.y, v.co.z))
            else:
                target_co = Vector((v.co.x, -v.co.y, v.co.z))
                
            closest = min(bm.verts, key=lambda mv: (mv.co - target_co).length_squared)
            if (closest.co - target_co).length <= tolerance:
                vert_map[v] = closest
                
        for edge in source_edges:
            v0, v1 = edge.verts[0], edge.verts[1]
            if v0 in vert_map and v1 in vert_map:
                mv0 = vert_map[v0]
                mv1 = vert_map[v1]
                shared_edges = set(mv0.link_edges).intersection(mv1.link_edges)
                if shared_edges:
                    m_edge = list(shared_edges)[0]
                    mirrored_edge_indices.add(m_edge.index)
                    
        if len(mirrored_edge_indices) < len(source_edge_indices) * 0.7:
            bm.free()
            self.report({'ERROR'}, "Symmetrization failed: Topology mismatch on the symmetric side.")
            return {'CANCELLED'}
            
        bm.free()
        
        new_b = settings.boundaries.add()
        new_b.name = f"{active_b.name} (Sym)"
        new_b.edge_indices = ",".join(str(i) for i in mirrored_edge_indices)
        
        all_indices = set()
        for b in settings.boundaries:
            if b.edge_indices:
                all_indices.update(int(x) for x in b.edge_indices.split(","))
        obj["biomass_cut_indices"] = list(all_indices)
        
        cut_attr = mesh.attributes.get(ATTR_CUT_EDGE)
        if cut_attr:
            for i, item in enumerate(cut_attr.data):
                item.value = 1 if i in obj["biomass_cut_indices"] else 0
                
        mesh.update()
        tag_all_viewports_redraw()
        self.report({'INFO'}, f"Symmetric boundary created ({len(mirrored_edge_indices)} edges, Axis: {axis}).")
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
        
        if 0 <= idx < len(settings.boundaries):
            settings.boundaries.remove(idx)
            if idx >= len(settings.boundaries):
                settings.active_boundary_index = max(0, len(settings.boundaries) - 1)

        all_indices = set()
        for b in settings.boundaries:
            if b.edge_indices:
                all_indices.update(int(x) for x in b.edge_indices.split(","))
        obj["biomass_cut_indices"] = list(all_indices)

        cut_attr = mesh.attributes.get(ATTR_CUT_EDGE)
        if cut_attr:
            for i, item in enumerate(cut_attr.data):
                item.value = 1 if i in obj["biomass_cut_indices"] else 0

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
        obj["biomass_cut_indices"] = []
        obj.biomass_settings.boundaries.clear()
        
        attr = mesh.attributes.get(ATTR_CUT_EDGE)
        if attr:
            for item in attr.data:
                item.value = 0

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

        cut_indices = set(obj.get("biomass_cut_indices", []))
        cut_attr = obj.data.attributes.get(ATTR_CUT_EDGE)
        if cut_attr:
            for i, item in enumerate(cut_attr.data):
                item.value = 1 if i in cut_indices else 0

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

        eval_cut_attr = eval_mesh.attributes.get(ATTR_CUT_EDGE)
        cut_edge_indices = set()
        if eval_cut_attr:
            cut_edge_indices = {i for i, item in enumerate(eval_cut_attr.data) if item.value == 1}

        seg_attr = eval_mesh.attributes.get(ATTR_SEGMENT_ID)

        cut_edges = [e for e in bm.edges if e.index in cut_edge_indices]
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