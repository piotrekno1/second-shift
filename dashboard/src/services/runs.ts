import { withWorkspace } from './workspace'
import { api, ApiError, data } from './api'
import type { RunFileName } from '../types'

export interface RunNowResult {
  id: number
  /** False when the job already had a run in progress, so no new one was made. */
  started: boolean
}

/** The pull request to review, and whether to post the review on it. */
export interface RequestedReview {
  pull_request?: number
  comment: boolean
}

/** Run now. While the job has an unfinished run, that run is returned instead. */
export async function startJobRun(jobId: number, review?: RequestedReview): Promise<RunNowResult> {
  try {
    const run = await data(
      api.POST('/api/jobs/{job_id}/run', { params: { path: { job_id: jobId } }, body: review }),
    )
    return { id: run.id, started: true }
  } catch (error) {
    const runId =
      error instanceof ApiError && error.status === 409
        ? (error.payload as { run_id?: unknown } | null)?.run_id
        : undefined
    if (typeof runId === 'number') return { id: runId, started: false }
    throw error
  }
}

/** Submit a task run's task again, as it was first submitted. */
export async function runTaskAgain(runId: number, idempotencyKey: string): Promise<RunNowResult> {
  const result = await data(
    api.POST('/api/runs/{run_id}/again', {
      params: { path: { run_id: runId } },
      body: { idempotency_key: idempotencyKey },
    }),
  )
  return { id: result.run.id, started: result.started }
}

export function runFileUrl(runId: number, name: RunFileName, download = false): string {
  return withWorkspace(`/api/runs/${runId}/files/${name}${download ? '?download=true' : ''}`)
}

export function runChangesUrl(runId: number, download = false): string {
  return withWorkspace(`/api/runs/${runId}/changes${download ? '?download=true' : ''}`)
}

/** Saved files always download, since the agent chose their content. */
export function savedFileUrl(runId: number, name: string): string {
  return withWorkspace(
    `/api/runs/${runId}/saved-files/${name.split('/').map(encodeURIComponent).join('/')}`,
  )
}
