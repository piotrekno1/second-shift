"""Make the product demo video from the demo workspace.

    uv run python scripts/demo_video/make.py [--skip-build] [--skip-stills]
        [--skip-frames] [--from SECONDS --to SECONDS]

1. Seeds a throwaway database with the Acme night from seed.py.
2. Serves the dashboard and shoots the run page at several moments of the
   run, rewinding it between shots, plus the panels the video zooms into.
3. Renders stage/ frame by frame in headless Chrome at 30 fps.
4. Synthesizes the soundtrack with music.py and encodes an MP4 with ffmpeg.

Output goes to scripts/demo_video/out/. Set NODE to a Node 22 or later and
CHROME to the browser binary if they are not found. Under WSL, NODE can be
Windows' node.exe, which drives Windows' Chrome.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "out"
STAGE = OUT / "stage"
SHOOT = ROOT / "scripts" / "docs_screenshots" / "shoot.mjs"
PORT = 8781
STAGE_PORT = 8790
WSL_NODE = "/mnt/c/Program Files/nodejs/node.exe"
# Moments of the run, in seconds after it started, that the video shows live.
# stage.js lists the same ones.
LIVE = [10, 24, 36, 52, 66, 76, 86, 150]
DONE = 999
PAGE = {"width": 1440, "height": 1000, "scale": 2, "wait": 3000}


def node() -> str:
    if found := os.environ.get("NODE"):
        return found
    return WSL_NODE if Path(WSL_NODE).exists() else "node"


def native(path: Path) -> str:
    """The path as the Node binary sees it, for Windows' node.exe under WSL."""
    if node().endswith(".exe"):
        return subprocess.check_output(["wslpath", "-w", str(path)], text=True).strip()
    return str(path)


def manage(*args: str, stdin: Path | None = None, env: dict | None = None) -> str:
    with open(stdin) if stdin else open(os.devnull) as source:
        return subprocess.run(
            [sys.executable, "manage.py", *args],
            cwd=ROOT,
            stdin=source,
            env={**os.environ, **(env or {})},
            check=True,
            capture_output=True,
            text=True,
        ).stdout


def wait_for(url: str, tries: int = 60) -> None:
    for _ in range(tries):
        try:
            urlopen(url, timeout=2)
            return
        except OSError:
            time.sleep(1)
    raise RuntimeError(f"{url} did not answer")


@contextmanager
def serve(args: list[str], url: str, log: Path) -> Iterator[None]:
    with open(log, "w") as output:
        process = subprocess.Popen(args, cwd=ROOT, stdout=output, stderr=output)
    try:
        wait_for(url)
        yield
    finally:
        process.terminate()
        process.wait()


def sign_in() -> str:
    token = manage(
        "shell",
        "-c",
        "from django.contrib.auth import get_user_model\n"
        "from secondshift.core.signin import make_token\n"
        "print(make_token(get_user_model().objects.get(username='shots')))",
    )
    return f"/sign-in/{token.strip().splitlines()[-1]}/"


def shoot(shots: list[dict], clock: datetime) -> None:
    plan = OUT / "plan.json"
    plan.write_text(
        json.dumps(
            {"clock": clock.isoformat(), "timezone": "Europe/Warsaw", "shots": shots}
        )
    )
    subprocess.run(
        [
            node(),
            native(SHOOT),
            native(plan),
            f"http://127.0.0.1:{PORT}",
            sign_in(),
            native(STAGE / "stills"),
        ],
        check=True,
    )


def at(alert: datetime, hour: int, minute: int) -> str:
    return alert.replace(hour=hour, minute=minute, second=30).isoformat()


def stills(seeded: dict) -> None:
    alert = datetime.fromisoformat(seeded["alert"])
    run, job = seeded["runs"]["triage"], seeded["job"]
    started = alert + timedelta(seconds=3)
    for seconds in [*LIVE, DONE]:
        manage("shell", stdin=HERE / "seed.py", env={"DEMO_AT": str(seconds)})
        if seconds == DONE:
            shots = [
                {
                    "name": "report",
                    "path": f"/runs/{run}",
                    **PAGE,
                    "clip": [0, 0, 1440, 1900],
                    "steps": [{"click": "button", "text": "Show full report"}],
                },
                {
                    "name": "access",
                    "path": f"/jobs/{job}",
                    **PAGE,
                    "selector": "#access",
                },
                {"name": "jobs", "path": "/jobs", **PAGE, "clock": at(alert, 7, 45)},
            ]
            shoot(shots, started + timedelta(seconds=180))
            continue
        name = f"run-{seconds:03d}"
        shots = [{"name": name, "path": f"/runs/{run}", **PAGE}]
        if seconds == LIVE[0]:
            shots.append(
                {
                    "name": "trigger",
                    "path": f"/jobs/{job}",
                    **PAGE,
                    "selector": "#triggers",
                }
            )
        shoot(shots, started + timedelta(seconds=seconds + 1))


