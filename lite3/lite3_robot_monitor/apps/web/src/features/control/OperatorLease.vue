<script setup lang="ts">
import { computed, inject, nextTick, shallowRef, watch } from 'vue'
import { LockKeyhole } from 'lucide-vue-next'
import { canOperate, canStop } from '@/app/session'
import { fields, link } from '@/features/telemetry/snapshot'
import type { Preset } from '@/shared/api/types'
import { fmt } from '@/shared/ui/format'
import { controlSessionKey } from './ControlSession'
import EmergencyStop from './EmergencyStop.vue'
import VelocityInput from './VelocityInput.vue'
import Presets from './Presets.vue'
import Joystick from './Joystick.vue'
import UdpTest from './UdpTest.vue'
const { state, presets, armed, owned, waiting, issue, input, act, hold, zero } = inject(controlSessionKey)!
const target = computed(() => input.value?.target() ?? [0, 0, 0])
const posture = computed(() => {
  const current = fields.value?.basic_state
  return current?.quality === 'fresh' ? current.value : null
})
const standingReady = computed(() => state.value?.feedback_ready && state.value.acquire_ready)
const changing = computed(() => Boolean(state.value?.initializing || state.value?.performing))
const choices = computed(() =>
  presets.value.filter((preset) =>
    preset.group === '动作' ? state.value?.gestures_ready.includes(preset.name) : armed.value,
  ),
)
const gaits = computed(() => presets.value.filter((preset) => preset.group === '步态'))
const modesAndActions = computed(() => choices.value.filter((preset) => preset.group !== '步态'))

