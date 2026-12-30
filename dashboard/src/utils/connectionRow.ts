import type {
  CapabilityNeed,
  CapabilityNeedJob,
  Connection,
  ConnectionCheck,
  ConnectionUsage,
} from '../types'
import { countLabel, expiresSoon, needsReconnect } from './format'

// What a connection's row says and offers. ConnectionRow draws it.

/** What the person may do with connections, and what this server supports. */
export interface ConnectionAccess {
  edit: boolean
  test: boolean
  disconnect: boolean
  remove: boolean
  replaceToken: boolean
  /** Whether this server has a GitHub App. Without one, App accounts cannot sync. */
  githubApp: boolean
}

/** A destructive action the row asks about first. */
export type ConnectionConfirm = 'disconnect' | 'delete'
/** The request a row waits for. */
export type ConnectionRequest = 'test' | 'review' | 'revoke' | 'delete'

export const CHECK_ACCESS = 'Check access'
export const CHECK_AGAIN = 'Check again'
export const SEND_TEST = 'Send test'
export const REPLACE_TOKEN = 'Replace token'
// Up to this many repository names fit on a row. More are counted.
export const REPOSITORIES_NAMED = 3

/** Webhooks keep their last delivery, a test or a run report, as their check. */
export function isWebhook(connection: Connection): boolean {
  return connection.provider === 'webhook'
}

export function repositoriesLine(names: string[]): string {
  if (!names.length) return 'No repositories added yet'
  return names.length > REPOSITORIES_NAMED
    ? countLabel(names.length, 'repository', 'repositories')
    : names.join(', ')
}

/**
 * A GitHub App account on a server with no App. It can never sync, so the row
 * says so instead of offering checks that cannot pass.
 */
export function appUnavailable(
  connection: Connection,
  access: Pick<ConnectionAccess, 'githubApp'>,
): boolean {
  return (
    connection.kind === 'source' &&
    connection.auth === 'app' &&
    connection.status === 'connected' &&
    !access.githubApp
  )
}

type ToolCalls = NonNullable<ConnectionUsage['tool_calls_30d']>

/** Such as "1,369 tool calls in 30 days, 36 failed". Empty when runs sent none. */
export function toolCallsLine(calls: ToolCalls | null | undefined): string {
  if (!calls?.calls) return ''
  const total = `${calls.calls.toLocaleString('en')} tool ${calls.calls === 1 ? 'call' : 'calls'}`
  return `${total} in 30 days${calls.failed ? `, ${calls.failed.toLocaleString('en')} failed` : ''}`
}

/** Such as "26 of 480 failed, 2 not sent". */
export function failingToolLine(tool: ToolCalls['failing_tools'][number]): string {
  const failed = tool.failed
    ? `${tool.failed.toLocaleString('en')} of ${tool.calls.toLocaleString('en')} failed`
    : ''
  return [failed, tool.not_sent ? `${tool.not_sent.toLocaleString('en')} not sent` : '']
    .filter(Boolean)
    .join(', ')
}

/** What the newest evidence says: the last check, or the last run that used it. */
export type ConnectionHealth = 'working' | 'check_failed' | 'call_failed' | 'untried'

function timeOf(event: { at: string } | null | undefined): number {
  return event ? Date.parse(event.at) : -Infinity
}

export function connectionHealth(connection: Connection): ConnectionHealth {
  const check = connection.last_check
  // Every delivery is saved as the check, so that alone tells how a webhook does.
  if (isWebhook(connection)) return !check ? 'untried' : check.ok ? 'working' : 'check_failed'
  const checked = check ? Date.parse(check.checked_at) : -Infinity
  const worked = timeOf(connection.usage?.last_success)
  const failed = timeOf(connection.usage?.last_failure)
  if (check && !check.ok && checked > worked) return 'check_failed'
  // Checking an API loads its spec again, without the credential. Only a call uses that.
  const proven = Math.max(worked, check?.ok && connection.kind !== 'api' ? checked : -Infinity)
  if (failed > proven) return 'call_failed'
  return proven === -Infinity ? 'untried' : 'working'
}

