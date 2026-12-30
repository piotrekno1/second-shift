<script setup lang="ts">
import Button from 'primevue/button'
import Select from 'primevue/select'
import { ref } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import ConfirmButton from '../components/ConfirmButton.vue'
import ConfirmStrip from '../components/ConfirmStrip.vue'
import ConnectionDetails from '../components/ConnectionDetails.vue'
import ConnectionRow from '../components/ConnectionRow.vue'
import ConnectionToolsForm from '../components/ConnectionToolsForm.vue'
import CopyButton from '../components/CopyButton.vue'
import EmptyState from '../components/EmptyState.vue'
import FailureLabel from '../components/FailureLabel.vue'
import FilterChips from '../components/FilterChips.vue'
import FormFooter from '../components/FormFooter.vue'
import InlineNotice from '../components/InlineNotice.vue'
import ListRow from '../components/ListRow.vue'
import PageHeader from '../components/PageHeader.vue'
import PageNotice from '../components/PageNotice.vue'
import PanelHeader from '../components/PanelHeader.vue'
import RowMenu from '../components/RowMenu.vue'
import RunRow from '../components/RunRow.vue'
import SearchInput from '../components/SearchInput.vue'
import StatCard from '../components/StatCard.vue'
import ToolName from '../components/ToolName.vue'
import ToolPicker from '../components/ToolPicker.vue'
import ToolRulesEditor from '../components/ToolRulesEditor.vue'
import StatusPill from '../components/StatusPill.vue'
import type { ToolRules } from '../types'
import GallerySample from './gallery/GallerySample.vue'
import {
  accountWithoutApp,
  connected,
  extraScopes,
  githubAccounts,
  healthyToken,
  noAppAccess,
  ownerAccess,
  readOnlyAccess,
  approvedNeeds,
  apiOperations,
  customServer,
  mixedNeeds,
  otherKindNeeds,
  unmetNeeds,
  services,
} from './gallery/connections'
import { dangerItems, menuItems, requestedTools, runs, statuses } from './gallery/samples'

