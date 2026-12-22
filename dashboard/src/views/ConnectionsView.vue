<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import PageNotice from '../components/PageNotice.vue'
import PanelHeader from '../components/PanelHeader.vue'
import ListRow from '../components/ListRow.vue'
import EmptyState from '../components/EmptyState.vue'
import { useQueryCache } from '@pinia/colada'
import { connectionsChanged } from '../queries/changes'
import AppIcon from '../components/AppIcon.vue'
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Button from 'primevue/button'
import ConnectionForm from '../components/ConnectionForm.vue'
import ConnectionRow from '../components/ConnectionRow.vue'
import DocsLink from '../components/DocsLink.vue'
import GitHubTokenForm from '../components/GitHubTokenForm.vue'
import GitHubToolsOffer from '../components/GitHubToolsOffer.vue'
import PageHeader from '../components/PageHeader.vue'
import ProviderIcon from '../components/ProviderIcon.vue'
import {
  approveNeed,
  createMCPConnection,
  deleteConnection,
  revokeConnection,
  testConnection,
  updateAttribution,
} from '../queries/connections'
import { useAppStore } from '../stores/app'
import type { CapabilityNeed, Connection, Notice } from '../types'
import {
  editable,
  replaceable,
  type ConnectionAccess,
  type ConnectionConfirm,
  type ConnectionRequest,
} from '../utils/connectionRow'
import { DocsPage } from '../utils/docs'
import { Action } from '../utils/permissions'
import { countLabel, kindLabel, needsReconnect } from '../utils/format'
import { errorMessage } from '../services/api'

/** Which form is open: the header "Add", a need row, or a connection row. */
type OpenForm = { mode: 'add' } | { mode: 'need'; binding: string } | { mode: 'edit'; id: number }

const app = useAppStore()
const cache = useQueryCache()
// Adding, editing and reconnecting all open the same form.
const canEdit = computed(() => app.can(Action.AddConnections) && app.can(Action.EditConnections))
const access = computed<ConnectionAccess>(() => ({
  edit: canEdit.value,
  test: app.can(Action.TestConnections),
  disconnect: app.can(Action.DisconnectConnections),
  remove: app.can(Action.DeleteConnections),
  replaceToken: app.can(Action.AddGitHubRepositories),
  githubApp: Boolean(app.user?.github_app_configured),
}))
const route = useRoute()
const router = useRouter()
const requestedBinding = typeof route.query.binding === 'string' ? route.query.binding : null
// Explore's Connect button opens Add connection on that service's preset, with
// a way back to the skill.
const requestedPreset = typeof route.query.add === 'string' ? route.query.add : ''
const returnSkill = typeof route.query.skill === 'string' ? route.query.skill : ''
const openForm = ref<OpenForm | null>(
  requestedBinding && canEdit.value
    ? { mode: 'need', binding: requestedBinding }
    : requestedPreset && canEdit.value
      ? { mode: 'add' }
      : null,
)
const busy = ref<string | null>(null)
/** The row that asks before a destructive action. One at a time. */
const confirming = ref<{ id: number; action: ConnectionConfirm } | null>(null)
const deletedText = ref('')
const notices = reactive<Record<string, Notice>>({})
// The sign-in callback sends a fixed code back. Only these texts are ever shown.
const SIGN_IN_RESULTS: Record<string, string> = {
  invalid: 'That sign-in is no longer valid. Start again.',
  expired: 'The sign-in took too long. Start again.',
  refused: 'Sign-in was cancelled.',
  scope:
    'The server did not grant all the access you requested, so nothing was saved. Sign in again and grant the selected access, or start a new connection requesting less.',
  taken: 'That binding already has a connection.',
  failed: 'Sign-in did not finish. Check the server and try again.',
}
const signInResult = typeof route.query.oauth === 'string' ? route.query.oauth : ''
const signInCapability = typeof route.query.capability === 'string' ? route.query.capability : ''
const pageNotice = ref<Notice | null>(
  signInResult === 'connected'
    ? {
        ok: true,
        text: `Connected ${signInCapability || 'the server'}. Use Edit to choose which tools jobs may use.`,
      }
    : signInResult
      ? { ok: false, text: SIGN_IN_RESULTS[signInResult] ?? SIGN_IN_RESULTS.failed }
      : null,
)
if (signInResult) {
  const rest = Object.fromEntries(
    Object.entries(route.query).filter(([key]) => key !== 'oauth' && key !== 'capability'),
  )
  void router.replace({ query: rest })
}

