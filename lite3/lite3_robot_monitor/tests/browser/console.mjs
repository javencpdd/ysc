import { createRequire } from 'node:module'
import { mkdir } from 'node:fs/promises'
import assert from 'node:assert/strict'
const require = createRequire(new URL('../../apps/web/package.json', import.meta.url))
const { chromium } = require('playwright-core')
const base = 'http://127.0.0.1:' + Number(process.env.LAB_PORT ?? 18771)
const folder = 'out/reports/browser'
await mkdir(folder, { recursive: true })
const browser = await chromium.launch({
  executablePath: process.env.CHROME_BIN || '/usr/bin/google-chrome',
  headless: true,
  args: ['--disable-dev-shm-usage'],
})
const errors = []
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
async function connect(role, width = 1440, height = 960, slow = false) {
  const context = await browser.newContext({
    viewport: { width, height },
    locale: 'zh-CN',
    ...(slow ? { userAgent: 'lite3-lab-slow' } : {}),
  })
  const page = await context.newPage()
  page.on('pageerror', (e) => errors.push(e.message))
  page.setDefaultTimeout(7500)
  await page.addInitScript(() => {
    const init = window.WebSocket
    window.telemetry = []
    window.WebSocket = class extends init {
      constructor(...args) {
        super(...args)
        if (this.url.endsWith('/state'))
          this.addEventListener('message', (e) => {
            const snapshot = JSON.parse(e.data)
            window.telemetry.push([snapshot.seq, snapshot.source_epoch, snapshot.source?.active])
          })
      }
    }
  })
  await page.goto(base + '/monitor')
  await page.locator('#account').fill(role)
  await page.locator('#password').fill('simulation-only')
  await page.getByRole('button', { name: '进入监控台' }).click()
  await page.waitForSelector('[data-joint="LF0"]')
  await page.waitForFunction(() => document.body.innerText.includes('接收中'))
  return page
}
async function check(p, name) {
  await p.evaluate(() => document.fonts.ready)
  await sleep(240)
  const box = await p.evaluate(() => ({
    page: document.documentElement.scrollWidth,
    window: innerWidth,
  }))
  assert(box.page <= box.window + 1, name + ' overflow ' + JSON.stringify(box))
  await p.screenshot({ path: folder + '/' + name + '.png', fullPage: true })
}
try {
  const info = await (await fetch(base + '/api/v2/live')).json()
  assert.equal(info.build, 'dev', 'Only use the loopback simulator')
  const page = await connect('ops')
  await check(page, 'desktop')
  await page.getByRole('navigation').getByText('操作台').click()
  const mode = (v) => page.locator('[data-mode="' + v + '"]')
  await mode('sniff').click()
  await page.getByText('力控状态', { exact: true }).waitFor()
  await page.waitForFunction(
    () => document.querySelector('[data-mode=sniff]').getAttribute('aria-pressed') === 'true',
  )
  await check(page, 'console-sniff')
  await mode('ros2').click()
  const toggle = (v) => page.getByRole('switch', { name: v + ' 状态发布器' })
  if ((await toggle('ROS2').getAttribute('aria-checked')) !== 'true') await toggle('ROS2').click()
  await page.getByText('通用越障', { exact: true }).waitFor()
  await check(page, 'console-ros2')
  const panel = page.locator('[data-panel=clock]')
  const sync = panel.getByRole('button', { name: '同步电脑时间' })
  await panel.getByText('该设备未安装对时组件').waitFor()
  assert(await sync.isDisabled())
  let applied = null
  let writes = 0
  await page.route('**/api/v2/clock**', async (route) => {
    const req = route.request()
    if (req.method() === 'POST') {
      assert.equal(new URL(req.url()).pathname, '/api/v2/clock/sync')
      const { epoch_ms, confirmed, ticket } = req.postDataJSON()
      assert.equal(confirmed, true)
      assert.equal(ticket, 'a'.repeat(32))
      assert(Math.abs(epoch_ms - Date.now()) < 2000)
      writes++
      applied = epoch_ms
      return route.fulfill({
        json: { applied_ms: applied, rtc_written: true },
      })
    }
    const t = Date.now() + (applied ? 0 : 8100)
    return route.fulfill({
      json: {
        monitor_ms: t,
        master_ms: t,
        master_ip: '192.168.1.120',
        source: '192.168.1.120',
        last_ntp_ms: t - 5000,
        last_manual_ms: applied,
        rtc_written: applied ? true : null,
        paired: true,
        synchronized: true,
        ticket: 'a'.repeat(32),
        detail: '局域网已同步',
      },
    })
  })
  await panel.getByRole('button', { name: '刷新对时状态' }).click()
  await sync.click()
  await check(page, 'clock-confirm')
  await panel.getByRole('button', { name: '取消' }).click()
  assert.equal(writes, 0)
  await sync.click()
  await panel.getByRole('button', { name: '确认校时' }).click()
  await panel.getByText('120 与 103 已跟随本机时间。').waitFor()
  assert.equal(writes, 1)
  await check(page, 'clock-synced')
  await page.unroute('**/api/v2/clock**')
  await page.getByRole('navigation').getByText('诊断').click()
  await page.getByText('输入话题与报文', { exact: true }).waitFor()
  await check(page, 'diagnostics')
  let creates = 0
  page.on('request', (r) => {
    if (r.method() === 'POST' && r.url().includes('/video/sessions')) creates++
  })
  await page.getByRole('navigation').getByText('视频监控').click()
  await page.getByText('视频已关闭', { exact: true }).waitFor()
  await page.waitForSelector('[aria-label="15 FPS"][aria-pressed=true]')
  assert(await page.locator('[data-action=start-video]').isDisabled())
  await page.reload()
  await page.waitForSelector('[data-phase=off]')
  assert.equal(new URL(page.url()).pathname, '/video')
  await check(page, 'video')
  assert.equal(creates, 0)
  for (const width of [1024, 390, 340]) {
    await page.setViewportSize({ width, height: 850 })
    for (const [label, view] of [
      ['实时监控', 'monitor'],
      ['操作台', 'console'],
      ['诊断', 'diagnostics'],
      ['视频监控', 'video'],
    ]) {
      await page.getByRole('navigation').getByText(label).click()
      await page.getByRole('heading', { level: 1 }).waitFor()
      await check(page, view + '-' + width)
    }
  }
  console.log('PASS desktop + tablet + mobile, manual sniff + ROS2 publishing + no implicit video')
  const viewer = await connect('viewer')
  await viewer.getByRole('navigation').getByText('操作台').click()
  await viewer.waitForSelector('[data-mode="auto"]')
  assert(await viewer.locator('[data-mode=sniff]').isDisabled())
  assert(await viewer.getByRole('switch').first().isDisabled())
  assert.equal(await viewer.getByRole('navigation').getByText('诊断').count(), 0)
  const controller = await connect('operator')
  controller.on('dialog', (dialog) => dialog.accept())
  await controller.getByRole('navigation').getByText('操作台').click()
  await controller.getByRole('button', { name: '申请控制权' }).click()
  await controller.getByRole('button', { name: '启动零速保持' }).click()
  await controller.getByText('按住发送', { exact: false }).waitFor()
  const other = await controller.context().newPage()
  await other.goto(base + '/console')
  await other.waitForSelector('[data-mode=sniff]')
  assert(await other.getByRole('button', { name: '申请控制权' }).isDisabled())
  await other.close()
  await viewer.close()
  await controller.bringToFront()
  await controller.getByRole('navigation').getByText('视频监控').click()
  await controller.getByText('视频已关闭', { exact: true }).waitFor()
  await sleep(200)
  const s = await controller.evaluate(() =>
    fetch('/api/v2/control/status', {
      headers: { 'X-Lite3-Tab': 'test-status' },
    }).then((r) => r.json()),
  )
  assert.equal(s.held, false)
  assert.equal(s.armed, false)
  assert.deepEqual(s.velocity, [0, 0, 0])
  await page.getByRole('navigation').getByText('操作台').click()
  if ((await toggle('ROS2').getAttribute('aria-checked')) === 'true') await toggle('ROS2').click()
  await page
    .getByText(/ROS2 状态发布器已关闭/)
    .first()
    .waitFor()
  assert.equal(await page.getByText('通用越障', { exact: true }).count(), 0)
  const slow = await connect('viewer', 768, 820, true)
  const observer = await connect('viewer')
  const clients = [page, controller, observer, slow]
  const read = () => Promise.all(clients.map((p) => p.evaluate(() => window.telemetry.length)))
  const before = await read()
  await mode('sniff').click()
  await page.waitForFunction(() => window.telemetry.at(-1)?.[2] === 'sniff')
  for (const name of ['实时监控', '视频监控', '操作台', '实时监控']) {
    await observer.getByRole('navigation').getByText(name).click()
    await sleep(650)
  }
  const rates = (await read()).map((n, i) => n - before[i])
  const last = await Promise.all(clients.map((p) => p.evaluate(() => window.telemetry.at(-1))))
  assert(last.every(([, epoch, source]) => source === 'sniff' && epoch === last[0][1]))
  assert(rates[3] >= 3 && Math.min(...rates.slice(0, 3)) > rates[3] * 2.5, JSON.stringify(rates))
  const diag = await page.evaluate(() =>
    fetch('/api/v2/diagnostics', {
      headers: { 'X-Lite3-Tab': 'ops-browser' },
    }).then((r) => r.json()),
  )
  assert.equal(diag.gateway.viewers, 4)
  assert.equal(diag.gateway.queues.filter((q) => q.replaced > 3).length, 1)
  assert(diag.gateway.queues.every((q) => q.depth <= 1))
  await mode('ros2').click()
  await page.waitForFunction(() => window.telemetry.at(-1)?.[2] === 'ros2')
  const twin = await page.context().newPage()
  await twin.goto(base + '/diagnostics')
  await twin.getByText('输入话题与报文', { exact: true }).waitFor()
  await page.getByRole('button', { name: '退出登录' }).click()
  await Promise.all([page, twin].map((p) => p.waitForSelector('#account')))
  assert.equal(creates, 0)
  console.log(
    'PASS W01 fast/slow frames',
    rates,
    'one overwritten queue, deep-link reload and cross-tab logout',
  )
  assert.deepEqual(errors, [])
  console.log('PASS roles, 4 windows, controller release, no page errors')
} finally {
  await browser.close()
}
