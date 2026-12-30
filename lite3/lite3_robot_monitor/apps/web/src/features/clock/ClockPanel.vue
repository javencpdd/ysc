<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { Clock3, RefreshCw } from 'lucide-vue-next'
import { canManage } from '@/app/session'
import { request } from '@/shared/api/http'
import type { components } from '@/shared/api/generated/v2'

type Status = components['schemas']['RobotClock']
type Receipt = components['schemas']['TimeReceipt']
const props = defineProps<{ readonly?: boolean }>()
const status = ref<Status>()
const dialog = ref<HTMLDialogElement>()
const reading = ref(false)
const busy = ref(false)
const problem = ref('')
const outcome = ref('')
const now = ref(Date.now())
const sampled = ref(0)
const elapsed = ref(0)
let received = 0
const reference = ref(0)
const pending = ref(0)
const stamp = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
})
const format = (value?: number | null) => (value == null ? '—' : stamp.format(value))
function difference(a: number | null | undefined, b: number | null | undefined) {
  if (a == null || b == null) return '—'
  const delta = a - b
  if (Math.abs(delta) < 1) return '不足 1 毫秒'
  const abs = Math.abs(delta)
  return (
    (delta > 0 ? '快 ' : '慢 ') +
    (abs >= 86400000
      ? (abs / 86400000).toFixed(2) + ' 天'
      : abs >= 1000
        ? (abs / 1000).toFixed(2) + ' 秒'
        : Math.round(abs) + ' 毫秒')
  )
}
const current = (value?: number | null) => format(value == null ? null : value + elapsed.value)
const invalidTime = computed(() => {
  const master = status.value?.master_ms
  return (
    master != null &&
    (now.value < 1672531200000 ||
      now.value >= 4102444800000 ||
      Math.abs(master + elapsed.value - now.value) > 31 * 86400000)
  )
})
const allowed = computed(
  () =>
    canManage.value &&
    !props.readonly &&
    !!status.value?.ticket &&
    !invalidTime.value &&
    !busy.value &&
    !reading.value &&
    !pending.value,
)
let interval = 0
let disposed = false
let nextRead = 0
async function refresh() {
  if (reading.value || disposed || busy.value || dialog.value?.open || document.hidden) return
  reading.value = true
  const started = performance.now()
  try {
    const value = await request<Status>('/clock')
    if (disposed) return
    const ended = Date.now()
    received = (started + performance.now()) / 2
    elapsed.value = Math.round(performance.now() - received)
    sampled.value = ended - elapsed.value
    now.value = ended
    status.value = value
    problem.value = ''
    if (
      pending.value &&
      value.synchronized &&
      value.master_ms != null &&
      Math.abs(value.master_ms - sampled.value) < 500
    ) {
      outcome.value = '120 与 103 已跟随本机时间。'
      pending.value = 0
    } else if (pending.value && performance.now() >= pending.value) {
      outcome.value = '120 已校时，尚未确认 103 跟随。请检查授时来源和最近对时记录。'
      pending.value = 0
    }
  } catch (e) {
    status.value = undefined
    problem.value = (e as Error).message
  } finally {
    reading.value = false
    nextRead = performance.now() + (pending.value ? 3000 : 15000)
  }
}
function preview() {
  if (!allowed.value) return
  reference.value = performance.now()
  dialog.value?.showModal()
}
async function sync() {
  const ticket = status.value?.ticket
  if (!ticket || !allowed.value || !dialog.value?.open) return
  dialog.value.close()
  if (
    performance.now() - reference.value > 27000 ||
    Math.abs(Date.now() - sampled.value - (performance.now() - received)) > 1500
  ) {
    outcome.value = '预览已过期，请重新核对时间。'
    await refresh()
    return
  }
  busy.value = true
  outcome.value = ''
  try {
    const result = await request<Receipt>(
      '/clock/sync',
      'POST',
      { epoch_ms: Date.now(), confirmed: true, ticket },
      { timeout: 9000 },
    )
    pending.value = performance.now() + 95000
    outcome.value = '120 已校时，等待 103 的下一次 NTP 对时。'
    if (status.value) status.value.rtc_written = result.rtc_written
  } catch (e) {
    outcome.value = (e as Error).message
  } finally {
    busy.value = false
    await refresh()
  }
}
function tick() {
  if (document.hidden) return
  now.value = Date.now()
  elapsed.value = Math.round(performance.now() - received)
  if (performance.now() >= nextRead) void refresh()
}
onMounted(() => {
  void refresh()
  interval = window.setInterval(tick, 1000)
  document.addEventListener('visibilitychange', tick)
})
onUnmounted(() => {
  disposed = true
  clearInterval(interval)
  document.removeEventListener('visibilitychange', tick)
})
</script>

