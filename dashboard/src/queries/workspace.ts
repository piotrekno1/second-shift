import { defineQueryOptions, useQueryCache } from '@pinia/colada'

import { api, data } from '../services/api'
import { monthlyLimitChanged, Root } from './changes'

/** Server settings, run limits and runners for the current workspace. */
export const settingsQuery = defineQueryOptions({
  key: [Root.settings],
  query: () => data(api.GET('/api/settings')),
})

export const membersQuery = defineQueryOptions({
  key: [Root.members],
  query: () => data(api.GET('/api/members')),
})

/** Invites in the current workspace that can still be accepted. Owners only. */
export const invitesQuery = defineQueryOptions({
  key: [Root.invites],
  query: () => data(api.GET('/api/invites')),
})

/** The signed-in person's own tokens, across all their workspaces. */
export const apiTokensQuery = defineQueryOptions({
  key: [Root.apiTokens],
  query: () => data(api.GET('/api/account/api-tokens')),
})

/** Every workspace the person belongs to, the first one joined first. */
export const workspacesQuery = defineQueryOptions({
  key: [Root.workspaces],
  query: () => data(api.GET('/api/workspaces')),
})

/** One repository or one job instead of the whole workspace. */
export interface SpendScope {
  repository_id?: number
  job_id?: number
}

/** This month's model spend and forecast. Null without a workspace. */
export const spendQuery = defineQueryOptions((scope: SpendScope) => ({
  key: [Root.spend, scope],
  query: () => data(api.GET('/api/spend', { params: { query: scope } })),
}))

/** Sets the most the workspace spends in a month, in US cents. Null removes the limit. */
export function useMonthlyLimit(): (cents: number | null) => Promise<void> {
  const cache = useQueryCache()
  return async (cents) => {
    await api.POST('/api/settings/monthly-limit', { body: { monthly_limit_cents: cents } })
    await monthlyLimitChanged(cache)
  }
}
