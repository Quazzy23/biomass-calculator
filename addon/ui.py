import bpy
from .utils import format_mass, format_volume, format_length, load_segment_presets, load_curve_presets
from .modal_picker import BIOMASS_OT_draw_curve

class BIOMASS_UL_boundary_list(bpy.types.UIList):
    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        flt_flags = [self.bitflag_filter_item] * len(items)
        # Индекс 0 ВСЕГДА вверху, новые индексы (1, 2...) ВСЕГДА внизу
        flt_neworder = list(range(len(items)))
        return flt_flags, flt_neworder

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            row.label(text="", icon='EDGESEL')
            row.prop(item, "name", text="", emboss=False)

class BIOMASS_UL_curve_list(bpy.types.UIList):
    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        flt_flags = [self.bitflag_filter_item] * len(items)
        flt_neworder = list(range(len(items)))
        return flt_flags, flt_neworder

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            split = row.split(factor=0.68)

            c1 = split.row(align=True)
            c1.prop(item, "show_in_results", text="")
            c1.label(text="", icon='CURVE_DATA')
            c1.prop(item, "name", text="", emboss=False)

            c2 = split.row(align=True)
            c2.alignment = 'RIGHT'
            if item.length > 0.0:
                c2.label(text=format_length(item.length))
            else:
                c2.label(text="")

class BIOMASS_UL_segment_list(bpy.types.UIList):
    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        flt_flags = [self.bitflag_filter_item] * len(items)
        # Жестко фиксируем порядок: индекс 0 ВСЕГДА вверху, новые индексы ВСЕГДА внизу
        flt_neworder = list(range(len(items)))
        return flt_flags, flt_neworder

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            split = row.split(factor=0.28)
            
            c1 = split.row(align=True)
            c1.label(text="", icon='MESH_DATA')
            c1.prop(item, "name", text="", emboss=False)
            
            split2 = split.split(factor=0.38)
            c2 = split2.row(align=True)
            c2.prop(item, "density", text="")
            
            split3 = split2.split(factor=0.5)
            c3 = split3.row(align=True)
            c3.label(text=format_volume(item.volume))
                
            c4 = split3.row(align=True)
            c4.label(text=format_mass(item.mass))

# 1. Вкладка: Виртуальные границы
class BIOMASS_PT_boundaries_panel(bpy.types.Panel):
    bl_label = "Virtual Boundaries"
    bl_idname = "BIOMASS_PT_boundaries_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BioMass"
    bl_order = 20

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            layout.label(text="Select a mesh object", icon='INFO')
            return
        settings = obj.biomass_settings

        layout.operator("biomass.add_boundary", text="Add Boundary", icon='ADD')

        if len(settings.boundaries) > 0:
            layout.separator(factor=0.5)
            layout.template_list(
                "BIOMASS_UL_boundary_list", "",
                settings, "boundaries",
                settings, "active_boundary_index",
                rows=1,
                sort_lock=True
            )
            row = layout.row(align=True)
            row.operator("biomass.symmetrize_boundary", text="Symmetrize", icon='MOD_MIRROR')
            row.operator("biomass.remove_boundary_item", text="Delete", icon='REMOVE')
            row.operator("biomass.clear_all_boundaries", text="Delete All", icon='TRASH')

class BIOMASS_MT_segment_presets_menu(bpy.types.Menu):
    bl_label = "Segment Presets"
    bl_idname = "BIOMASS_MT_segment_presets_menu"

    def draw(self, context):
        layout = self.layout
        overlays = getattr(context.window_manager, "biomass_overlays", None)
        active_p = overlays.active_segment_preset if overlays else ""

        op_none = layout.operator(
            "biomass.select_segment_preset",
            text="None (Default)",
            icon='CHECKBOX_HLT' if active_p == "" else 'CHECKBOX_DEHLT'
        )
        op_none.preset_name = ""

        presets = load_segment_presets()
        if presets:
            layout.separator()
            for p_name in presets.keys():
                op = layout.operator(
                    "biomass.select_segment_preset",
                    text=p_name,
                    icon='CHECKBOX_HLT' if active_p == p_name else 'CHECKBOX_DEHLT'
                )
                op.preset_name = p_name

        layout.separator()
        layout.operator("biomass.save_segment_preset", text="Save Current as Preset...", icon='ADD')
        if active_p:
            layout.operator("biomass.delete_segment_preset", text=f"Delete '{active_p}'", icon='TRASH')

class BIOMASS_MT_curve_presets_menu(bpy.types.Menu):
    bl_label = "Curve Presets"
    bl_idname = "BIOMASS_MT_curve_presets_menu"

    def draw(self, context):
        layout = self.layout
        overlays = getattr(context.window_manager, "biomass_overlays", None)
        active_cp = overlays.active_curve_preset if overlays else ""

        op_none = layout.operator(
            "biomass.select_curve_preset",
            text="None (Default)",
            icon='CHECKBOX_HLT' if active_cp == "" else 'CHECKBOX_DEHLT'
        )
        op_none.preset_name = ""

        presets = load_curve_presets()
        if presets:
            layout.separator()
            for p_name in presets.keys():
                op = layout.operator(
                    "biomass.select_curve_preset",
                    text=p_name,
                    icon='CHECKBOX_HLT' if active_cp == p_name else 'CHECKBOX_DEHLT'
                )
                op.preset_name = p_name

        layout.separator()
        layout.operator("biomass.save_curve_preset", text="Save Current as Preset...", icon='ADD')
        if active_cp:
            layout.operator("biomass.delete_curve_preset", text=f"Delete '{active_cp}'", icon='TRASH')

