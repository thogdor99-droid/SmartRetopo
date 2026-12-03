class GridDrag:
    """Read vertical middle mouse drags in either modal grid tool."""

    pixels_per_step = 18

    def __init__(self):
        self.axis = None
        self.anchor_y = 0

    def handle(self, event, can_start=True):
        """Return (axis, steps) for captured events, or None for other input."""
        if event.type == 'MIDDLEMOUSE':
            if self.axis is not None and event.value == 'RELEASE':
                axis, self.axis = self.axis, None
                return axis, 0
            if can_start and event.value == 'PRESS' and event.shift and not event.ctrl:
                self.axis = 'ROWS' if event.alt else 'COLUMNS'
                self.anchor_y = event.mouse_y
                return self.axis, 0
        if self.axis is not None and event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            steps = int((event.mouse_y - self.anchor_y) / self.pixels_per_step)
            self.anchor_y += steps * self.pixels_per_step
            return self.axis, steps
        return None
