"""Voxelization of Blender objects and colour sampling
(material base colour, image texture via UVs, or colour attribute)."""

import bpy
import numpy as np

from .palette import linear_to_srgb

SUPPORTED_TYPES = {"MESH", "CURVE", "SURFACE", "FONT", "META"}
NO_MATERIAL = "Nessun materiale"
DEFAULT_RGB = np.array([0.8, 0.8, 0.8], dtype=np.float32)
SAMPLE_STEP = 0.5          # surface sampling step, in voxels
MAX_TEXTURE_SIDE = 1024    # larger textures are downscaled for sampling
CHUNK_SAMPLES = 2_000_000


MAX_VOXELS = 200_000_000  # dense grid limit (memory)


class VoxelResult:
    """Voxelization result, in Blender's frame (X, Y, Z-up).
    Flat indices are (i * ny + j) * nz + k. `solid` is the dense (nx, ny, nz)
    grid of surface + interior of closed volumes."""

    def __init__(self, dims, origin, voxel_size, surf_idx, surf_rgb, surf_mat,
                 solid, mat_names):
        self.dims = dims
        self.origin = origin
        self.voxel_size = voxel_size
        self.surf_idx = surf_idx
        self.surf_rgb = surf_rgb
        self.surf_mat = surf_mat
        self.solid = solid
        self.mat_names = mat_names


# --------------------------------------------------------------------------
# Grid

def grid_spec(bmin, bmax, size, axis):
    """Compute (dims, origin, voxel_size) for the bounding box and requested
    size. `axis` is 'MAX', 'X', 'Y' or 'Z' (the axis `size` refers to)."""
    bmin = np.asarray(bmin, dtype=np.float64)
    ext = np.asarray(bmax, dtype=np.float64) - bmin
    ref = ext.max() if axis == "MAX" else ext["XYZ".index(axis)]
    if ref <= 1e-9:
        ref = ext.max()
    if ref <= 1e-9:
        ref = 1.0
    vs = ref / max(1, size)
    dims = np.maximum(1, np.ceil(ext / vs - 1e-6)).astype(np.int64)
    origin = bmin - (dims * vs - ext) / 2.0
    return tuple(int(d) for d in dims), origin, vs


def objects_bounds(objects):
    """World-space bounding box (quick estimate from bound_box)."""
    pts = []
    for ob in objects:
        mw = np.array(ob.matrix_world, dtype=np.float64)
        bb = np.array([c[:] for c in ob.bound_box], dtype=np.float64)
        pts.append(bb @ mw[:3, :3].T + mw[:3, 3])
    if not pts:
        return None
    pts = np.concatenate(pts)
    return pts.min(0), pts.max(0)


# --------------------------------------------------------------------------
# Colour sources

def _diffuse(mat):
    return linear_to_srgb(np.array(mat.diffuse_color[:3], dtype=np.float32))


def _shader_node(node_tree):
    outs = [n for n in node_tree.nodes if n.type == "OUTPUT_MATERIAL"]
    if not outs:
        return None
    out = next((n for n in outs if n.is_active_output), outs[0])
    sock = out.inputs.get("Surface")
    node = sock.links[0].from_node if sock and sock.is_linked else None
    # Walk through Mix/Add Shader nodes, taking the first linked shader.
    for _ in range(8):
        if node is None or node.type not in {"MIX_SHADER", "ADD_SHADER"}:
            break
        linked = [i for i in node.inputs if i.type == "SHADER" and i.is_linked]
        node = linked[0].links[0].from_node if linked else None
    return node


