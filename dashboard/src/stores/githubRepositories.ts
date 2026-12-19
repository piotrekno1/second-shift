import { defineStore } from 'pinia'
import { ref } from 'vue'
import { api, data, errorMessage } from '../services/api'
import type { GitHubSource } from '../types'

export const useGitHubRepositoriesStore = defineStore('githubRepositories', () => {
  const sources = ref<GitHubSource[]>([])
  const error = ref<string | null>(null)
  const importing = ref(false)
  const loading = ref(false)
  const branches = ref<string[]>([])
  const branchesLoading = ref(false)
  const branchesError = ref<string | null>(null)
  const connecting = ref(false)
  const tokenError = ref<string | null>(null)
  let branchRequest = 0

  async function loadBranches(source: GitHubSource | null): Promise<void> {
    const request = ++branchRequest
    branches.value = []
    branchesError.value = null
    branchesLoading.value = Boolean(source)
    if (!source) return
    try {
      const names = await data(
        api.GET('/api/repositories/github/{connection_id}/{repository_id}/branches', {
          params: { path: source },
        }),
      )
      if (request !== branchRequest) return
      branches.value = names
    } catch (caught) {
      if (request !== branchRequest) return
      branchesError.value = errorMessage(caught, 'Unable to load branches')
    } finally {
      if (request === branchRequest) branchesLoading.value = false
    }
  }

  async function load(): Promise<void> {
    loading.value = true
    sources.value = []
    error.value = null
    try {
      const status = await data(api.GET('/api/repositories/github/available'))
      sources.value = status.repositories
      error.value = status.error || null
    } catch (caught) {
      error.value = errorMessage(caught, 'Unable to load GitHub repositories')
    } finally {
      loading.value = false
    }
  }

  async function importRepository(source: GitHubSource, branch: string) {
    importing.value = true
    error.value = null
    try {
      const { connection_id, repository_id } = source
      return await data(
        api.POST('/api/repositories/github', { body: { connection_id, repository_id, branch } }),
      )
    } catch (caught) {
      error.value = errorMessage(caught, 'Unable to import repository')
      return null
    } finally {
      importing.value = false
    }
  }

  /** True once GitHub accepted the token. Errors never repeat the token. */
  async function connectToken(token: string, connectionId: number | null = null): Promise<boolean> {
    connecting.value = true
    tokenError.value = null
    try {
      await api.POST('/api/connections/github-token', {
        body: {
          token: token.trim(),
          ...(connectionId === null ? {} : { connection_id: connectionId }),
        },
      })
      return true
    } catch (caught) {
      tokenError.value = errorMessage(caught, 'Unable to connect the token')
      return false
    } finally {
      connecting.value = false
    }
  }

  function clearTokenError(): void {
    tokenError.value = null
  }

  return {
    clearTokenError,
    sources,
    error,
    importing,
    loading,
    branches,
    branchesLoading,
    branchesError,
    connecting,
    tokenError,
    load,
    loadBranches,
    importRepository,
    connectToken,
  }
})
