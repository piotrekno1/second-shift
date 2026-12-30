<script setup lang="ts">
import InlineNotice from './InlineNotice.vue'
import { useQueryCache } from '@pinia/colada'
import { connectionsChanged } from '../queries/changes'
import FormFooter from './FormFooter.vue'
import DocsLink from './DocsLink.vue'
import { DocsPage } from '../utils/docs'
import { needsReconnect, providerLabel } from '../utils/format'
import AppIcon from './AppIcon.vue'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import ModelPicker from './ModelPicker.vue'
import {
  createModelProvider,
  discoverModels,
  testConnection,
  updateModelProvider,
} from '../queries/connections'
import type { Connection, Effort, ModelProvider, Notice } from '../types'
import { AGENT_NAMES, EFFORTS, keyAgents, VENDOR_AGENTS } from '../utils/models'
import { errorMessage } from '../services/api'

const props = defineProps<{
  connection?: Connection
  /** A runner here can run Claude Code and Codex. */
  agentsEnabled: boolean
}>()
const emit = defineEmits<{ done: [notice: Notice, binding: string]; cancel: [] }>()

const providerOptions: { id: ModelProvider; help: string }[] = [
  { id: 'anthropic', help: 'Claude models through the Anthropic API.' },
  { id: 'openai', help: 'Models through the OpenAI API.' },
  { id: 'openrouter', help: 'Models from many providers through OpenRouter. No base URL needed.' },
  {
    id: 'openai_compatible',
    help: 'Ollama, vLLM or a company gateway that speaks the OpenAI API.',
  },
]

const cache = useQueryCache()
const editing = computed(() => Boolean(props.connection))
const reconnecting = computed(() => needsReconnect(props.connection))
const provider = ref<ModelProvider>(
  (props.connection?.provider as ModelProvider | undefined) ?? 'anthropic',
)
const displayName = ref(props.connection?.display_name ?? '')
const apiKey = ref('')
const baseUrl = ref('')
const agent = ref<Connection['agent']>(props.connection?.agent ?? 'pydantic')
const agentOptions = computed(() => keyAgents(provider.value))
const agentHelp = computed(
  () => agentOptions.value.find((option) => option.id === agent.value)?.help ?? '',
)
const allowedModels = ref<string[]>([...(props.connection?.allowed_models ?? [])])
const defaultModel = ref(props.connection?.default_model ?? '')
const effort = ref<Effort>(props.connection?.effort ?? '')
// The page keeps this form open until its save ends.
const saving = defineModel<boolean>('saving', { default: false })
onBeforeUnmount(() => {
  saving.value = false
})
const error = ref<string | null>(null)

const compatible = computed(() => provider.value === 'openai_compatible')
// These reach models of every kind, and a server can drop a field it doesn't know.
const effortUncertain = computed(() => compatible.value || provider.value === 'openrouter')
const keyRequired = computed(() => (!editing.value && !compatible.value) || reconnecting.value)
const modelList = computed(() => allowedModels.value)
const availableModels = ref<string[]>(props.connection?.available_models ?? [])
const modelSuggestions = computed(() =>
  [
    ...new Set([
      ...availableModels.value,
      ...allowedModels.value,
      ...(defaultModel.value ? [defaultModel.value] : []),
    ]),
  ].sort(),
)
const loadingModels = ref(false)
const modelError = ref<string | null>(null)
const discoveryReady = computed(
  () =>
    (!keyRequired.value || Boolean(apiKey.value.trim())) &&
    (!compatible.value || editing.value || Boolean(baseUrl.value.trim())),
)
let discoveryVersion = 0
watch(
  [provider, apiKey, baseUrl, discoveryReady],
  (_values, previous, onCleanup) => {
    discoveryVersion++
    if (previous) availableModels.value = []
    modelError.value = null
    loadingModels.value = false
    if (!discoveryReady.value || saving.value) return
    const timer = setTimeout(() => {
      void loadModels()
    }, 400)
    onCleanup(() => clearTimeout(timer))
  },
  { immediate: true },
)
onBeforeUnmount(() => {
  discoveryVersion++
})
// A save error is about the values tried. Editing them makes it out of date.
watch([provider, apiKey, baseUrl], () => {
  error.value = null
})
watch(provider, () => {
  allowedModels.value = []
  defaultModel.value = ''
  effort.value = ''
  agent.value = 'pydantic'
})
async function loadModels(): Promise<void> {
  const version = ++discoveryVersion
  loadingModels.value = true
  modelError.value = null
  try {
    const models = await discoverModels(
      {
        provider: provider.value,
        api_key: apiKey.value.trim() || undefined,
        base_url: baseUrl.value.trim() || undefined,
      },
      props.connection?.id,
    )
    if (version === discoveryVersion) availableModels.value = models
  } catch (failure) {
    if (version === discoveryVersion)
      modelError.value = errorMessage(failure, 'Unable to load models')
  } finally {
    if (version === discoveryVersion) loadingModels.value = false
  }
}
const defaultOutsideAllowed = computed(() =>
  Boolean(
    (defaultModel.value ?? '').trim() &&
    modelList.value.length &&
    !modelList.value.includes((defaultModel.value ?? '').trim()),
  ),
)
const canSubmit = computed(
  () =>
    (!keyRequired.value || apiKey.value.trim() !== '') &&
    (!compatible.value || editing.value || baseUrl.value.trim() !== '') &&
    !defaultOutsideAllowed.value &&
    allowedModels.value.length <= 100,
)

