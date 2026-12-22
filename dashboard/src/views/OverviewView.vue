<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import PanelHeader from '../components/PanelHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import ListRow from '../components/ListRow.vue'
import { useQueryCache } from '@pinia/colada'
import { runsChanged, sharedListsChanged } from '../queries/changes'
import AppIcon from '../components/AppIcon.vue'
import Button from 'primevue/button'
import { computed, ref } from 'vue'
import { useAgentConnectionStore } from '../stores/agentConnection'
import ExecutionWarning from '../components/ExecutionWarning.vue'
import PageHeader from '../components/PageHeader.vue'
import RunRow from '../components/RunRow.vue'
import RunsChart from '../components/RunsChart.vue'
import SetupChecklist from '../components/SetupChecklist.vue'
import StatCard from '../components/StatCard.vue'
import StatusPill from '../components/StatusPill.vue'
import { useLiveRefresh } from '../composables/useLiveRefresh'
import { isRunActive } from '../utils/runStatus'
import { useAppStore } from '../stores/app'
import { agentCardDismissed, dismissAgentCard } from '../utils/agentSetup'
import { approvalLabel, waitingCapabilities } from '../utils/readiness'
import type { Job } from '../types'
import { Action } from '../utils/permissions'
import {
  awaitsApproval,
  countLabel,
  formatCost,
  formatRelative,
  formatScheduled,
  healthHeadline,
  runsTrend,
  spendTrend,
  utcTitle,
  weekRange,
} from '../utils/format'

const agentConnection = useAgentConnectionStore()
const app = useAppStore()
// Repository sync can change discovered jobs while the user is on overview.
const runActive = (): boolean => {
  const status = app.overview?.onboarding_run?.status
  return (
    (status !== undefined && isRunActive(status)) || app.runs.some((run) => isRunActive(run.status))
  )
}
const repositorySyncing = (): boolean => app.repositories.some((repository) => repository.syncing)
const cache = useQueryCache()
const refreshAll = () => sharedListsChanged(cache)
useLiveRefresh(
  () => (runActive() && !repositorySyncing() ? runsChanged(cache) : refreshAll()),
  () => runActive() || repositorySyncing(),
  refreshAll,
)
const approvalJobs = computed(() => app.jobs.filter((job) => awaitsApproval(job.grant_status)))
// Approving cannot start before the binding has a connection, so that comes first.
const missingConnection = computed(
  () => app.needs.find((need) => need.required && need.status === 'missing') ?? null,
)
// While nothing can run jobs every run fails, so fixing that is the one next step.
const executionBlocked = computed(() => Boolean(app.overview?.execution?.problem))
const failing = computed(() => app.overview?.failing_jobs ?? [])
const setup = computed(() => app.setupChecklist)
// After setup the agent can run jobs and read reports, so the offer changes. Closing it is remembered here.
const agentCardClosed = ref(false)
const showAgentCard = computed(() => {
  const user = app.user
  if (setup.value || !app.overview || app.overview.has_agent_token || !user?.workspace_slug)
    return false
  return (
    !agentCardClosed.value && !agentCardDismissed(localStorage, user.email, user.workspace_slug)
  )
})
/** The bindings a job waits on, the first three by name. */
function bindingList(job: Job): string {
  const names = waitingCapabilities(job).map((capability) => capability.binding)
  return names.length > 3
    ? `${names.slice(0, 3).join(', ')} +${names.length - 3}`
    : names.join(', ')
}

