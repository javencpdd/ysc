import { onMounted, onUnmounted, ref, shallowRef } from 'vue'
import { request } from '@/shared/api/http'
import type { Sources, Mode, Health } from '@/shared/api/types'
import { notify, problem } from '@/shared/ui/useToast'
import { sourceName } from '@/shared/ui/format'
import { canManage } from '@/app/session'
export function useSources() {
  const choice = shallowRef<Sources | null>(null)
  const health = shallowRef<Health | null>(null)
  const busy = ref(false)
  const issue = ref('')
  let timer: number | undefined,
    serial = 0
  async function refresh() {
    if (busy.value) return
    const id = ++serial
    try {
      const [s, h] = await Promise.all([request<Sources>('/sources'), request<Health>('/health')])
      if (serial === id) {
        choice.value = s
        health.value = h
        issue.value = ''
      }
    } catch (e) {
      if (serial === id) issue.value = (e as Error).message
    }
  }
  async function select(preferred: Mode) {
    if (!choice.value || !canManage.value || busy.value || choice.value.preferred === preferred) return
    busy.value = true
    serial++
    try {
      choice.value = await request<Sources>('/sources/preference', 'PUT', {
        preferred,
        revision: choice.value.revision,
      })
      notify('已选择 ' + sourceName(preferred) + (preferred === 'sniff' ? '，保持手动旁路' : ''))
    } catch (e) {
      problem(e)
    } finally {
      busy.value = false
      void refresh()
    }
  }
  onMounted(() => {
    void refresh()
    timer = window.setInterval(refresh, 1600)
  })
  onUnmounted(() => {
    clearInterval(timer)
    serial++
  })
  return { choice, health, busy, issue, select }
}
