import { Lexer, type Token } from 'marked'
import type { Connection, Run, RunLimitItem } from '../types'

// Dates read in English like the rest of the UI, always with their timezone.
const LOCALE = 'en-GB'

/** The viewer's timezone, e.g. "Europe/Warsaw". */
function viewerTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone
}

/** "23 Oct 2026, 11:59 CEST", in the viewer's zone unless one is given. */
export function formatDate(value: string | null, timeZone?: string): string {
  if (!value) return 'Not yet'
  return new Intl.DateTimeFormat(LOCALE, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
    timeZoneName: 'short',
    timeZone,
  }).format(new Date(value))
}

/** Hover text with the exact instant in UTC, e.g. "2026-10-23 09:59:41 UTC". */
export function utcTitle(value: string | null): string {
  if (!value) return ''
  return `${new Date(value).toISOString().slice(0, 19).replace('T', ' ')} UTC`
}

/** "in 3 days", "2 hours ago", "just now". */
export function formatRelative(value: string | null, now = Date.now()): string {
  if (!value) return 'Not yet'
  const seconds = Math.round((Date.parse(value) - now) / 1000)
  if (Math.abs(seconds) < 45) return 'just now'
  const units: [Intl.RelativeTimeFormatUnit, number][] = [
    ['year', 31_536_000],
    ['month', 2_592_000],
    ['week', 604_800],
    ['day', 86_400],
    ['hour', 3_600],
    ['minute', 60],
  ]
  const [unit, size] = units.find(([, length]) => Math.abs(seconds) >= length) ?? ['minute', 60]
  return new Intl.RelativeTimeFormat('en', { numeric: 'auto' }).format(
    Math.round(seconds / size),
    unit,
  )
}

function clock(value: string, timeZone: string): string {
  return new Intl.DateTimeFormat(LOCALE, {
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
    timeZone,
  }).format(new Date(value))
}

/**
 * A scheduled time in the job's own timezone, so it matches the schedule
 * ("Mondays at 09:00"). Viewers elsewhere also get their local clock time.
 */
export function formatScheduled(
  value: string | null,
  jobTimeZone: string,
  viewerZone = viewerTimeZone(),
): string {
  if (!value) return 'Not scheduled'
  const scheduled = new Intl.DateTimeFormat(LOCALE, {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
    timeZoneName: 'short',
    timeZone: jobTimeZone,
  }).format(new Date(value))
  const local = clock(value, viewerZone)
  return local === clock(value, jobTimeZone) ? scheduled : `${scheduled} · ${local} your time`
}

const DAY_NAMES = [
  'Sundays',
  'Mondays',
  'Tuesdays',
  'Wednesdays',
  'Thursdays',
  'Fridays',
  'Saturdays',
]
const SHORT_DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']
const SHORT_MONTHS = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
]

function expandDays(field: string): number[] | null {
  const days = new Set<number>()
  for (const part of field.split(',')) {
    const range = /^(\d)(?:-(\d))?$/.exec(part)
    if (!range) return null
    const start = Number(range[1])
    const end = range[2] === undefined ? start : Number(range[2])
    if (start > end || end > 7) return null
    for (let day = start; day <= end; day += 1) days.add(day % 7)
  }
  return [...days].sort((a, b) => a - b)
}

