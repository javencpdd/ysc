<script setup lang="ts">
import { computed, ref } from 'vue'
import { Waypoints } from 'lucide-vue-next'
import { fields } from './snapshot'
import { fmt, deg, qualityName, duration } from '@/shared/ui/format'
const legs = [
  ['LF', '左前'],
  ['RF', '右前'],
  ['LB', '左后'],
  ['RB', '右后'],
]
const parts = ['侧摆', '髋关节', '膝关节']
const degrees = ref(false)
const angles = computed(() => fields.value?.joint_angle)
const speed = computed(() => fields.value?.joint_velocity)
function angle(index: number) {
  const v = angles.value?.value?.[index]
  return v == null ? '—' : degrees.value ? fmt(deg(v), 1) + '°' : fmt(v, 3)
}
</script>
<template>
  <section class="panel">
    <div class="panel-head">
      <div class="inline wrap">
        <h2><Waypoints />关节状态</h2>
        <span class="tag" :class="angles?.quality === 'fresh' ? 'ok' : ''">{{
          angles?.value
            ? angles.value.length + ' / 12 · ' + duration(angles.age_ms)
            : qualityName[angles?.quality || 'waiting']
        }}</span>
        <span v-if="!speed?.value" class="tiny muted"
          >角速度{{ qualityName[speed?.quality || 'waiting'] }}</span
        >
      </div>
      <div class="segments">
        <button :aria-pressed="!degrees" @click="degrees = false">弧度</button
        ><button :aria-pressed="degrees" @click="degrees = true">角度</button>
      </div>
    </div>
    <div class="legs">
      <article v-for="([id, label], n) in legs" :key="id">
        <div class="leg-head">
          <h3>
            {{ label }} <b>{{ id }}</b>
          </h3>
          <span>{{ degrees ? '°' : 'rad' }}</span><span>rad/s</span>
        </div>
        <div v-for="(part, i) in parts" :key="part" class="joint" :data-joint="id + i">
          <span>{{ part }}</span><span>{{ angle(n * 3 + i) }}</span>
          <span :class="{ muted: !speed?.value }">{{ fmt(speed?.value?.[n * 3 + i], 3) }}</span>
        </div>
      </article>
    </div>
  </section>
</template>
<style scoped>
.legs {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}
article {
  border: 1px solid var(--line-2);
  border-radius: 10px;
  overflow: hidden;
}
.leg-head,
.joint {
  display: grid;
  grid-template-columns: 1.1fr 0.95fr 0.95fr;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  text-align: right;
}
.leg-head {
  background: #f4f7fa;
  color: var(--sub);
  font-size: 12px;
}
.leg-head h3,
.joint span:first-child {
  text-align: left;
  color: var(--text);
}
.leg-head h3 {
  font-size: 13px;
}
.leg-head b {
  font: 12px var(--mono);
  margin-left: 3px;
  color: var(--sub);
}
.joint {
  font: 13px var(--mono);
  border-top: 1px solid var(--line-2);
}
.joint span:first-child {
  font: 12px var(--sans);
  color: var(--sub);
}
@media (max-width: 1120px) {
  .legs {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 570px) {
  .legs {
    grid-template-columns: minmax(0, 1fr);
    gap: 9px;
  }
}
</style>
