import { apiPost } from './api'
import type { Job } from '../types'

export function setJobEnabled(jobId: number, enabled: boolean): Promise<Job> {
  return apiPost<Job>(`/jobs/${jobId}/enabled`, { enabled })
}
