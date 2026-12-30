<script setup lang="ts">
import InlineNotice from '../components/InlineNotice.vue'
import PageNotice from '../components/PageNotice.vue'
import PanelHeader from '../components/PanelHeader.vue'
import ListRow from '../components/ListRow.vue'
import { useQuery, useQueryCache } from '@pinia/colada'
import { agentsChanged } from '../queries/changes'
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import RowMenu from '../components/RowMenu.vue'
import type { MenuItem } from 'primevue/menuitem'
import AppIcon from '../components/AppIcon.vue'
import ConfirmStrip from '../components/ConfirmStrip.vue'
import ModelProviderForm from '../components/ModelProviderForm.vue'
import PageHeader from '../components/PageHeader.vue'
import ProviderIcon from '../components/ProviderIcon.vue'
import StatusPill from '../components/StatusPill.vue'
import SubscriptionForm from '../components/SubscriptionForm.vue'
import { deleteConnection, revokeConnection, testConnection } from '../queries/connections'
import { agentConfigurationQuery, agentLoginsQuery, useAgentActions } from '../queries/agents'
import { useRefreshAt } from '../composables/useRefreshAt'
import { useAppStore } from '../stores/app'
import type { Effort, Notice } from '../types'
import { parseRunCap } from '../utils/agents'
import { formatRelative } from '../utils/format'
import {
  modelRows,
  requestedRow,
  SIGN_IN_REFUSED,
  EFFORTS,
  OTHER_MODEL,
  modelChoices,
  type ModelRow,
} from '../utils/models'
import { Action } from '../utils/permissions'
import { modelPriceLine } from '../utils/spend'
import { errorMessage } from '../services/api'

/** Which form is open: adding an API key or a login, or editing one row. */
type OpenForm = { mode: 'add-key' } | { mode: 'add-login' } | { mode: 'edit'; key: string }

const app = useAppStore()
const cache = useQueryCache()
const agents = useAgentActions()
const { data: configurationData, error: configurationError } = useQuery(agentConfigurationQuery)
const { data: loginsData, error: loginsError } = useQuery(agentLoginsQuery)
const logins = computed(() => loginsData.value ?? [])
const agentsEnabled = computed(() => Boolean(configurationData.value?.enabled))
const route = useRoute()
const canEdit = computed(() => app.can(Action.AddConnections) && app.can(Action.EditConnections))
const canChoose = computed(() => app.can(Action.ReviewCapabilities))
const loaded = computed(() => Boolean(configurationData.value && loginsData.value))
const loadError = computed(() => {
  const error = configurationError.value ?? loginsError.value
  return error ? errorMessage(error) : ''
})
const openForm = ref<OpenForm | null>(null)
const busy = ref<string | null>(null)
// Closing a form while it saves would hide the result.
const formSaving = ref(false)
const notices = reactive<Record<string, Notice>>({})
const pageNotice = ref<Notice | null>(null)
const confirming = ref<{ key: string; action: 'disconnect' | 'delete' } | null>(null)
const limitKey = ref<string | null>(null)
const limitDraft = ref('')
const limitProblem = ref('')
const modelKey = ref<string | null>(null)
// A listed model's name, or OTHER_MODEL to type a full name into modelDraft.
const modelChoice = ref('')
const effortChoice = ref<Effort>('')
const modelDraft = ref('')
const modelProblem = ref('')

const configuration = computed(() => configurationData.value ?? null)
const rows = computed(() => modelRows(app.connections, logins.value, configuration.value))
const chosen = computed(() => rows.value.find((row) => row.chosen) ?? null)
const subtitle = computed(() => {
  if (!loaded.value) return 'Loading…'
  if (chosen.value && configuration.value?.problem)
    return `Jobs are set to run on ${chosen.value.name}, but runs will fail until it is fixed.`
  if (chosen.value) return `Every job runs on ${chosen.value.name}. Changes apply to new runs.`
  return rows.value.length
    ? 'Nothing runs jobs yet. Choose one below.'
    : 'Add an API key or a subscription so jobs can run.'
})

function isOpen(form: OpenForm): boolean {
  const current = openForm.value
  if (!current || current.mode !== form.mode) return false
  return current.mode !== 'edit' || (form.mode === 'edit' && current.key === form.key)
}

