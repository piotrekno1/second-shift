<script setup lang="ts">
import AppIcon from '../components/AppIcon.vue'
import TaskSubmissionForm from '../components/TaskSubmissionForm.vue'
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Button from 'primevue/button'
import PageHeader from '../components/PageHeader.vue'
import StatusPill from '../components/StatusPill.vue'
import { errorMessage } from '../services/api'
import { connectionSetupQuery, environmentProblems, waitingCapabilities } from '../utils/readiness'
import { setJobEnabled } from '../services/jobs'
import JobList from '../components/JobList.vue'
import {
  deleteRepository,
  fetchRepository,
  saveIssueSettings,
  savePullRequestSettings,
  setRepositoryAutoSync,
  setRepositoryEnabled,
  syncRepository,
} from '../services/repositories'
import { useAppStore } from '../stores/app'
import { useLiveRefresh } from '../composables/useLiveRefresh'
import { syncFinished } from '../utils/repositorySync'
import type { RepositoryDetail } from '../types'
import { Action } from '../utils/permissions'
import { countLabel, formatDate, formatRelative, jobState, utcTitle } from '../utils/format'

const route = useRoute()
const router = useRouter()
const app = useAppStore()
const repository = ref<RepositoryDetail | null>(null)
const loading = ref(true)
const action = ref<string | null>(null)
const error = ref<string | null>(null)
const copied = ref(false)
const confirmRemove = ref(false)
const showTaskForm = ref(false)
const repositoryId = Number(route.params.id)
const justAdded = computed(() => route.query.added === '1')
const detailedJobs = computed(() => {
  const jobIds = new Set(repository.value?.jobs.map((job) => job.id) ?? [])
  return app.jobs.filter((job) => jobIds.has(job.id))
})
const requiredReviews = computed(() =>
  detailedJobs.value.flatMap((job) =>
    waitingCapabilities(job).map((capability) => ({ job, capability })),
  ),
)
const optionalSetups = computed(() =>
  detailedJobs.value.flatMap((job) =>
    job.capabilities
      .filter((capability) => !capability.required && capability.grant_status === 'unconfigured')
      .map((capability) => ({ job, capability })),
  ),
)
// A job whose environment is missing can't be enabled, so it is not ready.
const missingEnvironments = computed(() => environmentProblems(detailedJobs.value))
const readyDisabledJobs = computed(() =>
  detailedJobs.value.filter(
    (job) =>
      jobState(job) === 'disabled' &&
      !job.environment_problem &&
      (job.grant_status === 'approved' || job.grant_status === 'not_required'),
  ),
)
// No commit has synced yet, so there is no valid .secondshift.yaml to read jobs from.
const needsConfig = computed(() => !repository.value?.revision)
const setupComplete = computed(
  () =>
    !needsConfig.value &&
    requiredReviews.value.length === 0 &&
    missingEnvironments.value.length === 0 &&
    readyDisabledJobs.value.length === 0,
)
// GitHub pages for the synced commit and its manifest. Local folders have none.
const githubBase = computed(() => {
  const item = repository.value
  if (item?.source_type !== 'github' || !item.revision) return null
  return `https://github.com/${item.full_name}`
})
const commitUrl = computed(() =>
  githubBase.value ? `${githubBase.value}/commit/${repository.value?.revision}` : null,
)
const manifestUrl = computed(() =>
  githubBase.value
    ? `${githubBase.value}/blob/${repository.value?.revision}/${repository.value?.config_path}`
    : null,
)
const repositorySubtitle = computed(() => {
  const item = repository.value
  if (!item) return loading.value ? 'Loading repository…' : 'This repository could not be loaded'
  const source = item.source_type === 'local' ? 'Local' : 'GitHub'
  return `${source} · ${item.default_branch} · ${countLabel(item.jobs.length, 'job')}`
})

async function enableReadyJobs(): Promise<void> {
  if (!readyDisabledJobs.value.length) return
  action.value = 'enable-jobs'
  error.value = null
  try {
    await Promise.all(readyDisabledJobs.value.map((job) => setJobEnabled(job.id, true)))
    await Promise.all([app.refresh(), loadRepository()])
  } catch (enableError) {
    error.value = errorMessage(enableError, 'Unable to enable jobs')
  } finally {
    action.value = null
  }
}

