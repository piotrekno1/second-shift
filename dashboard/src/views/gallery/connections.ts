import type { CapabilityNeed, Connection, ConnectionCheck } from '../../types'
import type { ConnectionAccess } from '../../utils/connectionRow'

// Sample connections for the component gallery, one per state a row can show.
const minute = 60_000
const day = 24 * 60 * minute

function fromNow(ms: number): string {
  return new Date(Date.now() + ms).toISOString()
}

function check(ok: boolean, message: string): ConnectionCheck {
  return { ok, message, checked_at: fromNow(-12 * minute), features: [], fix_url: '' }
}

let nextId = 1
function connection(overrides: Partial<Connection>): Connection {
  return {
    id: nextId++,
    provider: 'sentry',
    kind: 'mcp',
    binding_key: 'sentry',
    display_name: 'Sentry',
    status: 'connected',
    expires_at: null,
    available_tools: [],
    target: '',
    allowed_models: [],
    default_model: '',
    is_default: false,
    available_models: [],
    last_check: null,
    usage: { jobs: 0, runs_7d: 0, spend_7d_usd: 0, spend_partial: false, last_used_at: null },
    settings: {},
    auth: 'token',
    scopes: [],
    requested_scopes: [],
    signin_scopes: [],
    offered_tools: [],
    require_approval: false,
    attribution: true,
    ...overrides,
  }
}

function account(overrides: Partial<Connection>): Connection {
  return connection({
    provider: 'github',
    kind: 'source',
    binding_key: 'github-acme',
    display_name: 'GitHub · acme',
    auth: 'app',
    ...overrides,
  })
}

export const ownerAccess: ConnectionAccess = {
  edit: true,
  test: true,
  disconnect: true,
  remove: true,
  replaceToken: true,
  githubApp: true,
}
export const noAppAccess: ConnectionAccess = { ...ownerAccess, githubApp: false }
export const readOnlyAccess: ConnectionAccess = {
  edit: false,
  test: false,
  disconnect: false,
  remove: false,
  replaceToken: false,
  githubApp: true,
}

const tools = [
  'find_organizations',
  'find_projects',
  'search_issues',
  'get_issue_details',
  'search_events',
  'get_trace_details',
  'find_releases',
  'get_event_attachment',
]

export const connected = connection({
  target: 'sentry.io',
  available_tools: tools,
  last_check: check(true, 'Found 8 tools.'),
})
export const served: CapabilityNeed[] = [
  {
    binding: 'sentry',
    kind: 'mcp',
    required: true,
    requested_tools: ['search_issues'],
    status: 'ready',
    detail: '',
    connection: connected,
    jobs: ['Triage new issues', 'Weekly error report'].map((job_name, index) => ({
      job_id: index + 1,
      job_name,
      repository: 'acme/api',
      capability_id: index + 1,
      required: index === 0,
      grant_status: 'approved',
    })),
  },
]

export const services: Connection[] = [
  connection({
    provider: 'api',
    kind: 'api',
    binding_key: 'billing',
    display_name: 'Billing API with a name long enough to wrap',
    target: 'billing.internal.example.com',
    available_tools: ['list_invoices', 'get_invoice'],
    last_check: check(false, 'The API refused the credential.'),
  }),
  connection({
    provider: 'webhook',
    kind: 'notification',
    binding_key: 'engineering-alerts',
    display_name: 'Engineering alerts',
    target: 'hooks.slack.com',
    last_check: check(false, 'The webhook answered 404.'),
  }),
  connection({ status: 'expired' }),
  connection({ status: 'revoked', display_name: 'Sentry staging' }),
]

export const extraScopes = [
  connection({
    provider: 'mcp',
    binding_key: 'grafana',
    display_name: 'Grafana',
    target: 'grafana.example.com',
    auth: 'oauth',
    requested_scopes: ['grafana:read'],
    signin_scopes: ['grafana:read', 'mcp:raw-api'],
    scopes: ['grafana:read', 'mcp:raw-api'],
  }),
  connection({
    provider: 'mcp',
    binding_key: 'grafana-staging',
    display_name: 'Grafana staging',
    target: 'grafana-staging.example.com',
    auth: 'oauth',
    requested_scopes: ['grafana:read'],
    signin_scopes: ['grafana:read'],
    scopes: ['grafana:read', 'mcp:admin'],
  }),
]

export const githubAccounts: { connection: Connection; repositories: string[] }[] = [
  {
    connection: account({ last_check: check(true, 'GitHub access works.') }),
    repositories: ['acme/api', 'acme/website', 'acme/docs', 'acme/infra'],
  },
  {
    connection: account({
      display_name: 'GitHub · ada',
      auth: 'token',
      expires_at: fromNow(5 * day),
    }),
    repositories: ['ada/notes'],
  },
  {
    connection: account({
      display_name: 'GitHub · grace',
      auth: 'token',
      status: 'expired',
      expires_at: fromNow(-3 * day),
    }),
    repositories: ['grace/compiler', 'grace/a-repository-with-a-long-name'],
  },
  {
    connection: account({
      display_name: 'GitHub · linus',
      last_check: {
        ...check(false, 'Some access is missing.'),
        features: [
          { feature: 'sync', label: 'Sync', ok: true, message: 'Can read the repository.' },
          {
            feature: 'pull_requests',
            label: 'Pull requests',
            ok: false,
            message: 'Needs Pull requests write access.',
          },
        ],
        fix_url: 'https://github.com/settings/installations',
      },
    }),
    repositories: ['linus/kernel'],
  },
]
export const accountWithoutApp = account({})
export const healthyToken = account({
  display_name: 'GitHub · ada',
  auth: 'token',
  expires_at: fromNow(80 * day),
})

export const githubTools = connection({
  provider: 'github',
  binding_key: 'github',
  display_name: 'GitHub tools',
  auth: 'source',
  available_tools: ['get_pull_request', 'list_commits', 'list_workflow_runs'],
})
