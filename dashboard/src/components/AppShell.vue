<script setup lang="ts">
import AppIcon from './AppIcon.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Menu from 'primevue/menu'
import Dialog from 'primevue/dialog'
import AgentTokenSetup from './AgentTokenSetup.vue'
import { useAgentConnectionStore } from '../stores/agentConnection'
import type { MenuItem } from 'primevue/menuitem'
import { signOut } from '../services/api'
import { workspacePage, workspacePath } from '../services/workspace'
import { DOCS_HOME_URL } from '../utils/docs'
import { SIGN_IN_PATH } from '../utils/signIn'
import { sidebarNotes } from '../utils/readiness'
import { useAppStore } from '../stores/app'
import { DRAWER_QUERY, RAIL_QUERY, useMediaQuery } from '../composables/useMediaQuery'
import InvitePrompt from './InvitePrompt.vue'
import ShiftStatus from './ShiftStatus.vue'
import WorkspaceSwitcher from './WorkspaceSwitcher.vue'

const agentConnection = useAgentConnectionStore()
const creatingAgentToken = ref(false)
const route = useRoute()
const router = useRouter()
const app = useAppStore()
const mobileOpen = ref(false)
const drawer = useMediaQuery(DRAWER_QUERY)
const rail = useMediaQuery(RAIL_QUERY)
const sidebar = ref<HTMLElement | null>(null)
const menuButton = ref<HTMLButtonElement | null>(null)

// A note's dot says how bad it is: danger when something is broken, warning when it waits on you.
interface NavItem {
  label: string
  to: string
  icon: string
  note: string
  tone?: 'warning' | 'danger'
  /** Other paths that belong to this section, such as /try under Explore. */
  also?: string[]
}

// Something waiting on the reader is said in words, so "1" is never read as a total.
// During first-time setup the Overview checklist says what to do, so these stay empty.
const notes = computed(() =>
  sidebarNotes({
    inSetup: app.setupChecklist !== null,
    jobsAwaitingApproval: app.jobsAwaitingApproval,
    brokenConnections: app.brokenConnections,
    bindingsToSetUp: app.bindingsToSetUp,
    execution: app.overview?.execution,
  }),
)

// Day-to-day pages first, then the ones you set up once.
const groups = computed<{ label: string; items: NavItem[] }[]>(() => [
  {
    label: 'Operate',
    items: [
      { label: 'Overview', to: workspacePath('/'), icon: 'view-dashboard-outline', note: '' },
      // Before anyone has a skill, Explore is where they start, so it comes first.
      { label: 'Explore', to: '/explore', icon: 'compass', note: '', also: ['/try'] },
      {
        label: 'Repositories',
        to: workspacePath('/repositories'),
        icon: 'source-repository',
        note: '',
      },
      {
        label: 'Jobs',
        to: workspacePath('/jobs'),
        icon: 'calendar-clock-outline',
        note: notes.value.jobs?.text ?? '',
        tone: notes.value.jobs?.tone,
      },
      { label: 'Runs', to: workspacePath('/runs'), icon: 'play-circle-outline', note: '' },
      { label: 'Spend', to: workspacePath('/spend'), icon: 'currency-usd', note: '' },
    ],
  },
  {
    label: 'Setup',
    items: [
      {
        label: 'Models',
        to: workspacePath('/models'),
        icon: 'creation-outline',
        note: notes.value.models?.text ?? '',
        tone: notes.value.models?.tone,
      },
      {
        label: 'Connections',
        to: workspacePath('/connections'),
        icon: 'connection',
        note: notes.value.connections?.text ?? '',
        tone: notes.value.connections?.tone,
      },
      { label: 'Settings', to: workspacePath('/settings'), icon: 'cog-outline', note: '' },
    ],
  },
])

// The section a page belongs to, so /runs/12 still marks Runs.
const current = computed(() => {
  const page = workspacePage(route.path)
  return groups.value
    .flatMap((group) => group.items)
    .find((item) => {
      const itemPage = workspacePage(item.to)
      return itemPage === '/'
        ? page === '/'
        : [itemPage, ...(item.also ?? [])].some(
            (path) => page === path || page.startsWith(`${path}/`),
          )
    })
})

// The drawer on small screens closes on navigation, on Escape and on a tap outside it.
// It also closes when the window grows past the drawer layout.
watch(
  () => route.fullPath,
  () => {
    mobileOpen.value = false
  },
)
watch(drawer, (isDrawer) => {
  if (!isDrawer) mobileOpen.value = false
})
// Opening the drawer moves focus into it, so the keyboard lands on the links.
watch(mobileOpen, async (open) => {
  if (!open) return
  await nextTick()
  sidebar.value?.querySelector<HTMLElement>('nav a')?.focus()
})
function closeOnEscape(event: KeyboardEvent): void {
  if (event.key !== 'Escape' || !mobileOpen.value) return
  mobileOpen.value = false
  menuButton.value?.focus()
}
onMounted(() => window.addEventListener('keydown', closeOnEscape))
onBeforeUnmount(() => window.removeEventListener('keydown', closeOnEscape))

