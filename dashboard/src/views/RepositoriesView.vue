<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import EmptyState from '../components/EmptyState.vue'
import AppIcon from '../components/AppIcon.vue'
import AddRepositoryFlow from '../components/AddRepositoryFlow.vue'
import { computed } from 'vue'
import Button from 'primevue/button'
import Select from 'primevue/select'
import FilterChips from '../components/FilterChips.vue'
import ListRow from '../components/ListRow.vue'
import PageHeader from '../components/PageHeader.vue'
import SearchInput from '../components/SearchInput.vue'
import StatusPill from '../components/StatusPill.vue'
import { useListQuery } from '../composables/useListQuery'
import { useAppStore } from '../stores/app'
import type { Repository } from '../types'
import { Action } from '../utils/permissions'
import { countLabel, formatDate, formatRelative, utcTitle } from '../utils/format'

const app = useAppStore()
const list = useListQuery()
const canAdd = computed(() => app.canAddLocalRepositories || app.can(Action.AddGitHubRepositories))

type RepositoryState = '' | 'enabled' | 'disabled' | 'local' | 'github'
const REPOSITORY_STATES: {
  value: RepositoryState
  label: string
  matches: (repository: Repository) => boolean
}[] = [
  { value: '', label: 'All', matches: () => true },
  { value: 'enabled', label: 'Active', matches: (repository) => repository.enabled },
  { value: 'disabled', label: 'Paused', matches: (repository) => !repository.enabled },
  { value: 'local', label: 'Local', matches: (repository) => repository.source_type === 'local' },
  {
    value: 'github',
    label: 'GitHub',
    matches: (repository) => repository.source_type === 'github',
  },
]
const search = computed(() => list.text('q'))
// The GitHub account a repository syncs through. Connections links here for accounts with many repositories.
const accountFilter = computed(() => list.number('account'))
const accountOptions = computed(() =>
  app.connections
    .filter((connection) => connection.kind === 'source' && connection.provider === 'github')
    .map((connection) => ({
      value: connection.id,
      label: connection.display_name.replace(/^GitHub · /, ''),
    })),
)
const state = computed<RepositoryState>(
  () => REPOSITORY_STATES.find((item) => item.value === list.text('state'))?.value ?? '',
)
const searchedRepositories = computed(() => {
  const needle = search.value.toLowerCase()
  return app.repositories.filter(
    (repository) =>
      (accountFilter.value === null || repository.github_connection_id === accountFilter.value) &&
      (!needle ||
        [repository.display_name, repository.full_name, repository.local_path ?? ''].some((field) =>
          field.toLowerCase().includes(needle),
        )),
  )
})
// Source chips only help when both sources are present.
const stateOptions = computed(() =>
  REPOSITORY_STATES.map((item) => ({
    value: item.value,
    label: item.label,
    count: searchedRepositories.value.filter(item.matches).length,
  })).filter(
    (item) =>
      !['local', 'github'].includes(item.value) ||
      new Set(app.repositories.map((repository) => repository.source_type)).size > 1 ||
      state.value === item.value,
  ),
)
const visibleRepositories = computed(() => {
  const matches =
    REPOSITORY_STATES.find((item) => item.value === state.value)?.matches ?? (() => true)
  return searchedRepositories.value.filter(matches)
})
const filtered = computed(() => Boolean(search.value || state.value || accountFilter.value))
const repositoriesSubtitle = computed(() => {
  const total = app.repositories.length
  // An empty list says so itself.
  if (total === 0) return undefined

  const jobs = app.repositories.reduce((sum, repository) => sum + repository.job_count, 0)
  const disabled = app.repositories.filter((repository) => !repository.enabled).length
  const parts = [countLabel(total, 'repository', 'repositories'), countLabel(jobs, 'job')]
  if (disabled) parts.push(`${disabled} paused`)
  return parts.join(' · ')
})

function jobCount(repository: Repository): string {
  return repository.revision ? countLabel(repository.job_count, 'job') : 'No jobs'
}
</script>

