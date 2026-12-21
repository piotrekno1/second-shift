<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import { useQuery } from '@pinia/colada'
import { computed, onBeforeUnmount, watch } from 'vue'
import { useRoute } from 'vue-router'
import { runsQuery } from '../queries/runs'
import AppIcon from './AppIcon.vue'
import { RAIL_QUERY, useMediaQuery } from '../composables/useMediaQuery'

// Compact links at the foot of the sidebar for each active run status.
// Check often while something is active, so a short run is not missed.
const REFRESH_MS = 15_000
const ACTIVE_REFRESH_MS = 3_000
const route = useRoute()
// One row is enough: the page carries counts for every status. A change to
// runs refetches it, and a failed check keeps the last counts.
const { data: page, refetch } = useQuery(runsQuery({ page_size: 1 }))
const running = computed(() => page.value?.status_counts.running ?? 0)
const queued = computed(() => page.value?.status_counts.queued ?? 0)

let timer: number | undefined
function schedule(): void {
  window.clearTimeout(timer)
  timer = window.setTimeout(
    async () => {
      await refetch()
      schedule()
    },
    running.value + queued.value ? ACTIVE_REFRESH_MS : REFRESH_MS,
  )
}
async function refreshNow(): Promise<void> {
  await refetch()
  schedule()
}
// Speed up or slow down as soon as the counts change.
watch(() => running.value + queued.value > 0, schedule, { immediate: true })
onBeforeUnmount(() => window.clearTimeout(timer))
// Starting a run changes the page. Check again then.
watch(
  () => route.fullPath,
  () => void refreshNow(),
)

const active = computed(() => running.value + queued.value)
// The rail shows only the dot or icon, so each link names itself on hover.
const rail = useMediaQuery(RAIL_QUERY)
function railTitle(text: string): string | undefined {
  return rail.value ? text : undefined
}
</script>

<template>
  <div class="shift-status" aria-label="Run activity">
    <RouterLink
      v-if="running"
      :to="{ path: workspacePath('/runs'), query: { status: 'running' } }"
      class="shift-activity live"
      :title="railTitle(`${running} running`)"
    >
      <span class="shift-dot" aria-hidden="true" />
      <span>{{ running }} running</span>
    </RouterLink>
    <RouterLink
      v-if="queued"
      :to="{ path: workspacePath('/runs'), query: { status: 'queued' } }"
      class="shift-activity"
      :title="railTitle(`${queued} queued`)"
    >
      <AppIcon name="clock-outline" />
      <span>{{ queued }} queued</span>
    </RouterLink>
    <RouterLink
      v-if="!active"
      :to="workspacePath('/runs')"
      class="shift-activity idle"
      :title="railTitle('No active runs')"
    >
      <span class="shift-dot" aria-hidden="true" />
      <span>No active runs</span>
    </RouterLink>
  </div>
</template>

<style scoped>
.shift-status {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 2px 14px;
  min-height: 32px;
  padding: 0 var(--row-inset);
  font-size: var(--text-sm);
}
.shift-activity {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 32px;
  color: var(--ink);
  white-space: nowrap;
  border-radius: var(--radius-sm);
}
.shift-activity:hover {
  color: var(--ink);
  text-decoration: underline;
}
.shift-activity:focus-visible {
  outline: 2px solid var(--focus);
  outline-offset: 2px;
}
.shift-activity .shift-dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  margin: 0 3px;
  background: var(--subtle);
}
.shift-activity.live .shift-dot {
  background: var(--ink);
  animation: live-pulse 1.6s ease-in-out infinite;
}
.shift-activity .app-icon {
  width: 12px;
  height: 12px;
  color: var(--subtle);
}
.shift-activity.idle {
  color: var(--muted);
}
/* In the rail each status is its dot or icon, centred in the marker column. */
@media (min-width: 801px) and (max-width: 1100px) {
  .shift-status {
    flex-direction: column;
    align-items: center;
    gap: 0;
    padding: 0;
  }
  .shift-activity {
    justify-content: center;
    width: var(--marker);
    gap: 0;
  }
  .shift-activity > span:not(.shift-dot) {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }
}
@media (prefers-reduced-motion: reduce) {
  .shift-activity.live .shift-dot {
    animation: none;
  }
}
</style>
