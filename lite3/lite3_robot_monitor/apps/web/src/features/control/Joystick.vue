<script setup lang="ts">
import { ref } from 'vue'
const props = defineProps<{ limits: number[] }>()
const emit = defineEmits<{ hold: [() => number[]]; stop: [] }>()
const x = ref(0),
  y = ref(0)
let pointer = -1
function start(event: PointerEvent) {
  if (pointer !== -1 || event.button !== 0 || !event.isPrimary) return
  pointer = event.pointerId
  ;(event.currentTarget as HTMLElement).setPointerCapture(pointer)
  move(event)
  emit('hold', () => [-y.value * props.limits[0], x.value * props.limits[1], 0])
}
function move(event: PointerEvent) {
  if (event.pointerId !== pointer) return
  const box = (event.currentTarget as HTMLElement).getBoundingClientRect()
  const dx = (event.clientX - box.x - box.width / 2) / (box.width * 0.4)
  const dy = (event.clientY - box.y - box.height / 2) / (box.height * 0.4)
  const k = Math.max(1, Math.hypot(dx, dy))
  x.value = dx / k
  y.value = dy / k
}
function end(event: PointerEvent) {
  if (pointer !== event.pointerId) return
  pointer = -1
  x.value = 0
  y.value = 0
  emit('stop')
}
</script>
<template>
  <div
    class="joystick"
    aria-label="平移摇杆"
    @contextmenu.prevent
    @pointerdown="start"
    @pointermove="move"
    @pointerup="end"
    @pointercancel="end"
    @lostpointercapture="end"
  >
    <i :style="{ left: 50 + 40 * x + '%', top: 50 + 40 * y + '%' }"></i>
  </div>
</template>
<style scoped>
.joystick {
  width: 150px;
  aspect-ratio: 1;
  position: relative;
  background:
    linear-gradient(var(--line), var(--line)) 50% 50% / 1px 100% no-repeat,
    linear-gradient(var(--line), var(--line)) 50% 50% / 100% 1px no-repeat,
    #f2f6f9;
  border: 1px solid var(--line);
  border-radius: 50%;
  touch-action: none;
  user-select: none;
  cursor: grab;
}
i {
  position: absolute;
  background: var(--teal);
  height: 31px;
  width: 31px;
  transform: translate(-50%, -50%);
  border-radius: 50%;
}
</style>
