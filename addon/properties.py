import bpy
from .utils import tag_all_viewports_redraw

def on_active_segment_index_update(self, context):
    if self.active_segment_index >= 0:
        obj = self.id_data
        if obj and context and context.mode == 'OBJECT':
            try:
                if not obj.select_get():
                    obj.select_set(True)
            except Exception:
                pass
    tag_all_viewports_redraw()

_updating_snap_flags = False

def _on_snap_center_update(self, context):
    global _updating_snap_flags
    if _updating_snap_flags:
        return
    _updating_snap_flags = True
    try:
        if self.snap_center:
            self.snap_volume = False
            self.snap_surface = False
    finally:
        _updating_snap_flags = False
    tag_all_viewports_redraw()

def _on_snap_volume_update(self, context):
    global _updating_snap_flags
    if _updating_snap_flags:
        return
    _updating_snap_flags = True
    try:
        if self.snap_volume:
            self.snap_center = False
            self.snap_surface = False
    finally:
        _updating_snap_flags = False
    tag_all_viewports_redraw()

def _on_snap_surface_update(self, context):
    global _updating_snap_flags
    if _updating_snap_flags:
        return
    _updating_snap_flags = True
    try:
        if self.snap_surface:
            self.snap_center = False
            self.snap_volume = False
    finally:
        _updating_snap_flags = False
    tag_all_viewports_redraw()

class BiomassCurvePoint(bpy.types.PropertyGroup):
    co: bpy.props.FloatVectorProperty(name="Coordinates", size=3, default=(0.0, 0.0, 0.0))
    bind_data: bpy.props.StringProperty(name="Bind Data", default="")

