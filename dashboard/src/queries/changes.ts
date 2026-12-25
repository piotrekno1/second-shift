import type { QueryCache } from '@pinia/colada'

/**
 * The first part of each query key, and what to refetch after a change.
 * Invalidating a root refetches every query under it that a view shows,
 * and marks the rest stale.
 */
export const Root = {
  overview: 'overview',
  repositories: 'repositories',
  jobs: 'jobs',
  runs: 'runs',
  connections: 'connections',
  needs: 'capability-needs',
  mcpProviders: 'mcp-providers',
  agents: 'agent-connections',
  settings: 'settings',
  spend: 'spend',
  members: 'members',
  invites: 'invites',
  apiTokens: 'api-tokens',
  workspaces: 'workspaces',
} as const

type RootName = (typeof Root)[keyof typeof Root]

function refetch(cache: QueryCache, ...roots: RootName[]): Promise<unknown> {
  return Promise.all(roots.map((root) => cache.invalidateQueries({ key: [root] })))
}

/** A job's state shows up in job lists and pages, Overview counts, and needs. */
export const jobsChanged = (cache: QueryCache) =>
  refetch(cache, Root.jobs, Root.overview, Root.needs)

/** A new or finished run shows up in run lists, its job's last run, and Overview. */
export const runsChanged = (cache: QueryCache) =>
  refetch(cache, Root.runs, Root.jobs, Root.overview)

/**
 * A repository's state shows up in the list, its jobs, Overview and needs. A
 * repository page keeps its own copy from the change's answer, so only the
 * list refetches.
 */
export const repositoriesChanged = (cache: QueryCache) =>
  Promise.all([
    cache.invalidateQueries({ key: [Root.repositories], exact: true }),
    refetch(cache, Root.jobs, Root.overview, Root.needs),
  ])

/** A connection decides what jobs can use, so their grants and Overview change too. */
export const connectionsChanged = (cache: QueryCache) =>
  refetch(cache, Root.connections, Root.needs, Root.jobs, Root.overview)

/** A login or the chosen agent decides what runs jobs, so run warnings change too. */
export const agentsChanged = (cache: QueryCache) =>
  refetch(cache, Root.agents, Root.settings, Root.connections, Root.needs, Root.jobs, Root.overview)

/** Reaching or raising the monthly limit decides whether runs can start. */
export const monthlyLimitChanged = (cache: QueryCache) =>
  refetch(cache, Root.spend, Root.jobs, Root.overview)

/** Every list the app store shares, for a page that shows them all and polls. */
export const sharedListsChanged = (cache: QueryCache) =>
  refetch(
    cache,
    Root.overview,
    Root.repositories,
    Root.jobs,
    Root.runs,
    Root.connections,
    Root.needs,
  )
