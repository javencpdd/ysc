<script setup lang="ts">
import { onUnmounted, nextTick, ref, useId } from 'vue'
import { CircleHelp } from 'lucide-vue-next'
defineProps<{ label: string }>()
const id = useId()
const button = ref<HTMLButtonElement>()
const tip = ref<HTMLDivElement>()
const open = ref(false)
const pinned = ref(false)
function position() {
  if (!button.value || !tip.value) return
  const b = button.value.getBoundingClientRect()
  const el = tip.value
  el.style.left =
    Math.max(10, Math.min(innerWidth - el.offsetWidth - 10, b.left + b.width / 2 - el.offsetWidth / 2)) +
    'px'
  const below = b.bottom + 8
  el.style.top =
    (below + el.offsetHeight <= innerHeight ? below : Math.max(10, b.top - el.offsetHeight - 8)) + 'px'
}
function outside(e: Event) {
  if (!button.value?.contains(e.target as Node)) hide()
}
function show() {
  if (open.value) return
  open.value = true
  void nextTick(position)
  window.addEventListener('resize', position)
  document.addEventListener('pointerdown', outside)
  window.addEventListener('scroll', hide, true)
}
function hide() {
  open.value = false
  pinned.value = false
  window.removeEventListener('resize', position)
  document.removeEventListener('pointerdown', outside)
  window.removeEventListener('scroll', hide, true)
}
function toggle() {
  if (pinned.value) hide()
  else {
    pinned.value = true
    show()
  }
}
onUnmounted(hide)
</script>
<template>
  <button
    ref="button"
    type="button"
    class="help"
    :aria-label="label"
    :aria-describedby="open ? id : undefined"
    :aria-expanded="open"
    @focus="show"
    @blur="hide"
    @click="toggle"
    @keydown.esc="hide"
    @pointerenter="
      (e) => {
        if (e.pointerType === 'mouse') show()
      }
    "
    @pointerleave="
      () => {
        if (!pinned) hide()
      }
    "
  >
    <CircleHelp :size="15" aria-hidden="true" />
  </button>
  <Teleport to="body">
    <div v-if="open" ref="tip" :id="id" role="tooltip" class="help-text"><slot /></div>
  </Teleport>
</template>
<style scoped>
.help {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 27px;
  height: 27px;
  margin: -4px 0 -4px -6px;
  border-radius: 6px;
  color: var(--sub);
}
.help:hover,
.help[aria-expanded='true'] {
  background: var(--good-bg);
  color: var(--teal);
}
.help-text {
  position: fixed;
  z-index: 100;
  background: var(--ink);
  color: white;
  border-radius: 9px;
  box-shadow: 0 8px 24px #12283e24;
  max-width: min(280px, calc(100vw - 20px));
  padding: 10px 13px;
  font-weight: 400;
  line-height: 1.75;
  font-size: 13px;
  overflow-wrap: anywhere;
  pointer-events: none;
}
</style>
