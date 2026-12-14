# Demo video

A scripted, reproducible product video: one night of a team that sleeps
through it while four jobs do the work that would otherwise take four separate
tools. A security review files issues, an alert triage traces an
incident, a CI job opens a draft fix and a briefing goes to Slack. Then the
night's bill prints: 70 cents in model tokens, paid to the team's provider.

```sh
uv run python scripts/demo_video/make.py
```

It writes three files to `scripts/demo_video/out/`:

- `secondshift-demo.mp4`: the full video, 70 s, 1920×1080, 30 fps.
- `secondshift-teaser.mp4`: 27.5 s for social posts. It joins the cold open,
  the refused call, the bill and the end card.
- `secondshift-refused-loop.mp4`: 6 s, silent, for a README or a landing page
  loop.

With `--site` it also updates the landing page's assets in `docs/src/assets/`:
the video's poster and captions, the share image (`stage/og.html`) and a
smaller copy of the loop. It also writes `out/secondshift-demo-upload.mp4`, an
encode under GitHub's 10 MB limit. GitHub hosts the video: drag that file into
any issue or pull request comment, then put the link it gives in
`docs/src/pages/index.astro`, `docs/src/content/docs/docs/overview.md` and the
top-level README.

## How it works

1. `seed.py` fills a throwaway SQLite database with the demo workspace. Acme's
   platform team runs an events pipeline with eight jobs. Overnight, four run: a
   security review at 01:00, the alert triage when Grafana calls its webhook at
   03:14, a CI failure review at 05:30 and a briefing at 07:00. Each has its
   report, timeline, deliveries and model spend, and the receipt adds up that
   spend. Every name is made up.
2. The run is shot live. With `DEMO_AT=<seconds>`, `seed.py` puts the run back
   to that moment, still running, with only the steps it had taken by then.
   `make.py` shoots the run page at each moment with the docs screenshot
   shooter, with the browser's clock set to that moment.
3. `stage/` composes the video. `stage.js` draws each frame as a function of
   time, with dashboard screenshots in a moving camera, captions, the phone,
   the chat and the end card. `render.mjs` steps through it in headless Chrome
   and saves every frame, so pacing never depends on how fast anything ran.
4. `music.py` synthesizes the soundtrack, so it needs no licence. Scenes and
   music share the bar grid in `stage/cues.json`, so every cut lands on the
   beat.

## Changing it

- To change wording, timing or the camera, edit `stage/stage.js`. To see one
  moment, serve `out/stage/` and open `index.html?t=25`. `?play` plays it in
  real time, without sound.
- To move a scene, change its bars in `stage/cues.json`. The music follows.
- To re-render after a stage change without reshooting the dashboard:

  ```sh
  uv run python scripts/demo_video/make.py --skip-stills
  ```

- To render a slice, pass `--from 17.5 --to 30`. To review a render, pass
  `--sheet 2 12 25 40` for a tile of those moments in `out/sheet.jpg`.
- After a dashboard change, run it in full, or with `--skip-build` if the
  dashboard is already built.

Under WSL, `make.py` uses Windows' `node.exe`, which drives Windows' Chrome.
Elsewhere it uses `node` and finds Chrome in the usual place. Set `NODE` or
`CHROME` to override. ffmpeg comes from `imageio-ffmpeg` if it is not
installed.
