<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import PageNotice from './PageNotice.vue'
// Job rows with their access review and Run button. The Jobs page and a
// repository's page both use it, so a job looks and acts the same in both.
import { computed, onBeforeUnmount, ref } from 'vue'
import AppIcon from './AppIcon.vue'
import JobAccessReview from './JobAccessReview.vue'
import RunReviewDialog from './RunReviewDialog.vue'
import ListRow from './ListRow.vue'
import StatusPill from './StatusPill.vue'
import { useAction } from '../composables/useAction'
import { useStartJobRun } from '../queries/runs'
import { useAppStore } from '../stores/app'
import type { Job } from '../types'
import { Action } from '../utils/permissions'
import { REMOVED_JOB, runBlocker } from '../utils/readiness'
import { ceilingSentence } from '../utils/spend'
import { reviewsPullRequests } from '../utils/triggers'
import type { RunNowResult } from '../services/runs'
import {
  accessLabel,
  accessNeedsAction,
  formatDate,
  formatRelative,
  lastRunLine,
  formatSchedule,
  formatScheduled,
  jobState,
  utcTitle,
} from '../utils/format'

const props = withDefaults(
  defineProps<{
    jobs: Job[]
    /** Head each repository's jobs with its name. Only useful when several are listed. */
    groupByRepository?: boolean
    /** A job whose access review starts open. */
    review?: number | null
  }>(),
  { groupByRepository: false, review: null },
)

const app = useAppStore()
const expandedJobId = ref<number | null>(props.review)
const { running: action, error, run } = useAction()
const { mutateAsync: startRun } = useStartJobRun()
// The pull request job whose Run now is asking for a number.
const reviewing = ref<Job | null>(null)
const startedRun = ref<{ id: number; job: string; started: boolean } | null>(null)

const jobGroups = computed(() => {
  if (!props.groupByRepository) return [{ id: 0, name: '', jobs: props.jobs }]
  const groups = new Map<number, { id: number; name: string; jobs: Job[] }>()
  for (const job of props.jobs) {
    const group = groups.get(job.repository_id) ?? {
      id: job.repository_id,
      name: job.repository,
      jobs: [],
    }
    group.jobs.push(job)
    groups.set(job.repository_id, group)
  }
  return [...groups.values()]
})

// Jobs whose latest finished run failed, as Overview and the Jobs filter count them.
const failing = computed(
  () => new Set((app.overview?.failing_jobs ?? []).map((item) => item.job_id)),
)

/** The skill's folder name, which is how people refer to it. */
function skillName(path: string): string {
  const parts = path.split('/').filter(Boolean)
  return parts.at(-1)?.toLowerCase() === 'skill.md'
    ? (parts.at(-2) ?? path)
    : (parts.at(-1) ?? path)
}

/** Why Run now would be refused for this job, or ''. */
function runBlockedBy(job: Job): string {
  const repository = app.repositories.find((item) => item.id === job.repository_id)
  return runBlocker(job, repository?.enabled ?? true, app.overview?.execution, app.connections)
}

const NOTICE_MS = 6000
let noticeTimer: number | undefined
onBeforeUnmount(() => window.clearTimeout(noticeTimer))

async function runNow(job: Job): Promise<void> {
  startedRun.value = null
  if (reviewsPullRequests(job)) {
    reviewing.value = job
    return
  }
  await run(`run-${job.id}`, async () => {
    showStarted(job, await startRun({ jobId: job.id }))
  })
}

// Stay on the list so several jobs can be started. Link to the run, which
// is the one still in progress when the job already had one.
function showStarted(job: Job, started: RunNowResult): void {
  startedRun.value = { id: started.id, job: job.name, started: started.started }
  // The notice covers part of the page, so it goes away on its own.
  window.clearTimeout(noticeTimer)
  noticeTimer = window.setTimeout(() => {
    startedRun.value = null
  }, NOTICE_MS)
}
</script>

