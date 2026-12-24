<script setup>
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { withBase } from 'vitepress'
import { decalItGallery as slides } from '../data/decalit-overview.mjs'

const currentSlide = ref(0)
const dragStart = ref(null)
const thumbStrip = ref(null)
const activeSlide = computed(() => slides[currentSlide.value])

function previousSlide() {
  currentSlide.value = (currentSlide.value + slides.length - 1) % slides.length
}
function nextSlide() {
  currentSlide.value = (currentSlide.value + 1) % slides.length
}
function goToSlide(index) {
  currentSlide.value = index
}

function onKeydown(event) {
  if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
    event.preventDefault()
    if (event.key === 'ArrowLeft') previousSlide()
    else nextSlide()
  }
}

function startDrag(event) {
  if (!event.isPrimary || event.button !== 0) return
  dragStart.value = { x: event.clientX, y: event.clientY, id: event.pointerId }
  event.currentTarget.setPointerCapture?.(event.pointerId)
}
function endDrag(event) {
  const start = dragStart.value
  if (!start || event.pointerId !== start.id) return
  dragStart.value = null
  const dx = event.clientX - start.x
  const dy = event.clientY - start.y
  if (Math.abs(dx) < 48 || Math.abs(dx) <= Math.abs(dy)) return
  if (dx > 0) previousSlide()
  else nextSlide()
}

// Keep the selected thumbnail visible without moving the document viewport.
function keepActiveThumbVisible() {
  const strip = thumbStrip.value
  const active = strip?.querySelector('[aria-current="true"]')
  if (!active) return
  const area = strip.getBoundingClientRect()
  const item = active.getBoundingClientRect()
  if (item.left < area.left) strip.scrollLeft += item.left - area.left - 4
  else if (item.right > area.right) strip.scrollLeft += item.right - area.right + 4
}
watch(currentSlide, keepActiveThumbVisible, { flush: 'post' })
onMounted(() => window.addEventListener('resize', keepActiveThumbVisible))
onBeforeUnmount(() => window.removeEventListener('resize', keepActiveThumbVisible))
</script>

<template>
  <section class="bam-slider" aria-label="BAM Decalit 1.2.0 gallery" aria-roledescription="carousel" tabindex="0" @keydown="onKeydown">
    <div class="bam-slider-viewport" @pointerdown="startDrag" @pointerup="endDrag" @pointercancel="dragStart = null" @lostpointercapture="dragStart = null">
      <figure class="bam-slider-slide">
        <img :key="activeSlide.image" :src="withBase(activeSlide.image)" :alt="activeSlide.alt" :width="activeSlide.width" :height="activeSlide.height" draggable="false">
      </figure>
    </div>

    <div class="bam-slider-panel">
      <div class="bam-slider-copy" aria-live="polite" aria-atomic="true">
        <p class="bam-slider-count">{{ currentSlide + 1 }} / {{ slides.length }} <span aria-hidden="true">&middot;</span> 1.2.0 release demos <template v-if="activeSlide.recordingLabel"><span aria-hidden="true">&middot;</span> {{ activeSlide.recordingLabel }}</template></p>
        <h3>{{ activeSlide.title }}</h3>
        <p>{{ activeSlide.caption }}</p>
        <a class="bam-gallery-link" :href="withBase(activeSlide.href)">View feature walkthrough <span aria-hidden="true">&rarr;</span></a>
      </div>
      <div class="bam-slider-controls" aria-label="Gallery controls">
        <button class="bam-slider-arrow" type="button" aria-label="Previous gallery image" @click="previousSlide"><span aria-hidden="true">&lsaquo;</span></button>
        <button class="bam-slider-arrow" type="button" aria-label="Next gallery image" @click="nextSlide"><span aria-hidden="true">&rsaquo;</span></button>
      </div>
    </div>

    <div ref="thumbStrip" class="bam-slider-thumbs" aria-label="Choose a gallery image">
      <button v-for="(slide, index) in slides" :key="slide.image" type="button" class="bam-slider-thumb" :aria-label="`Show ${slide.title}`" :aria-current="index === currentSlide ? 'true' : 'false'" @click="goToSlide(index)">
        <img :src="withBase(slide.thumb)" alt="" :width="slide.thumbWidth" :height="slide.thumbHeight" loading="lazy" decoding="async">
        <span>{{ slide.shortTitle }}</span>
      </button>
    </div>
  </section>
</template>
