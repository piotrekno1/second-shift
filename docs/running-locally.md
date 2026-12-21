# Run locally

[README](../README.md) · [Quickstart](https://second-shift.app/docs/quickstart/) · [Deploy](production-deployment.md)

`secondshift up` runs SecondShift on one machine for one person. This page
covers the commands, logs and upgrades for that setup. To try it for the first
time, start with the [quickstart](https://second-shift.app/docs/quickstart/).

## Start and sign in

`secondshift up` opens your dashboard. With `--no-browser`, or when no browser
is available, it prints a one-time sign-in link instead:

```text
SecondShift is running at http://127.0.0.1:8000
Sign in with this link (valid for 15 minutes):
  http://127.0.0.1:8000/sign-in/<one-time-token>/

Keep this terminal open. Press Ctrl+C to stop.
Logs: secondshift logs --follow
```

`secondshift up` turns on [subscriptions](agent-subscriptions.md) and
downloads the Claude Code and Codex images on its first start, about 7 GB
together. To start without them, run `secondshift up --no-agents`.

## Commands

```bash
secondshift status                  # Dashboard address and service health
secondshift login                   # New one-time sign-in link
secondshift logs                    # Recent service logs
secondshift logs --follow           # Stream logs until Ctrl+C
secondshift logs --service worker   # Logs for one service
secondshift up --debug              # Also print logs in the terminal
secondshift up --port 8080          # Use another dashboard port
secondshift up --no-agents          # Start without subscriptions
```

## Logs and data

SecondShift keeps its data in the folder printed at startup, by default
`~/.secondshift`. Service logs live in `logs` inside it. Each service keeps up
to four files of about 2 MiB. Sign-in links are not written to these logs.

## Upgrade

Run `uv tool upgrade secondshift`, then `secondshift up`. Read the
[release notes](https://github.com/piotrekno1/second-shift/releases) first.

Upgrading from beta 7 or earlier? Durable workflows now use their own SQLite
file, `workflows.sqlite3`, in the data folder. To keep queued runs and their
history, stop SecondShift and copy the database before you start the new
version:

```bash
cd ~/.secondshift && sqlite3 secondshift.sqlite3 ".backup workflows.sqlite3"
```

Skip this if `workflows.sqlite3` already exists. See the
[beta 8 release notes](https://github.com/piotrekno1/second-shift/releases/tag/v0.1.0b8).