async function submit(): Promise<void> {
  if (!canSubmit.value) return
  saving.value = true
  error.value = null
  let notice: Notice | null = null
  try {
    const fields = {
      display_name: displayName.value.trim(),
      allowed_models: modelList.value,
      default_model: (defaultModel.value ?? '').trim(),
      effort: effort.value,
      agent: agent.value,
    }
    const saved = props.connection
      ? await updateModelProvider(props.connection.id, {
          ...fields,
          api_key: apiKey.value.trim() || undefined,
          base_url: compatible.value && baseUrl.value.trim() ? baseUrl.value.trim() : undefined,
        })
      : await createModelProvider({
          ...fields,
          provider: provider.value,
          api_key: apiKey.value.trim(),
          base_url: baseUrl.value.trim(),
        })
    apiKey.value = ''
    const result = await testConnection(saved.id)
    const verb = editing.value ? (reconnecting.value ? 'Reconnected' : 'Saved') : 'Connected'
    notice = {
      ok: result.ok,
      text: result.ok
        ? result.message.replace(/^Connected/, verb)
        : `${verb}, but the check failed: ${result.message}`,
    }
  } catch (submitError) {
    error.value = errorMessage(submitError, 'Unable to save the model provider')
    // A step after the save may have failed, so show what did change.
    await connectionsChanged(cache)
  } finally {
    saving.value = false
  }
  // The parent refetches. A refetch here could remove this form's row before it says so.
  if (notice) emit('done', notice, '')
}
</script>

