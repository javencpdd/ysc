import { ref } from 'vue'

const current = ref<{ text: string; kind: 'success' | 'error' } | null>(null)
let timer: number | undefined
export function notify(text: string, kind: 'success' | 'error' = 'success') {
  current.value = { text, kind }
  window.clearTimeout(timer)
  timer = window.setTimeout(
    () => {
      current.value = null
    },
    kind === 'error' ? 5200 : 3000,
  )
}
export function problem(e: unknown) {
  notify(e instanceof Error ? e.message : '未完成操作', 'error')
}
export function useToast() {
  return current
}
