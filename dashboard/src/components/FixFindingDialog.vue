<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useQuery } from '@pinia/colada'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import Textarea from 'primevue/textarea'
import EmptyState from './EmptyState.vue'
import PageNotice from './PageNotice.vue'
import { findingQuery, useFixFinding } from '../queries/reviewFixes'
import { errorMessage } from '../services/api'
import { renderMarkdown } from '../utils/markdown'

const props = defineProps<{ runId: number; position: number; selectAll: boolean }>()
const emit = defineEmits<{ started: [runId: number]; close: [] }>()
const visible = ref(true)
const instructions = ref('')
const {
  data: finding,
  error: loadError,
  isPending: loading,
} = useQuery(() => findingQuery({ runId: props.runId, position: props.position }))
const { mutateAsync: fixFinding, isLoading: starting, error: startError } = useFixFinding()
const error = computed(() => startError.value ?? loadError.value)
const selected = ref<number[]>([])
const options = computed(() => finding.value?.findings ?? [])
const current = computed(() => options.value.find((item) => item.position === props.position))
const existingId = computed(() =>
  props.selectAll ? null : (current.value?.existing_run_id ?? null),
)
const retry = computed(() => !!existingId.value && !!current.value?.retryable)
const available = computed(() => options.value.filter((item) => !item.existing_run_id))
watch(
  finding,
  () => {
    if (retry.value) instructions.value = finding.value?.retry_instructions ?? ''
    selected.value = existingId.value
      ? options.value
          .filter((item) => item.existing_run_id === existingId.value)
          .map((item) => item.position)
      : props.selectAll
        ? available.value.map((item) => item.position)
        : [props.position]
  },
  { immediate: true },
)
const actionLabel = computed(() =>
  retry.value
    ? 'Retry fix'
    : existingId.value
      ? 'View fix run'
      : selected.value.length > 1
        ? `Start fix for ${selected.value.length} findings`
        : 'Start fix',
)
const spendLimit = computed(() => {
  const cents = finding.value?.max_spend_cents
  return cents == null ? '' : `Maximum cost $${(cents / 100).toFixed(2)}`
})

async function start(): Promise<void> {
  if (starting.value || !finding.value) return
  if (existingId.value && !retry.value) {
    emit('started', existingId.value)
    return
  }
  const result = await fixFinding({
    runId: props.runId,
    position: props.position,
    request: {
      positions: selected.value,
      retry_run_id: retry.value ? existingId.value : null,
      instructions: instructions.value,
    },
  }).catch(() => null)
  if (result) emit('started', result.run.id)
}
</script>

<template>
  <Dialog
    v-model:visible="visible"
    modal
    header="Fix review findings"
    class="agent-dialog fix-finding-dialog"
    :closable="!starting"
    :close-on-escape="!starting"
    @after-hide="emit('close')"
  >
    <EmptyState v-if="loading" icon="loading" title="Loading finding" />
    <PageNotice v-if="error" tone="error">{{ errorMessage(error) }}</PageNotice>
    <form v-if="finding" id="fix-finding" @submit.prevent="start">
      <p>
        SecondShift will prepare one draft PR for the selected findings on PR #{{ finding.number }}.
      </p>
      <fieldset class="fix-finding-list">
        <legend>Findings to fix</legend>
        <Button
          v-if="!existingId && available.length > 1"
          label="Select all available"
          size="small"
          text
          :disabled="starting"
          @click="selected = available.map((item) => item.position)"
        />
        <div v-for="item in options" :key="item.position" class="fix-finding-option">
          <label>
            <input
              v-model="selected"
              type="checkbox"
              :value="item.position"
              :disabled="starting || !!existingId || !!item.existing_run_id"
            />
            <strong>{{ item.place }}</strong>
            <span v-if="item.existing_run_id && item.existing_run_id !== existingId">
              · Fix requested</span
            >
          </label>
          <!-- renderMarkdown sanitizes the finding before rendering. -->
          <!-- eslint-disable-next-line vue/no-v-html -->
          <div class="markdown" v-html="renderMarkdown(item.body)" />
        </div>
      </fieldset>
      <p v-if="spendLimit" class="fix-finding-budget">{{ spendLimit }}</p>
      <div v-if="finding.setup.length && (!existingId || retry)" class="fix-finding-setup">
        <p>
          The review job's setup runs on this PR's code first. It can reach package registries only.
        </p>
        <code v-for="(command, index) in finding.setup" :key="index">{{ command }}</code>
      </div>
      <details v-if="!existingId || retry">
        <summary>Add instructions</summary>
        <label class="agent-field">
          Additional instructions (optional)
          <Textarea v-model="instructions" rows="3" :maxlength="2000" :disabled="starting" />
        </label>
      </details>
      <details>
        <summary>Execution details</summary>
        <p>
          <a
            v-if="finding.skill"
            :href="finding.skill_url"
            target="_blank"
            rel="noopener noreferrer"
            >{{ finding.skill }}</a
          >
          <template v-else>SecondShift's default instructions</template>
        </p>
        <p>{{ finding.model }} · {{ finding.token_budget.toLocaleString() }} token limit</p>
      </details>
      <PageNotice v-if="existingId" tone="warning">
        {{
          retry
            ? 'The previous attempt failed or was stopped. Retry the same findings.'
            : 'A fix was already requested for this finding.'
        }}
      </PageNotice>
    </form>
    <template #footer>
      <Button
        label="Cancel"
        severity="secondary"
        outlined
        :disabled="starting"
        @click="visible = false"
      />
      <Button
        v-if="finding"
        type="submit"
        form="fix-finding"
        :label="actionLabel"
        :disabled="!selected.length"
        :loading="starting"
      />
    </template>
  </Dialog>
</template>

<style>
.fix-finding-dialog.p-dialog {
  width: min(600px, calc(100vw - 32px));
}
.fix-finding-dialog form {
  display: grid;
  gap: 16px;
  min-width: 0;
  overflow-wrap: anywhere;
}
.fix-finding-dialog p {
  margin: 0;
}
.fix-finding-budget {
  color: var(--muted);
  font-size: var(--text-sm);
}
.fix-finding-setup {
  display: grid;
  gap: 4px;
  min-width: 0;
  color: var(--muted);
  font-size: var(--text-sm);
}
.fix-finding-setup code {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.fix-finding-list {
  min-width: 0;
  margin: 0;
  border: 1px solid var(--border);
  max-height: 30vh;
  overflow: auto;
}
.fix-finding-option {
  padding: 8px 0;
}
.fix-finding-option + .fix-finding-option {
  border-top: 1px solid var(--border);
}
.fix-finding-option label {
  display: block;
  margin-bottom: 4px;
}
.fix-finding-dialog summary {
  cursor: pointer;
}
.fix-finding-dialog textarea {
  width: 100%;
}
.fix-finding-dialog .p-dialog-footer {
  flex-wrap: wrap;
}
</style>
