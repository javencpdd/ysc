<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { Activity } from 'lucide-vue-next'
import { deg, fmt } from '@/shared/ui/format'
import { fields, seriesEpoch, snapshot } from './snapshot'
import type { Fields } from '@/shared/api/types'

type Imu = NonNullable<Fields['imu']['value']>
type Sample = { t: number; value: Imu | null }
const options = [
  {
    label: '姿态角',
    unit: '°',
    axes: ['roll', 'pitch', 'yaw'],
    labels: ['横滚 Roll', '俯仰 Pitch', '航向 Yaw'],
    base: 1,
  },
  {
    label: '角速度',
    unit: 'rad/s',
    axes: ['roll_vel', 'pitch_vel', 'yaw_vel'],
    labels: ['横滚', '俯仰', '航向'],
    base: 0.1,
  },
  {
    label: '加速度',
    unit: 'm/s²',
    axes: ['x_acc', 'y_acc', 'z_acc'],
    labels: ['X 轴', 'Y 轴', 'Z 轴'],
    base: 1,
  },
] as const
const colors = ['#008c7d', '#4274d6', '#d78129']
const mode = ref(0)
const option = computed(() => options[mode.value])
const history = shallowRef<Sample[]>([])
const range = 15
const tip = ref<number | null>(null)
const hidden = ref<boolean[]>([false, false, false])
watch(
  seriesEpoch,
  () => {
    history.value = []
    tip.value = null
  },
  { flush: 'sync' },
)
watch(
  snapshot,
  (frame) => {
    if (!frame) return
    const t = frame.mono_ns / 1e9
    const next = history.value.filter((s) => t - s.t <= range)
    next.push({ t, value: frame.fields.imu.value })
    history.value = next
  },
  { immediate: true },
)

