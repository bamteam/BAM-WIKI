## Fast Preview

- With **Target Topology**, moving a decal and adjusting **Depth** are faster on dense meshes. The preview follows curves more closely, with fewer gaps while dragging.
- Gaps can still appear at sharp edges or near the depth limit. Release the mouse to check the full projection, including **Surface UV** if enabled, before clicking **Apply**.

## Depth and layers

- Dragging the blue **Z** arrow changes **Depth** twice as fast. The frame moves with it but stays close to the decal. **Overlay Distance** sets the base gap. Existing decals keep their saved values.
- Turn on **Guides** to see all four corner rays. Blue means a hit, orange a miss. Adjust Depth in **Target Topology** or **Volume** to see the projection range. Even with **Corner hits 0/4**, the center can still touch the surface.
- With **Auto Offset** on, hold **Shift** and drag the blue **Z** arrow to change the stacking order of overlapping decals. The overlay shows the current layer and total. With Auto Offset off, the same gesture adjusts **Offset**.

## Shading and projection

- Geometry Nodes transfers a normal to each face corner. Even flat-shaded decals now follow curved surfaces more closely in Cycles.
- Normal transfer reads the target's evaluated normals, including custom normals and changes from modifiers and Geometry Nodes. It accounts for unapplied non-uniform or mirrored scale on both objects.
- **Target Topology** samples the surface before **Offset** to reduce seams across sharp edges and narrow bevels.
- Target Topology restores intact quads where possible and preserves the target's triangulation. Clipped faces stay split. If Offset folds a quad over itself, Geometry Nodes splits it to prevent parts of the decal from facing backwards.

## Updating older scenes

Opening a file keeps your existing setup. To update the current scene, finish placement and use the **Update All Decal Normals** icon beside **Surface → Normals** in Object Mode.

- **Click** to update compatible Geometry Nodes setups, including hidden decals. Decals set to **Modifier** keep using Data Transfer.
- **Shift-click** to also convert compatible Data Transfer modifiers to Geometry Nodes.

One undo restores the previous setup. The update preserves decal settings and skips modified transfer graphs, decals shared between scenes and other unsupported setups. The system console lists the reasons.

## Placement and materials

- **Quick Edit** puts a BAM-Fold button beside the selection in Object Mode. Click to edit one decal or pick one from a multi-selection without losing the rest. The button requires viewport overlays and gizmos. Turn off **Show Quick Edit Button** in preferences to hide it.
- Updated the four packed textures in **BAM TEST Logos** (BAM-Decal-IT, BAM-Fold, BAM-Shift and Like).
- Drag a decal from the sidebar to see its thumbnail beside the cursor until the surface preview appears. The library checks files less often when redrawing thumbnails.
- **Decal Properties → Hide Backfaces on New Decals** is on by default. The back becomes transparent on first contact with a surface. The front stays visible in reflections with **Glossy** enabled.
- Toggle **Hide Backfaces** for one or more selected decals, even when they share a material. **Project onto Backfaces** still controls which target faces receive the projection.
- Placing the same decal again reuses its material and images, even after renaming the material or reopening the file. The library original stays unchanged. Cancelling removes unused preview materials.

## Ray visibility

- Use **Decal Properties → Ray Visibility** to change **Camera**, **Diffuse**, **Glossy**, **Transmission**, **Volume Scatter** and **Shadow** for all selected decals. Blender 5.2 and later also offer **Raycast**. New decals keep **Shadow** off by default.
- **Mixed** means the selected decals have different values. Click once to turn the setting off for all of them, then again to turn it on. Other selected objects keep their settings.
