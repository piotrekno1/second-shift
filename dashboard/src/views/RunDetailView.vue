<script setup lang="ts">
import InlineNotice from '../components/InlineNotice.vue'
import FixFindingDialog from '../components/FixFindingDialog.vue'
import { workspacePath } from '../services/workspace'
import PageNotice from '../components/PageNotice.vue'
import PanelHeader from '../components/PanelHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import AppIcon from '../components/AppIcon.vue'
import CopyButton from '../components/CopyButton.vue'
import FailureLabel from '../components/FailureLabel.vue'
import { useQuery, useQueryCache } from '@pinia/colada'
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Button from 'primevue/button'
import PageHeader from '../components/PageHeader.vue'
import PullRequestLink from '../components/PullRequestLink.vue'
import RunTimeline from '../components/RunTimeline.vue'
import StatusPill from '../components/StatusPill.vue'
import DocsLink from '../components/DocsLink.vue'
import { usageWaitText } from '../utils/agents'
import { DocsPage } from '../utils/docs'
import { useAction } from '../composables/useAction'
import { runsChanged } from '../queries/changes'
import { runQuery } from '../queries/runs'
import { api, data } from '../services/api'
import {
  runChangesUrl,
  runFileUrl,
  runTaskAgain,
  savedFileUrl,
  startJobRun,
} from '../services/runs'
import { useAppStore } from '../stores/app'
import type { components } from '../generated/api'
import type { RunDelivery } from '../types'
import { isDeliveryInProgress, isRunActive } from '../utils/runStatus'
import { Action } from '../utils/permissions'
import { countLabel, formatBytes, formatDate, runStats, utcTitle, zoneName } from '../utils/format'
import { renderMarkdown } from '../utils/markdown'
import { effortLabel, effortName, runModelLabel } from '../utils/models'
import { runOutputLink } from '../utils/runOutputLink'
import { runBlocker } from '../utils/readiness'
import { startedByLabel } from '../utils/triggers'
import { errorMessage } from '../services/api'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { useSkillCatalog } from '../composables/useSkillCatalog'
import {
  CodeChange,
  DeliveryKind,
  productLabel,
  scheduleFor,
  skillForSource,
  suggestedNotify,
} from '../utils/skillCatalog'
import { SCHEDULE_CHOICES, ScheduleChoice, scheduleYaml } from '../utils/skills'
import { randomKey } from '../utils/ids'

const POLL_MS = 2000

const app = useAppStore()
const route = useRoute()
const router = useRouter()
const cache = useQueryCache()
const confirmingStop = ref(false)
const now = ref(Date.now())
let pollTimer: number | null = null

const runId = computed(() => Number(route.params.id))
const fixPosition = computed(() => {
  const position = Number(route.query.fix)
  return Number.isInteger(position) && position > 0 && position <= 20 ? position : null
})
function closeFix(): void {
  const query = { ...route.query }
  delete query.fix
  delete query.all
  void router.replace({ query })
}
function showFixRun(id: number): void {
  void router.push(workspacePath(`/runs/${id}`))
}
const {
  data: run,
  error: loadError,
  isPending: loading,
  refetch,
} = useQuery(() => runQuery(runId.value))
const { running: action, error: actionError, run: act } = useAction()
const error = computed(
  () => actionError.value ?? (loadError.value ? errorMessage(loadError.value) : null),
)
const stopping = computed(() => action.value === 'stop')
const rerunning = computed(() => action.value === 'again')
const retrying = computed(() => Number(action.value?.match(/^retry-(\d+)$/)?.[1]) || null)
const active = computed(() => (run.value ? isRunActive(run.value.status) : false))
// A delivery being retried can still change after the run has finished.
// Why Run again would be refused. The job may be gone from the list, and then the server decides.
const rerunBlocker = computed(() => {
  const job = [...app.jobs, ...app.removedJobs].find((item) => item.id === run.value?.job_id)
  if (!job) return ''
  const repository = app.repositories.find((item) => item.id === job.repository_id)
  return runBlocker(job, repository?.enabled ?? true, app.overview?.execution, app.connections)
})
const changing = computed(
  () => active.value || Boolean(run.value?.deliveries.some(isDeliveryInProgress)),
)
const DELIVERY_LABELS: Record<RunDelivery['status'], string> = {
  pending: 'Sending',
  retrying: 'Retrying',
  delivered: 'Delivered',
  skipped: 'Skipped',
  failed: 'Failed',
}
// Drafts, issues, hand-backs and comments reach GitHub after the run, and
// always say what happened.
const OPENS_ON_GITHUB = new Set<RunDelivery['kind']>([
  'pull_request',
  'issues',
  'hand_back',
  'comment',
])
function deliveryLabel(delivery: RunDelivery): string {
  if (!OPENS_ON_GITHUB.has(delivery.kind)) return DELIVERY_LABELS[delivery.status]
  if (delivery.kind === 'hand_back' && delivery.status === 'delivered') return 'Handed back'
  // These wait for the run to finish, so pending is not sending yet.
  if (delivery.status === 'pending' && active.value) return 'After the run'
  if (delivery.kind === 'comment') {
    return delivery.status === 'delivered' ? 'Posted' : DELIVERY_LABELS[delivery.status]
  }
  if (delivery.status === 'pending') return 'Opening'
  return delivery.status === 'delivered' ? 'Opened' : DELIVERY_LABELS[delivery.status]
}
const subtitle = computed(() =>
  run.value
    ? `${run.value.job} · ${run.value.repository}`
    : loading.value
      ? 'Loading run…'
      : 'This run could not be loaded',
)
// Reports taller than this start collapsed, so the page never nests a scrollbar.
const REPORT_COLLAPSED_PX = 640

