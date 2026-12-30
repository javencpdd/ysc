// Deliberately opt into one of the two known robot endpoints. No media is stored.
import assert from 'node:assert/strict'
import { device } from './device.mjs'
const production = process.argv.includes('--production')
if (production === process.argv.includes('--isolated')) throw Error('Select --isolated or --production')
const { base, browser, credentials } = await device(production)
const ctx = await browser.newContext({ viewport: { width: 1350, height: 890 } })
const page = await ctx.newPage()
page.setDefaultTimeout(12000)
const errors = []
if (process.env.TRACE_VIDEO) {
  page.on('console', (msg) => {
    if (msg.text().startsWith('media/')) console.log(msg.text())
  })
  await page.addInitScript(() => {
    const Original = window.RTCPeerConnection
    window.RTCPeerConnection = class extends Original {
      constructor(...args) {
        super(...args)
        const start = performance.now()
        const log = (detail) => console.log('media/' + Math.round(performance.now() - start) + ' ' + detail)
        for (const prop of [
          'connectionState',
          'iceConnectionState',
          'iceGatheringState',
          'signalingState',
        ]) {
          this.addEventListener(prop.toLowerCase() + 'change', () => log(prop + ' ' + this[prop]))
        }
        this.addEventListener('track', (e) => log('track ' + e.track.kind))
        const timer = setInterval(async () => {
          if (this.connectionState === 'closed') {
            clearInterval(timer)
            return
          }
          const st = await this.getStats()
          log(
            'pc ' +
              [
                this.iceConnectionState,
                this.connectionState,
                this.getTransceivers()[0]?.currentDirection,
                this.remoteDescription?.sdp?.includes('a=candidate:'),
              ].join(' '),
          )
          st.forEach((v) => {
            if (v.type === 'inbound-rtp')
              log(
                'inbound ' +
                  [
                    v.packetsReceived,
                    v.bytesReceived,
                    v.framesDecoded,
                    v.framesReceived,
                    v.keyFramesDecoded,
                  ].join(' '),
              )
            if (v.type.endsWith('-candidate'))
              log('candidate ' + [v.type, v.protocol, v.candidateType].join(' '))
            if (v.type === 'candidate-pair')
              log('pair ' + [v.state, v.requestsSent, v.responsesReceived, v.bytesReceived].join(' '))
          })
        }, 700)
      }
    }
  })
}

page.on('pageerror', (e) => errors.push(e.message))
page.on('websocket', (ws) => {
  if (!ws.url().endsWith('/signal')) return
  ws.on('framereceived', (ev) => {
    const msg = JSON.parse(String(ev.payload))
    console.log('signal', msg.type, msg.detail || '', msg.sdp?.length ?? 0)
  })
})
async function camera() {
  return page.evaluate(() =>
    fetch('/api/v2/video/cameras', { headers: { 'X-Lite3-Tab': 'browser-probe' } }).then((r) => r.json()),
  )
}
try {
  await page.goto(base + '/video')
  await page.locator('#password').fill(await credentials('ops'))
  await page.getByRole('button', { name: '进入监控台' }).click()
  await page.locator('[data-phase=off]').waitFor()
  const caps = await camera()
  console.log('camera', caps.enabled, caps.detail, caps.viewers, caps.branches)
  assert(caps.enabled)
  assert.equal(caps.viewers, 0)
  const profile = Number(process.env.FPS || 15)
  if (profile !== 15) await page.getByRole('button', { name: profile + ' FPS' }).click()
  const t = Date.now()
  await page.locator('[data-action=start-video]').click()
  await page.waitForSelector('[data-phase=playing],[data-phase=error],[data-phase=retry]')
  const phase = await page.locator('[data-phase]').getAttribute('data-phase')
  console.log('result', phase, Date.now() - t, 'ms')
  if (phase !== 'playing') throw Error(await page.locator('[data-phase] p').innerText())
  await page.waitForTimeout(Number(process.env.HOLD_MS || 6000))
  console.log(await page.locator('.stats').innerText())
  console.log(
    'frames',
    await page.locator('video').evaluate((v) => v.getVideoPlaybackQuality().totalVideoFrames),
  )
  await page.locator('[data-action=stop-video]').click()
  await page.waitForTimeout(1400)
  assert.equal((await camera()).viewers, 0)
  assert.equal(await page.locator('video').evaluate((v) => v.srcObject === null), true)
  console.log('closed without errors', JSON.stringify(errors))
  assert.deepEqual(errors, [])
} finally {
  if (await page.locator('[data-action=stop-video]').count())
    await page
      .locator('[data-action=stop-video]')
      .click()
      .catch(() => {})
  await page.waitForTimeout(500)
  await browser.close()
}
