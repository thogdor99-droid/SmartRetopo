"""English SmartRetopo workflow panel for the 3D Viewport."""
import bpy

from ..common.icons import Icon
from ..preferences import RF_Prefs
from ..guide_fill.props import target_field


TOOL_GROUPS = (
    ("Build Faces", (("polypen", "PolyPen"), ("polystrips", "PolyStrips"))),
    ("Draw on Surface", (("strokes", "Strokes"), ("contours", "Contours"))),
    ("Refine Mesh", (("tweak", "Tweak"), ("relax", "Relax"))),
)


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
            else:
                box.label(text="Select an object or use the cursor.", icon='INFO')
            buttons = box.column(align=True)
            buttons.scale_y = 1.35
            buttons.operator('retopoflow.newtarget_active', text="Start from Active Object", icon='PIVOT_ACTIVE')
            buttons.operator('retopoflow.newtarget_cursor', text="Start at 3D Cursor", icon='PIVOT_CURSOR')
        elif context.mode == 'EDIT_MESH':
            layout.label(text=context.edit_object.name, icon='OUTLINER_DATA_MESH')
            tool = context.workspace.tools.from_space_view3d_mode('EDIT_MESH')
            active = tool.idname if tool else ''
            for title, tools in TOOL_GROUPS:
                group = layout.box()
                group.label(text=title)
                grid = group.grid_flow(columns=0, even_columns=True, even_rows=True, align=True)
                grid.scale_y = 1.35
                for name, label in tools:
                    tool_id = 'retopoflow.' + name
                    grid.operator(
                        'wm.tool_set_by_id', text=label, icon_value=Icon.load(name),
                        depress=active == tool_id,
                    ).name = tool_id
            settings = context.scene.smartretopo_guides
            guides = layout.box()
            guides.label(text="Draw Guides", icon='GREASEPENCIL')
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
            fill.label(text="Select one hole boundary.", icon='INFO')
            utilities = layout.column(align=True)
            utilities.label(text="Mesh Utilities", icon='MODIFIER')
            utilities.popover(panel='RF_PT_Mirror', text="Symmetry", icon='MOD_MIRROR')
            utilities.popover(panel='RF_PT_MeshCleanup', text="Clean Up Mesh", icon='MESH_DATA')
        else:
            layout.label(text="Switch to Object Mode to start.", icon='INFO')

        footer = layout.row(align=True)
        footer.popover(panel='RF_PT_General', text="Settings", icon='PREFERENCES')
        footer.popover(panel='RF_PT_Help', text="Help", icon='QUESTION')


def apply_category(prefs, context):
    panel = SMARTRETOPO_PT_workflow
    if panel.is_registered:
        bpy.utils.unregister_class(panel)
    panel.bl_category = prefs.sidebar_category.strip() or "SmartRetopo"
    bpy.utils.register_class(panel)
