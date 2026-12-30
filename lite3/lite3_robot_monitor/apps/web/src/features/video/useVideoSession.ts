import { computed, onMounted, onUnmounted, ref, shallowRef } from 'vue'
import { request, RequestError, tab } from '@/shared/api/http'
import type { Camera, View } from '@/shared/api/types'
import { problem } from '@/shared/ui/useToast'
import { Receiver, type ReceiverStats } from './webrtc'

type Phase = 'off' | 'opening' | 'playing' | 'retry' | 'error'
const path = '/video/sessions'
export function useVideoSession() {
  const camera = shallowRef<Camera | null>(null)
  const current = shallowRef<View | null>(null)
  const phase = ref<Phase>('off')
  const selected = ref('')
  const note = ref('')
  const issue = ref('')
  const video = shallowRef<HTMLVideoElement | null>(null)
  const stats = shallowRef<ReceiverStats | null>(null)
  const first = ref<number | null>(null)
  const watching = ref(false)
  const pick = computed(() => camera.value?.profiles.find((p) => p.id === selected.value))
  const actual = computed(() => camera.value?.profiles.find((p) => p.id === current.value?.profile_id))
  let receiver: Receiver | undefined
  let round = 0,
    retries = 0,
    tick = 0,
    hidden = 0,
    debounce = 0,
    retry = 0,
    firstTimeout = 0,
    stability = 0
  let disposed = false,
    changing = false,
    renewing = false
  async function capabilities() {
    try {
      const value = await request<Camera>('/video/cameras')
      if (disposed) return
      camera.value = value
      if (!value.profiles.some((p) => p.id === selected.value)) selected.value = value.default_profile
      issue.value = ''
    } catch (e) {
      if (!disposed) issue.value = (e as Error).message
    }
  }
  async function release(view: View) {
    await request(path + '/' + encodeURIComponent(view.sid), 'DELETE', undefined, {
      keepalive: true,
    }).catch(() => {})
  }
  function clearMedia() {
    clearTimeout(firstTimeout)
    clearTimeout(stability)
    receiver?.close()
    receiver = undefined
    stats.value = null
    first.value = null
  }
  function detach() {
    ++round
    clearTimeout(retry)
    clearTimeout(debounce)
    clearMedia()
    const old = current.value
    current.value = null
    if (old) void release(old)
  }
  function stop(why = '') {
    watching.value = false
    detach()
    phase.value = 'off'
    note.value = why
    retries = 0
    if (!disposed) void capabilities()
  }
  function fail(message: string, id: number, terminal = false) {
    if (round !== id || !watching.value) return
    detach()
    if (!terminal && retries < 3 && !document.hidden) {
      const after = [1, 2, 4][retries++]
      phase.value = 'retry'
      note.value = message + '，' + after + ' 秒后重试'
      retry = window.setTimeout(() => void open(), after * 1000)
    } else {
      watching.value = false
      phase.value = 'error'
      note.value = message
    }
  }
  function play(view: View, id: number, start: number) {
    if (!video.value) throw Error('播放区域不可用')
    current.value = view
    receiver = new Receiver(
      video.value,
      (s) => {
        if (round === id) stats.value = s
      },
      (msg) => fail(msg, id),
    )
    firstTimeout = window.setTimeout(() => fail('5 秒内未收到首帧，请检查相机或网络', id), 5000)
    receiver.start(view, () => {
      if (round !== id || !watching.value) return
      first.value = Math.round(performance.now() - start)
      clearTimeout(firstTimeout)
      phase.value = 'playing'
      note.value = ''
      stability = window.setTimeout(() => {
        retries = 0
      }, 10000)
      if (selected.value !== view.profile_id) queueChange()
    })
  }
  async function open() {
    if (!watching.value || disposed || !camera.value || !camera.value.enabled || document.hidden) {
      if (watching.value) stop('当前无法观看，请重新开启')
      return
    }
    const id = ++round
    phase.value = 'opening'
    note.value = '正在连接相机'
    const start = performance.now()
    try {
      const view = await request<View>(path, 'POST', {
        camera_id: camera.value.camera_id,
        profile_id: selected.value,
        request_id: tab + '-' + id + '-' + Date.now(),
      })
      if (round !== id || !watching.value || disposed) {
        void release(view)
        return
      }
      play(view, id, start)
      void capabilities()
    } catch (e) {
      fail(
        (e as Error).message,
        id,
        e instanceof RequestError && [400, 403, 409, 429, 503].includes(e.status),
      )
    }
  }
  function start() {
    if (watching.value || !camera.value?.enabled || !selected.value) return
    watching.value = true
    retries = 0
    void open()
  }
  async function change() {
    const old = current.value
    if (
      !watching.value ||
      !old ||
      selected.value === old.profile_id ||
      changing ||
      phase.value !== 'playing'
    )
      return
    const id = round,
      profile = selected.value
    changing = true
    try {
      const next = await request<View>(path + '/' + old.sid, 'PATCH', {
        profile_id: profile,
        revision: old.revision,
      })
      if (id !== round || !watching.value) {
        void release(next)
        return
      }
      if (next.state !== 'playing' || next.sid !== old.sid || next.revision <= old.revision)
        throw new Error('换档结果已失效，请重新开启')
      current.value = next
      void capabilities()
    } catch (e) {
      if (id === round) {
        if (e instanceof RequestError && ['capacity', 'budget', 'profile'].includes(e.code)) {
          if (selected.value === profile) selected.value = old.profile_id
          problem(e)
        } else fail((e as Error).message, id)
      }
    } finally {
      changing = false
      if (watching.value && phase.value === 'playing' && current.value?.profile_id !== selected.value)
        queueChange()
    }
  }
  function queueChange() {
    clearTimeout(debounce)
    debounce = window.setTimeout(change, 300)
  }
  function select(profile: string) {
    selected.value = profile
    if (watching.value) queueChange()
  }
  async function renew() {
    const active = current.value
    if (renewing || !active || !watching.value || document.hidden || changing) return
    renewing = true
    const id = round
    try {
      const next = await request<View>(path + '/' + active.sid + '/renew', 'POST')
      if (round !== id || active.revision !== current.value?.revision || active.revision !== next.revision)
        return
      if (next.state === 'error') fail(next.detail, id)
      else current.value = next
    } catch (e) {
      if (active.revision === current.value?.revision) fail((e as Error).message, id)
    } finally {
      renewing = false
    }
  }
  function pageHide() {
    stop()
  }
  function visibility() {
    clearTimeout(hidden)
    if (document.hidden && watching.value) {
      hidden = window.setTimeout(() => stop('页面在后台停留超过 10 秒，已停止观看'), 10000)
    } else if (watching.value) void renew()
  }
  onMounted(() => {
    void capabilities()
    tick = window.setInterval(() => {
      void renew()
      void capabilities()
    }, 4000)
    document.addEventListener('visibilitychange', visibility)
    window.addEventListener('pagehide', pageHide)
  })
  onUnmounted(() => {
    disposed = true
    clearInterval(tick)
    clearTimeout(hidden)
    document.removeEventListener('visibilitychange', visibility)
    window.removeEventListener('pagehide', pageHide)
    stop()
  })
  return {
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
    capabilities,
  }
}
