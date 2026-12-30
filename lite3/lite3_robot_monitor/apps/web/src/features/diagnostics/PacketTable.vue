<script setup lang="ts">
import { computed } from 'vue'
import { Network } from 'lucide-vue-next'
import { sourceName, duration, fmt } from '@/shared/ui/format'
import type { Report } from './diagnostics'
const props = defineProps<{ report: Report }>()
const rejected = computed(() =>
  Object.entries(props.report.inputs).map(([name, item]) => {
    const total = Object.values(item.invalid).reduce((a, b) => a + b, 0)
    return [
      name,
      total,
      Object.entries(item.invalid)
        .map(([k, n]) => k + ' × ' + n)
        .join(' / '),
    ] as const
  }),
)
</script>
<template>
  <section class="panel">
    <div class="panel-head">
      <h2><Network />输入话题与报文</h2>
      <span class="muted tiny">接收年龄按 103 本机单调时钟计算</span>
    </div>
    <div class="scroll">
      <table>
        <thead>
          <tr>
            <th>输入</th>
            <th>话题 / 消息码</th>
            <th>采样频率</th>
            <th>最新样本</th>
            <th>接收 P95</th>
            <th>接收数</th>
            <th>跳号</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="(source, name) in report.inputs" :key="name">
            <tr v-for="(item, key) in source.topics" :key="key">
              <td>
                <span :class="['tag', report.source.active === name ? 'ok' : '']">{{
                  sourceName(name)
                }}</span>
              </td>
              <td class="mono">{{ key }}</td>
              <td>{{ fmt(item.hz, 1) }} Hz</td>
              <td>{{ duration(item.age_ms) }}</td>
              <td>{{ duration(item.p95_ingest_ms) }}</td>
              <td>{{ item.total }}</td>
              <td>{{ item.skipped }}</td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>
    <footer class="flex wrap tiny muted">
      <span>已拒绝</span
      ><span v-for="[name, n, info] of rejected" :key="name"
        >{{ sourceName(name) }} {{ n }} {{ info }}</span
      >
    </footer>
  </section>
</template>
<style scoped>
footer {
  border-top: 1px solid var(--line-2);
  padding-top: 14px;
  gap: 14px;
}
</style>
