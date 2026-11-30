"""Minecraft Schematic Exporter: turns 3D models into Minecraft schematics
(.schem) with adjustable size, cropping, flattening, smoothing and block
suggestions based on the model's colours."""

bl_info = {
    "name": "Minecraft Schematic Exporter",
    "author": "Manfredi Giudice",
    "version": (1, 2, 0),
    "blender": (4, 2, 0),
    "location": "3D Viewport > Sidebar (N) > Minecraft  |  File > Export > Minecraft Schematic",
    "description": "Turn 3D models into Minecraft schematics with blocks suggested from their colours",
    "category": "Import-Export",
}

import os

import bpy
import numpy as np
from bpy.app.handlers import persistent
from bpy.app.translations import pgettext_iface as iface_
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty,
                       FloatVectorProperty, IntProperty, PointerProperty,
                       StringProperty)
from bpy_extras.io_utils import ExportHelper

from . import nbt, palette, preview, processing, translations, voxelizer

# Messages shown in reports: pgettext_rpt exists from Blender 4.0 on.
rpt_ = getattr(bpy.app.translations, "pgettext_rpt", bpy.app.translations.pgettext_tip)

PREVIEW_NAME = "MC_Preview"
INTERIOR_KEY = "__interior__"
MC_MAX_HEIGHT = 384
DEFAULT_BLOCK = "stone"  # block used for every group when suggestions are off

# Recompute levels (each one includes the lower ones)
LEVEL_PROCESS, LEVEL_GROUPS, LEVEL_VOXELS, LEVEL_EXTRACT = 1, 2, 3, 4


class _Cache:
    """Working data (too large for Blender properties)."""
    meshes = None          # extracted geometry, reused when only the size changes
    mesh_sig = None
    vox = None             # voxelizer.VoxelResult
    vox_sig = None
    keys = []              # keys of the surface groups
    labels = None          # int16 grid: group index, -1 = interior
    occ = None             # final occupancy after the edits
    final_labels = None
    bbox = None            # (min, max) of the occupied indices
    manual = {}            # group key -> block picked by hand (kept across regrouping)
    error = ""


_suspend_updates = False
_pending = {"level": 0}


# --------------------------------------------------------------------------
# Utilities

def enabled_categories(s):
    return [c[0] for c in palette.CATEGORIES if getattr(s, f"use_{c[0]}")]


def _region_objects(s):
    return {ob for ob in (s.crop_object, s.flatten_object, s.smooth_object) if ob is not None}


def _valid(ob, regions):
    return (ob.type in voxelizer.SUPPORTED_TYPES and not ob.get("mc_preview")
            and ob not in regions and ob.visible_get())


def gather_objects(context):
    """Objects to convert. With "Selected only", if nothing in the selection can
    be converted (e.g. a region empty is selected to be moved) the objects of
    the last conversion are used."""
    s = context.scene.mc_schem
    regions = _region_objects(s)
    if not s.selected_only:
        return [ob for ob in context.view_layer.objects if _valid(ob, regions)]
    sel = [ob for ob in context.view_layer.objects.selected if _valid(ob, regions)]
    if sel:
        return sel
    names = [n for n in s.last_objects.split("\n") if n]
    objs = [context.view_layer.objects.get(n) for n in names]
    return [ob for ob in objs if ob is not None and _valid(ob, regions)]


def object_bounds(ob):
    """World-space bounding box; for empties, uses the display cube."""
    if ob is None:
        return None
    if ob.type == "EMPTY":
        d = ob.empty_display_size
        corners = np.array([(x, y, z) for x in (-d, d) for y in (-d, d) for z in (-d, d)])
        mw = np.array(ob.matrix_world, dtype=np.float64)
        pts = corners @ mw[:3, :3].T + mw[:3, 3]
        return pts.min(0), pts.max(0)
    return voxelizer.objects_bounds([ob])


def _mesh_signature(objects):
    return tuple(sorted((ob.name, tuple(round(v, 5) for row in ob.matrix_world for v in row))
                        for ob in objects))


def _block_name(block_id):
    return iface_(palette.BLOCK_NAMES.get(block_id, block_id))


def _group_label(g):
    """Group label in the interface language (material names stay as they are)."""
    if g.key == INTERIOR_KEY:
        return iface_("Interior fill")
    if g.key.startswith("blk:"):
        return iface_("Colour ≈ {}").format(_block_name(g.key[4:]))
    if g.label == voxelizer.NO_MATERIAL:
        return iface_(g.label)
    return g.label


def _tag_redraw():
    wm = bpy.context.window_manager
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


# --------------------------------------------------------------------------
# Pipeline: extraction -> voxels -> groups -> edits -> preview

