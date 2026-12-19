<script setup lang="ts">
import AppIcon from './AppIcon.vue'

// What a list or page shows when it has nothing yet, or while it loads.
// `panel` draws its own panel. Without it, it sits inside one.
// The slot holds the next step, such as a link or a button.
defineProps<{
  icon: string
  title: string
  text?: string
  panel?: boolean
}>()
</script>

<template>
  <div class="empty-state" :class="{ panel }">
    <AppIcon :name="icon" :spin="icon === 'loading'" />
    <strong>{{ title }}</strong>
    <span v-if="text">{{ text }}</span>
    <slot />
  </div>
</template>
