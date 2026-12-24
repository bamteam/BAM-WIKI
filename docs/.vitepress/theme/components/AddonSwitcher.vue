<script setup>
import { computed } from 'vue'
import { useData, useRouter, withBase } from 'vitepress'

const { page } = useData()
const router = useRouter()
const addons = [
  { id: 'decal-it', name: 'BAM Decalit', href: '/addons/decal-it/' },
  { id: 'automat', name: 'BAM AutoMat', href: '/addons/automat/' }
]
const current = computed(() => {
  const relativePath = page.value.relativePath
  return addons.find(addon => relativePath.startsWith(`addons/${addon.id}/`))?.id ?? ''
})

const selectedAddon = computed({
  get: () => current.value,
  set: value => {
    const addon = addons.find(entry => entry.id === value)
    if (addon && addon.id !== current.value) router.go(withBase(addon.href))
  }
})
</script>

<template>
  <div class="bam-addon-switcher">
    <label for="bam-addon-select">Add-on documentation</label>
    <div class="bam-select-wrap">
      <select id="bam-addon-select" v-model="selectedAddon">
        <option value="" disabled>Select an add-on</option>
        <option v-for="addon in addons" :key="addon.id" :value="addon.id">{{ addon.name }}</option>
      </select>
      <svg class="bam-select-chevron" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg>
    </div>
  </div>
</template>
