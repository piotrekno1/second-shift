<script setup lang="ts">
import AppIcon from './AppIcon.vue'
import FailureLabel from './FailureLabel.vue'
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import StatusPill from './StatusPill.vue'
import type { Run } from '../types'
import { formatDate, formatRelative, runStats, utcTitle } from '../utils/format'
import { runModelLabel } from '../utils/models'

// One run in a list. Inside a job's own page the job column is redundant, so it can be hidden.
// Compact rows are for summaries like the Overview: same columns and order, without usage and files.
const props = withDefaults(defineProps<{ run: Run; showJob?: boolean; compact?: boolean }>(), {
  showJob: true,
  compact: false,
})

const router = useRouter()
const stats = computed(() => runStats(props.run))
const modelLabel = computed(() => runModelLabel(props.run))

function openRun(event: Event): void {
  // Links inside the row keep their own behaviour.
  if ((event.target as HTMLElement).closest('a, button')) return
  void router.push(`/runs/${props.run.id}`)
}
</script>

<template>
  <div
    class="run-row clickable-row"
    :class="{ 'without-job': !showJob, compact }"
    role="link"
    tabindex="0"
    :aria-label="`Open run #${run.id}`"
    @click="openRun"
    @keydown.enter="openRun"
  >
    <RouterLink :to="`/runs/${run.id}`" class="run-id detail-link">#{{ run.id }}</RouterLink>
    <div v-if="showJob" class="job-primary run-links">
      <RouterLink
        :to="run.job_id === null ? `/runs/${run.id}` : `/jobs/${run.job_id}`"
        :title="run.job"
        ><strong>{{ run.job }}</strong></RouterLink
      >
      <div
        v-if="compact && run.failure"
        class="run-failure"
        :class="run.status"
        :title="run.summary"
      >
        <FailureLabel :label="run.failure.label" :canceled="run.status === 'canceled'" />
        <span class="failure-reason">{{ run.failure.reason }}</span>
      </div>
      <RouterLink v-else :to="`/repositories/${run.repository_id}`"
        ><AppIcon name="source-repository" /><span>{{ run.repository }}</span></RouterLink
      >
    </div>
    <span
      class="run-when"
      :title="`${formatDate(run.scheduled_for)} · ${utcTitle(run.scheduled_for)}`"
      >{{ formatRelative(run.scheduled_for) }}</span
    >
    <div class="run-statuses"><StatusPill :status="run.status" /></div>
    <div v-if="!compact" class="run-stats">
      <div v-if="stats.length" class="run-stat-line">
        <span
          v-for="stat in stats"
          :key="stat.key"
          class="run-stat"
          :class="{ warn: stat.warn }"
          :title="stat.title"
          >{{ stat.text }}</span
        >
      </div>
      <div v-if="run.failure" class="run-failure" :class="run.status" :title="run.summary">
        <FailureLabel :label="run.failure.label" :canceled="run.status === 'canceled'" />
        <span class="failure-reason">{{ run.failure.reason }}</span>
      </div>
      <small v-if="modelLabel || run.commit_sha" class="run-meta" :title="run.models.join(', ')">
        <template v-if="modelLabel">{{ modelLabel }}</template><template
          v-if="modelLabel && run.commit_sha"
        >
          · </template
        ><code v-if="run.commit_sha">{{ run.commit_sha.slice(0, 7) }}</code>
      </small>
      <small v-else-if="!stats.length && !run.failure" class="run-meta">Waiting to start</small>
    </div>
    <div v-if="!compact" class="run-row-actions">
      <RouterLink
        v-if="run.has_input"
        :to="`/runs/${run.id}/files/input`"
        class="file-chip"
        title="View input"
        ><AppIcon name="file-import-outline" /> Input</RouterLink
      >
      <RouterLink
        v-if="run.has_output"
        :to="`/runs/${run.id}/files/output`"
        class="file-chip"
        title="View output"
        ><AppIcon name="file-export-outline" /> Output</RouterLink
      >
      <AppIcon aria-hidden="true" name="chevron-right" class="row-chevron" />
    </div>
  </div>
</template>

<style scoped>
.run-row {
  min-width: 0;
}
.run-links > a {
  display: flex;
  align-items: center;
  gap: 4px;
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
.run-links .app-icon {
  flex: none;
}
/* These go to the job or repository, not the run, so they show it on hover. */
.run-links > a:hover strong,
.run-links > a:hover > span {
  text-decoration: underline;
  text-underline-offset: 3px;
}
/* Inside the job column, keep the failure badge red rather than the column's muted text. */
.run-links .run-failure {
  margin-top: 2px;
}
.run-links .run-failure .failure-label {
  color: var(--danger);
}
.run-links .run-failure.canceled .failure-label {
  color: var(--muted);
}
/* Fixed time and status widths keep the columns aligned from row to row. */
.run-row.compact {
  grid-template-columns: 52px minmax(0, 1fr) 104px 96px;
}
.run-row.compact > .run-when {
  display: block;
}
@container (max-width: 1024px) and (min-width: 641px) {
  .run-row:not(.without-job, .compact) {
    grid-template-columns: 44px minmax(100px, 1fr) 88px minmax(130px, 1fr) 168px;
  }
  .run-row:not(.without-job, .compact) > .run-when {
    display: none;
  }
  .run-row .run-stats,
  .run-row .run-row-actions {
    grid-column: auto;
  }
  .run-row .run-row-actions {
    justify-content: flex-end;
  }
}
@container (max-width: 640px) {
  .run-row:not(.without-job) {
    grid-template-columns: 36px minmax(0, 1fr) 88px;
    gap: 8px 12px;
  }
  .run-row:not(.without-job) > .run-when,
  .run-row.compact > .run-when {
    display: none;
  }
  .run-row .run-stats,
  .run-row .run-row-actions {
    grid-column: 2 / -1;
  }
  .run-row .run-row-actions {
    justify-content: flex-start;
  }
  .run-row .row-chevron {
    display: none;
  }
}
/* On a phone the job name needs the width. The status goes under it. */
@container (max-width: 400px) {
  .run-row:not(.without-job) {
    grid-template-columns: 36px minmax(0, 1fr);
  }
  .run-row:not(.without-job) > .run-statuses {
    grid-column: 2;
  }
}
</style>