/**
 * Whether the connection is broken and someone should fix it. One that was
 * disconnected on purpose is not. Jobs that still ask for it count as bindings to set up.
 */
export function isFailing(
  connection: Connection,
  access: Pick<ConnectionAccess, 'githubApp'>,
): boolean {
  if (connection.status === 'expired') return true
  return (
    connection.status === 'connected' &&
    (appUnavailable(connection, access) || connectionHealth(connection) === 'check_failed')
  )
}

export function editable(connection: Connection, access: ConnectionAccess): boolean {
  return (
    access.edit && (connection.kind === 'mcp' || connection.kind === 'api' || isWebhook(connection))
  )
}

/** A GitHub token source. Its token is replaced, not edited, including once it expired. */
export function replaceable(connection: Connection, access: ConnectionAccess): boolean {
  return (
    connection.kind === 'source' &&
    connection.auth === 'token' &&
    (connection.status === 'connected' || connection.status === 'expired') &&
    access.replaceToken
  )
}

/** What disconnecting a GitHub account stops. It cannot be turned back on. */
export function sourceDisconnectLine(
  connection: Connection,
  repositories: string[],
  access: ConnectionAccess,
): string {
  const stops = repositories.length ? `${repositoriesLine(repositories)} will stop syncing. ` : ''
  const instead = replaceable(connection, access) ? ' To change the token, use Replace token.' : ''
  return `${stops}This cannot be undone.${instead}`
}

/** What stops working while this account's access is broken. */
export function sourceImpact(
  connection: Connection,
  repositories: string[],
  access: ConnectionAccess,
): string {
  if (appUnavailable(connection, access)) return 'This server has no GitHub App configured.'
  if (connection.status === 'connected' && connection.last_check?.ok !== false) return ''
  // The repositories are named on the line above, so this only says what happens to them.
  if (!repositories.length) return ''
  return `${repositories.length === 1 ? 'This repository' : 'These repositories'} cannot sync.`
}

/** Whether a GitHub account's last check found access missing. */
export function hasGaps(check: ConnectionCheck): boolean {
  return !check.ok || (check.features ?? []).some((feature) => feature.ok === false)
}

/** The asked tools that the service did not mark read-only. Built-in providers offer only reads. */
export function writingTools(connection: Connection, asked: string[]): string[] {
  return connection.offered_tools
    .filter((tool) => !tool.read_only && asked.includes(tool.name))
    .map((tool) => tool.name)
}

/** The jobs that ask for a connection, by what an owner decided. */
export interface ConnectionJobs {
  approved: CapabilityNeedJob[]
  waiting: CapabilityNeedJob[]
  denied: CapabilityNeedJob[]
  /** They ask for another kind of connection under the same name, so approving cannot help. */
  blocked: CapabilityNeedJob[]
}

export function connectionJobs(connection: Connection, needs: CapabilityNeed[]): ConnectionJobs {
  const jobs = needs.filter((need) => need.kind === connection.kind).flatMap((need) => need.jobs)
  return {
    blocked: needs.filter((need) => need.kind !== connection.kind).flatMap((need) => need.jobs),
    approved: jobs.filter((job) => job.grant_status === 'approved'),
    waiting: jobs.filter((job) => awaitsDecision(job)),
    denied: jobs.filter((job) => job.grant_status === 'denied'),
  }
}

export function awaitsDecision(job: CapabilityNeedJob): boolean {
  return job.grant_status === 'pending' || job.grant_status === 'unconfigured'
}

/** A job's name, with its repository when another job in the list has the same name. */
export function jobLabel(job: CapabilityNeedJob, jobs: CapabilityNeedJob[]): string {
  const same = jobs.filter((item) => item.job_name === job.job_name).length
  return same > 1 ? `${job.job_name} (${job.repository})` : job.job_name
}

/** Working by itself, but unable to do something a job asks for. */
export function unmetNeed(
  connection: Connection,
  needs: CapabilityNeed[],
): CapabilityNeed | undefined {
  return connection.status === 'connected'
    ? needs.find((need) => need.status === 'unavailable')
    : undefined
}

