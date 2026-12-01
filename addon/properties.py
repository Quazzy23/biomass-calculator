import bpy
from .utils import tag_all_viewports_redraw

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
    volume: bpy.props.FloatProperty(name="Volume (m³)", precision=4, default=0.0)
    mass: bpy.props.FloatProperty(name="Mass (kg)", precision=1, default=0.0)
    face_count: bpy.props.IntProperty(name="Faces", default=0)

class BiomassObjectSettings(bpy.types.PropertyGroup):
    segments: bpy.props.CollectionProperty(type=BiomassSegmentItem)
    active_segment_index: bpy.props.IntProperty(
        name="Active Segment Index",
        default=0,
        update=tag_all_viewports_redraw
    )
    
    boundaries: bpy.props.CollectionProperty(type=BiomassBoundaryItem)
    active_boundary_index: bpy.props.IntProperty(
        name="Active Boundary Index",
        default=0,
        update=tag_all_viewports_redraw
    )

    show_overlays: bpy.props.BoolProperty(
        name="Show Overlays",
        default=True,
        update=tag_all_viewports_redraw
    )
    show_membranes: bpy.props.BoolProperty(
        name="Boundaries",
        default=True,
        update=tag_all_viewports_redraw
    )
    show_active_highlight: bpy.props.BoolProperty(
        name="Highlight Segment",
        default=True,
        update=tag_all_viewports_redraw
    )

    total_volume: bpy.props.FloatProperty(name="Total Volume", precision=4, default=0.0)
    total_mass: bpy.props.FloatProperty(name="Total Mass", precision=1, default=0.0)
    uncut_volume: bpy.props.FloatProperty(name="Uncut Volume", precision=4, default=0.0)
    volume_error_diff: bpy.props.FloatProperty(name="Diff Error", precision=4, default=0.0)
    volume_error_pct: bpy.props.FloatProperty(name="Error (%)", precision=4, default=0.0)
    is_manifold: bpy.props.BoolProperty(name="Watertight", default=True)

CLASSES = (
    BiomassBoundaryItem,
    BiomassSegmentItem,
    BiomassObjectSettings,
)