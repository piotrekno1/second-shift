import { ref } from 'vue'

import { errorMessage } from '../services/api'

/**
 * For a view whose actions share one status line. Runs one action at a time,
 * keeps its name while it runs, and keeps the words to show when it fails.
 */
export function useAction() {
  const running = ref<string | null>(null)
  const error = ref<string | null>(null)

  /** True when the action finished without an error. */
  async function run(name: string, action: () => Promise<unknown>): Promise<boolean> {
    running.value = name
    error.value = null
    try {
      await action()
      return true
    } catch (failure) {
      error.value = errorMessage(failure)
      return false
    } finally {
      running.value = null
    }
  }

  return { running, error, run }
}