def stage_voxelize(context, force_extract=False, progress=None):
    s = context.scene.mc_schem
    objects = gather_objects(context)
    if not objects:
        raise ValueError(rpt_("Select at least one mesh object to convert"))
    sig = _mesh_signature(objects)
    if force_extract or _Cache.meshes is None or sig != _Cache.mesh_sig:
        _Cache.meshes = voxelizer.extract_meshes(objects, context.evaluated_depsgraph_get())
        _Cache.mesh_sig = sig
    _Cache.vox = voxelizer.voxelize(_Cache.meshes, s.size, s.size_axis, progress)
    _Cache.vox_sig = (sig, s.size, s.size_axis)
    names = "\n".join(ob.name for ob in objects)
    if s.last_objects != names:
        s.last_objects = names
    stage_groups(context)


def stage_groups(context):
    rebuild_groups(context.scene.mc_schem)
    stage_process(context)


def pipeline_params(s):
    return {
        "crop": s.use_crop,
        "crop_min": tuple(s.crop_min), "crop_max": tuple(s.crop_max),
        "crop_bounds": object_bounds(s.crop_object) if s.use_crop else None,
        "flatten_radius": s.flatten_radius if s.use_flatten else 0,
        "flatten_step": s.flatten_step if s.use_flatten else 1,
        "flatten_dir": s.flatten_dir,
        "flatten_bounds": object_bounds(s.flatten_object),
        "smooth_radius": s.smooth_radius if s.use_smooth else 0,
        "smooth_bounds": object_bounds(s.smooth_object),
        "fragments": s.fragments_mode, "fragments_min": s.fragments_min,
        "hollow": s.fill_mode == "HOLLOW",
    }


def stage_process(context):
    s = context.scene.mc_schem
    vox = _Cache.vox
    if vox is None:
        return
    occ, labels = processing.process(vox.solid, _Cache.labels, pipeline_params(s),
                                     np.array(vox.dims), vox.origin, vox.voxel_size)
    _Cache.occ, _Cache.final_labels = occ, labels
    ax = [np.flatnonzero(occ.any(axis=a)) for a in ((1, 2), (0, 2), (0, 1))]
    if len(ax[0]):
        _Cache.bbox = (np.array([a[0] for a in ax]), np.array([a[-1] for a in ax]))
    else:
        _Cache.bbox = None
    update_counts(s)
    refresh_preview(context)
    _Cache.error = ""


def run_full(context, level=LEVEL_EXTRACT, progress=None):
    if level >= LEVEL_VOXELS or _Cache.vox is None:
        stage_voxelize(context, force_extract=level >= LEVEL_EXTRACT, progress=progress)
    elif level >= LEVEL_GROUPS:
        stage_groups(context)
    else:
        stage_process(context)


def ensure_current(context):
    """Before exporting: recompute whatever is out of date."""
    s = context.scene.mc_schem
    objects = gather_objects(context)
    sig = (_mesh_signature(objects), s.size, s.size_axis)
    if _Cache.vox is None or _Cache.meshes is None or sig != _Cache.vox_sig:
        stage_voxelize(context)
    elif not len(s.groups):
        stage_groups(context)
    else:
        stage_process(context)


# --------------------------------------------------------------------------
# Live update

def request_update(level):
    _pending["level"] = max(_pending["level"], level)
    if not bpy.app.timers.is_registered(_update_timer):
        bpy.app.timers.register(_update_timer, first_interval=0.02)


def _update_timer():
    level, _pending["level"] = _pending["level"], 0
    if level:
        try:
            run_full(bpy.context, level)
        except Exception as exc:  # noqa: BLE001 - the error is shown in the panel
            _Cache.error = str(exc)
        _tag_redraw()
    return None


def _live(level):
    def update(self, context):
        if self.live_update:
            request_update(level)
    return update


@persistent
def _on_depsgraph_update(scene, depsgraph):
    s = scene.mc_schem
    regions = {ob.name for ob in _region_objects(s)}
    for u in depsgraph.updates:
        idd = u.id
        if isinstance(idd, bpy.types.Object):
            if idd.get("mc_preview"):
                continue
            if idd.name in regions:
                if s.live_update and _Cache.vox is not None:
                    request_update(LEVEL_PROCESS)
            elif u.is_updated_geometry or u.is_updated_transform:
                _Cache.meshes = None
        elif isinstance(idd, (bpy.types.Material, bpy.types.Image)):
            if idd.name != preview.PREVIEW_MATERIAL:
                _Cache.meshes = None


# --------------------------------------------------------------------------
# Groups and suggestions

