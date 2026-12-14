import assert from 'node:assert/strict'
import test from 'node:test'
import type { RunEvent } from '../src/types'
import { formatMillis } from '../src/utils/format'
import {
  phaseSummary,
  phaseTone,
  stepRow,
  timelineEntries,
  timelinePhases,
  toolCountsLabel,
  toolParts,
  toolStatsLabel,
} from '../src/utils/timeline'

let next = 0
function event(message: string, tool = '', level = 'info', detail = ''): RunEvent {
  next += 1
  return {
    id: next,
    level,
    message,
    tool,
    detail,
    command: false,
    command_line: '',
    output_tail: '',
    remote_reason: '',
    created_at: `2026-12-08T18:09:${String(next).padStart(2, '0')}Z`,
  }
}

test('back-to-back completed tool calls become one entry', () => {
  const entries = timelineEntries([
    event('Run started.'),
    event('Tool completed: mcp.grafana.query_loki_logs', 'mcp.grafana.query_loki_logs'),
    event('Tool completed: mcp.grafana.query_prometheus', 'mcp.grafana.query_prometheus'),
    event('Tool completed: mcp.grafana.query_loki_logs', 'mcp.grafana.query_loki_logs'),
    event('Ran grep'),
  ])

  assert.deepEqual(
    entries.map((entry) => entry.kind),
    ['event', 'tools', 'event'],
  )
  const group = entries[1]
  assert.ok(group.kind === 'tools')
  assert.equal(group.count, 3)
  assert.equal(
    toolCountsLabel(group.tools),
    'mcp.grafana.query_loki_logs ×2, mcp.grafana.query_prometheus',
  )
})

test('a failed call stays on its own line and splits the group', () => {
  const entries = timelineEntries([
    event('Tool completed: mcp.grafana.query_loki_logs', 'mcp.grafana.query_loki_logs'),
    event(
      'Tool failed: mcp.grafana.query_loki_logs',
      'mcp.grafana.query_loki_logs',
      'warning',
      'Grafana could not complete this tool call.',
    ),
    event('Tool completed: mcp.grafana.query_loki_logs', 'mcp.grafana.query_loki_logs'),
  ])

  assert.deepEqual(
    entries.map((entry) => entry.kind),
    ['event', 'event', 'event'],
  )
  const failed = entries[1]
  assert.ok(failed.kind === 'event')
  assert.equal(failed.event.detail, 'Grafana could not complete this tool call.')
})

function at(seconds: number, fields: Partial<RunEvent> & { message: string }): RunEvent {
  next += 1
  return {
    id: next,
    level: 'info',
    tool: '',
    detail: '',
    command: false,
    command_line: '',
    output_tail: '',
    remote_reason: '',
    created_at: new Date(Date.UTC(2026, 11, 14, 10, 0, seconds)).toISOString(),
    ...fields,
  }
}

test('splits the timeline into setup, agent work and delivery', () => {
  const phases = timelinePhases([
    at(0, { message: 'Run started.', phase: 'setup' }),
    at(12, { message: 'Sandbox started.', phase: 'setup' }),
    at(14, { message: 'Running the skill.', phase: 'agent' }),
    at(20, { message: 'Ran a shell command', phase: 'agent', command: true, duration_ms: 400 }),
    at(30, { message: 'Tool completed: a', phase: 'agent', tool: 'a', duration_ms: 1200 }),
    at(40, { message: 'Tool failed: b', phase: 'agent', tool: 'b', level: 'warning' }),
    at(74, { message: 'Run succeeded.', phase: 'delivery' }),
    at(77, { message: 'Notification delivered.', phase: 'delivery' }),
  ])!

  assert.deepEqual(
    phases.map((group) => [group.phase, group.seconds, phaseTone(group)]),
    [
      ['setup', 14, 'ok'],
      ['agent', 60, 'warning'],
      ['delivery', 3, 'ok'],
    ],
  )
  assert.equal(phaseSummary(phases[1]!), '2 tool calls · 1 command · 1 failed')
  assert.equal(phaseSummary(phases[0]!), '')
})

test('an error outside a call marks its phase as failed', () => {
  const phases = timelinePhases([
    at(0, { message: 'Run started.', phase: 'setup' }),
    at(5, { message: "Couldn't start the sandbox.", phase: 'delivery', level: 'error' }),
  ])!
  assert.equal(phaseTone(phases[1]!), 'error')
  assert.equal(phaseSummary(phases[1]!), '1 error')
})

test('a run from before phases were kept has none', () => {
  assert.equal(timelinePhases([at(0, { message: 'Run started.' })]), null)
})

test('a tool group adds up time and size per tool', () => {
  const entries = timelineEntries([
    at(0, { message: 'Tool completed: a', tool: 'a', duration_ms: 1000, result_bytes: 2048 }),
    at(1, { message: 'Tool completed: a', tool: 'a', duration_ms: 3000, result_bytes: 2048 }),
    at(2, { message: 'Tool completed: b', tool: 'b' }),
  ])
  const group = entries[0]!
  assert.ok(group.kind === 'tools')
  assert.equal(toolStatsLabel(group.tools[0]!), 'avg 2.0s · 4.0 KB')
  assert.equal(toolStatsLabel(group.tools[1]!), '')
  assert.equal(formatMillis(65_000), '1m 5s')
})

test('a command row shows its line and opens on its output when it failed', () => {
  const row = stepRow(
    at(0, {
      message: 'Ran a shell command · exit 5',
      level: 'warning',
      command: true,
      command_line: "jq '.a' /outputs/cf.json",
      output_tail: 'jq: error: null',
      duration_ms: 400,
    }),
  )
  assert.equal(row.text, "jq '.a' /outputs/cf.json")
  assert.ok(row.command)
  assert.equal(row.meta, 'exit 5 · 0.4s')
  assert.equal(row.tone, 'warning')
  assert.deepEqual(row.block, { command: "jq '.a' /outputs/cf.json", output: 'jq: error: null' })
})

test('a failed tool call names its connection and what went wrong', () => {
  const row = stepRow(
    at(0, {
      message: 'Tool failed: mcp.cloudflare.graphql_type_details',
      level: 'warning',
      tool: 'mcp.cloudflare.graphql_type_details',
      detail: 'Custom server could not complete this tool call.',
      failure_kind: 'tool_error',
      remote_reason: 'Type "Zone" not found.',
    }),
  )
  assert.equal(row.text, 'cloudflare · graphql_type_details · the service returned an error')
  assert.deepEqual(row.block, { text: 'Type "Zone" not found.' })
})

test('a failure from before kinds were kept reads as it did', () => {
  const row = stepRow(
    at(0, {
      message: 'Tool failed: mcp.cloudflare.graphql_type_details',
      level: 'warning',
      tool: 'mcp.cloudflare.graphql_type_details',
      detail: 'Custom server could not complete this tool call.',
    }),
  )
  assert.equal(row.text, 'Tool failed: mcp.cloudflare.graphql_type_details')
  assert.deepEqual(row.block, { text: 'Custom server could not complete this tool call.' })
})

test('a step with nothing more to show has no block', () => {
  assert.equal(stepRow(at(0, { message: 'Run started.' })).block, null)
  assert.deepEqual(toolParts('mcp.grafana.query_loki_logs'), {
    connection: 'grafana',
    tool: 'query_loki_logs',
  })
})
