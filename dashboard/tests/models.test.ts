import assert from 'node:assert/strict'
import test from 'node:test'

import type { AgentConfiguration, AgentConnection, Connection } from '../src/types'
import {
  keyAgents,
  loginModelLabel,
  modelChoices,
  modelRows,
  OTHER_MODEL,
  requestedRow,
  effortLabel,
  runModelLabel,
} from '../src/utils/models'
import { usageWaitText } from '../src/utils/agents'

function model(id: number, overrides: Partial<Connection> = {}): Connection {
  return {
    id,
    provider: 'anthropic',
    kind: 'model',
    binding_key: '',
    display_name: `Key ${id}`,
    status: 'connected',
    expires_at: null,
    available_tools: [],
    require_approval: false,
    target: 'api.anthropic.com',
    allowed_models: [],
    default_model: 'claude-opus-5-5',
    effort: '',
    agent: 'pydantic',
    is_default: false,
    available_models: [],
    last_check: null,
    ...overrides,
  } as Connection
}

function login(id: number, overrides: Partial<AgentConnection> = {}): AgentConnection {
  return {
    id,
    backend: 'codex',
    owner_id: 1,
    updated_at: '2026-01-01T00:00:00Z',
    display_name: `Login ${id}`,
    connected: true,
    can_manage: true,
    max_runs_per_day: null,
    default_model: '',
    effort: '',
    model_choices: [{ value: '', label: 'Default', description: 'Codex picks the model.' }],
    recent_runs: 2,
    last_check: null,
    runner_cleanup_pending: false,
    checking: false,
    usage_paused_until: null,
    usage_reset_known: false,
    ...overrides,
  }
}

function configuration(
  selected: string,
  choices: AgentConfiguration['choices'],
): AgentConfiguration {
  return {
    enabled: true,
    choices,
    selected,
    label: '',
    backend: 'pydantic',
    ready: true,
    problem: '',
  }
}

test('modelRows puts what runs jobs first and offers the rest', () => {
  const rows = modelRows(
    [model(1), model(2)],
    [login(5)],
    configuration('agent:5', [
      { key: 'model:1', label: '', disabled: false, problem: '' },
      {
        key: 'model:2',
        label: '',
        disabled: true,
        problem: 'The model provider Key 2 failed its last check.',
      },
      { key: 'agent:5', label: '', disabled: false, problem: '' },
    ]),
  )
  assert.deepEqual(
    rows.map((row) => [row.key, row.chosen, row.choosable]),
    [
      ['agent:5', true, true],
      ['model:1', false, true],
      ['model:2', false, false],
    ],
  )
  assert.equal(rows[0].summary, 'Codex subscription · Default model · 2 runs in the last 24 hours')
  assert.equal(rows[1].summary, 'Anthropic · claude-opus-5-5 · api.anthropic.com')
  assert.equal(rows[2].problem, 'The model provider Key 2 failed its last check.')
})

test('a key can run its vendor’s agent, and its row says so', () => {
  assert.deepEqual(
    keyAgents('anthropic').map((option) => option.id),
    ['pydantic', 'claude_code'],
  )
  assert.deepEqual(
    keyAgents('openai').map((option) => option.id),
    ['pydantic', 'codex'],
  )
  assert.deepEqual(keyAgents('openrouter'), [])
  assert.deepEqual(keyAgents('openai_compatible'), [])
  const [row] = modelRows([model(1, { agent: 'claude_code' })], [], configuration('', []))
  assert.equal(row.summary, 'Anthropic · Claude Code · claude-opus-5-5 · api.anthropic.com')
})

test('modelRows says why a login cannot be picked', () => {
  const rows = modelRows(
    [model(1, { kind: 'mcp' })],
    [login(5, { can_manage: false }), login(6, { connected: false })],
    configuration('', []),
  )
  assert.deepEqual(
    rows.map((row) => [row.key, row.choosable, row.problem]),
    [
      ['agent:5', false, 'Only the person who saved this login can choose it.'],
      ['agent:6', false, 'Disconnected. Reconnect it to use it.'],
    ],
  )
})

test('modelRows says until when a login has no usage left', () => {
  const until = '2027-01-04T15:00:00Z'
  const rows = modelRows(
    [],
    [
      login(5, { usage_paused_until: until, usage_reset_known: true }),
      login(6, { usage_paused_until: until }),
      login(7),
    ],
    configuration('', []),
  )
  assert.match(rows[0].paused, /until it resets on 4 Jan 2027, .*Run now still tries/)
  assert.match(rows[1].paused, /gave no reset time, so runs try again after 4 Jan 2027/)
  assert.equal(rows[2].paused, '')
  // It can still be chosen, and Run now still works.
  assert.deepEqual(
    rows.map((row) => row.problem),
    ['', '', ''],
  )
})

