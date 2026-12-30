// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fieldKinds } from '@/shared/api/generated/fields'
import { isSnapshot } from '@/shared/api/validate'
import { startFeed, seriesEpoch, snapshot, fields, link, connected } from '@/features/telemetry/snapshot'

class Socket {
  static all: Socket[] = []
  onmessage?: (e: { data: string }) => void
  onclose?: (e: { code: number }) => void
  constructor() {
    Socket.all.push(this)
  }
  close(code = 1000) {
    this.onclose?.({ code })
  }
  frame(data: unknown) {
    this.onmessage?.({ data: JSON.stringify(data) })
  }
}
function fixture(seq = 1, instance_id = 'initial', source_epoch = 0) {
  const body: Record<string, unknown> = {}
  for (const key of Object.keys(fieldKinds))
    body[key] = { quality: 'waiting', value: null, via: 'ros2', ttl_ms: 500, age_ms: null }
  body.joint_angle = { quality: 'fresh', value: Array(12).fill(0), via: 'ros2', ttl_ms: 500, age_ms: 0 }
  return {
    robot_id: 'lab',
    schema_version: 2,
    seq,
    instance_id,
    source_epoch,
    mono_ns: seq * 100000000,
    fields: body,
    source: { preferred: 'auto', active: 'ros2', age_ms: 0, quality: 'partial', reason: '', revision: 'a' },
  }
}
let close: () => void
beforeEach(() => {
  vi.useFakeTimers({
    toFake: ['performance', 'setTimeout', 'setInterval', 'clearTimeout', 'clearInterval'],
  })
  Socket.all = []
  vi.stubGlobal('WebSocket', Socket)
  close = startFeed('lab')
})
afterEach(() => {
  close()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('telemetry stream', () => {
  it('requires a complete, consistent field set and never renders expired values', () => {
    const f = fixture()
    expect(isSnapshot(f)).toBe(true)
    f.fields.joint_angle = {
      quality: 'fresh',
      value: Array(11).fill(0),
      via: 'ros2',
      ttl_ms: 500,
      age_ms: 1,
    }
    expect(isSnapshot(f)).toBe(false)
    f.fields.joint_angle = {
      quality: 'stale',
      value: Array(12).fill(1),
      via: 'ros2',
      ttl_ms: 500,
      age_ms: 600,
    }
    expect(isSnapshot(f)).toBe(false)
    delete f.fields.joint_angle
    expect(isSnapshot(f)).toBe(false)
    const s = Socket.all[0]
    s.frame(fixture())
    s.onmessage?.({ data: '{' })
    expect(link.value).toBe('error')
    s.frame(f)
    vi.advanceTimersByTime(500)
    expect(fields.value?.joint_angle.value).toBeNull()
    expect(connected.value).toBe(false)
  })
  it('does not reset the watchdog with duplicates or unrelated robot data', () => {
    const s = Socket.all[0]
    s.frame(fixture())
    const current = seriesEpoch.value
    expect(connected.value).toBe(true)
    for (let i = 0; i < 4; i++) {
      vi.advanceTimersByTime(400)
      s.frame(fixture())
      s.frame({ ...fixture(2), robot_id: 'different' })
    }
    expect(link.value).toBe('down')
    expect(connected.value).toBe(false)
    expect(seriesEpoch.value).toBe(current + 1)
    s.frame(fixture(2))
    expect(connected.value).toBe(true)
    expect(seriesEpoch.value).toBe(current + 2)
  })
  it('discards retired connections and process generations without reviving old charts', () => {
    const a = Socket.all[0]
    a.frame(fixture(20))
    a.close()
    vi.advanceTimersByTime(360)
    const b = Socket.all[1]
    b.frame(fixture(21))
    const previous = seriesEpoch.value
    b.frame(fixture(22, 'initial', 1))
    expect(seriesEpoch.value).toBe(previous + 1)
    b.frame(fixture(1, 'next'))
    a.frame(fixture(800, 'unrelated'))
    b.frame(fixture(300, 'initial', 2))
    expect(snapshot.value?.instance_id).toBe('next')
    expect(seriesEpoch.value).toBe(previous + 2)
  })
})