const prompts = {
  clear_estop: { label: '确认解锁', detail: '确认现场安全后解除本地急停锁。解除后需要重新申请控制权。' },
  acquire: { label: '确认接管', detail: '确认接管当前机器人的独占操作权？' },
  initialize: {
    label: '确认初始化并站立',
    detail: '确认已按厂商手册摆好准备姿势，周围人员已远离，跟随和其他操作端均已退出。机器人可能直接起立。',
  },
  home: {
    label: '确认回零',
    detail: '确认已按厂商手册摆好回零准备姿势，周围人员已远离，跟随和其他操作端均已退出。',
  },
  stand: { label: '确认站立', detail: '确认机器人已趴稳，周围人员已远离，其他操作端已退出。' },
  sit: { label: '确认趴下', detail: '确认机器人静止，周围人员已远离，执行趴下。' },
}
type ConfirmAction = keyof typeof prompts
const pending = shallowRef<{
  action: ConfirmAction | 'preset'
  label: string
  detail: string
  name?: string
}>()
const confirmation = shallowRef<HTMLElement>()
const available = computed(() => {
  const current = state.value
  const allowed = current?.commissioned && current.interlock_valid && canOperate.value && !waiting.value
  const online = allowed && !current.locked && link.value === 'up'
  const interactive = online && owned.value && current.heartbeat_active && !changing.value
  return {
    clear_estop: allowed && current.locked,
    acquire: online && !current.held && current.acquire_ready,
    heartbeat: online && owned.value && !current.heartbeat_active && current.acquire_ready,
    initialize: interactive && current.initialize_ready,
    home: interactive && current.home_ready,
    stand: interactive && current.stand_ready,
    sit: interactive && current.sit_ready,
    enable_drive: interactive && standingReady.value && !current.velocity_ready,
    preset:
      interactive &&
      choices.value.length > 0 &&
      !input.value &&
      !current.velocity?.some((axis) => axis !== 0),
  }
})
const driveEnabled = computed(() =>
  Boolean(
    owned.value &&
    armed.value &&
    state.value?.velocity_ready &&
    link.value === 'up' &&
    !pending.value &&
    !waiting.value,
  ),
)
watch(driveEnabled, (enabled) => {
  if (!enabled) zero()
})
const driveHint = computed(() => {
  const current = state.value
  if (driveEnabled.value) return ''
  if (!current) return '等待控制服务状态。'
  if (!current.commissioned) return '实机运动尚未投运。'
  if (current.locked) return '先解除急停锁。'
  if (!owned.value) return '先申请控制权。'
  if (!current?.heartbeat_active) return '先开启心跳。'
  if (pending.value || changing.value || waiting.value) return '等待当前操作结束。'
  if (link.value !== 'up') return '等待遥测连接。'
  if (!standingReady.value) return '机器人站稳并进入力控后，可开启低速移动。'
  if (current.armed) return '等待所选步态反馈并确认自主模式，或点击「开启低速移动」。'
  return '点击「开启低速移动」后，可使用摇杆或填写三轴速度。'
})
const canConfirm = computed(() => {
  const prompt = pending.value
  return Boolean(
    prompt &&
    available.value[prompt.action] &&
    (prompt.action !== 'preset' || choices.value.some((preset) => preset.name === prompt.name)),
  )
})
watch(canConfirm, (allowed) => {
  if (!allowed) pending.value = undefined
})
function preview(action: ConfirmAction) {
  if (available.value[action]) pending.value = { action, ...prompts[action] }
}
function previewPreset(preset: Preset) {
  if (!available.value.preset || pending.value || !choices.value.includes(preset)) return
  zero()
  pending.value = {
    action: 'preset',
    name: preset.name,
    label: '确认发送',
    detail: `确认现场安全后发送「${preset.name}」。${preset.note}`,
  }
  void nextTick(() => confirmation.value?.focus())
}
function submitConfirmation() {
  const selected = pending.value
  if (selected && !document.hidden && canConfirm.value) {
    pending.value = undefined
    void act(selected.action, { confirm: true, name: selected.name })
  }
}
function stop(action: 'stop' | 'estop') {
  pending.value = undefined
  void act(action)
}
</script>
<template>
  <section class="panel">
    <div class="panel-head">
      <h2>
        控制状态
        <span
          v-if="state"
          :class="['tag', armed ? 'ok' : state.commissioned && state.locked ? 'bad' : '']"
          >{{
            !state.commissioned
              ? '未投运'
              : state.locked
                ? '已锁定'
                : changing
                  ? '动作执行中'
                  : armed
                    ? '控制已启动'
                    : owned
                      ? '本页已接管'
                      : state.held
                        ? '已占用'
                        : '待接管'
          }}</span
        >
      </h2>
      <EmergencyStop
        v-if="canStop && state?.commissioned"
        :disabled="!state"
        @stop="stop('stop')"
        @estop="stop('estop')"
      />
    </div>
    <div v-if="issue" class="notice error">控制服务不可用。{{ issue }}</div>
    <div v-else-if="!state" class="empty">正在读取控制服务状态…</div>
    <template v-else>
      <p v-if="!state.commissioned" class="notice">
        <LockKeyhole />实机运动尚未投运，请由 103 管理员设置开机授权。
      </p>
      <p v-else-if="!canOperate" class="notice">当前账号没有运动控制权限。</p>
      <p v-else-if="!state.acquire_ready && !owned" class="notice warn">
        等待机器人静止及新鲜的姿态、关节和综合状态。使用 ROS 时请开启对应的状态发布器。
      </p>
      <p v-else-if="owned && posture === '失控保护'" class="notice warn">
        {{ state.heartbeat_active ? '等待固件回报可恢复姿态。' : '开启心跳以恢复连接，等待设备更新姿态。' }}
      </p>
      <div class="safety-row">
        <span
          >机器人状态 <b>{{ posture ?? '等待状态样本' }}</b></span
        >
        <span
          >控制权 <b>{{ owned ? '本页持有' : state.held ? state.owner || '其他页面' : '未分配' }}</b></span
        >
        <span
          >本地锁
          <b>{{ !state.interlock_valid ? '保护性锁定' : state.locked ? '已锁定' : '已解除' }}</b></span
        >
        <span
          >心跳
          <b>{{ state.heartbeat_active ? '自动发送中' : '待命' }} · {{ state.heartbeat_sent }} 包</b></span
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
            :disabled="!!pending || !available.clear_estop"
            @click="preview('clear_estop')"
          >
            解除急停锁
          </button>
          <button
            v-else-if="!owned"
            class="btn primary"
            :disabled="!!pending || !available.acquire"
            @click="preview('acquire')"
          >
            申请控制权
          </button>
          <button
            v-else-if="!state.heartbeat_active"
            class="btn primary"
            :disabled="!available.heartbeat"
            @click="act('heartbeat', { confirm: true })"
          >
            开启心跳
          </button>
          <template v-else>
            <button
              v-if="state.initialize_ready"
              class="btn primary"
              :disabled="!!pending || !available.initialize"
              @click="preview('initialize')"
            >
              初始化并站立
            </button>
            <button
              v-if="state.home_ready"
              class="btn primary"
              :disabled="!!pending || !available.home"
              @click="preview('home')"
            >
              关节回零
            </button>
            <button
              v-if="state.stand_ready"
              class="btn primary"
              :disabled="!!pending || !available.stand"
              @click="preview('stand')"
            >
              站立
            </button>
            <button
              v-if="state.sit_ready"
              class="btn"
              :disabled="!!pending || !available.sit"
              @click="preview('sit')"
            >
              趴下
            </button>
          </template>
          <button class="btn" v-if="owned" @click="act('release')">释放控制权</button>
          <span class="muted small">{{ state.last_reason }}</span>
        </div>
        <div
          v-if="pending"
          ref="confirmation"
          class="notice warn confirmation"
          role="group"
          aria-label="确认运动操作"
          tabindex="-1"
        >
          <p role="status">{{ pending.detail }}</p>
          <div class="flex wrap">
            <button class="btn" @click="pending = undefined">取消</button>
            <button class="btn primary" :disabled="!canConfirm" @click="submitConfirmation">
              {{ pending.label }}
            </button>
          </div>
        </div>
        <p v-if="owned && changing" class="notice warn">
          {{
            state.initializing === 'sit'
              ? '正在趴下。趴稳后可继续站立或执行原厂动作。'
              : '正在等机器人反馈。请留在本页，随时可停止并释放或急停锁定。'
          }}
        </p>
        <details v-if="modesAndActions.length && owned && state.heartbeat_active && !changing">
          <summary>运动模式与原厂动作</summary>
          <Presets
            :presets="modesAndActions"
            :disabled="!!pending || !available.preset"
            @choose="previewPreset"
          />
        </details>
      </div>
    </template>
  </section>
  <section v-if="canOperate" class="panel">
    <div class="panel-head">
      <h2>移动与速度</h2>
      <button
        v-if="!state?.velocity_ready"
        class="btn primary"
        :disabled="!!pending || !available.enable_drive"
        @click="act('enable_drive', { confirm: true })"
      >
        开启低速移动
      </button>
    </div>
    <p v-if="driveHint" class="muted small" role="status">{{ driveHint }}</p>
    <div class="drive">
      <Joystick
        :limits="state?.limits ?? []"
        :disabled="!driveEnabled || input?.source === 'manual'"
        :active="input?.source === 'joystick'"
        @hold="hold"
        @stop="zero"
      />
      <div class="targets" role="group" aria-label="目标速度">
        <span v-for="(name, i) in ['前后', '横移', '转向']" :key="name">
          {{ name }}目标
          <span
            ><b :class="{ moving: target[i] }">{{ fmt(target[i]) }}</b>
            {{ i === 2 ? 'rad/s' : 'm/s' }}</span
          >
        </span>
      </div>
      <VelocityInput
        :limits="state?.limits ?? []"
        :disabled="!driveEnabled || input?.source === 'joystick'"
        :active="input?.source === 'manual'"
        @hold="hold($event, 'manual')"
        @stop="zero"
      />
    </div>
  </section>
  <section v-if="canOperate && gaits.length" class="panel">
    <div class="panel-head">
      <h2>步态切换</h2>
      <span class="small muted"
        >设备步态 <b>{{ state?.gait ?? '等待反馈' }}</b></span
      >
    </div>
    <Presets
      :presets="gaits"
      :disabled="!!pending || !available.preset || !armed"
      @choose="previewPreset"
    />
    <p class="small muted gait-hint">开启低速移动后，松开摇杆并等机器人停稳，再选择步态。</p>
  </section>
  <UdpTest
    v-if="canOperate"
    :presets="choices"
    :live-disabled="!!pending || !available.preset"
    @live="previewPreset"
  />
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
.confirmation {
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
}
summary {
  cursor: pointer;
  font-size: 13px;
  color: var(--sub);
  margin: 8px 0;
}
.gait-hint {
  margin-top: 12px;
}
.drive {
  display: grid;
  grid-template-columns: minmax(0, 1.25fr) minmax(320px, 1fr);
  gap: 16px clamp(24px, 4vw, 64px);
  align-items: center;
  margin-top: 14px;
}
.targets {
  grid-column: 1;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  padding: 10px 0;
  background: var(--page);
  color: var(--sub);
  font-size: 12px;
  border-radius: 8px;
}
.targets > span {
  display: flex;
  justify-content: center;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 1px 8px;
  padding-inline: 4px;
  white-space: nowrap;
}
.targets > span + span {
  border-left: 1px solid var(--line);
}
.targets b {
  font: 600 14px var(--mono);
  color: var(--text);
}
.targets .moving {
  color: var(--teal);
}
.drive > .manual {
  grid-column: 2;
  grid-row: 1 / 3;
  border-left: 1px solid var(--line);
  padding-left: clamp(20px, 3vw, 54px);
}
@media (max-width: 860px) {
  .drive {
    grid-template-columns: minmax(0, 1fr);
  }
  .drive > .manual {
    grid-column: 1;
    grid-row: auto;
    padding: 16px 0 0;
    border-top: 1px solid var(--line);
    border-left: 0;
  }
}
</style>
