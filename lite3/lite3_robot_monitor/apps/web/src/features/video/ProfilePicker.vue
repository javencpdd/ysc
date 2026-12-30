<script setup lang="ts">
import { computed } from 'vue'
import { CirclePlay, Square, SlidersHorizontal, Users } from 'lucide-vue-next'
import type { Camera, Profile } from '@/shared/api/types'
import { fmt } from '@/shared/ui/format'
const props = defineProps<{
  camera: Camera | null
  selected: string
  pick?: Profile
  actual?: Profile
  watching: boolean
  issue: string
}>()
const sharing = computed(() => {
  const camera = props.camera
  if (!camera?.branches.length) return '暂无'
  return (
    camera.profiles
      .filter((p) => camera.branches.includes(p.id))
      .map((p) => p.fps)
      .join(' / ') + ' FPS'
  )
})
defineEmits<{ select: [value: string]; start: []; stop: [] }>()
</script>
<template>
  <aside class="panel">
    <div class="panel-head">
      <h2><SlidersHorizontal />观看设置</h2>
      <span class="tag"
        ><Users :size="14" />{{ camera?.viewers ?? '—' }} / {{ camera?.max_viewers ?? '—' }} 人观看</span
      >
    </div>
    <div class="between">
      <h3>帧率上限</h3>
      <span class="tiny muted">FPS</span>
    </div>
    <div class="choices">
      <button
        v-for="p in camera?.profiles"
        :key="p.id"
        :aria-label="p.fps + ' FPS'"
        :aria-pressed="selected === p.id"
        :disabled="!camera?.enabled"
        @click="$emit('select', p.id)"
      >
        {{ p.fps }}
      </button>
    </div>
    <dl v-if="pick">
      <div>
        <dt>目标分辨率</dt>
        <dd>{{ pick.width }} × {{ pick.height }}</dd>
      </div>
      <div>
        <dt>目标码率</dt>
        <dd>{{ fmt(pick.bitrate / 1e6) }} Mbps</dd>
      </div>
      <div>
        <dt>单人每 10 分钟估算</dt>
        <dd>约 {{ fmt((pick.bitrate * 600) / 8e6, 1) }} MB</dd>
      </div>
      <div>
        <dt>当前生效上限</dt>
        <dd>{{ actual ? actual.fps + ' FPS' : watching ? '连接中' : '未开启' }}</dd>
      </div>
      <div>
        <dt>全机在用档位</dt>
        <dd>{{ sharing }}</dd>
      </div>
    </dl>
    <p v-if="watching && actual && pick && actual.id !== pick.id" role="status" class="muted tiny">
      等待 {{ pick.fps }} FPS 档的关键帧，当前仍显示 {{ actual.fps }} FPS 档。
    </p>
    <p v-if="issue || !camera?.enabled" class="notice warn">
      {{ issue || camera?.detail || '正在读取视频服务能力' }}
    </p>
    <button v-if="watching" class="btn safety main" data-action="stop-video" @click="$emit('stop')">
      <Square :size="17" />关闭视频
    </button>
    <button
      v-else
      class="btn primary main"
      data-action="start-video"
      :disabled="!camera?.enabled || !!issue"
      @click="$emit('start')"
    >
      <CirclePlay :size="19" />开启视频
    </button>
    <p class="muted tiny">
      <template v-if="camera?.enabled"
        >最多同时用 {{ camera.max_branches }} 个档位，同档观看可共用编码器。</template
      >最后一位观众退出后，103 会停止拉流和转码。
    </p>
  </aside>
</template>
<style scoped>
aside {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.panel-head {
  margin: 0 0 4px;
}
.choices {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(40px, 1fr));
  gap: 7px;
}
.choices button {
  font: 600 16px var(--mono);
  border: 1px solid var(--line);
  border-radius: 8px;
  min-height: 42px;
}
.choices button[aria-pressed='true'] {
  color: var(--teal);
  border-color: var(--teal);
  background: var(--good-bg);
  box-shadow: inset 0 0 0 0.5px var(--teal);
}
dl {
  display: grid;
  gap: 13px;
  border-block: 1px solid var(--line-2);
  padding: 19px 0;
  font-size: 13px;
}
dl div {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 5px;
}
dt {
  color: var(--sub);
}
dd {
  font: 600 13px var(--mono);
}
.main {
  font-size: 15px;
  min-height: 46px;
  margin-top: auto;
}
</style>
