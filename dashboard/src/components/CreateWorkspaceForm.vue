<script setup lang="ts">
import PageNotice from './PageNotice.vue'
import AppIcon from './AppIcon.vue'
import { ref } from 'vue'
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import { openWorkspace } from '../queries/workspace'
import { api, errorMessage } from '../services/api'

const name = ref('')
const busy = ref(false)
const error = ref<string | null>(null)

async function create(): Promise<void> {
  busy.value = true
  error.value = null
  try {
    // The server switches to the new workspace.
    await api.POST('/api/workspaces', { body: { name: name.value } })
    openWorkspace()
  } catch (failure) {
    error.value = errorMessage(failure, 'Could not create the workspace')
    busy.value = false
  }
}
</script>

<template>
  <form class="create-workspace" @submit.prevent="create">
    <div class="create-workspace-row">
      <InputText
        v-model="name"
        maxlength="160"
        placeholder="Name, e.g. Platform team"
        aria-label="Workspace name"
        autofocus
      />
      <Button
        class="main-action"
        type="submit"
        label="Create workspace"
        :loading="busy"
        :disabled="!name.trim()"
      >
        <template #icon><AppIcon name="plus" /></template>
      </Button>
    </div>
    <PageNotice v-if="error" tone="error">{{ error }}</PageNotice>
  </form>
</template>
