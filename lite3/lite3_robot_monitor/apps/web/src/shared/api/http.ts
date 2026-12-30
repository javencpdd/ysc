// Never reuse a tab identifier after a reload, even for a duplicated browser tab.
export const tab = Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) =>
  n.toString(16).padStart(2, '0'),
).join('')
export class RequestError extends Error {
  constructor(
    message: string,
    public status: number,
    public code: string,
  ) {
    super(message)
  }
}

export async function request<T>(
  path: string,
  method = 'GET',
  body?: unknown,
  options: { keepalive?: boolean; timeout?: number } = {},
): Promise<T> {
  const signal = new AbortController()
  const timer = setTimeout(() => signal.abort(), options.timeout ?? 6500)
  try {
    const response = await fetch('/api/v2' + path, {
      method,
      credentials: 'same-origin',
      cache: 'no-store',
      signal: signal.signal,
      keepalive: options.keepalive,
      headers: {
        'X-Lite3-Tab': tab,
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    const data = await response.json().catch(() => null)
    if (!response.ok || !data) {
      if (response.status === 401 && path !== '/auth/login')
        window.dispatchEvent(new Event('session-expired'))
      throw new RequestError(
        data?.error?.detail || '服务未返回有效结果',
        response.status,
        data?.error?.code || 'response',
      )
    }
    return data as T
  } catch (error) {
    if (error instanceof RequestError) throw error
    throw new RequestError(
      signal.signal.aborted ? '服务响应超时，请检查实际状态' : '连接未成功，请检查网络',
      0,
      'network',
    )
  } finally {
    clearTimeout(timer)
  }
}

export function socketUrl(path: string) {
  return (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws/v2/' + path
}
