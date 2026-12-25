import { useQuery } from '@pinia/colada'
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'

import { api, ApiError, AuthenticationRequired, data, errorMessage } from '../services/api'
import { setCurrentWorkspace } from '../services/workspace'
import { signInUrl } from '../utils/signIn'
import { isFailing } from '../utils/connectionRow'
import { awaitsApproval } from '../utils/format'
import { setupSteps, type SetupStep } from '../utils/readiness'
import { Action, allows } from '../utils/permissions'
import { connectionsQuery, mcpProvidersQuery, needsQuery } from '../queries/connections'
import { jobsQuery } from '../queries/jobs'
import { overviewQuery } from '../queries/overview'
import { repositoriesQuery } from '../queries/repositories'
import { recentRunsQuery } from '../queries/runs'
import type { MCPProviderInfo, PendingInvite, User } from '../types'

/**
 * The session and the workspace data most views share. The lists are cached
 * queries: a change refetches the ones it affects, see src/queries.
 */
export const useAppStore = defineStore('app', () => {
  const initializing = ref(true)
  const authenticated = ref(false)
  const error = ref<string | null>(null)
  const user = ref<User | null>(null)
  /** An invite link this browser opened, until the person joins or dismisses it. */
  const pendingInvite = ref<PendingInvite | null>(null)
  /** The address names a workspace the person is not in, or one that does not exist. */
  const workspaceMissing = ref(false)

  // Without a workspace there is nothing to load but an invite to join one.
  const inWorkspace = (): boolean => Boolean(user.value?.workspace_slug)
  const queries = {
    overview: useQuery(() => ({ ...overviewQuery, enabled: inWorkspace() })),
    repositories: useQuery(() => ({ ...repositoriesQuery, enabled: inWorkspace() })),
    jobs: useQuery(() => ({ ...jobsQuery, enabled: inWorkspace() })),
    runs: useQuery(() => ({ ...recentRunsQuery, enabled: inWorkspace() })),
    connections: useQuery(() => ({ ...connectionsQuery, enabled: inWorkspace() })),
    needs: useQuery(() => ({ ...needsQuery, enabled: inWorkspace() })),
  }
  const mcpProvidersList = useQuery(() => ({ ...mcpProvidersQuery, enabled: inWorkspace() }))
  const overview = computed(() => queries.overview.data.value ?? null)
  const repositories = computed(() => queries.repositories.data.value ?? [])
  const listedJobs = computed(() => queries.jobs.data.value ?? [])
  const jobs = computed(() => listedJobs.value.filter((job) => !job.removed_at))
  /** Jobs no longer in their manifest. Only their history is left. */
  const removedJobs = computed(() => listedJobs.value.filter((job) => job.removed_at))
  /** The newest runs, for the overview. The runs view pages through its own store. */
  const runs = computed(() => queries.runs.data.value ?? [])
  const connections = computed(() => queries.connections.data.value ?? [])
  const needs = computed(() => queries.needs.data.value ?? [])
  const mcpProviders = computed(() => mcpProvidersList.data.value ?? [])

  /** Whether the person's role in the current workspace allows the action. */
  const can = computed(
    () =>
      (action: Action): boolean =>
        allows(user.value, action),
  )
  /** The server must allow local repositories and the role must allow adding them. */
  const canAddLocalRepositories = computed(
    () =>
      Boolean(user.value?.local_repositories_enabled) &&
      allows(user.value, Action.AddLocalRepositories),
  )
  /** Jobs whose access no one has decided on yet, so they cannot run. */
  const jobsAwaitingApproval = computed(
    () => jobs.value.filter((job) => awaitsApproval(job.grant_status)).length,
  )
  /** Connections someone should fix. Model providers count on Models. */
  const brokenConnections = computed(
    () =>
      connections.value.filter(
        (connection) =>
          connection.kind !== 'model' &&
          isFailing(connection, { githubApp: Boolean(user.value?.github_app_configured) }),
      ).length,
  )
  /** Required bindings with no working connection yet. Approval waits are counted on Jobs. */
  const bindingsToSetUp = computed(
    () =>
      needs.value.filter(
        (need) => need.required && (need.status === 'missing' || need.status === 'unavailable'),
      ).length,
  )
  /**
   * The first-time setup steps, or null once setup is done. The Overview shows them,
   * and the sidebar keeps quiet while they show.
   */
  const setupChecklist = computed((): SetupStep[] | null =>
    overview.value
      ? setupSteps({
          repositories: repositories.value.length,
          repositoryName:
            repositories.value.length === 1 ? repositories.value[0]!.display_name : '',
          accessProblem: repositories.value.length
            ? (connections.value.find(
                (connection) =>
                  connection.kind === 'source' &&
                  connection.status === 'connected' &&
                  connection.last_check?.ok === false,
              )?.last_check?.message ?? '')
            : '',
          execution: overview.value.execution,
          jobs: jobs.value.length,
          onboardingRun: overview.value.onboarding_run ?? null,
          canAddGitHub: allows(user.value, Action.AddGitHubRepositories),
          canAddLocal: canAddLocalRepositories.value,
          canConnect: allows(user.value, Action.AddConnections),
          offerAgent: !overview.value.has_agent_token,
        })
      : null,
  )
  const mcpProvider = computed(
    () =>
      (key: string | undefined): MCPProviderInfo | undefined =>
        mcpProviders.value.find((provider) => provider.key === key),
  )
  async function loadPendingInvite(): Promise<void> {
    pendingInvite.value = await data(api.GET('/api/invites/pending'))
  }

  async function initialize(): Promise<void> {
    try {
      user.value = await data(api.GET('/api/me'))
      // Explore, Try and Account name no workspace in their address. Keep this
      // one, so switching in another tab doesn't move this tab.
      setCurrentWorkspace(user.value.workspace_slug)
      authenticated.value = true
      await Promise.all([
        loadPendingInvite(),
        ...(inWorkspace() ? Object.values(queries).map((query) => query.refresh(true)) : []),
      ])
    } catch (initializeError) {
      if (initializeError instanceof AuthenticationRequired) {
        authenticated.value = false
        const { pathname, search } = window.location
        window.location.replace(signInUrl(pathname + search))
      } else {
        workspaceMissing.value =
          initializeError instanceof ApiError && initializeError.status === 404
        error.value = errorMessage(initializeError, 'Unable to start SecondShift')
      }
    } finally {
      initializing.value = false
    }
  }

  return {
    initializing,
    authenticated,
    error,
    user,
    pendingInvite,
    workspaceMissing,
    overview,
    repositories,
    jobs,
    removedJobs,
    runs,
    connections,
    needs,
    mcpProviders,
    can,
    canAddLocalRepositories,
    jobsAwaitingApproval,
    brokenConnections,
    bindingsToSetUp,
    setupChecklist,
    mcpProvider,
    initialize,
    loadPendingInvite,
  }
})
