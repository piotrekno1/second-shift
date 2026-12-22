<script setup lang="ts">
import { computed, ref } from 'vue'
import Button from 'primevue/button'
import type { MenuItem } from 'primevue/menuitem'
import AppIcon from './AppIcon.vue'
import ConnectionDetails from './ConnectionDetails.vue'
import DocsLink from './DocsLink.vue'
import ListRow from './ListRow.vue'
import OAuthScopeWarning from './OAuthScopeWarning.vue'
import ProviderIcon from './ProviderIcon.vue'
import RowMenu from './RowMenu.vue'
import SourceAccess from './SourceAccess.vue'
import StatusPill from './StatusPill.vue'
import { workspacePath } from '../services/workspace'
import type { CapabilityNeed, CapabilityNeedJob, Connection, Notice } from '../types'
import {
  CHECK_ACCESS,
  CHECK_AGAIN,
  REPLACE_TOKEN,
  REPOSITORIES_NAMED,
  SEND_TEST,
  appUnavailable,
  connectionHealth,
  connectionJobs,
  editable,
  evidenceLine,
  fixLabel,
  isWebhook,
  jobLabel,
  replaceable,
  repositoriesLine,
  rowName,
  rowStatus,
  sourceDisconnectLine,
  sourceImpact,
  testLabel,
  unmetNeed,
  type ConnectionAccess,
  type ConnectionConfirm,
  type ConnectionRequest,
} from '../utils/connectionRow'
import { DocsPage } from '../utils/docs'
import {
  countLabel,
  expiresSoon,
  formatDate,
  formatRelative,
  kindLabel,
  providerLabel,
  sourceAuthLabel,
  utcTitle,
} from '../utils/format'

// One connection with its checks, menu and confirmations. It makes no requests:
// the page passes the data in and acts on the events. The default slot holds the
// form that edits it.
const props = withDefaults(
  defineProps<{
    connection: Connection
    access: ConnectionAccess
    /** Names of the repositories that sync through this GitHub account. */
    repositories?: string[]
    /** What jobs ask of this connection. */
    needs?: CapabilityNeed[]
    /** Whether the person may approve a job's request. */
    canApprove?: boolean
    /** GitHub tools use each repository's own access, so a broken account stops them too. */
    toolsUseSource?: boolean
    busy?: ConnectionRequest
    notice?: Notice
    confirming?: ConnectionConfirm | null
    /** Whether the form in the slot is open. */
    open?: boolean
  }>(),
  {
    repositories: () => [],
    needs: () => [],
    busy: undefined,
    notice: undefined,
    confirming: null,
  },
)
const emit = defineEmits<{
  test: []
  approve: [need: CapabilityNeed]
  /** Open the form, or close it when it is open. */
  edit: []
  attribution: [value: boolean]
  /** Ask before a destructive action, or stop asking. */
  confirm: [action: ConnectionConfirm | null]
  disconnect: []
  remove: []
}>()

