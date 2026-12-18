# Quick Start

<script setup>
import { withBase } from 'vitepress'
</script>

This guide covers **BAM Decal IT 1.2.0**. See [Installation](./installation) for setup.

Choose **BAM TEST Logos** in the library picker to follow the placement demo, or start with your own mesh. [See which demo assets ship with the add-on.](./faq#are-the-demo-assets-included)

## Basic Workflow

1. In Blender Object Mode, open the 3D Viewport sidebar with `N` and select **[BAM] Decalit**.
2. Choose an entry in **Decal Library**. To add your own mesh, select the **Scene** or a user collection, select the mesh, and click **Add Decal to Library**.
3. Drag the entry from the library onto your target mesh. Releasing it opens the placement controls at the drop point.
4. Adjust it with `G` to move, `S` to scale, or `R` to rotate. Left-click to confirm each transform.
5. Press `Enter` or click **Apply** in the bottom overlay to finish.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.2.0/01-drag-and-drop.gif')">
    <img :src="withBase('/images/decal-it/1.2.0/01-drag-and-drop.gif')" alt="Dragging decals from the library onto Suzanne and adjusting each one before applying it" width="1456" height="1002" loading="lazy" decoding="async">
  </a>
</figure>

## Edit a Placed Decal

Select the decal in Object Mode and click **Decal IT / Edit**. If the projection falls short, increase **Depth** in **Decal Properties**. For overlapping decals, use [Auto Offset](./features#auto-offset) to control the stacking order.

See [Projection Modes](./features#projection-modes) to choose between Target Topology, Simple, and Volume, or open the [interface overview](./features#interface-overview) for a tour of the sidebar.

To make decals from a textured atlas, follow the [Decal Maker workflow](./features#decal-maker).

[Earlier placement and library demos](./features#earlier-demos)
