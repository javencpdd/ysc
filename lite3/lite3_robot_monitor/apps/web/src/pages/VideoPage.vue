<script setup lang="ts">
import { Info } from 'lucide-vue-next'
import { useVideoSession } from '@/features/video/useVideoSession'
import Player from '@/features/video/Player.vue'
import ProfilePicker from '@/features/video/ProfilePicker.vue'
import StreamStats from '@/features/video/StreamStats.vue'
const {
  camera,
  current,
  phase,
  note,
  issue,
  video,
  stats,
  first,
  watching,
  pick,
  actual,
  selected,
  select,
  start,
  stop,
} = useVideoSession()
</script>
<template>
  <div class="page">
    <div class="title-row">
      <h1>视频监控</h1>
      <p>仅实时预览 · 不录制 · 页面隐藏 10 秒后停看</p>
    </div>
    <div class="layout">
      <div class="left">
        <Player :phase="phase" :note="note" :profile="actual?.fps" :age="stats?.age"
          ><video ref="video" autoplay playsinline muted disablepictureinpicture></video
        ></Player>
        <StreamStats :stats="stats" :first="first" />
      </div>
      <ProfilePicker
        :camera="camera"
        :issue="issue"
        :selected="selected"
        :pick="pick"
        :actual="actual"
        :watching="watching"
        @select="select"
        @start="start"
        @stop="stop()"
      />
    </div>
    <p class="notice">
      <Info />帧率上限和目标码率控制 103 发往浏览器的预览流。120 到 103
      仍传输一份原流，实际帧率受相机和网络影响。{{ current?.state === 'error' ? current.detail : '' }}
    </p>
  </div>
</template>
<style scoped>
.layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(295px, 29%);
  gap: 19px;
  align-items: start;
}
.left {
  display: grid;
  gap: 15px;
  min-width: 0;
}
@media (max-width: 945px) {
  .layout {
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
  }
}
</style>
