"""Palette of Minecraft blocks (full, opaque, not affected by gravity) with
the approximate average colour of their texture (sRGB 0-255), plus helpers to
find the blocks closest to a colour in CIELAB space."""

import numpy as np

CATEGORIES = [
    ("concrete", "Concrete", "Coloured concrete: saturated, even colours"),
    ("wool", "Wool", "Coloured wool: bright colours, slightly lighter"),
    ("terracotta", "Terracotta", "Terracotta: earthy and pastel tones"),
    ("wood", "Wood", "Planks and logs"),
    ("stone", "Stone", "Stones, bricks and building blocks"),
    ("natural", "Natural", "Dirt, clay, snow, plants..."),
    ("mineral", "Mineral", "Precious and metal blocks (expensive in survival)"),
]

_DYES = [
    ("white", "White"),
    ("orange", "Orange"),
    ("magenta", "Magenta"),
    ("light_blue", "Light Blue"),
    ("yellow", "Yellow"),
    ("lime", "Lime"),
    ("pink", "Pink"),
    ("gray", "Gray"),
    ("light_gray", "Light Gray"),
    ("cyan", "Cyan"),
    ("purple", "Purple"),
    ("blue", "Blue"),
    ("brown", "Brown"),
    ("green", "Green"),
    ("red", "Red"),
    ("black", "Black"),
]

_CONCRETE = [(207, 213, 214), (224, 97, 1), (169, 48, 159), (36, 137, 199),
             (241, 175, 21), (94, 169, 24), (214, 101, 143), (55, 58, 62),
             (125, 125, 115), (21, 119, 136), (100, 32, 156), (45, 47, 143),
             (96, 60, 32), (73, 91, 36), (142, 33, 33), (8, 10, 15)]
_WOOL = [(234, 236, 237), (241, 118, 20), (190, 69, 180), (58, 175, 217),
         (249, 198, 40), (112, 185, 26), (238, 141, 172), (63, 68, 72),
         (142, 142, 135), (21, 138, 145), (122, 42, 173), (53, 57, 157),
         (114, 72, 41), (85, 110, 28), (161, 39, 35), (21, 21, 26)]
_TERRACOTTA = [(210, 178, 161), (162, 84, 38), (150, 88, 109), (113, 109, 138),
               (186, 133, 35), (104, 118, 53), (162, 78, 79), (58, 42, 36),
               (135, 107, 98), (87, 91, 91), (118, 70, 86), (74, 60, 91),
               (77, 51, 36), (76, 83, 42), (143, 61, 47), (37, 23, 16)]

# (id, name, category, (r, g, b))
BLOCKS = []
for (dye, colour), c in zip(_DYES, _CONCRETE):
    BLOCKS.append((f"{dye}_concrete", f"{colour} Concrete", "concrete", c))
for (dye, colour), c in zip(_DYES, _WOOL):
    BLOCKS.append((f"{dye}_wool", f"{colour} Wool", "wool", c))
BLOCKS.append(("terracotta", "Terracotta", "terracotta", (152, 94, 68)))
for (dye, colour), c in zip(_DYES, _TERRACOTTA):
    BLOCKS.append((f"{dye}_terracotta", f"{colour} Terracotta", "terracotta", c))

