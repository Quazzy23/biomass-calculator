import bpy
import bmesh
import os
import json
from collections import defaultdict
from mathutils import Vector, Matrix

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
    """Находит все петли разрезов надежно и стабильно для отрисовки"""
    if not obj or obj.type != 'MESH':
        return []
    
    mesh = obj.data
    is_edit_mode = (bpy.context.mode == 'EDIT_MESH' and bpy.context.active_object == obj)
    
    adj = defaultdict(list)
    if is_edit_mode:
        bm = bmesh.from_edit_mesh(mesh)
        cut_layer = bm.edges.layers.int.get(ATTR_CUT_EDGE)
        if not cut_layer:
            return []
        for e in bm.edges:
            if e[cut_layer] == 1:
                v0, v1 = e.verts[0].index, e.verts[1].index
                adj[v0].append(v1)
                adj[v1].append(v0)
    else:
        attr = mesh.attributes.get(ATTR_CUT_EDGE)
        if not attr:
            return []
        for idx, item in enumerate(attr.data):
            if item.value == 1 and idx < len(mesh.edges):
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

    return loops

def get_free_boundary_name(settings):
    """Имя строго по порядковому номеру: 1-я -> Boundary 1, 2-я -> Boundary 2 и т.д."""
    return f"Boundary {len(settings.boundaries) + 1}"

def tag_all_viewports_redraw(self=None, context=None):
    """Только обновляет отрисовку во вьюпорте, не трогая списки сзади"""
    try:
        from .draw_overlay import _highlight_cache, _sole_batch_cache
        _highlight_cache.clear()
        _sole_batch_cache.clear()
    except ImportError:
        pass

    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()

def get_ordered_vertices_from_edges(edges):
    """Строит упорядоченную последовательность вершин по замкнутому циклу ребер"""
    if not edges:
        return []
    adj = defaultdict(list)
    for e in edges:
        v0, v1 = e.verts[0].index, e.verts[1].index
        adj[v0].append(v1)
        adj[v1].append(v0)
        
    start_v = edges[0].verts[0].index
    curr = start_v
    prev = -1
    ordered = [curr]
    
    while True:
        neighbors = adj[curr]
        next_cands = [n for n in neighbors if n != prev]
        if not next_cands:
            break
        next_v = next_cands[0]
        if next_v == start_v:
            break
        ordered.append(next_v)
        prev = curr
        curr = next_v
        if len(ordered) > len(edges) + 1:
            break
    return ordered

def bind_curve_point(obj, pt):
    """Привязывает точку кривой к локальной тройке вершин меша (независимо от масштаба)"""
    mesh = obj.data
    n_verts = len(mesh.vertices)
    if n_verts < 3:
        pt.bind_data = ""
        return

    pt_co = Vector(pt.co)
    sorted_verts = sorted(
        range(n_verts),
        key=lambda i: (mesh.vertices[i].co - pt_co).length_squared
    )
    i0, i1, i2 = sorted_verts[0], sorted_verts[1], sorted_verts[2]

    v0 = mesh.vertices[i0].co
    v1 = mesh.vertices[i1].co
    v2 = mesh.vertices[i2].co

    center = (v0 + v1 + v2) / 3.0
    e1 = v1 - v0
    e2 = v2 - v0
    diff = pt_co - center

    if e1.length_squared < 1e-24 or e2.length_squared < 1e-24:
        pt.bind_data = f"{i0},{i1},{i2},{diff.x:.10g},{diff.y:.10g},{diff.z:.10g},offset"
        return

    t = e1.normalized()
    n = t.cross(e2.normalized())

    if n.length_squared < 1e-10:
        pt.bind_data = f"{i0},{i1},{i2},{diff.x:.10g},{diff.y:.10g},{diff.z:.10g},offset"
        return

    n_norm = n.normalized()
    b = n_norm.cross(t)

    lx = diff.dot(t)
    ly = diff.dot(b)
    lz = diff.dot(n_norm)

    pt.bind_data = f"{i0},{i1},{i2},{lx:.10g},{ly:.10g},{lz:.10g}"