const stats = computed(() => (run.value ? runStats(run.value, now.value) : []))
const modelLabel = computed(() =>
  run.value
    ? [runModelLabel(run.value), effortLabel(run.value.effort)].filter(Boolean).join(' · ')
    : '',
)
const timelineZone = computed(() =>
  zoneName(run.value?.events[0]?.created_at ?? run.value?.created_at ?? new Date().toISOString()),
)
const taskInstructionsHtml = computed(() =>
  run.value?.submission_input ? renderMarkdown(run.value.submission_input) : '',
)
const reportHtml = computed(() =>
  run.value?.output_excerpt
    ? renderMarkdown(run.value.output_excerpt, (href) => runOutputLink(href, runId.value))
    : '',
)
const inputFile = computed(() => run.value?.files.find((file) => file.name === 'input') ?? null)
const outputFile = computed(() => run.value?.files.find((file) => file.name === 'output') ?? null)
const excerptOnly = computed(() =>
  Boolean(
    run.value?.output_size_bytes && run.value.output_size_bytes > run.value.output_excerpt.length,
  ),
)
const hasFiles = computed(() =>
  Boolean(
    run.value &&
    (run.value.changes || run.value.saved_files.length || run.value.skipped_files.length),
  ),
)
// Steps matter while a run is in progress or after it fails. On success they are routine.
const timelineOpen = computed(() => run.value?.status !== 'succeeded')
const activeNote = computed(() => {
  if (run.value?.status !== 'queued') return 'Running now · this page updates live'
  if (new Date(run.value.scheduled_for).getTime() > now.value)
    return `Starts no earlier than ${formatDate(run.value.scheduled_for)}`
  if (run.value.waits_for_usage) return usageWaitText(run.value.usage_paused_until)
  return run.value.job_id === null
    ? 'Waiting for a repository slot or worker capacity. Tasks run one at a time per repository.'
    : 'Waiting to start…'
})

// A queued run has done nothing yet, so only a running one asks first.
function askToStop(): void {
  if (run.value?.status === 'running') confirmingStop.value = true
  else void stop()
}

async function stop(): Promise<void> {
  const runId = run.value?.id
  if (!runId) return
  await act('stop', async () => {
    await api.POST('/api/runs/{run_id}/stop', { params: { path: { run_id: runId } } })
    // This page is one of the runs, so it refetches too.
    await runsChanged(cache)
  })
  confirmingStop.value = false
}

async function retry(delivery: RunDelivery): Promise<void> {
  const runId = run.value?.id
  if (!runId) return
  await act(`retry-${delivery.id}`, async () => {
    await api.POST('/api/runs/{run_id}/deliveries/{delivery_id}/retry', {
      params: { path: { run_id: runId, delivery_id: delivery.id } },
    })
    await refetch()
  })
}

const reportElement = ref<HTMLElement | null>(null)
const reportExpanded = ref(false)
const reportOverflows = ref(false)

watch(
  reportHtml,
  async () => {
    await nextTick()
    reportOverflows.value = (reportElement.value?.scrollHeight ?? 0) > REPORT_COLLAPSED_PX
  },
  { immediate: true },
)

function stopPolling(): void {
  if (pollTimer !== null) window.clearInterval(pollTimer)
  pollTimer = null
}

function startPolling(): void {
  stopPolling()
  pollTimer = window.setInterval(() => {
    now.value = Date.now()
    if (!document.hidden) void refetch()
  }, POLL_MS)
}

// A task that tried a skill from another repository can become a job.
const catalog = useSkillCatalog()
const listed = computed(() => {
  const source = run.value?.skill_source
  if (!run.value || !source) return undefined
  return skillForSource(catalog.value, source.repository, run.value.skill_path)
})
// A try that worked is when someone decides to keep it, so that becomes the next step.
const tried = computed(
  () =>
    run.value?.job_id === null &&
    Boolean(run.value.skill_source) &&
    run.value.status === 'succeeded',
)
const scheduling = ref(false)
const scheduleName = ref('')
const scheduleChoice = ref<ScheduleChoice>(ScheduleChoice.Weekly)
const notifyChoice = ref<string[]>([])
const pullRequestChoice = ref(false)
const issuesChoice = ref(false)
const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone
const notifyOptions = computed(() =>
  app.connections.filter(
    (connection) => connection.kind === 'notification' && connection.status === 'connected',
  ),
)
const suggests = (kind: DeliveryKind): boolean =>
  Boolean(listed.value?.suggested_delivery.some((delivery) => delivery.kind === kind))
// A pull request only makes sense for a skill that changes code.
const offersPullRequest = computed(
  () => listed.value?.code === CodeChange.Patch || suggests(DeliveryKind.PullRequest),
)
const offersIssues = computed(() => suggests(DeliveryKind.Issues))
const usesServices = computed(() =>
  (listed.value?.needs ?? [])
    .filter((need) => !need.optional)
    .map((need) => productLabel(need.service)),
)