BLOCKS += [
    ("oak_planks", "Oak Planks", "wood", (162, 131, 79)),
    ("spruce_planks", "Spruce Planks", "wood", (115, 85, 49)),
    ("birch_planks", "Birch Planks", "wood", (192, 175, 121)),
    ("jungle_planks", "Jungle Planks", "wood", (160, 115, 81)),
    ("acacia_planks", "Acacia Planks", "wood", (168, 90, 50)),
    ("dark_oak_planks", "Dark Oak Planks", "wood", (67, 43, 20)),
    ("mangrove_planks", "Mangrove Planks", "wood", (118, 54, 49)),
    ("cherry_planks", "Cherry Planks", "wood", (227, 179, 173)),
    ("bamboo_planks", "Bamboo Planks", "wood", (194, 173, 80)),
    ("crimson_planks", "Crimson Planks", "wood", (101, 49, 71)),
    ("warped_planks", "Warped Planks", "wood", (43, 105, 99)),
    ("oak_log", "Oak Log", "wood", (109, 85, 51)),
    ("spruce_log", "Spruce Log", "wood", (59, 38, 17)),
    ("birch_log", "Birch Log", "wood", (217, 215, 210)),
    ("dark_oak_log", "Dark Oak Log", "wood", (60, 47, 26)),

    ("stone", "Stone", "stone", (126, 126, 126)),
    ("cobblestone", "Cobblestone", "stone", (128, 127, 128)),
    ("stone_bricks", "Stone Bricks", "stone", (122, 121, 122)),
    ("smooth_stone", "Smooth Stone", "stone", (159, 159, 159)),
    ("andesite", "Andesite", "stone", (136, 136, 137)),
    ("polished_andesite", "Polished Andesite", "stone", (132, 135, 134)),
    ("diorite", "Diorite", "stone", (189, 188, 189)),
    ("polished_diorite", "Polished Diorite", "stone", (193, 193, 195)),
    ("granite", "Granite", "stone", (149, 103, 86)),
    ("polished_granite", "Polished Granite", "stone", (154, 107, 89)),
    ("deepslate", "Deepslate", "stone", (80, 80, 82)),
    ("cobbled_deepslate", "Cobbled Deepslate", "stone", (77, 77, 80)),
    ("polished_deepslate", "Polished Deepslate", "stone", (72, 72, 73)),
    ("deepslate_bricks", "Deepslate Bricks", "stone", (70, 70, 71)),
    ("deepslate_tiles", "Deepslate Tiles", "stone", (54, 54, 55)),
    ("tuff", "Tuff", "stone", (108, 109, 102)),
    ("calcite", "Calcite", "stone", (223, 224, 220)),
    ("blackstone", "Blackstone", "stone", (42, 36, 41)),
    ("polished_blackstone", "Polished Blackstone", "stone", (53, 48, 56)),
    ("smooth_basalt", "Smooth Basalt", "stone", (72, 72, 78)),
    ("bricks", "Bricks", "stone", (150, 97, 83)),
    ("mud_bricks", "Mud Bricks", "stone", (137, 103, 79)),
    ("sandstone", "Sandstone", "stone", (216, 203, 155)),
    ("smooth_sandstone", "Smooth Sandstone", "stone", (223, 214, 170)),
    ("red_sandstone", "Red Sandstone", "stone", (181, 98, 31)),
    ("prismarine", "Prismarine", "stone", (99, 156, 151)),
    ("prismarine_bricks", "Prismarine Bricks", "stone", (99, 171, 158)),
    ("dark_prismarine", "Dark Prismarine", "stone", (51, 91, 75)),
    ("end_stone", "End Stone", "stone", (219, 222, 158)),
    ("end_stone_bricks", "End Stone Bricks", "stone", (218, 224, 162)),
    ("purpur_block", "Purpur Block", "stone", (169, 125, 169)),
    ("quartz_block", "Block of Quartz", "stone", (235, 229, 222)),
    ("quartz_bricks", "Quartz Bricks", "stone", (234, 229, 221)),
    ("netherrack", "Netherrack", "stone", (97, 38, 38)),
    ("nether_bricks", "Nether Bricks", "stone", (44, 21, 26)),
    ("red_nether_bricks", "Red Nether Bricks", "stone", (69, 7, 9)),
    ("obsidian", "Obsidian", "stone", (15, 10, 24)),

    ("dirt", "Dirt", "natural", (134, 96, 67)),
    ("coarse_dirt", "Coarse Dirt", "natural", (119, 85, 59)),
    ("mud", "Mud", "natural", (60, 57, 60)),
    ("packed_mud", "Packed Mud", "natural", (142, 106, 80)),
    ("clay", "Clay", "natural", (160, 166, 179)),
    ("moss_block", "Moss Block", "natural", (89, 109, 45)),
    ("snow_block", "Snow Block", "natural", (249, 254, 254)),
    ("packed_ice", "Packed Ice", "natural", (141, 180, 250)),
    ("blue_ice", "Blue Ice", "natural", (116, 167, 253)),
    ("honeycomb_block", "Honeycomb Block", "natural", (229, 148, 29)),
    ("hay_block", "Hay Bale", "natural", (166, 136, 38)),
    ("pumpkin", "Pumpkin", "natural", (198, 118, 24)),
    ("melon", "Melon", "natural", (111, 145, 30)),
    ("dried_kelp_block", "Dried Kelp Block", "natural", (50, 58, 38)),
    ("bone_block", "Bone Block", "natural", (229, 225, 207)),
    ("sponge", "Sponge", "natural", (195, 192, 74)),
    ("red_mushroom_block", "Red Mushroom Block", "natural", (200, 46, 45)),
    ("brown_mushroom_block", "Brown Mushroom Block", "natural", (149, 111, 81)),
    ("nether_wart_block", "Nether Wart Block", "natural", (114, 2, 2)),
    ("warped_wart_block", "Warped Wart Block", "natural", (22, 119, 121)),
    ("glowstone", "Glowstone", "natural", (171, 131, 84)),
    ("sea_lantern", "Sea Lantern", "natural", (172, 199, 190)),
    ("shroomlight", "Shroomlight", "natural", (240, 146, 70)),

    ("gold_block", "Block of Gold", "mineral", (246, 208, 61)),
    ("iron_block", "Block of Iron", "mineral", (220, 220, 220)),
    ("diamond_block", "Block of Diamond", "mineral", (98, 237, 228)),
    ("emerald_block", "Block of Emerald", "mineral", (42, 203, 87)),
    ("lapis_block", "Block of Lapis Lazuli", "mineral", (30, 67, 140)),
    ("redstone_block", "Block of Redstone", "mineral", (175, 24, 5)),
    ("coal_block", "Block of Coal", "mineral", (16, 15, 15)),
    ("netherite_block", "Block of Netherite", "mineral", (66, 61, 63)),
    ("amethyst_block", "Block of Amethyst", "mineral", (133, 97, 191)),
    ("copper_block", "Block of Copper", "mineral", (192, 107, 79)),
    ("exposed_copper", "Exposed Copper", "mineral", (161, 125, 103)),
    ("weathered_copper", "Weathered Copper", "mineral", (108, 153, 110)),
    ("oxidized_copper", "Oxidized Copper", "mineral", (82, 162, 132)),
    ("raw_iron_block", "Block of Raw Iron", "mineral", (166, 136, 107)),
    ("raw_gold_block", "Block of Raw Gold", "mineral", (221, 169, 46)),
    ("raw_copper_block", "Block of Raw Copper", "mineral", (154, 105, 79)),
]

