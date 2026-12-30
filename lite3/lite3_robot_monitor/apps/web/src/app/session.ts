import { computed, shallowRef, ref } from 'vue'
import type { Live, User } from '@/shared/api/types'
import { request, RequestError } from '@/shared/api/http'

export const user = shallowRef<User | null>(null)
export const live = shallowRef<Live | null>(null)
export const loading = ref(true)
export const loginIssue = ref('')
export const canManage = computed(() => ['ops', 'admin'].includes(user.value?.role ?? ''))
export const canOperate = computed(() => ['operator', 'admin'].includes(user.value?.role ?? ''))
export const canStop = computed(() => canManage.value || canOperate.value)
export const roleName = computed(() =>
  user.value
    ? { admin: '管理员', ops: '运维人员', viewer: '观察者', operator: '操作人员' }[user.value.role]
    : '',
)
export async function bootstrap() {
  loading.value = true
  loginIssue.value = ''
  try {
    live.value = await request<Live>('/live')
    user.value = await request<User>('/auth/session')
  } catch (e) {
    if (!(e instanceof RequestError && e.status === 401)) loginIssue.value = (e as Error).message
  } finally {
    loading.value = false
  }
}
export async function login(name: string, password: string, guest = false) {
  loginIssue.value = ''
  try {
    user.value = guest
      ? await request<User>('/auth/guest', 'POST')
      : await request<User>('/auth/login', 'POST', { name, password })
  } catch (e) {
    loginIssue.value = (e as Error).message
  }
}
export async function logout() {
  try {
    await request('/auth/logout', 'POST')
  } catch {
    loginIssue.value = '退出未得到服务器确认，请关闭窗口并在网络恢复后检查会话。'
  } finally {
    user.value = null
  }
}
window.addEventListener('session-expired', () => {
  user.value = null
})
