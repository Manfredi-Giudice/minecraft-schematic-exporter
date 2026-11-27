"""Non-destructive edits on the voxel grid: cropping, fragment removal,
surface flattening, corner smoothing and hollowing. All functions work on
dense (nx, ny, nz) grids."""

import numpy as np

# --------------------------------------------------------------------------
# Basic morphology


def _dilate1(a, r, axis):
    v = np.moveaxis(a, axis, 0)
    out = v.copy()
    for s in range(1, r + 1):
        out[s:] |= v[:-s]
        out[:-s] |= v[s:]
    return np.moveaxis(out, 0, axis)


def dilate(a, r):
    for axis in range(3):
        a = _dilate1(a, r, axis)
    return a


def _box_sum1(f, r, axis):
    """Sum over a window of 2r+1 voxels along an axis (outside the grid = 0),
    using cumulative sums and slice operations only."""
    def sl(a, b):
        idx = [slice(None)] * 3
        idx[axis] = slice(a, b)
        return tuple(idx)

    n = f.shape[axis]
    c = np.cumsum(f, axis=axis, dtype=np.float32)   # c[i] = sum of f[0..i]
    out = np.empty_like(c)
    if n <= r:
        out[...] = c[sl(n - 1, n)]
        return out
    out[sl(0, n - r)] = c[sl(r, n)]
    out[sl(n - r, n)] = c[sl(n - 1, n)]
    if n > r + 1:
        out[sl(r + 1, n)] -= c[sl(0, n - r - 1)]
    return out


def box_sum(f, r):
    for axis in range(3):
        f = _box_sum1(f, r, axis)
    return f


def _neighbors(occ, axis):
    """(neighbour in -axis, neighbour in +axis) occupied; outside the grid = empty."""
    v = np.moveaxis(occ, axis, 0)
    lo = np.zeros_like(v)
    hi = np.zeros_like(v)
    lo[1:] = v[:-1]
    hi[:-1] = v[1:]
    return np.moveaxis(lo, 0, axis), np.moveaxis(hi, 0, axis)


def thin_mask(occ):
    """Voxels only one block thick along at least one axis (walls, open surfaces):
    they are protected from smoothing, which would otherwise erase them."""
    thin = np.zeros_like(occ)
    for axis in range(3):
        lo, hi = _neighbors(occ, axis)
        thin |= occ & ~lo & ~hi
    return thin


def interior_mask(occ):
    """Voxels with all six faces covered (invisible)."""
    inner = occ.copy()
    for axis in range(3):
        lo, hi = _neighbors(occ, axis)
        inner &= lo & hi
    return inner


def exposed_mask(occ):
    return occ & ~interior_mask(occ)


# --------------------------------------------------------------------------
# Regions

def region_slices(dims, origin, vs, bounds):
    """Convert a world-space bounding box into grid slices."""
    if bounds is None:
        return None
    lo = np.floor((np.asarray(bounds[0]) - origin) / vs).astype(np.int64)
    hi = np.ceil((np.asarray(bounds[1]) - origin) / vs).astype(np.int64)
    lo = np.clip(lo, 0, dims)
    hi = np.clip(hi, 0, dims)
    return tuple(slice(int(a), int(b)) for a, b in zip(lo, hi))


def _apply(occ, region, pad, func):
    """Apply func to a sub-grid (with a `pad` margin of context) and write back
    only the part inside the region."""
    if region is None:
        return func(occ)
    if any(s.stop <= s.start for s in region):
        return occ
    outer = tuple(slice(max(0, s.start - pad), min(n, s.stop + pad))
                  for s, n in zip(region, occ.shape))
    inner = tuple(slice(s.start - o.start, s.stop - o.start) for s, o in zip(region, outer))
    new = func(occ[outer].copy())
    out = occ.copy()
    out[region] = new[inner]
    return out


# --------------------------------------------------------------------------
# Operations

def crop_percent(occ, lo_pct, hi_pct):
    """Keep only the part between the given percentages on each axis."""
    out = np.zeros_like(occ)
    sl = []
    for n, a, b in zip(occ.shape, lo_pct, hi_pct):
        a, b = sorted((a, b))
        sl.append(slice(int(np.floor(n * a / 100.0)), int(np.ceil(n * b / 100.0))))
    sl = tuple(sl)
    out[sl] = occ[sl]
    return out


