# Preview Scene

`BAM_decalit_preview_scene.blend` contains the render setup, camera, world, and a packed HDRI used for decal preview renders.

The scene is stored with Eevee as its render engine. The preview subprocess explicitly selects the engine requested in BAM Decalit Preferences and falls back from Cycles to Eevee once when necessary.

Decal preview PNGs have transparent backgrounds. The add-on generates the solid, checkerboard and gradient backgrounds when displaying a thumbnail. Collections store the selected background as a setting. Menu swatches are bundled in `resources/icons/sidebar`.

The packed HDRI is [Studio Small 03](https://polyhaven.com/a/studio_small_03) by Greg Zaal (2018), distributed by Poly Haven under [CC0](https://polyhaven.com/license). The file is `studio_small_03_1k.hdr`.