function closeAgentCard(): void {
  if (app.user?.workspace_slug)
    dismissAgentCard(localStorage, app.user.email, app.user.workspace_slug)
  agentCardClosed.value = true
}
// Soonest first. Jobs without a next run (just enabled, not yet scheduled) go last.
const upcoming = computed(() =>
  app.jobs
    // Triggered and manual jobs have no next run, so they are not upcoming.
    .filter((job) => job.enabled && job.next_run_at)
    .sort((a, b) => (a.next_run_at ?? '9999').localeCompare(b.next_run_at ?? '9999'))
    .slice(0, 5),
)
const subtitle = computed(() => {
  const overview = app.overview
  if (!overview || overview.repositories === 0) return 'No repositories connected yet.'
  const next = upcoming.value[0]
  return healthHeadline(
    failing.value.map((job) => job.job),
    overview.enabled_jobs,
    next?.next_run_at ? formatScheduled(next.next_run_at, next.timezone) : null,
  )
})
const spend = computed(() => {
  const overview = app.overview
  if (!overview) return { value: formatCost(0), delta: '', detail: '', good: false }
  return {
    value: formatCost(overview.spend_7d_usd, overview.spend_partial),
    ...spendTrend(overview.spend_7d_usd, overview.spend_previous_7d_usd),
  }
})
const runs = computed(() =>
  runsTrend(app.overview?.runs_7d ?? 0, app.overview?.runs_previous_7d ?? 0),
)
const runDays = computed(() => app.overview?.run_days ?? [])
// The chart earns its space only once something has finished. Before that, Recent runs says so.
const hasFinishedRuns = computed(() =>
  runDays.value.some((day) => day.succeeded + day.failed + day.canceled > 0),
)
const attentionDetail = computed(() => {
  const paused = failing.value.filter((job) => job.paused).length
  if (failing.value.length)
    return `${failing.value.length === 1 ? 'Job' : 'Jobs'} whose last run failed${paused ? `, ${paused} paused` : ''}`
  return app.runs.length ? "No job's last run failed" : 'Nothing has run yet'
})
</script>

