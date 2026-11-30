# Minecraft Schematic Exporter

A Blender extension that turns any 3D model into a Minecraft schematic (`.schem`, Sponge Schematic v2).
Pick the size in blocks, trim and reshape the result, and let the add-on suggest which blocks to use
based on the model's colours and textures. Then paste it in-game with WorldEdit, FastAsyncWorldEdit or Litematica.

![A colour-graded model (left) and its live block preview (right)](docs/images/demo.png)

<!-- TODO: add docs/images/demo.gif showing the live conversion while dragging the size slider -->

## Features

- **Live conversion**: the block preview updates as you change any setting.
- **Any size from 4 to 4096 blocks**, measured on the longest side, width, depth or height.
  Warns when the structure is taller than Minecraft's 384-block limit.
- **Solid or hollow**: keep the inside of closed volumes or drop the hidden blocks.
- **Trim**: crop by percentage on each axis or to a movable box, and remove small detached fragments.
- **Shape**: flatten roofs and terrain (with optional terraces) and smooth sharp corners,
  everywhere or only inside a region.
- **You choose the blocks**: one group per material, each set to the block you pick.
- **Optional colour-based suggestions** (off by default, experimental): one block per colour area
  (CIELAB ΔE distance) or per material, with alternatives. Restrict suggestions to concrete, wool,
  terracotta, wood, stone, natural or mineral blocks.
- **Reads real colours**: image textures through UVs, colour attributes (vertex colours) or the
  Principled BSDF base colour.
- **Export** to `.schem` plus an optional material list (`_materials.txt`) with block counts and stacks.
- **English and Italian interface**: follows Blender's language setting.

<!-- TODO: uncomment once the screenshots exist in docs/images/
| Size and conversion | Block suggestions |
| --- | --- |
| ![Size panel](docs/images/panel-size.png) | ![Blocks panel](docs/images/panel-blocks.png) |
-->

## Requirements

- Blender **4.2 or later** (tested on 5.2).
- Minecraft **1.20 or later** to load the schematic (it is written with the 1.21 data version).

## Installation

1. Download `minecraft_schematic_exporter-<version>.zip` from the
   [Releases](https://github.com/Manfredi-Giudice/minecraft-schematic-exporter/releases) page.
   Don't unzip it.
2. In Blender, open **Edit > Preferences > Get Extensions**.
3. Click the **⌄** menu in the top-right corner and choose **Install from Disk…**, then pick the zip.
   (You can also drag and drop the zip onto the Blender window.)
4. In the 3D Viewport press **N** and open the **Minecraft** tab.

## Usage

1. **Select** the objects to convert (meshes, curves and text; modifiers are applied).
2. **In-game size**: drag the *Blocks* slider (4–1024) or type a value up to 4096.
   As a rough guide, 128 blocks take about 0.2 s per update and 512 blocks about 5 s.
3. Press **Convert / Update**. With **Live** enabled, every later change updates the preview immediately.
4. **Trim** (optional): enable *Crop* and set the range per axis, or press `+` to add a box you can
   move and scale with G / S. *Detached parts* removes small floating fragments.
5. **Shape** (optional): *Flatten* levels the surfaces facing one direction; *Terraces* rounds heights to
   multiples of N blocks. *Smooth corners* rounds off sharp edges. Both can be limited to a region with `+`.
6. **Blocks**: by default every material starts as Stone: select a group and pick its block from the list.
   To let the add-on choose, enable **Suggest blocks from colours**, then choose *By colour* or
   *By material*, toggle the block families you want and click a suggestion (lower ΔE = closer colour).
   Blocks you picked by hand are kept when you switch suggestions on or off.
7. **Preview & Export**: press **Export schematic**, or use **File > Export > Minecraft Schematic (.schem)**.
   Empty space around the structure is trimmed automatically.

## Using the schematic in Minecraft

### WorldEdit / FastAsyncWorldEdit

1. Copy the `.schem` file to `plugins/WorldEdit/schematics/` (Bukkit/Paper/Spigot servers)
   or `config/worldedit/schematics/` (Fabric/Forge).
2. In game, run:
   ```
   //schem load <name>
   //paste
   ```
   The structure is pasted with its minimum corner at your position.

### Litematica

1. Copy the `.schem` file to `.minecraft/schematics/`.
2. Open the Litematica menu (default **M**), choose **Load Schematics**, select the file and place it.

## Where colours come from

For each material the add-on looks, in order, for:

1. an **Image Texture** linked to the Base Color, sampled through the UVs;
2. a **Color Attribute / Attribute** node (vertex colours);
3. the **Base Color** value of the Principled BSDF (or the material's viewport colour).

## Limitations

- *Solid* fill only works on closed meshes; open surfaces stay as a shell.
- The working grid holds at most 200 million cells (for example 1024 × 1024 × 190).
- *Flatten* acts on whole columns in the chosen direction: on models with overhangs (arms, branches),
  limit it to a region.
- Editing the model does not refresh the preview on its own: change a setting or press **Convert / Update**.
  Export always re-reads the current model.
- **Colour-based block suggestions are not great yet** (that's why they are off by default). Suggestions are based only on the average colour
  of each block's texture (CIELAB ΔE), so they ignore texture patterns, shading and how blocks look next to
  each other: results can look patchy or pick odd blocks, and often need manual fixes in the *Blocks* panel.
  The colours themselves are approximate averages of the vanilla textures. Transparent blocks and blocks
  affected by gravity (sand, gravel, concrete powder) are excluded.
- Directional blocks (logs, hay bales) are exported with their default orientation.
- Only full blocks are used: no stairs, slabs or other partial blocks.

## Contributing

Contributions are welcome, especially to improve block selection for coloured models: better colour
matching, more accurate block colours, dithering or smarter grouping. Open an issue to discuss an idea
or send a pull request.

## Building from source

The extension lives in [`minecraft_schematic/`](minecraft_schematic). To build the installable zip you need
Blender 4.2+ on your machine:

```sh
# Linux / macOS (set BLENDER if blender is not on your PATH)
./scripts/build.sh
```

```powershell
# Windows
.\scripts\build.ps1
```

Both run `blender --command extension validate` and `blender --command extension build` and write the zip to `dist/`.
GitHub Actions builds the same zip on every push and attaches it to a release when you push a `v*` tag.

### Translations

Interface strings are written in English in the code; the Italian translation lives in
[`minecraft_schematic/translations.py`](minecraft_schematic/translations.py) and is registered with
`bpy.app.translations`. To add a language, add a dictionary for its locale (for example `"es_ES"`) to
`translations_dict`.

## License

[GPL-3.0-or-later](LICENSE). Blender extensions that use Blender's Python API must be GPL-compatible.

Minecraft is a trademark of Mojang AB. This project is not affiliated with or endorsed by Mojang or Microsoft.
