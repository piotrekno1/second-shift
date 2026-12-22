<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import PageNotice from './PageNotice.vue'
import PanelHeader from './PanelHeader.vue'
import AppIcon from './AppIcon.vue'
import DocsLink from './DocsLink.vue'
import { computed, onMounted, ref } from 'vue'
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import StatusPill from './StatusPill.vue'
import { fetchJobTriggers, rotateTriggerSecret, setTriggerRunsPerHour } from '../queries/triggers'
import type { JobTrigger, TriggerChange } from '../types'
import { DocsPage } from '../utils/docs'
import { formatDate, formatRelative } from '../utils/format'
import {
  authorizationHeader,
  eventOutcome,
  needsSecret,
  parseRunsPerHour,
  receivesRequests,
  TRIGGER_DISPLAY,
  triggerRules,
  triggerState,
} from '../utils/triggers'
import { errorMessage } from '../services/api'

const props = defineProps<{ jobId: number; canManage: boolean }>()

const triggers = ref<JobTrigger[]>([])
const triggerRows = computed(() =>
  triggers.value.map((trigger) => ({
    trigger,
    display: TRIGGER_DISPLAY[trigger.kind],
    rules: triggerRules(trigger),
  })),
)
const loaded = ref(false)
const busy = ref<string | null>(null)
const error = ref<string | null>(null)
// The secret is shown once, right after it is created or rotated.
const secret = ref<string | null>(null)
const copied = ref<string | null>(null)
// Rotating asks once more in place, because it breaks the sender until updated.
const confirmingRotate = ref(false)
// The runs-per-hour field, by trigger kind. Empty means the server default.
const capDrafts = ref<Record<string, string>>({})

async function load(): Promise<void> {
  try {
    triggers.value = await fetchJobTriggers(props.jobId)
    loaded.value = true
  } catch (failure) {
    error.value = errorMessage(failure)
  }
}

function replace(trigger: JobTrigger): void {
  triggers.value = triggers.value.map((item) => (item.kind === trigger.kind ? trigger : item))
  capDrafts.value[trigger.kind] =
    trigger.custom_runs_per_hour === null ? '' : String(trigger.custom_runs_per_hour)
}

function apply(change: TriggerChange): void {
  replace(change.trigger)
  if (change.secret) secret.value = change.secret
}

function capDraft(trigger: JobTrigger): string {
  return (
    capDrafts.value[trigger.kind] ??
    (trigger.custom_runs_per_hour === null ? '' : String(trigger.custom_runs_per_hour))
  )
}

function capParsed(trigger: JobTrigger): { value: number | null; problem: string } {
  return parseRunsPerHour(capDraft(trigger), trigger.max_runs_per_hour)
}

function capDirty(trigger: JobTrigger): boolean {
  const parsed = capParsed(trigger)
  return !parsed.problem && parsed.value !== trigger.custom_runs_per_hour
}

function capSource(trigger: JobTrigger): string {
  if (capDirty(trigger)) {
    const next = capParsed(trigger).value
    return next === null
      ? `Will use the server default: ${trigger.default_runs_per_hour}.`
      : `Will be ${next} after saving.`
  }
  if (trigger.custom_runs_per_hour === null)
    return `Uses the server default: ${trigger.default_runs_per_hour}.`
  return `Set here. Without it: ${trigger.default_runs_per_hour}.`
}

async function saveCap(trigger: JobTrigger): Promise<void> {
  if (!capDirty(trigger)) return
  busy.value = 'cap'
  error.value = null
  try {
    replace(await setTriggerRunsPerHour(props.jobId, trigger.kind, capParsed(trigger).value))
  } catch (failure) {
    error.value = errorMessage(failure)
  } finally {
    busy.value = null
  }
}

async function rotate(trigger: JobTrigger): Promise<void> {
  busy.value = 'rotate'
  error.value = null
  try {
    apply(await rotateTriggerSecret(props.jobId, trigger.kind))
  } catch (failure) {
    error.value = errorMessage(failure)
  } finally {
    busy.value = null
    confirmingRotate.value = false
  }
}

async function copy(label: string, value: string): Promise<void> {
  await navigator.clipboard.writeText(value)
  copied.value = label
}

onMounted(load)
defineExpose({ load })
</script>

