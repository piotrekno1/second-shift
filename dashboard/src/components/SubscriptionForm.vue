<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import InputText from 'primevue/inputtext'
import FormFooter from './FormFooter.vue'
import AppIcon from './AppIcon.vue'
import DocsLink from './DocsLink.vue'
import { useAgentActions } from '../queries/agents'
import type { AgentConnection, Notice } from '../types'
import { SUBSCRIPTION_NAMES } from '../utils/models'
import { errorMessage } from '../services/api'
import { DocsPage } from '../utils/docs'

/** Save a new Claude Code or Codex login, or reconnect a saved one. */
const props = defineProps<{ login?: AgentConnection }>()
const emit = defineEmits<{ done: [notice: Notice]; cancel: [] }>()

const agents = useAgentActions()
const backend = ref<AgentConnection['backend']>(props.login?.backend ?? 'claude_code')
const name = ref(props.login?.display_name ?? '')
const auth = ref('')
// The page keeps this form open until its save ends.
const saving = defineModel<boolean>('saving', { default: false })
onBeforeUnmount(() => {
  saving.value = false
})
const error = ref('')

function chooseBackend(id: AgentConnection['backend']): void {
  backend.value = id
  auth.value = ''
}

async function connect(): Promise<void> {
  saving.value = true
  error.value = ''
  const credential = auth.value
  auth.value = ''
  try {
    const saved = await agents.connect(
      { backend: backend.value, display_name: name.value, auth: credential },
      props.login?.id,
    )
    const verb = props.login ? 'Reconnected' : 'Connected'
    let notice: Notice
    try {
      const check = (await agents.check(saved.id)).last_check
      notice = check?.ok
        ? { ok: true, text: `${verb}. ${check.message}` }
        : { ok: false, text: `${verb}, but the check failed: ${check?.message ?? 'no answer.'}` }
    } catch (err) {
      notice = { ok: true, text: `${verb}. ${errorMessage(err, 'The check could not run.')}` }
    }
    emit('done', notice)
  } catch (err) {
    error.value = errorMessage(err, 'Unable to save the login.')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <form class="need-setup-fields" @submit.prevent="connect">
    <div class="need-setup-copy">
      <h3>{{ login ? 'Reconnect' : 'Connect' }} {{ SUBSCRIPTION_NAMES[backend] }}</h3>
      <p v-if="backend === 'claude_code'">
        Run <code>claude setup-token</code> and paste the subscription token below.
      </p>
      <p v-else>
        Run <code>codex login</code> with file storage, then paste the contents of
        <code>~/.codex/auth.json</code>.
      </p>
    </div>
    <div
      v-if="!login"
      class="need-setup-type need-setup-wide"
      role="radiogroup"
      aria-label="Subscription"
    >
      <button
        v-for="(label, id) in SUBSCRIPTION_NAMES"
        :key="id"
        type="button"
        role="radio"
        :aria-checked="backend === id"
        :class="{ active: backend === id }"
        :disabled="saving"
        @click="chooseBackend(id)"
      >
        {{ label }}
      </button>
    </div>
    <p class="need-notice warning inline need-setup-wide">
      <AppIcon name="alert-outline" />
      <span
        >Use a personal plan only in a workspace you use alone. Running your team’s jobs on it can
        break your provider’s terms, and the provider may restrict your account.
        <DocsLink :page="DocsPage.AgentSubscriptions" section="plan-terms"
          >Plan terms</DocsLink
        ></span
      >
    </p>
    <label>
      <span>Name</span>
      <InputText
        v-model="name"
        name="agent-name"
        autocomplete="off"
        maxlength="200"
        :disabled="saving"
        :placeholder="backend === 'codex' ? 'My Codex subscription' : 'My Claude subscription'"
      />
    </label>
    <label>
      <span>{{ backend === 'codex' ? 'Login credentials' : 'Subscription token' }}</span>
      <InputText
        v-model="auth"
        type="password"
        name="agent-credential"
        autocomplete="new-password"
        required
        :maxlength="32000"
        :disabled="saving"
        data-1p-ignore
        data-lpignore="true"
        data-bwignore
        spellcheck="false"
        :placeholder="
          backend === 'codex' ? 'Paste auth.json contents' : 'Paste your subscription token'
        "
      />
    </label>
    <FormFooter
      :submit-label="login ? 'Reconnect and check' : 'Connect and check'"
      icon="check"
      :error="error"
      :saving="saving"
      :disabled="!auth.trim()"
      @cancel="emit('cancel')"
      ><AppIcon name="lock-outline" /> Credentials are encrypted and never shown again. Saving sends
      one short test message, which uses a little of your plan.</FormFooter
    >
  </form>
</template>
