from math import ceil

from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt

from .patch import validate_outline


def sample_side(points, divisions):
    """Keep significant bends even when few segments were requested."""
    spacing = sum((b - a).length for a, b in zip(points, points[1:])) / divisions
    tolerance = min(2.0, spacing * 0.2)
    pending = [(0, len(points) - 1)]
    samples = [points[0]]
    while pending:
        start, end = pending.pop()
        a, b = points[start], points[end]
        direction = b - a
        length_sq = direction.length_squared
        farthest, split = tolerance, None
        for i in range(start + 1, end):
            t = (points[i] - a).dot(direction) / length_sq if length_sq else 0
            distance = (points[i] - a.lerp(b, min(1, max(0, t)))).length
            if distance > farthest:
                farthest, split = distance, i
        if split is not None:
            pending.extend(((split, end), (start, split)))
        else:
            count = max(1, ceil(direction.length / max(spacing, 1e-6)))
            samples.extend(a.lerp(b, i / count) for i in range(1, count + 1))
    return samples


def interior_points(border, u, v):
    left, right = min(p.x for p in border), max(p.x for p in border)
    bottom, top = min(p.y for p in border), max(p.y for p in border)
    dx, dy = (right - left) / max(2, u // 2), (top - bottom) / max(2, v // 2)
    edges = list(zip(border, border[1:] + border[:1]))
    for row in range(1, max(2, v // 2)):
        y = bottom + row * dy
        cuts = sorted(a.x + (y - a.y) * (b.x - a.x) / (b.y - a.y)
                      for a, b in edges if (a.y > y) != (b.y > y))
        for col in range(1, max(2, u // 2)):
            x = left + (col + (0.25 if row % 2 else 0)) * dx
            if any(a + dx * 0.15 < x < b - dx * 0.15 for a, b in zip(cuts[::2], cuts[1::2])):
                yield Vector((x, y))


def split_edges(triangles):
    """Split shared edges so every triangle has one or three splits."""
    neighbors = [[] for _ in triangles]
    edges = {}
    for i, tri in enumerate(triangles):
        for a, b in zip(tri, tri[1:] + tri[:1]):
            edge = tuple(sorted((a, b)))
            if edge in edges:
                j = edges[edge]
                neighbors[i].append((j, edge))
                neighbors[j].append((i, edge))
            else:
                edges[edge] = i
    order = [0]
    parents = {0: (None, None)}
    for i in order:
        for j, edge in neighbors[i]:
            if j not in parents:
                parents[j] = i, edge
                order.append(j)
    if len(order) != len(triangles) or len(order) % 2:
        raise ValueError("Could not form a continuous quad patch inside the outline")
    odd = set()
    marked = set()
    for i in reversed(order[1:]):
        if i not in odd:
            parent, edge = parents[i]
            marked.add(edge)
            odd.symmetric_difference_update((parent,))
    return marked


def quadrangulate(border, u, v, *, refine=True):
    validate_outline(border)
    if any((a - b).length < 1e-4 for a, b in zip(border, border[1:] + border[:1])):
        raise ValueError("Keep the sides of the outline separated")
    coords = border + (list(interior_points(border, u, v)) if refine else [])
    ring = list(range(len(border)))
    area = sum(a.cross(b) for a, b in zip(border, border[1:] + border[:1]))
    if abs(area) < 1e-3:
        raise ValueError("Draw a larger closed outline")
    if area < 0:
        ring.reverse()
    points, _, triangles, sources, _, _ = delaunay_2d_cdt(coords, [], [ring], 1, 1e-4)
    if not triangles:
        raise ValueError("Could not build a patch inside the outline")
    boundary = {idx: i for i, ids in enumerate(sources) for idx in ids if idx < len(border)}
    if len(set(boundary.values())) != len(border):
        raise ValueError("Keep the sides of the outline separated")

    mids = {}
    for a, b in sorted(split_edges(triangles)):
        mids[a, b] = len(points)
        points.append(points[a].lerp(points[b], 0.5))
    quads = []
    for tri in triangles:
        if (points[tri[1]] - points[tri[0]]).cross(points[tri[2]] - points[tri[0]]) < 0:
            tri = tri[::-1]
        sides = [mids.get(tuple(sorted((a, b)))) for a, b in zip(tri, tri[1:] + tri[:1])]
        if None not in sides:
            center = len(points)
            points.append(sum((points[i] for i in tri), Vector((0, 0))) / 3)
            quads.extend((i, sides[k], center, sides[k - 1]) for k, i in enumerate(tri))
        else:
            k = next(k for k, mid in enumerate(sides) if mid is not None)
            outer = (tri[k], sides[k], tri[(k + 1) % 3], tri[(k + 2) % 3])
            a, _, b, c = (points[i] for i in outer)
            # An inset with a shallow point across the split keeps all five quads convex.
            inner = tuple(range(len(points), len(points) + 4))
            points.extend((a * .675 + b * .175 + c * .15, a * .45 + b * .45 + c * .1,
                           a * .175 + b * .675 + c * .15, a * .175 + b * .175 + c * .65))
            quads.extend((outer[i - 1], outer[i], inner[i], inner[i - 1]) for i in range(4))
            quads.append(inner)
    return points, quads, boundary
