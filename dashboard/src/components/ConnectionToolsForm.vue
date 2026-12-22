<script setup lang="ts">
import { computed, ref } from 'vue'
import Button from 'primevue/button'
import ToolPicker from './ToolPicker.vue'
import { updateAPIConnection, updateMCPConnection } from '../queries/connections'
import { errorMessage } from '../services/api'
import type { Connection, Notice } from '../types'
import { countLabel } from '../utils/format'

// The last step of connecting a service: which of its tools jobs may use. The
// connection is already saved with its read-only tools, so skipping this is safe.
const props = defineProps<{ connection: Connection; requested?: string[] }>()
const emit = defineEmits<{ done: [notice: Notice, binding: string]; cancel: [] }>()

const operations = computed(() => props.connection.kind === 'api')
const noun = computed(() => (operations.value ? 'operation' : 'tool'))
const selected = ref([...props.connection.available_tools])
const saving = ref(false)
const error = ref('')

async function submit(): Promise<void> {
  saving.value = true
  error.value = ''
  try {
    const saved = operations.value
      ? await updateAPIConnection(props.connection.id, { operations: selected.value })
      : await updateMCPConnection(props.connection.id, { tools: selected.value })
    emit(
      'done',
      {
        ok: true,
        text: `Saved. Jobs may use ${countLabel(saved.available_tools.length, noun.value)}.`,
      },
      saved.binding_key,
    )
  } catch (failure) {
    error.value = errorMessage(failure, `Unable to save the ${noun.value}s`)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div class="need-setup">
    <form class="need-setup-fields" @submit.prevent="submit">
      <div class="need-setup-copy">
        <h3>Choose what jobs may use</h3>
        <p>
          {{
            connection.available_tools.length
              ? `Read-only ${noun}s start on. A job gets only the ones it asks for.`
              : `No ${noun} is marked read-only, so none is on yet. A job gets only the ones it asks for.`
          }}
        </p>
      </div>
      <ToolPicker
        v-model="selected"
        :tools="connection.offered_tools"
        :operations="operations"
        :requested="requested"
      />
      <p v-if="error" class="need-notice need-setup-wide" role="alert">{{ error }}</p>
      <div class="need-setup-footer">
        <small>You can change this later with Edit.</small>
        <div class="need-actions">
          <Button label="Not now" severity="secondary" text size="small" @click="emit('cancel')" />
          <Button type="submit" :label="`Save ${noun}s`" :loading="saving" />
        </div>
      </div>
    </form>
  </div>
</template>
