import { apiGet } from './api'
import type { SpendReport } from '../types'

/** One repository or one job instead of the whole workspace. */
export interface SpendScope {
  repository_id?: number
  job_id?: number
}

/** This month's model spend and forecast. Null without a workspace. */
export function fetchSpend(scope: SpendScope = {}): Promise<SpendReport | null> {
  const query = new URLSearchParams(
    Object.entries(scope).map(([key, value]) => [key, String(value)]),
  ).toString()
  return apiGet<SpendReport | null>(query ? `/spend?${query}` : '/spend')
}
