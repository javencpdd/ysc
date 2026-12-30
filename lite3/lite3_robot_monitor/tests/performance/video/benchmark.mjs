// Hardware opt-in. The browser decodes to a video element; no images are stored.
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { launch, log, idle, wait, stats, start, stop, diff } from './lab.mjs'

const warm = Number(process.env.WARM ?? 30)
const seconds = Number(process.env.SECONDS_PER_TEST ?? 180)
const repeats = Number(process.env.REPEATS ?? 3)
const cases = (
  process.env.CASES ?? 'closed,idle,original,p15,p5,p10,p20,p30,idle2,two,mixed,idle4,four,mixed4,hd4'
).split(',')
const done = new Set()
if (process.env.RESUME_LOG) {
  for (const line of (await readFile(process.env.RESUME_LOG, 'utf8')).split('\n')) {
    if (!line.startsWith('{')) continue
    const row = JSON.parse(line)
    if (row.event === 'accepted' && row.seconds === seconds && row.warm === warm)
      done.add(row.name + '/' + row.i)
  }
}
const profiles = {
  closed: [],
  idle: [],
  original: [],
  p5: [5],
  p10: [10],
  p15: [15],
  p20: [20],
  p30: [30],
  idle2: [],
  two: [15, 15],
  idle4: [],
  four: [15, 15, 15, 15],
  mixed: [15, 10],
  mixed4: [5, 15, 5, 15],
  hd4: [30, 30, 30, 30],
}
assert(warm >= 2 && warm <= 90 && seconds >= 5 && seconds <= 300 && repeats >= 1 && repeats <= 4)
assert(cases.every((name) => Object.hasOwn(profiles, name)))

assert([warm, seconds, repeats].every(Number.isInteger))
assert.equal(new Set(cases).size, cases.length)
const { browser, openPage, api, errors } = await launch(process.argv.includes('--production'))

async function sample(name, tabs, count) {
  const shots = await Promise.all(tabs.map(stats))
  const { services, gateway, source } = await api('diagnostics')
  const video = services.video.metrics
  const fps = profiles[name]
  assert(video && services.video.state !== 'error', 'video heartbeat')
  assert.equal(video.inputs, fps.length ? 1 : 0)
  assert.equal(video.peers, fps.length)
  assert.equal(video.viewers, fps.length)
  assert.equal(Object.keys(video.branches).length, new Set(fps).size)
  assert.equal(gateway.viewers, count)
  for (const limit of fps) {
    const branch = video.branches['p' + limit]
    assert.equal(branch.viewers, fps.filter((n) => n === limit).length)
    assert(branch.age_ms != null && branch.age_ms < 1800)
  }
  assert(
    shots.every((value) => value?.playing && value.active === 1 && value.visible),
    'viewer interrupted',
  )
  return { gateway, video, shots, source: source.active }
}

async function run(page, name, i) {
  const fps = profiles[name]
  const count = Math.max(1, fps.length, { idle2: 2, idle4: 4 }[name] ?? 1)
  const pages = [page],
    tabs = [],
    first = []
  log('prepare', { name, i, count, warm, seconds })
  try {
    if (name === 'closed') {
      await page.getByRole('navigation').getByText('实时监控').click()
      await page.waitForSelector('[data-joint="LF0"]')
    }
    for (let n = 1; n < count; n++) pages.push(await openPage())
    await idle(api)
    if (name === 'original') {
      const before = Date.now()
      const direct = await openPage(true)
      tabs.push(direct)
      await direct.waitForFunction(() => document.querySelector('video')?.readyState >= 2, null, {
        timeout: 12000,
      })
      first.push(Date.now() - before)
    }
    for (let n = 0; n < fps.length; n++) {
      first.push(await start(pages[n], fps[n]))
      tabs.push(pages[n])
    }
    log('warm', { name, i, first })
    await wait(warm * 1000)
    const a = await sample(name, tabs, count)
    const ts = Date.now()
    log('begin', { name, i, ...a })
    const step = seconds >= 60 ? 10 : 5
    let b = a
    for (let t = step; t < seconds + step; t += step) {
      const elapsed = Math.min(seconds, t)
      await wait(Math.max(1, ts + elapsed * 1000 - Date.now()))
      const current = await sample(name, tabs, count)
      assert.equal(current.video.source_starts, a.video.source_starts, 'RTSP restarted')
      assert.equal(current.source, a.source, 'telemetry source changed')
      const rates = current.shots.map((shot, k) => diff(b.shots[k], shot))
      log('point', { name, i, elapsed, rates, gateway: current.gateway, video: current.video })
      assert(rates.every((r) => r.frames > 0))
      b = current
      if (t >= seconds) break
    }
    const dt = (Date.now() - ts) / 1000
    const expected = Object.fromEntries(fps.map((n) => ['p' + n, 10 * n + 1]))
    const violated = Object.entries(b.video.branches)
      .filter(([key, v]) => v.peak10 > expected[key])
      .map(([key]) => key)
    const avg = b.shots.map((shot, k) => diff(a.shots[k], shot))
    log('end', {
      name,
      i,
      ts,
      dt,
      count,
      first,
      avg,
      violated,
      source: b.source,
      refresh: (b.gateway.frames - a.gateway.frames) / count / dt,
      errors: b.gateway.read_errors - a.gateway.read_errors,
      timeouts: b.gateway.write_timeouts - a.gateway.write_timeouts,
      overwrites: b.gateway.replaced - a.gateway.replaced,
      gateway: b.gateway,
      video: b.video,
    })
    assert.equal(b.gateway.read_errors, a.gateway.read_errors)
    assert(b.gateway.p95_age_ms != null && b.gateway.p95_age_ms < 250)
    assert.equal(b.gateway.write_timeouts, a.gateway.write_timeouts)
    assert.deepEqual(violated, [])
    assert.equal(errors.length, 0, errors.join(' | ').slice(0, 140))
  } finally {
    if (name === 'original') await Promise.all(tabs.map((q) => q.close()))
    else await Promise.all(tabs.map((q) => stop(q).catch(() => {})))
    for (const q of pages.slice(1)) await q.close()
    if (name === 'closed') {
      await page.getByRole('navigation').getByText('视频监控').click()
      await page.locator('[data-phase=off]').waitFor()
    }
    log('stopped', { name, i, ...(await idle(api)) })
  }
  log('accepted', { name, i, seconds, warm })
}

try {
  const page = await openPage()
  const cap = await api('video/cameras')
  log('settings', { cases, warm, seconds, repeats, cap, live: await api('live') })
  for (let i = 0; i < repeats; i++) {
    for (const name of cases) if (!done.has(name + '/' + i)) await run(page, name, i)
  }
  log('complete')
} finally {
  await browser.close()
}
