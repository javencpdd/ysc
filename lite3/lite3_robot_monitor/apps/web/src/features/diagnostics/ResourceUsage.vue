<script setup lang="ts">
import { computed } from 'vue'
import { Layers3, Video } from 'lucide-vue-next'
import { fmt } from '@/shared/ui/format'
import type { Report } from './diagnostics'

type CaptureMetrics = {
  receivers: number
  modes: string[]
  kernel_drops: number
  decoded: Record<string, number>
  replaced: Record<string, number>
}
type Rate = { fps: number; bps: number; viewers?: number; peak10: number; gate_drops?: number }
type VideoMetrics = {
  inputs: number
  workers?: number
  viewers: number
  peers: number
  source?: Rate
  branches: Record<string, Rate>
  last_release_ms?: number
  worker_failures?: number
}
const props = defineProps<{ report: Report }>()
const capture = computed(() => props.report.services.capture?.metrics as CaptureMetrics | undefined)
const video = computed(() => props.report.services.video?.metrics as VideoMetrics | undefined)
const count = (v: Record<string, number>) => Object.values(v).reduce((n, value) => n + value, 0)
const demand = computed(
  () =>
    capture.value?.modes.map((s) => (s === 'status' ? '状态发布' : '手动或回退旁路')).join(' + ') || '暂无',
)
const rows = computed(() => {
  const results: { name: string; value: Rate }[] = []
  const stats = video.value
  if (stats?.source) results.push({ name: '相机输入', value: stats.source })
  for (const [id, rate] of Object.entries(stats?.branches ?? {})) {
    results.push({ name: '档位 ' + id, value: rate })
  }
  return results
})
</script>
<template>
  <section class="grid2">
    <article class="panel">
      <div class="panel-head">
        <h2><Layers3 />共享采集</h2>
        <span class="tag">{{ capture?.receivers ?? '—' }} 路接收</span>
      </div>
      <dl v-if="capture">
        <div>
          <dt>当前需求</dt>
          <dd>{{ demand }}</dd>
        </div>
        <div>
          <dt>累计解码</dt>
          <dd>{{ count(capture.decoded) }} 帧</dd>
        </div>
        <div>
          <dt>已合并的旧样本</dt>
          <dd>{{ count(capture.replaced) }} 帧</dd>
        </div>
        <div>
          <dt>内核丢包</dt>
          <dd>{{ capture.kernel_drops }}</dd>
        </div>
      </dl>
      <p v-else class="empty">等待采集进程上报</p>
    </article>
    <article class="panel">
      <div class="panel-head">
        <h2><Video />视频资源</h2>
        <span class="tag">{{ video?.viewers ?? '—' }} 人观看</span>
      </div>
      <div v-if="video">
        <div class="labels">
          <span
            >拉流 <b>{{ video.inputs }}</b></span
          ><span
            >编码档位 <b>{{ Object.keys(video.branches).length }}</b></span
          >
          <span
            >媒体进程 <b>{{ video.workers ?? 0 }}</b></span
          ><span
            >连接 <b>{{ video.peers }}</b></span
          >
        </div>
        <dl v-if="rows.length">
          <div v-for="row in rows" :key="row.name">
            <dt>
              {{ row.name }} <small v-if="row.value.viewers">{{ row.value.viewers }} 人</small>
            </dt>
            <dd>{{ fmt(row.value.fps, 1) }} FPS · {{ fmt(row.value.bps / 1e6) }} Mbps</dd>
          </div>
        </dl>
        <p v-else class="empty">{{ video.inputs ? '等待画面' : '未拉取视频流' }}</p>
        <p class="muted tiny">码率按单路压缩数据统计，不含协议开销。多位观众各自接收一份。</p>
      </div>
      <p v-else class="empty">等待视频进程上报</p>
    </article>
  </section>
</template>
<style scoped>
dl {
  display: grid;
  gap: 10px;
  margin-block: 12px;
}
dl > div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 5px;
  font-size: 13px;
}
dt,
.labels {
  color: var(--sub);
}
dd {
  font: 600 13px var(--mono);
  margin: 0;
}
.labels {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 13px;
}
.labels b {
  color: var(--text);
  font-family: var(--mono);
}
</style>
