<script setup lang="ts">
import Button from 'primevue/button'
import AppIcon from './AppIcon.vue'

// The end of a form inside a `need-setup` panel: what went wrong, a note, Cancel and the
// submit button. The slot holds the note. Cancel is off while saving, because the save
// would still go through with nobody told the result.
withDefaults(
  defineProps<{
    submitLabel: string
    icon?: string
    cancelLabel?: string
    error?: string | null
    saving?: boolean
    disabled?: boolean
  }>(),
  { icon: undefined, cancelLabel: 'Cancel', error: null },
)
const emit = defineEmits<{ cancel: [] }>()
</script>

<template>
  <p v-if="error" class="need-notice need-setup-wide" role="alert">
    <AppIcon name="alert-circle-outline" /> {{ error }}
  </p>
  <div class="form-footer need-setup-wide">
    <small><slot /></small>
    <div class="need-actions">
      <Button
        :label="cancelLabel"
        severity="secondary"
        text
        size="small"
        :disabled="saving"
        @click="emit('cancel')"
      />
      <Button
        class="main-action"
        type="submit"
        :label="submitLabel"
        :loading="saving"
        :disabled="disabled"
      >
        <template v-if="icon" #icon><AppIcon :name="icon" /></template>
      </Button>
    </div>
  </div>
</template>

<style scoped>
/* In a form it lines up with the fields, not with a row's text. */
.need-notice {
  margin: 0;
}
/* The buttons move under the note when the panel is narrow. */
.form-footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 16px;
}
.form-footer > small {
  flex: 1 1 260px;
  min-width: 0;
  color: var(--subtle);
  font-size: var(--text-xs);
  line-height: 1.5;
}
.form-footer > .need-actions {
  margin-left: auto;
}
</style>
