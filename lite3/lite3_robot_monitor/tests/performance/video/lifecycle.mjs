import assert from 'node:assert/strict'
import { launch, log, idle, wait, stats, start, stop, diff } from './lab.mjs'
const iterations = Number(process.env.ITERATIONS ?? 1)
assert(Number.isInteger(iterations) && iterations >= 1 && iterations <= 50)
const { browser, openPage, api, errors } = await launch(process.argv.includes('--production'))
const opts = process.argv
const pages = []
try {
  const p = await openPage()
  pages.push(p)
  const c = await api('video/cameras')
  log('idle', { ...(await idle(api)), max: c.max_viewers, branches: c.max_branches })
  for (let i = 0; i < iterations; i++) {
    const first = await start(p)
    await wait(620)
    const v = await stats(p)
    assert(v && v.frames > 0 && v.active === 1)
    await stop(p)
    log('cycle', { i, first, frames: v.frames, ...(await idle(api)) })
  }
  if (opts.includes('--switch')) {
    await start(p)
    await wait(1150)
    await p.evaluate(() => {
      window.testOriginalConnection = [...window.__peers][0]
    })
    const starts = (await api('health')).services.video.metrics.source_starts
    for (const fps of [5, 10, 20, 30, 15]) {
      const begin = Date.now()
      await p.getByRole('button', { name: fps + ' FPS', exact: true }).click()
      await wait(580)
      await p.waitForFunction(
        (n) => document.querySelector('[data-phase=playing] .label')?.innerText.includes('· ' + n + ' FPS'),
        fps,
      )
      const change_ms = Date.now() - begin
      await wait(1700)
      const a = await stats(p)
      await wait(3400)
      const measured = diff(a, await stats(p))
      const actual = (await api('health')).services.video.metrics
      const branch = actual.branches['p' + fps]
      const same_peer = await p.evaluate(
        () => window.__peers.size === 1 && window.__peers.has(window.testOriginalConnection),
      )
      assert.equal(actual.inputs, 1)
      assert.equal(actual.peers, 1)
      assert(branch)
      log('switch', { change_ms, ...measured, same_peer, limit: fps, server: branch })
      assert(same_peer && measured.frames > 0 && measured.visible)
      assert.equal(measured.width, fps > 15 ? 1280 : 640)
      assert.equal(measured.height, fps > 15 ? 720 : 360)
      assert.equal(actual.source_starts, starts)
      assert(change_ms < 5300 && branch.peak10 <= fps * 10 + 1)
    }
    await stop(p)
    await p.evaluate(() => {
      delete window.testOriginalConnection
    })
    log('switch_stop', await idle(api))
  }
  if (opts.includes('--multi')) {
    for (let n = 1; n <= c.max_viewers; n++) {
      const page = n > 1 ? await openPage() : p
      if (n > 1) pages.push(page)
      const first = await start(page)
      await wait(1300)
      const metrics = (await api('health')).services.video.metrics
      log('join', { n, first, metrics })
      assert.equal(metrics.inputs, 1)
      assert.equal(metrics.peers, n)
      assert.equal(metrics.branches.p15.viewers, n)
    }
    const old = await Promise.all(pages.map(stats))
    await wait(3200)
    log('multi', { rates: await Promise.all(pages.map(async (q, i) => diff(old[i], await stats(q)))) })
    if (c.max_branches === 1) {
      await p.getByRole('button', { name: '10 FPS', exact: true }).click()
      await p.getByText(/已达到并发编码上限/).waitFor()
      assert((await stats(p)).playing)
      assert.equal((await api('video/cameras')).branches.join(','), 'p15')
      log('denied_change')
    } else if (c.max_viewers > 2) {
      const n = pages[1]
      await p.getByRole('button', { name: '10 FPS', exact: true }).click()
      await p.waitForFunction(() =>
        document.querySelector('[data-phase=playing] .label')?.innerText.includes('· 10 FPS'),
      )
      await n.getByRole('button', { name: '5 FPS', exact: true }).click()
      await n.getByText(/已达到并发编码上限/).waitFor()
      assert((await stats(n)).playing)
      assert.equal((await api('video/cameras')).branches.sort().join(','), 'p10,p15')
      for (const fps of [5, 15, 10, 5])
        await p.getByRole('button', { name: fps + ' FPS', exact: true }).click()
      await p.waitForFunction(() =>
        document.querySelector('[data-phase=playing] .label')?.innerText.includes('· 5 FPS'),
      )
      assert.equal((await api('video/cameras')).branches.sort().join(','), 'p15,p5')
      assert((await stats(n)).playing)
      log('burst_change')
    }
    const overflow = await openPage()
    await overflow.locator('[data-action=start-video]').click()
    await overflow.locator('[data-phase=error]').waitFor()
    log('overflow', { msg: await overflow.locator('[data-phase] p').innerText() })
    await overflow.close()
    for (const page of pages.slice(1)) {
      await stop(page)
      await page.close()
      assert((await stats(p))?.playing)
    }
    await stop(p)
    log('multi_stop', await idle(api))
  }
  if (opts.includes('--leave')) {
    await start(p)
    await p.getByRole('navigation').getByText('实时监控').click()
    await p.waitForSelector('[data-joint="LF0"]')
    log('leave', await idle(api))
    await p.getByRole('navigation').getByText('视频监控').click()
    await p.locator('[data-action=start-video]').waitFor()
    await start(p)
    await p.reload()
    await p.locator('[data-phase="off"]').waitFor()
    log('reload', await idle(api))
    await start(p)
    await p.evaluate(() => {
      Object.defineProperty(document, 'hidden', { configurable: true, value: true })
      document.dispatchEvent(new Event('visibilitychange'))
    })
    await p.locator('[data-phase=off]').waitFor({ timeout: 12500 })
    log('background', await idle(api))
    await p.evaluate(() => {
      delete document.hidden
      document.dispatchEvent(new Event('visibilitychange'))
    })
    await start(p)
    const silent = Date.now()
    // Drop renewals AND teardown notifications to exercise server-side expiry.
    await p.evaluate(() => {
      const original = window.fetch
      window.fetch = (url, options) =>
        String(url).includes('/video/sessions/') ? new Promise(() => {}) : original(url, options)
    })
    const expired = await idle(api, 15000)
    const elapsed = Date.now() - silent
    log('unannounced_loss', { ...expired, total_ms: elapsed })
    assert(elapsed > 5000 && elapsed <= 15000)
    await p.reload()
    await p.locator('[data-phase="off"]').waitFor()
    await start(p)
    const dismissed = Date.now()
    await p.close()
    log('close', { ...(await idle(api, 15000)), total_ms: Date.now() - dismissed })
  }
  assert.deepEqual(errors, [])
  log('PASS')
} finally {
  await browser.close()
}
