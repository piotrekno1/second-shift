<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import PageNotice from '../components/PageNotice.vue'
import PanelHeader from '../components/PanelHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import AppIcon from '../components/AppIcon.vue'
import { useQuery } from '@pinia/colada'
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useMonthSpend } from '../composables/useMonthSpend'
import { limitsNote, scheduleChange, scheduleInSentence } from '../utils/forecast'
import { useRoute, useRouter } from 'vue-router'
import Button from 'primevue/button'
import DocsLink from '../components/DocsLink.vue'
import ExecutionWarning from '../components/ExecutionWarning.vue'
import JobAccessReview from '../components/JobAccessReview.vue'
import PageHeader from '../components/PageHeader.vue'
import RunOutcomes from '../components/RunOutcomes.vue'
import JobTriggersPanel from '../components/JobTriggersPanel.vue'
import RunLimitsPanel from '../components/RunLimitsPanel.vue'
import RunRow from '../components/RunRow.vue'
import StatusPill from '../components/StatusPill.vue'
import { errorMessage } from '../services/api'
import { useLiveRefresh } from '../composables/useLiveRefresh'
import { jobQuery, useSaveJobLimits, useSetJobEnabled } from '../queries/jobs'
import { useStartJobRun } from '../queries/runs'
import { isRunActive } from '../utils/runStatus'
import { useAppStore } from '../stores/app'
import type { JobDetail } from '../types'
import { DocsPage } from '../utils/docs'
import { Action } from '../utils/permissions'
import { REMOVED_JOB, enableBlocker, runBlocker } from '../utils/readiness'
import {
  ceilingSentence,
  ceilingText,
  estimateSentence,
  estimateText,
  spendLimitNote,
} from '../utils/spend'
import { renderMarkdown } from '../utils/markdown'
import { splitFrontmatter } from '../utils/frontmatter'
import {
  accessLabel,
  accessNeedsAction,
  countLabel,
  describeCron,
  formatDate,
  historyLabel,
  formatRelative,
  formatSchedule,
  formatScheduled,
  jobState,
  jobStateLabel,
  kindLabel,
  utcTitle,
} from '../utils/format'

const route = useRoute()
const router = useRouter()
const app = useAppStore()
const jobId = Number(route.params.id)
const {
  data: job,
  error: loadError,
  isPending: loading,
  refetch,
  refresh,
} = useQuery(jobQuery(jobId))
const { mutate: setEnabled, isLoading: toggling, error: toggleError } = useSetJobEnabled()
const { mutateAsync: startRun, isLoading: starting, error: startError } = useStartJobRun()
const { mutate: saveLimits, isLoading: savingLimits, error: saveLimitsError } = useSaveJobLimits()
// A refetch that fails keeps the job on screen with the error above it.
const error = computed(() => {
  if (toggleError.value) return errorMessage(toggleError.value, 'Unable to change job state')
  if (startError.value) return errorMessage(startError.value, 'Unable to run job')
  return loadError.value ? errorMessage(loadError.value, 'Unable to load job') : null
})
const ceiling = computed(() =>
  job.value?.spend_ceiling ? ceilingText(job.value.spend_ceiling) : null,
)
const estimate = computed(() =>
  job.value?.spend_estimate
    ? estimateText(job.value.spend_estimate, job.value.spend_ceiling)
    : null,
)

function runNowTitle(item: JobDetail): string {
  return [
    'Start a run and open it.',
    estimateSentence(item.spend_estimate),
    ceilingSentence(item.spend_ceiling),
  ]
    .filter(Boolean)
    .join(' ')
}
// This job's month, for Run limits and a schedule change that raised it.
const monthSpend = useMonthSpend({ job_id: jobId })
const forecast = computed(() => monthSpend.value?.repositories[0]?.jobs[0] ?? null)
const raisedSchedule = computed(() => {
  const change = forecast.value ? scheduleChange(forecast.value) : null
  return change?.raised ? change : null
})
const spendNote = computed(() =>
  [
    spendLimitNote(job.value?.spend_ceiling),
    forecast.value ? limitsNote(forecast.value, job.value?.spend_ceiling?.max_usd ?? null) : '',
  ]
    .filter(Boolean)
    .join(' '),
)
const limitsError = computed(() =>
  saveLimitsError.value ? errorMessage(saveLimitsError.value, 'Unable to save the limits') : null,
)

