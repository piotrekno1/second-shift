<script setup lang="ts">
import AppIcon from './AppIcon.vue'
import Button from 'primevue/button'
import { computed, onBeforeUnmount, watch } from 'vue'
import { copyText, latestCopy } from '../utils/clipboard'

// Copies `value` and says whether it worked. Other attributes, like severity and size,
// go to the button. `plain` is a bare button with only the icon, for use beside a value.
// Its slot adds text after the icon.
const props = withDefaults(defineProps<{ value: string; label?: string; plain?: boolean }>(), {
  label: 'Copy',
})
// Kept here unless a parent sets it.
const state = defineModel<'idle' | 'copied' | 'failed'>('state', { default: 'idle' })
const SHOWN_MS = { copied: 1600, failed: 4000 }
let timer: number | undefined
// A new click, a new value or leaving the page makes a copy still under way out of date.
let attempt = 0
// This button's last copy, as counted over every button.
let lastCopy = 0

const text = computed(
  () => ({ idle: props.label, copied: 'Copied', failed: 'Could not copy' })[state.value],
)
const icon = computed(
  () => ({ idle: 'content-copy', copied: 'check', failed: 'alert-circle-outline' })[state.value],
)

function forget(): void {
  attempt += 1
  window.clearTimeout(timer)
}

function reset(): void {
  forget()
  state.value = 'idle'
}

async function copy(event: MouseEvent): Promise<void> {
  const button = event.currentTarget as HTMLElement
  forget()
  const mine = attempt
  const isCurrent = (): boolean => mine === attempt
  const copying = copyText(props.value, button.parentElement ?? undefined, isCurrent)
  lastCopy = latestCopy.value
  const copied = await copying
  if (!isCurrent()) return
  const result = copied ? 'copied' : 'failed'
  state.value = result
  timer = window.setTimeout(reset, SHOWN_MS[result])
}

watch(() => props.value, reset)
// Only the button that copied last may say so.
watch(latestCopy, (number) => {
  if (lastCopy && number !== lastCopy) reset()
})
onBeforeUnmount(forget)
</script>

<template>
  <button v-if="plain" type="button" :aria-label="text" :title="text" @click="copy">
    <AppIcon :name="icon" />
    <slot />
  </button>
  <Button v-else :label="text" @click="copy">
    <template #icon><AppIcon :name="icon" /></template>
  </Button>
</template>
