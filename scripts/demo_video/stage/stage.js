// The demo video, as a function of time. render(t) draws the frame at t
// seconds and nothing else: no timers, transitions or animations run on their
// own, so the recorder can step through it frame by frame and every render
// comes out the same. Scene timing is in bars of the music, from cues.json.
//
// Dashboard screenshots come from stills/, taken by make.py from the demo
// workspace that seed.py creates. Everything else is drawn here.

import { receiptRows } from './receipt.js'

const cues = await fetch('cues.json').then((r) => r.json())
const config = await fetch('config.json')
  .then((r) => r.json())
  .catch(() => ({ run: 5 }))
const BAR = 240 / cues.bpm
const FPS = 30
export const DURATION = cues.bars * BAR

const frame = document.getElementById('frame')
const clamp = (v, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v))
const ramp = (t, a, b) => clamp((t - a) / (b - a))
const lerp = (a, b, k) => a + (b - a) * k
const smooth = (k) => (k < 0.5 ? 4 * k ** 3 : 1 - (-2 * k + 2) ** 3 / 2)
const out = (k) => 1 - (1 - k) ** 3

function el(tag, className, html) {
  const node = document.createElement(tag)
  if (className) node.className = className
  if (html != null) node.innerHTML = html
  return node
}

// A seeded random, so the stars sit in the same place in every frame.
let seed = 7
const random = () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646

function sky(root, count = 60) {
  const layer = el('div', 'sky')
  const stars = []
  for (let i = 0; i < count; i++) {
    const star = el('i', 'star')
    star.style.left = `${random() * 1920}px`
    star.style.top = `${random() * 700}px`
    layer.append(star)
    stars.push({ star, phase: random() * 6.28, base: 0.15 + random() * 0.45 })
  }
  root.append(layer)
  return (t) => {
    for (const { star, phase, base } of stars) {
      star.style.opacity = base * (0.7 + 0.3 * Math.sin(t * 1.3 + phase))
    }
  }
}

const scenes = []
// Every line of on-screen text with its time in the video, for the captions
// file the site serves next to the video.
const transcript = []
let building = { from: 0, to: 0 }
function scene(name, build) {
  const [from, to] = cues.scenes[name].map((bars) => bars * BAR)
  const root = el('div', 'scene')
  frame.append(root)
  building = { from, to }
  const update = build(root, to - from)
  scenes.push({ from, to, root, update })
}
function transcribe(text, start, end) {
  transcript.push({
    from: building.from + start,
    to: Math.min(building.to, building.from + end),
    // The captions file wants the words without the markup. DOMParser runs no scripts.
    text: new DOMParser().parseFromString(text, 'text/html').body.textContent,
  })
}

// Text that eases in over a quarter second and out over a fifth.
function appear(node, t, start, end = Infinity, rise = 18) {
  const k = out(ramp(t, start, start + 0.25)) * (1 - ramp(t, end - 0.2, end))
  node.style.opacity = k
  node.style.transform = `translateY(${(1 - k) * rise}px)`
  return k
}

function typed(text, t, start, perSecond = 28) {
  return text.slice(0, Math.max(0, Math.floor((t - start) * perSecond)))
}

function captions(root, items) {
  for (const item of items) transcribe(`${item.at ? `${item.at} ` : ''}${item.text}`, item.from, item.to)
  const nodes = items.map(({ at, text }) => {
    const node = el('div', 'caption', `${at ? `<span class="at">${at}</span>` : ''}<span>${text}</span>`)
    root.append(node)
    return node
  })
  return (t) => items.forEach((item, i) => appear(nodes[i], t, item.from, item.to))
}

function place(root, text) {
  root.append(el('div', 'place', `<img src="mark.svg" alt="" /><span>${text}</span>`))
}

