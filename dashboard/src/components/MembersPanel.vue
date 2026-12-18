<script setup lang="ts">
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
  <p v-if="error" class="page-error">{{ error }}</p>
  <ul class="member-list">
    <li v-for="member in members" :key="member.id">
      <span class="avatar small">{{ member.email.slice(0, 1).toUpperCase() }}</span>
      <span class="member-email">{{ member.email }}<small v-if="member.you">You</small></span>
      <template v-if="props.canManage">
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
          severity="secondary"
          text
          size="small"
          @click="confirming = member.id"
        />
      </template>
      <span v-else class="status-pill">{{ statusLabel(member.role) }}</span>
    </li>
  </ul>
</template>