const returnReview = typeof route.query.review === 'string' ? route.query.review : ''
const returnJob = typeof route.query.job === 'string' ? route.query.job : ''

const needStatus: Record<CapabilityNeed['status'], { label: string; pill: string; icon: string }> =
  {
    missing: { label: 'Not connected', pill: 'pending', icon: 'link-variant-off' },
    unavailable: { label: 'Needs attention', pill: 'failed', icon: 'alert-outline' },
    needs_approval: { label: 'Awaiting approval', pill: 'pending', icon: 'shield-alert-outline' },
    denied: { label: 'Denied', pill: 'denied', icon: 'cancel' },
    ready: { label: 'Ready', pill: 'connected', icon: 'check' },
  }
const kindIcon: Record<string, string> = {
  notification: 'bell-outline',
  mcp: 'server-network',
  api: 'api',
  source: 'source-repository',
}

// Model providers live on Models. Here are the connections jobs ask for by name.
const connections = computed(() =>
  app.connections.filter((connection) => connection.kind !== 'model'),
)
// GitHub's connections show as one card in two parts: the accounts that give
// access to code, and the tools jobs call. Other providers list as rows.
const githubConnections = computed(() =>
  connections.value.filter((connection) => connection.provider === 'github'),
)
// A turned-off GitHub tools connection is replaced when tools are turned on again, so it is not listed.
const githubToolRows = computed(() =>
  githubConnections.value.filter(
    (connection) =>
      connection.kind !== 'source' &&
      !(connection.auth === 'source' && connection.status === 'revoked'),
  ),
)
const connectionGroups = computed(() =>
  [
    {
      key: 'github',
      sections: [
        { key: 'access', label: 'Repository access', connections: githubSourceRows.value },
        { key: 'tools', label: 'Job tools', connections: githubToolRows.value },
      ],
    },
    {
      key: 'other',
      sections: [
        {
          key: 'all',
          label: '',
          connections: connections.value.filter((connection) => connection.provider !== 'github'),
        },
      ],
    },
  ].filter((group) =>
    group.key === 'github' ? githubConnections.value.length : group.sections[0].connections.length,
  ),
)
const githubSourceRows = computed(() =>
  githubConnections.value.filter((connection) => connection.kind === 'source'),
)
const githubSources = computed(() =>
  githubSourceRows.value.filter((connection) => connection.status === 'connected'),
)
const githubTools = computed(
  () =>
    githubConnections.value.find(
      (connection) => connection.kind === 'mcp' && connection.status === 'connected',
    ) ?? null,
)
const githubSummary = computed(() => {
  const failing = githubSources.value.filter(
    (connection) => connection.last_check?.ok === false,
  ).length
  const expired = githubSourceRows.value.filter(
    (connection) => connection.status === 'expired',
  ).length
  return [
    githubSourceRows.value.length
      ? countLabel(githubSourceRows.value.length, 'account')
      : 'No repository access yet',
    expired ? `${expired} with an expired token` : '',
    failing ? `${failing} failing its check` : '',
  ]
    .filter(Boolean)
    .join(' · ')
})
const GITHUB_TOOLS_BINDING = 'github'
/** The repositories that sync through this GitHub account. */
function sourceRepositories(connection: Connection): string[] {
  return app.repositories
    .filter((repository) => repository.github_connection_id === connection.id)
    .map((repository) => repository.full_name)
}