// The clock in the top right: the time in the demo's night, and how much
// faster than real time the video is showing it.
function clock(root) {
  const node = el('div', 'clock', '<span class="speed"></span><span class="hms"></span><span class="zone">CET</span>')
  root.append(node)
  const hms = node.querySelector('.hms')
  const speed = node.querySelector('.speed')
  return (seconds, rate = 1) => {
    const s = Math.floor(seconds)
    hms.textContent = [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60]
      .map((n) => String(n).padStart(2, '0'))
      .join(':')
    speed.textContent = `▶▶ ${Math.round(rate)}×`
    speed.style.opacity = rate > 1.5 ? 1 : 0
  }
}
// The running joke: the team, asleep while its jobs work through the night.
function team(root) {
  const node = el('div', 'team', '<span class="dot"></span><b>Platform team</b> · <span class="state"></span>')
  root.append(node)
  const state = node.querySelector('.state')
  return (awake, t = 0) => {
    node.classList.toggle('awake', awake)
    state.textContent = awake ? 'online' : `asleep${'.'.repeat(1 + (Math.floor(t * 1.6) % 3))}`
  }
}
const at = (h, m, s = 0) => h * 3600 + m * 60 + s
const ALERT = at(3, 14, 7)
const RUN_START = ALERT + 3

