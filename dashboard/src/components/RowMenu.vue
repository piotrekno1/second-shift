<script setup lang="ts">
import { computed, ref } from 'vue'
import Menu from 'primevue/menu'
import type { MenuItem } from 'primevue/menuitem'
import AppIcon from './AppIcon.vue'

// A row's More actions menu. Destructive actions come last, in red, under a separator.
const props = defineProps<{ label: string; items: MenuItem[]; danger?: MenuItem[] }>()
const menu = ref<InstanceType<typeof Menu> | null>(null)
const model = computed<MenuItem[]>(() => {
  const danger = (props.danger ?? []).map((item) => ({ ...item, danger: true }))
  const separator = props.items.length && danger.length ? [{ separator: true }] : []
  return [...props.items, ...separator, ...danger]
})
</script>

<template>
  <button
    v-if="model.length"
    type="button"
    class="icon-action"
    :aria-label="label"
    aria-haspopup="menu"
    @click="menu?.toggle($event)"
  >
    <AppIcon name="dots-horizontal" />
  </button>
  <Menu ref="menu" :model="model" popup class="row-menu">
    <template #item="{ item, props: itemProps }">
      <a v-bind="itemProps.action" class="row-menu-item" :class="{ danger: item.danger }"
        ><AppIcon :name="item.appIcon" /> {{ item.label }}</a
      >
    </template>
  </Menu>
</template>
