<script setup lang="ts">
import { computed, inject, shallowRef, watch } from 'vue'
import { Activity, Footprints, Gamepad2, HeartPulse, KeyRound, LockKeyhole, Move } from 'lucide-vue-next'
import { canOperate, canStop } from '@/app/session'
import { fields, link } from '@/features/telemetry/snapshot'
import type { Preset } from '@/shared/api/types'
import { fmt } from '@/shared/ui/format'
import { controlSessionKey } from './ControlSession'
import ControlConfirmation from './ControlConfirmation.vue'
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
const ownership = computed(() => {
  if (owned.value) return '本页持有'
  if (state.value?.owned) return '正在释放'
  if (state.value?.last_reason?.includes('已释放')) return '已释放'
  return state.value?.held ? '其他页面持有' : '未分配'
})
const standingReady = computed(() => state.value?.feedback_ready && state.value.acquire_ready)
const changing = computed(() => Boolean(state.value?.initializing || state.value?.performing))
const modeGroups = [
  {
    id: 'motion-mode',
    label: '运动方式',
    names: ['原地模式', '移动模式'],
    field: 'last_motion_mode_sent',
    icon: Move,
    hint: '原地模式用于调整机身姿态，移动模式用于行走。',
  },
  {
    id: 'speed-source',
    label: '速度指令来源',
    names: ['自主模式', '手动模式'],
    field: 'last_speed_source_sent',
    icon: Gamepad2,
    hint: '自主模式接收感知主机的速度指令，手动模式接收遥控器的速度指令。',
  },
] as const
const modePanels = computed(() =>
  modeGroups
    .map((group) => ({
      ...group,
      presets: presets.value.filter((preset) => group.names.some((name) => name === preset.name)),
    }))
    .filter((panel) => panel.presets.length > 0),
)
const gaits = computed(() => presets.value.filter((preset) => preset.group === '步态'))
const crawlPresetName = '正常/匍匐'
const gaitLabels = { [crawlPresetName]: '匍匐' }
const crawlAvailable = computed(() => gaits.value.some((preset) => preset.name === crawlPresetName))
const gestures = computed(() => presets.value.filter((preset) => preset.group === '动作' && preset.name !== '停止动作'))
const pausedGestures = computed(() =>
  gestures.value.filter((preset) => preset.disabled_reason).map((preset) => preset.name),
)
const readyGestures = computed(() => state.value?.gestures_ready ?? [])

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
  place: 'status' | 'gait' | 'gestures' | (typeof modeGroups)[number]['id']
  label: string
  detail: string
  name?: string
}>()
const available = computed(() => {
  const current = state.value
  const allowed = current?.commissioned && current.interlock_valid && canOperate.value && !waiting.value
  const online = allowed && !current.locked && link.value === 'up'
  const interactive = online && owned.value && current.heartbeat_active && !changing.value
  const preset = interactive && !input.value && !current.velocity?.some((axis) => axis !== 0)
  return {
    clear_estop: allowed && current.locked,
    acquire: online && !current.held && current.acquire_ready,
    heartbeat: online && owned.value && !current.heartbeat_active && current.acquire_ready,
    initialize: interactive && current.initialize_ready,
    home: interactive && current.home_ready,
    stand: interactive && current.stand_ready,
    sit: interactive && current.sit_ready,
    preset,
    standingPreset: preset && standingReady.value,
  }
})
const choices = computed(() => {
  if (!available.value.preset) return []
  return [
    ...(available.value.standingPreset ? [...gaits.value, ...modePanels.value.flatMap((panel) => panel.presets)] : []),
    ...gestures.value.filter((preset) => !preset.disabled_reason && readyGestures.value.includes(preset.name)),
  ]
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
  if (!standingReady.value) return '机器人站稳并进入力控后，可在上方选择步态。'
  return '在上方选择步态并确认，收到设备回报后即可移动。'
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
  if (available.value[action]) pending.value = { action, place: 'status', ...prompts[action] }
}
function previewPreset(preset: Preset) {
  if (!available.value.preset || pending.value || !choices.value.includes(preset)) return
  const place =
    preset.group === '步态'
      ? 'gait'
      : preset.group === '动作'
        ? 'gestures'
        : modePanels.value.find((panel) => panel.presets.includes(preset))?.id
  if (!place) return
  zero()
  pending.value = {
    action: 'preset',
    place,
    name: preset.name,
    label: '确认发送',
    detail:
      preset.name === crawlPresetName
        ? '确认现场安全后发送「匍匐」切换。每发一次请求切换平地低速与匍匐，设备无独立匍匐回报。'
        : `确认现场安全后发送「${preset.name}」。${preset.note}`,
  }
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
      <dl class="control-readings">
        <div :class="{ caution: posture === '失控保护' }">
          <dt><Activity :size="17" aria-hidden="true" />机器人状态</dt>
          <dd>{{ posture ?? '等待状态样本' }}</dd>
        </div>
        <div>
          <dt><Footprints :size="17" aria-hidden="true" />设备步态</dt>
          <dd>
            <span>{{ state.gait ?? '等待反馈' }}</span>
            <small v-if="state.gait === '平地低速'">设备无独立匍匐回报</small>
          </dd>
        </div>
        <div v-for="group in modeGroups" :key="group.id">
          <dt><component :is="group.icon" :size="17" aria-hidden="true" />{{ group.label }}</dt>
          <dd>
            <span>{{ state[group.field] ?? '未知' }}</span>
            <small>{{ state[group.field] ? '最近发送 · 设备未确认' : '设备无独立回报' }}</small>
          </dd>
        </div>
        <div :class="{ sending: state.heartbeat_active }">
          <dt><HeartPulse :size="17" aria-hidden="true" />心跳状态</dt>
          <dd>
            <span>{{ state.heartbeat_active ? '自动发送中' : '待命' }}</span>
            <small>{{ state.heartbeat_sent }} 包</small>
          </dd>
        </div>
        <div :class="{ sending: owned }">
          <dt><KeyRound :size="17" aria-hidden="true" />控制权</dt>
          <dd>
            <span>{{ ownership }}</span>
            <small v-if="ownership === '其他页面持有' && state.owner">{{ state.owner }}</small>
          </dd>
        </div>
      </dl>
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
        <ControlConfirmation
          v-if="pending?.place === 'status'"
          :detail="pending.detail"
          :label="pending.label"
          :disabled="!canConfirm"
          @cancel="pending = undefined"
          @confirm="submitConfirmation"
        />
        <p v-if="owned && changing" class="notice warn">
          {{
            state.initializing === 'sit'
              ? '正在趴下。趴稳后可继续站立或执行原厂动作。'
              : '正在等机器人反馈。请留在本页，随时可停止并释放或急停锁定。'
          }}
        </p>
      </div>
    </template>
  </section>
  <section v-if="canOperate && gaits.length" class="panel">
    <div class="panel-head">
      <h2>步态切换</h2>
    </div>
    <div class="stack">
      <Presets :presets="gaits" :labels="gaitLabels" :disabled="!!pending || !available.standingPreset" @choose="previewPreset" />
      <ControlConfirmation
        v-if="pending?.place === 'gait'"
        :detail="pending.detail"
        :label="pending.label"
        :disabled="!canConfirm"
        @cancel="pending = undefined"
        @confirm="submitConfirmation"
      />
      <p v-else class="small muted">选择平地或越障步态会同时请求移动和自主模式。收到步态回报后可使用下方摇杆。</p>
      <p v-if="crawlAvailable" class="small muted">「匍匐」按钮发送切换指令，是否进入匍匐需现场确认。</p>
    </div>
  </section>
  <template v-if="canOperate">
    <section v-for="panel in modePanels" :key="panel.id" class="panel" :aria-labelledby="panel.id">
      <div class="panel-head">
        <h2 :id="panel.id">{{ panel.label }}</h2>
        <span v-if="state?.[panel.field]" class="small muted" role="status">
          最近发送 {{ state[panel.field] }}
        </span>
      </div>
      <div class="stack">
        <Presets :presets="panel.presets" :disabled="!!pending || !available.standingPreset" @choose="previewPreset" />
        <ControlConfirmation
          v-if="pending?.place === panel.id"
          :detail="pending.detail"
          :label="pending.label"
          :disabled="!canConfirm"
          @cancel="pending = undefined"
          @confirm="submitConfirmation"
        />
        <p v-else class="small muted">{{ panel.hint }}</p>
      </div>
    </section>
  </template>
  <section v-if="canOperate" class="panel">
    <div class="panel-head">
      <h2>移动与速度</h2>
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
  <section v-if="canOperate" class="panel">
    <div class="panel-head">
      <h2>原厂动作</h2>
    </div>
    <div class="stack">
      <Presets
        :presets="gestures"
        :enabled-names="readyGestures"
        :disabled="!!pending || !available.preset"
        @choose="previewPreset"
      />
      <div v-if="state?.performing" class="flex wrap">
        <span class="muted small">{{ state.last_reason }}</span>
        <button
          v-if="owned && state.performing === '太空步'"
          class="btn"
          :disabled="waiting || link !== 'up'"
          @click="act('preset', { name: '停止动作', confirm: true })"
        >
          停止太空步
        </button>
      </div>
      <ControlConfirmation
        v-if="pending?.place === 'gestures'"
        :detail="pending.detail"
        :label="pending.label"
        :disabled="!canConfirm"
        @cancel="pending = undefined"
        @confirm="submitConfirmation"
      />
      <p v-else-if="!readyGestures.length" class="small muted">按机器人当前姿态开放相应动作。</p>
      <p v-if="pausedGestures.length" class="small muted">{{ pausedGestures.join('、') }}暂时停用。</p>
    </div>
  </section>
  <UdpTest
    v-if="canOperate"
    :presets="choices"
    :labels="gaitLabels"
    :live-disabled="!!pending || !available.preset"
    @live="previewPreset"
  />
</template>
<style scoped>
.control-readings {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}
.control-readings > div {
  padding: 12px 15px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: var(--page);
}
.control-readings dt {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  color: var(--sub);
  font-size: 13px;
}
.control-readings dd {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 2px 8px;
  margin-top: 6px;
  overflow-wrap: anywhere;
  font-size: 19px;
  font-weight: 650;
  line-height: 1.4;
}
.control-readings small {
  font-size: 12px;
  font-weight: 500;
}
.control-readings .sending {
  color: var(--green);
  background: var(--good-bg);
}
.control-readings .caution {
  color: var(--orange);
  background: var(--warning-bg);
}
@media (min-width: 1360px) {
  .control-readings {
    grid-template-columns: repeat(6, minmax(0, 1fr));
  }
}
@media (max-width: 660px) {
  .control-readings {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
  }
  .control-readings > div {
    padding: 8px;
  }
  .control-readings dd {
    font-size: 15px;
  }
}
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