def crop_box(occ, region):
    out = np.zeros_like(occ)
    if region is not None:
        out[region] = occ[region]
    return out


def smooth(occ, radius, region=None):
    """Round off corners and edges: blur the volume and threshold at 50%."""
    if radius <= 0:
        return occ

    pad = 2 * radius + 1

    def run(sub):
        # Work only on the occupied bounding box: blurring cannot add
        # blocks beyond the existing outline.
        ax = [np.flatnonzero(sub.any(axis=a)) for a in ((1, 2), (0, 2), (0, 1))]
        if not len(ax[0]):
            return sub
        box = tuple(slice(max(0, a[0] - pad), min(n, a[-1] + 1 + pad))
                    for a, n in zip(ax, sub.shape))
        part = sub[box]
        thin = thin_mask(part)
        # Double box average (triangular kernel), threshold at 50% of the total weight.
        f = box_sum(box_sum(part.astype(np.float32), radius), radius)
        out = np.zeros_like(sub)
        out[box] = (f >= 0.5 * float(2 * radius + 1) ** 6) | (part & thin)
        return out

    return _apply(occ, region, pad, run)


_DIRECTIONS = {"TOP": (2, False), "BOTTOM": (2, True), "POS_X": (0, False),
               "NEG_X": (0, True), "POS_Y": (1, False), "NEG_Y": (1, True)}


def _oriented(a, direction):
    axis, flip = _DIRECTIONS[direction]
    v = np.moveaxis(a, axis, 2)
    return v[:, :, ::-1] if flip else v


def _median_filter_2d(h, radius):
    """2D median that ignores empty columns (NaN)."""
    nx, ny = h.shape
    p = np.full((nx + 2 * radius, ny + 2 * radius), np.nan, dtype=np.float32)
    p[radius:radius + nx, radius:radius + ny] = h
    stack = [p[dx:dx + nx, dy:dy + ny]
             for dx in range(2 * radius + 1) for dy in range(2 * radius + 1)]
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            return np.nanmedian(np.stack(stack), axis=0)


def flatten(occ, direction, radius, step, region=None):
    """Flatten the surfaces facing `direction`: level the column heights with
    a median filter (removes bumps and dips) and, if step > 1, round them to
    terraces of `step` blocks."""
    if radius <= 0 and step <= 1:
        return occ

    def run(sub):
        out = sub.copy()
        v = _oriented(out, direction)
        n = v.shape[2]
        has = v.any(axis=2)
        if not has.any():
            return out
        top = (n - 1 - np.argmax(v[:, :, ::-1], axis=2)).astype(np.float32)
        h = np.where(has, top, np.nan)
        if radius > 0:
            h = _median_filter_2d(h, radius)
        if step > 1:
            base = np.nanmin(h)
            h = base + np.round((h - base) / step) * step
        new_top = np.clip(np.nan_to_num(np.round(h), nan=-1), -1, n - 1).astype(np.int64)
        new_top = np.where(has, new_top, -1)
        old_top = np.where(has, top, -1).astype(np.int64)
        k = np.arange(n)[None, None, :]
        remove = k > new_top[..., None]
        add = (k > old_top[..., None]) & (k <= new_top[..., None])
        v[...] = (v & ~remove) | add
        return out

    pad = max(radius, 0)
    return _apply(occ, region, pad, run)


def components(occ):
    """Label connected parts (6-connectivity). Returns (labels of the occupied
    voxels in flat order, size of each part). Works on vertical runs of voxels
    to reduce the number of nodes."""
    flat = occ.ravel()
    if not flat.any():
        return np.zeros(0, np.int64), np.zeros(0, np.int64)
    start = occ.copy()
    start[:, :, 1:] &= ~occ[:, :, :-1]
    run_id = np.cumsum(start.ravel(), dtype=np.int64).reshape(occ.shape) - 1
    nruns = int(run_id.ravel()[np.flatnonzero(flat)[-1]]) + 1

    edges = []
    for axis in (0, 1):
        a = np.moveaxis(occ, axis, 0)
        r = np.moveaxis(run_id, axis, 0)
        both = a[:-1] & a[1:]
        if both.any():
            e = np.stack([r[:-1][both], r[1:][both]], 1)
            edges.append(np.unique(e[:, 0] * nruns + e[:, 1]))
    parent = np.arange(nruns, dtype=np.int64)
    if edges:
        e = np.unique(np.concatenate(edges))
        ea, eb = e // nruns, e % nruns
        while True:
            pa, pb = parent[ea], parent[eb]
            lo, hi = np.minimum(pa, pb), np.maximum(pa, pb)
            m = lo != hi
            if not m.any():
                break
            np.minimum.at(parent, hi[m], lo[m])
            while True:
                pp = parent[parent]
                if np.array_equal(pp, parent):
                    break
                parent = pp
    labels = parent[run_id.ravel()[flat]]
    _, inv, sizes = np.unique(labels, return_inverse=True, return_counts=True)
    return inv.reshape(-1), sizes


