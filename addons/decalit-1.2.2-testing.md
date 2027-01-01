# BAM Decalit 1.2.2 test checklist

This branch contains the [candidate source](decalit/) for Blender 5.0 and later. The [approved release](https://github.com/bamteam/BAM-WIKI/releases/tag/decalit-v1.2.0) remains 1.2.0.

## What changed in 1.2.2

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
2. Compare Geometry Nodes / Replace with Modifier / Replace under the same light in Cycles. For an older GN decal, switch to Modifier and back to Geometry Nodes to rebuild the transfer group on that decal.
3. Try an object with custom normals, then Normal Edit and a Geometry Nodes modifier that sets normals. Confirm the decal follows the evaluated surface and the source stays unchanged.
4. Save the test copy and reopen it. Check UVs, the selected backend and the shading.
5. Check both sides of sharp edges with non-uniform or negative scale on the target and decal. Check very thin or overlapping surfaces separately. Nearest-surface sampling can still find an adjacent face.

## Verification

On a 28-decal terrain and curb fixture, the number of triangle centers with a normal error above one degree fell from 144 to 71 out of 5,918. Coordinates, triangles, UVs, material assignments and projection inputs were unchanged. This test compares each triangle center to the nearest evaluated target surface. Individual decals can still vary.

The candidate passed install, re-enable and legacy scene checks in Blender 5.0.1, 5.1.2, 5.2.3 LTS and 5.3.0. The terrain and curb fixture was rendered with Eevee and Cycles OptiX in Blender 5.3.0.
