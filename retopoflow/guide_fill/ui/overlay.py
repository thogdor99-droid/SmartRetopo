import blf
import gpu
from gpu_extras.batch import batch_for_shader


class Overlay:
    def __init__(self):
        self.shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        self.batches = []

    def add(self, mode, coords, color, indices=None, size=1):
        if coords:
            batch = batch_for_shader(self.shader, mode, {"pos": coords}, indices=indices)
            self.batches.append((batch, color, mode, size))

    def rebuild(self, op):
        self.batches.clear()
        if op.faces:
            tint = (0.15, 0.78, 1.0)
            tris = [tri for a,b,c,d in op.faces for tri in ((a,b,c),(a,c,d))]
            edges = {tuple(sorted(pair)) for f in op.faces for pair in zip(f, f[1:]+f[:1])}
            self.add('TRIS', op.points, (*tint, 0.22), tris)
            self.add('LINES', op.points, (*tint, 1), list(edges))
        for side in op.guides:
            self.add('LINE_STRIP', side, (0.22, 1, 0.55, 1), size=2)
        if op.stroke:
            color = (1, .45, .25, 1) if op.stroke_error else (1, .76, .12, 1)
            self.add('LINE_STRIP', [hit[0] for _, hit in op.stroke], color, size=2)
            self.add('POINTS', [op.stroke[0][1][0]], color, size=9)
        for corner in op.corners:
            color = (1, 0.76, 0.12, 1) if corner.anchor is None else (0.35, 1, 0.45, 1)
            self.add('POINTS', [corner.position], color, size=10)

    def draw(self):
        depth, blend = gpu.state.depth_test_get(), gpu.state.blend_get()
        try:
            gpu.state.depth_test_set('NONE')
            gpu.state.blend_set('ALPHA')
            self.shader.bind()
            for batch, color, mode, size in self.batches:
                if mode == 'POINTS':
                    gpu.state.point_size_set(size)
                elif mode.startswith('LINE'):
                    gpu.state.line_width_set(size)
                self.shader.uniform_float("color", color)
                batch.draw(self.shader)
        finally:
            gpu.state.line_width_set(1)
            gpu.state.point_size_set(1)
            gpu.state.depth_test_set(depth)
            gpu.state.blend_set(blend)


def hud(op):
    count = len(op.corners)
    status = (f"Click corner {count+1} of 4" if count < 4 else
              "Drag a corner   Shift + drag relaxes the grid")
    title = "Draw Guides"
    if op.island_path:
        title = "Island Path"
        sides = len(op.guides)
        if op.drag == 'STROKE':
            status = op.stroke_error or ("Return to the first corner" if sides == 3 else "Release to finish this side")
        elif sides < 4:
            status = f"Drag side {sides+1} of 4" + (" from the last corner" if sides else "")
    elif op.freehand:
        title = "Freehand Outline"
        if op.drag == 'STROKE':
            status = op.stroke_error or "Return to the start, then release"
        elif count == 4:
            status += "   R Redraw"
        else:
            status = "Hold Left Mouse and draw a closed outline"
    density = f"{op.u} × {op.v}"
    if op.adaptive:
        density += "   Adaptive Quads"
    lines = [f"{title}   {density}", status,
             "Shift + Middle Drag: Columns    Shift + Alt + Middle Drag: Rows",
             "Enter Confirm    Esc Cancel"]
    if op.island_path:
        lines.append("Right Click: Undo Side    R: Reset")
    if op.message:
        lines.append(op.message)
    for i, line in enumerate(reversed(lines)):
        blf.size(0, 17 if i == len(lines)-1 else 14)
        blf.position(0, 53, 36+22*i, 0)
        blf.color(0, 1, .89, .59, 1)
        blf.enable(0, blf.SHADOW)
        blf.shadow(0, 3, 0, 0, 0, .9)
        blf.shadow_offset(0, 1, -1)
        blf.draw(0, line)
        blf.disable(0, blf.SHADOW)
