import type { SpendCeiling } from '../types'
import { formatCost, formatTokens } from './format'

export interface CeilingText {
  /** Short, e.g. "Up to $2.00", "No known price" or "No extra cost". */
  text: string
  /** Why, with the model and the limit that stops the run. */
  detail: string
  /** What runs the job: the model, or the subscription login. */
  source: string
}

function loginName(ceiling: SpendCeiling): string {
  return ceiling.login ? `the ${ceiling.login} subscription` : 'the subscription'
}

function rates(ceiling: SpendCeiling): string {
  if (ceiling.input_usd_per_million == null || ceiling.output_usd_per_million == null) return ''
  return `${formatCost(ceiling.input_usd_per_million)} input and ${formatCost(ceiling.output_usd_per_million)} output per million tokens`
}

/** The most one run can spend, in words. */
export function ceilingText(ceiling: SpendCeiling): CeilingText {
  const tokens = `${formatTokens(ceiling.token_budget)} token`
  if (ceiling.kind === 'subscription')
    return {
      text: 'No extra cost',
      detail: `Runs use ${loginName(ceiling)}'s allowance, so the spend limit does not apply. The ${tokens} limit stops a run.`,
      source: ceiling.login ? `Uses ${ceiling.login}` : 'Uses a subscription',
    }
  if (ceiling.kind === 'unpriced' || ceiling.max_usd == null)
    return {
      text: 'No known price',
      detail: `${ceiling.model || 'This model'} has no known price, so only the ${tokens} limit stops a run.`,
      source: ceiling.model,
    }
  const most = formatCost(ceiling.max_usd)
  const stop =
    ceiling.limited_by === 'tokens'
      ? `The ${tokens} limit stops a run before the spend limit.`
      : `The spend limit stops a run at ${most}.`
  return {
    text: `Up to ${most}`,
    detail: `${stop} ${ceiling.model}: ${rates(ceiling)}.`,
    source: ceiling.model,
  }
}

/** One sentence for a button's tooltip, or '' when nothing runs jobs. */
export function ceilingSentence(ceiling: SpendCeiling | null | undefined, subject = 'It'): string {
  if (!ceiling) return ''
  if (ceiling.kind === 'subscription')
    return `${subject} uses ${loginName(ceiling)}, at no extra cost.`
  if (ceiling.kind === 'unpriced' || ceiling.max_usd == null)
    return `${ceiling.model || 'The model'} has no known price, so only tokens are limited.`
  return `${subject} can spend up to ${formatCost(ceiling.max_usd)} on ${ceiling.model}.`
}

/** The Models page line under a provider, whose summary already names the model. */
export function modelPriceLine(ceiling: SpendCeiling): string {
  if (ceiling.kind === 'unpriced' || ceiling.max_usd == null)
    return 'No known price. Runs are limited by tokens only.'
  const prices = rates(ceiling)
  return `${prices.charAt(0).toUpperCase()}${prices.slice(1)}. A run can spend up to ${formatCost(ceiling.max_usd)}.`
}

/** Why a limit does not apply to a job's runs, or '' when it does. */
export function spendLimitNote(ceiling: SpendCeiling | null | undefined): string {
  if (ceiling?.kind !== 'subscription') return ''
  return `Does not apply: this job runs on ${loginName(ceiling)}.`
}
