<script setup lang="ts">
import AppIcon from './AppIcon.vue'

// A message about the page: an error, a warning or a confirmation. Its tone sets the
// border and icon colour. A floating notice sits over the page, so rows stay put.
type Tone = 'error' | 'warning' | 'success'
const icons: Record<Tone, string> = {
  error: 'alert-circle-outline',
  warning: 'alert-outline',
  success: 'check-circle-outline',
}
defineProps<{ tone: Tone; icon?: string; floating?: boolean; dismissible?: boolean }>()
const emit = defineEmits<{ close: [] }>()
</script>

<template>
  <p class="notice" :class="[tone, { floating }]" :role="tone === 'error' ? 'alert' : 'status'">
    <AppIcon :name="icon ?? icons[tone]" />
    <span><slot /></span>
    <slot name="actions" />
    <button
      v-if="dismissible"
      type="button"
      class="notice-close"
      aria-label="Dismiss"
      @click="emit('close')"
    >
      <AppIcon name="close" />
    </button>
  </p>
</template>