def get_point_deformed_co(obj, eval_mesh, pt):
    """Возвращает актуальные координаты точки с учётом позы скелета"""
    if not pt.bind_data or not eval_mesh:
        return Vector(pt.co)

    try:
        parts = pt.bind_data.split(",")
        i0, i1, i2 = int(parts[0]), int(parts[1]), int(parts[2])
        n_verts = len(eval_mesh.vertices)
        if i0 >= n_verts or i1 >= n_verts or i2 >= n_verts:
            return Vector(pt.co)

        v0 = eval_mesh.vertices[i0].co
        v1 = eval_mesh.vertices[i1].co
        v2 = eval_mesh.vertices[i2].co
        center = (v0 + v1 + v2) / 3.0

        lx = float(parts[3])
        ly = float(parts[4])
        lz = float(parts[5])

        if len(parts) > 6 and parts[6] in ("offset", "flat"):
            return center + Vector((lx, ly, lz))

        e1 = v1 - v0
        e2 = v2 - v0
        if e1.length_squared < 1e-24 or e2.length_squared < 1e-24:
            return Vector(pt.co)

        t = e1.normalized()
        n = t.cross(e2.normalized())
        if n.length_squared < 1e-10:
            return Vector(pt.co)

        n_norm = n.normalized()
        b = n_norm.cross(t)

        return center + t * lx + b * ly + n_norm * lz
    except Exception:
        return Vector(pt.co)

def recalculate_curves_length(obj):
    """Вычисляет актуальные длины всех кривых в согнутой позе в мировых координатах"""
    if not obj or not hasattr(obj, "biomass_settings"):
        return 0.0
    settings = obj.biomass_settings

    depsgraph = bpy.context.evaluated_depsgraph_get()
    eval_obj = obj.evaluated_get(depsgraph)
    eval_mesh = eval_obj.data
    matrix = eval_obj.matrix_world

    spine_val = 0.0
    for curve in settings.curves:
        pts = curve.points
        if len(pts) >= 2:
            for pt in pts:
                if not pt.bind_data:
                    bind_curve_point(obj, pt)
            world_pts = [matrix @ get_point_deformed_co(obj, eval_mesh, pt) for pt in pts]
            curve.length = sum((world_pts[i + 1] - world_pts[i]).length for i in range(len(world_pts) - 1))
        else:
            curve.length = 0.0

        if "spine" in curve.name.lower() and spine_val == 0.0:
            spine_val = curve.length

    if spine_val == 0.0 and len(settings.curves) > 0:
        spine_val = settings.curves[0].length

    settings.spine_length = spine_val
    return spine_val

def format_mass(kg: float) -> str:
    """Адаптивное форматирование массы от нанограмм до мегатонн (2 знака)"""
    val = abs(kg)
    if val >= 1e9:
        return f"{kg / 1e9:.2f} Mt"
    elif val >= 1e6:
        return f"{kg / 1e6:.2f} kt"
    elif val >= 1000.0:
        return f"{kg / 1000.0:.2f} t"
    elif val >= 1.0:
        return f"{kg:.2f} kg"
    elif val >= 0.001:
        return f"{kg * 1e3:.2f} g"
    elif val >= 1e-6:
        return f"{kg * 1e6:.2f} mg"
    elif val >= 1e-9:
        return f"{kg * 1e9:.2f} µg"
    elif val > 0.0:
        return f"{kg * 1e12:.2f} ng"
    return "0.00 kg"

def format_volume(m3: float) -> str:
    """Адаптивное форматирование объема с шагом 1000: от µm³ до km³ (2 знака)"""
    val = abs(m3)
    if val >= 1e9:
        return f"{m3 / 1e9:.2f} km³"
    elif val >= 1e6:
        return f"{m3 / 1e6:.2f} hm³"
    elif val >= 1e3:
        return f"{m3 / 1e3:.2f} dam³"
    elif val >= 1.0:
        return f"{m3:.2f} m³"
    elif val >= 0.001:
        return f"{m3 * 1e3:.2f} dm³"
    elif val >= 1e-6:
        return f"{m3 * 1e6:.2f} cm³"
    elif val >= 1e-9:
        return f"{m3 * 1e9:.2f} mm³"
    elif val > 0.0:
        return f"{m3 * 1e18:.2f} µm³"
    return "0.00 m³"