class BiomassCurveItem(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Name", default="Curve")
    length: bpy.props.FloatProperty(name="Length (m)", precision=4, default=0.0)
    show_in_results: bpy.props.BoolProperty(
        name="Show in Results",
        default=True,
        update=tag_all_viewports_redraw
    )
    points: bpy.props.CollectionProperty(type=BiomassCurvePoint)
    active_point_index: bpy.props.IntProperty(
        name="Active Point Index",
        default=-1,
        update=tag_all_viewports_redraw
    )

class BiomassSupportPoint(bpy.types.PropertyGroup):
    co: bpy.props.FloatVectorProperty(name="Coordinates", size=3, default=(0.0, 0.0, 0.0))
    label: bpy.props.StringProperty(name="Label", default="")
    load_fraction: bpy.props.FloatProperty(name="Load Fraction", default=0.0)
    load_mass: bpy.props.FloatProperty(name="Load Mass (kg)", default=0.0)

class BiomassSupportHullPoint(bpy.types.PropertyGroup):
    co: bpy.props.FloatVectorProperty(name="Coordinates", size=3, default=(0.0, 0.0, 0.0))

def on_overlay_setting_update(self, context):
    from .utils import save_overlay_settings, is_loading_overlays
    if not is_loading_overlays():
        save_overlay_settings(self)
    tag_all_viewports_redraw()

class BiomassOverlaySettings(bpy.types.PropertyGroup):
    show_overlays: bpy.props.BoolProperty(
        name="Show Overlays",
        default=True,
        update=on_overlay_setting_update
    )
    show_curves: bpy.props.BoolProperty(
        name="Curves",
        default=True,
        update=on_overlay_setting_update
    )
    show_membranes: bpy.props.BoolProperty(
        name="Boundaries",
        default=True,
        update=on_overlay_setting_update
    )
    show_active_highlight: bpy.props.BoolProperty(
        name="Segments",
        default=True,
        update=on_overlay_setting_update
    )
    show_center_of_mass: bpy.props.BoolProperty(
        name="Center of Mass",
        default=True,
        update=on_overlay_setting_update
    )
    show_inertia: bpy.props.BoolProperty(
        name="Inertia",
        default=True,
        update=on_overlay_setting_update
    )
    show_support: bpy.props.BoolProperty(
        name="Support Loads",
        default=True,
        update=on_overlay_setting_update
    )
    active_segment_preset: bpy.props.StringProperty(
        name="Active Segment Preset",
        default=""
    )
    active_curve_preset: bpy.props.StringProperty(
        name="Active Curve Preset",
        default=""
    )

class BiomassBoundaryItem(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Name", default="Boundary")
    edge_indices: bpy.props.StringProperty(name="Edge Indices", default="")

class BiomassSegmentItem(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Name", default="Segment")
    id: bpy.props.IntProperty(name="ID", default=-1)
    density: bpy.props.FloatProperty(
        name="Density (kg/m³)",
        default=1000.0,
        min=1.0,
        max=50000.0,
        step=100.0,
        precision=1
    )
    volume: bpy.props.FloatProperty(name="Volume (m³)", precision=6, default=0.0)
    mass: bpy.props.FloatProperty(name="Mass (kg)", precision=4, default=0.0)
    face_count: bpy.props.IntProperty(name="Faces", default=0)

class BiomassObjectSettings(bpy.types.PropertyGroup):
    segments: bpy.props.CollectionProperty(type=BiomassSegmentItem)
    active_segment_index: bpy.props.IntProperty(
        name="Active Segment Index",
        default=-1,
        update=on_active_segment_index_update
    )
    
    boundaries: bpy.props.CollectionProperty(type=BiomassBoundaryItem)
    active_boundary_index: bpy.props.IntProperty(
        name="Active Boundary Index",
        default=0,
        update=tag_all_viewports_redraw
    )

    curves: bpy.props.CollectionProperty(type=BiomassCurveItem)
    active_curve_index: bpy.props.IntProperty(
        name="Active Curve Index",
        default=0,
        update=tag_all_viewports_redraw
    )
    snap_center: bpy.props.BoolProperty(
        name="Center",
        description="Snap to center symmetry plane (X/Y/Z=0 by view)",
        default=False,
        update=_on_snap_center_update
    )
    snap_volume: bpy.props.BoolProperty(
        name="Volume",
        description="Place point at the center of mesh thickness (double raycast)",
        default=True,
        update=_on_snap_volume_update
    )
    snap_surface: bpy.props.BoolProperty(
        name="Surface",
        description="Place point on mesh surface",
        default=False,
        update=_on_snap_surface_update
    )
    spine_length: bpy.props.FloatProperty(name="Spine Length (m)", precision=4, default=0.0)
    average_density: bpy.props.FloatProperty(name="Average Density (kg/m³)", precision=1, default=0.0)
    curve_sync_data: bpy.props.StringProperty(name="Curve Sync Data", default="")

    center_of_mass: bpy.props.FloatVectorProperty(name="Center of Mass", size=3, default=(0.0, 0.0, 0.0))
    has_center_of_mass: bpy.props.BoolProperty(default=False)
    com_ground_z: bpy.props.FloatProperty(default=0.0)

    inertia_axis_1: bpy.props.FloatVectorProperty(name="Inertia Axis 1", size=3, default=(0.0, 0.0, 0.0))
    inertia_axis_2: bpy.props.FloatVectorProperty(name="Inertia Axis 2", size=3, default=(0.0, 0.0, 0.0))
    inertia_axis_3: bpy.props.FloatVectorProperty(name="Inertia Axis 3", size=3, default=(0.0, 0.0, 0.0))
    has_inertia: bpy.props.BoolProperty(default=False)

    support_points: bpy.props.CollectionProperty(type=BiomassSupportPoint)
    support_hull_indices: bpy.props.StringProperty(default="")
    support_face_indices: bpy.props.StringProperty(default="")
    support_hull_points: bpy.props.CollectionProperty(type=BiomassSupportHullPoint)
    support_is_stable: bpy.props.BoolProperty(default=True)

    total_volume: bpy.props.FloatProperty(name="Total Volume", precision=6, default=0.0)
    total_mass: bpy.props.FloatProperty(name="Total Mass", precision=4, default=0.0)
    uncut_volume: bpy.props.FloatProperty(name="Uncut Volume", precision=6, default=0.0)
    volume_error_diff: bpy.props.FloatProperty(name="Diff Error", precision=6, default=0.0)
    volume_error_pct: bpy.props.FloatProperty(name="Error (%)", precision=4, default=0.0)
    is_manifold: bpy.props.BoolProperty(name="Watertight", default=True)

CLASSES = (
    BiomassBoundaryItem,
    BiomassSegmentItem,
    BiomassCurvePoint,
    BiomassCurveItem,
    BiomassSupportPoint,
    BiomassSupportHullPoint,
    BiomassOverlaySettings,
    BiomassObjectSettings,
)