function valueAt(imu: Imu | null | undefined, i: number) {
  if (!imu) return null
  const value = imu[option.value.axes[i]]
  return mode.value === 0 ? deg(value) : value
}
const max = computed(() => {
  let max: number = option.value.base
  for (const { value } of history.value)
    for (let i = 0; i < 3; i++) if (!hidden.value[i]) max = Math.max(max, Math.abs(valueAt(value, i) ?? 0))
  const step = 10 ** (Math.floor(Math.log10(max)) - 1)
  return Math.ceil((max * 1.1) / (step * 2)) * step * 2
})
const end = computed(() => history.value.at(-1)?.t ?? 0)
const x = (t: number) => 100 * (1 - (end.value - t) / range)
const y = (v: number) => 50 - (v * 50) / max.value
const paths = computed(() =>
  colors.map((_, i) => {
    let d = '',
      last: number | undefined
    for (const s of history.value) {
      const v = valueAt(s.value, i)
      if (v === null) {
        last = undefined
        continue
      }
      d +=
        (last === undefined || s.t - last > 0.5 ? 'M' : 'L') +
        x(s.t).toFixed(2) +
        ' ' +
        y(v).toFixed(3) +
        ' '
      last = s.t
    }
    return d
  }),
)
const hover = computed(() =>
  tip.value == null ? null : (history.value.find((item) => x(item.t) >= tip.value!) ?? null),
)
function point(e: PointerEvent) {
  const box = (e.currentTarget as Element).getBoundingClientRect()
  tip.value = ((e.clientX - box.left) / box.width) * 100
}
</script>
<template>
  <section class="panel chart">
    <div class="panel-head">
      <h2><Activity />惯性测量 <small>IMU</small></h2>
      <div class="segments">
        <button v-for="(o, i) in options" :key="o.label" :aria-pressed="mode === i" @click="mode = i">
          {{ o.label }}
        </button>
      </div>
    </div>
    <div class="legend">
      <button
        v-for="(color, i) in colors"
        :key="color"
        :aria-pressed="!hidden[i]"
        :class="{ dim: hidden[i] }"
        @click="hidden[i] = !hidden[i]"
      >
        <span><i :style="{ background: color }"></i>{{ option.labels[i] }}</span>
        <strong
          >{{ fmt(valueAt(fields?.imu.value, i), 2) }} <small>{{ option.unit }}</small></strong
        >
      </button>
    </div>
    <div class="plot" @pointermove="point" @pointerleave="tip = null">
      <div
        v-for="v in [1, 0.5, 0, -0.5, -1]"
        :key="v"
        class="grid-line"
        :style="{ top: 50 - 50 * v + '%' }"
      >
        <span>{{ Number((max * v).toFixed(3)) }}</span>
      </div>
      <span
        class="tick"
        v-for="s in [15, 12, 9, 6, 3, 0]"
        :key="s"
        :style="{ left: 100 - (s / range) * 100 + '%' }"
        >{{ s ? '-' + s + 's' : '现在' }}</span
      >
      <svg
        viewBox="0 0 100 100"
        width="100%"
        height="100%"
        preserveAspectRatio="none"
        role="img"
        :aria-label="option.label + '近 15 秒趋势'"
      >
        <path
          v-for="(path, i) in paths"
          :key="i"
          v-show="!hidden[i]"
          :d="path"
          stroke-width="1.9"
          fill="none"
          stroke-linejoin="round"
          vector-effect="non-scaling-stroke"
          :stroke="colors[i]"
        />
      </svg>
      <span v-if="!fields?.imu.value" class="placeholder">等待新鲜 IMU 数据</span>
      <div v-if="hover?.value" class="cursor" :style="{ left: x(hover.t) + '%' }">
        <div :class="['tip', { right: x(hover.t) > 55 }]">
          <div>{{ fmt(hover.t - end, 1) }} s</div>
          <div v-for="(color, i) in colors" :key="color">
            <i :style="{ background: color }"></i>{{ fmt(valueAt(hover.value, i)) }} {{ option.unit }}
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
<style scoped>
.chart {
  display: flex;
  flex-direction: column;
}
.panel-head h2 small {
  font: 12px var(--mono);
}
.legend {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.legend button {
  display: grid;
  justify-content: start;
  text-align: left;
  gap: 4px;
}
.legend span {
  font-size: 12px;
  color: var(--sub);
}
i {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  margin-right: 8px;
}
.legend .dim {
  opacity: 0.45;
}
.legend strong {
  font: 600 clamp(17px, 1.6vw, 23px) var(--mono);
  letter-spacing: -0.045em;
}
.legend small {
  font: 12px var(--sans);
  letter-spacing: 0;
}
.plot {
  position: relative;
  flex: 1;
  min-height: 174px;
  margin: 29px 15px 29px 46px;
  cursor: crosshair;
}
.grid-line {
  height: 0;
  border-top: 1px dashed var(--line);
  left: 0;
  right: 0;
  position: absolute;
}
.grid-line span,
.tick {
  position: absolute;
  white-space: nowrap;
  color: var(--sub);
  font: 11px var(--mono);
}
.grid-line span {
  right: calc(100% + 9px);
  transform: translateY(-50%);
}
.tick {
  top: calc(100% + 14px);
  transform: translateX(-50%);
}
.plot svg {
  position: absolute;
  inset: 0;
}
.placeholder {
  position: absolute;
  left: 50%;
  top: 50%;
  transform: translate(-50%, -50%);
  padding: 7px 15px;
  white-space: nowrap;
  color: var(--sub);
  background: #ffffffee;
  font-size: 13px;
}
.cursor {
  border-left: 1px solid var(--text);
  height: 100%;
  position: absolute;
  top: 0;
  pointer-events: none;
}
.tip {
  position: absolute;
  left: 8px;
  top: 10%;
  background: #102638e8;
  color: white;
  border-radius: 8px;
  padding: 10px 13px;
  font: 12px/1.8 var(--mono);
  white-space: nowrap;
}
.right {
  left: auto;
  right: 8px;
}
@media (max-width: 480px) {
  .legend small {
    display: block;
  }
  .plot {
    margin-left: 34px;
    min-height: 155px;
  }
  .segments {
    width: 100%;
  }
}
</style>