def format_length(m: float) -> str:
    """Адаптивное форматирование длины от нанометров до километров (2 знака)"""
    val = abs(m)
    if val >= 1000.0:
        return f"{m / 1000.0:.2f} km"
    elif val >= 1.0:
        return f"{m:.2f} m"
    elif val >= 0.01:
        return f"{m * 100.0:.2f} cm"
    elif val >= 0.001:
        return f"{m * 1000.0:.2f} mm"
    elif val >= 1e-6:
        return f"{m * 1e6:.2f} µm"
    elif val > 0.0:
        return f"{m * 1e9:.2f} nm"
    return "0.00 m"

_prev_selected_state = {}
_syncing_curves = False

def sync_curves_with_apply_transform(obj):
    """Автоматически переносит кривые, CoM, инерцию и опоры при Apply All Transforms / Set Origin"""
    global _syncing_curves
    if _syncing_curves or not obj or obj.type != 'MESH' or not hasattr(obj, "biomass_settings"):
        return

    settings = obj.biomass_settings
    has_any_data = (
        len(settings.curves) > 0 or
        settings.has_center_of_mass or
        settings.has_inertia or
        len(settings.support_points) > 0
    )
    if not has_any_data:
        if settings.curve_sync_data:
            settings.curve_sync_data = ""
        return

    mesh = obj.data
    n = len(mesh.vertices)
    if n == 0:
        return

    indices = sorted(set([0, n // 4, n // 2, (3 * n) // 4, n - 1]))
    curr_m = [v for row in obj.matrix_world for v in row]
    curr_v = [tuple(mesh.vertices[i].co) for i in indices]

    if not settings.curve_sync_data:
        _syncing_curves = True
        try:
            settings.curve_sync_data = json.dumps({"m": curr_m, "n": n, "idx": indices, "v": curr_v})
        finally:
            _syncing_curves = False
        return

    try:
        prev = json.loads(settings.curve_sync_data)
    except Exception:
        _syncing_curves = True
        try:
            settings.curve_sync_data = json.dumps({"m": curr_m, "n": n, "idx": indices, "v": curr_v})
        finally:
            _syncing_curves = False
        return

    m_diff = max(abs(a - b) for a, b in zip(curr_m, prev.get("m", curr_m)))
    if m_diff < 1e-6:
        v_changed = (prev.get("n") != n) or (prev.get("idx") != indices) or any(
            max(abs(a - b) for a, b in zip(cv, pv)) > 1e-6
            for cv, pv in zip(curr_v, prev.get("v", curr_v))
        )
        if v_changed:
            _syncing_curves = True
            try:
                settings.curve_sync_data = json.dumps({"m": curr_m, "n": n, "idx": indices, "v": curr_v})
            finally:
                _syncing_curves = False
        return

    if prev.get("n") == n and prev.get("idx") == indices:
        pm = prev["m"]
        m_old = Matrix((pm[0:4], pm[4:8], pm[8:12], pm[12:16]))
        m_new = obj.matrix_world
        try:
            m_new_inv = m_new.inverted()
        except ValueError:
            return

        t_mat = m_new_inv @ m_old
        v_moved = max((Vector(cv) - Vector(pv)).length for cv, pv in zip(curr_v, prev["v"]))
        t_match = all(
            (t_mat @ Vector(pv) - Vector(cv)).length <= max(1e-3, Vector(cv).length * 1e-3)
            for cv, pv in zip(curr_v, prev["v"])
        )

        if v_moved > 1e-6 and t_match:
            _syncing_curves = True
            try:
                for curve in settings.curves:
                    for pt in curve.points:
                        pt.co = t_mat @ Vector(pt.co)
                        if pt.bind_data:
                            bind_curve_point(obj, pt)

                if settings.has_center_of_mass:
                    settings.center_of_mass = t_mat @ Vector(settings.center_of_mass)

                if settings.has_inertia:
                    t3 = t_mat.to_3x3()
                    settings.inertia_axis_1 = t3 @ Vector(settings.inertia_axis_1)
                    settings.inertia_axis_2 = t3 @ Vector(settings.inertia_axis_2)
                    settings.inertia_axis_3 = t3 @ Vector(settings.inertia_axis_3)

                for sp in settings.support_points:
                    sp.co = t_mat @ Vector(sp.co)
                for hp in settings.support_hull_points:
                    hp.co = t_mat @ Vector(hp.co)

                tag_all_viewports_redraw()
            finally:
                _syncing_curves = False

    _syncing_curves = True
    try:
        settings.curve_sync_data = json.dumps({"m": curr_m, "n": n, "idx": indices, "v": curr_v})
    finally:
        _syncing_curves = False

_edit_rest_armatures = []

def get_object_armature_datas(obj):
    arm_datas = []
    if not obj:
        return arm_datas
    for mod in obj.modifiers:
        if mod.type == 'ARMATURE' and mod.object and mod.object.type == 'ARMATURE':
            if mod.object.data not in arm_datas:
                arm_datas.append(mod.object.data)
    if obj.parent and obj.parent.type == 'ARMATURE' and obj.parent.data not in arm_datas:
        arm_datas.append(obj.parent.data)
    return arm_datas

def enter_temp_rest_pose(obj, store_list):
    """Временно переводит арматуры объекта в Rest Position, запоминая те, что были в Pose"""
    changed = False
    for arm_data in get_object_armature_datas(obj):
        if arm_data.pose_position == 'POSE':
            arm_data.pose_position = 'REST'
            if arm_data not in store_list:
                store_list.append(arm_data)
            changed = True
    if changed:
        try:
            bpy.context.view_layer.update()
        except Exception:
            pass
    return changed

_msgbus_owner = object()

def restore_temp_rest_pose(store_list, update_view_layer=True):
    """Возвращает сохранённые арматуры обратно в Pose Position"""
    if not store_list:
        return
    changed = False
    for arm_data in list(store_list):
        try:
            if arm_data.pose_position == 'REST':
                arm_data.pose_position = 'POSE'
                arm_data.update_tag()
                changed = True
        except ReferenceError:
            pass
    store_list.clear()
    if changed:
        for obj in bpy.data.objects:
            if obj.type == 'MESH' and any(m.type == 'ARMATURE' for m in obj.modifiers):
                obj.update_tag()
        if update_view_layer:
            try:
                bpy.context.view_layer.update()
            except Exception:
                pass
            tag_all_viewports_redraw()
        else:
            def _deferred_update():
                try:
                    bpy.context.view_layer.update()
                except Exception:
                    pass
                tag_all_viewports_redraw()
                return None
            bpy.app.timers.register(_deferred_update, first_interval=0.0)

def on_object_mode_changed():
    if _edit_rest_armatures and bpy.context.mode != 'EDIT_MESH':
        restore_temp_rest_pose(_edit_rest_armatures, update_view_layer=True)

def register_mode_listener():
    bpy.msgbus.subscribe_rna(
        key=(bpy.types.Object, "mode"),
        owner=_msgbus_owner,
        args=(),
        notify=on_object_mode_changed,
        options={'PERSISTENT'},
    )

def unregister_mode_listener():
    bpy.msgbus.clear_by_owner(_msgbus_owner)

@bpy.app.handlers.persistent
def on_depsgraph_update_deselect(scene, depsgraph):
    global _prev_selected_state
    if _edit_rest_armatures and bpy.context.mode != 'EDIT_MESH':
        restore_temp_rest_pose(_edit_rest_armatures, update_view_layer=False)

    view_layer = bpy.context.view_layer
    if not view_layer:
        return

@bpy.app.handlers.persistent
def on_depsgraph_update_deselect(scene, depsgraph):
    global _prev_selected_state
    view_layer = bpy.context.view_layer
    if not view_layer:
        return
    for obj in view_layer.objects:
        if obj.type != 'MESH' or not hasattr(obj, "biomass_settings"):
            continue

        bs = obj.biomass_settings
        if len(bs.curves) > 0 or bs.has_center_of_mass or bs.has_inertia or len(bs.support_points) > 0:
            sync_curves_with_apply_transform(obj)

        try:
            is_sel = obj.select_get()
        except Exception:
            continue
        key = obj.as_pointer()
        was_sel = _prev_selected_state.get(key, is_sel)
        _prev_selected_state[key] = is_sel
        if was_sel and not is_sel:
            settings = obj.biomass_settings
            if settings.active_segment_index != -1:
                settings.active_segment_index = -1

_presets_cache = None

def get_presets_filepath():
    config_dir = bpy.utils.user_resource('CONFIG', path="biomass_calculator", create=True)
    return os.path.join(config_dir, "segment_presets.json")

def load_segment_presets():
    global _presets_cache
    if _presets_cache is not None:
        return _presets_cache

    path = get_presets_filepath()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                _presets_cache = {str(k): [str(x) for x in v] for k, v in data.items() if isinstance(v, list)}
                return _presets_cache
        except Exception as e:
            print(f"[BioMass Presets Load Error]: {e}")

    _presets_cache = {}
    return _presets_cache

def save_segment_presets(presets_dict):
    global _presets_cache
    _presets_cache = presets_dict
    path = get_presets_filepath()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(presets_dict, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[BioMass Presets Save Error]: {e}")

_loading_overlays = False

def is_loading_overlays():
    return _loading_overlays

def get_overlay_settings_filepath():
    config_dir = bpy.utils.user_resource('CONFIG', path="biomass_calculator", create=True)
    return os.path.join(config_dir, "overlay_settings.json")

def save_overlay_settings(overlays):
    if not overlays:
        return
    data = {
        "show_overlays": bool(overlays.show_overlays),
        "show_curves": bool(overlays.show_curves),
        "show_membranes": bool(overlays.show_membranes),
        "show_active_highlight": bool(overlays.show_active_highlight),
        "show_center_of_mass": bool(overlays.show_center_of_mass),
        "show_inertia": bool(overlays.show_inertia),
        "show_support": bool(overlays.show_support),
    }
    try:
        with open(get_overlay_settings_filepath(), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        print(f"[BioMass Overlays Save Error]: {e}")

def apply_saved_overlay_settings():
    global _loading_overlays
    path = get_overlay_settings_filepath()
    if not os.path.exists(path):
        return None

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None

    if not isinstance(data, dict):
        return None

    _loading_overlays = True
    try:
        for wm in bpy.data.window_managers:
            overlays = getattr(wm, "biomass_overlays", None)
            if not overlays:
                continue
            for key in (
                "show_overlays", "show_curves", "show_membranes",
                "show_active_highlight", "show_center_of_mass",
                "show_inertia", "show_support"
            ):
                if key in data and hasattr(overlays, key):
                    setattr(overlays, key, bool(data[key]))
    finally:
        _loading_overlays = False

    tag_all_viewports_redraw()
    return None

@bpy.app.handlers.persistent
def on_load_post_sync(dummy):
    apply_saved_overlay_settings()

_curve_presets_cache = None

def get_curve_presets_filepath():
    config_dir = bpy.utils.user_resource('CONFIG', path="biomass_calculator", create=True)
    return os.path.join(config_dir, "curve_presets.json")

def load_curve_presets():
    global _curve_presets_cache
    if _curve_presets_cache is not None:
        return _curve_presets_cache

    path = get_curve_presets_filepath()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                _curve_presets_cache = {str(k): [str(x) for x in v] for k, v in data.items() if isinstance(v, list)}
                return _curve_presets_cache
        except Exception as e:
            print(f"[BioMass Curve Presets Load Error]: {e}")

    _curve_presets_cache = {}
    return _curve_presets_cache

def save_curve_presets(presets_dict):
    global _curve_presets_cache
    _curve_presets_cache = presets_dict
    path = get_curve_presets_filepath()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(presets_dict, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[BioMass Curve Presets Save Error]: {e}")