/** "0 9 * * 1" → "Mondays at 09:00". Unusual expressions are returned as-is. */
export function describeCron(cron: string): string {
  const fields = cron.trim().split(/\s+/)
  if (fields.length !== 5) return cron
  const [minute, hour, dayOfMonth, month, dayOfWeek] = fields
  const step = /^\*\/(\d+)$/.exec(minute)
  if (step && hour === '*' && dayOfMonth === '*' && month === '*' && dayOfWeek === '*') {
    return `Every ${step[1]} minutes`
  }
  if (!/^\d+$/.test(minute)) return cron
  const mm = minute.padStart(2, '0')
  const hourStep = /^\*\/(\d+)$/.exec(hour)
  if (hourStep && dayOfMonth === '*' && month === '*' && dayOfWeek === '*') {
    const every = hourStep[1] === '1' ? 'Every hour' : `Every ${hourStep[1]} hours`
    return minute === '0' ? every : `${every} at :${mm}`
  }
  if (month !== '*') {
    // Only "these months, on this day, at this time" reads well, as in a quarterly review.
    const months = month.split(',').map(Number)
    const valid = months.every((value) => Number.isInteger(value) && value >= 1 && value <= 12)
    if (!valid || !/^\d+$/.test(hour) || !/^\d+$/.test(dayOfMonth) || dayOfWeek !== '*') return cron
    return `${months.map((value) => SHORT_MONTHS[value - 1]).join(', ')} on day ${dayOfMonth} at ${hour.padStart(2, '0')}:${mm}`
  }
  if (hour === '*' && dayOfMonth === '*' && dayOfWeek === '*') return `Hourly at :${mm}`
  if (!/^\d+$/.test(hour)) return cron
  const time = `${hour.padStart(2, '0')}:${mm}`
  if (dayOfMonth === '*' && dayOfWeek === '*') return `Daily at ${time}`
  if (dayOfWeek === '*' && /^\d+$/.test(dayOfMonth))
    return `Monthly on day ${dayOfMonth} at ${time}`
  if (dayOfMonth !== '*') return cron
  const days = expandDays(dayOfWeek)
  if (!days) return cron
  if (days.join() === '1,2,3,4,5') return `Weekdays at ${time}`
  if (days.join() === '0,6') return `Weekends at ${time}`
  if (days.length === 1) return `${DAY_NAMES[days[0]]} at ${time}`
  return `${days.map((day) => SHORT_DAYS[day]).join(', ')} at ${time}`
}

const TRIGGER_LABELS: Record<string, string> = {
  webhook: 'On webhook',
  github_pull_request: 'On pull requests',
}

/** A job without a schedule starts from its triggers, and otherwise only with Run now. */
export function formatSchedule(
  cron: string,
  timezone: string,
  triggers: readonly string[] = [],
): string {
  if (!cron)
    return triggers.map((kind) => TRIGGER_LABELS[kind] ?? kind).join(' · ') || 'Manual only'
  return `${describeCron(cron)} · ${timezone}`
}

export function jobState(job: {
  cron: string
  enabled: boolean
  removed_at?: string | null
  triggers?: readonly string[]
}): 'enabled' | 'disabled' | 'manual' | 'removed' {
  if (job.removed_at) return 'removed'
  // Nothing starts it but Run now, so there is nothing to pause.
  if (job.enabled && !job.cron && !job.triggers?.length) return 'manual'
  return job.enabled ? 'enabled' : 'disabled'
}

const STATUS_LABELS: Record<string, string> = {
  not_required: 'No access needed',
  manual: 'Manual only',
  enabled: 'Active',
  disabled: 'Paused',
  removed: 'Removed from manifest',
  // Same words the Connections page uses for a binding with no connection.
  unconfigured: 'Not connected',
  // The menu item that leads here is Disconnect.
  revoked: 'Disconnected',
}

const KIND_LABELS: Record<string, string> = {
  notification: 'Notification',
  mcp: 'MCP',
  api: 'API',
  model: 'Model provider',
  source: 'Repository access',
}

/** How a binding or connection kind is named everywhere in the dashboard. */
export function kindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? kind.toUpperCase()
}

/** "an MCP", "a Notification". Acronyms are read letter by letter. */
export function withArticle(label: string): string {
  const acronym = /^[A-Z]{2,}\b/.test(label)
  const vowelSound = acronym ? 'AEFHILMNORSX'.includes(label[0]) : /^[aeiou]/i.test(label)
  return `${vowelSound ? 'an' : 'a'} ${label}`
}

/** A readable label for a status code such as "not_required". */
export function statusLabel(status: string): string {
  const label = STATUS_LABELS[status] ?? status.replace(/[_-]+/g, ' ')
  return label.charAt(0).toUpperCase() + label.slice(1)
}