// The shared components in every state they show, with sample data. Development builds only.
// Check here before writing new list, empty-state or notice markup.
const sections = [
  { id: 'list-row', label: 'ListRow' },
  { id: 'run-row', label: 'RunRow' },
  { id: 'connection-row', label: 'ConnectionRow' },
  { id: 'empty-state', label: 'EmptyState' },
  { id: 'panel-header', label: 'PanelHeader' },
  { id: 'page-notice', label: 'PageNotice' },
  { id: 'row-menu', label: 'RowMenu' },
  { id: 'status', label: 'Status' },
  { id: 'tool-name', label: 'ToolName' },
  { id: 'copy-button', label: 'CopyButton' },
  { id: 'stat-card', label: 'StatCard' },
  { id: 'filters', label: 'Search and filters' },
  { id: 'form-footer', label: 'FormFooter' },
  { id: 'inline-notice', label: 'InlineNotice' },
]
const here = (id: string): { path: string; hash: string } => ({
  path: '/dev/components',
  hash: `#${id}`,
})
const roles = [
  { label: 'Owner', value: 'owner' },
  { label: 'Member', value: 'member' },
]
const role = ref('member')
const ownRole = ref('owner')
const dismissed = ref(false)
const pickedOperations = ref(['listCharges'])
const toolRules = ref<ToolRules>({ post_message: { channel: { type: 'fixed', value: '#ops' } } })
const search = ref('')
const longSearch = ref('weekly dependency report')
const jobState = ref('all')
const jobStates = [
  { value: 'all', label: 'All', count: 12 },
  { value: 'failing', label: 'Failing', count: 2 },
  { value: 'review', label: 'Needs approval', count: 0 },
]
const period = ref('7d')
const periods = [
  { value: '24h', label: '24 hours' },
  { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' },
]
const footers = [
  { title: 'ready' },
  { title: 'refused', error: 'The provider refused this key.' },
  { title: 'saving', saving: true },
]
const allRuns = Object.values(runs)
</script>

<template>
  <div class="page gallery-page">
    <PageHeader
      compact
      title="Components"
      description="Shared building blocks in every state, with sample data. Only development builds have this page."
    />
    <nav class="gallery-nav" aria-label="Components">
      <a v-for="section in sections" :key="section.id" :href="`#${section.id}`">{{
        section.label
      }}</a>
    </nav>

    <section :id="sections[0].id" class="gallery-section">
      <h2>ListRow</h2>
      <GallerySample
        title="Rows that open a page"
        note="Square icon for things. With a link, the whole row opens it and ends in a chevron."
      >
        <section class="panel table-panel">
          <div class="data-list">
            <ListRow :to="here('list-row')" label="Open Nightly docs drift check">
              <template #lead>
                <div class="row-glyph"><AppIcon name="calendar-clock-outline" /></div>
              </template>
              <span class="row-title"><strong>Nightly docs drift check</strong></span>
              <span class="row-meta">Uses github, slack</span>
              <template #cells><span class="row-cell gallery-cell">Daily at 02:00</span></template>
              <template #status><StatusPill status="enabled" /></template>
            </ListRow>
            <ListRow :to="here('list-row')" label="Open Triage new issues">
              <template #lead>
                <div class="row-glyph"><AppIcon name="calendar-clock-outline" /></div>
              </template>
              <span class="row-title"><strong>Triage new issues</strong></span>
              <span class="row-meta">Uses github</span>
              <template #cells><span class="row-cell gallery-cell">On webhook</span></template>
              <template #status><StatusPill status="failed" label="Failing" /></template>
            </ListRow>
            <ListRow :to="here('list-row')" label="Open a long job">
              <template #lead>
                <div class="row-glyph"><AppIcon name="calendar-clock-outline" /></div>
              </template>
              <span class="row-title"
                ><strong
                  >Weekly dependency report with a name long enough to be cut short</strong
                ></span
              >
              <span class="row-meta">acme/a-repository-with-a-long-name</span>
              <template #cells><span class="row-cell gallery-cell">No schedule</span></template>
              <template #status><StatusPill status="pending" label="Needs approval" /></template>
            </ListRow>
            <ListRow :to="here('list-row')" label="Open a paused job">
              <span class="row-title"><strong>No lead, paused</strong></span>
              <span class="row-meta">Without a lead the title starts at the edge.</span>
              <template #status><StatusPill status="canceled" label="Paused" /></template>
            </ListRow>
          </div>
        </section>
      </GallerySample>

      <GallerySample
        title="Inset rows for people"
        note="Round avatar for people. Remove… asks first, then turns into a solid button."
      >
        <section class="panel settings-members">
          <PanelHeader title="Members" :count="3" />
          <div class="data-list inset member-list">
            <ListRow compact>
              <template #lead><span class="avatar small">A</span></template>
              <span class="row-title">ada@example.com</span>
              <span class="row-meta">You</span>
              <template #actions>
                <Select
                  v-model="ownRole"
                  :options="roles"
                  option-label="label"
                  option-value="value"
                  aria-label="Role"
                  class="member-role"
                />
                <Button label="Leave…" severity="danger" text size="small" />
              </template>
            </ListRow>
            <ListRow compact>
              <template #lead><span class="avatar small">G</span></template>
              <span class="row-title">grace.hopper.with.a.long.address@example.com</span>
              <template #actions>
                <Select
                  v-model="role"
                  :options="roles"
                  option-label="label"
                  option-value="value"
                  aria-label="Role"
                  class="member-role"
                />
                <Button label="Remove…" severity="danger" text size="small" />
              </template>
            </ListRow>
            <ListRow compact>
              <template #lead><span class="avatar small">L</span></template>
              <span class="row-title">linus@example.com</span>
              <template #actions>
                <Select
                  v-model="role"
                  :options="roles"
                  option-label="label"
                  option-value="value"
                  aria-label="Role"
                  class="member-role"
                />
                <Button label="Remove" severity="danger" size="small" />
              </template>
            </ListRow>
          </div>
        </section>
      </GallerySample>

      <GallerySample
        title="Inset rows, read only"
        note="Without the right to manage, each person shows their role."
      >
        <section class="panel settings-members">
          <PanelHeader title="Members" :count="2" />
          <div class="data-list inset member-list">
            <ListRow compact>
              <template #lead><span class="avatar small">A</span></template>
              <span class="row-title">ada@example.com</span>
              <template #status><span class="status-pill">Owner</span></template>
            </ListRow>
            <ListRow compact>
              <template #lead><span class="avatar small">G</span></template>
              <span class="row-title">grace.hopper.with.a.long.address@example.com</span>
              <span class="row-meta">You</span>
              <template #status><span class="status-pill">Member</span></template>
            </ListRow>
          </div>
        </section>
      </GallerySample>
    </section>

    <section :id="sections[1].id" class="gallery-section">
      <h2>RunRow</h2>
      <GallerySample
        title="Runs list"
        note="The run number leads, then what came out. Queued, running, succeeded with files, a pull request review, failed, and canceled."
      >
        <section class="panel table-panel">
          <div class="data-list">
            <RunRow v-for="run in allRuns" :key="run.id" :run="run" />
          </div>
        </section>
      </GallerySample>
      <GallerySample
        title="Compact, as on the Overview"
        note="No usage or files. The result or failure replaces the repository."
      >
        <section class="panel list-panel">
          <PanelHeader title="Recent runs"><a href="#run-row">All runs</a></PanelHeader>
          <div class="data-list">
            <RunRow v-for="run in allRuns" :key="run.id" :run="run" compact />
          </div>
        </section>
      </GallerySample>
      <GallerySample
        title="On a job's page"
        note="Without the job column. The time takes its place."
      >
        <section class="panel list-panel">
          <PanelHeader title="Runs" />
          <div class="data-list">
            <RunRow v-for="run in allRuns" :key="run.id" :run="run" :show-job="false" />
          </div>
        </section>
      </GallerySample>
    </section>

    <section :id="sections[2].id" class="gallery-section">
      <h2>ConnectionRow</h2>
      <GallerySample
        title="Working and broken"
        note="The name opens the details. The button is the one fix, and the rest is in the menu. Connected, check failed, delivery failed, expired, disconnected, a run's call failed, and two nothing has tried yet."
      >
        <section class="panel services-panel">
          <PanelHeader title="Connections" :count="services.length + 1" />
          <div class="need-list">
            <ConnectionRow :connection="connected" :access="ownerAccess" :needs="approvedNeeds" />
            <ConnectionRow
              v-for="item in services"
              :key="item.id"
              :connection="item"
              :access="ownerAccess"
            />
          </div>
        </section>
      </GallerySample>
      <GallerySample
        title="What jobs ask for"
        note="Waiting for an owner, with a tool that may change data. Missing a tool a job asks for, blocking a job that asks for another kind of connection, and disconnected while jobs use it."
      >
        <section class="panel services-panel">
          <PanelHeader title="Connections" :count="4" />
          <div class="need-list">
            <ConnectionRow
              :connection="customServer"
              :access="ownerAccess"
              :needs="mixedNeeds"
              can-review
            />
            <ConnectionRow :connection="connected" :access="ownerAccess" :needs="unmetNeeds" />
            <ConnectionRow :connection="connected" :access="ownerAccess" :needs="otherKindNeeds" />
            <ConnectionRow :connection="services[3]!" :access="ownerAccess" :needs="mixedNeeds" />
          </div>
        </section>
      </GallerySample>
      <GallerySample
        title="Details"
        note="ConnectionDetails opens under the row. It holds what the row leaves out."
      >
        <section class="panel services-panel">
          <div class="need-list"><ConnectionDetails :connection="customServer" /></div>
        </section>
      </GallerySample>
      <GallerySample
        title="Choosing tools"
        note="ConnectionToolsForm is the last step of connecting. ToolPicker is also in the edit forms. Tools jobs ask for come first."
      >
        <section class="panel services-panel">
          <ConnectionToolsForm :connection="customServer" :requested="['create_issue']" />
        </section>
        <section class="panel services-panel need-setup">
          <ToolPicker v-model="pickedOperations" :tools="apiOperations" operations />
        </section>
      </GallerySample>
      <GallerySample
        title="GitHub accounts"
        note="Working, token expiring soon, token expired, access missing, and a server without a GitHub App."
      >
        <section class="panel services-panel">
          <PanelHeader title="Connections" :count="githubAccounts.length + 1" />
          <div class="need-list">
            <ConnectionRow
              v-for="item in githubAccounts"
              :key="item.connection.id"
              :connection="item.connection"
              :access="ownerAccess"
              :repositories="item.repositories"
            />
            <ConnectionRow :connection="accountWithoutApp" :access="noAppAccess" />
          </div>
        </section>
      </GallerySample>
      <GallerySample
        title="Extra scopes"
        note="Grey when the owner granted them at sign-in. Amber when a token refresh added them."
      >
        <section class="panel services-panel">
          <PanelHeader title="Connections" :count="extraScopes.length" />
          <div class="need-list">
            <ConnectionRow
              v-for="item in extraScopes"
              :key="item.id"
              :connection="item"
              :access="ownerAccess"
            />
          </div>
        </section>
      </GallerySample>
      <GallerySample
        title="Asking first, and the answer"
        note="The question opens under the row. A notice about the row takes the place of its last check."
      >
        <section class="panel services-panel">
          <PanelHeader title="Connections" :count="5" />
          <div class="need-list">
            <ConnectionRow :connection="connected" :access="ownerAccess" confirming="disconnect" />
            <ConnectionRow
              :connection="healthyToken"
              :access="ownerAccess"
              :repositories="['ada/notes']"
              confirming="disconnect"
            />
            <ConnectionRow :connection="services[3]!" :access="ownerAccess" confirming="delete" />
            <ConnectionRow
              :connection="connected"
              :access="ownerAccess"
              :notice="{ ok: true, text: 'Saved Sentry. 8 tools enabled.' }"
            />
            <ConnectionRow
              :connection="connected"
              :access="ownerAccess"
              :notice="{ ok: false, text: 'Unable to disconnect.' }"
            />
          </div>
        </section>
      </GallerySample>
      <GallerySample
        title="Read only"
        note="Without the right to manage connections there is no button and no menu."
      >
        <section class="panel services-panel">
          <PanelHeader title="Connections" :count="2" />
          <div class="need-list">
            <ConnectionRow
              :connection="connected"
              :access="readOnlyAccess"
              :needs="approvedNeeds"
            />
            <ConnectionRow :connection="services[2]!" :access="readOnlyAccess" />
          </div>
        </section>
      </GallerySample>
    </section>

    <section :id="sections[3].id" class="gallery-section">
      <h2>EmptyState</h2>
      <GallerySample
        title="Inside a panel, with a next step"
        note="Use the page's own word and say what to do next."
      >
        <section class="panel list-panel">
          <PanelHeader title="Jobs" />
          <EmptyState
            icon="calendar-clock-outline"
            title="No jobs yet"
            text="Add a .secondshift.yaml to a repository to create one."
          >
            <a href="#empty-state" class="detail-link"
              >Add a repository <AppIcon name="arrow-right"
            /></a>
          </EmptyState>
        </section>
      </GallerySample>
      <GallerySample title="No results for a filter">
        <section class="panel table-panel">
          <EmptyState icon="filter-remove-outline" title="No runs match these filters">
            <Button label="Clear filters" severity="secondary" text size="small" />
          </EmptyState>
        </section>
      </GallerySample>
      <GallerySample title="Its own panel, and loading">
        <EmptyState
          panel
          icon="weather-night"
          title="No runs yet"
          text="Runs appear here when a job starts."
        />
        <EmptyState panel icon="loading" title="Loading runs" />
      </GallerySample>
    </section>

    <section :id="sections[4].id" class="gallery-section">
      <h2>PanelHeader</h2>
      <GallerySample title="Title, count, line and actions">
        <section class="panel list-panel">
          <PanelHeader title="Upcoming" />
        </section>
        <section class="panel list-panel">
          <PanelHeader title="Jobs" :count="12" description="Jobs this repository defines.">
            <a href="#panel-header">All jobs</a>
          </PanelHeader>
        </section>
        <section class="panel list-panel">
          <PanelHeader title="Access">
            <template #title><StatusPill status="pending" label="2 waiting" /></template>
            <template #description>
              <p>Bindings come from <code>.secondshift.yaml</code>. Approve each one once.</p>
            </template>
            <Button label="Approve all" size="small" />
          </PanelHeader>
        </section>
      </GallerySample>
    </section>

    <section :id="sections[5].id" class="gallery-section">
      <h2>PageNotice</h2>
      <GallerySample title="Tones" note="Errors are announced at once. The rest are polite.">
        <PageNotice tone="error">Could not load runs. The server did not answer.</PageNotice>
        <PageNotice tone="warning"
          >This job runs with a subscription login that expires in 3 days.</PageNotice
        >
        <PageNotice tone="success">Saved. The next run uses the new schedule.</PageNotice>
      </GallerySample>
      <GallerySample title="With an action, and dismissible">
        <PageNotice tone="error"
          >The agent token was rejected.
          <template #actions
            ><Button label="Try again" size="small" severity="secondary"
          /></template>
        </PageNotice>
        <PageNotice v-if="!dismissed" tone="success" dismissible @close="dismissed = true"
          >Invite sent to grace@example.com.</PageNotice
        >
        <Button
          v-else
          label="Show the dismissed notice"
          text
          size="small"
          @click="dismissed = false"
        />
      </GallerySample>
      <GallerySample
        title="Floating"
        note="On a page it sits in the bottom right corner, so the rows under the pointer stay put."
      >
        <PageNotice tone="success" floating dismissible
          >Run #412 started.
          <template #actions
            ><a href="#page-notice" class="detail-link">View run <AppIcon name="arrow-right" /></a
          ></template>
        </PageNotice>
      </GallerySample>
    </section>

    <section :id="sections[6].id" class="gallery-section">
      <h2>RowMenu and destructive actions</h2>
      <GallerySample
        title="Menu"
        note="Destructive items come last, in red, under a separator. An ellipsis means it asks first."
      >
        <div class="gallery-inline">
          <RowMenu label="Edit and remove" :items="menuItems" :danger="dangerItems" />
          <RowMenu label="Only safe items" :items="menuItems" />
          <RowMenu label="Only remove" :items="[]" :danger="dangerItems" />
        </div>
      </GallerySample>
      <GallerySample
        title="ConfirmButton"
        note="Asks once more in its own place. Only one asks at a time. The first button is grey when nothing is deleted."
      >
        <div class="gallery-inline">
          <ConfirmButton label="Revoke…" action="Revoke link" />
          <ConfirmButton label="Remove…" action="Remove" cancel-label="Cancel" />
          <ConfirmButton label="Rotate secret…" action="Rotate secret" severity="secondary" />
        </div>
      </GallerySample>
      <GallerySample
        title="ConfirmStrip"
        note="Asks under a row, and says what will happen. Waiting for an answer, and working."
      >
        <ConfirmStrip action="Disconnect"
          >Disconnecting discards the stored key. Jobs stop running until you reconnect it or choose
          another.</ConfirmStrip
        >
        <ConfirmStrip action="Delete" loading
          >Deleting removes this provider for good.</ConfirmStrip
        >
      </GallerySample>
    </section>

    <section :id="sections[7].id" class="gallery-section">
      <h2>Status</h2>
      <GallerySample title="StatusPill" note="A dot and a label. Colour never stands alone.">
        <div class="gallery-inline">
          <StatusPill v-for="status in statuses" :key="status" :status="status" />
          <StatusPill status="failed" label="Failing" />
        </div>
      </GallerySample>
      <GallerySample
        title="FailureLabel"
        note="Why a run stopped: it failed, or someone canceled it."
      >
        <div class="gallery-inline">
          <FailureLabel label="Connection" />
          <FailureLabel label="Canceled" canceled />
        </div>
      </GallerySample>
    </section>

    <section :id="sections[8].id" class="gallery-section">
      <h2>ToolName</h2>
      <GallerySample
        title="In the access review"
        note="A tool that may change data, with a restriction, one that only reads, and a long name with nowhere to break."
      >
        <ul class="capability-tools">
          <li v-for="tool in requestedTools" :key="tool.name">
            <ToolName :name="tool.name" :may-change-data="tool.mayChangeData" />
            <ToolRulesEditor
              v-model:rules="toolRules"
              :tool="tool.name"
              :input="tool.input"
              editable
            />
          </li>
        </ul>
      </GallerySample>
    </section>

    <section :id="sections[9].id" class="gallery-section">
      <h2>CopyButton</h2>
      <GallerySample
        title="With a label"
        note="Ready, copied and refused by the browser. Only the first one works. It goes back after a moment."
      >
        <div class="gallery-inline">
          <CopyButton value="Sample" label="Copy link" severity="secondary" size="small" />
          <CopyButton value="Sample" inert state="copied" severity="secondary" size="small" />
          <CopyButton value="Sample" inert state="failed" severity="secondary" size="small" />
        </div>
      </GallerySample>
      <GallerySample
        title="Plain, beside a value"
        note="Only the icon, with its label as the tooltip. A slot adds text, as for a setting's name."
      >
        <div class="gallery-inline">
          <CopyButton plain class="copy-button" value="Sample" label="Copy path" />
          <CopyButton plain class="copy-button" value="Sample" inert state="copied" />
          <CopyButton plain class="copy-button" value="Sample" inert state="failed" />
          <CopyButton plain class="env-chip" value="SECONDSHIFT_ENV" label="Copy SECONDSHIFT_ENV"
            ><span>SECONDSHIFT_ENV</span></CopyButton
          >
        </div>
      </GallerySample>
    </section>

    <section :id="sections[10].id" class="gallery-section">
      <h2>StatCard</h2>
      <GallerySample
        title="In a grid"
        note="Danger, a change against the last period, a good change, and one that opens nothing."
      >
        <section class="stats-grid">
          <StatCard
            label="Needs attention"
            :value="2"
            detail="Failing jobs"
            tone="danger"
            :to="here('stat-card')"
          />
          <StatCard
            label="Runs"
            :value="148"
            delta="↑ 12%"
            detail="vs previous week"
            :to="here('stat-card')"
          />
          <StatCard
            label="Model spend"
            value="$18.40"
            delta="↓ 8%"
            good
            detail="vs previous week"
            :to="here('stat-card')"
          />
          <StatCard label="Active jobs" :value="9" detail="Across 4 repositories" />
        </section>
      </GallerySample>
    </section>

    <section :id="sections[11].id" class="gallery-section">
      <h2>Search and filters</h2>
      <GallerySample title="SearchInput" note="Empty and filled. Escape clears it.">
        <div class="list-toolbar">
          <SearchInput v-model="search" placeholder="Search jobs" />
        </div>
        <div class="list-toolbar">
          <SearchInput v-model="longSearch" placeholder="Search jobs" />
        </div>
      </GallerySample>
      <GallerySample title="FilterChips" note="With counts, zero included, and without.">
        <section class="panel table-panel">
          <div class="list-head">
            <FilterChips v-model="jobState" :options="jobStates" label="Job state" />
          </div>
        </section>
        <section class="panel table-panel">
          <div class="list-head">
            <FilterChips v-model="period" :options="periods" label="Period" />
          </div>
        </section>
      </GallerySample>
    </section>

    <section :id="sections[12].id" class="gallery-section">
      <h2>FormFooter</h2>
      <GallerySample
        title="Ready, refused and saving"
        note="Ends a form in a setup panel. Cancel is off while saving, because the save would still go through."
      >
        <section v-for="state in footers" :key="state.title" class="panel">
          <div class="need-setup">
            <form class="need-setup-fields" @submit.prevent>
              <FormFooter
                submit-label="Connect and check"
                icon="check"
                :error="state.error"
                :saving="state.saving"
                ><AppIcon name="lock-outline" /> The key is encrypted at rest and never shown
                again.</FormFooter
              >
            </form>
          </div>
        </section>
      </GallerySample>
    </section>

    <section :id="sections[13].id" class="gallery-section">
      <h2>InlineNotice</h2>
      <GallerySample
        title="In a form"
        note="One line about the form or row it sits in. PageNotice is the one for a whole page."
      >
        <div class="gallery-notices">
          <InlineNotice quiet>GitHub refused this token.</InlineNotice>
          <InlineNotice tone="warning" quiet
            >Use a personal plan only in a workspace you use alone. Running your team’s jobs on it
            can break your provider’s terms.</InlineNotice
          >
          <InlineNotice tone="success" quiet>Test report delivered.</InlineNotice>
        </div>
      </GallerySample>
      <GallerySample title="Under a row" note="Lines up with the row's text.">
        <section class="panel">
          <article class="need">
            <ListRow class="need-row" compact>
              <template #lead>
                <div class="row-glyph"><AppIcon name="server-network" /></div>
              </template>
              <div class="need-primary">
                <strong>Sentry</strong><span>MCP server · 5 tools</span>
              </div>
            </ListRow>
            <InlineNotice row quiet>The server refused the token.</InlineNotice>
          </article>
        </section>
      </GallerySample>
    </section>
  </div>
</template>

<style scoped>
/* Without the sidebar, room for a full page column and the phone copy beside it. */
.gallery-page {
  width: min(1528px, 100%);
}
.gallery-nav {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-bottom: 24px;
  font-size: var(--text-sm);
}
.gallery-section {
  scroll-margin-top: 16px;
}
.gallery-section > h2 {
  margin: 8px 0 16px;
  padding-top: 16px;
  border-top: 1px solid var(--white-8);
  font-size: var(--text-lg);
}
.gallery-section .panel + .panel,
.gallery-section .empty-state + .empty-state {
  margin-top: 12px;
}
/* The stats grid follows the screen's width, so the narrow copy sets its phone layout here. */
.gallery-page :deep(.gallery-frame.phone .stats-grid) {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.gallery-page :deep(.gallery-frame.phone .stat-card) {
  padding: 12px 14px;
}
.gallery-cell {
  flex: 0 0 140px;
  color: var(--muted);
  font-size: var(--text-sm);
}
.gallery-notices {
  display: grid;
  gap: 12px;
}
.gallery-inline {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}
</style>
