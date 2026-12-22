import { defineQueryOptions } from '@pinia/colada'

import { api, data, type PostBody } from '../services/api'
import type { CapabilityNeed } from '../types'
import { awaitsDecision } from '../utils/connectionRow'
import { Root } from './changes'
import type { GrantReview } from './jobs'

export const connectionsQuery = defineQueryOptions({
  key: [Root.connections],
  query: () => data(api.GET('/api/connections')),
})

/** What the workspace's jobs ask for, by binding. */
export const needsQuery = defineQueryOptions({
  key: [Root.needs],
  query: () => data(api.GET('/api/capability-needs')),
})

/** Built-in MCP servers. Fixed by the server, so loaded once. */
export const mcpProvidersQuery = defineQueryOptions({
  key: [Root.mcpProviders],
  query: () => data(api.GET('/api/connections/mcp-providers')),
  staleTime: Infinity,
})

// The calls below change connections. Callers refetch with connectionsChanged.

const at = (connectionId: number) => ({ params: { path: { connection_id: connectionId } } })

export const fetchWebhookSample = () => data(api.GET('/api/connections/webhook/sample'))

export const createWebhook = (body: PostBody<'/api/connections/webhook'>) =>
  data(api.POST('/api/connections/webhook', { body }))

export const updateWebhook = (
  connectionId: number,
  body: PostBody<'/api/connections/{connection_id}/webhook'>,
) => data(api.POST('/api/connections/{connection_id}/webhook', { ...at(connectionId), body }))

export type ModelProviderInput = PostBody<'/api/connections/model'>

export const createModelProvider = (body: ModelProviderInput) =>
  data(api.POST('/api/connections/model', { body }))

export const updateModelProvider = (
  connectionId: number,
  body: PostBody<'/api/connections/{connection_id}/model'>,
) => data(api.POST('/api/connections/{connection_id}/model', { ...at(connectionId), body }))

/** The models a provider offers, with the key typed in or the one already saved. */
export const discoverModels = (body: ModelProviderInput, connectionId?: number) =>
  data(
    connectionId
      ? api.POST('/api/connections/{connection_id}/model/models', { ...at(connectionId), body })
      : api.POST('/api/connections/model/models', { body }),
  )

export const updateAttribution = (connectionId: number, attribution: boolean) =>
  data(
    api.POST('/api/connections/{connection_id}/attribution', {
      ...at(connectionId),
      body: { attribution },
    }),
  )

export const revokeConnection = (connectionId: number) =>
  data(api.POST('/api/connections/{connection_id}/revoke', at(connectionId)))

export const deleteConnection = (connectionId: number) =>
  api.DELETE('/api/connections/{connection_id}', at(connectionId))

export const testConnection = (connectionId: number) =>
  data(api.POST('/api/connections/{connection_id}/test', at(connectionId)))

/** Decides for every job still waiting on this binding. Earlier decisions stay. */
export async function reviewNeed(
  need: CapabilityNeed,
  connectionId: number,
  decision: GrantReview['decision'],
): Promise<void> {
  for (const job of need.jobs.filter(awaitsDecision)) {
    // allowed_tools is omitted so each job is granted exactly the tools it requested.
    await api.POST('/api/jobs/{job_id}/capabilities/{capability_id}/grant', {
      params: { path: { job_id: job.job_id, capability_id: job.capability_id } },
      body: { decision, connection_id: connectionId },
    })
  }
}

export const createMCPConnection = (body: PostBody<'/api/connections/mcp'>) =>
  data(api.POST('/api/connections/mcp', { body }))

export const updateMCPConnection = (
  connectionId: number,
  body: PostBody<'/api/connections/{connection_id}/mcp'>,
) => data(api.POST('/api/connections/{connection_id}/mcp', { ...at(connectionId), body }))

/** Whether a server offers sign-in, and which scopes it lists. */
export const inspectMCPServer = (provider: string, settings: Record<string, string>) =>
  data(api.POST('/api/connections/mcp/inspect', { body: { provider, settings } }))

/** Returns the address to send the browser to. The server redirects back to Connections. */
export async function startMCPSignIn(
  body: PostBody<'/api/connections/mcp/oauth/start'>,
): Promise<string> {
  return (await data(api.POST('/api/connections/mcp/oauth/start', { body }))).authorize_url
}

export const inspectAPISpec = (body: PostBody<'/api/connections/api/inspect'>) =>
  data(api.POST('/api/connections/api/inspect', { body }))

export const createAPIConnection = (body: PostBody<'/api/connections/api'>) =>
  data(api.POST('/api/connections/api', { body }))

export const updateAPIConnection = (
  connectionId: number,
  body: PostBody<'/api/connections/{connection_id}/api'>,
) => data(api.POST('/api/connections/{connection_id}/api', { ...at(connectionId), body }))
