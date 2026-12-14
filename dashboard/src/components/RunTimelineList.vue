<script setup lang="ts">
import { computed } from 'vue'
import AppIcon from './AppIcon.vue'
import type { RunEvent } from '../types'
import { formatSeconds, formatTime, utcTitle } from '../utils/format'
import { stepRow, timelineEntries, toolCountsLabel, toolStatsLabel } from '../utils/timeline'

// Every step is one line. One with more to show opens a block below it, and
// only the steps that went wrong start open.
const props = defineProps<{ events: RunEvent[]; pending?: boolean }>()

const rows = computed(() =>
  timelineEntries(props.events).map((entry) =>
    entry.kind === 'event' ? { ...entry, row: stepRow(entry.event) } : { ...entry, row: null },
  ),
)

const TONE_ICONS = { warning: 'alert-outline', error: 'alert-circle-outline' } as const

function groupSeconds(first: RunEvent, last: RunEvent): string {
  const seconds = (Date.parse(last.created_at) - Date.parse(first.created_at)) / 1000
  return seconds >= 1 ? formatSeconds(seconds) : ''
}
</script>

<template>
  <ol class="run-timeline">
    <li v-for="entry in rows" :key="entry.key" class="run-step">
      <template v-if="entry.kind === 'event' && entry.row">
        <details v-if="entry.row.block" :open="entry.row.tone !== 'info'" :class="entry.row.tone">
          <summary class="run-step-row">
            <AppIcon name="chevron-right" class="run-step-chevron" />
            <time :datetime="entry.event.created_at" :title="utcTitle(entry.event.created_at)">{{
              formatTime(entry.event.created_at)
            }}</time>
            <span class="run-step-text" :class="{ command: entry.row.command }"
              ><AppIcon
                v-if="entry.row.tone !== 'info'"
                :name="TONE_ICONS[entry.row.tone]"
                class="run-step-tone"
              /><template v-if="entry.row.command">$ </template>{{ entry.row.text }}</span
            >
            <small class="run-step-meta">{{ entry.row.meta }}</small>
          </summary>
          <div class="run-step-block">
            <pre
              v-if="'command' in entry.row.block"
            ><span class="run-step-prompt">$ {{ entry.row.block.command }}</span><template v-if="entry.row.block.output">
{{ entry.row.block.output }}</template></pre>
            <p v-else>{{ entry.row.block.text }}</p>
          </div>
        </details>
        <div v-else class="run-step-row" :class="entry.row.tone">
          <span />
          <time :datetime="entry.event.created_at" :title="utcTitle(entry.event.created_at)">{{
            formatTime(entry.event.created_at)
          }}</time>
          <span class="run-step-text"
            ><AppIcon
              v-if="entry.row.tone !== 'info'"
              :name="TONE_ICONS[entry.row.tone]"
              class="run-step-tone"
            />{{ entry.row.text }}</span
          >
          <small class="run-step-meta">{{ entry.row.meta }}</small>
        </div>
      </template>
      <details v-else-if="entry.kind === 'tools'">
        <summary class="run-step-row">
          <AppIcon name="chevron-right" class="run-step-chevron" />
          <time :datetime="entry.first.created_at" :title="utcTitle(entry.first.created_at)">{{
            formatTime(entry.first.created_at)
          }}</time>
          <span class="run-step-text"
            >{{ entry.count }} tool calls<small>{{ toolCountsLabel(entry.tools) }}</small></span
          >
          <small class="run-step-meta">{{ groupSeconds(entry.first, entry.last) }}</small>
        </summary>
        <ul class="run-step-block run-step-tools">
          <li v-for="tool in entry.tools" :key="tool.name">
            <code>{{ tool.name }}</code><span>×{{ tool.count }}</span
            ><small v-if="toolStatsLabel(tool)">{{ toolStatsLabel(tool) }}</small>
          </li>
        </ul>
      </details>
    </li>
    <li v-if="pending" class="run-step pending">
      <div class="run-step-row">
        <span /><time>…</time><span class="run-step-text">Waiting for the next step</span>
      </div>
    </li>
  </ol>
</template>