function toggle(form: OpenForm): void {
  openForm.value = isOpen(form) ? null : form
  confirming.value = null
  limitKey.value = null
  modelKey.value = null
}

function refresh(): Promise<unknown> {
  return agentsChanged(cache)
}

// The first login to have usage again. The next one follows after the refresh.
useRefreshAt(
  () =>
    logins.value
      .flatMap((login) => login.usage_paused_until ?? [])
      .sort((a, b) => Date.parse(a) - Date.parse(b))[0] ?? null,
  refresh,
)

async function act(key: string, action: () => Promise<string>, fallback: string): Promise<void> {
  busy.value = key
  delete notices[key]
  try {
    notices[key] = { ok: true, text: await action() }
  } catch (error) {
    notices[key] = { ok: false, text: errorMessage(error, fallback) }
  } finally {
    busy.value = null
  }
}

/** Forms save on their own. Say when the new one also started running jobs. */
async function formDone(notice: Notice, key: string | null): Promise<void> {
  const before = configuration.value?.selected ?? ''
  openForm.value = null
  await refresh()
  const after = configuration.value?.selected ?? ''
  const took = after && after !== before ? ' It now runs your jobs.' : ''
  const target = key ?? (after !== before ? after : null)
  if (target) notices[target] = { ...notice, text: notice.text + took }
  else pageNotice.value = { ...notice, text: notice.text + took }
}

function choose(row: ModelRow): Promise<void> {
  return act(
    row.key,
    async () => {
      await agents.select(row.key)
      return 'Now runs every job. Queued and past runs keep what they started with.'
    },
    'Unable to choose it',
  )
}

function check(row: ModelRow): Promise<void> {
  const connection = row.connection!
  return act(
    row.key,
    async () => {
      const result = await testConnection(connection.id)
      await refresh()
      if (!result.ok) throw new Error(result.message)
      return result.message
    },
    'Unable to check the provider',
  )
}

// Uses a little of the owner's plan. The runner allows one use of a login at a time.
function checkLogin(row: ModelRow): Promise<void> {
  const login = row.login!
  return act(
    row.key,
    async () => {
      const check = (await agents.check(login.id)).last_check
      if (!check?.ok) throw new Error(check?.message ?? 'The check did not finish.')
      return check.message
    },
    'Unable to check the login',
  )
}

async function confirm(row: ModelRow): Promise<void> {
  const step = confirming.value
  confirming.value = null
  if (!step) return
  await act(
    row.key,
    async () => {
      if (row.login) {
        const id = row.login.id
        await agents.disconnect(id)
        return logins.value.find((login) => login.id === id)?.runner_cleanup_pending
          ? 'Disconnected. A runner with a cached copy did not answer. SecondShift removes it once that runner answers.'
          : 'Disconnected.'
      }
      if (step.action === 'delete') await deleteConnection(row.connection!.id)
      else await revokeConnection(row.connection!.id)
      await refresh()
      return step.action === 'delete' ? 'Deleted.' : 'Disconnected. Its key was discarded.'
    },
    'Unable to disconnect',
  )
}

function openLimit(row: ModelRow): void {
  openForm.value = null
  confirming.value = null
  modelKey.value = null
  limitKey.value = row.key
  limitDraft.value = row.login?.max_runs_per_day == null ? '' : String(row.login.max_runs_per_day)
  limitProblem.value = ''
}

async function saveLimit(row: ModelRow): Promise<void> {
  const parsed = parseRunCap(limitDraft.value)
  limitProblem.value = parsed.problem ?? ''
  if (parsed.problem) return
  busy.value = row.key
  try {
    await agents.setRunLimit(row.login!.id, parsed.value)
    limitKey.value = null
  } catch (error) {
    limitProblem.value = errorMessage(error, 'Unable to save the limit.')
  } finally {
    busy.value = null
  }
}

function openModel(row: ModelRow): void {
  openForm.value = null
  confirming.value = null
  limitKey.value = null
  modelKey.value = row.key
  const current = row.login?.default_model ?? ''
  const listed = row.login?.model_choices.some((choice) => choice.value === current)
  modelChoice.value = listed ? current : OTHER_MODEL
  modelDraft.value = listed ? '' : current
  effortChoice.value = row.login?.effort ?? ''
  modelProblem.value = ''
}