<template>
  <div class="page">
    <PageHeader compact title="Repositories" :description="repositoriesSubtitle">
      <RouterLink
        v-if="canAdd && app.repositories.length"
        :to="workspacePath('/repositories/new')"
        class="primary-action"
        ><AppIcon name="plus" /> Add repository</RouterLink
      >
    </PageHeader>
    <div v-if="app.repositories.length > 1 || accountFilter" class="list-toolbar">
      <SearchInput
        :model-value="search"
        placeholder="Search repositories"
        @update:model-value="list.update({ q: $event })"
      />
      <Select
        v-if="accountOptions.length > 1 || accountFilter"
        :model-value="accountFilter"
        :options="accountOptions"
        option-label="label"
        option-value="value"
        placeholder="All GitHub accounts"
        show-clear
        class="list-select"
        aria-label="GitHub account"
        @update:model-value="list.update({ account: $event })"
      />
      <FilterChips
        :model-value="state"
        :options="stateOptions"
        label="Repository state"
        @update:model-value="list.update({ state: $event })"
      />
    </div>
    <section v-if="visibleRepositories.length" class="panel table-panel">
      <div class="data-list">
        <ListRow
          v-for="repository in visibleRepositories"
          :key="repository.id"
          class="repository-row"
          :to="workspacePath(`/repositories/${repository.id}`)"
          :label="`Open ${repository.display_name}`"
        >
          <template #lead>
            <span class="row-glyph"
              ><AppIcon :name="repository.source_type === 'local' ? 'folder-outline' : 'github'"
            /></span>
          </template>
          <!-- The full path is long and shown on the repository page, so the row keeps it in a tooltip. -->
          <RouterLink
            :to="workspacePath(`/repositories/${repository.id}`)"
            class="row-title"
            :title="repository.local_path ?? undefined"
            >{{ repository.display_name }}</RouterLink
          >
          <span class="row-meta"
            >{{ repository.source_type === 'local' ? 'Local' : 'GitHub' }} ·
            {{ repository.default_branch
            }}<span class="repository-jobs-inline"> · {{ jobCount(repository) }}</span></span
          >
          <template #cells>
            <span class="row-cell repository-jobs">{{ jobCount(repository) }}</span>
            <span
              v-if="repository.last_synced_at"
              class="row-cell repository-sync"
              :title="`${formatDate(repository.last_synced_at)} · ${utcTitle(repository.last_synced_at)}`"
              >Synced {{ formatRelative(repository.last_synced_at) }}</span
            >
            <span v-else class="row-cell repository-sync">Not synced</span>
          </template>
          <template #status>
            <!-- Active means little while no valid .secondshift.yaml has synced, so that comes first. -->
            <StatusPill
              v-if="repository.enabled && !repository.revision"
              status="warning"
              label="Needs config"
              title="No valid .secondshift.yaml has synced yet"
            />
            <StatusPill
              v-else
              :status="repository.enabled ? 'enabled' : 'disabled'"
              :label="repository.enabled ? 'Active' : 'Paused'"
            />
          </template>
        </ListRow>
      </div>
    </section>
    <section v-else-if="app.repositories.length && filtered" class="card-grid">
      <EmptyState panel icon="filter-remove-outline" title="No repositories match these filters">
        <Button
          label="Clear filters"
          severity="secondary"
          text
          size="small"
          @click="list.update({ q: null, state: null, account: null })"
        />
      </EmptyState>
    </section>
    <!-- With nothing added yet, the page is the add flow. -->
    <AddRepositoryFlow v-else-if="!app.repositories.length && canAdd" />
    <section v-else-if="!app.repositories.length" class="card-grid">
      <EmptyState
        panel
        icon="source-branch-plus"
        title="No repositories yet"
        text="Workspace owners add repositories."
      />
    </section>
  </div>
</template>

<style scoped>
.repository-jobs,
.repository-sync {
  color: var(--muted);
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.repository-jobs {
  flex: 0 0 72px;
}
.repository-sync {
  flex: 0 0 140px;
}
.repository-jobs-inline {
  display: none;
}
/* On a phone the job count joins the meta line and the sync time goes. */
@container (max-width: 640px) {
  .repository-jobs,
  .repository-sync {
    display: none;
  }
  .repository-jobs-inline {
    display: inline;
  }
}
</style>
