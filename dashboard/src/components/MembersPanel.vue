<script setup lang="ts">
import PageNotice from './PageNotice.vue'
import ListRow from './ListRow.vue'
import { onMounted, ref } from 'vue'
import Button from 'primevue/button'
import Select from 'primevue/select'
import { changeMemberRole, fetchMembers, removeMember } from '../services/members'
import type { Member } from '../types'
import { statusLabel } from '../utils/format'
import { errorMessage } from '../services/api'

const props = defineProps<{ canManage: boolean }>()

const roleOptions = ['owner', 'admin', 'member'].map((value) => ({
  label: statusLabel(value),
  value,
}))
const members = ref<Member[]>([])
const confirming = ref<number | null>(null)
const error = ref<string | null>(null)

async function load(): Promise<void> {
  try {
    members.value = await fetchMembers()
  } catch (failure) {
    error.value = errorMessage(failure)
  }
}

async function setRole(member: Member, role: string): Promise<void> {
  error.value = null
  try {
    await changeMemberRole(member.id, role)
    // Your own role decides what this page shows, so reload it all.
    if (member.you) window.location.reload()
    else await load()
  } catch (failure) {
    error.value = errorMessage(failure)
    await load()
  }
}

async function remove(member: Member): Promise<void> {
  error.value = null
  try {
    await removeMember(member.id)
    confirming.value = null
    if (member.you) window.location.assign('/')
    else await load()
  } catch (failure) {
    confirming.value = null
    error.value = errorMessage(failure)
  }
}

onMounted(load)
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
