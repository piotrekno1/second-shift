import type { CapabilityNeed, Connection, ConnectionCheck, ConnectionUsage } from '../../types'
import type { ConnectionAccess } from '../../utils/connectionRow'

// Sample connections for the component gallery, one per state a row can show.
const minute = 60_000
const hour = 60 * minute
const day = 24 * hour

function fromNow(ms: number): string {
  return new Date(Date.now() + ms).toISOString()
}

function check(ok: boolean, message: string): ConnectionCheck {
  return { ok, message, checked_at: fromNow(-12 * minute), features: [], fix_url: '' }
}

const unused: ConnectionUsage = {
  jobs: 0,
  runs_7d: 0,
  spend_7d_usd: 0,
  spend_partial: false,
  last_used_at: null,
  last_success: null,
  last_failure: null,
  tool_calls_30d: null,
}

function call(ago: number, message = ''): NonNullable<ConnectionUsage['last_success']> {
  return { at: fromNow(-ago), message, run_id: 1, run_name: 'Weekly error report' }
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
    effort: '',
    agent: 'pydantic',
    is_default: false,
    available_models: [],
    last_check: null,
    usage: unused,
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
export const approvedNeeds: CapabilityNeed[] = [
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
      requested_tools: ['search_issues'],
    })),
  },
]
/** One job approved, one waiting and one denied. */
export const mixedNeeds: CapabilityNeed[] = [
  {
    ...approvedNeeds[0]!,
    status: 'needs_approval',
    jobs: (['approved', 'pending', 'denied'] as const).map((grant_status, index) => ({
      job_id: index + 1,
      job_name: ['Triage new issues', 'Weekly error report', 'Release notes'][index]!,
      repository: 'acme/api',
      capability_id: index + 1,
      required: index !== 0,
      grant_status,
      requested_tools: index === 1 ? ['create_issue', 'list_issues'] : ['list_issues'],
    })),
  },
]
export const unmetNeeds: CapabilityNeed[] = [
  {
    ...approvedNeeds[0]!,
    status: 'unavailable',
    detail: 'The connection does not provide: search_events',
  },
]
/** The job wants an HTTP API, but an MCP server has the name. */
export const otherKindNeeds: CapabilityNeed[] = [
  {
    ...approvedNeeds[0]!,
    kind: 'api',
    status: 'unavailable',
    detail: 'Needs an HTTP API, but sentry is an MCP server.',
    jobs: [{ ...approvedNeeds[0]!.jobs[0]!, grant_status: 'unconfigured' }],
  },
]
/** A server whose owner picks the tools. Every field in the details is filled. */
export const customServer = connection({
  provider: 'mcp',
  binding_key: 'tickets',
  display_name: 'Linear',
  target: 'mcp.linear.app',
  available_tools: ['get_issue', 'list_issues'],
  offered_tools: [
    {
      name: 'create_issue',
      description: 'Create a new issue in a team, with a title, description and labels.',
      read_only: false,
    },
    { name: 'get_issue', description: 'Get one issue by its identifier.', read_only: true },
    {
      name: 'list_issues',
      description:
        'List issues, filtered by team, assignee, state, label, project or cycle. Results come in pages of 50, newest first. Use the cursor from the last page to read on.',
      read_only: true,
    },
    { name: 'update_comment', description: 'update_comment', read_only: false },
  ],
  last_check: check(true, 'Found 4 tools.'),
  usage: {
    ...unused,
    jobs: 1,
    last_success: call(2 * hour),
    last_failure: call(3 * day, 'The service took too long to answer. Try again, or ask for less.'),
    tool_calls_30d: {
      calls: 1369,
      failed: 33,
      failing_tools: [
        {
          name: 'list_issues',
          calls: 1184,
          failed: 32,
          not_sent: 2,
          last_failure: call(
            2 * hour,
            'invalid cursor: the page it points to has expired, start again without a cursor',
          ),
        },
        {
          name: 'get_issue',
          calls: 185,
          failed: 1,
          not_sent: 0,
          last_failure: call(
            3 * day,
            'The service took too long to answer. Try again, or ask for less.',
          ),
        },
        {
          name: 'create_issue',
          calls: 0,
          failed: 0,
          not_sent: 1,
          last_failure: call(
            9 * day,
            "The tool arguments do not match its schema: 'team' is a required property.",
          ),
        },
      ],
    },
  },
})
export const apiOperations = [
  { name: 'listCharges', description: 'GET /charges. List charges', read_only: true },
  { name: 'createCharge', description: 'POST /charges. Create a charge', read_only: false },
]

export const services: Connection[] = [
  connection({
    provider: 'api',
    kind: 'api',
    binding_key: 'billing',
    display_name: 'Billing API with a name long enough to wrap',
    target: 'billing.internal.example.com',
    available_tools: ['list_invoices', 'get_invoice'],
    last_check: check(false, 'The spec could not be downloaded.'),
  }),
  connection({
    provider: 'webhook',
    kind: 'notification',
    binding_key: 'engineering-alerts',
    display_name: 'Engineering alerts',
    target: 'hooks.slack.com',
    last_check: check(false, 'The webhook answered HTTP 404.'),
  }),
  connection({ status: 'expired' }),
  connection({ status: 'revoked', display_name: 'Sentry staging' }),
  connection({
    provider: 'mcp',
    binding_key: 'logs',
    display_name: 'Grafana',
    target: 'grafana.example.com',
    available_tools: ['query_logs'],
    last_check: { ...check(true, 'Found 12 tools.'), checked_at: fromNow(-3 * day) },
    usage: {
      ...unused,
      jobs: 1,
      last_success: call(day),
      last_failure: call(
        2 * hour,
        'The service took too long to answer. Try again, or ask for less.',
      ),
    },
  }),
  connection({
    provider: 'api',
    kind: 'api',
    binding_key: 'status-page',
    display_name: 'Status page',
    target: 'status.example.com',
    available_tools: ['list_incidents'],
    last_check: check(true, 'Found 9 operations. 1 enabled.'),
  }),
  connection({
    provider: 'mcp',
    binding_key: 'linear',
    display_name: 'Linear',
    target: 'mcp.linear.app',
    available_tools: ['list_issues'],
  }),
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
export const accountWithoutApp = account({ last_check: check(true, 'GitHub access works.') })
export const healthyToken = account({
  display_name: 'GitHub · ada',
  auth: 'token',
  expires_at: fromNow(80 * day),
  last_check: check(true, 'GitHub access works.'),
})
