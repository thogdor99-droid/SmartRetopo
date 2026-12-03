import bmesh
from mathutils import Vector


def boundary(bm):
    edges = [e for e in bm.edges if e.select]
    if not edges or any(not e.is_boundary for e in edges):
        raise ValueError("Select the boundary edges of one hole")
    links = {}
    for edge in edges:
        for v in edge.verts:
            links.setdefault(v, []).append(edge.other_vert(v))
    if any(len(pair) != 2 for pair in links.values()):
        raise ValueError("The selected boundary must form one closed loop")
    first = edges[0].link_loops[0]
    # Oppose the winding of the existing face along the first edge.
    ring = [first.link_loop_next.vert, first.vert]
    while True:
        a, b = links[ring[-1]]
        following = b if a == ring[-2] else a
        if following == ring[0]:
            break
        ring.append(following)
    if len(ring) != len(edges):
        raise ValueError("Select only one loop")
    return ring


def normal(points):
    origin = points[0]
    return sum(((a-origin).cross(b-origin) for a, b in
                zip(points, points[1:] + points[:1])), Vector()).normalized()


def valid(points, faces, axis, eps):
    for face in faces:
        q = [points[i] for i in face]
        for i in range(4):
            if (q[i]-q[i-1]).cross(q[(i+1)%4]-q[i]).dot(axis) <= eps:
                return False
    return True