def rebuild_groups(s):
    """Rebuild the groups (by material or by colour) with suggested blocks,
    keeping the user's manual choices when the key still exists.
    With suggestions off, there is one group per material, all set to the
    default block until the user picks one."""
    global _suspend_updates
    res = _Cache.vox
    if res is None:
        return
    cand = palette.candidate_indices(enabled_categories(s))
    for g in s.groups:
        if g.user_set:
            _Cache.manual[g.key] = g.block
    overrides = _Cache.manual
    rgb = res.surf_rgb
    entries = []  # (key, label, avg_rgb, count, suggestions)

    if not s.suggest_blocks or s.color_mode == "MATERIAL":
        default = [palette.BLOCK_INDEX[DEFAULT_BLOCK]]
        uniq, inv = np.unique(res.surf_mat, return_inverse=True)
        for gi, mid in enumerate(uniq):
            sel = inv == gi
            avg = rgb[sel].mean(0)
            if s.suggest_blocks:
                sug = palette.nearest_blocks(avg[None], cand, 4)[0]
            else:
                sug = default
            entries.append((f"mat:{res.mat_names[mid]}", res.mat_names[mid], avg,
                            int(sel.sum()), list(sug)))
    else:
        best = palette.nearest_blocks(rgb, cand, 1)[:, 0]
        uniq, inv = np.unique(best, return_inverse=True)
        for gi, bi in enumerate(uniq):
            sel = inv == gi
            avg = rgb[sel].mean(0)
            alts = [b for b in palette.nearest_blocks(avg[None], cand, 4)[0] if b != bi][:3]
            entries.append((f"blk:{palette.BLOCK_IDS[bi]}",
                            f"Colour ≈ {palette.BLOCK_NAMES[palette.BLOCK_IDS[bi]]}",
                            avg, int(sel.sum()), [bi] + alts))
    inv = inv.reshape(-1)
    _Cache.keys = [e[0] for e in entries]
    labels = np.full(res.dims, -1, dtype=np.int16)
    labels.ravel()[res.surf_idx] = inv.astype(np.int16)
    _Cache.labels = labels

    _suspend_updates = True
    try:
        for i in reversed(range(len(s.groups))):
            if s.groups[i].key != INTERIOR_KEY:
                s.groups.remove(i)
        for key, label, avg, count, sug in sorted(entries, key=lambda e: -e[3]):
            g = s.groups.add()
            g.key, g.label, g.count = key, label, count
            g.color = tuple(float(c) for c in avg)
            g.suggested = palette.BLOCK_IDS[sug[0]]
            g.alternatives = ",".join(palette.BLOCK_IDS[b] for b in sug[1:])
            g.block = overrides.get(key, g.suggested)
            g.user_set = key in overrides
            g.block_color = tuple(palette.BLOCK_RGB[palette.BLOCK_INDEX[g.block]])
        for i, g in enumerate(s.groups):
            if g.key == INTERIOR_KEY:
                s.groups.move(i, len(s.groups) - 1)
                break
    finally:
        _suspend_updates = False
    s.groups_index = min(s.groups_index, max(0, len(s.groups) - 1))


def update_counts(s):
    """Update the block count per group after the edits and add/remove the
    interior fill group."""
    global _suspend_updates
    vals = _Cache.final_labels[_Cache.occ].astype(np.int64) + 1
    counts = np.bincount(vals, minlength=len(_Cache.keys) + 1)
    by_key = {k: int(counts[i + 1]) for i, k in enumerate(_Cache.keys)}
    _suspend_updates = True
    try:
        interior_at = None
        for i, g in enumerate(s.groups):
            if g.key == INTERIOR_KEY:
                interior_at = i
            else:
                g.count = by_key.get(g.key, 0)
        if counts[0] > 0:
            if interior_at is None:
                weights = {}
                for g in s.groups:
                    weights[g.block] = weights.get(g.block, 0) + g.count
                main = max(weights, key=weights.get) if weights else "stone"
                alts = [b for b in ("stone", "cobblestone", "dirt") if b != main][:3]
                g = s.groups.add()
                g.key, g.label = INTERIOR_KEY, "Interior fill"
                g.suggested, g.alternatives = main, ",".join(alts)
                g.block = main
                g.block_color = tuple(palette.BLOCK_RGB[palette.BLOCK_INDEX[main]])
                g.color = g.block_color
                g.user_set = False
            else:
                g = s.groups[interior_at]
            g.count = int(counts[0])
        elif interior_at is not None:
            s.groups.remove(interior_at)
    finally:
        _suspend_updates = False
    s.groups_index = min(s.groups_index, max(0, len(s.groups) - 1))


def block_grid(s):
    """Grid (nx, ny, nz) with palette index + 1 for each voxel (0 = air)."""
    by_key = {g.key: palette.BLOCK_INDEX[g.block] for g in s.groups}
    stone = palette.BLOCK_INDEX["stone"]
    lut = np.array([by_key.get(INTERIOR_KEY, stone)]
                   + [by_key.get(k, stone) for k in _Cache.keys], dtype=np.uint8) + 1
    grid = np.zeros(_Cache.occ.shape, dtype=np.uint8)
    occ = _Cache.occ
    grid[occ] = lut[_Cache.final_labels[occ].astype(np.int64) + 1]
    return grid


