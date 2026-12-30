// Post-activation browser acceptance. The camera stays off, and all motion writes are blocked here.
import assert from 'node:assert/strict'
import { device } from './device.mjs'

const build = process.env.BUILD
assert(process.argv.includes('--production') && build, '需要 --production 和 BUILD')
const { base, browser, credentials, probe } = await device(true)
const errors = []

async function verifyRole(role, width) {
  const ctx = await browser.newContext({
    viewport: { width, height: 880 },
    locale: 'zh-CN',
  })
  try {
    const { identity, api } = await probe(ctx)
    assert.equal(identity.build, build)
    const page = await ctx.newPage()
    page.setDefaultTimeout(16000)
    await page.route('**/api/v2/clock/sync', (route) => {
      errors.push('unexpected clock adjustment')
      return route.abort()
    })
    page.on('pageerror', (error) => errors.push(error.message))
    page.on('request', (request) => {
      if (request.method() === 'POST' && request.url().includes('/video/sessions'))
        errors.push('unexpected camera request')
    })
    await page.route('**/api/v2/control/**', async (route) => {
      if (route.request().method() !== 'GET') {
        errors.push('unexpected control request')
        return route.abort()
      }
      return route.continue()
    })
    const nav = (label) => page.getByRole('navigation').getByText(label, { exact: true }).click()
    const mode = (key) => page.locator('[data-mode="' + key + '"]')
    const toggle = (key) => page.getByRole('switch', { name: key + ' 状态发布器' })
    const waitForSource = (key) =>
      page.waitForFunction(
        (key) =>
          document.querySelector('[data-mode="' + key + '"]')?.getAttribute('aria-pressed') === 'true',
        key,
      )
    async function metrics() {
      const control = await api('control/status')
      assert(control.locked && control.interlock_valid && !control.commissioned && !control.held)
      assert.equal(control.sent, 0)
      assert.equal(control.failed, 0)
      const pubs = await api('publishers')
      assert.deepEqual([pubs.ros1.state, pubs.ros2.state], ['off', 'off'])
      assert.equal((await api('sources')).preferred, 'ros2')
    }
    async function layout() {
      const fits = await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)
      assert(fits, '页面宽度超出视口 ' + role)
    }
    await page.goto(base + '/monitor')
    await page.locator('#account').fill(role)
    await page.locator('#password').fill(await credentials(role))
    await page.getByRole('button', { name: '进入监控台' }).click()
    await page.waitForSelector('[data-joint="LF0"]')
    await layout()
    await nav('运动控制')
    await page.getByText('未投运', { exact: true }).waitFor()
    await layout()
    await nav('操作台')
    await toggle('ROS2').waitFor()
    await waitForSource('ros2')
    await metrics()
    if (process.env.EXPECT_CLOCK === '1') {
      const panel = page.locator('[data-panel=clock]')
      await panel.getByText('局域网已同步', { exact: true }).waitFor()
      const sync = panel.getByRole('button', { name: '同步电脑时间' })
      if (role === 'ops') {
        await sync.click()
        await panel.getByRole('dialog').getByRole('button', { name: '取消' }).click()
      } else {
        assert.equal(await sync.count(), 0)
      }
      console.log('PASS', role, 'LAN clock, no time write')
    }
    for (const version of ['ROS1', 'ROS2']) {
      assert.equal(await toggle(version).getAttribute('aria-checked'), 'false')
      assert.equal(await toggle(version).isDisabled(), role !== 'ops')
    }
    assert.equal(await mode('sniff').isDisabled(), role !== 'ops')
    await layout()
    if (role === 'ops') {
      try {
        await mode('sniff').click()
        await waitForSource('sniff')
        await page.locator('.battery').waitFor()
        assert.equal((await api('snapshot')).source.active, 'sniff')
        await mode('ros2').click()
        await waitForSource('ros2')
        await page.locator('.battery').waitFor({ state: 'detached' })
        await toggle('ROS2').click()
        await page.locator('.battery').waitFor()
        // The preview is below the fold. Finish scrolling before opening a tooltip
        // that deliberately dismisses itself on scroll.
        const origin = page.getByRole('button', { name: '查看状态来源' })
        await origin.scrollIntoViewIfNeeded()
        await page.evaluate(
          () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
        )
        await origin.click()
        const detail = page.getByRole('tooltip')
        await detail.waitFor()
        assert.match(await detail.innerText(), /\/lite3\/robot_status/)
        await page.keyboard.press('Escape')
        await page.getByText('正在发布', { exact: true }).first().waitFor()
        const online = await api('publishers')
        assert.equal(online.ros2.enabled, true)
        assert.equal(Object.keys(online.ros2.topics).length, 7)
        assert.equal(online.ros1.enabled, false)
        await nav('实时监控')
        await page.locator('.battery').waitFor()
        await nav('操作台')
        await toggle('ROS2').click()
        await page.locator('.battery').waitFor({ state: 'detached' })
        await metrics()
      } finally {
        // Always attempt cleanup from the same authenticated, fixed console page.
        await page.goto(base + '/console')
        await toggle('ROS2').waitFor()
        if ((await api('publishers')).ros2.enabled) await toggle('ROS2').click()
        if ((await api('sources')).preferred !== 'ros2') await mode('ros2').click()
        await waitForSource('ros2')
        await page.waitForFunction(
          () =>
            Array.from(document.querySelectorAll('[role=switch]')).length === 2 &&
            Array.from(document.querySelectorAll('[role=switch]')).every(
              (el) => el.getAttribute('aria-checked') === 'false',
            ),
        )
        await metrics()
      }
      await nav('诊断')
      await page.getByText('输入话题与报文', { exact: true }).waitFor()
      await layout()
    }
    await nav('视频监控')
    await page.waitForSelector('[data-phase="off"]')
    await page.waitForSelector('[aria-label="15 FPS"][aria-pressed=true]')
    assert.equal(await page.locator('[data-action=start-video]').isEnabled(), true)
    assert.equal((await api('video/cameras')).viewers, 0)
    await layout()
    await page.getByRole('button', { name: '退出登录' }).click()
    await page.locator('#password').waitFor()
    console.log('PASS', role, width, 'px', 'motion=locked video=idle publishers=off')
  } finally {
    await ctx.close()
  }
}

try {
  for (const [role, width] of [
    ['ops', 1440],
    ['viewer', 340],
    ['operator', 390],
  ])
    await verifyRole(role, width)
  assert.deepEqual(errors, [])
} finally {
  await browser.close()
}