<template>
  <section v-if="loaded && triggers.length" id="triggers" class="panel job-triggers-panel">
    <div v-for="{ trigger, display, rules } in triggerRows" :key="trigger.kind" class="job-trigger">
      <PanelHeader :title="display.title">
        <template #description>
          <p>
            {{ triggerState(trigger) }}
            <DocsLink
              v-if="trigger.declared && trigger.problem"
              :page="DocsPage.GitHubAccess"
              section="receive-pull-request-events"
              >How to fix it</DocsLink
            >
          </p>
        </template>
        <div v-if="canManage" class="job-trigger-actions">
          <template v-if="display.usesJobSecret && trigger.declared">
            <span v-if="confirmingRotate" class="invite-confirm">
              <Button
                label="Keep"
                severity="secondary"
                text
                size="small"
                :disabled="busy === 'rotate'"
                @click="confirmingRotate = false"
              />
              <Button
                label="Rotate secret"
                severity="danger"
                size="small"
                :loading="busy === 'rotate'"
                @click="rotate(trigger)"
              />
            </span>
            <Button
              v-else-if="needsSecret(trigger)"
              label="Create secret"
              size="small"
              :loading="busy === 'rotate'"
              @click="rotate(trigger)"
            />
            <Button
              v-else
              label="Rotate secret"
              severity="secondary"
              text
              size="small"
              @click="confirmingRotate = true"
            />
          </template>
        </div>
      </PanelHeader>

      <div v-if="trigger.url" class="job-trigger-url">
        <span>URL</span>
        <code>{{ trigger.url }}</code>
        <Button
          :label="copied === 'url' ? 'Copied' : 'Copy'"
          severity="secondary"
          text
          size="small"
          @click="copy('url', trigger.url ?? '')"
        >
          <template #icon><AppIcon :name="copied === 'url' ? 'check' : 'content-copy'" /></template>
        </Button>
      </div>
      <p v-if="trigger.secret_rotated_at && !secret" class="job-trigger-note">
        Secret created
        <span :title="formatDate(trigger.secret_rotated_at)">{{
          formatRelative(trigger.secret_rotated_at)
        }}</span>. Rotate it if it was lost.
      </p>

      <div v-if="display.usesJobSecret && secret" class="invite-link" role="status">
        <span>
          Copy the secret now. It is not shown again. Send it in the Authorization header, or use it
          to sign requests with HMAC-SHA256.
        </span>
        <code>{{ authorizationHeader(secret) }}</code>
        <Button
          :label="copied === 'secret' ? 'Copied' : 'Copy secret'"
          severity="secondary"
          size="small"
          @click="copy('secret', secret ?? '')"
        >
          <template #icon
            ><AppIcon :name="copied === 'secret' ? 'check' : 'content-copy'"
          /></template>
        </Button>
      </div>

      <div class="job-trigger-rules">
        <h3>Which requests start a run</h3>
        <p v-if="display.requestRule">{{ display.requestRule }}</p>
        <ul v-else-if="rules.length">
          <li v-for="rule in rules" :key="rule">{{ rule }}</li>
        </ul>
        <p v-else>
          Every request with the secret can start a run. Add a <code>webhook</code> block to the job
          to ignore some requests or repeats.
        </p>
        <form
          v-if="receivesRequests(trigger)"
          class="job-trigger-cap"
          @submit.prevent="saveCap(trigger)"
        >
          <label :for="`runs-per-hour-${trigger.kind}`">Runs per hour</label>
          <div v-if="canManage" class="job-trigger-cap-input">
            <InputText
              :id="`runs-per-hour-${trigger.kind}`"
              :model-value="capDraft(trigger)"
              inputmode="numeric"
              autocomplete="off"
              :placeholder="`Default, ${trigger.default_runs_per_hour}`"
              :invalid="Boolean(capParsed(trigger).problem)"
              @update:model-value="(value) => (capDrafts[trigger.kind] = value ?? '')"
            />
            <Button
              v-if="capDirty(trigger)"
              type="submit"
              label="Save"
              size="small"
              :loading="busy === 'cap'"
            />
          </div>
          <strong v-else :id="`runs-per-hour-${trigger.kind}`">{{ trigger.runs_per_hour }}</strong>
          <small v-if="capParsed(trigger).problem" class="field-error">{{
            capParsed(trigger).problem
          }}</small>
          <small v-else
            >{{ capSource(trigger) }} Maximum {{ trigger.max_runs_per_hour }}. Requests over the
            limit are refused.</small
          >
        </form>
      </div>

      <div v-if="trigger.events.length" class="job-trigger-events">
        <h3>Recent requests</h3>
        <ul>
          <li v-for="event in trigger.events" :key="event.id">
            <StatusPill :status="eventOutcome(event).status" :label="eventOutcome(event).label" />
            <span class="job-trigger-reason">
              <RouterLink
                v-if="event.run_id"
                :to="workspacePath(`/runs/${event.run_id}`)"
                class="detail-link"
                >Run #{{ event.run_id }}</RouterLink
              >
              <template v-else>{{ event.reason }}</template>
              <span v-if="event.count > 1" class="job-trigger-count">×{{ event.count }}</span>
            </span>
            <small :title="formatDate(event.received_at)">{{
              formatRelative(event.received_at)
            }}</small>
          </li>
        </ul>
      </div>
      <p v-else-if="receivesRequests(trigger)" class="job-trigger-note">No requests yet.</p>
    </div>
    <PageNotice v-if="error" tone="error">{{ error }}</PageNotice>
  </section>
</template>
