<script setup lang="ts">
import PageNotice from './PageNotice.vue'
import AppIcon from './AppIcon.vue'
import { computed } from 'vue'
import { useAppStore } from '../stores/app'
import { executionFix } from '../utils/readiness'

// Shown wherever a run can start, while every run would fail. The server decides why.
const app = useAppStore()
const fix = computed(() => executionFix(app.overview?.execution))
</script>

<template>
  <PageNotice v-if="fix" tone="warning">
    {{ fix.text }}
    <template #actions>
      <RouterLink :to="fix.to" class="primary-action"
        >{{ fix.action }} <AppIcon name="arrow-right"
      /></RouterLink>
    </template>
  </PageNotice>
</template>
