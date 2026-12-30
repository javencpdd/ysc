// @vitest-environment jsdom
import { mount, flushPromises } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { request, RequestError } from '@/shared/api/http'
import type { Camera, View } from '@/shared/api/types'
import ProfilePicker from '@/features/video/ProfilePicker.vue'
import { useVideoSession } from '@/features/video/useVideoSession'

const rtc = vi.hoisted(() => ({ open: vi.fn(), close: vi.fn(), play: true }))
vi.mock('@/features/video/webrtc', () => ({
  Receiver: class {
    close = rtc.close
    start(v: View, frame: () => void) {
      rtc.open(v)
      if (rtc.play) frame()
    }
  },
}))
vi.mock('@/shared/api/http', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/shared/api/http')>()),
  request: vi.fn(),
}))
const http = vi.mocked(request)
const camera: Camera = {
  enabled: true,
  camera_id: 'front',
  profiles: [5, 10, 15].map((fps) => ({
    id: 'p' + fps,
    fps,
    width: 640,
    height: 360,
    bitrate: fps === 15 ? 850000 : 300000,
  })),
  default_profile: 'p15',
  max_branches: 2,
  max_viewers: 4,
  viewers: 2,
  branches: ['p5', 'p15'],
  detail: '',
  lease_seconds: 12,
}
function grant(profile_id = 'p15', revision = 1): View {
  return { sid: 's1', profile_id, revision, state: 'playing', expires_ms: 12000, detail: '', metrics: {} }
}
const requests = (method: string) =>
  http.mock.calls.filter(([url, verb]) => verb === method && !url.endsWith('/renew'))
let v: ReturnType<typeof useVideoSession>
let teardown: () => void
async function mountVideo() {
  const wrapper = mount(
    defineComponent({
      setup() {
        v = useVideoSession()
        return () => h('video', { ref: v.video })
      },
    }),
  )
  teardown = () => wrapper.unmount()
  await flushPromises()
}
beforeEach(() => {
  vi.useFakeTimers()
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
  rtc.play = true
  http.mockImplementation(async (path, method, body) => {
    if (path === '/video/cameras') return camera
    if (method === 'PATCH') return grant((body as { profile_id: string }).profile_id, 2)
    return grant()
  })
})
afterEach(() => {
  teardown?.()
  vi.restoreAllMocks()
  vi.clearAllMocks()
  vi.useRealTimers()
})
describe('viewer lifecycle', () => {
  it('selects the server default, remains off without user intent, and never auto-starts after stop', async () => {
    await mountVideo()
    expect(v.selected.value).toBe('p15')
    await vi.advanceTimersByTimeAsync(15000)
    expect(requests('POST')).toHaveLength(0)
    v.select('p5')
    v.select('p15')
    v.start()
    v.start()
    await flushPromises()
    expect(requests('POST')).toHaveLength(1)
    expect(v.phase.value).toBe('playing')
    v.stop()
    await vi.advanceTimersByTimeAsync(20000)
    expect(rtc.close).toHaveBeenCalledTimes(1)
    expect(requests('DELETE')).toHaveLength(1)
    expect(requests('POST')).toHaveLength(1)
    expect(v.current.value).toBeNull()
  })
  it('debounces the chosen cap and operates on the current session revision', async () => {
    await mountVideo()
    v.start()
    await flushPromises()
    v.select('p5')
    await vi.advanceTimersByTimeAsync(200)
    v.select('p10')
    await vi.advanceTimersByTimeAsync(299)
    expect(requests('PATCH')).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(1)
    expect(requests('PATCH')).toEqual([['/video/sessions/s1', 'PATCH', { profile_id: 'p10', revision: 1 }]])
    expect(v.actual.value?.fps).toBe(10)
    expect(rtc.close).not.toHaveBeenCalled()
    expect(rtc.open).toHaveBeenCalledTimes(1)
    http.mockRejectedValueOnce(new RequestError('没有余量', 409, 'budget'))
    v.select('p5')
    await vi.advanceTimersByTimeAsync(300)
    expect(v.actual.value?.fps).toBe(10)
    expect(v.pick.value?.fps).toBe(10)
    expect(rtc.close).not.toHaveBeenCalled()
  })
  it.each(['create', 'patch'])('releases late %s replies without reopening a video', async (step) => {
    await mountVideo()
    if (step === 'patch') {
      v.start()
      await flushPromises()
    }
    let finish!: (v: View) => void
    http.mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    if (step === 'create') v.start()
    else {
      v.select('p5')
      await vi.advanceTimersByTimeAsync(300)
    }
    v.stop()
    finish(grant('p5', 2))
    await flushPromises()
    expect(rtc.open).toHaveBeenCalledTimes(step === 'create' ? 0 : 1)
    expect(requests('DELETE').length).toBeGreaterThan(0)
    expect(v.phase.value).toBe('off')
    expect(v.current.value).toBeNull()
  })
  it('stops at 10 s in the background without renewing and requires another click', async () => {
    await mountVideo()
    v.start()
    await flushPromises()
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(9999)
    expect(v.watching.value).toBe(true)
    expect(http.mock.calls.some(([url]) => url.endsWith('/renew'))).toBe(false)
    await vi.advanceTimersByTimeAsync(1)
    expect(v.watching.value).toBe(false)
    expect(requests('DELETE')).toHaveLength(1)
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(5000)
    expect(requests('POST')).toHaveLength(1)
  })
  it('uses bounded retries on missing first frames and cancels a pending retry on close', async () => {
    await mountVideo()
    rtc.play = false
    v.start()
    await flushPromises()
    await vi.advanceTimersByTimeAsync(5000)
    expect(v.phase.value).toBe('retry')
    v.stop()
    await vi.advanceTimersByTimeAsync(8000)
    expect(requests('POST')).toHaveLength(1)
    v.start()
    await flushPromises()
    await vi.advanceTimersByTimeAsync(28000)
    expect(requests('POST')).toHaveLength(5)
    expect(v.phase.value).toBe('error')
    expect(v.watching.value).toBe(false)
  })
  it('shows active shared caps and prevents starting an unavailable camera', async () => {
    const wrapper = mount(ProfilePicker, {
      props: { camera, selected: 'p15', pick: camera.profiles[2], watching: false, issue: '' },
    })
    expect(wrapper.text()).toContain('5 / 15 FPS')
    expect(wrapper.text()).toContain('0.85 Mbps')
    expect(wrapper.text()).toContain('2 / 4')
    expect(wrapper.get('[aria-label="15 FPS"]').attributes('aria-pressed')).toBe('true')
    await wrapper.get('[aria-label="5 FPS"]').trigger('click')
    expect(wrapper.emitted('select')).toEqual([['p5']])
    await wrapper.setProps({ camera: { ...camera, enabled: false, detail: '未启用' } })
    expect(wrapper.get('[data-action=start-video]').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })
})
