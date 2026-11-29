import bpy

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
        # Инициализируем нераспределенные полигоны значением -1
        for item in attr.data:
            item.value = -1

def tag_all_viewports_redraw(self=None, context=None):
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()