// A window onto dashboard screenshots. Screenshots are taken at twice the
// page's size, so a rect in page pixels is half the image's pixels. The camera
// fits a rect into the window. A rect may be a function of the image, for
// screenshots cropped to one panel.
function browser(root, { x = 120, y = 110, w = 1680, h = 820 } = {}) {
  const win = el('div', 'window')
  Object.assign(win.style, { left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${h}px` })
  const focus = el('div', 'focus')
  win.append(focus)
  root.append(win)
  const images = new Map()
  let current
  const size = (img) => ({ w: img.naturalWidth / 2, h: img.naturalHeight / 2 })
  const resolve = (rect, img) => (typeof rect === 'function' ? rect(size(img)) : rect)
  function transform(rect) {
    const s = Math.min(w / rect.w, h / rect.h)
    return { s, dx: w / 2 - (rect.x + rect.w / 2) * s, dy: h / 2 - (rect.y + rect.h / 2) * s }
  }
  return {
    add(name) {
      const img = el('img')
      img.src = `stills/${name}.png`
      win.insertBefore(img, focus)
      images.set(name, img)
    },
    show(name) {
      for (const [key, img] of images) img.classList.toggle('on', key === name)
      current = images.get(name)
    },
    // Move the camera along keyframes [{t, rect}], easing between them.
    camera(t, keys) {
      let a = keys[0]
      let b = keys[0]
      for (const key of keys) {
        if (key.t <= t) a = key
        if (key.t >= t) { b = key; break }
        b = key
      }
      const k = a === b ? 0 : smooth(ramp(t, a.t, b.t))
      const ra = resolve(a.rect, current)
      const rb = resolve(b.rect, current)
      const rect = Object.fromEntries(['x', 'y', 'w', 'h'].map((p) => [p, lerp(ra[p], rb[p], k)]))
      const { s, dx, dy } = transform(rect)
      const { w: pw } = size(current)
      current.style.width = `${pw}px`
      current.style.transform = `translate(${dx}px, ${dy}px) scale(${s})`
      this.view = { s, dx, dy }
    },
    // An amber box around a page rect, dimming the rest.
    highlight(rect, k) {
      rect = resolve(rect, current)
      const { s, dx, dy } = this.view
      Object.assign(focus.style, {
        left: `${rect.x * s + dx}px`,
        top: `${rect.y * s + dy}px`,
        width: `${rect.w * s}px`,
        height: `${rect.h * s}px`,
        opacity: k,
      })
    },
  }
}

// ── 1. Cold open: the team lead's phone, through the night. ───────────────
// Each notification is one job finishing, and each would be a separate tool.
const NOTES = [
  { at: 1.0, clock: '1:06', icon: ['#2b3137', '⎇'], app: 'GitHub', title: 'acme/platform · Issue #418', body: 'Exports skip the tenant check', line: 'A security review files two issues.' },
  { at: 3.0, clock: '3:14', icon: ['#e8590c', '!'], app: 'Grafana', title: '[FIRING:1] Consumer behind', body: 'events-writer is 4,812 messages behind.', line: 'The events pipeline falls behind.' },
  { at: 4.6, clock: '3:17', icon: ['#5b3f8c', '#'], app: 'Slack', title: '#incidents · SecondShift', body: '✅ Alert triage: an OOM kill left the compaction lock held.', line: 'The triage is already in #incidents.' },
  { at: 6.6, clock: '5:35', icon: ['#2b3137', '⎇'], app: 'GitHub', title: 'acme/platform · Draft #421', body: 'Give each export test its own directory', line: 'A flaky test gets a draft fix.' },
  { at: 8.4, clock: '7:02', icon: ['#5b3f8c', '#'], app: 'Slack', title: '#eng · SecondShift', body: '✅ Engineering briefing: 14 PRs shipped, #405 waits on review.', line: 'The team briefing is posted.' },
]
// Each notification lands on a ping, and the pings fall on the lullaby's beats.
NOTES.forEach((note, i) => (note.at = cues.pings[i] * BAR))
scene('phone', (root, length) => {
  const stars = sky(root, 90)
  const phone = el('div', 'phone', `
    <div class="island"></div>
    <div class="focus-mode">☾ Sleep</div>
    <div class="time">0:58</div>`)
  root.append(phone)
  const time = phone.querySelector('.time')
  const story = el('div', 'story')
  root.append(story)
  const notes = NOTES.map((note, i) => {
    const node = el('div', 'note', `
      <header><i style="background:${note.icon[0]}">${note.icon[1]}</i>${note.app}<span>${note.clock.padStart(5, '0')}</span></header>
      <b>${note.title}</b>${note.body}`)
    phone.append(node)
    const line = el('p', '', `<span class="at">${note.clock.padStart(5, '0')}</span>${note.line}`)
    story.append(line)
    const next = NOTES[i + 1]?.at ?? 10.0
    transcribe(`${note.clock.padStart(5, '0')} ${note.line}`, note.at, next)
    return { ...note, node, line, until: next }
  })
  transcribe("Sam's team is offline.", 0.15, 0.95)
  transcribe('The team slept through it.', 10.0, length)
  const offline = el('p', '', "Sam's team is offline.")
  const asleep = el('p', '', '<span class="dim">Sam\'s team is offline.</span><br />The team slept through it.')
  story.append(offline, asleep)
  return (t) => {
    stars(t)
    let shown = '0:58'
    for (const note of notes) if (t >= note.at - 0.25) shown = note.clock
    time.textContent = shown
    for (const [i, note] of notes.entries()) {
      // A new notification lands on top and pushes the older ones down.
      const k = out(ramp(t, note.at, note.at + 0.35))
      const below = notes.slice(i + 1).reduce((sum, later) => sum + out(ramp(t, later.at, later.at + 0.35)), 0)
      note.node.style.opacity = k
      note.node.style.top = `${292 + below * 124 - (1 - k) * 40}px`
      appear(note.line, t, note.at, note.until)
    }
    appear(offline, t, 0.15, 0.95)
    appear(asleep, t, 10.0, length + 1)
  }
})

// ── 2. Title. ──────────────────────────────────────────────────────────────
scene('title', (root, length) => {
  const stars = sky(root, 90)
  const card = el('div', 'card', `
    <img class="mark" src="mark.svg" alt="" />
    <h1>SecondShift</h1>
    <p class="mono">03:14, up close</p>`)
  root.append(card)
  const [mark, title, line] = card.children
  return (t) => {
    stars(t)
    const k = out(ramp(t, 0, 0.6))
    mark.style.transform = `scale(${0.7 + 0.3 * k}) rotate(${(1 - k) * -40}deg)`
    mark.style.opacity = k
    appear(title, t, 0.15, length + 1)
    appear(line, t, 0.5, length + 1)
  }
})

// ── 3. Grafana calls the job's webhook. ────────────────────────────────────
scene('trigger', (root, length) => {
  place(root, '<b>acme/platform</b> · Alert triage · Webhook trigger')
  const time = clock(root)
  const sam = team(root)
  const request = el('div', 'request', `<header>POST /api/triggers/…</header><pre>{
  <span class="k">"status"</span>: <span class="s">"firing"</span>,
  <span class="k">"groupKey"</span>: <span class="s">"{}:{alertname=…}"</span>,
  <span class="k">"alerts"</span>: [{
    <span class="k">"labels"</span>: {
      <span class="k">"alertname"</span>: <span class="s">"Consumer behind"</span>,
      <span class="k">"group"</span>: <span class="s">"events-writer"</span>
    },
    <span class="k">"values"</span>: { <span class="k">"lag"</span>: 4812 }
  }]
}</pre>`)
  const arrow = el('div', 'arrow', '→')
  root.append(request, arrow)
  const win = browser(root, { x: 820, y: 262, w: 980, h: 476 })
  win.add('trigger')
  win.show('trigger')
  const caption = captions(root, [
    { at: '03:14:08', text: "Grafana's alert calls the job's webhook. A run starts.", from: 0.3, to: length + 1 },
  ])
  const STARTED = ({ w, h }) => ({ x: 14, y: h - 60, w: w - 28, h: 46 })
  return (t) => {
    const k = out(ramp(t, 0.1, 0.5))
    request.style.opacity = k
    request.style.transform = `translateX(${(1 - k) * -80}px)`
    arrow.style.opacity = ramp(t, 0.6, 0.8)
    arrow.style.transform = `translateX(${out(ramp(t, 0.6, 1.0)) * 24}px)`
    win.camera(t, [{ t: 0, rect: ({ w, h }) => ({ x: 0, y: 0, w, h }) }])
    win.highlight(STARTED, ramp(t, 1.4, 1.7))
    time(ALERT + 1 + Math.min(t, 1))
    sam(false, t)
    caption(t)
  }
})

// ── 4. The run, live. Each still is the run page at one moment. ───────────
// [seconds into the scene, seconds into the run]. The refused call stays on
// screen from the fifth second to the ninth.
const LIVE = [
  [0, 10],
  [0.8, 24],
  [1.6, 36],
  [2.4, 52],
  [3.2, 66],
  [4.0, 76],
  [5.0, 86],
  [9.0, 150],
]
const still = (seconds) => `run-${String(seconds).padStart(3, '0')}`
scene('run', (root, length) => {
  place(root, `<b>acme/platform</b> · Alert triage · Run #${config.run}`)
  const time = clock(root)
  const sam = team(root)
  const win = browser(root)
  for (const [, at] of LIVE) win.add(still(at))
  const caption = captions(root, [
    { at: '', text: 'It runs alert-triage/SKILL.md from your repo, in a sandbox with no network.', from: 0.2, to: 2.4 },
    { at: '', text: 'It reads metrics, logs and errors through Grafana and Sentry.', from: 2.4, to: 5.0 },
    { at: '', text: "It asked for another team's logs. Your rule refused the call.", from: 5.3, to: length + 1 },
  ])
  const BLOCKED = { x: 300, y: 516, w: 762, h: 86 }
  return (t) => {
    let shown = LIVE[0]
    for (const moment of LIVE) if (moment[0] <= t) shown = moment
    win.show(still(shown[1]))
    win.camera(t, [
      { t: 0, rect: { x: 270, y: 100, w: 1150, h: 580 } },
      { t: 4.9, rect: { x: 270, y: 120, w: 1150, h: 580 } },
      { t: 5.6, rect: { x: 290, y: 380, w: 800, h: 300 } },
      { t: 8.8, rect: { x: 290, y: 380, w: 800, h: 300 } },
      { t: 9.3, rect: { x: 270, y: 120, w: 1150, h: 580 } },
    ])
    win.highlight(BLOCKED, ramp(t, 5.6, 5.9) * (1 - ramp(t, 8.6, 8.9)))
    // The clock follows the run: fast between stills, and nearly still while
    // the refused call is on screen.
    const keys = [...LIVE.slice(0, 7), [8.8, 89], [9.0, 150], [length, 160]]
    let i = 0
    while (i < keys.length - 2 && keys[i + 1][0] <= t) i++
    const [ta, sa] = keys[i]
    const [tb, sb] = keys[i + 1]
    time(RUN_START + lerp(sa, sb, ramp(t, ta, tb)), (sb - sa) / (tb - ta))
    sam(false, t)
    caption(t)
  }
})

// ── 5. What the agent may call. ────────────────────────────────────────────
scene('access', (root, length) => {
  place(root, '<b>acme/platform</b> · Alert triage · Access')
  const time = clock(root)
  const sam = team(root)
  const win = browser(root, { x: 360, y: 110, w: 1200, h: 800 })
  win.add('access')
  win.show('access')
  const caption = captions(root, [
    { at: '', text: 'It never holds your tokens. It gets only the tools you approve.', from: 0.1, to: length + 1 },
  ])
  return (t) => {
    win.camera(t, [
      { t: 0, rect: ({ w, h }) => ({ x: 0, y: h * 0.1, w, h: h * 0.8 }) },
      { t: length, rect: ({ w, h }) => ({ x: 0, y: h * 0.22, w: w * 0.8, h: h * 0.5 }) },
    ])
    time(RUN_START + 160)
    sam(false, t)
    caption(t)
  }
})

// ── 6. The report. ─────────────────────────────────────────────────────────
scene('report', (root, length) => {
  place(root, `<b>acme/platform</b> · Alert triage · Run #${config.run}`)
  const time = clock(root)
  const sam = team(root)
  const win = browser(root)
  win.add('report')
  win.show('report')
  const caption = captions(root, [
    { at: '03:17', text: 'A likely cause, the evidence for it, and what to do first.', from: 0.1, to: length + 1 },
  ])
  return (t) => {
    win.camera(t, [
      { t: 0, rect: { x: 270, y: 225, w: 830, h: 405 } },
      { t: length, rect: { x: 270, y: 600, w: 830, h: 405 } },
    ])
    time(RUN_START + 171)
    sam(false, t)
    caption(t)
  }
})

// ── 7. The rest of the night: each job's output, where it landed. ─────────
// Two bars a job: one for the output to arrive, one to read it.
const cost = (job) => (config.bill ?? []).find((item) => item.job === job)?.cost ?? 0
const ISSUE = `
  <div class="dest gh">
    <div class="gh-bar"><b>acme / platform</b> · Issues</div>
    <h3>Exports skip the tenant check <span class="num">#418</span></h3>
    <div class="state"><span class="badge open">Open</span><span>secondshift opened this issue at 01:06</span><span class="label">security</span></div>
    <div class="comment">
      <div class="who">secondshift <small>bot</small></div>
      <p>#413 replaced <code>get_for_tenant()</code> with <code>get()</code> in
      <code>ingest/api/exports.py:57</code>. Any signed-in user can download
      another tenant's export by its ID.</p>
      <p class="dim">Severity: high. Found in the nightly review of 14 merges.</p>
    </div>
    <div class="also"><span class="badge open">Open</span>Broker token logged at debug level <span class="num">#419</span><span class="label">security</span></div>
  </div>`
const PULL = `
  <div class="dest gh">
    <div class="gh-bar"><b>acme / platform</b> · Pull requests</div>
    <h3>Give each export test its own directory <span class="num">#421</span></h3>
    <div class="state"><span class="badge draft">Draft</span><span>secondshift wants to merge 1 commit into <code>main</code> · 2 files changed</span></div>
    <div class="diff">
      <div class="file">tests/test_export.py</div>
      <pre><span class="ctx">@@ -12,7 +12,7 @@</span>
<span class="del">-def test_export_csv(client):</span>
<span class="add">+def test_export_csv(client, tmp_path):</span>
<span class="del">-    out = Path("export_fixture") / "export.csv"</span>
<span class="add">+    out = tmp_path / "export.csv"</span>
     response = client.get("/exports/7.csv")</pre>
    </div>
    <div class="checks"><span class="tick">✓</span><span>test_export_csv, in random order</span><b class="count"></b></div>
  </div>`
const BRIEF = `
  <div class="dest slack">
    <header># eng<span>Acme</span></header>
    <div class="msg">
      <div class="avatar" style="background:#222"><img src="mark.svg" alt="" width="44" /></div>
      <div>
        <div class="who">SecondShift<small>APP</small><time>07:02</time></div>
        <p><b>Engineering briefing</b> · Monday 14 Dec</p>
        <p class="part"><b>Shipped since Friday.</b> 14 pull requests, 9 in the events pipeline. Export filters are live for all tenants.</p>
        <p class="part"><b>Blocked.</b> #405, the retention settings page, has waited 3 days for a review.</p>
        <p class="part"><b>Overnight.</b> Consumer lag at 03:14, traced to a stale compaction lock. Issues #418 and #419 filed. Draft #421 fixes a flaky export test.</p>
      </div>
    </div>
  </div>`
const MONTAGE = [
  { kind: 'Security review', when: 'Every night, 01:00', job: 'Security regression', run: 'security', took: '6m 12s', html: ISSUE, clock: at(1, 6, 18), at: '01:06', text: "A security review of the day's merges. Two issues filed." },
  { kind: 'CI fixer', when: 'Every day, 05:30', job: 'CI failures', run: 'ci', took: '4m 41s', html: PULL, clock: at(5, 35, 2), at: '05:35', text: 'A flaky test, traced and fixed in a draft pull request.' },
  { kind: 'Team briefing', when: 'Weekdays, 07:00', job: 'Engineering briefing', run: 'briefing', took: '2m 11s', html: BRIEF, clock: at(7, 2, 11), at: '07:02', text: 'The briefing is in #eng before standup.' },
]
const SEGMENT = 2 * BAR
scene('montage', (root) => {
  const stars = sky(root, 30)
  const places = ['GitHub', 'GitHub', 'Slack'].map((where) => {
    const node = el('div', 'place', `<img src="mark.svg" alt="" /><span><b>Acme</b> · ${where}</span>`)
    root.append(node)
    return node
  })
  const time = clock(root)
  const sam = team(root)
  const parts = MONTAGE.map((item) => {
    const side = el('div', 'kind', `<h2>${item.kind}</h2><p>${item.when}</p>`)
    const strip = el('div', 'runstrip', `<span class="dot"></span>${item.job} · Run #${config.runs?.[item.run] ?? ''} · ${item.took} · <b>$${cost(item.job).toFixed(2)}</b>`)
    side.append(strip)
    const card = el('div', 'destwrap', item.html)
    root.append(side, card)
    return { side, strip, card }
  })
  const caption = captions(
    root,
    MONTAGE.map((item, i) => ({ at: item.at, text: item.text, from: i * SEGMENT + 0.2, to: (i + 1) * SEGMENT })),
  )
  const also = parts[0].card.querySelector('.also')
  const comment = parts[0].card.querySelector('.comment')
  const diff = parts[1].card.querySelector('.diff')
  const checks = parts[1].card.querySelector('.checks')
  const count = parts[1].card.querySelector('.count')
  const brief = [...parts[2].card.querySelectorAll('.part')]
  return (t) => {
    stars(t)
    const i = Math.min(MONTAGE.length - 1, Math.floor(t / SEGMENT))
    const local = t - i * SEGMENT
    places.forEach((node, j) => (node.style.opacity = j === i ? 1 : 0))
    parts.forEach(({ side, strip, card }, j) => {
      const start = j * SEGMENT
      const end = j === MONTAGE.length - 1 ? 99 : start + SEGMENT
      appear(side, t, start + 0.05, end)
      appear(card, t, start + 0.15, end, 40)
      appear(strip, t, start + 1.0, end, 8)
    })
    if (i === 0) {
      appear(comment, local, 0.5, 99, 10)
      appear(also, local, 2.4, 99, 24)
    }
    if (i === 1) {
      appear(diff, local, 0.6, 99, 10)
      appear(checks, local, 2.2, 99, 10)
      count.textContent = `${Math.round(50 * smooth(ramp(local, 2.4, 3.4)))} of 50 passed`
    }
    if (i === 2) brief.forEach((node, k) => appear(node, local, 0.6 + 0.7 * k, 99, 10))
    time(MONTAGE[i].clock + local)
    sam(false, t)
    caption(t)
  }
})

// ── 8. 07:41, in #incidents. ───────────────────────────────────────────────
scene('morning', (root, length) => {
  const stars = sky(root, 30)
  place(root, '<b>Acme</b> · Slack')
  const time = clock(root)
  const sam = team(root)
  const chat = el('div', 'chat', '<header># incidents<span>Acme</span></header>')
  const bot = el('div', 'msg', `
    <div class="avatar" style="background:#222"><img src="mark.svg" alt="" width="44" /></div>
    <div>
      <div class="who">SecondShift<small>APP</small><time>03:17</time></div>
      <p>✅ Alert triage succeeded · acme/platform</p>
      <p>An OOM kill on app-2 left the compaction lock held, so snapshot expiry
      stopped and the consumer fell behind.</p>
      <p><a>Open run #${config.run}</a></p>
      <span class="reaction">👀 1</span>
    </div>`)
  const reply = el('div', 'msg', `
    <div class="avatar" style="background:#6b4e2b">M</div>
    <div><div class="who">Maya Chen<time>07:41</time></div><p class="text"></p></div>`)
  const later = el('div', 'msg', `
    <div class="avatar" style="background:#2b6b55">S</div>
    <div><div class="who">Sam Okoro<time>07:42</time></div><p class="text"></p></div>`)
  bot.style.top = '120px'
  reply.style.top = '430px'
  later.style.top = '570px'
  chat.append(bot, reply, later)
  root.append(chat)
  const reaction = bot.querySelector('.reaction')
  const first = 'released the lock. lag is back to 0'
  const second = 'thanks. the CI fix is up as #421, can someone review?'
  transcribe('07:41 Maya: released the lock. lag is back to 0', 1.0, 2.6)
  transcribe(`07:42 Sam: ${second}`, 2.6, length)
  return (t) => {
    stars(t)
    time(at(7, 41, 12) + t)
    sam(t >= 1.0, t)
    appear(bot, t, 0, length + 1, 0)
    appear(reaction, t, 0.9, length + 1, 6)
    appear(reply, t, 1.0, length + 1)
    reply.querySelector('.text').textContent = typed(first, t, 1.1, 40)
    appear(later, t, 2.6, length + 1)
    later.querySelector('.text').textContent = typed(second, t, 2.7, 30)
  }
})

// ── 9. Every job, in one list. ─────────────────────────────────────────────
scene('jobs', (root, length) => {
  place(root, '<b>Acme</b> · Jobs')
  const time = clock(root)
  const sam = team(root)
  const win = browser(root)
  win.add('jobs')
  win.show('jobs')
  const caption = captions(root, [
    { at: '', text: "Eight agents you'd otherwise buy one at a time, in one list.", from: 0.1, to: length + 1 },
  ])
  return (t) => {
    win.camera(t, [
      { t: 0, rect: { x: 240, y: 0, w: 1200, h: 586 } },
      { t: length, rect: { x: 270, y: 110, w: 1160, h: 566 } },
    ])
    time(at(7, 45, 2) + t)
    sam(true, t)
    caption(t)
  }
})

// ── 10. The night's bill. Nothing on it is owed to SecondShift. ────────────
scene('receipt', (root, length) => {
  const stars = sky(root, 40)
  place(root, '<b>Acme</b> · Spend')
  const time = clock(root)
  const sam = team(root)
  const rows = receiptRows(config)
  const printer = el('div', 'printer')
  const paper = el('div', 'paper', `<div class="tape">${rows.join('')}</div>`)
  root.append(paper, printer)
  const tape = paper.querySelector('.tape')
  const caption = captions(root, [
    { at: '08:00', text: 'The bill for the night.', from: 0.2, to: length + 1 },
  ])
  return (t) => {
    stars(t)
    // The paper feeds out of the printer while the music clicks, then stops.
    const fed = smooth(ramp(t, 0.25, 3.25))
    paper.style.height = `${fed * tape.offsetHeight}px`
    time(at(8, 0, 0) + t)
    sam(true, t)
    caption(t)
  }
})

// ── 11. The jobs are files in the repository. ──────────────────────────────
const MANIFEST = `<span class="k">version:</span> 1
<span class="k">jobs:</span>
  <span class="k">alert-triage:</span>
    <span class="k">skill:</span> <span class="s">.agents/skills/alert-triage/SKILL.md</span>
    <span class="k">triggers:</span> [webhook]
    <span class="k">notify:</span> [{ <span class="k">binding:</span> alerts-slack }]
  <span class="k">security-regression:</span>
    <span class="k">skill:</span> <span class="s">.agents/skills/security-regression/SKILL.md</span>
    <span class="k">schedule:</span> <span class="s">"0 1 * * *"</span>
    <span class="k">open_issues:</span> true
  <span class="k">ci-failure-review:</span>
    <span class="k">skill:</span> <span class="s">.agents/skills/ci-failure-review/SKILL.md</span>
    <span class="k">schedule:</span> <span class="s">"30 5 * * *"</span>
    <span class="k">open_pull_request:</span> true
  <span class="k">engineering-briefing:</span>
    <span class="k">skill:</span> <span class="s">.agents/skills/engineering-briefing/SKILL.md</span>
    <span class="k">schedule:</span> <span class="s">"0 7 * * 1-5"</span>
    <span class="k">notify:</span> [{ <span class="k">binding:</span> engineering-reports }]
  <span class="c">…</span>`
const SKILLS = [
  'alert-triage',
  'security-regression',
  'ci-failure-review',
  'engineering-briefing',
  'attacker-review',
  'docs-drift',
  'ticket-follow-up',
  'on-call-coverage',
]
const TREE = `<span class="c">.agents/skills/</span>
${SKILLS.map((name, i) => `${i === SKILLS.length - 1 ? '└──' : '├──'} <span class="s">${name}/</span>SKILL.md`).join('\n')}

<span class="c"># From the catalog, or written
# by your team. Plain Markdown.</span>`
scene('files', (root, length) => {
  const stars = sky(root, 40)
  const files = el('div', 'files')
  const left = el('div', 'file', `<header>.secondshift.yaml</header><pre>${MANIFEST}</pre>`)
  const right = el('div', 'file', `<header>Skills</header><pre>${TREE}</pre>`)
  files.append(left, right)
  root.append(files)
  const caption = captions(root, [
    { at: '', text: 'Every job is a skill in your repository and a few lines of YAML.', from: 0.4, to: length + 1 },
  ])
  return (t) => {
    stars(t)
    appear(left, t, 0, length + 1, 30)
    appear(right, t, 0.3, length + 1, 30)
    caption(t)
  }
})

// ── 12. End card. ───────────────────────────────────────────────────────────
scene('end', (root, length) => {
  const stars = sky(root, 90)
  const card = el('div', 'card', `
    <img class="mark" src="mark.svg" alt="" />
    <h1>Give your skills <span>a second shift.</span></h1>
    <div class="terminal"><div class="l1"></div><div class="l2"></div></div>
    <div class="small">Open source · Self-hosted · second-shift.app</div>`)
  root.append(card)
  const [mark, title, terminal, small] = card.children
  const l1 = terminal.querySelector('.l1')
  const l2 = terminal.querySelector('.l2')
  const prompt = '<span class="prompt">$ </span>'
  const cursor = '<span class="cursor"></span>'
  transcribe('Give your skills a second shift. uv tool install secondshift, then secondshift up.', 0.15, length)
  return (t) => {
    stars(t)
    appear(mark, t, 0, length + 1)
    appear(title, t, 0.15, length + 1)
    appear(terminal, t, 0.5, length + 1)
    const a = 'uv tool install secondshift'
    const b = 'secondshift up'
    const typingB = t > 0.7 + a.length / 22 + 0.3
    const blink = Math.floor(t * 2.5) % 2 === 0 ? cursor : ''
    l1.innerHTML = prompt + typed(a, t, 0.7, 22) + (typingB ? '' : blink)
    l2.innerHTML = typingB ? prompt + typed(b, t, 0.7 + a.length / 22 + 0.3, 22) + blink : ''
    appear(small, t, 2.6, length + 1)
  }
})

export function render(t) {
  for (const { from, to, root, update } of scenes) {
    const on = t >= from && t < to
    root.style.display = on ? 'block' : 'none'
    if (on) update(t - from)
  }
}

// Wait for fonts and every screenshot, so the first frame is complete.
await document.fonts.ready
await Promise.all([...document.images].map((img) => img.decode().catch(() => {})))
window.stage = { render, duration: DURATION, fps: FPS, transcript }

const params = new URLSearchParams(location.search)
if (params.has('play')) {
  const begin = performance.now() - Number(params.get('play') || 0) * 1000
  const tick = () => {
    render((performance.now() - begin) / 1000)
    requestAnimationFrame(tick)
  }
  tick()
} else {
  render(Number(params.get('t') ?? 0))
}
window.stage.ready = true