def material_source(mat):
    """Return ('flat', rgb) | ('image', bpy.types.Image) | ('vcol', name)."""
    if mat is None:
        return ("flat", DEFAULT_RGB)
    nt = mat.node_tree
    if nt is None:
        return ("flat", _diffuse(mat))
    shader = _shader_node(nt)
    if shader is None:
        return ("flat", _diffuse(mat))
    col_in = shader.inputs.get("Base Color") or shader.inputs.get("Color")
    if col_in is None:
        return ("flat", _diffuse(mat))
    if not col_in.is_linked:
        return ("flat", linear_to_srgb(np.array(col_in.default_value[:3], np.float32)))

    # Walk back through the nodes linked to the base colour.
    queue, seen = [col_in.links[0].from_node], set()
    while queue:
        node = queue.pop(0)
        if node.name in seen:
            continue
        seen.add(node.name)
        if node.type == "TEX_IMAGE" and node.image is not None:
            return ("image", node.image)
        if node.type == "VERTEX_COLOR":
            return ("vcol", node.layer_name)
        if node.type == "ATTRIBUTE":
            return ("vcol", node.attribute_name)
        if node.type == "RGB":
            return ("flat", linear_to_srgb(np.array(node.outputs[0].default_value[:3], np.float32)))
        for inp in node.inputs:
            if inp.is_linked:
                queue.append(inp.links[0].from_node)
    return ("flat", _diffuse(mat))


_image_cache = {}


def image_pixels(img):
    """sRGB pixels (h, w, 3) of the image, downscaled if needed."""
    key = (img.name, tuple(img.size))
    if key in _image_cache:
        return _image_cache[key]
    w, h = img.size
    if w == 0 or h == 0:
        _image_cache[key] = None
        return None
    src, tmp = img, None
    if max(w, h) > MAX_TEXTURE_SIDE:
        s = MAX_TEXTURE_SIDE / max(w, h)
        tmp = img.copy()
        tmp.scale(max(1, int(w * s)), max(1, int(h * s)))
        src = tmp
        w, h = src.size
    buf = np.empty(len(src.pixels), dtype=np.float32)
    src.pixels.foreach_get(buf)
    ch = len(buf) // (w * h)
    px = buf.reshape(h, w, ch)[..., :3].copy()
    if ch < 3:
        px = np.repeat(buf.reshape(h, w, ch)[..., :1], 3, axis=2)
    if src.is_float:
        px = linear_to_srgb(px)
    if tmp is not None:
        bpy.data.images.remove(tmp)
    _image_cache[key] = px
    return px


def clear_caches():
    _image_cache.clear()


def _sample_image(px, uv):
    h, w, _ = px.shape
    u = np.mod(uv[:, 0], 1.0)
    v = np.mod(uv[:, 1], 1.0)
    x = np.minimum((u * w).astype(np.int64), w - 1)
    y = np.minimum((v * h).astype(np.int64), h - 1)
    return px[y, x]


def _color_attribute(me, name):
    attrs = me.color_attributes
    attr = attrs.get(name) if name else None
    if attr is None:
        attr = attrs.active_color if hasattr(attrs, "active_color") else None
    if attr is None and len(attrs):
        attr = attrs[0]
    if attr is None or attr.domain not in {"POINT", "CORNER"}:
        return None, None
    buf = np.empty(len(attr.data) * 4, dtype=np.float32)
    try:
        attr.data.foreach_get("color_srgb", buf)
        rgb = buf.reshape(-1, 4)[:, :3]
    except (AttributeError, TypeError, RuntimeError):
        attr.data.foreach_get("color", buf)
        rgb = linear_to_srgb(buf.reshape(-1, 4)[:, :3])
    return rgb, attr.domain


# --------------------------------------------------------------------------
# Mesh extraction

