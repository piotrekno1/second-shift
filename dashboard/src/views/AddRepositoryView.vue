<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { workspacePath } from '../services/workspace'
import EmptyState from '../components/EmptyState.vue'
import AddRepositoryFlow from '../components/AddRepositoryFlow.vue'
import PageHeader from '../components/PageHeader.vue'
import PageNotice from '../components/PageNotice.vue'
import { useAppStore } from '../stores/app'
import { githubProblem } from '../utils/githubProblem'
import { Action } from '../utils/permissions'

const app = useAppStore()
const route = useRoute()
const router = useRouter()

// Coming back from GitHub without a connection says why, once.
const { problem: code, ...rest } = route.query
const problem = ref(githubProblem(code))
if (code !== undefined) void router.replace({ query: rest })
</script>

<template>
  <div class="page">
    <PageHeader
      compact
      title="Add repository"
      description="Jobs come from the repository's .secondshift.yaml."
      :parent="{ label: 'Repositories', to: workspacePath('/repositories') }"
    />
    <PageNotice v-if="problem" tone="error" dismissible @close="problem = ''">{{
      problem
    }}</PageNotice>
    <AddRepositoryFlow
      v-if="app.canAddLocalRepositories || app.can(Action.AddGitHubRepositories)"
    />
    <EmptyState v-else panel icon="lock-outline" title="Workspace owners add repositories" />
  </div>
</template>
