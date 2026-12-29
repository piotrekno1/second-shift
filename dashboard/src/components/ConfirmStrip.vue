<script setup lang="ts">
import Button from 'primevue/button'
import { isDeliberate } from '../utils/confirm'

// Asks under a row or at the end of a page before something destructive happens.
// The slot says what will happen. The parent shows the strip and hides it again.
withDefaults(defineProps<{ action: string; cancelLabel?: string; loading?: boolean }>(), {
  cancelLabel: 'Cancel',
})
const emit = defineEmits<{ confirm: []; cancel: [] }>()

function confirm(event: MouseEvent): void {
  if (isDeliberate(event)) emit('confirm')
}
</script>

<template>
  <div class="confirm-strip" role="alert">
    <span><slot /></span>
    <Button
      :label="cancelLabel"
      severity="secondary"
      text
      size="small"
      :disabled="loading"
      @click="emit('cancel')"
    />
    <Button :label="action" severity="danger" size="small" :loading="loading" @click="confirm" />
  </div>
</template>
