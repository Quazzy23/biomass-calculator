import bpy
import gpu
import bmesh
import mathutils
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from .utils import ATTR_SEGMENT_ID

_draw_handler = None
_highlight_cache = {}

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

    except Exception as e:
        print(f"[BioMass GPU Draw Error]: {e}")

    finally:
        gpu.state.blend_set('NONE')
        gpu.state.depth_test_set('NONE')
        gpu.state.depth_mask_set(True)

def register_draw_handler():
    global _draw_handler, _highlight_cache
    _highlight_cache.clear()
    if _draw_handler is None:
        _draw_handler = bpy.types.SpaceView3D.draw_handler_add(
            draw_viewport_overlays, (), 'WINDOW', 'POST_VIEW'
        )

def unregister_draw_handler():
    global _draw_handler, _highlight_cache
    _highlight_cache.clear()
    if _draw_handler is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handler, 'WINDOW')
        _draw_handler = None