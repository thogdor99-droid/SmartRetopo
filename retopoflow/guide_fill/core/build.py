import heapq

import bmesh
import bpy
from mathutils.kdtree import KDTree
from mathutils.geometry import intersect_point_line


class Border:
    def __init__(self, obj):
        self.points = {}
        self.links = {}
        bm = bmesh.from_edit_mesh(obj.data)
        bm.verts.index_update()
        for edge in bm.edges:
            if edge.is_boundary:
                a, b = edge.verts
                self.points[a.index] = obj.matrix_world @ a.co
                self.points[b.index] = obj.matrix_world @ b.co
                self.links.setdefault(a.index, []).append(b.index)
                self.links.setdefault(b.index, []).append(a.index)

    def route(self, start, end, guide):
        tree = KDTree(len(guide))
        for i, point in enumerate(guide):
            tree.insert(point, i)
        tree.balance()

        def guide_distance(point):
            _, i, distance = tree.find(point)
            for j in (i-1, i+1):
                if 0 <= j < len(guide) and guide[i] != guide[j]:
                    closest, factor = intersect_point_line(point, guide[i], guide[j])
                    if 0 <= factor <= 1:
                        distance = min(distance, (closest-point).length)
            return distance

        spacing = sum((b-a).length for a,b in zip(guide, guide[1:]))
        if not spacing:
            return None
        limit = spacing * .18
        queue = [(0.0, start)]
        distances = {start: 0.0}
        parent = {}
        while queue:
            cost, a = heapq.heappop(queue)
            if a == end:
                path = [a]
                while path[-1] != start:
                    path.append(parent[path[-1]])
                return path[::-1]
            if cost != distances[a]:
                continue
            for b in self.links[a]:
                delta = guide_distance(self.points[b])
                midpoint = self.points[a].lerp(self.points[b], .5)
                if delta > limit or guide_distance(midpoint) > limit:
                    continue
                score = cost + (self.points[a]-self.points[b]).length * (1 + 4*delta/limit)
                if score < distances.get(b, float('inf')):
                    distances[b], parent[b] = score, a
                    heapq.heappush(queue, (score, b))
        return None


def append_patch(bm, inverse, points, faces, weld):
    bm.verts.ensure_lookup_table()
    if any(index < 0 or index >= len(bm.verts) for index in weld.values()):
        raise ValueError("The retopo boundary changed. Start Draw Guides again.")
    existing = {index: bm.verts[index] for index in set(weld.values())}
    vertices = []
    for i, p in enumerate(points):
        vertices.append(existing[weld[i]] if i in weld else bm.verts.new(inverse @ p))
    for quad in faces:
        verts = [vertices[i] for i in quad]
        if len(set(verts)) != 4 or bm.faces.get(verts):
            raise ValueError("The patch overlaps existing faces or repeats vertices")
        for a, b in zip(verts, verts[1:] + verts[:1]):
            edge = bm.edges.get((a, b))
            if edge and edge.link_faces:
                if not edge.is_boundary:
                    raise ValueError("The join would make a non-manifold edge")
                if edge.link_loops[0].vert == a:
                    raise ValueError("The join conflicts with the existing face normals")
        bm.faces.new(verts)
    bm.normal_update()


def commit(context, destination, points, faces, weld):
    if context.edit_object != destination:
        raise ValueError("The active retopo object changed")
    bm = bmesh.from_edit_mesh(destination.data)
    inverse = destination.matrix_world.inverted()
    trial = bm.copy()
    try:
        append_patch(trial, inverse, points, faces, weld)
    finally:
        trial.free()
    append_patch(bm, inverse, points, faces, weld)
    bmesh.update_edit_mesh(destination.data)