<template>
  <RunReviewDialog
    v-if="reviewing"
    :job="reviewing"
    @started="showStarted(reviewing, $event)"
    @close="reviewing = null"
  />
  <PageNotice v-if="error" tone="error">{{ error }}</PageNotice>
  <PageNotice
    v-if="startedRun"
    tone="success"
    icon="play-circle-outline"
    floating
    dismissible
    @close="startedRun = null"
  >
    <template v-if="startedRun.started"
      >Run #{{ startedRun.id }} of {{ startedRun.job }} started.</template
    >
    <template v-else
      >Run #{{ startedRun.id }} of {{ startedRun.job }} is still in progress.</template
    >
    <template #actions>
      <RouterLink :to="workspacePath(`/runs/${startedRun.id}`)" class="detail-link"
        >View run <AppIcon name="arrow-right"
      /></RouterLink>
    </template>
  </PageNotice>
  <div class="data-list">
    <template v-for="group in jobGroups" :key="group.id">
      <div v-if="group.name" class="job-group-head">
        <RouterLink :to="workspacePath(`/repositories/${group.id}`)">{{ group.name }}</RouterLink>
      </div>
      <template v-for="job in group.jobs" :key="job.id">
        <ListRow class="job-row" :to="workspacePath(`/jobs/${job.id}`)" :label="`Open ${job.name}`">
          <!-- Long names are cut short, and the skill name often repeats the job name, so both sit in the tooltip. -->
          <RouterLink
            :to="workspacePath(`/jobs/${job.id}`)"
            class="row-title job-name"
            :title="`${job.name} · skill ${skillName(job.skill_path)}`"
            ><strong>{{ job.name }}</strong></RouterLink
          >
          <span v-if="job.capabilities.length" class="row-meta job-uses"
            >Uses {{ job.capabilities.map((capability) => capability.binding).join(', ') }}</span
          >
          <template #cells>
            <div class="row-cell job-schedule">
              <strong :title="job.cron">{{
                job.cron || job.triggers.length
                  ? formatSchedule(job.cron, job.timezone, job.triggers)
                  : 'No schedule'
              }}</strong>
              <!-- Next and last run share one line. A job that never ran shows neither. -->
              <small
                v-if="(job.cron && job.enabled && job.next_run_at) || job.last_run"
                class="job-when"
              >
                <span
                  v-if="job.enabled && job.catch_up_for"
                  :title="`Missed ${formatScheduled(job.catch_up_for, job.timezone)}, because the subscription had no usage left`"
                  >Next when usage is back</span
                >
                <span
                  v-else-if="job.cron && job.enabled && job.next_run_at"
                  :title="`${formatScheduled(job.next_run_at, job.timezone)} · ${utcTitle(job.next_run_at)}`"
                  >Next {{ formatRelative(job.next_run_at) }}</span
                >
                <RouterLink
                  v-if="job.last_run"
                  :to="workspacePath(`/runs/${job.last_run.id}`)"
                  class="last-run"
                  :class="job.last_run.status"
                  :title="`${formatDate(job.last_run.at)} · ${utcTitle(job.last_run.at)}`"
                  >{{ lastRunLine(job.last_run) }}</RouterLink
                >
              </small>
            </div>
          </template>
          <template #status>
            <StatusPill
              v-if="failing.has(job.id) && !job.removed_at"
              status="failed"
              label="Failing"
            />
            <StatusPill
              v-else
              :status="jobState(job)"
              :title="job.removed_at ? REMOVED_JOB : undefined"
            />
            <!-- People who can review get the Review access button instead. -->
            <StatusPill
              v-if="accessNeedsAction(job.grant_status) && !app.can(Action.ReviewCapabilities)"
              :status="job.grant_status"
              :label="accessLabel(job.grant_status)"
            />
          </template>
          <template #actions>
            <!-- One button for both cases. Amber means the job waits on someone's review. -->
            <button
              v-if="job.capabilities.length || accessNeedsAction(job.grant_status)"
              type="button"
              class="job-action labeled"
              :class="{
                active: expandedJobId === job.id,
                attention:
                  accessNeedsAction(job.grant_status) && app.can(Action.ReviewCapabilities),
              }"
              :title="
                accessNeedsAction(job.grant_status) && app.can(Action.ReviewCapabilities)
                  ? 'Choose connections and approve access'
                  : 'See access and connections'
              "
              :aria-expanded="expandedJobId === job.id"
              :aria-controls="`job-access-${job.id}`"
              @click="expandedJobId = expandedJobId === job.id ? null : job.id"
            >
              <template
                v-if="accessNeedsAction(job.grant_status) && app.can(Action.ReviewCapabilities)"
                ><AppIcon aria-hidden="true" name="shield-alert-outline" /><span
                  >Review access</span
                ></template
              >
              <template v-else
                ><AppIcon aria-hidden="true" name="shield-check-outline" /><span
                  >Access</span
                ></template
              >
            </button>
            <!-- The server refuses a run that cannot execute, so the button says why instead. -->
            <button
              v-if="app.can(Action.RunJobs) && !job.removed_at"
              type="button"
              class="job-action"
              :class="{ 'is-loading': action === `run-${job.id}` }"
              aria-label="Run now"
              :aria-description="runBlockedBy(job) || undefined"
              :title="
                runBlockedBy(job) ||
                `${job.enabled ? 'Run now.' : 'Run once. The job stays paused.'} ${ceilingSentence(job.spend_ceiling)}`.trim()
              "
              :aria-busy="action === `run-${job.id}`"
              :disabled="action === `run-${job.id}` || Boolean(runBlockedBy(job))"
              @click="runNow(job)"
            >
              <AppIcon
                :name="action === `run-${job.id}` ? 'loading' : 'play-outline'"
                aria-hidden="true"
              />
            </button>
          </template>
        </ListRow>
        <section v-if="expandedJobId === job.id" :id="`job-access-${job.id}`" class="job-review">
          <JobAccessReview :job="job" />
        </section>
      </template>
    </template>
  </div>
