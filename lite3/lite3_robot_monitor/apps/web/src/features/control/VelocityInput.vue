<script setup lang="ts">
import { ref } from 'vue'
const props = defineProps<{ limits: number[] }>()
const emit = defineEmits<{ hold: [() => number[]]; stop: [] }>()
const names = ['前后 · m/s', '横移 · m/s', '转向 · rad/s']
const draft = ref([0, 0, 0])
function start(event: PointerEvent) {
  if (!event.isPrimary || event.button !== 0) return
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
  const values = draft.value.map(Number)
  if (values.every((v, i) => Number.isFinite(v) && Math.abs(v) <= props.limits[i]))
    emit('hold', () => values)
}
</script>
<template>
  <div class="stack">
    <div class="axes">
      <label v-for="(name, i) in names" :key="name"
        >{{ name
        }}<input type="number" v-model.number="draft[i]" step="0.01" :max="limits[i]" :min="-limits[i]"
      /></label>
    </div>
    <button
      class="btn primary"
      @pointerdown="start"
      @pointerup="emit('stop')"
      @pointercancel="emit('stop')"
      @lostpointercapture="emit('stop')"
      @contextmenu.prevent
    >
      按住发送 · 松开归零
    </button>
  </div>
</template>
<style scoped>
.axes {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
.axes input {
  width: 100%;
  display: block;
  padding: 9px;
  border: 1px solid var(--line);
  border-radius: 7px;
  margin-top: 5px;
}
label {
  color: var(--sub);
  font-size: 12px;
}
button {
  touch-action: none;
  user-select: none;
}
</style>
