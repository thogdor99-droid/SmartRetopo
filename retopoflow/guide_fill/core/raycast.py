from dataclasses import dataclass

from bpy.app.handlers import persistent
from bpy_extras import view3d_utils
from mathutils.bvhtree import BVHTree


@dataclass
class Surface:
    tree: BVHTree
    matrix: object
    inverse: object
    size: float

    def nearest(self, point):
        pos, normal, _, _ = self.tree.find_nearest(point)
        if pos is None:
            raise ValueError("Could not project onto the target")
        return pos, normal

    def mouse_hit(self, region, view, xy):
        origin = view3d_utils.region_2d_to_origin_3d(region, view, xy)
        direction = view3d_utils.region_2d_to_vector_3d(region, view, xy)
        pos, normal, _, _ = self.tree.ray_cast(origin, direction)
        return (pos, normal) if pos is not None else None


_cache = {}


@persistent
def clear_cache(*_):
    _cache.clear()


@persistent
def invalidate(scene, depsgraph):
    if _cache and any(update.is_updated_geometry or
                      (update.id.original.as_pointer() in _cache and update.is_updated_transform)
                      for update in depsgraph.updates):
        clear_cache()


def get_surface(context, target):
    key = target.as_pointer()
    obj = target.evaluated_get(context.evaluated_depsgraph_get())
    matrix = obj.matrix_world.copy()
    cached = _cache.get(key)
    if cached and cached.matrix == matrix:
        return cached
    if abs(matrix.to_3x3().determinant()) < 1e-20:
        raise ValueError("The target has a singular transform")
    mesh = obj.to_mesh()
    try:
        if not mesh.polygons:
            raise ValueError("The target mesh has no faces")
        surface = Surface(
            BVHTree.FromPolygons([matrix @ v.co for v in mesh.vertices],
                                 [tuple(p.vertices) for p in mesh.polygons]),
            matrix, matrix.inverted(), max(obj.dimensions.length, 1e-8))
    finally:
        obj.to_mesh_clear()
    clear_cache()
    _cache[key] = surface
    return surface


class CursorPlane:
    """View-facing drawing plane through the 3D cursor when no target is set."""
    def __init__(self, context):
        from mathutils import Vector
        self.origin = context.scene.cursor.location.copy()
        self.normal = context.region_data.view_rotation @ Vector((0, 0, 1))
        self.matrix = context.edit_object.matrix_world.copy()
        self.inverse = self.matrix.inverted()
        self.size = max(context.region_data.view_distance, 1e-6)

    def nearest(self, point):
        return point - self.normal * (point-self.origin).dot(self.normal), self.normal

    def mouse_hit(self, region, view, xy):
        origin = view3d_utils.region_2d_to_origin_3d(region, view, xy)
        direction = view3d_utils.region_2d_to_vector_3d(region, view, xy)
        denom = direction.dot(self.normal)
        if abs(denom) < 1e-8:
            return None
        return origin + direction * ((self.origin-origin).dot(self.normal)/denom), self.normal
