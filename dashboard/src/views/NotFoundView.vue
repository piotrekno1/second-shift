<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import EmptyState from '../components/EmptyState.vue'
import PageHeader from '../components/PageHeader.vue'
</script>

<template>
  <div class="page">
    <PageHeader
      compact
      title="Page not found"
      description="The link may be wrong, or the page was removed."
    />
    <EmptyState
      panel
      icon="alert-outline"
      title="Nothing here"
      text="Check the address, or start again from the overview."
    >
      <RouterLink :to="workspacePath('/')" class="primary-action">Go to the overview</RouterLink>
    </EmptyState>
  </div>
</template>
