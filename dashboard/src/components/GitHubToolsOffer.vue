<script setup lang="ts">
import Button from 'primevue/button'
import ListRow from './ListRow.vue'
import ProviderIcon from './ProviderIcon.vue'
import StatusPill from './StatusPill.vue'

// GitHub tools are off until someone turns them on. Then they show as a ConnectionRow.
defineProps<{ canTurnOn: boolean; loading?: boolean }>()
const emit = defineEmits<{ turnOn: [] }>()
</script>

<template>
  <div class="need">
    <ListRow class="need-row" compact>
      <template #lead>
        <div class="row-glyph"><ProviderIcon provider="github" fallback="github" /></div>
      </template>
      <div class="need-primary">
        <strong class="connection-name">GitHub tools</strong>
        <span
          >Let jobs read pull requests, commits and Actions runs. Each job reads only its own
          repository.</span
        >
      </div>
      <template #status><StatusPill status="optional" label="Off" /></template>
      <template #actions>
        <div class="need-actions">
          <Button
            v-if="canTurnOn"
            label="Turn on"
            size="small"
            :loading="loading"
            @click="emit('turnOn')"
          />
        </div>
      </template>
    </ListRow>
  </div>
</template>