def remove_fragments(occ, mode, min_size):
    """mode: 'SMALL' removes parts with fewer than min_size blocks,
    'LARGEST' keeps only the largest part."""
    if mode == "NONE" or not occ.any():
        return occ
    comp, sizes = components(occ)
    if mode == "LARGEST":
        keep = comp == np.argmax(sizes)
    else:
        keep = sizes[comp] >= min_size
    out = np.zeros_like(occ)
    out.ravel()[np.flatnonzero(occ.ravel())[keep]] = True
    return out


def hollow(occ):
    return occ & ~interior_mask(occ)


# --------------------------------------------------------------------------
# Colours of edited voxels

_SHIFTS = [(0, 1), (0, -1), (1, 1), (1, -1), (2, 1), (2, -1)]


def propagate_labels(labels, need, iterations):
    """Give the unlabelled voxels in `need` the label of the nearest neighbour
    that has one (grown for `iterations` steps)."""
    idx = np.argwhere(need)
    if len(idx) == 0:
        return labels
    lo = np.maximum(idx.min(0) - iterations, 0)
    hi = np.minimum(idx.max(0) + iterations + 1, labels.shape)
    box = tuple(slice(a, b) for a, b in zip(lo, hi))
    lab = labels[box].copy()
    nd0 = need[box] & (lab < 0)
    nd = nd0.copy()
    src = lab.copy()
    for _ in range(iterations):
        if not nd.any():
            break
        for axis, d in _SHIFTS:
            s = np.full_like(src, -1)
            dst = [slice(None)] * 3
            org = [slice(None)] * 3
            dst[axis] = slice(d, None) if d > 0 else slice(None, d)
            org[axis] = slice(None, -d) if d > 0 else slice(-d, None)
            s[tuple(dst)] = src[tuple(org)]
            take = (src < 0) & (s >= 0)
            src[take] = s[take]
        nd &= src < 0
    lab[nd0] = src[nd0]
    out = labels.copy()
    out[box] = lab
    return out


def process(solid, labels, p, dims, origin, vs):
    """Run the edit pipeline. `p` is a dict with the settings.
    Returns (final occupancy, final labels)."""
    occ = solid
    if p["crop"]:
        occ = crop_percent(occ, p["crop_min"], p["crop_max"])
        if p["crop_bounds"] is not None:
            occ = crop_box(occ, region_slices(dims, origin, vs, p["crop_bounds"]))
    before = occ
    if p["flatten_radius"] > 0 or p["flatten_step"] > 1:
        occ = flatten(occ, p["flatten_dir"], p["flatten_radius"], p["flatten_step"],
                      region_slices(dims, origin, vs, p["flatten_bounds"]))
    if p["smooth_radius"] > 0:
        occ = smooth(occ, p["smooth_radius"], region_slices(dims, origin, vs, p["smooth_bounds"]))
    if p["fragments"] != "NONE":
        occ = remove_fragments(occ, p["fragments"], p["fragments_min"])

    # Voxels added or exposed near the edits take the colour of the nearest
    # surface instead of the fill colour. Faces cut open by cropping keep
    # the interior block instead.
    if occ is not before:
        need = exposed_mask(occ) & ~exposed_mask(before) & (labels < 0)
        if need.any():
            reach = max(p["smooth_radius"] * 2, p["flatten_radius"], p["flatten_step"]) + 2
            labels = propagate_labels(labels, need, reach + 2)
    if p["hollow"]:
        occ = hollow(occ)
    return occ, labels
