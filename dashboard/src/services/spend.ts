import { apiGet } from './api'
import type { SpendReport } from '../types'

/** This month's model spend and forecast. Null without a workspace. */
export function fetchSpend(): Promise<SpendReport | null> {
  return apiGet<SpendReport | null>('/spend')
}
