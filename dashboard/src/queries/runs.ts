import { defineQueryOptions, useMutation, useQueryCache } from '@pinia/colada'

import { api, data } from '../services/api'
import { startJobRun } from '../services/runs'
import { Root, runsChanged } from './changes'

export const RECENT_RUNS = 6

/** The newest runs, for Overview. The Runs page pages through its own. */
export const recentRunsQuery = defineQueryOptions({
  key: [Root.runs, 'recent'],
  query: async () =>
    (await data(api.GET('/api/runs', { params: { query: { page_size: RECENT_RUNS } } }))).items,
})

/** Run now. While the job has an unfinished run, that run is returned instead. */
export function useStartJobRun() {
  const cache = useQueryCache()
  return useMutation({
    mutation: (jobId: number) => startJobRun(jobId),
    onSettled: () => runsChanged(cache),
  })
}
