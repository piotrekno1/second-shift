<script setup lang="ts">
import { workspacePath } from '../services/workspace'
import EmptyState from '../components/EmptyState.vue'
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import AppIcon from '../components/AppIcon.vue'
import ExecutionWarning from '../components/ExecutionWarning.vue'
import PageHeader from '../components/PageHeader.vue'
import TaskSubmissionForm from '../components/TaskSubmissionForm.vue'
import type { SkillReference } from '../services/skills'
import { useSkillCatalog } from '../composables/useSkillCatalog'
import { useAppStore } from '../stores/app'
import type { Repository } from '../types'
import { Action } from '../utils/permissions'

// /try?repository=owner/name&path=skills/x/SKILL.md&ref=main opens a task
// with that skill. Anyone can link here, so nothing runs until the person
// checks the skill and queues the task.
const app = useAppStore()
const route = useRoute()
const chosen = ref<Repository | null>(null)

function text(value: unknown): string {
  return typeof value === 'string' ? value.slice(0, 500) : ''
}

const skill = computed<SkillReference>(() => ({
  repository: text(route.query.repository),
  path: text(route.query.path),
  ref: text(route.query.ref),
}))
const repositories = computed(() => app.repositories.filter((repository) => repository.enabled))
// Coming back from adding a repository, ?on= picks the one just added.
watch(
  repositories,
  (list) => {
    chosen.value ??= list.find((repository) => String(repository.id) === route.query.on) ?? null
  },
  { immediate: true },
)
// Adding a repository brings you back here, to the same skill.
const addRepository = computed(() => ({
  path: workspacePath('/repositories/new'),
  query: { next: route.fullPath },
}))
// A skill from Explore keeps its name here, so the page says what you are trying.
const catalog = useSkillCatalog()
const listed = computed(() =>
  catalog.value.find(
    (item) =>
      item.source.repository === skill.value.repository &&
      item.source.path === skill.value.path &&
      item.source.ref === skill.value.ref,
  ),
)
const named = computed(() =>
  skill.value.repository && skill.value.path ? `${skill.value.repository}/${skill.value.path}` : '',
)
</script>

<template>
  <div class="page">
    <PageHeader
      compact
      :title="listed ? `Try ${listed.name}` : 'Try a skill'"
      :parent="{ label: 'Explore', to: '/explore' }"
      :description="listed?.summary"
    />
    <!-- Without a model every run fails, so say so before anyone fills in the form. -->
    <ExecutionWarning />
    <EmptyState
      v-if="!app.can(Action.RunJobs)"
      panel
      icon="lock-outline"
      title="Your role cannot start runs"
      text="Ask a workspace owner to try this skill."
    />
    <EmptyState
      v-else-if="!repositories.length"
      panel
      icon="source-repository"
      title="Add a repository first"
      text="A skill runs on one of your repositories."
    >
      <RouterLink :to="addRepository" class="primary-action"
        >Add repository <AppIcon name="arrow-right"
      /></RouterLink>
    </EmptyState>
    <section v-else class="panel try-panel">
      <p v-if="named" class="try-skill">
        <AppIcon name="github" /><code>{{ named }}</code
        ><span v-if="skill.ref"
          >at <code>{{ skill.ref }}</code></span
        >
      </p>
      <h2>Which repository should it work on?</h2>
      <p class="try-help">You check what the skill asks for before anything runs.</p>
      <ul class="try-repositories">
        <li v-for="repository in repositories" :key="repository.id">
          <button type="button" @click="chosen = repository">
            <AppIcon :name="repository.source_type === 'github' ? 'github' : 'folder-outline'" />
            <span>{{ repository.display_name }}</span>
            <code>{{ repository.default_branch }}</code>
            <AppIcon name="arrow-right" />
          </button>
        </li>
      </ul>
    </section>
    <TaskSubmissionForm
      v-if="chosen"
      :key="chosen.id"
      :repository-id="chosen.id"
      :repository-name="chosen.display_name"
      :default-branch="chosen.default_branch"
      :initial-skill="skill"
      @cancel="chosen = null"
    />
  </div>
</template>

<style scoped>
.try-panel {
  display: grid;
  gap: 12px;
  padding: 24px;
}
.try-panel h2 {
  margin: 0;
  font-size: var(--text-md);
  font-weight: 600;
}
.try-help {
  margin: 0;
  color: var(--muted);
  font-size: var(--text-sm);
}
.try-skill {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin: 0 0 8px;
  color: var(--muted);
  font-size: var(--text-xs);
  overflow-wrap: anywhere;
}
.try-repositories {
  display: grid;
  gap: 8px;
  margin: 8px 0 0;
  padding: 0;
  list-style: none;
}
.try-repositories button {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 48px;
  padding: 10px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--night-950);
  color: var(--ink);
  font: inherit;
  font-size: var(--text-sm);
  text-align: left;
  cursor: pointer;
}
.try-repositories button:hover {
  border-color: var(--raised-border);
  background: var(--raised);
}
.try-repositories button:focus-visible {
  outline: 2px solid var(--focus);
  outline-offset: 1px;
}
.try-repositories button > span {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.try-repositories code {
  color: var(--subtle);
  font-size: var(--text-xs);
}
</style>
