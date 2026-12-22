/** Where an owner creates or edits a fine-grained token. */
export const GITHUB_TOKENS_URL = 'https://github.com/settings/personal-access-tokens'

// Metadata read access is always included, so it is not listed.
const READ_PERMISSIONS = {
  contents: 'read',
  pull_requests: 'read',
  issues: 'read',
  actions: 'read',
  statuses: 'read',
}
const WRITE_PERMISSIONS = {
  ...READ_PERMISSIONS,
  contents: 'write',
  pull_requests: 'write',
  issues: 'write',
}

/** GitHub's new-token form, filled in with what SecondShift needs. The owner still picks repositories. */
export function newTokenUrl(drafts: boolean = false): string {
  const params = new URLSearchParams({
    name: 'SecondShift',
    description: drafts
      ? 'SecondShift: sync, GitHub tools, draft pull requests and issues.'
      : 'SecondShift: sync and read-only GitHub tools.',
    expires_in: '90',
    ...(drafts ? WRITE_PERMISSIONS : READ_PERMISSIONS),
  })
  return `${GITHUB_TOKENS_URL}/new?${params}`
}

/** Leave for GitHub with a proposed App. GitHub only takes it as a form post. */
export function postToGitHub(proposal: { url: string; manifest: string }): void {
  const form = document.createElement('form')
  form.method = 'post'
  form.action = proposal.url
  const manifest = document.createElement('input')
  manifest.type = 'hidden'
  manifest.name = 'manifest'
  manifest.value = proposal.manifest
  form.append(manifest)
  document.body.append(form)
  form.submit()
}