# 2. Вкладка: Сегменты
class BIOMASS_PT_segments_panel(bpy.types.Panel):
    bl_label = "Segments"
    bl_idname = "BIOMASS_PT_segments_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BioMass"
    bl_order = 30

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            return
        settings = obj.biomass_settings

        overlays = getattr(context.window_manager, "biomass_overlays", None)
        active_p = overlays.active_segment_preset if overlays else ""
        pick_text = f"Pick Segment ({active_p})" if active_p else "Pick Segment"

        row = layout.row(align=True)
        row.operator("biomass.pick_segment", text=pick_text, icon='EYEDROPPER')
        row.menu("BIOMASS_MT_segment_presets_menu", text="", icon='PRESET')

        if len(settings.segments) > 0:
            layout.separator(factor=0.5)
            hdr_row = layout.row(align=True)
            split = hdr_row.split(factor=0.28)
            split.label(text="Name")
            split2 = split.split(factor=0.38)
            split2.label(text="Density (kg/m³)")
            split3 = split2.split(factor=0.5)
            split3.label(text="Volume")
            split3.label(text="Mass")

            layout.template_list(
                "BIOMASS_UL_segment_list", "",
                settings, "segments",
                settings, "active_segment_index",
                rows=1,
                sort_lock=True
            )
            row = layout.row(align=True)
            row.operator("biomass.remove_segment_item", text="Delete", icon='REMOVE')
            row.operator("biomass.clear_all_segments", text="Delete All", icon='TRASH')

# 2.5. Вкладка: Виртуальные кривые (Длины)
class BIOMASS_PT_curves_panel(bpy.types.Panel):
    bl_label = "Virtual Curves"
    bl_idname = "BIOMASS_PT_curves_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BioMass"
    bl_order = 10

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            return
        settings = obj.biomass_settings

        overlays = getattr(context.window_manager, "biomass_overlays", None)
        active_cp = overlays.active_curve_preset if overlays else ""
        add_text = f"Add Curve ({active_cp})" if active_cp else "Add Curve"

        row_add = layout.row(align=True)
        op = row_add.operator("biomass.draw_curve", text=add_text, icon='ADD')
        op.mode = 'ADD'
        row_add.menu("BIOMASS_MT_curve_presets_menu", text="", icon='PRESET')
        row = layout.row(align=True)
        row.prop(settings, "snap_center", toggle=True)
        row.prop(settings, "snap_volume", toggle=True)
        row.prop(settings, "snap_surface", toggle=True)

        if len(settings.curves) > 0:
            layout.separator(factor=0.5)
            layout.template_list(
                "BIOMASS_UL_curve_list", "",
                settings, "curves",
                settings, "active_curve_index",
                rows=1,
                sort_lock=True
            )
            row = layout.row(align=True)
            op_edit = row.operator(
                "biomass.draw_curve",
                text="Edit",
                icon='GREASEPENCIL',
                depress=BIOMASS_OT_draw_curve._is_running
            )
            op_edit.mode = 'EDIT'
            row.operator("biomass.remove_curve_item", text="Delete", icon='REMOVE')
            row.operator("biomass.clear_all_curves", text="Delete All", icon='TRASH')

# 3. Вкладка: Результаты расчетов
class BIOMASS_PT_results_panel(bpy.types.Panel):
    bl_label = "Calculation & Results"
    bl_idname = "BIOMASS_PT_results_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BioMass"
    bl_order = 40

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            return
        settings = obj.biomass_settings

        layout.operator("biomass.calculate_mass", text="Calculate", icon='PLAY')

        layout.separator(factor=0.3)
        layout.label(text=obj.name)

        col = layout.column(align=True)
        col.separator(factor=0.5)

        shown_curves = [c for c in settings.curves if c.show_in_results]
        if len(shown_curves) > 0:
            for c in shown_curves:
                col.label(text=f"Length ({c.name}): {format_length(c.length)}")
            col.separator()

        col.label(text=f"Total Volume: {format_volume(settings.total_volume)}")
        
        avg_density = settings.average_density if settings.total_volume > 1e-12 else 0.0
        col.label(text=f"Average Density: {avg_density:.1f} kg/m³")
        
        col.label(text=f"Total Mass: {format_mass(settings.total_mass)}")
        
        col.separator()
        col.label(text=f"Mesh Uncut Volume: {format_volume(settings.uncut_volume)}")

        err_diff = settings.volume_error_diff
        err_pct = settings.volume_error_pct
        col.label(text=f"Convergence Error: {format_volume(err_diff)} ({err_pct:.3f}%)")

        if not settings.is_manifold:
            layout.label(text="Warning: Model is non-manifold!", icon='ERROR')

# 4. Вкладка: Оверлеи
class BIOMASS_PT_overlays_panel(bpy.types.Panel):
    bl_label = "Viewport Overlays"
    bl_idname = "BIOMASS_PT_overlays_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BioMass"
    bl_order = 50
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        overlays = getattr(context.window_manager, "biomass_overlays", None)
        if not overlays:
            return

        layout.prop(overlays, "show_overlays")
        if overlays.show_overlays:
            grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, even_rows=True)
            grid.prop(overlays, "show_curves")
            grid.prop(overlays, "show_membranes")
            grid.prop(overlays, "show_active_highlight")
            grid.prop(overlays, "show_center_of_mass")
            grid.prop(overlays, "show_inertia")
            grid.prop(overlays, "show_support")

CLASSES = (
    BIOMASS_UL_boundary_list,
    BIOMASS_UL_segment_list,
    BIOMASS_UL_curve_list,
    BIOMASS_MT_segment_presets_menu,
    BIOMASS_MT_curve_presets_menu,
    BIOMASS_PT_curves_panel,
    BIOMASS_PT_boundaries_panel,
    BIOMASS_PT_segments_panel,
    BIOMASS_PT_results_panel,
    BIOMASS_PT_overlays_panel,
)