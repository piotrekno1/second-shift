<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import PageNotice from './PageNotice.vue'
// The access review of one job: pick a connection for each binding, then
// approve or deny it. The Jobs list opens it under a row, and the job page
// shows it in its access panel.
import { reactive, ref } from 'vue'
import Button from 'primevue/button'
import Select from 'primevue/select'
import AppIcon from './AppIcon.vue'
import DocsLink from './DocsLink.vue'
import StatusPill from './StatusPill.vue'
import ToolRulesEditor from './ToolRulesEditor.vue'
import { errorMessage } from '../services/api'
import { useReviewGrant } from '../queries/jobs'
import { useAppStore } from '../stores/app'
import type { Capability, Connection, Job, ToolRules } from '../types'
import { DocsPage } from '../utils/docs'
import { Action } from '../utils/permissions'
import { approvalPending, connectionSetupQuery } from '../utils/readiness'
import { writingTools } from '../utils/connectionRow'
import { sameRules } from '../utils/toolRules'
import { accessLabel, kindLabel, nameParts, withArticle } from '../utils/format'

const props = withDefaults(
  defineProps<{
    job: Job
    /** The job page has its own panel heading, so it leaves this one out. */
    heading?: boolean
  }>(),
  { heading: true },
)
const { mutateAsync: reviewGrant } = useReviewGrant()

const app = useAppStore()
const connectionSelections = reactive<Record<number, number>>({})
// Rule edits not saved yet, by capability.
const ruleDrafts = reactive<Record<number, ToolRules>>({})
const action = ref<string | null>(null)
const error = ref<string | null>(null)

function matchingConnections(capability: Capability): Connection[] {
  return app.connections.filter(
    (connection) =>
      connection.kind === capability.kind &&
      connection.binding_key === capability.binding &&
      connection.status === 'connected',
  )
}

function selectedConnection(capability: Capability): number | null {
  return (
    connectionSelections[capability.id] ??
    capability.connection_id ??
    matchingConnections(capability)[0]?.id ??
    null
  )
}

/** Whether the tool may change data on the selected connection. */
function mayChangeData(capability: Capability, tool: string): boolean {
  const selected = matchingConnections(capability).find(
    (connection) => connection.id === selectedConnection(capability),
  )
  return selected !== undefined && writingTools(selected, [tool]).length > 0
}

function chooseConnection(capabilityId: number, connectionId: number): void {
  connectionSelections[capabilityId] = connectionId
}

function draftRules(capability: Capability): ToolRules {
  return ruleDrafts[capability.id] ?? capability.tool_rules ?? {}
}

function rulesChanged(capability: Capability): boolean {
  return !sameRules(draftRules(capability), capability.tool_rules ?? {})
}

function reviewNeeded(capability: Capability): boolean {
  return approvalPending(capability, selectedConnection(capability)) || rulesChanged(capability)
}

function approveLabel(capability: Capability): string {
  if (capability.grant_status !== 'approved') return 'Approve'
  return approvalPending(capability, selectedConnection(capability))
    ? 'Approve change'
    : 'Save restrictions'
}

async function reviewCapability(
  capability: Capability,
  decision: 'approved' | 'denied',
): Promise<void> {
  const connectionId = selectedConnection(capability)
  if (decision === 'approved' && !connectionId) {
    error.value = `Connect the ${capability.binding} binding before reviewing it.`
    return
  }
  action.value = `${decision}-${capability.id}`
  error.value = null
  try {
    await reviewGrant({
      jobId: props.job.id,
      capabilityId: capability.id,
      review: {
        decision,
        connection_id: connectionId,
        allowed_tools: capability.requested_tools,
        ...(decision === 'approved' ? { tool_rules: draftRules(capability) } : {}),
      },
    })
    delete ruleDrafts[capability.id]
  } catch (reviewError) {
    error.value = errorMessage(reviewError, 'Unable to save the review')
  } finally {
    action.value = null
  }
}
</script>

