<script lang="ts">
import { shallowRef } from 'vue'

// The button asking now. Opening another one closes it, so only one is ever armed.
const asking = shallowRef<symbol | null>(null)
</script>

<script setup lang="ts">
import Button from 'primevue/button'
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { isDeliberate } from '../utils/confirm'

// A small destructive button that asks once more in its own place. `label` ends in an
// ellipsis, since it asks first. It closes when `loading` ends, whether that worked or not.
const props = withDefaults(
  defineProps<{
    label: string
    action: string
    cancelLabel?: string
    severity?: 'danger' | 'secondary'
    loading?: boolean
  }>(),
  { cancelLabel: 'Keep', severity: 'danger' },
)
const emit = defineEmits<{ confirm: [] }>()

const me = Symbol('ConfirmButton')
const open = computed(() => asking.value === me)
const root = ref<HTMLElement | null>(null)

// The buttons swap places, so the keyboard would lose its spot. Keep comes first.
async function show(next: symbol | null): Promise<void> {
  asking.value = next
  await nextTick()
  root.value?.querySelector('button')?.focus()
}

function close(): void {
  if (open.value) asking.value = null
}

function confirm(event: MouseEvent): void {
  if (isDeliberate(event)) emit('confirm')
}

watch(
  () => props.loading,
  (loading) => {
    if (!loading) close()
  },
)
onBeforeUnmount(close)
</script>

<template>
  <span ref="root" class="confirm-button">
    <template v-if="open">
      <Button
        :label="cancelLabel"
        severity="secondary"
        text
        size="small"
        :disabled="loading"
        @click="show(null)"
      />
      <Button :label="action" severity="danger" size="small" :loading="loading" @click="confirm" />
    </template>
    <Button v-else :label="label" :severity="severity" text size="small" @click="show(me)" />
  </span>
</template>

<style scoped>
.confirm-button {
  display: inline-flex;
  gap: 4px;
}
</style>
