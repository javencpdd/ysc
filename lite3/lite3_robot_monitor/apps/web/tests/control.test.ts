// @vitest-environment jsdom
import { mount, flushPromises } from '@vue/test-utils'
import { defineComponent, h, nextTick, provide, ref, type Ref } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { request } from '@/shared/api/http'
import { link } from '@/features/telemetry/snapshot'
import { controlSessionKey, useControlSession } from '@/features/control/ControlSession'
import { user } from '@/app/session'
import OperatorLease from '@/features/control/OperatorLease.vue'

vi.mock('@/shared/api/http', () => ({ request: vi.fn() }))
const http = vi.mocked(request)
const calls = (name: string) => http.mock.calls.filter(([path]) => path === '/control/' + name)
const lowGait = { name: '平地低速', code: 0x21010300, value: 0, group: '步态', note: '', danger: false }
const crawlGait = { ...lowGait, name: '正常/匍匐', code: 0x21010406 }
let c: ReturnType<typeof useControlSession>
let teardown: (() => void) | undefined
let now = 0
function status(owned = false, armed = false) {
  return {
    clock_ns: ++now * 1e9,
    commissioned: true,
    interlock_valid: true,
    locked: false,
    owned,
    held: owned,
    armed,
    acquire_ready: true,
    feedback_ready: true,
    initialize_ready: false,
    home_ready: false,
    stand_ready: false,
    sit_ready: false,
    initializing: null,
    performing: null,
    gestures_ready: [],
    limits: [0.2, 0.1, 0.3],
    heartbeat_active: owned,
    heartbeat_sent: owned ? 1 : 0,
    last_motion_mode_sent: null,
    last_speed_source_sent: null,
    velocity_ready: armed,
  }
}
async function attach(page?: Ref<boolean>) {
  const wrapper = mount(
    defineComponent({
      setup() {
        c = useControlSession(page)
        return () => h('section')
      },
    }),
  )
  teardown = () => wrapper.unmount()
  await flushPromises()
}
function mountPanel() {
  return mount(
    defineComponent({
      setup() {
        provide(controlSessionKey, useControlSession())
        return () => h(OperatorLease)
      },
    }),
  )
}
beforeEach(() => {
  vi.useFakeTimers()
  link.value = 'up'
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
  now = 0
  http.mockImplementation(async (path) => {
    if (path === '/control/presets') return [lowGait]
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
  user.value = null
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
    expect(calls('release')).toHaveLength(0)
    expect(c.owned.value).toBe(true)
    expect(calls('velocity').at(-1)?.[2]).toMatchObject({ velocity: [0, 0, 0] })
    link.value = 'up'
    await nextTick()
    await vi.advanceTimersByTimeAsync(4400)
    expect(calls('velocity')).toHaveLength(4)
    expect(calls('renew').length).toBeGreaterThan(1)
  })
  it('keeps renewing off the motion route and requires a new hold after returning', async () => {
    const page = ref(true)
    await attach(page)
    await c.act('acquire', { confirm: true })
    await c.act('arm', { confirm: true })
    c.hold(() => [0.1, 0, 0])
    await flushPromises()
    page.value = false
    await nextTick()
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(true)
    document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(6100)
    expect(c.owned.value).toBe(true)
    expect(calls('release')).toHaveLength(0)
    expect(calls('renew').length).toBeGreaterThan(4)
    expect(calls('velocity').map(([, , body]) => (body as { velocity: number[] }).velocity)).toEqual([
      [0.1, 0, 0],
      [0, 0, 0],
    ])
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
    page.value = true
    await nextTick()
    await vi.advanceTimersByTimeAsync(1500)
    expect(calls('velocity')).toHaveLength(2)
    expect(calls('acquire')).toHaveLength(1)
  })
  it('waits for the server to permit velocity after arming', async () => {
    await attach()
    await c.act('acquire', { confirm: true })
    http.mockResolvedValueOnce({ ...status(true, true), velocity_ready: false })
    await c.act('arm', { confirm: true })
    c.hold(() => [0.1, 0, 0])
    await vi.advanceTimersByTimeAsync(350)
    expect(c.armed.value).toBe(true)
    expect(calls('velocity')).toHaveLength(0)
  })
  it('sends the confirmed command after an in-flight renewal settles', async () => {
    await attach()
    await c.act('acquire', { confirm: true })
    let finishRenewal!: (value: unknown) => void
    http.mockReturnValueOnce(new Promise((resolve) => (finishRenewal = resolve)))
    await vi.advanceTimersByTimeAsync(1100)
    expect(calls('renew')).toHaveLength(1)
    const homing = c.act('home', { confirm: true })
    expect(calls('home')).toHaveLength(0)
    finishRenewal(status(true))
    await homing
    expect(calls('home')[0][2]).toMatchObject({ generation: 'A', seq: 2, confirm: true })
    expect(calls('release')).toHaveLength(0)
  })
  it('lets an operator take control before manually confirming homing', async () => {
    user.value = {
      name: 'operator',
      role: 'operator',
      robot_id: 'test',
      build: 'dev',
      video: false,
      expires_in: 60,
    }
    http.mockImplementation(async (path) => {
      if (path === '/control/presets') return [lowGait]
      const device = { ...status(path !== '/control/status'), feedback_ready: false }
      if (path === '/control/acquire') return { ...device, home_ready: true, generation: 'A' }
      if (path === '/control/home') return { ...device, initializing: 'home' }
      if (path === '/control/renew') return { ...device, home_ready: true }
      return device
    })
    const wrapper = mountPanel()
    teardown = () => wrapper.unmount()
    const button = (name: string) => wrapper.findAll('button').find((item) => item.text() === name)
    await flushPromises()
    await button('申请控制权')?.trigger('click')
    expect(calls('acquire')).toHaveLength(0)
    await button('确认接管')?.trigger('click')
    await flushPromises()
    expect(calls('home')).toHaveLength(0)
    expect(button('平地低速')?.attributes('disabled')).toBeDefined()
    expect(button('关节回零')).toBeDefined()
    await button('关节回零')?.trigger('click')
    await button('取消')?.trigger('click')
    expect(calls('home')).toHaveLength(0)
    await button('关节回零')?.trigger('click')
    await vi.advanceTimersByTimeAsync(7000)
    expect(calls('renew').length).toBeGreaterThan(4)
    expect(calls('release')).toHaveLength(0)
    expect(calls('home')).toHaveLength(0)
    expect(button('急停锁定')?.attributes('disabled')).toBeUndefined()
    await button('确认回零')?.trigger('click')
    await flushPromises()
    expect(calls('home')).toHaveLength(1)
    expect(calls('home')[0][2]).toMatchObject({ confirm: true, generation: 'A' })
    expect(button('站立')).toBeUndefined()
    expect(button('平地低速')?.attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('动作执行中')
  })
  it('cancels a pending homing confirmation if the telemetry link drops', async () => {
    user.value = {
      name: 'operator',
      role: 'operator',
      robot_id: 'test',
      build: 'dev',
      video: false,
      expires_in: 60,
    }
    http.mockResolvedValueOnce({ ...status(), feedback_ready: false })
    const wrapper = mountPanel()
    teardown = () => wrapper.unmount()
    await flushPromises()
    const button = (name: string) => wrapper.findAll('button').find((item) => item.text() === name)
    await button('申请控制权')?.trigger('click')
    http.mockResolvedValueOnce({ ...status(true), home_ready: true, generation: 'A' })
    await button('确认接管')?.trigger('click')
    await flushPromises()
    await button('关节回零')?.trigger('click')
    expect(button('确认回零')).toBeDefined()
    link.value = 'down'
    await nextTick()
    expect(button('确认回零')).toBeUndefined()
    expect(calls('release')).toHaveLength(0)
    expect(calls('home')).toHaveLength(0)
  })
  it('lets the operator start heartbeat before confirming initial stand', async () => {
    user.value = {
      name: 'operator',
      role: 'operator',
      robot_id: 'test',
      build: 'dev',
      video: false,
      expires_in: 60,
    }
    http.mockImplementation(async (path) => {
      if (path === '/control/presets') return [lowGait]
      const device = { ...status(path !== '/control/status'), feedback_ready: false }
      if (path === '/control/acquire')
        return { ...device, heartbeat_active: false, heartbeat_sent: 0, generation: 'A' }
      if (path === '/control/heartbeat') return { ...device, initialize_ready: true }
      if (path === '/control/initialize') return { ...device, initializing: 'initialize' }
      return device
    })
    const wrapper = mountPanel()
    teardown = () => wrapper.unmount()
    const button = (name: string) => wrapper.findAll('button').find((item) => item.text() === name)
    await flushPromises()
    await button('申请控制权')?.trigger('click')
    await button('确认接管')?.trigger('click')
    await flushPromises()
    expect(button('初始化并站立')).toBeUndefined()
    expect(wrapper.get('.control-readings').text()).toContain('待命')
    expect(wrapper.get('.control-readings').text()).toContain('0 包')
    await button('开启心跳')?.trigger('click')
    await flushPromises()
    expect(calls('heartbeat')[0][2]).toMatchObject({ confirm: true, generation: 'A' })
    expect(wrapper.get('.control-readings').text()).toContain('自动发送中')
    expect(wrapper.get('.control-readings').text()).toContain('1 包')
    expect(button('关节回零')).toBeUndefined()
    await button('初始化并站立')?.trigger('click')
    expect(calls('initialize')).toHaveLength(0)
    await button('确认初始化并站立')?.trigger('click')
    await flushPromises()
    expect(calls('initialize')[0][2]).toMatchObject({ confirm: true, generation: 'A' })
    expect(button('平地低速')?.attributes('disabled')).toBeDefined()
  })
  it('prepares movement directly from gait selection and waits for feedback', async () => {
    user.value = {
      name: 'operator',
      role: 'operator',
      robot_id: 'test',
      build: 'dev',
      video: false,
      expires_in: 60,
    }
    let released = false
    http.mockImplementation(async (path) => {
      if (path === '/control/presets') return [lowGait, crawlGait]
      if (path === '/control/acquire') return { ...status(true), generation: 'A' }
      if (path === '/control/preset') return { ...status(true, true), gait: '平地低速', velocity_ready: false }
      if (path === '/control/release') released = true
      if (released) return { ...status(), last_reason: '已释放' }
      return status(path !== '/control/status', path === '/control/renew')
    })
    const wrapper = mountPanel()
    teardown = () => wrapper.unmount()
    const button = (prefix: string) =>
      wrapper.findAll('button').find((item) => item.text().startsWith(prefix))
    await flushPromises()
    expect(wrapper.text()).toContain('移动与速度')
    expect(wrapper.findAll('input[type="number"]')).toHaveLength(3)
    expect(wrapper.findAll('.control-readings dt').map((item) => item.text())).toEqual([
      '机器人状态',
      '设备步态',
      '运动方式',
      '速度指令来源',
      '心跳状态',
      '控制权',
    ])
    expect(wrapper.get('.control-readings').text()).toContain('未分配')
    expect(wrapper.get('.control-readings').text()).not.toContain('设备无独立匍匐回报')
    expect(button('按住发送')?.attributes('disabled')).toBeDefined()
    expect(button('开启低速移动')).toBeUndefined()
    expect(button('平地低速')?.attributes('disabled')).toBeDefined()
    await button('申请控制权')?.trigger('click')
    await button('确认接管')?.trigger('click')
    await flushPromises()
    expect(wrapper.get('.control-readings').text()).toContain('本页持有')
    expect(button('平地低速')?.attributes('disabled')).toBeUndefined()
    await button('平地低速')?.trigger('click')
    expect(calls('preset')).toHaveLength(0)
    const confirmation = wrapper.get('[aria-label="确认运动操作"]')
    expect(confirmation.element.closest('section')?.querySelector('h2')?.textContent).toBe('步态切换')
    await button('确认发送')?.trigger('click')
    await flushPromises()
    expect(calls('preset')[0][2]).toMatchObject({ name: '平地低速', confirm: true, generation: 'A' })
    expect(wrapper.get('.control-readings').text()).toContain('设备无独立匍匐回报')
    expect(button('按住发送')?.attributes('disabled')).toBeDefined()
    await vi.advanceTimersByTimeAsync(1100)
    expect(button('按住发送')?.attributes('disabled')).toBeUndefined()
    expect(calls('enable_drive')).toHaveLength(0)
    expect(calls('velocity')).toHaveLength(0)
    expect(button('正常/匍匐')).toBeUndefined()
    await button('匍匐')?.trigger('click')
    expect(wrapper.get('[aria-label="确认运动操作"]').text()).toContain('发送「匍匐」切换')
    await button('确认发送')?.trigger('click')
    await flushPromises()
    expect(calls('preset')[1][2]).toMatchObject({ name: '正常/匍匐', confirm: true, generation: 'A' })
    await button('释放控制权')?.trigger('click')
    await flushPromises()
    expect(wrapper.get('.control-readings').text()).toContain('已释放')
    expect(button('按住发送')?.attributes('disabled')).toBeDefined()
  })
  it('lets the current owner stop moonwalk while other gestures are disabled', async () => {
    user.value = {
      name: 'operator',
      role: 'operator',
      robot_id: 'test',
      build: 'dev',
      video: false,
      expires_in: 60,
    }
    http.mockImplementation(async (path) => {
      if (path === '/control/presets')
        return [{ name: '打招呼', code: 0x21010507, value: 0, group: '动作', note: '', danger: false }]
      if (path === '/control/acquire')
        return { ...status(true), generation: 'A', performing: '太空步', gestures_ready: ['打招呼'] }
      return status(path !== '/control/status')
    })
    const wrapper = mountPanel()
    teardown = () => wrapper.unmount()
    const button = (name: string) => wrapper.findAll('button').find((item) => item.text() === name)
    await flushPromises()
    expect(button('停止太空步')).toBeUndefined()
    await button('申请控制权')?.trigger('click')
    await button('确认接管')?.trigger('click')
    await flushPromises()
    expect(button('打招呼')?.attributes('disabled')).toBeDefined()
    const stop = button('停止太空步')!
    expect(stop.attributes('disabled')).toBeUndefined()
    await stop.trigger('click')
    await flushPromises()
    expect(calls('preset')).toHaveLength(1)
    expect(calls('preset')[0][2]).toMatchObject({ name: '停止动作', confirm: true, generation: 'A', seq: 1 })
    expect(http.mock.calls.filter(([, method]) => method === 'POST').map(([path]) => path)).toEqual([
      '/control/acquire',
      '/control/preset',
    ])
  })
  it('retains the lease on blur and releases it when the browser document closes', async () => {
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
