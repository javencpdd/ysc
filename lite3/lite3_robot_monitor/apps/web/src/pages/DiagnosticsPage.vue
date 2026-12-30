<script setup lang="ts">
import { duration, fmt } from '@/shared/ui/format'
import TopicHealth from '@/features/diagnostics/TopicHealth.vue'
import PacketTable from '@/features/diagnostics/PacketTable.vue'
import RawFrames from '@/features/diagnostics/RawFrames.vue'
import AuditLog from '@/features/diagnostics/AuditLog.vue'
import ResourceUsage from '@/features/diagnostics/ResourceUsage.vue'
import { useReport } from '@/features/diagnostics/diagnostics'
import ClockPanel from '@/features/clock/ClockPanel.vue'
const { report, issue } = useReport()
</script>
<template>
  <div class="page">
    <div class="title-row">
      <h1>运行诊断</h1>
      <p>页面推送和设备采样独立计时</p>
    </div>
    <div v-if="issue" class="notice error">{{ issue }}</div>
    <template v-else-if="report">
      <div class="panel metrics">
        <span
          >浏览器 <b>{{ report.gateway.viewers }}</b></span
        >
        <span
          >快照 <b>{{ fmt(report.gateway.hz, 1) }} Hz</b></span
        >
        <span
          >收样到发出 P95 <b>{{ duration(report.gateway.p95_age_ms) }}</b></span
        >
        <span
          >快照编码 P95 <b>{{ fmt(report.gateway.p95_encode_ms) }} ms</b></span
        >
        <span
          >发送 P95 <b>{{ fmt(report.gateway.p95_send_ms) }} ms</b></span
        >
        <span
          >覆盖 <b>{{ report.gateway.replaced }}</b></span
        >
        <span
          >写超时 <b>{{ report.gateway.write_timeouts }}</b></span
        >
      </div>
      <TopicHealth :report="report" />
      <ClockPanel readonly />
      <ResourceUsage :report="report" />
      <PacketTable :report="report" />
      <div class="grid2"><RawFrames :key="report.source.epoch" /><AuditLog :report="report" /></div>
    </template>
    <div v-else class="empty">读取诊断信息…</div>
  </div>
</template>
<style scoped>
.metrics {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
  color: var(--sub);
  font-size: 13px;
}
.metrics b {
  color: var(--text);
  font: 600 15px var(--mono);
  margin-left: 6px;
}
</style>