test('modelRows carries the last check of providers and logins', () => {
  const check = {
    ok: false,
    reason: 'reconnect_required',
    message: 'Codex refused the sign-in.',
    checked_at: '2026-11-03T10:00:00Z',
  }
  const rows = modelRows([model(1)], [login(5, { last_check: check })], configuration('', []))
  assert.deepEqual(
    rows.map((row) => row.lastCheck?.message ?? null),
    [null, 'Codex refused the sign-in.'],
  )
})

test('modelRows shows a failed check in its own words, the same before and after a reload', () => {
  const check = {
    ok: false,
    reason: 'reconnect_required',
    message: 'Claude Code refused the sign-in. Get a new login and reconnect.',
    checked_at: '2026-11-03T10:00:00Z',
  }
  const refused = 'The agent login Login 5 was refused at its last check. Reconnect it.'
  const rows = modelRows(
    [
      model(1, {
        last_check: {
          ok: false,
          message: 'The API key was refused.',
          checked_at: '2026-11-03T10:00:00Z',
          fix_url: '',
        },
      }),
    ],
    [login(5, { last_check: check }), login(6, { connected: false, last_check: check })],
    configuration('agent:5', [{ key: 'agent:5', label: '', disabled: true, problem: refused }]),
  )
  assert.deepEqual(
    rows.map((row) => row.problem),
    [
      'Claude Code refused the sign-in. Get a new login and reconnect.',
      'The API key was refused.',
      'Disconnected. Reconnect it to use it.',
    ],
  )
})

test('a link opens the provider or subscription it names', () => {
  assert.equal(requestedRow({ connection: '3' }), 'model:3')
  assert.equal(requestedRow({ login: '7' }), 'agent:7')
  assert.equal(requestedRow({}), '')
  assert.equal(requestedRow({ login: ['7', '8'] }), '')
})

test('a login names its chosen model and what an alias became', () => {
  const choices = [
    { value: '', label: 'Default', description: '' },
    { value: 'opus', label: 'Opus', description: '' },
  ]
  const check = (models: string[]) => ({
    ok: true,
    reason: 'completed',
    message: '',
    checked_at: '2026-01-01T00:00:00Z',
    models,
  })
  const named = (overrides: Partial<AgentConnection>) =>
    loginModelLabel(login(1, { model_choices: choices, ...overrides }))

  assert.equal(named({ default_model: 'opus' }), 'Opus')
  assert.equal(
    named({ default_model: 'opus', last_check: check(['claude-opus-5-5']) }),
    'Opus → claude-opus-5-5',
  )
  assert.equal(
    named({ default_model: '', last_check: check(['claude-sonnet-5-5']) }),
    'Default model → claude-sonnet-5-5',
  )
  assert.equal(
    named({ default_model: 'claude-opus-5-5', last_check: check(['claude-opus-5-5']) }),
    'claude-opus-5-5',
  )
  // A failed check proves nothing about the model.
  assert.equal(
    named({ default_model: 'opus', last_check: { ...check(['claude-opus-5-5']), ok: false } }),
    'Opus',
  )
})

test('the model list ends with a choice to type a full name', () => {
  const choices = modelChoices(login(1))
  assert.equal(choices.at(-1)?.value, OTHER_MODEL)
  assert.equal(choices[0].value, '')
})

test('run model labels name the subscription CLI and extra models', () => {
  assert.equal(
    runModelLabel({
      agent_backend: 'claude_code',
      models: ['claude-opus-5-5', 'claude-haiku-5-5'],
    }),
    'Claude Code · claude-opus-5-5 +1',
  )
  assert.equal(runModelLabel({ agent_backend: 'codex', models: [] }), 'Codex')
  assert.equal(
    runModelLabel({ agent_backend: 'pydantic', models: ['claude-sonnet-5-5'] }),
    'claude-sonnet-5-5',
  )
  assert.equal(runModelLabel({ agent_backend: 'pydantic', models: [] }), '')
})

test('usageWaitText says when a waiting run starts, if anyone knows', () => {
  assert.match(usageWaitText('2027-01-04T15:00:00Z'), /starts by itself after 4 Jan 2027/)
  assert.match(usageWaitText(null), /^Waiting for another run/)
})

test('effortLabel names a chosen level and says nothing for the default', () => {
  assert.equal(effortLabel('xhigh'), 'Extra high effort')
  assert.equal(effortLabel(''), '')
})
