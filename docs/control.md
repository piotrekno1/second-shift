# Control

[README](../README.md) · [Security model](security-model.md) · [Configure](server-configuration.md)

What a job can reach, call and spend is set in four places:

- **[Access](access.md)**: workspaces, who can approve, run, schedule and
  view, and what API tokens can do. Set by workspace owners.
- **[Services](services.md)**: which tools a job may call, and with which
  arguments. Set by workspace owners.
- **[Spend](spend.md)**: limits on model calls, tool calls, tokens, time and
  model spend per run, a monthly limit for the workspace, and limits on run
  frequency and which models can be used. Owners and admins set these within the server's maximums.
- **[Sandbox and compute](sandbox.md)**: what a run's commands can reach, and
  the memory, CPU and images they get. Set by the server operator.

Everything here is set in the dashboard or on the server.
`.secondshift.yaml` can ask for access, but it cannot grant itself access,
pick a credential, change a limit or touch the sandbox. A change applies from
the next run. A run keeps the plan it started with.

## Before you schedule a job

A job with a schedule starts running once its configuration is merged and
synced. Leave `schedule` out until the job is ready. **Pause job** on its page
stops its schedule and triggers at any time.

1. Connect services with the narrowest credential they offer.
2. Allow only the tools jobs need on each connection.
3. Turn on [Require approval for each job](services.md#require-approval-for-each-job)
   for connections that can change data.
4. [Restrict the arguments](services.md#restrict-arguments) that pick a target,
   such as a project or channel.
5. Run the job once with **Run now**. Review its timeline, usage and any
   measured cost against its [run limits](spend.md#run-limits), and adjust
   the limits as needed.
6. Use the job's [recent-run estimate](spend.md#before-a-run-starts) to gauge
   what it will cost at your planned frequency. Then add the schedule or
   trigger to `.secondshift.yaml`. See [Spend](spend.md#see-what-you-spend) for the monthly forecast
   and schedule-change warnings.

## Stop a run

Choose **Stop** on a queued or running run's page. A running run's sandbox is
removed within a few seconds, and the run ends as canceled without a report or
notifications. Owners and admins can stop runs.

For the threat model behind these controls, and the risks they leave, see the
[security model](security-model.md#remaining-risks).
