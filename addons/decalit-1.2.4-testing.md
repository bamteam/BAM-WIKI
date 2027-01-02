# BAM Decalit 1.2.4 test checklist

This branch contains the [candidate source](decalit/) for Blender 5.0 and later. The [approved release](https://github.com/bamteam/BAM-WIKI/releases/tag/decalit-v1.2.0) remains 1.2.0.

Read the [Blender Extensions changelog](decalit-1.2.4-changelog.md) for all changes since 1.2.0.

## What changed in 1.2.4

- **Fast Preview** follows curved surfaces more closely while dragging a Target Topology decal. Simple rectangular decals can use a local patch of the target or adapt ray sampling to the surface. Release the mouse for the full projection, including Surface UV when enabled.
- Dragging the blue **Z** arrow changes **Depth** twice as fast. The frame keeps a small gap above the decal. Its extra travel from Depth tapers off at 30% of the shorter side. **Guides** shows hits in blue and misses in orange. **Corner hits** samples the four corners only.
- With **Auto Offset** enabled, Shift-drag the blue **Z** arrow to step through the available layers. The overlay shows the current layer and total. With Auto Offset disabled, the gesture adjusts Offset directly.
- The library checks thumbnail files less often when redrawing the sidebar.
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
11. Open an older decal with Guides enabled. At an oblique angle, move two corners off the target. Check that their arrows turn orange. Drag Z to inspect the projection range in Target Topology and Volume. With 0/4 corner hits the center can still project. Cancel and verify the original placement and depth.
12. Overlap three decals. Shift-drag Z with Auto Offset enabled and check that the layer number stops at each end. Repeat on an isolated decal (Layer 1 / 1), then turn Auto Offset off and check manual Offset.
13. Enable Fast Preview. Move and resize a decal across a curved panel, then adjust Depth over a curb. Compare the released result with Fast Preview disabled at the same placement. Check UVs, normals and materials. Repeat with non-uniform scale and cancel one edit.

## Verification of 1.2.4

Built the ZIP from the test branch and compared all 92 files with the tested package. Their contents matched byte for byte. Installation, re-enabling the add-on and opening a scene and library saved in 1.1.3 passed in Blender 5.0.1, 5.1.2, 5.2.3 LTS and 5.3.0. All 262 tests passed in 5.0 and 5.1. In 5.2 and 5.3, 261 passed and one test for the removed Geometry Nodes modifier IDProperties API was skipped.

The test logs still include messages about empty transfer meshes, invalid collection selections and an unclosed preview collection. Loading the older library reports missing external images. The packed textures remained available. These messages also appeared in earlier 1.2.4 test runs.

### Fast Preview

This comparison isolates the preview changes between two 1.2.4 builds. Both already include the new Depth controls. Each value is the median time for one projection update in Blender 5.3.0, measured over 32 steps after four warm-up steps in background mode. The timings exclude viewport drawing and initial picking.

| Target | Move before → after (ms) | Depth before → after (ms) |
|---|---:|---:|
| Car panel, BAM-Decal-IT | 3.29 → 2.43 | 6.80 → 2.79 |
| Curb, Moss Patches 05 | 8.08 → 4.96 | 14.55 → 4.96 |
| Rippled surface, 1,310,720 triangles | 93.42 → 8.78 | 186.35 → 8.60 |
| Smooth surface, 1,310,720 triangles | 91.28 → 2.29 | 180.76 → 2.26 |

The first update can take longer. On the curb it went from 13.5 to 22.1 ms. Small gaps can still appear during a drag, especially at sharp edges or near the depth limit.

Across the four car decals and 28 terrain decals, a separate coverage check counted rays that missed the preview or found it behind the target. At the saved positions, this count fell for 11 decals and stayed the same for 21. After release, geometry, corner normals, UVs, materials and placement matched between builds for all 32 decals in both older scenes and their 1.2.4 copies.

### Materials, normals and visibility

In Blender 5.3, the terrain scene had 7 materials and 108 images after both the first and second placements. Both decals used the same four texture images. A separate save and reopen test added ten more instances without creating materials or images. Cancelling the first placement removed the unused preview material.

In a Cycles diagnostic render of a decal on a curved curb, the number of opaque pixels with normal errors over 90° dropped from 11 to zero at 480 pixels wide and from 50 to zero at 960 pixels wide. The maximum dropped from 179.95° to 71.09° at 480 pixels. No other decal in the 32-decal comparison worsened by more than 0.003° per sampled pixel. Changing Depth can change coverage. Check occlusion with the target and decal rendered together.

In Blender 5.3, toggling Glossy on two selected decals took one undo step to reverse. The ray settings of all 28 decals on a terrain fixture persisted after reopening the file.

## Earlier comparison of 1.2.0 and 1.2.3

Blender 5.3.0, Cycles CPU, Geometry Nodes / Replace, identical orthographic views at 480 pixels wide. The diagnostic shader measures the angle between the decal and target shading normals along the same ray. Only pixels with texture opacity above 0.98 are included. These pixel-weighted measurements isolate normals from lighting and material effects.

| Fixture | Decals | Mean error 1.2.0 → 1.2.3 | 95th percentile |
|---|---:|---:|---:|
| Car | 4 | 2.639° → 0.482° | 7.278° → 1.014° |
| Terrain and curb | 28 | 3.974° → 0.153° | 8.217° → 0.297° |

Mean error fell on 31 of 32 decals. One nearly flat decal increased from 0.0011° to 0.0021°. On one curb decal, errors over 90° appeared on 11 of 54,713 pixels, confirmed on 50 of 218,877 pixels at double resolution. The baseline had none on that decal. Inspect sharp edges before adopting this candidate.

A separate geometric check at triangle centers showed a small increase on the car (0.874° to 0.877°) and a decrease on the terrain and curb (0.209° to 0.201°). Updating normals preserved geometry, UVs, materials and projection inputs. Rebuilding topology separately reduced face counts from 1,640 to 950 on the car and 4,390 to 4,310 on the terrain and curb, with identical vertex positions, triangulation, UVs and material indices between builds.

Installation and legacy scene checks passed in Blender 5.0.1, 5.1.2, 5.2.3 LTS and 5.3.0. All 249 tests passed in 5.0 and 5.1. In 5.2 and 5.3, 248 passed and one legacy API test was skipped.
