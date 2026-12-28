import { onScopeDispose, watch } from 'vue'

// Browsers fire a longer timer at once, and a plan can reset a month from now.
const LONGEST_TIMER_MS = 24 * 60 * 60 * 1000
// The server's clock can be a little behind the browser's.
const MARGIN_MS = 2000
const RETRY_MS = 60_000

/** Refresh once the time has passed, and again while the server still gives that time. */
export function useRefreshAt(
  time: () => string | null,
  refresh: () => Promise<unknown> | void,
): void {
  let timer: ReturnType<typeof setTimeout> | undefined

  function schedule(until: string | null, shortest = 0): void {
    clearTimeout(timer)
    if (until === null) return
    const left = Date.parse(until) - Date.now() + MARGIN_MS
    timer = setTimeout(
      () => {
        const passed = Date.parse(until) <= Date.now()
        schedule(until, RETRY_MS)
        // The view shows its own load errors.
        if (passed) void Promise.resolve(refresh()).catch(() => {})
      },
      Math.min(Math.max(left, shortest), LONGEST_TIMER_MS),
    )
  }

  watch(time, (until) => schedule(until), { immediate: true })
  onScopeDispose(() => clearTimeout(timer))
}
