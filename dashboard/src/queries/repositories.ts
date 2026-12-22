import { defineQueryOptions, useQueryCache, type QueryCache } from '@pinia/colada'

import { api, data } from '../services/api'
import type { RepositoryDetail } from '../types'
import { repositoriesChanged, Root } from './changes'

export const repositoriesQuery = defineQueryOptions({
  key: [Root.repositories],
  query: () => data(api.GET('/api/repositories')),
})

export const repositoryQuery = defineQueryOptions((repositoryId: number) => ({
  key: [Root.repositories, repositoryId],
  query: () =>
    data(
      api.GET('/api/repositories/{repository_id}', {
        params: { path: { repository_id: repositoryId } },
      }),
    ),
}))

/** Add a folder on this machine. */
export async function addLocalRepository(cache: QueryCache, path: string) {
  const repository = await data(api.POST('/api/repositories/local', { body: { path } }))
  await repositoriesChanged(cache)
  return repository
}

/** The changes a repository page makes. Each answer replaces the page's copy. */
export function useRepositoryActions(repositoryId: number) {
  const cache = useQueryCache()
  const params = { path: { repository_id: repositoryId } }
  const show = (repository: RepositoryDetail): void =>
    cache.setQueryData(repositoryQuery(repositoryId).key, repository)

  return {
    resync: async () =>
      show(await data(api.POST('/api/repositories/{repository_id}/resync', { params }))),
    /** Pausing changes what can run, so the lists refetch too. */
    setEnabled: async (enabled: boolean) => {
      show(
        await data(
          api.POST('/api/repositories/{repository_id}/enabled', { params, body: { enabled } }),
        ),
      )
      await repositoriesChanged(cache)
    },
    setAutoSync: async (enabled: boolean) =>
      show(
        await data(
          api.POST('/api/repositories/{repository_id}/auto-sync', { params, body: { enabled } }),
        ),
      ),
    setPullRequests: async (allow: boolean, runCi: boolean) =>
      show(
        await data(
          api.POST('/api/repositories/{repository_id}/pull-requests', {
            params,
            body: { allow, run_ci: runCi },
          }),
        ),
      ),
    setIssues: async (allow: boolean) =>
      show(
        await data(
          api.POST('/api/repositories/{repository_id}/issues', { params, body: { allow } }),
        ),
      ),
    setPullRequestComments: async (allow: boolean) =>
      show(
        await data(
          api.POST('/api/repositories/{repository_id}/pull-request-comments', {
            params,
            body: { allow },
          }),
        ),
      ),
    remove: async () => {
      await api.DELETE('/api/repositories/{repository_id}', { params })
      await repositoriesChanged(cache)
    },
  }
}
