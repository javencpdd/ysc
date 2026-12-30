import assert from 'node:assert/strict'
import { device } from '../../browser/device.mjs'

export const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
export function log(event, info = {}) {
  console.log(JSON.stringify({ event, at: Date.now(), ...info }))
}
export async function launch(production) {
  if (production === process.argv.includes('--isolated'))
    throw Error('Select --production or --isolated explicitly')
  const { base, browser, credentials, probe } = await device(production)
  const context = await browser.newContext({ viewport: { width: 1270, height: 820 } })
  const { api } = await probe(context).catch(async (error) => {
    await browser.close()
    throw error
  })
  const errors = []
  await context.addInitScript(() => {
    const Original = window.RTCPeerConnection
    window.__peers = new Set()
    window.RTCPeerConnection = class extends Original {
      constructor(...args) {
        super(...args)
        window.__peers.add(this)
      }
      close() {
        window.__peers.delete(this)
        super.close()
      }
    }
  })
  let loggedIn = false
  async function openPage(direct = false) {
    const page = await context.newPage()
    page.on('pageerror', (e) => errors.push(e.message))
    page.setDefaultTimeout(10000)
    if (direct) {
      await page.goto('http://192.168.1.120:8889/test/')
      return page
    }
    await page.goto(base + '/video')
    if (!loggedIn) {
      await page.locator('#password').fill(await credentials('ops'))
      await page.getByRole('button', { name: '进入监控台' }).click()
      loggedIn = true
    }
    await page.locator('[data-phase="off"]').waitFor()
    await page.getByRole('button', { name: '15 FPS' }).waitFor()
    return page
  }
  return { base, browser, context, api, openPage, errors }
}

export async function stats(page) {
  return page.evaluate(async () => {
    const pc = [...window.__peers].find((item) => item.connectionState === 'connected')
    const video = document.querySelector('video')
    if (!pc || !video) return null
    const all = await pc.getStats()
    const v = [...all.values()].find((s) => s.type === 'inbound-rtp' && s.kind === 'video')
    return (
      v && {
        at: performance.now(),
        frames: v.framesDecoded || 0,
        received: v.framesReceived || 0,
        bytes: v.bytesReceived || 0,
        packets: v.packetsReceived,
        lost: v.packetsLost,
        dropped: v.framesDropped || 0,
        width: v.frameWidth,
        height: v.frameHeight,
        visible: !document.hidden,
        playing: !video.paused && video.readyState >= 2,
        active: window.__peers.size,
      }
    )
  })
}
export async function start(page, fps = 15) {
  const click = page.locator('[data-action=start-video]')
  const item = page.getByRole('button', { name: fps + ' FPS', exact: true })
  if ((await item.getAttribute('aria-pressed')) !== 'true') await item.click()
  const begin = Date.now()
  await click.click()
  await page.waitForSelector('[data-phase="playing"],[data-phase="error"],[data-phase="retry"]')
  const phase = await page.locator('[data-phase]').getAttribute('data-phase')
  if (phase !== 'playing') throw Error(await page.locator('[data-phase] p').innerText())
  return Date.now() - begin
}
export async function stop(page) {
  const button = page.locator('[data-action=stop-video]')
  if (await button.count()) await button.click()
  await page.locator('[data-phase="off"],[data-phase="error"]').waitFor()
  assert(
    await page.evaluate(
      () => document.querySelector('video').srcObject === null && window.__peers.size === 0,
    ),
  )
}
export async function idle(api, ms = 3000) {
  const start = Date.now()
  let h
  do {
    h = (await api('health')).services.video
    if (
      h?.metrics?.inputs === 0 &&
      h.metrics.peers === 0 &&
      h.metrics.viewers === 0 &&
      !h.metrics.workers &&
      Object.keys(h.metrics.branches).length === 0 &&
      (await api('video/cameras')).viewers === 0
    )
      return { after_ms: Date.now() - start, release_ms: h.metrics.last_release_ms }
    await wait(130)
  } while (Date.now() - start < ms)
  throw Error('media remained active ' + JSON.stringify(h))
}
export function diff(a, b) {
  assert(a && b && a.playing && b.playing)
  const seconds = (b.at - a.at) / 1000
  const fps = (b.frames - a.frames) / seconds
  return {
    seconds: +seconds.toFixed(3),
    fps: +fps.toFixed(2),
    mbps: +(((b.bytes - a.bytes) * 8) / seconds / 1e6).toFixed(3),
    frames: b.frames - a.frames,
    dropped: b.dropped - a.dropped,
    lost: b.lost - a.lost,
    width: b.width,
    height: b.height,
    visible: b.visible,
  }
}
