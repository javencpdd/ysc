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
async function checkControlOrder(page) {
  const sections = [
    page.getByRole('heading', { name: /^控制状态/ }),
    page.getByRole('heading', { name: '步态切换', exact: true }),
    page.getByRole('heading', { name: '运动方式', exact: true }),
    page.getByRole('heading', { name: '速度指令来源', exact: true }),
    page.getByRole('heading', { name: '移动与速度', exact: true }),
    page.getByRole('heading', { name: '原厂动作', exact: true }),
    page.getByText('自定义 UDP 报文测试', { exact: true }),
  ]
  await Promise.all(sections.map((section) => section.waitFor()))
  const positions = await Promise.all(sections.map(async (section) => (await section.boundingBox()).y))
  assert(positions.slice(1).every((top, i) => top > positions[i]), 'unexpected control section order')
  assert.equal(await page.getByText('运动模式', { exact: true }).count(), 0)
  assert.equal(await page.getByRole('button', { name: '开启低速移动', exact: true }).count(), 0)
  assert.equal(await page.getByRole('button', { name: '扭身体', exact: true }).count(), 0)
  await page.getByText('翻身、后空翻暂时停用。', { exact: true }).waitFor()
  for (const action of ['打招呼', '翻身', '后空翻', '向前跳', '扭身跳', '太空步']) {
    await page.getByRole('button', { name: action, exact: true }).waitFor()
  }
  for (const action of ['翻身', '后空翻']) {
    const button = page.getByRole('button', { name: action, exact: true })
    assert(await button.isDisabled())
    assert.match(await button.getAttribute('title'), /等待动作反馈超时/)
  }
  assert.deepEqual(await page.locator('.control-readings dt').allTextContents(), [
    '机器人状态',
    '设备步态',
    '运动方式',
    '速度指令来源',
    '心跳状态',
    '控制权',
  ])
  await page.locator('.control-readings').getByText('本页持有', { exact: true }).waitFor()
}
async function checkDrive(page, readControl) {
  const move = page.getByRole('group', { name: '平移摇杆' })
  const turn = page.getByRole('group', { name: '水平转向摇杆' })
  const target = page.getByRole('group', { name: '目标速度' })
  const send = page.getByRole('button', { name: /按住发送/ })
  const inputs = page.getByRole('spinbutton')
  const [forward, , yaw] = (await readControl()).limits
  const expectSpeed = async (velocity) => {
    await page.waitForFunction((values) => {
      const labels = document.querySelectorAll('[aria-label="目标速度"] b')
      return values.every((value, i) => Number(labels[i]?.textContent) === value)
    }, velocity)
    for (let i = 0; i < 25; i++) {
      const current = (await readControl()).velocity
      if (current.every((value, i) => value === velocity[i])) return
      await sleep(30)
    }
    assert.deepEqual((await readControl()).velocity, velocity)
  }
  assert.equal(await target.locator('b').count(), 3)
  assert.deepEqual(await inputs.evaluateAll((items) => items.map((item) => item.value)), ['0', '0', '0'])
  await turn.scrollIntoViewIfNeeded()
  let rail = await turn.boundingBox()
  let centerY = rail.y + rail.height / 2
  await page.mouse.move(rail.x + rail.width / 2, centerY)
  await page.mouse.down()
  await page.mouse.move(rail.x + 2, centerY)
  await expectSpeed([0, 0, -yaw])
  assert(await send.isDisabled())
  await page.mouse.move(rail.x + rail.width + 10, centerY)
  await expectSpeed([0, 0, yaw])
  await check(page, 'drive-turn')
  await page.mouse.up()
  await expectSpeed([0, 0, 0])
  await inputs.nth(0).fill('2')
  assert(await send.isDisabled())
  await inputs.nth(0).fill('0.08')
  await inputs.nth(2).fill('-0.12')
  await send.scrollIntoViewIfNeeded()
  const button = await send.boundingBox()
  await page.mouse.move(button.x + 20, button.y + 15)
  await page.mouse.down()
  await expectSpeed([0.08, 0, -0.12])
  await page.mouse.up()
  await expectSpeed([0, 0, 0])

  const cdp = await page.context().newCDPSession(page)
  await cdp.send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 2 })
  const touch = (type, ...touchPoints) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints })
  await move.scrollIntoViewIfNeeded()
  const circle = await move.boundingBox()
  rail = await turn.boundingBox()
  centerY = rail.y + rail.height / 2
  const ahead = { id: 1, x: circle.x + circle.width / 2, y: circle.y + 2 }
  const right = { id: 2, x: rail.x + rail.width - 3, y: centerY }
  for (const first of [ahead, right]) {
    await touch('touchStart', first)
    await touch('touchStart', ahead, right)
    await expectSpeed([forward, 0, yaw])
    await touch('touchEnd', first)
    await expectSpeed(first === ahead ? [0, 0, yaw] : [forward, 0, 0])
    await touch('touchEnd')
    await expectSpeed([0, 0, 0])
  }
  await touch('touchStart', right)
  await expectSpeed([0, 0, yaw])
  await touch('touchCancel')
  await expectSpeed([0, 0, 0])
  await touch('touchStart', ahead, right)
  await expectSpeed([forward, 0, yaw])
  await page.evaluate(() => window.dispatchEvent(new Event('blur')))
  await expectSpeed([0, 0, 0])
  await touch('touchEnd', ahead)
  await touch('touchEnd')
  await sleep(300)
  await expectSpeed([0, 0, 0])
  await cdp.detach()
  for (const width of [390, 340]) {
    await page.setViewportSize({ width, height: 850 })
    await check(page, 'drive-' + width)
  }
  await page.setViewportSize({ width: 1440, height: 960 })
  console.log('PASS steering limits, combined sticks, independent release, touch cancel and manual targets')
}
async function checkGaitsAndUdp(page, writesOnControl) {
  const countPresets = () => writesOnControl.filter((url) => url.endsWith('/preset')).length
  const confirm = page.getByRole('group', { name: '确认运动操作' })
  const before = countPresets()
  for (const gait of ['平地低速', '平地中速', '平地高速', '匍匐', '通用越障', '抓地越障', '高踏步越障']) {
    assert(await page.getByRole('button', { name: gait, exact: true }).isEnabled())
  }
  await page.getByRole('button', { name: '平地中速', exact: true }).click()
  assert.equal(countPresets(), before)
  await confirm.getByRole('button', { name: '取消' }).click()
  assert.equal(countPresets(), before)
  await page.getByText('自定义 UDP 报文测试', { exact: true }).click()
  const local = page.getByRole('button', { name: '本机 UDP 回环测试', exact: true })
  await local.click()
  await page.getByText('已收到一致的回环报文 · 12 字节').waitFor()
  assert.equal(countPresets(), before)
  const live = page.getByRole('button', { name: '选择实机指令 · 平地低速' })
  await live.click()
  assert.equal(countPresets(), before)
  const accepted = page.waitForResponse((reply) => reply.url().endsWith('/control/preset'))
  await confirm.getByRole('button', { name: '确认发送' }).click()
  const reply = await accepted
  assert(reply.ok())
  assert.equal(reply.request().postDataJSON().name, '平地低速')

  await page.getByRole('button', { name: '复杂指令', exact: true }).click()
  await page.getByLabel('指令码 · 十六进制').fill('0x0141')
  await page.getByLabel('数据 · Float64 十进制').fill('0.25')
  await local.click()
  await page.getByText('已收到一致的回环报文 · 20 字节').waitFor()
  await page.getByRole('button', { name: '原始十六进制', exact: true }).click()
  await page.getByLabel('原始十六进制报文').fill('DE AD F')
  assert(await local.isDisabled())
  await page.getByLabel('原始十六进制报文').fill('DE AD F0')
  assert.equal(await live.count(), 0)
  await local.click()
  await page.getByText('已收到一致的回环报文 · 3 字节').waitFor()
  assert.equal(countPresets(), before + 1)
  await check(page, 'gait-and-udp')
  await page.setViewportSize({ width: 340, height: 850 })
  await check(page, 'gait-and-udp-340')
  await page.setViewportSize({ width: 1440, height: 960 })
  console.log('PASS gait choices and confirmation, simple/complex/raw UDP loopback, preset matching')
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
      ['运动控制', 'control'],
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
  await viewer.getByRole('navigation').getByText('运动控制').click()
  await viewer.getByText('当前账号没有运动控制权限。').waitFor()
  assert.equal(await viewer.getByRole('button', { name: '申请控制权' }).count(), 0)
  const controller = await connect('operator')
  controller.on('dialog', (dialog) => {
    errors.push('blocking control confirmation: ' + dialog.message())
    void dialog.dismiss()
  })
  const writesOnControl = []
  controller.on('request', (r) => {
    if (r.method() === 'POST' && r.url().includes('/api/v2/control/')) writesOnControl.push(r.url())
  })
  await controller.getByRole('navigation').getByText('运动控制').click()
  await controller.getByRole('heading', { name: '运动控制', exact: true }).waitFor()
  await controller.getByRole('button', { name: '申请控制权' }).waitFor()
  const drive = controller.getByRole('button', { name: '按住发送', exact: false })
  const lowGait = controller.getByRole('button', { name: '平地低速', exact: true })
  await drive.waitFor()
  await lowGait.waitFor()
  assert(await drive.isDisabled())
  assert(await lowGait.isDisabled())
  assert.deepEqual(writesOnControl, [])
  await controller.getByRole('button', { name: '申请控制权' }).click()
  assert.deepEqual(writesOnControl, [])
  await controller.getByRole('button', { name: '确认接管' }).click()
  await controller.getByRole('button', { name: '开启心跳' }).click()
  const modeReading = (label) =>
    controller.locator('.control-readings > div').filter({
      has: controller.getByText(label, { exact: true }),
    })
  for (const [label, modes] of [
    ['运动方式', ['原地模式', '移动模式']],
    ['速度指令来源', ['自主模式', '手动模式']],
  ]) {
    const panel = controller.getByRole('region', { name: label, exact: true })
    const reading = modeReading(label)
    await reading.getByText('未知', { exact: true }).waitFor()
    await reading.getByText('设备无独立回报', { exact: true }).waitFor()
    for (const name of modes) {
      const previous = await reading.locator('dd').textContent()
      await panel.getByRole('button', { name, exact: true }).click()
      assert.equal(await reading.locator('dd').textContent(), previous)
      const response = controller.waitForResponse((reply) => reply.url().endsWith('/control/preset'))
      await panel.getByRole('button', { name: '确认发送', exact: true }).click()
      const reply = await response
      assert(reply.ok())
      assert.equal(reply.request().postDataJSON().name, name)
      await reading.getByText(name, { exact: true }).waitFor()
      await reading.getByText('最近发送 · 设备未确认', { exact: true }).waitFor()
      assert(await drive.isDisabled())
    }
  }
  console.log('PASS independent mode sections and last sent status before selecting a gait')
  await lowGait.click()
  const gaitConfirmation = controller.getByRole('group', { name: '确认运动操作' })
  const confirmGait = gaitConfirmation.getByRole('button', { name: '确认发送', exact: true })
  await confirmGait.waitFor()
  assert(await drive.isDisabled())
  const beforeConfirm = await controller.evaluate(() => window.telemetry.length)
  await sleep(6400)
  assert((await controller.evaluate(() => window.telemetry.length)) > beforeConfirm + 20)
  assert(writesOnControl.filter((url) => url.endsWith('/renew')).length >= 4)
  assert(writesOnControl.filter((url) => url.endsWith('/heartbeat')).length === 1)
  assert.equal(writesOnControl.filter((url) => url.endsWith('/preset')).length, 4)
  assert(!writesOnControl.some((url) => /\/(enable_drive|arm|velocity|release)$/.test(url)))
  const requestedGait = controller.waitForResponse((reply) => reply.url().endsWith('/control/preset'))
  await confirmGait.click()
  const gaitReply = await requestedGait
  assert(gaitReply.ok())
  assert.equal(gaitReply.request().postDataJSON().name, '平地低速')
  assert.equal(gaitReply.request().postDataJSON().confirm, true)
  await modeReading('运动方式').getByText('移动模式', { exact: true }).waitFor()
  await modeReading('速度指令来源').getByText('自主模式', { exact: true }).waitFor()
  await controller.waitForFunction(() =>
    [...document.querySelectorAll('button')].some((button) => button.textContent.includes('按住发送') && !button.disabled),
  )
  assert(!writesOnControl.some((url) => /\/(enable_drive|arm|velocity)$/.test(url)))
  await checkControlOrder(controller)
  console.log('PASS motion section order and direct gait selection after heartbeat')
  const other = await controller.context().newPage()
  await other.goto(base + '/control')
  await other.getByRole('heading', { name: '运动控制', exact: true }).waitFor()
  await other.getByRole('button', { name: '申请控制权' }).waitFor()
  assert(await other.getByRole('button', { name: '申请控制权' }).isDisabled())
  await other.close()
  await viewer.close()
  await controller.bringToFront()
  const openVideo = () => controller.getByRole('navigation').getByText('视频监控').click()
  const leavePrompt = controller.getByRole('dialog', { name: '切页后保留控制权？' })
  const readControl = () => controller.evaluate(() =>
    fetch('/api/v2/control/status', {
      headers: { 'X-Lite3-Tab': 'test-status' },
    }).then((r) => r.json()),
  )
  await checkDrive(controller, readControl)
  await checkGaitsAndUdp(controller, writesOnControl)
  await openVideo()
  await leavePrompt.getByRole('button', { name: '留在本页' }).click()
  assert.equal(new URL(controller.url()).pathname, '/control')
  await openVideo()
  await leavePrompt.getByRole('button', { name: '保留控制权', exact: true }).click()
  await controller.getByText('视频已关闭', { exact: true }).waitFor()
  await controller.getByText('控制权已保留', { exact: true }).waitFor()
  const retained = await readControl()
  await sleep(5700)
  const sustained = await readControl()
  assert(sustained.held && sustained.armed && sustained.heartbeat_sent > retained.heartbeat_sent)
  assert.deepEqual(sustained.velocity, [0, 0, 0])
  assert(!writesOnControl.some((url) => url.endsWith('/release')))
  await controller.getByRole('navigation').getByText('运动控制').click()
  await controller.getByText('本页持有', { exact: true }).waitFor()
  assert.equal(writesOnControl.filter((url) => url.endsWith('/acquire')).length, 1)
  await openVideo()
  await leavePrompt.getByRole('button', { name: '释放控制权后离开' }).click()
  await controller.getByText('视频已关闭', { exact: true }).waitFor()
  await sleep(200)
  const s = await readControl()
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
  console.log('PASS roles, 4 windows, motion route keep and release choices, background renewals, no page errors')
} finally {
  await browser.close()
}
