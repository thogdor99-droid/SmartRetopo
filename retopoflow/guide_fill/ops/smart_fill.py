import time

import blf
import bmesh
import bpy
from bpy.app.handlers import persistent

from ..core.fill import apply_patch, boundary, choose_grid, concave_patch, normal, patch, stepped_grid, valid
from ..core.raycast import get_surface
from ..props import surface_target
from ..ui.overlay import Overlay
from .grid_drag import GridDrag


MODES = ('GRID', 'INSET', 'FAN')
NAMES = ('Grid', 'Inset Grid', 'Fan Pole')
_active = {}


@persistent
def cleanup_all(*_):
    for op in tuple(_active.values()):
        op.cleanup()


class SMARTRETOPO_OT_smart_fill(bpy.types.Operator):
    bl_idname = "mesh.smartretopo_guides_smart_fill"
    bl_label = "Smart Fill"
    bl_description = "Preview quad layouts on one selected boundary loop"
    bl_options = {'UNDO', 'BLOCKING'}

    @classmethod
    def poll(cls, context):
        return bool(context.area and context.area.type == 'VIEW_3D'
                    and context.mode == 'EDIT_MESH' and context.edit_object
                    and context.window and context.window.as_pointer() not in _active)

    def setup(self, context):
        self.obj = context.edit_object
        bm = bmesh.from_edit_mesh(self.obj.data)
        bm.verts.index_update()
        ring = boundary(bm)
        self.indices = [v.index for v in ring]
        self.border = [v.co.copy() for v in ring]
        self.original_border = tuple(self.border)
        self.stepped = stepped_grid(ring) if len(ring) % 2 == 0 else None
        self.boundary_valence = [len(v.link_edges) for v in ring]
        self.matrix = self.obj.matrix_world.copy()
        self.inverse = self.matrix.inverted_safe()
        self.split = None
        if len(ring)%2:
            self.split = max(range(len(ring)), key=lambda i:
                (self.matrix.to_3x3() @ (ring[i].co-ring[(i+1)%len(ring)].co)).length_squared)
            a, b = self.border[self.split], self.border[(self.split+1)%len(ring)]
            self.border.insert(self.split+1, a.lerp(b, 0.5))
            self.boundary_valence.insert(self.split+1, 2)
        self.axis = normal(self.border)
        self.eps = max((v-self.border[0]).length_squared for v in self.border)*1e-12
        self.start, self.width = choose_grid(self.border, None)
        self.mode = self.rotation = 0
        self.manual_grid = self.is_stepped = False
        self.concave = None
        self.smooth = False
        settings = context.scene.smartretopo_guides
        self.strength = settings.relax_strength
        self.offset = settings.surface_offset
        self.surface = None
        target = surface_target(context.scene)
        if target and (target.mode != 'OBJECT' or target.data == self.obj.data):
            raise ValueError('Choose a separate Surface Target in Object Mode')
        if settings.fill_project and target:
            self.surface = get_surface(context, target)
        self.dirty = True
        self.overlay = None
        self.grid_drag = GridDrag()
        self.error = self.note = ""

    def project(self, co):
        loc, norm = self.surface.nearest(self.matrix @ co)
        return self.inverse @ (loc + self.offset*norm)

    def mesh_patch(self, temporary):
        bm = bmesh.from_edit_mesh(self.obj.data)
        bm.verts.ensure_lookup_table()
        try:
            ring = [bm.verts[i] for i in self.indices]
        except IndexError as exc:
            raise ValueError("The boundary changed. Restart Smart Fill") from exc
        if (any(v.co != co for v, co in zip(ring, self.original_border)) or
                any(not (edge := bm.edges.get((a, b))) or not edge.is_boundary
                    for a, b in zip(ring, ring[1:] + ring[:1]))):
            raise ValueError("The boundary changed. Restart Smart Fill")
        if temporary:
            bm = bm.copy()
            bm.verts.ensure_lookup_table()
            ring = [bm.verts[i] for i in self.indices]
        try:
            apply_patch(bm, ring, self.split, self.points, self.faces)
        finally:
            if temporary:
                bm.free()
        if not temporary:
            bmesh.update_edit_mesh(self.obj.data)

    def rebuild(self, draw):
        self.error = self.note = ""
        self.dirty = False
        self.last = time.monotonic()
        kind = MODES[self.mode]
        automatic = self.stepped and kind == 'GRID' and not self.rotation and not self.manual_grid
        for candidate in dict.fromkeys((('STEPPED' if automatic else kind), kind, 'CONCAVE', 'FAN')):
            try:
                if candidate in ('GRID', 'INSET') and self.width*(len(self.border)//2-self.width) > 65536:
                    raise ValueError("Grid exceeds interactive face budget")
                if candidate in ('STEPPED', 'CONCAVE'):
                    if candidate == 'CONCAVE' and self.concave is None:
                        self.concave = concave_patch(self.border, self.axis, self.eps)
                    self.points, self.faces = self.stepped if candidate == 'STEPPED' else self.concave
                    count = len(self.border)
                    if self.smooth:
                        neighbors = [set() for _ in self.points]
                        for face in self.faces:
                            for a, b in zip(face, face[1:] + face[:1]):
                                neighbors[a].add(b)
                                neighbors[b].add(a)
                        for _ in range(3):
                            p = self.points
                            self.points = p[:count] + [p[i].lerp(sum((p[j] for j in adj), p[i]*0)
                                / len(adj), self.strength) for i, adj in enumerate(neighbors[count:], count)]
                    if self.surface:
                        self.points = self.points[:count] + [self.project(p) for p in self.points[count:]]
                else:
                    self.points, self.faces = patch(
                        self.border, candidate, self.start+self.rotation, self.width,
                        self.strength if self.smooth else 0, self.project if self.surface else None)
                if not valid(self.points, self.faces, self.axis, self.eps):
                    raise ValueError("Folded or degenerate quads")
                self.mesh_patch(True)
                self.error = ""
                self.is_stepped = candidate == 'STEPPED'
                if candidate == 'CONCAVE':
                    self.note = f"Concave Grid   |   {len(self.faces)} quads"
                if candidate == 'FAN' and candidate != kind:
                    self.note = "Using Fan Pole fallback"
                break
            except ValueError as exc:
                self.error = str(exc)
        if draw:
            self.build_batches()

    def build_batches(self):
        if self.overlay is None:
            self.overlay = Overlay()
        self.overlay.batches.clear()
        add = self.overlay.add
        border = [self.matrix @ p for p in self.border]
        if not self.error:
            coords = [self.matrix @ p for p in self.points]
            edges = set()
            tris = []
            for a,b,c,d in self.faces:
                tris.extend(((a,b,c),(a,c,d)))
                edges.update(tuple(sorted(pair)) for pair in ((a,b),(b,c),(c,d),(d,a)))
            add('TRIS', coords, (0.95,0.65,0.12,0.18), tris)
            add('LINES', coords, (1,0.8,0.18,1), sorted(edges), size=2)
            valence = [0]*len(coords)
            for a,b in edges:
                valence[a] += 1
                valence[b] += 1
        add('LINE_STRIP', border + border[:1], (0.1,1,0.42,1), size=2)
        add('POINTS', border, (0.1,1,0.42,1), size=6)
        if not self.error:
            for i, degree in enumerate(self.boundary_valence):
                valence[i] += degree - 2
            add('POINTS', [coords[i] for i, degree in enumerate(valence)
                           if degree != 4], (1,0.22,0.65,1), size=6)
        if self.split is not None:
            i = self.split
            add('LINE_STRIP', [border[i],border[i+1],border[(i+2)%len(border)]],
                (1,0.32,0.05,1), size=2)
            add('POINTS', [border[i+1]], (1,0.32,0.05,1), size=6)

    def draw_mesh(self):
        if bpy.context.area == self.area and bpy.context.region == self.region:
            self.overlay.draw()

    def draw_text(self):
        if bpy.context.area != self.area or bpy.context.region != self.region:
            return
        offset_keys = "    − / = Offset" if self.surface else ""
        lines = [f"Smart Fill   {NAMES[self.mode]}   |   {self.width} columns × "
                 f"{len(self.border)//2-self.width} rows   |   "
                 f"{'Smooth' if self.smooth else 'Simple'}   Relax {self.strength:.1f}",
                 "Shift + Middle Drag: Columns    Shift + Alt + Middle Drag: Rows",
                 "← → Layout    ↑ ↓ Columns    R / Shift R Rotate    S Simple/Smooth",
                 f"[ ] Relax{offset_keys}    Enter Apply    Esc Cancel"]
        if self.is_stepped:
            lines[0] = f"Smart Fill   Stepped Grid   |   {len(self.faces)} quads   |   {'Smooth' if self.smooth else 'Simple'}"
        elif self.note.startswith("Concave Grid"):
            lines[0] = f"Smart Fill   {self.note}"
        if self.surface:
            lines.append(f"Surface offset {self.offset:.4f}")
        if self.split is not None:
            lines.append("Odd loop: orange edge will split; adjacent face gains one vertex")
        if self.dirty or self.error or (self.note and not self.note.startswith("Concave Grid")):
            lines.append("Updating preview…" if self.dirty else self.error or self.note)
        toolbar = next((r for r in self.area.regions if r.type == 'TOOLS'), None)
        left = max(24, toolbar.width + 8) if toolbar else 24
        blf.size(0, 15)
        for i, line in enumerate(reversed(lines)):
            blf.position(0, left, 48+i*22, 0)
            blf.color(0, 1, 0.85, 0.47, 1)
            blf.draw(0, line)

    def invoke(self, context, event):
        try:
            self.setup(context)
            self.rebuild(True)
        except (ValueError, RuntimeError) as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.area = context.area
        self.region = next(r for r in self.area.regions if r.type == 'WINDOW')
        self.window_id = context.window.as_pointer()
        self.wm = context.window_manager
        self.handlers = []
        self.timer = None
        _active[self.window_id] = self
        view = bpy.types.SpaceView3D
        try:
            self.handlers.append(view.draw_handler_add(self.draw_mesh, (), 'WINDOW', 'POST_VIEW'))
            self.handlers.append(view.draw_handler_add(self.draw_text, (), 'WINDOW', 'POST_PIXEL'))
            self.timer = self.wm.event_timer_add(0.08, window=context.window)
            self.wm.modal_handler_add(self)
        except RuntimeError as exc:
            self.cleanup()
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def execute(self, context):
        try:
            self.setup(context)
            self.rebuild(False)
            if self.error:
                raise ValueError(self.error)
            self.mesh_patch(False)
        except (ValueError, RuntimeError) as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}

    def cleanup(self):
        if _active.pop(self.window_id, None) is None:
            return
        for handle in self.handlers:
            bpy.types.SpaceView3D.draw_handler_remove(handle, 'WINDOW')
        if self.timer:
            self.wm.event_timer_remove(self.timer)
            self.timer = None
        self.handlers.clear()
        self.overlay = None
        try:
            self.area.tag_redraw()
        except ReferenceError:
            pass

    def cancel(self, context):
        self.cleanup()

    def resize_grid(self, axis, steps):
        if not steps:
            return
        width = self.width + (steps if axis == 'COLUMNS' else -steps)
        width = min(len(self.border)//2-1, max(1, width))
        if width == self.width and self.manual_grid:
            return
        self.manual_grid = True
        self.width = width
        self.start, _ = choose_grid(self.border, self.width)
        if MODES[self.mode] == 'FAN':
            self.mode = MODES.index('GRID')
        self.dirty = True
        self.area.tag_redraw()

    def modal(self, context, event):
        if _active.get(self.window_id) is not self:
            return {'CANCELLED'}
        key = event.type
        if context.edit_object != self.obj or context.mode != 'EDIT_MESH':
            self.cancel(context)
            return {'CANCELLED'}
        if key == 'TIMER' and self.dirty and time.monotonic()-self.last >= 0.08:
            self.rebuild(True)
            self.area.tag_redraw()
        resize = self.grid_drag.handle(event, can_start=context.area == self.area)
        if resize is not None:
            self.resize_grid(*resize)
            return {'RUNNING_MODAL'}
        if key in {'MIDDLEMOUSE','WHEELUPMOUSE','WHEELDOWNMOUSE','TRACKPADPAN','TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        if event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        if key in {'ESC','RIGHTMOUSE'}:
            self.cancel(context)
            return {'CANCELLED'}
        if key in {'RET','NUMPAD_ENTER'}:
            if self.dirty:
                self.rebuild(True)
                self.area.tag_redraw()
            if not self.error:
                try:
                    self.mesh_patch(True)
                    self.mesh_patch(False)
                except (ValueError, RuntimeError) as exc:
                    self.report({'WARNING'}, str(exc))
                    self.cancel(context)
                    return {'CANCELLED'}
                self.cancel(context)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}
        elif key in {'LEFT_ARROW','RIGHT_ARROW'}:
            self.mode = (self.mode + (1 if key == 'RIGHT_ARROW' else -1))%3
        elif key in {'UP_ARROW','DOWN_ARROW'}:
            self.resize_grid('COLUMNS', 1 if key == 'UP_ARROW' else -1)
            return {'RUNNING_MODAL'}
        elif key == 'R':
            self.rotation += -1 if event.shift else 1
        elif key == 'S':
            self.smooth = not self.smooth
        elif key in {'LEFT_BRACKET','RIGHT_BRACKET'}:
            self.strength = min(1, max(0, self.strength +
                                    (0.1 if key == 'RIGHT_BRACKET' else -0.1)))
            self.smooth = True
        elif key in {'MINUS','EQUAL'} and self.surface:
            self.offset += 0.001 if key == 'EQUAL' else -0.001
        else:
            return {'RUNNING_MODAL'}
        self.dirty = True
        self.area.tag_redraw()
        return {'RUNNING_MODAL'}
