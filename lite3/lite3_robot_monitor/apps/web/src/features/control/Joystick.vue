<script setup lang="ts">
import { ref, watch } from 'vue'
import { ChevronDown, ChevronLeft, ChevronRight, ChevronUp, RotateCcw, RotateCw } from 'lucide-vue-next'

const props = defineProps<{ limits: number[]; disabled: boolean; active: boolean }>()
const emit = defineEmits<{ hold: [() => number[]]; stop: [] }>()
type Stick = 'move' | 'turn'
const pointers: Record<Stick, number | undefined> = { move: undefined, turn: undefined }
const x = ref(0)
const y = ref(0)
const turn = ref(0)

function target() {
  return [-y.value, x.value, turn.value].map((axis, i) => Number((axis * props.limits[i]).toFixed(2)))
}
function start(stick: Stick, event: PointerEvent) {
  if (props.disabled || event.button !== 0 || pointers[stick] !== undefined) return
  const pad = event.currentTarget as HTMLElement
  pad.setPointerCapture(event.pointerId)
  pointers[stick] = event.pointerId
  move(stick, event)
  emit('hold', target)
}
function move(stick: Stick, event: PointerEvent) {
  if (props.disabled || pointers[stick] !== event.pointerId) return
  const box = (event.currentTarget as HTMLElement).getBoundingClientRect()
  const dx = event.clientX - box.left - box.width / 2
  if (stick === 'turn') {
    const travel = box.width / 2 - 22
    turn.value = Math.max(-1, Math.min(1, dx / travel))
    return
  }
  const dy = event.clientY - box.top - box.height / 2
  const radius = Math.max(box.width * 0.4, Math.hypot(dx, dy))
  x.value = dx / radius
  y.value = dy / radius
}
function reset(stick: Stick) {
  pointers[stick] = undefined
  if (stick === 'turn') turn.value = 0
  else x.value = y.value = 0
}
function end(stick: Stick, event: PointerEvent) {
  if (pointers[stick] !== event.pointerId) return
  reset(stick)
  if (pointers.move === undefined && pointers.turn === undefined) emit('stop')
  else emit('hold', target)
}
watch(
  () => props.active,
  (active) => {
    if (!active) {
      reset('move')
      reset('turn')
    }
  },
)
</script>
<template>
  <div class="sticks">
    <div class="stick-heading flex wrap">
      <h3>摇杆控制</h3>
      <span class="muted small">推得越远，速度越快，松开归零</span>
    </div>
    <div
      class="pad joystick"
      role="group"
      aria-label="平移摇杆"
      :aria-disabled="disabled"
      @contextmenu.prevent
      @pointerdown="start('move', $event)"
      @pointermove="move('move', $event)"
      @pointerup="end('move', $event)"
      @pointercancel="end('move', $event)"
      @lostpointercapture="end('move', $event)"
    >
      <ChevronUp class="up" />
      <ChevronDown class="down" />
      <ChevronLeft class="left" />
      <ChevronRight class="right" />
      <i :style="{ left: 50 + 40 * x + '%', top: 50 + 40 * y + '%' }"></i>
    </div>
    <div class="turn">
      <div class="between small">
        <span class="inline"><RotateCcw :size="16" />左转</span>
        <span class="inline">右转<RotateCw :size="16" /></span>
      </div>
      <div
        class="pad steering"
        role="group"
        aria-label="水平转向摇杆"
        :aria-disabled="disabled"
        @contextmenu.prevent
        @pointerdown="start('turn', $event)"
        @pointermove="move('turn', $event)"
        @pointerup="end('turn', $event)"
        @pointercancel="end('turn', $event)"
        @lostpointercapture="end('turn', $event)"
      >
        <div class="track">
          <span
            :style="{ left: 50 + 50 * Math.min(turn, 0) + '%', width: 50 * Math.abs(turn) + '%' }"
          ></span>
          <i :style="{ left: 50 + 50 * turn + '%' }"></i>
        </div>
      </div>
    </div>
  </div>
</template>
<style scoped>
.sticks {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr);
  gap: 14px clamp(14px, 3vw, 48px);
  align-items: center;
}
.stick-heading {
  grid-column: 1 / -1;
  gap: 3px 12px;
}
.pad {
  position: relative;
  background-color: #f2f6f9;
  border: 1px solid var(--line);
  touch-action: none;
  user-select: none;
  -webkit-touch-callout: none;
  cursor: grab;
}
.pad > * {
  pointer-events: none;
}
.pad:active {
  cursor: grabbing;
}
.pad[aria-disabled='true'] {
  cursor: default;
  opacity: 0.55;
}
.joystick {
  width: min(100%, 154px);
  justify-self: center;
  aspect-ratio: 1;
  background-image: linear-gradient(var(--line), var(--line)), linear-gradient(var(--line), var(--line));
  background-size:
    1px 75%,
    75% 1px;
  background-position: center;
  background-repeat: no-repeat;
  border-radius: 50%;
}
.joystick svg {
  position: absolute;
  height: 16px;
  width: 16px;
  color: var(--sub);
}
.up,
.down {
  left: calc(50% - 8px);
}
.left,
.right {
  top: calc(50% - 8px);
}
.up {
  top: 3px;
}
.down {
  bottom: 3px;
}
.left {
  left: 3px;
}
.right {
  right: 3px;
}
i {
  position: absolute;
  top: 50%;
  height: 32px;
  width: 32px;
  transform: translate(-50%, -50%);
  border-radius: 50%;
  background: var(--teal);
  box-shadow: 0 2px 5px #10263826;
}
.turn {
  width: min(100%, 310px);
  justify-self: center;
  color: var(--sub);
}
.steering {
  margin-top: 9px;
  height: 48px;
  padding-inline: 21px;
  border-radius: 24px;
  display: grid;
  align-items: center;
}
.track {
  position: relative;
  height: 4px;
  background: #c9d5df;
  border-radius: 4px;
}
.track::before {
  content: '';
  position: absolute;
  top: -8px;
  left: calc(50% - 1px);
  height: 20px;
  width: 2px;
  background: var(--faint);
}
.track span {
  position: absolute;
  height: 100%;
  background: var(--teal);
}
.steering i::after {
  content: '';
  position: absolute;
  inset: 10px 12px;
  border-inline: 2px solid white;
}
</style>
