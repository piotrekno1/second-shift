<script setup lang="ts">
import Button from 'primevue/button'
import Select from 'primevue/select'
import { ref } from 'vue'
import AppIcon from '../components/AppIcon.vue'
import EmptyState from '../components/EmptyState.vue'
import ListRow from '../components/ListRow.vue'
import PageHeader from '../components/PageHeader.vue'
import PageNotice from '../components/PageNotice.vue'
import PanelHeader from '../components/PanelHeader.vue'
import RowMenu from '../components/RowMenu.vue'
import RunRow from '../components/RunRow.vue'
import StatusPill from '../components/StatusPill.vue'
import GallerySample from './gallery/GallerySample.vue'
import { dangerItems, menuItems, runs, statuses } from './gallery/samples'

// The shared components in every state they show, with sample data. Development builds only.
// Check here before writing new list, empty-state or notice markup.
const sections = [
  { id: 'list-row', label: 'ListRow' },
  { id: 'run-row', label: 'RunRow' },
  { id: 'empty-state', label: 'EmptyState' },
  { id: 'panel-header', label: 'PanelHeader' },
  { id: 'page-notice', label: 'PageNotice' },
  { id: 'row-menu', label: 'RowMenu' },
  { id: 'status', label: 'Status' },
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
              <template #status><StatusPill status="enabled" label="Enabled" /></template>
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
        title="Compact rows with actions"
        note="Settings lists. A row without a menu keeps its place, so buttons line up. On a phone they go under the title."
      >
        <section class="panel services-panel">
          <PanelHeader title="Connections" :count="3" />
          <div class="need-list">
            <article class="need">
              <ListRow class="need-row" compact>
                <template #lead>
                  <div class="row-glyph"><AppIcon name="github" /></div>
                </template>
                <div class="need-primary">
                  <strong class="connection-name">GitHub</strong>
                  <span>App installation · acme organization · 14 repositories</span>
                </div>
                <template #status><StatusPill status="connected" label="Connected" /></template>
                <template #actions>
                  <div class="need-actions">
                    <RowMenu
                      label="More actions for GitHub"
                      :items="menuItems"
                      :danger="dangerItems"
                    />
                  </div>
                </template>
              </ListRow>
            </article>
            <article class="need unavailable">
              <ListRow class="need-row" compact>
                <template #lead>
                  <div class="row-glyph"><AppIcon name="api" /></div>
                </template>
                <div class="need-primary">
                  <strong class="connection-name">Sentry</strong>
                  <span>Error tracker · Sentry</span>
                  <small class="expired">The token expired on 2 December.</small>
                </div>
                <template #status><StatusPill status="expired" label="Expired" /></template>
                <template #actions>
                  <div class="need-actions">
                    <Button label="Reconnect" size="small" />
                    <RowMenu label="More actions for Sentry" :items="[]" :danger="dangerItems" />
                  </div>
                </template>
              </ListRow>
            </article>
            <article class="need">
              <ListRow class="need-row" compact>
                <template #lead>
                  <div class="row-glyph"><AppIcon name="github" /></div>
                </template>
                <div class="need-primary">
                  <strong class="connection-name">GitHub tools</strong>
                  <span
                    >Let jobs read pull requests, commits and Actions runs. Each job reads only its
                    own repository.</span
                  >
                </div>
                <template #status><StatusPill status="pending" label="Off" /></template>
                <template #actions>
                  <div class="need-actions">
                    <Button label="Turn on" size="small" />
                  </div>
                </template>
              </ListRow>
            </article>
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
        note="The run number leads. Queued, running with a budget near its end, succeeded with files, failed, and canceled."
      >
        <section class="panel table-panel">
          <div class="data-list">
            <RunRow v-for="run in allRuns" :key="run.id" :run="run" />
          </div>
        </section>
      </GallerySample>
      <GallerySample
        title="Compact, as on the Overview"
        note="No usage or files. A failure replaces the repository."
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

    <section :id="sections[3].id" class="gallery-section">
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

    <section :id="sections[4].id" class="gallery-section">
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

    <section :id="sections[5].id" class="gallery-section">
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
      <GallerySample title="Buttons" note="Red text asks first. The solid red button confirms.">
        <div class="gallery-inline">
          <Button label="Revoke…" severity="danger" text size="small" />
          <Button label="Cancel" severity="secondary" text size="small" />
          <Button label="Revoke" severity="danger" size="small" />
        </div>
      </GallerySample>
    </section>

    <section :id="sections[6].id" class="gallery-section">
      <h2>Status</h2>
      <GallerySample title="StatusPill" note="A dot and a label. Colour never stands alone.">
        <div class="gallery-inline">
          <StatusPill v-for="status in statuses" :key="status" :status="status" />
          <StatusPill status="failed" label="Failing" />
        </div>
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
.gallery-cell {
  flex: 0 0 140px;
  color: var(--muted);
  font-size: var(--text-sm);
}
.gallery-inline {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}
</style>