function openSchedule(): void {
  scheduleName.value = listed.value?.name ?? run.value?.job ?? ''
  scheduleError.value = ''
  scheduleChoice.value = scheduleFor(listed.value)
  notifyChoice.value = suggestedNotify(listed.value, app.connections)
  pullRequestChoice.value = suggests(DeliveryKind.PullRequest)
  issuesChoice.value = suggests(DeliveryKind.Issues)
  scheduling.value = true
}

const scheduleCron = computed(
  () => SCHEDULE_CHOICES.find((choice) => choice.value === scheduleChoice.value)!.cron,
)
const scheduleText = computed(() => {
  const source = run.value?.skill_source
  if (!run.value || !source) return ''
  return scheduleYaml({
    name: scheduleName.value.trim() || 'Skill',
    repository: source.repository,
    path: run.value.skill_path,
    commitSha: source.commit_sha,
    schedule: scheduleCron.value,
    timezone,
    notify: notifyChoice.value,
    pullRequest: offersPullRequest.value && pullRequestChoice.value,
    issues: offersIssues.value && issuesChoice.value,
    // Runs don't record which tools they were given, so people add requires themselves.
    mcps: [],
  })
})

// SecondShift can commit the job itself, through a draft pull request.
const schedulesByPullRequest = computed(
  () => Boolean(run.value?.schedules_by_pull_request) && app.can(Action.RunJobs),
)
const proposing = ref(false)
const scheduleError = ref('')
// Kept per run, so reopening the dialog shows the draft instead of offering another.
const proposed = ref<components['schemas']['ScheduledSkillSchema'] | null>(null)
watch(
  () => run.value?.id,
  () => {
    proposed.value = null
  },
)

async function proposeSchedule(): Promise<void> {
  if (!run.value || !scheduleName.value.trim()) return
  proposing.value = true
  scheduleError.value = ''
  try {
    proposed.value = await data(
      api.POST('/api/runs/{run_id}/schedule', {
        params: { path: { run_id: run.value.id } },
        body: {
          name: scheduleName.value.trim(),
          schedule: scheduleCron.value,
          timezone,
          notify: notifyChoice.value,
          open_pull_request: offersPullRequest.value && pullRequestChoice.value,
          open_issues: offersIssues.value && issuesChoice.value,
        },
      }),
    )
  } catch (caught) {
    scheduleError.value = errorMessage(caught)
  } finally {
    proposing.value = false
  }
}

// A retry after a lost response keeps its key, so it finds the first new run.
let againKey = randomKey()

async function runAgain(): Promise<void> {
  const current = run.value
  if (!current) return
  await act('again', async () => {
    const started =
      current.job_id === null
        ? await runTaskAgain(current.id, againKey)
        : await startJobRun(current.job_id)
    againKey = randomKey()
    void runsChanged(cache)
    await router.push(workspacePath(`/runs/${started.id}`))
  })
}

watch(runId, () => {
  reportExpanded.value = false
})

// Poll only while the run or one of its deliveries can still change.
watch(changing, (isChanging) => (isChanging ? startPolling() : stopPolling()))

onUnmounted(stopPolling)
</script>

