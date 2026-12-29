<script setup lang="ts">
import InlineNotice from './InlineNotice.vue'
import AppIcon from './AppIcon.vue'
import { ref } from 'vue'
import Button from 'primevue/button'
import { useAppStore } from '../stores/app'
import { statusLabel } from '../utils/format'
import { api, data, errorMessage } from '../services/api'
import { openWorkspace } from '../services/workspace'

const app = useAppStore()
const busy = ref(false)
const error = ref<string | null>(null)

// Joining opens the new workspace.
const accept = () =>
  act(async () => openWorkspace((await data(api.POST('/api/invites/pending/accept'))).slug))
const dismiss = () =>
  act(async () => {
    await api.POST('/api/invites/pending/dismiss')
    app.pendingInvite = null
  })

async function act(action: () => Promise<void>): Promise<void> {
  busy.value = true
  error.value = null
  try {
    await action()
  } catch (actionError) {
    error.value = errorMessage(actionError, 'Something went wrong')
    busy.value = false
  }
}
</script>

<template>
  <div v-if="app.pendingInvite" class="invite-prompt-wrap">
    <section class="invite-prompt">
      <AppIcon name="account-plus-outline" />
      <div>
        <!-- Only the invitation is announced here. The error below announces itself. -->
        <div class="invite-prompt-text" role="status">
          <strong
            >Join {{ app.pendingInvite.workspace_name }} as
            {{ statusLabel(app.pendingInvite.role) }}?</strong
          >
          <span v-if="app.pendingInvite.invited_by"
            >{{ app.pendingInvite.invited_by }} invited you.</span
          >
        </div>
        <InlineNotice v-if="error">{{ error }}</InlineNotice>
      </div>
      <Button label="Not now" severity="secondary" text :disabled="busy" @click="dismiss" />
      <Button
        class="main-action"
        :label="`Join ${app.pendingInvite.workspace_name}`"
        :loading="busy"
        @click="accept"
      />
    </section>
  </div>
</template>
