<script setup lang="ts">
import { useRouter, type RouteLocationRaw } from 'vue-router'
import AppIcon from './AppIcon.vue'

// One row of a list. Slots, in order: #lead (an icon, avatar or number), the
// title and its meta lines, #cells (columns the list sizes itself), #status,
// #actions. With `to` the whole row opens that page and ends in a chevron.
// Links and buttons inside the row keep their own behaviour.
// On a phone, everything after the title moves under it.
const props = defineProps<{ to?: RouteLocationRaw; label?: string; compact?: boolean }>()
const router = useRouter()

function open(event: Event): void {
  if (!props.to || (event.target as HTMLElement).closest('a, button, input, select')) return
  void router.push(props.to)
}
</script>

<template>
  <div
    class="list-row"
    :class="{ compact, 'clickable-row': to }"
    :role="to ? 'link' : undefined"
    :tabindex="to ? 0 : undefined"
    :aria-label="to ? label : undefined"
    @click="open"
    @keydown.enter="open"
  >
    <div v-if="$slots.lead" class="row-lead"><slot name="lead" /></div>
    <div class="row-main"><slot /></div>
    <slot name="cells" />
    <div v-if="$slots.status" class="row-status"><slot name="status" /></div>
    <div v-if="$slots.actions" class="row-actions"><slot name="actions" /></div>
    <AppIcon v-if="to" name="chevron-right" class="row-chevron" />
  </div>
</template>
