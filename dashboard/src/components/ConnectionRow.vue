<script setup lang="ts">
import { computed, ref } from 'vue'
import Button from 'primevue/button'
import type { MenuItem } from 'primevue/menuitem'
import AppIcon from './AppIcon.vue'
import DocsLink from './DocsLink.vue'
import ListRow from './ListRow.vue'
import OAuthScopeWarning from './OAuthScopeWarning.vue'
import ProviderIcon from './ProviderIcon.vue'
import RowMenu from './RowMenu.vue'
import SourceAccess from './SourceAccess.vue'
import StatusPill from './StatusPill.vue'
import { workspacePath } from '../services/workspace'
import type { CapabilityNeed, Connection, Notice } from '../types'
import {
  CHECK_ACCESS,
  CHECK_AGAIN,
  REPOSITORIES_NAMED,
  SEND_TEST,
  appUnavailable,
  connectionHealth,
  editable,
  fixLabel,
  isWebhook,
  replaceable,
  repositoriesLine,
  rowName,
  rowStatus,
  sourceDisconnectLine,
  sourceImpact,
  testLabel,
  type ConnectionAccess,
  type ConnectionConfirm,
  type ConnectionRequest,
} from '../utils/connectionRow'
import { DocsPage } from '../utils/docs'
import {
  connectionUsageLine,
  countLabel,
  expiresSoon,
  formatDate,
  formatRelative,
  kindLabel,
  needsReconnect,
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
    /** Ready bindings this connection serves, so the page says it once, here. */
    served?: CapabilityNeed[]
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
    served: () => [],
    busy: undefined,
    notice: undefined,
    confirming: null,
  },
)
const emit = defineEmits<{
  test: []
  /** Open the form, or close it when it is open. */
  edit: []
  attribution: [value: boolean]
  /** Ask before a destructive action, or stop asking. */
  confirm: [action: ConnectionConfirm | null]
  disconnect: []
  remove: []
}>()

// Rows list a few tools. Servers like Grafana offer dozens.
const TOOLS_SHOWN = 6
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
const showAllTools = ref(false)
const shownTools = computed(() =>
  showAllTools.value
    ? props.connection.available_tools
    : props.connection.available_tools.slice(0, TOOLS_SHOWN),
)
const noApp = computed(() => appUnavailable(props.connection, props.access))
const fix = computed(() => fixLabel(props.connection, props.access))
const impact = computed(() =>
  sourceImpact(props.connection, props.repositories, props.access, props.toolsUseSource),
)

const failedCall = computed(() =>
  props.connection.status === 'connected' && connectionHealth(props.connection) === 'call_failed'
    ? props.connection.usage?.last_failure
    : null,
)
/** A passed check says nothing about a connection that has since stopped. */
const shownCheck = computed(() => {
  const check = props.connection.last_check
  if (!check || noApp.value) return null
  return check.ok && (props.connection.status !== 'connected' || failedCall.value) ? null : check
})

/** Run the row's fix: check again, or open its form. */
function runFix(): void {
  if (fix.value && [CHECK_ACCESS, CHECK_AGAIN, SEND_TEST].includes(fix.value)) emit('test')
  else emit('edit')
}

const menu = computed<{ items: MenuItem[]; danger: MenuItem[] }>(() => {
  const { connection, access } = props
  const items: MenuItem[] = []
  const test = testLabel(connection, access)
  if (test)
    items.push({
      label: test,
      appIcon: isWebhook(connection) ? 'send-outline' : 'refresh',
      command: () => emit('test'),
    })
  if (editable(connection, access))
    items.push({
      label: needsReconnect(connection) ? 'Reconnect' : 'Edit',
      appIcon: 'pencil-outline',
      command: () => emit('edit'),
    })
  if (replaceable(connection, access))
    items.push({
      label: 'Replace token',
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
        <strong class="connection-name">{{ rowName(connection) }}</strong>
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
        <span v-else-if="connection.auth === 'source'"
          >{{ countLabel(connection.available_tools.length, 'tool') }} · each job reads only its own
          repository</span
        >
        <span v-else
          >{{ kindLabel(connection.kind) }} · {{ providerLabel(connection.provider)
          }}<template v-if="connection.target"> → {{ connection.target }}</template></span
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
        <small v-if="served.length" class="served">
          <template v-if="connection.auth === 'source'">Used by </template
          ><template v-else>Serves </template
          ><template v-for="(need, index) in served" :key="need.binding"
            ><template v-if="index">, </template
            ><template v-if="connection.auth !== 'source'"
              ><code>{{ need.binding }}</code> for </template
            ><template v-for="(job, jobIndex) in need.jobs" :key="job.job_id"
              ><template v-if="jobIndex">, </template
              ><RouterLink :to="workspacePath(`/jobs/${job.job_id}`)" class="need-job">{{
                job.job_name
              }}</RouterLink
              ><template v-if="need.required && !job.required"> (optional)</template></template
            ></template
          >
        </small>
        <small
          v-else-if="
            connection.kind !== 'source' && connectionUsageLine(connection.usage, connection.kind)
          "
          :title="
            connection.usage?.last_used_at
              ? `Last used ${formatDate(connection.usage.last_used_at)}`
              : undefined
          "
        >
          {{ connectionUsageLine(connection.usage, connection.kind) }}
        </small>
        <small v-if="connection.available_tools.length" class="mono-line">
          {{ shownTools.join(', ') }}
          <button
            v-if="connection.available_tools.length > TOOLS_SHOWN"
            type="button"
            class="link-button"
            @click="showAllTools = !showAllTools"
          >
            {{
              showAllTools ? 'fewer' : `+${connection.available_tools.length - TOOLS_SHOWN} more`
            }}
          </button>
        </small>
      </div>
      <template #status>
        <StatusPill v-bind="rowStatus(connection, access)" />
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
          <RowMenu
            :label="`More actions for ${connection.display_name}`"
            :items="menu.items"
            :danger="menu.danger"
          />
        </div>
      </template>
    </ListRow>
    <p v-if="notice" class="need-notice" :class="{ ok: notice.ok }">
      <AppIcon :name="notice.ok ? 'check-circle-outline' : 'alert-circle-outline'" />
      {{ notice.text }}
    </p>
    <p
      v-else-if="shownCheck"
      class="need-notice"
      :class="{ ok: shownCheck.ok }"
      :title="`${formatDate(shownCheck.checked_at)} · ${utcTitle(shownCheck.checked_at)}`"
    >
      <AppIcon :name="shownCheck.ok ? 'check-circle-outline' : 'alert-circle-outline'" />
      {{ shownCheck.message }}
      <span class="check-age"
        >{{ isWebhook(connection) ? 'Last delivery' : 'Checked' }}
        {{ formatRelative(shownCheck.checked_at) }}</span
      >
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
