from math import ceil

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty
from bpy_extras.view3d_utils import location_3d_to_region_2d, region_2d_to_location_3d
from mathutils import Vector

from ..core import build, outline, patch, raycast, relax
from ..ui import overlay
from ..props import surface_target
from .grid_drag import GridDrag


_active = {}


@persistent
def cleanup_all(*_):
    for op in tuple(_active.values()):
        op.cleanup()


@persistent
def mesh_changed(scene, depsgraph):
    if _active:
        changed = {update.id.original.as_pointer() for update in depsgraph.updates
                   if update.is_updated_geometry or update.is_updated_transform}
        for op in _active.values():
            if changed & op.watched_ids:
                op.invalidated = True


class SMARTRETOPO_OT_draw_guides(bpy.types.Operator):
    bl_idname = "mesh.smartretopo_guides_draw_guides"
    bl_label = "Draw Guides"
    bl_description = "Draw a four-corner quad patch on the target surface"
    bl_options = {'UNDO', 'BLOCKING'}

    freehand: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})
    island_path: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        if properties.island_path:
            return "Draw four connected boundary strokes to create a quad island"
        if properties.freehand:
            return "Draw a closed outline to preview a quad patch"
        return cls.bl_description

    @classmethod
    def poll(cls, context):
        return bool(context.area and context.area.type == 'VIEW_3D'
                    and context.mode == 'EDIT_MESH' and context.edit_object
                    and context.window.as_pointer() not in _active)

    def invoke(self, context, event):
        self.settings = context.scene.smartretopo_guides
        self.scene = context.scene
        self.target = surface_target(context.scene)
        self.destination = context.edit_object
        if self.target and (self.target.mode != 'OBJECT' or self.target.data == self.destination.data):
            self.report({'WARNING'}, "Choose a separate Surface Target in Object Mode")
            return {'CANCELLED'}
        if self.destination and (not self.destination.is_editable or not self.destination.data.is_editable
                                 or self.destination.data.shape_keys
                                 or abs(self.destination.matrix_world.to_3x3().determinant()) < 1e-20):
            self.report({'WARNING'}, "Use an editable retopo mesh without shape keys")
            return {'CANCELLED'}
        try:
            self.surface = (raycast.get_surface(context, self.target) if self.target else raycast.CursorPlane(context))
            self.border = build.Border(self.destination)
            self.overlay = overlay.Overlay()
        except (ValueError, RuntimeError) as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.window_id = context.window.as_pointer()
        self.wm = context.window_manager
        self.area = context.area
        self.region = next(r for r in self.area.regions if r.type == 'WINDOW')
        self.view = self.area.spaces.active.region_3d
        self.watched_ids = {item.as_pointer() for obj in (self.target, self.destination)
                            if obj for item in (obj, obj.data)}
        self.invalidated = False
        self.corners = []
        self.guides = []
        self.drawn_guides = []
        self.stroke = []
        self.stroke_error = ""
        self.stroke_dirty = False
        self.points, self.faces, self.samples = [], [], []
        self.adaptive = False
        self.u, self.v = self.settings.columns, self.settings.rows
        self.weld, self.pinned = {}, set()
        self.message = ""
        self.drag = None
        self.grid_drag = GridDrag()
        self.pending = None
        self.dirty = True
        self.preferences = self.snapshot()
        cls = bpy.types.SpaceView3D
        self.handlers = [cls.draw_handler_add(fn, (), 'WINDOW', mode)
                         for fn, mode in ((self.draw_mesh, 'POST_VIEW'), (self.draw_text, 'POST_PIXEL'))]
        self.timer = self.wm.event_timer_add(0.05, window=context.window)
        _active[self.window_id] = self
        self.wm.modal_handler_add(self)
        self.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def snapshot(self):
        s = self.settings
        return (s.columns, s.rows, s.surface_offset, s.symmetry, s.relax_border)

    def cleanup(self):
        for handle in self.handlers:
            bpy.types.SpaceView3D.draw_handler_remove(handle, 'WINDOW')
        self.handlers.clear()
        if self.timer is not None:
            self.wm.event_timer_remove(self.timer)
            self.timer = None
        _active.pop(self.window_id, None)
        try:
            self.area.tag_redraw()
        except ReferenceError:
            pass

    def cancel(self, context):
        self.cleanup()

    def draw_mesh(self):
        if bpy.context.area == self.area and bpy.context.region == self.region:
            self.overlay.draw()

    def draw_text(self):
        if bpy.context.area == self.area and bpy.context.region == self.region:
            overlay.hud(self)

    def pick(self, mouse, positions, radius, depth=None):
        hits = []
        limit = self.snap_depth(mouse, depth, radius) if depth is not None else None
        for i, pos in positions:
            if limit is not None and (pos-depth).length > limit:
                continue
            xy = location_3d_to_region_2d(self.region, self.view, pos)
            if xy is not None and (xy-mouse).length <= radius:
                hits.append(((xy-mouse).length_squared, i))
        return min(hits)[1] if hits else None

    def snap_depth(self, mouse, point, radius):
        near = region_2d_to_location_3d(self.region, self.view, mouse + Vector((radius, 0)), point)
        return (near-point).length * 2 + abs(self.settings.surface_offset)

    def snapped_corner(self, mouse, hit):
        point, normal = hit
        anchor = None
        if self.settings.border_snap:
            anchor = self.pick(mouse, self.border.points.items(), self.settings.border_snap, point)
        if anchor is not None:
            point = self.border.points[anchor]
            _, normal = self.surface.nearest(point)
        elif self.settings.symmetry != 'NONE':
            axis = 'XYZ'.index(self.settings.symmetry)
            if (patch.on_plane(self.surface, point, axis)-point).length < self.snap_depth(mouse, point, 12):
                seam_point, seam_normal = patch.plane_sample(self.surface, point, axis)
                xy = location_3d_to_region_2d(self.region, self.view, seam_point)
                if xy is not None and (xy-mouse).length <= 12:
                    point, normal = seam_point, seam_normal
        return patch.Corner(point, normal, anchor)

    def place(self, mouse, index):
        hit = self.surface.mouse_hit(self.region, self.view, mouse)
        if hit is None:
            self.message = "Place the corner on the target surface"
            return
        self.message = ""
        corner = self.snapped_corner(mouse, hit)
        if index == len(self.corners):
            self.corners.append(corner)
        else:
            self.corners[index] = corner
        n = len(self.corners)
        total = 4 if n == 4 else n-1
        while len(self.guides) < total:
            self.guides.append([])
        for i in ((index-1) % 4, index):
            if i < total:
                self.update_guide(i)
        self.dirty = True

    def update_guide(self, i):
        start, end = self.corners[i], self.corners[(i+1) % 4]
        if not self.drawn_guides:
            self.guides[i] = patch.trace(self.surface, self.region, self.view, start, end)
            return
        original = self.drawn_guides[i]
        first = start.position-original[0]
        last = end.position-original[-1]
        middle = original[1:-1]
        if first.length_squared or last.length_squared:
            middle = [self.surface.nearest(p+first.lerp(last, j/(len(original)-1)))[0]
                      for j, p in enumerate(middle, 1)]
        self.guides[i] = [start.position, *middle, end.position]

    def sample_stroke(self, mouse, final=False):
        if self.stroke_error:
            return
        previous = self.stroke[-1][0] if self.stroke else mouse
        distance = (mouse-previous).length
        if self.stroke and (distance < 4 and not final or not distance):
            return
        count = max(1, ceil(distance/4))
        if len(self.stroke)+count > 2048:
            self.stroke_error = "Stroke is too long. Draw a smaller outline."
            return
        for i in range(1, count+1):
            xy = previous.lerp(mouse, i/count)
            hit = self.surface.mouse_hit(self.region, self.view, xy)
            if hit is None:
                self.stroke_error = "Keep the entire stroke on the target surface"
                break
            self.stroke.append((xy, hit))
        self.stroke_dirty = True

    def corner_screen(self, index):
        return location_3d_to_region_2d(self.region, self.view, self.corners[index].position)

    def start_boundary(self, mouse):
        if self.corners:
            end = self.corner_screen(-1)
            if end is None or (mouse-end).length > max(20, self.settings.grab_radius):
                self.message = "Start the next side at the end of the last side"
                return
            mouse = end
        self.start_stroke(mouse)

    def start_stroke(self, mouse):
        self.drag = 'STROKE'
        self.stroke_error = self.message = ""
        self.sample_stroke(mouse)

    def accept_boundary(self):
        count = len(self.drawn_guides)
        if len(self.stroke) < 2 or (self.stroke[-1][0]-self.stroke[0][0]).length < 10:
            raise ValueError("Draw a longer side")
        if count == 3:
            start = self.corner_screen(0)
            if start is None or (self.stroke[-1][0]-start).length > max(20, self.settings.grab_radius):
                raise ValueError("Finish the fourth side at the first corner to close the patch")
            self.sample_stroke(start, final=True)
            if self.stroke_error:
                raise ValueError(self.stroke_error)

        start = self.corners[-1] if self.corners else self.snapped_corner(*self.stroke[0])
        end = self.corners[0] if count == 3 else self.snapped_corner(*self.stroke[-1])
        side = [start.position, *(hit[0] for _, hit in self.stroke[1:-1]), end.position]
        if count == 3:
            coords = [location_3d_to_region_2d(self.region, self.view, p)
                      for guide in (*self.guides, side) for p in guide[:-1]]
            if all(xy is not None for xy in coords):
                patch.validate_outline(patch.resample(coords + coords[:1], 128)[:-1])

        if not self.corners:
            self.corners.append(start)
        if count < 3:
            self.corners.append(end)
        self.drawn_guides.append(side)
        self.guides.append(side)
        self.dirty = True

    def undo_boundary(self):
        if self.drawn_guides:
            closed = len(self.drawn_guides) == 4
            self.drawn_guides.pop()
            self.guides.pop()
            if not self.drawn_guides:
                self.corners.clear()
            elif not closed:
                self.corners.pop()
        self.message = ""
        self.dirty = True

    def finish_stroke(self, mouse, inside):
        if inside:
            self.sample_stroke(mouse, final=True)
        try:
            if self.stroke_error or not inside:
                raise ValueError(self.stroke_error or "Finish the stroke inside the viewport")
            if self.island_path:
                self.accept_boundary()
                return
            if len(self.stroke) < 2 or (self.stroke[-1][0]-self.stroke[0][0]).length > 20:
                raise ValueError("Return to the starting point to close the outline")
            self.sample_stroke(self.stroke[0][0], final=True)
            if self.stroke_error:
                raise ValueError(self.stroke_error)
            stroke = self.stroke[:-1]
            indices = patch.stroke_corners([xy for xy, _ in stroke])
            self.corners = [self.snapped_corner(*stroke[i]) for i in indices]
            positions = [hit[0] for _, hit in stroke]
            self.drawn_guides = [
                positions[a:b+1] if a < b else positions[a:] + positions[:b+1]
                for a, b in zip(indices, indices[1:]+indices[:1])
            ]
            self.guides = [None]*4
            for i in range(4):
                self.update_guide(i)
            self.dirty = True
        except ValueError as exc:
            self.message = str(exc)
        finally:
            self.stroke = []
            self.drag = None
            # Remove the stroke overlay even if the new outline was rejected.
            self.overlay.rebuild(self)
            self.area.tag_redraw()

    def make_grid(self):
        rings = patch.border_indices(self.u, self.v)
        sides = []
        self.weld = {}
        symmetry = self.settings.symmetry
        axis = 'XYZ'.index(symmetry) if symmetry != 'NONE' else None
        tolerance = self.surface.size*1e-6
        self.seam = set()
        for i, (guide, ring) in enumerate(zip(self.guides, rings)):
            start, end = self.corners[i].anchor, self.corners[(i+1)%4].anchor
            route = None
            if start is not None and end is not None:
                if start == end:
                    raise ValueError("Two corners are snapped to the same vertex")
                route = self.border.route(start, end, guide)
                if route is not None and len(route) != len(ring):
                    axis = "Columns (U)" if i % 2 == 0 else "Rows (V)"
                    raise ValueError(f"Edge {i+1} needs {len(route)-1} segments. Set {axis}.")
            if route is None:
                sides.append(patch.resample(guide, len(ring)-1))
            else:
                sides.append([self.border.points[j] for j in route])
                self.weld.update(zip(ring, route))
            if axis is not None:
                on_seam = [(patch.on_plane(self.surface, p, axis)-p).length <= tolerance
                           for p in sides[-1]]
                if on_seam[0] and on_seam[-1] and route is None:
                    self.seam.update(ring)
                else:
                    self.seam.update(j for j, on in zip(ring, on_seam) if on)
        self.samples, self.quads = patch.coons(self.surface, sides, self.u, self.v)
        self.anchors = {ring[0]: corner.anchor for ring, corner in zip(rings, self.corners)
                        if corner.anchor is not None}
        self.pinned = set(self.anchors) | set(self.weld) | {ring[0] for ring in rings}
        for i in self.seam:
            self.samples[i] = patch.plane_sample(self.surface, self.samples[i][0], axis)
        self.relax_pinned = self.pinned | self.seam
        if not self.settings.relax_border:
            self.relax_pinned.update(i for ring in rings for i in ring)
        return rings, sides

    def adaptive_border(self, rings, sides):
        border, sources = [], {}
        for guide, ring, side in zip(self.guides, rings, sides):
            keep = all(i in self.weld for i in ring) or all(i in self.seam for i in ring)
            coords = [location_3d_to_region_2d(self.region, self.view, p)
                      for p in (side if keep else guide)]
            if any(p is None for p in coords):
                raise ValueError("Keep the entire outline visible in the viewport")
            if keep:
                sources.update({len(border) + j: (i, p)
                                for j, (i, p) in enumerate(zip(ring[:-1], side[:-1]))})
            else:
                sources[len(border)] = ring[0], side[0]
                coords = outline.sample_side(coords, len(ring) - 1)
            border.extend(coords[:-1])
        if len(border) % 2:
            # Only resampled sides can make the boundary odd. Leave existing edges intact.
            i = max((i for i in range(len(border)) if i not in sources or
                     (i + 1) % len(border) not in sources),
                    key=lambda i: (border[i] - border[(i + 1) % len(border)]).length_squared)
            border.insert(i + 1, border[i].lerp(border[(i + 1) % len(border)], 0.5))
            sources = {j + (j > i): value for j, value in sources.items()}
        return border, sources

    def adaptive_preview(self, rings, sides):
        border, sources = self.adaptive_border(rings, sides)
        weld, anchors, seam = self.weld, self.anchors, self.seam
        depth = self.corners[0].position
        for refine in (True, False):
            try:
                coords, self.quads, mapping = outline.quadrangulate(border, self.u, self.v, refine=refine)
                fixed = {mapping[i]: (j, p) for i, (j, p) in sources.items()}
                self.samples = []
                for i, xy in enumerate(coords):
                    if i in fixed:
                        sample = self.surface.nearest(fixed[i][1])
                    else:
                        sample = self.surface.mouse_hit(self.region, self.view, xy)
                        if sample is None:
                            p = region_2d_to_location_3d(self.region, self.view, xy, depth)
                            sample = self.surface.nearest(p)
                    self.samples.append(sample)
                self.weld = {i: weld[j] for i, (j, _) in fixed.items() if j in weld}
                self.anchors = {i: anchors[j] for i, (j, _) in fixed.items() if j in anchors}
                self.seam = {i for i, (j, _) in fixed.items() if j in seam}
                if self.seam:
                    axis = 'XYZ'.index(self.settings.symmetry)
                    for i in self.seam:
                        self.samples[i] = patch.plane_sample(self.surface, self.samples[i][0], axis)
                self.relax_pinned = set(fixed) | self.seam
                if not self.settings.relax_border:
                    self.relax_pinned.update(mapping.values())
                self.refresh_geometry()
                self.adaptive = True
                return
            except ValueError:
                if not refine:
                    raise

    def refresh_geometry(self):
        points = [pos + normal*self.settings.surface_offset for pos, normal in self.samples]
        if self.seam:
            axis = 'XYZ'.index(self.settings.symmetry)
            for i in self.seam:
                points[i] = patch.on_plane(self.surface, points[i], axis)
        for i, anchor in (self.anchors | self.weld).items():
            points[i] = self.border.points[anchor]
        faces = patch.orient(self.samples, self.quads, points)
        patch.mirrored(self.surface, points, faces, self.settings.symmetry, self.seam)
        self.points, self.faces = points, faces

    def update_preview(self):
        self.stroke_dirty = False
        old = self.preferences
        self.preferences = self.snapshot()
        if old[:2] != self.preferences[:2]:
            self.u, self.v = self.preferences[:2]
        relax_pending = False
        if self.pending is not None:
            mode, mouse = self.pending
            self.pending = None
            if mode == 'RELAX':
                relax_pending = True
            else:
                self.place(mouse, mode)
        if self.dirty or old[:5] != self.preferences[:5]:
            self.dirty = False
            self.points, self.faces = [], []
            self.adaptive = False
            if len(self.guides) == 4:
                self.message = ""
                try:
                    rings, sides = self.make_grid()
                    try:
                        self.refresh_geometry()
                    except ValueError:
                        if not self.freehand or self.island_path:
                            raise
                        self.adaptive_preview(rings, sides)
                except ValueError as exc:
                    self.message = str(exc)
        if relax_pending and self.faces:
            previous = self.samples
            try:
                if self.adaptive:
                    self.samples = relax.relax_quads(self.surface, previous, self.quads,
                                                     self.settings.relax_strength, self.relax_pinned)
                else:
                    self.samples = relax.relax(self.surface, previous, self.u, self.v,
                                               self.settings.relax_strength, self.relax_pinned)
                self.refresh_geometry()
                self.message = ""
            except ValueError:
                self.samples = previous
        self.overlay.rebuild(self)
        self.area.tag_redraw()

    def resize_grid(self, axis, steps):
        if not steps:
            return
        if axis == 'COLUMNS':
            value = min(96, max(1, self.u + steps))
            self.dirty |= value != self.u
            self.u = value
        else:
            value = min(96, max(1, self.v + steps))
            self.dirty |= value != self.v
            self.v = value

    def modal(self, context, event):
        key = event.type
        if self.timer is None:
            return {'CANCELLED'}
        if self.invalidated:
            self.report({'WARNING'}, "Target or retopo mesh changed. Start the tool again.")
            self.cleanup()
            return {'CANCELLED'}
        if (context.scene != self.scene or context.mode != 'EDIT_MESH' or self.area.type != 'VIEW_3D'
                or surface_target(context.scene) != self.target or context.edit_object != self.destination):
            self.cleanup()
            return {'CANCELLED'}
        if key == 'ESC' and event.value == 'PRESS':
            self.cleanup()
            return {'CANCELLED'}
        if key == 'TIMER':
            if (self.dirty or self.stroke_dirty or self.pending is not None
                    or self.preferences != self.snapshot()):
                self.update_preview()
            return {'PASS_THROUGH'}
        mouse = Vector((event.mouse_x-self.region.x, event.mouse_y-self.region.y))
        inside = (context.area == self.area and 0 <= mouse.x < self.region.width
                  and 0 <= mouse.y < self.region.height
                  and not any(r.type in {'UI', 'TOOLS', 'TOOL_HEADER', 'HEADER', 'HUD'}
                              and r.width > 1 and r.height > 1
                              and r.x <= event.mouse_x < r.x+r.width
                              and r.y <= event.mouse_y < r.y+r.height
                              for r in self.area.regions))
        resize = self.grid_drag.handle(event, can_start=inside and self.drag is None)
        if resize is not None:
            axis, steps = resize
            self.resize_grid(axis, steps)
            return {'RUNNING_MODAL'}
        if key in {'MIDDLEMOUSE','WHEELUPMOUSE','WHEELDOWNMOUSE','TRACKPADPAN','TRACKPADZOOM',
                   'MOUSEROTATE','MOUSESMARTZOOM','NDOF_MOTION'}:
            return {'RUNNING_MODAL'} if self.drag == 'STROKE' else {'PASS_THROUGH'}
        if self.drag == 'STROKE':
            if key == 'LEFTMOUSE' and event.value == 'RELEASE':
                self.finish_stroke(mouse, inside)
            elif key == 'MOUSEMOVE':
                if inside:
                    self.sample_stroke(mouse)
                else:
                    self.stroke_error = "Keep the stroke inside the viewport"
            return {'RUNNING_MODAL'}
        if key == 'LEFTMOUSE' and event.value == 'RELEASE' and self.drag is not None:
            self.drag = None
        elif key == 'MOUSEMOVE' and self.drag is not None and inside:
            self.pending = self.drag, mouse
        elif key == 'LEFTMOUSE' and event.value == 'PRESS' and inside:
            if self.island_path and len(self.guides) < 4:
                self.start_boundary(mouse)
            elif event.shift and self.faces:
                self.drag = 'RELAX'
            else:
                self.drag = self.pick(mouse, ((i, c.position) for i,c in enumerate(self.corners)),
                                      self.settings.grab_radius)
                if self.drag is None:
                    if self.freehand and not self.island_path:
                        self.start_stroke(mouse)
                    elif len(self.corners) < 4:
                        self.place(mouse, len(self.corners))
            self.area.tag_redraw()
        elif event.value == 'PRESS' and inside:
            if key in {'RET','NUMPAD_ENTER'}:
                self.update_preview()
                if self.faces:
                    try:
                        build.commit(context, self.destination, self.points, self.faces, self.weld)
                    except (ValueError, RuntimeError) as exc:
                        self.message = str(exc)
                        self.area.tag_redraw()
                        return {'RUNNING_MODAL'}
                    self.settings.columns, self.settings.rows = self.u, self.v
                    self.cleanup()
                    return {'FINISHED'}
            elif key in {'RIGHTMOUSE', 'BACK_SPACE'} and self.island_path:
                self.undo_boundary()
            elif key == 'R' and (self.freehand or self.island_path):
                self.corners.clear()
                self.guides.clear()
                self.drawn_guides.clear()
                self.message = ""
                self.dirty = True
            elif key in {'MINUS','EQUAL','NUMPAD_MINUS','NUMPAD_PLUS'}:
                self.resize_grid('COLUMNS', 1 if key in {'EQUAL','NUMPAD_PLUS'} else -1)
            elif key in {'LEFT_BRACKET','RIGHT_BRACKET'}:
                self.resize_grid('ROWS', 1 if key == 'RIGHT_BRACKET' else -1)
            else:
                return {'RUNNING_MODAL'}
        elif not inside:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}
