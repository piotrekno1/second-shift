<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery } from '@pinia/colada'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import Textarea from 'primevue/textarea'
import EmptyState from './EmptyState.vue'
import PageNotice from './PageNotice.vue'
import { findingQuery, useFixFinding } from '../queries/reviewFixes'
import { errorMessage } from '../services/api'
import { renderMarkdown } from '../utils/markdown'

const props = defineProps<{ runId: number; position: number }>()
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
const body = computed(() => renderMarkdown(finding.value?.body ?? ''))
const spendLimit = computed(() => {
  const cents = finding.value?.max_spend_cents
  return cents == null ? '' : ` · $${(cents / 100).toFixed(2)} run limit`
})

async function start(): Promise<void> {
  if (starting.value || !finding.value) return
  if (finding.value.existing_run_id) {
    emit('started', finding.value.existing_run_id)
    return
  }
  const result = await fixFinding({
    runId: props.runId,
    position: props.position,
    instructions: instructions.value,
  }).catch(() => null)
  if (result) emit('started', result.run.id)
}
</script>

<template>
  <Dialog
    v-model:visible="visible"
    modal
    header="Fix review finding"
    class="agent-dialog fix-finding-dialog"
    :closable="!starting"
    :close-on-escape="!starting"
    @after-hide="emit('close')"
  >
    <EmptyState v-if="loading" icon="loading" title="Loading finding" />
    <PageNotice v-if="error" tone="error">{{ errorMessage(error) }}</PageNotice>
    <form v-if="finding" id="fix-finding" @submit.prevent="start">
      <p class="fix-finding-location">PR #{{ finding.number }} · {{ finding.place }}</p>
      <!-- renderMarkdown sanitizes the finding before rendering. -->
      <!-- eslint-disable-next-line vue/no-v-html -->
      <div class="markdown fix-finding-body" v-html="body" />
      <p>
        Uses
        <a :href="finding.skill_url" target="_blank" rel="noopener noreferrer">{{
          finding.skill
        }}</a>
        to propose a fix in a draft PR against this pull request's branch.
      </p>
      <p class="fix-finding-budget">
        {{ finding.model }} · {{ finding.token_budget.toLocaleString() }} token limit{{
          spendLimit
        }}
      </p>
      <label v-if="!finding.existing_run_id" class="agent-field">
        Additional instructions (optional)
        <Textarea v-model="instructions" rows="3" :maxlength="2000" :disabled="starting" />
      </label>
      <PageNotice v-if="finding.existing_run_id" tone="warning"
        >A fix was already requested for this finding.</PageNotice
      >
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
        :label="finding.existing_run_id ? 'View fix run' : 'Create draft PR'"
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
.fix-finding-location,
.fix-finding-budget {
  color: var(--muted);
  font-size: var(--text-sm);
}
.fix-finding-body {
  max-height: 30vh;
  overflow: auto;
}
.fix-finding-dialog textarea {
  width: 100%;
}
.fix-finding-dialog .p-dialog-footer {
  flex-wrap: wrap;
}
</style>
