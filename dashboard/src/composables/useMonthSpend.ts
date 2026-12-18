import { onMounted, ref, type Ref } from 'vue'
import { fetchSpend, type SpendScope } from '../services/spend'
import type { SpendReport } from '../types'

/**
 * This month's spend and forecast for a page's repository or job. It is a
 * side note there, so a failed request just leaves it out.
 */
export function useMonthSpend(scope: SpendScope): Ref<SpendReport | null> {
  const report = ref<SpendReport | null>(null)
  onMounted(async () => {
    try {
      report.value = await fetchSpend(scope)
    } catch {
      report.value = null
    }
  })
  return report
}