<template>
  <div class="page">
    <!-- During setup there is no week to report on yet, so the header stays plain. -->
    <PageHeader
      v-if="setup"
      title="Overview"
      description="Follow these steps to run your first job."
    />
    <PageHeader v-else title="This week" :aside="weekRange(new Date())" :description="subtitle">
      <!-- After setup, the one next step: approve what blocks a job, or add a repository.
           While nothing can run jobs, the warning below carries the step instead. -->
      <RouterLink
        v-if="!executionBlocked && missingConnection && app.can(Action.AddConnections)"
        :to="{ path: workspacePath('/connections'), query: { binding: missingConnection.binding } }"
        class="primary-action"
        ><AppIcon name="link-plus" /> Connect {{ missingConnection.binding }}</RouterLink
      >
      <RouterLink
        v-else-if="!executionBlocked && approvalJobs[0] && app.can(Action.ReviewCapabilities)"
        :to="{ path: workspacePath('/jobs'), query: { review: String(approvalJobs[0].id) } }"
        class="primary-action"
        ><AppIcon name="shield-key-outline" /> Review access</RouterLink
      >
      <RouterLink
        v-else-if="!executionBlocked && !app.repositories.length && app.canAddLocalRepositories"
        :to="workspacePath('/repositories/new')"
        class="primary-action"
        ><AppIcon name="plus" /> Add repository</RouterLink
      >
      <!-- Nothing to fix, so the next step is finding more for the agents to do. -->
      <RouterLink
        v-else-if="!executionBlocked && app.repositories.length && app.can(Action.RunJobs)"
        to="/explore"
        class="primary-action"
        ><AppIcon name="compass" /> Try a skill</RouterLink
      >
    </PageHeader>

    <SetupChecklist v-if="setup" :steps="setup" />
    <!-- The checklist already asks for what runs jobs. -->
    <ExecutionWarning v-if="!setup || !app.overview?.execution?.needs_setup" />

    <!-- Until the first run there is nothing to count or list, and the checklist
         already carries the next step, so the rest of the page waits. -->
    <template v-if="!setup">
      <section class="stats-grid">
        <StatCard
          label="Needs attention"
          :value="failing.length"
          :detail="attentionDetail"
          :tone="failing.length ? 'danger' : undefined"
          :to="
            failing.length
              ? { path: workspacePath('/jobs'), query: { state: 'failing' } }
              : undefined
          "
        />
        <StatCard
          label="Runs"
          :value="app.overview?.runs_7d ?? 0"
          :delta="runs.delta"
          :detail="runs.detail"
          :to="{ path: workspacePath('/runs'), query: { period: '7d' } }"
        />
        <StatCard
          label="Model spend"
          :value="spend.value"
          :delta="spend.delta"
          :good="spend.good"
          :detail="spend.detail"
          :to="workspacePath('/spend')"
        />
        <StatCard
          label="Active jobs"
          :value="app.overview?.enabled_jobs ?? 0"
          :detail="`Across ${countLabel(app.overview?.repositories ?? 0, 'repository', 'repositories')}`"
          :to="{ path: workspacePath('/jobs'), query: { state: 'enabled' } }"
        />
      </section>

      <section v-if="approvalJobs.length" class="panel list-panel approval-inbox">
        <PanelHeader title="Needs approval">
          <RouterLink :to="{ path: workspacePath('/jobs'), query: { state: 'review' } }"
            >All jobs needing approval</RouterLink
          >
        </PanelHeader>
        <div class="data-list">
          <ListRow
            v-for="job in approvalJobs"
            :key="job.id"
            compact
            :to="{ path: workspacePath('/jobs'), query: { review: String(job.id) } }"
            :label="`Review access for ${job.name}`"
          >
            <span class="row-title">{{ job.name }}</span>
            <span class="row-meta"
              >{{ job.repository }} · needs <code>{{ bindingList(job) }}</code></span
            >
            <template #status>
              <StatusPill :status="job.grant_status" :label="approvalLabel(job)" />
            </template>
          </ListRow>
        </div>
      </section>

      <!-- An optional tip, so it waits below anything that needs fixing. -->
      <div v-if="showAgentCard" class="agent-card">
        <AppIcon name="link-plus" />
        <div>
          <strong>Use SecondShift from your coding agent</strong
          ><span
            >Connect Claude Code or another MCP client. It can check your
            <code>.secondshift.yaml</code> before you push, start jobs and read run reports.</span
          >
        </div>
        <Button label="Not now" severity="secondary" text size="small" @click="closeAgentCard" />
        <Button
          label="Connect your agent"
          severity="secondary"
          size="small"
          @click="agentConnection.visible = true"
        />
      </div>
      <section v-if="hasFinishedRuns" class="panel runs-panel">
        <PanelHeader title="Finished runs">
          <RouterLink :to="{ path: workspacePath('/runs'), query: { period: '7d' } }"
            >All runs</RouterLink
          >
        </PanelHeader>
        <RunsChart :days="runDays" />
      </section>

      <section class="content-grid">
        <article class="panel list-panel span-two">
          <PanelHeader title="Recent runs">
            <RouterLink :to="workspacePath('/runs')">All runs</RouterLink>
          </PanelHeader>
          <div v-if="app.runs.length" class="data-list">
            <RunRow v-for="run in app.runs.slice(0, 6)" :key="run.id" :run="run" compact />
          </div>
          <EmptyState
            v-else
            icon="weather-night"
            title="No runs yet"
            text="Runs appear here when a job starts."
          />
        </article>

        <article class="panel list-panel">
          <PanelHeader title="Upcoming">
            <RouterLink :to="workspacePath('/jobs')">All jobs</RouterLink>
          </PanelHeader>
          <div v-if="upcoming.length" class="data-list">
            <ListRow
              v-for="job in upcoming"
              :key="job.id"
              compact
              :to="workspacePath(`/jobs/${job.id}`)"
              :label="`Open ${job.name}`"
            >
              <span class="row-title">{{ job.name }}</span>
              <span class="row-meta" :title="utcTitle(job.next_run_at)"
                >{{ formatScheduled(job.next_run_at, job.timezone) }} ·
                {{ formatRelative(job.next_run_at) }} · {{ job.repository }}</span
              >
            </ListRow>
          </div>
          <EmptyState
            v-else
            icon="calendar-blank-outline"
            title="Nothing scheduled"
            text="Enabled jobs with a schedule appear here."
          />
        </article>
      </section>
    </template>
  </div>
</template>
