import { execFileSync } from 'node:child_process'
import { mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const source = fileURLToPath(new URL('../../docs/src/', import.meta.url))
const fps = 24

// Runs in Chrome, with the same transparent canvas and renderer as HeroMoon.
async function prepareCard(moduleUrl, cardUrl, moonUrl, monitorUrl) {
  const { paintMoon } = await import(moduleUrl)
  const card = new Image()
  const moon = new Image()
  const monitor = new Image()
  monitor.src = monitorUrl
  card.src = cardUrl
  moon.src = moonUrl
  await Promise.all([card.decode(), moon.decode(), monitor.decode()])

  const layer = document.createElement('canvas')
  layer.width = layer.height = 1008
  const context = layer.getContext('2d')
  const output = document.createElement('canvas')
  output.width = 800
  output.height = 420
  const frame = output.getContext('2d')
  frame.imageSmoothingQuality = 'high'
  frame.drawImage(card, 0, 0, output.width, output.height)

  // Replace only the mascot rectangle from stage/og.html at 2/3 scale.
  window.shareFrame = seconds => {
    paintMoon(context, moon, seconds)
    frame.fillStyle = '#17151b'
    frame.fillRect(460, 50, 320, 320)
    // Fit the completed silhouette into the original share card rectangle.
    const size = 320 * 1254 / 1454
    frame.drawImage(layer, 780 - size, 60, size, size)
    frame.drawImage(monitor, 460, 60, 320, 320 * 1354 / 1454)
    return output.toDataURL().split(',')[1]
  }
}

export async function exportShare(evaluate) {
  const renderer = readFileSync(join(source, 'components/paintMoon.ts'), 'utf8')
  const assets = join(source, 'assets')
  const urls = [
    'data:text/javascript;base64,' + Buffer.from(stripTypeScriptTypes(renderer)).toString('base64'),
    'data:image/png;base64,' + readFileSync(join(assets, 'og.png'), 'base64'),
    'data:image/webp;base64,' + readFileSync(join(assets, 'night-shift.webp'), 'base64'),
    'data:image/svg+xml;base64,' + readFileSync(join(assets, 'monitor.svg'), 'base64'),
  ]
  await evaluate(`(${prepareCard})(...${JSON.stringify(urls)})`)

  // Keep the previous clip intact if rendering or encoding fails.
  const temp = mkdtempSync(join(source, '..', '.share-'))
  try {
    for (let frame = 0; frame < 3 * fps; frame++) {
      const png = await evaluate(`window.shareFrame(${frame / fps})`)
      writeFileSync(join(temp, frame + '.png'), Buffer.from(png, 'base64'))
    }
    const clip = join(temp, 'og.mp4')
    execFileSync('ffmpeg', [
      '-loglevel', 'error', '-framerate', String(fps), '-i', join(temp, '%d.png'),
      '-c:v', 'libx264', '-crf', '16', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', clip,
    ], { stdio: 'inherit' })
    renameSync(clip, join(assets, 'og.mp4'))
    console.log('Saved docs/src/assets/og.mp4')
  } finally {
    rmSync(temp, { recursive: true, force: true })
  }
}