/** Turn GitHub tools on: one MCP connection that uses each repository's own GitHub access. */
function turnOnGitHubTools(): Promise<void> {
  return act(
    'github-tools',
    'github-tools',
    async () => {
      // A disconnected one holds the binding. It has no credential left to keep.
      const old = githubConnections.value.find(
        (connection) =>
          connection.kind === 'mcp' &&
          connection.status === 'revoked' &&
          connection.binding_key === GITHUB_TOOLS_BINDING,
      )
      if (old) await deleteConnection(old.id)
      const connection = await createMCPConnection({
        provider: 'github',
        binding_key: GITHUB_TOOLS_BINDING,
        display_name: 'GitHub tools',
        token: '',
        settings: {},
        require_approval: false,
        auth: 'source',
      })
      await connectionsChanged(cache)
      return `GitHub tools on. ${countLabel(connection.available_tools.length, 'tool')} for jobs that name github. Each job reads only its own repository.`
    },
    'Unable to turn on GitHub tools',
  )
}

/** The github binding is served by GitHub tools, so it is turned on, not set up by hand. */
function turnsOnGitHubTools(need: CapabilityNeed): boolean {
  return (
    need.binding === GITHUB_TOOLS_BINDING &&
    need.kind === 'mcp' &&
    need.status === 'missing' &&
    canEdit.value &&
    !githubTools.value &&
    githubSources.value.length > 0
  )
}

/** A job's name, with its repository when another job here has the same name. */
function needJobLabel(need: CapabilityNeed, job: CapabilityNeed['jobs'][number]): string {
  const same = need.jobs.filter((item) => item.job_name === job.job_name).length
  return same > 1 ? `${job.job_name} (${job.repository})` : job.job_name
}

// A denied binding was decided on, so there is nothing left to set up.
const openNeeds = computed(() =>
  app.needs.filter((need) => need.status !== 'ready' && need.status !== 'denied'),
)
// What blocks a job comes first: broken, then missing, then waiting on approval. Optional last.
const SETUP_ORDER: Record<CapabilityNeed['status'], number> = {
  unavailable: 0,
  missing: 1,
  needs_approval: 2,
  denied: 3,
  ready: 3,
}
const setupNeeds = computed(() =>
  [...openNeeds.value].sort(
    (a, b) =>
      Number(b.required) - Number(a.required) ||
      SETUP_ORDER[a.status] - SETUP_ORDER[b.status] ||
      a.binding.localeCompare(b.binding),
  ),
)
// An optional binding that is simply not connected blocks nothing. It is offered, not asked for.
function isOffer(need: CapabilityNeed): boolean {
  return !need.required && need.status === 'missing'
}
const blockingNeeds = computed(() => setupNeeds.value.filter((need) => !isOffer(need)))
const optionalNeeds = computed(() => setupNeeds.value.filter(isOffer))
const needGroups = computed(() =>
  [
    { key: 'blocking', label: '', needs: blockingNeeds.value },
    {
      key: 'optional',
      label: 'Optional. Jobs run without these and skip that step.',
      needs: optionalNeeds.value,
    },
  ].filter((group) => group.needs.length),
)

/** Ready bindings this connection serves, with the jobs that were approved. */
function servedBindings(connection: Connection): CapabilityNeed[] {
  return app.needs
    .filter((need) => need.status === 'ready' && need.connection?.id === connection.id)
    .map((need) => ({ ...need, jobs: need.jobs.filter((job) => job.grant_status === 'approved') }))
}

async function tokenReplaced(connection: Connection): Promise<void> {
  openForm.value = null
  await connectionsChanged(cache)
  notices[`connection-${connection.id}`] = {
    ok: true,
    text: 'Token replaced. Its repositories keep working.',
  }
}