<template>
  <div class="job-access-review">
    <div v-if="heading" class="job-review-heading">
      <div>
        <h3>Access review</h3>
        <p>
          This job asks for these bindings. Choose a connection for each binding, then approve it.
          <span class="review-links"
            ><RouterLink :to="workspacePath(`/jobs/${job.id}#skill`)" class="review-skill-link"
              >Read the skill first</RouterLink
            >
            ·
            <DocsLink
              :page="DocsPage.SecurityModel"
              section="who-grants-what"
              class="review-skill-link"
              >How access works</DocsLink
            ></span
          >
        </p>
      </div>
    </div>
    <PageNotice v-if="error" tone="error">{{ error }}</PageNotice>
    <div v-for="capability in job.capabilities" :key="capability.id" class="capability-review-row">
      <div class="capability-summary">
        <strong>{{ capability.binding }}</strong>
        <span
          >{{ kindLabel(capability.kind) }} ·
          {{ capability.required ? 'Required' : 'Optional' }}</span
        >
      </div>
      <Select
        v-if="matchingConnections(capability).length && app.can(Action.ReviewCapabilities)"
        class="connection-select"
        :model-value="selectedConnection(capability)"
        :options="matchingConnections(capability)"
        option-label="display_name"
        option-value="id"
        :aria-label="`Connection for ${capability.binding}`"
        @update:model-value="chooseConnection(capability.id, $event)"
      />
      <div v-else-if="!matchingConnections(capability).length" class="connection-required">
        <RouterLink
          v-if="app.can(Action.AddConnections)"
          :to="{
            path: workspacePath('/connections'),
            query: connectionSetupQuery(job, capability),
          }"
          class="secondary-action connection-setup-action"
          :title="`Create ${withArticle(kindLabel(capability.kind))} connection named ${capability.binding}`"
        >
          <AppIcon name="link-plus" /> Set up connection
        </RouterLink>
        <small v-else
          >Ask a workspace admin to add {{ withArticle(kindLabel(capability.kind)) }} connection
          named <code>{{ capability.binding }}</code>.</small
        >
      </div>
      <StatusPill
        :status="matchingConnections(capability).length ? capability.grant_status : 'unconfigured'"
        :label="
          matchingConnections(capability).length ? accessLabel(capability.grant_status) : undefined
        "
      />
      <div v-if="app.can(Action.ReviewCapabilities)" class="review-actions">
        <Button
          :label="capability.grant_status === 'approved' ? 'Revoke' : 'Deny'"
          severity="danger"
          text
          size="small"
          :loading="action === `denied-${capability.id}`"
          @click="reviewCapability(capability, 'denied')"
        />
        <!-- Nothing to approve until a connection exists. -->
        <Button
          v-if="reviewNeeded(capability) && matchingConnections(capability).length"
          :label="approveLabel(capability)"
          size="small"
          :disabled="!selectedConnection(capability) || capability.access?.ok === false"
          :title="
            selectedConnection(capability)
              ? 'Approve this connection and scope'
              : 'Set up a matching connection first'
          "
          :loading="action === `approved-${capability.id}`"
          @click="reviewCapability(capability, 'approved')"
        >
          <template #icon><AppIcon name="check" /></template>
        </Button>
      </div>
      <div class="capability-detail">
        <ul v-if="capability.requested_tools.length" class="capability-tools">
          <li v-for="tool in capability.requested_tools" :key="tool">
            <span class="capability-tool">
              <code
                ><template v-for="(part, index) in nameParts(tool)" :key="index"
                  >{{ part }}<wbr /></template
              ></code>
              <span v-if="mayChangeData(capability, tool)" class="mcp-flag"
                ><AppIcon name="alert-outline" />May change data</span
              >
            </span>
            <ToolRulesEditor
              v-if="
                capability.tool_inputs?.[tool] &&
                (app.can(Action.ReviewCapabilities) || draftRules(capability)[tool])
              "
              :tool="tool"
              :input="capability.tool_inputs[tool]"
              :rules="draftRules(capability)"
              :editable="app.can(Action.ReviewCapabilities)"
              @update:rules="ruleDrafts[capability.id] = $event"
            />
          </li>
        </ul>
        <small v-else-if="capability.kind === 'notification'"
          >Gets the job's report after each run.</small
        >
        <small v-else>No tool list. It can use the whole connection.</small>
        <small v-if="capability.access" :class="{ 'field-error': !capability.access?.ok }">{{
          capability.access?.text
        }}</small>
      </div>
    </div>
  </div>
</template>
