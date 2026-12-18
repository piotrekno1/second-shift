import { api, data } from '../services/api'
import type { TriggerKind } from '../types'

// A job's webhook and MCP triggers. The panel keeps its own list, so these are plain calls.

const at = (jobId: number, kind: TriggerKind) => ({ params: { path: { job_id: jobId, kind } } })

export const fetchJobTriggers = (jobId: number) =>
  data(api.GET('/api/jobs/{job_id}/triggers', { params: { path: { job_id: jobId } } }))

export const setTriggerEnabled = (jobId: number, kind: TriggerKind, enabled: boolean) =>
  data(
    api.POST('/api/jobs/{job_id}/triggers/{kind}/enabled', {
      ...at(jobId, kind),
      body: { enabled },
    }),
  )

export const rotateTriggerSecret = (jobId: number, kind: TriggerKind) =>
  data(api.POST('/api/jobs/{job_id}/triggers/{kind}/rotate', at(jobId, kind)))

export const setTriggerRunsPerHour = (
  jobId: number,
  kind: TriggerKind,
  runsPerHour: number | null,
) =>
  data(
    api.POST('/api/jobs/{job_id}/triggers/{kind}/limit', {
      ...at(jobId, kind),
      body: { runs_per_hour: runsPerHour },
    }),
  )