const connectionsSubtitle = computed(() => {
  // Everything the sidebar note sums up, spelled out. When nothing needs doing, say so.
  const waiting = app.needs.filter((need) => need.status === 'needs_approval').length
  const parts = [
    app.bindingsToSetUp ? `${countLabel(app.bindingsToSetUp, 'binding')} to set up` : '',
    app.brokenConnections ? `${countLabel(app.brokenConnections, 'connection')} failing` : '',
    waiting ? `${countLabel(waiting, 'binding')} waiting for approval` : '',
  ].filter(Boolean)
  if (parts.length) return parts.join(' · ')
  // An empty list says so itself.
  if (!connections.value.length && !app.needs.length) return undefined
  const total = countLabel(connections.value.length, 'connection')
  const denied = app.needs.some((need) => need.jobs.some((job) => job.grant_status === 'denied'))
  return app.needs.length && !denied ? `${total} · every job has what it needs` : total
})

function isOpen(form: OpenForm): boolean {
  const current = openForm.value
  if (!current || current.mode !== form.mode) return false
  if (current.mode === 'need' && form.mode === 'need') return current.binding === form.binding
  if (current.mode === 'edit' && form.mode === 'edit') return current.id === form.id
  return true
}

function toggle(form: OpenForm): void {
  openForm.value = isOpen(form) ? null : form
  confirming.value = null
}

/** Ask on a row, or stop asking. The row's own form makes way for the question. */
function confirm(id: number, action: ConnectionConfirm | null): void {
  confirming.value = action && { id, action }
  if (action && isOpen({ mode: 'edit', id })) openForm.value = null
}

const ROW_REQUESTS: ConnectionRequest[] = ['test', 'revoke', 'delete']
function rowRequest(id: number): ConnectionRequest | undefined {
  return ROW_REQUESTS.find((request) => busy.value === `${request}-${id}`)
}

function pendingJobs(need: CapabilityNeed): number {
  return need.jobs.filter(
    (job) => job.grant_status === 'pending' || job.grant_status === 'unconfigured',
  ).length
}

/** Forms save on their own. Refetch, then show the notice on the row it belongs to. */
async function formDone(notice: Notice, binding: string): Promise<void> {
  await connectionsChanged(cache)
  const connection = app.connections.find((item) => item.binding_key === binding)
  // A need that is met leaves the list, so its notice moves to the connection.
  const needListed = needGroups.value.some((group) =>
    group.needs.some((need) => need.binding === binding),
  )
  const key =
    openForm.value?.mode === 'need' && needListed
      ? binding
      : `connection-${connection?.id ?? binding}`
  notices[key] = notice
  openForm.value = null
}

async function act(
  key: string,
  noticeKey: string,
  /** Does the work and returns what to say. Null says nothing here. */
  action: () => Promise<string | null>,
  fallback: string,
): Promise<void> {
  busy.value = key
  delete notices[noticeKey]
  try {
    const text = await action()
    if (text) notices[noticeKey] = { ok: true, text }
  } catch (error) {
    notices[noticeKey] = { ok: false, text: errorMessage(error, fallback) }
  } finally {
    busy.value = null
  }
}

function setAttribution(connection: Connection, attribution: boolean): Promise<void> {
  return act(
    `attribution-${connection.id}`,
    `connection-${connection.id}`,
    async () => {
      await updateAttribution(connection.id, attribution)
      await connectionsChanged(cache)
      return attribution
        ? 'Pull requests and issues now say SecondShift opened them.'
        : 'Pull requests and issues no longer mention SecondShift. Branches are named after the job.'
    },
    'Unable to save the setting',
  )
}

function approve(need: CapabilityNeed): Promise<void> {
  return act(
    `approve-${need.binding}`,
    need.binding,
    async () => {
      if (!need.connection) throw new Error('Connect this binding first.')
      const count = pendingJobs(need)
      await approveNeed(need, need.connection.id)
      await connectionsChanged(cache)
      return `Approved for ${countLabel(count, 'job')}.`
    },
    'Unable to approve',
  )
}

