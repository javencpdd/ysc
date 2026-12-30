export function fmt(n?: number | null, d = 2) {
  return n == null || !Number.isFinite(n) ? '—' : (Math.abs(n) < 0.5 * 10 ** -d ? 0 : n).toFixed(d)
}
export function duration(ms?: number | null) {
  if (ms == null) return '—'
  if (ms < 1000) return Math.max(0, Math.round(ms)) + ' ms'
  if (ms < 60000) return (ms / 1000).toFixed(1) + ' s'
  return Math.floor(ms / 60000) + ' 分 ' + Math.floor((ms / 1000) % 60) + ' 秒'
}
export function sourceName(value?: string | null) {
  return value === 'sniff' ? 'sniff' : value === 'auto' ? '自动' : value?.toUpperCase() || '等待选源'
}
export function deg(rad: number) {
  return (rad * 180) / Math.PI
}
export const versions = ['ros1', 'ros2'] as const
export const qualityName = { fresh: '正常', unavailable: '未提供', waiting: '未收到', stale: '已过期' }
