<script setup lang="ts">
import { watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppShell from './components/AppShell.vue'
import { useAppStore } from './stores/app'
import NoWorkspaceView from './views/NoWorkspaceView.vue'

const app = useAppStore()
const route = useRoute()
const router = useRouter()

// A bare page, like the component gallery, needs no session. The app signs in
// and loads on the first page that does, which may come after a bare one.
let started = false
void router.isReady().then(() =>
  watch(
    () => route.meta.bare,
    (bare) => {
      if (bare || started) return
      started = true
      void app.initialize()
    },
    { immediate: true },
  ),
)
</script>

<template>
  <!-- Bare pages draw their own frame, without the sidebar or a session. -->
  <RouterView v-if="route.meta.bare" />
  <!-- Signed-out visitors stay here while they are sent to the sign-in page. -->
  <div v-else-if="app.initializing || !app.authenticated" class="boot-screen">
    <img src="/secondshift-mark.svg" alt="" class="boot-mark" />
    <img src="/secondshift-wordmark.svg" alt="SecondShift" class="boot-wordmark" />
    <span>{{ app.error ?? 'Starting the shift…' }}</span>
    <!-- A full load, so the address no longer names the missing workspace. -->
    <a v-if="app.workspaceMissing" href="/" class="primary-action">Open your workspace</a>
  </div>
  <NoWorkspaceView v-else-if="!app.user?.workspace_slug" />
  <AppShell v-else>
    <RouterView />
  </AppShell>
</template>
