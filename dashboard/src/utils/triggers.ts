import type { JobTrigger, RunStart, TriggerEvent, TriggerKind } from '../types'

export const TRIGGER_DISPLAY: Record<
  TriggerKind,
  { title: string; usesJobSecret: boolean; enabledDescription: string; requestRule?: string }
> = {
  webhook: {
    title: 'Webhook trigger',
    usesJobSecret: true,
    enabledDescription: 'On. A request with the secret starts a run when the job is ready.',
  },
  github_pull_request: {
    title: 'GitHub pull requests',
    usesJobSecret: false,
    enabledDescription: 'On. Uses the GitHub App webhook.',
    requestRule:
      'Starts a review when a pull request in this repository is opened, reopened, marked ready, or updated on the followed branch.',
  },
}

const STARTED_BY: Record<RunStart, string> = {
  schedule: 'Schedule',
  manual: 'Manual',
  webhook: 'Webhook',
  github_pull_request: 'GitHub pull request',
  mcp: 'MCP client',
}

/** Who started a run: the person when one did, otherwise what started it. */
export function startedByLabel(startedBy: RunStart, person: string | null = null): string {
  if (!person) return STARTED_BY[startedBy]
  return startedBy === 'mcp' ? `${person} via MCP` : person
}

/** One line on the trigger's state, for the panel heading. */
export function triggerState(trigger: JobTrigger): string {
  if (!trigger.declared) return 'Removed from the configuration. Requests are refused.'
  const display = TRIGGER_DISPLAY[trigger.kind]
  if (display.usesJobSecret && !trigger.set_up) return 'Off. Turn it on to get a URL and a secret.'
  if (trigger.enabled) return display.enabledDescription
  return display.usesJobSecret ? 'Off. Requests are refused until you turn it back on.' : 'Off.'
}

/** The Authorization header value a sender should send. */
export function authorizationHeader(secret: string): string {
  return `Bearer ${secret}`
}

/** What the repository's webhook settings do, one sentence each. */
export function triggerRules(trigger: JobTrigger): string[] {
  const rules: string[] = []
  const skip = Object.entries(trigger.skip_when)
  if (skip.length) {
    rules.push(
      `Ignores requests where ${skip.map(([field, value]) => `${field} is ${value}`).join(' and ')}.`,
    )
  }
  if (trigger.repeat_key) {
    rules.push(
      `Ignores a request with the same ${trigger.repeat_key} while its run is going, and for ${trigger.repeat_window} after.`,
    )
  }
  return rules
}

const OUTCOMES: Record<TriggerEvent['outcome'], { status: string; label: string }> = {
  waiting: { status: 'queued', label: 'Waiting' },
  started: { status: 'succeeded', label: 'Started' },
  ignored: { status: 'optional', label: 'Ignored' },
  refused: { status: 'failed', label: 'Refused' },
  superseded: { status: 'optional', label: 'Replaced' },
}

export function eventOutcome(event: TriggerEvent): { status: string; label: string } {
  return OUTCOMES[event.outcome] ?? OUTCOMES.refused
}

/** Read the runs-per-hour field. Empty means the server default. */
export function parseRunsPerHour(
  draft: string,
  maximum: number,
): { value: number | null; problem: string } {
  const text = draft.trim()
  if (!text) return { value: null, problem: '' }
  if (!/^\d+$/.test(text) || Number(text) < 1)
    return { value: null, problem: 'Enter a whole number of at least 1.' }
  if (Number(text) > maximum)
    return { value: null, problem: `This server allows at most ${maximum}.` }
  return { value: Number(text), problem: '' }
}
