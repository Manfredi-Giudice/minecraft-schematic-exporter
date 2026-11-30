# Changelog

## 1.2.0

- Interface, block names and material list translated to English.
- Colour-based block suggestions can be turned off and are off by default: every material starts as
  Stone and you pick the blocks. Manual choices are kept when suggestions are switched on or off.
- Italian translation of the interface through `bpy.app.translations` (used when Blender is set to Italian).
- Manifest prepared for distribution (website, copyright, build exclusions).

## 1.1.0

- Live conversion, size from 4 to 4096 blocks, cropping by percentage or region.
- Fragment removal, flattening with terraces, corner smoothing.
- Block suggestions by colour (CIELAB ΔE) or by material, with block family filters.
- Export to Sponge Schematic v2 with an optional material list.
