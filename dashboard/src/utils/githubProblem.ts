// The server sends a fixed code back after a trip to GitHub. Only these texts are ever shown.
const PROBLEMS: Record<string, string> = {
  expired: 'That link from GitHub is no longer valid. Connect GitHub again.',
  cancelled: 'GitHub was not connected, because authorization was cancelled.',
  needs_approval:
    'An owner of your GitHub organization must approve the App. Once they have, connect GitHub again.',
  failed: 'GitHub did not finish connecting. Try again.',
  app_not_created:
    'GitHub did not return the new App. If you see it in your GitHub settings, delete it there, then try again.',
  app_exists: 'This server already has a GitHub App. Delete the one you just created on GitHub.',
}

/** What went wrong on GitHub, or '' when nothing did. */
export function githubProblem(code: unknown): string {
  if (typeof code !== 'string') return ''
  return Object.hasOwn(PROBLEMS, code) ? PROBLEMS[code] : PROBLEMS.failed
}