/** Job-level access status, worded for a pill next to "Enabled". */
export function accessLabel(status: string): string {
  return (
    { pending: 'Needs approval', approved: 'Access approved', denied: 'Access denied' }[status] ??
    statusLabel(status)
  )
}

/** Whether a job's access status needs someone to act. */
export function accessNeedsAction(status: string): boolean {
  return status === 'pending' || status === 'denied'
}

/** Whether a job waits for someone to decide on its access. A denied job was already decided. */
export function awaitsApproval(status: string): boolean {
  return status === 'pending'
}

const PROVIDER_LABELS: Record<string, string> = {
  anthropic: 'Anthropic',
  openai: 'OpenAI',
  openrouter: 'OpenRouter',
  openai_compatible: 'OpenAI-compatible',
  github: 'GitHub',
  sentry: 'Sentry',
  mcp: 'MCP server',
  api: 'HTTP API',
  webhook: 'Webhook',
}

export function providerLabel(provider: string): string {
  return PROVIDER_LABELS[provider] ?? statusLabel(provider)
}

export function countLabel(value: number, singular: string, plural = `${singular}s`): string {
  return `${value} ${value === 1 ? singular : plural}`
}

export function historyLabel(history: number): string {
  if (!history) return 'None'
  return history === 1 ? 'Reads its last report' : `Reads its last ${history} reports`
}

export function titleFromSlug(slug: string): string {
  return slug
    .split('-')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ')
}

export function formatDuration(start: string | null, end: string | null, now = Date.now()): string {
  if (!start) return 'Not started'
  return formatSeconds(Math.max(0, ((end ? Date.parse(end) : now) - Date.parse(start)) / 1000))
}

/** "11:59:41", for timelines whose heading names the zone. */
export function formatTime(value: string, timeZone?: string): string {
  return new Intl.DateTimeFormat(LOCALE, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23',
    timeZone,
  }).format(new Date(value))
}

/** Short name of a zone at a moment, e.g. "CEST" or "GMT-4". */
export function zoneName(value: string, timeZone?: string): string {
  const parts = new Intl.DateTimeFormat(LOCALE, { timeZoneName: 'short', timeZone }).formatToParts(
    new Date(value),
  )
  return parts.find((part) => part.type === 'timeZoneName')?.value ?? ''
}

export function formatBytes(bytes: number | null): string {
  if (bytes === null) return 'Unknown size'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

export function formatTokens(tokens: number): string {
  return new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 }).format(
    tokens,
  )
}

export function formatCost(costUsd: number, partial = false): string {
  const digits = costUsd > 0 && costUsd < 0.01 ? 4 : 2
  return `${partial ? '≥' : ''}$${costUsd.toFixed(digits)}`
}

export interface RunStat {
  key: 'duration' | 'tokens' | 'cost' | 'turns'
  text: string
  title: string
  warn?: boolean
}

type RunStatSource = Pick<
  Run,
  | 'started_at'
  | 'finished_at'
  | 'model_tokens'
  | 'model_input_tokens'
  | 'model_output_tokens'
  | 'model_cost_usd'
  | 'model_cost_partial'
  | 'model_requests'
  | 'max_turns'
> &
  Partial<
    Pick<
      Run,
      | 'token_budget'
      | 'model_usage_source'
      | 'model_cache_read_tokens'
      | 'model_budget_tokens'
      | 'max_spend_cents'
      | 'agent_backend'
    >
  >

