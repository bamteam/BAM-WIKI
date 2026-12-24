<script setup>
import { computed } from 'vue'
import { withBase } from 'vitepress'

const props = defineProps({ addon: { type: String, default: '' }, catalog: Boolean })
const addons = [
  { id: 'automat', name: 'BAM AutoMat', version: '1.3.1', blender: '4.2+', icon: '/images/automat/thumbnail-256.png', description: 'Batch material creation, texture presets and material management.', store: 'https://extensions.blender.org/add-ons/bam/', source: 'https://github.com/bamteam/BAM-WIKI/tree/main/addons/automat/BAM', docs: '/addons/automat/' },
  { id: 'decal-it', name: 'BAM Decalit', version: '1.2.0', blender: '5.0+', icon: '/images/decal-it/decalit-icon.png', description: 'Texture atlas conversion, mesh decal placement and reusable libraries.', store: 'https://extensions.blender.org/add-ons/bam-decalit/', source: 'https://github.com/bamteam/BAM-WIKI/tree/main/addons/decalit', docs: '/addons/decal-it/' }
]
const entries = computed(() => props.addon ? addons.filter(a => a.id === props.addon) : addons)
</script>

<template>
  <div :class="['bam-release-links', { 'bam-release-catalog': catalog }]" aria-label="Official add-on links">
    <section v-for="entry in entries" :key="entry.id" :class="['bam-release', { 'bam-release-compact': !catalog }]" :aria-label="entry.name">
      <div class="bam-release-info">
        <img v-if="catalog" class="bam-release-icon" :src="withBase(entry.icon)" alt="" width="48" height="48">
        <div>
          <h3 v-if="catalog">{{ entry.name }}</h3>
          <span v-else class="bam-release-title">{{ entry.name }}</span>
          <div class="bam-release-meta">v{{ entry.version }} <span aria-hidden="true">·</span> Blender {{ entry.blender }} <span aria-hidden="true">·</span> GPL-3.0+</div>
        </div>
      </div>
      <p v-if="catalog" class="bam-release-description">{{ entry.description }}</p>
      <div class="bam-release-actions">
        <a :href="entry.store" class="bam-release-button bam-release-primary" :aria-label="`Download ${entry.name} from Blender Extensions`">
          <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12m-5-5 5 5 5-5M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/></svg>
          <span>Get on Blender Extensions</span><svg class="bam-release-external" aria-hidden="true" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M5 11 11 5M5 5h6v6"/></svg>
        </a>
        <a :href="entry.source" class="bam-release-button" :aria-label="`Browse ${entry.name} source on GitHub`">
          <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m8 6-6 6 6 6m8-12 6 6-6 6m-2-14-4 16"/></svg>
          <span>GitHub source</span><svg class="bam-release-external" aria-hidden="true" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M5 11 11 5M5 5h6v6"/></svg>
        </a>
        <a v-if="catalog" :href="withBase(entry.docs)" class="bam-release-button bam-release-docs" :aria-label="`Read ${entry.name} documentation`">Documentation <span aria-hidden="true">→</span></a>
      </div>
    </section>
  </div>
</template>
