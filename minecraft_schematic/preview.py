"""Block preview in Blender: a mesh with only the exposed faces, coloured
with the average colour of the assigned Minecraft block."""

import bpy
import numpy as np

from .palette import BLOCK_RGB, srgb_to_linear

PREVIEW_COLLECTION = "Minecraft Preview"
PREVIEW_MATERIAL = "MC_Preview"
COLOR_ATTR = "mc_color"

# Corners of the unit cube faces, counter-clockwise seen from outside.
_FACES = [
    ((1, 0, 0), [(1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1)]),
    ((-1, 0, 0), [(0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0)]),
    ((0, 1, 0), [(0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0)]),
    ((0, -1, 0), [(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)]),
    ((0, 0, 1), [(0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]),
    ((0, 0, -1), [(0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)]),
]


def _material():
    mat = bpy.data.materials.get(PREVIEW_MATERIAL)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(PREVIEW_MATERIAL)
    if hasattr(mat, "use_nodes") and not mat.use_nodes:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        out = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
        nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    attr = nt.nodes.new("ShaderNodeVertexColor")
    attr.layer_name = COLOR_ATTR
    attr.location = (bsdf.location.x - 250, bsdf.location.y)
    nt.links.new(attr.outputs["Color"], bsdf.inputs["Base Color"])
    if "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = 0.9
    return mat


def remove_preview(name):
    ob = bpy.data.objects.get(name)
    if ob is not None:
        me = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)


def build_preview(context, name, block_grid, origin, voxel_size, offset):
    """block_grid: (nx, ny, nz) with palette index + 1 (0 = air)."""
    remove_preview(name)
    nx, ny, nz = block_grid.shape
    g = np.zeros((nx + 2, ny + 2, nz + 2), dtype=block_grid.dtype)
    g[1:-1, 1:-1, 1:-1] = block_grid
    occ = g > 0
    inner = occ[1:-1, 1:-1, 1:-1]

    verts, cols = [], []
    for (dx, dy, dz), corners in _FACES:
        nb = occ[1 + dx:nx + 1 + dx, 1 + dy:ny + 1 + dy, 1 + dz:nz + 1 + dz]
        ijk = np.argwhere(inner & ~nb)
        if len(ijk) == 0:
            continue
        v = (ijk[:, None, :] + np.array(corners)[None, :, :]).reshape(-1, 3)
        verts.append(v)
        ids = block_grid[ijk[:, 0], ijk[:, 1], ijk[:, 2]] - 1
        cols.append(np.repeat(ids, 4))

    me = bpy.data.meshes.new(name)
    if verts:
        v = np.concatenate(verts).astype(np.float64) * voxel_size + np.asarray(origin) + offset
        ids = np.concatenate(cols)
        nv, nf = len(v), len(v) // 4
        me.vertices.add(nv)
        me.vertices.foreach_set("co", v.astype(np.float32).ravel())
        me.loops.add(nv)
        me.loops.foreach_set("vertex_index", np.arange(nv, dtype=np.int32))
        me.polygons.add(nf)
        me.polygons.foreach_set("loop_start", np.arange(0, nv, 4, dtype=np.int32))
        try:  # Blender < 4.0
            me.polygons.foreach_set("loop_total", np.full(nf, 4, dtype=np.int32))
        except (AttributeError, TypeError, RuntimeError):
            pass
        me.update(calc_edges=True)
        rgba = np.ones((nv, 4), dtype=np.float32)
        rgba[:, :3] = srgb_to_linear(BLOCK_RGB[ids])
        attr = me.color_attributes.new(COLOR_ATTR, "FLOAT_COLOR", "POINT")
        attr.data.foreach_set("color", rgba.ravel())
    me.materials.append(_material())

    coll = bpy.data.collections.get(PREVIEW_COLLECTION)
    if coll is None:
        coll = bpy.data.collections.new(PREVIEW_COLLECTION)
        context.scene.collection.children.link(coll)
    ob = bpy.data.objects.new(name, me)
    ob["mc_preview"] = True  # excluded from voxelization
    coll.objects.link(ob)
    return ob
