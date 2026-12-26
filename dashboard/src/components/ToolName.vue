<script setup lang="ts">
// A tool a job asks for, marked when it may change data.
import AppIcon from './AppIcon.vue'
import { nameParts } from '../utils/format'

defineProps<{ name: string; mayChangeData: boolean }>()
</script>

<template>
  <span class="capability-tool">
    <code
      ><template v-for="(part, index) in nameParts(name)" :key="index">{{ part }}<wbr /></template
    ></code>
    <span v-if="mayChangeData" class="mcp-flag"
      ><AppIcon name="alert-outline" />May change data</span
    >
  </span>
</template>