const requiredCapabilities = computed(
  () => job.value?.capabilities.filter((capability) => capability.required) ?? [],
)
const optionalCapabilities = computed(
  () => job.value?.capabilities.filter((capability) => !capability.required) ?? [],
)
const detailSubtitle = computed(() => {
  if (!job.value) return loading.value ? 'Loading job…' : 'This job could not be loaded'
  return `${job.value.repository} · ${formatSchedule(job.value.cron, job.value.timezone, job.value.triggers)}`
})
// "1 needed, 1 optional" instead of "0 required bindings · 1 optional".
const accessSummary = computed(() => {
  const parts = []
  if (requiredCapabilities.value.length)
    parts.push(`${countLabel(requiredCapabilities.value.length, 'connection')} needed`)
  if (optionalCapabilities.value.length) parts.push(`${optionalCapabilities.value.length} optional`)
  return parts.join(' · ')
})
const lastRun = computed(() => job.value?.recent_runs[0] ?? null)
const skillView = ref<'rendered' | 'raw'>('rendered')
const skillExpanded = ref(false)
const skillFrame = ref<HTMLElement | null>(null)
const skillOverflows = ref(false)
// Short skills fit, so they get no fade and no button.
watch(
  [skillView, () => job.value?.skill_text],
  () => {
    skillOverflows.value =
      !!skillFrame.value && skillFrame.value.scrollHeight > skillFrame.value.clientHeight + 1
  },
  { flush: 'post' },
)
const skill = computed(() => splitFrontmatter(job.value?.skill_text ?? ''))
const renderedSkill = computed(() => renderMarkdown(skill.value.body))

async function openFromLink(): Promise<void> {
  await refresh()
  // Panels exist only after the job loads, so the router cannot scroll to them.
  if (['#access', '#limits', '#skill', '#triggers'].includes(route.hash)) {
    await nextTick()
    document
      .getElementById(route.hash.slice(1))
      ?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }
}

async function runNow(): Promise<void> {
  const started = await startRun(jobId).catch(() => null)
  // Starting a run from its job means "show me this run". While one is
  // still in progress, that is the run to show.
  if (started) await router.push(workspacePath(`/runs/${started.id}`))
}

onMounted(openFromLink)
useLiveRefresh(
  () => refetch(),
  () => (job.value?.recent_runs ?? []).some((item) => isRunActive(item.status)),
)
</script>

