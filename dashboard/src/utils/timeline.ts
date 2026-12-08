import type { RunEvent } from '../types'
import { formatSeconds } from './format'

export interface ToolCount {
  name: string
  count: number
}

export type TimelineEntry =
  | { kind: 'event'; key: string; event: RunEvent }
  | {
      kind: 'tools'
      key: string
      first: RunEvent
      last: RunEvent
      count: number
      tools: ToolCount[]
    }

function completedToolCall(event: RunEvent): boolean {
  return Boolean(event.tool) && event.level === 'info'
}

/** Back-to-back completed tool calls become one line. Failures stay on their own. */
export function timelineEntries(events: RunEvent[]): TimelineEntry[] {
  const entries: TimelineEntry[] = []
  let calls: RunEvent[] = []

  function flush(): void {
    if (calls.length === 1) {
      entries.push({ kind: 'event', key: String(calls[0].id), event: calls[0] })
    } else if (calls.length > 1) {
      const counts = new Map<string, number>()
      for (const call of calls) counts.set(call.tool!, (counts.get(call.tool!) ?? 0) + 1)
      entries.push({
        kind: 'tools',
        key: `tools-${calls[0].id}`,
        first: calls[0],
        last: calls[calls.length - 1],
        count: calls.length,
        tools: [...counts]
          .map(([name, count]) => ({ name, count }))
          .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name)),
      })
    }
    calls = []
  }

  for (const event of events) {
    if (completedToolCall(event)) {
      calls.push(event)
      continue
    }
    flush()
    entries.push({ kind: 'event', key: String(event.id), event })
  }
  flush()
  return entries
}

export function toolCountsLabel(tools: ToolCount[]): string {
  return tools.map(({ name, count }) => (count > 1 ? `${name} ×${count}` : name)).join(', ')
}

/** "12 tool calls completed over 33s", leaving out a span under a second. */
export function toolGroupLabel(entry: { count: number; first: RunEvent; last: RunEvent }): string {
  const seconds = (Date.parse(entry.last.created_at) - Date.parse(entry.first.created_at)) / 1000
  const calls = `${entry.count} tool calls completed`
  return seconds >= 1 ? `${calls} over ${formatSeconds(seconds)}` : calls
}
