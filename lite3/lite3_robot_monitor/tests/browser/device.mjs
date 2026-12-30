// Narrowly trust the installed device certificate. No login or video is needed for the check.
import { createHash, X509Certificate } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import assert from 'node:assert/strict'

const require = createRequire(new URL('../../apps/web/package.json', import.meta.url))
const { chromium } = require('playwright-core')

export async function device(production) {
  const folder = production ? 'out/access/lite3-01' : 'out/dev/config'
  const base = 'https://192.168.1.103:' + (production ? 8000 : 18443)
  const cert = new X509Certificate(await readFile(folder + '/tls.crt'))
  assert.equal(cert.checkIP('192.168.1.103'), '192.168.1.103')
  const key = cert.publicKey.export({ type: 'spki', format: 'der' })
  const pin = createHash('sha256').update(key).digest('base64')
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_BIN || '/usr/bin/google-chrome',
    headless: true,
    args: [
      '--ignore-certificate-errors-spki-list=' + pin,
      '--disable-dev-shm-usage',
      '--disable-background-timer-throttling',
      '--disable-backgrounding-occluded-windows',
      '--disable-renderer-backgrounding',
      '--autoplay-policy=no-user-gesture-required',
    ],
  })
  async function credentials(name) {
    assert(['ops', 'viewer', 'operator'].includes(name))
    const text = await readFile(folder + '/登录信息.txt', 'utf8')
    const match = text.match(new RegExp('账号 ' + name + '\\r?\\n口令 (\\S+)'))
    assert(match, '缺少本地登录信息')
    return match[1]
  }
  async function probe(context) {
    // This page stays on the gateway origin without opening a telemetry WebSocket.
    const monitor = await context.newPage()
    const live = await monitor.goto(base + '/api/v2/live')
    assert(live.ok())
    const identity = await live.json()
    assert.equal(identity.robot_id, 'lite3-01')
    assert.equal(identity.alive, true)
    const api = (path) =>
      monitor.evaluate(async (path) => {
        const reply = await fetch('/api/v2/' + path, {
          headers: { 'X-Lite3-Tab': 'performance-viewer' },
          signal: AbortSignal.timeout(5000),
        })
        if (!reply.ok) throw new Error(path + ' ' + reply.status)
        return reply.json()
      }, path)
    return { identity, api, monitor }
  }
  return { base, browser, credentials, probe }
}
