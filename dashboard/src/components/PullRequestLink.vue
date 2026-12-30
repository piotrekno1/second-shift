<script setup lang="ts">
import type { Run } from '../types'

// The pull request a run reviews, on GitHub.
defineProps<{ pullRequest: NonNullable<Run['pull_request']> }>()
</script>

<template>
  <a
    :href="pullRequest.url"
    target="_blank"
    rel="noopener noreferrer"
    class="pull-request-link"
    :title="`Open pull request #${pullRequest.number} on GitHub`"
    >PR #{{ pullRequest.number }}</a
  >
</template>

<style scoped>
.pull-request-link {
  flex: none;
  width: fit-content;
  color: var(--muted);
  font-size: var(--text-xs);
  white-space: nowrap;
}
.pull-request-link:hover {
  color: var(--ink);
  text-decoration: underline;
  text-underline-offset: 3px;
}
</style>
