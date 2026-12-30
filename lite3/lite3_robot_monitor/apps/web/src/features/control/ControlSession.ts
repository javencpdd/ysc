import { onMounted, onUnmounted, ref, shallowRef, watch, type InjectionKey, type Ref } from 'vue'
import { request } from '@/shared/api/http'
import type { RequestError } from '@/shared/api/http'
import { link } from '@/features/telemetry/snapshot'
import { problem } from '@/shared/ui/useToast'
import type { Cmd, Control, Preset } from '@/shared/api/types'

export const controlSessionKey: InjectionKey<ReturnType<typeof useControlSession>> =
  Symbol('controlSession')

type DriveInput = { source: 'joystick' | 'manual'; target: () => number[] }

export function useControlSession(
  onControl: Readonly<Ref<boolean>> = ref(true),
  signedIn: Readonly<Ref<boolean>> = ref(true),
) {
  const state = shallowRef<Control | null>(null)
  const presets = shallowRef<Preset[]>([])
  const issue = ref('')
  const armed = ref(false)
  const owned = ref(false)
  const waiting = ref(false)
  const input = shallowRef<DriveInput>()
  let generation = '',
    seq = 0,
    version = 0,
    clock = 0,
    received = 0,
    closed = false
  let task: number | undefined, holding: number | undefined
  let renewal: Promise<Control> | undefined
  let refreshing = false,
    driving = false,
    driveVersion = 0
  function receivedStatus(next: Control) {
    if (next.clock_ns < clock) return
    clock = next.clock_ns
    received = performance.now()
    state.value = next
    issue.value = ''
    if (!next.owned || next.locked || !next.commissioned) forget()
    armed.value = Boolean(generation && next.armed && next.owned)
    if (!next.velocity_ready) zero()
  }
  function forget() {
    generation = ''
    owned.value = false
    armed.value = false
    driveVersion++
    driving = false
    resetInput()
  }
  function resetInput() {
    clearInterval(holding)
    holding = undefined
    input.value = undefined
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
    if (refreshing || closed || waiting.value || !signedIn.value || (!onControl.value && !generation))
      return
    refreshing = true
    const id = version
    const renew = generation ? envelope() : undefined
    try {
      const next = renew
        ? await (renewal = submit('renew', renew))
        : await request<Control>('/control/status')
      if (id === version && !closed) receivedStatus(next)
    } catch (e) {
      // A more recent velocity command can overtake a renewal, especially when sending zero.
      if (renew && renew.seq !== seq && (e as RequestError).code === 'out_of_order') return
      if (id === version) {
        issue.value = (e as Error).message
        release()
        state.value = null
      }
    } finally {
      renewal = undefined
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
    if (!signedIn.value || (!stop && (!onControl.value || document.hidden))) return
    if (waiting.value && !stop) return
    if (stop) {
      forget()
      version++
    }
    const id = version
    const lease = generation
    waiting.value = true
    try {
      if (!stop && renewal) {
        // The already-issued renewal must settle before sending a command with a newer sequence.
        await renewal.catch(() => {})
        if (id !== version || closed || !onControl.value || document.hidden || generation !== lease) return
      }
      const granted = await submit(action, generation ? envelope(extra) : extra)
      if (id !== version || closed || (granted.generation && (!onControl.value || document.hidden))) {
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
  async function drive(velocity: number[], immediate = false) {
    if (!armed.value || !generation || (!immediate && driving)) return
    const id = version
    const motion = ++driveVersion
    driving = true
    try {
      const next = await submit('velocity', envelope({ velocity }))
      if (id === version && motion === driveVersion) receivedStatus(next)
    } catch (e) {
      if (id === version && motion === driveVersion) {
        release()
        problem(e)
      }
    } finally {
      if (motion === driveVersion) driving = false
    }
  }
  function zero() {
    if (!input.value) return
    resetInput()
    void drive([0, 0, 0], true)
  }
  function updateTarget(immediate = false) {
    if (!input.value) return
    if (!onControl.value || document.hidden || link.value !== 'up') return zero()
    void drive(input.value.target(), immediate)
  }
  function hold(getTarget: () => number[], source: DriveInput['source'] = 'joystick') {
    if (!generation || !armed.value || !state.value?.velocity_ready || !onControl.value || document.hidden)
      return
    // Both sticks share a single command stream. Releasing one must clear just its axes immediately.
    if (input.value) {
      if (input.value.target === getTarget) updateTarget(true)
      return
    }
    input.value = { source, target: getTarget }
    holding = window.setInterval(updateTarget, 130)
    updateTarget(true)
  }
  function visibility() {
    if (document.hidden) zero()
  }
  watch(link, (status) => {
    if (status !== 'up') zero()
  })
  function enter() {
    if (!signedIn.value || !onControl.value) return
    void refresh()
    void request<Preset[]>('/control/presets')
      .then((p) => {
        if (!closed && signedIn.value) presets.value = p
      })
      .catch(() => {})
  }
  watch([onControl, signedIn], ([show, loggedIn]) => {
    if (!loggedIn) {
      version++
      forget()
      state.value = null
      presets.value = []
      clock = 0
    } else if (show) enter()
    else zero()
  })
  onMounted(() => {
    enter()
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
  return { state, presets, owned, armed, waiting, issue, input, act, hold, zero }
}
