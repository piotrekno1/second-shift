<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import PageHeader from '../components/PageHeader.vue'
import SpendChart from '../components/SpendChart.vue'
import StatCard from '../components/StatCard.vue'
import { errorMessage } from '../services/api'
import { fetchSpend } from '../services/spend'
import type { SpendReport } from '../types'
import { countLabel, formatCost } from '../utils/format'
import { monthCurves } from '../utils/spendChart'
import {
  atLimitsNote,
  forecastText,
  lastMonthName,
  leftOut,
  modelDetail,
  monthName,
  roughCost,
  scheduleChange,
  spentText,
} from '../utils/forecast'

const report = ref<SpendReport | null>(null)
const loading = ref(true)
const error = ref<string | null>(null)

const month = computed(() => (report.value ? monthName(report.value) : ''))
const lastMonth = computed(() => (report.value ? lastMonthName(report.value) : ''))
// Nothing to draw on a workspace that has never spent.
const hasSpend = computed(() =>
  Boolean(report.value?.forecast_usd || report.value?.days.some((day) => day.spend_usd)),
)
const chartNote = computed(() => {
  const beside =
    report.value && monthCurves(report.value).lastMonth.length ? `, beside ${lastMonth.value}` : ''
  return `Spend added up${beside}. The dashed line runs to the forecast.`
})
const hasJobs = computed(() =>
  Boolean(report.value?.repositories.some((repository) => repository.jobs.length)),
)
const leftOutRuns = computed(() =>
  report.value ? report.value.unpriced_runs + report.value.subscription_runs : 0,
)
const expensiveRuns = { path: '/runs', query: { period: '30d', sort: 'cost' } }

