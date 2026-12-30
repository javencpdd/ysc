<script setup lang="ts">
import { RadioTower } from 'lucide-vue-next'
import type { Report } from './diagnostics'
import { duration } from '@/shared/ui/format'
defineProps<{ report: Report }>()
const labels: Record<string, string> = {
  'ros1-bridge': 'ROS1 订阅桥',
  'ros2-bridge': 'ROS2 订阅桥',
  capture: '共享采集',
  publishd: '发布管理',
  control: '运动控制',
  video: '视频服务',
}
const good = ['idle', 'active', 'ready', 'running']
</script>
<template>
  <section class="panel">
    <div class="panel-head">
      <h2><RadioTower />服务心跳</h2>
      <span class="muted tiny">每 2 秒刷新</span>
    </div>
    <div class="services">
      <article v-for="(v, k) of report.services" :key="k">
        <h3 class="flex">
          <i
            :class="[
              'dot',
              good.includes(v.state)
                ? 'ok'
                : ['offline', 'error'].includes(v.state)
                  ? 'bad'
                  : v.state === 'disabled'
                    ? ''
                    : 'warn',
            ]"
          ></i
          >{{ labels[k] || k }}<small>{{ duration(v.age_ms) }}</small>
        </h3>
        <p class="muted small">{{ v.detail }}</p>
      </article>
    </div>
  </section>
</template>
<style scoped>
.services {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 13px;
}
article {
  background: #f5f8fa;
  padding: 13px 16px;
  border-radius: 9px;
}
h3 small {
  margin-left: auto;
  font: 11px var(--mono);
}
p {
  margin-top: 5px;
}
@media (max-width: 800px) {
  .services {
    grid-template-columns: 1fr 1fr;
  }
}
@media (max-width: 510px) {
  .services {
    grid-template-columns: 1fr;
  }
}
</style>
