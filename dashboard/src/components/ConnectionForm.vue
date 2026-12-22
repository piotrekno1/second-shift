<script setup lang="ts">
import { useQueryCache } from '@pinia/colada'
import { connectionsChanged } from '../queries/changes'
import DocsLink from './DocsLink.vue'
import AppIcon from './AppIcon.vue'
import { computed, ref, watch } from 'vue'
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import APIConnectionForm from './APIConnectionForm.vue'
import ApprovalSetting from './ApprovalSetting.vue'
import MCPConnectionForm from './MCPConnectionForm.vue'
import {
  createWebhook,
  fetchWebhookSample,
  reviewNeed,
  testConnection,
  updateWebhook,
} from '../queries/connections'
import { useAppStore } from '../stores/app'
import type { Connection, Notice, WebhookSample } from '../types'
import { DocsPage } from '../utils/docs'
import {
  countLabel,
  finishedBinding,
  needsReconnect,
  titleFromSlug,
  typingBinding,
} from '../utils/format'
import { errorMessage } from '../services/api'

type ConnectionType = 'webhook' | 'mcp' | 'api'

const props = defineProps<{
  /** Fixed binding when opened from a need. */
  binding?: string
  /** The MCP preset a new connection starts on, such as sentry. */
  preset?: string
  /** Edit or reconnect an existing connection. Model providers are edited on Models. */
  connection?: Connection
}>()
const emit = defineEmits<{
  /** `created` is true for a new connection, whose tools can be chosen next. */
  done: [notice: Notice, binding: string, created: boolean]
  cancel: []
}>()

const app = useAppStore()
const cache = useQueryCache()
// Editing keeps the connection's type. A new one starts on MCP from the
// header, or on what the binding's jobs request.
const type = ref<ConnectionType>(
  props.connection
    ? props.connection.kind === 'mcp' || props.connection.kind === 'api'
      ? props.connection.kind
      : 'webhook'
    : props.binding
      ? 'webhook'
      : 'mcp',
)
const bindingKey = ref(props.connection?.binding_key ?? props.binding ?? '')
const displayName = ref(props.connection?.display_name ?? titleFromSlug(bindingKey.value))
const url = ref('')
const approve = ref(true)
const requireApproval = ref(props.connection?.require_approval ?? false)
const saving = ref(false)
const error = ref<string | null>(null)

const sample = ref<WebhookSample | null>(null)
const sampleError = ref<string | null>(null)
const sampleJson = computed(() =>
  sample.value ? JSON.stringify(sample.value.payload, null, 2) : '',
)

// Loaded the first time someone opens the sample, not with every form.
async function loadSample(event: Event): Promise<void> {
  if (!(event.target as HTMLDetailsElement).open || sample.value) return
  sampleError.value = null
  try {
    sample.value = await fetchWebhookSample()
  } catch (loadError) {
    sampleError.value = errorMessage(loadError, 'Unable to load the sample')
  }
}

const editing = computed(() => Boolean(props.connection))
const typeOptions = computed(
  () =>
    [
      ['mcp', 'MCP server', 'server-network'],
      ['api', 'HTTP API', 'api'],
      ['webhook', 'Webhook', 'webhook'],
    ] as [ConnectionType, string, string][],
)
const reconnecting = computed(() => needsReconnect(props.connection))
const bindingFixed = computed(() => editing.value || Boolean(props.binding))
const bindingValid = computed(() => /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(bindingKey.value))
const taken = computed(
  () =>
    Boolean(bindingKey.value) &&
    !editing.value &&
    app.connections.some((item) => item.binding_key === bindingKey.value),
)
const need = computed(() => app.needs.find((item) => item.binding === bindingKey.value))
const kindMismatch = computed(() => Boolean(need.value && need.value.kind !== kindFor(type.value)))
const pendingJobs = computed(
  () =>
    need.value?.jobs.filter(
      (job) => job.grant_status === 'pending' || job.grant_status === 'unconfigured',
    ) ?? [],
)
const suggestions = computed(() =>
  app.needs.filter((item) => item.status === 'missing').map((item) => item.binding),
)
const urlRequired = computed(() => !editing.value || reconnecting.value)
const canSubmit = computed(
  () =>
    bindingValid.value &&
    !taken.value &&
    !kindMismatch.value &&
    (!urlRequired.value || url.value.trim() !== ''),
)

