<script setup lang="ts">
import PageNotice from './PageNotice.vue'
import ListRow from './ListRow.vue'
import { useQuery } from '@pinia/colada'
import { computed, ref } from 'vue'
import Button from 'primevue/button'
import Select from 'primevue/select'
import { membersQuery } from '../queries/workspace'
import type { Member } from '../types'
import { statusLabel } from '../utils/format'
import { api, errorMessage } from '../services/api'

const props = defineProps<{ canManage: boolean }>()

const roleOptions = ['owner', 'admin', 'member'].map((value) => ({
  label: statusLabel(value),
  value,
}))
const { data, error: loadError, refetch } = useQuery(membersQuery)
const members = computed(() => data.value ?? [])
const confirming = ref<number | null>(null)
const actionError = ref<string | null>(null)
const error = computed(
  () => actionError.value ?? (loadError.value ? errorMessage(loadError.value) : null),
)
const at = (member: Member) => ({ params: { path: { membership_id: member.id } } })
const load = () => refetch()

async function setRole(member: Member, role: Member['role']): Promise<void> {
  actionError.value = null
  try {
    await api.POST('/api/members/{membership_id}/role', { ...at(member), body: { role } })
    // Your own role decides what this page shows, so reload it all.
    if (member.you) window.location.reload()
    else await load()
  } catch (failure) {
    actionError.value = errorMessage(failure)
    await load()
  }
}

async function remove(member: Member): Promise<void> {
  actionError.value = null
  try {
    await api.DELETE('/api/members/{membership_id}', at(member))
    confirming.value = null
    if (member.you) window.location.assign('/')
    else await load()
  } catch (failure) {
    confirming.value = null
    actionError.value = errorMessage(failure)
  }
}
</script>

<template>
  <PageNotice v-if="error" tone="error">{{ error }}</PageNotice>
  <div class="data-list inset member-list">
    <ListRow v-for="member in members" :key="member.id" compact>
      <template #lead>
        <span class="avatar small">{{ member.email.slice(0, 1).toUpperCase() }}</span>
      </template>
      <span class="row-title">{{ member.email }}</span>
      <span v-if="member.you" class="row-meta">You</span>
      <template v-if="props.canManage" #actions>
        <Select
          :model-value="member.role"
          :options="roleOptions"
          option-label="label"
          option-value="value"
          :aria-label="`Role for ${member.email}`"
          class="member-role"
          @update:model-value="setRole(member, $event)"
        />
        <Button
          v-if="confirming === member.id"
          :label="member.you ? 'Leave' : 'Remove'"
          severity="danger"
          size="small"
          @click="remove(member)"
        />
        <Button
          v-else
          :label="member.you ? 'Leave…' : 'Remove…'"
          severity="danger"
          text
          size="small"
          @click="confirming = member.id"
        />
      </template>
      <template v-else #status>
        <span class="status-pill">{{ statusLabel(member.role) }}</span>
      </template>
    </ListRow>
  </div>
</template>
