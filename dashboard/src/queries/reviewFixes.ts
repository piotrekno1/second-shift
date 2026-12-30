import { defineQueryOptions, useMutation, useQueryCache } from '@pinia/colada'
import { api, data } from '../services/api'
import { Root, runsChanged } from './changes'

export const findingQuery = defineQueryOptions(
  ({ runId, position }: { runId: number; position: number }) => ({
    key: [Root.runs, runId, 'finding', position],
    query: () =>
      data(
        api.GET('/api/runs/{run_id}/findings/{position}', {
          params: { path: { run_id: runId, position } },
        }),
      ),
  }),
)

export function useFixFinding() {
  const cache = useQueryCache()
  return useMutation({
    mutation: ({
      runId,
      position,
      instructions,
    }: {
      runId: number
      position: number
      instructions: string
    }) =>
      data(
        api.POST('/api/runs/{run_id}/findings/{position}/fix', {
          params: { path: { run_id: runId, position } },
          body: { instructions },
        }),
      ),
    onSettled: () => runsChanged(cache),
  })
}
