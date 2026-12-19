import { useQuery } from '@pinia/colada'
import { computed, type Ref } from 'vue'
import { spendQuery, type SpendScope } from '../queries/workspace'
import type { SpendReport } from '../types'

/**
 * This month's spend and forecast for a page's repository or job. It is a
 * side note there, so a failed request just leaves it out.
 */
export function useMonthSpend(scope: SpendScope): Ref<SpendReport | null> {
  const { data } = useQuery(spendQuery(scope))
  return computed(() => data.value ?? null)
}