</template>

<style scoped>
.job-name {
  width: fit-content;
  max-width: 100%;
}
.job-name,
.job-name > strong,
.job-uses,
.job-schedule > *,
.job-when > :last-child {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.job-name > strong {
  display: block;
  font-size: var(--text-md);
  font-weight: 500;
}
.job-name:hover > strong {
  color: var(--ink);
}
.job-uses {
  margin-top: 2px;
}
.job-schedule {
  display: flex;
  flex: 1.1 1 0;
  flex-direction: column;
  gap: 2px;
}
.job-schedule > strong {
  font-size: var(--text-sm);
  font-weight: 500;
}
.job-when {
  display: flex;
  gap: 0 6px;
  color: var(--subtle);
  font-size: var(--text-xs);
}
.job-when > * {
  flex-shrink: 0;
}
.job-when > :last-child {
  flex-shrink: 1;
}
.job-when > * + *::before {
  content: '·';
  margin-right: 6px;
  color: var(--subtle);
}
.job-when .last-run {
  color: inherit;
}
.job-when .last-run:hover {
  color: var(--ink);
}
.job-when .last-run.failed {
  color: var(--danger);
}
.job-row :deep(.row-status) {
  flex-direction: column;
  gap: 4px;
}
/* The same width on every row, so the chevrons line up. */
.job-row :deep(.row-actions) {
  flex: 0 0 168px;
  justify-content: flex-end;
}
/* On a phone the name and status take two lines and the buttons stay beside
   them, as icons. Screen readers still hear the access button's label. */
@container (max-width: 640px) {
  .list-row.job-row {
    grid-template-columns: [lead main] minmax(0, 1fr) [actions] auto [end] auto;
  }
  .job-schedule,
  .job-uses {
    display: none;
  }
  .job-row :deep(.row-status) {
    flex-direction: row;
  }
  .job-row :deep(.row-actions) {
    grid-row: 1 / span 2;
    grid-column: actions;
    align-self: center;
  }
  .job-row :deep(.row-chevron) {
    grid-row: 1 / span 2;
  }
  .job-action.labeled {
    width: 40px;
    padding: 0;
    justify-content: center;
  }
  .job-action.labeled > span {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }
}
</style>
