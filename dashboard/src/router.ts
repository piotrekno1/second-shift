import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'

import { api, data } from './services/api'
import {
  currentWorkspace,
  setCurrentWorkspace,
  workspacePage,
  workspacePath,
} from './services/workspace'

import AccountView from './views/AccountView.vue'
import AddRepositoryView from './views/AddRepositoryView.vue'
import ConnectionsView from './views/ConnectionsView.vue'
import JobsView from './views/JobsView.vue'
import ModelsView from './views/ModelsView.vue'
import JobDetailView from './views/JobDetailView.vue'
import NotFoundView from './views/NotFoundView.vue'
import OverviewView from './views/OverviewView.vue'
import RepositoriesView from './views/RepositoriesView.vue'
import RepositoryDetailView from './views/RepositoryDetailView.vue'
import RunDetailView from './views/RunDetailView.vue'
import RunFileView from './views/RunFileView.vue'
import RunsView from './views/RunsView.vue'
import SettingsView from './views/SettingsView.vue'
import SpendView from './views/SpendView.vue'
import TryView from './views/TryView.vue'
import ExploreView from './views/ExploreView.vue'

declare module 'vue-router' {
  interface RouteMeta {
    // The page draws its own frame: no sidebar, and no session needed.
    bare?: boolean
    // A workspace page's address without its workspace, like an old link.
    withoutWorkspace?: boolean
  }
}

// The pages of one workspace, each at /w/<slug>/<path>.
const workspacePages: RouteRecordRaw[] = [
  { path: '', component: OverviewView },
  { path: 'repositories', component: RepositoriesView },
  { path: 'repositories/new', component: AddRepositoryView },
  { path: 'repositories/:id(\\d+)', component: RepositoryDetailView },
  { path: 'jobs', component: JobsView },
  { path: 'jobs/:id(\\d+)', component: JobDetailView },
  { path: 'runs', component: RunsView },
  { path: 'runs/:id(\\d+)', component: RunDetailView },
  { path: 'runs/:id(\\d+)/files/:name(input|output)', component: RunFileView },
  { path: 'spend', component: SpendView },
  { path: 'models', component: ModelsView },
  { path: 'connections', component: ConnectionsView },
  { path: 'settings', component: SettingsView },
]

const router = createRouter({
  history: createWebHistory(),
  routes: [
    // Signing in happens on the server's pages. Old links still land home.
    { path: '/login', redirect: '/' },
    { path: '/w/:workspace', children: workspacePages },
    // The same pages without a workspace, as in links from before workspaces
    // were in the address. The guard below opens them in one.
    ...workspacePages.map((page) => ({
      ...page,
      path: `/${page.path}`,
      meta: { withoutWorkspace: true },
    })),
    { path: '/account', component: AccountView },
    // A link from a skill's page: /try?repository=owner/name&path=…/SKILL.md&ref=…
    { path: '/explore', component: ExploreView },
    { path: '/try', component: TryView },
    // The shared components in every state. Production builds leave the page out.
    ...(import.meta.env.DEV
      ? [
          {
            path: '/dev/components',
            component: () => import('./views/ComponentGalleryView.vue'),
            meta: { bare: true },
          },
        ]
      : []),
    // Ids are numbers, so /runs/abc lands here instead of asking the server.
    { path: '/:unknown(.*)*', component: NotFoundView },
  ],
  scrollBehavior(to, from, savedPosition) {
    if (savedPosition) return savedPosition
    if (to.hash) return { el: to.hash, top: 16, behavior: 'smooth' }
    // Filter changes replace the query on the same page. Keep the reader's place.
    if (to.path === from.path) return false
    // Connections scrolls to the row a link names. Going to the top would undo that.
    const page = workspacePage(to.path)
    if (page === '/connections' && to.query.binding) return false
    if (page === '/models' && (to.query.connection || to.query.login)) return false
    return { top: 0 }
  },
})

/** The workspace the person used last, or null without one or a session. */
async function lastUsedWorkspace(): Promise<string | null> {
  try {
    return (await data(api.GET('/api/me'))).workspace_slug
  } catch {
    // Signing in is the app's to handle once the page loads.
    return null
  }
}

router.beforeEach(async (to) => {
  if (to.meta.withoutWorkspace) {
    // This tab's workspace, else the last one used. With none, the page asks
    // the person to create or join one.
    const slug = currentWorkspace() ?? (await lastUsedWorkspace())
    if (!slug) return true
    return { path: workspacePath(to.path, slug), query: to.query, hash: to.hash, replace: true }
  }
  const slug = typeof to.params.workspace === 'string' ? to.params.workspace : null
  if (!slug) return true
  if (currentWorkspace() && slug !== currentWorkspace()) {
    // Another workspace loads fresh, so nothing cached from this one shows.
    window.location.assign(to.fullPath)
    return false
  }
  setCurrentWorkspace(slug)
  return true
})

export default router