async function loadRepository(): Promise<void> {
  try {
    repository.value = await fetchRepository(repositoryId)
    error.value = null
  } catch (loadError) {
    error.value = errorMessage(loadError, 'Unable to load repository')
  } finally {
    loading.value = false
  }
}

// The worker syncs. The page refreshes quickly until it is done.
const syncing = computed(() => repository.value?.syncing ?? false)

async function refreshRepository(): Promise<void> {
  const before = repository.value
  await loadRepository()
  // The sync may have added, changed or removed jobs.
  if (repository.value && syncFinished(before, repository.value)) await app.refresh()
}

const { reschedule } = useLiveRefresh(refreshRepository, () => syncing.value)

async function resyncRepository(): Promise<void> {
  action.value = 'resync'
  error.value = null
  try {
    repository.value = await syncRepository(repositoryId)
    reschedule()
  } catch (syncError) {
    error.value = errorMessage(syncError, 'Unable to start a sync')
  } finally {
    action.value = null
  }
}

async function toggleRepository(): Promise<void> {
  if (!repository.value) return
  action.value = 'toggle'
  error.value = null
  try {
    repository.value = await setRepositoryEnabled(repositoryId, !repository.value.enabled)
    await app.refresh()
  } catch (toggleError) {
    error.value = errorMessage(toggleError, 'Unable to change repository state')
  } finally {
    action.value = null
  }
}

async function toggleAutoSync(): Promise<void> {
  if (!repository.value) return
  action.value = 'auto-sync'
  error.value = null
  try {
    repository.value = await setRepositoryAutoSync(repositoryId, !repository.value.auto_sync)
  } catch (toggleError) {
    error.value = errorMessage(toggleError, 'Unable to change auto-sync')
  } finally {
    action.value = null
  }
}

async function setPullRequests(allow: boolean, runCi: boolean): Promise<void> {
  if (!repository.value) return
  action.value = 'pull-requests'
  error.value = null
  try {
    repository.value = await savePullRequestSettings(repositoryId, allow, runCi)
  } catch (changeError) {
    error.value = errorMessage(changeError, 'Unable to change pull request settings')
  } finally {
    action.value = null
  }
}

async function setIssues(allow: boolean): Promise<void> {
  if (!repository.value) return
  action.value = 'issues'
  error.value = null
  try {
    repository.value = await saveIssueSettings(repositoryId, allow)
  } catch (changeError) {
    error.value = errorMessage(changeError, 'Unable to change issue settings')
  } finally {
    action.value = null
  }
}

const autoSyncLabel = computed(() => {
  if (!repository.value?.auto_sync) return 'Off'
  return repository.value.server_syncs ? 'On' : 'Off on this server'
})
const autoSyncHelp = computed(() => {
  if (!repository.value?.auto_sync) return 'Press Resync to apply new commits.'
  if (!repository.value.server_syncs)
    return 'Whoever runs this server has turned background sync off.'
  return `New commits on ${repository.value.default_branch} apply within minutes.`
})

async function removeRepository(): Promise<void> {
  if (!repository.value) return
  // Two clicks instead of a browser dialog: the first asks, the second removes.
  if (!confirmRemove.value) {
    confirmRemove.value = true
    return
  }
  confirmRemove.value = false
  action.value = 'remove'
  error.value = null
  try {
    await deleteRepository(repositoryId)
    await app.refresh()
    await router.push('/repositories')
  } catch (removeError) {
    error.value = errorMessage(removeError, 'Unable to remove repository')
  } finally {
    action.value = null
  }
}

async function copyPath(): Promise<void> {
  if (!repository.value?.local_path) return
  await navigator.clipboard.writeText(repository.value.local_path)
  copied.value = true
  window.setTimeout(() => {
    copied.value = false
  }, 1600)
}

onMounted(async () => {
  await loadRepository()
  // The refresh was scheduled before the repository loaded.
  reschedule()
})
</script>

