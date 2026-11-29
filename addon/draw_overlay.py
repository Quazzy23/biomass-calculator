import bpy
import gpu
import mathutils
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from collections import defaultdict
from .utils import ATTR_SEGMENT_ID

_draw_handler = None
_highlight_cache = {} # Кэш GPU-батчей для исключения лагов во вьюпорте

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

def extract_ordered_loops_from_cut_edges(obj):
    mesh = obj.data
    cut_indices = set(obj.get("biomass_cut_indices", []))
    if not cut_indices:
        return []

    adj = defaultdict(list)
    for idx in cut_indices:
        if idx < len(mesh.edges):
            e = mesh.edges[idx]
            v0, v1 = e.vertices[0], e.vertices[1]
            adj[v0].append(v1)
            adj[v1].append(v0)

    matrix = obj.matrix_world
    loops = []
    visited_edges = set()

    for start_v in list(adj.keys()):
        if len(adj[start_v]) != 2:
            continue

        for n_v in adj[start_v]:
            e_key = tuple(sorted((start_v, n_v)))
            if e_key in visited_edges:
                continue

            cycle = [start_v]
            visited_edges.add(e_key)
            prev = start_v
            curr = n_v

            while True:
                cycle.append(curr)
                neighbors = adj[curr]
                if len(neighbors) != 2:
                    break
                next_cand = neighbors[0] if neighbors[1] == prev else neighbors[1]
                cand_edge = tuple(sorted((curr, next_cand)))

                if next_cand == start_v:
                    visited_edges.add(cand_edge)
                    if len(cycle) >= 3:
                        loops.append([matrix @ mesh.vertices[v].co for v in cycle])
                    break

                if cand_edge in visited_edges:
                    break

                visited_edges.add(cand_edge)
                prev = curr
                curr = next_cand

    return loops

def get_highlight_batch(obj, active_seg, shader):
    global _highlight_cache
    mesh = obj.data
    
    # Ключ кэша зависит от имени объекта, ID сегмента и количества полигонов
    cache_key = (obj.name, active_seg.id, len(mesh.polygons), id(mesh))
    
    if cache_key in _highlight_cache:
        return _highlight_cache[cache_key]

    matrix = obj.matrix_world
    seg_attr = mesh.attributes.get(ATTR_SEGMENT_ID)
    if not seg_attr:
        return None

    # Адаптивное смещение по нормали в зависимости от реального размера модели (Bounding Box)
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

    mesh = obj.data

    try:
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')

        # Отрисовка мембран (прозрачность 10%)
        if settings.show_membranes:
            loops = extract_ordered_loops_from_cut_edges(obj)
            if loops:
                tri_coords = []
                line_coords = []
                for loop in loops:
                    tri_coords.extend(triangulate_3d_loop(loop))
                    for i in range(len(loop)):
                        line_coords.append(loop[i])
                        line_coords.append(loop[(i + 1) % len(loop)])

                if tri_coords:
                    gpu.state.blend_set('ALPHA')
                    gpu.state.depth_test_set('LESS_EQUAL')
                    gpu.state.depth_mask_set(False)

                    batch_tris = batch_for_shader(shader, 'TRIS', {"pos": tri_coords})
                    shader.bind()
                    shader.uniform_float("color", (1.0, 0.85, 0.0, 0.1))
                    batch_tris.draw(shader)

                if line_coords:
                    batch_lines = batch_for_shader(shader, 'LINES', {"pos": line_coords})
                    shader.bind()
                    shader.uniform_float("color", (1.0, 0.95, 0.2, 0.8))
                    batch_lines.draw(shader)

        # Подсветка активного сегмента (кэшированная, альфа 40%)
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
                shader.uniform_float("color", (0.0, 0.7, 1.0, 0.4)) # Альфа 40%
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