BLOCK_IDS = [b[0] for b in BLOCKS]
BLOCK_INDEX = {b[0]: i for i, b in enumerate(BLOCKS)}
BLOCK_NAMES = {b[0]: b[1] for b in BLOCKS}
BLOCK_RGB = np.array([b[3] for b in BLOCKS], dtype=np.float32) / 255.0
BLOCK_CAT = np.array([b[2] for b in BLOCKS])

_CAT_LABELS = {c[0]: c[1] for c in CATEGORIES}
ENUM_ITEMS = [(b[0], b[1], f"minecraft:{b[0]} ({_CAT_LABELS[b[2]]})", i)
              for i, b in enumerate(BLOCKS)]


def srgb_to_linear(c):
    c = np.asarray(c, dtype=np.float32)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(c):
    c = np.clip(np.asarray(c, dtype=np.float32), 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


_M = np.array([[0.4124564, 0.3575761, 0.1804375],
               [0.2126729, 0.7151522, 0.0721750],
               [0.0193339, 0.1191920, 0.9503041]], dtype=np.float32)
_WHITE = np.array([0.95047, 1.0, 1.08883], dtype=np.float32)


def srgb_to_lab(rgb):
    xyz = (srgb_to_linear(rgb) @ _M.T) / _WHITE
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16,
                     500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])], axis=-1)


BLOCK_LAB = srgb_to_lab(BLOCK_RGB)


def candidate_indices(categories):
    """Indices of the blocks in the enabled categories."""
    idx = np.nonzero(np.isin(BLOCK_CAT, list(categories)))[0]
    return idx if len(idx) else np.arange(len(BLOCKS))


def nearest_blocks(rgb, candidates, k=1):
    """For each sRGB colour (N,3) in 0..1, return the indices (N,k) of the k
    closest candidate blocks (CIE76 distance)."""
    rgb = np.asarray(rgb, dtype=np.float32).reshape(-1, 3)
    if len(rgb) == 0:
        return np.zeros((0, k), dtype=np.int64)
    # Quantize to 5 bits per channel: there are few distinct colours, so the
    # palette comparison stays cheap even with millions of voxels.
    q = np.clip(np.rint(rgb * 31), 0, 31).astype(np.int32)
    keys = (q[:, 0] << 10) | (q[:, 1] << 5) | q[:, 2]
    ukeys, inv = np.unique(keys, return_inverse=True)
    uq = np.stack([(ukeys >> 10) & 31, (ukeys >> 5) & 31, ukeys & 31], axis=1) / 31.0
    lab = srgb_to_lab(uq.astype(np.float32))
    pal = BLOCK_LAB[candidates]
    k = min(k, len(candidates))
    out = np.empty((len(ukeys), k), dtype=np.int64)
    step = 4096
    for s in range(0, len(ukeys), step):
        d = ((lab[s:s + step, None, :] - pal[None, :, :]) ** 2).sum(-1)
        order = np.argsort(d, axis=1)[:, :k]
        out[s:s + step] = candidates[order]
    return out[inv.reshape(-1)]


def delta_e(rgb_a, rgb_b):
    return float(np.sqrt(((srgb_to_lab(np.asarray(rgb_a, np.float32))
                           - srgb_to_lab(np.asarray(rgb_b, np.float32))) ** 2).sum()))
