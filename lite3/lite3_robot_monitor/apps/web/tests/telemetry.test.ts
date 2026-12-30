// @vitest-environment jsdom
import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { user } from '@/app/session'
import { publishers } from '@/features/publishers/usePublishers'
import { acceptFrame, aged, link, snapshot } from '@/features/telemetry/snapshot'
import RobotStatus from '@/features/telemetry/RobotStatus.vue'
import ResourceUsage from '@/features/diagnostics/ResourceUsage.vue'
import type { Report } from '@/features/diagnostics/diagnostics'
import type { Fields, Publishers, Snapshot, User } from '@/shared/api/types'

vi.mock('vue-router', () => ({ useRoute: () => ({ path: '/monitor' }) }))

function field(value: unknown, ttl_ms = 3000) {
  return { value, ttl_ms, age_ms: 100, quality: 'fresh', origin: 'ros2', topic: '/lite3/robot_status' }
}
function example(): Snapshot {
  const fields = {
    imu: field({ roll: 0, pitch: 1, yaw: 0 }, 500),
    battery: field(0),
    basic_state: field('未初始化(关节未回零)'),
    basic_state_code: field(0),
    gait_state: field('慢走'),
    gait_state_code: field(3),
    policy_state: field('等待'),
    is_charging: field(true),
    task_state: field(37),
    error_state: field(112),
    is_robot_need_move: field(true),
    motion_state: field('静止'),
    zero_position_flag: field(false),
    is_voice_ctrl_enable: field(true),
    is_after_first_start: field(false),
    ultrasound: field({ forward: 0, backward: -1 }),
    joint_velocity: { value: null, quality: 'unavailable', age_ms: null, ttl_ms: 500 },
  } as unknown as Fields
  return {
    schema_version: 2,
    robot_id: 'test',
    instance_id: 'boot',
    seq: 9,
    source_epoch: 3,
    mono_ns: 1,
    fields,
    source: { preferred: 'ros2', active: 'ros2', quality: 'ready', age_ms: 100, revision: 'a', reason: '' },
  }
}
const components = { stubs: { RouterLink: { template: '<a><slot/></a>' } } }
afterEach(() => {
  user.value = null
  publishers.value = null
  snapshot.value = null
  link.value = 'waiting'
})
describe('telemetry generations and measurements', () => {
  it('ignores old packets, other robots and schemas but accepts a state service restart', () => {
    const s = example()
    expect(acceptFrame(null, s, 'wrong')).toBe(false)
    expect(acceptFrame(null, { ...s, schema_version: 1 } as unknown as Snapshot, 'test')).toBe(false)
    expect(acceptFrame(s, s, 'test')).toBe(false)
    expect(acceptFrame(s, { ...s, seq: 10, source_epoch: 2 }, 'test')).toBe(false)
    expect(acceptFrame(s, { ...s, seq: 10, source_epoch: 4 }, 'test')).toBe(true)
    expect(acceptFrame(s, { ...s, seq: 1, source_epoch: 1, instance_id: 'new' }, 'test')).toBe(true)
  })
  it('ages each field independently, including exact TTL; does not mutate snapshots or invent missing velocities', () => {
    const s = example()
    const old = aged(s.fields, 400)
    expect(old.imu).toMatchObject({ quality: 'stale', value: null })
    expect(old.battery).toMatchObject({ quality: 'fresh', value: 0 })
    expect(old.joint_velocity).toMatchObject({ quality: 'unavailable', value: null, age_ms: null })
    expect(s.fields.imu.quality).toBe('fresh')
    expect(aged(s.fields, 2900).battery).toMatchObject({ quality: 'stale', value: null })
  })
  it('exposes source, original status codes and expiry on click and clears the hint with Escape', async () => {
    snapshot.value = example()
    link.value = 'up'
    const wrapper = mount(RobotStatus, { global: components })
    try {
      const button = wrapper.get('button[aria-label="查看状态来源"]')
      await button.trigger('click')
      const tip = document.querySelector('[role="tooltip"]')
      expect(tip?.textContent).toContain('/lite3/robot_status')
      expect(tip?.textContent).toContain('状态码 0 · 步态码 3')
      expect(tip?.textContent).toContain('后清空')
      expect(button.attributes('aria-describedby')).toEqual(tip?.id)
      await button.trigger('keydown', { key: 'Escape' })
      expect(button.attributes('aria-expanded')).toBe('false')
      expect(document.querySelector('[role="tooltip"]')).toBeNull()
    } finally {
      wrapper.unmount()
    }
  })
  it('distinguishes a zero battery, false flags and reserved codes from missing data', async () => {
    const s = example()
    s.fields.gait_state.value = '平地低速'
    s.fields.gait_state_code.value = 0
    snapshot.value = s
    link.value = 'up'
    const wrapper = mount(RobotStatus, { global: components })
    expect(wrapper.get('.stat-value.wide').text()).toContain('关节未回零')
    expect(wrapper.text()).toContain('0 %')
    expect(wrapper.text()).toContain('需调整')
    expect(wrapper.text()).toContain('未完成')
    expect(wrapper.text()).toContain('0.00 m / —')
    expect(wrapper.text()).toContain('设备无独立匍匐回报')
    expect(wrapper.text()).not.toMatch(/充电|故障|112|任务/)
    snapshot.value = { ...s, fields: aged(s.fields, 3000) }
    publishers.value = { ros2: { enabled: false, state: 'off' } } as Publishers
    user.value = { role: 'viewer' } as User
    await nextTick()
    expect(wrapper.text()).toContain('联系运维人员')
    expect(wrapper.text()).not.toContain('关节未回零')
    expect(wrapper.text()).not.toContain('设备无独立匍匐回报')
    expect(wrapper.find('.battery').exists()).toBe(false)
    expect(wrapper.find('a').exists()).toBe(false)
    user.value = { role: 'ops' } as User
    await nextTick()
    expect(wrapper.get('a').text()).toContain('管理发布器')
    publishers.value = { ros2: { enabled: true, state: 'error', detail: '无输入' } } as Publishers
    await nextTick()
    expect(wrapper.text()).toContain('无输入')
    snapshot.value = { ...snapshot.value, source: { ...s.source, active: 'sniff' } }
    await nextTick()
    expect(wrapper.text()).toContain('0x0901')
    expect(wrapper.find('a').exists()).toBe(false)
    wrapper.unmount()
  })
  it('shows resource use per input, per encoder and per peer, including services without metrics', async () => {
    function report(services: unknown) {
      return { services } as Report
    }
    const wrapper = mount(ResourceUsage, { props: { report: report({}) } })
    expect(wrapper.text()).toContain('等待视频')
    await wrapper.setProps({
      report: report({
        capture: {
          metrics: {
            modes: ['status', 'sniff'],
            receivers: 1,
            decoded: { A: 4, B: 7 },
            replaced: { A: 2 },
            kernel_drops: 1,
          },
        },
        video: {
          metrics: {
            inputs: 1,
            workers: 1,
            viewers: 2,
            peers: 2,
            source: { fps: 24, bps: 3000000 },
            branches: { p15: { fps: 14.9, bps: 850000, viewers: 2 } },
          },
        },
      }),
    })
    expect(wrapper.text()).toContain('1 路接收')
    expect(wrapper.text()).toContain('11 帧')
    expect(wrapper.text()).toContain('2 人观看')
    expect(wrapper.text()).toContain('14.9 FPS · 0.85 Mbps')
    await wrapper.setProps({
      report: report({ video: { metrics: { inputs: 0, viewers: 0, peers: 0, branches: {} } } }),
    })
    expect(wrapper.text()).toContain('未拉取视频流')
    wrapper.unmount()
  })
})
