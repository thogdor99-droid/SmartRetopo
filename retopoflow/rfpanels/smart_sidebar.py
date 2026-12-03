"""English SmartRetopo workflow panel for the 3D Viewport."""
import bpy

from ..common.icons import Icon
from ..preferences import RF_Prefs
from ..guide_fill.props import target_field
from .mirror_panel import draw_mirror_popover


TOOL_GROUPS = (
    ("Build Faces", (("polypen", "PolyPen"), ("polystrips", "PolyStrips"))),
    ("Draw on Surface", (("strokes", "Strokes"), ("contours", "Contours"))),
    ("Refine Mesh", (("tweak", "Tweak"), ("relax", "Relax"))),
)
TOOLS = {'retopoflow.' + name: (name, label) for _, tools in TOOL_GROUPS for name, label in tools}


class SMARTRETOPO_MT_tools(bpy.types.Menu):
    bl_label = "Retopology Tool"

    def draw(self, context):
        layout = self.layout
        tool = context.workspace.tools.from_space_view3d_mode('EDIT_MESH')
        layout.operator_context = 'INVOKE_REGION_WIN'
        for index, (title, tools) in enumerate(TOOL_GROUPS):
            if index:
                layout.separator()
            layout.label(text=title)
            for name, label in tools:
                tool_id = 'retopoflow.' + name
                if tool and tool.idname == tool_id:
                    layout.operator('wm.tool_set_by_id', text=label, icon='CHECKMARK').name = tool_id
                else:
                    layout.operator('wm.tool_set_by_id', text=label, icon_value=Icon.load(name)).name = tool_id


def draw_tool_selector(context, layout):
    from ..rfcore import RFTools

    tool = context.workspace.tools.from_space_view3d_mode('EDIT_MESH')
    if not tool or tool.idname not in TOOLS:
        layout.menu('SMARTRETOPO_MT_tools', text="Choose Retopology Tool", icon='TOOL_SETTINGS')
        return

    name, label = TOOLS[tool.idname]
    layout.menu('SMARTRETOPO_MT_tools', text=label, icon_value=Icon.load(name))
    header, options = layout.panel(idname=f'smartretopo_{name}_options', default_closed=False)
    header.label(text=f"{label} Options")
    if options:
        RFTools[tool.idname].draw_sidebar_settings(context, options, tool)


class SMARTRETOPO_PT_workflow(bpy.types.Panel):
    bl_label = "SmartRetopo"
    bl_category = "SmartRetopo"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'

    @classmethod
    def poll(cls, context):
        return RF_Prefs.get_prefs(context).sidebar_visible

    def draw_header(self, context):
        self.layout.label(text="", icon_value=Icon.load("patches"))

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'INVOKE_REGION_WIN'
        if context.mode in {'OBJECT', 'EDIT_MESH'}:
            owner, prop = target_field(context.scene)
            layout.prop(owner, prop, text="Surface Target")
        if context.mode == 'OBJECT':
            box = layout.box().column()
            box.label(text="New Retopology Mesh", icon='OUTLINER_OB_MESH')
            if context.active_object:
                box.label(text=context.active_object.name, icon='OBJECT_DATA')
            buttons = box.column(align=True)
            buttons.scale_y = 1.35
            buttons.operator('retopoflow.newtarget_active', text="Start from Active Object", icon='PIVOT_ACTIVE')
            buttons.operator('retopoflow.newtarget_cursor', text="Start at 3D Cursor", icon='PIVOT_CURSOR')
        elif context.mode == 'EDIT_MESH':
            layout.label(text=context.edit_object.name, icon='OUTLINER_DATA_MESH')
            draw_tool_selector(context, layout)
            settings = context.scene.smartretopo_guides
            header, guides = layout.panel(idname='smartretopo_guides', default_closed=False)
            header.label(text="Draw Guides", icon='GREASEPENCIL')
            if guides:
                col = guides.column(align=True)
                col.operator('mesh.smartretopo_guides_draw_guides', text="Click Corners", icon='MESH_GRID')
                col.operator('mesh.smartretopo_guides_draw_guides', text="Freehand Outline", icon='GREASEPENCIL').freehand = True
                header, options = guides.panel_prop(settings, 'show_options')
                header.label(text="Guide Settings")
                if options:
                    for option in ('columns', 'rows', 'surface_offset', 'symmetry', 'grab_radius',
                                   'border_snap', 'relax_strength', 'relax_border', 'opacity', 'color'):
                        options.prop(settings, option)
            fill = layout.box()
            fill.operator('mesh.smartretopo_guides_smart_fill', text="Smart Fill", icon='FACESEL')
            if getattr(owner, prop):
                fill.prop(settings, 'fill_project')
            header, utilities = layout.panel(idname='smartretopo_utilities', default_closed=True)
            header.label(text="Mesh Utilities", icon='MODIFIER')
            if utilities:
                draw_mirror_popover(context, utilities, text="Symmetry")
                row = utilities.row(align=True)
                row.popover(panel='RF_PT_MeshCleanup', text="Clean Up Mesh", icon='MESH_DATA')
                row.operator('retopoflow.meshcleanup', text='', icon='PLAY').affect_all = False
                if RF_Prefs.get_prefs(context).expand_offset:
                    utilities.prop(context.scene.retopoflow, 'retopo_offset', text="Overlay Offset")

        layout.popover(panel='RF_PT_General', text="Settings", icon='PREFERENCES')


def apply_category(prefs, context):
    panel = SMARTRETOPO_PT_workflow
    if panel.is_registered:
        bpy.utils.unregister_class(panel)
    panel.bl_category = prefs.sidebar_category.strip() or "SmartRetopo"
    bpy.utils.register_class(panel)


def register(prefs, context):
    bpy.utils.register_class(SMARTRETOPO_MT_tools)
    apply_category(prefs, context)


def unregister():
    for cls in (SMARTRETOPO_PT_workflow, SMARTRETOPO_MT_tools):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)
