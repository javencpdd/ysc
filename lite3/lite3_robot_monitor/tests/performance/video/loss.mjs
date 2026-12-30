// Apply packet loss to one test browser, never to any interface on the robot.
import assert from 'node:assert/strict'
import { launch, log, wait, stats, start, stop, idle, diff } from './lab.mjs'

const production = process.argv.includes('--production')
const fast = await launch(production)
// Attach the global throttling rule before this browser creates the ICE socket.
// Removing the rule completely restores the test browser's normal network.
function loss(percent) {
  return session.send('Network.emulateNetworkConditionsByRule', {
    offline: false,
    matchedNetworkConditions:
      percent === null
        ? []
        : [
            {
              urlPattern: '',
              latency: 12,
              downloadThroughput: 800000,
              uploadThroughput: 800000,
              packetLoss: percent,
            },
          ],
  })
}
let affected, session, a, b
try {
  a = await fast.openPage()
  await idle(fast.api)
  assert((await fast.api('video/cameras')).max_viewers >= 2)
  affected = await launch(production)
  b = await affected.openPage()
  session = await affected.context.newCDPSession(b)
  await session.send('Network.enable')
  await loss(0)
  await start(a)
  await start(b)
  await wait(2500)
  const before = (await fast.api('health')).services.video.metrics
  assert.equal(before.peers, 2)
  assert.equal(before.inputs, 1)
  assert.equal(before.branches.p15.viewers, 2)
  const baseline = await Promise.all([stats(a), stats(b)])
  await loss(1)
  const rounds = []
  let previous = baseline
  for (let i = 0; i < 4; i++) {
    await wait(5000)
    const current = await Promise.all([stats(a), stats(b)])
    const good = diff(previous[0], current[0])
    const bad =
      current[1] && previous[1]
        ? {
            frames: current[1].frames - previous[1].frames,
            lost: current[1].lost - previous[1].lost,
            packets: current[1].packets - previous[1].packets,
          }
        : null
    rounds.push({ good, bad })
    log('loss_window', { i, good, bad })
    assert(good.fps >= 13.5 && good.lost <= 2, '正常窗口受影响')
    const diag = await fast.api('diagnostics')
    assert.equal(diag.services.video.metrics.source_starts, before.source_starts)
    assert.equal(diag.services.video.metrics.inputs, 1)
    assert.equal(diag.source.active, 'ros2')
    assert(diag.gateway.p95_age_ms <= 250)
    previous = current
  }
  await loss(0)
  const lost = rounds.reduce((n, v) => n + Math.max(0, v.bad?.lost ?? 0), 0)
  assert(lost > 0, '浏览器未产生可测的 WebRTC 丢包，不能据此确认弱网隔离')
  await wait(4000)
  const normal = await stats(a)
  const recovered = await stats(b)
  assert(normal.playing && recovered.playing)
  await wait(3000)
  const playback = diff(recovered, await stats(b))
  assert(playback.fps >= 12, '网络恢复后预览未恢复')
  log('loss_recovery', { lost, playback })
  const uninterrupted = await stats(a)
  await loss(100)
  await b.locator('[data-phase=retry], [data-phase=error]').waitFor({ timeout: 9000 })
  const phase = await b.locator('[data-phase]').getAttribute('data-phase')
  await stop(b)
  await loss(null)
  const ms = await start(b)
  await wait(2500)
  const good = diff(uninterrupted, await stats(a))
  const resumed = await stats(b)
  assert(good.fps >= 13.5 && good.lost <= 2)
  assert(resumed?.playing && resumed.frames > 0)
  const metrics = (await fast.api('health')).services.video.metrics
  assert.equal(metrics.source_starts, before.source_starts)
  assert.equal(metrics.peers, 2)
  log('interruption_reopen', { phase, ms, good, received: resumed.frames })
  await stop(b)
  await wait(1000)
  assert((await stats(a)).playing)
  await stop(a)
  log('released', await idle(fast.api))
  assert.deepEqual([...fast.errors, ...affected.errors], [])
  log('PASS')
} finally {
  if (session) await loss(null).catch(() => {})
  for (const page of [b, a]) {
    if (page && !page.isClosed() && (await page.locator('[data-action=stop-video]').count()))
      await stop(page).catch(() => {})
  }
  await affected?.browser.close()
  await fast.browser.close()
}
