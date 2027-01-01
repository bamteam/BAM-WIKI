# BAM Decalit 1.2.3 test checklist

This branch contains the [candidate source](decalit/) for Blender 5.0 and later. The [approved release](https://github.com/bamteam/BAM-WIKI/releases/tag/decalit-v1.2.0) remains 1.2.0.

## What changed in 1.2.3

In Object Mode, use the refresh icon beside **Surface → Normals**. Click to update older Geometry Nodes transfers across the current scene, including hidden decals. Shift-click to also convert compatible Data Transfer modifiers. A single undo restores the previous state. The operator skips unsupported setups, including modified transfer graphs, nonstandard mix factors and objects shared between scenes. See the system console for details about skipped decals.

## Included from 1.2.2

- Target Topology records the contact point before Offset. Geometry Nodes samples slightly inside the corresponding face to distinguish opposite sides of a sharp edge. The temporary point attribute is removed after transfer.
- The add-on samples evaluated corner normals in world space and converts them back to decal space. This accounts for unapplied non-uniform and mirrored object scale. Fast and Volume fall back to the current projected position. The Volume mask still limits transfer to the contact region.
- Opening an existing scene leaves its groups alone. Resyncing a decal updates its modifiers individually. Modifier / Replace remains available.

## Included from 1.2.1

- Target Topology rejoins intact pairs of triangles from the same evaluated quad within one source face. Clipped pairs and pairs that would fold at the current offset stay split. This reduces editable face counts while retaining the original triangulation.
- Geometry Nodes normal transfer writes per-corner custom normals so Cycles can use them on flat-shaded decals. Existing shared groups remain in the file. Decals using Modifier keep their selected backend.

## How to test

Build the extension from this branch in the repository root with Blender on your PATH.

    blender --background --factory-startup --command extension build --source-dir addons/decalit --output-dir .

Install the resulting ZIP from disk in a test profile. Open a copy of a scene.

1. Place a decal across a curved surface using Target Topology and Match Target Triangulation. Check the interior quads and clipped edges in wireframe. Change Offset and look for intersections.
2. Compare Geometry Nodes / Replace with Modifier / Replace under the same light in Cycles. Test both refresh actions in a mixed scene. Check offsets, materials, visibility, modifier order and mix modes. Repeat the update and verify that one undo restores the initial state.
3. Try an object with custom normals, then Normal Edit and a Geometry Nodes modifier that sets normals. Confirm the decal follows the evaluated surface and the source stays unchanged.
4. Save the test copy and reopen it. Check UVs, the selected backend and the shading.
5. Check both sides of sharp edges with non-uniform or negative scale on the target and decal. Check very thin or overlapping surfaces separately. Nearest-surface sampling can still find an adjacent face.

## Comparing 1.2.0 and 1.2.3

Blender 5.3.0, Cycles CPU, Geometry Nodes / Replace, identical orthographic views at 480 pixels wide. The diagnostic shader measures the angle between the decal and target shading normals along the same ray. Only pixels with texture opacity above 0.98 are included. These pixel-weighted measurements isolate normals from lighting and material effects.

| Fixture | Decals | Mean error 1.2.0 → 1.2.3 | 95th percentile |
|---|---:|---:|---:|
| Car | 4 | 2.639° → 0.482° | 7.278° → 1.014° |
| Terrain and curb | 28 | 3.974° → 0.153° | 8.217° → 0.297° |

Mean error fell on 31 of 32 decals. One nearly flat decal increased from 0.0011° to 0.0021°. On one curb decal, errors over 90° appeared on 11 of 54,713 pixels, confirmed on 50 of 218,877 pixels at double resolution. The baseline had none on that decal. Inspect sharp edges before adopting this candidate.

A separate geometric check at triangle centers showed a small increase on the car (0.874° to 0.877°) and a decrease on the terrain and curb (0.209° to 0.201°). Updating normals preserved geometry, UVs, materials and projection inputs. Rebuilding topology separately reduced face counts from 1,640 to 950 on the car and 4,390 to 4,310 on the terrain and curb, with identical vertex positions, triangulation, UVs and material indices between builds.

Installation and legacy scene checks passed in Blender 5.0.1, 5.1.2, 5.2.3 LTS and 5.3.0. All 249 tests passed in 5.0 and 5.1. In 5.2 and 5.3, 248 passed and one legacy API test was skipped.
