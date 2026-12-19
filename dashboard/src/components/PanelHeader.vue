<script setup lang="ts">
// The heading of a panel: a title, an optional count and one line about it.
// `#title` sits beside the title, such as status pills. `#description` replaces the
// line when it needs markup, and brings its own <p>. The default slot holds
// links and buttons, kept to the right.
defineProps<{
  title: string
  count?: number
  description?: string
}>()
</script>

<template>
  <div class="panel-heading">
    <div class="panel-title">
      <div class="panel-title-line">
        <h2>
          {{ title }} <span v-if="count" class="heading-count">{{ count }}</span>
        </h2>
        <slot name="title" />
      </div>
      <p v-if="description">{{ description }}</p>
      <slot name="description" />
    </div>
    <div v-if="$slots.default" class="panel-actions"><slot /></div>
  </div>
</template>
