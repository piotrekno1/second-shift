<script setup lang="ts">
import InlineNotice from './InlineNotice.vue'
import { ref } from 'vue'
import Button from 'primevue/button'
import InputText from 'primevue/inputtext'
import AppIcon from './AppIcon.vue'
import { api, data, errorMessage } from '../services/api'
import { postToGitHub } from '../services/githubRepositories'

/** Create the server's GitHub App. GitHub opens with everything filled in. */
const organization = ref('')
const opening = ref(false)
const error = ref<string | null>(null)

async function submit(): Promise<void> {
  opening.value = true
  error.value = null
  try {
    postToGitHub(
      await data(
        api.POST('/api/repositories/github/app', {
          body: { organization: organization.value.trim() },
        }),
      ),
    )
  } catch (caught) {
    error.value = errorMessage(caught, 'Unable to open GitHub')
  } finally {
    // The browser may keep this page and show it again on Back.
    opening.value = false
  }
}
</script>

<template>
  <form class="github-token-form" :aria-busy="opening" @submit.prevent="submit">
    <div class="github-token-row">
      <InputText
        v-model="organization"
        aria-label="GitHub organization"
        placeholder="Organization (optional)"
        autocomplete="off"
        maxlength="39"
        pattern="\s*[A-Za-z0-9\-]*\s*"
        title="The organization's name in its GitHub address, such as acme-corp"
      />
      <Button class="main-action" type="submit" label="Create GitHub App" :loading="opening">
        <template #icon><AppIcon name="github" /></template>
      </Button>
    </div>
    <InlineNotice v-if="error">{{ error }}</InlineNotice>
  </form>
</template>
