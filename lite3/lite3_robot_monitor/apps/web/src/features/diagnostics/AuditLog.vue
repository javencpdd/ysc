<script setup lang="ts">
import { shallowRef, watch } from 'vue'
import { ScrollText, RefreshCw } from 'lucide-vue-next'
import { request } from '@/shared/api/http'
import { sourceName, duration } from '@/shared/ui/format'
import type { Report } from './diagnostics'
import { problem } from '@/shared/ui/useToast'
import type { AuditRow } from '@/shared/api/types'
const props = defineProps<{ report: Report }>()
const audit = shallowRef<AuditRow[]>([])
async function load() {
  try {
    audit.value = await request('/control/audit')
  } catch (e) {
    problem(e)
  }
}
watch(() => props.report.source.epoch, load, { immediate: true })
</script>
<template>
  <section class="panel">
    <div class="panel-head">
      <h2><ScrollText />切换记录与控制审计</h2>
      <button class="btn" @click="load"><RefreshCw :size="14" />读取审计</button>
    </div>
    <div class="events">
      <p v-for="v of report.events.slice(0, 5)" :key="v.id">
        <span>{{ duration(v.age_ms) }} 前</span> {{ v.actor }} · {{ sourceName(v.source) }} · {{ v.reason }}
      </p>
      <small v-if="report.event_gap">已覆盖 {{ report.event_gap }} 条旧记录</small>
    </div>
    <div v-if="audit.length" class="scroll">
      <table>
        <thead>
          <tr>
            <th>设备时间</th>
            <th>账号</th>
            <th>操作</th>
            <th>结果</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="v in audit" :key="v.id">
            <td>{{ new Date(v.ts * 1000).toLocaleString('zh-CN') }}</td>
            <td>{{ v.actor }}</td>
            <td>{{ v.action }}</td>
            <td>{{ v.result }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else class="empty">暂无控制审计记录</div>
  </section>
</template>
<style scoped>
.events {
  display: grid;
  gap: 6px;
  font-size: 13px;
  margin-bottom: 12px;
}
.events span {
  color: var(--sub);
}
.scroll {
  max-height: 330px;
}
</style>
