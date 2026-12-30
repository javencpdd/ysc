import { onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { request } from '@/shared/api/http'
import { link } from '@/features/telemetry/snapshot'
import { problem } from '@/shared/ui/useToast'
import type { Cmd, Control, Preset } from '@/shared/api/types'

export function useControlSession() {
  const state = shallowRef<Control | null>(null)
  const presets = shallowRef<Preset[]>([])
  const issue = ref('')
  const armed = ref(false)
  const owned = ref(false)
  const waiting = ref(false)
  let generation = '',
    seq = 0,
    version = 0,
    clock = 0,
    received = 0,
    closed = false
  let task: number | undefined, holding: number | undefined
  let refreshing = false,
    driving = false
  function receivedStatus(next: Control) {
    if (next.clock_ns < clock) return
    clock = next.clock_ns
    received = performance.now()
    state.value = next
    issue.value = ''
    if (!next.owned || next.locked || !next.commissioned) forget()
    armed.value = Boolean(generation && next.armed && next.owned)
  }
  function forget() {
    generation = ''
    owned.value = false
    armed.value = false
    clearInterval(holding)
    holding = undefined
  }
  function envelope(extra: Cmd = {}): Cmd {
    // Estimate a lower bound on device monotonic time. Transport delay counts against validity.
    return {
      generation,
      seq: ++seq,
      issued_ns: Math.floor(clock + (performance.now() - received) * 1e6),
      ...extra,
    }
  }
  function submit(action: string, body: Cmd = {}, keepalive = false) {
    return request<Control>('/control/' + action, 'POST', body, { keepalive, timeout: 1200 })
  }
  function release() {
    version++
    if (!generation) return
    const body = envelope()
    forget()
    void submit('release', body, true).catch(() => {})
  }
  async function refresh() {
    if (refreshing || closed || waiting.value) return
    refreshing = true
    const id = version
    try {
      const next = generation
        ? await submit('renew', envelope())
        : await request<Control>('/control/status')
      if (id === version && !closed) receivedStatus(next)
    } catch (e) {
      if (id === version) {
        issue.value = (e as Error).message
        release()
        state.value = null
      }
    } finally {
      refreshing = false
    }
  }
  async function act(action: string, extra: Cmd = {}) {
    if (action === 'release') {
      release()
      void refresh()
      return
    }
    const stop = action === 'stop' || action === 'estop'
    if (waiting.value && !stop) return
    if (stop) {
      forget()
      version++
    }
    const id = version
    waiting.value = true
    try {
      const granted = await submit(action, generation ? envelope(extra) : extra)
      if (id !== version || closed || document.hidden) {
        // An acquisition can finish after the page went away. Release just that generation.
        if (granted.generation)
          void submit(
            'release',
            { generation: granted.generation, seq: 1, issued_ns: granted.clock_ns },
            true,
          ).catch(() => {})
        return
      }
      if (granted.generation) {
        generation = granted.generation
        seq = 0
        owned.value = true
      }
      receivedStatus(granted)
    } catch (e) {
      if (id === version) {
        release()
        problem(e)
      }
    } finally {
      waiting.value = false
    }
  }
  async function drive(velocity: number[], zero = false) {
    if (!armed.value || !generation || (!zero && driving)) return
    const id = version
    driving = true
    try {
      const next = await submit('velocity', envelope({ velocity }))
      if (id === version) receivedStatus(next)
    } catch (e) {
      if (id === version) {
        release()
        problem(e)
      }
    } finally {
      driving = false
    }
  }
  function zero() {
    if (holding === undefined) return
    clearInterval(holding)
    holding = undefined
    void drive([0, 0, 0], true)
  }
  function hold(getTarget: () => number[]) {
    if (!generation || !armed.value || document.hidden) return
    zero()
    const update = () => {
      if (!document.hidden && link.value === 'up') void drive(getTarget())
      else release()
    }
    holding = window.setInterval(update, 130)
    update()
  }
  function visibility() {
    if (document.hidden) release()
  }
  watch(link, (status) => {
    if (status !== 'up') release()
  })
  onMounted(() => {
    void refresh()
    void request<Preset[]>('/control/presets')
      .then((p) => (presets.value = p))
      .catch(() => {})
    task = window.setInterval(refresh, 1100)
    document.addEventListener('visibilitychange', visibility)
    window.addEventListener('pagehide', release)
    window.addEventListener('blur', zero)
  })
  onUnmounted(() => {
    closed = true
    clearInterval(task)
    release()
    document.removeEventListener('visibilitychange', visibility)
    window.removeEventListener('pagehide', release)
    window.removeEventListener('blur', zero)
  })
  return { state, presets, owned, armed, waiting, issue, act, hold, zero }
}
