from functools import partial
from pathlib import Path

import bpy
from bpy.props import BoolProperty, PointerProperty, StringProperty

from .core import raycast
from .ops.draw_guides import SMARTRETOPO_OT_draw_guides, cleanup_all, mesh_changed
from .ops.smart_fill import SMARTRETOPO_OT_smart_fill, cleanup_all as cleanup_smart_fill
from .props import SMARTRETOPO_Settings
ROOT_PACKAGE = __package__.split('.retopoflow.')[0]


def installed_repository(context):
    namespace, _, package = ROOT_PACKAGE.rpartition(".")
    if not namespace.startswith("bl_ext."):
        return None
    module = namespace.removeprefix("bl_ext.")
    return next((repo for repo in context.preferences.extensions.repos
                 if repo.module == module and repo.source != 'SYSTEM'
                 and (Path(repo.directory)/package).resolve() == Path(__file__).resolve().parents[2]), None)


def uninstall_native(directory, package):
    bpy.ops.extensions.package_uninstall('EXEC_DEFAULT', repo_directory=directory, pkg_id=package)


class SMARTRETOPO_OT_uninstall(bpy.types.Operator):
    bl_idname = "preferences.smartretopo_uninstall"
    bl_label = "Uninstall SmartRetopo"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title="Uninstall SmartRetopo?", confirm_text="Uninstall", icon='WARNING')

    def execute(self, context):
        repo = installed_repository(context)
        if repo is None:
            self.report({'WARNING'}, "SmartRetopo is not installed in a writable extension repository")
            return {'CANCELLED'}
        # Let this operator return before Blender unregisters its class.
        bpy.app.timers.register(partial(uninstall_native, repo.directory, ROOT_PACKAGE.split(".")[-1]))
        return {'FINISHED'}


_classes = (SMARTRETOPO_OT_uninstall, SMARTRETOPO_Settings,
            SMARTRETOPO_OT_draw_guides, SMARTRETOPO_OT_smart_fill)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.smartretopo_guides = PointerProperty(type=SMARTRETOPO_Settings)
    bpy.app.handlers.depsgraph_update_post.append(raycast.invalidate)
    bpy.app.handlers.depsgraph_update_post.append(mesh_changed)
    bpy.app.handlers.load_pre.append(raycast.clear_cache)
    bpy.app.handlers.load_pre.append(cleanup_all)
    bpy.app.handlers.load_pre.append(cleanup_smart_fill)


def unregister():
    cleanup_smart_fill()
    cleanup_all()
    bpy.app.handlers.load_pre.remove(cleanup_smart_fill)
    bpy.app.handlers.load_pre.remove(cleanup_all)
    bpy.app.handlers.depsgraph_update_post.remove(mesh_changed)
    bpy.app.handlers.load_pre.remove(raycast.clear_cache)
    bpy.app.handlers.depsgraph_update_post.remove(raycast.invalidate)
    raycast.clear_cache()
    del bpy.types.Scene.smartretopo_guides
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
