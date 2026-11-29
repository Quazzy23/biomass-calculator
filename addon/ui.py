import bpy

class BIOMASS_UL_boundary_list(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            row.label(text="", icon='EDGESEL')
            row.prop(item, "name", text="", emboss=False)

class BIOMASS_UL_segment_list(bpy.types.UIList):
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

class BIOMASS_PT_main_panel(bpy.types.Panel):
    bl_label = "BioMass Calculator"
    bl_idname = "BIOMASS_PT_main_panel"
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

        # Блок: Границы
        box = layout.box()
        box.label(text="Virtual Boundaries", icon='EDGESEL')
        if context.mode == 'EDIT_MESH':
            row = box.row(align=True)
            row.operator("biomass.add_boundary", text="Add Boundary", icon='ADD')
        else:
            box.label(text="Switch to Edit Mode to add boundaries")

        if len(settings.boundaries) > 0:
            box.template_list(
                "BIOMASS_UL_boundary_list", "",
                settings, "boundaries",
                settings, "active_boundary_index",
                rows=3
            )
            # Кнопка симметрии
            row = box.row(align=True)
            row.operator("biomass.symmetrize_boundary", text="Symmetrize", icon='MOD_MIRROR')
            
            # Кнопки удаления
            row = box.row(align=True)
            row.operator("biomass.remove_boundary_item", text="Delete", icon='REMOVE')
            row.operator("biomass.clear_all_boundaries", text="Delete All", icon='TRASH')

        # Блок: Сегменты
        box = layout.box()
        box.label(text="Segments", icon='MESH_DATA')

        row = box.row(align=True)
        row.operator("biomass.pick_segment", text="Pick Segment", icon='EYEDROPPER')

        if len(settings.segments) > 0:
            box.separator(factor=0.5)
            hdr_row = box.row(align=True)
            split = hdr_row.split(factor=0.28)
            split.label(text="Name")
            split2 = split.split(factor=0.38)
            split2.label(text="Density (kg/m³)")
            split3 = split2.split(factor=0.5)
            split3.label(text="Volume (m³)")
            split3.label(text="Mass (kg)")

            box.template_list(
                "BIOMASS_UL_segment_list", "",
                settings, "segments",
                settings, "active_segment_index",
                rows=4
            )
            row = box.row(align=True)
            row.operator("biomass.remove_segment_item", text="Delete", icon='REMOVE')
            row.operator("biomass.clear_all_segments", text="Delete All", icon='TRASH')

        # Блок: Результаты
        box = layout.box()
        box.label(text="Calculation & Results", icon='FILE_TICK')
        box.operator("biomass.calculate_mass", text="Calculate Mass", icon='PLAY')

        col = box.column(align=True)
        col.label(text=f"Total Volume: {settings.total_volume:.4f} m³")
        col.label(text=f"Total Mass: {settings.total_mass:.1f} kg")
        col.separator()
        col.label(text=f"Mesh Uncut Volume: {settings.uncut_volume:.4f} m³")

        err_diff = settings.volume_error_diff
        err_pct = settings.volume_error_pct
        col.label(text=f"Convergence Error: {err_diff:.5f} m³ ({err_pct:.3f}%)")

        if not settings.is_manifold:
            box.label(text="Warning: Model is non-manifold!", icon='ERROR')

        # Блок: Оверлеи
        box = layout.box()
        box.prop(settings, "show_overlays")
        if settings.show_overlays:
            row = box.row(align=True)
            row.prop(settings, "show_membranes")
            row.prop(settings, "show_active_highlight")

CLASSES = (
    BIOMASS_UL_boundary_list,
    BIOMASS_UL_segment_list,
    BIOMASS_PT_main_panel,
)