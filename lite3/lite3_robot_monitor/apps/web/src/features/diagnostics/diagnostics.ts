import { onMounted, onUnmounted, ref, shallowRef } from 'vue'
import type { Diagnostics } from '@/shared/api/types'
import { request } from '@/shared/api/http'

export type Report = Diagnostics
export function useReport() {
  const report = shallowRef<Report | null>(null)
  const issue = ref('')
  let busy = false,
    timer: number | undefined
  async function load() {
    if (busy) return
    busy = true
    try {
      report.value = await request<Report>('/diagnostics')
      issue.value = ''
    } catch (e) {
      issue.value = (e as Error).message
      report.value = null
    } finally {
      busy = false
    }
  }
  onMounted(() => {
    void load()
    timer = window.setInterval(load, 2000)
  })
  onUnmounted(() => clearInterval(timer))
  return { report, issue, load }
}
