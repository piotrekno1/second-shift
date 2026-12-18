import { defineQueryOptions, useMutation, useQueryCache, type QueryCache } from '@pinia/colada'

import { api, data } from '../services/api'
import type { components } from '../generated/api'
import type { RunLimitUpdate } from '../types'
import { needsQuery } from './connections'
import { overviewQuery } from './overview'

export const jobsQuery = defineQueryOptions({
  key: ['jobs'],
  query: () => data(api.GET('/api/jobs')),
})

export const jobQuery = defineQueryOptions((jobId: number) => ({
  key: ['jobs', jobId],
  query: () => data(api.GET('/api/jobs/{job_id}', { params: { path: { job_id: jobId } } })),
}))

/** Refetch what a job's state shows up in: job lists and pages, Overview counts, and needs. */
export function jobsChanged(cache: QueryCache): Promise<unknown> {
  return Promise.all([
    cache.invalidateQueries({ key: jobsQuery.key }),
    cache.invalidateQueries({ key: overviewQuery.key }),
    cache.invalidateQueries({ key: needsQuery.key }),
  ])
}

/** Pause or resume a job's schedule. */
export function useSetJobEnabled() {
  const cache = useQueryCache()
  return useMutation({
    mutation: ({ jobId, enabled }: { jobId: number; enabled: boolean }) =>
      data(
        api.POST('/api/jobs/{job_id}/enabled', {
          params: { path: { job_id: jobId } },
          body: { enabled },
        }),
      ),
    onSettled: () => jobsChanged(cache),
  })
}

/** Change a job's run limits. The answer is the job page itself. */
export function useSaveJobLimits() {
  const cache = useQueryCache()
  return useMutation({
    mutation: ({ jobId, values }: { jobId: number; values: RunLimitUpdate }) =>
      data(
        api.POST('/api/jobs/{job_id}/limits', {
          params: { path: { job_id: jobId } },
          body: values,
        }),
      ),
    onSuccess: (job) => cache.setQueryData(jobQuery(job.id).key, job),
  })
}

export type GrantReview = components['schemas']['GrantDecisionSchema']

/** Approve or deny one binding of a job. */
export function useReviewGrant() {
  const cache = useQueryCache()
  return useMutation({
    mutation: ({
      jobId,
      capabilityId,
      review,
    }: {
      jobId: number
      capabilityId: number
      review: GrantReview
    }) =>
      data(
        api.POST('/api/jobs/{job_id}/capabilities/{capability_id}/grant', {
          params: { path: { job_id: jobId, capability_id: capabilityId } },
          body: review,
        }),
      ),
    onSettled: () => jobsChanged(cache),
  })
}
