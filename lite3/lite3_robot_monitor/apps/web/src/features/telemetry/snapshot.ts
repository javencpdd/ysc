import { computed, ref, shallowRef } from 'vue'
import type { Snapshot, Fields } from '@/shared/api/types'
import { stateSocket } from '@/shared/api/stateSocket'

export function acceptFrame(prev: Snapshot | null, item: Snapshot, robot: string) {
  if (item.robot_id !== robot || item.schema_version !== 2) return false
  if (!prev || prev.instance_id !== item.instance_id) return true
  return item.source_epoch >= prev.source_epoch && item.seq > prev.seq
}
export function aged(fieldMap: Fields, elapsed: number): Fields {
  const result = { ...fieldMap }
  for (const name of Object.keys(result) as Array<keyof Fields>) {
    const field = result[name]
    if (field.age_ms == null) continue
    const next = { ...field, age_ms: field.age_ms + elapsed }
    if (next.age_ms >= next.ttl_ms && next.quality === 'fresh') {
      next.quality = 'stale'
      next.value = null
    }
    Object.assign(result, { [name]: next })
  }
  return result
}

export const snapshot = shallowRef<Snapshot | null>(null)
export const link = ref<'up' | 'down' | 'waiting' | 'error'>('waiting')
export const seriesEpoch = ref(0)
export const hz = ref(0)
const elapsed = ref(0)
export const fields = computed(() => (snapshot.value ? aged(snapshot.value.fields, elapsed.value) : null))
export const active = computed(() => snapshot.value?.source.active)
export const age = computed(() =>
  snapshot.value?.source.age_ms == null ? null : snapshot.value.source.age_ms + elapsed.value,
)
export const connected = computed(
  () =>
    link.value === 'up' &&
    ['imu', 'odometry', 'joint_angle', 'joint_velocity'].some(
      (k) => fields.value?.[k as keyof Fields]?.quality === 'fresh',
    ),
)

export function startFeed(robot: string) {
  let received: number | null = null
  let times: number[] = []
  const retired = new Set<string>()
  let reconnect = true
  const cleanup = stateSocket(
    (item) => {
      if (retired.has(item.instance_id) || !acceptFrame(snapshot.value, item, robot)) return false
      if (snapshot.value && item.instance_id !== snapshot.value.instance_id) {
        retired.add(snapshot.value.instance_id)
        if (retired.size > 32) retired.delete([...retired][0])
      }
      if (
        reconnect ||
        item.instance_id !== snapshot.value?.instance_id ||
        item.source_epoch !== snapshot.value?.source_epoch
      ) {
        seriesEpoch.value++
        times = []
        reconnect = false
      }
      received = performance.now()
      times.push(received)
      while (times.length > 32) times.shift()
      hz.value = received > times[0] ? ((times.length - 1) * 1000) / (received - times[0]) : 0
      elapsed.value = 0
      snapshot.value = item
      return true
    },
    (value) => {
      if (value !== 'up') {
        if (!reconnect) seriesEpoch.value++
        reconnect = true
        hz.value = 0
      }
      link.value = value
    },
  )
  const timer = window.setInterval(() => {
    if (received !== null) elapsed.value = Math.max(0, Math.floor(performance.now() - received))
  }, 125)
  return () => {
    cleanup()
    clearInterval(timer)
    snapshot.value = null
    link.value = 'waiting'
    hz.value = 0
    seriesEpoch.value++
  }
}