def choose_grid(p, columns):
    n = len(p)
    half = n // 2
    lengths = [(p[(i+1)%n]-p[i]).length for i in range(n)]
    perimeter = [0.0]
    for length in lengths * 2:
        perimeter.append(perimeter[-1] + length)
    turns = [(p[i-1]-p[i]).normalized().dot((p[(i+1)%n]-p[i]).normalized())
             for i in range(n)]
    # Bound automatic search on dense loops, retaining the sharpest corners.
    stride = max(1, n // 64)
    starts = set(range(0, n, stride))
    starts.update(sorted(range(n), key=turns.__getitem__, reverse=True)[:32])
    widths = [columns] if columns else range(1, half, max(1, half // 96))
    best = None
    for s in sorted(starts):
        for w in widths:
            corners = [s, s+w, s+half, s+half+w, s+n]
            score = 0.0
            for a, b in zip(corners, corners[1:]):
                arc = perimeter[b]-perimeter[a]
                score += (p[b%n]-p[a%n]).length / max(arc, 1e-30)
                score += 0.35 * turns[a%n]
            candidate = (score, -s, w)
            if best is None or candidate > best:
                best = candidate
    return -best[1], best[2]


def patch(border, kind, start, w, strength, project):
    n = len(border)
    h = n//2-w
    p = list(border)
    faces = []
    ring = [(start+i)%n for i in range(n)]
    center = sum(p, Vector()) / n
    if kind == 'FAN':
        if n == 4:
            faces.append(tuple(ring))
        else:
            p.append(center)
            for i in range(0, n, 2):
                faces.append((ring[i], ring[i+1], ring[(i+2)%n], n))
    else:
        if kind == 'INSET':
            for i, index in enumerate(ring):
                p.append(p[index].lerp(center, 0.24))
                j = (i+1)%n
                faces.append((index, ring[j], n+j, n+i))
            ring = list(range(n, 2*n))
        grid = {}
        for x in range(w+1):
            grid[x, 0] = ring[x]
            grid[x, h] = ring[2*w+h-x]
        for y in range(h+1):
            grid[0, y] = ring[(-y)%n]
            grid[w, y] = ring[w+y]
        a, b, c, d = (p[grid[key]] for key in ((0,0),(w,0),(w,h),(0,h)))
        for y in range(1, h):
            v = y/h
            for x in range(1, w):
                u = x/w
                grid[x,y] = len(p)
                sides = p[grid[0,y]].lerp(p[grid[w,y]], u)
                ends = p[grid[x,0]].lerp(p[grid[x,h]], v)
                corners = a.lerp(b,u).lerp(d.lerp(c,u), v)
                p.append(sides + ends - corners)
        for y in range(h):
            for x in range(w):
                faces.append(tuple(grid[key] for key in
                             ((x,y),(x+1,y),(x+1,y+1),(x,y+1))))
    neighbors = [set() for _ in p]
    for face in faces:
        for i, j in zip(face, face[1:] + face[:1]):
            neighbors[i].add(j)
            neighbors[j].add(i)
    if strength:
        for _ in range(3):
            p = p[:n] + [p[i].lerp(sum((p[j] for j in neighbors[i]), Vector())
                                   / len(neighbors[i]), strength)
                         for i in range(n, len(p))]
    if project:
        p[n:] = [project(v) for v in p[n:]]
    return p, faces


def concave_patch(border, axis, eps):
    """Cut from reflex corners along visible chords, then grid each piece."""
    from mathutils.geometry import intersect_line_line_2d

    n = len(border)
    if n > 96:
        raise ValueError("Concave Grid supports up to 96 boundary vertices")
    u = axis.orthogonal().normalized()
    v = axis.cross(u)
    xy = [Vector(((p-border[0]).dot(u), (p-border[0]).dot(v))) for p in border]
    failed = set()
    budget = 512

    def solve(ids):
        nonlocal budget
        if ids in failed or budget <= 0:
            return None
        budget -= 1
        poly = [xy[i] for i in ids]
        m = len(ids)
        cuts = []
        for i, a in enumerate(poly):
            incoming = a-poly[i-1]
            outgoing = poly[(i+1)%m]-a
            if incoming.cross(outgoing) >= -eps:
                continue
            for step in range(3, m-2, 2):
                j = (i+step)%m
                delta = poly[j]-a
                # Inside the reflex angle at the starting corner.
                if incoming.cross(delta) <= eps and outgoing.cross(delta) <= eps:
                    continue
                b = poly[j]
                if any(abs(delta.cross(p-a)) <= eps and (p-a).dot(p-b) <= eps
                       for k,p in enumerate(poly) if k not in (i,j)):
                    continue
                if any(intersect_line_line_2d(a,b,p,poly[(k+1)%m]) is not None
                       for k,p in enumerate(poly) if k not in (i,j) and (k+1)%m not in (i,j)):
                    continue
                align = max(incoming.normalized().dot(delta.normalized()),
                            -outgoing.normalized().dot(delta.normalized()))
                cuts.append((1-align, delta.length_squared, i, step))
        for _, _, i, step in sorted(cuts):
            loop = ids[i:]+ids[:i]
            left = solve(loop[:step+1])
            if left is not None:
                right = solve(loop[step:]+loop[:1])
                if right is not None:
                    return left+right
        coords = [border[k] for k in ids]
        start, width = choose_grid(coords, None)
        points, faces = patch(coords, 'GRID', start, width, 0, None)
        if valid(points, faces, axis, eps):
            return [(ids, points, faces)]
        failed.add(ids)
        return None

    parts = solve(tuple(range(n)))
    if not parts:
        raise ValueError("No valid concave quad layout found")
    points, faces = list(border), []
    for ids, local, quads in parts:
        mapping = list(ids) + list(range(len(points), len(points)+len(local)-len(ids)))
        points.extend(local[len(ids):])
        faces.extend(tuple(mapping[k] for k in quad) for quad in quads)
    return points, faces


def stepped_grid(ring):
    """Unfold the missing cells of a regular quad mesh onto an integer lattice."""
    outside = [len(v.link_faces) for v in ring]
    if 1 not in outside or any(n not in (1, 2, 3) for n in outside):
        return None
    if any(len(f.verts) != 4 for v in ring for f in v.link_faces):
        return None
    if sum(n - 2 for n in outside) != 4:
        return None
    directions = ((1, 0), (0, 1), (-1, 0), (0, -1))
    x = y = heading = 0
    ids, crossings = {}, {}
    for i in range(len(ring)):
        if (x, y) in ids:
            return None
        ids[x, y] = i
        dx, dy = directions[heading % 4]
        if dy:
            crossings.setdefault(min(y, y + dy), []).append(x)
        x, y = x + dx, y + dy
        heading += outside[(i + 1) % len(ring)] - 2
    if (x, y) != (0, 0):
        return None
    points = [v.co.copy() for v in ring]
    faces = []
    for y, cuts in sorted(crossings.items()):
        cuts.sort()
        for left, right in zip(cuts[::2], cuts[1::2]):
            if len(faces) + right - left > 65536:
                return None
            for x in range(left, right):
                quad = []
                for key in ((x,y), (x+1,y), (x+1,y+1), (x,y+1)):
                    if key not in ids:
                        ids[key] = len(points)
                        points.append(None)
                    quad.append(ids[key])
                faces.append(tuple(quad))
    # Blend the two boundary-to-boundary chords through each interior vertex.
    from bisect import bisect_left
    rows, cols = {}, {}
    for (x, y), i in ids.items():
        if i < len(ring):
            rows.setdefault(y, []).append(x)
            cols.setdefault(x, []).append(y)
    for line in (*rows.values(), *cols.values()):
        line.sort()
    for (x, y), i in ids.items():
        if i < len(ring):
            continue
        row, col = rows[y], cols[x]
        a, b = bisect_left(row, x), bisect_left(col, y)
        left, right = row[a-1], row[a]
        low, high = col[b-1], col[b]
        horizontal = points[ids[left,y]].lerp(points[ids[right,y]], (x-left)/(right-left))
        vertical = points[ids[x,low]].lerp(points[ids[x,high]], (y-low)/(high-low))
        points[i] = horizontal.lerp(vertical, 0.5)
    return points, faces


def apply_patch(bm, ring, split, points, faces):
    verts = list(ring)
    if split is not None:
        v = verts[split]
        edge = bm.edges.get((v, verts[(split+1)%len(verts)]))
        _, mid = bmesh.utils.edge_split(edge, v, 0.5)
        verts.insert(split+1, mid)
    count = len(verts)
    verts.extend(bm.verts.new(p) for p in points[count:])
    new_faces = []
    for quad in faces:
        face = bm.faces.new(tuple(verts[i] for i in quad))
        new_faces.append(face)
    if any(not e.is_manifold for face in new_faces for e in face.edges):
        raise ValueError("Patch overlaps an existing mesh edge")
    bm.normal_update()
