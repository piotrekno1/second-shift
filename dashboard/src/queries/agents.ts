import { defineQueryOptions, useQueryCache } from '@pinia/colada'

import { api, data } from '../services/api'
import type { AgentConnection, Effort } from '../types'
import { waitForCheck } from '../utils/agents'
import { agentsChanged, Root } from './changes'

/** Subscription logins that can run jobs. */
export const agentLoginsQuery = defineQueryOptions({
  key: [Root.agents],
  query: () => data(api.GET('/api/agent-connections')),
})

/** What runs the workspace's jobs, and what is wrong with it. */
export const agentConfigurationQuery = defineQueryOptions({
  key: [Root.settings, 'agent'],
  query: () => data(api.GET('/api/settings/agent')),
})

export interface AgentLoginInput {
  backend: AgentConnection['backend']
  display_name: string
  auth: string
}

/** Changes to logins and to what runs jobs. Each one refetches run warnings too. */
export function useAgentActions() {
  const cache = useQueryCache()
  const at = (id: number) => ({ params: { path: { connection_id: id } } })
  const changed = () => agentsChanged(cache)

  return {
    async select(key: string): Promise<void> {
      cache.setQueryData(
        agentConfigurationQuery.key,
        await data(api.POST('/api/settings/agent', { body: { key } })),
      )
      await changed()
    },
    async connect(body: AgentLoginInput, id?: number): Promise<AgentConnection> {
      const saved = await data(
        id
          ? api.POST('/api/agent-connections/{connection_id}', { ...at(id), body })
          : api.POST('/api/agent-connections', { body }),
      )
      await changed()
      return saved
    },
    /** Try the login once and wait for the result. A refused sign-in changes what can run jobs. */
    async check(id: number): Promise<AgentConnection> {
      try {
        return await waitForCheck(
          await data(api.POST('/api/agent-connections/{connection_id}/check', at(id))),
          async () =>
            (await data(api.GET('/api/agent-connections'))).find((login) => login.id === id),
        )
      } finally {
        await changed()
      }
    },
    async setRunLimit(id: number, maxRunsPerDay: number | null): Promise<void> {
      await api.POST('/api/agent-connections/{connection_id}/run-limit', {
        ...at(id),
        body: { max_runs_per_day: maxRunsPerDay },
      })
      await changed()
    },
    /** Runs planned from now on use it. A passed check proved the old one, so it is gone. */
    async setModel(id: number, model: string, effort: Effort): Promise<void> {
      await api.POST('/api/agent-connections/{connection_id}/model', {
        ...at(id),
        body: { model, effort },
      })
      await changed()
    },
    async disconnect(id: number): Promise<void> {
      try {
        await api.DELETE('/api/agent-connections/{connection_id}', at(id))
      } finally {
        await changed()
      }
    },
  }
}
