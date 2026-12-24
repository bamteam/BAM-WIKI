---
layout: home
hero:
  name: BAM Addons
  text: Blender addon documentation hub
  tagline: Reference documentation, feedback, and bug reports for BAM Blender tools.
  image:
    src: /images/bam-logo.png
    alt: BAM logo
  actions:
    - theme: brand
      text: Get BAM add-ons
      link: /#get-bam-addons
    - theme: alt
      text: Browse source on GitHub
      link: https://github.com/bamteam/BAM-WIKI/tree/main/addons
    - theme: alt
      text: Report a Bug
      link: /feedback
---

<div class="bam-home-grid">
  <section class="bam-hero" id="get-bam-addons">
    <p class="bam-eyebrow">Official downloads · Open source</p>
    <h2>Get BAM on Blender Extensions</h2>
    <p class="bam-muted">Install the latest approved releases or browse their source code on GitHub.</p>
  </section>
  <AddonLinks catalog />

  <section class="bam-home-quick-links" aria-label="Core documentation paths">
    <a class="bam-card bam-home-card" href="addons/installation">
      <h3>Installation</h3>
      <p>Get BAM addons enabled in Blender and confirm they load correctly.</p>
    </a>
    <a class="bam-card bam-home-card" href="addons/">
      <h3>Addon Reference</h3>
      <p>Choose the BAM addon documentation section you need.</p>
    </a>
    <a class="bam-card bam-home-card" href="feedback">
      <h3>Feedback & Bugs</h3>
      <p>Report bugs and request improvements for BAM addons.</p>
    </a>
  </section>
</div>