<template>
  <div class="page repository-page">
    <PageHeader
      compact
      :title="repository?.display_name ?? 'Repository'"
      :description="repositorySubtitle"
      :parent="{ label: 'Repositories', to: '/repositories' }"
    >
      <template v-if="repository">
        <Button
          v-if="repository.enabled && app.can(Action.RunJobs)"
          label="New task"
          @click="showTaskForm = !showTaskForm"
        >
          <template #icon><AppIcon name="play" /></template>
        </Button>
        <Button
          v-if="app.can(Action.ResyncRepositories)"
          :label="syncing ? 'Syncing…' : 'Resync'"
          severity="secondary"
          outlined
          :loading="action === 'resync' || syncing"
          title="Import the committed manifest and skill definitions"
          @click="resyncRepository"
        >
          <template #icon><AppIcon name="refresh" /></template>
        </Button>
        <Button
          v-if="app.can(Action.ChangeRepositoryState)"
          :label="repository.enabled ? 'Pause repository' : 'Resume repository'"
          severity="secondary"
          outlined
          :loading="action === 'toggle'"
          :disabled="action !== null"
          title="Pausing blocks scheduled jobs and new manual runs. Runs already in progress continue."
          @click="toggleRepository"
        >
          <template #icon><AppIcon :name="repository.enabled ? 'pause' : 'play'" /></template>
        </Button>
      </template>
    </PageHeader>

    <div v-if="loading" class="panel empty-state">
      <AppIcon name="loading" spin /><strong>Inspecting repository</strong>
    </div>
    <div v-else-if="!repository" class="panel empty-state">
      <AppIcon name="alert-outline" /><strong>Repository unavailable</strong
      ><span>{{ error }}</span>
    </div>
    <template v-else>
      <p v-if="error" class="page-error">{{ error }}</p>
      <section v-if="!repository.enabled" class="panel repository-alert warning" role="status">
        <AppIcon name="pause" />
        <div>
          <strong>Repository paused</strong>
          <span
            >Scheduled jobs and new manual runs are blocked. Runs already in progress continue.
            Resuming preserves each job’s schedule setting.</span
          >
        </div>
        <Button
          v-if="app.can(Action.ChangeRepositoryState)"
          label="Resume repository"
          severity="secondary"
          outlined
          :loading="action === 'toggle'"
          :disabled="action !== null"
          @click="toggleRepository"
        >
          <template #icon><AppIcon name="play" /></template>
        </Button>
      </section>
      <TaskSubmissionForm
        v-if="showTaskForm && repository.enabled && app.can(Action.RunJobs)"
        :repository-id="repositoryId"
        :repository-name="repository.display_name"
        :default-branch="repository.default_branch"
        :allows-pull-requests="repository.allow_pull_requests"
        @cancel="showTaskForm = false"
      />

      <section
        v-if="!setupComplete || justAdded"
        class="panel repository-setup"
        :class="{ complete: setupComplete }"
      >
        <div class="setup-status-icon">
          <AppIcon :name="setupComplete ? 'check-decagram-outline' : 'progress-check'" />
        </div>
        <div class="setup-copy">
          <h2>
            {{
              setupComplete
                ? justAdded
                  ? 'Repository added and ready'
                  : 'This repository is ready'
                : 'Finish setup'
            }}
          </h2>
          <p v-if="needsConfig && !syncing">
            Commit a valid <code>{{ repository.config_path }}</code> to
            {{ repository.default_branch }} to define its jobs.
            {{
              repository.auto_sync && repository.server_syncs
                ? 'It is picked up within minutes.'
                : 'Then press Resync.'
            }}
          </p>
          <p v-if="needsConfig && syncing">
            Reading <code>{{ repository.config_path }}</code> and its skills from
            {{ repository.default_branch }}…
          </p>
          <p
            v-else-if="needsConfig && repository.validation.status !== 'valid'"
            class="setup-problem"
            :class="repository.validation.status"
          >
            {{ repository.validation.message }}
          </p>
          <p v-else-if="!requiredReviews.length && missingEnvironments.length">
            Some jobs need a sandbox environment this server doesn't have.
          </p>
          <p v-else-if="requiredReviews.length">
            Approve access for {{ countLabel(requiredReviews.length, 'required binding') }} before
            its jobs can run.
          </p>
          <p v-else-if="readyDisabledJobs.length">
            Access is ready. Enable {{ countLabel(readyDisabledJobs.length, 'job') }} to start its
            schedule.
          </p>
          <p v-else>All required access is resolved and every ready job is enabled.</p>
          <p
            v-for="item in needsConfig ? [] : missingEnvironments"
            :key="item.problem"
            class="setup-problem"
          >
            <strong>{{ item.jobs.join(', ') }}:</strong> {{ item.problem }}
          </p>
          <small v-if="optionalSetups.length && app.can(Action.AddConnections)">
            Optional:
            <RouterLink
              :to="{
                path: '/connections',
                query: connectionSetupQuery(optionalSetups[0].job, optionalSetups[0].capability),
              }"
              class="need-job"
              >connect {{ optionalSetups[0].capability.binding }}</RouterLink
            ><template v-if="optionalSetups.length > 1">
              and {{ optionalSetups.length - 1 }} more</template
            >. Jobs run without it.
          </small>
        </div>
        <div class="repository-setup-actions">
          <RouterLink
            v-if="requiredReviews[0] && app.can(Action.ReviewCapabilities)"
            :to="{ path: '/jobs', query: { review: String(requiredReviews[0].job.id) } }"
            class="primary-action"
            ><AppIcon name="shield-key-outline" /> Review access</RouterLink
          >
          <Button
            v-else-if="readyDisabledJobs.length && app.can(Action.EnableJobs)"
            class="main-action"
            :label="`Enable ${countLabel(readyDisabledJobs.length, 'job')}`"
            :loading="action === 'enable-jobs'"
            @click="enableReadyJobs"
          >
            <template #icon><AppIcon name="play" /></template>
          </Button>
        </div>
      </section>

      <section v-if="repository.validation.needs_sync" class="panel repository-alert warning">
        <AppIcon name="source-commit" />
        <div>
          <strong>New commits since the last sync</strong>
          <span
            >Job runs still use
            <code>{{ repository.validation.synced_revision.slice(0, 7) }}</code>; the repository is
            at <code>{{ repository.validation.current_revision?.slice(0, 7) }}</code>.</span
          >
        </div>
        <Button
          v-if="app.can(Action.ResyncRepositories)"
          :label="syncing ? 'Syncing…' : 'Resync'"
          size="small"
          :loading="action === 'resync' || syncing"
          @click="resyncRepository"
        >
          <template #icon><AppIcon name="refresh" /></template>
        </Button>
      </section>
      <!-- Without a synced config, Finish setup already shows the problem. -->
      <section
        v-else-if="repository.validation.status !== 'valid' && !needsConfig"
        class="panel repository-alert"
        :class="repository.validation.status"
      >
        <AppIcon
          :name="
            repository.validation.status === 'warning' ? 'alert-outline' : 'close-octagon-outline'
          "
        />
        <div>
          <strong>{{
            repository.validation.status === 'warning'
              ? 'Check this repository'
              : 'Repository needs attention'
          }}</strong><span>{{ repository.validation.message }}</span>
        </div>
      </section>

      <section class="panel repository-info-card">
        <div class="panel-heading">
          <h2>Source</h2>
          <div class="repository-statuses">
            <StatusPill
              :status="repository.validation.status"
              :title="repository.validation.message"
            />
            <StatusPill
              :status="repository.enabled ? 'enabled' : 'disabled'"
              :label="repository.enabled ? 'Active' : 'Paused'"
            />
          </div>
        </div>
        <dl class="repository-metadata compact-grid">
          <div v-if="repository.local_path" class="full-row">
            <dt>Path</dt>
            <dd>
              <code>{{ repository.local_path }}</code><button
                class="copy-button"
                type="button"
                :aria-label="copied ? 'Copied' : 'Copy path'"
                @click="copyPath"
              >
                <AppIcon :name="copied ? 'check' : 'content-copy'" />
              </button>
            </dd>
          </div>
          <div>
            <dt>Branch</dt>
            <dd>
              {{ repository.default_branch
              }}<template v-if="repository.revision">
                (<a
                  v-if="commitUrl"
                  :href="commitUrl"
                  target="_blank"
                  rel="noopener"
                  title="The synced commit on GitHub"
                  ><code>{{ repository.revision.slice(0, 7) }}</code></a
                ><code v-else title="The synced commit">{{ repository.revision.slice(0, 7) }}</code
                >)
              </template>
              <span
                v-if="repository.last_synced_at"
                class="synced-at"
                :title="`${formatDate(repository.last_synced_at)} · ${utcTitle(repository.last_synced_at)}`"
              >
                Synced {{ formatRelative(repository.last_synced_at) }}</span
              >
            </dd>
          </div>
          <div>
            <dt>Auto-sync</dt>
            <dd class="auto-sync" :title="autoSyncHelp">
              <span>{{ autoSyncLabel }}</span>
              <button
                v-if="app.can(Action.ChangeRepositoryState)"
                type="button"
                class="link-button"
                :disabled="action === 'auto-sync'"
                @click="toggleAutoSync"
              >
                {{ repository.auto_sync ? 'Turn off' : 'Turn on' }}
              </button>
            </dd>
          </div>
          <div v-if="repository.can_open_pull_requests" id="draft-pull-requests">
            <dt>Draft pull requests</dt>
            <dd
              class="auto-sync"
              title="Jobs and tasks can push a secondshift/run branch and open a draft. The GitHub App or token needs Contents and Pull requests write access."
            >
              <span>{{ repository.allow_pull_requests ? 'On' : 'Off' }}</span>
              <button
                v-if="app.can(Action.AllowPullRequests)"
                type="button"
                class="link-button"
                :disabled="action === 'pull-requests'"
                @click="setPullRequests(!repository.allow_pull_requests, false)"
              >
                {{ repository.allow_pull_requests ? 'Turn off' : 'Turn on' }}
              </button>
            </dd>
          </div>
          <div v-if="repository.can_open_pull_requests && repository.allow_pull_requests">
            <dt>CI on drafts</dt>
            <dd
              class="auto-sync"
              :title="
                repository.pull_request_ci
                  ? 'CI runs on the first push. Only for repositories you trust.'
                  : 'The first push skips CI. Push a commit after review to run it.'
              "
            >
              <span>{{ repository.pull_request_ci ? 'Runs at once' : 'After review' }}</span>
              <button
                v-if="app.can(Action.AllowPullRequests)"
                type="button"
                class="link-button"
                :disabled="action === 'pull-requests'"
                @click="setPullRequests(true, !repository.pull_request_ci)"
              >
                {{ repository.pull_request_ci ? 'Wait for review' : 'Run at once' }}
              </button>
            </dd>
          </div>
          <div v-if="repository.can_open_pull_requests" id="issues">
            <dt>Issues</dt>
            <dd
              class="auto-sync"
              title="Jobs with issues: true can open the issues their agent proposes. The GitHub App or token needs Issues write access."
            >
              <span>{{ repository.allow_issues ? 'On' : 'Off' }}</span>
              <button
                v-if="app.can(Action.AllowIssues)"
                type="button"
                class="link-button"
                :disabled="action === 'issues'"
                @click="setIssues(!repository.allow_issues)"
              >
                {{ repository.allow_issues ? 'Turn off' : 'Turn on' }}
              </button>
            </dd>
          </div>
        </dl>
      </section>

      <section class="panel repository-jobs-panel">
        <div class="panel-heading">
          <div>
            <h2>Discovered jobs</h2>
          </div>
          <a v-if="manifestUrl" :href="manifestUrl" target="_blank" rel="noopener"
            >View {{ repository.config_path }}</a
          >
          <RouterLink to="/jobs">All jobs</RouterLink>
        </div>
        <!-- The same rows as the Jobs page, so a job looks and acts the same in both places. -->
        <JobList v-if="detailedJobs.length" :jobs="detailedJobs" />
        <div v-else class="empty-state compact">
          <AppIcon name="calendar-search" /><strong>No jobs discovered</strong>
        </div>
      </section>
      <section v-if="app.can(Action.RemoveRepositories)" class="repository-danger">
        <span v-if="confirmRemove"
          >Remove {{ repository.display_name }} from SecondShift? Its jobs stop running; run history
          is kept.</span
        >
        <Button
          :label="confirmRemove ? 'Confirm remove' : 'Remove repository'"
          severity="danger"
          :text="!confirmRemove"
          size="small"
          :loading="action === 'remove'"
          @click="removeRepository"
        >
          <template #icon><AppIcon name="trash-can-outline" /></template>
        </Button>
        <Button
          v-if="confirmRemove"
          label="Cancel"
          severity="secondary"
          text
          size="small"
          @click="confirmRemove = false"
        />
      </section>
    </template>
  </div>
</template>

<style scoped>
.repository-page :deep(.page-actions) {
  /* Shrinks to its line on a phone, so the buttons wrap. */
  flex: 0 1 auto;
  min-width: 0;
  flex-wrap: wrap;
  align-items: center;
}
.repository-page :deep(.page-actions .p-button) {
  white-space: nowrap;
}
</style>
