<script setup lang="ts">
import AppIcon from '../components/AppIcon.vue'
import { useQuery, useQueryCache } from '@pinia/colada'
import { computed, ref } from 'vue'
import InvitesPanel from '../components/InvitesPanel.vue'
import MembersPanel from '../components/MembersPanel.vue'
import PageHeader from '../components/PageHeader.vue'
import RunLimitsPanel from '../components/RunLimitsPanel.vue'
import RunnersPanel from '../components/RunnersPanel.vue'
import { settingsQuery } from '../queries/workspace'
import { useAppStore } from '../stores/app'
import type { RunLimitUpdate } from '../types'
import { Action } from '../utils/permissions'
import { api, data as body, errorMessage } from '../services/api'

const app = useAppStore()
const canInvite = computed(() => app.can(Action.InvitePeople))
const canManageMembers = computed(() => app.can(Action.ManageMembers))
const cache = useQueryCache()
const { data, error: loadError } = useQuery(settingsQuery)
const error = computed(() => (loadError.value ? errorMessage(loadError.value) : null))
const copied = ref<string | null>(null)
const savingLimits = ref(false)
const limitsError = ref<string | null>(null)

async function saveLimits(values: RunLimitUpdate): Promise<void> {
  savingLimits.value = true
  limitsError.value = null
  try {
    cache.setQueryData(
      settingsQuery.key,
      await body(api.POST('/api/settings/limits', { body: values })),
    )
  } catch (saveError) {
    limitsError.value = errorMessage(saveError, 'Unable to save the limits')
  } finally {
    savingLimits.value = false
  }
}

const subtitle = computed(() =>
  data.value ? `${data.value.workspace_name ?? 'Workspace'} workspace` : 'Loading settings…',
)
// Environment variable names help whoever runs the server, not the people using it.
const isOperator = computed(() => app.user?.can_use_admin ?? false)
// The deployment rarely matters once the server runs, so it comes last.
const serverGroups = computed(() => {
  if (!data.value) return []
  const deployment = {
    title: 'Deployment',
    items: [
      { label: 'Environment', value: data.value.environment, help: '', env: '', tone: '' as const },
    ],
  }
  return [...data.value.groups, deployment]
})

async function copy(env: string): Promise<void> {
  await navigator.clipboard.writeText(env)
  copied.value = env
  window.setTimeout(() => {
    if (copied.value === env) copied.value = null
  }, 1600)
}
</script>

<template>
  <div class="page">
    <PageHeader compact title="Settings" :description="subtitle" />

    <p v-if="error" class="page-error">{{ error }}</p>
    <template v-else-if="data">
      <section class="panel settings-members">
        <div class="panel-heading">
          <div>
            <h2>Members</h2>
            <p>People join with an invite link.</p>
          </div>
        </div>
        <MembersPanel :can-manage="canManageMembers" />
        <InvitesPanel v-if="canInvite" />
      </section>

      <RunLimitsPanel
        v-if="data.limits.length"
        :limits="data.limits"
        :can-edit="data.can_edit_limits"
        inherited-from="the server default"
        :saving="savingLimits"
        :error="limitsError"
        @save="saveLimits"
      />

      <RunnersPanel v-if="isOperator" :runners="data.runners" />
      <section class="panel server-settings">
        <div class="panel-heading">
          <div>
            <h2>Server</h2>
            <p>{{ isOperator ? 'Environment variables. Restart to apply.' : 'Read-only.' }}</p>
          </div>
        </div>
        <section v-for="group in serverGroups" :key="group.title" class="server-group">
          <h3>{{ group.title }}</h3>
          <dl>
            <div v-for="item in group.items" :key="item.label" class="server-row">
              <dt>{{ item.label }}</dt>
              <dd>
                <strong :class="item.tone || undefined">{{ item.value }}</strong><small
                  v-if="item.help"
                  >{{ item.help }}</small
                >
                <button
                  v-if="isOperator && item.env"
                  type="button"
                  class="env-chip"
                  :title="`Copy ${item.env}`"
                  @click="copy(item.env)"
                >
                  <AppIcon :name="copied === item.env ? 'check' : 'content-copy'" />
                  <!-- A long name may break after an underscore, never inside a word. -->
                  <span
                    ><template v-for="(part, index) in item.env.split('_')" :key="index"
                      ><template v-if="index">_<wbr /></template>{{ part }}</template
                    ></span
                  >
                </button>
              </dd>
            </div>
          </dl>
        </section>
      </section>
    </template>
    <div v-else class="panel empty-state">
      <AppIcon name="loading" spin /><strong>Loading settings</strong>
    </div>
  </div>
</template>
