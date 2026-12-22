<script setup lang="ts">
import { computed } from 'vue'
import { workspacePath } from '../services/workspace'
import type { Connection } from '../types'
import SourceAccess from './SourceAccess.vue'
import { hasGaps, isWebhook } from '../utils/connectionRow'
import {
  formatDate,
  formatRelative,
  kindLabel,
  providerLabel,
  sourceAuthLabel,
  utcTitle,
} from '../utils/format'

// What a connection's row leaves out: what it is, its tools, its last check, and
// the last runs it worked and failed in.
const props = defineProps<{ connection: Connection }>()

/** What it is and where it points. "MCP · MCP server" would say it twice. */
const type = computed(() => {
  const { auth, kind, provider, target } = props.connection
  if (kind === 'source') return sourceAuthLabel(auth)
  const name = providerLabel(provider)
  const label = ['mcp', 'api', 'webhook'].includes(provider) ? name : `${name} ${kindLabel(kind)}`
  return target ? `${label} · ${target}` : label
})
const descriptions = computed(
  () => new Map(props.connection.offered_tools.map((tool) => [tool.name, tool.description])),
)
const calls = computed(() =>
  [
    { label: 'Last worked', call: props.connection.usage?.last_success },
    { label: 'Last failed', call: props.connection.usage?.last_failure },
  ].flatMap(({ label, call }) => (call ? [{ label, call }] : [])),
)

function when(at: string): string {
  return `${formatDate(at)} · ${utcTitle(at)}`
}
</script>

<template>
  <dl class="connection-details">
    <div>
      <dt>Type</dt>
      <dd>{{ type }}</dd>
    </div>
    <div v-if="connection.kind === 'source' && connection.auth === 'token'">
      <dt>Token</dt>
      <dd v-if="connection.expires_at" :title="when(connection.expires_at)">
        {{ connection.status === 'expired' ? 'Expired' : 'Expires' }}
        {{ formatRelative(connection.expires_at) }}
      </dd>
      <dd v-else>Does not expire</dd>
    </div>
    <div v-if="connection.available_tools.length">
      <dt>{{ connection.kind === 'api' ? 'Operations' : 'Tools' }}</dt>
      <dd>
        <ul>
          <li v-for="tool in connection.available_tools" :key="tool">
            <code>{{ tool }}</code>
            <span v-if="descriptions.get(tool) && descriptions.get(tool) !== tool">{{
              descriptions.get(tool)
            }}</span>
          </li>
        </ul>
      </dd>
    </div>
    <div v-if="connection.last_check">
      <dt>{{ isWebhook(connection) ? 'Last delivery' : 'Last check' }}</dt>
      <dd :title="when(connection.last_check.checked_at)">
        {{ connection.last_check.message }}
        <span>{{ formatRelative(connection.last_check.checked_at) }}</span>
        <!-- Missing access shows on the row itself. -->
        <SourceAccess v-if="!hasGaps(connection.last_check)" :check="connection.last_check" />
      </dd>
    </div>
    <div v-for="{ label, call } in calls" :key="label">
      <dt>{{ label }}</dt>
      <dd :title="when(call.at)">
        {{ call.message }}
        <span
          >{{ formatRelative(call.at)
          }}<template v-if="call.run_id">
            in
            <RouterLink :to="workspacePath(`/runs/${call.run_id}`)" class="need-job">{{
              call.run_name
            }}</RouterLink></template
          ></span
        >
      </dd>
    </div>
  </dl>
</template>

<style scoped>
.connection-details {
  display: grid;
  gap: 8px;
  margin: 0 4px 16px 52px;
  color: var(--muted);
  font-size: var(--text-xs);
  line-height: 1.6;
}
.connection-details > div {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  gap: 12px;
}
dt,
dd span {
  color: var(--subtle);
}
dd,
ul {
  margin: 0;
  padding: 0;
  list-style: none;
}
dd {
  overflow-wrap: anywhere;
}
ul {
  max-height: 260px;
  overflow-y: auto;
}
li code {
  margin-right: 8px;
  color: var(--ink);
  font-size: var(--text-xs);
}
@container (max-width: 640px) {
  .connection-details {
    margin-left: 4px;
  }
  .connection-details > div {
    grid-template-columns: minmax(0, 1fr);
    gap: 0;
  }
}
</style>
