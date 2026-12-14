<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import type { RunDay } from '../types'
import { countTicks, finishedCount, pairWeeks, type WeekDay } from '../utils/chart'

// This week's finished runs per day, stacked by outcome, each beside a gray bar for the
// same weekday last week. The colors match the status dots used everywhere else.
const props = defineProps<{ days: RunDay[] }>()

const OUTCOMES = [
  { key: 'succeeded', label: 'Succeeded' },
  { key: 'failed', label: 'Failed' },
  { key: 'canceled', label: 'Canceled' },
] as const

const HEIGHT = 180
const LEFT = 32
const TOP = 8
const BOTTOM = 24
const GAP = 3
const plotHeight = HEIGHT - TOP - BOTTOM

// Draw at the real pixel width so axis text stays at its type size.
const figure = ref<HTMLElement | null>(null)
const WIDTH = ref(720)
let observer: ResizeObserver | null = null
onMounted(() => {
  if (!figure.value) return
  observer = new ResizeObserver(([entry]) => {
    if (entry) WIDTH.value = Math.max(260, Math.round(entry.contentRect.width))
  })
  observer.observe(figure.value)
})
onBeforeUnmount(() => observer?.disconnect())

const week = computed(() => pairWeeks(props.days))
const knowsLastWeek = computed(() => week.value.some((item) => item.lastWeek !== null))

function dateOf(item: WeekDay): Date {
  return new Date(`${item.day.day}T00:00:00`)
}

// The legend counts this week. Hovering a day shows that day instead.
const hovered = ref<WeekDay | null>(null)
const legendLabel = computed(() =>
  hovered.value
    ? dateOf(hovered.value).toLocaleDateString('en-GB', {
        weekday: 'short',
        day: 'numeric',
        month: 'short',
      })
    : 'This week',
)
const totals = computed(() =>
  OUTCOMES.map((outcome) => ({
    ...outcome,
    count: hovered.value
      ? hovered.value.day[outcome.key]
      : week.value.reduce((sum, item) => sum + item.day[outcome.key], 0),
  })),
)
const lastWeekTotal = computed(() =>
  hovered.value
    ? (hovered.value.lastWeek ?? 0)
    : week.value.reduce((sum, item) => sum + (item.lastWeek ?? 0), 0),
)

const ticks = computed(() =>
  countTicks(
    Math.max(0, ...week.value.flatMap((item) => [finishedCount(item.day), item.lastWeek ?? 0])),
  ),
)
const top = computed(() => ticks.value[ticks.value.length - 1] ?? 1)
const slot = computed(() => (WIDTH.value - LEFT) / Math.max(week.value.length, 1))

function y(value: number): number {
  return TOP + plotHeight - (value / top.value) * plotHeight
}

const bars = computed(() =>
  week.value.map((item, index) => {
    const width = Math.min(slot.value * 0.4, 28)
    const ghostWidth = knowsLastWeek.value ? Math.min(slot.value * 0.2, 12) : 0
    const groupWidth = width + (ghostWidth ? ghostWidth + GAP : 0)
    const left = LEFT + index * slot.value + (slot.value - groupWidth) / 2
    const x = left + (ghostWidth ? ghostWidth + GAP : 0)
    let base = 0
    const segments = OUTCOMES.filter((outcome) => item.day[outcome.key] > 0).map((outcome) => {
      const from = base
      base += item.day[outcome.key]
      return { key: outcome.key, y: y(base), height: y(from) - y(base) }
    })
    const last = index === week.value.length - 1
    const date = dateOf(item)
    const counts = OUTCOMES.filter((outcome) => item.day[outcome.key] > 0).map(
      (outcome) => `${item.day[outcome.key]} ${outcome.label.toLowerCase()}`,
    )
    const lastWeek = item.lastWeek === null ? '' : ` · last week ${item.lastWeek}`
    return {
      key: item.day.day,
      source: item,
      x,
      width,
      ghost:
        ghostWidth && item.lastWeek
          ? { x: left, width: ghostWidth, y: y(item.lastWeek), height: y(0) - y(item.lastWeek) }
          : null,
      segments,
      label: last ? 'Today' : date.toLocaleDateString('en-GB', { weekday: 'short' }),
      center: LEFT + index * slot.value + slot.value / 2,
      today: last,
      title: `${date.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })} · ${counts.join(', ') || 'no finished runs'}${lastWeek}`,
    }
  }),
)
</script>

<template>
  <figure ref="figure" class="runs-chart">
    <figcaption class="runs-chart-legend" aria-live="polite">
      <span class="legend-period">{{ legendLabel }}</span>
      <span v-for="total in totals" :key="total.key" :class="['legend-item', total.key]">
        <span class="legend-dot" />{{ total.label }}<strong>{{ total.count }}</strong>
      </span>
      <span v-if="knowsLastWeek" class="legend-item last-week">
        <span class="legend-dot" />Last week<strong>{{ lastWeekTotal }}</strong>
      </span>
    </figcaption>
    <svg
      :viewBox="`0 0 ${WIDTH} ${HEIGHT}`"
      :height="HEIGHT"
      role="img"
      :aria-label="`Finished runs per day this week${knowsLastWeek ? ', beside the same day last week' : ''}`"
    >
      <g class="runs-chart-grid">
        <g v-for="tick in ticks" :key="tick">
          <line :x1="LEFT" :x2="WIDTH" :y1="y(tick)" :y2="y(tick)" />
          <text :x="LEFT - 10" :y="y(tick)" text-anchor="end" dominant-baseline="middle">
            {{ tick }}
          </text>
        </g>
      </g>
      <g
        v-for="bar in bars"
        :key="bar.key"
        class="runs-chart-day"
        @mouseenter="hovered = bar.source"
        @mouseleave="hovered = null"
      >
        <title>{{ bar.title }}</title>
        <rect
          class="runs-chart-hit"
          :x="bar.center - slot / 2"
          :y="TOP"
          :width="slot"
          :height="plotHeight"
        />
        <rect
          v-if="bar.ghost"
          class="last-week"
          :x="bar.ghost.x"
          :y="bar.ghost.y"
          :width="bar.ghost.width"
          :height="Math.max(bar.ghost.height - 2, 1)"
          rx="2"
        />
        <rect
          v-for="segment in bar.segments"
          :key="segment.key"
          :class="segment.key"
          :x="bar.x"
          :y="segment.y"
          :width="bar.width"
          :height="Math.max(segment.height - 2, 1)"
          rx="2"
        />
        <text :class="{ today: bar.today }" :x="bar.center" :y="HEIGHT - 6" text-anchor="middle">
          {{ bar.label }}
        </text>
      </g>
    </svg>
  </figure>
</template>