function kindFor(value: ConnectionType): string {
  return value === 'webhook' ? 'notification' : value
}

// Binding names are lowercase slugs, like the repository configuration.
watch(bindingKey, (value) => {
  const shaped = typingBinding(value)
  if (shaped !== value) bindingKey.value = shaped
})
// Follow the binding with a readable default name until the user types their own.
watch(bindingKey, (next, previous) => {
  if (
    !editing.value &&
    (displayName.value === '' || displayName.value === titleFromSlug(previous))
  ) {
    displayName.value = titleFromSlug(next)
  }
})
if (need.value && need.value.kind !== 'notification') type.value = need.value.kind

async function submit(): Promise<void> {
  bindingKey.value = finishedBinding(bindingKey.value)
  if (!canSubmit.value) return
  saving.value = true
  error.value = null
  let outcome: { notice: Notice; binding: string } | null = null
  try {
    const saved = props.connection
      ? await updateWebhook(props.connection.id, {
          display_name: displayName.value.trim(),
          url: url.value.trim() || undefined,
          require_approval: requireApproval.value,
        })
      : await createWebhook({
          binding_key: bindingKey.value,
          display_name: displayName.value.trim(),
          url: url.value.trim(),
          require_approval: requireApproval.value,
        })
    // Without approval, the server has already granted the waiting jobs.
    const approved =
      !editing.value &&
      (approve.value || !requireApproval.value) &&
      need.value &&
      pendingJobs.value.length > 0
    if (approved && requireApproval.value && need.value)
      await reviewNeed(need.value, saved.id, 'approved')
    const result = url.value.trim() ? await testConnection(saved.id) : null
    const parts = [editing.value ? (reconnecting.value ? 'Reconnected' : 'Saved') : 'Connected']
    if (result?.ok) parts.push('a test message was delivered')
    if (approved) parts.push(`approved for ${countLabel(pendingJobs.value.length, 'job')}`)
    outcome = {
      notice: {
        ok: !result || result.ok,
        text:
          result && !result.ok
            ? `${parts[0]}, but the test message failed: ${result.message}`
            : `${parts.join(', ')}.`,
      },
      binding: saved.binding_key,
    }
  } catch (submitError) {
    error.value = errorMessage(submitError, 'Unable to save the connection')
    // A step after the save may have failed, so show what did change.
    await connectionsChanged(cache)
  } finally {
    saving.value = false
  }
  // The parent refetches. A refetch here could remove this form's row before it says so.
  if (outcome) emit('done', outcome.notice, outcome.binding, !editing.value)
}
</script>