function modelHelp(row: ModelRow): string {
  const choice = modelChoices(row.login!).find((item) => item.value === modelChoice.value)
  return `${choice?.description ?? ''} Higher effort takes longer and uses more of the plan. New runs and checks use both.`
}

async function saveModel(row: ModelRow): Promise<void> {
  const model = modelChoice.value === OTHER_MODEL ? modelDraft.value.trim() : modelChoice.value
  if (modelChoice.value === OTHER_MODEL && !model) {
    modelProblem.value = 'Enter a model name, or choose one from the list.'
    return
  }
  busy.value = row.key
  try {
    await agents.setModel(row.login!.id, model, effortChoice.value)
    modelKey.value = null
  } catch (error) {
    modelProblem.value = errorMessage(error, 'Unable to save the model.')
  } finally {
    busy.value = null
  }
}

/** Broken rows offer their fix as a button. */
function fixLabel(row: ModelRow): string | null {
  if (row.connection && canEdit.value) {
    if (row.connection.status !== 'connected') return 'Reconnect'
    if (row.connection.last_check?.ok === false) return 'Fix'
  }
  if (
    row.login &&
    (!row.login.connected || row.login.last_check?.reason === SIGN_IN_REFUSED) &&
    row.login.can_manage &&
    agentsEnabled.value
  )
    return 'Reconnect'
  return null
}

interface RowActions {
  items: MenuItem[]
  danger: MenuItem[]
}

function menuItems(row: ModelRow): RowActions {
  const items: MenuItem[] = []
  const danger: MenuItem[] = []
  const ask = (action: 'disconnect' | 'delete') => () => {
    openForm.value = null
    limitKey.value = null
    modelKey.value = null
    confirming.value = { key: row.key, action }
  }
  if (row.connection) {
    const connection = row.connection
    if (connection.status === 'connected' && app.can(Action.TestConnections))
      items.push({ label: 'Check', appIcon: 'send-outline', command: () => check(row) })
    if (canEdit.value)
      items.push({
        label: connection.status === 'connected' ? 'Edit' : 'Reconnect',
        appIcon: 'pencil-outline',
        disabled: formSaving.value,
        command: () => toggle({ mode: 'edit', key: row.key }),
      })
    if (connection.status !== 'revoked' && app.can(Action.DisconnectConnections))
      danger.push({
        label: 'Disconnect…',
        appIcon: 'power-plug-off-outline',
        disabled: formSaving.value,
        command: ask('disconnect'),
      })
    if (connection.status === 'revoked' && app.can(Action.DeleteConnections))
      danger.push({
        label: 'Delete…',
        appIcon: 'trash-can-outline',
        disabled: formSaving.value,
        command: ask('delete'),
      })
  } else if (row.login?.can_manage) {
    if (row.login.connected && app.can(Action.TestConnections))
      items.push({ label: 'Check', appIcon: 'send-outline', command: () => checkLogin(row) })
    if (row.login.connected) {
      items.push({
        label: 'Model',
        appIcon: 'creation-outline',
        disabled: formSaving.value,
        command: () => openModel(row),
      })
      items.push({
        label: 'Run limit',
        appIcon: 'timer-sand',
        disabled: formSaving.value,
        command: () => openLimit(row),
      })
    }
    if (agentsEnabled.value)
      items.push({
        label: 'Reconnect',
        appIcon: 'pencil-outline',
        disabled: formSaving.value,
        command: () => toggle({ mode: 'edit', key: row.key }),
      })
    danger.push({
      label: row.login.connected ? 'Disconnect…' : 'Remove…',
      appIcon: 'power-plug-off-outline',
      disabled: formSaving.value,
      command: ask('disconnect'),
    })
  }
  return { items, danger }
}

function confirmText(row: ModelRow): string {
  if (confirming.value?.action === 'delete') return 'Deleting removes this provider for good.'
  const blocks = row.chosen ? ' Jobs stop running until you reconnect it or choose another.' : ''
  return row.login
    ? `Disconnect this login? Its saved credentials are discarded.${blocks}`
    : `Disconnecting discards the stored key.${blocks}`
}