def _extract(ob, depsgraph):
    eo = ob.evaluated_get(depsgraph)
    me = eo.to_mesh()
    try:
        if hasattr(me, "calc_loop_triangles"):
            me.calc_loop_triangles()
        nv, nt = len(me.vertices), len(me.loop_triangles)
        if nt == 0:
            return None
        co = np.empty(nv * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        mw = np.array(eo.matrix_world, dtype=np.float64)
        co = co.reshape(-1, 3).astype(np.float64) @ mw[:3, :3].T + mw[:3, 3]

        tv = np.empty(nt * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("vertices", tv)
        tl = np.empty(nt * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("loops", tl)
        tm = np.empty(nt, dtype=np.int32)
        me.loop_triangles.foreach_get("material_index", tm)

        uv = None
        if me.uv_layers.active is not None:
            uvbuf = np.empty(len(me.loops) * 2, dtype=np.float32)
            me.uv_layers.active.data.foreach_get("uv", uvbuf)
            uv = uvbuf.reshape(-1, 2)

        mats = [s.material for s in eo.material_slots]
        sources = [material_source(m) for m in mats]
        vcols = {}
        for src in sources:
            if src[0] == "vcol" and src[1] not in vcols:
                vcols[src[1]] = _color_attribute(me, src[1])
        return {
            "co": co, "tv": tv.reshape(-1, 3), "tl": tl.reshape(-1, 3), "tm": tm,
            "uv": uv, "mats": mats, "sources": sources, "vcols": vcols,
        }
    finally:
        eo.to_mesh_clear()


_bary_cache = {}


def _bary(n):
    w = _bary_cache.get(n)
    if w is None:
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
        mask = (i + j) <= n
        a, b = i[mask] / n, j[mask] / n
        w = np.stack([a, b, 1.0 - a - b], axis=1)
        _bary_cache[n] = w
    return w


# --------------------------------------------------------------------------
# Voxelization

def extract_meshes(objects, depsgraph):
    """Extract triangles, UVs and colour sources (reusable across sizes)."""
    clear_caches()
    meshes = [m for m in (_extract(ob, depsgraph) for ob in objects) if m is not None]
    if not meshes:
        raise ValueError(bpy.app.translations.pgettext_tip("No geometry found in the selected objects"))
    return meshes


def voxelize(meshes, size, axis, progress=None):
    all_co = np.concatenate([m["co"] for m in meshes])
    dims, origin, vs = grid_spec(all_co.min(0), all_co.max(0), size, axis)
    nx, ny, nz = dims
    if nx * ny * nz > MAX_VOXELS:
        raise ValueError(bpy.app.translations.pgettext_tip(
            "Grid too large ({}×{}×{}): reduce the size").format(nx, nz, ny))
    dims_arr = np.array(dims)

    mat_names, mat_lookup = [], {}

    def mat_id(mat):
        name = mat.name if mat is not None else NO_MATERIAL
        if name not in mat_lookup:
            mat_lookup[name] = len(mat_names)
            mat_names.append(name)
        return mat_lookup[name]

    parts = []  # (idx, rgb_sum, count, mat)

    def accumulate(points, rgb, mid):
        ijk = np.floor((points - origin) / vs).astype(np.int64)
        ijk = np.clip(ijk, 0, dims_arr - 1)
        flat = (ijk[:, 0] * ny + ijk[:, 1]) * nz + ijk[:, 2]
        u, inv = np.unique(flat, return_inverse=True)
        inv = inv.reshape(-1)
        cnt = np.bincount(inv, minlength=len(u)).astype(np.float64)
        sums = np.stack([np.bincount(inv, rgb[:, c], minlength=len(u)) for c in range(3)], 1)
        parts.append((u, sums, cnt, np.full(len(u), mid, dtype=np.int64)))

    total_tris = sum(len(m["tm"]) for m in meshes)
    done_tris = 0
    for m in meshes:
        tri = m["co"][m["tv"]]  # (T, 3, 3)
        edges = np.stack([np.linalg.norm(tri[:, 1] - tri[:, 0], axis=1),
                          np.linalg.norm(tri[:, 2] - tri[:, 1], axis=1),
                          np.linalg.norm(tri[:, 0] - tri[:, 2], axis=1)], 1).max(1)
        nsub = np.maximum(1, np.ceil(edges / (vs * SAMPLE_STEP))).astype(np.int64)
        nslots = len(m["mats"])
        for slot in np.unique(m["tm"]):
            if 0 <= slot < nslots:
                mat, src = m["mats"][slot], m["sources"][slot]
            else:
                mat, src = None, ("flat", DEFAULT_RGB)
            mid = mat_id(mat)
            kind = src[0]
            px = image_pixels(src[1]) if kind == "image" else None
            vcol = m["vcols"].get(src[1]) if kind == "vcol" else None
            if kind == "image" and (px is None or m["uv"] is None):
                kind = "flat"
                src = ("flat", px.reshape(-1, 3).mean(0) if px is not None else DEFAULT_RGB)
            if kind == "vcol" and (vcol is None or vcol[0] is None):
                kind, src = "flat", ("flat", _diffuse(mat) if mat else DEFAULT_RGB)

            tri_sel = np.nonzero(m["tm"] == slot)[0]
            for n in np.unique(nsub[tri_sel]):
                sel = tri_sel[nsub[tri_sel] == n]
                w = _bary(int(n))
                per = max(1, CHUNK_SAMPLES // len(w))
                for s in range(0, len(sel), per):
                    ch = sel[s:s + per]
                    pts = np.einsum("mk,tkc->tmc", w, tri[ch]).reshape(-1, 3)
                    if kind == "flat":
                        rgb = np.broadcast_to(np.asarray(src[1], np.float64), pts.shape)
                    elif kind == "image":
                        uv = np.einsum("mk,tkc->tmc", w, m["uv"][m["tl"][ch]]).reshape(-1, 2)
                        rgb = _sample_image(px, uv).astype(np.float64)
                    else:
                        cols, domain = vcol
                        corner = m["tv"][ch] if domain == "POINT" else m["tl"][ch]
                        rgb = np.einsum("mk,tkc->tmc", w, cols[corner]).reshape(-1, 3)
                    accumulate(pts, np.ascontiguousarray(rgb), mid)
            done_tris += len(tri_sel)
            if progress:
                progress(0.6 * done_tris / max(1, total_tris))

    # Reduction: average colour and dominant material per voxel.
    idx = np.concatenate([p[0] for p in parts])
    sums = np.concatenate([p[1] for p in parts])
    cnt = np.concatenate([p[2] for p in parts])
    mats = np.concatenate([p[3] for p in parts])
    nm = max(1, len(mat_names))
    uk, inv = np.unique(idx * nm + mats, return_inverse=True)
    inv = inv.reshape(-1)
    kcnt = np.bincount(inv, cnt)
    ksum = np.stack([np.bincount(inv, sums[:, c]) for c in range(3)], 1)
    kvox, kmat = uk // nm, uk % nm
    # The colour comes only from the voxel's dominant material: averaging
    # different materials at their border would create tints that don't exist.
    order = np.lexsort((kcnt, kvox))
    last = order[np.r_[np.nonzero(np.diff(kvox[order]))[0], len(order) - 1]]
    surf_idx = kvox[last]
    surf_mat = kmat[last]
    surf_rgb = ksum[last] / kcnt[last, None]

    solid = _fill_solid(meshes, dims, origin, vs)
    solid.ravel()[surf_idx] = True
    if progress:
        progress(1.0)
    return VoxelResult(dims, origin, vs, surf_idx, surf_rgb.astype(np.float32),
                       surf_mat.astype(np.int32), solid, mat_names)


def _pow2(n):
    return np.left_shift(1, np.ceil(np.log2(np.maximum(n, 1))).astype(np.int64))


def _fill_solid(meshes, dims, origin, vs):
    """Fill the interior of closed volumes with a parity test on vertical
    columns, rasterizing the triangles on the XY plane in vectorized form.
    Each object is handled separately, so an open surface (e.g. a ground
    plane) does not alter the intersection count of the others."""
    nx, ny, nz = dims
    ncols = nx * ny
    # Small jitter so rays don't pass exactly through grid-aligned edges.
    jx, jy = 1.37e-3, 2.11e-3
    keys, zs = [], []
    for oi, m in enumerate(meshes):
        tri = m["co"][m["tv"]]
        X = (tri[..., 0] - origin[0]) / vs - 0.5 - jx   # column i is centred at X = i
        Y = (tri[..., 1] - origin[1]) / vs - 0.5 - jy
        Z = (tri[..., 2] - origin[2]) / vs - 0.5        # voxel k is centred at Z = k
        det = (Y[:, 1] - Y[:, 2]) * (X[:, 0] - X[:, 2]) + (X[:, 2] - X[:, 1]) * (Y[:, 0] - Y[:, 2])
        imin = np.clip(np.ceil(X.min(1)), 0, nx).astype(np.int64)
        imax = np.clip(np.floor(X.max(1)), -1, nx - 1).astype(np.int64)
        jmin = np.clip(np.ceil(Y.min(1)), 0, ny).astype(np.int64)
        jmax = np.clip(np.floor(Y.max(1)), -1, ny - 1).astype(np.int64)
        w, h = imax - imin + 1, jmax - jmin + 1
        ok = (np.abs(det) > 1e-12) & (w > 0) & (h > 0)
        bw, bh = _pow2(w), _pow2(h)
        groups = np.unique(np.stack([bw[ok], bh[ok]], 1), axis=0) if ok.any() else []
        for gw, gh in groups:
            sel = np.nonzero(ok & (bw == gw) & (bh == gh))[0]
            oi_, oj_ = np.meshgrid(np.arange(gw), np.arange(gh), indexing="ij")
            oi_, oj_ = oi_.ravel(), oj_.ravel()
            per = max(1, 4_000_000 // len(oi_))
            for s in range(0, len(sel), per):
                t = sel[s:s + per]
                I = imin[t, None] + oi_[None]
                J = jmin[t, None] + oj_[None]
                inside = (I <= imax[t, None]) & (J <= jmax[t, None])
                x0, x1, x2 = (X[t, c, None] for c in range(3))
                y0, y1, y2 = (Y[t, c, None] for c in range(3))
                d = det[t, None]
                l0 = ((y1 - y2) * (I - x2) + (x2 - x1) * (J - y2)) / d
                l1 = ((y2 - y0) * (I - x2) + (x0 - x2) * (J - y2)) / d
                l2 = 1.0 - l0 - l1
                inside &= (l0 >= 0) & (l1 >= 0) & (l2 >= 0)
                z = l0 * Z[t, 0, None] + l1 * Z[t, 1, None] + l2 * Z[t, 2, None]
                keys.append(oi * ncols + (I * ny + J)[inside])
                zs.append(z[inside])
    if not keys:
        return np.zeros(dims, dtype=bool)
    keys = np.concatenate(keys)
    zs = np.concatenate(zs)
    order = np.lexsort((zs, keys))
    keys, zs = keys[order], zs[order]
    # Drop duplicate hits (ray exactly on a shared edge).
    dup = np.r_[False, (keys[1:] == keys[:-1]) & (np.diff(zs) < 1e-6)]
    keys, zs = keys[~dup], zs[~dup]
    n = len(keys)
    idx = np.arange(n)
    first = np.r_[True, keys[1:] != keys[:-1]]
    rank = idx - np.maximum.accumulate(np.where(first, idx, 0))
    a = np.nonzero((rank % 2 == 0) & (idx + 1 < n))[0]
    a = a[keys[a] == keys[np.minimum(a + 1, n - 1)]]
    k0 = np.clip(np.ceil(zs[a]), 0, nz).astype(np.int64)
    k1 = np.clip(np.floor(zs[a + 1]), -1, nz - 1).astype(np.int64)
    good = k1 >= k0
    col = keys[a][good] % ncols
    diff = np.zeros((ncols, nz + 1), dtype=np.int16)
    np.add.at(diff, (col, k0[good]), 1)
    np.add.at(diff, (col, k1[good] + 1), -1)
    return (np.cumsum(diff, axis=1, dtype=np.int16)[:, :nz] > 0).reshape(nx, ny, nz)
