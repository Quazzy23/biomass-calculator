import bpy
import bmesh
from collections import defaultdict

ATTR_CUT_EDGE = "biomass_cut_edge"        # INT, Domain: EDGE
ATTR_SEGMENT_ID = "biomass_segment_id"    # INT, Domain: FACE

def ensure_mesh_attributes(mesh: bpy.types.Mesh):
    old_cut = mesh.attributes.get(ATTR_CUT_EDGE)
    if old_cut and old_cut.data_type != 'INT':
        mesh.attributes.remove(old_cut)
    if ATTR_CUT_EDGE not in mesh.attributes:
        mesh.attributes.new(name=ATTR_CUT_EDGE, type='INT', domain='EDGE')

    old_seg = mesh.attributes.get(ATTR_SEGMENT_ID)
    if old_seg and old_seg.data_type != 'INT':
        mesh.attributes.remove(old_seg)
    if ATTR_SEGMENT_ID not in mesh.attributes:
        attr = mesh.attributes.new(name=ATTR_SEGMENT_ID, type='INT', domain='FACE')
        for item in attr.data:
            item.value = -1

def get_all_cut_loops(obj):
    if not obj or obj.type != 'MESH':
        return []
    
    mesh = obj.data
    is_edit_mode = (bpy.context.mode == 'EDIT_MESH' and bpy.context.active_object == obj)
    bm = bmesh.from_edit_mesh(mesh) if is_edit_mode else bmesh.new()
    if not is_edit_mode:
        bm.from_mesh(mesh)
        
    cut_layer = bm.edges.layers.int.get(ATTR_CUT_EDGE)
    if not cut_layer:
        if not is_edit_mode:
            bm.free()
        return []

    adj = defaultdict(list)
    for e in bm.edges:
        if e[cut_layer] == 1:
            v0, v1 = e.verts[0].index, e.verts[1].index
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
                        loops.append({
                            "coords": [matrix @ mesh.vertices[v].co for v in cycle],
                            "verts": set(cycle)
                        })
                    break

                if cand_edge in visited_edges:
                    break

                visited_edges.add(cand_edge)
                prev = curr
                curr = next_cand

    if not is_edit_mode:
        bm.free()
        
    # Сортируем петли жестко и стабильно по минимальному номеру вершины
    loops.sort(key=lambda l: min(l['verts']))
    return loops

def get_free_boundary_name(settings):
    """Находит первое свободное число для имени Boundary 1, 2, 3..."""
    used_nums = set()
    for b in settings.boundaries:
        words = b.name.split()
        if words and words[-1].isdigit():
            used_nums.add(int(words[-1]))
    n = 1
    while n in used_nums:
        n += 1
    return f"Boundary {n}"

def sync_boundary_list(obj):
    if not obj or obj.type != 'MESH':
        return
    loops = get_all_cut_loops(obj)
    settings = obj.biomass_settings
    
    # Если появилась новая петля — добавляем в список со свободным именем и делаем активной
    while len(settings.boundaries) < len(loops):
        item = settings.boundaries.add()
        item.name = get_free_boundary_name(settings)
        settings.active_boundary_index = len(settings.boundaries) - 1
        
    # Если петлю удалили — убираем лишние
    while len(settings.boundaries) > len(loops):
        settings.boundaries.remove(len(settings.boundaries) - 1)

    if len(settings.boundaries) == 0:
        settings.active_boundary_index = -1
    elif settings.active_boundary_index >= len(settings.boundaries):
        settings.active_boundary_index = len(settings.boundaries) - 1

def tag_all_viewports_redraw(self=None, context=None):
    try:
        from .draw_overlay import _highlight_cache
        _highlight_cache.clear()
    except ImportError:
        pass

    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()