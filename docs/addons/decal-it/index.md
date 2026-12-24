# BAM Decal IT

<script setup>
import { withBase } from 'vitepress'
import { decalItHighlights } from '../../.vitepress/theme/data/decalit-overview.mjs'
</script>

<AddonLinks addon="decal-it" />

<div class="bam-decalit-intro">
  <p class="bam-decalit-lead">Create mesh decals from texture atlases, project them onto your models, and refine them directly in the Blender viewport.</p>
  <p>Version 1.2.0 adds Decal Maker and batch placement to the decal library, projection, and interactive editing workflow. <a href="changelog">Release notes</a> &middot; <a href="features#interface-overview">Interface overview</a></p>
</div>


## See Decalit in action

<BamGallerySlider />

Stills from the 1.2.0 release demos. Decal Maker and batch placement show an earlier development interface labeled v1.1.5. See [which samples ship with the add-on](./faq#are-the-demo-assets-included).

## Highlights

<div class="bam-decalit-highlights">
  <a v-for="feature in decalItHighlights" :key="feature.image" class="bam-decalit-highlight" :href="withBase(feature.href)">
    <img class="bam-decalit-preview" :src="withBase(feature.thumb)" :alt="feature.alt" :width="feature.thumbWidth" :height="feature.thumbHeight" loading="lazy" decoding="async">
    <div class="bam-decalit-highlight-copy">
      <h3>{{ feature.title }}</h3>
      <p>{{ feature.caption }}</p>
      <span class="bam-decalit-highlight-action">Explore feature <span aria-hidden="true">&rarr;</span></span>
    </div>
  </a>
</div>

## Start Here

<div class="bam-grid">
  <a class="bam-card" href="installation">
    <h3>Installation</h3>
    <p>Install the addon and confirm the panel loads in Blender.</p>
  </a>
  <a class="bam-card" href="quick-start">
    <h3>Quick Start</h3>
    <p>Follow the shortest path from addon setup to a placed decal.</p>
  </a>
  <a class="bam-card" href="features">
    <h3>Features</h3>
    <p>Review projection modes, library tools, carving, and edit workflows.</p>
  </a>
  <a class="bam-card" :href="withBase('/feedback?addon=decal-it')">
    <h3>Feedback</h3>
    <p>Report bugs or request improvements through GitHub Issues.</p>
  </a>
</div>

## Official Sources

- [Download BAM Decalit on Blender Extensions](https://extensions.blender.org/add-ons/bam-decalit/)
- [Browse the released source on GitHub](https://github.com/bamteam/BAM-WIKI/tree/main/addons/decalit)
