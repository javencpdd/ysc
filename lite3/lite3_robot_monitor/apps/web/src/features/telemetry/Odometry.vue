<script setup lang="ts">
import { computed } from 'vue'
import { ScanLine } from 'lucide-vue-next'
import { fmt, duration, qualityName } from '@/shared/ui/format'
import { fields } from './snapshot'
const item = computed(() => fields.value?.odometry)
const rows = computed(() => [
  { title: '位置', axis: item.value?.value?.position, unit: ['m', 'm', 'rad'] },
  { title: '里程计速度', axis: item.value?.value?.velocity, unit: ['m/s', 'm/s', 'rad/s'] },
  { title: '机体系速度', axis: fields.value?.velocity_body.value, unit: ['m/s', 'm/s', 'rad/s'] },
])
const axes = ['x', 'y', 'yaw'] as const
</script>
<template>
  <section class="panel odom">
    <div class="panel-head">
      <h2><ScanLine />位姿与速度</h2>
      <span class="tag" :class="item?.quality === 'fresh' ? 'ok' : ''">{{
        item?.quality === 'fresh' ? duration(item.age_ms) : qualityName[item?.quality || 'waiting']
      }}</span>
    </div>
    <div v-for="row in rows" :key="row.title" class="vector">
      <div class="between">
        <h3>{{ row.title }}</h3>
        <small>{{ row.axis ? '' : row.title === '机体系速度' ? '等待补充状态' : '等待里程计' }}</small>
      </div>
      <div class="values">
        <div v-for="(key, i) in axes" :key="key">
          <small>{{ key.toUpperCase() }} · {{ row.unit[i] }}</small
          ><strong>{{ fmt(row.axis?.[key], 3) }}</strong>
        </div>
      </div>
    </div>
  </section>
</template>
<style scoped>
.odom {
  display: flex;
  flex-direction: column;
}
.vector {
  padding: 12px 0;
  border-bottom: 1px solid var(--line-2);
  flex: 1;
  display: grid;
  gap: 8px;
}
.vector:nth-child(2) {
  padding-top: 0;
}
.vector:last-child {
  padding-bottom: 0;
  border: none;
}
.vector h3 {
  font-size: 13px;
}
.values {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  align-items: end;
}
.values div {
  display: grid;
  gap: 2px;
}
.values strong {
  font: 600 18px var(--mono);
  letter-spacing: -0.05em;
}
.values small {
  font-size: 11px;
}
@media (max-width: 460px) {
  .values strong {
    font-size: 16px;
  }
}
</style>
