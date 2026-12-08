<script setup lang="ts">
import { computed } from 'vue'
import type { RunEvent } from '../types'
import { formatTime, utcTitle } from '../utils/format'
import { timelineEntries, toolCountsLabel } from '../utils/timeline'

const props = defineProps<{ events: RunEvent[]; pending?: boolean }>()

const entries = computed(() => timelineEntries(props.events))
</script>

<template>
  <ol class="run-timeline">
    <template v-for="entry in entries" :key="entry.key">
      <li v-if="entry.kind === 'event'" :class="entry.event.level">
        <time :datetime="entry.event.created_at" :title="utcTitle(entry.event.created_at)">{{
          formatTime(entry.event.created_at)
        }}</time>
        <span
          >{{ entry.event.message
          }}<small v-if="entry.event.detail" class="run-timeline-detail">{{
            entry.event.detail
          }}</small></span
        >
      </li>
      <li v-else class="info">
        <time :datetime="entry.first.created_at" :title="utcTitle(entry.first.created_at)">{{
          formatTime(entry.first.created_at)
        }}</time>
        <span
          >{{ entry.count }} tool calls completed, the last at
          <time :datetime="entry.last.created_at" :title="utcTitle(entry.last.created_at)">{{
            formatTime(entry.last.created_at)
          }}</time><small class="run-timeline-detail">{{
            toolCountsLabel(entry.tools)
          }}</small></span
        >
      </li>
    </template>
    <li v-if="pending" class="pending"><time>…</time><span>Waiting for the next step</span></li>
  </ol>
</template>
