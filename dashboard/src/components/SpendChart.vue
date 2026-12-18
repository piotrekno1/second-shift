<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import type { SpendReport } from '../types'
import { formatCost } from '../utils/format'
import { roughCost } from '../utils/forecast'
import {
  lastMonthBy,
  moneyTicks,
  monthCurves,
  ordinal,
  tickLabel,
  type MonthPoint,
} from '../utils/spendChart'

// This month's spend added up day by day, last month's faint behind it, and a dashed line
// from today to the forecast. Neutral greys only: nothing here is good or bad by itself.
const props = defineProps<{ report: SpendReport; month: string; lastMonth: string }>()

const HEIGHT = 200
const LEFT = 48
const RIGHT = 8
const TOP = 10
const BOTTOM = 24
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

const curves = computed(() => monthCurves(props.report))
const today = computed(() => curves.value.thisMonth.length)
const knowsLastMonth = computed(() => curves.value.lastMonth.length > 0)
const lastMonthTotal = computed(() => lastMonthBy(curves.value, curves.value.daysInLastMonth) ?? 0)

const ticks = computed(() =>
  moneyTicks(Math.max(curves.value.forecast, curves.value.spent, lastMonthTotal.value)),
)
const top = computed(() => ticks.value[ticks.value.length - 1] ?? 1)
const plotWidth = computed(() => WIDTH.value - LEFT - RIGHT)

// A point stands at the end of its day, so each curve starts from zero at the month's start.
function x(day: number, days: number): number {
  return LEFT + (day / days) * plotWidth.value
}
function y(value: number): number {
  return TOP + plotHeight - (value / top.value) * plotHeight
}
function path(points: MonthPoint[], days: number): string {
  return [`M${x(0, days)},${y(0)}`, ...points.map((p) => `L${x(p.day, days)},${y(p.total)}`)].join(
    ' ',
  )
}

const thisPath = computed(() => path(curves.value.thisMonth, curves.value.daysInMonth))
const thisArea = computed(
  () => `${thisPath.value} L${x(today.value, curves.value.daysInMonth)},${y(0)} Z`,
)
const lastPath = computed(() => path(curves.value.lastMonth, curves.value.daysInLastMonth))
const now = computed(() => ({
  x: x(today.value, curves.value.daysInMonth),
  y: y(curves.value.spent),
}))
const end = computed(() => ({
  x: x(curves.value.daysInMonth, curves.value.daysInMonth),
  y: y(curves.value.forecast),
}))
const showsForecast = computed(() => today.value < curves.value.daysInMonth)

// Day labels sit under the middle of their day. Fewer of them on a narrow screen.
const shortMonth = computed(() => props.month.slice(0, 3))
const dayLabels = computed(() => {
  const days = curves.value.daysInMonth
  const marks = WIDTH.value < 480 ? [1, 15, days] : [1, 8, 15, 22, days]
  return marks.map((day) => ({
    day,
    x: x(day - 0.5, days),
    text: day === 1 ? `1 ${shortMonth.value}` : String(day),
  }))
})

// The legend shows the month so far. Hovering a day shows that day instead.
const hovered = ref<MonthPoint | null>(null)
const legendLabel = computed(() =>
  hovered.value ? `${hovered.value.day} ${shortMonth.value}` : `${props.month} so far`,
)
const lastMonthLabel = computed(() =>
  hovered.value ? `${props.lastMonth} by the ${ordinal(hovered.value.day)}` : props.lastMonth,
)
const lastMonthValue = computed(() =>
  hovered.value ? (lastMonthBy(curves.value, hovered.value.day) ?? 0) : lastMonthTotal.value,
)
const columns = computed(() =>
  curves.value.thisMonth.map((point) => ({
    point,
    x: x(point.day - 1, curves.value.daysInMonth),
    width: plotWidth.value / curves.value.daysInMonth,
    title: `${point.day} ${shortMonth.value}: ${formatCost(point.total)} spent${
      knowsLastMonth.value
        ? `. ${props.lastMonth} by the ${ordinal(point.day)}: ${formatCost(lastMonthBy(curves.value, point.day) ?? 0)}`
        : ''
    }`,
  })),
)
const hoveredMark = computed(() =>
  hovered.value
    ? {
        x: x(hovered.value.day, curves.value.daysInMonth),
        y: y(hovered.value.total),
        last: knowsLastMonth.value ? y(lastMonthBy(curves.value, hovered.value.day) ?? 0) : null,
      }
    : null,
)

