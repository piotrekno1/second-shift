<script setup lang="ts">
import PageNotice from './PageNotice.vue'
import PanelHeader from './PanelHeader.vue'
import { useQueryCache } from '@pinia/colada'
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import { computed, ref, watch } from 'vue'
import { monthlyLimitChanged } from '../queries/changes'
import { api, errorMessage } from '../services/api'
import { formatLimit } from '../utils/format'
import { limitInput, parseLimitDraft } from '../utils/limits'

const props = defineProps<{
  /** US cents, or null without a limit. */
  limit: number | null
  spentUsd: number
  canEdit: boolean
}>()

// The bounds match MonthlyLimitSchema on the server.
const field = { unit: 'usd_cents', minimum: 1, maximum: 100_000_000 } as const
const cache = useQueryCache()
const draft = ref('')
const saving = ref(false)
const error = ref<string | null>(null)

watch(
  () => props.limit,
  (limit) => (draft.value = limit === null ? '' : limitInput(field, limit)),
  { immediate: true },
)
const parsed = computed(() => parseLimitDraft(field, draft.value))
const dirty = computed(() => parsed.value.problem !== null || parsed.value.value !== props.limit)
const reached = computed(() => props.limit !== null && props.spentUsd * 100 >= props.limit)

async function save(): Promise<void> {
  if (!dirty.value || parsed.value.problem) return
  saving.value = true
  error.value = null
  try {
    await api.POST('/api/settings/monthly-limit', {
      body: { monthly_limit_cents: parsed.value.value },
    })
    await monthlyLimitChanged(cache)
  } catch (saveError) {
    error.value = errorMessage(saveError, 'Unable to save the limit')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <PageNotice v-if="reached" tone="warning"
    >Monthly limit reached. New runs on an API key won't start until the limit is raised or the
    month ends.</PageNotice
  >
  <section class="panel run-limits">
    <PanelHeader
      title="Monthly limit"
      description="New runs on an API key don't start once this month's spend reaches it. Runs already going finish. Subscriptions and models without a known price don't count."
    />
    <form v-if="canEdit" class="run-limit monthly-limit" @submit.prevent="save">
      <div class="run-limit-input">
        <InputText
          v-model="draft"
          aria-label="Monthly limit in USD"
          inputmode="decimal"
          autocomplete="off"
          placeholder="No limit"
          :invalid="parsed.problem !== null"
        />
        <span>USD</span>
        <Button
          class="main-action"
          type="submit"
          label="Save"
          size="small"
          :loading="saving"
          :disabled="!dirty || parsed.problem !== null"
        />
      </div>
      <small v-if="parsed.problem" class="field-error">{{ parsed.problem }}</small>
    </form>
    <div v-else class="run-limit monthly-limit">
      <strong>{{ limit === null ? 'No limit' : formatLimit('usd_cents', limit) }}</strong>
    </div>
    <p v-if="error" class="need-notice">{{ error }}</p>
  </section>
</template>

<style scoped>
.monthly-limit {
  max-width: 320px;
  margin-top: 12px;
}
</style>
