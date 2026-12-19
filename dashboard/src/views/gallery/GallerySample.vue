<script setup lang="ts">
// One sample in the component gallery, drawn twice: at the page's width and at 320 px.
// Lists lay themselves out by their own width, so the narrow copy shows the phone layout.
defineProps<{ title: string; note?: string }>()
</script>

<template>
  <div class="gallery-sample">
    <h3>{{ title }}</h3>
    <p v-if="note">{{ note }}</p>
    <div class="gallery-frames">
      <div class="gallery-frame">
        <span class="gallery-width">Page width</span>
        <slot />
      </div>
      <div class="gallery-frame phone">
        <span class="gallery-width">320 px</span>
        <slot />
      </div>
    </div>
  </div>
</template>

<style scoped>
.gallery-sample {
  margin-bottom: 32px;
}
h3 {
  margin: 0 0 4px;
  font-size: var(--text-md);
  font-weight: 600;
}
p {
  margin: 0 0 12px;
  color: var(--subtle);
  font-size: var(--text-sm);
}
.gallery-frames {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 16px;
}
.gallery-frame {
  flex: 1 1 480px;
  min-width: 0;
}
.gallery-frame.phone {
  flex: 0 1 320px;
}
.gallery-width {
  display: block;
  margin-bottom: 6px;
  color: var(--subtle);
  font-size: var(--text-xs);
}
/* On a phone the page is already narrow, so one copy is enough. */
@media (max-width: 720px) {
  .gallery-frame.phone,
  .gallery-width {
    display: none;
  }
}
/* A floating notice is fixed to the page corner. Here it stays in its frame. */
.gallery-frame :deep(.notice.floating) {
  position: static;
  max-width: none;
}
</style>
