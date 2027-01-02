# Features

<script setup>
import { withBase } from 'vitepress'
</script>

This guide covers **BAM Decal IT 1.2.0**. Some GIFs show the 1.1.5 interface. For your first placement, follow the [Quick Start](./quick-start#basic-workflow).

The bundled **BAM TEST Logos** collection is available for practice. The [other demo assets](./faq#are-the-demo-assets-included) are separate.

## Interface Overview

Press `N` in the 3D Viewport and open **[BAM] Decalit**. The upper panel contains the **Decal Library** and the placement mode menu. Open **Decal Properties** for dimensions, projection depth, and offset, **Surface** for geometry and normal settings, and **Viewport** for guides and preview behavior. During placement or editing, the bottom overlay provides **Apply** and **Carve**, and Blender's status bar lists the available shortcuts.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.1.5/12-ui-overview.gif')">
    <img :src="withBase('/images/decal-it/1.1.5/12-ui-overview.gif')" alt="BAM Decal IT sidebar, resizable library, settings, and viewport editing controls" width="1456" height="1002" loading="lazy" decoding="async">
  </a>
</figure>

## Decal Library

The **BAM** badge marks the four built-in samples in **BAM TEST Logos**. The **USER** badge marks decals from your scene and your own libraries. Use **Show BAM Test Logos** in the add-on preferences to hide the sample collection.

Use the library toolbar to switch between thumbnails and **List View**. **Search Decals** filters the current collection by name. In List View, hover an entry to see its thumbnail. To fit more cards on screen, adjust **Thumbnail Size**, widen the sidebar, or drag the handle beneath the library to change its height.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.2.0/07-decal-list-type.gif')">
    <img :src="withBase('/images/decal-it/1.2.0/07-decal-list-type.gif')" alt="Switching from thumbnail grid to List View, filtering by name, and hovering for a preview" width="1590" height="966" loading="lazy" decoding="async">
  </a>
</figure>

### Decal Creation

In Blender Object Mode, select the mesh objects you want to reuse and click **Add Decal to Library**. Choose the resulting entry to place it. Use the collection selector to switch between the scene library and saved decal presets. Click **+** beside the selector to save a reusable collection.

## Decal Maker

Decal Maker turns the visible parts of a textured atlas plane into individual mesh decals. The examples use **Damaged Stickers** and **Garbage Pile**. To follow along, use your own atlas with an opacity mask.

### 1. Prepare the Atlas

In Object Mode, select the textured atlas plane and click **Decal Maker** in the sidebar. In **Decal Preparation**, adjust **Mesh Detail** to simplify or refine the outlines and **Speck Filter** to remove small unwanted fragments.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/decal-maker/01-prepare-damaged-stickers.gif')">
    <img :src="withBase('/images/decal-it/decal-maker/01-prepare-damaged-stickers.gif')" alt="Damaged Stickers atlas in Decal Maker as Mesh Detail and Speck Filter are adjusted" width="1740" height="1012" loading="lazy" decoding="async">
  </a>
  <figcaption>The Damaged Stickers example lowers Mesh Detail to −3.43 and sets Speck Filter to 0.12 to remove a small fragment.</figcaption>
</figure>

### 2. Edit Groups and Cut

If the automatic groups need changes, click **Edit Groups** in the viewport toolbar. Drag a selection box around the pieces, use <kbd>Ctrl</kbd> + click to remove any unwanted piece from the selection, then click **New Group**. To split a group, click **Cut**, place points across the connection, and press <kbd>Enter</kbd>.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/decal-maker/04-edit-garbage-pile-groups.gif')">
    <img :src="withBase('/images/decal-it/decal-maker/04-edit-garbage-pile-groups.gif')" alt="Six groups on the Garbage Pile atlas are combined and a small piece is cut from group 19" width="1740" height="1012" loading="lazy" decoding="async">
  </a>
  <figcaption>With Mesh Detail set to −5.00, six pieces become one group and Cut separates the small fragment attached to group 19.</figcaption>
</figure>

### 3. Create Mesh Decals

Open the menu beside **Create Decals** and choose **Create & Add to Selected Library** to generate the meshes and add them to the active library.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/decal-maker/02-create-damaged-stickers-meshes.gif')">
    <img :src="withBase('/images/decal-it/decal-maker/02-create-damaged-stickers-meshes.gif')" alt="Twelve Damaged Stickers decals appear in the library and are selected individually in the viewport" width="1740" height="1012" loading="lazy" decoding="async">
  </a>
  <figcaption>Damaged Stickers creates 12 separate meshes with their own pivots. The perspective view shows the generated wireframe.</figcaption>
</figure>

### 4. Place Decals in Batches

In **Decal Library**, use <kbd>Ctrl</kbd> + click to pick individual entries or <kbd>Shift</kbd> + click to select a range. Drag the selection onto the target mesh. While dragging, scroll to scale or hold <kbd>Ctrl</kbd> and scroll to rotate.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/decal-maker/03-place-garbage-pile-decals.gif')">
    <img :src="withBase('/images/decal-it/decal-maker/03-place-garbage-pile-decals.gif')" alt="Three individual Garbage Pile decals and a range of eight decals are dragged onto terrain in two drops" width="1740" height="1012" loading="lazy" decoding="async">
  </a>
  <figcaption>Three Garbage Pile decals are picked individually for the first drop. A range of eight goes onto the terrain in the second drop.</figcaption>
</figure>

## Interactive Placement

[Drag a decal from the library onto a mesh](./quick-start#basic-workflow) to position it directly on the surface. For button-based placement, select a library entry, click **Decal IT / Edit**, and click the target surface to lock the decal there. To reopen a placed decal, select it in Object Mode and click **Decal IT / Edit**. Press `Enter` or click **Apply** when you finish editing.

### Move and Constrain

Press `G` to move a locked decal. While moving, press `X` or `Y` to constrain it to the corresponding local axis. To pick an axis with the mouse, hold the middle mouse button during the move and drag in the direction of the desired axis. Left-click to confirm the move.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.1.5/08-move-and-constrain.gif')">
    <img :src="withBase('/images/decal-it/1.1.5/08-move-and-constrain.gif')" alt="Moving a decal along local X with the keyboard and choosing local Y with the middle mouse button" width="1456" height="1002" loading="lazy" decoding="async">
  </a>
</figure>

### Fast Align

In a placement or edit session, use `Shift` + left-click to set the first point on the surface. Move the cursor to the second point and left-click to align the decal to the line between them. Enable **Viewport → Scale with Fast Align** to size the decal's width to the distance between those points.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.2.0/10-fast-align.gif')">
    <img :src="withBase('/images/decal-it/1.2.0/10-fast-align.gif')" alt="Aligning the BAM Decal IT logo to two points on Suzanne's brow and resizing it" width="1320" height="966" loading="lazy" decoding="async">
  </a>
</figure>

## Resize and Transform

Press `S` to scale or `R` to rotate a locked decal, then left-click to confirm the transform. You can also use the resize handles and rotation arcs. For numeric adjustments, set **Width**, **Height**, **Depth**, and **Offset** under **Decal Properties**. **Depth** controls how far the projection reaches. **Offset** controls the gap from the surface.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.2.0/02-scale-and-rotate.gif')">
    <img :src="withBase('/images/decal-it/1.2.0/02-scale-and-rotate.gif')" alt="Scaling and rotating an existing decal in Decal IT edit mode" width="1456" height="1002" loading="lazy" decoding="async">
  </a>
</figure>

### Auto Offset

Enable **Decal Properties → Auto Offset** to add a small depth gap between overlapping decals. To change their order, edit a decal, hold `Shift`, and drag the blue Z handle. The **Layer** tooltip reports the decal's position in the stack.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.1.5/09-auto-offset.png')">
    <img :src="withBase('/images/decal-it/1.1.5/09-auto-offset.png')" alt="Auto Offset enabled with Layer 2 / 2 shown where two decals overlap" width="1456" height="966" loading="lazy" decoding="async">
  </a>
