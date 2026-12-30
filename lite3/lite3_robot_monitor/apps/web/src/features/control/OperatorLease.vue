<script setup lang="ts">
import { LockKeyhole, Gamepad2 } from 'lucide-vue-next'
import { canOperate, canStop } from '@/app/session'
import { link } from '@/features/telemetry/snapshot'
import { useControlSession } from './ControlSession'
import EmergencyStop from './EmergencyStop.vue'
import VelocityInput from './VelocityInput.vue'
import Presets from './Presets.vue'
import Joystick from './Joystick.vue'
const { state, presets, armed, owned, waiting, issue, act, hold, zero } = useControlSession()
function confirmAction(action: string, text: string) {
  if (window.confirm(text)) void act(action, { confirm: true })
}
</script>
<template>
  <section class="panel">
    <div class="panel-head">
      <h2>
        <Gamepad2 />运动控制
        <span
          v-if="state"
          :class="['tag', armed ? 'ok' : state.commissioned && state.locked ? 'bad' : '']"
          >{{
            !state.commissioned
              ? '未投运'
              : state.locked
                ? '已锁定'
                : armed
                  ? '已授权'
                  : state.held
                    ? '已占用'
                    : '待授权'
          }}</span
        >
      </h2>
      <EmergencyStop
        v-if="canStop && state?.commissioned"
        :disabled="!state"
        @stop="act('stop')"
        @estop="act('estop')"
      />
    </div>
    <div v-if="issue" class="notice error">控制服务不可用。{{ issue }}</div>
    <div v-else-if="!state" class="empty">正在读取控制服务状态…</div>
    <template v-else>
      <p v-if="!state.commissioned" class="notice">
        <LockKeyhole />实机运动尚未投运，当前禁止发送运动指令。可以正常切换遥测来源、开关状态发布器和观看视频。
      </p>
      <p v-else-if="!canOperate" class="notice">当前账号没有运动控制权限。</p>
      <div class="safety-row">
        <span
          >控制权 <b>{{ owned ? '本页持有' : state.held ? state.owner || '其他页面' : '未分配' }}</b></span
        >
        <span
          >本地锁
          <b>{{ !state.interlock_valid ? '保护性锁定' : state.locked ? '已锁定' : '已解除' }}</b></span
        >
        <span
          >已发送 <b>{{ state.sent }}</b></span
        >
        <span
          >发送失败 <b>{{ state.failed }}</b></span
        >
        <span>设备停止反馈 <b>未知</b></span>
      </div>
      <p v-if="state.last_stop" class="notice warn">
        最近急停　零速已发送 {{ state.last_stop.zero_sent }} 包，软急停已发送
        {{ state.last_stop.stop_sent }} 包。{{
          state.last_stop.persisted ? '本地锁已持久化。' : '锁存储失败。'
        }}设备是否停止需现场确认。
      </p>
      <div v-if="state.commissioned && canOperate" class="stack">
        <div class="flex wrap">
          <button
            class="btn"
            v-if="state.locked"
            :disabled="!state.interlock_valid || waiting"
            @click="confirmAction('clear_estop', '确认现场安全并解除本地急停锁？解除后仍需重新授权。')"
          >
            解除急停锁
          </button>
          <button
            v-else-if="!owned"
            class="btn primary"
            :disabled="waiting || state.held || link !== 'up'"
            @click="confirmAction('acquire', '确认独占当前机器人控制权？')"
          >
            申请控制权
          </button>
          <button
            v-else-if="!armed"
            class="btn primary"
            :disabled="waiting"
            @click="confirmAction('arm', '确认人员已远离，启动心跳和零速保持？')"
          >
            启动零速保持
          </button>
          <button class="btn" v-if="owned" @click="act('release')">释放控制权</button>
          <span class="muted small">{{ state.last_reason }}</span>
        </div>
        <div v-if="armed" class="drive">
          <Joystick :limits="state.limits" @hold="hold" @stop="zero" />
          <VelocityInput :limits="state.limits" @hold="hold" @stop="zero" />
        </div>
        <Presets
          :presets="presets"
          :disabled="!armed || waiting"
          @choose="
            (name) => {
              zero()
              act('preset', { name, confirm: true })
            }
          "
        />
      </div>
    </template>
  </section>
</template>
<style scoped>
.safety-row {
  display: flex;
  gap: 10px 28px;
  flex-wrap: wrap;
  margin-top: 16px;
  color: var(--sub);
  font-size: 13px;
}
.safety-row b {
  margin-left: 6px;
  color: var(--text);
  font-weight: 550;
}
.safety-row ~ * {
  margin-top: 15px;
}
.drive {
  display: grid;
  grid-template-columns: auto minmax(0, 490px);
  gap: 26px;
  align-items: center;
}
@media (max-width: 580px) {
  .drive {
    grid-template-columns: 1fr;
    justify-items: center;
  }
}
</style>
