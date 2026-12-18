# Decal IT 1.2.0 Changelog

<script setup>
import { withBase } from 'vitepress'
import DecalItReleaseSelect from '../../.vitepress/theme/components/DecalItReleaseSelect.vue'
</script>

<DecalItReleaseSelect version="1.2.0" />

Changes since the [published 1.1.3 release](https://extensions.blender.org/add-ons/bam-decalit/versions/).

The four BAM TEST Logos samples ship with this release. The GIFs also show [example scenes and libraries](./faq#are-the-demo-assets-included) prepared for the demonstrations.

## Decal Maker

- Turn a textured atlas plane into individual mesh decals. Decal Maker can read the opacity input from the material or use an image and channel you select under **Mask Source**.
- Refine automatic detection with **Alpha Threshold**, **Merge Gap**, **Speck Filter**, and **Mesh Detail**. Toggle **Live Update** and inspect the generated mesh, group colors, numbers, and pivots in the viewport.
- Select islands with Blender's box, lasso, or circle tools. Add islands to a group, create a new group, ungroup, or delete. Undo manual edits from the viewport toolbar.
- Split a group with an open cut or extract part of it with a closed cut. Adjust each decal's pivot by choosing a preset or picking a point in the viewport.
- Save preparation settings and manual groups on the source atlas. Create separate mesh objects in the scene, add them to the selected library, or create a new library for them. [Decal Maker walkthrough](./features#decal-maker)

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/decal-maker/01-prepare-damaged-stickers.gif')">
    <img :src="withBase('/images/decal-it/decal-maker/01-prepare-damaged-stickers.gif')" alt="Damaged Stickers atlas with the Mesh Detail and Speck Filter sliders" width="1740" height="1012" loading="lazy" decoding="async">
  </a>
  <figcaption>Adjust Mesh Detail and Speck Filter to refine the detected islands.</figcaption>
</figure>

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/decal-maker/04-edit-garbage-pile-groups.gif')">
    <img :src="withBase('/images/decal-it/decal-maker/04-edit-garbage-pile-groups.gif')" alt="Garbage Pile atlas with six groups selected and the cut across group 19" width="1740" height="1012" loading="lazy" decoding="async">
  </a>
  <figcaption>Merge six Garbage Pile groups, then use Cut to separate the small fragment from group 19.</figcaption>
</figure>

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/decal-maker/02-create-damaged-stickers-meshes.gif')">
    <img :src="withBase('/images/decal-it/decal-maker/02-create-damaged-stickers-meshes.gif')" alt="Damaged Stickers mesh objects selected individually with visible pivots" width="1740" height="1012" loading="lazy" decoding="async">
  </a>
  <figcaption>Create 12 separate mesh decals and inspect their pivots and wireframe.</figcaption>
</figure>

## Placement and editing

- **Decal IT / Edit** combines placement and editing. It edits the selected editable decal or starts placement from the library. A single decal dragged from the sidebar enters Edit Mode at the drop point, and you can drag the next decal directly from the library.
- Select multiple cards with `Ctrl` + click or select a range with `Shift` + click. Drag the batch onto a surface, scale it with the wheel, and rotate it with `Ctrl` + wheel.
- Move with `G`, constrain movement to a local axis, or hold the middle mouse button to pick an axis by direction. A dashed guide marks the active axis. Use `S` to scale, `R` to rotate, `Shift` + `R` to switch gizmos, and `Shift` + `D` to duplicate and continue editing.
- **Scale with Fast Align** optionally sizes the decal to the distance between the two alignment points. Side handles resize one dimension, and the viewport separates the move-plane handles and rotation arcs more clearly as the view changes.
- **Auto Offset** is enabled by default for new decals. It separates overlapping projections on the same surface. Hold `Shift` while dragging the blue Z handle to reorder a decal. The overlay shows its current layer. Overlapping projected copies can use depth-tested alpha while their library materials stay intact.
- Bake multiple selected decals in one action. Use the trash button beside the placement controls or press `Delete` with decals selected to open a confirmation and remove editable or baked decals together with their unused **DecalsData** helpers.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.2.0/01-drag-and-drop.gif')">
    <img :src="withBase('/images/decal-it/1.2.0/01-drag-and-drop.gif')" alt="Decals dragged onto Suzanne and adjusted in the viewport" width="1456" height="1002" loading="lazy" decoding="async">
  </a>
  <figcaption>Drag a decal onto the mesh and edit it at the drop point.</figcaption>
</figure>

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/decal-maker/03-place-garbage-pile-decals.gif')">
    <img :src="withBase('/images/decal-it/decal-maker/03-place-garbage-pile-decals.gif')" alt="Two batches of Garbage Pile decals placed on a terrain mesh" width="1740" height="1012" loading="lazy" decoding="async">
  </a>
  <figcaption>Pick three decals with Ctrl, then use Shift to select and place another eight.</figcaption>
</figure>

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.2.0/02-scale-and-rotate.gif')">
    <img :src="withBase('/images/decal-it/1.2.0/02-scale-and-rotate.gif')" alt="A decal resizing with S and rotating with R" width="1456" height="1002" loading="lazy" decoding="async">
  </a>
  <figcaption>Scale and rotate an existing decal with S and R.</figcaption>
</figure>

## Library, previews, and sidebar

- **BAM TEST Logos** includes **BAM-Decal-IT**, **BAM-Fold**, **BAM-Shift**, and **Like**. Their mesh proportions match the artwork, and drag-and-drop keeps those proportions. **BAM** and **USER** badges identify the source of each decal. Use **Show BAM Test Logos** in the add-on preferences to hide the sample collection.
- Browse the resizable thumbnail grid or use the multi-column **List View**. Search by name, drag the scrollbar thumb or resize grip, and hover over a name to see its preview.
- Choose **Dark Gray**, **Light Gray**, **Checkerboard**, or **Gray Gradient** per preview. Set a default for new decals in Preferences. **Preview Settings** now groups the render controls, and **Update Preview** refreshes the current item. Hold `Shift` to refresh all.
- Preview jobs can reuse a Blender worker. Refreshes replace stale jobs and check rendered files before updating the library. Name collisions use readable suffixes, and renames keep object references and library records in sync.
- The sidebar indents **Decal Properties**, **Surface**, and **Viewport** beneath their headers. Library controls have larger drag targets and context-sensitive cursors. The bottom editing toolbar provides **Carve**, **Guides**, projection switches, and **Apply**. The status bar shows Decal IT shortcuts with key and action icons.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.2.0/07-decal-list-type.gif')">
    <img :src="withBase('/images/decal-it/1.2.0/07-decal-list-type.gif')" alt="Library switching to List View and showing a hover preview" width="1590" height="966" loading="lazy" decoding="async">
  </a>
  <figcaption>Switch to List View, filter the library, and hover to see a thumbnail.</figcaption>
</figure>

## Projection and compatibility

- **Normals** can use **Geometry Nodes** or the **Modifier** backend. Geometry Nodes is the default for new decals. Existing decals using Data Transfer keep that backend, and Replace, Mix, Add, Subtract, and Multiply remain available.
- Refined Target Topology surface UVs, triangulation, and patch updates as decals move across curved or stepped surfaces. Legacy decals keep their projection when opened, with the new surface UVs applied when a decal is moved and confirmed.
- Improved Fast Preview updates during placement, alignment, and flips, including retaining carve cuts when the preview changes. Projection can be rebuilt on confirmation.
- Restored the intended defaults for fields such as Depth, Offset, and Subdivide. Decal Maker resets atlas settings safely when changing sources in Blender 5.0.
- Minimum Blender version remains **5.0.0**. The new package was installed and checked against a scene and decal library saved by 1.1.3 on Blender 5.0.1, 5.1.2, 5.2.3 LTS, and 5.3.0.

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.2.0/03-target-topology.gif')">
    <img :src="withBase('/images/decal-it/1.2.0/03-target-topology.gif')" alt="A projected decal follows a stepped mesh" width="1456" height="966" loading="lazy" decoding="async">
  </a>
  <figcaption>Follow a change in surface angle with Target Topology.</figcaption>
</figure>

<figure class="bam-media-card">
  <a :href="withBase('/images/decal-it/1.2.0/04-decal-carve.gif')">
    <img :src="withBase('/images/decal-it/1.2.0/04-decal-carve.gif')" alt="A section of a decal is carved out and one chevron is restored" width="1456" height="1002" loading="lazy" decoding="async">
  </a>
  <figcaption>Remove part of a projected decal with Carve and restore part of the cut.</figcaption>
</figure>