def read_seed(lines: list[str]) -> dict:
    """The facts seed.py prints, one `NAME value` line each."""
    values = dict(line.split(" ", 1) for line in lines if line[:1].isupper())
    return {
        "runs": json.loads(values["RUNS"]),
        "job": int(values["JOB"]),
        "bill": json.loads(values["BILL"]),
        "alert": values["ALERT"],
    }


def prepare_stage(seeded: dict) -> None:
    (STAGE / "stills").mkdir(parents=True, exist_ok=True)
    for item in (HERE / "stage").iterdir():
        shutil.copy(item, STAGE / item.name)
    brand = ROOT / "dashboard" / "public"
    shutil.copy(brand / "secondshift-mark.svg", STAGE / "mark.svg")
    shutil.copy(brand / "secondshift-wordmark.svg", STAGE)
    shutil.copytree(brand / "fonts", STAGE / "fonts", dirs_exist_ok=True)
    shutil.copy(ROOT / "docs" / "src" / "lettering.js", STAGE)
    shutil.copy(ROOT / "docs" / "src" / "assets" / "night-shift.webp", STAGE)
    config = {
        "run": seeded["runs"]["triage"],
        "runs": seeded["runs"],
        "bill": seeded["bill"],
        "alert": seeded["alert"],
    }
    (STAGE / "config.json").write_text(json.dumps(config))


def ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    return (
        subprocess.check_output(
            [
                "uv",
                "run",
                "--with",
                "imageio-ffmpeg",
                "python",
                "-c",
                "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())",
            ],
            text=True,
        )
        .strip()
        .splitlines()[-1]
    )


def serve_stage() -> AbstractContextManager[None]:
    return serve(
        [
            sys.executable,
            "-m",
            "http.server",
            str(STAGE_PORT),
            "--bind",
            "127.0.0.1",
            "--directory",
            str(STAGE),
        ],
        f"http://127.0.0.1:{STAGE_PORT}/index.html",
        OUT / "stage.log",
    )


def frames(start: float | None, end: float | None) -> None:
    target = OUT / "frames"
    if start is None:
        shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True, exist_ok=True)
    window = [str(start or 0), str(end or "")]
    with serve_stage():
        subprocess.run(
            [
                node(),
                native(HERE / "render.mjs"),
                f"http://127.0.0.1:{STAGE_PORT}/index.html",
                native(target),
                *window,
            ],
            check=True,
        )


def encode() -> Path:
    subprocess.run(
        [
            "uv",
            "run",
            "--with",
            "numpy",
            "python",
            str(HERE / "music.py"),
            str(HERE / "stage" / "cues.json"),
            str(OUT / "music.wav"),
        ],
        check=True,
    )
    video = OUT / "secondshift-demo.mp4"
    subprocess.run(
        [
            ffmpeg(),
            "-y",
            "-loglevel",
            "error",
            "-framerate",
            "30",
            "-i",
            str(OUT / "frames" / "%05d.jpg"),
            "-i",
            str(OUT / "music.wav"),
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(video),
        ],
        check=True,
    )
    return video


def cut(
    source: Path, parts: list[tuple[float, float]], target: Path, audio: bool
) -> None:
    """Join slices of the video. Each slice is whole bars, so the beat carries on."""
    chains = []
    for i, (start, end) in enumerate(parts):
        chains.append(f"[0:v]trim={start}:{end},setpts=PTS-STARTPTS[v{i}]")
        if audio:
            chains.append(
                f"[0:a]atrim={start}:{end},asetpts=PTS-STARTPTS,"
                f"afade=t=in:d=0.02,afade=t=out:st={end - start - 0.05}:d=0.05[a{i}]"
            )
    inputs = "".join(
        f"[v{i}]" + (f"[a{i}]" if audio else "") for i in range(len(parts))
    )
    chains.append(
        f"{inputs}concat=n={len(parts)}:v=1:a={int(audio)}[v]"
        + ("[a]" if audio else "")
    )
    maps = ["-map", "[v]"] + (["-map", "[a]"] if audio else [])
    subprocess.run(
        [
            ffmpeg(),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-filter_complex",
            ";".join(chains),
            *maps,
            "-c:v",
            "libx264",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            *(["-c:a", "aac", "-b:a", "160k"] if audio else ["-an"]),
            "-movflags",
            "+faststart",
            str(target),
        ],
        check=True,
    )


def cue_seconds(scene: str) -> tuple[float, float]:
    """When a scene starts and ends in the video, in seconds."""
    cues = json.loads((HERE / "stage" / "cues.json").read_text())
    bar = 240 / cues["bpm"]
    start, end = cues["scenes"][scene]
    return start * bar, end * bar


def cuts(video: Path) -> None:
    """A teaser of the night, the refused call and the bill, and a silent loop of
    the refused call for the README."""
    cues = json.loads((HERE / "stage" / "cues.json").read_text())
    bar = 240 / cues["bpm"]
    bars = cue_seconds
    blocked = cues["blocked"] * bar
    cut(
        video,
        [bars("phone"), (blocked, blocked + 2 * bar), bars("receipt"), bars("end")],
        OUT / "secondshift-teaser.mp4",
        audio=True,
    )
    cut(
        video,
        [(blocked - bar / 2, blocked + 2 * bar)],
        OUT / "secondshift-refused-loop.mp4",
        audio=False,
    )


