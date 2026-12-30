<script setup lang="ts">
import { CameraOff, LoaderCircle, VideoOff, Maximize } from 'lucide-vue-next'
import { ref } from 'vue'
import { duration } from '@/shared/ui/format'
const props = defineProps<{ phase: string; note: string; profile?: number; age?: number }>()
const player = ref<HTMLElement>()
const titles: Record<string, string> = {
  off: '视频已关闭',
  opening: '正在连接',
  retry: '等待重试',
  error: '暂时无法播放',
}
async function fullscreen() {
  if (document.fullscreenElement) await document.exitFullscreen()
  else await player.value?.requestFullscreen()
}
</script>
<template>
  <div class="player" ref="player" :data-phase="phase">
    <slot />
    <div v-if="phase !== 'playing'" class="mask">
      <span class="graphic"
        ><component
          :is="phase === 'off' ? VideoOff : phase === 'error' ? CameraOff : LoaderCircle"
          :size="32"
          :class="{ spin: !['off', 'error'].includes(phase) }"
      /></span>
      <strong>{{ titles[props.phase] }}</strong>
      <p>{{ note || '选择帧率上限，点击开启视频后才会拉流。' }}</p>
    </div>
    <div class="label">
      <i :class="['dot', { ok: phase === 'playing' }]"></i>前视相机
      <span v-if="phase === 'playing'"> · {{ profile }} FPS 上限</span>
    </div>
    <div class="foot" v-if="phase === 'playing'">
      <span>最近解码　{{ duration(age) }}</span
      ><button aria-label="全屏观看" class="fullscreen" @click="fullscreen"><Maximize :size="18" /></button>
    </div>
  </div>
</template>
<style scoped>
.player {
  aspect-ratio: 16/9;
  position: relative;
  border-radius: 12px;
  overflow: hidden;
  background: #081622;
  color: white;
  isolation: isolate;
  max-width: 100%;
}
.player:fullscreen {
  width: 100vw;
  height: 100vh;
  aspect-ratio: auto;
}
.player :deep(video) {
  display: block;
  height: 100%;
  width: 100%;
  object-fit: contain;
}
.mask {
  position: absolute;
  inset: 0;
  background: radial-gradient(ellipse at center, #203e53, #0e2233);
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  gap: 10px;
  text-align: center;
  padding: 24px;
}
.mask:before {
  content: '';
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(#bce9ff08 1px, transparent 1px), linear-gradient(90deg, #bce9ff08 1px, transparent 1px);
  background-size: 35px 35px;
  pointer-events: none;
}
.graphic {
  width: 73px;
  height: 73px;
  display: grid;
  place-items: center;
  border: 1px solid #9ec7e14d;
  border-radius: 50%;
  background: #91c8d80d;
  color: #a7d3de;
  margin-bottom: 6px;
}
.mask strong {
  font-size: 19px;
  font-weight: 600;
}
.mask p {
  font-size: 13px;
  color: #b0c9d8;
}
.label,
.foot {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  position: absolute;
  left: 17px;
  background: #071621a8;
  padding: 6px 11px;
  border-radius: 6px;
}
.label {
  top: 16px;
  color: #d5e7ef;
}
.foot {
  bottom: 15px;
  right: 17px;
  background: none;
  justify-content: space-between;
  padding: 0;
}
.foot span,
.fullscreen {
  background: #091827bb;
  padding: 7px 11px;
  border-radius: 6px;
}
@media (max-width: 550px) {
  .graphic {
    width: 44px;
    height: 44px;
    margin-top: 15px;
    margin-bottom: 0;
  }
  .graphic svg {
    height: 22px;
  }
  .mask {
    gap: 6px;
    padding: 16px;
  }
  .mask strong {
    font-size: 15px;
  }
  .mask p {
    font-size: 11px;
  }
  .label {
    left: 9px;
    top: 9px;
    font-size: 11px;
    padding: 4px 8px;
  }
}
</style>