def refresh_preview(context):
    s = context.scene.mc_schem
    res = _Cache.vox
    if res is None or _Cache.occ is None:
        return None
    if not s.show_preview:
        preview.remove_preview(PREVIEW_NAME)
        return None
    offset = np.zeros(3)
    if s.preview_side_by_side:
        offset[0] = res.dims[0] * res.voxel_size * 1.1 + res.voxel_size
    return preview.build_preview(context, PREVIEW_NAME, block_grid(s),
                                 res.origin, res.voxel_size, offset)


# --------------------------------------------------------------------------
# Property callbacks

def _on_block_change(self, context):
    self.block_color = tuple(palette.BLOCK_RGB[palette.BLOCK_INDEX[self.block]])
    if not _suspend_updates:
        self.user_set = self.block != self.suggested
        if not self.user_set:
            _Cache.manual.pop(self.key, None)
        if context.scene.mc_schem.live_update and _Cache.occ is not None:
            refresh_preview(context)


def _on_palette_change(self, context):
    if _Cache.vox is not None:
        request_update(LEVEL_GROUPS)


def _on_preview_toggle(self, context):
    if _Cache.occ is not None:
        refresh_preview(context)
    elif not self.show_preview:
        preview.remove_preview(PREVIEW_NAME)


def _on_live_toggle(self, context):
    if self.live_update:
        request_update(LEVEL_VOXELS)


# --------------------------------------------------------------------------
# Properties

class MCS_BlockGroup(bpy.types.PropertyGroup):
    key: StringProperty()
    label: StringProperty()
    count: IntProperty()
    color: FloatVectorProperty(name="Model colour", subtype="COLOR_GAMMA",
                               size=3, min=0.0, max=1.0)
    block_color: FloatVectorProperty(name="Block colour", subtype="COLOR_GAMMA",
                                     size=3, min=0.0, max=1.0)
    block: EnumProperty(name="Block", items=palette.ENUM_ITEMS, default="stone",
                        update=_on_block_change)
    suggested: StringProperty()
    alternatives: StringProperty()
    user_set: BoolProperty()


def _category_props():
    return {f"use_{cid}": BoolProperty(name=label, description=desc,
                                       default=(cid != "mineral"), update=_on_palette_change)
            for cid, label, desc in palette.CATEGORIES}


_DIR_ITEMS = [
    ("TOP", "Top", "Flatten upward-facing surfaces (roofs, terrain)"),
    ("BOTTOM", "Bottom", "Flatten downward-facing surfaces (base)"),
    ("POS_X", "+X", "Surfaces facing +X"),
    ("NEG_X", "-X", "Surfaces facing -X"),
    ("POS_Y", "+Y", "Surfaces facing +Y"),
    ("NEG_Y", "-Y", "Surfaces facing -Y"),
]

_process = _live(LEVEL_PROCESS)
_voxels = _live(LEVEL_VOXELS)