<template>
  <div class="need-setup">
    <div
      v-if="!editing && !binding"
      class="need-setup-type"
      role="radiogroup"
      aria-label="Connection type"
    >
      <button
        v-for="option in typeOptions"
        :key="option[0]"
        type="button"
        role="radio"
        :aria-checked="type === option[0]"
        :class="{ active: type === option[0] }"
        @click="type = option[0]"
      >
        <AppIcon :name="option[2]" /> {{ option[1] }}
      </button>
    </div>

    <APIConnectionForm
      v-if="type === 'api'"
      :binding="binding"
      :connection="connection"
      @done="(notice, binding, created) => emit('done', notice, binding, created)"
      @cancel="emit('cancel')"
    />
    <MCPConnectionForm
      v-else-if="type === 'mcp'"
      :binding="binding"
      :preset="preset"
      :connection="connection"
      @done="(notice, binding, created) => emit('done', notice, binding, created)"
      @cancel="emit('cancel')"
    />
    <form v-else class="need-setup-fields" @submit.prevent="submit">
      <div class="need-setup-copy">
        <h3>
          {{
            editing
              ? reconnecting
                ? 'Reconnect webhook'
                : 'Edit webhook'
              : 'Send run reports to a webhook'
          }}
        </h3>
        <p>
          After every run, SecondShift POSTs a JSON report with a <code>text</code> summary. Slack
          and Mattermost incoming webhooks work as they are. For Discord, add <code>/slack</code> to
          the end of the webhook URL.
        </p>
      </div>

      <label>
        <span>Binding</span>
        <InputText
          v-model="bindingKey"
          :disabled="bindingFixed"
          list="binding-suggestions"
          placeholder="engineering-alerts"
          autocomplete="off"
          spellcheck="false"
          @blur="bindingKey = finishedBinding(bindingKey)"
        />
        <datalist id="binding-suggestions">
          <option v-for="item in suggestions" :key="item" :value="item" />
        </datalist>
        <small v-if="bindingKey && !bindingValid && !bindingKey.endsWith('-')" class="field-error"
          >Lowercase letters, numbers and single dashes.</small
        >
        <small v-else-if="taken" class="field-error">This binding already has a connection.</small>
        <small v-else-if="kindMismatch && need" class="field-error"
          >Jobs request {{ need.binding }} as
          {{ need.kind === 'notification' ? 'a notification' : need.kind.toUpperCase() }}.</small
        >
        <small v-else-if="need && !editing"
          >Used by {{ need.jobs.map((job) => job.job_name).join(', ') }}.</small
        >
        <small v-else-if="!editing"
          >The name jobs use to ask for this connection, as
          <code>binding: {{ bindingKey || 'engineering-alerts' }}</code> in
          <code>.secondshift.yaml</code>.</small
        >
      </label>
      <label>
        <span>Display name</span>
        <InputText v-model="displayName" maxlength="200" />
      </label>

      <label class="need-setup-wide">
        <span>Webhook URL</span>
        <InputText
          v-model="url"
          type="url"
          :required="urlRequired"
          autocomplete="off"
          spellcheck="false"
          :placeholder="
            editing && !reconnecting
              ? `Leave blank to keep the current URL (${connection?.target})`
              : 'https://hooks.slack.com/services/…'
          "
        />
      </label>
      <details class="webhook-sample need-setup-wide" @toggle="loadSample">
        <summary><AppIcon name="chevron-right" /> What gets sent</summary>
        <div class="webhook-sample-body">
          <ul>
            <li>Sent once per finished run, including failed and canceled runs.</li>
            <li>
              The <code>summary</code> is the start of the report, up to
              {{ (sample?.summary_max_chars ?? 4000).toLocaleString('en') }} characters. The full
              report stays in SecondShift.
            </li>
            <li>
              It names the repository, job and commit, and links to the run. Opening the link needs
              a sign-in.
            </li>
            <li>No secrets, connection details, tool calls or file contents are sent.</li>
          </ul>
          <p v-if="sampleError" class="field-error">{{ sampleError }}</p>
          <pre v-else-if="sample" class="run-output" aria-label="Sample webhook payload">{{
            sampleJson
          }}</pre>
          <p v-else class="webhook-sample-loading">
            <AppIcon name="loading" spin /> Loading a sample
          </p>
          <DocsLink :page="DocsPage.RepositoryConfiguration" section="webhook-payload"
            >Payload format in the docs</DocsLink
          >
        </div>
      </details>
      <ApprovalSetting v-model="requireApproval" />
      <label v-if="!editing && requireApproval && pendingJobs.length" class="need-setup-check">
        <input v-model="approve" type="checkbox" />
        <span
          >Also approve it for {{ countLabel(pendingJobs.length, 'job') }}:
          {{ pendingJobs.map((job) => job.job_name).join(', ') }}</span
        >
      </label>
      <p v-if="error" class="need-notice need-setup-wide">{{ error }}</p>
      <div class="need-setup-footer">
        <small
          ><AppIcon name="lock-outline" /> The URL is encrypted at rest and never shown again. Only
          its host is displayed.
          <DocsLink :page="DocsPage.SecurityModel" section="where-secrets-live"
            >Where secrets live</DocsLink
          ></small
        >
        <div class="need-actions">
          <Button label="Cancel" severity="secondary" text size="small" @click="emit('cancel')" />
          <Button
            class="main-action"
            type="submit"
            :label="
              url.trim() ? (editing ? 'Save and send test' : 'Connect and send test') : 'Save'
            "
            :loading="saving"
            :disabled="!canSubmit"
          >
            <template #icon><AppIcon name="send-outline" /></template>
          </Button>
        </div>
      </div>
    </form>
  </div>
</template>