function sendTest(connection: Connection, noticeKey: string): Promise<void> {
  return act(
    `test-${connection.id}`,
    noticeKey,
    async () => {
      const result = await testConnection(connection.id)
      // Checks and deliveries are saved on the connection. Refresh so its pill reflects the result.
      await connectionsChanged(cache)
      if (!result.ok) throw new Error(result.message)
      if (connection.provider !== 'webhook') return result.message
      return 'Test message delivered.'
    },
    'Unable to send a test message',
  )
}

// The row menu asks first. This runs from the confirm strip under the row.
async function disconnect(connection: Connection): Promise<void> {
  confirming.value = null
  return act(
    `revoke-${connection.id}`,
    `connection-${connection.id}`,
    async () => {
      await revokeConnection(connection.id)
      await connectionsChanged(cache)
      if (connection.auth === 'source')
        return 'GitHub tools off. Turn them on again from the GitHub card.'
      return 'Disconnected. Its stored URL or token was discarded; jobs using it are blocked until you reconnect.'
    },
    'Unable to disconnect',
  )
}

async function remove(connection: Connection): Promise<void> {
  confirming.value = null
  deletedText.value = ''
  await act(
    `delete-${connection.id}`,
    `connection-${connection.id}`,
    async () => {
      await deleteConnection(connection.id)
      // The row goes away with the connection, so the page says it.
      deletedText.value = `Deleted ${connection.display_name}.`
      await connectionsChanged(cache)
      return null
    },
    'Unable to delete',
  )
}

async function checkAgain(): Promise<void> {
  busy.value = 'refresh'
  try {
    await connectionsChanged(cache)
  } finally {
    busy.value = null
  }
}

onMounted(async () => {
  if (!requestedBinding) return
  const need = app.needs.find((item) => item.binding === requestedBinding)
  if (need?.status !== 'missing') openForm.value = null
  await nextTick()
  document.getElementById(`need-${requestedBinding}`)?.scrollIntoView({ block: 'center' })
})
</script>

