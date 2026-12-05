import bpy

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
            if item.volume > 0.00001:
                c3.label(text=f"{item.volume:.3f}")
            else:
                c3.label(text="")
                
            c4 = split3.row(align=True)
            if item.mass > 0.0001:
                c4.label(text=f"{item.mass:.1f}")
            else:
                c4.label(text="")

# 1. Вкладка: Виртуальные границы
class BIOMASS_PT_boundaries_panel(bpy.types.Panel):
    bl_label = "Virtual Boundaries"
    bl_idname = "BIOMASS_PT_boundaries_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BioMass"

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            layout.label(text="Select a mesh object", icon='INFO')
            return
        settings = obj.biomass_settings

        if context.mode == 'EDIT_MESH':
            layout.operator("biomass.add_boundary", text="Add Boundary", icon='ADD')
        else:
            layout.label(text="Switch to Edit Mode to add boundaries")

        if len(settings.boundaries) > 0:
            layout.separator(factor=0.5)
            layout.template_list(
                "BIOMASS_UL_boundary_list", "",
                settings, "boundaries",
                settings, "active_boundary_index",
                rows=3,
                sort_lock=True
            )
            row = layout.row(align=True)
            row.operator("biomass.symmetrize_boundary", text="Symmetrize", icon='MOD_MIRROR')
            row.operator("biomass.remove_boundary_item", text="Delete", icon='REMOVE')
            row.operator("biomass.clear_all_boundaries", text="Delete All", icon='TRASH')

# 2. Вкладка: Сегменты
class BIOMASS_PT_segments_panel(bpy.types.Panel):
    bl_label = "Segments"
    bl_idname = "BIOMASS_PT_segments_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BioMass"

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            return
        settings = obj.biomass_settings

        layout.operator("biomass.pick_segment", text="Pick Segment", icon='EYEDROPPER')

        if len(settings.segments) > 0:
            layout.separator(factor=0.5)
            hdr_row = layout.row(align=True)
            split = hdr_row.split(factor=0.28)
            split.label(text="Name")
            split2 = split.split(factor=0.38)
            split2.label(text="Density (kg/m³)")
            split3 = split2.split(factor=0.5)
            split3.label(text="Volume (m³)")
            split3.label(text="Mass (kg)")

            layout.template_list(
                "BIOMASS_UL_segment_list", "",
                settings, "segments",
                settings, "active_segment_index",
                rows=4,
                sort_lock=True
            )
            row = layout.row(align=True)
            row.operator("biomass.remove_segment_item", text="Delete", icon='REMOVE')
            row.operator("biomass.clear_all_segments", text="Delete All", icon='TRASH')

# 2.5. Вкладка: Длина позвоночника
class BIOMASS_PT_spine_panel(bpy.types.Panel):
    bl_label = "Spine Length"
    bl_idname = "BIOMASS_PT_spine_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BioMass"

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            return
        settings = obj.biomass_settings

        layout.operator("biomass.draw_spine", text="Draw Spine", icon='CURVE_DATA')

        if len(settings.spine_items) > 0:
            layout.separator(factor=0.5)
            is_active = (settings.active_spine_index == 0)
            box = layout.box()
            row = box.row(align=True)
            row.operator(
                "biomass.draw_spine",
                text=settings.spine_items[0].name,
                icon='CURVE_DATA',
                emboss=is_active,
                depress=is_active
            )
            row = layout.row(align=True)
            row.operator("biomass.remove_spine_point", text="Delete", icon='REMOVE')
            row.operator("biomass.clear_spine", text="Delete All", icon='TRASH')

# 3. Вкладка: Результаты расчетов
class BIOMASS_PT_results_panel(bpy.types.Panel):
    bl_label = "Calculation & Results"
    bl_idname = "BIOMASS_PT_results_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BioMass"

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
        col.label(text=f"Spine Length: {settings.spine_length:.2f} cm")
        col.label(text=f"Total Volume: {settings.total_volume:.4f} m³")
        
        avg_density = (settings.total_mass / settings.total_volume) if settings.total_volume > 1e-8 else 0.0
        col.label(text=f"Average Density: {avg_density:.1f} kg/m³")
        
        col.label(text=f"Total Mass: {settings.total_mass:.1f} kg")
        
        col.separator()
        col.label(text=f"Mesh Uncut Volume: {settings.uncut_volume:.4f} m³")

        err_diff = settings.volume_error_diff
        err_pct = settings.volume_error_pct
        col.label(text=f"Convergence Error: {err_diff:.5f} m³ ({err_pct:.3f}%)")

        if not settings.is_manifold:
            layout.label(text="Warning: Model is non-manifold!", icon='ERROR')

# 4. Вкладка: Оверлеи
class BIOMASS_PT_overlays_panel(bpy.types.Panel):
    bl_label = "Viewport Overlays"
    bl_idname = "BIOMASS_PT_overlays_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "BioMass"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            return
        settings = obj.biomass_settings

        layout.prop(settings, "show_overlays")
        if settings.show_overlays:
            row = layout.row(align=True)
            row.prop(settings, "show_spine")
            row.prop(settings, "show_membranes")
            row.prop(settings, "show_active_highlight")

CLASSES = (
    BIOMASS_UL_boundary_list,
    BIOMASS_UL_segment_list,
    BIOMASS_PT_boundaries_panel,
    BIOMASS_PT_segments_panel,
    BIOMASS_PT_spine_panel,
    BIOMASS_PT_results_panel,
    BIOMASS_PT_overlays_panel,
)