const kindIcon: Record<string, string> = {
  notification: 'bell-outline',
  mcp: 'server-network',
  api: 'api',
  source: 'source-repository',
}
const providerIcon: Record<Connection['provider'], string> = {
  github: 'github',
  sentry: 'server-network',
  mcp: 'server-network',
  api: 'api',
  webhook: 'webhook',
  anthropic: 'creation-outline',
  openai: 'robot-outline',
  openrouter: 'transit-connection-variant',
  openai_compatible: 'server-outline',
}
/** A provider's own name where it has one. "MCP · MCP server" says it twice. */
const kindLine = computed(() => {
  const provider = providerLabel(props.connection.provider)
  return ['mcp', 'api', 'webhook'].includes(props.connection.provider)
    ? provider
    : `${provider} ${kindLabel(props.connection.kind)}`
})
const showDetails = ref(false)
const detailsId = computed(() => `connection-details-${props.connection.id}`)
/** The quiet line at the end: what it offers and when it last worked. It opens the details. */
const summary = computed(() => {
  const { connection } = props
  if (connection.kind === 'source') return ''
  const noun = connection.kind === 'api' ? 'operation' : 'tool'
  const count = connection.available_tools.length
  const tools = count ? countLabel(count, noun) : ''
  const parts = [tools, evidenceLine(connection)].filter(Boolean).join(' · ')
  if (parts) return parts.charAt(0).toUpperCase() + parts.slice(1)
  return connection.last_check || connection.usage?.last_failure ? 'Details' : ''
})
const status = computed(() => rowStatus(props.connection, props.access, props.needs))
const unmet = computed(() => unmetNeed(props.connection, props.needs))
const awaiting = computed(() => props.needs.find((need) => need.status === 'needs_approval'))
/** What the waiting jobs ask for, since that is what approving them allows. */
const askedTools = computed(() =>
  awaiting.value && props.connection.status === 'connected'
    ? [...new Set(waitingJobs.value.flatMap((job) => job.requested_tools))].sort()
    : [],
)
/** Who uses it, one line for each decision. Without a connection, approval changes nothing. */
const jobLines = computed(() => {
  const jobs = connectionJobs(props.needs)
  const stopped = props.connection.status !== 'connected'
  const lines: { label: string; tone?: string; jobs: CapabilityNeedJob[] }[] = stopped
    ? [{ label: 'Blocked', tone: 'blocked', jobs: [...jobs.approved, ...jobs.waiting] }]
    : [
        { label: 'Used by', jobs: jobs.approved },
        { label: 'Waiting for approval', tone: 'waiting', jobs: jobs.waiting },
      ]
  return [...lines, { label: 'Denied', jobs: jobs.denied }].filter((line) => line.jobs.length)
})
const showsApprove = computed(() => Boolean(!fix.value && awaiting.value && props.canApprove))
const waitingJobs = computed(() => connectionJobs(props.needs).waiting)
const noApp = computed(() => appUnavailable(props.connection, props.access))
const fix = computed(() => fixLabel(props.connection, props.access, props.needs))
const impact = computed(() =>
  sourceImpact(props.connection, props.repositories, props.access, props.toolsUseSource),
)

const failedCall = computed(() =>
  props.connection.status === 'connected' && connectionHealth(props.connection) === 'call_failed'
    ? props.connection.usage?.last_failure
    : null,
)
/** Only a failed check needs a line of its own. The details have the rest. */
const failedCheck = computed(() => {
  const { connection } = props
  if (noApp.value || connection.status !== 'connected') return null
  return connectionHealth(connection) === 'check_failed' ? connection.last_check : null
})

const fixTests = computed(
  () => fix.value !== null && [CHECK_ACCESS, CHECK_AGAIN, SEND_TEST].includes(fix.value),
)

/** Run the row's fix: check again, or open its form. */
function runFix(): void {
  if (fixTests.value) emit('test')
  else emit('edit')
}

const menu = computed<{ items: MenuItem[]; danger: MenuItem[] }>(() => {
  const { connection, access } = props
  const items: MenuItem[] = []
  // The row's button is not repeated here.
  const test = testLabel(connection, access)
  if (test && !fixTests.value)
    items.push({
      label: test,
      appIcon: isWebhook(connection) ? 'send-outline' : 'refresh',
      command: () => emit('test'),
    })
  if (editable(connection, access) && (!fix.value || fixTests.value))
    items.push({
      label: 'Edit',
      appIcon: 'pencil-outline',
      command: () => emit('edit'),
    })
  if (replaceable(connection, access) && fix.value !== REPLACE_TOKEN)
    items.push({
      label: REPLACE_TOKEN,
      appIcon: 'shield-key-outline',
      command: () => emit('edit'),
    })
  // GitHub sources: whether pull requests, issues and commits name SecondShift.
  // A disconnected source opens nothing, so the setting means nothing there.
  if (
    connection.kind === 'source' &&
    connection.status === 'connected' &&
    !noApp.value &&
    access.edit
  )
    items.push({
      label: connection.attribution ? "Don't mention SecondShift" : 'Mention SecondShift',
      appIcon: 'check-decagram-outline',
      command: () => emit('attribution', !connection.attribution),
    })
  const danger: MenuItem[] = []
  if (connection.status !== 'revoked' && !noApp.value && access.disconnect)
    danger.push({
      label: connection.auth === 'source' ? 'Turn off…' : 'Disconnect…',
      appIcon: 'power-plug-off-outline',
      command: () => emit('confirm', 'disconnect'),
    })
  // An App account this server cannot use has nothing to disconnect, so it is deleted at once.
  if ((connection.status === 'revoked' || noApp.value) && access.remove)
    danger.push({
      label: 'Delete…',
      appIcon: 'trash-can-outline',
      command: () => emit('confirm', 'delete'),
    })
  return { items, danger }
})
</script>