const summary = computed(
  () =>
    `${props.month} spend so far ${formatCost(curves.value.spent)}, forecast about ${roughCost(curves.value.forecast)}` +
    (knowsLastMonth.value
      ? `. ${props.lastMonth} came to ${formatCost(lastMonthTotal.value)}`
      : ''),
)
</script>

<template>
  <figure ref="figure" class="runs-chart spend-chart">
    <figcaption class="runs-chart-legend" aria-live="polite">
      <span class="legend-period">{{ legendLabel }}</span>
      <span class="legend-item this-month">
        <span class="legend-dot" />Spent<strong>{{
          formatCost(hovered ? hovered.total : curves.spent)
        }}</strong>
      </span>
      <span v-if="!hovered && showsForecast" class="legend-item forecast">
        <span class="legend-dash" />Forecast<strong>about {{ roughCost(curves.forecast) }}</strong>
      </span>
      <span v-if="knowsLastMonth" class="legend-item last-month">
        <span class="legend-dot" />{{ lastMonthLabel
        }}<strong>{{ formatCost(lastMonthValue) }}</strong>
      </span>
    </figcaption>
    <svg :viewBox="`0 0 ${WIDTH} ${HEIGHT}`" :height="HEIGHT" role="img" :aria-label="summary">
      <g class="runs-chart-grid">
        <g v-for="tick in ticks" :key="tick">
          <line :x1="LEFT" :x2="WIDTH - RIGHT" :y1="y(tick)" :y2="y(tick)" />
          <text :x="LEFT - 10" :y="y(tick)" text-anchor="end" dominant-baseline="middle">
            {{ tickLabel(tick) }}
          </text>
        </g>
      </g>
      <path v-if="knowsLastMonth" class="spend-line last-month" :d="lastPath" />
      <path class="spend-area" :d="thisArea" />
      <path class="spend-line this-month" :d="thisPath" />
      <template v-if="showsForecast">
        <line class="spend-line forecast" :x1="now.x" :y1="now.y" :x2="end.x" :y2="end.y" />
        <circle class="spend-end" :cx="end.x" :cy="end.y" r="3" />
      </template>
      <circle class="spend-now" :cx="now.x" :cy="now.y" r="3.5" />
      <g v-if="hoveredMark" class="spend-hover">
        <line :x1="hoveredMark.x" :x2="hoveredMark.x" :y1="TOP" :y2="TOP + plotHeight" />
        <circle
          v-if="hoveredMark.last !== null"
          class="last-month"
          :cx="hoveredMark.x"
          :cy="hoveredMark.last"
          r="3"
        />
        <circle :cx="hoveredMark.x" :cy="hoveredMark.y" r="3.5" />
      </g>
      <rect
        v-for="column in columns"
        :key="column.point.day"
        class="runs-chart-hit spend-hit"
        :x="column.x"
        :y="TOP"
        :width="column.width"
        :height="plotHeight"
        @mouseenter="hovered = column.point"
        @mouseleave="hovered = null"
      >
        <title>{{ column.title }}</title>
      </rect>
      <text
        v-for="label in dayLabels"
        :key="label.day"
        :class="{ today: label.day === today }"
        :x="label.x"
        :y="HEIGHT - 6"
        text-anchor="middle"
      >
        {{ label.text }}
      </text>
    </svg>
  </figure>
</template>

<style scoped>
.spend-line {
  fill: none;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.spend-line.this-month {
  stroke: var(--ink);
  stroke-width: 2;
}
.spend-line.last-month {
  stroke: var(--subtle);
  stroke-width: 1.5;
  opacity: 0.5;
}
.spend-line.forecast {
  stroke: var(--muted);
  stroke-width: 1.5;
  stroke-dasharray: 4 4;
}
.spend-area {
  fill: var(--white-6);
}
.spend-now {
  fill: var(--ink);
}
.spend-end {
  fill: var(--night-900);
  stroke: var(--muted);
  stroke-width: 1.5;
}
.spend-hover line {
  stroke: var(--white-18);
}
.spend-hover circle {
  fill: var(--ink);
}
.spend-hover circle.last-month {
  fill: var(--subtle);
}
.legend-item.this-month .legend-dot {
  background: var(--ink);
}
.legend-item.last-month .legend-dot {
  background: var(--subtle);
  opacity: 0.5;
}
.legend-dash {
  width: 12px;
  border-top: 1.5px dashed var(--muted);
}
/* The columns only catch the pointer: the line itself marks the day. */
.spend-hit:hover {
  fill: transparent;
}
</style>
