<script setup lang="ts">
import { computed } from 'vue'
import type { RunEvent } from '../types'
import { formatMillis, formatTime, utcTitle } from '../utils/format'
import { timelineEntries, toolCountsLabel, toolGroupLabel, toolStatsLabel } from '../utils/timeline'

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
          }}<small v-if="entry.event.duration_ms != null" class="run-timeline-duration">{{
            formatMillis(entry.event.duration_ms)
          }}</small
          ><small v-if="entry.event.detail" class="run-timeline-detail">{{
            entry.event.detail
          }}</small
          ><code v-if="entry.event.command_line" class="run-timeline-command">{{
            entry.event.command_line
          }}</code>
          <details v-if="entry.event.output_tail" class="run-timeline-output">
            <summary>Output</summary>
            <pre>{{ entry.event.output_tail }}</pre>
          </details></span
        >
      </li>
      <li v-else class="info">
        <time :datetime="entry.first.created_at" :title="utcTitle(entry.first.created_at)">{{
          formatTime(entry.first.created_at)
        }}</time>
        <details class="run-tool-group">
          <summary>
            {{ toolGroupLabel(entry)
            }}<small class="run-timeline-detail">{{ toolCountsLabel(entry.tools) }}</small>
          </summary>
          <ul>
            <li v-for="tool in entry.tools" :key="tool.name">
              <code>{{ tool.name }}</code><span class="run-tool-count">×{{ tool.count }}</span
              ><small v-if="toolStatsLabel(tool)">{{ toolStatsLabel(tool) }}</small>
            </li>
          </ul>
        </details>
      </li>
    </template>
    <li v-if="pending" class="pending"><time>…</time><span>Waiting for the next step</span></li>
  </ol>
</template>
