<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import EmptyState from '../components/EmptyState.vue'
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import Button from 'primevue/button'
import Select from 'primevue/select'
import ExecutionWarning from '../components/ExecutionWarning.vue'
import FilterChips from '../components/FilterChips.vue'
import JobList from '../components/JobList.vue'
import PageHeader from '../components/PageHeader.vue'
import SearchInput from '../components/SearchInput.vue'
import { useListQuery } from '../composables/useListQuery'
import { useAppStore } from '../stores/app'
import type { Job } from '../types'
import { Action } from '../utils/permissions'
import { awaitsApproval, jobState } from '../utils/format'

const app = useAppStore()
const route = useRoute()
const list = useListQuery()
const reviewParam = Number(route.query.review)
const requestedReview = Number.isFinite(reviewParam) && reviewParam > 0 ? reviewParam : null
// Counts live in the filter chips and the sidebar, so this only says what a job is.
const jobsSubtitle =
  'Skills from your repositories that run on a schedule, on a trigger or by hand.'

// Jobs whose latest finished run failed, as Overview counts them.
const failingJobIds = computed(
  () => new Set((app.overview?.failing_jobs ?? []).map((failing) => failing.job_id)),
)
type JobState = '' | ReturnType<typeof jobState> | 'scheduled' | 'triggered' | 'review' | 'failing'
const JOB_STATES: { value: JobState; label: string; matches: (job: Job) => boolean }[] = [
  { value: '', label: 'All', matches: () => true },
  // How a job starts comes first, then its state.
  {
    value: 'scheduled',
    label: 'Scheduled',
    matches: (job) => Boolean(job.cron),
  },
  // A job can have a schedule and triggers, so this looks at the triggers alone.
  {
    value: 'triggered',
    label: 'Triggered',
    matches: (job) => job.triggers.length > 0,
  },
  { value: 'manual', label: 'Manual', matches: (job) => jobState(job) === 'manual' },
  { value: 'enabled', label: 'Active', matches: (job) => job.enabled },
  { value: 'disabled', label: 'Paused', matches: (job) => jobState(job) === 'disabled' },
  { value: 'failing', label: 'Failing', matches: (job) => failingJobIds.value.has(job.id) },
  { value: 'review', label: 'Needs approval', matches: (job) => awaitsApproval(job.grant_status) },
  // The one state whose jobs are not in the others, so they don't pile up in the list.
  { value: 'removed', label: 'Removed', matches: () => true },
]
const search = computed(() => list.text('q'))
const repositoryFilter = computed(() => list.number('repository'))
const state = computed<JobState>(
  () => JOB_STATES.find((item) => item.value === list.text('state'))?.value ?? '',
)
const repositoryOptions = computed(() =>
  app.repositories.map((repository) => ({ value: repository.id, label: repository.display_name })),
)
const hasJobs = computed(() => app.jobs.length + app.removedJobs.length > 0)
/** The jobs a state shows. Search and repository narrow it, so each chip counts what it would show. */
function jobsIn(item: (typeof JOB_STATES)[number]): Job[] {
  const needle = search.value.toLowerCase()
  const jobs = item.value === 'removed' ? app.removedJobs : app.jobs
  return jobs.filter(
    (job) =>
      item.matches(job) &&
      (repositoryFilter.value === null || job.repository_id === repositoryFilter.value) &&
      (!needle ||
        [
          job.name,
          job.repository,
          job.skill_path,
          ...job.capabilities.map((capability) => capability.binding),
        ].some((field) => field.toLowerCase().includes(needle))),
  )
}
// Empty groups stay out of the row, unless a link chose one.
const stateOptions = computed(() =>
  JOB_STATES.map((item) => ({
    value: item.value,
    label: item.label,
    count: jobsIn(item).length,
  })).filter((item) => item.value === '' || item.count > 0 || item.value === state.value),
)
const visibleJobs = computed(() =>
  jobsIn(JOB_STATES.find((item) => item.value === state.value) ?? JOB_STATES[0]!),
)
const filtered = computed(() => Boolean(search.value || repositoryFilter.value || state.value))

function clearFilters(): void {
  list.update({ q: null, repository: null, state: null })
}
</script>

<template>
  <div class="page">
    <PageHeader compact title="Jobs" :description="jobsSubtitle" />
    <!-- The warning guards the Run buttons. With no jobs, the Overview checklist asks for a model instead. -->
    <ExecutionWarning v-if="app.can(Action.RunJobs) && app.jobs.length" />
    <div v-if="hasJobs" class="list-toolbar runs-toolbar">
      <SearchInput
        :model-value="search"
        placeholder="Search jobs, repositories or skills"
        @update:model-value="list.update({ q: $event })"
      />
      <Select
        v-if="app.repositories.length > 1"
        :model-value="repositoryFilter"
        :options="repositoryOptions"
        option-label="label"
        option-value="value"
        placeholder="All repositories"
        show-clear
        class="list-select"
        aria-label="Repository"
        @update:model-value="list.update({ repository: $event })"
      />
    </div>
    <section class="panel table-panel">
      <div v-if="hasJobs" class="list-head">
        <FilterChips
          :model-value="state"
          :options="stateOptions"
          label="Job state"
          @update:model-value="list.update({ state: $event })"
        />
      </div>
      <JobList
        v-if="visibleJobs.length"
        :jobs="visibleJobs"
        :group-by-repository="app.repositories.length > 1 && repositoryFilter === null"
        :review="requestedReview"
      />
      <EmptyState
        v-else-if="filtered"
        icon="filter-remove-outline"
        title="No jobs match these filters"
      >
        <Button
          label="Clear filters"
          severity="secondary"
          text
          size="small"
          @click="clearFilters"
        />
      </EmptyState>
      <EmptyState
        v-else-if="!app.repositories.length"
        icon="source-branch-plus"
        title="No repositories yet"
        text="Jobs come from a repository's .secondshift.yaml. Add one to see its jobs here."
      >
        <RouterLink :to="workspacePath('/')" class="detail-link">Open setup</RouterLink>
      </EmptyState>
      <EmptyState
        v-else
        icon="calendar-search"
        title="No jobs discovered"
        text="Add .secondshift.yaml to an active repository."
      />
    </section>
  </div>
</template>