<template>
  <form class="need-setup-fields" @submit.prevent="submit">
    <div class="need-setup-copy">
      <h3>
        {{
          editing
            ? reconnecting
              ? 'Reconnect model provider'
              : 'Edit model provider'
            : 'Connect a model provider'
        }}
      </h3>
    </div>

    <div
      v-if="!editing"
      class="need-setup-type need-setup-wide"
      role="radiogroup"
      aria-label="Provider"
    >
      <button
        v-for="option in providerOptions"
        :key="option.id"
        type="button"
        role="radio"
        :aria-checked="provider === option.id"
        :class="{ active: provider === option.id }"
        :title="option.help"
        :disabled="saving"
        @click="provider = option.id"
      >
        {{ providerLabel(option.id) }}
      </button>
    </div>

    <div v-if="agentOptions.length" class="model-field need-setup-wide">
      <span id="provider-agent">Agent</span>
      <div class="need-setup-type" role="radiogroup" aria-labelledby="provider-agent">
        <button
          v-for="option in agentOptions"
          :key="option.id"
          type="button"
          role="radio"
          :aria-checked="agent === option.id"
          :class="{ active: agent === option.id }"
          :disabled="option.id !== 'pydantic' && !agentsEnabled && agent !== option.id"
          @click="agent = option.id"
        >
          {{ option.label }}
        </button>
      </div>
      <small>{{ agentHelp }}</small>
      <small v-if="!agentsEnabled"
        >{{ VENDOR_AGENTS[provider]?.label }} is not set up on this server.</small
      >
    </div>

    <label>
      <span>Name</span>
      <InputText
        v-model="displayName"
        name="provider-name"
        autocomplete="off"
        maxlength="200"
        :placeholder="providerLabel(provider)"
      />
    </label>
    <label>
      <span>API key</span>
      <InputText
        v-model="apiKey"
        type="password"
        name="provider-api-key"
        :required="keyRequired"
        autocomplete="new-password"
        data-1p-ignore
        data-lpignore="true"
        data-bwignore
        spellcheck="false"
        :placeholder="
          editing && !reconnecting
            ? 'Leave blank to keep the current key'
            : compatible
              ? 'Optional for local servers'
              : 'Paste the API key'
        "
      />
    </label>
    <label v-if="compatible" class="need-setup-wide">
      <span>Base URL</span>
      <InputText
        v-model="baseUrl"
        type="url"
        :required="!editing"
        autocomplete="off"
        spellcheck="false"
        :placeholder="
          editing ? `Leave blank to keep ${connection?.target}` : 'http://localhost:11434/v1'
        "
      />
      <small>Include <code>/v1</code>. Production requires a public HTTPS address.</small>
    </label>
    <div v-if="modelError" class="need-setup-wide model-discovery">
      <InlineNotice class="model-discovery-error">{{ modelError }}</InlineNotice>
      <Button
        type="button"
        label="Retry loading models"
        severity="secondary"
        size="small"
        :disabled="!discoveryReady"
        @click="loadModels"
      >
        <template #icon><AppIcon name="refresh" /></template>
      </Button>
    </div>
    <div class="model-field">
      <label for="allowed-models">Allowed models</label>
      <ModelPicker
        v-model="allowedModels"
        input-id="allowed-models"
        :options="modelSuggestions"
        multiple
        placeholder="Search and select models"
        :loading="loadingModels"
      />
      <small
        v-if="!allowedModels.length || allowedModels.length > 100 || agent !== 'pydantic'"
        :class="{ 'field-error': allowedModels.length > 100 }"
        >{{
          allowedModels.length > 100
            ? 'Choose up to 100 models.'
            : agent === 'pydantic'
              ? 'Leave empty to allow any model.'
              : `Not enforced for ${AGENT_NAMES[agent]}.`
        }}</small
      >
    </div>
    <div class="model-field">
      <label for="default-model">Default model</label>
      <ModelPicker
        v-model="defaultModel"
        input-id="default-model"
        :options="modelList.length ? modelList : modelSuggestions"
        placeholder="Search and select a model"
        :loading="loadingModels"
      />
      <small v-if="defaultOutsideAllowed" class="field-error"
        >Must be one of the allowed models.</small
      >
      <small v-else-if="!defaultModel">Used when a job doesn’t choose a model.</small>
    </div>

    <div class="model-field">
      <label for="model-effort">Effort</label>
      <Select
        v-model="effort"
        input-id="model-effort"
        :options="EFFORTS"
        option-label="label"
        option-value="value"
      />
      <small
        >Higher effort takes longer and uses more tokens.{{
          effortUncertain ? ' Some models ignore it.' : ''
        }}</small
      >
    </div>

    <!-- Discovery often refuses the same values first. Say it once, next to the field. -->
    <FormFooter
      :submit-label="editing ? 'Save and check' : 'Connect and check'"
      icon="check"
      :error="error === modelError ? null : error"
      :saving="saving"
      :disabled="!canSubmit"
      @cancel="emit('cancel')"
      ><AppIcon name="lock-outline" /> The key is encrypted at rest and never shown again.
      <DocsLink :page="DocsPage.SecurityModel" section="where-secrets-live"
        >Where secrets live</DocsLink
      ></FormFooter
    >
  </form>
</template>

<style scoped>
.model-field {
  display: grid;
  min-width: 0;
  align-content: start;
  gap: 8px;
}
#provider-agent {
  color: var(--muted);
  font-size: var(--text-xs);
  font-weight: 600;
}
.model-field small {
  color: var(--muted);
  font-size: var(--text-xs);
  line-height: 1.5;
}
.model-field small.field-error {
  color: var(--danger);
}
.model-discovery {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  padding: 16px 0;
  border-top: 1px solid var(--border);
}
.model-discovery-error {
  flex-basis: 100%;
}
</style>
