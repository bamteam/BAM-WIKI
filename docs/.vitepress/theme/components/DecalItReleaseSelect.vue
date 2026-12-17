<script setup>
import { onMounted } from 'vue'
import { useRouter, withBase } from 'vitepress'

const props = defineProps({
  version: { type: String, required: true },
})

const changelog = '/addons/decal-it/changelog'
const latest = '1.2.0'
const versions = [latest, '1.1.5', '1.0.0']
const router = useRouter()

function releasePath(version) {
  return version === latest ? changelog : `/addons/decal-it/releases/v${version.replaceAll('.', '-')}`
}

function selectVersion(event) {
  router.go(withBase(releasePath(event.target.value)))
}

onMounted(() => {
  if (props.version !== latest) return
  const hash = window.location.hash
  const archived = versions.slice(1).find(version => hash === `#_${version.replaceAll('.', '-')}`)
  if (archived) window.location.replace(withBase(releasePath(archived)))
})
</script>

<template>
  <label class="release-selector">
    <span>Version</span>
    <select :value="version" @change="selectVersion">
      <option v-for="entry in versions" :key="entry" :value="entry">{{ entry }}</option>
    </select>
  </label>
</template>

<style scoped>
.release-selector {
  display: inline-flex;
  align-items: center;
  gap: 12px;
  margin-block: 16px 6px;
  color: var(--vp-c-text-2);
  font-size: 14px;
  font-weight: 600;
}

select {
  appearance: auto;
  min-width: 106px;
  min-height: 40px;
  padding: 0 10px;
  border: 1px solid var(--vp-c-divider);
  border-radius: 6px;
  background: var(--vp-c-bg-soft);
  color: var(--vp-c-text-1);
  font: inherit;
  cursor: pointer;
  color-scheme: light;
}

:global(.dark) select {
  color-scheme: dark;
}

select:hover {
  border-color: var(--vp-c-text-2);
}

select:focus-visible {
  outline: 2px solid var(--vp-c-brand-1);
  outline-offset: 2px;
}

@media (pointer: coarse) {
  select {
    min-height: 44px;
    font-size: 16px;
  }
}
</style>