<template>
  <div class="page run-detail-page">
    <PageHeader
      compact
      :title="`Run #${runId}`"
      :description="subtitle"
      :parent="{ label: 'Runs', to: workspacePath('/runs') }"
    >
      <Button
        v-if="active && app.can(Action.RunJobs)"
        label="Stop"
        severity="secondary"
        :loading="stopping"
        @click="askToStop"
      />
      <Button
        v-if="run?.job_id === null && !run.is_review_fix && run.skill_source && !active && !tried"
        label="Schedule this skill"
        severity="secondary"
        @click="openSchedule"
      >
        <template #icon><AppIcon name="calendar-clock-outline" /></template>
      </Button>
      <Button
        v-if="run && !run.is_review_fix && !active && app.can(Action.RunJobs)"
        :class="{ 'main-action': !tried }"
        :severity="tried ? 'secondary' : undefined"
        label="Run again"
        :title="rerunBlocker || undefined"
        :disabled="Boolean(rerunBlocker)"
        :loading="rerunning"
        @click="runAgain"
      >
        <template #icon><AppIcon name="replay" /></template>
      </Button>
    </PageHeader>

    <EmptyState v-if="loading" panel icon="loading" title="Loading run" />
    <EmptyState
      v-else-if="!run"
      panel
      icon="alert-outline"
      title="Run unavailable"
      :text="error ?? undefined"
    />
    <FixFindingDialog
      v-if="run && fixPosition && app.can(Action.RunJobs)"
      :key="`${runId}-${fixPosition}`"
      :run-id="runId"
      :position="fixPosition"
      :select-all="route.query.all === '1'"
      @close="closeFix"
      @started="showFixRun"
    />
    <template v-if="run">
      <PageNotice v-if="error" tone="error">{{ error }}</PageNotice>
      <PageNotice v-if="fixPosition && !app.can(Action.RunJobs)" tone="warning">
        Only workspace owners and admins can request a fix.
      </PageNotice>

      <section class="panel run-status-panel" :class="run.status" aria-live="polite">
        <div class="run-status-line">
          <StatusPill :status="run.status" />
          <span
            v-for="stat in stats"
            :key="stat.key"
            class="run-stat"
            :class="{ warn: stat.warn }"
            :title="stat.title"
            >{{ stat.text }}</span
          >
          <span v-if="modelLabel" class="run-stat-quiet" :title="run.models.join(', ')">{{
            modelLabel
          }}</span>
          <PullRequestLink v-if="run.pull_request" :pull-request="run.pull_request" />
          <code class="run-stat-quiet" :title="run.commit_sha">{{
            run.commit_sha.slice(0, 7)
          }}</code>
        </div>
        <p v-if="run.failure" class="run-headline run-failure-headline">
          <FailureLabel :label="run.failure.label" :canceled="run.status === 'canceled'" />
          <span>{{ run.failure.reason }}</span>
          <RouterLink
            v-if="run.failure.limit && run.job_id !== null"
            :to="{ path: workspacePath(`/jobs/${run.job_id}`), hash: '#limits' }"
            class="detail-link"
            >Change this job's limits <AppIcon name="arrow-right"
          /></RouterLink>
        </p>
        <p v-if="run.failure?.next_step" class="run-next-step">
          {{ run.failure.next_step }}
          <RouterLink
            v-if="run.failure.connection_id"
            :to="{
              path: workspacePath('/models'),
              query: { connection: String(run.failure.connection_id) },
            }"
            class="primary-action"
            >Fix the provider <AppIcon name="arrow-right"
          /></RouterLink>
          <RouterLink
            v-else-if="run.failure.login_id"
            :to="{ path: workspacePath('/models'), query: { login: String(run.failure.login_id) } }"
            class="primary-action"
            >Fix the subscription <AppIcon name="arrow-right"
          /></RouterLink>
        </p>
        <p v-else-if="active" class="run-headline run-active-note">
          <AppIcon
            :name="run.status === 'queued' ? 'clock-outline' : 'loading'"
            :spin="run.status === 'running'"
          />
          {{ activeNote }}
        </p>
        <p v-if="run.job_id === null && run.status === 'queued'" class="run-queue-help">
          <DocsLink :page="DocsPage.Tasks" section="queue-and-delayed-starts"
            >How the task queue works</DocsLink
          >
        </p>
      </section>

      <section v-if="tried" class="panel run-keep">
        <div class="run-keep-text">
          <strong>Keep {{ listed?.name ?? 'this skill' }} running?</strong>
          <span v-if="listed?.cadence">Suggested: {{ listed.cadence.toLowerCase() }}.</span>
        </div>
        <div class="run-keep-actions">
          <RouterLink to="/explore" class="run-keep-other">Try another skill</RouterLink>
          <Button label="Schedule it" class="main-action" @click="openSchedule">
            <template #icon><AppIcon name="calendar-clock-outline" /></template>
          </Button>
        </div>
      </section>

      <div class="run-layout">
        <div class="run-main">
          <details v-if="run.submission_input" class="panel task-input-panel" :open="active">
            <summary>
              <span>{{
                run.skill_path ? 'Additional instructions' : 'Task instructions'
              }}</span><span class="task-instructions-meta"
                >{{ run.skill_path ? 'For this run' : 'Written task'
                }}<AppIcon name="chevron-right"
              /></span>
            </summary>
            <!-- eslint-disable vue/no-v-html -- sanitized by renderMarkdown -->
            <article class="markdown-body task-instructions" v-html="taskInstructionsHtml" />
            <!-- eslint-enable vue/no-v-html -->
          </details>
          <section v-if="run.access_needs?.length" class="panel job-runs-panel run-access-panel">
            <PanelHeader
              title="Access it asked for"
              description="The agent said it needed these and this run did not have them. Nothing was granted."
            />
            <ul class="run-access-needs">
              <li v-for="need in run.access_needs" :key="need.service">
                <span class="run-access-service"
                  ><AppIcon name="key-variant" /><strong>{{ need.service }}</strong
                  ><code v-if="need.tools.length">{{ need.tools.join(', ') }}</code></span
                >
                <span v-if="need.reason" class="run-details-muted">{{ need.reason }}</span>
              </li>
            </ul>
            <p class="run-details-muted run-access-next">
              Connect a service in
              <RouterLink :to="workspacePath('/connections')" class="detail-link"
                >Connections</RouterLink
              >, then run it again. Tasks can use a connection when it does not require approval.
            </p>
          </section>
          <section
            v-if="run.missing_commands.length || run.shell_command_missing"
            class="panel job-runs-panel run-access-panel"
          >
            <PanelHeader title="Missing from the sandbox">
              <template #description>
                <p>
                  The agent ran commands that the
                  <code>{{ run.environment }}</code> environment's image does not have.
                </p>
              </template>
            </PanelHeader>
            <ul class="run-access-needs">
              <li v-for="command in run.missing_commands" :key="command">
                <span class="run-access-service"
                  ><AppIcon name="alert-outline" class="run-missing-icon" /><code>{{
                    command
                  }}</code></span
                >
              </li>
              <li v-if="run.shell_command_missing">
                <span class="run-access-service run-missing-shell"
                  ><AppIcon name="alert-outline" class="run-missing-icon" /><span
                    >A shell command ran a program the image lacks. Its output did not name
                    it.</span
                  ></span
                >
              </li>
            </ul>
            <p class="run-details-muted run-access-next">
              Pick an environment that has them with <code>environment:</code>, or ask the server
              admin to add them to this one's image.
              <DocsLink :page="DocsPage.RepositoryConfiguration" section="environments"
                >Environments</DocsLink
              >
            </p>
          </section>
          <section v-if="timelineOpen" class="panel job-runs-panel">
            <PanelHeader title="Timeline">
              <span class="run-details-muted">Times in {{ timelineZone }}</span>
            </PanelHeader>
            <RunTimeline v-if="run.events.length" :events="run.events" :pending="active" />
            <EmptyState
              v-else
              icon="timer-sand"
              title="Nothing has happened yet"
              text="Steps appear here once the run starts."
            />
          </section>

          <section
            v-if="run.output_excerpt || !run.failure"
            class="panel job-runs-panel run-report-panel"
          >
            <PanelHeader
              title="Report"
              :description="excerptOnly ? 'Showing the end of the report.' : undefined"
            >
              <div v-if="outputFile" class="run-report-actions">
                <RouterLink :to="workspacePath(`/runs/${run.id}/files/output`)" class="detail-link"
                  >Open <AppIcon name="arrow-top-right"
                /></RouterLink>
                <a :href="runFileUrl(run.id, 'output', true)" class="detail-link" download
                  >Download <AppIcon name="download"
                /></a>
              </div>
            </PanelHeader>
            <template v-if="run.output_excerpt">
              <!-- eslint-disable vue/no-v-html -- sanitized by renderMarkdown -->
              <article
                ref="reportElement"
                class="markdown-body run-report"
                :class="{ collapsed: reportOverflows && !reportExpanded }"
                v-html="reportHtml"
              />
              <!-- eslint-enable vue/no-v-html -->
              <button
                v-if="reportOverflows"
                type="button"
                class="run-report-toggle"
                @click="reportExpanded = !reportExpanded"
              >
                {{ reportExpanded ? 'Show less' : 'Show full report' }}
                <AppIcon :name="reportExpanded ? 'chevron-up' : 'chevron-down'" />
              </button>
            </template>
            <EmptyState
              v-else
              icon="text-box-outline"
              :title="active ? 'The report appears when the run finishes' : 'No report'"
            />
          </section>

          <section v-if="hasFiles" class="panel job-runs-panel run-files-panel">
            <PanelHeader title="Files" description="Kept from the sandbox when the run finished." />
            <div v-if="run.changes" class="run-files-changes">
              <div class="run-file-line">
                <span
                  ><strong>Changes</strong
                  ><span class="run-details-muted">
                    · {{ countLabel(run.changes.file_count, 'file')
                    }}<template v-if="run.changes.available && run.changes.size_bytes !== null">
                      · {{ formatBytes(run.changes.size_bytes) }}</template
                    ></span
                  ></span
                >
                <span v-if="run.changes.available" class="run-report-actions">
                  <a
                    :href="runChangesUrl(run.id)"
                    target="_blank"
                    rel="noopener"
                    class="detail-link"
                    >Open <AppIcon name="arrow-top-right"
                  /></a>
                  <a :href="runChangesUrl(run.id, true)" class="detail-link" download
                    >Download <AppIcon name="download"
                  /></a>
                </span>
                <span v-else class="run-details-muted">Larger than the limit, so not kept</span>
              </div>
              <details v-if="run.changes.files.length" class="run-changed-files">
                <summary>Changed files</summary>
                <ul>
                  <li v-for="path in run.changes.files" :key="path">
                    <code>{{ path }}</code>
                  </li>
                </ul>
                <p
                  v-if="run.changes.file_count > run.changes.files.length"
                  class="run-details-muted"
                >
                  And {{ run.changes.file_count - run.changes.files.length }} more in the patch.
                </p>
              </details>
            </div>
            <ul v-if="run.saved_files.length" class="run-saved-files">
              <li v-for="file in run.saved_files" :key="file.name" class="run-file-line">
                <span
                  ><code>{{ file.name }}</code
                  ><span class="run-details-muted">
                    · {{ formatBytes(file.size_bytes) }}</span
                  ></span
                >
                <a :href="savedFileUrl(run.id, file.name)" class="detail-link" download
                  >Download <AppIcon name="download"
                /></a>
              </li>
            </ul>
            <p
              v-for="file in run.skipped_files"
              :key="file.name"
              class="run-details-muted run-skipped-file"
            >
              Skipped <code>{{ file.name }}</code>: {{ file.reason }}
            </p>
          </section>

          <details v-if="!timelineOpen" class="panel run-timeline-fold">
            <summary>
              Timeline · {{ run.events.length }} steps · times in {{ timelineZone }}
            </summary>
            <RunTimeline :events="run.events" />
          </details>
        </div>

        <aside class="panel run-details">
          <h2>Details</h2>
          <dl>
            <div>
              <dt>{{ run.job_id === null ? 'Task' : 'Job' }}</dt>
              <dd>
                <RouterLink
                  v-if="run.job_id !== null"
                  :to="workspacePath(`/jobs/${run.job_id}`)"
                  class="detail-link"
                  >{{ run.job }}</RouterLink><span v-else>{{ run.job }}</span>
              </dd>
            </div>
            <div>
              <dt>Repository</dt>
              <dd>
                <RouterLink
                  :to="workspacePath(`/repositories/${run.repository_id}`)"
                  class="detail-link"
                  >{{ run.repository }}</RouterLink
                >
              </dd>
            </div>
            <div>
              <dt>Instructions</dt>
              <dd>
                <code v-if="run.skill_path">{{ run.skill_path }}</code><span v-else
                  >Written task</span
                >
              </dd>
            </div>
            <div v-if="run.skill_source">
              <dt>Skill from</dt>
              <dd>
                <a
                  :href="run.skill_source.url"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="detail-link"
                  >{{ run.skill_source.repository }} @
                  <code>{{ run.skill_source.commit_sha.slice(0, 7) }}</code></a
                >
              </dd>
            </div>
            <div>
              <dt>Agent</dt>
              <dd>{{ run.execution_agent ?? run.model_provider ?? 'None' }}</dd>
            </div>
            <div v-if="run.models.length">
              <dt>{{ run.models.length === 1 ? 'Model' : 'Models' }}</dt>
              <dd>
                <template v-for="(name, index) in run.models" :key="name"
                  ><template v-if="index">, </template><code>{{ name }}</code></template
                >
              </dd>
            </div>
            <div v-if="run.effort">
              <dt>Effort</dt>
              <dd>{{ effortName(run.effort) }}</dd>
            </div>
            <div v-if="run.runner">
              <dt>Runner</dt>
              <dd>{{ run.runner }}</dd>
            </div>
            <div>
              <dt>Started by</dt>
              <dd>
                {{ startedByLabel(run.started_by, run.started_by_person) }}
              </dd>
            </div>
            <div v-if="run.job_id === null">
              <dt>Not before</dt>
              <dd :title="utcTitle(run.scheduled_for)">{{ formatDate(run.scheduled_for) }}</dd>
            </div>
            <div>
              <dt>Queued</dt>
              <dd :title="utcTitle(run.created_at)">{{ formatDate(run.created_at) }}</dd>
            </div>
            <div>
              <dt>Started</dt>
              <dd :title="utcTitle(run.started_at)">{{ formatDate(run.started_at) }}</dd>
            </div>
            <div>
              <dt>Finished</dt>
              <dd :title="utcTitle(run.finished_at)">{{ formatDate(run.finished_at) }}</dd>
            </div>
            <div>
              <dt>Agent input</dt>
              <dd v-if="inputFile">
                <RouterLink :to="workspacePath(`/runs/${run.id}/files/input`)" class="detail-link"
                  >Open</RouterLink
                ><span class="run-details-muted"> · {{ formatBytes(inputFile.size_bytes) }}</span>
              </dd>
              <dd v-else class="run-details-muted">
                {{ active ? 'Stored when the run starts' : 'Not stored' }}
              </dd>
            </div>
            <div v-if="run.deliveries.length">
              <dt>Delivery</dt>
              <dd v-for="delivery in run.deliveries" :key="delivery.id" class="run-delivery">
                <span :title="delivery.target">{{
                  delivery.kind === 'pull_request'
                    ? `Draft pull request into ${delivery.target.split(' into ').pop()}`
                    : delivery.target
                }}</span>
                <span
                  class="run-delivery-status"
                  :class="delivery.status"
                  :title="delivery.message || undefined"
                >
                  · {{ deliveryLabel(delivery) }}</span
                >
                <a
                  v-if="delivery.url"
                  class="run-delivery-link"
                  :href="delivery.url"
                  target="_blank"
                  rel="noopener noreferrer"
                  >{{ delivery.message || 'Open on GitHub' }}<AppIcon name="open-in-new"
                /></a>
                <span
                  v-else-if="
                    delivery.message &&
                    (delivery.status === 'failed' ||
                      delivery.status === 'retrying' ||
                      OPENS_ON_GITHUB.has(delivery.kind))
                  "
                  class="run-details-muted run-delivery-reason"
                  >{{ delivery.message }}</span
                >
                <ul
                  v-if="delivery.kind === 'issues' && run.issues.length"
                  class="run-delivery-issues"
                >
                  <li v-for="issue in run.issues" :key="issue.title">
                    <a
                      v-if="issue.url"
                      class="run-delivery-link"
                      :href="issue.url"
                      target="_blank"
                      rel="noopener noreferrer"
                      >#{{ issue.number }} {{ issue.title }}<AppIcon name="open-in-new"
                    /></a>
                    <span v-else>{{ issue.title }}</span>
                  </li>
                </ul>
                <Button
                  v-if="delivery.retryable && app.can(Action.RunJobs)"
                  class="run-delivery-retry"
                  label="Retry"
                  size="small"
                  severity="secondary"
                  :loading="retrying === delivery.id"
                  @click="retry(delivery)"
                />
              </dd>
            </div>
          </dl>
        </aside>
      </div>
      <Dialog
        v-model:visible="confirmingStop"
        modal
        header="Stop this run?"
        :style="{ width: 'min(440px, calc(100vw - 32px))' }"
      >
        <p class="run-details-muted">
          Its sandbox is removed and the work so far is lost. The run ends as canceled.
        </p>
        <template #footer>
          <Button label="Keep running" severity="secondary" text @click="confirmingStop = false" />
          <Button label="Stop" severity="danger" :loading="stopping" @click="stop" />
        </template>
      </Dialog>
      <Dialog
        v-model:visible="scheduling"
        modal
        header="Schedule this skill"
        :style="{ width: 'min(640px, calc(100vw - 32px))' }"
      >
        <p v-if="proposed" class="schedule-proposed">
          <AppIcon name="check" />
          <span
            >Opened
            <a :href="proposed.url" target="_blank" rel="noopener noreferrer"
              >draft pull request #{{ proposed.number }}</a
            >. The job starts once it is merged and {{ run.repository }} syncs.</span
          >
        </p>
        <p v-else-if="schedulesByPullRequest" class="run-details-muted">
          SecondShift opens a draft pull request that adds this job to
          <code>.secondshift.yaml</code> in {{ run.repository }}. It pins the commit this run used.
        </p>
        <p v-else class="run-details-muted">
          Add this job to <code>.secondshift.yaml</code> in {{ run.repository }} and commit it. It
          pins the commit this run used.
        </p>
        <div class="schedule-choices">
          <label class="schedule-label" for="schedule-name">Name</label>
          <div class="schedule-control">
            <InputText
              id="schedule-name"
              v-model="scheduleName"
              class="schedule-select"
              maxlength="200"
              autocomplete="off"
            />
          </div>
          <label class="schedule-label" for="schedule-when">When</label>
          <div class="schedule-control">
            <Select
              v-model="scheduleChoice"
              input-id="schedule-when"
              class="schedule-select"
              :options="SCHEDULE_CHOICES"
              option-label="label"
              option-value="value"
            />
            <small v-if="scheduleChoice !== ScheduleChoice.Manual">{{ timezone }} time</small>
          </div>
          <span id="schedule-results" class="schedule-label">Where results go</span>
          <div class="schedule-control" role="group" aria-labelledby="schedule-results">
            <span>Every run keeps its report in Runs.</span>
            <label v-for="connection in notifyOptions" :key="connection.id" class="schedule-check">
              <input v-model="notifyChoice" type="checkbox" :value="connection.binding_key" />
              <span>Send it to {{ connection.display_name || connection.binding_key }}</span>
            </label>
            <label v-if="offersIssues" class="schedule-check">
              <input v-model="issuesChoice" type="checkbox" />
              <span>Propose GitHub issues</span>
            </label>
            <label v-if="offersPullRequest" class="schedule-check">
              <input v-model="pullRequestChoice" type="checkbox" />
              <span>Open a draft pull request with its changes</span>
            </label>
            <small v-if="!notifyOptions.length"
              >To send it to Slack or email too,
              <RouterLink :to="workspacePath('/connections')" class="schedule-link"
                >add a webhook</RouterLink
              >.</small
            >
          </div>
        </div>
        <pre class="run-output schedule-skill-yaml">{{ scheduleText }}</pre>
        <p v-if="usesServices.length" class="run-details-muted">
          It uses {{ usesServices.join(' and ') }}. Add the tools it needs under
          <code>requires</code>, and an owner approves them.
        </p>
        <InlineNotice v-if="scheduleError" class="schedule-error">{{ scheduleError }}</InlineNotice>
        <template #footer>
          <Button label="Close" severity="secondary" text @click="scheduling = false" />
          <CopyButton
            :value="scheduleText"
            :severity="schedulesByPullRequest && !proposed ? 'secondary' : undefined"
            :class="{ 'main-action': !schedulesByPullRequest || proposed }"
          />
          <Button
            v-if="schedulesByPullRequest && !proposed"
            label="Open pull request"
            class="main-action"
            :loading="proposing"
            :disabled="!scheduleName.trim()"
            @click="proposeSchedule"
            ><template #icon><AppIcon name="source-pull" /></template
          ></Button>
        </template>
      </Dialog>
    </template>
  </div>