MCS_Settings = type("MCS_Settings", (bpy.types.PropertyGroup,), {"__annotations__": {
    # Size
    "size": IntProperty(
        name="Blocks", description="Number of blocks along the reference axis "
        "(drag the slider, or click and type a value)",
        default=64, min=1, max=4096, soft_min=4, soft_max=1024, update=_voxels),
    "size_axis": EnumProperty(
        name="Applies to", items=[
            ("MAX", "Longest side", "The size applies to the longest side of the model"),
            ("X", "Width X", "The size applies to the X axis"),
            ("Y", "Depth Y", "The size applies to the Y axis"),
            ("Z", "Height", "The size applies to the height (Blender Z axis, Minecraft Y)"),
        ], default="MAX", update=_voxels),
    "fill_mode": EnumProperty(
        name="Interior", items=[
            ("SOLID", "Solid", "Fill the inside of closed volumes"),
            ("HOLLOW", "Hollow", "Remove the hidden blocks inside: far fewer blocks"),
        ], default="HOLLOW", update=_process),
    "selected_only": BoolProperty(
        name="Selected only", default=True, update=_live(LEVEL_EXTRACT),
        description="Convert only the selected objects (otherwise all visible ones)"),
    "live_update": BoolProperty(
        name="Live", default=True, update=_on_live_toggle,
        description="Update the schematic and preview while you change the settings"),

    # Cutting
    "use_crop": BoolProperty(name="Crop", default=False, update=_process,
                             description="Cut away everything outside the chosen range"),
    "crop_min": FloatVectorProperty(
        name="From", subtype="XYZ", size=3, default=(0, 0, 0), min=0, max=100,
        precision=0, update=_process, description="Start of the part to keep (% per axis)"),
    "crop_max": FloatVectorProperty(
        name="To", subtype="XYZ", size=3, default=(100, 100, 100), min=0, max=100,
        precision=0, update=_process, description="End of the part to keep (% per axis)"),
    "crop_object": PointerProperty(
        name="Keep region", type=bpy.types.Object, update=_process,
        description="Keep only the blocks inside this object (a cube empty is recommended)"),
    "fragments_mode": EnumProperty(
        name="Fragments", items=[
            ("NONE", "Keep all", "Remove nothing"),
            ("SMALL", "Remove small", "Remove detached parts smaller than the threshold"),
            ("LARGEST", "Largest only", "Keep only the largest connected part"),
        ], default="NONE", update=_process),
    "fragments_min": IntProperty(
        name="Threshold", default=20, min=1, soft_max=2000, update=_process,
        description="Detached parts with fewer blocks than this are removed"),

    # Shape
    "use_flatten": BoolProperty(name="Flatten", default=False, update=_process,
                                description="Make the surfaces facing one direction flat"),
    "flatten_dir": EnumProperty(name="Direction", items=_DIR_ITEMS, default="TOP", update=_process),
    "flatten_radius": IntProperty(
        name="Levelling", default=2, min=0, max=16, update=_process,
        description="Radius in blocks: removes bumps and dips smaller than this"),
    "flatten_step": IntProperty(
        name="Terraces", default=1, min=1, max=32, update=_process,
        description="Round heights to multiples of this value (1 = off)"),
    "flatten_object": PointerProperty(
        name="Only in", type=bpy.types.Object, update=_process,
        description="Apply only inside this object (empty = the whole model)"),
    "use_smooth": BoolProperty(name="Smooth corners", default=False, update=_process,
                               description="Round off sharp corners and edges"),
    "smooth_radius": IntProperty(
        name="Strength", default=1, min=1, max=8, update=_process,
        description="Smoothing radius in blocks"),
    "smooth_object": PointerProperty(
        name="Only in", type=bpy.types.Object, update=_process,
        description="Apply only inside this object (empty = the whole model)"),

    # Blocks
    "suggest_blocks": BoolProperty(
        name="Suggest blocks from colours", default=False, update=_on_palette_change,
        description="Pick blocks automatically from the model's colours. When off, every "
        "material starts as Stone and you choose the blocks yourself"),
    "color_mode": EnumProperty(
        name="Assign", items=[
            ("COLOR", "By colour", "One block per colour area (good for textures and vertex colours)"),
            ("MATERIAL", "By material", "One block per material of the model"),
        ], default="COLOR", update=_on_palette_change),

    # Preview and export
    "show_preview": BoolProperty(
        name="Show preview", default=True, update=_on_preview_toggle,
        description="Create an object with the coloured blocks in the scene"),
    "preview_side_by_side": BoolProperty(
        name="Beside model", default=True, update=_on_preview_toggle,
        description="Place the preview next to the model instead of on top of it"),
    "author": StringProperty(name="Author", description="Author stored in the schematic metadata"),
    "last_objects": StringProperty(options={"HIDDEN"}),
    "groups": CollectionProperty(type=MCS_BlockGroup),
    "groups_index": IntProperty(),
    **_category_props(),
}})


# --------------------------------------------------------------------------
# Operators

class MCS_OT_analyze(bpy.types.Operator):
    bl_idname = "mc_schem.analyze"
    bl_label = "Convert / Update"
    bl_description = "Voxelize the model, suggest blocks and build the preview"
    bl_options = {"REGISTER"}

    def execute(self, context):
        wm = context.window_manager
        wm.progress_begin(0, 100)
        try:
            run_full(context, LEVEL_EXTRACT, lambda f: wm.progress_update(int(f * 100)))
        except ValueError as exc:
            _Cache.error = str(exc)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        finally:
            wm.progress_end()
        self.report({"INFO"}, _summary(context.scene.mc_schem))
        return {"FINISHED"}


