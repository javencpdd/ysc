// @vitest-environment jsdom
import { mount, flushPromises } from '@vue/test-utils'
import { defineComponent, h, nextTick } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { request } from '@/shared/api/http'
import { link } from '@/features/telemetry/snapshot'
import { useControlSession } from '@/features/control/ControlSession'

vi.mock('@/shared/api/http', () => ({ request: vi.fn() }))
const http = vi.mocked(request)
const calls = (name: string) => http.mock.calls.filter(([path]) => path === '/control/' + name)
let c: ReturnType<typeof useControlSession>
let teardown: (() => void) | undefined
let now = 0
function status(owned = false, armed = false) {
  return { clock_ns: ++now * 1e9, commissioned: true, locked: false, owned, armed }
}
async function attach() {
  const wrapper = mount(
    defineComponent({
      setup() {
        c = useControlSession()
        return () => h('section')
      },
    }),
  )
  teardown = () => wrapper.unmount()
  await flushPromises()
}
beforeEach(() => {
  vi.useFakeTimers()
  link.value = 'up'
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
  now = 0
  http.mockImplementation(async (path) => {
    if (path === '/control/presets') return []
    if (path === '/control/acquire') return { ...status(true), generation: 'A' }
    return status(path !== '/control/status', path !== '/control/status')
  })
})
afterEach(() => {
  teardown?.()
  teardown = undefined
  vi.clearAllMocks()
  vi.restoreAllMocks()
  vi.useRealTimers()
  link.value = 'waiting'
})
describe('tab ownership (in-memory requests only)', () => {
  it('keeps observers passive on navigation, blur and background', async () => {
    await attach()
    await vi.advanceTimersByTimeAsync(2500)
    window.dispatchEvent(new Event('blur'))
    window.dispatchEvent(new Event('pagehide'))
    teardown?.()
    teardown = undefined
    expect(http.mock.calls.every(([, method]) => !method || method === 'GET')).toBe(true)
  })
  it('releases a late grant exactly once if the tab left the console', async () => {
    await attach()
    let done!: (value: unknown) => void
    http.mockReturnValueOnce(
      new Promise((resolve) => {
        done = resolve
      }),
    )
    const grant = c.act('acquire', { confirm: true })
    teardown?.()
    teardown = undefined
    const value = { ...status(true), generation: 'late' }
    done(value)
    await grant
    expect(calls('release')).toHaveLength(1)
    expect(calls('release')[0][2]).toEqual({ generation: 'late', issued_ns: value.clock_ns, seq: 1 })
    expect(c.owned.value).toBe(false)
  })
  it('never reuses a previous velocity after losing the connection', async () => {
    await attach()
    await c.act('acquire', { confirm: true })
    await c.act('arm', { confirm: true })
    c.hold(() => [0.1, 0, 0])
    await vi.advanceTimersByTimeAsync(310)
    const before = calls('velocity')
    expect(before).toHaveLength(3)
    expect(before.map(([, , body]) => (body as { seq: number }).seq)).toEqual([2, 3, 4])
    link.value = 'down'
    await nextTick()
    expect(calls('release')).toHaveLength(1)
    expect(c.owned.value).toBe(false)
    link.value = 'up'
    await nextTick()
    await vi.advanceTimersByTimeAsync(4400)
    expect(calls('velocity')).toHaveLength(3)
    expect(calls('renew')).toHaveLength(0)
    expect(c.armed.value).toBe(false)
    await c.act('acquire', { confirm: true })
    await c.act('arm', { confirm: true })
    await vi.advanceTimersByTimeAsync(4400)
    expect(calls('velocity')).toHaveLength(3)
    expect(calls('renew').length).toBeGreaterThan(1)
  })
  it('clears the held command on blur and releases the lease on page hide', async () => {
    await attach()
    await c.act('acquire')
    await c.act('arm')
    c.hold(() => [0, 0.05, 0])
    await flushPromises()
    window.dispatchEvent(new Event('blur'))
    await vi.advanceTimersByTimeAsync(500)
    expect(calls('velocity')).toHaveLength(2)
    expect(calls('velocity')[1][2]).toMatchObject({ velocity: [0, 0, 0] })
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    document.dispatchEvent(new Event('visibilitychange'))
    window.dispatchEvent(new Event('pagehide'))
    expect(calls('release')).toHaveLength(1)
    expect(calls('release')[0][3]).toMatchObject({ keepalive: true })
  })
})