/** Comparable numbers for one run, in a fixed order, for list rows. */
export function runStats(run: RunStatSource, now = Date.now()): RunStat[] {
  const stats: RunStat[] = []
  if (run.started_at) {
    stats.push({
      key: 'duration',
      text: formatDuration(run.started_at, run.finished_at, now),
      title: run.finished_at ? 'Time from start to finish' : 'Running for',
    })
  }
  const agentUsage = run.model_usage_source === 'agent'
  if (run.model_tokens || (agentUsage && run.model_tokens === 0)) {
    const budget = run.token_budget ?? null
    // The budget counts cached input as a tenth, so it can be far below all tokens.
    const counted = run.model_budget_tokens ?? run.model_tokens
    const cached = run.model_cache_read_tokens ?? 0
    const source = agentUsage ? 'CLI-reported: ' : ''
    const input = cached
      ? `${formatTokens(run.model_input_tokens - cached)} input · ${formatTokens(cached)} cached input`
      : `${formatTokens(run.model_input_tokens)} input`
    const split = `${source}${input} · ${formatTokens(run.model_output_tokens)} output tokens`
    const counting = cached ? '. Cached input counts as a tenth' : ''
    const amount = budget
      ? `${formatTokens(counted)} / ${formatTokens(budget)} budget`
      : `${formatTokens(run.model_tokens)} tok`
    stats.push({
      key: 'tokens',
      text: agentUsage ? `${amount} reported` : amount,
      title: budget
        ? `${split}. ${counted.toLocaleString('en')} of ${budget.toLocaleString('en')} budget tokens used${counting}`
        : split,
      warn: Boolean(budget && counted >= budget * 0.8),
    })
  }
  if (agentUsage && run.model_tokens == null) {
    stats.push({
      key: 'tokens',
      text: 'Usage unavailable',
      title: 'The CLI did not report token usage',
    })
  }
  const cap = run.max_spend_cents ?? null
  // Runs on an API key have a spend limit. A login's runs never do.
  if (agentUsage && cap === null) {
    stats.push({
      key: 'cost',
      text: 'No extra cost',
      title: "Used the subscription's plan allowance, so the spend limit does not apply",
    })
  } else if (run.model_cost_usd !== null) {
    const spent = formatCost(run.model_cost_usd, run.model_cost_partial)
    const partial = run.model_cost_partial ? '. Some model calls have no known price' : ''
    // Codex reports its cost too late for the limit to stop it.
    const limit = run.agent_backend === 'codex' ? null : cap
    stats.push({
      key: 'cost',
      text: limit ? `${spent} / ${formatCost(limit / 100)}` : spent,
      title: limit
        ? `${spent} of the ${formatCost(limit / 100)} spend limit${partial}`
        : `Model cost${partial}`,
      warn: Boolean(limit && run.model_cost_usd * 100 >= limit * 0.8),
    })
  } else if (run.model_cost_partial) {
    stats.push({
      key: 'cost',
      text: 'No known price',
      title:
        run.agent_backend === 'codex'
          ? 'The model has no known price'
          : 'The model has no known price, so only the token limit applies',
    })
  }
  if (run.model_requests || run.max_turns) {
    const limit = run.max_turns ? `/${run.max_turns}` : ''
    stats.push({
      key: 'turns',
      text: `${run.model_requests}${limit} turns`,
      title: run.max_turns
        ? `${run.model_requests} of ${run.max_turns} allowed model calls`
        : 'Model calls',
      warn: Boolean(run.max_turns && run.model_requests >= run.max_turns * 0.8),
    })
  }
  return stats
}

/** What a list row has room for. The run page also has the limits and turns. */
export function runRowStats(run: RunStatSource, now = Date.now()): string[] {
  const stats: string[] = []
  if (run.started_at) stats.push(formatDuration(run.started_at, run.finished_at, now))
  if (run.model_tokens) stats.push(`${formatTokens(run.model_tokens)} tokens`)
  if (run.model_cost_usd !== null)
    stats.push(formatCost(run.model_cost_usd, run.model_cost_partial))
  return stats
}

const HEADLINE_CHARS = 300

/** Inline Markdown as the text a reader sees. Code keeps every character. */
function plainText(tokens: Token[]): string {
  return tokens
    .map((token) => ('tokens' in token && token.tokens ? plainText(token.tokens) : textOf(token)))
    .join('')
}

function textOf(token: Token): string {
  return 'text' in token ? token.text : token.raw
}

/**
 * The start of a report as one plain line, for a list row to cut where it ends.
 * Lines keep a dot between them, unless the one before ends its sentence.
 */
