<script setup lang="ts">
import { computed, ref } from 'vue'
import AppIcon from './AppIcon.vue'
import RunTimelineList from './RunTimelineList.vue'
import type { RunEvent } from '../types'
import { formatSeconds } from '../utils/format'
import {
  PHASE_LABELS,
  type PhaseGroup,
  phaseSummary,
  phaseTone,
  problem,
  timelinePhases,
} from '../utils/timeline'

const props = defineProps<{ events: RunEvent[]; pending?: boolean }>()

// Setup, agent work and delivery. Runs from before phases were kept show one list.
const phases = computed(() => timelinePhases(props.events))
const problems = computed(() => props.events.filter(problem).length)
const failuresOnly = ref(false)

const ICONS = { ok: 'check', warning: 'alert-outline', error: 'alert-circle-outline' } as const

function active(index: number): boolean {
  return Boolean(props.pending) && index === (phases.value?.length ?? 0) - 1
}

// Agent work, the phase still going and any phase with a problem start open.
function startsOpen(group: PhaseGroup, index: number): boolean {
  return group.phase === 'agent' || active(index) || phaseTone(group) !== 'ok'
}

function shown(group: PhaseGroup): RunEvent[] {
  return failuresOnly.value ? group.events.filter(problem) : group.events
}
</script>

<template>
  <div v-if="phases" class="run-phases">
    <div v-if="problems" class="run-timeline-filter">
      <button type="button" :aria-pressed="failuresOnly" @click="failuresOnly = !failuresOnly">
        <AppIcon name="alert-outline" />{{
          failuresOnly ? 'Show all steps' : `Failures only (${problems})`
        }}
      </button>
    </div>
    <template v-for="(group, index) in phases" :key="`${group.phase}-${index}`">
      <details
        v-if="!failuresOnly || shown(group).length"
        class="run-phase"
        :class="active(index) ? 'active' : phaseTone(group)"
        :open="failuresOnly || startsOpen(group, index)"
      >
        <summary>
          <AppIcon name="chevron-right" class="run-phase-chevron" />
          <AppIcon
            :name="active(index) ? 'loading' : ICONS[phaseTone(group)]"
            :spin="active(index)"
            class="run-phase-icon"
          />
          <strong>{{ PHASE_LABELS[group.phase] }}</strong>
          <span class="run-phase-time">{{ formatSeconds(group.seconds) }}</span>
          <span class="run-phase-summary">{{ phaseSummary(group) }}</span>
        </summary>
        <RunTimelineList :events="shown(group)" :pending="active(index) && !failuresOnly" />
      </details>
    </template>
  </div>
  <RunTimelineList v-else :events="events" :pending="pending" />
</template>