// Open the requested row once, when the page has what it needs.
let opened = false
watch(
  loaded,
  async (ready) => {
    if (!ready || opened) return
    opened = true
    // Warnings link here with ?connection=<id>, or ?login=<id> for a subscription,
    // so the broken one opens ready to fix.
    const requested = requestedRow(route.query)
    if (!requested || !rows.value.some((row) => row.key === requested)) return
    if (canEdit.value) openForm.value = { mode: 'edit', key: requested }
    await nextTick()
    document.getElementById(requested)?.scrollIntoView({ block: 'start' })
  },
  { immediate: true },
)
</script>

<template>
  <div class="page">
    <PageHeader compact title="Models" :description="subtitle">
      <template v-if="canEdit">
        <Button
          label="Add subscription"
          severity="secondary"
          :disabled="!agentsEnabled || formSaving"
          :title="agentsEnabled ? undefined : 'Subscriptions are not set up on this server.'"
          @click="toggle({ mode: 'add-login' })"
        >
          <template #icon><AppIcon name="account-key-outline" /></template>
        </Button>
        <Button
          class="main-action"
          label="Add API key"
          :disabled="formSaving"
          @click="toggle({ mode: 'add-key' })"
        >
          <template #icon><AppIcon name="plus" /></template>
        </Button>
      </template>
    </PageHeader>

    <PageNotice v-if="loadError" tone="error">{{ loadError }}</PageNotice>
    <PageNotice v-if="pageNotice" :tone="pageNotice.ok ? 'success' : 'error'">{{
      pageNotice.text
    }}</PageNotice>

    <section v-if="isOpen({ mode: 'add-key' })" class="panel add-connection-panel">
      <div class="need-setup">
        <ModelProviderForm
          v-model:saving="formSaving"
          :agents-enabled="agentsEnabled"
          @done="(notice) => formDone(notice, null)"
          @cancel="openForm = null"
        />
      </div>
    </section>
    <section v-if="isOpen({ mode: 'add-login' })" class="panel add-connection-panel">
      <div class="need-setup">
        <SubscriptionForm
          v-model:saving="formSaving"
          @done="(notice) => formDone(notice, null)"
          @cancel="openForm = null"
        />
      </div>
    </section>

    <section v-if="loaded && !rows.length && !openForm" class="panel model-start">
      <PanelHeader
        title="Choose how jobs reach a model"
        description="Every job in this workspace runs on one of these. You can switch later."
      />
      <div class="model-start-options">
        <button type="button" :disabled="!canEdit" @click="toggle({ mode: 'add-key' })">
          <AppIcon name="key-variant" />
          <strong>API key</strong>
          <span
            >Anthropic, OpenAI, OpenRouter, or an OpenAI-compatible server like Ollama. Billed per
            use by the provider.</span
          >
        </button>
        <button
          type="button"
          :disabled="!canEdit || !agentsEnabled"
          @click="toggle({ mode: 'add-login' })"
        >
          <AppIcon name="account-key-outline" />
          <strong>Claude Code or Codex subscription</strong>
          <span>{{
            agentsEnabled
              ? 'Uses your plan’s allowance instead of a paid API.'
              : 'Not set up on this server.'
          }}</span>
        </button>
      </div>
      <p v-if="!canEdit" class="model-start-note">Workspace owners add these.</p>
    </section>

    <section v-if="rows.length" class="panel services-panel">
      <PanelHeader
        title="Models"
        :count="rows.length"
        description="API keys are billed per use. Subscriptions use the login’s plan allowance."
      />
      <div class="need-list">
        <article
          v-for="row in rows"
          :id="row.key"
          :key="row.key"
          class="need"
          :class="{
            unavailable: row.problem && (row.chosen || row.connection?.status !== 'connected'),
            chosen: row.chosen,
          }"
        >
          <ListRow class="need-row" compact>
            <template #lead>
              <div class="row-glyph">
                <ProviderIcon :provider="row.provider" fallback="creation-outline" />
              </div>
            </template>
            <div class="need-primary">
              <strong class="connection-name"
                >{{ row.name
                }}<span v-if="row.chosen" class="default-badge">Runs jobs</span></strong
              >
              <span>{{ row.summary }}</span>
              <small
                v-if="row.connection?.run_ceiling"
                title="At the workspace's run limits. A job's own limits can change it."
                >{{ modelPriceLine(row.connection.run_ceiling) }}</small
              >
              <!-- A check's notice doesn't say when usage resets. -->
              <small v-if="row.paused">{{ row.paused }}</small>
              <!-- A fresh notice says the same thing. -->
              <template v-if="!notices[row.key]">
                <small v-if="row.problem" class="need-detail">{{ row.problem }}</small>
                <small v-else-if="row.lastCheck && !row.paused" :title="row.lastCheck.message">
                  {{ row.lastCheck.message }} · checked
                  {{ formatRelative(row.lastCheck.checked_at) }}
                </small>
                <small v-if="row.login?.runner_cleanup_pending"
                  >A runner still holds a cached copy of an earlier login. SecondShift removes it
                  once that runner answers.</small
                >
              </template>
            </div>
            <template #status>
              <StatusPill
                v-if="
                  row.connection?.status === 'connected' && row.connection.last_check?.ok === false
                "
                status="error"
                label="Check failed"
                :title="row.connection.last_check.message"
              />
              <StatusPill v-else-if="row.connection" :status="row.connection.status" />
              <StatusPill v-else-if="!row.login?.connected" status="revoked" label="Disconnected" />
              <StatusPill
                v-else-if="row.lastCheck?.ok === false"
                status="error"
                label="Check failed"
                :title="row.lastCheck.message"
              />
              <StatusPill
                v-else-if="row.paused"
                status="pending"
                label="No usage left"
                title="Use Check to see if the plan has usage again"
              />
              <StatusPill v-else-if="row.lastCheck" status="connected" label="Signed in" />
              <StatusPill
                v-else
                status="pending"
                label="Not checked"
                title="Use Check to try the login"
              />
            </template>
            <template #actions>
              <div class="need-actions">
                <Button
                  v-if="fixLabel(row)"
                  :label="isOpen({ mode: 'edit', key: row.key }) ? 'Cancel' : fixLabel(row)!"
                  size="small"
                  :disabled="formSaving"
                  @click="toggle({ mode: 'edit', key: row.key })"
                />
                <Button
                  v-else-if="!row.chosen && row.choosable && canChoose"
                  label="Use for jobs"
                  severity="secondary"
                  size="small"
                  :loading="busy === row.key"
                  @click="choose(row)"
                />
                <RowMenu :label="`More actions for ${row.name}`" v-bind="menuItems(row)" />
              </div>
            </template>
          </ListRow>
          <InlineNotice
            v-if="notices[row.key]"
            row
            :tone="notices[row.key].ok ? 'success' : 'error'"
            >{{ notices[row.key].text }}</InlineNotice
          >
          <form
            v-if="limitKey === row.key"
            class="confirm-strip run-limit"
            @submit.prevent="saveLimit(row)"
          >
            <label>
              <span>At most</span>
              <InputText
                v-model="limitDraft"
                name="agent-run-limit"
                inputmode="numeric"
                autocomplete="off"
                size="5"
                placeholder="No limit"
                :disabled="busy === row.key"
                :aria-invalid="Boolean(limitProblem)"
                @input="limitProblem = ''"
              />
              <span>runs in 24 hours</span>
            </label>
            <Button
              label="Cancel"
              severity="secondary"
              text
              size="small"
              @click="limitKey = null"
            />
            <Button type="submit" label="Save" size="small" :loading="busy === row.key" />
            <small v-if="limitProblem" role="alert">{{ limitProblem }}</small>
            <small v-else>Runs past the limit are refused. Leave it empty for no limit.</small>
          </form>
          <form
            v-if="modelKey === row.key && row.login"
            class="confirm-strip run-limit login-model"
            @submit.prevent="saveModel(row)"
          >
            <div class="login-model-field">
              <label :for="`agent-model-${row.login.id}`">Model</label>
              <Select
                v-model="modelChoice"
                :input-id="`agent-model-${row.login.id}`"
                class="login-model-select"
                :options="modelChoices(row.login)"
                option-label="label"
                option-value="value"
                :disabled="busy === row.key"
                @change="modelProblem = ''"
              />
              <InputText
                v-if="modelChoice === OTHER_MODEL"
                v-model="modelDraft"
                name="agent-model"
                aria-label="Full model name"
                autocomplete="off"
                size="10"
                spellcheck="false"
                :placeholder="
                  row.login.backend === 'claude_code' ? 'claude-opus-5-5' : 'Model name'
                "
                :disabled="busy === row.key"
                :aria-invalid="Boolean(modelProblem)"
                @input="modelProblem = ''"
              />
            </div>
            <div class="login-model-field">
              <label :for="`agent-effort-${row.login.id}`">Effort</label>
              <Select
                v-model="effortChoice"
                :input-id="`agent-effort-${row.login.id}`"
                class="login-model-select"
                :options="EFFORTS"
                option-label="label"
                option-value="value"
                :disabled="busy === row.key"
              />
            </div>
            <Button
              label="Cancel"
              severity="secondary"
              text
              size="small"
              @click="modelKey = null"
            />
            <Button type="submit" label="Save" size="small" :loading="busy === row.key" />
            <small v-if="modelProblem" role="alert">{{ modelProblem }}</small>
            <small v-else>{{ modelHelp(row) }}</small>
          </form>
          <ConfirmStrip
            v-if="confirming?.key === row.key"
            :action="confirming.action === 'delete' ? 'Delete' : 'Disconnect'"
            :loading="busy === row.key"
            @confirm="confirm(row)"
            @cancel="confirming = null"
            >{{ confirmText(row) }}</ConfirmStrip
          >
          <div v-if="isOpen({ mode: 'edit', key: row.key })" class="need-setup inset">
            <ModelProviderForm
              v-if="row.connection"
              v-model:saving="formSaving"
              :connection="row.connection"
              :agents-enabled="agentsEnabled"
              @done="(notice) => formDone(notice, row.key)"
              @cancel="openForm = null"
            />
            <SubscriptionForm
              v-else
              v-model:saving="formSaving"
              :login="row.login"
              @done="(notice) => formDone(notice, row.key)"
              @cancel="openForm = null"
            />
          </div>
        </article>
      </div>
      <details v-if="logins.length" class="model-note">
        <summary>How subscriptions apply run limits</summary>
        <p>
          Token limits are checked when the agent reports usage. Codex uses time and tool limits
          rather than the maximum model-call setting.
        </p>
      </details>
    </section>
  </div>