</template>

<style scoped>
.run-access-needs {
  display: grid;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}
.run-access-needs li {
  display: grid;
  gap: 4px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-size: var(--text-sm);
}
.run-access-service {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.run-access-service code {
  color: var(--muted);
  font-size: var(--text-xs);
  overflow-wrap: anywhere;
}
.run-missing-icon {
  flex: none;
  color: var(--amber);
}
.run-missing-shell {
  flex-wrap: nowrap;
  align-items: flex-start;
}
.run-access-next {
  margin: 12px 0 0;
  font-size: var(--text-xs);
}
.run-keep {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px 20px;
  margin-bottom: 16px;
  padding: 14px 18px;
}
.run-keep-text {
  display: grid;
  gap: 2px;
}
.run-keep-text span {
  color: var(--muted);
  font-size: var(--text-sm);
}
.run-keep-actions {
  display: flex;
  align-items: center;
  gap: 16px;
}
.run-keep-other {
  color: var(--muted);
  font-size: var(--text-sm);
  text-decoration: underline;
  text-underline-offset: 3px;
}
.run-keep-other:hover {
  color: var(--ink);
}
.schedule-choices {
  display: grid;
  grid-template-columns: 130px minmax(0, 1fr);
  align-items: baseline;
  gap: 18px 16px;
  margin: 16px 0 0;
}
.schedule-label {
  font-size: var(--text-sm);
  font-weight: 600;
}
.schedule-control {
  display: grid;
  justify-items: start;
  gap: 8px;
  min-width: 0;
  font-size: var(--text-sm);
}
.schedule-select {
  width: min(100%, 280px);
}
.schedule-control small {
  color: var(--subtle);
  font-size: var(--text-xs);
}
.schedule-link {
  color: var(--ink);
  text-decoration: underline;
  text-underline-offset: 3px;
}
.schedule-check {
  display: flex;
  align-items: center;
  gap: 8px;
}
.schedule-check input {
  margin: 0;
  accent-color: var(--ink);
}
@media (max-width: 560px) {
  .schedule-choices {
    grid-template-columns: minmax(0, 1fr);
    gap: 6px;
  }
  .schedule-control + .schedule-label {
    margin-top: 12px;
  }
}
.schedule-proposed {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin: 0 0 4px;
}
.schedule-proposed .app-icon {
  flex: none;
  width: 18px;
  height: 18px;
  margin-top: 2px;
  color: var(--mint);
}
.schedule-proposed a {
  color: var(--ink);
}
.schedule-error {
  margin-top: 12px;
}
.schedule-skill-yaml {
  margin: 20px 0 0;
  white-space: pre;
  overflow-x: auto;
}
.run-queue-help {
  margin: 12px 0 0;
  color: var(--muted);
  font-size: var(--text-xs);
}
.run-queue-help a {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.run-detail-page :deep(.page-header > div:first-child) {
  min-width: 0;
  max-width: 100%;
}
.run-detail-page :deep(.page-header p) {
  overflow-wrap: anywhere;
}
.task-input-panel {
  padding: 20px;
}
.task-input-panel > summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  list-style: none;
  color: var(--muted);
  font-size: var(--text-md);
  font-weight: 500;
  cursor: pointer;
}
.task-input-panel > summary::-webkit-details-marker {
  display: none;
}
.task-input-panel > summary:focus-visible {
  outline: 2px solid var(--focus);
  outline-offset: 6px;
  border-radius: var(--radius-sm);
}
.task-input-panel .app-icon {
  flex: none;
  font-size: 14px;
}
.task-input-panel[open] > summary {
  color: var(--ink);
}
.task-input-panel[open] .app-icon {
  transform: rotate(90deg);
}
.task-instructions-meta {
  display: flex;
  align-items: center;
  gap: 12px;
  color: var(--subtle);
  font-size: var(--text-xs);
  font-weight: 400;
}
.task-instructions {
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid var(--border);
  color: var(--muted);
  font-size: var(--text-sm);
  line-height: 1.75;
  overflow-wrap: anywhere;
}
.task-instructions :deep(> :first-child) {
  margin-top: 0;
}
.task-instructions :deep(> :last-child) {
  margin-bottom: 0;
}
.task-instructions :deep(h1),
.task-instructions :deep(h2),
.task-instructions :deep(h3) {
  color: var(--ink);
  font-size: var(--text-md);
  font-weight: 500;
}
.run-files-panel {
  display: grid;
  gap: 12px;
}
.run-file-line {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;
  font-size: var(--text-sm);
  overflow-wrap: anywhere;
}
.run-saved-files {
  display: grid;
  gap: 8px;
  margin: 0;
  padding: 12px 0 0;
  border-top: 1px solid var(--border);
  list-style: none;
}
.run-files-changes + .run-saved-files {
  margin-top: 4px;
}
.run-changed-files {
  margin-top: 8px;
  font-size: var(--text-xs);
}
.run-changed-files summary {
  color: var(--muted);
  cursor: pointer;
}
.run-changed-files ul {
  display: grid;
  gap: 4px;
  margin: 8px 0 0;
  padding-left: 16px;
}
.run-skipped-file {
  margin: 0;
  font-size: var(--text-xs);
}
.run-delivery + .run-delivery {
  margin-top: 6px;
}
.run-delivery-status.delivered {
  color: var(--mint);
}
.run-delivery-status.failed {
  color: var(--danger);
}
.run-delivery-status.retrying {
  color: var(--amber);
}
.run-delivery-status.pending,
.run-delivery-status.skipped {
  color: var(--subtle);
}
.run-delivery-reason {
  display: block;
  font-size: var(--text-xs);
}
.run-delivery-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-top: 2px;
  font-size: var(--text-xs);
  color: var(--ink);
  text-decoration: underline;
  text-underline-offset: 3px;
}
.run-delivery-link .app-icon {
  font-size: 12px;
}
.run-delivery-retry {
  margin-top: 6px;
}
.run-delivery-issues {
  margin: 4px 0 0;
  padding: 0;
  list-style: none;
  font-size: var(--text-xs);
}
.run-delivery-issues li + li {
  margin-top: 2px;
}
@media (max-width: 540px) {
  .task-input-panel {
    padding: 16px 20px;
  }
}
</style>