</figure>

## Projection Modes

Use the menu next to **Decal IT / Edit** to choose the projection mode before placing a decal.

### Target Topology

The default **Decal IT** mode uses the target mesh's topology for the projected decal. Start here for curved surfaces and details that cross a change in surface angle. If part of the decal disappears over an edge, adjust **Depth** until it reaches the intended surface. The example uses **38 cm** to reach across the step in this model.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.2.0/03-target-topology.gif')">
    <img :src="withBase('/images/decal-it/1.2.0/03-target-topology.gif')" alt="Target Topology projecting the BAM-Shift decal across a stepped surface" width="1456" height="966" loading="lazy" decoding="async">
  </a>
</figure>

#### Mesh Decal UVs

The color grid makes the UVs on the BAM-Fold decal visible. Watch the labeled cells follow Suzanne's forehead and brow as the decal moves and resizes.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.2.0/mesh-decal-uvs.gif')">
    <img :src="withBase('/images/decal-it/1.2.0/mesh-decal-uvs.gif')" alt="Color checker showing BAM-Fold decal UVs as the decal moves and resizes on Suzanne" width="1176" height="844" loading="lazy" decoding="async">
  </a>
</figure>

#### Surface UV Projection on Suzanne

Target Topology adapts the decal’s UVs to the shape of the target mesh. This 360° view shows how a single decal wraps across Suzanne’s face, ears, and the back of the head.