<template>
  <div class="page">
    <PageHeader compact title="Connections" :description="connectionsSubtitle">
      <RouterLink
        v-if="returnSkill"
        :to="{ path: '/explore', query: { skill: returnSkill } }"
        class="secondary-action"
      >
        <AppIcon name="arrow-left" /> Back to skill
      </RouterLink>
      <RouterLink
        v-if="returnReview"
        :to="{ path: workspacePath('/jobs'), query: { review: returnReview } }"
        class="secondary-action"
      >
        <AppIcon name="arrow-left" /> Back to {{ returnJob || 'job review' }}
      </RouterLink>
      <Button
        label="Refresh"
        severity="secondary"
        text
        :loading="busy === 'refresh'"
        @click="checkAgain"
      >
        <template #icon><AppIcon name="refresh" /></template>
      </Button>
      <Button
        v-if="canEdit"
        class="main-action"
        label="Add connection"
        @click="toggle({ mode: 'add' })"
      >
        <template #icon><AppIcon name="plus" /></template>
      </Button>
    </PageHeader>

    <PageNotice v-if="pageNotice" :tone="pageNotice.ok ? 'success' : 'error'">{{
      pageNotice.text
    }}</PageNotice>
    <PageNotice v-if="deletedText" tone="success" floating dismissible @close="deletedText = ''">{{
      deletedText
    }}</PageNotice>

    <section v-if="isOpen({ mode: 'add' })" class="panel add-connection-panel">
      <ConnectionForm
        :preset="requestedPreset || undefined"
        @done="formDone"
        @cancel="openForm = null"
      />
    </section>

    <section v-if="setupNeeds.length" class="panel needs-panel">
      <PanelHeader
        :title="blockingNeeds.length ? 'To set up' : 'Optional bindings'"
        :count="blockingNeeds.length || optionalNeeds.length"
      >
        <template #description>
          <p>
            <DocsLink :page="DocsPage.RepositoryConfiguration" section="manifest-fields"
              >How bindings work</DocsLink
            >
          </p>
        </template>
      </PanelHeader>

      <div v-for="group in needGroups" :key="group.key" class="need-list">
        <p v-if="group.label && blockingNeeds.length" class="need-group-label">{{ group.label }}</p>
        <article
          v-for="need in group.needs"
          :id="`need-${need.binding}`"
          :key="need.binding"
          class="need"
          :class="[need.status, { optional: !need.required }]"
        >
          <ListRow class="need-row" compact>
            <template #lead>
              <div class="row-glyph"><AppIcon :name="kindIcon[need.kind]" /></div>
            </template>
            <div class="need-primary">
              <strong>{{ need.binding }}</strong>
              <span
                >{{ kindLabel(need.kind) }} · {{ need.required ? 'required' : 'optional' }} for
                <template v-for="(job, index) in need.jobs" :key="job.job_id"
                  ><template v-if="index">, </template
                  ><RouterLink :to="workspacePath(`/jobs/${job.job_id}`)" class="need-job">{{
                    needJobLabel(need, job)
                  }}</RouterLink></template
                ></span
              >
              <small v-if="need.connection && need.status !== 'missing'"
                >{{ need.connection.display_name
                }}<template v-if="need.connection.target">
                  → {{ need.connection.target }}</template
                ></small
              >
              <small v-if="need.kind === 'mcp' || need.kind === 'api'" class="mono-line">{{
                need.requested_tools.join(', ')
              }}</small>
              <small v-if="need.status === 'unavailable'" class="need-detail">{{
                need.detail
              }}</small>
            </div>
            <template #status>
              <span
                class="status-pill"
                :class="isOffer(need) ? 'optional' : needStatus[need.status].pill"
                >{{ needStatus[need.status].label }}</span
              >
            </template>
            <template #actions>
              <div class="need-actions">
                <Button
                  v-if="turnsOnGitHubTools(need)"
                  label="Turn on GitHub tools"
                  size="small"
                  :loading="busy === 'github-tools'"
                  @click="turnOnGitHubTools"
                />
                <Button
                  v-else-if="need.status === 'missing' && canEdit"
                  :label="isOpen({ mode: 'need', binding: need.binding }) ? 'Cancel' : 'Connect'"
                  size="small"
                  :severity="
                    isOpen({ mode: 'need', binding: need.binding }) ? 'secondary' : undefined
                  "
                  :text="isOffer(need) || isOpen({ mode: 'need', binding: need.binding })"
                  @click="toggle({ mode: 'need', binding: need.binding })"
                />
                <template v-else-if="need.status === 'unavailable' && need.connection">
                  <Button
                    v-if="editable(need.connection, access)"
                    :label="
                      isOpen({ mode: 'need', binding: need.binding })
                        ? 'Cancel'
                        : needsReconnect(need.connection)
                          ? 'Reconnect'
                          : 'Edit'
                    "
                    size="small"
                    @click="toggle({ mode: 'need', binding: need.binding })"
                  />
                </template>
                <Button
                  v-else-if="
                    need.status === 'needs_approval' &&
                    need.connection &&
                    app.can(Action.ReviewCapabilities)
                  "
                  :label="`Approve for ${countLabel(pendingJobs(need), 'job')}`"
                  size="small"
                  :loading="busy === `approve-${need.binding}`"
                  @click="approve(need)"
                />
              </div>
            </template>
          </ListRow>
          <p
            v-if="notices[need.binding]"
            class="need-notice"
            :class="{ ok: notices[need.binding].ok }"
          >
            <AppIcon
              :name="notices[need.binding].ok ? 'check-circle-outline' : 'alert-circle-outline'"
            />
            {{ notices[need.binding].text }}
          </p>
          <ConnectionForm
            v-if="isOpen({ mode: 'need', binding: need.binding })"
            class="inset"
            :binding="need.binding"
            :connection="need.connection ?? undefined"
            @done="formDone"
            @cancel="openForm = null"
          />
        </article>
      </div>
    </section>

    <section class="panel services-panel">
      <PanelHeader v-if="connections.length" title="Connections" :count="connections.length" />
      <div v-if="connections.length" class="need-list">
        <div
          v-for="group in connectionGroups"
          :key="group.key"
          :class="group.key === 'github' ? 'provider-group' : 'connection-group'"
        >
          <div v-if="group.key === 'github'" class="provider-group-heading">
            <div class="row-glyph"><ProviderIcon provider="github" fallback="github" /></div>
            <div class="need-primary">
              <strong class="connection-name">GitHub</strong><span>{{ githubSummary }}</span>
            </div>
          </div>
          <template v-for="section in group.sections" :key="section.key">
            <p v-if="section.label" class="provider-section-label">{{ section.label }}</p>
            <p
              v-if="
                section.key === 'access' &&
                (!section.connections.length || app.can(Action.AddGitHubRepositories))
              "
              class="provider-group-hint"
            >
              {{ section.connections.length ? 'Add an account on' : 'Connect GitHub on' }}
              <RouterLink
                :to="
                  app.can(Action.AddGitHubRepositories)
                    ? workspacePath('/repositories/new?source=github')
                    : workspacePath('/repositories')
                "
                >Repositories</RouterLink
              >, with the GitHub App or a personal token.
            </p>
            <GitHubToolsOffer
              v-if="section.key === 'tools' && !githubTools"
              :can-turn-on="canEdit && githubSources.length > 0"
              :loading="busy === 'github-tools'"
              @turn-on="turnOnGitHubTools"
            />
            <p
              v-if="section.key === 'tools' && notices['github-tools']"
              class="need-notice"
              :class="{ ok: notices['github-tools'].ok }"
            >
              <AppIcon
                :name="notices['github-tools'].ok ? 'check-circle-outline' : 'alert-circle-outline'"
              />
              {{ notices['github-tools'].text }}
            </p>
            <ConnectionRow
              v-for="connection in section.connections"
              :id="`connection-${connection.id}`"
              :key="connection.id"
              :connection="connection"
              :access="access"
              :repositories="sourceRepositories(connection)"
              :served="servedBindings(connection)"
              :tools-use-source="githubTools?.auth === 'source'"
              :busy="rowRequest(connection.id)"
              :notice="notices[`connection-${connection.id}`]"
              :confirming="confirming?.id === connection.id ? confirming.action : null"
              :open="isOpen({ mode: 'edit', id: connection.id })"
              @test="sendTest(connection, `connection-${connection.id}`)"
              @edit="toggle({ mode: 'edit', id: connection.id })"
              @attribution="(value) => setAttribution(connection, value)"
              @confirm="(action) => confirm(connection.id, action)"
              @disconnect="disconnect(connection)"
              @remove="remove(connection)"
            >
              <template v-if="isOpen({ mode: 'edit', id: connection.id })">
                <GitHubTokenForm
                  v-if="replaceable(connection, access)"
                  class="need-setup inset"
                  :connection-id="connection.id"
                  @connected="tokenReplaced(connection)"
                  @cancel="openForm = null"
                />
                <ConnectionForm
                  v-else
                  class="inset"
                  :connection="connection"
                  @done="formDone"
                  @cancel="openForm = null"
                />
              </template>
            </ConnectionRow>
          </template>
        </div>
      </div>
      <EmptyState
        v-else
        icon="power-plug-off-outline"
        title="Nothing connected yet"
        :text="canEdit ? undefined : 'Workspace owners add connections.'"
      />
    </section>
  </div>
</template>
