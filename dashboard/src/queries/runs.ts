import { defineQueryOptions, useMutation, useQueryCache, type QueryCache } from '@pinia/colada'

import { api, data } from '../services/api'
import { startJobRun } from '../services/runs'
import { overviewQuery } from './overview'

export const RECENT_RUNS = 6

/** The newest runs, for Overview. The Runs page pages through its own. */
export const recentRunsQuery = defineQueryOptions({
  key: ['runs', 'recent'],
  query: async () =>
    (await data(api.GET('/api/runs', { params: { query: { page_size: RECENT_RUNS } } }))).items,
})

/** Refetch what a new or finished run shows up in. */
export function runsChanged(cache: QueryCache): Promise<unknown> {
  return Promise.all([
    cache.invalidateQueries({ key: ['runs'] }),
    cache.invalidateQueries({ key: overviewQuery.key }),
  ])
}

/** Run now. While the job has an unfinished run, that run is returned instead. */
export function useStartJobRun() {
  const cache = useQueryCache()
  return useMutation({
    mutation: (jobId: number) => startJobRun(jobId),
    onSettled: () => runsChanged(cache),
  })
}
