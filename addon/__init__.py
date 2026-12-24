bl_info = {
    "name": "BioMass Calculator",
    "author": "Quazzy Inc",
    "version": (1, 4, 1),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > BioMass Tab",
    "description": "Non-destructive volume and mass calculation of 3D models segmented by virtual edge boundaries.",
    "category": "3D View",
}

import bpy
import importlib

from . import utils
from . import properties
from . import operators
from . import draw_overlay
from . import modal_picker
from . import ui

if "bpy" in locals():
    importlib.reload(utils)
    importlib.reload(properties)
    importlib.reload(operators)
    importlib.reload(draw_overlay)
    importlib.reload(modal_picker)
    importlib.reload(ui)

MODULES = (
    properties,
    operators,
    modal_picker,
    ui,
)

def register():
    for mod in MODULES:
        for cls in mod.CLASSES:
            bpy.utils.register_class(cls)

    bpy.types.Object.biomass_settings = bpy.props.PointerProperty(
        type=properties.BiomassObjectSettings
    )
    bpy.types.WindowManager.biomass_overlays = bpy.props.PointerProperty(
        type=properties.BiomassOverlaySettings
    )

    draw_overlay.register_draw_handler()
    utils.register_mode_listener()
    if utils.on_depsgraph_update_deselect not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(utils.on_depsgraph_update_deselect)
    if utils.on_load_post_sync not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(utils.on_load_post_sync)
    bpy.app.timers.register(utils.apply_saved_overlay_settings, first_interval=0.05)

def unregister():
    utils.unregister_mode_listener()
    if utils.on_load_post_sync in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(utils.on_load_post_sync)
    if utils.on_depsgraph_update_deselect in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(utils.on_depsgraph_update_deselect)
    draw_overlay.unregister_draw_handler()

    if hasattr(bpy.types.Object, "biomass_settings"):
        del bpy.types.Object.biomass_settings
    if hasattr(bpy.types.WindowManager, "biomass_overlays"):
        del bpy.types.WindowManager.biomass_overlays

    for mod in reversed(MODULES):
        for cls in reversed(mod.CLASSES):
            bpy.utils.unregister_class(cls)

if __name__ == "__main__":
    register()