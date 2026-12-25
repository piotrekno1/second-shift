/**
 * The workspace this tab works in. Its pages live under /w/<slug>/, the router
 * sets the slug from the URL, and every request names it, so each tab keeps
 * its own workspace. A tab opened on a page outside them, like /explore, starts
 * in the one the person used last and keeps it.
 */

/** The header that names the workspace on each request. The server reads it. */
export const WORKSPACE_HEADER = 'X-SecondShift-Workspace'
/** The same in a URL, for links the browser opens itself, like downloads. */
const WORKSPACE_PARAMETER = 'workspace'
const PREFIX = '/w/'

let current: string | null = null

export function currentWorkspace(): string | null {
  return current
}

export function setCurrentWorkspace(slug: string | null): void {
  current = slug
}

/**
 * A page of the workspace, like /runs/12, at its address in it:
 * /w/<slug>/runs/12. Without a workspace the path stays as it is, and the
 * router opens it in the one used last.
 */
export function workspacePath(path: string, slug: string | null = current): string {
  if (!slug) return path
  const base = `${PREFIX}${encodeURIComponent(slug)}`
  return path === '/' ? `${base}/` : `${base}${path}`
}

/** The page within its workspace: /w/<slug>/runs/12 is /runs/12. Other paths stay. */
export function workspacePage(path: string): string {
  if (!path.startsWith(PREFIX)) return path
  const rest = path.slice(PREFIX.length)
  const slash = rest.indexOf('/')
  return slash === -1 ? '/' : rest.slice(slash)
}

/** A server URL the browser opens itself, which cannot send the header. */
export function withWorkspace(url: string, slug: string | null = current): string {
  if (!slug) return url
  const [path, query = ''] = url.split('?', 2) as [string, string?]
  const params = new URLSearchParams(query)
  params.set(WORKSPACE_PARAMETER, slug)
  return `${path}?${params}`
}

/** Open a workspace in this tab, loaded fresh so nothing from the last one stays. */
export function openWorkspace(slug: string): void {
  window.location.assign(workspacePath('/', slug))
}
