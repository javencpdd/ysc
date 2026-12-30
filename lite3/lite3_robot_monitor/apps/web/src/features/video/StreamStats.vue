<script setup lang="ts">
import type { ReceiverStats } from './webrtc'
import { fmt, duration } from '@/shared/ui/format'
defineProps<{ stats: ReceiverStats | null; first: number | null }>()
</script>
<template>
  <section class="panel stats" aria-label="视频接收指标">
    <div>
      <span>实际帧率</span><strong>{{ fmt(stats?.fps, 1) }} <small>FPS</small></strong>
    </div>
    <div>
      <span>接收码率</span><strong>{{ fmt(stats ? stats.bps / 1e6 : null) }} <small>Mbps</small></strong>
    </div>
    <div>
      <span>画面大小</span><strong>{{ stats?.width ? stats.width + ' × ' + stats.height : '—' }}</strong>
    </div>
    <div>
      <span>丢帧 / 丢包</span><strong>{{ stats?.dropped ?? '—' }} / {{ stats?.lost ?? '—' }}</strong>
    </div>
    <div>
      <span>首帧耗时</span><strong>{{ duration(first) }}</strong>
    </div>
  </section>
</template>
<style scoped>
.stats {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 15px;
  font-size: 12px;
  color: var(--sub);
}
.stats div {
  display: grid;
  gap: 7px;
}
.stats strong {
  font: 600 16px var(--mono);
  color: var(--text);
}
small {
  font: 11px var(--sans);
}
@media (max-width: 730px) {
  .stats {
    grid-template-columns: repeat(3, 1fr);
  }
  .stats strong {
    font-size: 14px;
  }
}
</style>
