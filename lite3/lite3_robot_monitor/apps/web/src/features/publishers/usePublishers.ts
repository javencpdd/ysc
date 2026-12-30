import { reactive, ref, shallowRef } from 'vue'
import type { Publishers, Publisher, Version } from '@/shared/api/types'
import { request } from '@/shared/api/http'
import { notify, problem } from '@/shared/ui/useToast'

export const publishers = shallowRef<Publishers | null>(null)
export const pending = reactive({ ros1: false, ros2: false })
export const pubIssue = ref('')
let serial = 0
export async function refreshPublishers() {
  const generation = ++serial
  try {
    const value = await request<Publishers>('/publishers')
    if (serial === generation) {
      publishers.value = value
      pubIssue.value = ''
    }
  } catch (e) {
    if (serial === generation) {
      pubIssue.value = (e as Error).message
      publishers.value = null
    }
  }
}
export function pollPublishers() {
  void refreshPublishers()
  const timer = window.setInterval(() => {
    if (!pending.ros1 && !pending.ros2) void refreshPublishers()
  }, 2500)
  return () => {
    serial++
    clearInterval(timer)
    publishers.value = null
  }
}
export async function toggle(version: Version) {
  const current = publishers.value?.[version]
  if (!current || pending[version]) return
  pending[version] = true
  serial++
  try {
    const value = await request<Publisher>('/publishers/' + version, 'PUT', {
      enabled: !current.enabled,
      revision: current.revision,
    })
    if (publishers.value) publishers.value = { ...publishers.value, [version]: value }
    notify(version.toUpperCase() + (value.enabled ? ' 发布器正在启动' : ' 发布器已关闭'))
  } catch (e) {
    problem(e)
  } finally {
    pending[version] = false
    void refreshPublishers()
  }
}