// The rail shows icons only, so each link names itself on hover.
function railTitle(item: NavItem): string | undefined {
  if (!rail.value) return undefined
  return item.note ? `${item.label}: ${item.note}` : item.label
}

const initial = computed(() => (app.user?.email ?? 'S').slice(0, 1).toUpperCase())
// The part before the @ reads as a name. The full address is in the menu.
const accountName = computed(() => (app.user?.email ?? '').split('@')[0] || 'Account')
const accountMenu = ref<InstanceType<typeof Menu> | null>(null)
const accountOpen = ref(false)
const accountItems = computed<MenuItem[]>(() => [
  { label: 'API tokens', appIcon: 'key-variant', command: () => void router.push('/account') },
  { label: 'Docs', appIcon: 'book-open-variant-outline', url: DOCS_HOME_URL, target: '_blank' },
  {
    label: 'Sign out',
    appIcon: 'logout',
    disabled: signingOut.value,
    command: () => void handleSignOut(),
  },
])
const signingOut = ref(false)

async function handleSignOut(): Promise<void> {
  signingOut.value = true
  try {
    await signOut()
    // A full reload drops all in-memory workspace data with the session.
    window.location.assign(SIGN_IN_PATH)
  } catch {
    signingOut.value = false
  }
}
</script>

<template>
  <div class="app-shell">
    <header class="mobile-bar">
      <RouterLink :to="workspacePath('/')" class="mobile-brand"
        ><img src="/secondshift-mark.svg" alt="" /><strong>{{
          app.user?.workspace_name ?? 'SecondShift'
        }}</strong></RouterLink
      >
      <button
        ref="menuButton"
        class="mobile-menu"
        type="button"
        :aria-label="mobileOpen ? 'Close navigation' : 'Open navigation'"
        :aria-expanded="mobileOpen"
        aria-controls="sidebar"
        @click="mobileOpen = !mobileOpen"
      >
        <AppIcon :name="mobileOpen ? 'close' : 'menu'" />
      </button>
    </header>
    <Transition name="backdrop">
      <div
        v-if="mobileOpen"
        class="mobile-backdrop"
        aria-hidden="true"
        @click="mobileOpen = false"
      />
    </Transition>
    <!-- A closed drawer is off screen, so it is inert: Tab skips its links. -->
    <aside
      id="sidebar"
      ref="sidebar"
      class="sidebar"
      :class="{ open: mobileOpen }"
      :inert="drawer && !mobileOpen"
    >
      <WorkspaceSwitcher />

      <nav aria-label="Primary navigation">
        <section v-for="group in groups" :key="group.label" class="nav-group">
          <h2 class="nav-label">{{ group.label }}</h2>
          <RouterLink
            v-for="item in group.items"
            :key="item.to"
            :to="item.to"
            :class="{ active: current?.to === item.to }"
            :aria-current="current?.to === item.to ? 'page' : undefined"
            :title="railTitle(item)"
            @click="mobileOpen = false"
          >
            <AppIcon :name="item.icon" />
            <span>{{ item.label }}</span>
            <small v-if="item.note" class="nav-note" :class="item.tone">{{ item.note }}</small>
          </RouterLink>
        </section>
      </nav>

      <div class="sidebar-foot">
        <ShiftStatus />
        <button
          type="button"
          class="account"
          :class="{ 'is-open': accountOpen }"
          aria-haspopup="menu"
          :aria-expanded="accountOpen"
          aria-controls="account-menu"
          :title="app.user?.email"
          @click="accountMenu?.toggle($event)"
        >
          <span class="avatar">{{ initial }}</span>
          <span class="account-name">{{ accountName }}</span>
          <AppIcon name="unfold-more-horizontal" />
        </button>
        <Menu
          id="account-menu"
          ref="accountMenu"
          :model="accountItems"
          popup
          class="row-menu account-menu"
          @show="accountOpen = true"
          @hide="accountOpen = false"
        >
          <template #start
            ><div class="account-menu-heading">
              Signed in as<strong>{{ app.user?.email }}</strong>
            </div></template
          >
          <template #item="{ item, props }">
            <a
              v-bind="props.action"
              :href="item.url"
              :target="item.target"
              :rel="item.url ? 'noopener noreferrer' : undefined"
              class="row-menu-item"
              ><AppIcon :name="item.appIcon" /> {{ item.label }}</a
            >
          </template>
        </Menu>
      </div>
    </aside>
    <Dialog
      v-model:visible="agentConnection.visible"
      modal
      header="Create API token"
      class="agent-dialog"
      :draggable="false"
      :closable="!creatingAgentToken"
      :close-on-escape="!creatingAgentToken"
    >
      <AgentTokenSetup v-if="agentConnection.visible" @busy="creatingAgentToken = $event" />
    </Dialog>
    <main>
      <InvitePrompt />
      <slot />
    </main>
  </div>
</template>
