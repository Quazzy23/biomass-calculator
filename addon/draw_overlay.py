import bpy
import gpu
import blf
import math
import bmesh
import mathutils
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from .utils import ATTR_SEGMENT_ID, get_point_deformed_co, format_mass

_draw_handler = None
_draw_pixel_handler = None
_highlight_cache = {}
_sole_batch_cache = {}
_ground_z_cache = {}
_axis_guide = {"active": False, "origin": None, "dir": None, "axis": 'X'}
_insert_preview = {"active": False, "p0": None, "p1": None}

def triangulate_3d_loop(world_coords):
    n = len(world_coords)
    if n < 3:
        return []
    if n == 3:
        return [
            world_coords[0], world_coords[1], world_coords[2],
            world_coords[0], world_coords[2], world_coords[1]
        ]

    normal = Vector((0.0, 0.0, 0.0))
    for i in range(n):
        c_v = world_coords[i]
        n_v = world_coords[(i + 1) % n]
        normal.x += (c_v.y - n_v.y) * (c_v.z + n_v.z)
        normal.y += (c_v.z - n_v.z) * (c_v.x + n_v.x)
        normal.z += (c_v.x - n_v.x) * (c_v.y + n_v.y)

    if normal.length_squared < 1e-10:
        return []
    normal.normalize()

    ref = Vector((0.0, 0.0, 1.0)) if abs(normal.z) < 0.9 else Vector((0.0, 1.0, 0.0))
    u = normal.cross(ref).normalized()
    v = normal.cross(u).normalized()

    center = sum(world_coords, Vector((0.0, 0.0, 0.0))) / n
    poly2d = [Vector(((pt - center).dot(u), (pt - center).dot(v))) for pt in world_coords]

    tri_indices = mathutils.geometry.tessellate_polygon([poly2d])
    tris = []
    for i0, i1, i2 in tri_indices:
        tris.extend([world_coords[i0], world_coords[i1], world_coords[i2]])
        tris.extend([world_coords[i0], world_coords[i2], world_coords[i1]])
    return tris

