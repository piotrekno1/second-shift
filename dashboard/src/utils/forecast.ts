import type { JobForecast, ModelSpend, SpendReport } from '../types'
import { countLabel, formatCost, formatRelative } from './format'

export interface ForecastText {
  /** Short, e.g. "$16.50 a month" or "No extra cost". */
  text: string
  /** How it was worked out. */
  detail: string
  /** Only the worst case is known, so it needs a look. */
  warn?: boolean
}

function nameOfMonth(start: string): string {
  return new Intl.DateTimeFormat('en', { month: 'long', timeZone: 'UTC' }).format(
    // The middle of the month, so no time zone moves it into another one.
    new Date(new Date(start).getTime() + 15 * 86_400_000),
  )
}

/** The calendar month the report covers, e.g. "December". */
export function monthName(report: SpendReport): string {
  return nameOfMonth(report.month_start)
}

/** The month before it, e.g. "November". */
export function lastMonthName(report: SpendReport): string {
  return nameOfMonth(report.previous_month_start)
}

/** The runs a job should make in 30 days, in words. */
export function expectedRuns(job: JobForecast): string {
  const scheduled = Math.round(job.scheduled_runs)
  const other = Math.round(job.triggered_runs)
  if (scheduled && other) return `${countLabel(scheduled, 'scheduled run')} and ${other} other`
  if (scheduled) return countLabel(scheduled, 'scheduled run')
  if (other) return `${countLabel(other, 'run')} at the recent pace`
  return 'Under 1 run'
}

function idleReason(job: JobForecast): string {
  if (job.removed) return "Removed from its repository's configuration"
  if (job.paused) return 'Paused'
  return 'No schedule, and no other runs in 30 days'
}

/**
 * A forecast in round dollars, since cents would claim more than it knows.
 * Under $10 the cents still matter.
 */
export function roughCost(costUsd: number): string {
  if (costUsd < 10) return formatCost(costUsd)
  return `$${Math.round(costUsd).toLocaleString('en')}`
}

/** What the job will cost this month, and how that was worked out. */
export function forecastText(job: JobForecast): ForecastText {
  const runs = expectedRuns(job)
  switch (job.basis) {
    case 'recent':
      return {
        text: `About ${roughCost(job.forecast_usd)}`,
        detail: `About ${roughCost(job.monthly_usd ?? 0)} a month: ${runs}, ${formatCost(job.typical_usd ?? 0)} each`,
      }
    case 'limit':
      return {
        text: `Up to ${roughCost(job.spend_usd + (job.rest_of_month_usd ?? 0))}`,
        detail: 'No priced runs yet, so the total leaves it out',
        warn: true,
      }
    case 'uncapped':
      return {
        text: 'No estimate yet',
        detail: `${runs} a month. Codex’s spend can’t be capped, so set a limit at the provider`,
        warn: true,
      }
    case 'unpriced':
      return { text: 'No known price', detail: `${runs} a month. Only the token limit applies` }
    case 'subscription':
      return { text: 'No extra cost', detail: `${runs} a month on the subscription` }
    default:
      if (job.spend_usd > 0)
        return {
          text: formatCost(job.spend_usd, job.unpriced_runs > 0),
          detail: `${idleReason(job)}, so no more runs`,
        }
      return { text: 'No runs expected', detail: idleReason(job) }
  }
}

/** What the job spent this month. */
export function spentText(job: JobForecast): ForecastText {
  const runs = job.priced_runs + job.subscription_runs
  return {
    text: formatCost(job.spend_usd, job.unpriced_runs > 0),
    detail: runs ? `${countLabel(runs, 'run')} this month` : 'No runs this month',
  }
}

/** The runs the dollar totals leave out, or '' when there are none. */
export function leftOut(report: SpendReport): string {
  const parts = [
    report.unpriced_runs ? `${countLabel(report.unpriced_runs, 'run')} with no known price` : '',
    report.subscription_runs
      ? `${countLabel(report.subscription_runs, 'run')} on a subscription`
      : '',
  ].filter(Boolean)
  return parts.length ? `Leaves out ${parts.join(' and ')}.` : ''
}

/** Jobs only known at their limits, or '' when there are none. */
export function atLimitsNote(report: SpendReport): string {
  if (!report.at_limits_jobs) return ''
  const most = roughCost(report.at_limits_usd)
  const [only] = report.repositories.flatMap((repository) =>
    repository.jobs.filter((job) => job.basis === 'limit'),
  )
  if (report.at_limits_jobs === 1 && only)
    return `${only.job} has no priced runs yet. It could add up to ${most}.`
  return `${countLabel(report.at_limits_jobs, 'job')} have no priced runs yet. They could add up to ${most}.`
}

/** A model's runs and requests, with any it could not price. */
export function modelDetail(row: ModelSpend): string {
  const runs = countLabel(row.runs, 'run')
  // Claude Code and Codex on an API key report a run's total, not its requests.
  const counts = row.requests ? `${runs} · ${countLabel(row.requests, 'request')}` : runs
  return row.unpriced_requests ? `${counts} · ${row.unpriced_requests} with no known price` : counts
}

export interface ScheduleChange {
  /** e.g. "20 hours ago". */
  when: string
  /** 30 days on the new schedule and the old, e.g. "about $36" and "$4.80". */
  after: string
  before: string
  /** It costs more than before. */
  raised: boolean
}

/** How a recent schedule change moved the job's month, or null without one. */
export function scheduleChange(job: JobForecast, now = Date.now()): ScheduleChange | null {
  if (!job.schedule_changed_at || job.previous_monthly_usd === null) return null
  const after = job.monthly_usd ?? 0
  return {
    when: formatRelative(job.schedule_changed_at, now),
    after: `${job.basis === 'limit' ? 'up to' : 'about'} ${roughCost(after)}`,
    before: roughCost(job.previous_monthly_usd),
    raised: after > job.previous_monthly_usd,
  }
}

// describeCron starts with one of these, or with a day or month name that keeps its capital.
const PLAIN_STARTS = /^(Every|Hourly|Daily|Monthly|Weekdays|Weekends)\b/

/** A schedule's description inside a sentence, e.g. "daily at 07:00" or "Mondays at 09:00". */
export function scheduleInSentence(description: string): string {
  if (!description) return 'no schedule'
  return PLAIN_STARTS.test(description)
    ? description[0].toLowerCase() + description.slice(1)
    : description
}

/** The month at this pace and at the most each run can spend, for Run limits. */
export function limitsNote(job: JobForecast, maxPerRunUsd: number | null): string {
  const runs = job.scheduled_runs + job.triggered_runs
  if (runs < 0.5) return ''
  const atLimit = maxPerRunUsd === null ? '' : roughCost(maxPerRunUsd * runs)
  if (job.basis === 'recent') {
    const pace = `About ${roughCost(job.monthly_usd ?? 0)} a month at this pace`
    return atLimit ? `${pace}, at most ${atLimit} at this limit.` : `${pace}.`
  }
  if (job.basis === 'limit' && atLimit)
    return `No priced runs yet. At most ${atLimit} a month at this limit.`
  return ''
}
