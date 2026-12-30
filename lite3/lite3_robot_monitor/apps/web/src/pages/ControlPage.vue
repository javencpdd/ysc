<script setup lang="ts">
import { inject, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import { canOperate } from '@/app/session'
import { controlSessionKey } from '@/features/control/ControlSession'
import OperatorLease from '@/features/control/OperatorLease.vue'

const motion = inject(controlSessionKey)!
const leaveDialog = ref<HTMLDialogElement>()
let decide: ((go: boolean) => void) | undefined

function finish(leave: boolean) {
  const resolve = decide
  decide = undefined
  leaveDialog.value?.close()
  resolve?.(leave)
}
function releaseAndLeave() {
  void motion.act('release')
  finish(true)
}
function emergencyStop() {
  finish(false)
  void motion.act('estop')
}
onBeforeRouteLeave(() => {
  if (!motion.owned.value) return true
  motion.zero()
  return new Promise<boolean>((resolve) => {
    decide?.(false)
    decide = resolve
    if (!leaveDialog.value?.open) leaveDialog.value?.showModal()
  })
})
watch(motion.owned, (owned) => {
  if (!owned && decide) finish(true)
})
onUnmounted(() => finish(false))
</script>
<template>
  <div class="page">
    <div class="title-row">
      <h1>运动控制</h1>
      <p v-if="canOperate">切换菜单时可选择是否保留控制权。</p>
    </div>
    <OperatorLease />
    <dialog ref="leaveDialog" aria-labelledby="leave-control-title" @cancel.prevent="finish(false)">
      <h2 id="leave-control-title">切页后保留控制权？</h2>
      <p>切页时速度归零。选择保留后，本标签页继续给控制权续租和发送已开启的心跳。</p>
      <div class="flex wrap leave-actions">
        <button class="btn primary" @click="finish(true)">保留控制权</button>
        <button class="btn" @click="releaseAndLeave">释放控制权后离开</button>
        <button class="btn" autofocus @click="finish(false)">留在本页</button>
        <button class="btn safety" @click="emergencyStop">急停锁定</button>
      </div>
    </dialog>
  </div>
</template>
<style scoped>
dialog {
  margin: auto;
  max-width: min(460px, 92vw);
  padding: 22px;
  color: var(--text);
  border: 0;
  border-radius: var(--radius);
}
dialog::backdrop {
  background: rgba(6, 24, 38, 0.54);
}
dialog p {
  margin: 12px 0 16px;
  color: var(--sub);
  font-size: 14px;
}
.leave-actions {
  justify-content: flex-start;
}
</style>
