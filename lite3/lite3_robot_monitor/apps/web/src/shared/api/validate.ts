import { axes, fieldKinds, imuKeys, modes, sources } from './generated/fields'
import type { Snapshot, Fields } from './types'

const kinds: Record<keyof Fields, string> = fieldKinds
const names = Object.keys(kinds) as (keyof Fields)[]
const qualities = new Set(['fresh', 'stale', 'waiting', 'unavailable'])
function record(v: unknown): v is Record<string, unknown> {
  return v !== null && typeof v === 'object' && !Array.isArray(v)
}
function natural(n: unknown) {
  return typeof n === 'number' && Number.isInteger(n) && n >= 0
}
function vector(v: unknown, keys: readonly string[]) {
  return record(v) && keys.every((k) => Number.isFinite(v[k]))
}
function validValue(kind: string, value: unknown) {
  switch (kind) {
    case 'integer':
      return Number.isInteger(value)
    case 'string':
      return typeof value === 'string'
    case 'boolean':
      return typeof value === 'boolean'
    case 'battery':
      return typeof value === 'number' && value >= 0 && value <= 100
    case 'joints':
      return Array.isArray(value) && value.length === 12 && value.every(Number.isFinite)
    case 'imu':
      return vector(value, imuKeys)
    case 'ultrasound':
      return vector(value, ['forward', 'backward'])
    case 'velocity_body':
      return vector(value, axes)
    case 'odometry':
      return record(value) && vector(value.position, axes) && vector(value.velocity, axes)
    default:
      return false
  }
}

export function isSnapshot(data: unknown): data is Snapshot {
  if (
    !record(data) ||
    data.schema_version !== 2 ||
    typeof data.robot_id !== 'string' ||
    typeof data.instance_id !== 'string' ||
    !data.instance_id ||
    !natural(data.source_epoch) ||
    !natural(data.seq) ||
    !data.seq ||
    !natural(data.mono_ns) ||
    !data.mono_ns
  )
    return false
  const { source, fields } = data
  if (
    !record(source) ||
    !record(fields) ||
    Object.keys(fields).length !== names.length ||
    !modes.some((mode) => source.preferred === mode) ||
    (source.active !== null && !sources.some((s) => source.active === s)) ||
    (source.age_ms !== null && !natural(source.age_ms))
  )
    return false
  for (const name of names) {
    const f = fields[name]
    if (
      !record(f) ||
      typeof f.quality !== 'string' ||
      !qualities.has(f.quality) ||
      typeof f.ttl_ms !== 'number' ||
      !natural(f.ttl_ms) ||
      !f.ttl_ms ||
      (f.age_ms !== null && !natural(f.age_ms)) ||
      f.via !== source.active
    )
      return false
    if (f.quality === 'fresh') {
      if (
        !source.active ||
        typeof f.age_ms !== 'number' ||
        f.age_ms >= f.ttl_ms ||
        !validValue(kinds[name], f.value)
      )
        return false
    } else if (f.value !== null) return false
  }
  return true
}
