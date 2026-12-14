import type { RunEvent } from '../types'
import { countLabel, formatBytes, formatMillis } from './format'

export interface ToolCount {
  name: string
  count: number
  /** Total time and result size of the calls that recorded them. */
  totalMs: number
  timed: number
  bytes: number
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
      const counts = new Map<string, ToolCount>()
      for (const call of calls) {
        const name = call.tool!
        const tool = counts.get(name) ?? { name, count: 0, totalMs: 0, timed: 0, bytes: 0 }
        tool.count += 1
        if (call.duration_ms != null) {
          tool.totalMs += call.duration_ms
          tool.timed += 1
        }
        tool.bytes += call.result_bytes ?? 0
        counts.set(name, tool)
      }
      entries.push({
        kind: 'tools',
        key: `tools-${calls[0].id}`,
        first: calls[0],
        last: calls[calls.length - 1],
        count: calls.length,
        tools: [...counts.values()].sort(
          (a, b) => b.count - a.count || a.name.localeCompare(b.name),
        ),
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

/** "avg 1.2s · 84.0 KB": what one tool's calls took and returned, when recorded. */
export function toolStatsLabel(tool: ToolCount): string {
  const parts: string[] = []
  if (tool.timed) parts.push(`avg ${formatMillis(tool.totalMs / tool.timed)}`)
  if (tool.bytes) parts.push(formatBytes(tool.bytes))
  return parts.join(' · ')
}

export type Phase = NonNullable<RunEvent['phase']>

export const PHASE_LABELS: Record<Phase, string> = {
  setup: 'Setup',
  agent: 'Agent work',
  delivery: 'Delivery',
}

export interface PhaseGroup {
  phase: Phase
  events: RunEvent[]
  /** From its first event to the next phase's, or to its own last event. */
  seconds: number
  toolCalls: number
  commands: number
  /** Tool calls and commands that did not complete. */
  failedCalls: number
  warnings: number
  errors: number
}

export function problem(event: RunEvent): boolean {
  return event.level !== 'info'
}

/** The run's events by phase, in order. Null for a run from before phases were kept. */
export function timelinePhases(events: RunEvent[]): PhaseGroup[] | null {
  if (!events.some((event) => event.phase)) return null
  const groups: PhaseGroup[] = []
  for (const event of events) {
    const phase = event.phase ?? groups[groups.length - 1]?.phase ?? 'setup'
    let group = groups[groups.length - 1]
    if (!group || group.phase !== phase) {
      group = {
        phase,
        events: [],
        seconds: 0,
        toolCalls: 0,
        commands: 0,
        failedCalls: 0,
        warnings: 0,
        errors: 0,
      }
      groups.push(group)
    }
    group.events.push(event)
    const call = Boolean(event.tool) || event.command
    if (event.tool) group.toolCalls += 1
    if (event.command) group.commands += 1
    if (call && problem(event)) group.failedCalls += 1
    else if (event.level === 'error') group.errors += 1
    else if (problem(event)) group.warnings += 1
  }
  for (const [index, group] of groups.entries()) {
    const start = Date.parse(group.events[0]!.created_at)
    const next = groups[index + 1]?.events[0]
    const end = Date.parse((next ?? group.events[group.events.length - 1]!).created_at)
    group.seconds = Math.max(0, (end - start) / 1000)
  }
  return groups
}

/** "118 tool calls · 6 commands · 1 failed": the phase in one line. */
export function phaseSummary(group: PhaseGroup): string {
  const parts: string[] = []
  if (group.toolCalls) parts.push(countLabel(group.toolCalls, 'tool call'))
  if (group.commands) parts.push(countLabel(group.commands, 'command'))
  if (group.failedCalls) parts.push(`${group.failedCalls} failed`)
  if (group.errors) parts.push(countLabel(group.errors, 'error'))
  if (group.warnings) parts.push(countLabel(group.warnings, 'warning'))
  return parts.join(' · ')
}

/** How the phase went, for its icon: error, warning or ok. */
export function phaseTone(group: PhaseGroup): 'error' | 'warning' | 'ok' {
  if (group.errors) return 'error'
  if (group.failedCalls || group.warnings) return 'warning'
  return 'ok'
}

export type FailureKind = NonNullable<RunEvent['failure_kind']>

const FAILURE_LABELS: Record<FailureKind, string> = {
  tool_error: 'the service returned an error',
  timeout: 'no answer in time',
  refused: 'the service refused the credential',
  unreachable: "couldn't reach the service",
  failed: 'the call failed',
}

/** "mcp.cloudflare.graphql_type_details" as its connection and tool. */
export function toolParts(name: string): { connection: string; tool: string } {
  const parts = name.split('.')
  return parts.length >= 3
    ? { connection: parts[1]!, tool: parts.slice(2).join('.') }
    : { connection: '', tool: name }
}

/** One timeline row: a line, quiet text on the right, and what opens below. */
export interface StepRow {
  text: string
  /** A command, shown as code. */
  command: boolean
  meta: string
  tone: 'info' | 'warning' | 'error'
  /** The full command and its output, or a reason. Null when there is nothing more. */
  block: { command: string; output: string } | { text: string } | null
}

function outcome(message: string): string {
  const at = message.indexOf(' · ')
  return at === -1 ? '' : message.slice(at + 3)
}

export function stepRow(event: RunEvent): StepRow {
  const tone = event.level === 'error' ? 'error' : event.level === 'warning' ? 'warning' : 'info'
  const time = event.duration_ms != null ? formatMillis(event.duration_ms) : ''
  const meta = (end: string): string => [end, time].filter(Boolean).join(' · ')
  if (event.command_line) {
    return {
      text: event.command_line.split('\n')[0]!,
      command: true,
      meta: meta(outcome(event.message)),
      tone,
      block: { command: event.command_line, output: event.output_tail },
    }
  }
  if (event.tool) {
    const { connection, tool } = toolParts(event.tool)
    const name = connection ? `${connection} · ${tool}` : tool
    const failure = event.failure_kind ? FAILURE_LABELS[event.failure_kind] : ''
    const reason = event.remote_reason || event.detail
    if (tone === 'info') return { text: name, command: false, meta: meta(''), tone, block: null }
    return {
      text: failure ? `${name} · ${failure}` : event.message,
      command: false,
      meta: meta(''),
      tone,
      block: reason ? { text: reason } : null,
    }
  }
  return {
    text: event.message,
    command: false,
    meta: meta(''),
    tone,
    block: event.detail ? { text: event.detail } : null,
  }
}