/** Where a row sorts: broken first, then what waits for an owner, then the rest. */
export function rowRank(
  connection: Connection,
  access: ConnectionAccess,
  needs: CapabilityNeed[],
): number {
  // Disconnected on purpose, and no job asks for it.
  if (connection.status === 'revoked' && !needs.length) return 4
  const { status } = rowStatus(connection, access, needs)
  if (['error', 'expired', 'revoked'].includes(status)) return 0
  // A working one can still need something, such as a token about to expire.
  return { warning: 1, pending: 2 }[status] ?? (fixLabel(connection, access, needs) ? 1 : 3)
}

/** The one thing to do on a connection row, when something is wrong with it. */
export function fixLabel(
  connection: Connection,
  access: ConnectionAccess,
  needs: CapabilityNeed[] = [],
): string | null {
  if (replaceable(connection, access) && expiresSoon(connection.expires_at)) return REPLACE_TOKEN
  // GitHub refused the token itself, so only a new one fixes it.
  if (
    replaceable(connection, access) &&
    connection.last_check?.ok === false &&
    !connection.last_check.features?.length
  )
    return REPLACE_TOKEN
  // An App installation has no secret to edit. Checking again shows whether it is back.
  if (
    connection.kind === 'source' &&
    connection.auth !== 'token' &&
    connection.status === 'connected' &&
    connection.last_check?.ok === false &&
    !appUnavailable(connection, access) &&
    access.test
  )
    return CHECK_ACCESS
  if (!editable(connection, access)) return null
  if (needsReconnect(connection)) return 'Reconnect'
  const health = connectionHealth(connection)
  // Checking an API does not try its credential, so that is edited.
  if (health === 'call_failed' && connection.kind === 'api') return 'Edit'
  // The service may only have been away, so try again first. Edit is in the menu.
  if ((health === 'check_failed' || health === 'call_failed') && access.test)
    return isWebhook(connection) ? SEND_TEST : CHECK_AGAIN
  // A connection's kind and name cannot be edited.
  return unmetNeed(connection, needs)?.kind === connection.kind ? 'Edit' : null
}

export function testLabel(connection: Connection, access: ConnectionAccess): string | null {
  if (!access.test || connection.status !== 'connected' || appUnavailable(connection, access))
    return null
  if (connection.kind === 'mcp') return 'Check tools'
  if (connection.kind === 'api') return 'Check operations'
  if (isWebhook(connection)) return SEND_TEST
  if (connection.kind === 'source') return CHECK_ACCESS
  return null
}

/** The row's status pill. Without a label it uses the status's own word. */
export function rowStatus(
  connection: Connection,
  access: ConnectionAccess,
  needs: CapabilityNeed[] = [],
): { status: string; label?: string; title?: string } {
  if (appUnavailable(connection, access)) return { status: 'error', label: 'Cannot sync' }
  if (connection.status === 'expired' && connection.kind === 'source')
    return { status: 'error', label: 'Token expired' }
  const health = connection.status === 'connected' ? connectionHealth(connection) : null
  if (health === 'check_failed')
    return {
      status: 'error',
      label: isWebhook(connection) ? 'Delivery failed' : 'Check failed',
      title: connection.last_check?.message,
    }
  if (health === 'call_failed')
    return {
      status: 'warning',
      label: 'Last call failed',
      title: connection.usage?.last_failure?.message,
    }
  const unmet = unmetNeed(connection, needs)
  if (unmet) return { status: 'warning', label: 'Needs attention', title: unmet.detail }
  if (health && needs.some((need) => need.status === 'needs_approval'))
    return { status: 'pending', label: 'Needs approval' }
  if (health === 'untried')
    return connection.kind === 'api'
      ? {
          status: 'untried',
          label: 'Not tried yet',
          title: "A job's first call shows whether the credential works.",
        }
      : { status: 'untried', label: isWebhook(connection) ? 'Not tried yet' : 'Not checked' }
  return { status: connection.status }
}