def sheet(times: list[float]) -> Path:
    """One image of the frames at these times, four across, to review a render."""
    picks = OUT / "sheet"
    shutil.rmtree(picks, ignore_errors=True)
    picks.mkdir()
    for i, moment in enumerate(times):
        frame = OUT / "frames" / f"{int(moment * 30) + 1:05d}.jpg"
        shutil.copy(frame, picks / f"{i:02d}.jpg")
    image = OUT / "sheet.jpg"
    rows = -(-len(times) // 4)
    subprocess.run(
        [
            ffmpeg(),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(picks / "%02d.jpg"),
            "-vf",
            f"scale=640:360,tile=4x{rows}",
            "-frames:v",
            "1",
            str(image),
        ],
        check=True,
    )
    return image


def timestamp(seconds: float) -> str:
    minutes, rest = divmod(seconds, 60)
    return f"00:{int(minutes):02d}:{rest:06.3f}"


def captions_file(target: Path) -> None:
    """WebVTT captions from the text the stage showed, at the times it showed it."""
    lines = json.loads((OUT / "frames" / "transcript.json").read_text())
    cues = ["WEBVTT", ""]
    for line in sorted(lines, key=lambda item: item["from"]):
        cues += [
            f"{timestamp(line['from'])} --> {timestamp(line['to'])}",
            line["text"],
            "",
        ]
    target.write_text("\n".join(cues))


def web_copy(source: Path, target: Path, options: list[str]) -> None:
    """A smaller encode for the site to serve."""
    subprocess.run(
        [
            ffmpeg(),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(source),
            *options,
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(target),
        ],
        check=True,
    )


def site() -> None:
    """Copy the poster, captions and share image to the site, and make the upload."""
    assets = ROOT / "docs" / "src" / "assets"
    # The poster is the lock screen after the night, with every notification.
    poster = OUT / "frames" / f"{round(cue_seconds('phone')[1] * 30) - 15:05d}.jpg"
    shutil.copy(poster, assets / "demo-video.jpg")
    captions_file(assets / "demo-video.vtt")
    with serve_stage():
        subprocess.run(
            [
                node(),
                native(HERE / "render.mjs"),
                "--still",
                f"http://127.0.0.1:{STAGE_PORT}/og.html",
                native(assets / "og.png"),
                "1200",
                "630",
            ],
            check=True,
        )
    # The upload for GitHub, which caps videos at 10 MB.
    web_copy(
        OUT / "secondshift-demo.mp4",
        OUT / "secondshift-demo-upload.mp4",
        ["-crf", "26"],
    )
    print(f"Updated the site's video assets in {assets}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skip-build", action="store_true")
    parser.add_argument("--skip-stills", action="store_true")
    parser.add_argument("--skip-frames", action="store_true")
    parser.add_argument("--from", dest="start", type=float)
    parser.add_argument("--to", dest="end", type=float)
    parser.add_argument(
        "--sheet",
        type=float,
        nargs="+",
        metavar="SECONDS",
        help="after rendering, tile the frames at these times into out/sheet.jpg",
    )
    parser.add_argument(
        "--site",
        action="store_true",
        help="copy the poster, captions, share image and loop into docs/src/assets",
    )
    options = parser.parse_args()

    data = OUT / "data"
    os.environ.update(
        SECONDSHIFT_ENV="dev",
        SECONDSHIFT_DATA_DIR=str(data),
        SECONDSHIFT_DATABASE_URL=f"sqlite:///{data}/db.sqlite3",
        SECONDSHIFT_PUBLIC_URL="https://secondshift.acme.example",
        SECONDSHIFT_RUNNER_RUNTIME="runsc",
    )
    seed_file = OUT / "seeded.json"
    if not options.skip_stills:
        if not options.skip_build:
            subprocess.run(
                ["npm", "--prefix", "dashboard", "run", "build"], cwd=ROOT, check=True
            )
        shutil.rmtree(data, ignore_errors=True)
        shutil.rmtree(STAGE, ignore_errors=True)
        data.mkdir(parents=True)
        manage("migrate", "--noinput")
        seeded = read_seed(manage("shell", stdin=HERE / "seed.py").splitlines())
        seed_file.write_text(json.dumps(seeded))
        prepare_stage(seeded)
        with serve(
            [
                sys.executable,
                "manage.py",
                "runserver",
                f"127.0.0.1:{PORT}",
                "--noreload",
            ],
            f"http://127.0.0.1:{PORT}/",
            OUT / "server.log",
        ):
            stills(seeded)
    else:
        prepare_stage(json.loads(seed_file.read_text()))
    if not options.skip_frames:
        frames(options.start, options.end)
    if options.start is None and options.end is None and not options.skip_frames:
        video = encode()
        cuts(video)
        print(f"Made {video}, the teaser and the loop")
    if options.site:
        site()
    if options.sheet:
        print(f"Made {sheet(options.sheet)}")


if __name__ == "__main__":
    main()
