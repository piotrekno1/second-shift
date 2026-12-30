<script setup lang="ts">
import InlineNotice from './InlineNotice.vue'
import PanelHeader from './PanelHeader.vue'
import { computed } from 'vue'
import Select from 'primevue/select'
import type { Effort } from '../types'
import { effortName, EFFORTS } from '../utils/models'

const props = defineProps<{
  /** What the job sets. Empty uses the model's setting. */
  effort: Effort
  /** The setting beside the workspace's model. */
  modelEffort: Effort
  canEdit: boolean
  saving: boolean
  error: string | null
}>()
const emit = defineEmits<{ save: [effort: Effort] }>()

const options = computed(() =>
  EFFORTS.map((option) =>
    option.value
      ? option
      : { ...option, label: `Same as on Models (${effortName(props.modelEffort)})` },
  ),
)
const current = computed(
  () => options.value.find((option) => option.value === props.effort)?.label ?? props.effort,
)
</script>

<template>
  <section id="effort" class="panel run-limits">
    <PanelHeader title="Effort" />
    <div class="run-limit job-effort">
      <Select
        v-if="canEdit"
        :model-value="effort"
        :options="options"
        option-label="label"
        option-value="value"
        aria-label="Effort"
        :loading="saving"
        :disabled="saving"
        @update:model-value="(value: Effort) => emit('save', value)"
      />
      <strong v-else>{{ current }}</strong>
      <small
        >How hard the model works. Higher effort takes longer and uses more tokens. The next run
        picks up a change.</small
      >
      <InlineNotice v-if="error">{{ error }}</InlineNotice>
      <small v-if="!canEdit">Only the workspace owner can change this.</small>
    </div>
  </section>
</template>

<style scoped>
.job-effort {
  margin-top: 12px;
}
.job-effort .p-select {
  max-width: 22em;
}
</style>
