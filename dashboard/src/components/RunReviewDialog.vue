<script setup lang="ts">
// Run now on a job started by pull requests: which one, and whether to comment.
import { computed, ref } from 'vue'
import Button from 'primevue/button'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import PageNotice from './PageNotice.vue'
import { useStartJobRun } from '../queries/runs'
import { errorMessage } from '../services/api'
import type { RunNowResult } from '../services/runs'
import type { Job } from '../types'
import { parsePullRequest } from '../utils/triggers'

const props = defineProps<{ job: Job }>()
const emit = defineEmits<{ started: [run: RunNowResult]; close: [] }>()

const visible = ref(true)
const number = ref('')
const comment = ref(false)
const { mutateAsync: startRun, isLoading: starting, error } = useStartJobRun()
const pullRequest = computed(() => parsePullRequest(number.value))
// A job with a schedule also runs without a pull request.
const ready = computed(
  () => pullRequest.value !== null || (Boolean(props.job.cron) && !number.value.trim()),
)

async function start(): Promise<void> {
  if (!ready.value) return
  const run = await startRun({
    jobId: props.job.id,
    review: { pull_request: pullRequest.value ?? undefined, comment: comment.value },
  }).catch(() => null)
  if (!run) return
  emit('started', run)
  visible.value = false
}
</script>

<template>
  <Dialog
    v-model:visible="visible"
    modal
    :header="`Run ${job.name}`"
    class="agent-dialog run-review-dialog"
    @after-hide="emit('close')"
  >
    <form id="run-review" @submit.prevent="start">
      <label class="agent-field">
        Pull request number
        <InputText v-model="number" inputmode="numeric" autocomplete="off" autofocus />
        <small
          >Reviews its latest commit.<template v-if="job.cron">
            Leave empty to run as scheduled.</template
          ></small
        >
      </label>
      <label v-if="job.comment_on_pull_request" class="run-review-comment">
        <input v-model="comment" type="checkbox" />
        Post the review on the pull request
      </label>
      <PageNotice v-if="error" tone="error">{{
        errorMessage(error, 'Unable to run job')
      }}</PageNotice>
    </form>
    <template #footer>
      <Button label="Cancel" severity="secondary" outlined @click="visible = false" />
      <Button
        type="submit"
        form="run-review"
        label="Run now"
        :disabled="!ready"
        :loading="starting"
      />
    </template>
  </Dialog>
</template>

<style>
/* Dialog is teleported outside the component's DOM tree. */
.run-review-dialog.p-dialog {
  width: min(420px, calc(100vw - 32px));
}
.run-review-dialog form {
  display: grid;
  gap: 16px;
}
.run-review-dialog small {
  color: var(--muted);
  font-weight: 400;
}
.run-review-dialog .run-review-comment {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: var(--text-sm);
}
</style>
