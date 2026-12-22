import { defineQueryOptions, useMutation, useQueryCache, type QueryCache } from '@pinia/colada'

import { api, data } from '../services/api'
import { startJobRun, type RequestedReview } from '../services/runs'
import type { Run, RunFileName, RunPage, RunQuery } from '../types'
import { Root, runsChanged } from './changes'

export const RECENT_RUNS = 6

/** The query a list sends. Empty filters, the first page and the default sort are left out. */
export function runParams(query: RunQuery) {
  return {
    q: query.q?.trim() || undefined,
    status: query.status ? [query.status] : undefined,
    job_id: query.job_id || undefined,
    repository_id: query.repository_id || undefined,
    period: query.period || undefined,
    sort: query.sort && query.sort !== 'newest' ? query.sort : undefined,
    page: query.page && query.page > 1 ? query.page : undefined,
    page_size: query.page_size || undefined,
  }
}

/** Show a run Overview has not fetched yet at the top of its recent runs. */
export function showNewRun(cache: QueryCache, run: Run): void {
  cache.setQueryData(recentRunsQuery.key, (items: Run[] | undefined) =>
    [run, ...(items ?? []).filter((item) => item.id !== run.id)].slice(0, RECENT_RUNS),
  )
}

/** One page of runs. The last page stays shown while the next one loads. */
export const runsQuery = defineQueryOptions((query: RunQuery) => ({
  key: [Root.runs, 'list', runParams(query)],
  query: async () =>
    (await data(api.GET('/api/runs', { params: { query: runParams(query) } }))) as RunPage,
  placeholderData: (previous: RunPage | undefined) => previous,
}))

/** The newest runs, for Overview. The Runs page pages through its own. */
export const recentRunsQuery = defineQueryOptions({
  key: [Root.runs, 'recent'],
  query: async () =>
    (await data(api.GET('/api/runs', { params: { query: { page_size: RECENT_RUNS } } }))).items,
})

export const runQuery = defineQueryOptions((runId: number) => ({
  key: [Root.runs, runId],
  query: () => data(api.GET('/api/runs/{run_id}', { params: { path: { run_id: runId } } })),
}))

/** A run's input or full report, as text. */
export const runFileQuery = defineQueryOptions(
  ({ runId, name }: { runId: number; name: RunFileName }) => ({
    key: [Root.runs, runId, 'files', name],
    query: async () =>
      (await data(
        api.GET('/api/runs/{run_id}/files/{name}', {
          params: { path: { run_id: runId, name } },
          headers: { Accept: 'text/plain' },
          parseAs: 'text',
        }),
      )) as string,
  }),
)

/** Run now. While the job has an unfinished run, that run is returned instead. */
export function useStartJobRun() {
  const cache = useQueryCache()
  return useMutation({
    mutation: ({ jobId, review }: { jobId: number; review?: RequestedReview }) =>
      startJobRun(jobId, review),
    onSettled: () => runsChanged(cache),
  })
}
