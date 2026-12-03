import bpy, os
from bpy.types import Menu
from bpy.utils import previews




class RFMenu_MT_ToolPie(Menu):
    bl_idname = 'RF_MT_Tools'
    bl_label = 'SmartRetopo Tools Pie Menu'

    @classmethod
    def poll(cls, context):
        if context.mode != 'EDIT_MESH':
            return False
        from ..preferences import RF_Prefs
        prefs = RF_Prefs.get_prefs(context)
        if prefs.pie_tool_context == 'ANY_TOOL':
            return True
        if prefs.pie_tool_context == 'RF_TOOL':
            tool = context.workspace.tools.from_space_view3d_mode('EDIT_MESH', create=False)
            return tool is not None and tool.idname.split('.')[0] == 'retopoflow'
        return False

    def draw(self, context):
        tool = context.workspace.tools.from_space_view3d_mode('EDIT_MESH', create=False)
        layout = self.layout
        pie = layout.menu_pie()

        # West
        pie.operator(
            'retopoflow.switch_to_polystrips',
            text='PolyStrips',
            icon_value=RF_icons['POLYSTRIPS'].icon_id,
            depress=tool is not None and tool.idname == 'retopoflow.polystrips'
        )

        # East
        pie.operator(
            'retopoflow.switch_to_tweak',
            text='Tweak',
            icon_value=RF_icons['TWEAK'].icon_id,
            depress=tool is not None and tool.idname == 'retopoflow.tweak'
        )

        # South
        pie.separator()

        # North
        pie.operator(
            'retopoflow.switch_to_contours',
            text='Contours',
            icon_value=RF_icons['CONTOURS'].icon_id,
            depress=tool is not None and tool.idname == 'retopoflow.contours'
        )

        # Northwest
        pie.operator(
            'retopoflow.switch_to_strokes',
            text='Strokes',
            icon_value=RF_icons['STROKES'].icon_id,
            depress=tool is not None and tool.idname == 'retopoflow.strokes'
        )

        # Northeast
        pie.separator()

        # Southwest
        pie.operator(
            'retopoflow.switch_to_polypen',
            text='PolyPen',
            icon_value=RF_icons['POLYPEN'].icon_id,
            depress=tool is not None and tool.idname == 'retopoflow.polypen'
        )

        # Southeast
        pie.operator(
            'retopoflow.switch_to_relax',
            text='Relax',
            icon_value=RF_icons['RELAX'].icon_id,
            depress=tool is not None and tool.idname == 'retopoflow.relax'
        )


keymaps = []
RF_icons = None


def register():
    bpy.utils.register_class(RFMenu_MT_ToolPie)

    wm = bpy.context.window_manager
    keyconfigs = wm.keyconfigs.addon
    if keyconfigs:
        keymap = keyconfigs.keymaps.new(name='3D View', space_type='VIEW_3D')
        keymap_item = keymap.keymap_items.new('wm.call_menu_pie', 'W', 'PRESS', ctrl=False, shift=False, alt=False)
        keymap_item.properties.name =  RFMenu_MT_ToolPie.bl_idname
        keymaps.append((keymap, keymap_item))

    global RF_icons
    RF_icons = previews.new()
    icons_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir, os.pardir, 'icons'))
    RF_icons.load('POLYPEN', os.path.join(icons_dir, 'polypen-icon.png'), 'IMAGE')
    RF_icons.load('POLYSTRIPS', os.path.join(icons_dir, 'polystrips-icon.png'), 'IMAGE')
    RF_icons.load('STROKES', os.path.join(icons_dir, 'strokes-icon.png'), 'IMAGE')
    RF_icons.load('CONTOURS', os.path.join(icons_dir, 'contours-icon.png'), 'IMAGE')
    RF_icons.load('TWEAK', os.path.join(icons_dir, 'tweak-icon.png'), 'IMAGE')
    RF_icons.load('RELAX', os.path.join(icons_dir, 'relax-icon.png'), 'IMAGE')

def unregister():
    bpy.utils.unregister_class(RFMenu_MT_ToolPie)

    for keymap, keymap_item in keymaps:
        keymap.keymap_items.remove(keymap_item)
    keymaps.clear()

    global RF_icons
    previews.remove(RF_icons)