</template>

<style scoped>
.model-start {
  padding: 20px;
  margin-bottom: 16px;
}
.model-start-options {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 12px;
  margin-top: 16px;
}
.model-start-options button {
  display: grid;
  gap: 8px;
  justify-items: start;
  align-content: start;
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--ink);
  text-align: left;
  cursor: pointer;
}
.model-start-options button:hover:not(:disabled) {
  border-color: var(--ink);
}
.model-start-options button:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}
.model-start-options strong {
  font-size: var(--text-md);
  font-weight: 600;
}
.model-start-options span {
  color: var(--muted);
  font-size: var(--text-xs);
  line-height: 1.6;
}
.model-start-note,
.model-note {
  margin: 12px 0 0;
  color: var(--muted);
  font-size: var(--text-xs);
  line-height: 1.6;
}
.model-note summary {
  cursor: pointer;
}
/* Settings, not a destructive confirmation, so the border stays neutral. */
.run-limit {
  border-color: var(--border);
}
.run-limit label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.run-limit .p-inputtext {
  width: 6em;
}
.run-limit small {
  flex-basis: 100%;
  color: var(--subtle);
}
.run-limit small[role='alert'] {
  color: var(--danger);
}
.login-model-field {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.login-model .login-model-select,
.login-model .p-inputtext {
  flex: 0 1 12em;
  width: 12em;
  min-width: 0;
}
/* On a phone each label sits above its field, closer to it than to the next one. */
@media (max-width: 640px) {
  .login-model {
    row-gap: 12px;
  }
  .login-model-field {
    display: grid;
    flex: 1 1 100%;
    align-items: stretch;
    gap: 4px;
  }
  .login-model .login-model-select,
  .login-model .p-inputtext {
    width: 100%;
  }
}
</style>
