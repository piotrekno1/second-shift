import type { SpendCeiling, SpendEstimate } from '../types'
import { formatCost, formatTokens } from './format'

/** Codex says what it used only at the end, so the limits can't stop it. */
const LATE_USAGE =
  'Codex reports usage only when it finishes, so the token and spend limits can’t stop a run early.'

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
      detail: `Runs use ${loginName(ceiling)}'s allowance, so the spend limit does not apply. ${ceiling.enforced ? `The ${tokens} limit stops a run.` : 'Codex reports usage only when it finishes, so the token limit can’t stop a run early.'}`,
      source: ceiling.login ? `Uses ${ceiling.login}` : 'Uses a subscription',
    }
  if (!ceiling.enforced)
    return {
      text: 'No firm limit',
      detail: `${LATE_USAGE} Time and tool call limits do.${rates(ceiling) && ` ${ceiling.model}: ${rates(ceiling)}.`}`,
      source: ceiling.model,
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
  if (!ceiling.enforced) return LATE_USAGE
  if (ceiling.kind === 'unpriced' || ceiling.max_usd == null)
    return `${ceiling.model || 'The model'} has no known price, so only tokens are limited.`
  return `${subject} can spend up to ${formatCost(ceiling.max_usd)} on ${ceiling.model}.`
}

/** The Models page line under a provider, whose summary already names the model. */
export function modelPriceLine(ceiling: SpendCeiling): string {
  if (ceiling.kind === 'unpriced')
    return ceiling.enforced
      ? 'No known price. Runs are limited by tokens only.'
      : 'No known price. Token and spend limits can’t stop a run early.'
  const prices = rates(ceiling)
  const priced = `${prices.charAt(0).toUpperCase()}${prices.slice(1)}.`
  if (!ceiling.enforced) return `${priced} Token and spend limits can’t stop a run early.`
  return ceiling.max_usd == null
    ? priced
    : `${priced} A run can spend up to ${formatCost(ceiling.max_usd)}.`
}

/** Why a limit does not apply to a job's runs, or '' when it does. */
export function spendLimitNote(ceiling: SpendCeiling | null | undefined): string {
  if (ceiling && ceiling.kind !== 'subscription' && !ceiling.enforced)
    return 'Codex reports usage too late for this to stop a run early.'
  if (ceiling?.kind !== 'subscription') return ''
  return `Does not apply: this job runs on ${loginName(ceiling)}.`
}

export interface EstimateText {
  /** The typical run, e.g. "About $0.42" or "About 1.1M tokens". */
  text: string
  /** The highest run, or how few runs the estimate reads. */
  range: string
  /** Which runs, and at what prices. */
  detail: string
  /** The highest run would reach a limit, so a run like it would stop. */
  reachesLimit: boolean
}

function runCount(runs: number): string {
  return runs === 1 ? 'the last finished run' : `the last ${runs} finished runs`
}

function highest(estimate: SpendEstimate, amount: string, limit: string | null): string {
  if (limit)
    return estimate.runs === 1 ? `It would reach the ${limit}` : `Highest would reach the ${limit}`
  return estimate.runs === 1 ? 'From 1 run' : `Highest ${amount} of ${estimate.runs} runs`
}

/** What the next run is likely to cost, from the job's recent runs. */
export function estimateText(estimate: SpendEstimate, ceiling?: SpendCeiling | null): EstimateText {
  // Limits that can't stop a run early are no reason to warn about them.
  const limits = ceiling?.enforced ? ceiling : null
  const budget = limits?.token_budget
  if (estimate.typical_usd == null || estimate.highest_usd == null) {
    const limit =
      budget && estimate.highest_tokens >= budget ? `${formatTokens(budget)} token limit` : null
    return {
      text: `About ${formatTokens(estimate.typical_tokens)} tokens`,
      range: highest(estimate, formatTokens(estimate.highest_tokens), limit),
      detail: `From ${runCount(estimate.runs)}. ${estimate.model || 'This model'} has no known price, so this counts tokens as the token limit does.`,
      reachesLimit: Boolean(limit),
    }
  }
  const most = limits?.max_usd
  const limit = most != null && estimate.highest_usd >= most ? `${formatCost(most)} limit` : null
  const stop = limit
    ? ` At today's prices the highest cost ${formatCost(estimate.highest_usd)}, so the limit would stop a run like it.`
    : ''
  return {
    text: `About ${formatCost(estimate.typical_usd)}`,
    range: highest(estimate, formatCost(estimate.highest_usd), limit),
    detail: `The middle and the highest of ${runCount(estimate.runs)}, priced at ${estimate.model}'s current rates.${stop}`,
    reachesLimit: Boolean(limit),
  }
}

/** One sentence for the Run now tooltip, or '' without recent runs. */
export function estimateSentence(estimate: SpendEstimate | null | undefined): string {
  if (!estimate) return ''
  if (estimate.typical_usd == null) return ''
  return `Recent runs cost about ${formatCost(estimate.typical_usd)}.`
}
