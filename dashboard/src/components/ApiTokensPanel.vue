<script setup lang="ts">
import PageNotice from './PageNotice.vue'
import ListRow from './ListRow.vue'
import PanelHeader from './PanelHeader.vue'
import AppIcon from './AppIcon.vue'
import { onMounted, ref, watch } from 'vue'
import Button from 'primevue/button'
import { fetchApiTokens, revokeApiToken } from '../services/apiTokens'
import type { ApiToken, TokenWorkspace } from '../types'
import { useAgentConnectionStore } from '../stores/agentConnection'
import { formatDate, formatRelative } from '../utils/format'
import { errorMessage } from '../services/api'

const tokens = ref<ApiToken[]>([])
const workspaces = ref<TokenWorkspace[]>([])
const loaded = ref(false)
const error = ref<string | null>(null)
const confirming = ref<number | null>(null)
const revoking = ref<number | null>(null)

const agentConnection = useAgentConnectionStore()
watch(
  () => agentConnection.visible,
  (visible) => {
    if (!visible) void load()
  },
)

async function load(): Promise<void> {
  error.value = null
  try {
    const data = await fetchApiTokens()
    tokens.value = data.items
    workspaces.value = data.workspaces
    loaded.value = true
  } catch (failure) {
    error.value = errorMessage(failure)
  }
}

async function revoke(token: ApiToken): Promise<void> {
  if (revoking.value) return
  error.value = null
  revoking.value = token.id
  try {
    await revokeApiToken(token.id)
    tokens.value = tokens.value.filter((item) => item.id !== token.id)
  } catch (failure) {
    error.value = errorMessage(failure)
  } finally {
    revoking.value = null
    confirming.value = null
  }
}

onMounted(load)
</script>

<template>
  <section class="panel api-tokens">
    <PanelHeader
      title="API tokens"
      :count="tokens.length"
      description="Create and revoke tokens for coding agents and other MCP clients. Each token works in one workspace, within your permissions."
    >
      <Button label="Create API token" @click="agentConnection.visible = true"
        ><template #icon><AppIcon name="plus" /></template
      ></Button>
    </PanelHeader>

    <div v-if="tokens.length" class="data-list inset member-list side-actions">
      <ListRow v-for="token in tokens" :key="token.id" compact>
        <template #lead>
          <span class="row-glyph"><AppIcon name="key-variant" /></span>
        </template>
        <span class="row-title"
          ><bdi>{{ token.name }}</bdi
          ><span class="default-badge">{{ token.scope === 'run' ? 'Run' : 'Read' }}</span></span
        >
        <span class="row-meta">
          <template v-if="workspaces.length > 1"
            ><bdi>{{ token.workspace_name }}</bdi> ·
          </template>
          <span :title="formatDate(token.expires_at)"
            >Expires {{ formatRelative(token.expires_at) }}</span
          >
          ·
          <span v-if="token.last_used_at" :title="formatDate(token.last_used_at)"
            >Used {{ formatRelative(token.last_used_at) }}</span
          >
          <template v-else>Not used yet</template>
        </span>
        <template #actions>
          <span v-if="confirming === token.id" class="invite-confirm">
            <Button
              label="Keep"
              severity="secondary"
              text
              size="small"
              :disabled="revoking === token.id"
              @click="confirming = null"
            />
            <Button
              label="Revoke token"
              severity="danger"
              size="small"
              :loading="revoking === token.id"
              @click="revoke(token)"
            />
          </span>
          <Button
            v-else
            label="Revoke…"
            severity="danger"
            text
            size="small"
            @click="confirming = token.id"
          />
        </template>
      </ListRow>
    </div>
    <p v-else-if="loaded" class="token-empty">
      No API tokens yet. Create a token to give your agent access to SecondShift.
    </p>

    <PageNotice v-if="error" tone="error">{{ error }}</PageNotice>
  </section>
</template>
