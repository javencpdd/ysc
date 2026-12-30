<script setup lang="ts">
import { computed, ref } from 'vue'
import { request } from '@/shared/api/http'
import type { Preset } from '@/shared/api/types'
import type { components } from '@/shared/api/generated/v2'

const props = defineProps<{ presets: Preset[]; liveDisabled: boolean; labels?: Record<string, string> }>()
const emit = defineEmits<{ live: [Preset] }>()

const formats = [
  { id: 'simple', name: '简单指令' },
  { id: 'complex', name: '复杂指令' },
  { id: 'hex', name: '原始十六进制' },
] as const
const format = ref<(typeof formats)[number]['id']>('simple')
const code = ref('0x21010300')
const value = ref('0x00000000')
const data = ref('0')
const raw = ref('')
const sending = ref(false)
type Receipt = components['schemas']['UdpLoopbackReceipt']
const reply = ref<Receipt>()
const error = ref('')

function readWord(input: string) {
  const digits = input
    .trim()
    .replace(/^0x/i, '')
    .replace(/[\s_,]/g, '')
  return /^[\da-f]{1,8}$/i.test(digits) ? Number.parseInt(digits, 16) : undefined
}

function encode(command: number, parameter: number, payload?: number) {
  const bytes = new Uint8Array(payload === undefined ? 12 : 20)
  const view = new DataView(bytes.buffer)
  view.setUint32(0, command, true)
  view.setUint32(4, parameter, true)
  view.setUint32(8, payload === undefined ? 0 : 1, true)
  if (payload !== undefined) view.setFloat64(12, payload, true)
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
}

const draft = computed<{ packet?: string; issue?: string }>(() => {
  if (format.value === 'hex') {
    const packet = raw.value
      .replace(/(^|[\s,:_])0x/gi, '$1')
      .replace(/[\s,:_]/g, '')
      .toLowerCase()
    if (!packet) return raw.value ? { issue: '请输入至少一个字节。' } : {}
    if (!/^[\da-f]+$/.test(packet) || packet.length % 2)
      return { issue: '请为每个字节输入两位十六进制数字。' }
    if (packet.length > 2048) return { issue: '回环测试最多可发送 1024 字节。' }
    return { packet }
  }
  const command = readWord(code.value)
  if (command === undefined) return { issue: '指令码应为 1 至 8 位十六进制数字。' }
  if (format.value === 'simple') {
    const parameter = readWord(value.value)
    if (parameter === undefined) return { issue: '指令值应为 1 至 8 位十六进制数字。' }
    return { packet: encode(command, parameter) }
  }
  const input = data.value.trim()
  const payload = Number(input)
  if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(input) || !Number.isFinite(payload))
    return { issue: '请填写有限的十进制数据。' }
  return { packet: encode(command, 8, payload) }
})

const preset = computed(() => {
  const packet = draft.value.packet
  if (packet?.length !== 24) return undefined
  return props.presets.find(
    (item) =>
      !item.danger &&
      item.value >= 0 &&
      item.name !== '停止动作' &&
      encode(item.code, item.value) === packet,
  )
})

function grouped(packet: string) {
  return packet.match(/../g)?.join(' ') ?? ''
}

async function loopback() {
  const { packet } = draft.value
  if (!packet || sending.value) return
  sending.value = true
  error.value = ''
  reply.value = undefined
  try {
    const echo = await request<Receipt>('/control/udp-loopback', 'POST', {
      packet,
    })
    if (echo.packet !== packet || echo.bytes !== packet.length / 2)
      throw new Error('回执与发送的报文不一致。')
    reply.value = echo
  } catch (err) {
    error.value = err instanceof Error ? err.message : '回环测试失败。'
  } finally {
    sending.value = false
  }
}
</script>

<template>
  <details class="panel udp-test">
    <summary><span>自定义 UDP 报文测试</span></summary>
    <div class="stack">
      <p class="muted small">回环报文只发往 103 本机。匹配已开放的预置时，可另行确认实机发送。</p>
      <div class="segments" role="group" aria-label="报文格式">
        <button
          v-for="option in formats"
          :key="option.id"
          type="button"
          :aria-pressed="format === option.id"
          @click="format = option.id"
        >
          {{ option.name }}
        </button>
      </div>
      <label v-if="format === 'hex'">
        原始十六进制报文
        <textarea
          v-model="raw"
          class="mono"
          spellcheck="false"
          maxlength="8192"
          rows="3"
          placeholder="00 03 01 21 00 00 00 00 00 00 00 00"
        />
      </label>
      <div v-else class="fields">
        <label>
          指令码 · 十六进制
          <input v-model="code" class="mono" type="text" spellcheck="false" maxlength="32" />
        </label>
        <label v-if="format === 'simple'">
          指令值 · 十六进制
          <input v-model="value" class="mono" type="text" spellcheck="false" maxlength="32" />
        </label>
        <label v-else>
          数据 · Float64 十进制
          <input v-model="data" class="mono" type="text" inputmode="decimal" maxlength="32" />
        </label>
      </div>
      <p v-if="draft.issue" class="small validation">{{ draft.issue }}</p>
      <div v-if="draft.packet" class="packet">
        <strong class="small">报文预览 · {{ draft.packet.length / 2 }} 字节</strong>
        <code>{{ grouped(draft.packet) }}</code>
      </div>
      <div class="flex wrap">
        <button class="btn primary" type="button" :disabled="!draft.packet || sending" @click="loopback">
          {{ sending ? '正在测试…' : '本机 UDP 回环测试' }}
        </button>
        <button
          v-if="preset"
          class="btn"
          type="button"
          :disabled="liveDisabled"
          @click="emit('live', preset)"
        >
          选择实机指令 · {{ labels?.[preset.name] ?? preset.name }}
        </button>
      </div>
      <div v-if="reply" class="packet" role="status">
        <strong class="small">已收到一致的回环报文 · {{ reply.bytes }} 字节</strong>
        <code>{{ grouped(reply.packet) }}</code>
      </div>
      <p v-if="error" class="notice error" role="alert">{{ error }}</p>
    </div>
  </details>
</template>

<style scoped>
.udp-test summary {
  cursor: pointer;
  font-weight: 650;
}
.udp-test[open] summary {
  margin-bottom: 14px;
}
.udp-test .segments {
  width: fit-content;
  max-width: 100%;
  flex-wrap: wrap;
}
.fields {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 210px), 1fr));
  gap: 12px;
}
label {
  color: var(--sub);
  font-size: 13px;
}
input,
textarea {
  display: block;
  width: 100%;
  padding: 9px;
  border: 1px solid var(--line);
  border-radius: 7px;
  margin-top: 5px;
  color: var(--text);
}
textarea {
  resize: vertical;
}
.validation {
  color: var(--red);
}
.packet {
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--page);
}
.packet code {
  display: block;
  margin-top: 4px;
  max-height: 140px;
  overflow: auto;
  overflow-wrap: anywhere;
  color: var(--sub);
  line-height: 1.6;
}
</style>