export function reportHeadline(report: string): string {
  let headline = ''
  for (const line of report.split('\n')) {
    const text = plainText(
      Lexer.lexInline(line.replace(/^\s*(?:#{1,6}|>|[-*+]|\d+[.)])\s+/, '')),
    ).trim()
    // Rules, code fences and table borders say nothing.
    if (!/[\p{L}\p{N}]/u.test(text)) continue
    if (headline) headline += /[.!?:…]$/.test(headline) ? ' ' : ' · '
    headline += text
    if (headline.length >= HEADLINE_CHARS) break
  }
  return headline.length > HEADLINE_CHARS
    ? `${headline.slice(0, HEADLINE_CHARS - 1).trimEnd()}…`
    : headline
}

/** The seven days the overview numbers cover, ending today: "21–27 Oct". */
export function weekRange(now: Date): string {
  const start = new Date(now)
  start.setDate(now.getDate() - 6)
  const month = (date: Date): string =>
    new Intl.DateTimeFormat(LOCALE, { month: 'short' }).format(date)
  if (month(start) === month(now)) return `${start.getDate()}–${now.getDate()} ${month(now)}`
  return `${start.getDate()} ${month(start)} – ${now.getDate()} ${month(now)}`
}

export interface JobOutcomes {
  /** Runs that reached an end state (succeeded, failed or canceled). */
  finished: number
  succeeded: number
  /** 0–1, or null before any run finished. */
  successRate: number | null
  /** Over successful runs only. */
  medianSeconds: number | null
  /** Over successful runs only. */
  averageCostUsd: number | null
  totalCostUsd: number
  /** Oldest first, for left-to-right trend strips. */
  chronological: Run[]
}

export function runSeconds(run: Pick<Run, 'started_at' | 'finished_at'>): number | null {
  if (!run.started_at || !run.finished_at) return null
  return Math.max(0, (Date.parse(run.finished_at) - Date.parse(run.started_at)) / 1000)
}

/** Headline numbers for a job from its recent runs (newest first, as the API sends them). */
export function jobOutcomes(runs: Run[]): JobOutcomes {
  const finished = runs.filter(
    (run) => run.status === 'succeeded' || run.status === 'failed' || run.status === 'canceled',
  )
  const successful = finished.filter((run) => run.status === 'succeeded')
  const succeeded = successful.length
  // Duration and cost describe a real run of the skill, so failed runs
  // (often stopped in seconds) would only distort them.
  const durations = successful
    .map(runSeconds)
    .filter((value): value is number => value !== null)
    .sort((a, b) => a - b)
  const middle = Math.floor(durations.length / 2)
  const median =
    durations.length === 0
      ? null
      : durations.length % 2
        ? durations[middle]
        : (durations[middle - 1] + durations[middle]) / 2
  const totalCostUsd = runs.reduce((sum, run) => sum + (run.model_cost_usd ?? 0), 0)
  const priced = successful.filter((run) => run.model_cost_usd !== null)
  const successfulCost = priced.reduce((sum, run) => sum + (run.model_cost_usd ?? 0), 0)
  return {
    finished: finished.length,
    succeeded,
    successRate: finished.length ? succeeded / finished.length : null,
    medianSeconds: median,
    averageCostUsd: priced.length ? successfulCost / priced.length : null,
    totalCostUsd,
    chronological: [...runs].reverse(),
  }
}

/** "38s", "2m 5s", "1h 30m" from a number of seconds. */
/** "0.4s", "12.3s" or "2m 5s": a step's duration, from milliseconds. */
export function formatMillis(ms: number): string {
  return ms < 10_000 ? `${(ms / 1000).toFixed(1)}s` : formatSeconds(ms / 1000)
}

export function formatSeconds(total: number): string {
  const rounded = Math.round(total)
  const hours = Math.floor(rounded / 3600)
  const minutes = Math.floor((rounded % 3600) / 60)
  if (hours) return `${hours}h ${minutes}m`
  if (minutes) return `${minutes}m ${rounded % 60}s`
  return `${rounded}s`
}

/** A run limit for reading, e.g. "24", "2m tokens", "15 minutes" or "$2.00". */
export function formatLimit(unit: RunLimitItem['unit'], value: number): string {
  if (unit === 'tokens') return `${formatTokens(value)} tokens`
  if (unit === 'usd_cents') return `$${(value / 100).toFixed(2)}`
  if (unit === 'seconds') {
    if (value % 3600 === 0) return countLabel(value / 3600, 'hour')
    if (value % 60 === 0) return countLabel(value / 60, 'minute')
    return countLabel(value, 'second')
  }
  return value.toLocaleString('en')
}

/** A week against the one before. `delta` is empty when there is nothing to compare. */
export interface Trend {
  delta: string
  detail: string
  /** The change is an improvement, so it can be shown in green. */
  good: boolean
}

function weekTrend(
  current: number,
  previous: number,
  none: string,
  noneBefore: string,
  lowerIsBetter: boolean,
): Trend {
  if (previous === 0) return { delta: '', detail: current === 0 ? none : noneBefore, good: false }
  const change = Math.round(((current - previous) / previous) * 100)
  if (change === 0) return { delta: '', detail: 'Same as previous week', good: false }
  return {
    delta: `${change > 0 ? '↑' : '↓'} ${Math.abs(change)}%`,
    detail: 'vs previous week',
    good: lowerIsBetter && change < 0,
  }
}

/** Less spend for the same work is better. */
export function spendTrend(current: number, previous: number): Trend {
  return weekTrend(current, previous, 'No model spend yet', 'No spend the week before', true)
}

/** More or fewer runs is neither good nor bad, so it is never green. */
export function runsTrend(current: number, previous: number): Trend {
  return weekTrend(current, previous, 'No runs yet', 'No runs the week before', false)
}

/** One line that says whether anything needs the reader, without repeating the stat cards. */
export function healthHeadline(
  failingJobs: string[],
  enabledJobs: number,
  nextRun: string | null,
): string {
  if (failingJobs.length === 1) return `${failingJobs[0]} is failing.`
  if (failingJobs.length > 1) return `${failingJobs.length} jobs are failing.`
  if (enabledJobs === 0) return 'No active jobs yet.'
  return nextRun ? `All jobs passing. Next shift ${nextRun}.` : 'All jobs passing.'
}

/** A job's newest run in a few words, for the jobs list. */
export function lastRunLine(run: { status: string; at: string } | null, now = Date.now()): string {
  if (!run) return 'Never run'
  if (run.status === 'running') return 'Running now'
  if (run.status === 'queued') return 'Run queued'
  return `Last run ${statusLabel(run.status).toLowerCase()} ${formatRelative(run.at, now)}`
}

/** Shapes typed text into a binding name: lowercase, numbers, single dashes.
 *  A trailing dash is kept so people can keep typing. */
export function typingBinding(value: string): string {
  return value
    .toLowerCase()
    .replace(/[\s_]+/g, '-')
    .replace(/[^a-z0-9-]/g, '')
    .replace(/-{2,}/g, '-')
    .replace(/^-/, '')
}

/** The finished binding name, without a trailing dash. */
export function finishedBinding(value: string): string {
  return typingBinding(value).replace(/-+$/, '')
}

/** A token expiring within this many days gets a warning. */
const TOKEN_WARNING_DAYS = 14

/** How a repository source reaches GitHub. */
export function sourceAuthLabel(auth: string | undefined): string {
  return auth === 'token' ? 'Personal token' : 'GitHub App'
}

/** Revoked or expired: saving needs a new secret, and the button says Reconnect. */
export function needsReconnect(connection: Pick<Connection, 'status'> | null | undefined): boolean {
  return Boolean(connection) && connection?.status !== 'connected'
}

export function expiresSoon(expiresAt: string | null, now: number = Date.now()): boolean {
  if (!expiresAt) return false
  return new Date(expiresAt).getTime() - now < TOKEN_WARNING_DAYS * 24 * 60 * 60 * 1000
}

/** A tool name in parts that each end after an underscore, so it wraps there. */
export function nameParts(tool: string): string[] {
  return tool.split(/(?<=_)/)
}
