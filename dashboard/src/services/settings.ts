import { apiGet, apiPost } from './api'
import type { RunLimitUpdate, WorkspaceSettings } from '../types'

export function fetchSettings(): Promise<WorkspaceSettings> {
  return apiGet<WorkspaceSettings>('/settings')
}

export function saveWorkspaceLimits(values: RunLimitUpdate): Promise<WorkspaceSettings> {
  return apiPost<WorkspaceSettings>('/settings/limits', values)
}
