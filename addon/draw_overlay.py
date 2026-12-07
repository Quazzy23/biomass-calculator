import bpy
import gpu
import math
import bmesh
import mathutils
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from .utils import ATTR_SEGMENT_ID

_draw_handler = None
_draw_pixel_handler = None
_highlight_cache = {}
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

def get_highlight_batch(obj, active_seg, shader):
    global _highlight_cache
    mesh = obj.data
    
    cache_key = (obj.name, active_seg.id, len(mesh.polygons), id(mesh))
    if cache_key in _highlight_cache:
        return _highlight_cache[cache_key]

    matrix = obj.matrix_world
    seg_attr = mesh.attributes.get(ATTR_SEGMENT_ID)
    if not seg_attr:
        return None

    bb = obj.bound_box
    bbox_diag = Vector(bb[6]) - Vector(bb[0])
    offset_dist = max(bbox_diag.length * 0.0008, 0.0001)

    highlight_tris = []
    for p_idx, poly in enumerate(mesh.polygons):
        if seg_attr.data[p_idx].value == active_seg.id:
            normal = (matrix.to_3x3() @ poly.normal).normalized()
            pts = [matrix @ mesh.vertices[v].co + normal * offset_dist for v in poly.vertices]
            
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

def draw_viewport_overlays():
    context = bpy.context
    obj = context.active_object
    if not obj or obj.type != 'MESH':
        return

    settings = getattr(obj, "biomass_settings", None)
    if not settings or not settings.show_overlays:
        return

    try:
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')

        # Прямая отрисовка границ на основе сохраненных в объекте вершинных циклов
        if settings.show_membranes and len(settings.boundaries) > 0:
            matrix = obj.matrix_world
            mesh = obj.data
            
            for b_idx, b_item in enumerate(settings.boundaries):
                if not b_item.edge_indices:
                    continue
                try:
                    vert_indices = [int(x) for x in b_item.edge_indices.split(",") if x]
                except ValueError:
                    continue
                    
                if len(vert_indices) < 3:
                    continue
                    
                coords = [matrix @ mesh.vertices[v].co for v in vert_indices if v < len(mesh.vertices)]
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
        if (settings.show_active_highlight and
            len(settings.segments) > 0 and
            0 <= settings.active_segment_index < len(settings.segments)):

            active_seg = settings.segments[settings.active_segment_index]
            batch_high = get_highlight_batch(obj, active_seg, shader)

            if batch_high:
                gpu.state.blend_set('ALPHA')
                gpu.state.depth_test_set('LESS_EQUAL')
                gpu.state.depth_mask_set(False)

                shader.bind()
                shader.uniform_float("color", (0.0, 0.7, 1.0, 0.2))
                batch_high.draw(shader)

        # Отрисовка всех кривых сквозь меш (активная — яркая, остальные — тусклые)
        if settings.show_curves and len(settings.curves) > 0:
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
                alpha_line = 0.9 if is_active else 0.25
                width_line = 3.5 if is_active else 2.0

                curve_world = [matrix @ Vector(pt.co) for pt in curve.points]

                poly_shader.bind()
                poly_shader.uniform_float("viewportSize", (region.width, region.height))
                poly_shader.uniform_float("lineWidth", width_line)
                poly_shader.uniform_float("color", (1.0, 0.85, 0.0, alpha_line))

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
    if not settings or not settings.show_overlays or not settings.show_curves:
        return
    if len(settings.curves) == 0:
        return
    if not (0 <= settings.active_curve_index < len(settings.curves)):
        return

    active_curve = settings.curves[settings.active_curve_index]
    if len(active_curve.points) == 0:
        return

    region = context.region
    rv3d = context.region_data
    if not region or not rv3d:
        return

    try:
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        matrix = obj.matrix_world
        active_idx = active_curve.active_point_index

        outline_tris = []
        yellow_tris = []
        white_tris = []

        for i, pt in enumerate(active_curve.points):
            world_co = matrix @ Vector(pt.co)
            pt_2d = view3d_utils.location_3d_to_region_2d(region, rv3d, world_co)
            if pt_2d is None:
                continue

            outline_tris.extend(create_circle_2d_tris(pt_2d.x, pt_2d.y, 8.5))
            if i == active_idx:
                white_tris.extend(create_circle_2d_tris(pt_2d.x, pt_2d.y, 6.5))
            else:
                yellow_tris.extend(create_circle_2d_tris(pt_2d.x, pt_2d.y, 6.5))

        gpu.state.blend_set('ALPHA')

        if outline_tris:
            batch_out = batch_for_shader(shader, 'TRIS', {"pos": outline_tris})
            shader.bind()
            shader.uniform_float("color", (0.0, 0.0, 0.0, 0.8))
            batch_out.draw(shader)

        if yellow_tris:
            batch_yel = batch_for_shader(shader, 'TRIS', {"pos": yellow_tris})
            shader.bind()
            shader.uniform_float("color", (1.0, 0.85, 0.0, 1.0))
            batch_yel.draw(shader)

        if white_tris:
            batch_wht = batch_for_shader(shader, 'TRIS', {"pos": white_tris})
            shader.bind()
            shader.uniform_float("color", (1.0, 1.0, 1.0, 1.0))
            batch_wht.draw(shader)

    except Exception as e:
        print(f"[BioMass Spine 2D Draw Error]: {e}")
    finally:
        gpu.state.blend_set('NONE')

def register_draw_handler():
    global _draw_handler, _draw_pixel_handler, _highlight_cache
    _highlight_cache.clear()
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
    if _draw_handler is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handler, 'WINDOW')
        _draw_handler = None
    if _draw_pixel_handler is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_pixel_handler, 'WINDOW')
        _draw_pixel_handler = None