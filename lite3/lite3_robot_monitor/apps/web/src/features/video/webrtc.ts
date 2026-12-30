import { socketUrl, tab } from '@/shared/api/http'
import type { View } from '@/shared/api/types'

export type ReceiverStats = {
  fps: number
  bps: number
  dropped: number
  lost: number
  width: number
  height: number
  age: number
}

// One peer per viewing session, retained across frame-rate changes. ICE stays on the robot LAN.
export class Receiver {
  private pc = new RTCPeerConnection({ iceServers: [], bundlePolicy: 'max-bundle' })
  private ws?: WebSocket
  private timer?: number
  private closed = false
  private first = false
  private last = performance.now()
  private previous?: { at: number; bytes: number; frames: number }
  constructor(
    private video: HTMLVideoElement,
    private report: (s: ReceiverStats) => void,
    private fail: (msg: string) => void,
  ) {}

  start(view: View, onFrame: () => void) {
    const ws = (this.ws = new WebSocket(socketUrl('video/' + encodeURIComponent(view.sid) + '/signal')))
    let acknowledged = false
    let candidates: string[] = []
    this.pc.ontrack = (event) => {
      if (this.closed) {
        event.track.stop()
        return
      }
      this.video.srcObject = new MediaStream([event.track])
      this.video.onplaying = () => {
        if (!this.first && !this.closed) {
          this.last = performance.now()
          this.first = true
          onFrame()
        }
      }
      void this.video.play().catch(() => {
        if (!this.closed) this.fail('浏览器拒绝播放，请重新开启')
      })
    }
    this.pc.onconnectionstatechange = () => {
      if (this.pc.connectionState === 'failed' && !this.closed) this.fail('媒体连接中断')
    }
    ws.onopen = () => ws.send(JSON.stringify({ type: 'start', tab, revision: view.revision }))
    ws.onmessage = async (e) => {
      try {
        const msg = JSON.parse(e.data)
        if (msg.type === 'error') {
          this.fail(msg.detail)
          return
        }
        if (msg.type === 'ready') {
          acknowledged = true
          for (const candidate of candidates) await this.pc.addIceCandidate({ candidate, sdpMLineIndex: 0 })
          return
        }
        if (msg.type !== 'offer') throw Error('信令格式错误')
        // The Jetson must install the DTLS answer before the browser starts ICE checks.
        if (msg.ice_server)
          this.pc.setConfiguration({ iceServers: [{ urls: msg.ice_server }], bundlePolicy: 'max-bundle' })
        const lines = (msg.sdp as string).split('\r\n')
        candidates = lines.filter((line) => line.startsWith('a=candidate:')).map((line) => line.slice(2))
        const sdp = lines
          .filter((line) => !line.startsWith('a=candidate:') && line !== 'a=end-of-candidates')
          .join('\r\n')
        await this.pc.setRemoteDescription({ type: 'offer', sdp })
        await this.pc.setLocalDescription(await this.pc.createAnswer())
        await this.gather()
        if (this.closed) return
        ws.send(
          JSON.stringify({ type: 'answer', revision: view.revision, sdp: this.pc.localDescription?.sdp }),
        )
      } catch {
        if (!this.closed) this.fail('浏览器与视频服务协商失败')
      }
    }
    ws.onclose = () => {
      if (!acknowledged && !this.closed) this.fail('视频信令连接未完成')
    }
    this.timer = window.setInterval(() => void this.sample(), 600)
  }
  private async gather() {
    if (this.pc.iceGatheringState === 'complete') return
    await new Promise<void>((resolve) => {
      const done = () => {
        clearTimeout(id)
        this.pc.onicegatheringstatechange = null
        resolve()
      }
      const id = setTimeout(done, 800)
      this.pc.onicegatheringstatechange = () => {
        if (this.pc.iceGatheringState === 'complete') done()
      }
    })
  }
  private async sample() {
    try {
      const stats = await this.pc.getStats()
      if (this.closed) return
      const now = performance.now()
      stats.forEach((v) => {
        if (v.type !== 'inbound-rtp' || v.kind !== 'video') return
        const frames = Number(v.framesDecoded || 0),
          bytes = Number(v.bytesReceived || 0)
        if (frames > (this.previous?.frames || 0)) this.last = now
        const old = this.previous
        this.previous = { at: now, bytes, frames }
        if (!old) return
        const dt = (now - old.at) / 1000
        if (dt <= 0) return
        this.report({
          fps: v.framesPerSecond ?? (frames - old.frames) / dt,
          bps: (8 * (bytes - old.bytes)) / dt,
          width: v.frameWidth ?? 0,
          height: v.frameHeight ?? 0,
          dropped: v.framesDropped || 0,
          lost: v.packetsLost || 0,
          age: now - this.last,
        })
      })
      if (now - this.last > (this.first ? 2800 : 5000))
        this.fail(this.first ? '画面已中断' : '5 秒内未收到首帧')
    } catch {
      if (!this.closed) this.fail('无法读取视频状态')
    }
  }
  close() {
    this.closed = true
    clearInterval(this.timer)
    this.video.onplaying = null
    this.ws?.close()
    this.pc.getReceivers().forEach((r) => r.track?.stop())
    this.pc.close()
    this.video.pause()
    this.video.srcObject = null
  }
}