<template>
  <div class="page">
    <PageHeader
      compact
      :title="job?.name ?? 'Job'"
      :description="detailSubtitle"
      :parent="{ label: 'Jobs', to: workspacePath('/jobs') }"
    >
      <Button
        v-if="job && job.cron && !job.removed_at && app.can(Action.EnableJobs)"
        :label="job.enabled ? 'Pause schedule' : 'Resume schedule'"
        severity="secondary"
        outlined
        :disabled="Boolean(enableBlocker(job))"
        :title="
          enableBlocker(job) ||
          (job.enabled ? undefined : ceilingSentence(job.spend_ceiling, 'Each run')) ||
          undefined
        "
        :loading="toggling"
        @click="setEnabled({ jobId, enabled: !job.enabled })"
      >
        <template #icon><AppIcon :name="job.enabled ? 'pause' : 'play'" /></template>
      </Button>
      <Button
        v-if="job && app.can(Action.RunJobs)"
        class="main-action"
        label="Run now"
        :disabled="
          Boolean(runBlocker(job, job.repository_enabled, app.overview?.execution, app.connections))
        "
        :title="
          runBlocker(job, job.repository_enabled, app.overview?.execution, app.connections) ||
          runNowTitle(job)
        "
        :loading="starting"
        @click="runNow"
      >
        <template #icon><AppIcon name="play" /></template>
      </Button>
    </PageHeader>

    <EmptyState v-if="loading" panel icon="loading" title="Loading job" />
    <EmptyState
      v-else-if="!job"
      panel
      icon="alert-outline"
      title="Job unavailable"
      :text="error ?? undefined"
    />
    <template v-else>
      <PageNotice v-if="error" tone="error">{{ error }}</PageNotice>
      <ExecutionWarning />
      <PageNotice v-if="job.environment_problem && !job.removed_at" tone="warning">{{
        job.environment_problem
      }}</PageNotice>

      <PageNotice v-if="raisedSchedule && forecast && !job.removed_at" tone="warning"
        >The repository changed this job's schedule {{ raisedSchedule.when }}, from
        {{ scheduleInSentence(describeCron(forecast.previous_cron)) }} to
        {{ scheduleInSentence(describeCron(job.cron)) }}. It now costs {{ raisedSchedule.after }} a
        month, up from {{ raisedSchedule.before }}.</PageNotice
      >

      <section class="panel job-status-strip" :class="{ disabled: !job.enabled }">
        <StatusPill :status="jobState(job)" :label="jobStateLabel(jobState(job))" />
        <div v-if="job.removed_at" class="job-status-item">
          <span>Removed {{ formatRelative(job.removed_at) }}</span
          ><strong>{{ REMOVED_JOB }} Its runs stay in history.</strong>
        </div>
        <div v-else-if="job.enabled" class="job-status-item">
          <span>Next run</span>
          <strong :title="utcTitle(job.next_run_at)">{{
            formatScheduled(job.next_run_at, job.timezone)
          }}</strong>
          <small>{{ formatRelative(job.next_run_at) }}</small>
        </div>
        <div v-else-if="!job.cron" class="job-status-item">
          <span>No schedule</span
          ><strong>{{
            job.triggers.length
              ? 'Runs when a webhook or Run now starts it'
              : 'Runs only when you choose Run now'
          }}</strong>
        </div>
        <div v-else class="job-status-item">
          <span>Schedule paused</span
          ><strong>{{
            !job.repository_enabled
              ? 'Resume the repository before starting runs or resuming this schedule.'
              : runBlocker(job, true, app.overview?.execution, app.connections)
                ? 'Resume the schedule for automatic runs.'
                : 'Run now still works. Resume the schedule for automatic runs.'
          }}</strong>
        </div>
        <div v-if="estimate && !job.removed_at" class="job-status-item">
          <span>Recent runs</span>
          <strong :title="estimate.detail">{{ estimate.text }}</strong>
          <small :class="{ warn: estimate.reachesLimit }">{{ estimate.range }}</small>
        </div>
        <div v-if="ceiling && !job.removed_at" class="job-status-item">
          <span>Most a run can spend</span>
          <strong :title="ceiling.detail">{{ ceiling.text }}</strong>
          <small v-if="ceiling.source">{{ ceiling.source }}</small>
        </div>
        <div class="job-status-item">
          <span>Last run</span>
          <RouterLink
            v-if="lastRun"
            :to="workspacePath(`/runs/${lastRun.id}`)"
            class="job-last-run"
            :title="`${formatDate(lastRun.scheduled_for)} · ${utcTitle(lastRun.scheduled_for)}`"
          >
            <StatusPill :status="lastRun.status" /> #{{ lastRun.id }} ·
            {{ formatRelative(lastRun.scheduled_for) }}
          </RouterLink>
          <strong v-else>Not yet</strong>
        </div>
        <RouterLink
          v-if="accessNeedsAction(job.grant_status)"
          :to="{ hash: '#access' }"
          class="job-status-action"
        >
          <StatusPill :status="job.grant_status" :label="accessLabel(job.grant_status)" /> Review
          access <AppIcon name="arrow-right" />
        </RouterLink>
        <span v-if="!job.repository_enabled" class="job-status-warning"
          ><AppIcon name="alert-outline" /> Repository paused</span
        >
      </section>

      <div class="run-layout">
        <div class="run-main">
          <RunOutcomes v-if="job.recent_runs.length" :runs="job.recent_runs" />

          <section class="panel list-panel job-runs-panel">
            <PanelHeader title="Recent runs">
              <RouterLink :to="{ path: workspacePath('/runs'), query: { job: job.id } }"
                >All runs</RouterLink
              >
            </PanelHeader>
            <div v-if="job.recent_runs.length" class="data-list">
              <!-- The outcome strip above uses all 20. The list keeps to the newest 10, and All runs has the rest. -->
              <RunRow
                v-for="run in job.recent_runs.slice(0, 10)"
                :key="run.id"
                :run="run"
                :show-job="false"
              />
            </div>
            <EmptyState
              v-else
              icon="history"
              title="No runs yet"
              text="Use Run now to try the job, or wait for its schedule."
            />
          </section>

          <section id="skill" class="panel job-skill-panel">
            <PanelHeader title="Skill">
              <template #description>
                <p class="job-skill-origin">
                  <a
                    v-if="job.skill_url"
                    :href="job.skill_url"
                    target="_blank"
                    rel="noopener noreferrer"
                    class="job-skill-source"
                    title="Open this file on GitHub at this commit"
                    ><template v-if="job.skill_repository"
                      ><code>{{ job.skill_repository }}</code> / </template
                    ><code>{{ job.skill_path }}</code> @
                    <code>{{
                      (job.skill_revision || job.repository_revision).slice(0, 7)
                    }}</code><AppIcon name="open-in-new"
                  /></a>
                  <template v-else
                    ><code>{{ job.skill_path }}</code> @
                    <code>{{
                      (job.skill_revision || job.repository_revision).slice(0, 7)
                    }}</code></template
                  >
                </p>
              </template>
              <div v-if="job.skill_text" class="segmented" role="group" aria-label="Skill view">
                <button
                  type="button"
                  :class="{ active: skillView === 'rendered' }"
                  :aria-pressed="skillView === 'rendered'"
                  @click="skillView = 'rendered'"
                >
                  Rendered
                </button>
                <button
                  type="button"
                  :class="{ active: skillView === 'raw' }"
                  :aria-pressed="skillView === 'raw'"
                  @click="skillView = 'raw'"
                >
                  Raw
                </button>
              </div>
            </PanelHeader>
            <template v-if="job.skill_text">
              <dl v-if="skillView === 'rendered' && skill.fields.length" class="job-skill-fields">
                <div v-for="field in skill.fields" :key="field.key">
                  <dt>{{ field.key }}</dt>
                  <dd>{{ field.value }}</dd>
                </div>
              </dl>
              <div
                ref="skillFrame"
                class="job-skill-frame"
                :class="{ expanded: skillExpanded, clipped: skillOverflows && !skillExpanded }"
              >
                <!-- eslint-disable vue/no-v-html -- sanitized by renderMarkdown -->
                <article
                  v-if="skillView === 'rendered'"
                  class="markdown-body job-skill-body"
                  v-html="renderedSkill"
                />
                <!-- eslint-enable vue/no-v-html -->
                <pre v-else class="run-output job-skill-body">{{ job.skill_text }}</pre>
              </div>
              <button
                v-if="skillOverflows || skillExpanded"
                type="button"
                class="job-skill-toggle"
                :aria-expanded="skillExpanded"
                @click="skillExpanded = !skillExpanded"
              >
                <AppIcon :name="skillExpanded ? 'chevron-up' : 'chevron-down'" />{{
                  skillExpanded ? 'Show less' : 'Show full skill'
                }}
              </button>
              <p v-if="job.skill_truncated" class="job-skill-note">
                The file is long, so only its start is shown here. Runs read the whole file.
              </p>
            </template>
            <EmptyState
              v-else
              icon="file-code-outline"
              title="Skill not loaded yet"
              text="Sync the repository to see the skill here."
            />
          </section>

          <section v-if="job.capabilities.length" id="access" class="panel job-access-panel">
            <PanelHeader title="Access and connections" :description="accessSummary">
              <DocsLink :page="DocsPage.SecurityModel" section="who-grants-what"
                >How access works</DocsLink
              >
            </PanelHeader>
            <!-- Reviewers change access here, with the same review as the Jobs list. Others see what is set. -->
            <JobAccessReview
              v-if="app.can(Action.ReviewCapabilities)"
              :job="job"
              :heading="false"
            />
            <div v-else class="job-capability-details">
              <div
                v-for="capability in job.capabilities"
                :key="capability.id"
                class="job-capability-detail"
              >
                <div>
                  <strong>{{ capability.binding }}</strong><span
                    >{{ kindLabel(capability.kind) }} ·
                    {{ capability.required ? 'Required' : 'Optional' }}</span
                  >
                </div>
                <div class="tool-list">
                  <span v-for="tool in capability.requested_tools" :key="tool">{{
                    tool
                  }}</span><small v-if="!capability.requested_tools.length"
                    >No tool list. It can use the whole connection</small
                  >
                </div>
                <span class="capability-connection">{{
                  capability.connection_name || 'No connection selected'
                }}</span>
                <StatusPill
                  :status="capability.grant_status"
                  :label="accessLabel(capability.grant_status)"
                />
              </div>
            </div>
          </section>

          <JobTriggersPanel
            v-if="job.triggers.length"
            :job-id="job.id"
            :can-manage="app.can(Action.ManageTriggers)"
          />

          <RunLimitsPanel
            :limits="job.limits"
            :can-edit="job.can_edit_limits"
            description="Runs of this job use these. The next run picks up a change."
            inherited-from="the workspace limit"
            :notes="{ max_spend_cents: spendNote }"
            :saving="savingLimits"
            :error="limitsError"
            @save="(values) => saveLimits({ jobId, values })"
          />
        </div>

        <aside class="panel run-details">
          <h2>Details</h2>
          <dl>
            <div>
              <dt>Repository</dt>
              <dd>
                <RouterLink
                  :to="workspacePath(`/repositories/${job.repository_id}`)"
                  class="detail-link"
                  >{{ job.repository }}</RouterLink
                >
              </dd>
            </div>
            <div>
              <dt>Defined in</dt>
              <dd>
                <code>.secondshift.yaml</code> → <code>{{ job.key }}</code>
              </dd>
            </div>
            <div>
              <dt>Schedule</dt>
              <dd v-if="job.cron" :title="job.cron">
                {{ describeCron(job.cron) }}
                <span class="run-details-muted">· {{ job.timezone }}</span>
              </dd>
              <dd v-else>
                {{
                  job.triggers.length
                    ? 'None. A webhook or Run now starts it.'
                    : 'Manual only. Start it with Run now.'
                }}
              </dd>
            </div>
            <div v-if="job.triggers.length">
              <dt>Triggers</dt>
              <dd><a href="#triggers" class="detail-link">Webhook</a></dd>
            </div>
            <div v-if="job.open_pull_request">
              <dt>Changes</dt>
              <dd v-if="job.pull_requests_allowed">Opens a draft pull request</dd>
              <dd v-else-if="!job.can_open_pull_requests">
                Asks for a draft pull request, but local repositories cannot open one. Each run's
                changes are kept as a download.
              </dd>
              <dd v-else>
                Asks for a draft pull request. An owner must turn on
                <RouterLink
                  :to="{
                    path: workspacePath(`/repositories/${job.repository_id}`),
                    hash: '#draft-pull-requests',
                  }"
                  class="detail-link"
                  >Draft pull requests</RouterLink
                >
                for the repository. GitHub needs Contents and Pull requests write access.
              </dd>
            </div>
            <div v-if="job.open_issues">
              <dt>Issues</dt>
              <dd v-if="job.issues_allowed">
                Opens up to {{ countLabel(job.open_issues.max, 'issue') }} per run<template
                  v-if="job.open_issues.labels.length"
                  >, labeled
                  <template v-for="(label, index) in job.open_issues.labels" :key="label"
                    ><code>{{ label }}</code
                    >{{ index < job.open_issues.labels.length - 1 ? ', ' : '' }}</template
                  ></template
                >
              </dd>
              <dd v-else-if="!job.can_open_pull_requests">
                Asks to open issues, but local repositories cannot receive them. Proposed issues are
                listed on each run.
              </dd>
              <dd v-else>
                Asks to open issues. An owner must turn on
                <RouterLink
                  :to="{
                    path: workspacePath(`/repositories/${job.repository_id}`),
                    hash: '#issues',
                  }"
                  class="detail-link"
                  >Issues</RouterLink
                >
                for the repository. GitHub needs Issues write access.
              </dd>
            </div>
            <div v-if="job.comment_on_pull_request">
              <dt>Comments</dt>
              <dd v-if="job.pull_request_comments_allowed">
                Posts each review on its pull request
              </dd>
              <dd v-else-if="!job.can_open_pull_requests">
                Asks to comment on pull requests, but local repositories have none.
              </dd>
              <dd v-else>
                Asks to comment on pull requests. An owner must turn on
                <RouterLink
                  :to="{
                    path: workspacePath(`/repositories/${job.repository_id}`),
                    hash: '#pull-request-comments',
                  }"
                  class="detail-link"
                  >Pull request comments</RouterLink
                >
                for the repository. The GitHub App needs Pull requests write access.
              </dd>
            </div>
            <div>
              <dt>Synced commit</dt>
              <dd>
                <code>{{ job.repository_revision.slice(0, 12) }}</code>
              </dd>
            </div>
            <div v-if="job.environment !== 'default'">
              <dt>Environment</dt>
              <dd>
                <code>{{ job.environment }}</code>
                <span v-if="job.environment_problem" class="run-details-muted">
                  · Not on this server</span
                >
              </dd>
            </div>
            <div v-if="job.setup.length">
              <dt>Setup</dt>
              <dd class="setup-commands">
                <code v-for="(command, index) in job.setup" :key="index">{{ command }}</code>
                <span class="run-details-muted"
                  >Runs before the agent, with access to package registries only.</span
                >
              </dd>
            </div>
            <div>
              <dt>History</dt>
              <dd>{{ historyLabel(job.history) }}</dd>
            </div>
            <div v-if="job.max_parallel_runs > 1">
              <dt>Runs at once</dt>
              <dd>Up to {{ job.max_parallel_runs }}, started by triggers</dd>
            </div>
            <div>
              <dt>External access</dt>
              <dd>
                {{
                  job.capabilities.length
                    ? countLabel(job.capabilities.length, 'connection')
                    : 'None requested'
                }}
              </dd>
            </div>
          </dl>
        </aside>
      </div>
    </template>
  </div>
</template>
