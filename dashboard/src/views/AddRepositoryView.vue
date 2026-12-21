<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import EmptyState from '../components/EmptyState.vue'
import AddRepositoryFlow from '../components/AddRepositoryFlow.vue'
import PageHeader from '../components/PageHeader.vue'
import { useAppStore } from '../stores/app'
import { Action } from '../utils/permissions'

const app = useAppStore()
</script>

<template>
  <div class="page">
    <PageHeader
      compact
      title="Add repository"
      description="Jobs come from the repository's .secondshift.yaml."
      :parent="{ label: 'Repositories', to: workspacePath('/repositories') }"
    />
    <AddRepositoryFlow
      v-if="app.canAddLocalRepositories || app.can(Action.AddGitHubRepositories)"
    />
    <EmptyState v-else panel icon="lock-outline" title="Workspace owners add repositories" />
  </div>
</template>
