import { createRouter, createWebHistory } from 'vue-router'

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
  }
}

export default createRouter({
  history: createWebHistory(),
  routes: [
    // Signing in happens on the server's pages. Old links still land home.
    { path: '/login', redirect: '/' },
    { path: '/', component: OverviewView },
    { path: '/repositories', component: RepositoriesView },
    { path: '/repositories/new', component: AddRepositoryView },
    { path: '/repositories/:id(\\d+)', component: RepositoryDetailView },
    { path: '/jobs', component: JobsView },
    { path: '/jobs/:id(\\d+)', component: JobDetailView },
    { path: '/runs', component: RunsView },
    { path: '/runs/:id(\\d+)', component: RunDetailView },
    { path: '/runs/:id(\\d+)/files/:name(input|output)', component: RunFileView },
    { path: '/spend', component: SpendView },
    { path: '/models', component: ModelsView },
    { path: '/connections', component: ConnectionsView },
    { path: '/settings', component: SettingsView },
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
    if (to.path === '/connections' && to.query.binding) return false
    if (to.path === '/models' && (to.query.connection || to.query.login)) return false
    return { top: 0 }
  },
})