<template>
  <section class="panel clock" data-panel="clock">
    <div class="panel-head">
      <h2><Clock3 />机器人时间</h2>
      <div class="inline">
        <span v-if="status" class="tag" :class="status.synchronized ? 'ok' : 'warn'">{{
          status.detail
        }}</span>
        <button class="icon" aria-label="刷新对时状态" :disabled="reading || busy" @click="refresh">
          <RefreshCw :size="15" />
        </button>
      </div>
    </div>
    <div class="clocks">
      <div>
        <span>本机时间 · 北京时间</span><b>{{ format(now) }}</b
        ><small>当前浏览器所在设备</small>
      </div>
      <div>
        <span>120 · 运动主机</span><b>{{ current(status?.master_ms) }}</b
        ><small>相对本机 {{ difference(status?.master_ms, sampled) }}</small>
      </div>
      <div>
        <span>103 · 感知主机</span><b>{{ current(status?.monitor_ms) }}</b
        ><small>相对 120 {{ difference(status?.monitor_ms, status?.master_ms) }}</small>
      </div>
    </div>
    <div class="foot">
      <div class="muted tiny">
        <p>NTP 来源 {{ status?.source || '—' }}　最近对时 {{ format(status?.last_ntp_ms) }}</p>
        <p>上次手动校准 {{ format(status?.last_manual_ms) }}　偏差为网络采样估计</p>
      </div>
      <button v-if="!props.readonly && canManage" class="btn primary" :disabled="!allowed" @click="preview">
        {{ busy ? '正在提交…' : pending ? '等待对时…' : '同步电脑时间' }}
      </button>
    </div>
    <p v-if="problem || outcome" role="status" class="notice" :class="{ error: problem }">
      {{ problem || outcome }}
    </p>
    <p v-if="invalidTime" class="notice warn">
      电脑时间无效或与 120 相差超过 31 天。请核对电脑日期，必要时由维护人员先校准 120。
    </p>
    <p v-if="status?.rtc_written === false" class="notice warn">
      120 最近一次校时未能写入硬件时钟，断电后请复核。
    </p>
    <dialog ref="dialog" aria-labelledby="clock-confirm">
      <h2 id="clock-confirm">同步电脑时间</h2>
      <p>将 120 校准到本机时间，103 随后通过局域网自动跟随。</p>
      <p class="target">{{ format(now) }} · 北京时间</p>
      <p>
        120 当前比本机{{ difference(status?.master_ms, sampled) }}。校时会改变日志和 ROS
        消息的时间戳。请确认本机时间正确、机器人已静止，且没有在执行任务或录制数据。
      </p>
      <div class="buttons">
        <button class="btn" autofocus @click="dialog?.close()">取消</button>
        <button class="btn primary" @click="sync">确认校时</button>
      </div>
    </dialog>
  </section>
</template>
<style scoped>
.clocks {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}
.clocks div {
  display: grid;
  gap: 6px;
  font-size: 13px;
  color: var(--sub);
}
.clocks b,
.target {
  font: 600 clamp(14px, 1.32vw, 18px) var(--mono);
  color: var(--text);
}
.foot,
.buttons {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  justify-content: space-between;
  margin-top: 16px;
}
.foot {
  border-top: 1px solid var(--line-2);
  padding-top: 14px;
  line-height: 1.9;
}
.buttons {
  justify-content: flex-end;
}
.notice {
  margin-top: 12px;
}
dialog {
  border: none;
  border-radius: var(--radius);
  margin: auto;
  max-width: min(430px, 92vw);
  padding: 22px;
  color: var(--text);
}
dialog::backdrop {
  background: rgba(6, 24, 38, 0.54);
}
dialog p {
  margin-top: 12px;
  font-size: 14px;
  line-height: 1.65;
}
.target {
  padding: 12px;
  background: #eef5fc;
  border-radius: 8px;
}
@media (max-width: 780px) {
  .clocks {
    grid-template-columns: 1fr;
    gap: 14px;
  }
  .clocks div {
    gap: 3px;
  }
  .foot button {
    width: 100%;
  }
}
</style>
