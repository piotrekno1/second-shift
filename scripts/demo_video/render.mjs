// Render the stage frame by frame in headless Chrome.
//
//   node render.mjs STAGE_URL OUT_DIR [FROM_SECONDS] [TO_SECONDS]
//   node render.mjs --still PAGE_URL OUT.png WIDTH HEIGHT
//   node render.mjs --share
//
// Opens the stage at 1920×1080, then for each frame calls stage.render(t)
// and saves OUT_DIR/00001.jpg onwards, and the on-screen text with its times
// as OUT_DIR/transcript.json. Frames are numbered from the start of
// the video, so rendering a slice replaces just those frames. With --still it
// saves one PNG of a page once the page sets data-ready on its body. Set CHROME to
// the browser binary when it is not in the usual place. Needs Node 22 or later.
import { spawn } from 'node:child_process'
import { existsSync, mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const still = process.argv[2] === '--still'
const [stageUrl, outDir, from = '0', to = ''] = process.argv.slice(still ? 3 : 2)
const candidates = {
  win32: ['C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe'],
  darwin: ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'],
  linux: ['/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser'],
}[process.platform] ?? []
const chromePath = process.env.CHROME ?? candidates.find((path) => existsSync(path))
if (!chromePath) throw new Error('Chrome not found. Set CHROME to its binary.')

const port = 9334
const chrome = spawn(
  chromePath,
  [
    '--headless=new',
    `--remote-debugging-port=${port}`,
    `--user-data-dir=${mkdtempSync(join(tmpdir(), 'demo-video-'))}`,
    '--hide-scrollbars',
    '--no-first-run',
    '--force-color-profile=srgb',
    // Without these, headless Chrome throttles itself and a screenshot takes
    // up to two seconds instead of 60 ms.
    '--disable-background-timer-throttling',
    '--disable-renderer-backgrounding',
    '--disable-backgrounding-occluded-windows',
    '--run-all-compositor-stages-before-draw',
    '--disable-gpu',
    'about:blank',
  ],
  { stdio: 'ignore' },
)
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

let targets = []
for (let i = 0; i < 50 && !targets.some((t) => t.type === 'page'); i++) {
  await sleep(200)
  targets = await fetch(`http://127.0.0.1:${port}/json`)
    .then((r) => r.json())
    .catch(() => [])
}
const socket = new WebSocket(targets.find((t) => t.type === 'page').webSocketDebuggerUrl)
await new Promise((resolve) => socket.addEventListener('open', resolve))
let lastId = 0
const pending = new Map()
socket.addEventListener('message', (e) => {
  const message = JSON.parse(e.data)
  // Events have no id. Only replies to our own calls resolve one.
  if (!Number.isInteger(message.id) || !pending.has(message.id)) return
  const resolve = pending.get(message.id)
  pending.delete(message.id)
  resolve(message)
})
const send = (method, params = {}) =>
  new Promise((resolve) => {
    const id = ++lastId
    pending.set(id, resolve)
    socket.send(JSON.stringify({ id, method, params }))
  })
const evaluate = async (expression) => {
  const { result } = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true })
  if (result.exceptionDetails) {
    throw new Error(result.exceptionDetails.exception?.description ?? expression)
  }
  return result.result?.value
}

if (process.argv[2] === '--share') {
  try {
    const { exportShare } = await import('./share.mjs')
    await exportShare(evaluate)
  } finally {
    socket.close()
    chrome.kill()
  }
  process.exit(0)
}

await send('Page.enable')
if (still) {
  // For a still, outDir is the PNG to write and from and to are its size.
  await send('Emulation.setDeviceMetricsOverride', { width: Number(from), height: Number(to), deviceScaleFactor: 1, mobile: false })
  await send('Page.navigate', { url: stageUrl })
  for (let i = 0; i < 100 && !(await evaluate('document.body?.dataset.ready === "yes"').catch(() => false)); i++) {
    await sleep(200)
  }
  const { result } = await send('Page.captureScreenshot', { format: 'png' })
  writeFileSync(outDir, Buffer.from(result.data, 'base64'))
  console.log(`Saved ${outDir}.`)
  socket.close()
  chrome.kill()
  process.exit(0)
}
await send('Emulation.setDeviceMetricsOverride', { width: 1920, height: 1080, deviceScaleFactor: 1, mobile: false })
await send('Page.navigate', { url: `${stageUrl}?t=0` })
for (let i = 0; i < 100 && !(await evaluate('Boolean(window.stage?.ready)').catch(() => false)); i++) {
  await sleep(200)
}
const { duration, fps, transcript } = await evaluate(
  '({ duration: stage.duration, fps: stage.fps, transcript: stage.transcript })',
)
writeFileSync(join(outDir, 'transcript.json'), JSON.stringify(transcript))
const first = Math.round(Number(from) * fps)
const last = Math.min(Math.round((to ? Number(to) : duration) * fps), Math.round(duration * fps))

const started = Date.now()
for (let frame = first; frame < last; frame++) {
  await evaluate(`stage.render(${frame / fps})`)
  const { result } = await send('Page.captureScreenshot', { format: 'jpeg', quality: 94, optimizeForSpeed: true })
  writeFileSync(join(outDir, `${String(frame + 1).padStart(5, '0')}.jpg`), Buffer.from(result.data, 'base64'))
  if (frame % 150 === 0) console.log(`Frame ${frame} of ${last} (${((Date.now() - started) / 1000).toFixed(0)}s)`)
}
console.log(`Rendered frames ${first + 1} to ${last}.`)
socket.close()
chrome.kill()
process.exit(0)
