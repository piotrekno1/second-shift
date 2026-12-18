import type { Run, RunDelivery } from '../types'

export function isRunActive(status: Run['status']): boolean {
  return status === 'queued' || status === 'running'
}

/** Not sent yet, or failed once and about to be sent again. */
export function isDeliveryInProgress(delivery: RunDelivery): boolean {
  return delivery.status === 'pending' || delivery.status === 'retrying'
}
