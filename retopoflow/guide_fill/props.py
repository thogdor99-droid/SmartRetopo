import bpy
from bpy.props import (BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, PointerProperty)


class SMARTRETOPO_Settings(bpy.types.PropertyGroup):
    target: PointerProperty(name="Surface Target", type=bpy.types.Object,
                            poll=lambda self, obj: obj.type == 'MESH')
    show_options: BoolProperty(name="Guide Settings", default=False)
    fill_project: BoolProperty(name="Project Fill to Target", default=True)
    columns: IntProperty(name="Columns (U)", default=4, min=1, max=96)
    rows: IntProperty(name="Rows (V)", default=2, min=1, max=96)
    surface_offset: FloatProperty(name="Surface Offset", subtype='DISTANCE', unit='LENGTH',
                                  precision=4, default=0.001)
    symmetry: EnumProperty(name="Symmetry", items=[
        ('NONE', "Off", "Disable symmetry"), ('X', "X", "Mirror on target local X"),
        ('Y', "Y", "Mirror on target local Y"), ('Z', "Z", "Mirror on target local Z")])
    grab_radius: IntProperty(name="Grab Radius", default=14, min=4, max=100, subtype='PIXEL')
    border_snap: IntProperty(name="Border Snap", default=16, min=0, max=100, subtype='PIXEL')
    relax_strength: FloatProperty(name="Relax Strength", default=0.5, min=0, max=1, subtype='FACTOR')
    relax_border: BoolProperty(name="Relax Border", default=False)
    opacity: FloatProperty(name="Face Opacity", default=0.22, min=0, max=1, subtype='FACTOR')
    color: FloatVectorProperty(name="Preview Color", subtype='COLOR', size=3, min=0, max=1,
                               default=(0.15, 0.78, 1.0))


def target_field(scene):
    if hasattr(scene, "smart_fill_target"):
        return scene, "smart_fill_target"
    return scene.smartretopo_guides, "target"


def surface_target(scene):
    owner, prop = target_field(scene)
    return getattr(owner, prop)
