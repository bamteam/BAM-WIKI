# BAM Decalit 1.2.4 test checklist

This branch contains the [candidate source](decalit/) for Blender 5.0 and later. The [approved release](https://github.com/bamteam/BAM-WIKI/releases/tag/decalit-v1.2.0) remains 1.2.0.

## What changed in 1.2.4

- **Quick Edit** follows the upper-right corner of the selected decals’ bounding box. Hover over the BAM-Fold icon to expand the button. Click to edit a single decal or choose one from a multi-selection. Toggle **Show Quick Edit Button** in the add-on preferences. Viewport overlays and gizmos must be visible.
- **BAM TEST Logos** includes updated packed textures for BAM-Decal-IT, BAM-Fold, BAM-Shift and Like.
- Dragging a library card shows its thumbnail near the pointer until a surface preview takes over.
- **Decal Properties → Hide Backfaces on New Decals** defaults to on. The first valid surface hit hides the back of the decal while you are still dragging. Repeated placements share the prepared material and its images, even after you rename the material or reopen the file. Library materials stay intact. Use **Hide Backfaces** on selected decals to toggle the effect. This preserves the front in reflections and leaves Glossy unchanged. Project onto Backfaces remains a separate placement option.
- **Decal Properties → Ray Visibility** shows Camera, Diffuse, Glossy, Transmission, Volume Scatter and Shadow for selected decals. Blender 5.2 and later also expose Raycast. Shadow defaults to off for new decals. Click a mixed setting once to disable it across the selection and again to enable it. Other selected objects and placement previews are left alone.
- Target Topology with Geometry Nodes now checks for crossed quads after Offset. It splits affected quads before correcting face orientation. In existing scenes, click the refresh icon next to **Surface → Normals** to update compatible groups.

## Included from 1.2.3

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
6. Select two decals and an ordinary mesh. Change Glossy on one decal in Object Properties. Verify that the menu shows Mixed. Toggle Glossy, undo once, then test Shadow. Confirm the mesh keeps its own settings.
7. Adjust Depth to cover the side of a curved curb. Check narrow faces at several Offset values, then save and reopen a copy.
8. Drag a card over empty space, then onto a surface. Confirm or cancel and check that the thumbnail disappears. Place a decal above a glossy surface and compare its reflection with Hide Backfaces on and off.
9. Drop the same card twice. Check that both decals use the same material and image data. Toggle Hide Backfaces on one decal and check that the other stays unchanged.
10. Select two decals, hover over Quick Edit and choose the second one. Confirm the edit and check that both remain selected. Pan near the sidebar, then disable the button in Preferences and check that clicks reach the viewport.

## Verification of 1.2.4

In Blender 5.3, the terrain scene had 7 materials and 108 images after both the first and second placements. Both decals used the same four texture images. A separate save and reopen test added ten more instances without creating materials or images. Cancelling the first placement removed the unused preview material.

In a Cycles diagnostic render of a decal on a curved curb, the number of opaque pixels with normal errors over 90° dropped from 11 to zero at 480 pixels wide and from 50 to zero at 960 pixels wide. The maximum dropped from 179.95° to 71.09° at 480 pixels. No other decal in the 32-decal comparison worsened by more than 0.003° per sampled pixel. Changing Depth can change coverage. Check occlusion with the target and decal rendered together.

In Blender 5.3, toggling Glossy on two selected decals took one undo step to reverse. The ray settings of all 28 decals on a terrain fixture persisted after reopening the file. All 253 tests passed on Blender 5.0 and 5.1. On 5.2 and 5.3, 252 passed and one legacy API test was skipped.

## Earlier comparison of 1.2.0 and 1.2.3

Blender 5.3.0, Cycles CPU, Geometry Nodes / Replace, identical orthographic views at 480 pixels wide. The diagnostic shader measures the angle between the decal and target shading normals along the same ray. Only pixels with texture opacity above 0.98 are included. These pixel-weighted measurements isolate normals from lighting and material effects.

| Fixture | Decals | Mean error 1.2.0 → 1.2.3 | 95th percentile |
|---|---:|---:|---:|
| Car | 4 | 2.639° → 0.482° | 7.278° → 1.014° |
| Terrain and curb | 28 | 3.974° → 0.153° | 8.217° → 0.297° |

Mean error fell on 31 of 32 decals. One nearly flat decal increased from 0.0011° to 0.0021°. On one curb decal, errors over 90° appeared on 11 of 54,713 pixels, confirmed on 50 of 218,877 pixels at double resolution. The baseline had none on that decal. Inspect sharp edges before adopting this candidate.

A separate geometric check at triangle centers showed a small increase on the car (0.874° to 0.877°) and a decrease on the terrain and curb (0.209° to 0.201°). Updating normals preserved geometry, UVs, materials and projection inputs. Rebuilding topology separately reduced face counts from 1,640 to 950 on the car and 4,390 to 4,310 on the terrain and curb, with identical vertex positions, triangulation, UVs and material indices between builds.

Installation and legacy scene checks passed in Blender 5.0.1, 5.1.2, 5.2.3 LTS and 5.3.0. All 249 tests passed in 5.0 and 5.1. In 5.2 and 5.3, 248 passed and one legacy API test was skipped.
