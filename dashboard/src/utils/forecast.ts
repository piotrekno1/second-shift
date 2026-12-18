import type { JobForecast, ModelSpend, SpendReport } from '../types'
import { countLabel, formatCost } from './format'

export interface ForecastText {
  /** Short, e.g. "$16.50 a month" or "No extra cost". */
  text: string
  /** How it was worked out. */
  detail: string
  /** Only the worst case is known, so it needs a look. */
  warn?: boolean
}

/** The calendar month the report covers, e.g. "December". */
export function monthName(report: SpendReport): string {
  return new Intl.DateTimeFormat('en', { month: 'long', timeZone: 'UTC' }).format(
    // The middle of the month, so no time zone moves it into another one.
    new Date(new Date(report.month_start).getTime() + 15 * 86_400_000),
  )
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

/** What the job will cost in 30 days at its current pace. */
export function forecastText(job: JobForecast): ForecastText {
  const runs = expectedRuns(job)
  switch (job.basis) {
    case 'recent':
      return {
        text: `${formatCost(job.monthly_usd ?? 0)} a month`,
        detail: `${runs}, about ${formatCost(job.typical_usd ?? 0)} each`,
      }
    case 'limit':
      return {
        text: `Up to ${formatCost(job.monthly_usd ?? 0)} a month`,
        detail: `No priced runs yet. ${runs} at the spend limit`,
        warn: true,
      }
    case 'unpriced':
      return { text: 'No known price', detail: `${runs}. Only the token limit applies` }
    case 'subscription':
      return { text: 'No extra cost', detail: `${runs} on the subscription` }
    default:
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
  const most = formatCost(report.at_limits_usd)
  if (report.at_limits_jobs === 1)
    return `1 job has no priced runs yet, so the forecast leaves it out. At the spend limit, it could add up to ${most} more this month.`
  return `${report.at_limits_jobs} jobs have no priced runs yet, so the forecast leaves them out. At the spend limit, they could add up to ${most} more this month.`
}

/** A model's runs and requests, with any it could not price. */
export function modelDetail(row: ModelSpend): string {
  const counts = `${countLabel(row.runs, 'run')} · ${countLabel(row.requests, 'request')}`
  return row.unpriced_requests ? `${counts} · ${row.unpriced_requests} with no known price` : counts
}