onMounted(async () => {
  try {
    report.value = await fetchSpend()
  } catch (loadError) {
    error.value = errorMessage(loadError, 'Unable to load spend')
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <div class="page">
    <PageHeader
      title="Spend"
      :aside="month"
      description="Model spend this month, and what the month will cost at the current pace."
    >
      <RouterLink :to="expensiveRuns" class="secondary-action"
        ><AppIcon name="currency-usd" /> Most expensive runs</RouterLink
      >
    </PageHeader>

    <div v-if="loading" class="panel empty-state">
      <AppIcon name="loading" spin /><strong>Loading spend</strong>
    </div>
    <div v-else-if="!report" class="panel empty-state">
      <AppIcon name="alert-outline" /><strong>Spend unavailable</strong
      ><span>{{ error ?? 'Choose a workspace to see its spend.' }}</span>
    </div>
    <template v-else>
      <section class="stats-grid spend-stats" :class="{ 'with-left-out': leftOutRuns }">
        <StatCard
          :label="`Spent in ${month}`"
          :value="formatCost(report.spend_usd, report.unpriced_runs > 0)"
          :detail="
            report.ad_hoc_spend_usd
              ? `${formatCost(report.ad_hoc_spend_usd)} of it on ad hoc runs. Estimated from list prices`
              : `Estimated from list prices. Your provider's invoice is the final figure`
          "
        />
        <StatCard
          :label="`Forecast for ${month}`"
          :value="`About ${roughCost(report.forecast_usd)}`"
          detail="Spent so far, plus the rest of the month at the recent pace and today's prices"
        />
        <StatCard
          v-if="leftOutRuns"
          label="Not in the totals"
          :value="countLabel(leftOutRuns, 'run')"
          :detail="leftOut(report)"
        />
      </section>

      <p v-if="atLimitsNote(report)" class="page-warning">
        <AppIcon name="alert-outline" /><span>{{ atLimitsNote(report) }}</span>
      </p>

      <section v-if="hasSpend" class="panel spend-section">
        <div class="panel-heading">
          <div>
            <h2>Day by day</h2>
            <p>{{ chartNote }}</p>
          </div>
        </div>
        <SpendChart :report="report" :month="month" :last-month="lastMonth" />
      </section>

      <section class="panel spend-section">
        <div class="panel-heading">
          <div>
            <h2>By repository and job</h2>
            <p>Spent so far, plus the rest of the month at the recent pace.</p>
          </div>
        </div>
        <div v-if="!hasJobs" class="empty-state compact">
          <AppIcon name="calendar-clock-outline" /><strong>No jobs yet</strong
          ><span>Add a repository with jobs to see what they cost.</span>
        </div>
        <div v-if="hasJobs" class="forecast-row forecast-columns" aria-hidden="true">
          <span>Job</span><span>Spent in {{ month }}</span
          ><span>{{ month }} forecast</span>
        </div>
        <div v-for="repository in report.repositories" :key="repository.repository_id">
          <div class="spend-group">
            <RouterLink :to="`/repositories/${repository.repository_id}`">{{
              repository.repository
            }}</RouterLink>
            <span
              >{{ formatCost(repository.spend_usd) }} spent · about
              {{ roughCost(repository.forecast_usd) }} forecast</span
            >
          </div>
          <RouterLink
            v-for="job in repository.jobs"
            :key="job.job_id"
            :to="`/jobs/${job.job_id}`"
            class="forecast-row"
          >
            <strong class="forecast-name">{{ job.job }}</strong>
            <span class="forecast-cell">
              <strong>{{ spentText(job).text }}</strong>
              <small>{{ spentText(job).detail }}</small>
            </span>
            <span class="forecast-cell">
              <strong>{{ forecastText(job).text }}</strong>
              <small :class="{ warn: forecastText(job).warn }">{{
                forecastText(job).detail
              }}</small>
              <small v-if="scheduleChange(job)" :class="{ warn: scheduleChange(job)?.raised }"
                >Schedule changed {{ scheduleChange(job)?.when }}. It was
                {{ scheduleChange(job)?.before }} a month</small
              >
            </span>
            <AppIcon name="chevron-right" class="row-chevron" />
          </RouterLink>
        </div>
        <div v-if="report.ad_hoc_runs || report.ad_hoc_spend_usd" class="spend-group">
          <span>Ad hoc runs, outside any job</span>
          <span
            >{{ formatCost(report.ad_hoc_spend_usd) }} spent ·
            {{ countLabel(report.ad_hoc_runs, 'run') }}</span
          >
        </div>
      </section>

      <section class="panel spend-section">
        <div class="panel-heading">
          <div>
            <h2>By model</h2>
            <p>What each model provider and model cost this month.</p>
          </div>
        </div>
        <div v-if="!report.models.length" class="empty-state compact">
          <AppIcon name="creation-outline" /><strong>No model calls this month</strong
          ><span>Runs on a subscription login don't call a model provider directly.</span>
        </div>
        <div
          v-for="row in report.models"
          :key="`${row.connection_id}-${row.model}`"
          class="forecast-row model-row"
        >
          <span class="forecast-cell">
            <strong>{{ row.model }}</strong>
            <small>{{ row.connection }}</small>
          </span>
          <span class="forecast-cell">
            <small>{{ modelDetail(row) }}</small>
          </span>
          <strong class="forecast-value">{{
            formatCost(row.spend_usd, row.unpriced_requests > 0)
          }}</strong>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.spend-stats {
  grid-template-columns: repeat(2, 1fr);
}
.spend-stats.with-left-out {
  grid-template-columns: repeat(3, 1fr);
}
.spend-section {
  margin-bottom: 16px;
  padding: 20px;
}
.spend-group {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px 16px;
  padding: 16px 4px 8px;
  border-top: 1px solid var(--white-8);
  color: var(--subtle);
  font-size: var(--text-xs);
  font-variant-numeric: tabular-nums;
}
.spend-group > a,
.spend-group > span:first-child {
  color: var(--ink);
  font-size: var(--text-sm);
  font-weight: 600;
}
.forecast-row {
  display: grid;
  grid-template-columns: minmax(140px, 1fr) minmax(140px, 1fr) minmax(200px, 1.4fr) 18px;
  align-items: center;
  gap: 16px;
  padding: 10px 4px;
  border-radius: var(--radius-md);
  color: inherit;
}
a.forecast-row:hover {
  background: var(--white-6);
}
a.forecast-row:hover .row-chevron {
  color: var(--ink);
}
.forecast-columns {
  padding-bottom: 8px;
  color: var(--subtle);
  font-size: var(--text-xs);
}
.model-row {
  grid-template-columns: minmax(160px, 1.4fr) minmax(140px, 1fr) 90px;
  border-top: 1px solid var(--white-8);
}
.forecast-name {
  min-width: 0;
  overflow: hidden;
  font-size: var(--text-sm);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.forecast-cell {
  display: flex;
  flex-direction: column;
  min-width: 0;
  font-variant-numeric: tabular-nums;
}
.forecast-cell strong {
  font-size: var(--text-sm);
}
.forecast-cell small {
  color: var(--subtle);
  font-size: var(--text-xs);
}
.forecast-cell small.warn {
  color: var(--amber);
}
.forecast-value {
  font-size: var(--text-sm);
  text-align: right;
  font-variant-numeric: tabular-nums;
}
@media (max-width: 800px) {
  .spend-stats,
  .spend-stats.with-left-out {
    grid-template-columns: 1fr;
  }
  .forecast-row {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 4px 16px;
  }
  .forecast-name {
    grid-column: 1 / -1;
  }
  .forecast-columns {
    display: none;
  }
  .forecast-row .row-chevron {
    display: none;
  }
  .model-row {
    grid-template-columns: minmax(0, 1fr) auto;
  }
  .model-row > .forecast-cell:nth-child(2) {
    grid-column: 1 / -1;
    grid-row: 2;
  }
}
</style>
