import assert from 'node:assert/strict'
import test from 'node:test'
import type { RunEvent } from '../src/types'
import { timelineEntries, toolCountsLabel, toolGroupLabel } from '../src/utils/timeline'

let next = 0
function event(message: string, tool = '', level = 'info', detail = ''): RunEvent {
  next += 1
  return {
    id: next,
    level,
    message,
    tool,
    detail,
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
  assert.equal(toolGroupLabel(group), '3 tool calls completed over 2s')
  assert.equal(toolGroupLabel({ ...group, last: group.first }), '3 tool calls completed')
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