<figure class="bam-media-card">
  <video controls autoplay loop muted playsinline preload="metadata" width="1040" height="880" aria-label="360-degree view of a decal wrapping around Suzanne">
    <source :src="withBase('/videos/decal-it/suzanne-surface-uv-360.mp4')" type="video/mp4">
    <img :src="withBase('/images/decal-it/suzanne-surface-uv-360.gif')" alt="A 360-degree view of Suzanne showing the same decal wrapping across the face, ears, and back of the head" width="880" height="744" loading="lazy" decoding="async">
  </video>
  <figcaption>
    <a :href="withBase('/videos/decal-it/suzanne-surface-uv-360.mp4')">MP4</a>
    ·
    <a :href="withBase('/images/decal-it/suzanne-surface-uv-360.gif')">GIF</a>
  </figcaption>
</figure>

### Simple Mode

Choose **Decal IT (Simple)** to project the source decal's own mesh. If the decal needs more geometry to follow a curve, raise **Surface → Subdivide** while checking the result on the target.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.1.5/05-simple-mode.gif')">
    <img :src="withBase('/images/decal-it/1.1.5/05-simple-mode.gif')" alt="Simple Mode projecting the source mesh with added subdivision across a curved panel" width="1456" height="1002" loading="lazy" decoding="async">
  </a>
</figure>

### Volume Mode (Beta)

Choose **Decal IT (Volume)** for raised geometry or details such as a peeling label. The contact area follows the target while the decal retains its raised shape. Inspect the result from the side to check contact and clearance.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.1.5/06-volume-mode.gif')">
    <img :src="withBase('/images/decal-it/1.1.5/06-volume-mode.gif')" alt="A side view shows the preserved curled edge of the KODAR decal in Volume Mode" width="1456" height="742" loading="lazy" decoding="async">
  </a>
</figure>

## Decal Carve

1. Open the placed decal with **Decal IT / Edit** and click **Carve** in the bottom overlay.
2. Left-click to add points around the area you want to cut. Press `Enter` to apply the polygon.
3. To restore part of a cut, open **Carve** again, use `Ctrl` + left-click to draw the restore polygon, and press `Enter`.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.2.0/04-decal-carve.gif')">
    <img :src="withBase('/images/decal-it/1.2.0/04-decal-carve.gif')" alt="Cutting both chevrons out of BAM-Shift and restoring the outer chevron with a second polygon" width="1456" height="1002" loading="lazy" decoding="async">
  </a>
</figure>

## Bake and Delete

- **Bake** converts the selected editable decals into plain meshes with applied modifiers. Use it when you are ready to edit the resulting mesh directly in Blender.
- **Delete Decals** removes selected editable or baked decals from the scene and cleans up their unused **DecalsData** helpers. Use the trash button beside the placement controls. With only decal objects selected in Object Mode, `Delete` in the 3D Viewport opens the same confirmation dialog.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.1.5/11-bake-and-delete.gif')">
    <img :src="withBase('/images/decal-it/1.1.5/11-bake-and-delete.gif')" alt="Baking a decal, then deleting baked and editable decals using the keyboard and sidebar" width="1456" height="966" loading="lazy" decoding="async">
  </a>
</figure>

## Earlier Demos

These recordings show earlier versions of the sidebar and viewport tools.

<details class="custom-block details">
  <summary>Interactive Placement</summary>
  <img :src="withBase('/images/decal-it/placement_small.gif')" alt="Earlier interactive placement GIF" loading="lazy" decoding="async">
  <video controls muted playsinline preload="none">
    <source :src="withBase('/videos/decal-it/placement.mp4')" type="video/mp4">
  </video>
</details>

<details class="custom-block details">
  <summary>Resize and Transform</summary>
  <img :src="withBase('/images/decal-it/Resize_small.gif')" alt="Earlier resize and transform GIF" loading="lazy" decoding="async">
  <video controls muted playsinline preload="none">
    <source :src="withBase('/videos/decal-it/resize.mp4')" type="video/mp4">
  </video>
</details>

<details class="custom-block details">
  <summary>Target Topology</summary>
  <img :src="withBase('/images/decal-it/Topology_small.gif')" alt="Earlier Target Topology GIF" loading="lazy" decoding="async">
  <video controls muted playsinline preload="none">
    <source :src="withBase('/videos/decal-it/topology.mp4')" type="video/mp4">
  </video>
</details>

<details class="custom-block details">
  <summary>Volume Mode</summary>
  <video controls muted playsinline preload="none">
    <source :src="withBase('/videos/decal-it/decal-volume.mp4')" type="video/mp4">
  </video>
</details>

<details class="custom-block details">
  <summary>Decal Carve</summary>
  <img :src="withBase('/images/decal-it/Decal%20Carve_small.gif')" alt="Earlier Decal Carve GIF" loading="lazy" decoding="async">
  <video controls muted playsinline preload="none" :poster="withBase('/images/decal-it/gallery-3.jpg')">
    <source :src="withBase('/videos/decal-it/decal-carve.mp4')" type="video/mp4">
  </video>
</details>

<details class="custom-block details">
  <summary>Decal Creation</summary>
  <video controls muted playsinline preload="none">
    <source :src="withBase('/videos/decal-it/decal-creation.mp4')" type="video/mp4">
  </video>
</details>
