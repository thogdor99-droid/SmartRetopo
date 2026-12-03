from bisect import bisect_right
from dataclasses import dataclass

from bpy_extras.view3d_utils import location_3d_to_region_2d


@dataclass
class Corner:
    position: object
    normal: object
    anchor: int | None = None


def on_plane(surface, point, axis):
    local = surface.inverse @ point
    local[axis] = 0
    return surface.matrix @ local


def plane_sample(surface, point, axis):
    for _ in range(5):
        point, normal = surface.nearest(on_plane(surface, point, axis))
    return on_plane(surface, point, axis), normal


def trace(surface, region, view, start, end):
    a, b = start.position, end.position
    coords = [location_3d_to_region_2d(region, view, p) for p in (a, b)]
    count = 64 if None in coords else max(32, min(256, round((coords[1]-coords[0]).length / 4)))
    points = [a]
    for i in range(1, count):
        t = i / count
        reference = a.lerp(b, t)
        hit = None if None in coords else surface.mouse_hit(region, view, coords[0].lerp(coords[1], t))
        if hit is None or (hit[0]-reference).length > (b-a).length:
            hit = surface.nearest(reference)
        points.append(hit[0])
    return points + [b]


def resample(points, divisions):
    lengths = [0.0]
    for a, b in zip(points, points[1:]):
        lengths.append(lengths[-1] + (b-a).length)
    if not lengths[-1]:
        raise ValueError("Place the corners farther apart")
    sampled = [points[0]]
    for i in range(1, divisions):
        distance = lengths[-1] * i / divisions
        j = bisect_right(lengths, distance) - 1
        t = (distance-lengths[j]) / (lengths[j+1]-lengths[j])
        sampled.append(points[j].lerp(points[j+1], t))
    return sampled + [points[-1]]


def validate_outline(loop):
    from mathutils.geometry import intersect_line_line_2d

    size = len(loop)
    edges = list(zip(loop, loop[1:] + loop[:1]))
    for i, (a, b) in enumerate(edges):
        for c, d in edges[i+2:size-1 if i == 0 else size]:
            if intersect_line_line_2d(a, b, c, d) is not None:
                raise ValueError("The outline crosses itself. Draw a simple loop.")


def stroke_corners(outline):
    """Find four ordered corner samples using turns at a fixed screen-space scale."""
    if len(outline) < 12:
        raise ValueError("Draw a larger outline with four clear turns")
    size = 128
    loop = resample(outline + [outline[0]], size)[:-1]
    validate_outline(loop)
    chord = 3
    turns = [
        (p-loop[(i-chord) % size]).angle(loop[(i+chord) % size]-p, 0.0)
        for i, p in enumerate(loop)
    ]
    peaks = sorted(range(size), key=turns.__getitem__, reverse=True)
    corners = []
    for i in peaks:
        if all(min(abs(i-j), size-abs(i-j)) >= 2*chord for j in corners):
            corners.append(i)
            if len(corners) == 4:
                break
    # Map arc-length positions back to the original samples, even on folded screen paths.
    lengths = [0.0]
    for a, b in zip(outline, outline[1:] + outline[:1]):
        lengths.append(lengths[-1] + (b-a).length)
    indices = []
    for i in corners:
        distance = lengths[-1]*i/size
        j = bisect_right(lengths, distance) - 1
        nearest = j + (distance-lengths[j] > lengths[j+1]-distance)
        indices.append(nearest % len(outline))
    if len(set(indices)) != 4:
        raise ValueError("Draw a larger outline with four clear turns")
    return sorted(indices)


def border_indices(u, v):
    stride = u + 1
    return [list(range(stride)), [y*stride+u for y in range(v+1)],
            [v*stride+x for x in range(u, -1, -1)], [y*stride for y in range(v, -1, -1)]]


def coons(surface, sides, u, v):
    top, right, bottom, left = sides
    bottom, left = bottom[::-1], left[::-1]
    a, b, c, d = top[0], top[-1], bottom[-1], bottom[0]
    points = []
    for y in range(v+1):
        for x in range(u+1):
            s, t = x/u, y/v
            if y in (0, v):
                point = (top if y == 0 else bottom)[x]
            elif x in (0, u):
                point = (left if x == 0 else right)[y]
            else:
                point = (left[y].lerp(right[y], s) + top[x].lerp(bottom[x], t)
                         - a.lerp(b, s).lerp(d.lerp(c, s), t))
            points.append(surface.nearest(point))
    stride = u+1
    faces = [(i,i+1,i+stride+1,i+stride) for y in range(v) for x in range(u)
             for i in (y*stride+x,)]
    return points, faces


def orient(samples, faces, points):
    winding = None
    for face in faces:
        for k, i in enumerate(face):
            a, b, c = points[face[k-1]], points[i], points[face[(k+1)%4]]
            cross = (b-a).cross(c-b)
            scale = (b-a).length * (c-b).length
            dot = cross.dot(samples[i][1])
            if not scale or abs(dot) <= scale*1e-5:
                raise ValueError("Folded or degenerate quad. Adjust the corners.")
            if winding is None:
                winding = dot > 0
            elif (dot > 0) != winding:
                raise ValueError("Folded or degenerate quad. Adjust the corners.")
    return faces if winding else [f[::-1] for f in faces]


def mirrored(surface, points, faces, axis, seam):
    if axis == 'NONE':
        return
    axis = 'XYZ'.index(axis)
    local = [surface.inverse @ p for p in points]
    tolerance = surface.size * 1e-6 / surface.matrix.to_3x3().col[axis].length
    positive = any(p[axis] > tolerance for i, p in enumerate(local) if i not in seam)
    negative = any(p[axis] < -tolerance for i, p in enumerate(local) if i not in seam)
    if positive == negative:
        raise ValueError("Draw the patch on one side of the symmetry plane")
    mapping = []
    for i, p in enumerate(local):
        if i in seam or abs(p[axis]) <= tolerance:
            p[axis] = 0
            points[i] = surface.matrix @ p
            mapping.append(i)
        else:
            p[axis] = -p[axis]
            mapping.append(len(points))
            points.append(surface.matrix @ p)
    faces.extend(tuple(mapping[i] for i in reversed(face)) for face in faces[:])