def get_eval_ground_z(obj, eval_obj, eval_mesh, bm_edit=None):
    global _ground_z_cache
    matrix = eval_obj.matrix_world
    m_z_row = (matrix[2][0], matrix[2][1], matrix[2][2], matrix[2][3])

    if bm_edit is not None:
        n_verts = len(bm_edit.verts)
        if n_verts == 0:
            return matrix.translation.z
        v_sample = (
            tuple(bm_edit.verts[0].co),
            tuple(bm_edit.verts[n_verts // 2].co),
            tuple(bm_edit.verts[-1].co)
        )
        cache_key = (obj.name, n_verts, v_sample, m_z_row, True)
        if cache_key in _ground_z_cache:
            return _ground_z_cache[cache_key]
        gz = min((matrix @ v.co).z for v in bm_edit.verts)
        _ground_z_cache.clear()
        _ground_z_cache[cache_key] = gz
        return gz

    n_verts = len(eval_mesh.vertices)
    if n_verts == 0:
        return matrix.translation.z

    v_sample = (
        tuple(eval_mesh.vertices[0].co),
        tuple(eval_mesh.vertices[n_verts // 2].co),
        tuple(eval_mesh.vertices[-1].co)
    )
    cache_key = (obj.name, n_verts, v_sample, m_z_row, False)
    if cache_key in _ground_z_cache:
        return _ground_z_cache[cache_key]

    try:
        import numpy as np
        coords = np.empty(n_verts * 3, dtype=np.float32)
        eval_mesh.vertices.foreach_get("co", coords)
        coords = coords.reshape((n_verts, 3))
        z_vec = np.array([m_z_row[0], m_z_row[1], m_z_row[2]], dtype=np.float32)
        gz = float((coords @ z_vec).min()) + m_z_row[3]
    except Exception:
        gz = min((matrix @ v.co).z for v in eval_mesh.vertices)

    _ground_z_cache.clear()
    _ground_z_cache[cache_key] = gz
    return gz

def get_highlight_batch(obj, eval_obj, eval_mesh, active_seg, shader, bm_edit=None):
    global _highlight_cache
    matrix = eval_obj.matrix_world

    bb = eval_obj.bound_box
    bbox_diag = (matrix @ Vector(bb[6])) - (matrix @ Vector(bb[0]))
    offset_dist = max(bbox_diag.length * 0.0008, 1e-7)

    if bm_edit is not None:
        n_verts = len(bm_edit.verts)
        v_sample = ()
        if n_verts > 0:
            v_sample = (
                tuple(bm_edit.verts[0].co),
                tuple(bm_edit.verts[n_verts // 2].co),
                tuple(bm_edit.verts[-1].co)
            )
        m_key = tuple(val for row in matrix for val in row)
        cache_key = (obj.name, active_seg.id, len(bm_edit.faces), v_sample, m_key, True)
        if cache_key in _highlight_cache:
            return _highlight_cache[cache_key]

        seg_layer = bm_edit.faces.layers.int.get(ATTR_SEGMENT_ID)
        if not seg_layer:
            return None

        highlight_tris = []
        for face in bm_edit.faces:
            if face[seg_layer] == active_seg.id:
                normal = (matrix.to_3x3() @ face.normal).normalized()
                pts = [matrix @ v.co + normal * offset_dist for v in face.verts]

                if len(pts) == 3:
                    highlight_tris.extend([pts[0], pts[1], pts[2], pts[0], pts[2], pts[1]])
                elif len(pts) == 4:
                    highlight_tris.extend([pts[0], pts[1], pts[2], pts[0], pts[2], pts[1]])
                    highlight_tris.extend([pts[0], pts[2], pts[3], pts[0], pts[3], pts[2]])
                else:
                    highlight_tris.extend(triangulate_3d_loop(pts))

        if not highlight_tris:
            return None

        batch = batch_for_shader(shader, 'TRIS', {"pos": highlight_tris})
        _highlight_cache[cache_key] = batch
        return batch

    n_verts = len(eval_mesh.vertices)
    v_sample = ()
    if n_verts > 0:
        v_sample = (
            tuple(eval_mesh.vertices[0].co),
            tuple(eval_mesh.vertices[n_verts // 2].co),
            tuple(eval_mesh.vertices[-1].co)
        )

    m_key = tuple(val for row in matrix for val in row)
    cache_key = (obj.name, active_seg.id, len(eval_mesh.polygons), v_sample, m_key, False)
    if cache_key in _highlight_cache:
        return _highlight_cache[cache_key]

    seg_attr = eval_mesh.attributes.get(ATTR_SEGMENT_ID)
    if not seg_attr:
        return None

    highlight_tris = []
    for p_idx, poly in enumerate(eval_mesh.polygons):
        if seg_attr.data[p_idx].value == active_seg.id:
            normal = (matrix.to_3x3() @ poly.normal).normalized()
            pts = [matrix @ eval_mesh.vertices[v].co + normal * offset_dist for v in poly.vertices]
            
            if len(pts) == 3:
                highlight_tris.extend([pts[0], pts[1], pts[2], pts[0], pts[2], pts[1]])
            elif len(pts) == 4:
                highlight_tris.extend([pts[0], pts[1], pts[2], pts[0], pts[2], pts[1]])
                highlight_tris.extend([pts[0], pts[2], pts[3], pts[0], pts[3], pts[2]])
            else:
                highlight_tris.extend(triangulate_3d_loop(pts))

    if not highlight_tris:
        return None

    batch = batch_for_shader(shader, 'TRIS', {"pos": highlight_tris})
    _highlight_cache[cache_key] = batch
    return batch

def _triangulate_single_winding(pts):
    n = len(pts)
    if n < 3:
        return []
    if n == 3:
        return [pts[0], pts[1], pts[2]]
    if n == 4:
        return [pts[0], pts[1], pts[2], pts[0], pts[2], pts[3]]

    normal = Vector((0.0, 0.0, 0.0))
    for i in range(n):
        c_v = pts[i]
        n_v = pts[(i + 1) % n]
        normal.x += (c_v.y - n_v.y) * (c_v.z + n_v.z)
        normal.y += (c_v.z - n_v.z) * (c_v.x + n_v.x)
        normal.z += (c_v.x - n_v.x) * (c_v.y + n_v.y)

    if normal.length_squared < 1e-10:
        return []
    normal.normalize()

    ref = Vector((0.0, 0.0, 1.0)) if abs(normal.z) < 0.9 else Vector((0.0, 1.0, 0.0))
    u = normal.cross(ref).normalized()
    v = normal.cross(u).normalized()

    center = sum(pts, Vector((0.0, 0.0, 0.0))) / n
    poly2d = [Vector(((pt - center).dot(u), (pt - center).dot(v))) for pt in pts]
    tri_indices = mathutils.geometry.tessellate_polygon([poly2d])
    tris = []
    for i0, i1, i2 in tri_indices:
        tris.extend([pts[i0], pts[i1], pts[i2]])
    return tris

def get_sole_batch(obj, eval_obj, eval_mesh, settings, shader, bm_edit=None):
    global _sole_batch_cache
    if not settings.support_face_indices:
        return None

    matrix = eval_obj.matrix_world
    m_key = tuple(val for row in matrix for val in row)
    bb = eval_obj.bound_box
    bbox_diag = (matrix @ Vector(bb[6])) - (matrix @ Vector(bb[0]))
    offset_dist = max(bbox_diag.length * 0.0008, 1e-7)

    if bm_edit is not None:
        n_verts = len(bm_edit.verts)
        v_sample = (tuple(bm_edit.verts[0].co), tuple(bm_edit.verts[n_verts // 2].co), tuple(bm_edit.verts[-1].co)) if n_verts > 0 else ()
        cache_key = (obj.name, settings.support_face_indices, len(bm_edit.faces), v_sample, m_key, True)
        if cache_key in _sole_batch_cache:
            return _sole_batch_cache[cache_key]

        try:
            face_ids = [int(x) for x in settings.support_face_indices.split(",") if x]
        except ValueError:
            return None

        sole_tris = []
        n_faces = len(bm_edit.faces)
        for f_idx in face_ids:
            if 0 <= f_idx < n_faces:
                face = bm_edit.faces[f_idx]
                normal = (matrix.to_3x3() @ face.normal).normalized()
                pts = [matrix @ v.co + normal * offset_dist for v in face.verts]
                sole_tris.extend(_triangulate_single_winding(pts))

        if not sole_tris:
            return None
        batch = batch_for_shader(shader, 'TRIS', {"pos": sole_tris})
        _sole_batch_cache[cache_key] = batch
        return batch

    n_verts = len(eval_mesh.vertices)
    v_sample = (tuple(eval_mesh.vertices[0].co), tuple(eval_mesh.vertices[n_verts // 2].co), tuple(eval_mesh.vertices[-1].co)) if n_verts > 0 else ()
    cache_key = (obj.name, settings.support_face_indices, len(eval_mesh.polygons), v_sample, m_key, False)
    if cache_key in _sole_batch_cache:
        return _sole_batch_cache[cache_key]

    try:
        face_ids = [int(x) for x in settings.support_face_indices.split(",") if x]
    except ValueError:
        return None

    sole_tris = []
    n_polys = len(eval_mesh.polygons)
    for f_idx in face_ids:
        if 0 <= f_idx < n_polys:
            poly = eval_mesh.polygons[f_idx]
            normal = (matrix.to_3x3() @ poly.normal).normalized()
            pts = [matrix @ eval_mesh.vertices[v].co + normal * offset_dist for v in poly.vertices]
            sole_tris.extend(_triangulate_single_winding(pts))

    if not sole_tris:
        return None
    batch = batch_for_shader(shader, 'TRIS', {"pos": sole_tris})
    _sole_batch_cache[cache_key] = batch
    return batch

def draw_viewport_overlays():
    context = bpy.context
    obj = context.active_object
    if not obj or obj.type != 'MESH':
        return

    settings = getattr(obj, "biomass_settings", None)
    overlays = getattr(context.window_manager, "biomass_overlays", None)
    if not settings or not overlays or not overlays.show_overlays:
        return

    try:
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')

        is_edit_mode = (context.mode == 'EDIT_MESH' and context.active_object == obj)
        depsgraph = context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(depsgraph)
        eval_mesh = eval_obj.data
        matrix = eval_obj.matrix_world

        bm_edit = None
        if is_edit_mode:
            bm_edit = bmesh.from_edit_mesh(obj.data)
            bm_edit.verts.ensure_lookup_table()
            bm_edit.faces.ensure_lookup_table()

        # Прямая отрисовка границ на основе сохраненных в объекте вершинных циклов
        if overlays.show_membranes and len(settings.boundaries) > 0:
            mesh = eval_mesh
            
            for b_idx, b_item in enumerate(settings.boundaries):
                if not b_item.edge_indices:
                    continue
                try:
                    vert_indices = [int(x) for x in b_item.edge_indices.split(",") if x]
                except ValueError:
                    continue
                    
                if len(vert_indices) < 3:
                    continue
                    
                if bm_edit is not None:
                    n_verts = len(bm_edit.verts)
                    coords = [matrix @ bm_edit.verts[v].co for v in vert_indices if v < n_verts]
                else:
                    n_verts = len(mesh.vertices)
                    coords = [matrix @ mesh.vertices[v].co for v in vert_indices if v < n_verts]
                if len(coords) < 3:
                    continue

                tri_coords = triangulate_3d_loop(coords)
                line_coords = []
                for i in range(len(coords)):
                    line_coords.append(coords[i])
                    line_coords.append(coords[(i + 1) % len(coords)])

                is_active = (b_idx == settings.active_boundary_index)
                alpha_tri = 0.3 if is_active else 0.1
                alpha_line = 1.0 if is_active else 0.5

                if tri_coords:
                    gpu.state.blend_set('ALPHA')
                    gpu.state.depth_test_set('LESS_EQUAL')
                    gpu.state.depth_mask_set(False)

                    batch_tris = batch_for_shader(shader, 'TRIS', {"pos": tri_coords})
                    shader.bind()
                    shader.uniform_float("color", (1.0, 0.85, 0.0, alpha_tri))
                    batch_tris.draw(shader)

                if line_coords:
                    batch_lines = batch_for_shader(shader, 'LINES', {"pos": line_coords})
                    shader.bind()
                    shader.uniform_float("color", (1.0, 0.95, 0.2, alpha_line))
                    batch_lines.draw(shader)

        # Подсветка активного сегмента
        if (overlays.show_active_highlight and
            len(settings.segments) > 0 and
            0 <= settings.active_segment_index < len(settings.segments)):

            active_seg = settings.segments[settings.active_segment_index]
            batch_high = get_highlight_batch(obj, eval_obj, eval_mesh, active_seg, shader, bm_edit=bm_edit)

            if batch_high:
                gpu.state.blend_set('ALPHA')
                gpu.state.depth_test_set('LESS_EQUAL')
                gpu.state.depth_mask_set(False)

                shader.bind()
                shader.uniform_float("color", (0.0, 0.7, 1.0, 0.2))
                batch_high.draw(shader)

        # Отрисовка всех кривых сквозь меш (активная — яркая, остальные — тусклые)
        if overlays.show_curves and len(settings.curves) > 0:
            matrix = obj.matrix_world
            region = context.region
            poly_shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')

            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('NONE')
            gpu.state.depth_mask_set(False)

            for c_idx, curve in enumerate(settings.curves):
                if len(curve.points) < 2:
                    continue
                is_active = (c_idx == settings.active_curve_index)
                alpha_line = 0.65 if is_active else 0.2
                width_line = 2.2 if is_active else 1.2

                curve_world = [matrix @ get_point_deformed_co(obj, eval_mesh, pt) for pt in curve.points]

                poly_shader.bind()
                poly_shader.uniform_float("viewportSize", (region.width, region.height))
                poly_shader.uniform_float("lineWidth", width_line)
                poly_shader.uniform_float("color", (1.0, 0.82, 0.15, alpha_line))

                batch_curve = batch_for_shader(poly_shader, 'LINE_STRIP', {"pos": curve_world})
                batch_curve.draw(poly_shader)

        # Подсветка отрезка для вставки нового узла (при зажатом Shift)
        if _insert_preview.get("active") and _insert_preview.get("p0") is not None and _insert_preview.get("p1") is not None:
            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('NONE')
            gpu.state.depth_mask_set(False)

            poly_shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            region = context.region
            poly_shader.bind()
            poly_shader.uniform_float("viewportSize", (region.width, region.height))
            poly_shader.uniform_float("lineWidth", 5.0)
            poly_shader.uniform_float("color", (0.2, 0.85, 1.0, 0.95))

            batch_ins = batch_for_shader(poly_shader, 'LINES', {"pos": [_insert_preview["p0"], _insert_preview["p1"]]})
            batch_ins.draw(poly_shader)

        # Отрисовка вертикальной линии проекции Центра Масс (Drop Line) на землю
        if overlays.show_center_of_mass and settings.has_center_of_mass:
            com = matrix @ Vector(settings.center_of_mass)
            ground_z = get_eval_ground_z(obj, eval_obj, eval_mesh, bm_edit=bm_edit)
            ground_pt = Vector((com.x, com.y, ground_z))

            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('NONE')
            gpu.state.depth_mask_set(False)

            poly_shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            region = context.region
            poly_shader.bind()
            poly_shader.uniform_float("viewportSize", (region.width, region.height))
            poly_shader.uniform_float("lineWidth", 1.5)
            poly_shader.uniform_float("color", (0.15, 0.85, 1.0, 0.75))

            batch_drop = batch_for_shader(poly_shader, 'LINES', {"pos": [com, ground_pt]})
            batch_drop.draw(poly_shader)

            # Напольное кольцо проекции с перекрестием
            bb = eval_obj.bound_box
            radius = max((Vector(bb[6]) - Vector(bb[0])).length * 0.02, 1e-5)
            ring_pts = []
            segments_n = 32
            for i in range(segments_n):
                a0 = (2.0 * math.pi * i) / segments_n
                a1 = (2.0 * math.pi * (i + 1)) / segments_n
                ring_pts.append(Vector((ground_pt.x + radius * math.cos(a0), ground_pt.y + radius * math.sin(a0), ground_pt.z)))
                ring_pts.append(Vector((ground_pt.x + radius * math.cos(a1), ground_pt.y + radius * math.sin(a1), ground_pt.z)))

            # Маленькое перекрестие на полу
            ring_pts.extend([
                Vector((ground_pt.x - radius * 0.5, ground_pt.y, ground_pt.z)),
                Vector((ground_pt.x + radius * 0.5, ground_pt.y, ground_pt.z)),
                Vector((ground_pt.x, ground_pt.y - radius * 0.5, ground_pt.z)),
                Vector((ground_pt.x, ground_pt.y + radius * 0.5, ground_pt.z)),
            ])

            poly_shader.uniform_float("lineWidth", 1.2)
            poly_shader.uniform_float("color", (0.15, 0.85, 1.0, 0.85))
            batch_ring = batch_for_shader(poly_shader, 'LINES', {"pos": ring_pts})
            batch_ring.draw(poly_shader)

        # Отрисовка 3D-овалов (Эллипсоида Инерции) вокруг Центра Масс
        if overlays.show_inertia and settings.has_inertia and settings.has_center_of_mass:
            com = matrix @ Vector(settings.center_of_mass)
            m3 = matrix.to_3x3()
            a1 = m3 @ Vector(settings.inertia_axis_1)
            a2 = m3 @ Vector(settings.inertia_axis_2)
            a3 = m3 @ Vector(settings.inertia_axis_3)

            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('NONE')
            gpu.state.depth_mask_set(False)

            poly_shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            region = context.region
            poly_shader.bind()
            poly_shader.uniform_float("viewportSize", (region.width, region.height))
            poly_shader.uniform_float("lineWidth", 1.5)
            poly_shader.uniform_float("color", (0.75, 0.45, 1.0, 0.55))

            segs_ell = 64
            for u, v in ((a1, a2), (a2, a3), (a1, a3)):
                ell_pts = []
                for i in range(segs_ell + 1):
                    ang = (2.0 * math.pi * i) / segs_ell
                    ell_pts.append(com + u * math.cos(ang) + v * math.sin(ang))
                batch_ell = batch_for_shader(poly_shader, 'LINE_STRIP', {"pos": ell_pts})
                batch_ell.draw(poly_shader)

        # Отрисовка полигонов опоры стоп (хранятся на самом объекте и едут вместе с ним)
        if overlays.show_support and settings.support_face_indices:
            batch_sole = get_sole_batch(obj, eval_obj, eval_mesh, settings, shader, bm_edit=bm_edit)
            if batch_sole:
                gpu.state.blend_set('ALPHA')
                gpu.state.depth_test_set('LESS_EQUAL')
                gpu.state.depth_mask_set(False)

                shader.bind()
                shader.uniform_float("color", (1.0, 0.55, 0.0, 0.45))
                batch_sole.draw(shader)

        # Отрисовка многоугольника опоры и пятен контакта (Support Polygon)
        if overlays.show_support and len(settings.support_points) > 0:
            sup_world = [matrix @ Vector(sp.co) for sp in settings.support_points]
            col_fill = (0.18, 0.9, 0.55, 0.045) if settings.support_is_stable else (1.0, 0.25, 0.25, 0.06)
            col_line = (0.2, 0.95, 0.6, 0.35) if settings.support_is_stable else (1.0, 0.3, 0.3, 0.45)

            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('LESS_EQUAL')
            gpu.state.depth_mask_set(False)

            poly_shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            region = context.region

            if len(settings.support_hull_points) > 0:
                hull_pts = [matrix @ Vector(hp.co) for hp in settings.support_hull_points]
            else:
                try:
                    hull_indices = [int(x) for x in settings.support_hull_indices.split(",") if x]
                except ValueError:
                    hull_indices = []
                hull_pts = [sup_world[i] for i in hull_indices if i < len(sup_world)]

            if len(hull_pts) >= 3:
                fill_tris = []
                for i in range(1, len(hull_pts) - 1):
                    fill_tris.extend([hull_pts[0], hull_pts[i], hull_pts[i + 1]])
                b_fill = batch_for_shader(shader, 'TRIS', {"pos": fill_tris})
                shader.bind()
                shader.uniform_float("color", col_fill)
                b_fill.draw(shader)

                border_pts = []
                for i in range(len(hull_pts)):
                    border_pts.append(hull_pts[i])
                    border_pts.append(hull_pts[(i + 1) % len(hull_pts)])
                poly_shader.bind()
                poly_shader.uniform_float("viewportSize", (region.width, region.height))
                poly_shader.uniform_float("lineWidth", 1.2)
                poly_shader.uniform_float("color", col_line)
                batch_border = batch_for_shader(poly_shader, 'LINES', {"pos": border_pts})
                batch_border.draw(poly_shader)
            elif len(hull_pts) == 2:
                poly_shader.bind()
                poly_shader.uniform_float("viewportSize", (region.width, region.height))
                poly_shader.uniform_float("lineWidth", 2.2)
                poly_shader.uniform_float("color", col_line)
                batch_seg = batch_for_shader(poly_shader, 'LINES', {"pos": [hull_pts[0], hull_pts[1]]})
                batch_seg.draw(poly_shader)

            # Кольца на каждом пятне контакта
            bb = eval_obj.bound_box
            base_r = max((Vector(bb[6]) - Vector(bb[0])).length * 0.015, 1e-5)
            ring_lines = []
            for idx_s, sp in enumerate(settings.support_points):
                p_c = sup_world[idx_s]
                r_f = base_r * (0.6 + 1.2 * sp.load_fraction)
                segs_f = 20
                for s in range(segs_f):
                    a0 = (2.0 * math.pi * s) / segs_f
                    a1 = (2.0 * math.pi * (s + 1)) / segs_f
                    ring_lines.append(Vector((p_c.x + r_f * math.cos(a0), p_c.y + r_f * math.sin(a0), p_c.z)))
                    ring_lines.append(Vector((p_c.x + r_f * math.cos(a1), p_c.y + r_f * math.sin(a1), p_c.z)))
            if ring_lines:
                poly_shader.bind()
                poly_shader.uniform_float("viewportSize", (region.width, region.height))
                poly_shader.uniform_float("lineWidth", 1.4)
                poly_shader.uniform_float("color", col_line)
                batch_rings = batch_for_shader(poly_shader, 'LINES', {"pos": ring_lines})
                batch_rings.draw(poly_shader)

        # Отрисовка оси (X/Y/Z) в стиле Blender по цветам текущей темы
        if _axis_guide.get("active") and _axis_guide.get("origin") is not None and _axis_guide.get("dir") is not None:
            orig = _axis_guide["origin"]
            d = _axis_guide["dir"]
            axis_name = _axis_guide.get("axis", 'X')

            ui_theme = context.preferences.themes[0].user_interface
            theme_col = ui_theme.axis_x if axis_name == 'X' else (ui_theme.axis_y if axis_name == 'Y' else ui_theme.axis_z)

            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('NONE')
            gpu.state.depth_mask_set(False)

            poly_shader = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            region = context.region
            poly_shader.bind()
            poly_shader.uniform_float("viewportSize", (region.width, region.height))
            poly_shader.uniform_float("lineWidth", 1.0)
            poly_shader.uniform_float("color", (theme_col[0], theme_col[1], theme_col[2], 0.6))

            batch_axis = batch_for_shader(poly_shader, 'LINES', {"pos": [orig - d, orig + d]})
            batch_axis.draw(poly_shader)

    except Exception as e:
        print(f"[BioMass GPU Draw Error]: {e}")

    finally:
        gpu.state.blend_set('NONE')
        gpu.state.depth_test_set('NONE')
        gpu.state.depth_mask_set(True)

def create_circle_2d_tris(cx, cy, radius, segments=20):
    tris = []
    step = 2.0 * math.pi / segments
    for i in range(segments):
        a0 = i * step
        a1 = (i + 1) * step
        tris.append((cx, cy))
        tris.append((cx + radius * math.cos(a0), cy + radius * math.sin(a0)))
        tris.append((cx + radius * math.cos(a1), cy + radius * math.sin(a1)))
    return tris

def draw_spine_nodes_2d():
    context = bpy.context
    obj = context.active_object
    if not obj or obj.type != 'MESH':
        return

    settings = getattr(obj, "biomass_settings", None)
    overlays = getattr(context.window_manager, "biomass_overlays", None)
    if not settings or not overlays or not overlays.show_overlays:
        return

    region = context.region
    rv3d = context.region_data
    if not region or not rv3d:
        return

    matrix = obj.matrix_world

    # Отрисовка 2D-символа Центра Масс (CoM) в спокойном полупрозрачном стиле
    if overlays.show_center_of_mass and settings.has_center_of_mass:
        try:
            com_world = matrix @ Vector(settings.center_of_mass)
            pt_2d = view3d_utils.location_3d_to_region_2d(region, rv3d, com_world)
            if pt_2d is not None:
                cx, cy = pt_2d.x, pt_2d.y
                shader = gpu.shader.from_builtin('UNIFORM_COLOR')

                gpu.state.blend_set('ALPHA')

                # 1. Мягкая полупрозрачная вуаль внутри (без черного цвета!)
                fill_tris = create_circle_2d_tris(cx, cy, 8.0)
                b_fill = batch_for_shader(shader, 'TRIS', {"pos": fill_tris})
                shader.bind()
                shader.uniform_float("color", (0.15, 0.85, 1.0, 0.2))
                b_fill.draw(shader)

                # 2. Тонкое спокойное кольцо
                ring_lines = []
                segs = 28
                r_ring = 8.0
                for s in range(segs):
                    a0 = (2.0 * math.pi * s) / segs
                    a1 = (2.0 * math.pi * (s + 1)) / segs
                    ring_lines.append((cx + r_ring * math.cos(a0), cy + r_ring * math.sin(a0)))
                    ring_lines.append((cx + r_ring * math.cos(a1), cy + r_ring * math.sin(a1)))

                # 3. Деликатные метки осей
                cross_lines = [
                    (cx - 11.5, cy), (cx - 4.0, cy),
                    (cx + 4.0, cy), (cx + 11.5, cy),
                    (cx, cy - 11.5), (cx, cy - 4.0),
                    (cx, cy + 4.0), (cx, cy + 11.5),
                ]

                b_lines = batch_for_shader(shader, 'LINES', {"pos": ring_lines + cross_lines})
                shader.uniform_float("color", (0.15, 0.85, 1.0, 0.85))
                b_lines.draw(shader)

                # 4. Мягкая центральная точка в тон кольца
                core_tris = create_circle_2d_tris(cx, cy, 2.2)
                b_core = batch_for_shader(shader, 'TRIS', {"pos": core_tris})
                shader.uniform_float("color", (0.6, 0.95, 1.0, 0.9))
                b_core.draw(shader)

        except Exception as e:
            print(f"[BioMass CoM Draw Error]: {e}")
        finally:
            gpu.state.blend_set('NONE')

            # Подписи нагрузки на каждую точку опоры на экране
    if overlays.show_support and len(settings.support_points) > 0:
        try:
            font_id = 0
            blf.size(font_id, 13)
            blf.enable(font_id, blf.SHADOW)
            blf.shadow(font_id, 3, 0.0, 0.0, 0.0, 0.9)
            blf.shadow_offset(font_id, 1, -1)

            txt_col = (0.75, 1.0, 0.85, 0.95) if settings.support_is_stable else (1.0, 0.45, 0.45, 0.95)
            blf.color(font_id, *txt_col)

            for sp in settings.support_points:
                pt_2d = view3d_utils.location_3d_to_region_2d(region, rv3d, matrix @ Vector(sp.co))
                if pt_2d is None:
                    continue
                pct = sp.load_fraction * 100.0
                m_str = format_mass(sp.load_mass)
                lbl = f"{sp.label}: {pct:.1f}% ({m_str})" if sp.label else f"{pct:.1f}% ({m_str})"
                blf.position(font_id, pt_2d.x + 12.0, pt_2d.y - 5.0, 0.0)
                blf.draw(font_id, lbl)

            if not settings.support_is_stable and settings.has_center_of_mass:
                com_w = matrix @ Vector(settings.center_of_mass)
                g_pt = Vector((com_w.x, com_w.y, min((matrix @ Vector(sp.co)).z for sp in settings.support_points)))
                g_2d = view3d_utils.location_3d_to_region_2d(region, rv3d, g_pt)
                if g_2d is not None:
                    blf.color(font_id, 1.0, 0.35, 0.35, 1.0)
                    blf.position(font_id, g_2d.x + 12.0, g_2d.y - 6.0, 0.0)
                    blf.draw(font_id, "UNSTABLE")

            blf.disable(font_id, blf.SHADOW)
        except Exception as e:
            print(f"[BioMass Support Text Error]: {e}")

    if not overlays.show_curves or len(settings.curves) == 0:
        return

    active_curve = settings.curves[settings.active_curve_index] if (0 <= settings.active_curve_index < len(settings.curves)) else None
    if not active_curve or len(active_curve.points) == 0:
        return

    try:
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')

        depsgraph = context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(depsgraph)
        eval_mesh = eval_obj.data
        matrix = eval_obj.matrix_world
        active_idx = active_curve.active_point_index

        yellow_tris = []
        white_tris = []

        for i, pt in enumerate(active_curve.points):
            world_co = matrix @ get_point_deformed_co(obj, eval_mesh, pt)
            pt_2d = view3d_utils.location_3d_to_region_2d(region, rv3d, world_co)
            if pt_2d is None:
                continue

            if i == active_idx:
                white_tris.extend(create_circle_2d_tris(pt_2d.x, pt_2d.y, 5.0))
            else:
                yellow_tris.extend(create_circle_2d_tris(pt_2d.x, pt_2d.y, 4.2))

        gpu.state.blend_set('ALPHA')

        if yellow_tris:
            batch_yel = batch_for_shader(shader, 'TRIS', {"pos": yellow_tris})
            shader.bind()
            shader.uniform_float("color", (1.0, 0.82, 0.18, 0.8))
            batch_yel.draw(shader)

        if white_tris:
            batch_wht = batch_for_shader(shader, 'TRIS', {"pos": white_tris})
            shader.bind()
            shader.uniform_float("color", (1.0, 0.98, 0.92, 0.95))
            batch_wht.draw(shader)

    except Exception as e:
        print(f"[BioMass Spine 2D Draw Error]: {e}")
    finally:
        gpu.state.blend_set('NONE')

def register_draw_handler():
    global _draw_handler, _draw_pixel_handler, _highlight_cache
    _highlight_cache.clear()
    _sole_batch_cache.clear()
    if _draw_handler is None:
        _draw_handler = bpy.types.SpaceView3D.draw_handler_add(
            draw_viewport_overlays, (), 'WINDOW', 'POST_VIEW'
        )
    if _draw_pixel_handler is None:
        _draw_pixel_handler = bpy.types.SpaceView3D.draw_handler_add(
            draw_spine_nodes_2d, (), 'WINDOW', 'POST_PIXEL'
        )

def unregister_draw_handler():
    global _draw_handler, _draw_pixel_handler, _highlight_cache
    _highlight_cache.clear()
    _sole_batch_cache.clear()
    if _draw_handler is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handler, 'WINDOW')
        _draw_handler = None
    if _draw_pixel_handler is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_pixel_handler, 'WINDOW')
        _draw_pixel_handler = None