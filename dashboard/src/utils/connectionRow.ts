import type { Connection } from '../types'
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
export type ConnectionRequest = 'test' | 'revoke' | 'delete'

export const CHECK_ACCESS = 'Check access'
const REPLACE_TOKEN = 'Replace token'
// Up to this many repository names fit on a row. More are counted.
export const REPOSITORIES_NAMED = 3

/** Webhooks keep their last delivery, a test or a run report, as their check. */
export function isWebhook(connection: Connection): boolean {
  return connection.provider === 'webhook'
}

export function repositoriesLine(names: string[]): string {
  if (!names.length) return 'no repositories added yet'
  return names.length > REPOSITORIES_NAMED
    ? countLabel(names.length, 'repository', 'repositories')
    : names.join(', ')
}

/** The name on the row. GitHub's rows sit in a GitHub card, so theirs leave it out. */
export function rowName(connection: Connection): string {
  if (connection.provider !== 'github') return connection.display_name
  if (connection.auth === 'source') return 'GitHub tools'
  return connection.display_name.replace(/^GitHub · /, '')
}

/**
 * A GitHub App account on a server with no App. It can never sync, so the row
 * says so instead of offering checks that cannot pass.
 */
export function appUnavailable(connection: Connection, access: ConnectionAccess): boolean {
  return (
    connection.kind === 'source' &&
    connection.auth === 'app' &&
    connection.status === 'connected' &&
    !access.githubApp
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
  toolsUseSource: boolean,
): string {
  if (appUnavailable(connection, access)) return 'This server has no GitHub App configured.'
  if (connection.status === 'connected' && connection.last_check?.ok !== false) return ''
  // The repositories are named on the line above, so this only says what happens to them.
  if (!repositories.length) return ''
  const one = repositories.length === 1
  const tools = toolsUseSource ? ` ${one ? 'Its' : 'Their'} jobs cannot use GitHub tools.` : ''
  return `${one ? 'This repository' : 'These repositories'} cannot sync.${tools}`
}

/** The one thing to do on a connection row, when something is wrong with it. */
export function fixLabel(connection: Connection, access: ConnectionAccess): string | null {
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
  if (connection.last_check && !connection.last_check.ok) return 'Fix'
  return null
}

export function testLabel(connection: Connection, access: ConnectionAccess): string | null {
  if (!access.test || connection.status !== 'connected' || appUnavailable(connection, access))
    return null
  if (connection.kind === 'mcp') return 'Check tools'
  if (connection.kind === 'api') return 'Check operations'
  if (isWebhook(connection)) return 'Send test'
  if (connection.kind === 'source') return CHECK_ACCESS
  return null
}

/** The row's status pill. Without a label it uses the status's own word. */
export function rowStatus(
  connection: Connection,
  access: ConnectionAccess,
): { status: string; label?: string; title?: string } {
  if (appUnavailable(connection, access)) return { status: 'error', label: 'Cannot sync' }
  if (connection.status === 'connected' && connection.last_check?.ok === false)
    return {
      status: 'error',
      label: isWebhook(connection) ? 'Delivery failed' : 'Check failed',
      title: connection.last_check.message,
    }
  if (connection.status === 'expired' && connection.kind === 'source')
    return { status: 'error', label: 'Token expired' }
  if (connection.auth === 'source' && connection.status === 'connected')
    return { status: 'connected', label: 'On' }
  return { status: connection.status }
}
