<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import AppIcon from './AppIcon.vue'
import FailureLabel from './FailureLabel.vue'
import ListRow from './ListRow.vue'
import PullRequestLink from './PullRequestLink.vue'
import { computed } from 'vue'
import StatusPill from './StatusPill.vue'
import type { Run } from '../types'
import { formatDate, formatRelative, reportHeadline, runRowStats, utcTitle } from '../utils/format'
import { runModelLabel } from '../utils/models'

// One run in a list. Inside a job's own page the job column is redundant, so it can be hidden.
// Compact rows are for summaries like the Overview: what came out replaces the repository.
const props = withDefaults(defineProps<{ run: Run; showJob?: boolean; compact?: boolean }>(), {
  showJob: true,
  compact: false,
})

// A failed run's summary only repeats its failure, which has its own line.
const headline = computed(() =>
  props.run.status === 'succeeded' ? reportHeadline(props.run.summary) : '',
)
const stats = computed(() =>
  [...runRowStats(props.run), runModelLabel(props.run)].filter(Boolean).join(' · '),
)
const when = computed(() => formatRelative(props.run.scheduled_for))
const whenTitle = computed(
  () => `${formatDate(props.run.scheduled_for)} · ${utcTitle(props.run.scheduled_for)}`,
)
</script>

<template>
  <ListRow
    class="run-row"
    :class="{ 'without-job': !showJob, compact }"
    :to="workspacePath(`/runs/${run.id}`)"
    :label="`Open run #${run.id}`"
  >
    <template #lead>
      <span class="run-id">#{{ run.id }}</span>
    </template>
    <div v-if="showJob" class="run-links">
      <div class="run-title">
        <RouterLink
          :to="
            run.job_id === null
              ? workspacePath(`/runs/${run.id}`)
              : workspacePath(`/jobs/${run.job_id}`)
          "
          :title="run.job"
          class="row-title"
          ><strong>{{ run.job }}</strong></RouterLink
        >
        <PullRequestLink v-if="run.pull_request" :pull-request="run.pull_request" />
      </div>
      <div
        v-if="compact && run.failure"
        class="run-failure"
        :class="run.status"
        :title="run.summary"
      >
        <FailureLabel :label="run.failure.label" :canceled="run.status === 'canceled'" />
        <span class="failure-reason">{{ run.failure.reason }}</span>
      </div>
      <span v-else-if="compact && headline" class="row-meta run-headline-text" :title="headline"
        ><span class="run-id-inline">#{{ run.id }} · </span>{{ headline }}</span
      >
      <RouterLink v-else :to="workspacePath(`/repositories/${run.repository_id}`)" class="row-meta"
        ><span class="run-id-inline">#{{ run.id }} ·</span
        ><AppIcon name="source-repository" /><span>{{ run.repository }}</span></RouterLink
      >
    </div>
    <div v-else class="run-links">
      <span class="row-title" :title="whenTitle">{{ when }}</span>
      <PullRequestLink v-if="run.pull_request" :pull-request="run.pull_request" />
    </div>
    <template #cells>
      <span v-if="showJob" class="row-cell run-when" :title="whenTitle">{{ when }}</span>
      <div v-if="!compact" class="row-cell run-stats">
        <div v-if="run.failure" class="run-failure" :class="run.status" :title="run.summary">
          <FailureLabel :label="run.failure.label" :canceled="run.status === 'canceled'" />
          <span class="failure-reason">{{ run.failure.reason }}</span>
        </div>
        <span v-else-if="headline" class="run-result" :title="headline">{{ headline }}</span>
        <small v-if="stats" class="run-meta" :title="run.models.join(', ')">{{ stats }}</small>
        <small v-else-if="!run.failure" class="run-meta">Waiting to start</small>
      </div>
    </template>
    <template #status><StatusPill :status="run.status" /></template>
    <template v-if="!compact" #actions>
      <RouterLink
        v-if="run.has_input"
        :to="workspacePath(`/runs/${run.id}/files/input`)"
        class="file-chip"
        title="View input"
        ><AppIcon name="file-import-outline" /> Input</RouterLink
      >
      <RouterLink
        v-if="run.has_output"
        :to="workspacePath(`/runs/${run.id}/files/output`)"
        class="file-chip"
        title="View output"
        ><AppIcon name="file-export-outline" /> Output</RouterLink
      >
    </template>
  </ListRow>
</template>

<style scoped>
.run-links {
  display: flex;
  flex-direction: column;
  min-width: 0;
}
/* The pull request moves under a name that needs the whole line. */
.run-title {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0 8px;
  min-width: 0;
}
.run-links a:not(.pull-request-link) {
  display: flex;
  align-items: center;
  gap: 4px;
  width: fit-content;
  max-width: 100%;
  min-width: 0;
}
.run-links strong,
.run-links > a > span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.run-links .app-icon,
.run-links > a > .run-id-inline {
  flex: none;
}
/* The run number never shortens. The repository name gives way first. */
.run-links > a > .run-id-inline {
  overflow: visible;
}
/* These go to the job or repository, not the run, so they show it on hover. */
.run-links a:hover strong,
.run-links > a:hover > span {
  text-decoration: underline;
  text-underline-offset: 3px;
}
/* The label is no taller than the repository line it replaces, so every compact row has one height. */
.run-links .run-failure {
  margin-top: 2px;
}
.run-links .failure-label {
  padding-block: 0;
}
/* Keep the failure badge red rather than the meta line's muted text. */
.run-links .run-failure .failure-label {
  color: var(--danger);
}
.run-links .run-failure.canceled .failure-label {
  color: var(--muted);
}
.run-headline-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* Two lines hold most first findings. The run page has the report. */
.run-result {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  color: var(--ink);
  font-size: var(--text-xs);
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.run-id {
  display: block;
  width: 40px;
  color: var(--ink);
  font-size: var(--text-md);
  font-weight: 600;
}
.run-id-inline {
  display: none;
}
.run-when {
  flex: 0 0 120px;
  font-size: var(--text-xs);
}
.run-stats {
  flex: 1.3 1 0;
}
/* File chips keep one width, so the chevrons line up whether a run has files or not. */
.run-row:not(.compact) :deep(.row-actions) {
  flex: 0 0 152px;
  justify-content: flex-end;
}
/* Without room for a column of its own, the time goes. The run page has it. */
@container (max-width: 1000px) {
  .run-row:not(.compact) .run-when {
    display: none;
  }
}
/* On a phone the title gets the width: the number joins the meta line. */
@container (max-width: 640px) {
  .run-row:not(.without-job) :deep(.row-lead) {
    display: none;
  }
  .run-id-inline {
    display: inline;
  }
  .run-when {
    display: none;
  }
  .run-row:not(.compact) :deep(.row-actions) {
    flex: none;
    justify-content: flex-start;
  }
  .run-row:not(.compact) :deep(.row-actions:empty) {
    display: none;
  }
}
</style>
