<script setup lang="ts">
import AppIcon from './AppIcon.vue'

// A line about the form or row it sits in. PageNotice is the one for a whole page.
// `row` lines it up with the text of the list row above it. `quiet` is for something that
// was already true when the page opened, so screen readers don't interrupt to say it.
type Tone = 'error' | 'warning' | 'success'
const icons: Record<Tone, string> = {
  error: 'alert-circle-outline',
  warning: 'alert-outline',
  success: 'check-circle-outline',
}
withDefaults(defineProps<{ tone?: Tone; row?: boolean; quiet?: boolean }>(), { tone: 'error' })
</script>

<template>
  <p
    class="inline-notice"
    :class="[tone, { row }]"
    :role="quiet ? undefined : tone === 'error' ? 'alert' : 'status'"
  >
    <AppIcon :name="icons[tone]" />
    <span><slot /></span>
  </p>
</template>

<style scoped>
/* Easy to override, so a parent can add space around it. */
:where(.inline-notice) {
  margin: 0;
}
.inline-notice {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  color: var(--danger);
  font-size: var(--text-xs);
  line-height: 1.5;
}
.inline-notice.warning {
  color: var(--amber);
}
.inline-notice.success {
  color: var(--mint);
}
/* Beside the first line of the text. */
.inline-notice > .app-icon {
  flex: none;
  margin-top: 0.15em;
}
.inline-notice > span {
  min-width: 0;
  overflow-wrap: anywhere;
}
.inline-notice.row {
  margin: 0 4px 16px 52px;
}
@media (max-width: 500px) {
  .inline-notice.row {
    margin-left: 0;
  }
}
</style>
