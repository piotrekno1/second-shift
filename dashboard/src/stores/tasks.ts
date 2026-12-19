import { useQueryCache } from '@pinia/colada'
import { defineStore } from 'pinia'
import { ref } from 'vue'

import { runsChanged } from '../queries/changes'
import { showNewRun } from '../queries/runs'
import { api, data, errorMessage, type PostBody } from '../services/api'
import type { TaskSubmissionResult } from '../types'

export type TaskSubmission = PostBody<'/api/tasks'>
/** One binding a task asks for, with the tools it may use. */
export type TaskCapability = NonNullable<
  NonNullable<TaskSubmission['definition']['requires']>['mcps']
>[number]

export const useTasksStore = defineStore('tasks', () => {
  const cache = useQueryCache()
  const submitting = ref(false)
  const error = ref<string | null>(null)

  async function submit(submission: TaskSubmission): Promise<TaskSubmissionResult> {
    submitting.value = true
    error.value = null
    try {
      const result = await data(api.POST('/api/tasks', { body: submission }))
      showNewRun(cache, result.run)
      try {
        await runsChanged(cache)
      } catch {
        // Submission succeeded. Keep the accepted run visible if summary reads fail.
      }
      return result
    } catch (failure) {
      error.value = errorMessage(failure, 'Unable to submit this task')
      throw failure
    } finally {
      submitting.value = false
    }
  }

  return { submitting, error, submit }
})
