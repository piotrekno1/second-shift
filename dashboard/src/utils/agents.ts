import { countLabel, formatDate } from './format'

const MAX_RUN_CAP = 1000

/** Recent use of a login, against its cap when it has one. */
export function runUsageLabel(recent: number, cap: number | null): string {
  if (cap === null) return `${countLabel(recent, 'run')} in the last 24 hours`
  return `${recent} of ${countLabel(cap, 'run')} in the last 24 hours`
}

export interface ParsedRunCap {
  value: number | null
  problem: string | null
}

/** Read a typed cap. Empty means no cap. */
export function parseRunCap(draft: string): ParsedRunCap {
  const text = draft.trim()
  if (!text) return { value: null, problem: null }
  const value = Number(text)
  if (!Number.isInteger(value) || value < 1 || value > MAX_RUN_CAP) {
    return {
      value: null,
      problem: `Enter a whole number from 1 to ${MAX_RUN_CAP}, or leave it empty for no limit.`,
    }
  }
  return { value, problem: null }
}

export interface CheckedLogin {
  checking: boolean
}

export interface CheckWait {
  pollMs: number
  limitMs: number
  sleep: (ms: number) => Promise<void>
  now: () => number
}

/** A check can take a minute when the runner starts a VM for it. */
export const CHECK_WAIT: CheckWait = {
  pollMs: 2000,
  limitMs: 5 * 60 * 1000,
  sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  now: () => Date.now(),
}

/** Wait for a login's background check to end, and return the login then. */
export async function waitForCheck<T extends CheckedLogin>(
  started: T,
  reload: () => Promise<T | undefined>,
  wait: CheckWait = CHECK_WAIT,
): Promise<T> {
  let login = started
  const deadline = wait.now() + wait.limitMs
  while (login.checking) {
    if (wait.now() >= deadline)
      throw new Error('The check is still running. Look again in a minute.')
    await wait.sleep(wait.pollMs)
    const found = await reload()
    if (!found) throw new Error('This login was removed during the check.')
    login = found
  }
  return login
}

/** Why a queued run waits for its subscription. `until` is null while another run tries it. */
export function usageWaitText(until: string | null): string {
  return until
    ? `The subscription has no usage left. This run starts by itself after ${formatDate(until)}.`
    : 'Waiting for another run to show that the subscription has usage again. This run then starts by itself.'
}

/** What a login without usage left means for runs, and until when. */
export function usagePauseText(until: string, resetKnown: boolean): string {
  const when = formatDate(until)
  const runs = 'Scheduled and triggered runs wait until then. Run now still tries.'
  return resetKnown
    ? `No usage left on the plan until it resets on ${when}. ${runs}`
    : `No usage left on the plan. The provider gave no reset time, so runs try again after ${when}. ${runs}`
}
