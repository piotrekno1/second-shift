<script setup lang="ts">
import { computed, ref } from 'vue'
import InputText from 'primevue/inputtext'
import AppIcon from './AppIcon.vue'
import type { OfferedTool } from '../types'
import { nameParts } from '../utils/format'

// Which of a server's tools jobs may use. An HTTP API calls them operations, and
// each one's description starts with its HTTP method.
const props = defineProps<{
  tools: OfferedTool[]
  operations?: boolean
  /** Tools that jobs ask for. They come first, so nobody has to look for them. */
  requested?: string[]
}>()
const selected = defineModel<string[]>({ required: true })

const noun = computed(() => (props.operations ? 'operations' : 'tools'))
const filter = ref('')
const shown = computed(() => {
  const query = filter.value.trim().toLowerCase()
  const matching = query
    ? props.tools.filter(
        (tool) =>
          tool.name.toLowerCase().includes(query) || tool.description.toLowerCase().includes(query),
      )
    : props.tools
  return [...matching].sort((a, b) => Number(isRequested(b)) - Number(isRequested(a)))
})

function isRequested(tool: OfferedTool): boolean {
  return props.requested?.includes(tool.name) ?? false
}

function toggle(name: string): void {
  selected.value = selected.value.includes(name)
    ? selected.value.filter((item) => item !== name)
    : [...selected.value, name]
}

function method(tool: OfferedTool): string {
  return tool.description.split(' ')[0] ?? ''
}

function description(tool: OfferedTool): string {
  const text = props.operations
    ? tool.description.slice(method(tool).length).trim()
    : tool.description
  // A server that gives no description repeats the name.
  return text === tool.name ? '' : text
}
</script>

<template>
  <fieldset class="need-setup-wide mcp-choice">
    <legend>
      {{ operations ? 'Operations' : 'Tools' }} jobs may use · {{ selected.length }} of
      {{ tools.length }}
    </legend>
    <div class="mcp-tool-toolbar">
      <InputText
        v-model="filter"
        type="search"
        :placeholder="`Filter ${noun}`"
        :aria-label="`Filter ${noun}`"
        autocomplete="off"
        spellcheck="false"
      />
      <button
        type="button"
        class="link-button"
        @click="selected = tools.filter((tool) => tool.read_only).map((tool) => tool.name)"
      >
        Read-only
      </button>
      <button type="button" class="link-button" @click="selected = []">None</button>
    </div>
    <div class="mcp-tool-grid">
      <label v-for="tool in shown" :key="tool.name" class="mcp-choice-item">
        <input
          type="checkbox"
          :checked="selected.includes(tool.name)"
          @change="toggle(tool.name)"
        />
        <span class="tool-text">
          <span class="mcp-tool-name"
            ><span v-if="operations" class="api-method" :class="{ ok: tool.read_only }">{{
              method(tool)
            }}</span
            ><code
              ><template v-for="(part, index) in nameParts(tool.name)" :key="index"
                >{{ part }}<wbr /></template></code
            ><span v-if="isRequested(tool)" class="tool-requested">Jobs ask for this</span
            ><span v-if="!tool.read_only && !operations" class="mcp-flag"
              ><AppIcon name="alert-outline" />May change data</span
            ></span
          >
          <span v-if="description(tool)" class="tool-description" :title="description(tool)">{{
            description(tool)
          }}</span>
        </span>
      </label>
      <p v-if="!shown.length" class="mcp-choice-note">No {{ noun }} match.</p>
    </div>
    <small>{{
      operations
        ? 'GET operations start selected. Others can change data on the service.'
        : 'The server labels its own tools. SecondShift cannot check what they do.'
    }}</small>
  </fieldset>
</template>

<style scoped>
.tool-text {
  display: grid;
  min-width: 0;
  gap: 2px;
}
.tool-description {
  display: -webkit-box;
  overflow: hidden;
  color: var(--subtle);
  line-height: 1.5;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  line-clamp: 2;
}
.tool-requested {
  color: var(--muted);
}
</style>
