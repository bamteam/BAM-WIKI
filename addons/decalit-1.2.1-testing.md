# BAM Decalit 1.2.1 test checklist

This branch contains the [candidate source](decalit/) for Blender 5.0 and later. The [approved release](https://github.com/bamteam/BAM-WIKI/releases/tag/decalit-v1.2.0) remains 1.2.0.

## What changed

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

Pay particular attention to sharp seams, tight folds and unapplied mirrored or non-uniform scale. Nearest-surface sampling can still choose the wrong side or transfer a different direction in these cases. Include the Blender version, object scale and modifier order with any report.

The candidate passed install, re-enable and legacy scene checks in Blender 5.0.1, 5.1.2, 5.2.3 LTS and 5.3.0. The render comparison used Blender 5.3.0 with Cycles on CPU and OptiX. Eevee still needs a visual check.
