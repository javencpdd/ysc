<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { fmt } from '@/shared/ui/format'
const props = defineProps<{ limits: number[]; disabled: boolean; active: boolean }>()
const emit = defineEmits<{ hold: [() => number[]]; stop: [] }>()
const names = ['前后 · m/s', '横移 · m/s', '转向 · rad/s']
const draft = ref([0, 0, 0])
function inRange(value: number, i: number) {
  return Number.isFinite(value) && Math.abs(value) <= props.limits[i]
}
const valid = computed(() => draft.value.every(inRange))
let pointer: number | undefined
function start(event: PointerEvent) {
  if (props.disabled || !valid.value || pointer !== undefined || !event.isPrimary || event.button !== 0)
    return
  ;(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId)
  pointer = event.pointerId
  const values = [...draft.value]
  emit('hold', () => values)
}
function end(event: PointerEvent) {
  if (pointer !== event.pointerId) return
  pointer = undefined
  emit('stop')
}
watch(
  () => props.active,
  (active) => {
    if (!active) pointer = undefined
  },
)
</script>
<template>
  <div class="stack manual">
    <div class="flex wrap">
      <h3>手动设定</h3>
      <span class="muted small">正值为前进、右移、右转</span>
    </div>
    <div class="axes">
      <label v-for="(name, i) in names" :key="name"
        >{{ name
        }}<input
          type="number"
          v-model.number="draft[i]"
          :readonly="active"
          :aria-invalid="limits[i] != null && !inRange(draft[i], i)"
          required
          step="0.01"
          :max="limits[i]"
          :min="limits[i] == null ? undefined : -limits[i]"
        />
        <span v-if="limits[i] != null">±{{ fmt(limits[i]) }}</span>
      </label>
    </div>
    <button
      class="btn primary"
      :disabled="disabled || !valid"
      @pointerdown="start"
      @pointerup="end"
      @pointercancel="end"
      @lostpointercapture="end"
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
  margin: 5px 0;
  color: var(--text);
  font-size: 14px;
}
.axes input[aria-invalid='true'] {
  border-color: var(--red);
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
