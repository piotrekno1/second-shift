import type { Run } from '../../types'

// Sample data for the component gallery. Times are relative to now, so rows read like a live list.
const minute = 60_000

function ago(minutes: number): string {
  return new Date(Date.now() - minutes * minute).toISOString()
}

function run(overrides: Partial<Run>): Run {
  return {
    id: 1,
    job_id: 1,
    job: 'Nightly docs drift check',
    repository_id: 1,
    repository: 'acme/website',
    pull_request: null,
    status: 'succeeded',
    scheduled_for: ago(90),
    started_by: 'schedule',
    started_at: ago(90),
    finished_at: ago(84),
    summary:
      '**Docs drift** · 2 pages out of date\n\n- `docs/setup.md:14` names a flag the CLI no longer has.',
    plan_ready: true,
    commit_sha: '4f9c2e1a7b3d',
    agent_backend: 'pydantic',
    model: 'claude-sonnet-5-5',
    models: ['claude-sonnet-5-5'],
    effort: '',
    max_turns: null,
    token_budget: null,
    max_spend_cents: null,
    model_requests: 12,
    model_input_tokens: 48_200,
    model_output_tokens: 3_100,
    model_cache_read_tokens: 0,
    failure: null,
    has_input: false,
    has_output: true,
    model_tokens: 51_300,
    model_budget_tokens: null,
    model_usage_source: 'api',
    model_cost_usd: 0.21,
    model_cost_partial: false,
    ...overrides,
  }
}

export const runs: Record<string, Run> = {
  queued: run({
    id: 412,
    status: 'queued',
    scheduled_for: ago(0),
    started_at: null,
    finished_at: null,
    commit_sha: '',
    models: [],
    model_requests: 0,
    model_input_tokens: 0,
    model_output_tokens: 0,
    model_tokens: null,
    model_cost_usd: null,
    has_output: false,
  }),
  running: run({
    id: 411,
    job: 'Triage new issues',
    repository: 'acme/api',
    status: 'running',
    scheduled_for: ago(3),
    started_at: ago(3),
    finished_at: null,
    agent_backend: 'claude_code',
    model_usage_source: 'agent',
    token_budget: 60_000,
    model_tokens: 52_000,
    model_budget_tokens: 52_000,
    has_output: false,
  }),
  succeeded: run({ id: 410, has_input: true }),
  review: run({
    id: 407,
    job: 'Pull request review',
    started_by: 'github_pull_request',
    pull_request: { number: 765, url: 'https://github.com/acme/website/pull/765' },
    summary:
      '- `src/components/InvitePrompt.vue:42` mounts a filled status message, so screen readers never announce it. Render the element first, then set its text.',
    agent_backend: 'codex',
    model_usage_source: 'agent',
    model_cost_usd: null,
    models: ['gpt-5.5-codex'],
  }),
  failed: run({
    id: 409,
    job: 'Weekly dependency report with a name long enough to be cut short',
    repository: 'acme/a-repository-with-a-long-name',
    status: 'failed',
    summary: 'The GitHub connection was revoked.',
    failure: {
      label: 'Connection',
      reason: 'The GitHub connection was revoked.',
      limit: false,
      next_step: '',
    },
    models: ['claude-sonnet-5-5', 'claude-haiku-5-5'],
    has_output: false,
  }),
  canceled: run({
    id: 408,
    job_id: null,
    job: 'Ad hoc run',
    status: 'canceled',
    started_by: 'manual',
    failure: {
      label: 'Canceled',
      reason: 'Canceled by a workspace owner.',
      limit: false,
      next_step: '',
    },
    has_output: false,
  }),
}

export const menuItems = [
  { label: 'Edit', appIcon: 'pencil-outline' },
  { label: 'Check access', appIcon: 'shield-check-outline' },
]
export const dangerItems = [{ label: 'Remove…', appIcon: 'trash-can-outline' }]

export const statuses = [
  'succeeded',
  'running',
  'queued',
  'failed',
  'canceled',
  'enabled',
  'pending',
  'warning',
  'expired',
]

const toolInput = { properties: { channel: { type: 'string' } }, required: ['channel'] }
export const requestedTools = [
  { name: 'post_message', mayChangeData: true, input: toolInput },
  { name: 'search_messages', mayChangeData: false, input: toolInput },
  {
    name: 'createCustomerNotificationSubscriptionPreference',
    mayChangeData: true,
    input: toolInput,
  },
]
