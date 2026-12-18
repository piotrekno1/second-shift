import type { RunLimitItem, RunLimitUpdate } from '../types'
import { formatLimit } from './format'

/** Time is edited in minutes and spend in dollars. Everything else as a plain number. */
export function limitScale(item: Pick<RunLimitItem, 'unit'>): number {
  if (item.unit === 'seconds') return 60
  if (item.unit === 'usd_cents') return 100
  return 1
}

export function limitUnitLabel(item: Pick<RunLimitItem, 'unit'>): string {
  if (item.unit === 'seconds') return 'minutes'
  if (item.unit === 'tokens') return 'tokens'
  if (item.unit === 'usd_cents') return 'USD'
  return ''
}

/** A stored value as an owner would type it, e.g. "30" minutes or "2.50" dollars. */
export function limitInput(item: Pick<RunLimitItem, 'unit'>, value: number): string {
  if (item.unit === 'usd_cents')
    return value % 100 === 0 ? String(value / 100) : (value / 100).toFixed(2)
  return String(Math.round(value / limitScale(item)))
}

/** The text an input starts with: empty when this level chose nothing. */
export function limitDraft(item: Pick<RunLimitItem, 'unit' | 'override'>): string {
  return item.override === null ? '' : limitInput(item, item.override)
}

export interface ParsedLimit {
  value: number | null
  problem: string | null
}

/** Read what an owner typed. Empty means "use the inherited value". */
export function parseLimitDraft(
  item: Pick<RunLimitItem, 'unit' | 'minimum' | 'maximum'>,
  draft: string,
): ParsedLimit {
  const text = draft.trim().replace(/[,_\s]/g, '')
  if (!text) return { value: null, problem: null }
  const range = `Between ${formatLimit(item.unit, item.minimum)} and ${formatLimit(item.unit, item.maximum)}.`
  // "-5" is a whole number, just out of range, so it gets the range message.
  const amount = item.unit === 'usd_cents' ? text.replace(/^\$/, '') : text
  if (item.unit === 'usd_cents') {
    if (!/^-?\d+(\.\d{1,2})?$/.test(amount))
      return { value: null, problem: 'Enter an amount in dollars, such as 2.50.' }
  } else if (!/^-?\d+$/.test(amount)) return { value: null, problem: 'Enter a whole number.' }
  const value = Math.round(Number(amount) * limitScale(item))
  if (value < item.minimum || value > item.maximum) return { value: null, problem: range }
  return { value, problem: null }
}

/** Only the limits whose value changed, ready to save. */
export function limitChanges(
  items: RunLimitItem[],
  drafts: Record<string, string>,
): RunLimitUpdate {
  const changes: RunLimitUpdate = {}
  for (const item of items) {
    const parsed = parseLimitDraft(item, drafts[item.key] ?? '')
    if (parsed.problem === null && parsed.value !== item.override) changes[item.key] = parsed.value
  }
  return changes
}