class MCS_OT_add_region(bpy.types.Operator):
    bl_idname = "mc_schem.add_region"
    bl_label = "Add region"
    bl_description = "Add a cube empty to move and scale to mark out the region"
    bl_options = {"REGISTER", "UNDO"}

    target: EnumProperty(items=[("CROP", "Crop", ""), ("FLATTEN", "Flatten", ""),
                                ("SMOOTH", "Smooth", "")])

    def execute(self, context):
        s = context.scene.mc_schem
        objects = gather_objects(context)
        b = voxelizer.objects_bounds(objects) if objects else None
        if b is None:
            center, half = np.zeros(3), np.ones(3)
        else:
            center, half = (b[0] + b[1]) / 2, np.maximum((b[1] - b[0]) / 2, 1e-3)
        if self.target == "CROP":
            half = half * 1.02
        else:
            half = half * 0.5
            if self.target == "FLATTEN":
                center = center.copy()
                center[2] += half[2]  # upper half of the model
        names = {"CROP": "MC_Region_Crop", "FLATTEN": "MC_Region_Flatten",
                 "SMOOTH": "MC_Region_Smooth"}
        ob = bpy.data.objects.new(names[self.target], None)
        ob.empty_display_type = "CUBE"
        ob.empty_display_size = 1.0
        ob.location = tuple(center)
        ob.scale = tuple(half)
        context.scene.collection.objects.link(ob)
        setattr(s, {"CROP": "crop_object", "FLATTEN": "flatten_object",
                    "SMOOTH": "smooth_object"}[self.target], ob)
        if self.target == "CROP":
            s.use_crop = True
        elif self.target == "FLATTEN":
            s.use_flatten = True
        else:
            s.use_smooth = True
        if objects:
            s.last_objects = "\n".join(o.name for o in objects)
        # Select the region so it can be moved/scaled right away (G / S):
        # the model stays the one from the last conversion.
        for o in context.selected_objects:
            o.select_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob
        return {"FINISHED"}


class MCS_OT_update_preview(bpy.types.Operator):
    bl_idname = "mc_schem.update_preview"
    bl_label = "Update preview"
    bl_description = "Rebuild the preview with the chosen blocks"

    def execute(self, context):
        if _Cache.occ is None:
            return bpy.ops.mc_schem.analyze()
        refresh_preview(context)
        return {"FINISHED"}


class MCS_OT_set_block(bpy.types.Operator):
    bl_idname = "mc_schem.set_block"
    bl_label = "Use this block"
    bl_description = "Assign the suggested block to the group"
    bl_options = {"INTERNAL", "UNDO"}

    index: IntProperty()
    block: StringProperty()

    def execute(self, context):
        s = context.scene.mc_schem
        if 0 <= self.index < len(s.groups) and self.block in palette.BLOCK_INDEX:
            s.groups[self.index].block = self.block
            refresh_preview(context)
        return {"FINISHED"}


class MCS_OT_reset_blocks(bpy.types.Operator):
    bl_idname = "mc_schem.reset_blocks"
    bl_label = "Reset suggestions"
    bl_description = "Discard manual choices and go back to the suggested blocks"
    bl_options = {"UNDO"}

    def execute(self, context):
        s = context.scene.mc_schem
        _Cache.manual.clear()
        for g in s.groups:
            g.block = g.suggested
            g.user_set = False
        refresh_preview(context)
        return {"FINISHED"}


