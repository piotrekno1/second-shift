<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import PageNotice from '../components/PageNotice.vue'
import PanelHeader from '../components/PanelHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import ListRow from '../components/ListRow.vue'
import MonthlyLimitPanel from '../components/MonthlyLimitPanel.vue'
import { useQuery } from '@pinia/colada'
import { computed } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import PageHeader from '../components/PageHeader.vue'
import SpendChart from '../components/SpendChart.vue'
import StatCard from '../components/StatCard.vue'
import { errorMessage } from '../services/api'
import { spendQuery } from '../queries/workspace'
import { useAppStore } from '../stores/app'
import { Action } from '../utils/permissions'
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

const app = useAppStore()
const { data, error: loadError, isLoading: loading } = useQuery(spendQuery({}))
const report = computed(() => data.value ?? null)
const error = computed(() => (loadError.value ? errorMessage(loadError.value) : null))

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
const expensiveRuns = { path: workspacePath('/runs'), query: { period: '30d', sort: 'cost' } }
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

    <EmptyState v-if="loading" panel icon="loading" title="Loading spend" />
    <EmptyState
      v-else-if="!report"
      panel
      icon="alert-outline"
      title="Spend unavailable"
      :text="error ?? 'Choose a workspace to see its spend.'"
    />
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

      <MonthlyLimitPanel
        :limit="report.monthly_limit_cents"
        :spent-usd="report.spend_usd"
        :can-edit="app.can(Action.ChangeRunLimits)"
      />

      <PageNotice v-if="atLimitsNote(report)" tone="warning">{{ atLimitsNote(report) }}</PageNotice>

      <section v-if="hasSpend" class="panel spend-section">
        <PanelHeader title="Day by day" :description="chartNote" />
        <SpendChart :report="report" :month="month" :last-month="lastMonth" />
      </section>

      <section class="panel list-panel spend-section">
        <PanelHeader
          title="By repository and job"
          description="Spent so far, plus the rest of the month at the recent pace."
        />
        <EmptyState
          v-if="!hasJobs"
          icon="calendar-clock-outline"
          title="No jobs yet"
          text="Add a repository with jobs to see what they cost."
        />
        <div v-if="hasJobs" class="data-list">
          <!-- Column headings, laid out like the rows below them. -->
          <div class="list-row forecast-columns" aria-hidden="true">
            <span class="row-main">Job</span
            ><span class="row-cell spent-cell">Spent in {{ month }}</span
            ><span class="row-cell forecast-cell">{{ month }} forecast</span
            ><span class="chevron-space" />
          </div>
          <template v-for="repository in report.repositories" :key="repository.repository_id">
            <div class="job-group-head spend-group">
              <RouterLink :to="workspacePath(`/repositories/${repository.repository_id}`)">{{
                repository.repository
              }}</RouterLink>
              <span
                >{{ formatCost(repository.spend_usd) }} spent · about
                {{ roughCost(repository.forecast_usd) }} forecast</span
              >
            </div>
            <ListRow
              v-for="job in repository.jobs"
              :key="job.job_id"
              compact
              :to="workspacePath(`/jobs/${job.job_id}`)"
              :label="`Open ${job.job}`"
            >
              <span class="row-title">{{ job.job }}</span>
              <template #cells>
                <span class="row-cell spent-cell">
                  <strong>{{ spentText(job).text }}</strong>
                  <small>{{ spentText(job).detail }}</small>
                </span>
                <span class="row-cell forecast-cell">
                  <strong>{{ forecastText(job).text }}</strong>
                  <small :class="{ warn: forecastText(job).warn }">{{
                    forecastText(job).detail
                  }}</small>
                  <small v-if="scheduleChange(job)" :class="{ warn: scheduleChange(job)?.raised }"
                    >Schedule changed {{ scheduleChange(job)?.when }}. It was
                    {{ scheduleChange(job)?.before }} a month</small
                  >
                </span>
              </template>
            </ListRow>
          </template>
          <div
            v-if="report.ad_hoc_runs || report.ad_hoc_spend_usd"
            class="job-group-head spend-group"
          >
            <span>Ad hoc runs, outside any job</span>
            <span
              >{{ formatCost(report.ad_hoc_spend_usd) }} spent ·
              {{ countLabel(report.ad_hoc_runs, 'run') }}</span
            >
          </div>
        </div>
      </section>

      <section class="panel list-panel spend-section">
        <PanelHeader
          title="By model"
          description="What each model provider and model cost this month."
        />
        <EmptyState
          v-if="!report.models.length"
          icon="creation-outline"
          title="No model calls this month"
          text="Runs on a subscription login don't call a model provider directly."
        />
        <div v-else class="data-list">
          <ListRow v-for="row in report.models" :key="`${row.connection_id}-${row.model}`" compact>
            <span class="row-title">{{ row.model }}</span>
            <span class="row-meta">{{ row.connection }}</span>
            <template #cells>
              <small class="row-cell model-detail">{{ modelDetail(row) }}</small>
              <strong class="row-cell model-cost">{{
                formatCost(row.spend_usd, row.unpriced_requests > 0)
              }}</strong>
            </template>
          </ListRow>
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
}
.spend-section:not(.list-panel) {
  padding: 20px;
}
.spend-group {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px 16px;
  font-variant-numeric: tabular-nums;
}
.spend-group > a,
.spend-group > span:first-child {
  color: var(--ink);
  font-weight: 600;
}
.forecast-columns {
  padding-block: 0 8px;
  color: var(--subtle);
  font-size: var(--text-xs);
}
.chevron-space {
  flex: 0 0 16px;
}
.spent-cell,
.forecast-cell {
  display: flex;
  flex-direction: column;
  font-variant-numeric: tabular-nums;
}
.spent-cell {
  flex: 1 1 0;
}
.forecast-cell {
  flex: 1.4 1 0;
}
:is(.spent-cell, .forecast-cell) strong {
  font-size: var(--text-sm);
}
:is(.spent-cell, .forecast-cell) small,
.model-detail {
  color: var(--subtle);
  font-size: var(--text-xs);
}
:is(.spent-cell, .forecast-cell) small.warn {
  color: var(--amber);
}
.model-detail {
  flex: 1 1 0;
}
.model-cost {
  flex: 0 0 90px;
  font-size: var(--text-sm);
  text-align: right;
  font-variant-numeric: tabular-nums;
}
@media (max-width: 800px) {
  .spend-stats,
  .spend-stats.with-left-out {
    grid-template-columns: 1fr;
  }
}
@container (max-width: 640px) {
  .forecast-columns {
    display: none;
  }
  .model-cost {
    text-align: left;
  }
}
</style>
