# Spend

[README](../README.md) · [Control](control.md) · [Models](models.md) · [Configure](server-configuration.md)

Every run has limits on model calls, tool calls, tokens, spend and time. Triggers,
subscription logins and the worker also cap how many runs start. A
[monthly limit](#monthly-limit) caps the workspace's total.

## See what you spend

**Spend** shows what models cost this calendar month and a forecast for the
whole month. Costs are estimated from list prices, so your provider's invoice
is the final figure. The forecast is what you spent so far, plus the rest of
the month at the current pace and today's prices. It is rounded to whole
dollars once it reaches $10. The Overview's **Model spend** shows the last
seven days against the seven days before, and opens **Spend**.

**Day by day** adds up this month's spend one day at a time, with last
month's faint behind it. A dashed line runs from today to the forecast. Early
in a month the forecast rests on few runs, and last month gives it scale. A
line that turns up steeply after today means the coming runs will cost more
than the ones so far, as when a schedule now runs more often. Hover a day to
compare it with the same day last month.

![The Spend page: spent this month and the forecast, the monthly limit, this month's spend day by day beside last month's with a dashed line to the forecast, then each repository's jobs with their spend and forecast for the month, and spend by model](screenshots/control/spend-page.png)

Each job shows what it spent this month and its forecast for the month. The
forecast adds the runs it should make by the end of the month: the runs its
schedule makes, plus runs started by a webhook, **Run now** or MCP at their
pace over the last 30 days. Each costs what the job's recent runs typically
cost (see [Before a run starts](#before-a-run-starts)). Below it, the job
shows what a full month at this pace would cost. The jobs' forecasts and ad
hoc runs add up to the forecast at the top.

- A job with no priced runs yet shows the most it could cost at its spend
  limit, in amber. The forecast leaves it out, and a note says how much such
  jobs could add.
- Runs on a subscription login and runs on a model without a known price have
  no dollar cost. **Not in the totals** counts them when there are any.
- **By model** shows each model provider and model's spend, runs and requests.
- When a sync changed a job's schedule in the last 14 days, its row says what
  a month cost on the schedule before.

A schedule change that raises a job's cost also gets a warning on the job's
page, for example "It now costs about $36 a month, up from $4.80". Pause the
job there, or lower its spend limit, until the change is what you want.

**Most expensive runs** opens **Runs** for the last 30 days, sorted by cost,
where you can see whether the costly runs came close to their limits.

![Runs for the last 7 days sorted by cost: a run that used up its 2M token budget at $5.04, a timed-out run, then Flaky test triage runs](screenshots/control/runs-by-cost.png)

Only runs on an API key have a cost. Subscription runs report tokens, and a
total that leaves some runs out is marked as partial.

## Before a run starts

A job's page shows the most its next run can spend, next to its next and last
run. That is the lower of the spend limit and the token limit at the model's
highest token price, so the run cannot spend more, apart from the one request
that crosses a limit. **Run now** and **Resume job** say the same when
you hover over them.

Once a job has finished runs, its page also shows what a run usually costs,
under **Recent runs**. It reads the last 10 runs that succeeded or failed,
prices every request again at the job's current model, and shows the middle
run and the most expensive one, for example **About $0.42** and **Highest
$0.90 of 8 runs**. A job that changed models shows the new model's prices.
When the most expensive run would reach the spend or token limit, the line
turns amber and names the limit, since a run like it would stop there.
Canceled runs don't count, because they stopped early. **Run now** adds the
usual cost to its hover text. With a model that has no known price, the
estimate counts tokens instead. Jobs on a subscription login show none.

**Models** shows each API key's model with its price per million input and
output tokens, and the most a run can spend at the workspace's limits.

Token and spend limits can't stop a Codex run early, so a Codex key shows prices
but no maximum. Until a scheduled job has finished runs to go by, **Spend** says
**No estimate yet**.

A model without a known price shows **No known price**: only its token limit
applies. A job on a subscription login shows **No extra cost** and the login's
name, because its runs use the plan's allowance, not dollars. The token, time
and tool limits still stop those runs, but the spend limit does not, and
**Run limits** says so under **Spend**.

While a run is going, its cost shows against its spend limit, for example
`$0.42 / $2.00`, and turns amber at 80%.

## Run limits

| Limit | Counts | Default | Server maximum |
| --- | --- | --- | --- |
| Model calls | Requests to the model. The last one writes the report. | 24 | 200 |
| Tool calls | File reads, searches, commands and calls to connected services | 150 | 500 |
| Tokens | Input and output tokens. Cached input counts as a tenth. | 2,000,000 | 20,000,000 |
| Time | From when the run starts. Time in the queue doesn't count. | 15 minutes | 2 hours |
| Spend | Model cost at list price, for runs on an API key | $2.00 | $50.00 |

Owners and admins set limits for the whole workspace on **Settings**. Leave a
field empty to use the server default.

![Workspace Run limits on Settings, with model calls raised to 40 and the rest on server defaults](screenshots/control/workspace-run-limits.png)

Override them for one job at the bottom of its page. A job's limit wins over
the workspace's, and the workspace's over the server default. Nothing can go
above the server maximum. `.secondshift.yaml` cannot set limits.

![A job's Run limits: model and tool calls inherited from the workspace, tokens raised to 4M and time to 30 minutes](screenshots/control/job-run-limits.png)

Under a job's spend limit, a note says what a month costs at the job's recent
pace, and the most it could cost if every run reached the limit.

The spend limit stops the run once its model requests have cost that much.
The request that crosses it still finishes, so a run can go a little over.
SecondShift prices each request from a bundled price list. A model that isn't
on it, such as a local model, has no price, so only the token limit applies to
it. Runs on a subscription login spend the login's allowance, not dollars, so
the spend limit doesn't apply to them.

Higher [effort](models.md#effort) uses more tokens, so a job can reach these
limits sooner.

A run's limits are frozen when it is created. Changing one affects the next
run, not one that is queued or running. Each run's prompt states its limits, so
the agent can size its work.

### When a run reaches a limit

When the agent is down to its last model call or out of tool calls, its tools
are taken away and it writes the report with what it has. That run succeeds,
and its timeline notes that the budget ran out. A run that still goes past a
limit, or reaches its token or spend limit, fails as **Budget used up**. A run past
its time limit fails as **Timed out**. Both keep what the agent wrote so far as
a partial report. A Claude Code or Codex run that has already finished its report
when it turns out to be over its token or spend limit succeeds and keeps it.

The runs list shows each run's usage against its limits, and the cost of runs
on an API key.

![The Runs list: each row shows duration, tokens against the budget, cost and turns, with one run failed as Budget used up and one as Timed out](screenshots/control/runs-limits.png)

A failed run names the limit and links to the job's limits. Hover over the
token count to see every token as the provider reported it.

![A run that failed as Budget used up: 2.1M of a 2M token budget, with a link to change the job's limits and a timeline of tool calls](screenshots/control/run-budget-used-up.png)

## Monthly limit

Owners and admins can set the most the workspace spends in a calendar month,
at the top of **Spend**. There is no limit until someone sets one.
`.secondshift.yaml` cannot set it.

Once this month's spend reaches the limit, runs on an API key don't start:

- **Run now**, new tasks and MCP refuse with the reason.
- A trigger request is refused and listed under **Recent requests**. It is not
  kept for later. Once the limit is raised, send a webhook request again. For a
  pull request, push a new commit or use **Run now**.
- A scheduled run fails right away with the reason, and notifies like any other
  failed run.
- A run still waiting in the queue fails the same way.

Raise or remove the limit to continue at once. Otherwise runs start again when
the next month begins, in the server's time zone.

Runs already going finish, so spend can end a little over the limit. Each of
them still has its own [limits](#run-limits). A Codex run on an API key can go
further over, because Codex reports its cost only when it finishes.

The limit counts the same estimated spend the page shows. These add nothing to
it:

- Runs on a subscription login. They still start when the limit is reached. A
  login has [its own limit](agent-subscriptions.md#limits) on runs per day.
- Models without a known price. Their runs do stop once other spend reaches the
  limit.
- Runs the server has deleted. Servers keep runs for 90 days by default. One
  that keeps them for less than a month
  ([`SECONDSHIFT_RUN_RETENTION_DAYS`](server-configuration.md)) forgets
  spend from earlier in the month, so the limit lets through more.

## Webhook triggers

A webhook trigger starts runs for anyone who holds its secret, so each trigger
has a cap on runs per hour, 10 by default. Owners and admins set it on the job
page, up to the server maximum. Requests over the cap are refused and listed
under **Recent requests**. Pull requests have the same cap, but wait for room
instead.

![A webhook trigger capped at 6 runs per hour, with a refused request listed under Recent requests](screenshots/control/webhook-runs-per-hour.png)

Rotate a webhook's secret if it may have leaked.
Requests that arrive during a run wait in a queue of at most 20 for each job, and
the cap still applies when they start. Schedules can't pile up: a tick is skipped while the job still has a run going.

## Models and subscriptions

- **Allowed models.** A model provider on [Models](models.md) can list the
  models runs may call. The gateway refuses any other model.
- **Subscription logins.** A Claude Code or Codex login can cap how many runs
  use it in a rolling 24 hours. See [subscription limits](agent-subscriptions.md#limits).
  Codex reports tokens only when it finishes, so use the built-in agent when
  you need a strict token cap.
- **Claude Code and Codex on an API key.** The CLI reports the usage and
  SecondShift prices it. Claude Code stops soon after it reaches a token or
  spend limit. Codex can't be stopped by either. See [Agent](models.md#agent).

## What is not capped

Without a [monthly limit](#monthly-limit), total spend is bounded only by each
run's limits, each trigger's runs per hour, the job schedules, and how many runs
the server runs at once. There is no daily limit, and none for a single
repository or job.

SecondShift estimates costs from list prices, so set a spending limit with your
model provider as well.

## Server limits

The server operator sets each limit's default and maximum with environment
variables. Owners choose values up to the maximum.

- **Time**: `SECONDSHIFT_RUN_TIMEOUT_SECONDS`, default 900 seconds, maximum
  7,200.
- **Model calls**: `SECONDSHIFT_AGENT_MAX_TURNS`, default 24, maximum 200.
- **Tool calls**: `SECONDSHIFT_AGENT_MAX_TOOL_CALLS`, default 150, maximum 500.
- **Tokens**: `SECONDSHIFT_MODEL_RUN_TOKEN_BUDGET`, default 2,000,000, maximum
  20,000,000.
- **Spend**: `SECONDSHIFT_RUN_MAX_SPEND_CENTS`, in US cents. Default 200
  ($2.00), maximum 5,000 ($50.00).
- **Webhook runs per hour**: `SECONDSHIFT_TRIGGER_MAX_RUNS_PER_HOUR`, default
  10, maximum 60.

Set a maximum with the same variable plus `_CEILING`, for example
`SECONDSHIFT_AGENT_MAX_TURNS_CEILING`. A maximum is never below its default.
The defaults suit short reviews. The maximums leave room for long jobs, such as an audit, so an owner can raise one
job's limits without a server change. Lower a maximum to stop owners from
choosing long runs. Lowering it later also caps values owners already chose.

`SECONDSHIFT_RUN_CONCURRENCY` caps how many runs each worker runs at once, 2 by
default. Runs past it wait in the queue. The worker's other settings are under
[background work](environment-variables.md#background-work-and-internal-services).