class MCS_OT_export(bpy.types.Operator, ExportHelper):
    bl_idname = "mc_schem.export"
    bl_label = "Export schematic"
    bl_description = "Save the schematic as .schem (WorldEdit / Litematica)"

    filename_ext = ".schem"
    filter_glob: StringProperty(default="*.schem", options={"HIDDEN"})
    write_material_list: BoolProperty(
        name="Material list (.txt)", default=True,
        description="Save the list of required blocks next to the schematic")

    def execute(self, context):
        s = context.scene.mc_schem
        try:
            ensure_current(context)
        except ValueError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if _Cache.bbox is None:
            self.report({"ERROR"}, rpt_("The schematic is empty: check cropping and fragments"))
            return {"CANCELLED"}

        # Automatically trim the empty space around the structure.
        lo, hi = _Cache.bbox
        grid = block_grid(s)[lo[0]:hi[0] + 1, lo[1]:hi[1] + 1, lo[2]:hi[2] + 1]
        used = np.unique(grid[grid > 0]).astype(np.int64) - 1
        mc_palette = ["minecraft:air"] + [f"minecraft:{palette.BLOCK_IDS[b]}" for b in used]
        lut = np.zeros(len(palette.BLOCKS) + 1, dtype=np.int32)
        lut[used + 1] = np.arange(1, len(used) + 1)
        # Blender (X, Y, Z-up) -> Minecraft (X, Y-up, Z = -Blender Y), order [y][z][x]
        mc = lut[grid].transpose(2, 1, 0)[:, ::-1, :]
        name = os.path.splitext(os.path.basename(self.filepath))[0]
        nbt.write_sponge_schematic(self.filepath, np.ascontiguousarray(mc), mc_palette,
                                   name=name, author=s.author)

        if self.write_material_list:
            self._write_list(grid, used, os.path.splitext(self.filepath)[0] + "_materials.txt")
        h, l, w = mc.shape
        self.report({"INFO"}, rpt_("Schematic saved: {}×{}×{}, {} blocks").format(
            w, h, l, int((grid > 0).sum())))
        return {"FINISHED"}

    @staticmethod
    def _write_list(grid, used, path):
        counts = np.bincount(grid.ravel(), minlength=len(palette.BLOCKS) + 1)
        rows = sorted(((int(counts[b + 1]), palette.BLOCK_IDS[b]) for b in used), reverse=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("Required blocks\n===============\n\n")
            for n, bid in rows:
                stacks, rest = divmod(n, 64)
                f.write(f"{_block_name(bid):<32} minecraft:{bid:<28} {n:>8}  "
                        f"({stacks} stack + {rest})\n")
            f.write(f"\nTotal: {sum(r[0] for r in rows)} blocks\n")


def _summary(s):
    if _Cache.bbox is None:
        return iface_("Empty schematic")
    lo, hi = _Cache.bbox
    w, l, h = (hi - lo + 1)
    return iface_("{}×{}×{} blocks, {} filled, {} groups").format(
        w, h, l, int(_Cache.occ.sum()), len(s.groups))


# --------------------------------------------------------------------------
# Interface

class MCS_UL_groups(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        sw = row.row(align=True)
        sw.scale_x = 0.3
        sw.prop(item, "color", text="")
        sw.prop(item, "block_color", text="")
        row.label(text=f"{_group_label(item)} ({item.count})", translate=False,
                  icon="MODIFIER_ON" if item.user_set else "NONE")
        row.prop(item, "block", text="")

    def filter_items(self, context, data, propname):
        # Hide groups left with no blocks after cropping or smoothing.
        items = getattr(data, propname)
        return [self.bitflag_filter_item if it.count > 0 else 0 for it in items], []


class _MCSPanel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Minecraft"


class MCS_PT_main(_MCSPanel, bpy.types.Panel):
    bl_label = "Minecraft Schematic"
    bl_idname = "MCS_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mc_schem
        objects = gather_objects(context)

        row = layout.row(align=True)
        row.prop(s, "selected_only")
        row.prop(s, "live_update", toggle=True, icon="PLAY" if s.live_update else "PAUSE")
        if not objects:
            layout.label(text="No mesh object selected", icon="ERROR")
        else:
            layout.label(text=iface_("{} objects to convert").format(len(objects)),
                         translate=False, icon="MESH_DATA")

        box = layout.box()
        box.label(text="In-game size", icon="FULLSCREEN_ENTER")
        row = box.row(align=True)
        row.prop(s, "size", slider=True)
        field = row.row(align=True)
        field.scale_x = 0.55
        field.prop(s, "size", text="")
        box.prop(s, "size_axis")
        bounds = voxelizer.objects_bounds(objects) if objects else None
        if bounds is not None:
            (nx, ny, nz), _o, vs = voxelizer.grid_spec(bounds[0], bounds[1], s.size, s.size_axis)
            col = box.column(align=True)
            col.label(text=iface_("Grid: {} × {} × {} (W × H × D)").format(nx, nz, ny), translate=False)
            col.label(text=iface_("1 block = {:.3g} Blender units").format(vs), translate=False)
            if nz > MC_MAX_HEIGHT:
                col.label(text=iface_("Height exceeds the Minecraft limit ({})").format(MC_MAX_HEIGHT),
                          translate=False, icon="ERROR")
            if nx * ny * nz > voxelizer.MAX_VOXELS:
                col.label(text="Too large: reduce the size", icon="CANCEL")
            elif nx * ny * nz > 40_000_000:
                col.label(text="Large structure: updates will be slow", icon="INFO")
        box.row().prop(s, "fill_mode", expand=True)

        row = layout.row()
        row.scale_y = 1.4
        row.operator(MCS_OT_analyze.bl_idname, icon="FILE_REFRESH")
        if _Cache.error:
            layout.label(text=_Cache.error, translate=False, icon="ERROR")
        elif _Cache.occ is not None:
            layout.label(text=iface_("Result: {}").format(_summary(s)), translate=False, icon="CHECKMARK")


def _region_row(layout, s, prop, target):
    row = layout.row(align=True)
    row.prop(s, prop)
    op = row.operator(MCS_OT_add_region.bl_idname, text="", icon="ADD")
    op.target = target


class MCS_PT_cut(_MCSPanel, bpy.types.Panel):
    bl_label = "Trim"
    bl_idname = "MCS_PT_cut"
    bl_parent_id = "MCS_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mc_schem
        box = layout.box()
        box.prop(s, "use_crop")
        col = box.column()
        col.enabled = s.use_crop
        row = col.row()
        row.column(align=True).prop(s, "crop_min")
        row.column(align=True).prop(s, "crop_max")
        _region_row(col, s, "crop_object", "CROP")

        box = layout.box()
        box.label(text="Detached parts", icon="STICKY_UVS_DISABLE")
        box.prop(s, "fragments_mode", text="")
        if s.fragments_mode == "SMALL":
            box.prop(s, "fragments_min")
        layout.label(text="Empty space around the model is trimmed on export", icon="INFO")


class MCS_PT_shape(_MCSPanel, bpy.types.Panel):
    bl_label = "Shape"
    bl_idname = "MCS_PT_shape"
    bl_parent_id = "MCS_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mc_schem
        box = layout.box()
        box.prop(s, "use_flatten")
        col = box.column()
        col.enabled = s.use_flatten
        col.prop(s, "flatten_dir")
        col.prop(s, "flatten_radius", slider=True)
        col.prop(s, "flatten_step")
        _region_row(col, s, "flatten_object", "FLATTEN")

        box = layout.box()
        box.prop(s, "use_smooth")
        col = box.column()
        col.enabled = s.use_smooth
        col.prop(s, "smooth_radius", slider=True)
        _region_row(col, s, "smooth_object", "SMOOTH")


class MCS_PT_blocks(_MCSPanel, bpy.types.Panel):
    bl_label = "Blocks"
    bl_idname = "MCS_PT_blocks"
    bl_parent_id = "MCS_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mc_schem
        layout.prop(s, "suggest_blocks")
        if s.suggest_blocks:
            layout.row().prop(s, "color_mode", expand=True)
            flow = layout.grid_flow(columns=2, even_columns=True, align=True)
            for cid, _label, _desc in palette.CATEGORIES:
                flow.prop(s, f"use_{cid}", toggle=True)
        if not len(s.groups):
            layout.label(text="Press Convert to see the suggested blocks" if s.suggest_blocks
                         else "Press Convert to see the materials", icon="INFO")
            return
        layout.template_list("MCS_UL_groups", "", s, "groups", s, "groups_index", rows=5)
        if 0 <= s.groups_index < len(s.groups):
            g = s.groups[s.groups_index]
            sub = layout.box()
            sub.label(text=_group_label(g), translate=False, icon="MATERIAL")
            sub.prop(g, "block")
            if s.suggest_blocks:
                sub.label(text="Suggested blocks:")
                col = sub.column(align=True)
                for bid in [g.suggested] + [b for b in g.alternatives.split(",") if b]:
                    if g.key == INTERIOR_KEY:
                        text = _block_name(bid)
                    else:
                        de = palette.delta_e(g.color[:], palette.BLOCK_RGB[palette.BLOCK_INDEX[bid]])
                        fmt = "{}  (best, ΔE {:.0f})" if bid == g.suggested else "{}  (ΔE {:.0f})"
                        text = iface_(fmt).format(_block_name(bid), de)
                    op = col.operator(MCS_OT_set_block.bl_idname, text=text, translate=False,
                                      icon="CHECKMARK" if bid == g.block else "BLANK1",
                                      depress=(bid == g.block))
                    op.index, op.block = s.groups_index, bid
        layout.operator(MCS_OT_reset_blocks.bl_idname, icon="LOOP_BACK")
        total = sum(g.count for g in s.groups)
        layout.label(text=iface_("Total: {} blocks, {} types").format(
            total, len({g.block for g in s.groups})), translate=False)


class MCS_PT_export(_MCSPanel, bpy.types.Panel):
    bl_label = "Preview & Export"
    bl_idname = "MCS_PT_export"
    bl_parent_id = "MCS_PT_main"

    def draw(self, context):
        layout = self.layout
        s = context.scene.mc_schem
        row = layout.row(align=True)
        row.prop(s, "show_preview", toggle=True)
        row.prop(s, "preview_side_by_side", toggle=True)
        layout.operator(MCS_OT_update_preview.bl_idname, icon="FILE_REFRESH")
        layout.prop(s, "author")
        row = layout.row()
        row.scale_y = 1.3
        row.operator(MCS_OT_export.bl_idname, icon="EXPORT")


def menu_export(self, context):
    self.layout.operator(MCS_OT_export.bl_idname, text="Minecraft Schematic (.schem)")


classes = (
    MCS_BlockGroup, MCS_Settings, MCS_OT_analyze, MCS_OT_add_region, MCS_OT_update_preview,
    MCS_OT_set_block, MCS_OT_reset_blocks, MCS_OT_export, MCS_UL_groups,
    MCS_PT_main, MCS_PT_cut, MCS_PT_shape, MCS_PT_blocks, MCS_PT_export,
)


def register():
    bpy.app.translations.register(__package__, translations.translations_dict)
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.mc_schem = PointerProperty(type=MCS_Settings)
    bpy.types.TOPBAR_MT_file_export.append(menu_export)
    bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph_update)


def unregister():
    if _on_depsgraph_update in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph_update)
    if bpy.app.timers.is_registered(_update_timer):
        bpy.app.timers.unregister(_update_timer)
    bpy.types.TOPBAR_MT_file_export.remove(menu_export)
    del bpy.types.Scene.mc_schem
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    bpy.app.translations.unregister(__package__)
    _Cache.meshes = _Cache.vox = _Cache.occ = _Cache.labels = _Cache.final_labels = None
    _Cache.manual = {}
