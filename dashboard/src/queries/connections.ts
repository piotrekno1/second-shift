import { defineQueryOptions } from '@pinia/colada'

import { api, data } from '../services/api'
import { Root } from './changes'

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
