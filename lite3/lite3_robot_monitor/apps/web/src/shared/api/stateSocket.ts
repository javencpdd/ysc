import type { Snapshot } from './types'
import { socketUrl } from './http'
import { isSnapshot } from './validate'

export function stateSocket(
  onFrame: (item: Snapshot) => boolean,
  onLink: (state: 'up' | 'down' | 'waiting' | 'error') => void,
) {
  let ws: WebSocket | undefined
  let closed = false,
    attempt = 0,
    timer: number | undefined,
    watch: number | undefined
  function connect() {
    if (closed) return
    const conn = (ws = new WebSocket(socketUrl('state')))
    let last = performance.now()
    watch = window.setInterval(() => {
      if (conn !== ws) return
      if (performance.now() - last > 1400) onLink('down')
      if (performance.now() - last > 3500) conn.close()
    }, 500)
    conn.onmessage = (event) => {
      if (closed || conn !== ws) return
      let item
      try {
        item = JSON.parse(event.data)
      } catch {
        onLink('error')
        return
      }
      if (!isSnapshot(item)) {
        onLink('error')
        return
      }
      if (!onFrame(item)) return
      last = performance.now()
      attempt = 0
      onLink('up')
    }
    conn.onclose = (event) => {
      if (closed || conn !== ws) return
      clearInterval(watch)
      onLink('down')
      if (event.code === 4001) {
        window.dispatchEvent(new Event('session-expired'))
        return
      }
      if (attempt === 2)
        void fetch('/api/v2/auth/session', { cache: 'no-store' })
          .then((r) => {
            if (r.status === 401 && !closed) window.dispatchEvent(new Event('session-expired'))
          })
          .catch(() => {})
      timer = window.setTimeout(connect, Math.min(5000, 350 * 2 ** attempt++))
    }
  }
  connect()
  return () => {
    closed = true
    clearTimeout(timer)
    clearInterval(watch)
    ws?.close()
  }
}