<template>
  <article class="need" :class="{ unavailable: connection.status !== 'connected' }">
    <ListRow class="need-row" compact>
      <template #lead>
        <div class="row-glyph">
          <ProviderIcon
            :provider="connection.provider"
            :fallback="providerIcon[connection.provider] ?? kindIcon[connection.kind]"
          />
        </div>
      </template>
      <div class="need-primary">
        <strong class="connection-name"
          >{{ rowName(connection)
          }}<code v-if="connection.kind !== 'source'" title="The binding jobs ask for">{{
            connection.binding_key
          }}</code></strong
        >
        <span v-if="connection.kind === 'source'"
          >{{ sourceAuthLabel(connection.auth) }} ·
          <RouterLink
            v-if="repositories.length > REPOSITORIES_NAMED"
            :to="{
              path: workspacePath('/repositories'),
              query: { account: connection.id },
            }"
            class="need-job"
            >{{ repositoriesLine(repositories) }}</RouterLink><template v-else>{{
            repositoriesLine(repositories)
          }}</template></span
        >
        <span v-else-if="connection.auth === 'source'">Each job reads only its own repository</span>
        <span v-else
          >{{ kindLine
          }}<template v-if="connection.target"> · {{ connection.target }}</template></span
        >
        <small v-if="connection.kind === 'source' && impact" class="expired"
          >{{ impact }}
          <DocsLink v-if="noApp" :page="DocsPage.GitHubAccess" section="register-the-app"
            >Setup guide</DocsLink
          ><template v-if="noApp"> · </template
          ><DocsLink
            v-if="noApp"
            :page="DocsPage.EnvironmentVariables"
            section="github-app-repository-access"
            >Configuration</DocsLink
          ></small
        >
        <small
          v-if="connection.kind === 'source' && connection.auth === 'token'"
          :class="{
            expiring: expiresSoon(connection.expires_at),
            expired: connection.status === 'expired',
          }"
          :title="
            connection.expires_at
              ? `${formatDate(connection.expires_at)} · ${utcTitle(connection.expires_at)}`
              : undefined
          "
          >{{
            !connection.expires_at
              ? 'Token does not expire'
              : connection.status === 'expired'
                ? `Token expired ${formatRelative(connection.expires_at)}. Syncs and runs stop until you replace it.`
                : `Token expires ${formatRelative(connection.expires_at)}`
          }}</small
        >
        <template v-if="connection.kind !== 'source'">
          <small v-for="line in jobLines" :key="line.label" class="job-line">
            <span :class="line.tone">{{ line.label }}:</span>{{ ' '
            }}<template v-for="(job, index) in line.jobs" :key="job.capability_id"
              ><template v-if="index">, </template
              ><RouterLink :to="workspacePath(`/jobs/${job.job_id}`)" class="need-job">{{
                jobLabel(job, line.jobs)
              }}</RouterLink
              ><template v-if="!job.required"> (optional)</template></template
            >
          </small>
          <small v-if="askedTools.length" class="job-line"
            >Asks for <code>{{ askedTools.join(', ') }}</code></small
          >
          <small v-if="!jobLines.length" class="job-line"
            >No job asks for <code>{{ connection.binding_key }}</code> yet</small
          >
        </template>
        <button
          v-if="summary"
          type="button"
          class="details-toggle"
          :aria-expanded="showDetails"
          :aria-controls="detailsId"
          @click="showDetails = !showDetails"
        >
          {{ summary }} <AppIcon name="chevron-down" />
        </button>
        <small v-else-if="connection.kind === 'source' && !noApp && evidenceLine(connection)"
          >Access {{ evidenceLine(connection) }}</small
        >
      </div>
      <template #status>
        <StatusPill v-bind="status" />
      </template>
      <template #actions>
        <div class="need-actions">
          <Button
            v-if="fix"
            :label="open ? 'Cancel' : fix"
            size="small"
            :loading="busy === 'test'"
            @click="runFix"
          />
          <Button
            v-else-if="showsApprove && awaiting"
            :label="waitingJobs.length > 1 ? `Approve ${waitingJobs.length} jobs` : 'Approve'"
            :aria-label="`Approve ${connection.display_name} for ${waitingJobs.map((job) => job.job_name).join(', ')}`"
            size="small"
            :loading="busy === 'approve'"
            @click="emit('approve', awaiting)"
          />
          <RowMenu
            :label="`More actions for ${connection.display_name}`"
            :items="menu.items"
            :danger="menu.danger"
          />
        </div>
      </template>
    </ListRow>
    <p
      v-if="notice"
      class="need-notice"
      :class="{ ok: notice.ok }"
      :role="notice.ok ? 'status' : 'alert'"
    >
      <AppIcon :name="notice.ok ? 'check-circle-outline' : 'alert-circle-outline'" />
      {{ notice.text }}
    </p>
    <p
      v-else-if="failedCheck"
      class="need-notice"
      :title="`${formatDate(failedCheck.checked_at)} · ${utcTitle(failedCheck.checked_at)}`"
    >
      <AppIcon name="alert-circle-outline" />
      <span
        >{{ failedCheck.message }}
        <span class="check-age"
          >{{ isWebhook(connection) ? 'Last delivery' : 'Checked' }}
          {{ formatRelative(failedCheck.checked_at) }}</span
        ></span
      >
    </p>
    <p v-if="unmet && !failedCall && !failedCheck && !notice" class="need-notice warning">
      <AppIcon name="alert-outline" /> {{ unmet.detail }}
    </p>
    <p
      v-if="failedCall && !notice"
      class="need-notice warning"
      :title="`${formatDate(failedCall.at)} · ${utcTitle(failedCall.at)}`"
    >
      <AppIcon name="alert-outline" />
      <span
        >{{ failedCall.message }}
        <span class="check-age"
          >{{ formatRelative(failedCall.at)
          }}<template v-if="failedCall.run_id">
            in
            <RouterLink :to="workspacePath(`/runs/${failedCall.run_id}`)" class="need-job">{{
              failedCall.run_name
            }}</RouterLink></template
          ></span
        ></span
      >
    </p>
    <SourceAccess
      v-if="
        connection.kind === 'source' &&
        connection.status === 'connected' &&
        connection.last_check &&
        !noApp
      "
      :check="connection.last_check"
    />
    <ConnectionDetails v-if="summary && showDetails" :id="detailsId" :connection="connection" />
    <OAuthScopeWarning :connection="connection" />
    <div v-if="confirming === 'disconnect'" class="confirm-strip" role="alert">
      <span v-if="connection.auth === 'source'"
        >Turning off GitHub tools blocks jobs that name
        <code>{{ connection.binding_key }}</code> until you turn them on again. Repository access
        stays as it is.</span
      >
      <span v-else-if="connection.kind === 'source'">{{
        sourceDisconnectLine(connection, repositories, access)
      }}</span>
      <span v-else
        >Disconnecting discards the stored URL or token.
        {{
          connection.usage?.jobs
            ? `${countLabel(connection.usage.jobs, 'job')} that use${connection.usage.jobs === 1 ? 's' : ''} it will be blocked`
            : 'Jobs that use it are blocked'
        }}
        until you reconnect.</span
      >
      <Button
        label="Cancel"
        severity="secondary"
        text
        size="small"
        @click="emit('confirm', null)"
      />
      <Button
        :label="connection.auth === 'source' ? 'Turn off' : 'Disconnect'"
        severity="danger"
        size="small"
        :loading="busy === 'revoke'"
        @click="emit('disconnect')"
      />
    </div>
    <div v-if="confirming === 'delete'" class="confirm-strip" role="alert">
      <span v-if="connection.kind === 'source' && repositories.length"
        >Deleting also removes {{ repositoriesLine(repositories) }} from SecondShift. Run history
        stays, and adding a repository again brings it back.</span
      >
      <span v-else-if="connection.kind === 'source'">No repository uses this account.</span>
      <span v-else
        >Deleting removes the connection. Jobs that used it go back to awaiting approval.</span
      >
      <Button
        label="Cancel"
        severity="secondary"
        text
        size="small"
        @click="emit('confirm', null)"
      />
      <Button
        label="Delete"
        severity="danger"
        size="small"
        :loading="busy === 'delete'"
        @click="emit('remove')"
      />
    </div>
    <!-- The form that edits this connection, while it is open. -->
    <slot />
  </article>
</template>
